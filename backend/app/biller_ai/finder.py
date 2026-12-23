"""One search over one kind of record: templates, partners, billers, routes or pass-throughs. It answers while someone types, so it asks nobody.

Templates and partners come from what was learned. The organisation has no API that searches billers, so those of a country are listed once and kept
in the database, for everyone and every instance. What is saved from here is put into that list at once. After some hours it is read again, by one
instance and only when someone searches there.
"""
import contextvars
import difflib
import logging
import re
import threading
import weakref
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.biller_ai import config, countries, prompts, service
from app.core import activity
from app.core.observability import exception_event, quietly
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import live_index, live_templates, naming

LIST = 'BILLER_LIST'
KINDS = ('template', 'partner', 'biller', 'route', 'passthrough')
FRESH = timedelta(hours=12)
AGAIN = timedelta(seconds=30)  # After a failure.
STUCK = timedelta(minutes=2)  # An instance that was stopped while it read.
WAIT = 1.2
MOST = 12
_lock = threading.Lock()
_memory = weakref.WeakKeyDictionary()  # database: {country: (mark, billers, routes)}, so that a list is not taken from the database with every letter.
_reading = weakref.WeakKeyDictionary()  # database: {country: an event that is set when this instance has read it}
_now = lambda: datetime.now(timezone.utc).replace(tzinfo=None)


# ------------------------------------------------------------------ the lists of billers

def _known(db):
    """{country: (id, source, what is known about the list, when it was touched)}, without the lists."""
    found = {}
    for ident, key, source, meta, at in db.execute(select(Item.id, Item.key, Item.source, Item.metadata_json, Item.updated_at).where(Item.knowledge_type == LIST).order_by(Item.id)):
        found[key] = (ident, source, meta or {}, at)
    return found


def _list(db, opco, known):
    """(billers, routes that no biller has) of a country, from memory when nothing changed."""
    if known is None:
        return [], []
    ident, _, meta, _ = known
    mark = (ident, meta.get('mark'))
    with _lock:
        if (kept := _memory.setdefault(db.get_bind(), {}).get(opco)) and kept[0] == mark:
            return kept[1], kept[2]
    value = db.scalar(select(Item.value).where(Item.id == ident)) or {}
    rows, routes = value.get('rows') or [], value.get('routes') or []
    with _lock:
        _memory.setdefault(db.get_bind(), {})[opco] = (mark, rows, routes)
    return rows, routes


def _claim(db, opco, known):
    """Only one instance reads a list, whoever asks first."""
    now = _now()
    if known is None:
        db.add(Item(**live_templates.EVERYONE, knowledge_type=LIST, key=opco, source='reading', value={}, metadata_json={}))
        db.commit()
        return True
    taken = db.execute(update(Item).where(Item.id == known[0], or_(Item.source != 'reading', Item.updated_at < now - STUCK)).values(source='reading', updated_at=now), execution_options={'synchronize_session': False}).rowcount
    db.commit()
    return bool(taken)


def _read(engine, opco, done):
    rows, problem = [], ''
    try:
        with quietly(logging.ERROR):
            groups = service.listing('category', opco, {})
            codes = list(dict.fromkeys(str(g.get('code') or g.get('categoryCode') or g.get('name') or '') for g in groups))
            with ThreadPoolExecutor(max_workers=3) as pool:
                jobs = [pool.submit(contextvars.copy_context().run, service.listing, 'biller', opco, {'category': code}) for code in codes if code]
                for code, job in zip([c for c in codes if c], jobs):
                    rows += [_row(row, code) for row in job.result() if row.get('code')]
        activity.step('find.listed', f'Listed {len(rows)} billers of {countries.name(opco)} in {len(codes)} categories')
    except HTTPException as exc:
        problem = str(exc.detail)
    except Exception as exc:
        problem = 'The billers could not be listed.'
        activity.step('find.failed', f'Billers of {countries.name(opco)} could not be listed: {type(exc).__name__}', logging.WARNING)
    try:
        with Session(engine) as db:
            known = _known(db).get(opco)
            if known:
                now = _now()
                values = {'source': 'failed', 'metadata_json': {**known[2], 'problem': problem}} if problem else {
                    'source': 'done', 'metadata_json': {'read_at': now.isoformat(), 'mark': now.isoformat(), 'count': len(rows)}, 'value': {'rows': rows, 'routes': (db.scalar(select(Item.value).where(Item.id == known[0])) or {}).get('routes') or []}}
                db.execute(update(Item).where(Item.id == known[0]).values(updated_at=now, **values), execution_options={'synchronize_session': False})
                db.execute(delete(Item).where(Item.knowledge_type == LIST, Item.key == opco, Item.id != known[0]), execution_options={'synchronize_session': False})
                db.commit()
    except SQLAlchemyError as exc:
        exception_event('app.biller_ai.finder.read', exc, handled=True)
    done.set()


