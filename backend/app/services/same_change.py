"""The same change in the other countries where a partner is live.

A partner that is live in six countries has six templates that differ in little, and someone has to change each of them. Here a change is worked out
field by field, and made in another country only where that field is filled exactly as it was here before. Where it is not, the template is left alone,
and the answer says why. Nothing is saved: every country comes back as a draft to look at.
"""
import contextvars
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException
from sqlalchemy import select

from app.biller_ai import countries, learning, service
from app.core import activity
from app.core.observability import exception_event, traced
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import live_templates, template_work
from app.transformations import conversions, matching
from app.transformations.template_corrections import correct_bare_references
from app.transformations.template_edit import Cannot
from app.transformations.template_outline import describe
from app.transformations.template_reader import Unreadable

MOST = 14


def _rows(part):
    editor = template_work._editor(part.model_copy(update={'template': correct_bare_references(part.template)[0]}))
    return editor, {row['target_field']: row for row in describe(editor.now, editor.own_name)}


def _how(row):
    """What fills a field, without its name and place."""
    rule = row.get('rule') and {'branches': row['rule']['branches'], 'else': row['rule']['else']}
    return row['kind'], row['source_field'], row.get('format') or '', repr(rule), row.get('code', '')


def _copied(row):
    """This row as a change, or None when only the code says what it does."""
    if row.get('rule'):
        return {'target': row['target_field'], 'rule': row['rule']}
    if row['kind'] == 'code' or row.get('code'):
        return None
    return {'target': row['target_field'], 'source': row['source_field'] or '=', 'format': row.get('format') or conversions.AS_IS}


def moves(before, after):
    """([(change, the row before it, the row after it)], [fields whose change only the code shows]) from one part to the other."""
    (_, old), (_, new) = _rows(before), _rows(after)
    found, unclear = [], []
    gone, fresh = [name for name in old if name not in new], [name for name in new if name not in old]
    for name in list(gone):
        twin = next((n for n in fresh if _how(new[n]) == _how(old[name]) and n.rpartition('.')[0] == name.rpartition('.')[0]), None)
        if twin:
            found.append(({'target': name, 'rename': twin.split('.')[-1]}, old[name], new[twin]))
            gone.remove(name)
            fresh.remove(twin)
    for name, row in new.items():
        if name in old and _how(old[name]) == _how(row) or name not in old and name not in fresh:
            continue
        change = _copied(row)
        if change is None:
            unclear.append(name)
        elif name in fresh:
            if 'rule' in change:
                found += [({'add': name, 'source': '='}, None, row), (change, None, row)]
            else:
                found.append(({'add': name, **{k: v for k, v in change.items() if k != 'target'}}, None, row))
        else:
            found.append((change, old[name], row))
    found += [({'target': name, 'remove': True}, old[name], None) for name in gone]
    return found, unclear


def _said(row):
    """What fills this field, in a few words."""
    if row.get('rule'):
        return matching.in_words(row['rule'])
    if row['kind'] == 'field':
        return f"it comes from {row['source_field']}" + (f", {row['format_label']}" if row.get('format_label') else '')
    if row['kind'] == 'fixed':
        return f"it is always {row['source_field'][1:]}" if row['source_field'][1:] else 'it is empty'
    return 'it is the time of sending' if row['kind'] == 'now' else 'it is filled in another way'


def _make(part, wanted):
    """(the part with the changes that fit it, what was done, what was there already, why the others were left)."""
    if not template_work._given(part) and part.template.strip():
        part, _ = template_work.run(part.model_copy(update={'template': correct_bare_references(part.template)[0]}))
    editor, rows = _rows(part)
    done, already, left = [], [], []
    for change, before, after in wanted:
        name = change.get('target') or change.get('add')
        leaf, row = name.split('.')[-1], rows.get(name)
        if row and after and _how(row) == _how(after) and not change.get('rename') and name not in done:
            already.append(name)
            continue
        if before is not None and row is None:
            twin = after and rows.get(after['target_field'])
            (already if change.get('remove') or twin and _how(twin) == _how(after) else left).append(name if change.get('remove') or twin else f'There is no {leaf} there.')
            continue
        if before is not None and _how(row) != _how(before):
            left.append(f'{leaf} is different there: {_said(row)}.')
            continue
        if before is None and row is not None and name not in done:
            left.append(f'{leaf} is there already: {_said(row)}.')
            continue
        source = change.get('source') or ''
        try:
            if source[:1] not in ('', '=', '@') and '.' in source and source not in editor.given and change.get('target'):
                # A field that our request got here for the first time is asked for there as well.
                part = part.model_copy(update={'template': editor.template})
                part, change = template_work._ask(part, {'target': name, 'ask': source})
                editor, _ = _rows(part)
            editor.apply(change)
            done.append(name)
        except (Cannot, Unreadable, HTTPException, KeyError, ValueError) as exc:
            left.append(f"{leaf} could not be changed: {getattr(exc, 'detail', exc)}")
    return part.model_copy(update={'template': editor.template}), done, already, left


