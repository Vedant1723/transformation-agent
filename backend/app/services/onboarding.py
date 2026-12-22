"""From a partner's samples and field rules to tested transformations, in one call."""
import json
import re
from fastapi import HTTPException
from lxml import etree
from app.core import activity
from app.core.observability import exception_event, traced
from app.schemas.onboarding import OnboardRequest
from app.schemas.transformations import TransformationChatRequest, TransformationTestRequest
from app.services import presets, transformations
from app.services.field_learning import current_model
from app.transformations import document_plan
from app.transformations.document_parser import STATUS_NAMES, canonical, parse_document
from app.transformations.payload_generator import generate_payload
from app.transformations.workbench import leaves, normalize, path_name, xml_root

MAX_TESTS = 8


MAX_DOCUMENT = 10_000_000


PART_KIND = 'UPLOAD_PART'
PART_LIFETIME = 3600


def save_part(request, user, db):
    """One part of a document sent in parts. Parts are the person's own and are deleted once joined, or after an hour."""
    import time
    from app.knowledge.db_models import KnowledgeItemModel as Item
    now = time.time()
    rows = db.query(Item).filter_by(user_id=user.id, knowledge_type=PART_KIND).all()
    for row in rows:
        if now - (row.metadata_json or {}).get('at', 0) > PART_LIFETIME:
            db.delete(row)
    key = f'{request.upload}:{request.index}'
    row = next((r for r in rows if r.key == key), None)
    if row is None and sum(r.key.startswith(request.upload + ':') for r in rows) >= 20:
        raise HTTPException(422, 'This upload has too many parts.')
    if row is None:
        db.add(Item(knowledge_type=PART_KIND, key=key, value={'content': request.content}, confidence=0, scope='USER',
                    user_id=user.id, source='upload', metadata_json={'at': now}))
    else:
        row.value, row.metadata_json = {'content': request.content}, {'at': now}
    db.commit()
    return {'success': True, 'data': {'upload': request.upload, 'index': request.index}}


def joined(request, user, db):
    """The parts of an upload, in order, as one file; they are deleted as they are read."""
    import base64
    from app.knowledge.db_models import KnowledgeItemModel as Item
    rows = {r.key: r for r in db.query(Item).filter(Item.user_id == user.id, Item.knowledge_type == PART_KIND,
                                                       Item.key.like(request.upload + ':%')).all()}
    keys = [f'{request.upload}:{i}' for i in range(request.parts)]
    if any(key not in rows for key in keys):
        raise HTTPException(422, 'Part of the file did not arrive. Upload it again.')
    data = b''.join(base64.b64decode(rows[key].value['content'], validate=True) for key in keys)
    for row in rows.values():
        db.delete(row)
    db.commit()
    return data


def uploaded(request, user=None, db=None):
    """The file's bytes: base64 decoded or joined from its parts, and unzipped when the browser compressed it, never past 10 MB."""
    import base64
    import zlib
    data = joined(request, user, db) if request.upload else base64.b64decode(request.content, validate=True)
    if len(data) > MAX_DOCUMENT + 1_000_000:
        raise HTTPException(422, 'The file is larger than 10 MB. Upload only the API sections.')
    if request.encoding == 'gzip':
        unzip = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            data = unzip.decompress(data, MAX_DOCUMENT + 1)
        except zlib.error as exc:
            raise HTTPException(422, 'The file did not arrive intact. Upload it again.') from exc
        if len(data) > MAX_DOCUMENT or unzip.unconsumed_tail or not unzip.eof:
            raise HTTPException(422, 'The file is larger than 10 MB. Upload only the API sections.')
    return data