def _row(record, category=''):
    return {'code': str(record['code']), 'name': str(record.get('name') or ''), 'routeId': str(record.get('routeId') or ''), 'category': str(record.get('categoryCode') or category), 'status': str(record.get('status') or '')}


def billers(db, opco, wait=WAIT, again=False):
    """(billers, routes without one, is the list still being read, problem, when it was read) of one country. again: read it now, however new it is."""
    known, now = _known(db).get(opco), _now()
    _, source, meta, touched = known or (None, '', {}, now)
    old = not meta.get('read_at') or now - datetime.fromisoformat(meta['read_at']) > FRESH
    busy = source == 'reading' and touched > now - STUCK
    if (again or old) and not busy and not (source == 'failed' and not again and touched > now - AGAIN) and _claim(db, opco, known):
        done, engine = threading.Event(), db.get_bind()
        with _lock:
            _reading.setdefault(engine, {})[opco] = done
        threading.Thread(target=contextvars.copy_context().run, args=(_read, engine, opco, done), daemon=True, name=f'find-{opco}').start()
        busy = True
    with _lock:
        done = _reading.get(db.get_bind(), {}).get(opco)
    if busy and done and (again or not meta.get('read_at')):
        done.wait(wait)
    known = _known(db).get(opco)
    _, source, meta, _ = known or (None, '', {}, now)
    return *_list(db, opco, known), source == 'reading', meta.get('problem') or '' if source == 'failed' else '', meta.get('read_at') or ''


def note(db, kind, opco, record):
    """A biller or route that was just saved is in the list at once, without reading it again."""
    known = _known(db).get(opco) if kind in ('biller', 'route') and record.get({'biller': 'code', 'route': 'routeId'}.get(kind)) else None
    if known is None or not known[2].get('read_at'):
        return
    rows, routes = _list(db, opco, known)
    if kind == 'biller':
        row = _row(record)
        rows = [row if r['code'].lower() == row['code'].lower() else r for r in rows] if any(r['code'].lower() == row['code'].lower() for r in rows) else [*rows, row]
    else:
        routes = [*(r for r in routes if r != str(record['routeId'])), str(record['routeId'])]
    now = _now()
    db.execute(update(Item).where(Item.id == known[0]).values(value={'rows': rows, 'routes': routes}, metadata_json={**known[2], 'mark': now.isoformat(), 'count': len(rows)}), execution_options={'synchronize_session': False})
    db.commit()


# ------------------------------------------------------------------ searching

def _rank(words, *texts):
    """How well a record answers, or None when a word is missing."""
    whole = ' '.join(texts).lower()
    return _score(words, whole, set(re.split(r'[^a-z0-9]+', whole)), texts[0].lower())


def _score(words, whole, parts, first):
    score = 0
    for word in words:
        if word in parts:
            score += 4
        elif word not in whole:
            return None
        else:
            score += 3 if any(part.startswith(word) for part in parts) else 1
    said = '-'.join(words)
    return score + (6 if first == said or first == ' '.join(words) else 3 if first.startswith(said) or first.startswith(' '.join(words)) else 0) - len(first) / 200


FILLER = prompts.FILLER | {'show', 'find', 'get', 'open', 'search', 'biller', 'billers', 'template', 'templates', 'route', 'routes', 'flow', 'fetch', 'sculpt', 'partner', 'partners', 'pass', 'through', 'throughs', 'passthrough', 'passthroughs'}


def split(query, opco=''):
    """(words, countries) of a search such as “umeme uganda”."""
    places, rest = prompts._countries(' ' + query + ' ')
    words = [w for w in re.split(r'[^a-z0-9]+', rest.replace('\0', ' ').lower()) if w and w not in FILLER]
    if not places and len(words) > 1:
        # acme-ke-pay and “acme ke”: a country code among other words.
        codes = [w for w in words if w.upper() in countries.OPCOS]
        if len(codes) == 1 and len(words) > 1:
            places, words = [codes[0].upper()], [w for w in words if w != codes[0]]
    return words, list(dict.fromkeys(places)) or ([opco] if opco else [])


