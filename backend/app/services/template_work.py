"""A template as a person works on it: a table with the live output beside it, changes by picking or in plain words, and new ones from a paste.

The template text is the only state. Every answer has the text, the table that was read from it, and what it writes for the sample.
"""
import copy
import difflib
import json
import re
from datetime import datetime, timezone

from fastapi import HTTPException
from lxml import etree

from app.biller_ai import records, sculpt, service
from app.core import activity
from app.core.observability import exception_event, traced
from app.core.parallel import together
from app.knowledge.models import KnowledgeType
from app.knowledge.postgres_repository import PostgresKnowledgeRepository
from app.knowledge.service import KnowledgeService
from app.schemas.transformations import TransformationChatRequest
from app.services import address_work, answer_form, live_index, live_templates, naming, presets, samples, template_questions, template_review, transformations
from app.transformations import address_template, business_conditions, condition_ideas, contracts, conversions, document_parameters, http_status, matching, roles, template_words
from app.transformations.address_template import PREFIX
from app.transformations.meaning import kind_of, words
from app.transformations.request_gaps import WHO_CALLS
from app.transformations.template_corrections import correct_bare_references
from app.transformations.template_edit import Cannot, Editor, Named, literal, parts_of, shown_checks, steps
from app.transformations.template_outline import describe, moment_of, written_in
from app.transformations.template_reader import PLAIN_TEXT, Unreadable, fields_in
from app.transformations.understanding import NOT_US, OWN_ACCOUNT
from app.transformations.workbench import leaves, normalize, path_name

CODE_ONLY = 'This template can only be changed in the code'


# ------------------------------------------------------------------ samples

def _named(text, fmt):
    """{name: value} of a sample; nothing when it cannot be read. Its `ways` say where each stands: resp.code can be one name with a dot in it."""
    found = Named()
    if not text or not str(text).strip():
        return found
    try:
        found.add(leaves(normalize(text, 'XML' if str(text).lstrip().startswith('<') else fmt)))
        return found
    except (ValueError, TypeError, KeyError, RecursionError, etree.XMLSyntaxError):
        return Named()


def _written(text, fmt):
    """{name: text} of an output, or of a sample of one."""
    try:
        return written_in(text, fmt) if text.strip() else {}
    except (Unreadable, RecursionError, etree.XMLSyntaxError):
        return {}


def _given(part):
    """Every field the template can read, with its sample value."""
    found = _named(part.source, part.source_format)
    if part.direction == 'REQUEST':
        found.add(leaves({k: v for k, v in (('headers', part.headers), ('addProps', part.properties)) if v}))
    elif http_status.used(part.template):
        found[http_status.name()] = part.properties.get(http_status.key(), 200)
    return found


def _editor(part, given=None):
    return Editor(part.template, part.direction, part.source_format, part.target_format, _given(part) if given is None else given, _named(part.target, part.target_format))


# ------------------------------------------------------------------ the table

def run(part, opco=''):
    """What the template writes for its sample. A missing sample is made first, with values as they are in that country, and stays with the part."""
    there = address_work.look(part)
    if not part.source.strip():
        try:
            # What the address asks belongs to the sample as well.
            body, headers, properties = samples.made(part.template + (there.message if there else ''), part.direction, part.source_format, opco)
            filled, test = run(part.model_copy(update={'source': body, 'headers': {**headers, **part.headers}, 'properties': {**properties, **part.properties}, 'made': True}))
            if test['status'] != 'failed':
                return filled, {**test, 'note': '' if test['status'] == 'passed' else test['note']}
        except (ValueError, etree.XMLSyntaxError):
            pass  # Below it is said why.
    side, bare = part.direction.lower(), part.direction == 'REQUEST' and bool(part.url) and address_work.writes_nothing(part.template)
    if bare or there:
        return part, with_address(part, there, bare)
    source = sculpt.wrap(part.source, part.headers, part.properties, part.source_format) if side == 'request' and part.source.strip() else part.source
    found = sculpt.test_side({'side': side, 'template': part.template, 'source': source, 'expected': '', 'properties': part.properties, 'sourceFormat': part.source_format, 'targetFormat': part.target_format, 'type': sculpt.kind_of(part.source_format, part.target_format)})
    if not part.source.strip() and found['input']:
        body, headers, properties = sculpt.unwrap(found['input']) if side == 'request' else (found['input'], {}, {})
        part = part.model_copy(update={'source': body, 'headers': headers, 'properties': properties, 'made': True})
    return part, {'status': found['status'], 'error': found['error'], 'output': found['output'], 'note': '' if found['status'] == 'passed' else found['note'], 'made': bool(part.made)}


def _tested(part, template, target_format):
    side = part.direction.lower()
    source = sculpt.wrap(part.source, part.headers, part.properties, part.source_format) if side == 'request' and part.source.strip() else part.source
    return sculpt.test_side({'side': side, 'template': template, 'source': source, 'expected': '', 'properties': part.properties, 'sourceFormat': part.source_format, 'targetFormat': target_format, 'type': sculpt.kind_of(part.source_format, target_format)})


def with_address(part, there, bare):
    """What comes of a request whose address is a template, or that has no message at all: {'status', 'error', 'output', 'parts', 'url', 'note', 'made'}.

    The parts of the address are run as a small message, by the renderer that also runs the messages. Without a message, the checks of the template run with them."""
    jobs = {} if bare else {'message': lambda: _tested(part, part.template, part.target_format)}
    if there:
        jobs['parts'] = lambda: _tested(part, address_work.whole(part.template, there.message) if bare else there.message, 'JSON')
    done = together(jobs)
    message, parts = done.get('message') or {'status': 'passed', 'error': '', 'output': '', 'note': ''}, done.get('parts') or {'status': 'passed', 'error': '', 'output': '', 'note': ''}
    if bare and not there and re.search(r'<#stop\b', part.template):
        # Only checks, and an address that never changes. The renderer wants an output, so it gets an empty one.
        message = {**_tested(part, part.template.rstrip() + '\n{}', 'JSON'), 'output': ''}
    worst = message if message['status'] == 'failed' or parts['status'] != 'failed' and message['status'] == 'untested' else parts
    url = address_work.called(part)[0] if worst['status'] != 'failed' and part.url else ''
    return {'status': worst['status'], 'error': worst['error'] and ('' if worst is message or bare else 'In the URL: ') + worst['error'], 'output': message['output'], 'parts': parts['output'], 'url': url,
            'note': '' if worst['status'] == 'passed' else worst['note'], 'made': bool(part.made)}


