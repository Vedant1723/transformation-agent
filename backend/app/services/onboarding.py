"""From a partner's samples and field rules to tested transformations, in one call."""
import json
import re
import threading
from contextlib import contextmanager
from fastapi import HTTPException
from lxml import etree
from app.core import activity
from app.core.observability import exception_event, traced
from app.schemas.onboarding import FieldRule, OnboardRequest, PartnerSide
from app.schemas.transformations import TransformationChatRequest, TransformationTestRequest
from app.services import address_work, answer_form, document_choices, own_format, presets, readings, transformations, uploads
from app.transformations import billing_terms, business_conditions, condition_ideas, document_codes, document_formats, document_plan, document_sequence, iso20022, matching, outcome_rules, places, reply_outcome, request_gaps, roles, semantic, structure, understanding, value_meanings
from app.transformations.address_template import PREFIX
from app.transformations.document_parser import STATUS_NAMES, canonical, parse_document
from app.transformations.payload_generator import generate_payload
from app.transformations.template_outline import outline
from app.transformations.template_reader import Unreadable
from app.transformations.workbench import leaves, normalize, path_name, placed_in, xml_root

MAX_TESTS = 8
LARGE = 1_000_000  # Bytes. Reading such a document can take many seconds and much memory, so these take turns.
BUSY = 'Several large documents are being read right now. Try again in a minute.'
turns = threading.BoundedSemaphore(1)
line = threading.BoundedSemaphore(5)  # Who waits keeps a thread of the server from others, so only a few may.


@contextmanager
def turn(size, patience=15):
    """One large document at a time, so that the small ones, and everything else, stay quick meanwhile.
    The page asks again after a 429, and the parts of its document are still here then."""
    if size <= LARGE:
        yield
        return
    if not line.acquire(blocking=False):
        raise HTTPException(429, BUSY)
    try:
        mine = turns.acquire(timeout=patience)
    finally:
        line.release()
    if not mine:
        raise HTTPException(429, BUSY)
    try:
        yield
    finally:
        turns.release()


@contextmanager
def turn_of(job, size):
    """The same for a document that is read in the background: it waits, and says that it does."""
    if size <= LARGE:
        yield
        return
    while not turns.acquire(timeout=1):
        job.is_at('waiting')
    try:
        yield
    finally:
        turns.release()


def parsed(request, user, db, job=None):
    """The document as operations. Once it is read, whatever came of it, nothing of the file is left behind.

    job: it is read in the background, where it can wait for its turn as long as it takes."""
    waits = False
    try:
        data = uploads.received(request, user, db)
        db.rollback()  # Reading takes a while. Nobody needs a connection of the database meanwhile, and there are only a few.
        with turn(len(data)) if job is None else turn_of(job, len(data)):
            try:
                return parse_document(re.split(r'[\\/]', request.filename)[-1], data)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            except Exception as exc:
                exception_event('app.services.onboarding.read_document', exc, handled=True)
                raise HTTPException(422, 'This document could not be read. Save it again, or upload it in another format.') from exc
    except HTTPException as exc:
        waits = exc.status_code == 429
        raise
    finally:
        if not waits:
            uploads.discard(request, user, db)


OUTCOME = {'status': 'SUCCESS', 'message': 'Success'}


def outcome_of(item, preset, mine, user, db):
    """How the answer of one API says whether it worked: {field, success, pending, message, evidence, check}, or None when nothing in it does.

    What the template will do, read the same way, and also for an API that none of ours fits. present: the field only has to have a value. Everything else is a failure."""
    record = item.get('response')
    if not record or isinstance(record['payload'], list):
        return None
    status = {'field': 'status', 'success': 'SUCCESS', 'failure': 'FAILED', 'pending': 'PENDING'}
    side = lambda one: PartnerSide(**{key: value for key, value in one.items() if key in PartnerSide.model_fields}) if one and not isinstance(one['payload'], list) else None
    try:
        partner, failure = side(record), side(item.get('errorResponse'))
        failure = failure if failure and failure.format == partner.format else None
        # Our own status is asked for by its name, so that the plan of the document counts.
        ours = (((preset or {}).get('status') or {}).get('field'))
        plan = {**mine, 'response_plan': {**(mine.get('response_plan') or {}), 'mappings': {}, 'conditions': [{**one, 'target': 'status'} for one in (mine.get('response_plan') or {}).get('conditions') or [] if one['target'] == ours]}} if mine else None
        asked = OnboardRequest(preset=(preset or {}).get('id') or 'ProcessTxn', request=side(item.get('request')), response=partner, errorResponse=failure, plan=plan, use_learned=False, run_tests=False)
        conditions, rows, reasons, look = build('RESPONSE', dict(OUTCOME), partner, {'id': (preset or {}).get('id') or '', 'name': '', 'custom': False, 'status': status}, failure, asked, user, db, decide=True)
    except (HTTPException, ValueError, TypeError, KeyError, etree.XMLSyntaxError) as exc:
        exception_event('app.services.onboarding.outcome_of', exc, handled=True)
        return None
    rule = next((one for one in conditions if one['target'] == 'status'), None)
    if not rule:
        return None
    values = lambda then: [str(v) for branch in rule['branches'] if branch['then'] == then and branch['operator'] in ('eq', 'in') for v in (branch['value'] if isinstance(branch['value'], list) else [branch['value']])]
    first, good = rule['branches'][0], fields_of(partner.payload, partner.format)
    guess = reply_outcome.is_guess(rule, good, understanding.explained([f.model_dump() for f in partner.fields]).get(first['field']))
    text = next((one for one in conditions if one['target'] == 'message'), None)
    message = next((branch['from'] for branch in (text or {}).get('branches') or [] if branch.get('from')), '') or rows['message'].get('source_field') or ''
    return {'field': first['field'], 'success': [] if guess else values('SUCCESS'), 'pending': values('PENDING'), 'present': first['operator'] in ('ne', 'exists'), 'message': '' if message[:1] in '=@' else message,
            'evidence': reasons.get('status') or '', 'check': 'status' in look}


@traced('app.services.onboarding.read_document', level=10)
def read_document(request, user, db, job=None):
    if request.background and job is None:
        if request.upload:
            uploads.complete(request, user, db)  # What did not arrive is said at once.
        return readings.start(request.upload, lambda who, own, job: read_document(request, who, own, job), user, db)
    result = parsed(request, user, db, job)
    if job:
        job.is_at('sorting', always=True)
    everything, learned = presets.all_presets(user, db), document_choices.learned(result['operations'], user, db)
    available = {key: answer_form.plain(one) for key, one in everything.items()}
    db.rollback()
    plan = document_plan.build(result, available, learned)
    planned = {op['name']: op for op in plan['operations']}
    answer_form.name_questions(plan, everything)
    decided = {item['id']: outcome_of(item, available.get((planned.get(item['name']) or {}).get('preset')), planned.get(item['name']), user, db) for item in result['operations']}
    from app.transformations import document_facts
    asked = document_facts.read(result, {name: one['preset'] for name, one in planned.items() if one.get('preset')})
    attach_plan(result, plan)
    result['questions'] = asked
    for item in result['operations']:
        item['outcome'] = decided[item['id']]
    found = len(result['operations'])
    activity.step('document.read', f"Read the document: {found} API{'' if found == 1 else 's'} found, {len(plan['operations'])} planned, "
                  f"{len(plan['skipped'])} skipped, {sum(r['blocking'] for r in plan['review'])} questions that need an answer")
    return {'success': True, 'data': result}