def _meant(db, words, places, kinds):
    """The words with typing errors corrected from the names that exist: umeem becomes umeme. None when nothing is close."""
    known = set()
    if {'template', 'partner'} & set(kinds):
        for live in live_index.entries(db):
            if live.opco in places:
                known |= live.parts
    if set(kinds) - {'template', 'partner'}:
        lists = _known(db)
        for place in places:
            for row in _list(db, place, lists.get(place))[0]:
                known.update(re.split(r'[^a-z0-9]+', f"{row['code']} {row['name']} {row['category']}".lower()))
    known = [w for w in known if len(w) > 2]
    fixed = [w if any(k.startswith(w) or w in k for k in known) else next(iter(difflib.get_close_matches(w, known, 1, .75)), '') if len(w) > 3 else '' for w in words]
    return fixed if all(fixed) and fixed != words else None


def find(db, query, opco='', kind='', most=MOST, deep=True):
    """{'items', 'total', 'loading', 'countries', 'problem', 'unread', 'read_at'}. kind: only this one is looked for; empty: templates, billers and routes.

    deep: a template that is not known may be looked up in Sculpt, which is one call. unread: countries whose billers were never listed."""
    kinds = (kind,) if kind else ('template', 'biller', 'route')
    words, places = split(query, opco)
    found = _find(db, query, words, places, kinds, most, deep)
    if words and not found['items'] and not found['loading'] and (meant := _meant(db, words, places or list(countries.OPCOS), kinds)):
        better = _find(db, ' '.join(meant), meant, places, kinds, most, False)
        if better['items']:
            return {**better, 'meant': ' '.join(meant)}
    return found


def _templates(db, query, words, places, deep):
    wanted = places or list(countries.OPCOS)
    for live in live_index.entries(db):
        if live.opco in wanted and (score := _score(words, live.low, live.parts, live.low)) is not None:
            yield score, {'kind': 'template', 'id': live.flow, 'name': live.flow, 'opco': live.opco, 'tenantId': live.tenant, 'detail': 'Disabled in Sculpt' if live.off else ''}
            deep = False
    if not deep or not places or not config.address() or not config.path('template.list'):
        return
    # This country was not learned from yet, or the template is new. Sculpt searches for one piece of a name: a whole flow name as it was typed, or else the longest word.
    piece = next((t for t in query.split() if re.search(r'\w[-_.]\w', t)), max(words, key=len))
    with quietly(logging.ERROR):
        listed = service.search_templates(places[0], piece, 0, 50)['items']
    for row in listed:
        if (score := _rank(words, row['flowName'])) is not None:
            yield score, {'kind': 'template', 'id': row['flowName'], 'name': row['flowName'], 'opco': places[0], 'tenantId': row['tenantId'], 'detail': 'Disabled in Sculpt' if row['status'] == 'DISABLED' else ''}


def _partners(db, words, places):
    for partner, lives in live_index.partners(db).items():
        there = [live for live in lives if not places or live.opco in places]
        name = live_index.called(lives)
        if there and (score := _rank(words, partner, name)) is not None:
            where = sorted({countries.name(live.opco) for live in lives})
            yield score + len(lives) / 100, {'kind': 'partner', 'id': partner, 'name': name, 'opco': there[0].opco if len(places) == 1 else '', 'detail': f"{len(lives)} template{'' if len(lives) == 1 else 's'} in " + (f'{len(where)} countries' if len(where) > 3 else ' and '.join([', '.join(where[:-1]), where[-1]] if len(where) > 1 else where))}


def _billers(db, place, words, kinds, lists):
    rows, alone = lists
    routes = {}
    for row in rows:
        if 'biller' in kinds and (score := _rank(words, row['code'], row['name'], row['category'])) is not None:
            yield score + 1.5, {'kind': 'biller', 'id': row['code'], 'name': row['name'] or row['code'], 'opco': place, 'detail': row['category'], 'off': row['status'] == 'DISABLED'}
        if row['routeId']:
            routes.setdefault(row['routeId'], row['name'] or row['code'])
    for ident, name in {**dict.fromkeys(alone, ''), **routes}.items():
        # A route is asked for by its own name, or by the biller that uses it.
        if ('route' in kinds or 'passthrough' in kinds) and (score := _rank(words, ident) if len(kinds) > 1 else _rank(words, ident, name)) is not None:
            if 'route' in kinds:
                yield score - .5, {'kind': 'route', 'id': ident, 'name': ident, 'opco': place, 'detail': f'Route of {name}' if name else ''}
            if 'passthrough' in kinds:
                yield score, {'kind': 'passthrough', 'id': '', 'routeId': ident, 'name': ident, 'opco': place, 'detail': f'Pass-throughs of {name}' if name else 'Pass-throughs of this route'}