def view(part, said=(), opco=''):
    """The part as the page shows it. opco: whose values a sample gets that has to be made up."""
    # $body.x without braces is printed as text by FreeMarker, so it is completed, and the page says so.
    whole, completed = correct_bare_references(part.template)
    part, test = run(part.model_copy(update={'template': whole}), opco)
    given, wanted = _given(part), _named(part.target, part.target_format)
    written = _written(test['output'], part.target_format)
    if wanted and part.target.lstrip()[:1] == '<':
        wanted = {**{name: text for name, text in _written(part.target, 'XML').items() if '@' in name}, **wanted}
    rows, checks, lists, problem = [], [], [], ''
    try:
        editor = _editor(part, given)
        rows = describe(editor.now, editor.own_name)
        checks, lists = shown_checks(editor), editor.lists()
        template = editor.template
    except Unreadable as exc:
        problem, template = f'{CODE_ONLY}: {exc}.', part.template
        if str(exc) == PLAIN_TEXT and test['output'].strip():
            # A text message, for example. That it is not JSON is no mistake.
            problem = 'This template writes plain text. Change it in the code.'
            test.update(status='passed', error='')
    rows = _all_of(rows, written)
    story = template_questions.told(part, rows, test)
    there = address_work.look(part, given)
    if there:
        # What stands in the address comes first, as it does in the call.
        rows = there.rows() + rows
        written |= {PREFIX + name: value for name, value in _written(test.get('parts') or '', 'JSON').items()}
        part = part.model_copy(update={'names': there.address.names})
    bag, pool = None, None
    for row in rows:
        name = row['target_field']
        row['value'] = _short(written.get(name))
        row['sample'] = _short(wanted.get(name))
        row['same'] = _same(written.get(name), wanted.get(name)) if part.direction == 'REQUEST' else None
        row['input'] = _short(given.get(row['source_field']))
        if (row.get('format') or '').startswith('date:'):
            row['format_label'] = conversions.label(row['format'], given.get(row['source_field']))
        if row.get('rule'):
            row['rule_text'] = matching.in_words(row['rule'])
        note = part.notes.get(name)
        if note:
            # What generation said still holds while the field is filled the same way.
            row.update({k: v for k, v in note.items() if k in ('confidence', 'reason', 'check', 'suggestions', 'added') and note.get('as') in (None, row['source_field'] or row['kind'])})
        if row['kind'] == 'field' and given and row['source_field'] not in given and not any(n.startswith(row['source_field'] + '.') for n in given):
            row['missing'] = True  # The sample has no such field, so the output shows nothing.
        if row.get('check') and row['kind'] == 'fixed' and given:
            # What fits best in the input as it is now, which may have been changed since.
            known = [source for source in row.get('suggestions') or [] if source in given]
            pool = pool or {source: (parts_of(source), value) for source, value in given.items() if source != http_status.name()}
            row['suggestions'] = known or matching.suggestions(parts_of(name), wanted.get(name), pool)
        if row.get('check') and row['kind'] == 'fixed' and (bag := bag if bag is not None else _bag(part)):
            own = str(matching.leaf(parts_of(name)))
            # What every biller needs has our own name; anything else keeps the partner's.
            ours = {'account': 'accountNumber', 'customer name': 'customerName'}.get(roles.role(parts_of(name), wanted.get(name))[0])
            steady = any(said in (row.get('reason') or '') for said in (OWN_ACCOUNT, WHO_CALLS, NOT_US))
            if steady:
                row['suggestions'] = []  # Our account at the partner, our login or our network: nothing of the customer fits, and the customer is not asked for it.
            row['ask'] = f"addProps.{own}" if steady or matching.SECRETS.search(own) else f"{bag}.{ours if ours and f'{bag}.{ours}' not in given else own}"  # Nothing we send is this. It can be asked from the customer, and then it is one more field of our request.
        if name in wanted or row['kind'] == 'field':
            row['choices'] = conversions.choices(given.get(row['source_field'], wanted.get(name)), parts_of(name), row.get('format') or '')
    sent = {row['target_field'] for row in rows}
    if part.url and (problem_there := address_work.broken(part)):
        test.update(status='failed', error=problem_there)
    absent = [name for name in wanted if name not in sent and '@' not in name and not re.search(r'\.[1-9]\d*(\.|$)', name)] if rows and wanted else []
    used = {}
    for row in rows:
        for name in [row['source_field'], *(row.get('reads') or [])]:
            used[name] = used.get(name, 0) + 1
    sources = [{'name': name, 'value': _short(value), 'used': used.get(name, 0)} for name, value in given.items() if not re.search(r'\.[1-9]\d*(\.|$)', name) and name != http_status.name()]
    if part.direction == 'RESPONSE' and rows:
        sources.append({'name': http_status.name(), 'value': str(part.properties.get(http_status.key(), 200)), 'used': used.get(http_status.name(), 0), 'http': True})
    return {**part.model_dump(exclude={'notes'}), 'pattern': address_template.pattern(part.url, part.names), 'template': template, 'rows': rows, 'checks': checks, 'lists': lists, 'sources': sources, 'test': test, 'wrong': story, 'unreadable': problem, 'completed': len(completed), 'said': list(said), 'ideas': condition_ideas.ideas(part.direction, rows, given, part.notes, checks) if rows else [], 'not_sent': absent,
            'to_check': sum(bool(row.get('check')) for row in rows), 'notes': {name: note for name, note in part.notes.items() if name in sent}}


def _all_of(rows, written):
    """The rows with what only shows when the template runs, such as an object that is passed on as it is. Nothing that it writes is missing in the table."""
    one = lambda name: re.sub(r'(^|\.)\d+(?=\.|$)', r'\g<1>0', name)  # Every item of a list has the same fields.
    known, whole = {one(row['target_field']) for row in rows}, {row['target_field']: row for row in rows}
    known |= {name.rsplit('.', n)[0] for name in known for n in range(1, name.count('.') + 1)}  # A list that is empty in the second item only.
    more = {}
    for name in written:
        if one(name) not in known:
            more.setdefault(one(name), name)
    for name in list(more.values())[:300]:
        # It stands where the others of its object stand.
        parents = [name.rsplit('.', n)[0] for n in range(1, name.count('.') + 1)]
        near = next((at for parent in parents for at in range(len(rows) - 1, -1, -1) if rows[at]['target_field'] == parent or rows[at]['target_field'].startswith(parent + '.')), len(rows) - 1)
        for parent in parents:
            if parent in whole and written.get(parent) is None:
                written[parent] = '{…}'
        rows.insert(near + 1, {'target_field': name, 'source_field': '', 'kind': 'code', 'confidence': 1, 'reason': 'It only shows when the template runs', 'line': None})
    return rows


def _bag(part):
    """Where our own request keeps what a partner needs besides the usual fields: orderDetails or customerParameters. '' when it has no such place."""
    if part.direction != 'REQUEST' or part.source_format != 'JSON':
        return ''
    contract = contracts.classify(part.source, 'JSON')
    return contract['bag']['path'] or contract['bag']['name'] if contract['bag'] else ''


def _same(value, sample):
    """Does the output have what the partner's sample has?"""
    if value is None or sample in (None, ''):
        return None
    a, b = str(value), str(sample).lower() if isinstance(sample, bool) else str(sample)
    try:
        return a == b or float(a) == float(b)
    except ValueError:
        return a == b


SAID = {'Context-aware field match': 'Same name', 'Common billing term for the same thing': 'Means the same', 'Matched by the model from approved mappings and live templates': 'Learned from live templates and approvals',
        'Confirmed mapping from feedback': 'You approved this before', 'Mapping from a similar approved scenario': 'As in a transformation you approved', 'Used in a live template': 'As in a live template', 'Fixed value': 'Fixed value',
        'No unambiguous field match': 'Nothing fits clearly', 'Explicit business conditions': 'Your rule', 'Explicit mapping': 'Your choice'}


def _short(value):
    if value is None:
        return None
    text = str(value).lower() if isinstance(value, bool) else str(value)
    return text if len(text) <= 160 else text[:157] + '…'


@traced('app.services.template_work.open_part', level=20)
def open_part(part):
    result = view(_with_ideas(part.model_copy(update={'auto': False})) if part.auto else part)
    activity.step('template.opened', f"Opened a {part.direction.lower()} template: {len(result['rows'])} fields, " + (f"test {result['test']['status']}" if not result['unreadable'] else 'code only'))
    return result


def _guards(note):
    """The checks that the document says for a field."""
    ideas = [one for one in note.get('ideas') or [] if one.get('check')]
    return {'ideas': ideas} if ideas else {}


def _with_ideas(part):
    """The part with the conditions that its document says. Each stays in the table with the sentence it comes from."""
    added, notes = [], dict(part.notes)
    if not any(one.get('sure') for note in notes.values() for one in note.get('ideas') or []):
        return part
    try:
        editor = _editor(part)
    except Unreadable:
        return part
    for name, note in part.notes.items():
        for one in note.get('ideas') or []:
            if not one.get('sure'):
                continue
            try:
                editor.apply({'target': name, 'rule': one['rule']})
            except (Cannot, Unreadable, ValueError, KeyError):
                continue  # It is still offered on the page.
            added.append(name)
            notes[name] = {'confidence': 1, 'reason': one['why'], 'check': False, 'as': 'rule', 'added': True, **_guards(note)}
            break
    if added:
        activity.step('template.conditions', f"Added {len(added)} {'condition' if len(added) == 1 else 'conditions'} that the document says")
    return part.model_copy(update={'template': editor.template, 'notes': notes})


