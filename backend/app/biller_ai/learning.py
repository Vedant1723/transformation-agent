"""Learn from the live Sculpt templates of every country.

Each country is a job of its own, kept in knowledge_items (LEARNING_RUN), so one that cannot be reached does not stop the others,
any instance can take a job, and a job whose instance was stopped is taken over. A country is read page by page; only templates
that are new or changed are processed. When all countries are done, the patterns and the model are rebuilt from everything read.

In between it learns from every template that people save, open or find here. Those were read for them anyway, so that asks nobody anything.

What is kept is names only; see app/services/live_templates.py.
"""
import asyncio
import hashlib
import logging
import queue
import re
import threading
import time
import uuid
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from lxml import etree
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import SQLAlchemyError

from app.biller_ai import config, countries, records, sculpt
from app.biller_ai.client import NotFound, Refused, call
from app.core import activity
from app.core.observability import correlation_id, exception_event, place, quietly
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import live_templates, template_check, template_outcomes, template_review
from app.transformations import address_template
from app.transformations.address_template import site
from app.transformations.template_corrections import correct_bare_references
from app.transformations.template_outline import outline
from app.transformations.template_reader import PASSED_ON, VERSION, NoFields, Unreadable, _target as target_of

RUN = 'LEARNING_RUN'
# The last step, after all countries. Its row stands beside theirs.
LIBRARY = 'library'
PARALLEL = 3
# Each half of the one before, so a page that takes too long can be asked for again in smaller pieces from the same place.
SIZES = (48, 24, 12, 6)
PAUSES = (2, 5, 15)
# Templates per country that are run once to see whether they were read correctly.
CHECKS = 6
# Templates that cannot be read are run instead. After this many failures in a row the renderer is down, and they wait for the next time.
FAILURES = 5
# While a page takes long, this often a sign of life, so that no other instance takes the job over.
SIGN = 20
UNREAD = 'Could not be read'
# The reader itself failed. Where, says the rest.
ODD = UNREAD + ' because of an error in Biller AI: '
# A job that has not been heard of for this long belonged to an instance that was stopped.
STALE = timedelta(minutes=5)
LOOK_EVERY = 60
# The model is built again when nobody saved or opened anything new for this long, or at the latest after the second time.
SETTLED, LATEST = timedelta(minutes=3), timedelta(minutes=30)
BUSY = ('waiting', 'running', 'stopping')
WAITING = f'waiting {VERSION}'  # While a new version is being deployed, the instances of the one before, which reads less well, leave these jobs alone.
_worker = threading.Lock()
_keeping = threading.Lock()
_closing = threading.Event()
_heard = queue.Queue(maxsize=300)
_listening = threading.Event()  # Only while the service runs, and not in a script or a test.


class Stopped(Exception):
    """A person stopped this job, or another instance took it over."""


class Leaving(Exception):
    """This instance is shutting down, so another one has to go on."""


def _now():
    return datetime.utcnow()


# ------------------------------------------------------------------ one template

def family_of(flow, opco):
    """acme-ke-ProcessTxn and acme-ug-ProcessTxn are the same flow in two countries."""
    drop = {opco.lower(), countries.name(opco).lower()}
    return '-'.join(part for part in re.split(r'[-_.\s]+', flow.lower()) if part and part not in drop)


def read_record(record, run=None, extra=None):
    """(what each side maps, why nothing was learned). Nothing but names leaves this function.

    `run` learns from a side that cannot be read, by running it: live_templates.by_running. `extra` is the same for the fields that reading left open,
    which are welcome but not worth another try later."""
    if str(record.get('status') or '').upper() == 'DISABLED':
        return [], 'Disabled in Sculpt'
    sides, problems, nothing, how = [], [], [], Counter()
    for side in sculpt.SIDES:
        try:
            found, problem = _read_side(record, side, run, extra)
        except NoFields as exc:
            nothing.append(str(exc))
            continue
        except Exception as exc:
            # Templates are written in more ways than anyone knows. One of them never keeps the others from being read.
            found, problem = None, ODD + place(exc)
        if found:
            sides.append(found)
            how.update(found['how'])
        if problem and not (found and found['fields']):
            problems.append(problem)
    address = _read_address(record)
    sides += [address] if address else []
    if any(side['fields'] or side.get('outcomes') for side in sides):
        return sides, ''
    if problems or nothing:
        return [], (problems or nothing)[0]
    if not sides:
        return [], 'No request or response template'
    return [], 'Its values depend on conditions or are joined from several fields' if how['conditional'] + how['combined'] + how['taken'] else PASSED_ON if how['passed'] else 'Only fixed values'


