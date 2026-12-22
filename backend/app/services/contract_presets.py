"""Contract types and field presets: built in, learned from the owner's transformations, and the owner's own."""
import re

from fastapi import HTTPException
from sqlalchemy import select

from app.core.observability import traced
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import live_templates
from app.transformations import contracts

KIND = 'FIELD_PRESET'
LIMIT = 100


def _rows(user, db):
    return db.scalars(select(Item).where(Item.user_id == user.id, Item.knowledge_type == KIND).order_by(Item.id)).all()


def _patterns(user, db):
    return db.scalars(select(Item).where(Item.user_id == user.id, Item.knowledge_type == 'TRANSFORMATION_PATTERN')
                      .order_by(Item.id.desc()).limit(400)).all()


def _own(row):
    return {**row.value, 'id': row.key, 'custom': True}


@traced('app.services.contract_presets.listing', level=20)
def listing(user, db, kind=None):
    own = [_own(row) for row in _rows(user, db)]
    keep = lambda preset: not kind or preset['kind'] == kind
    mine = contracts.learned(_patterns(user, db), kind)
    live = [p for p in live_templates.presets(db, kind) if p['id'] not in {m['id'] for m in mine}]
    return {'success': True, 'data': {
        'kinds': [{'kind': k, 'label': spec['label'], 'bag': spec['bag']} for k, spec in contracts.KINDS.items()],
        'presets': [p for p in own if keep(p)] + mine + live
                   + [{**p, 'custom': False} for p in contracts.BUILT_IN if keep(p)]}}


@traced('app.services.contract_presets.save', level=20)
def save(request, user, db):
    rows = _rows(user, db)
    if request.action == 'delete':
        row = next((r for r in rows if r.key == request.id), None)
        if row is None:
            raise HTTPException(404, 'This preset no longer exists.')
        db.delete(row)
        db.commit()
        return listing(user, db)
    name = request.name.strip()
    if not name:
        raise HTTPException(422, 'Give the preset a name.')
    if not isinstance(request.fields, dict) or not request.fields:
        raise HTTPException(422, 'A preset needs at least one field, as a JSON object such as {"user_id": "0788000000"}.')
    if len(request.fields) > 50:
        raise HTTPException(422, 'A preset can hold at most 50 fields.')
    key = request.id or 'mine-' + (re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:50] or 'preset')
    row = next((r for r in rows if r.key == key), None)
    if row and not request.id:
        raise HTTPException(409, 'You already have a preset with this name.')
    if row is None and len(rows) >= LIMIT:
        raise HTTPException(422, f'At most {LIMIT} presets can be saved.')
    value = {'name': name[:60], 'kind': request.kind, 'fields': request.fields}
    if row:
        row.value = value
    else:
        db.add(Item(knowledge_type=KIND, key=key, value=value, confidence=1.0, scope='USER', user_id=user.id,
                    source='field-preset', metadata_json={}))
    db.commit()
    return listing(user, db)


@traced('app.services.contract_presets.classify', level=20)
def classify(request):
    return {'success': True, 'data': {'items': [{'id': item.id, **contracts.classify(item.payload, item.format)} for item in request.items]}}


@traced('app.services.contract_presets.append', level=20)
def append(request):
    bag = request.bag or contracts.KINDS[request.kind]['bag']
    try:
        text, added, kept, path = contracts.append(request.payload, request.format, request.fields, bag)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {'success': True, 'data': {'payload': text, 'added': added, 'kept': kept, 'path': path,
                                      'contract': contracts.classify(text, request.format)}}