def attach_plan(result, plan):
    """Each operation gets its part of the plan. The document's own text is not sent back: it can hold secrets."""
    planned = {op['name']: op for op in plan['operations']}
    skipped = {op['name']: op for op in plan['skipped']}
    country = places.country_of(result.get('text'))
    for item in result['operations']:
        mine = planned.pop(item['name'], None)
        item['plan'] = {'category': mine['category'], 'evidence': mine['evidence'], 'basis': mine['basis'], 'authentication': mine['authentication'],
                        'encryption': mine['encryption'], 'request_plan': mine['request_plan'], 'response_plan': mine['response_plan'],
                        'about': {'name': item['name'], 'country': country, 'partner': result.get('partner') or '', **{key: mine[key] for key in ('looked_up', 'given') if mine.get(key)}}} if mine else None
        if mine and (sequence := document_sequence.said(item.get('text') or [])):
            item['plan']['sequence'] = sequence
        item['skipped'] = None if mine else skipped.pop(item['name'], None)
        item['review'] = [r for r in plan['review'] if r['operation'] == item['name']]
        item['preset'] = mine['preset'] if mine else None
        if mine and not mine['preset']:
            # Clear what it does, but none of our APIs does that, a reversal for example. That is nothing to ask the partner.
            item['skipped'] = {'name': item['name'], 'category': 'OTHER', 'reason': 'None of our standard APIs does this.', 'evidence': mine['evidence'], 'suggestion': None}
            item['review'] = [r for r in item['review'] if r['field'] or not r['question'].startswith('No standard API')]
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
    result = parsed(request, user, db)
    available = {key: answer_form.plain(one) for key, one in presets.all_presets(user, db).items()}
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


def alone(payload, fmt):
    """The fields that an answer has once, and not in each item of a list."""
    whole = normalize(payload, fmt)
    lists = structure.collections(whole, fmt == 'XML')
    return {path_name(path): value for path, value in leaves(whole) if not any(path[:len(one)] == one for one in lists)}


def with_values(payload, fmt, values):
    """A copy of a sample with these values, {path: value}, also in fields that it does not have yet."""
    if not values:
        return payload
    if fmt == 'XML':
        root = xml_root(payload)
        for path, value in values.items():
            placed_in(root, path, value)
        return etree.tostring(root, encoding='unicode')
    changed = json.loads(json.dumps(payload))
    for path, value in values.items():
        node = changed
        for part, after in zip(path[:-1], path[1:]):
            fresh = [] if str(after).isdigit() else {}
            if isinstance(node, list):
                part = int(part)  # A path that was a name before has “0” in it.
                if part >= len(node):
                    node.append(fresh)
                node = node[part]
            else:
                if node.get(part) is None:
                    node[part] = fresh
                node = node[part]
        if isinstance(node, list) and int(path[-1]) >= len(node):
            node.append(value)
        else:
            node[int(path[-1]) if isinstance(node, list) else path[-1]] = value
    return changed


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
    """Turn the partner's field table into checks on our mapped fields. A value that is converted has another length and form when it leaves, so only its presence is checked."""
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
        if row.get('format') and row['format'] != 'none':
            continue
        # A check also rejects a missing value, so limits on optional fields would make them mandatory.
        if optional and any(v is not None for v in (field.length, field.min_length, field.max_length, field.enum, field.min, field.max)):
            skipped.append(name)
            continue
        if optional:
            continue
        if _is_phone(source):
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
            # Our request can hold a number as a text, "7781", and that is fine for the partner.
            add(source, 'regex', r'[+-]?\d+(\.\d+)?', f'{name} must be a number')
    return list(rules.values()), skipped


CHECKS = {'required': '{} is required by the partner', 'length': '{} must be {} characters', 'min_length': '{} must be at least {} characters', 'max_length': '{} must be at most {} characters',
          'enum': '{} must be one of {}', 'min': '{} must be at least {}', 'max': '{} must be at most {}'}


def _why_stopped(rule):
    """What a check says when it stops: the sentence of the document. A line of its field table is no sentence."""
    if ' | ' not in rule['evidence'] and rule['type'] != 'required':
        return f"{rule['field']}: {re.sub(r'^[^A-Za-z0-9_]+', '', rule['evidence'])}"[:200]
    value = rule.get('value')
    said = ', '.join(map(str, value)) if isinstance(value, list) else str(value).replace(',', ', ')
    return CHECKS.get(rule['type'], '{} is not what the partner takes').format(label(rule['field']), said)[:200]


def senses_of_values(partner, good, bad, made, senses, preset, taught):
    """{field: what its values mean} for the fields of an answer whose values the document explains, and failing that, the live templates. taught: template_outcomes.Taught."""
    found = {}
    about_things = preset['id'] in reply_outcome.ABOUT_THINGS
    for row in partner.fields:
        name = row.path
        if not name or name not in good or name in found or re.search(r'\.[1-9]\d*(?:\.|$)', name):
            continue
        shown = '' if name in made else good[name]
        if shown in ('', None) and row.example:
            shown = row.example
        values = row.values or (value_meanings.values_in(row.description, shown) if shown not in ('', None) else [])
        if not values or preset['id'] in reply_outcome.ABOUT_THINGS - {'CreateAccount'} and (senses.get(name) and senses[name].part == 'account state' or reply_outcome.is_state(name)):
            continue  # The state of a bill or an account is what was asked for, and says nothing about the call.
        sense = outcome_rules.sensed(name, values, shown, preset['id'] == 'CreateAccount', taught)
        sense = sense or (outcome_rules.taken_on(name, values, shown) if preset['id'] == 'ProcessTxn' else None)
        if sense:
            found[name] = sense
    if not found and taught:
        # The document does not say it. Partners that are live already, with a field of this name and this value, may.
        for name, value in good.items():
            if name in made or value in ('', None) or about_things and reply_outcome.is_state(name) or re.search(r'\.[1-9]\d*(?:\.|$)', name):
                continue
            values, partners = taught.values(name, value)
            if values and (sense := outcome_rules.from_live(name, values, partners)):
                found[name] = sense
    return found


def blank_when_missing(rows, skip=()):
    """A missing optional field must give a blank value, not a failed transformation."""
    return [{'field': row['source_field'], 'type': 'required', 'on_failure': 'fallback', 'fallback_value': ''}
            for row in rows if row['source_field'] and row['source_field'][0] not in '@=' and row['source_field'] not in skip]


def label(path):
    return re.sub(r'\{[^}]*\}', '', path).split('.')[-1]


def result_fields(values):
    """The fields of an answer that may say how it went, the likeliest first. values: {field: value}, without what stands in lists."""
    named = lambda path: 'responsecode' if path == '39' else canonical(path.split('.')[-1])  # ISO 8583 has a number for it.
    options = [(STATUS_NAMES.index(named(path)), path) for path in values if named(path) in STATUS_NAMES]
    if not options:
        # A name of its own, such as TrxStsCode, when it is the only one that speaks of a result: a code before a state.
        other = [path for path in values if matching.speaks_of_outcome((label(path),))]
        codes = [path for path in other if 'code' in matching.words(label(path))]
        options = [(len(STATUS_NAMES), path) for path in (codes if len(codes) == 1 else other if len(other) == 1 else [])]
    return [path for _, path in sorted(options)]