def _read_side(record, side, run, extra):
    """(what this side maps or None, what kept it from being read or '')."""
    template, sample, ideal, kind = sculpt.SIDES[side]
    text = sculpt._text(record.get(template))
    if not sculpt.has_body(text):
        return None, ''
    source, target = sculpt.formats(record.get(kind))
    body, headers, properties = sculpt.unwrap(record.get(sample)) if side == 'request' else (sculpt._text(record.get(sample)), {}, {})
    body = '' if sculpt._empty(body, source) else body
    found, problem = None, ''
    try:
        found = live_templates.example(side.upper(), text, source, target, body, sculpt._text(record.get(ideal)), headers, properties)
        if not found['fields'] and found['how'].get('unknown'):
            problem = UNREAD + ': its names or values are only known when it runs'
    except NoFields:
        raise
    except Unreadable as exc:
        problem = f'{UNREAD}: {exc}'
    except RecursionError:
        problem = UNREAD + ': its conditions or macros are nested too deeply'
    except Exception as exc:
        problem = ODD + place(exc)
    open_ = found and sum(found['how'].get(kind, 0) for kind in ('conditional', 'combined', 'taken', 'unknown'))
    ask = run if problem else extra or run
    if ask and (problem or open_):
        # What reading leaves open, running shows: every input gets a value of its own, and where that comes out is where it goes.
        more = ask(side.upper(), text, source, target, body, headers, properties)
        if more and not problem:
            added = {target_: from_ for target_, from_ in more['fields'].items() if target_ not in found['fields'] and from_ in found['sources']}
            if added:
                found = {**found, 'fields': {**found['fields'], **added}, 'how': {**found['how'], 'added': len(added)}}
        else:
            found = more or found
    if found:
        found = {**found, **live_templates.details(side.upper(), text, target, found)}
        if side == 'response':
            try:
                found['outcomes'] = template_outcomes.read(text, source, found['target_format'], body)
            except Exception as exc:
                exception_event('app.biller_ai.learning.outcomes', exc, handled=True)  # The names are learned all the same.
    return found, problem


def _read_address(record):
    """What a request asks behind the question mark of its address: ?meterNo=${…} says what the partner calls our field. None without that. The parts of a path have no name that the partner gave them."""
    try:
        address = address_template.read(record.get('url'))
        message = address_template.asked(address)
        if not message:
            return None
        body, headers, properties = sculpt.unwrap(record.get('requestInput'))
        found = live_templates.example('REQUEST', message, 'JSON', 'JSON', '' if sculpt._empty(body, 'JSON') else body, '', headers, properties)
        shape = found['shape'] if not any(part.where != 'query' for part in address.parts) else []
        return {**found, **live_templates.details('REQUEST', message, 'JSON', found), 'shape': shape, 'from': 'url'} if found['fields'] else None
    except Exception as exc:
        if not isinstance(exc, (Unreadable, NoFields, ValueError)):
            exception_event('app.biller_ai.learning.read_address', exc, handled=True)
        return None  # It is only more about a template that is read without it.


def _partner(record):
    """Which partner it is, by the host of the address. The address itself is not kept."""
    try:
        host = (urlsplit(site(record.get('url'))).hostname or '').lower()
    except ValueError:
        return ''  # https://[host]/pay is no address yet.
    return hashlib.sha256(host.encode()).hexdigest()[:12] if host else ''


def worth_a_look(record, run=None):
    """What a person should see in this template: template_review, for both sides. `run` asks the renderer about one that cannot be read."""
    try:
        return _worth_a_look(record, run)
    except Exception as exc:
        # Learning goes on without it.
        exception_event('app.biller_ai.learning.worth_a_look', exc, handled=True)
        return []


