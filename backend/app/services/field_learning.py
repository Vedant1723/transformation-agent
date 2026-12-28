"""Keep the field model in step with the live templates and, on top of them, this owner's approved mappings."""
import threading
from types import SimpleNamespace
from sqlalchemy import func, select
from app.core.observability import traced
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import live_templates, presets
from app.transformations import field_model, semantic
from app.transformations.workbench import leaves, normalize

LIMIT = 400
_lock = threading.Lock()
_models = {}


def _approved(user_id):
    return (Item.user_id == user_id, Item.source == 'user-feedback', Item.knowledge_type == 'TRANSFORMATION_PATTERN')


def _rows(user_id, db):
    items = db.scalars(select(Item).where(*_approved(user_id)).order_by(Item.id.desc()).limit(LIMIT)).all()
    items = [i for i in reversed(items) if (i.metadata_json or {}).get('status') != 'rejected']
    items.sort(key=lambda i: ((i.metadata_json or {}).get('feedback_at') or i.created_at.isoformat(), i.id))
    return field_model.examples_from([{'key': i.key, 'mappings': i.value.get('mappings', {}),
                                       'sources': (i.metadata_json or {}).get('source_paths')} for i in items])


def _of_presets(user_id, db):
    """The paths of all fields of the standard APIs, those that this person saved included."""
    found = []
    for one in presets.all_presets(SimpleNamespace(id=user_id), db).values():
        for side in ('request', 'response'):
            try:
                found.append([path for path, _ in leaves(normalize(one[side], 'XML' if isinstance(one[side], str) else 'JSON'))])
            except (KeyError, TypeError, ValueError):
                continue
    return found


@traced('app.services.field_learning.current_model', level=20)
def current_model(user_id, db):
    """Rebuild only after an approval, rejection or removal, or after live templates were read; otherwise reuse the model in memory."""
    base = live_templates.base_model(db)
    changed = lambda *which: tuple(db.execute(select(func.count(Item.id), func.max(Item.id), func.max(Item.updated_at)).where(*which)).one())
    mark = (*changed(*_approved(user_id)), *changed(Item.user_id == user_id, Item.knowledge_type == presets.KIND), base.version if base else '')
    with _lock:
        known = _models.get(user_id)
    if known and known[0] == mark:
        return known[1]
    rows = _rows(user_id, db)
    # Approvals are learned last, so they correct whatever the live templates say.
    model = field_model.train(rows, field_model.version_of((rows, mark[-1])), start=base) if rows else field_model.FieldModel(base.weights if base else {}, version=mark[-1], indicators=base.indicators if base else ())
    # The same approvals, and the standard APIs, also say what words mean.
    model.space = semantic.Space(rows, _of_presets(user_id, db))
    with _lock:
        if len(_models) > 200:
            _models.clear()
        _models[user_id] = (mark, model)
    return model


@traced('app.services.field_learning.status', level=20)
def status(user_id, db):
    model = current_model(user_id, db)
    return {'kind': 'Own field-matching model, trained on live templates and approved mappings. No third-party model or service.',
            'version': model.version or None, 'approved_payloads': model.examples, 'learned_mappings': model.mappings,
            'check': field_model.evaluate(_rows(user_id, db), live_templates.base_model(db)),
            'live': live_templates.summary(db),
            'updates': 'Rebuilt automatically after every approval, and after live templates are read.'}