def partner(db, ident, presets):
    """The templates of one partner by API and country, and the billers with its name in the countries that were listed."""
    lives = live_index.partners(db).get(ident.lower())
    if not lives:
        raise HTTPException(404, f'No live template belongs to “{ident}”.')
    apis = {}
    for live in sorted(lives, key=lambda live: (countries.name(live.opco), live.flow)):
        # Those that say nowhere what they are for are no API together. Each is a line of its own, with its twins in other countries.
        api = live.api or 'flow:' + live_index.shared_name(live.flow, live.opco)
        apis.setdefault(api, []).append({'opco': live.opco, 'flow': live.flow, 'tenant': live.tenant, 'off': live.off})
    # In the order of a payment: first the standard APIs, then the others.
    order = list(presets)
    named = [{'api': api, 'name': presets[api]['name'] if api in presets else api[5:] if api.startswith('flow:') else api.capitalize(), 'known': not api.startswith('flow:'), 'live': found}
             for api, found in sorted(apis.items(), key=lambda pair: (order.index(pair[0]) if pair[0] in order else 98 + pair[0].startswith('flow:'), pair[0]))]
    found, lists, words = [], _known(db), ident.lower().split('-')
    for place, known in lists.items():
        found += [{'opco': place, 'code': row['code'], 'name': row['name'] or row['code'], 'off': row['status'] == 'DISABLED'} for row in _list(db, place, known)[0] if _rank(words, row['code'], row['name']) is not None]
    return {'id': ident.lower(), 'name': live_index.called(lives), 'templates': len(lives), 'countries': sorted({live.opco for live in lives}, key=countries.name), 'apis': named, 'billers': sorted(found, key=lambda row: (countries.name(row['opco']), row['name']))[:60]}


def choices(db, opco):
    """What a form for a new record offers in one country: categories, routes, the codes that are taken, and how codes are written there."""
    rows, alone, loading, problem, _ = billers(db, opco, wait=20)
    codes = [row['code'] for row in rows]
    return {'categories': sorted({row['category'] for row in rows if row['category']}), 'routes': sorted({*alone, *(row['routeId'] for row in rows if row['routeId'])}), 'codes': codes,
            'habit': naming.habit_of(codes, opco) or {'pattern': '{partner}-{cc}', 'case': 'lower', 'join': '-', 'of': 0}, 'loading': loading, 'problem': problem}


def _find(db, query, words, places, kinds, most, deep):
    answer = {'items': [], 'total': 0, 'loading': False, 'countries': places, 'problem': '', 'unread': [], 'read_at': ''}
    if not words:
        return answer
    found, loading, problem, unread, read = [], False, '', [], []
    if 'template' in kinds:
        try:
            found += _templates(db, query, words, places, deep and (len(kinds) == 1 or bool(places)))
        except HTTPException as exc:
            problem = str(exc.detail)
    if 'partner' in kinds:
        found += _partners(db, words, places)
    if {'biller', 'route', 'passthrough'} & set(kinds) and config.address() and not config.missing():
        lists = _known(db)
        for place in places or list(countries.OPCOS):
            if not places and not (lists.get(place) and lists[place][2].get('read_at')):
                unread.append(place)  # Without a country, only those that are known are searched. Listing all of them would be many calls.
                continue
            rows, alone, busy, trouble, at = billers(db, place)
            loading, problem = loading or busy and not rows, problem or trouble
            read.append(at)
            found += _billers(db, place, words, kinds, (rows, alone))
    found.sort(key=lambda pair: (-pair[0], pair[1]['name'], pair[1]['opco']))
    seen, items = set(), []
    for _, item in found:
        key = (item['kind'], (item['id'] or item.get('routeId', '')).lower(), item['opco'], item.get('tenantId'))
        if key not in seen:
            seen.add(key)
            items.append(item)
    return {**answer, 'items': items[:most], 'total': len(items), 'loading': loading, 'problem': problem if not items else '', 'unread': unread, 'read_at': min((at for at in read if at), default='')}