@traced('app.services.template_work.change', level=20)
def change(request, db=None):
    """Apply changes and show the result. A question comes back when a sentence can mean several fields."""
    part, asked = request.part, list(request.changes)
    if request.text.strip() and not asked and template_questions.is_question(request.text):
        return _answered(part, request.text)
    if asked and all(item.get('code') for item in asked):
        return _in_the_code(part, [edit for item in asked for edit in item['code']])
    given = _given(part)
    if not given and (part.template.strip() or part.url):
        part, _ = run(part)  # The fields to choose from come from a sample, so make one first.
        given = _given(part)
    for i, item in enumerate(asked):
        if item.get('ask'):
            part, asked[i] = _ask(part, item)
            given = _given(part)
    typed = next((item['address'] for item in asked if item.get('address') is not None), None)
    if typed is not None:
        try:
            part = address_work.retyped(part, str(typed), given)
        except Cannot as exc:
            raise HTTPException(422, str(exc)) from exc
        asked = [item for item in asked if item.get('address') is None]
        if not asked and not request.text.strip():
            result = view(part, ['The URL is changed'])
            activity.step('template.changed', 'The URL is changed')
            return result
    there = address_work.look(part, given)
    if there is None and any(address_work.is_part(item.get('target') or item.get('add')) for item in asked):
        why = address_work.broken(part) if part.url else 'This template has no URL yet.'
        if why:
            raise HTTPException(422, why)
        there = address_work.Look(part.url, given, part.source_format, part.names)
    try:
        editor = _editor(part, given)
    except Unreadable as exc:
        if not (there and asked and all(address_work.is_part(item.get('target') or item.get('add')) for item in asked)):
            raise HTTPException(422, f'{CODE_ONLY}: {exc}.') from exc
        editor = None
    if request.text.strip():
        rows = (there.rows() if there else []) + describe(editor.now, editor.own_name)
        targets = {row['target_field']: _named(part.target, part.target_format).get(row['target_field']) for row in rows}
        try:
            asked += template_words.understand(request.text, targets, given, rows)
        except template_words.Question as exc:
            return {'question': {'text': exc.text, 'options': exc.options, 'sentence': exc.sentence}}
        except template_words.NotUnderstood as exc:
            raise HTTPException(422, 'I did not understand that. You can say for example: ' + '; '.join(template_words.EXAMPLES[:5]) + '.') from exc
    found, url, names, said_there = {}, part.url, part.names, []
    try:
        mine = [item for item in asked if address_work.is_part(item.get('target') or item.get('add'))]
        for item in mine:
            if item.get('add') and 'source' not in item:
                item['source'] = '='
        if mine:
            (url, names), said_there = address_work.apply(there, mine), there.editor.said
        for item in asked:
            if item in mine:
                continue
            called = '.'.join(map(str, steps(item['add']))) if item.get('add') else ''
            if called and 'source' not in item:
                item = {**item, 'source': _filled(editor, called, found, db)}
            if item.get('source') == '@now' and item.get('target'):
                item = {**item, 'source': '@now:' + _moment(editor, item['target'])}
            editor.apply(item)
            if called in found and editor.added:
                found[editor.added] = found.pop(called)  # payment.note, when only note was said.
    except (Cannot, Unreadable) as exc:
        raise HTTPException(422, str(exc)) from exc
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        exception_event('app.services.template_work.change', exc, handled=True)
        raise HTTPException(422, 'This change is not complete. It needs a field of the output and what to do with it.') from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    # A field that a person changed is decided: what generation thought about it no longer matters.
    decided = {item.get('target') or item.get('add') for item in asked}
    # A check that the document asks for is still worth adding, whatever fills the field.
    notes = {**{name: note if name not in decided else _guards(note) for name, note in part.notes.items() if name not in decided or _guards(note)}, **found}
    changed, more = with_its_checks(part, part.model_copy(update={'template': editor.template if editor else part.template, 'url': url, 'names': names}), {item['target'] for item in asked if item.get('target') and not item.get('rename')})
    said = [*said_there, *(editor.said if editor else []), *more]
    result = view(changed.model_copy(update={'notes': notes}), said)
    if result['test']['status'] == 'failed' and any({'remove', 'rename', 'add', 'each'} & set(item) for item in asked) and run(part)[1]['status'] == 'passed':
        # Another part of the template counts on it, a comma of its own for example. Nothing is changed then.
        raise HTTPException(422, f"This would break the template: {result['test']['error'].splitlines()[0].rstrip('.:')}. Change it in the code.")
    activity.step('template.changed', '; '.join(said)[:500] or 'Nothing changed')
    return result


def _all_rows(part, given):
    """What fills every output of a request or an answer, with the parts of its address: {name: row}."""
    there, editor = address_work.look(part, given), _editor(part, given)
    return {row['target_field']: row for row in [*(there.rows() if there else []), *describe(editor.now, editor.own_name)]}


def _used(rows):
    """The input fields that these outputs need."""
    found = set()
    for row in rows:
        found |= {row['source_field'], *(row.get('reads') or []), *(business_conditions.fields(row['rule']) if row.get('rule') else [])}
    return found


def with_its_checks(before, after, targets):
    """(the part after these outputs were filled in another way or taken out, what is said about it).

    “accountNumber is required” is about the field that fills an output. When another one does, that one has to be there, and the one before may be missing."""
    if '<#stop' not in after.template:
        return after, []
    given = _given(after)
    try:
        old, new, editor = _all_rows(before, given), _all_rows(after, given), _editor(after, given)
        for target in sorted(targets):
            was, now = old.get(target), new.get(target)
            if not was or was['kind'] != 'field' or now and now['kind'] not in ('field', 'fixed', 'empty') or now and now['source_field'] == was['source_field'] or was['source_field'] in _used(new.values()):
                continue
            editor.pass_on(was['source_field'], now['source_field'] if now and now['kind'] == 'field' else '', target)
        return after.model_copy(update={'template': editor.template}), editor.said
    except (Unreadable, Cannot, KeyError, ValueError) as exc:
        if not isinstance(exc, (Unreadable, Cannot)):
            exception_event('app.services.template_work.with_its_checks', exc, handled=True)
        return after, []  # The change itself is made. Its checks stay as they were.


def _answered(part, question):
    """What the template does, for a question about it. Nothing is changed."""
    if not part.source.strip():
        part, _ = run(part)
    try:
        found = template_questions.answer(part, question)
    except template_words.Question as exc:
        return {'question': {'text': exc.text, 'options': exc.options, 'sentence': exc.sentence}}
    if not found:
        raise HTTPException(422, 'I did not understand that. You can ask for example: ' + '; '.join(template_questions.EXAMPLES) + '.')
    activity.step('template.asked', f"Answered a question about the template: {found['title'][:200]}")
    return {'answer': found}


def _in_the_code(part, edits):
    """A small change in the code itself, such as ?json_string behind a value. It also works where the table cannot be read."""
    template, _ = correct_bare_references(part.template)
    try:
        for edit in sorted(edits, key=lambda one: -int(one['start'])):
            start, end = int(edit['start']), int(edit['end'])
            if template[start:end] != edit['before']:
                raise HTTPException(409, 'The template was changed since. Ask again.')
            template = template[:start] + str(edit['after']) + template[end:]
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, 'This change is not complete.') from exc
    result = view(part.model_copy(update={'template': template}), [f"Changed {len(edits)} {'place' if len(edits) == 1 else 'places'} in the code"])
    if result['test']['status'] == 'failed' and run(part)[1]['status'] == 'passed':
        raise HTTPException(422, f"This would break the template: {result['test']['error'].splitlines()[0].rstrip('.:')}.")
    activity.step('template.changed', result['said'][0])
    return result


def _ask(part, item):
    """One more field in our own request, for something only the customer knows, and the output that takes it."""
    bag, _, name = str(item['ask']).rpartition('.')
    if bag == 'addProps' and re.fullmatch(r'[\w\-]{1,80}', name):
        # A secret belongs in the additional properties of the call, never in the template.
        value = _named(part.target, part.target_format).get(item['target'])
        return part.model_copy(update={'properties': {**part.properties, name: '' if value is None else value}}), {'target': item['target'], 'source': f'addProps.{name}'}
    if part.source_format != 'JSON' or not bag or not re.fullmatch(r'[\w\-]{1,80}', name):
        raise HTTPException(422, 'A new field of our request needs a place and a name, such as orderDetails.packageId.')
    sample = _named(part.target, part.target_format).get(item['target'])
    if sample is None:
        sample = contracts.example(name) or 'DEMO'  # Nobody would see in an empty value where it goes.
    try:
        source, *_, where = contracts.append(part.source, 'JSON', {name: sample}, bag.rpartition('.')[2])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return part.model_copy(update={'source': source}), {'target': item['target'], 'source': f'{where}.{name}'}