def _place(opco, flow, tenant, wanted):
    from app.schemas.workbench import DraftRequest
    params = {'id': flow, 'tenantId': tenant or opco}
    found = {'opco': opco, 'name': countries.name(opco), 'flow': flow, 'tenant': params['tenantId'], 'state': 'failed', 'why': '', 'done': [], 'draft': None}
    try:
        live = service.fetch('template', opco, params)
        parts, done, already, left = [], [], [], []
        for side, changes in wanted.items():
            part = template_work._parts(live).get(side)
            if part is None:
                left.append(f'It has no {side} template.')
                continue
            made = _make(part, changes)
            parts.append(made[0])
            done, already, left = done + made[1], already + made[2], left + made[3]
        if not done:
            return {**found, 'state': 'already' if already and not left else 'different', 'why': ' '.join(left) or 'It is like this there already.'}
        broken = next((test['error'] for part in parts for _, test in [template_work.run(part)] if test['status'] == 'failed'), '')
        if broken and not any(test['status'] == 'failed' for part in template_work._parts(live).values() for _, test in [template_work.run(part)]):
            return {**found, 'why': f'It would not work there any more: {broken[:200]}'}
        draft = template_work.draft_live(DraftRequest(opco=opco, parts=parts, params=params), live)
        return {**found, 'state': 'ready' if draft['changes'] else 'already', 'why': ' '.join(left), 'done': list(dict.fromkeys(done)), 'draft': draft if draft['changes'] else None}
    except HTTPException as exc:
        return {**found, 'why': str(exc.detail)}
    except Unreadable as exc:
        return {**found, 'state': 'different', 'why': f'It can only be changed in the code: {exc}.'}
    except Exception as exc:
        exception_event('app.services.same_change', exc, handled=True)
        return {**found, 'why': 'The change could not be made there. The log says why.'}


def siblings(db, opco, flow, tenant=''):
    """[(country, flow, tenant)] of the same partner and API elsewhere, going by the names of the live templates."""
    family = learning.family_of(flow, opco)
    rows = db.scalars(select(Item.metadata_json).where(Item.knowledge_type == live_templates.TEMPLATE, Item.metadata_json['family'].as_string() == family).order_by(Item.key).limit(60))
    return [(meta['country'], meta['flow'], meta.get('tenant') or '') for meta in rows if (meta['country'], meta['flow'], meta.get('tenant') or meta['country']) != (opco, flow, tenant or opco)][:MOST]


@traced('app.services.same_change.elsewhere', level=20)
def elsewhere(request, db):
    """{'places': one draft or reason per country, 'unclear': changes that only the code shows and that are not copied}."""
    places = siblings(db, request.opco, request.params.get('id', ''), request.params.get('tenantId', '')) if request.params.get('id') else []
    if not places:
        return {'places': [], 'unclear': []}
    live = template_work._parts(service.fetch('template', request.opco, request.params))
    wanted, unclear = {}, []
    for part in request.parts:
        side = part.direction.lower()
        if side not in live:
            continue
        try:
            found, hidden = moves(live[side], part)
        except Unreadable:
            unclear.append(side)
            continue
        unclear += hidden
        if found:
            wanted[side] = found
    if not wanted:
        return {'places': [], 'unclear': unclear}
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(contextvars.copy_context().run, _place, *place, wanted) for place in places]
        found = [job.result() for job in jobs]
    order = {'ready': 0, 'different': 1, 'already': 2, 'failed': 3}
    activity.step('template.elsewhere', f"The same change fits {sum(p['state'] == 'ready' for p in found)} of {len(found)} other countries")
    return {'places': sorted(found, key=lambda p: (order[p['state']], p['name'])), 'unclear': unclear}
