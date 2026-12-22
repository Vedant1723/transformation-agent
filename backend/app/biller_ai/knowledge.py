"""What was learned, for people: the names partners use for each of our fields, and what would be picked for a new name."""
from sqlalchemy import func, select

from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import live_templates, presets
from app.services.field_learning import current_model
from app.transformations import matching
from app.transformations.field_model import path_of
from app.transformations.workbench import leaves, normalize, path_name


def _ours(db, user, side):
    """Our own fields: those of the standard APIs, and those that live templates use."""
    found = {}
    for preset in presets.all_presets(user, db).values():
        payload = preset[side]
        if isinstance(payload, dict):
            found.update({path_name(p): p for p, _ in leaves(normalize(payload, 'JSON')) if p and not any(isinstance(part, int) for part in p)})
    for entry in live_templates.glossary(db):
        if entry['side'] == side:
            found.setdefault(entry['field'], path_of(entry['field']))
    return found


def overview(db, user):
    """The glossary, and how much is known."""
    approved = db.scalar(select(func.count(Item.id)).where(Item.user_id == user.id, Item.source == 'user-feedback', Item.knowledge_type == 'TRANSFORMATION_PATTERN')) or 0
    words = live_templates.glossary(db)
    return {'glossary': words, 'names': sum(len(entry['names']) for entry in words), 'approved': approved, 'learned': live_templates.summary(db)}


def attempt(db, user, name, side):
    """What this partner name would be matched with, and why."""
    name = name.strip()
    model, ours = current_model(user.id, db), _ours(db, user, side)
    nothing = matching.Samples({})
    path = path_of(name)
    if side == 'request':
        pool = {field: (parts, '') for field, parts in ours.items()}
        pool.setdefault('orderDetails.accountNumber', (('orderDetails', 'accountNumber'), ''))
        payment = {k: v for k, v in pool.items() if k.startswith(('payer.', 'payee.', 'txn.', 'orderDetails.', 'meta.'))} or pool
        # The payment is the usual request; a lookup uses the same names in fewer places.
        for fields in (payment, pool):
            found, confidence, reason = matching.find(path, '', fields, nothing, model, 'REQUEST')
            if found:
                return {'field': found, 'confidence': round(confidence, 2), 'reason': _said(reason), 'others': [o for o in matching.suggestions(path, '', fields, 4) if o != found]}
        fixed, reason, _ = matching.without_source(path, 'x', 'REQUEST')
        return {'field': '', 'confidence': 0, 'reason': reason or 'Nothing fits clearly. It would be left for you to pick.', 'others': matching.suggestions(path, '', payment, 4), 'fixed': fixed == '='}
    best = []
    for field, target in ours.items():
        found, confidence, reason = matching.find(target, '', {name: (path, '')}, nothing, model, 'RESPONSE')
        if found:
            best.append((confidence, field, reason))
    best.sort(key=lambda item: (-item[0], len(item[1])))
    if not best:
        return {'field': '', 'confidence': 0, 'reason': 'Nothing fits clearly. It would be left for you to pick.', 'others': []}
    return {'field': best[0][1], 'confidence': round(best[0][0], 2), 'reason': _said(best[0][2]), 'others': [field for _, field, _ in best[1:4]]}


def _said(reason):
    from app.services.template_work import SAID
    return SAID.get(reason, reason)