def _filled(editor, name, notes, db):
    """What fills a new field, as generation would decide it. Without anything that fits, it holds what the partner's sample has."""
    pool = {field: (parts_of(field), value) for field, value in editor.given.items()}
    path, value = parts_of(name), next((v for n, v in editor.wanted.items() if n == name or n.endswith('.' + name)), '')
    model = live_templates.base_model(db) if db is not None else None
    source, confidence, reason = matching.find(path, value, pool, matching.Samples(pool), model, editor.direction)
    if source:
        notes[name] = {'confidence': confidence, 'reason': SAID.get(reason, reason), 'check': confidence < .85}
        return source
    fixed, why, certain = matching.without_source(path, value, editor.direction)
    if fixed in ('@now', '@new'):
        notes[name] = {'confidence': .8, 'reason': why, 'check': not certain}
        return '@now' if fixed == '@now' else '@now:epoch milliseconds'
    if not certain:
        notes[name] = {'confidence': 0, 'reason': 'Our request has nothing like it' if editor.direction == 'REQUEST' else 'The reply has nothing like it', 'check': True, 'suggestions': matching.suggestions(path, value, pool)}
    return '=' + ('' if value is None else str(value).lower() if isinstance(value, bool) else str(value))


def _moment(editor, target):
    """The date pattern a field has now, for a value that becomes the time of sending."""
    row = editor.row(target)
    sample = editor.wanted.get(row.target)
    if sample not in (None, ''):
        return conversions.pattern_of(sample, parts_of(target))
    if (row.format or '').startswith('date:'):
        return row.format.partition('>')[2]
    code = row.marks[0][1][2] if row.marks and row.marks[0][1] else ''
    return moment_of(code) or 'yyyy-MM-dd HH:mm:ss'


# ------------------------------------------------------------------ a new one from samples

# What our own bag of extra fields is called for the partner's own names: its account number may be a meter or a student number.
def with_bag(source, target, target_format, db):
    """Our contract keeps what the customer typed in orderDetails or customerParameters. When it is empty, the field that live templates use there is added.

    Returns (source, the added names with the bag in front)."""
    contract = contracts.classify(source, 'JSON')
    if contract['kind'] == 'other' or not contract['bag'] or not isinstance(source, dict):
        return source, []
    path, bag = contracts.find_bag(source, contract['bag']['name'])
    if path is None or bag:
        return source, []
    learned = [name for preset in live_templates.presets(db, contract['kind']) for name in preset['fields']]
    known = dict.fromkeys([*learned, 'accountNumber', *(('customerName',) if contract['kind'] == 'payment' else ())])
    have = {path_name(p): (p, v) for p, v in leaves(source)}
    extra = {f'{contract["bag"]["name"]}.{field}': field for field in known}
    pool = {**have, **{name: ((*path, field), '') for name, field in extra.items() if name not in have}}
    added, model, nothing = {}, live_templates.base_model(db), matching.Samples({})
    wanted = {name: (path, value) for path, value in leaves(normalize(target, target_format)) if path and not isinstance(value, bool) for name in [path_name(path)]}
    # Everything we could send together: what we send already comes first only when it fits better.
    found = {name: matching.find(path, '', pool, nothing, model, 'REQUEST') for name, (path, _) in wanted.items()}
    roles.complete(found, wanted, pool, {name for name, (path, value) in wanted.items() if not found[name][0] and matching.without_source(path, value, 'REQUEST')[0]})
    for source_name, confidence, _ in found.values():
        if source_name in extra and source_name not in have and confidence >= .75:
            added.setdefault(extra[source_name], contracts.example(extra[source_name]))
    if not added:
        return source, []
    text, names, _, where = contracts.append(json.dumps(source), 'JSON', added, contract['bag']['name'])
    return json.loads(text), [f'{where}.{name}' for name in names]


def realistic(ours, target, target_format, mappings):
    """Our sample with the partner's own values in it, written our way. Then what comes out can be compared with the partner's sample."""
    wanted = {path_name(p): (p, v) for p, v in leaves(normalize(target, target_format)) if p}
    sample, seen = json.loads(json.dumps(ours)), set()
    ways = {path_name(path): path for path, _ in leaves(sample)}
    for row in mappings:
        source, (path, value) = row['source_field'], wanted.get(row['target_field'], ((), None))
        if not source or source[0] in '@=' or source in seen or source.startswith('header'):
            continue
        node, parts = sample, ways.get(source) or parts_of(source)
        try:
            for part in parts[:-1]:
                node = node[part]
            old = node[parts[-1]]
        except (KeyError, IndexError, TypeError):
            continue
        conversion = row.get('format') or ''
        if not isinstance(value, bool) and value in (0, '0') and old not in ('', None):
            # A sample without values has 0 for every number. A payment of 0 shows nothing, and our TXN1000000001 is no number.
            if isinstance(old, str) and not conversion and not re.fullmatch(r'[+-]?\d+(?:\.\d+)?', old):
                node[parts[-1]] = re.sub(r'\D', '', old)[:15] or '1'
                seen.add(source)
            continue
        if conversion.startswith(('times:', 'minor:')):
            try:
                value = float(value) / (float(conversion[6:]) if conversion[0] == 't' else 100)
            except (TypeError, ValueError):
                continue
        new = conversions.back(value, old, path, parts)
        if new is not None and not isinstance(old, (dict, list)):
            node[parts[-1]] = new
            seen.add(source)
    return sample


def _format(text):
    start = text.lstrip()[:1]
    return 'XML' if start == '<' else 'JSON' if start in ('{', '[') else 'ISO'


def _own(text, side):
    """Our own sample, as a person entered it: (the payload, its headers, its additional properties). It can be the whole sample of a flow template,
    and without a request in it, only the headers and additional properties are theirs: (None, headers, properties)."""
    from app.services.paste import _json
    body, headers, properties = sculpt.unwrap(text) if side == 'request' else (text, {}, {})
    body = body.strip().lstrip('\ufeff')
    if (headers or properties) and body in ('', '{}', 'null', '""'):
        return None, headers, properties
    try:
        value = body if body[:1] == '<' else _json(body)
        if value is None:
            json.loads(body)  # It says where the mistake is.
        if any(path for path, _ in leaves(normalize(value, 'XML' if body[:1] == '<' else 'JSON'))):
            return value, headers, properties
        why = 'It has no fields.'
    except json.JSONDecodeError as exc:
        why = f'Line {exc.lineno} has a mistake in it.' if body[:1] in ('{', '[') else 'It is neither JSON nor XML.'
    except (ValueError, TypeError, KeyError, RecursionError, etree.XMLSyntaxError):
        why = 'It is not complete.'
    raise HTTPException(422, f'Our {side} could not be read. {why}')


def _understood(direction, ours, partner, failure, preset, request, user, db, asked='', told=None, entered=False):
    """One side from samples alone, built the way an API of a document is: what each field is gets worked out by the same model. None where that cannot be done.
    told: what the text around the samples says, as an API of a document."""
    from app.schemas.onboarding import OnboardRequest, PartnerSide
    from app.schemas.workbench import Part
    from app.services import onboarding
    sample, headers, properties = ours
    kind = _format(partner)
    read = lambda text: json.loads(text) if kind == 'JSON' else text
    try:
        theirs = PartnerSide(format=kind, payload=read(partner))
        failed = PartnerSide(format=kind, payload=read(failure)) if failure.strip() and _format(failure) == kind else None
        if isinstance(theirs.payload, list):
            return None
        decided = request.mappings.get(direction.lower()) or {}
        plan = dict((told or {}).get('plan') or {})
        side = 'request' if direction == 'REQUEST' else 'response'
        if told and told.get(side) and told[side]['format'] == kind and _fields_named(told[side]['payload'], kind) == _fields_named(theirs.payload, kind):
            theirs.fields = PartnerSide(**{key: told[side][key] for key in ('format', 'payload', 'fields')}).fields
        elif told:
            plan = {}
        if decided:
            plan[f'{side}_plan'] = {**(plan.get(f'{side}_plan') or {}), 'mappings': {**((plan.get(f'{side}_plan') or {}).get('mappings') or {}), **decided}}
        about = OnboardRequest(preset=preset['id'], use_learned=request.learn, run_tests=False, country=request.country or None, plan=plan or None,
                               **({'request': theirs} if direction == 'REQUEST' else {'response': theirs, 'request': _sent(asked)}))
        made = onboarding.build(direction, copy.deepcopy(sample), theirs, preset, None if failed and isinstance(failed.payload, list) else failed, about, user, db, beside=(headers, properties), entered=entered)
    except (HTTPException, ValueError, TypeError, KeyError, etree.XMLSyntaxError):
        return None  # The other way says what is wrong with the sample.
    data, before = made['result'], _names_in(sample)
    added = [name for name in _names_in(made['source']) if name not in before] if direction == 'REQUEST' else []
    notes = {}
    if direction == 'REQUEST':
        onboarding.with_ideas(theirs.fields, data['mappings'])
    for row in data['mappings']:
        reason = ('Our request has nothing like it' if direction == 'REQUEST' else 'The reply has nothing like it') if row['reason'] == matching.NOTHING else SAID.get(row['reason'], row['reason'])
        notes[row['target_field']] = {'confidence': row['confidence'], 'reason': reason, 'check': bool(row.get('check')), **({'suggestions': row['suggestions']} if row.get('suggestions') else {}), **({'ideas': row['ideas']} if row.get('ideas') else {})}
    text = lambda value: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
    part = Part(direction=direction, source_format=made['source_format'], target_format=made['target_format'], template=data['template'], source=text(made['source']), headers=headers, properties=properties, target=text(made['target']), notes=notes)
    return part, {'added': added, 'live_template': data.get('live_template'), 'learned': data.get('learned_match'), 'warnings': [w for w in data['warnings'] if 'no source mapping' not in w]}