def status_condition(success, failure, preset, controlled, made=()):
    """Map the partner's result code to our own status values. made: the fields whose value in the sample is nobody's."""
    status = preset.get('status')
    if not status or not status.get('field') or status['field'] in controlled:
        return None, ''
    good = alone(success.payload, success.format)  # The code of an item of a list is not the result of the call.
    bad = alone(failure.payload, failure.format) if failure else {}
    options = result_fields({path: value for path, value in good.items() if value not in (None, '') and path not in made})
    # A value that differs between the success and failure samples is the real indicator.
    differs = [path for path in options if path in bad and bad[path] != good[path]]
    options = differs or options
    if not options:
        return None, 'No result code was found in the partner response, so our status is not set automatically.'
    path = options[0]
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


def _is_phone(field):
    """Our phone numbers come with and without the country code, so their length says nothing about whether they are right."""
    return roles.role(tuple(field.split('.')), '')[0] == 'phone'


def quoted(side, rows):
    """The checks that the document plan has for a request, each with the words of the document, and blanks for what may be missing. rows: the mapping as it is now."""
    filling, converted, planned = {}, set(), {}
    for name, source in (side.get('mappings') or {}).items():
        planned.setdefault(source, []).append(name)
        if (rows.get(name) or {}).get('source_field') == source:
            filling.setdefault(source, []).append(name)
            if (rows[name].get('format') or 'none') != 'none':
                converted.add(name)
    # A field that something else fills now, and a value that is converted on its way, are not checked with the plan's limits.
    def holds(rule):
        still = filling.get(rule['field'], [])
        # One field of ours can fill two of the partner's. The line of the document says which of them a rule is about.
        about = [name for name in planned.get(rule['field'], []) if re.search(rf'(?<![\w.]){re.escape(label(name))}(?!\w)', rule['evidence'])]
        still = [name for name in still if not about or name in about]
        return bool(still) and (rule['type'] == 'required' or not all(name in converted for name in still))
    rules = [{'field': r['field'], 'type': r['type'], **({'value': r['value']} if r['value'] is not None else {}),
              'message': _why_stopped(r), 'on_failure': 'stop'} for r in side.get('rules') or [] if holds(r) and not ('length' in r['type'] and _is_phone(r['field']))]
    # One field of ours that fills two of the partner's is asked for once.
    rules = [rule for i, rule in enumerate(rules) if rule['type'] != 'required' or not any(one['field'] == rule['field'] and one['type'] == 'required' for one in rules[:i])]
    needed = {r['field'] for r in rules}
    return rules, [{'field': f, 'type': 'required', 'on_failure': 'fallback', 'fallback_value': ''} for f in side.get('optional') or [] if f not in needed and f in filling]