@traced('app.services.onboarding.read_document', level=10)
def read_document(request, user, db):
    import binascii
    try:
        data = uploaded(request, user, db)
        result = parse_document(re.split(r'[\\/]', request.filename)[-1], data)
    except HTTPException:
        raise
    except binascii.Error as exc:
        raise HTTPException(422, 'The file did not arrive intact. Upload it again.') from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        exception_event('app.services.onboarding.read_document', exc, handled=True)
        raise HTTPException(422, 'This document could not be read. Save it again, or upload it in another format.') from exc
    available = presets.all_presets(user, db)
    plan = document_plan.build(result, available)
    attach_plan(result, plan)
    found = len(result['operations'])
    activity.step('document.read', f"Read the document: {found} API{'' if found == 1 else 's'} found, {len(plan['operations'])} planned, "
                  f"{len(plan['skipped'])} skipped, {sum(r['blocking'] for r in plan['review'])} questions that need an answer")
    return {'success': True, 'data': result}


def attach_plan(result, plan):
    """Each operation gets its part of the plan. The document's own text is not sent back: it can hold secrets."""
    planned = {op['name']: op for op in plan['operations']}
    skipped = {op['name']: op for op in plan['skipped']}
    for item in result['operations']:
        mine = planned.pop(item['name'], None)
        item['plan'] = {'category': mine['category'], 'evidence': mine['evidence'], 'authentication': mine['authentication'],
                        'encryption': mine['encryption'], 'request_plan': mine['request_plan'], 'response_plan': mine['response_plan']} if mine else None
        item['skipped'] = None if mine else skipped.pop(item['name'], None)
        item['review'] = [r for r in plan['review'] if r['operation'] == item['name']]
        item['preset'] = mine['preset'] if mine else None
        item.pop('text', None)
        # Samples travel to the browser and into test inputs: their passwords, tokens, keys and PINs do not.
        for side in ('request', 'response', 'errorResponse'):
            if item.get(side):
                item[side]['payload'] = document_plan.redact(item[side]['payload'])
    result.pop('text', None)
    result['plan'] = plan


@traced('app.services.onboarding.plan_document', level=10)
def plan_document(request, user, db):
    """The plan alone, in the prompt's format. With `plan`, a plan written elsewhere is put through the prompt's final check."""
    try:
        result = parse_document(re.split(r'[\\/]', request.filename)[-1], uploaded(request, user, db))
    except ValueError as exc:
        raise HTTPException(422, str(exc) or 'The file did not arrive intact. Upload it again.') from exc
    available = presets.all_presets(user, db)
    if request.plan is not None:
        plan, notes = document_plan.check(request.plan, result['text'], available)
    else:
        plan, notes = document_plan.build(result, available), []
    data = {'plan': plan, 'notes': notes}
    if request.include_prompt:
        data['prompt'] = document_plan.prompt(available, result['text'])
    return {'success': True, 'data': data}


def fields_of(payload, fmt):
    return {path_name(path): value for path, value in leaves(normalize(payload, fmt))}


def put(payload, path, value):
    """Place a partner's sample value in our sample, keeping our field's own type."""
    node, parts = payload, path.split('.')
    try:
        for part in parts[:-1]:
            node = node[int(part)] if isinstance(node, list) else node[part]
        key = int(parts[-1]) if isinstance(node, list) else parts[-1]
        old = node[key]
    except (KeyError, IndexError, ValueError, TypeError):
        return
    if isinstance(old, bool):
        value = str(value).lower() == 'true'
    elif isinstance(old, (int, float)):
        if not re.fullmatch(r'-?\d{1,15}(\.\d+)?', str(value)):
            return
        value = float(value) if '.' in str(value) else int(value)
    elif value is not None:
        value = str(value).lower() if isinstance(value, bool) else str(value)
    if value not in ('', None):
        node[key] = value