def _fields_named(payload, kind):
    return {path_name(path) for path, _ in leaves(normalize(payload, kind))}


def _told(text, everything):
    """The API that a pasted text describes, with what it says about each field. None when it only has samples, or tells of several."""
    from app.transformations import document_plan
    from app.transformations.document_parser import parse_document
    try:
        found = parse_document('pasted.md', text.encode())
        one, = found['operations']
        if not any(field.get('description') for side in ('request', 'response') for field in (one[side] or {}).get('fields') or []):
            return None
        plan = document_plan.build(found, everything)
        return {**one, 'plan': next(iter(plan['operations']), None)}
    except (ValueError, TypeError, KeyError, etree.XMLSyntaxError):
        return None


def _sent(text):
    """What the partner receives, so that a number of it which comes back is known. None when there is no telling."""
    from app.schemas.onboarding import PartnerSide
    try:
        return PartnerSide(format=(kind := _format(text)), payload=json.loads(text) if kind == 'JSON' else text) if text.strip() else None
    except ValueError:
        return None


def _names_in(sample):
    return set() if isinstance(sample, str) else {path_name(path) for path, _ in leaves(normalize(sample, 'JSON'))}


def _side(direction, ours, partner, request, user, db, own=False, preset=None, failure='', asked='', told=None):
    """Generate one side: (its Part, what else there is to say about it). own: a person entered our sample, so nothing is changed in it.
    preset: the standard API that our sample is of. failure: what the partner answers when it goes wrong. asked: the request that is answered."""
    from app.schemas.workbench import Part
    if preset and not own and (made := _understood(direction, ours, partner, failure, preset, request, user, db, asked, told)):
        return made
    if own and direction == 'RESPONSE' and (form := answer_form.of(ours[0])):
        # A person entered our answer in the form of the organisation, so st, msgid and the others are known. Its fields stay the ones that were entered.
        standard = {'id': 'LookupDetails' if form == answer_form.LOOKUP else request.preset or 'ProcessTxn', 'name': '', 'custom': True, 'response': ours[0], 'status': answer_form.STATUS}
        if made := _understood(direction, ours, partner, failure, standard, request, user, db, asked, told, entered=True):
            return made
    sent = direction == 'REQUEST'
    added, (ours, headers, properties) = [], ours
    partner_format, own_format = _format(partner), 'XML' if isinstance(ours, str) and ours.lstrip().startswith('<') else 'JSON'
    if sent and isinstance(ours, dict) and not own:
        ours, added = with_bag(ours, partner, partner_format, db)
    source, target = ((own_format, ours), (partner_format, partner)) if sent else ((partner_format, partner), (own_format, ours))
    context = TransformationChatRequest(direction=direction, use_learned=request.learn, source={'format': source[0], 'payload': source[1]}, target={'format': target[0], 'payload': target[1]},
                                        mappings=request.mappings.get(direction.lower()) or {}, headers=headers, additionalProperties=properties)
    _, data = transformations.compose(context, user, db)
    if sent and isinstance(ours, dict) and not own:
        sample = realistic(ours, partner, partner_format, data['mappings'])
        if sample != ours:
            # Generated once more, because the conversions follow from the samples. What was decided stays: values we wrote ourselves prove nothing.
            ruled = {rule['target'] for rule in data['conditions']}
            decided = {row['target_field']: row['source_field'] for row in data['mappings'] if row['target_field'] not in ruled}
            again = context.model_copy(update={'source': context.source.model_copy(update={'payload': sample}), 'mappings': {**decided, **context.mappings}, 'conditions': data['conditions'], 'use_learned': False})
            data = {**data, 'template': transformations.compose(again, user, db)[1]['template']}
            context = again
    if not sent:
        # What the partner does not send is empty. The made-up values of our own sample must never reach a customer.
        samples = _named(json.dumps(ours) if not isinstance(ours, str) else ours, own_format)
        controlled = {rule['target'] for rule in data['conditions']}
        empty = {row['target_field']: '=' for row in data['mappings'] if not row['source_field'] and not row.get('fixed') and row['target_field'] not in controlled and samples.get(row['target_field']) not in ('', None)}
        if empty:
            decided = {row['target_field']: row['source_field'] for row in data['mappings'] if row['source_field']}
            again = context.model_copy(update={'mappings': {**decided, **empty}, 'conditions': data['conditions'], 'use_learned': False})
            data = {**data, 'template': transformations.compose(again, user, db)[1]['template'],
                    'mappings': [{**row, 'reason': 'The partner sends nothing like it, so it is empty'} if row['target_field'] in empty else row for row in data['mappings']]}
    notes = {}
    for row in data['mappings']:
        reason = ('Our request has nothing like it' if sent else 'The reply has nothing like it') if row['reason'] == matching.NOTHING else SAID.get(row['reason'], row['reason'])
        note = {'confidence': row['confidence'], 'reason': reason, 'check': bool(row.get('check')), **({'suggestions': row['suggestions']} if row.get('suggestions') else {})}
        if row['source_field'] in added and not row.get('check'):
            note.update(reason=f"{row['source_field']} was added to our request, because this partner needs it")
        notes[row['target_field']] = note
    text = lambda value: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
    part = Part(direction=direction, source_format=source[0], target_format=target[0], template=data['template'], source=text(context.source.payload), headers=headers, properties=properties, target=text(context.target.payload), notes=notes)
    return part, {'added': added, 'live_template': data.get('live_template'), 'learned': data['learned_match'], 'warnings': [w for w in data['warnings'] if 'no source mapping' not in w]}


def _request(direction, ours, partner, request, user, db, own=False, url='', method='', preset=None, told=None):
    """The request side with its address. What a GET sends stands in the address, and so does what a path has a place for."""
    kind = _format(partner)
    try:
        payload = json.loads(partner) if kind == 'JSON' else partner
    except ValueError:
        payload = partner
    address, parameters, sent = document_parameters.of_call(method, url, payload, body=method.upper() not in document_parameters.ASKS) if url else (url, [], None)
    if not parameters:
        return _side(direction, ours, partner, request, user, db, own=own, preset=preset, told=told)
    body, more = _side(direction, ours, partner, request, user, db, own=own, preset=preset, told=told) if sent is None else (None, None)
    given = ours if body is None else (json.loads(body.source) if body.source_format == 'JSON' else body.source, body.headers, body.properties)
    asked, about = _side(direction, given, json.dumps({one['name']: (sent or {}).get(one['name'], one['example']) for one in parameters}, ensure_ascii=False), request, user, db, own=own, preset=preset,
                         told=told and {**told, 'request': {'format': 'JSON', 'payload': {one['name']: '' for one in parameters}, 'fields': [{**{key: value for key, value in one.items() if key != 'in'}, 'path': one['name']} for one in told.get('parameters') or []]}})
    joined = {**about, **{key: [*about[key], *more[key]] for key in ('added', 'warnings')}} if more else about
    return address_work.joined(asked, body, address), joined


def opened(found, opco=''):
    """A pasted template or a whole Sculpt record, ready to work on."""
    from app.schemas.workbench import Part
    if found['kind'] == 'template':
        part = Part(**{k: found[k] for k in ('direction', 'source_format', 'target_format', 'template')})
        return {'kind': 'opened', 'sides': {part.direction.lower(): view(part, opco=opco)}, 'name': '', 'url': '', 'method': '', 'headers': {}}
    record = found['record']
    return {'kind': 'opened', 'sides': of_record(record, opco), 'name': str(record.get('flowName') or ''), 'url': str(record.get('url') or ''), 'method': str(record.get('httpMethod') or ''), 'headers': {}}