def build(direction, ours, partner, preset, failure, request, user, db, beside=({}, {}), decide=False, entered=False):
    """One side. What the document plan is sure of stays as it is; what the document leaves open is matched like any other sample, and
    marked to be looked at where that is not certain. beside: headers and additional properties that come with our request.
    entered: a person wrote our sample, so nothing is added to it.
    decide: only say what decides, as (conditions, {our field: mapping row}, reasons, the fields to look at), and write no template."""
    from app.services import field_learning, field_lessons, live_templates, template_work
    sent, added, lists = direction == 'REQUEST', [], []
    space = semantic.space_of(field_learning.current_model(user.id, db) if request.use_learned else None)
    fmt = 'XML' if isinstance(ours, str) else 'JSON'
    told = [f.model_dump() for f in partner.fields]
    about = {**((request.plan or {}).get('about') or {})}
    country = request.country or about.get('country') or places.country_of(json.dumps(partner.payload, ensure_ascii=False) if not isinstance(partner.payload, str) else partner.payload)
    reads = field_lessons.reader_for(user, db) if request.use_learned else None
    if sent:
        values = fields_of(partner.payload, partner.format)
        made = document_codes.made_up(values, told, partner.built)
        senses = understanding.read(told, values, made, by=reads)
    if sent and fmt == 'JSON':
        ours, added = template_work.with_bag(ours, partner.payload, partner.format, db)
        ours, lists = request_gaps.with_lists(ours, partner.payload, partner.format, senses)
    # What this person decided for the very same message comes before everything that a document says.
    formed = direction == 'RESPONSE' and fmt == 'JSON' and answer_form.of(ours)
    last = field_lessons.filled_before(direction, ours, fmt, partner, user, db) if request.use_learned and not formed else None
    keep = {*last['mappings'], *(rule['target'] for rule in last['conditions'])} if last else set()
    if last and last['lacking'] and sent:
        ours = json.loads(json.dumps(ours))
        for name, value in last['lacking'].items():
            request_gaps.add(ours, name, value)
    elif last and last['lacking']:
        partner = partner.model_copy(update={'payload': with_values(partner.payload, partner.format, {understanding.path_of(name): value for name, value in last['lacking'].items()})})
    source, target = ((fmt, ours), (partner.format, partner.payload)) if sent else ((partner.format, partner.payload), (fmt, ours))
    side = (request.plan or {}).get('request_plan' if sent else 'response_plan') or {}
    # Our answer has a form of its own. What the partner says is worked out with plain names, and put into that form at the end.
    whole_form, answer, standard_api = None if sent or fmt != 'JSON' else answer_form.of(ours), ours, preset
    direct = {}
    if whole_form:
        side, direct = answer_form.plain_plan(side, answer)
        preset = answer_form.plain({**preset, 'response': answer})
        ours = preset['response']
        source, target = source, (fmt, ours)
    said, conditions = dict(side.get('mappings') or {}), [{k: c[k] for k in ('target', 'branches', 'else')} for c in side.get('conditions') or []]
    if sent and fmt == 'JSON':
        # Where the document says that a field is something else than its name suggests, the document is followed.
        parts = {name: part for part, names in understanding.holders(ours).items() for name in names}
        said = {name: filled for name, filled in said.items() if not understanding.contradicts(senses.get(name), filled, parts)}
    if last:
        said = {**{name: filled for name, filled in said.items() if name not in keep}, **last['mappings']}
        conditions = [c for c in conditions if c['target'] not in keep] + last['conditions']
    described = {f.path: (f.description or '', f.type or '') for f in partner.fields if f.path}
    # Descriptions belong to the partner. Its rules below know more than the names alone, so what fields mean is asked last.
    context = TransformationChatRequest(direction=direction, use_learned=request.use_learned, use_meaning=False, mappings=said, conditions=conditions, headers=beside[0], additionalProperties=beside[1],
        descriptions={name: text for name, (text, _) in described.items() if text}, field_types={name: kind for name, (_, kind) in described.items() if kind},
        source={'format': source[0], 'payload': source[1]}, target={'format': target[0], 'payload': target[1]})
    first, notes = transformations.preview(context, user, db), []
    rows, changes, unsure, reasons = {r['target_field']: dict(r) for r in first['mappings']}, {}, set(), {}
    payload, ruled = context.source.payload, {c['target'] for c in first['conditions']}
    if sent:
        if fmt == 'JSON':
            limits = {f.path: (f.length or f.min_length or 0, f.length or f.max_length) for f in partner.fields if f.path and (f.length or f.max_length)}
            topic = f"{about.get('name') or ''}. {(request.plan or {}).get('evidence') or ''}"
            formats, turned, settled, asked = understanding.request(rows, senses, ours, values, preset['id'], topic, country, limits, keep, request.country or '')
            for one in turned:
                reasons[one['target']] = rows[one['target']]['reason']
            settled |= iso20022.fill(rows, values, {name for name, sense in senses.items() if sense.told}, understanding.holders(ours), {*said, *keep, *(one['target'] for one in turned)}, preset['id'] == 'TxnStatus')
            decided = {one['target'] for one in turned}
            ruled |= decided
            changes['conditions'] = [c for c in first['conditions'] if c['target'] not in decided] + turned
            payload, more = request_gaps.fill(rows, payload, partner.fields, values, preset['id'], {*said, *settled, *ruled}, made, asked, {name: understanding.ALIKE.get(sense.part, sense.part) for name, sense in senses.items() if sense.told and sense.chance >= (.5 if sense.part == 'something else' else understanding.READ)},
                meaning=lambda open_ones: semantic.fill({name: row for name, row in open_ones.items() if name not in settled and name not in ruled}, values, fields_of(context.source.payload, fmt), described, space, 'target'),
                looked_up=tuple(((request.plan or {}).get('about') or {}).get('looked_up') or ()),
                given=tuple(((request.plan or {}).get('about') or {}).get('given') or ()))
            added += more
            understanding.constants(rows, senses, values, {*said, *settled, *ruled})
            if preset['id'] == 'TxnStatus':
                iso20022.own_number(rows, values, keep)
            unknown = made | {name for name, value in values.items() if value in ('', None)}
            more, written, look = document_formats.conversions_for({name: row for name, row in rows.items() if name not in formats and name not in ruled and name not in keep}, {f.path: f.description or '' for f in partner.fields if f.path}, unknown, fields_of(payload, fmt))
            for name, why in written.items():
                rows[name].update(reason=why, format=more.get(name, ''), check=bool(rows[name].get('check')) or name in look)
            changes['formats'] = {**more, **formats, **(last['formats'] if last else {})}
            for name, form in formats.items():
                rows[name]['format'] = form
            # Our sample with the partner's own values, so that what comes out can be compared with the partner's sample.
            payload = template_work.realistic(payload, partner.payload, partner.format, [row for name, row in rows.items() if name not in ruled])
        rules, blanks = quoted(side, rows)
        known = {(r['field'], r['type']) for r in rules}
        more, skipped = rules_for([r for name, r in rows.items() if name not in said and name not in ruled], partner.fields, fields_of(payload, fmt))
        rules += [r for r in more if (r['field'], r['type']) not in known]
        optional = {f.path for f in partner.fields if f.path and f.required is False}
        needed = {r['field'] for r in rules}
        blanks = [r for r in blanks if r['field'] not in needed]
        changes['validations'] = rules + blanks + blank_when_missing([r for r in rows.values() if r['target_field'] in optional], needed | {r['field'] for r in blanks})
        if fmt == 'JSON':
            payload = fitting(payload, changes['validations'])
        if skipped and not side:
            notes.append('Limits on optional or calculated fields are not checked, because a check would make them mandatory: ' + ', '.join(dict.fromkeys(skipped)) + '.')
    else:
        status = (preset.get('status') or {}).get('field')
        documented = next((c for c in side.get('conditions') or [] if c['target'] == status), None)
        made = document_codes.made_up(fields_of(partner.payload, partner.format), told, partner.built)
        if failure is None and partner.format == 'XML' and iso20022.outcome(alone(partner.payload, partner.format)) and (refused := iso20022.failed(partner.payload)):
            failure = PartnerSide(format='XML', payload=refused)
            notes.append('The document shows no refused answer. ISO 20022 says how one looks, so the reason is taken from StsRsnInf then.')
        good, bad = alone(partner.payload, partner.format), alone(failure.payload, failure.format) if failure else {}
        first_of = lambda values: {name: value for name, value in values.items() if not re.search(r'\.[1-9]\d*(\.|$)', name)}
        whole, wrong = first_of(fields_of(partner.payload, partner.format)), first_of(fields_of(failure.payload, failure.format)) if failure else {}
        if status and preset['id'] not in reply_outcome.ABOUT_THINGS and not any(f.values and f.path in good for f in partner.fields):
            # {"results": [{"outcome": "OK", …}]}: how it went stands in the only item, because one payment is sent.
            told_in = next((f.path for f in partner.fields if f.values and f.path in whole and f.path not in good and outcome_rules.sensed(f.path, f.values, whole[f.path])), '')
            if told_in and (item := re.match(r'(.*\.0\.)', told_in)):
                good, bad = {**good, **{name: value for name, value in whole.items() if name.startswith(item[1])}}, {**bad, **{name: value for name, value in wrong.items() if name.startswith(item[1])}}
                notes.append(f'The partner answers with a list of results in {item[1][:-3]}. One payment is sent, so the first result counts.')
        # A field of the table that neither sample shows, such as the reason of a failure.
        missing = {f.name: '' for f in partner.fields if not f.path and f.name and f.description and f.type not in ('array', 'object') and re.fullmatch(r'[\w.]+', f.name) and f.name not in whole and f.name not in wrong} if partner.format == 'JSON' else {}
        lines = told + ([f.model_dump() for f in failure.fields] if failure else []) + [{**f.model_dump(), 'path': f.name} for f in partner.fields if not f.path]
        senses = understanding.read(lines, {**missing, **wrong, **whole}, made, 'response', reads)
        standard = iso20022.outcome(good)
        decided = understanding.outcome({name: sense for name, sense in senses.items() if name not in made or sense.text}, {name: '' if name in made else value for name, value in good.items()}, bad, preset)
        # What the values of its fields mean comes first: 1 = sold, 2 = the draw is being checked.
        meant = senses_of_values(partner, good, bad, made, senses, preset, live_templates.outcomes(db) if db is not None else None) if status else {}
        sense = outcome_rules.best(list(meant.values()), preset['id'], {name: one.text for name, one in senses.items()}, bad)
        if sense and preset['id'] == 'TxnStatus' and sense.state:
            # “status”: “success” beside “paymentState”: “WAITING”: the call worked, and the payment is another field of ours.
            others = {name: (tuple(name.split('.')), value) for name, value in good.items() if name != sense.name and name not in made}
            if matching.indicator(others) or documented and documented['branches'][0]['field'] != sense.name:
                sense = None
        if sense:
            decided = outcome_rules.rule(sense, status, preset['status']['success'], reply_outcome.pending_word(preset['status']), preset['status']['failure'], outcome_rules.flags(list(meant.values()), sense)), outcome_rules.why(sense, senses.get(sense.name))
        if decided and documented and not sense:
            # The plan quotes the line with the codes. It stays, unless the document has more good codes, or another field that says it better.
            mine, plan = decided[0]['branches'][0], documented['branches'][0]
            as_list = lambda one: {str(v) for v in one['value']} if isinstance(one.get('value'), list) else {str(one.get('value'))}
            decided = None if mine['field'] == plan['field'] and as_list(mine) <= as_list(plan) else decided
        only = next(iter(partner.payload)) if isinstance(partner.payload, dict) and len(partner.payload) == 1 and partner.format == 'JSON' else ''
        inside = next((name for name, value in whole.items() if name.startswith(f'{only}.0.') and value not in ('', None)), '') if only and isinstance(partner.payload[only], list) else ''
        if status and not decided and not documented and failure is None and preset['id'] == 'LookupDetails' and inside:
            # A list and nothing else. Something in it is all that it can say, and an error of the partner has none.
            good = {**good, inside: whole[inside]}
            unsure.add(status)
            decided = {'target': status, 'branches': [{'field': inside, 'operator': 'exists', 'then': preset['status']['success']}], 'else': preset['status']['failure']}, f'The answer is only the list {only}. With something in it, it worked'
        if decided:
            condition, note, documented = decided[0], '', {**decided[0], 'evidence': ''}
        else:
            condition, note = (documented, '') if documented else status_condition(partner, failure, preset, set(), made)
        asked = {canonical(label(name)): value for name, value in (fields_of(request.request.payload, request.request.format) if request.request and not isinstance(request.request.payload, list) else {}).items()}
        plain = lambda value: '' if value is None else str(value).strip().casefold()
        echoed = {name for name, value in good.items() if (was := asked.get(canonical(label(name)), False)) is not False and (plain(value) == plain(was) or '' in (plain(value), plain(was)))}
        # “Payment reference number” in an answer is the payment reference that was sent, whatever it is called there.
        sent_as = {about_it for f in (request.request.fields if request.request else []) if f.description and len(about_it := understanding.thing(f.description)) > 1}
        echoed |= {name for name, sense in senses.items() if name in good and sense.told and sense.part in ('reference', 'partner reference') and understanding.thing(sense.text) in sent_as}
        # “The value returned by Section 2.2” is the partner's own number, also when we send it back to ask about the payment.
        given = {canonical(label(f.path or f.name)) for f in [*(request.request.fields if request.request else []), *request.parameters] if billing_terms.from_before(f.description)}
        echoed -= {name for name in echoed if canonical(label(name)) in given and senses.get(name) and senses[name].part in ('reference', 'partner reference')}
        listed = understanding.explained(told)
        if standard and not sense and not (reply_outcome.successes(listed.get(standard[0])) or documented and document_codes.says_good(documented['evidence']) or decided and decided[0]['branches'][0]['field'] != standard[0]):
            # The document does not say what the codes mean, “e.g. ACSP” is no more than an example. The standard of the message does.
            name = standard[0]
            listed[name] = {**standard[1], **(listed.get(name) or {})}
            decided = {'target': status, 'branches': [{'field': name, 'operator': 'in', 'value': list(iso20022.SETTLED), 'then': preset['status']['success']}], 'else': preset['status']['failure']}, iso20022.said(name, str(good.get(name) or ''))[0]
        known = reply_outcome.Known(listed, echoed, made, bool(asked), states={standard[0]} if standard else set(), waits=tuple((documented or {}).get('waits') or ()), decided=decided and decided[0], sensed=meant)
        outcome = reply_outcome.settle(condition and {k: condition[k] for k in ('target', 'branches', 'else')}, fields_of(ours, fmt), good, bad, preset, known, {name: row['source_field'] for name, row in rows.items()})
        if status in outcome:
            # The samples show what the rule looks at. The field that only a failed answer has is one that the template has to know.
            samples = [partner, failure]
            for i, values in enumerate(reply_outcome.shown(outcome[status][1], preset['status'], good, bad, known)):
                paths = {path_name(path): path for one in (partner, failure) if one for path, _ in leaves(normalize(one.payload, one.format))}
                if values and samples[i]:
                    samples[i] = samples[i].model_copy(update={'payload': with_values(samples[i].payload, samples[i].format, {paths[name]: value for name, value in values.items()})})
            if set(alone(samples[0].payload, samples[0].format)) - set(good):
                notes.append(f"“{label(outcome[status][1]['branches'][0]['field'])}” is only in the failed answer of the document. It was added to the good one, because the template looks for it.")
            partner, failure = samples
            payload = partner.payload
        changes['conditions'] = [c for c in conditions if c['target'] not in outcome or c['target'] in keep]
        for name, (kind, value, certain) in outcome.items():
            if name == status and sense and sense.accepted:
                unsure.add(name)  # What we say about a payment that was only taken on is not in the contract.
            row = rows.get(name)
            if kind == 'rule' and name in said and name not in keep and name != status and said[name] in known.states | set(known.listed) and any(b['field'] == said[name] for b in value['branches']) and len(value['branches']) > 1:
                del said[name]  # Our field has words of its own for how a payment stands, and the codes of the partner are others.
            if row is None or name in said or name in keep or kind == 'text' and row['source_field'] and row['source_field'][0] not in '@=':
                continue
            if kind == 'field':
                echo = row['source_field'] in echoed and value not in echoed
                row.update(source_field=value, reason=reply_outcome.OWN if echo else matching.ALIKE, confidence=.9, check=not certain)
                continue
            main = outcome[status][1]
            asks = lambda one: [(b['field'], b['operator'], b.get('value')) for b in one['branches']]
            if name != status and set(matching.words(label(name))) & {'code', 'message', 'description', 'text'} and asks(value) == asks(main):
                reasons[name] = reply_outcome.WITH_STATUS  # Nobody has to look at it: when the condition of our status is changed, it goes along.
                theirs = understanding.error_code(good, bad, senses) if tuple(matching.words(label(name))) == ('code',) else ''
                if theirs and theirs != value['branches'][0]['field']:
                    value = {**value, 'branches': [{'field': theirs, 'operator': 'exists', 'from': theirs}, *value['branches']]}
                    reasons[name] = f'The code of the partner when it fails. {reply_outcome.WITH_STATUS} otherwise'
                if '202' in {str(b.get('then')) for b in value['branches']}:
                    unsure.add(name)
                    reasons[name] += '. Our example has a code for success only. 202 for a payment that is still going on is a proposal'
                changes['conditions'].append(value)
                ruled.add(name)
                continue
            reasons[name] = decided[1] if name == status and decided else f'The document says: “{cell_of(documented["evidence"])}”' if name == status and documented and certain else known.why if name == status and known.why else reply_outcome.doubt(value, good, known.listed.get(value['branches'][0]['field'])) if name == status else reply_outcome.FOLLOWS
            # Where the document has a word for "still going on", a person has to say what that means for a field of ours that only knows good and bad.
            waits = known.why and len(value['branches']) < 2 and reply_outcome.PENDING.search(known.why.split(': ', 1)[1])
            branch = value['branches'][0]
            going = reply_outcome.still_going(known.listed.get(branch['field']), {str(one) for one in (branch['value'] if isinstance(branch.get('value'), list) else [branch.get('value')])}) if name == status and preset['id'] == 'ProcessTxn' and len(value['branches']) < 2 else []
            going = going or (documented or {}).get('waits') or [] if name == status and preset['id'] == 'ProcessTxn' and len(value['branches']) < 2 else going
            if going:
                unsure.add(name)
                several = len(going) > 1
                reasons[name] += f". {' and '.join([', '.join(going[:-1][:4])] * several + going[-1:])} {'mean' if several else 'means'} that it is still going on. Here {'they count' if several else 'it counts'} as {value['else']}"
            if not (decided and name == status) and (waits or not (certain and (documented or known.why or str(main['branches'][0].get('value')).casefold() in ('00', '000', '0000', 'success', 'successful', 'approved') or main['branches'][0].get('value') == 'true' and reply_outcome.says_success(main['branches'][0]['field'])))):
                unsure.add(name)
            if standard and value['branches'][0]['field'] == standard[0] and (look := iso20022.said(standard[0], str(good.get(standard[0]) or '')))[1]:
                unsure.add(name)
                reasons[name] = look[0]
            elif standard and value['branches'][0]['field'] == standard[0] and not documented:
                unsure.discard(name)
                reasons[name] = look[0]
            if sense and name == status:
                unsure.discard(name) if outcome_rules.is_plain(sense) else unsure.add(name)
            changes['conditions'].append(value)
            ruled.add(name)
        ruled = {c['target'] for c in changes['conditions']}
        row = rows.get(status)
        if row and status not in ruled and status not in said and row['source_field'] and row['source_field'][0] not in '=@':
            # The partner's word is not one of ours: SUCCESS and FAILED are.
            row.update(source_field='', suggestions=[row['source_field']], reason=matching.NO_OUTCOME)
        waiting = [name for name, one in rows.items() if not one['source_field'] and name not in ruled and name not in said and not one.get('rule')]
        for name, (theirs, words_of_it) in reply_outcome.described(waiting, partner.fields, good, known).items():
            rows[name].update(source_field=theirs, reason=f'The document says: “{words_of_it.strip().rstrip(".")[:120]}”', confidence=.9, check=False)
            rows[name].pop('suggestions', None)
        speaks = result_fields(good)
        if row and status not in ruled and status not in said and speaks:
            row.update(source_field='', suggestions=speaks[:3], reason=f'The document does not say which value of “{label(speaks[0])}” means success')
        if note and not (outcome.get(status) and outcome[status][1] != condition):
            notes.append(note)
        # What the document says about each field, over what the names suggested.
        decides = next((c for c in changes['conditions'] if c['target'] == status), None)
        formats, more, spoken = understanding.answer(rows, {**missing, **whole}, wrong, senses, fields_of(ours, fmt), preset, known, decides, ruled, keep, about.get('partner') or '')
        for name, row in rows.items():
            if name not in ruled and name not in more and row.get('source_field') in missing and row['source_field'] not in wrong and not row.get('check') and 'reference' in name.lower():
                row.update(check=True, confidence=.8, reason=f"{row['reason']}. The example of the document does not have it")
        # A reply can leave out its text or its code. Then ours goes with the status, instead of being empty.
        for name, row in rows.items():
            called, source = tuple(matching.words(label(name))), str(row.get('source_field') or '')
            own = fields_of(ours, fmt).get(name)
            if called in (('message',), ('code',)) and decides and source and source[0] not in '=@' and name not in ruled | set(more) | set(formats) | keep and own not in ('', None):
                said_so = {'field': source, 'operator': 'exists', 'from': source}
                only = called == ('code',) and source == decides['branches'][0]['field']
                rule = {'target': name, 'branches': [said_so], 'else': matching.failure_of(own)} if only else understanding._with_status(name, own, [said_so], decides, preset)
                more[name] = rule, row['reason'], not row.get('check')
        for name in spoken - set(more):
            # What the partner writes comes before a text of ours that goes with the status.
            changes['conditions'] = [c for c in changes['conditions'] if c['target'] != name]
            ruled.discard(name)
            reasons.pop(name, None)
        for name, (rule, why, certain) in more.items():
            changes['conditions'] = [c for c in changes['conditions'] if c['target'] != name] + [rule]
            ruled.add(name)
            reasons[name] = why
            unsure.discard(name) if certain else unsure.add(name)
        needed = {one for rule in [*(rule for rule, _, _ in more.values()), *changes['conditions']] for one in business_conditions.fields(rule)} | {row['source_field'] for name, row in rows.items() if name not in ruled and row['source_field'] in missing}
        paths = {**{name: tuple(name.split('.')) for name in missing}, **{path_name(path): path for one in (failure, partner) if one for path, _ in leaves(normalize(one.payload, one.format))}}
        lacking = {paths[name]: '' for name in paths if name in needed and name not in fields_of(partner.payload, partner.format)}
        if lacking:
            # The template looks for what only a failed answer has, so the sample has to know it.
            partner = partner.model_copy(update={'payload': with_values(partner.payload, partner.format, lacking)})
            payload = partner.payload
        changes['formats'] = {**formats, **(last['formats'] if last else {})}
        for name, form in formats.items():
            rows[name]['format'] = form
        # What nothing else filled, by what it means.
        close = {name: value for name, value in whole.items() if name not in made or name in described}
        semantic.fill({name: row for name, row in rows.items() if name not in ruled and name not in said and row['reason'] not in (matching.SECRET, matching.NO_OUTCOME)}, fields_of(ours, fmt), close, described, space, 'source')
        # What the partner does not send stays empty: a value of our own example would look like a real one.
        for row in rows.values():
            if not row['source_field'] and row['target_field'] not in ruled:
                part = understanding.part_of_answer(row['target_field'], fields_of(ours, fmt).get(row['target_field']))
                other = lambda one: part and senses.get(one) and senses[one].chance >= understanding.READ and not understanding.same(senses[one].part, part)
                if row.get('suggestions') and row['reason'] != matching.NO_OUTCOME and all(other(one) for one in row['suggestions']):
                    row.pop('suggestions')  # AccountName is no number of an account.
                    row['reason'] = matching.NOTHING
                always = row['reason'] == matching.NO_OUTCOME and preset['id'] == 'LookupDetails' and not speaks  # An answer that only has a list of things says nothing of how it went.
                row.update(source_field=f"={fields_of(ours, fmt).get(row['target_field'])}" if always else '=', check=bool(row.get('suggestions')) or row['reason'] == matching.NO_OUTCOME)
        # Declined payments usually leave out receipts, names and balances.
        listed = lambda name: bool(re.search(r'\.\d+(\.|$)', name))
        inside_lists = {r['source_field'] for r in first['mappings'] if listed(r['source_field']) and listed(r['target_field'])}
        changes['validations'] = blank_when_missing([row for name, row in rows.items() if name not in ruled] + [row for row in first['mappings'] if row['target_field'] in ruled], inside_lists)
    if decide:
        return changes['conditions'], rows, reasons, unsure
    if whole_form:
        more = answer_form.with_failed(partner, failure) if whole_form == answer_form.PAYMENT and not entered else {}
        if more:
            partner = partner.model_copy(update={'payload': with_values(partner.payload, partner.format, more)})
            payload = partner.payload
        if request.use_learned and not entered:
            from app.services.field_learning import current_model
            answer_form.by_live_names(rows, answer, {name: value for name, value in good.items() if name not in ruled}, current_model(user.id, db), ruled)
        filled = answer_form.fill(answer, standard_api, partner, rows, changes['conditions'], reasons, unsure, good, {**bad, **wrong}, known, grow=not entered, direct=direct)
        ours, preset = filled['ours'], standard_api
        rows, reasons, unsure, ruled = filled['rows'], filled['reasons'], filled['unsure'], {rule['target'] for rule in filled['conditions']}
        notes += filled['notes']
        changes['conditions'] = filled['conditions']
        changes['formats'] = {filled['names'][name]: form for name, form in changes['formats'].items() if name in filled['names']}
        last = field_lessons.filled_before(direction, ours, fmt, partner, user, db) if request.use_learned else None
        if last:
            # What this person decided for the very same answer comes last here, because only now its form is known.
            keep = {*last['mappings'], *(rule['target'] for rule in last['conditions'])}
            changes['conditions'] = [rule for rule in changes['conditions'] if rule['target'] not in keep] + last['conditions']
            ruled = {rule['target'] for rule in changes['conditions']}
            for name, source_ in last['mappings'].items():
                rows[name].update(source_field=source_, confidence=1.0, check=False)
            changes['formats'].update(last['formats'])
            if last['lacking']:
                payload = with_values(payload, partner.format, {understanding.path_of(name): value for name, value in last['lacking'].items()})
        checked = {rule['field'] for rule in changes['validations']}
        changes['validations'] = changes['validations'] + [rule for rule in blank_when_missing([row for name, row in rows.items() if name not in ruled and not re.search(r'\.\d+(\.|$)', row['source_field'])]) if rule['field'] not in checked]
        changes['validations'] = list({(rule['field'], rule['type']): rule for rule in changes['validations']}.values())
        context = context.model_copy(update={'target': context.target.model_copy(update={'payload': ours})})
    unsure -= keep
    reasons.update({name: field_lessons.BEFORE for name in keep})
    if request.use_learned:
        field_lessons.seen(direction, senses, user, db)
    # Written with what was decided: values that we put into our sample ourselves prove nothing about what belongs together.
    changes.setdefault('conditions', first['conditions'])
    changes['mappings'] = {name: row['source_field'] for name, row in rows.items() if name not in ruled}
    context = context.model_copy(update={**changes, 'use_learned': False, 'source': context.source.model_copy(update={'payload': payload})})
    built = finished(direction, context, partner, failure, preset, request, user, db, notes)
    if last and last['checks'] is not None:
        built['result']['template'] = template_work.with_checks(built, last)
    for row in built['result']['mappings']:
        before = rows.get(row['target_field']) or {}
        if row['target_field'] in reasons and row['target_field'] in ruled:
            row['check'] = False
        else:
            row.update({key: before[key] for key in ('confidence', 'reason', 'check', 'suggestions', 'fixed', 'candidates', 'semantic') if key in before})
        row['reason'] = reasons.get(row['target_field']) or row['reason']
        if row['target_field'] in unsure:
            row['check'] = True
        if row['target_field'] in keep:
            row['check'] = row['target_field'] in last['moved']
            row['reason'] = field_lessons.MOVED if row['check'] else row['reason']
            continue
        doubt = senses.get(row['target_field'] if sent else row['source_field'])
        if doubt and (doubt.unclear if sent else doubt.other and understanding.same(doubt.part, understanding.part_of_answer(row['target_field'], ''))) and row['source_field'] and not row.get('check'):
            row.update(check=True, reason=f'{doubt.quote()}. {doubt.unclear}')
        sense = senses.get(row['target_field'] if sent else row['source_field'])
        if row['reason'] == 'Explicit mapping' and sense and sense.told and sense.chance >= .6:
            row['reason'] = sense.quote()  # What the plan is sure of, it is sure of because the document says so.
        if row['source_field'] in added and set(matching.words(label(row['target_field']))) == {'name'} and not structure.party(tuple(row['target_field'].split('.'))) and row['target_field'] not in reasons and not (senses.get(row['target_field']) and senses[row['target_field']].told):
            row['check'] = True  # A name alone can be the one of anybody.
        if sent and row['source_field'] in added and not row.get('check') and sense and not sense.told and sense.part == 'caller' and sense.chance >= .5:
            row.update(check=True, reason='Nothing is said about it. It can be the account of the customer, or the one that the partner gave you')
        if row['source_field'] in added and not row.get('check'):
            said = row['reason'] if row['reason'].startswith('The document says: ') else ''
            row['reason'] = f"{said}. {row['source_field']} was added to our request for it" if said else f"{row['source_field']} was added to our request, because this partner needs it"
        whole = next((one for one in lists if row['source_field'].startswith(one + '.')), None)
        if whole:
            row.update(check=True, reason=f'{whole} was added to our request: the partner needs this list, and we send none')
    return built | {'settled': not sent and bool(known.why)}


