"""Documents as they arrive: whole, gzipped, or in parts when a proxy refuses large requests (nginx: over 1 MB by default).

Parts wait in the knowledge table (type UPLOAD_PART). Every backend instance shares it, so it does not matter which instance
receives which part, and no migration is needed. They are found by the upload's random ID. That ID keeps two people's uploads
apart, not the service identity: behind the ingress everyone has the same one.

A document is not kept. Its parts are deleted as soon as it has been read, and an upload that was never finished is deleted
after LIFETIME, even when nobody uploads anything else (keep_clean runs for as long as the service does).
"""
import asyncio
import base64
import binascii
import logging
import zlib
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError

from app.core import activity
from app.core.observability import exception_event, traced
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.transformations.document_reader import MAX_BYTES, MAX_MB

KIND = 'UPLOAD_PART'
MAX_DOCUMENT = MAX_BYTES
LIFETIME = timedelta(minutes=30)
CHECK_EVERY = 600  # Seconds between two looks for unfinished uploads.

MISSING = 'Part of the file did not arrive. Upload it again.'
DAMAGED = 'The file did not arrive intact. Upload it again.'
TOO_LARGE = f'The file is larger than {MAX_MB} MB. Upload only the API sections.'


def decoded(content):
    try:
        return base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, DAMAGED) from exc


def _mine(upload, user):
    return (Item.knowledge_type == KIND, Item.user_id == user.id, Item.key.startswith(upload + ':'))


def expire(db):
    """Deletes uploads that were never finished. Works on the date alone, so no file content is loaded."""
    before = datetime.now(timezone.utc).replace(tzinfo=None) - LIFETIME
    return db.execute(delete(Item).where(Item.knowledge_type == KIND, Item.created_at < before),
                      execution_options={'synchronize_session': False}).rowcount


@traced('app.services.uploads.save_part', level=10)
def save_part(request, user, db):
    """Keeps one part until the document is asked for. Sending a part again replaces it, so a retry is always safe."""
    size = len(decoded(request.content))
    key = f'{request.upload}:{request.index}'
    db.execute(delete(Item).where(*_mine(request.upload, user), Item.key == key), execution_options={'synchronize_session': False})
    db.add(Item(knowledge_type=KIND, key=key, value={'content': request.content}, confidence=0, scope='USER', user_id=user.id,
                source='upload', metadata_json={'size': size}))
    db.commit()
    return {'success': True, 'data': {'upload': request.upload, 'index': request.index, 'size': size}}


def complete(request, user, db):
    """Says at once when a part is missing, without loading the document."""
    here = set(db.scalars(select(Item.key).where(*_mine(request.upload, user))))
    missing = sum(f'{request.upload}:{index}' not in here for index in range(request.parts or 0))
    if missing:
        activity.step('upload.incomplete', f'{request.parts - missing} of {request.parts} parts are here', logging.WARNING)
        raise HTTPException(409, MISSING)


def _joined(request, user, db):
    keys = [f'{request.upload}:{index}' for index in range(request.parts)]
    # In the order they were saved, so the last copy counts when a retry crossed the first try.
    found = dict(db.execute(select(Item.key, Item.value).where(*_mine(request.upload, user)).order_by(Item.id)).all())
    missing = [index + 1 for index, key in enumerate(keys) if key not in found]
    data = b'' if missing else b''.join(decoded(found[key]['content']) for key in keys)
    if missing or (request.size is not None and len(data) != request.size):
        activity.step('upload.incomplete', f'{request.parts - len(missing)} of {request.parts} parts are here, {len(data)} bytes', logging.WARNING)
        # 409 tells the page to send the document again; a 422 would mean that the document itself is wrong.
        raise HTTPException(409, MISSING)
    activity.step('upload.joined', f'Joined {request.parts} parts, {len(data)} bytes')
    return data


def received(request, user, db):
    """The document's bytes, however they were sent. Never more than MAX_DOCUMENT, also after unzipping."""
    in_parts = bool(request.upload and request.parts)
    if bool(request.content) == in_parts:
        raise HTTPException(422, 'Send the file as content, or as an upload with its number of parts.')
    data = _joined(request, user, db) if in_parts else decoded(request.content)
    if request.encoding == 'gzip':
        unzip = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            data = unzip.decompress(data, MAX_DOCUMENT + 1)
        except zlib.error as exc:
            raise HTTPException(422, DAMAGED) from exc
        if len(data) <= MAX_DOCUMENT and not unzip.eof:
            raise HTTPException(422, DAMAGED)
    if len(data) > MAX_DOCUMENT:
        raise HTTPException(422, TOO_LARGE)
    return data


def discard(request, user, db):
    """Deletes a document's parts once it has been read. If that fails they expire, so the answer is not lost over it."""
    if not request.upload:
        return
    try:
        db.execute(delete(Item).where(*_mine(request.upload, user)), execution_options={'synchronize_session': False})
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        exception_event('app.services.uploads.discard', exc, handled=True)


def clean():
    from app.database.session import SessionLocal
    from app.services import readings
    try:
        with SessionLocal() as db:
            gone = expire(db)
            readings.expire(db)
            db.commit()
        if gone:
            activity.step('upload.expired', f'Deleted {gone} parts of uploads that were never finished')
    except SQLAlchemyError as exc:
        exception_event('app.services.uploads.clean', exc, handled=True)


async def keep_clean():
    """Runs from start to stop: the first look removes what was left behind by a restart."""
    while True:
        await asyncio.to_thread(clean)
        await asyncio.sleep(CHECK_EVERY)