def _parts(record):
    """{side: Part} of a Sculpt template record."""
    from app.schemas.workbench import Part
    found = {}
    for side in sculpt.sides(record):
        source, headers, properties = sculpt.unwrap(side['source']) if side['side'] == 'request' else (side['source'], {}, {})
        empty = sculpt._empty(source, side['sourceFormat'])
        found[side['side']] = Part(direction=side['side'].upper(), source_format=side['sourceFormat'], target_format=side['targetFormat'], template=side['template'],
                                   source='' if empty else source, headers=headers, properties=properties, target=side['expected'], **({'url': str(record.get('url') or '')} if side['side'] == 'request' else {}))
    if 'request' not in found:
        # A GET without a request template: what it asks is in its address.
        source, headers, properties = sculpt.unwrap(record.get('requestInput'))
        alone = Part(template='', url=str(record.get('url') or ''), source='' if sculpt._empty(source, 'JSON') else source, headers=headers, properties=properties)
        if address_work.look(alone):
            found = {'request': alone, **found}
    return found


def of_record(record, opco=''):
    """Both sides of a Sculpt template record, each as a table with its live output."""
    return together({side: lambda part=part: view(part, opco=opco or str(record.get('tenantId') or '')) for side, part in _parts(record).items()})


def remember_record(record, user, db):
    for part in _parts(record).values():
        remember(part, user, db)


def _gone(db, opco, flow, tenant):
    """A template that is known from the last reading and cannot be read by its name: is it missing in the list of the country as well?"""
    if not any((live.opco, live.tenant, live.flow) == (opco, tenant, flow) for live in live_index.entries(db)):
        return False
    try:
        listed = service.search_templates(opco, flow, size=100)
    except HTTPException:
        return False
    return listed['last'] and not any(item['flowName'] == flow and (item['tenantId'] or opco) == tenant for item in listed['items'])


@traced('app.services.template_work.open_live', level=20)
def open_live(opco, flow, tenant='', db=None):
    """A live template by name: its record, both sides ready to work on, and what is worth a look in them."""
    params = {'id': flow, **({'tenantId': tenant} if tenant else {})}
    try:
        record = service.fetch('template', opco, params)
    except HTTPException as exc:
        if exc.status_code == 404 and db is not None and _gone(db, opco, flow, tenant or opco) and live_templates.forget(db, opco, tenant or opco, flow):
            raise HTTPException(404, f'{exc.detail} It was deleted since the live templates were last read.') from None
        raise
    sides = of_record(record, opco)
    return {'kind': 'live', 'opco': opco, 'params': {**params, 'tenantId': str(record.get('tenantId') or tenant or opco)}, 'record': records.hide(record), 'sides': sides, 'found': _worth(record, sides, db), **_family(record, flow, opco, db),
            'name': str(record.get('flowName') or flow), 'url': str(record.get('url') or ''), 'method': str(record.get('httpMethod') or '')}


def _family(record, flow, opco, db):
    from app.services import replicate
    return replicate.family(str(record.get('flowName') or flow), opco, db) if db is not None else {}


def _worth(record, sides, db):
    """What template_review says about this template, with the change that puts it right when there is one: [{'side', 'kind', 'field', 'text', 'fix': {'label', 'changes'}}]."""
    known, model = (live_templates.common(db), live_templates.base_model(db)) if db is not None else ({}, None)
    found = []
    for side, part in _parts(record).items():
        shown = sides.get(side)
        if not shown or shown['unreadable']:
            continue
        rows, ours = shown['rows'], known.get(part.direction) or {}
        uses = [row['source_field'] for row in rows if row['kind'] == 'field'] if side == 'request' else [row['target_field'] for row in rows]
        for one in [*template_review.look(part.direction, part.template, part.target_format, address=str(record.get('url') or ''), headers=record.get('headers')), *template_review.typos(part.direction, uses, known)]:
            fix, leaf = None, one['field'].split('.')[-1]
            if one['kind'] == 'always':
                given = {name: (parts_of(name), value) for name, value in _given(part).items()}
                tells = matching.indicator(given, model.indicators if model else ())
                says = [row for row in rows if row['kind'] == 'fixed' and matching.says_outcome(parts_of(row['target_field']), row['source_field'][1:])]
                if tells and says:
                    fix = {'label': f"Make it depend on {tells[0].split('.')[-1]}", 'changes': [{'target': row['target_field'], 'rule': matching.outcome(row['target_field'], row['source_field'][1:], tells)} for row in says]}
            elif one['kind'] == 'number':
                fix = {'label': 'Send it as it is', 'changes': [{'target': row['target_field'], 'source': row['source_field'], 'format': conversions.AS_IS} for row in rows if row['target_field'] == one['field'] and row['kind'] == 'field']}
            elif one['kind'] == 'typo':
                fix = {'label': f"Use {one['like']}", 'changes': [{'target': row['target_field'], 'source': one['like']} for row in rows if row['source_field'] == one['field']] if side == 'request' else [{'target': one['field'], 'rename': one['like'].split('.')[-1]}]}
            elif one['kind'] == 'beside':
                fix = {'label': f"Send it whenever {one['like'].split('.')[-1]} is there", 'changes': [{'target': row['target_field'], 'source': row['rule']['branches'][0]['from']} for row in rows if row['target_field'] == one['field'] and row.get('rule')]}
            elif one['kind'] == 'secret':
                fix = {'label': f'Pass it as addProps.{leaf}', 'changes': [{'target': one['field'], 'ask': f'addProps.{leaf}'}]}
            elif one['kind'] == 'bare':
                fix = {'label': 'Add the braces', 'changes': [], 'complete': True}
            found.append({'side': side, 'kind': one['kind'], 'field': one['field'], 'text': template_review.said(one, ours), 'fix': fix})
    return sorted(found, key=lambda one: list(template_review.KINDS).index(one['kind']))


def _body(request, live=None):
    """The record with the templates and samples of these parts in it."""
    body = {**(live if live is not None else service.blank('template', request.opco, {'flowName': request.name.strip()})), **request.values}
    for part in request.parts:
        side = part.direction.lower()
        text = lambda value: json.dumps(value, ensure_ascii=False) if value else ''
        fields = sculpt.fields(side, {'template': part.template, 'source': part.source, 'target': part.target, 'headers': text(part.headers), 'properties': text(part.properties), 'sourceFormat': part.source_format, 'targetFormat': part.target_format})
        if live is not None:
            template, sample, ideal, kind = sculpt.SIDES[side]
            same = _parts(live).get(side)
            made = part.made if part.made is not None else not (same and same.source.strip())
            if made or same and same.source == part.source and same.headers == part.headers and same.properties == part.properties:
                fields.pop(sample)  # A sample that was only made up for the page is not saved, and one that did not change stays as it is.
            if not part.target or same and same.target == part.target:
                fields.pop(ideal)
            if same and (same.source_format, same.target_format) == (part.source_format, part.target_format):
                fields.pop(kind)
            if not part.template.strip() and not str(live.get(template) or '').strip():
                fields.pop(template)
        body.update(fields)
        if side == 'request' and part.url and part.url != (live or {}).get('url'):
            body['url'] = part.url
    return body


@traced('app.services.template_work.draft', level=20)
def draft(request, user=None, db=None):
    """What saving these templates to Sculpt would change. Nothing is sent: /biller-ai/apply does that with the answer."""
    if not request.params.get('id') and not request.name.strip() and request.partner.strip():
        everything = presets.all_presets(user, db)
        api = request.api if request.api in everything else ''
        request = request.model_copy(update={'name': naming.compose(request.partner, request.opco, api, naming.usual(db, everything).get(api))})
    if request.params.get('id'):
        return draft_live(request, service.fetch('template', request.opco, request.params))
    result = service.draft_create('template', request.opco, _body(request), request.values)
    return {**result, 'name': request.name.strip(), 'lines': _lines({}, result['body']), 'warnings': [*_unfilled(request.parts), *(result.get('warnings') or [])]}


def _unfilled(parts):
    """Sculpt calls the address as it stands there, so a part that nothing fills goes out with its name instead of a value."""
    left = [name for part in parts for name in address_work.unfilled(part)]
    return [f"Nothing fills {' and '.join(left)} in the URL yet. The partner would get {'it' if len(left) == 1 else 'them'} like that."] if left else []