def cell_of(line):
    """What a line of a table says, without its name, its type and the lines between: “PAID or FAILED”."""
    cells = [cell.strip() for cell in line.split(' | ') if cell.strip()]
    return max(cells, key=len) if len(cells) > 2 else line


def fitting(payload, rules):
    """Our example with values that the partner's documented limits allow, so that it shows a call that works."""
    fields = fields_of(payload, 'JSON')
    for rule in rules or []:
        value, limit = fields.get(rule['field']), rule.get('value')
        if not isinstance(value, str) or not value or limit in (None, ''):
            continue
        if rule['type'] == 'enum' and value not in str(limit).split(','):
            value = str(limit).split(',')[0]
        elif rule['type'] in ('max_length', 'length') and len(value) > int(limit):
            value = value[-int(limit):]  # The end of a number is what tells it from others.
        elif rule['type'] in ('min_length', 'length') and len(value) < int(limit):
            value = (value * int(limit))[:int(limit)]
        else:
            continue
        fields[rule['field']] = value
        put(payload, rule['field'], value)
    return payload


def guarded(template, success, failure):
    """The template of an answer whose failed form has a text or an empty list where the good one has an object: "data": "".

    Reading body.data.name would then stop the template, and nobody would learn that the payment failed."""
    if not failure or not isinstance(success.payload, dict) or not isinstance(failure.payload, dict):
        return template
    lines = []
    for name, value in success.payload.items():
        other, kind = failure.payload.get(name), 'hash' if isinstance(value, dict) else 'sequence' if isinstance(value, list) else ''
        if kind and other is not None and not isinstance(other, type(value)) and re.fullmatch(r'[A-Za-z_]\w*', name) and re.search(rf'\bbody\.{name}\b', template):
            lines.append(f'<#if (body.{name})?? && !body.{name}?is_{kind}><#assign body = body + {{"{name}": {"{}" if kind == "hash" else "[]"}}}></#if>\n')
    start = re.search(r'<#assign body = [^\n]*>\n', template)
    return template[:start.end()] + ''.join(lines) + template[start.end():] if lines and start else template