def rules_for(rows, fields, sample):
    """Turn the partner's field table into checks on our mapped fields."""
    described = {f.path: f for f in fields if f.path}
    rules, skipped = {}, []
    def add(source, kind, value, message, tighter=None):
        existing = rules.get((source, kind))
        if existing and tighter and value is not None:
            value = tighter(value, existing['value'])
        rules[(source, kind)] = {'field': source, 'type': kind, **({'value': value} if value is not None else {}),
                                 'message': message, 'on_failure': 'stop'}
    for row in rows:
        field, source = described.get(row['target_field']), row['source_field']
        if not field or not source or source.startswith('='):
            continue
        if source.startswith('@'):
            if field.required or field.max_length:
                skipped.append(field.name)
            continue
        name = field.name or row['target_field']
        optional = not field.required
        if field.required:
            add(source, 'required', None, f'{name} is required by the partner')
        # A check also rejects a missing value, so limits on optional fields would make them mandatory.
        if optional and any(v is not None for v in (field.length, field.min_length, field.max_length, field.enum, field.min, field.max)):
            skipped.append(name)
            continue
        if optional:
            continue
        if field.length:
            add(source, 'length', field.length, f'{name} must be {field.length} characters')
        if field.min_length and field.min_length > 1:
            add(source, 'min_length', field.min_length, f'{name} must be at least {field.min_length} characters', max)
        if field.max_length:
            add(source, 'max_length', field.max_length, f'{name} must be at most {field.max_length} characters', min)
        if field.enum:
            add(source, 'enum', ','.join(field.enum), f'{name} must be one of {", ".join(field.enum)}')
        if field.min is not None:
            add(source, 'min', field.min, f'{name} must be at least {field.min:g}', max)
        if field.max is not None:
            add(source, 'max', field.max, f'{name} must be at most {field.max:g}', min)
        if field.type == 'number' and not isinstance(sample.get(source), (int, float)):
            add(source, 'type', 'number', f'{name} must be a number')
    return list(rules.values()), skipped


def blank_when_missing(rows, skip=()):
    """A missing optional field must give a blank value, not a failed transformation."""
    return [{'field': row['source_field'], 'type': 'required', 'on_failure': 'fallback', 'fallback_value': ''}
            for row in rows if row['source_field'] and row['source_field'][0] not in '@=' and row['source_field'] not in skip]


def label(path):
    return re.sub(r'\{[^}]*\}', '', path).split('.')[-1]


def status_condition(success, failure, preset, controlled):
    """Map the partner's result code to our own status values."""
    status = preset.get('status')
    if not status or not status.get('field') or status['field'] in controlled:
        return None, ''
    good = fields_of(success.payload, success.format)
    bad = fields_of(failure.payload, failure.format) if failure else {}
    options = [(STATUS_NAMES.index(canonical(path.split('.')[-1])), path) for path in good
               if canonical(path.split('.')[-1]) in STATUS_NAMES and good[path] not in (None, '')]
    # A value that differs between the success and failure samples is the real indicator.
    differs = [o for o in options if o[1] in bad and bad[o[1]] != good[o[1]]]
    options = sorted(differs or options)
    if not options:
        return None, 'No result code was found in the partner response, so our status is not set automatically.'
    path = options[0][1]
    value = good[path]
    text = str(value).lower() if isinstance(value, bool) else str(value)
    condition = {'target': status['field'], 'branches': [{'field': path, 'operator': 'eq', 'value': text, 'then': status['success']}],
                 'else': status['failure']}
    note = '' if differs else f'“{label(path)} = {text}” is treated as success. The document has no failed example to confirm it.'
    return condition, note