def draft_live(request, live):
    """The same for a template that is live, against what is live now."""
    now, same = lambda side: str(live.get(sculpt.SIDES[side][0] if side in sculpt.SIDES else side) or ''), lambda one, two: correct_bare_references(one)[0].split() == correct_bare_references(two)[0].split()

    def as_opened(part):
        """A side that was not touched here stays as it is live, also when somebody else changed it since it was opened. So does the address."""
        side = part.direction.lower()
        kept = {'template': now(side)} if side in request.was and same(part.template, request.was[side]) else {}
        if side == 'request' and part.url and part.url == request.was.get('url'):
            kept['url'] = now('url')
        return part.model_copy(update=kept)
    request = request.model_copy(update={'parts': [as_opened(part) for part in request.parts]})
    parts = [part if request.complete else part.model_copy(update={'template': as_live(part.template, str(live.get(sculpt.SIDES[part.direction.lower()][0]) or ''))}) for part in request.parts]
    result = service.draft_update('template', request.opco, request.params, records.hide(_body(request.model_copy(update={'parts': parts}), live)))
    other = [side for part in parts if (side := part.direction.lower()) in request.was and not same(now(side), request.was[side]) and not same(now(side), part.template)]
    moved = any(part.direction == 'REQUEST' and part.url and 'url' in request.was and now('url') not in (request.was['url'], part.url) for part in parts)
    if other or moved:
        what = ' and the '.join([*([' and the '.join(other) + (' template' if len(other) == 1 else ' templates')] if other else []), *(['URL'] if moved else [])]) + (' was' if len(other) + moved == 1 else ' were')
        result = {**result, 'warnings': [f'The {what} changed in Sculpt by somebody else after you opened it here. Saving replaces that change with what you have here. Look at the lines that go, or open the template again.', *result.get('warnings', [])]}
    if any(change['path'] == 'url' for change in result['changes']):
        result = {**result, 'warnings': [*_unfilled(parts), *result.get('warnings', [])]}
    # References without braces that are live like that. They are only completed when a person says so.
    return {**result, 'bare': sum(len(correct_bare_references(part.template)[1]) for part in parts), 'lines': _lines(live, result['body'])}


def _lines(before, after):
    old, new = ({**{side: str(record.get(fields[0]) or '') for side, fields in sculpt.SIDES.items()}, 'url': str(record.get('url') or '')} for record in (before, after))
    # A plain address is one value like the others of the record. One that is filled at run time is code.
    coded = address_template.is_code(old['url'] + new['url'])
    return {side: lines(old[side], new[side]) for side in (*sculpt.SIDES, *(('url',) if coded else ())) if old[side] != new[side]}


def as_live(template, live):
    """The template with every line that nobody changed exactly as it is live. The page completes references without braces, and that alone is no change."""
    whole, completed = correct_bare_references(live)
    old, full, new = live.splitlines(True), whole.splitlines(True), template.splitlines(True)
    if not completed or len(old) != len(full):
        return template
    return ''.join(line for tag, a, b, c, d in difflib.SequenceMatcher(None, full, new, autojunk=False).get_opcodes() for line in (old[a:b] if tag == 'equal' else new[c:d]))


def lines(before, after, around=2):
    """The changed lines of a text with a little of what is around them: [{'kind': '+', '-', ' ' or '…', 'text'}]."""
    old, new, found = before.splitlines(), after.splitlines(), []
    steps = difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    for at, (tag, a, b, c, d) in enumerate(steps):
        if tag == 'equal':
            same = old[a:b]
            # What follows a change, and what leads to the next one.
            first, last = same[:around] if at else [], same[-around:] if at < len(steps) - 1 else []
            if len(same) > len(first) + len(last):
                found += [(' ', t) for t in first] + [('…', '')] + [(' ', t) for t in last]
            else:
                found += [(' ', t) for t in same]
        else:
            found += [('-', t) for t in old[a:b]] + [('+', t) for t in new[c:d]]
    return [{'kind': kind, 'text': text[:400]} for kind, text in found[:400]]


def _or_why(job):
    """(what the job gives, ''), or (None, why not). A sample that cannot be read is no reason to throw the other side away."""
    try:
        return job(), ''
    except HTTPException as exc:
        return None, str(exc.detail)
    except (ValueError, TypeError, KeyError, etree.XMLSyntaxError) as exc:
        return None, str(exc) or 'This sample could not be read.'


@traced('app.services.template_work.build', level=20)
def build(request, user, db):
    """From whatever a person has of a partner to tested templates for both sides, with nothing asked that can be worked out."""
    from app.services.paste import readable, recognise
    told = None
    known = {'kind': 'samples', 'request': request.request, 'response': request.response, 'failure': request.failure, 'name': '', 'url': request.url, 'method': request.method, 'headers': {}}
    if request.text.strip():
        found = recognise(request.text)
        known = {**known, **{k: v for k, v in found.items() if v}}
        if found['kind'] in ('template', 'record'):
            return opened(found, request.country)
        if found['kind'] not in ('samples', 'curl'):
            return found
        told = _told(request.text, presets.all_presets(user, db)) if len(known['request']) + len(known['response']) + len(known['failure']) + 60 < len(request.text) else None
        if found.get('ours') and not request.ours and not (told and told['request'] and not known['request']):
            request = request.model_copy(update={'ours': {'request': found['ours']}})
    known.update({side: readable(known[side]) for side in ('request', 'response', 'failure') if known[side].strip()})
    if told:
        known.update({key: value for key, value in (('method', told['method']), ('url', told.get('templateUrl') or told['url'])) if value and not known[key].strip()})
        if not known['request'] and told['method'] in document_parameters.ASKS and told.get('templateUrl'):
            known['url'] = told['templateUrl']
    # What a GET sends stands in its address, so there is nothing else to paste.
    asks = known['method'].upper() in document_parameters.ASKS and bool(known['url'] and document_parameters.of_call(known['method'], known['url'])[1])
    if not known['request'] and not known['response'] and not asks:
        raise HTTPException(422, 'I need a sample of what the partner receives or returns: JSON, XML or field=value lines.')
    own = {side: _own(text, side) for side, text in request.ours.items() if text.strip()}
    everything = presets.all_presets(user, db)
    preset = everything.get(request.preset)
    entered = {side for side, (sample, *_) in own.items() if sample is not None}
    if preset is None and all(side in entered for side in ('request', 'response') if known[side].strip()):
        preset = None  # Both sides of ours are known, so none of the standard APIs is needed.
    elif preset is None:
        chosen = meant(known, everything, user, db) or presets.suggest(' '.join([known['name'], re.sub(r'https?://[^/]+', '', known['url'])]), everything) if known['name'] or known['url'] else None
        from app.services.field_learning import current_model
        model = current_model(user.id, db)
        chosen = chosen or (known['request'] and presets.suggest_by_fields(known['request'], _format(known['request']), everything, model)) or None
        preset = everything[chosen or _by_reply(known) or 'ProcessTxn']
    made, problems = {}, {}
    if told:
        # Which sample is which, the text says better than their order does.
        shown = lambda one: '' if not one or one.get('built') or isinstance(one['payload'], list) else one['payload'] if isinstance(one['payload'], str) else json.dumps(one['payload'], ensure_ascii=False)
        said = {'request': shown(told['request']), 'response': shown(told['response']), 'failure': shown(told['errorResponse'])}
        known.update(said if said['response'] and (said['request'] or not known['request']) else {})
    for side, direction in (('request', 'REQUEST'), ('response', 'RESPONSE')):
        partner = known[side]
        if not partner.strip() and not (side == 'request' and asks):
            continue
        sample, headers, properties = own.get(side) or (None, {}, {})
        ours = presets.copy_of(preset, side) if sample is None else sample, headers, properties
        made[side], problems[side] = _or_why(lambda: (_request if side == 'request' else _side)(direction, ours, partner, request, user, db, own=side in entered, preset=preset if side not in entered else None, told=told,
                                                                          **({'url': known['url'], 'method': known['method']} if side == 'request' else {'failure': known['failure'], 'asked': known['request']})))
    # Everything that has to be run is run at the same time.
    jobs = {side: lambda part=found[0], more=found[1]: _or_why(lambda: {**view(part), **more}) for side, found in made.items() if found}
    if known['failure'].strip() and made.get('response'):
        jobs['failure'] = lambda: _or_why(lambda: run(made['response'][0].model_copy(update={'source': known['failure']}))[1])
    shown = together(jobs)
    failed, _ = shown.pop('failure', (None, ''))
    problems = {side: why for side, why in {**problems, **{side: why for side, (_, why) in shown.items()}}.items() if why}
    sides = {side: result for side, (result, _) in shown.items() if result}
    if not sides:
        raise HTTPException(422, next(iter(problems.values()), 'These samples could not be read.'))
    if failed and 'response' in sides:
        _failed(sides['response'], known['failure'], failed)
    activity.step('workbench.built', 'Built from samples: ' + ', '.join(f"{side} with {len(v['rows'])} fields, {v['to_check']} to check" for side, v in sides.items()))
    used = preset and any(side not in entered for side in sides)
    return {'kind': 'built', 'preset': {'id': preset['id'], 'name': preset['name']} if used else None, 'sides': sides, 'problems': problems, 'name': known['name'], 'url': known['url'], 'method': known['method'], 'headers': known['headers']}