def without_memory(make, request):
    """One side of a template. When what was remembered from earlier templates does not fit this message, it is made without that: a memory never stands in the way."""
    try:
        return make(request)
    except (HTTPException, ValueError, TypeError, KeyError) as exc:
        if not request.use_learned:
            raise
        exception_event('app.services.onboarding.without_memory', exc, handled=True)
        made = make(request.model_copy(update={'use_learned': False}))
        made['result']['warnings'].append('What you saved before for this message could not be used here, so this was made from the document alone.')
        return made


def finished(direction, context, partner, failure, preset, request, user, db, notes):
    """The template, and what came out of its tests."""
    payload = context.source.payload
    data = transformations.transformation_chat(context, user, db)['data']
    data['warnings'] += notes
    if direction == 'RESPONSE' and partner.format == 'JSON':
        data['template'] = guarded(data['template'], partner, failure)
    tests, problem = run_tests(data, context, payload, failure, preset, user, db) if request.run_tests else ([], '')
    activity.step('onboard.tested', f"{direction.capitalize()} side: {sum(t['ok'] for t in tests)} of {len(tests)} tests behaved as expected" + (', then the renderer failed' if problem else ''),
                  error=activity.reason(problem) if problem else None)
    data.pop('request', None)
    data.pop('runtime_input', None)
    return {'direction': direction, 'source': payload, 'target': context.target.payload, 'source_format': context.source.format,
            'target_format': context.target.format, 'result': data, 'tests': tests, 'test_problem': problem}