def run_tests(data, context, source, failure, preset, user, db):
    """Our sample first, then inputs that try each rule. Stops when the renderer is unreachable."""
    results = []
    def run(name, payload, rejection=False):
        outcome = transformations.test_template(TransformationTestRequest(
            template=data['template'], input_payload=payload, source_format=context.source.format,
            target_format=context.target.format, direction=context.direction), user, db)['data']
        stopped = outcome['stage'] == 'runtime' and any(
            outcome['error'].startswith(r.get('message') or '\0') for r in data['validations'])
        results.append({'name': name, 'input': payload, 'result': outcome, 'expected': 'reject' if rejection else 'render',
                        'ok': stopped if rejection else outcome['passed']})
    try:
        run('Your example', source)
        if results[0]['ok'] and failure:
            run('Partner failure', failure.payload)
            status = preset.get('status') or {}
            if results[-1]['ok'] and status.get('field') and any(c['target'] == status['field'] for c in data['conditions']):
                results[-1]['ok'] = fields_of(results[-1]['result']['output'], context.target.format).get(status['field']) in (status['failure'], str(status['failure']))
        if results[0]['ok'] and isinstance(source, dict):
            seen = set()
            for rule in data['validations']:
                if rule['type'] != 'required' or rule.get('on_failure') == 'fallback' or rule['field'] in seen or len(results) >= MAX_TESTS - 1:
                    continue
                seen.add(rule['field'])
                broken = json.loads(json.dumps(source))
                node, parts = broken, rule['field'].split('.')
                try:
                    for part in parts[:-1]:
                        node = node[int(part)] if isinstance(node, list) else node[part]
                    node[int(parts[-1]) if isinstance(node, list) else parts[-1]] = ''
                except (KeyError, IndexError, ValueError, TypeError):
                    continue
                run(f'{rule["field"]} is empty', broken, rejection=True)
        if results[0]['ok'] and data.get('collections'):
            xml = context.source.format == 'XML'
            extra = [] if xml else generate_payload(data['template'], 'JSON', context.direction)['input_scenarios']
            for item in extra:
                if 'empty' in item['name'] or 'multiple items' in item['name']:
                    path = item['name'].split(':')[0].replace('body.request.', '').replace('body.', '')
                    changed = json.loads(json.dumps(source))
                    node, parts = changed, path.split('.')
                    for part in parts[:-1]:
                        node = node[part]
                    if not isinstance(node.get(parts[-1]), list):
                        continue
                    node[parts[-1]] = [] if 'empty' in item['name'] else node[parts[-1]] * 2
                    if len(results) < MAX_TESTS:
                        run(f'{path}: {"empty list" if "empty" in item["name"] else "several items"}', changed)
    except HTTPException as exc:
        return results, str(exc.detail)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        exception_event('app.services.onboarding.run_tests', exc, handled=True)
    return results, ''


def planned(direction, side, preset, context):
    """What the document plan fixes for one side: mappings (unmapped fields stay empty), rules and conditions. Nothing is guessed."""
    mappings = {**side['mappings'], **{name: '' for name in side['unmapped']}}
    changes = {'mappings': mappings, 'use_learned': False}
    if direction == 'REQUEST':
        rules = [{'field': r['field'], 'type': r['type'], **({'value': r['value']} if r['value'] is not None else {}),
                  'message': f"{r['field']}: {r['evidence']}"[:200], 'on_failure': 'stop'} for r in side['rules']]
        needed = {r['field'] for r in rules}
        rules += [{'field': f, 'type': 'required', 'on_failure': 'fallback', 'fallback_value': ''} for f in side['optional'] if f not in needed]
        changes['validations'] = rules
    else:
        changes['conditions'] = [{k: c[k] for k in ('target', 'branches', 'else')} for c in side['conditions']]
        lists = {s for s in side['mappings'].values() if re.search(r'\.\d+(\.|$)', s)}
        changes['validations'] = [{'field': s, 'type': 'required', 'on_failure': 'fallback', 'fallback_value': ''}
                                  for s in side['mappings'].values() if s and s[0] not in '@=' and s not in lists]
    return context.model_copy(update=changes)