def _worth_a_look(record, run):
    if str(record.get('status') or '').upper() == 'DISABLED':
        return []
    found = []
    for side, (template, _, _, kind) in sculpt.SIDES.items():
        text = sculpt._text(record.get(template))
        if not sculpt.has_body(text):
            continue
        source, target = sculpt.formats(record.get(kind))
        try:
            # A name that could be data, such as a phone number, is not kept.
            rows = [row for row in outline(correct_bare_references(text)[0], side.upper(), target).rows if target_of(row.path)]
        except (Unreadable, etree.XMLSyntaxError, RecursionError, ValueError, IndexError):
            rows = []
            line = run(template_review.broken, text, side.upper(), source, target) if run else 0
            if line:
                found.append({'kind': 'broken', 'field': '', 'line': line, 'side': side})
                continue
        found += [{**one, 'side': side} for one in template_review.look(side.upper(), text, target, rows, str(record.get('url') or ''), record.get('headers'), (lambda: run(template_review.ask_bare)) if run else None)]
    return found


def fingerprint(record):
    used = [record.get(field) for fields in sculpt.SIDES.values() for field in fields] + [record.get('url')]
    return records.fingerprint([VERSION, str(record.get('status') or ''), used])


# ------------------------------------------------------------------ one country

def pages(opco):
    """(templates, how many there are) for every page of a country's listing."""
    done, sizes, tries, first = 0, list(SIZES), 0, None
    while True:
        try:
            data = call('template.list', opco, params={'name': '', 'flowName': '', 'paged': 'true', 'page': done // sizes[0], 'size': sizes[0], 'sort': ''}, extra={'opco': opco})
        except NotFound as exc:
            if done:
                return
            raise HTTPException(502, f'The listing API of {countries.name(opco)} found nothing' + (f': {exc}' if str(exc) else '.')) from exc
        except Refused:
            raise
        except HTTPException as exc:
            if exc.status_code == 504 and len(sizes) > 1:
                sizes.pop(0)
                continue
            # A failure can pass. A country that gave nothing yet gets one more try, so that one that is down does not hold up the others.
            if exc.status_code in (502, 503, 504) and tries < (len(PAUSES) if done else 1):
                time.sleep(PAUSES[tries])
                tries += 1
                continue
            raise
        tries = 0
        page = data if isinstance(data, dict) else {}
        rows = page['content'] if isinstance(page.get('content'), list) else records.rows(data)
        rows = [row for row in rows if isinstance(row, dict)]
        names = [(row.get('flowName'), row.get('tenantId')) for row in rows]
        if not rows:
            return
        if names == first:
            raise HTTPException(502, 'The listing API gave the same page twice, so not every template could be read.')
        yield rows, int(page.get('totalElements') or 0)
        first = first or names
        if len(rows) < sizes[0] and not page.get('last', True):
            # The API has a largest page size of its own.
            own = int(page.get('size') or 0)
            sizes = [own if 0 < own < sizes[0] else len(rows)]
        done += len(rows)
        if page.get('last', len(rows) < sizes[0]):
            return


def complete(record, opco):
    """The listing has whole templates. Should it only have summaries, this one is read by itself."""
    if any(fields[0] in record for fields in sculpt.SIDES.values()):
        return record
    try:
        data = call('template.get', opco, params={'flowName': record.get('flowName'), 'tenantId': record.get('tenantId') or opco})
    except NotFound:
        return record  # Deleted since it was listed.
    return records.find(data, 'flowName', record.get('flowName')) or record


def learn_country(opco, db, again, progress):
    """Read one country. `progress(counts)` is called after every page and raises Stopped when the job is no longer ours."""
    here = and_(Item.knowledge_type == live_templates.TEMPLATE, Item.key.startswith(f'{opco}/'))
    known = {}
    for ident, key, meta in db.execute(select(Item.id, Item.key, Item.metadata_json).where(here).order_by(Item.id)).all():
        known.setdefault(key, (ident, meta))
    seen, skipped, total, received = set(), Counter(), 0, 0
    counts = {'total': 0, 'read': 0, 'learned': 0, 'changed': 0, 'removed': 0, 'skipped': [], 'examples': {}, 'checked': 0, 'different': 0}
    failed, missed, odd, learned = 0, False, {}, []
    flow = tenant = key = ''

    def run(ask, *given, must=True):
        """Ask the renderer, unless it is down. What it could not do now is tried again next time. must: without it, nothing is known about this template."""
        nonlocal failed, missed
        if failed < FAILURES:
            try:
                answer = ask(*given)
                failed = 0
                return answer
            except ValueError:
                return None
            except httpx.HTTPError as exc:
                failed += 1
                if failed == FAILURES:
                    activity.step('learning.no_renderer', f'{countries.name(opco)}: templates are only read from here on, because running them failed {FAILURES} times in a row ({type(exc).__name__})', logging.WARNING)
            except Exception as exc:
                odd.setdefault(place(exc), []).append(flow)
        missed = missed or must
        return None

    def look_at(row):
        """Learn from one template, and keep what was learned."""
        nonlocal missed
        mark = fingerprint(row)
        ident, meta = known.get(key, (None, {}))
        if not again and meta.get('fingerprint') == mark and 'found' in meta:
            return meta
        missed = False
        # Our own FreeMarker first: it needs no call, and it says where every value comes from.
        sides, why = read_record(row, lambda *side: live_templates.by_following(*side) or run(live_templates.by_running, *side), lambda *side: live_templates.by_following(*side) or run(live_templates.by_running, *side, must=False))
        meta = {'country': opco, 'tenant': tenant, 'flow': flow, 'family': family_of(flow, opco), 'why': why, 'fingerprint': mark,
                'partner': _partner(row), 'found': worth_a_look(row, lambda *side: run(*side, must=False))}
        if missed or why.startswith(ODD):
            meta['fingerprint'] = ''  # It is read again next time.
        if counts['checked'] < CHECKS:
            found = {run(template_check.check, sculpt._text(row[sculpt.SIDES[side['direction'].lower()][0]]), side) for side in sides if side['fields'] and 'traced' not in side['how'] and 'from' not in side}
            counts['checked'] += bool(found - {None})
            counts['different'] += 'different' in found
        learned.append((ident, key, {'sides': sides}, meta))
        counts['changed'] += 1
        return meta

    def write():
        """Keep what was learned since the last time. Only now, because running templates can take a while, and a transaction must not stand open for that long."""
        for ident, key, value, meta in learned:
            if ident is None:
                db.add(Item(**live_templates.EVERYONE, knowledge_type=live_templates.TEMPLATE, key=key, source='sculpt', value=value, metadata_json=meta))
            else:
                db.execute(update(Item).where(Item.id == ident).values(value=value, metadata_json=meta), execution_options={'synchronize_session': False})
        learned.clear()

    def report():
        nonlocal told
        told = time.monotonic()
        counts.update(read=len(seen), total=max(total, len(seen)), skipped=skipped.most_common(12))
        write()
        progress(counts)
    told = time.monotonic()
    progress(counts)
    for rows, there in pages(opco):
        total, received = max(total, there), received + len(rows)
        for row in rows:
            flow = str(row.get('flowName') or '').strip()
            tenant = str(row.get('tenantId') or opco)
            key = f'{opco}/{tenant}/{flow}'[:500]
            if not flow or key in seen:
                continue
            seen.add(key)
            row = complete(row, opco)
            try:
                meta = look_at(row)
            except SQLAlchemyError:
                raise
            except Exception as exc:
                # The next templates are read all the same.
                meta = {'why': ODD + place(exc)}
            if meta['why'].startswith(ODD):
                odd.setdefault(meta['why'][len(ODD):], []).append(flow)
            if meta['why']:
                skipped[meta['why']] += 1
                shown = counts['examples'].setdefault(meta['why'], [])
                if len(shown) < 3:
                    shown.append(flow)
            else:
                counts['learned'] += 1
            if time.monotonic() - told > SIGN:
                report()
        report()
    for where, flows in odd.items():
        activity.step('learning.odd', f"{countries.name(opco)}: an error in Biller AI, {where}, with {len(flows)} of the templates, such as {', '.join(list(dict.fromkeys(flows))[:3])}. The others were read.", logging.WARNING)
    if known and not seen:
        raise HTTPException(502, f'The listing API of {countries.name(opco)} gave no templates, although there were {len(known)} before.')
    # What a complete listing no longer has was deleted in Sculpt.
    gone = [ident for key, (ident, _) in known.items() if key not in seen] if received >= total else []
    # Someone saved a template while it was read here, or two instances read this country at the same moment.
    db.flush()
    once = set()
    twice = [ident for ident, key in db.execute(select(Item.id, Item.key).where(here).order_by(Item.updated_at.desc(), Item.id.desc())) if key in once or once.add(key)]
    drop = [*{*gone, *twice}]
    for start in range(0, len(drop), 500):
        db.execute(delete(Item).where(Item.id.in_(drop[start:start + 500])), execution_options={'synchronize_session': False})
    counts.update(removed=len(gone), total=len(seen))
    progress(counts)
    return counts


def doubtful(value):
    """Running a few templates gave something else than was read, so this country is not used."""
    return value.get('checked', 0) >= 3 and value.get('different', 0) * 4 > value['checked']


# ------------------------------------------------------------------ jobs

def _jobs(db):
    """The job of each country and of the last step. Two instances that start at once can both add one; the first counts."""
    jobs, twice = {}, []
    for row in db.scalars(select(Item).where(Item.knowledge_type == RUN).order_by(Item.id).execution_options(populate_existing=True)).all():
        (twice.append(row) if row.key in jobs else jobs.setdefault(row.key, row))
    if twice:
        # Only then: after a commit, every job would be read again one by one.
        for row in twice:
            db.delete(row)
        db.commit()
    return jobs


def _queue(db, opcos, again, by):
    """Put countries in the queue, unless they are already in it."""
    jobs = _jobs(db)
    for opco in opcos:
        meta = {'again': again, 'by': by, 'asked_at': _now().isoformat() + 'Z', 'version': VERSION}
        if opco not in jobs:
            db.add(Item(**live_templates.EVERYONE, knowledge_type=RUN, key=opco, source=WAITING, value={}, metadata_json=meta))
        else:
            row = jobs[opco]
            db.execute(update(Item).where(Item.id == row.id, Item.source.in_(('done', 'failed', 'stopped'))).values(source=WAITING, metadata_json={**row.metadata_json, **meta}),
                       execution_options={'synchronize_session': False})
    db.commit()


def _open():
    """Jobs that can be taken: waiting, or left behind by an instance that was stopped."""
    free = or_(Item.source.in_(['waiting', *(f'waiting {version}' for version in range(1, VERSION + 1))]), and_(or_(Item.source.startswith('running'), Item.source == 'stopping'), Item.updated_at < _now() - STALE))
    return and_(Item.knowledge_type == RUN, free)


def _take(db, row, me):
    """Only one instance gets a job, whoever writes first."""
    taken = db.execute(update(Item).where(Item.id == row.id, _open()).values(source=f'running {me}', updated_at=_now(), metadata_json={**row.metadata_json, 'started_at': _now().isoformat() + 'Z', 'problem': '', 'version': VERSION}),
                       execution_options={'synchronize_session': False}).rowcount == 1
    db.commit()
    return taken


def _put(db, row, me, **values):
    """Change a job that is still ours, and save what was read with it."""
    ours = db.execute(update(Item).where(Item.id == row.id, Item.source == f'running {me}').values(updated_at=_now(), **values), execution_options={'synchronize_session': False}).rowcount == 1
    db.commit()
    if not ours:
        raise Stopped
    if _closing.is_set():
        raise Leaving


def _finish(db, row, me, state, problem='', value=None):
    db.rollback()
    db.execute(update(Item).where(Item.id == row.id, or_(Item.source == f'running {me}', Item.source == 'stopping')).values(
        source=state, updated_at=_now(), metadata_json={**row.metadata_json, 'finished_at': _now().isoformat() + 'Z', 'problem': problem}, **({'value': value} if value is not None else {})),
        execution_options={'synchronize_session': False})
    db.commit()


def _failed(db, row, me, problem):
    db.rollback()
    before = db.scalar(select(Item.id).where(Item.knowledge_type == live_templates.TEMPLATE, Item.key.startswith(f'{row.key}/')).limit(1))
    _finish(db, row, me, 'failed', problem + (' What was read before is still used.' if before else ''))
    activity.step('learning.country_failed', f'{countries.name(row.key)} could not be read: {problem}', logging.WARNING)


def _country(db, row, me):
    opco, latest = row.key, {}
    correlation_id.set(f'learn-{opco}')
    activity.step('learning.country', f'Reading the live templates of {countries.name(opco)}')

    def progress(counts):
        latest.update(counts)
        _put(db, row, me, value=dict(latest))
    try:
        with quietly():
            learn_country(opco, db, bool(row.metadata_json.get('again')), progress)
    except Leaving:
        _finish(db, row, me, WAITING)
        return
    except Stopped:
        # What was read stays; it is not read again next time.
        _finish(db, row, me, 'stopped')
        if latest.get('changed'):
            _want_library(db)
        return
    except HTTPException as exc:
        _failed(db, row, me, str(exc.detail))
        return
    except Exception as exc:
        exception_event('app.biller_ai.learning.country', exc, handled=True)
        _failed(db, row, me, 'Something went wrong while reading this country. The log says what.')
        return
    problem = 'Running a few of its templates gave something else than was read, so this country is not used.' if doubtful(latest) else ''
    _finish(db, row, me, 'done', problem)
    activity.step('learning.country_done', f"{countries.name(opco)}: {latest['learned']} of {latest['read']} templates can be learned from, {latest['changed']} new or changed, {latest['removed']} removed",
                  logging.WARNING if problem else logging.INFO)
    if latest['changed'] or latest['removed']:
        _want_library(db)


def _want_library(db):
    """Something changed, so the patterns and the model have to be rebuilt once the countries are done."""
    row = _jobs(db).get(LIBRARY)
    if row is None:
        db.add(Item(**live_templates.EVERYONE, knowledge_type=RUN, key=LIBRARY, source=WAITING, value={}, metadata_json={}))
    else:
        db.execute(update(Item).where(Item.id == row.id).values(source=WAITING, updated_at=_now()), execution_options={'synchronize_session': False})
    db.commit()


def _library(db, me):
    jobs = _jobs(db)
    row = jobs.get(LIBRARY)
    if row is None or any(job.source.startswith(BUSY) for key, job in jobs.items() if key != LIBRARY) or not _take(db, row, me):
        return
    try:
        learned = live_templates.rebuild(db, {key for key, job in jobs.items() if doubtful(job.value)})
        _finish(db, row, me, 'done', value=learned)
        activity.step('learning.done', f"Learned {learned['fields']} field matches from {learned['templates']} live templates", check=learned['check'])
    except Exception as exc:
        exception_event('app.biller_ai.learning.library', exc, handled=True)
        _finish(db, row, me, 'failed', 'The model could not be built. The log says why. The previous one stays in use.')


def _one_by_one(me):
    from app.database.session import SessionLocal
    try:
        with SessionLocal() as db:
            while not _closing.is_set():
                row = db.scalar(select(Item).where(_open(), Item.key != LIBRARY).order_by(Item.id).limit(1))
                if row is None:
                    return
                if _take(db, row, me):
                    _country(db, row, me)
    except SQLAlchemyError as exc:
        # The job is taken over once it has not been heard of for a while.
        exception_event('app.biller_ai.learning.one_by_one', exc, handled=True)


def work():
    """Take jobs until none is left. Returns at once when this instance is already doing that."""
    from app.database.session import SessionLocal, engine
    if not _worker.acquire(blocking=False):
        return
    try:
        # SQLite, on a developer's computer, writes for one at a time.
        parallel = 1 if engine.dialect.name == 'sqlite' else PARALLEL
        # Daemon threads: a pod that has to stop does not wait for them.
        threads = [threading.Thread(target=_one_by_one, args=(uuid.uuid4().hex[:8],), name=f'learning-{n}', daemon=True) for n in range(parallel)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if not _closing.is_set():
            with SessionLocal() as db:
                _library(db, uuid.uuid4().hex[:8])
    except SQLAlchemyError as exc:
        exception_event('app.biller_ai.learning.work', exc, handled=True)
    finally:
        _worker.release()


def begin():
    threading.Thread(target=work, name='learning', daemon=True).start()


def close(wait=8):
    """Hand the jobs of this instance back, so that another one goes on at once."""
    _closing.set()
    _listening.clear()
    if _worker.acquire(timeout=wait):
        _worker.release()


# ------------------------------------------------------------------ what people and the clock can do

def start(db, opcos=(), again=False, by=''):
    """Queue these countries, or all, and start working in the background."""
    if not config.address() or not config.path('template.list'):
        raise HTTPException(503, 'Set ESB_BASE_URL and ESB_PATH_TEMPLATE_LIST first: the listing API says which templates there are.')
    _queue(db, list(opcos) or list(countries.OPCOS), again, by)
    begin()
    return status(db)


def stop(db):
    """Stop after the current page. What was read is kept."""
    db.execute(update(Item).where(Item.knowledge_type == RUN, Item.key != LIBRARY, Item.source.startswith('waiting')).values(source='stopped'), execution_options={'synchronize_session': False})
    db.execute(update(Item).where(Item.knowledge_type == RUN, Item.key != LIBRARY, Item.source.startswith('running')).values(source='stopping'), execution_options={'synchronize_session': False})
    db.commit()
    return status(db)


def _skipped(reason, count, examples):
    examples = [examples] if isinstance(examples, str) else examples
    return {'reason': reason, 'count': count, 'example': (examples or [''])[0], 'examples': examples, 'unread': reason.startswith(UNREAD)}


def busy(db):
    """Is a run going on, or waiting to?"""
    return db.scalar(select(Item.id).where(Item.knowledge_type == RUN, or_(*(Item.source.startswith(state) for state in BUSY))).limit(1)) is not None


def read_at(db):
    """When the live templates of a country were read last, or None."""
    return max((row.metadata_json['finished_at'] for opco, row in _jobs(db).items() if opco in countries.OPCOS and row.source == 'done' and row.metadata_json.get('finished_at')), default=None)


def status(db):
    """Every country's job, and what was learned from all of them."""
    jobs, listed = _jobs(db), []
    for opco in countries.OPCOS:
        row = jobs.get(opco)
        value, meta = (row.value, row.metadata_json) if row else ({}, {})
        listed.append({'opco': opco, 'name': countries.name(opco), 'state': row.source.split(' ')[0] if row else 'never', 'problem': meta.get('problem') or '',
                       **{k: value.get(k, 0) for k in ('total', 'read', 'learned', 'changed', 'removed', 'checked', 'different')},
                       'skipped': [_skipped(reason, count, (value.get('examples') or {}).get(reason) or []) for reason, count in value.get('skipped') or []],
                       'started_at': meta.get('started_at'), 'finished_at': meta.get('finished_at'), 'before': bool(row) and meta.get('version', 1) < VERSION})
    library = jobs.get(LIBRARY)
    hours = config.learning_hours()
    return {'running': any(c['state'] in BUSY for c in listed) or bool(library and library.source.startswith(BUSY)), 'countries': listed, 'every_hours': hours,
            'building': bool(library and library.source.startswith('running')), 'problem': (library.metadata_json.get('problem') or '') if library else '', 'learned': live_templates.summary(db)}


def due(db):
    """Countries whose last run, however it ended, is longer ago than TEMPLATE_LEARNING_EVERY_HOURS, or was done by a version that reads less well."""
    hours = config.learning_hours()
    if not hours or not config.address() or not config.path('template.list'):
        return []
    jobs, late = _jobs(db), _now() - timedelta(hours=hours)
    return [opco for opco in countries.OPCOS if opco not in jobs or jobs[opco].source in ('done', 'failed', 'stopped')
            and (jobs[opco].updated_at < late or jobs[opco].metadata_json.get('version', 1) < VERSION)]


def learn_saved(db, opco, record):
    """A template that was just saved is known at once. The model gets it soon: see _behind."""
    flow, tenant = str(record.get('flowName') or '').strip(), str(record.get('tenantId') or opco)
    if not flow:
        return
    sides, why = read_record(record)
    # Without a fingerprint, the next reading of the country looks at it again, with the renderer. `noticed` says that nothing is new until then.
    meta = {'country': opco, 'tenant': tenant, 'flow': flow, 'family': family_of(flow, opco), 'why': why, 'fingerprint': '', 'noticed': fingerprint(record),
            'partner': _partner(record), 'found': worth_a_look(record)}
    key = f'{opco}/{tenant}/{flow}'[:500]
    # A template that is saved is read back and heard of at the same moment. It is still one.
    with _keeping:
        if db.get_bind().dialect.name == 'postgresql':
            db.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))  # Until the commit, for the other instances.
        changed = db.execute(update(Item).where(Item.knowledge_type == live_templates.TEMPLATE, Item.key == key).values(value={'sides': sides}, metadata_json=meta), execution_options={'synchronize_session': False}).rowcount
        if not changed:
            db.add(Item(**live_templates.EVERYONE, knowledge_type=live_templates.TEMPLATE, key=key, source='sculpt', value={'sides': sides}, metadata_json=meta))
        db.commit()


def learn_seen(db, opco, record):
    """Learn from a template that was read for a person, when it is new or another one than before. Says whether it was."""
    flow, tenant = str(record.get('flowName') or '').strip(), str(record.get('tenantId') or opco)
    if not flow or not any(fields[0] in record for fields in sculpt.SIDES.values()):
        return False  # Only a summary of it.
    known = db.scalar(select(Item.metadata_json).where(Item.knowledge_type == live_templates.TEMPLATE, Item.key == f'{opco}/{tenant}/{flow}'[:500]).order_by(Item.id).limit(1))
    if known and fingerprint(record) in (known.get('fingerprint'), known.get('noticed')):
        return False
    learn_saved(db, opco, record)
    activity.step('learning.seen', f"Learned from {flow} in {countries.name(opco)}, which is {'other than before' if known else 'new'}")
    return True


def noticed(opco, rows):
    """Templates that were just read for a person. They are looked at in the background, so nobody waits for it."""
    if not _listening.is_set():
        return
    try:
        for row in rows:
            _heard.put_nowait((opco, row))
    except queue.Full:
        pass  # The next reading of the country has them.


def _listen():
    from app.database.session import SessionLocal
    while _listening.is_set():
        try:
            opco, record = _heard.get(timeout=2)
        except queue.Empty:
            continue
        try:
            with SessionLocal() as db:
                learn_seen(db, opco, record)
        except Exception as exc:
            exception_event('app.biller_ai.learning.listen', exc, handled=True)
        time.sleep(.02)  # Requests go first.


def _behind(db):
    """Was a template saved or seen after the model was built? Then the model is built again, once things have settled."""
    newest = db.scalar(select(func.max(Item.updated_at)).where(Item.knowledge_type == live_templates.TEMPLATE))
    built = db.scalar(select(func.max(Item.updated_at)).where(Item.knowledge_type == live_templates.MODEL))
    if newest is None or built is not None and newest <= built or busy(db):
        return False
    failed = db.scalar(select(Item.updated_at).where(Item.knowledge_type == RUN, Item.key == LIBRARY, Item.source == 'failed').limit(1))
    if failed and failed > _now() - LATEST:
        return False
    return newest < _now() - SETTLED or built is not None and built < _now() - LATEST


def resume(db):
    """Go on with jobs that nobody works on: those of an instance that was stopped."""
    if db.scalar(select(Item.id).where(_open()).limit(1)):
        begin()


def look():
    """Start what is due and take over what was left behind."""
    from app.database.session import SessionLocal
    try:
        with SessionLocal() as db:
            waiting = due(db)
            if waiting:
                _queue(db, waiting, False, 'schedule')
            elif live_templates.outdated(db) or _behind(db):
                _want_library(db)  # A new version matches differently, and what was read is enough to build its model. Or something new was learned in between.
            resume(db)
    except SQLAlchemyError as exc:
        exception_event('app.biller_ai.learning.look', exc, handled=True)


def renew():
    """A new version matches differently, and what was read is enough to build its model. So it need not wait for the next run. The same when building it failed."""
    from app.database.session import SessionLocal
    try:
        with SessionLocal() as db:
            if live_templates.outdated(db) or db.scalar(select(Item.id).where(Item.knowledge_type == RUN, Item.key == LIBRARY, Item.source == 'failed').limit(1)):
                _want_library(db)
                begin()
    except SQLAlchemyError as exc:
        exception_event('app.biller_ai.learning.renew', exc, handled=True)


async def keep_learning():
    """For as long as the service runs."""
    _closing.clear()
    if not _listening.is_set():
        _listening.set()
        threading.Thread(target=_listen, name='learning-listen', daemon=True).start()
    await asyncio.to_thread(renew)
    while True:
        await asyncio.sleep(LOOK_EVERY)
        await asyncio.to_thread(look)