def with_ideas(fields, rows):
    said = condition_ideas.from_document([field if isinstance(field, dict) else field.model_dump() for field in fields or []], rows)
    for row in rows:
        if row['target_field'] in said:
            row['ideas'] = said[row['target_field']]


def addressed(request, ours, preset, body, user, db):
    """The request with its address as a template. The parts of the address are filled the way the fields of a message are.

    body: the side of the message, None when the API has none and everything that it asks is in its address."""
    shown = request.request.payload if request.request and request.request.inAddress and isinstance(request.request.payload, dict) else {}
    partner = PartnerSide(format='JSON', payload={one.name: shown.get(one.name, one.example or '') for one in request.parameters}, built=not any(one.example for one in request.parameters),
                          fields=[FieldRule(**{**one.model_dump(exclude={'where'}), 'path': one.name}) for one in request.parameters])
    asked = request if body is None else request.model_copy(update={'plan': {**(request.plan or {}), 'request_plan': None}})
    made = build('REQUEST', ours if body is None else body['source'], partner, preset, None, asked, user, db)
    template, rows = made['result']['template'], made['result']['mappings']
    with_ideas(partner.fields, rows)
    (url, names), rows = address_work.built(request.url, template), [{**row, 'target_field': PREFIX + row['target_field']} for row in rows]
    if body is None:
        made['result'].update(template=address_work.checks_of(template), mappings=rows, url=url, names=names)
        return {**made, 'target': ''}
    whole = body['result']['template']
    try:
        # What the address needs is checked together with what the message needs.
        at = outline(whole, 'REQUEST', body['target_format']).begin
        checks = [line for line in address_work.checks_of(template).splitlines() if '<#stop' in line and line not in whole]
        whole = whole[:at] + ''.join(f'{line}\n' for line in checks) + whole[at:]
    except Unreadable:
        pass
    body['result'].update(template=whole, mappings=rows + body['result']['mappings'], url=url, names=names)
    return {**body, 'source': made['source'], 'tests': body['tests'] + [test for test in made['tests'] if not test['ok'] or test['expected'] == 'reject'][:MAX_TESTS]}