def meant(known, everything, user, db):
    """Which of our APIs this call of a partner is, found the way it is for an API in a document: by what is said of it, its name, address and fields."""
    from app.services import answer_form, document_choices
    from app.transformations import document_plan
    record = lambda text: {'format': (kind := _format(text)), 'payload': json.loads(text) if kind == 'JSON' else normalize(text, 'ISO') if kind == 'ISO' else text, 'page': None, 'fields': []} if text.strip() else None
    said = '\n'.join(filter(None, [known.get('title') or known['name'], f"{known['method']} {known['url']}".strip(), known['request'], known['response']]))
    try:
        item = {'name': known.get('title') or known['name'] or 'Operation 1', 'method': known['method'], 'url': known['url'], 'text': [said], 'headers': [], 'warnings': [], 'pictures': [],
                'request': record(known['request']), 'response': record(known['response']), 'errorResponse': record(known['failure'])}
        plan = document_plan.build({'operations': [item], 'text': said}, {key: answer_form.plain(one) for key, one in everything.items()}, document_choices.learned([item], user, db))
    except (ValueError, TypeError, KeyError, etree.XMLSyntaxError):
        return None  # What is wrong with the sample is said where it is built.
    found = [*plan['operations'], *plan['skipped']][0]
    return found.get('preset') or found.get('suggestion')


def _failed(side, failure, test):
    """What the failed reply gave through the same template. When our status says it failed, the rule needs no further look."""
    side['failure'], side['failure_output'] = failure, test['output'] or test['error']
    try:
        said = {name: text for name, (_, text) in fields_in(test['output'], side['target_format'])[1].items()}
    except (Unreadable, etree.XMLSyntaxError):
        return
    for row in side['rows']:
        if row.get('rule') and row.get('check') and str(said.get(row['target_field'])).lower() in (str(row['rule']['else']).lower(), 'rejected'):
            row.update(check=False, reason='Checked with the failed sample')
            side['notes'].get(row['target_field'], {}).update(check=False, reason='Checked with the failed sample')
    side['to_check'] = sum(bool(row.get('check')) for row in side['rows'])


def _by_reply(known):
    """Which standard API a reply alone belongs to."""
    if known['request'] or not known['response']:
        return None
    names = {w for name in _named(known['response'], _format(known['response'])) for w in words(name.split('.')[-1])}
    return 'LookupDetails' if names & {'name', 'due', 'outstanding', 'balance'} else 'ProcessTxn'


# ------------------------------------------------------------------ approval

@traced('app.services.template_work.approve', level=20)
def approve(request, user, db):
    """Remember how these templates map, from the templates themselves. No expected output is needed: the person looked at what they write."""
    saved = []
    for part in request.parts:
        if remember(part, user, db):
            saved.append(part.direction.lower())
    return {'saved': saved}


def remember(part, user, db):
    there = address_work.look(part)
    if there and there.address.changing:
        # What fills the parts of the address is remembered beside the message: the next API with parts of these names is filled the same way.
        asked = _remember(address_work.as_message(part, there), user, db)
        return _remember(part, user, db) or asked
    return _remember(part, user, db)


def _remember(part, user, db):
    given = _given(part)
    try:
        editor = _editor(part, given)
    except Unreadable:
        return False
    rows = describe(editor.now, editor.own_name)
    mappings = {row['target_field']: row['source_field'] for row in rows if row['kind'] in ('field', 'fixed', 'now', 'text') and row.get('format_label') != 'changed by the template'}
    conditions = [row['rule'] for row in rows if row.get('rule')]
    if not any(source and source[0] != '=' for source in mappings.values()) and not conditions:
        return False
    names = sorted({row['target_field'] for row in rows})
    checks = [[code, message] for _, _, code, message in editor.checks()]
    context = transformations.context_of(part.direction, part.source_format, part.target_format, [n for n in given if not n.startswith(('headers.', 'addProps.'))] or [s for s in mappings.values() if s and s[0] not in '=@'], names,
                                         [n for n in given if n.startswith(('headers.', 'addProps.'))])
    KnowledgeService(PostgresKnowledgeRepository(db)).learn_from_feedback(
        KnowledgeType.TRANSFORMATION_PATTERN, context.pop('key'),
        {'mappings': mappings, 'validations': [], 'conditions': conditions, 'filters': [], 'formats': {row['target_field']: row['format'] for row in rows if row.get('format')}, 'checks': checks}, user.id,
        metadata={**context, 'feedback_at': datetime.now(timezone.utc).isoformat(), 'status': 'confirmed', 'from': 'template', 'shown': _as_shown(part, mappings)})
    from app.services import field_lessons
    field_lessons.learn(part.direction, mappings, user, db)
    activity.step('learning.saved', f"Remembered how {len(mappings)} fields of a {part.direction.lower()} are filled")
    return True


def with_checks(built, last):
    """The template of a side that was just built, with the checks that this person saved for the same message: what was taken out stays out, and what was added is there again.

    A check of a field that is new in the document stays. One comes back only when everything that it looks at is there and our sample still passes with it."""
    template, direction, fmt = built['result']['template'], built['direction'], built['source_format']
    text = built['source'] if isinstance(built['source'], str) else json.dumps(built['source'], ensure_ascii=False)
    plain = lambda code, message: (re.sub(r'\s+', '', code), message)
    wanted = {plain(*one): one for one in last['checks']}
    try:
        editor = Editor(template, direction, fmt, built['target_format'], _named(text, fmt), _named(built['target'] if isinstance(built['target'], str) else json.dumps(built['target']), built['target_format']))

        def tried(code):
            """(the fields that a condition reads, is one of them missing, does it stop our sample)"""
            story = template_questions.Story(f'{editor.template[:min([start for start, *_ in editor.checks()], default=editor.before_all())]}<#if {code}>stops</#if>', text, direction, fmt, 'JSON')
            if story.mistake or not story.result.fine:
                return set(), True, True
            looked = {story.name(path): there for path, there in story.result.asked.items() if path not in ((), ('request',), ('inputRequest',))}
            return {name for name in looked if name in editor.given}, not all(looked.values()), 'stops' in story.result.output

        for start, end, code, message in reversed(editor.checks()):
            read = tried(code)[0]
            if plain(code, message) not in wanted and read and read <= set(last['known']):
                editor.settle(editor.put(start, end + (editor.template[end:end + 1] == '\n'), ''))
        have = {plain(code, message) for _, _, code, message in editor.checks()}
        for key, (code, message) in wanted.items():
            read, missing, stops = tried(code) if key not in have else (set(), True, True)
            if read and not missing and not stops:
                at = editor.before_all()
                editor.settle(editor.put(at, at, f'<#if {code}><#stop {literal(message)}></#if>\n'))
        story = template_questions.Story(editor.template, text, direction, fmt, built['target_format'])
        return editor.template if not story.mistake and story.result.fine else template
    except (Unreadable, Cannot, ValueError, etree.XMLSyntaxError):
        return template


def _as_shown(part, mappings):
    """The fixed values that are the ones of the partner's sample. For another API with the same fields they are the ones of its own sample."""
    wanted = _named(part.target, part.target_format)
    said = lambda value: str(value).lower() if isinstance(value, bool) else str(value)
    return sorted(name for name, source in mappings.items() if source[:1] == '=' and wanted.get(name) not in (None, '') and said(wanted[name]) == source[1:])


def kinds(value):
    return kind_of(value)
