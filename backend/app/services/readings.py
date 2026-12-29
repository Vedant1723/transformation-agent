"""Reading a document in the background, for manuals that take longer than anybody waits for an answer.

A gateway gives up after 60 seconds, and a scanned manual of 200 pages takes minutes. With "background": true the answer to POST /documents
is the document itself when it is read within some seconds, as nearly all are. Otherwise it is a job, and GET /documents/jobs/{job} says
how far it is, until it answers with the document.

How far a job is, and what came of it, is kept in the knowledge table (type DOCUMENT_JOB). So every instance of the backend can answer,
whichever one reads the document. A job whose instance is gone says so, and the page sends the document again. What was read is deleted
after KEPT, and nobody but the one who sent the document gets it.
"""
import base64
import contextvars
import gzip
import json
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core import activity
from app.core.observability import exception_event, traced
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.transformations import document_pages

KIND = 'DOCUMENT_JOB'
AT_ONCE = 4.0            # Seconds that the first answer waits for the document.
SECONDS = 1500           # For all pages of one document.
MOST = 6                 # Documents that wait or are read at the same time here.
BEAT = 2.0               # Seconds between two notes of how far a job is.
SILENT = 60              # Seconds without such a note, after which its instance is gone.
KEPT = timedelta(minutes=10)
BUSY = 'Several large documents are being read right now. Try again in a minute.'
GONE = 'The server was restarted while it read this document. Upload it again.'
UNKNOWN = 'This document is no longer here. Upload it again.'

places = threading.BoundedSemaphore(MOST)
running = {}             # {(user, upload): Job} that this instance is reading, also when the database could not take a note of it.


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def packed(value):
    return base64.b64encode(gzip.compress(json.dumps(value, ensure_ascii=False, default=str).encode(), 5)).decode()


def unpacked(text):
    return json.loads(gzip.decompress(base64.b64decode(text)))


class Job:
    """One document that is being read. It notes in the database how far it is, from a session of its own."""

    def __init__(self, job, user_id, bind):
        self.job, self.user_id, self.bind = job, user_id, bind
        self.state, self.page, self.pages, self.answer, self.error = 'waiting', 0, 0, None, None
        self.ready, self.noted, self.lock = threading.Event(), 0.0, threading.Lock()
        self.asked = False  # Whether somebody was told to come back for it. Until then nothing has to be written down.

    def told(self):
        return {'job': self.job, 'state': self.state, 'page': self.page, 'pages': self.pages}

    def note(self, always=False):
        """Writes down how far it is. If that fails, the document is still read."""
        with self.lock:
            if not self.asked or not always and time.monotonic() - self.noted < BEAT:
                return
            self.noted = time.monotonic()
            value = {**self.told(), 'error': self.error, 'answer': packed(self.answer) if self.answer is not None else None}
            try:
                with Session(bind=self.bind) as db:
                    row = db.scalars(select(Item).where(Item.knowledge_type == KIND, Item.key == self.job, Item.user_id == self.user_id)).first()
                    if row is None:
                        db.add(Item(knowledge_type=KIND, key=self.job, value=value, confidence=0, scope='USER', user_id=self.user_id, source='upload', metadata_json={}))
                    else:
                        row.value, row.updated_at = value, _now()
                    db.commit()
            except SQLAlchemyError as exc:
                exception_event('app.services.readings.note', exc, handled=True)

    def is_at(self, state, page=None, pages=None, always=False):
        self.state = state
        if pages is not None:
            self.page, self.pages = page, pages
        self.note(always)


def _work(job, read, user, bind):
    """The thread of a job. read(user, db, job) gives the answer or raises an HTTPException."""
    try:
        with Session(bind=bind) as db:
            who = db.get(type(user), user.id) if hasattr(type(user), '__table__') else None
            with document_pages.reading(lambda page, pages: job.is_at('reading', page, pages), SECONDS):
                job.answer = read(who or user, db, job)
        job.state = 'done'
    except HTTPException as exc:
        job.state, job.error = 'failed', {'status': exc.status_code, 'message': str(exc.detail)}
    except Exception as exc:  # Nobody else hears of what goes wrong in this thread.
        exception_event('app.services.readings.work', exc, handled=True)
        job.state, job.error = 'failed', {'status': 422, 'message': 'This document could not be read. Save it again, or upload it in another format.'}
    finally:
        places.release()
        job.note(always=True)
        running.pop((job.user_id, job.job), None)
        job.ready.set()
        if job.asked:
            activity.step('document.background', f'Read a document of {job.pages} pages in the background: {job.state}', logging.INFO if job.state == 'done' else logging.WARNING)


@traced('app.services.readings.start', level=10)
def start(name, read, user, db):
    """The answer of read(...) when it is there within AT_ONCE seconds, else {'job', 'state', 'page', 'pages'}. name: the ID of the upload, or None."""
    key = name or uuid.uuid4().hex
    if name:
        # The answer to the same question got lost on the way: that document is being read already.
        mine = running.get((user.id, key))
        if mine is not None:
            mine.asked = True
            mine.note(always=True)
            return {'success': True, 'data': mine.told()}
        found = _row(key, user, db)
        if found is not None and found.value['state'] not in ('done', 'failed') and (_now() - found.updated_at).total_seconds() < SILENT:
            return {'success': True, 'data': {part: found.value[part] for part in ('job', 'state', 'page', 'pages')}}
    if not places.acquire(blocking=False):
        raise HTTPException(429, BUSY)
    job = running[(user.id, key)] = Job(key, user.id, db.get_bind())
    try:
        db.execute(delete(Item).where(Item.knowledge_type == KIND, Item.key == key, Item.user_id == user.id), execution_options={'synchronize_session': False})
        db.commit()  # Nobody needs this connection while the document is read.
        threading.Thread(target=contextvars.copy_context().run, args=(_work, job, read, user, job.bind), daemon=True, name=f'document-{key[:8]}').start()
    except BaseException:
        running.pop((user.id, key), None)
        places.release()
        raise
    if job.ready.wait(AT_ONCE):
        if job.error:
            raise HTTPException(job.error['status'], job.error['message'])
        return job.answer
    job.asked = True
    job.note(always=True)
    if job.ready.is_set():
        job.note(always=True)  # It was done just now, and may not have seen that it is asked for.
    return {'success': True, 'data': job.told()}


def _row(job, user, db):
    return db.scalars(select(Item).where(Item.knowledge_type == KIND, Item.key == job, Item.user_id == user.id)).first()


@traced('app.services.readings.look', level=10)
def look(job, user, db):
    """How far a job is, or what it read. An error of the document is answered as POST /documents answers it."""
    row = _row(job, user, db)
    if row is None:
        raise HTTPException(410, UNKNOWN)
    value = row.value
    if value['state'] == 'failed':
        raise HTTPException(value['error']['status'], value['error']['message'])
    if value['state'] == 'done':
        return unpacked(value['answer'])
    if (_now() - row.updated_at).total_seconds() > SILENT:
        raise HTTPException(410, GONE)
    return {'success': True, 'data': {part: value[part] for part in ('job', 'state', 'page', 'pages')}}


def expire(db):
    """Deletes what was read and not picked up, and jobs whose instance is gone."""
    return db.execute(delete(Item).where(Item.knowledge_type == KIND, Item.updated_at < _now() - KEPT), execution_options={'synchronize_session': False}).rowcount