def build(direction, ours, partner, preset, failure, request, user, db):
    sent = direction == 'REQUEST'
    fmt = 'XML' if isinstance(ours, str) else 'JSON'
    source, target = ((fmt, ours), (partner.format, partner.payload)) if sent else ((partner.format, partner.payload), (fmt, ours))
    context = TransformationChatRequest(direction=direction, use_learned=request.use_learned,
        source={'format': source[0], 'payload': source[1]}, target={'format': target[0], 'payload': target[1]})
    side = (request.plan or {}).get('request_plan' if sent else 'response_plan')
    if side:
        return finish_build(direction, planned(direction, side, preset, context), partner, failure, preset, request, user, db, [])
    first, notes = transformations.preview(context, user, db), []
    changes = {}
    payload = context.source.payload
    if sent:
        if fmt == 'JSON':
            # Realistic input: the partner's own sample values, in our fields.
            wanted = fields_of(partner.payload, partner.format)
            payload = json.loads(json.dumps(payload))
            for row in first['mappings']:
                if row['source_field'] and not row['source_field'].startswith(('@', '=', 'header')):
                    put(payload, row['source_field'], wanted.get(row['target_field']))
        rules, skipped = rules_for(first['mappings'], partner.fields, fields_of(payload, fmt))
        optional = {f.path for f in partner.fields if f.path and f.required is False}
        needed = {r['field'] for r in rules}
        changes['validations'] = rules + blank_when_missing([r for r in first['mappings'] if r['target_field'] in optional], needed)
        if skipped:
            notes.append('Limits on optional or calculated fields are not checked, because a check would make them mandatory: ' + ', '.join(dict.fromkeys(skipped)) + '.')
    else:
        condition, note = status_condition(partner, failure, preset, {c['target'] for c in first['conditions']})
        if condition:
            changes['conditions'] = [condition]
        if note:
            notes.append(note)
        # Declined payments usually leave out receipts, names and balances.
        inside_lists = {r['source_field'] for r in first['mappings'] if re.search(r'\.\d+(\.|$)', r['source_field'])}
        changes['validations'] = blank_when_missing(first['mappings'], inside_lists)
    context = context.model_copy(update={**changes, 'source': context.source.model_copy(update={'payload': payload})})
    return finish_build(direction, context, partner, failure, preset, request, user, db, notes)


def finish_build(direction, context, partner, failure, preset, request, user, db, notes):
    sent = direction == 'REQUEST'
    if sent and context.source.format == 'JSON' and context.mappings:
        # Realistic input: the partner's own sample values, in our fields.
        wanted = fields_of(partner.payload, partner.format)
        payload = json.loads(json.dumps(context.source.payload))
        for target, source in context.mappings.items():
            if source and not source.startswith(('@', '=', 'header')):
                put(payload, source, wanted.get(target))
        context = context.model_copy(update={'source': context.source.model_copy(update={'payload': payload})})
    payload = context.source.payload
    data = transformations.transformation_chat(context, user, db)['data']
    data['warnings'] += notes
    tests, problem = run_tests(data, context, payload, failure, preset, user, db) if request.run_tests else ([], '')
    activity.step('onboard.tested', f"{direction.capitalize()} side: {sum(t['ok'] for t in tests)} of {len(tests)} tests behaved as expected" + (', then the renderer failed' if problem else ''),
                  error=activity.reason(problem) if problem else None)
    data.pop('request', None)
    data.pop('runtime_input', None)
    return {'direction': direction, 'source': payload, 'target': context.target.payload, 'source_format': context.source.format,
            'target_format': context.target.format, 'result': data, 'tests': tests, 'test_problem': problem}


@traced('app.services.onboarding.onboard', level=10)
def onboard(request: OnboardRequest, user, db):
    preset = presets.all_presets(user, db).get(request.preset)
    if preset is None:
        raise HTTPException(404, 'This standard API no longer exists. Choose another one.')
    if request.request is None and request.response is None:
        raise HTTPException(422, 'Send the partner request, the partner response, or both.')
    results, problems = {}, {}
    for side, direction in (('request', 'REQUEST'), ('response', 'RESPONSE')):
        partner = getattr(request, side)
        if partner is None:
            continue
        try:
            if partner.format == 'XML':
                xml_root(partner.payload)
            results[side] = build(direction, presets.copy_of(preset, side), partner, preset,
                                  request.errorResponse if side == 'response' else None, request, user, db)
        except HTTPException as exc:
            problems[side] = str(exc.detail)
        except (ValueError, TypeError, KeyError, etree.XMLSyntaxError) as exc:
            problems[side] = str(exc) or 'This payload could not be transformed.'
    return {'success': True, 'data': {'preset': {'id': preset['id'], 'name': preset['name'], 'custom': preset['custom']},
                                      **results, 'problems': problems}}
