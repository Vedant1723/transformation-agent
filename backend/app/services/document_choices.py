"""What people said about the APIs of partner documents: which of our standard APIs one is, or that it is none of them.

One row in knowledge_items for each way to recognise the API again, which needs no migration. The same API in the next version of the
document, or in the document of another country, is then read the way the person decided: their own choice first, then what most people
chose. An API that only has the same name elsewhere gets it as a hint, behind what its document says.
Names of APIs, addresses without their host and field names only: no sample values are stored.
"""
import hashlib
import json
from collections import Counter

from sqlalchemy import select

from app.core import activity
from app.core.observability import traced
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import presets
from app.transformations import document_plan, purpose
from app.transformations.document_payloads import names_of
from app.transformations.document_sections import key as same_name, place_query, route

KIND = 'DOCUMENT_API'
NONE = ''  # None of our standard APIs: the partner's own request and response are used.


def _hash(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:40]


def signatures(item):
    """([keys that mean the same API], the key of its name alone or None)."""
    name = '' if str(item.get('name') or '').startswith('Operation ') else same_name(str(item.get('name') or ''))
    place = route(purpose.as_written(item)) + '?' + place_query(purpose.as_written(item)) if route(purpose.as_written(item)) else ''
    side = lambda record: sorted(names_of(record['payload'], record.get('format') or 'JSON')) if record and record.get('payload') is not None else []
    fields = [side(item.get('request')), side(item.get('response'))]
    fields = fields if sum(map(len, fields)) >= 3 else None
    keys = [_hash('name, address', name, place)] if name and place else []
    keys += [_hash('name, fields', name, fields)] if name and fields else []
    keys += [_hash('address, fields', place, fields)] if place and fields else []
    words = sorted(set(purpose.name_words(item.get('name'))))
    return keys, _hash('words', words) if name and words else None


@traced('app.services.document_choices.save', level=20)
def save(request, user, db):
    """Remembers a choice. The latest one of a person counts."""
    item = {'name': request.name, 'url': request.url, **{side: value.model_dump() if value else None for side, value in (('request', request.request), ('response', request.response))}}
    known = presets.all_presets(user, db)
    chosen = request.preset if request.preset in known else NONE if request.preset is None else None
    if chosen is None:
        return {'success': True, 'data': {'learned': False}}  # A standard API that was deleted meanwhile.
    keys, words = signatures(item)
    value = {'preset': chosen, 'purpose': document_plan.preset_purpose(known[chosen]) if chosen else purpose.OTHER, 'name': request.name[:120]}
    rows = {row.key: row for row in db.scalars(select(Item).where(Item.knowledge_type == KIND, Item.user_id == user.id, Item.key.in_([*keys, words or ''])))}
    for one in [*keys, *([words] if words else [])]:
        if one in rows:
            rows[one].value = value
        else:
            db.add(Item(knowledge_type=KIND, key=one, value=value, scope='USER', user_id=user.id, confidence=1.0, source='document'))
    db.commit()
    activity.step('document.choice', f'Remembered that this API is {"our " + known[chosen]["name"] if chosen else "none of our standard APIs"}')
    return {'success': True, 'data': {'learned': bool(keys or words)}}


def learned(operations, user, db):
    """A function that gives what people said about an operation: {preset, purpose, sure} or None."""
    signed = {id(item): signatures(item) for item in operations}
    wanted = list({one for keys, words in signed.values() for one in [*keys, *([words] if words else [])]})
    found = {}
    for start in range(0, len(wanted), 500):
        for key, who, value in db.execute(select(Item.key, Item.user_id, Item.value).where(Item.knowledge_type == KIND, Item.key.in_(wanted[start:start + 500])).order_by(Item.id)):
            found.setdefault(key, []).append((who, value))
    if not found:
        return None

    def said(rows):
        mine = next((value for who, value in rows if who == user.id), None)
        if mine:
            return mine
        # Standard APIs that somebody added are theirs alone, so from other people only the purpose counts.
        votes = Counter((value['preset'] if value['preset'] in purpose.STANDARD else NONE if value['preset'] == NONE else None, value['purpose']) for _, value in rows)
        (preset, about), times = votes.most_common(1)[0]
        return {'preset': preset, 'purpose': about} if list(votes.values()).count(times) == 1 else None

    def about(item):
        keys, words = signed.get(id(item)) or signatures(item)
        for one in keys:
            if one in found:
                value = said(found[one])
                if value:
                    return {**value, 'sure': True}
        value = said(found[words]) if words in found else None
        return {**value, 'sure': False} if value else None
    return about