@traced('app.services.onboarding.onboard', level=10)
def onboard(request: OnboardRequest, user, db):
    # Only what a refused call returns is known. It has the fields of an answer, and none of its values means that something worked.
    refused = request.response is None and request.errorResponse is not None
    if refused:
        request = request.model_copy(update={'response': request.errorResponse.model_copy(update={'built': True}), 'errorResponse': None})
    if request.preset == own_format.ID:
        # None of the standard APIs does this. A format is proposed for it, and filled like any other.
        side = lambda one: one and one.model_dump()
        outcome = outcome_of({'request': side(request.request), 'response': side(request.response), 'errorResponse': side(request.errorResponse)}, None, request.plan, user, db)
        preset, mappings = own_format.standard(str((request.plan or {}).get('about', {}).get('name') or ''), request.request, request.response, outcome)
        plan = request.plan or {}
        request = request.model_copy(update={'plan': {**plan, 'response_plan': {**(plan.get('response_plan') or {}), 'mappings': mappings}}})
    else:
        preset = presets.all_presets(user, db).get(request.preset)
    if preset is None:
        raise HTTPException(404, 'This standard API no longer exists. Choose another one.')
    if request.request is None and request.response is None:
        raise HTTPException(422, 'Send the partner request, the partner response, or both.')
    results, problems, still = {}, {}, []
    for side, direction in (('request', 'REQUEST'), ('response', 'RESPONSE')):
        partner = getattr(request, side)
        there = side == 'request' and bool(request.url and request.parameters)
        if there and (partner is None or partner.inAddress):
            partner = None
        elif partner is None:
            continue
        if partner is not None and isinstance(partner.payload, list):
            problems[side] = 'It is a list without an object around it, and a template reads named fields. Write this side by hand, or ask the partner to put the list into an object.'
            continue
        try:
            if partner is not None and partner.format == 'XML':
                xml_root(partner.payload)
            if partner is not None and not fields_of(partner.payload, partner.format):
                problems[side] = 'The document names a list but not what is in it. Paste a sample to build this side.'
                continue
            failure = request.errorResponse if side == 'response' else None
            other = failure is not None and (failure.format != partner.format or isinstance(failure.payload, list))
            results[side] = without_memory(lambda asked: build(direction, presets.copy_of(preset, side), partner, preset, None if other else failure, asked, user, db), request) if partner is not None else None
            if side == 'request' and partner is not None:
                with_ideas(partner.fields, results[side]['result']['mappings'])
            if there:
                results[side] = addressed(request, presets.copy_of(preset, side), preset, results[side], user, db)
            # What is worth asking the partner: a field that nothing of ours fills, a value that it gives us, and which answers mean success.
            rows, status = results[side]['result']['mappings'], (preset.get('status') or {}).get('field')
            settled = results[side].pop('settled', False)  # The document says which answers are good ones.
            still += [r['target_field'].removeprefix(PREFIX) for r in rows if (not r['source_field'] and not r.get('rule') and (r.get('check') or not r.get('fixed')) if side == 'request' else r['target_field'] == status and r.get('check') and not settled)]
            if refused and side == 'response':
                results[side]['result']['warnings'].insert(0, 'The document shows only what a refused call returns. The template is made from that, so ask the partner for a successful response too.')
            if other:
                results[side]['result']['warnings'].append('The failed example is written in another form than the good one, so the template was not tried with it.')
        except HTTPException as exc:
            problems[side] = str(exc.detail)
        except (ValueError, TypeError, KeyError, etree.XMLSyntaxError) as exc:
            problems[side] = str(exc) or 'This payload could not be transformed.'
    if preset['id'] == own_format.ID:
        for made in results.values():
            made['result']['warnings'].insert(0, own_format.NOTE)
    return {'success': True, 'data': {'preset': {'id': preset['id'], 'name': preset['name'], 'custom': preset['custom']},
                                      **results, 'problems': problems, 'open': still}}
