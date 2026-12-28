"""Trying a template with other inputs than its sample.

What works with one sample can still fail with the next payment: the partner refuses, a field is missing, a name has quotes in it, an amount has
seven digits, a list is empty. The inputs are made of the sample that is there, so they look like real ones, and each says what should come of it.
Nothing is saved by a test.
"""
import copy
import json
import re

from fastapi import HTTPException
from lxml import etree

from app.biller_ai import sculpt
from app.core import activity
from app.core.observability import traced
from app.core.parallel import together
from app.services import address_work, template_work
from app.transformations import billing_terms, diagnostics, http_status, matching, roles, template_reader as reader
from app.transformations.address_template import PREFIX
from app.transformations.business_conditions import SAYS, check_test, chosen, holds, tests
from app.transformations.meaning import kind_of, words
from app.transformations.payload_scenarios import build_scenarios
from app.transformations.template_corrections import correct_bare_references
from app.transformations.template_edit import parts_of, shown_checks, spoken
from app.transformations.template_outline import _apart, _bare, describe
from app.transformations.template_reader import Unreadable
from app.transformations.workbench import normalize

MOST, AT_ONCE, MISSING = 24, 6, object()
TEXT = 'Jane "JJ" O\'Neil & Sons <Ltd>'
# Without one of these there is nothing to pay, so a request that lacks it must not be sent.
KEYS = ('phone', 'account', 'amount', 'our reference')
STOP = re.compile(r'<#stop\s+((?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[^>])*?)\s*/?>')


# ------------------------------------------------------------------ other inputs, made of the sample

def _put(node, parts, value):
    own = lambda node, part: str(part) if isinstance(node, dict) and isinstance(part, int) else part  # Field 39 of an ISO message is no place in a list.
    for at, part in enumerate(parts[:-1]):
        part = own(node, part)
        if isinstance(node, dict) and part not in node:
            node[part] = [] if isinstance(parts[at + 1], int) else {}
        node = node[part]
    last = own(node, parts[-1])
    if value is not MISSING:
        node[last] = value
    elif isinstance(node, dict):
        node.pop(last, None)
    else:
        node[last] = None


def _in_xml(text, changes):
    root = etree.fromstring(text.encode(), etree.XMLParser(resolve_entities=False, no_network=True))
    local = lambda tag: re.sub(r'^\{[^}]*\}', '', tag)
    for name, value in changes.items():
        node, parts = root, list(parts_of(name))[1:]  # The first is the document itself.
        while parts:
            tag, at = parts.pop(0), parts.pop(0) if parts and isinstance(parts[0], int) else 0
            if str(tag).startswith('@'):
                break
            node = [child for child in node if isinstance(child.tag, str) and local(child.tag) == local(tag)][at]
        if str(tag).startswith('@'):
            node.attrib.pop(tag[1:], None) if value is MISSING else node.set(tag[1:], str(value))
        elif value is MISSING:
            node.getparent().remove(node)
        else:
            node.text = str(value)
    return etree.tostring(root, encoding='unicode')


def _with(part, changes):
    """The sample with these values in it: {field: value, or MISSING}."""
    headers, properties, rest = copy.deepcopy(part.headers), copy.deepcopy(part.properties), {}
    ways = template_work._given(part).ways if any('.' in name for name in changes) else {}
    for name, value in changes.items():
        bag = {'headers': headers, 'addProps': properties}.get(name.split('.')[0]) if part.direction == 'REQUEST' else properties if name == http_status.name() else None
        if isinstance(bag, dict):
            _put(bag, (ways.get(name) or parts_of(name))[1:], value)
        else:
            rest[name] = value
    source = part.source
    if rest and part.source_format == 'XML':
        source = _in_xml(source, rest)
    elif rest:
        body = copy.deepcopy(normalize(source, part.source_format))
        for name, value in rest.items():
            _put(body, ways.get(name) or parts_of(name), value)
        source = _written(body, part.source_format)
    return {'source': source, 'headers': headers, 'properties': properties}


def _written(body, fmt):
    return '\n'.join(f'{key}={value}' for key, value in body.items()) if fmt == 'ISO' else json.dumps(body, ensure_ascii=False, indent=2)


# ------------------------------------------------------------------ what a condition gives

def _text(value):
    return str(value).lower() if isinstance(value, bool) else str(value)


def _number(value):
    try:
        return float(_text(value))
    except ValueError:
        return None


def _holds(test, value):
    """Is this comparison true for a field with this value?"""
    return holds(test, None if value is MISSING else value)


def _fitting(branch, sample):
    """A value for which this comparison is true."""
    operator, wanted = branch['operator'], branch.get('value')
    if operator == 'not_exists':
        return MISSING
    if operator in ('eq', 'gte', 'lte', 'starts'):
        return wanted
    if operator == 'in':
        return wanted[0]
    if operator in ('gt', 'lt') and _number(wanted) is not None:
        value = _number(wanted) + (1 if operator == 'gt' else -1)
        return int(value) if value == int(value) else value
    return sample if _holds(branch, sample) else 'OTHER'


def _refused(sample):
    """A code or a word like this one, that says something else."""
    if isinstance(sample, bool):
        return not sample
    if isinstance(sample, (int, float)):
        return 999
    return '9' * max(len(sample), 2) if re.fullmatch(r'\d{1,6}', str(sample)) else 'FAILED' if str(sample).isupper() else 'failed'


# ------------------------------------------------------------------ inputs worth trying

@traced('app.services.template_tests.suggested', level=20)
def suggested(part, opco=''):
    """[{'id', 'name', 'source', 'headers', 'properties', 'expect'}]. expect: works, stops with a text, or missing for a field that is left out; fields has what some outputs should be."""
    if not part.source.strip():
        part, _ = template_work.run(part, opco)
        part = part if part.source.strip() else part.model_copy(update={'source': '<root/>' if part.source_format == 'XML' else '{}', 'made': True})
    given = template_work._given(part)
    found = [{'name': 'A made-up sample' if part.made else 'The sample', **_with(part, {}), 'expect': {'kind': 'works', 'sample': not part.made}, 'required': True}]
    try:
        editor = template_work._editor(part, given)
        rows, checks, template = describe(editor.now, editor.own_name), editor.checks(), editor.template
    except Unreadable:
        rows, checks, template = [], [], part.template
    there = address_work.look(part, given)
    if there:
        rows = there.rows() + rows

    def add(name, changes, kind='works', **expect):
        try:
            found.append({'name': name, **_with(part, changes), 'expect': {'kind': kind, **expect}})
        except (KeyError, IndexError, TypeError, ValueError, etree.XMLSyntaxError):
            pass  # The sample has no place for it.

    plain = lambda name: re.sub(r'\.\d+(?=\.|$)', '.0', name)
    called = {}
    for name in {plain(name) for name in given}:
        called.setdefault(name.split('.')[-1], set()).add(name)

    def leaf(name):
        """The last part is enough when no other field ends the same way. What stands in a list is called like that: items[].code."""
        parts = parts_of(name)
        return spoken(plain(name)) if 0 in parts[:-1] else spoken('.'.join(map(str, parts[-2:]))) if len(called.get(name.split('.')[-1], ())) > 1 and len(parts) > 1 else str(matching.leaf(parts))
    ruled = _by_rules(rows, given, leaf, add)
    seen = _by_checks(part, template, checks, found)
    _by_guards(part, template, shown_checks(editor) if checks else [], checks, given, found)
    read = [name for row in rows for name in ([row['source_field']] if row['kind'] == 'field' else row.get('reads') or [])]
    used = list(dict.fromkeys(name for name in read or given if name in given))
    _by_kind(part, rows, given, used, ruled, leaf, add)
    # What takes part in the payment comes first. The partner's name for it says so as well as ours.
    about = {}
    for row in rows:
        if row['kind'] == 'field':
            about.setdefault(row['source_field'], [row['source_field']]).append(row['target_field'])
    key = lambda name: part.direction == 'REQUEST' and any((billing_terms.concept(parts_of(one)) or ('',))[0] in KEYS for one in about.get(name, [name]))
    for name in sorted(used, key=lambda name: not key(name))[:10]:
        if name not in ruled:
            add(f'Without {leaf(name)}', {name: MISSING}, 'missing', field=leaf(name), key=key(name), outputs=[spoken(row['target_field']) for row in rows if row['kind'] == 'field' and row['source_field'] == name][:3])
    _by_branches(part, template, seen, found)
    return [{'id': str(n), **one} for n, one in enumerate(found[:MOST])]


def _by_rules(rows, given, leaf, add):
    """One input for every branch of a condition, one for anything else, and one without each field that it asks for. The table says what comes of each."""
    rules, asked, tried = [row for row in rows if row.get('rule')], {}, [{}]
    for row in rules:
        for branch in row['rule']['branches']:
            for test in tests(branch):
                asked.setdefault(test['field'], []).append(test)
    value_of = lambda name: 200 if name == http_status.name() and name not in given else given.get(name, MISSING)
    alike = lambda one, other: one is other or MISSING not in (one, other) and _text(one) == _text(other)
    called = lambda name: 'HTTP status' if name == http_status.name() else leaf(name)

    def attempt(changes):
        changes = {name: value for name, value in changes.items() if not alike(value, value_of(name))}
        if len(tried) > 14 or any(set(one) == set(changes) and all(alike(one[name], changes[name]) for name in one) for one in tried):
            return
        tried.append(changes)

        def at(name):
            value = changes.get(name, value_of(name))
            return None if value is MISSING else value
        fields = {}
        for row in rules:
            value, source = chosen(row['rule'], at)
            if not source:
                fields[row['target_field']] = value
            elif not any(one.get(key) for one in [row['rule'], *row['rule']['branches']] for key in ('format', 'else_format')):
                fields[row['target_field']] = '' if at(source) is None else at(source)
        add(' and '.join(f'{called(name)} is missing' if value is MISSING else f'{called(name)} is {_text(value) or "empty"}' for name, value in changes.items()), changes, fields=fields)
    for row in rules:
        for branch in row['rule']['branches']:
            wanted = [test for test in tests(branch) if not _holds(test, value_of(test['field']))]
            attempt({test['field']: _fitting(test, value_of(test['field'])) for test in (wanted[:1] if branch.get('any') else wanted)})
    for field, comparisons in list(asked.items())[:5]:
        sample = value_of(field)
        attempt({field: _refused('' if sample is MISSING else sample) if field != http_status.name() else 500})
        if field != http_status.name() and any(test['operator'] in ('exists', 'not_exists') for test in comparisons):
            attempt({field: MISSING})
    return set(asked)


def _states(part):
    body = normalize(part.source, part.source_format)
    return body, copy.deepcopy(part.headers), copy.deepcopy(part.properties)


def _probes(part, template):
    """{condition: an input for which it is true}, as far as that can be worked out."""
    if part.source_format == 'XML':
        return {}
    try:
        scenarios, _ = build_scenarios(template, *_states(part), part.direction, lambda body: body, [], None, part.source_format)
    except (ValueError, TypeError, KeyError):
        return {}
    found = {}
    for one in scenarios:
        body, headers, properties = one['input_payload'], {}, {}
        if part.direction == 'REQUEST':
            body, headers, properties = body['inputRequest'], body['inputHeaders'], body['additionalProperties']
        found.setdefault(' '.join(one['description'].split()), {'source': _written(body, part.source_format), 'headers': headers, 'properties': properties})
    return found


def _by_checks(part, template, checks, found):
    """An input that each check should stop. Returns the probes, and which conditions are taken care of."""
    probes, done = _probes(part, template), set()
    for *_, code, message in checks[:6]:
        condition = ' '.join(code.split())
        done.add(condition)
        if condition in probes:
            found.append({'name': f'Stopped: {message}', **probes[condition], 'expect': {'kind': 'stops', 'text': message}})
    return {condition: probe for condition, probe in probes.items() if condition not in done}


def _by_kind(part, rows, given, used, ruled, leaf, add):
    """Lists that are empty or long, an amount with seven digits, and quotes in a text."""
    lists = list(dict.fromkeys(name[:dot.start()] for name in used for dot in re.finditer(r'\.0(?=\.|$)', name)))
    if part.source_format == 'JSON' and lists:
        body = normalize(part.source, 'JSON')
        for name in lists[:2]:
            node = body
            try:
                for step in given.ways.get(name) or parts_of(name):
                    node = node[str(step) if isinstance(node, dict) else step]
            except (KeyError, IndexError, TypeError):
                continue
            if isinstance(node, list):
                add(f'{leaf(name)} is empty', {name: []})
                add(f'{leaf(name)} has 3 items', {name: (node * 3)[:3]})
    amounts = [name for name in used if name not in ruled and '.0' not in name and _number(given[name]) is not None and not isinstance(given[name], bool)
               and (roles.role(parts_of(name), given[name])[0] == 'amount' or isinstance(given[name], float))]
    if amounts:
        value = given[amounts[0]]
        add(f'{leaf(amounts[0])} is 1234567', {amounts[0]: 1234567.0 if isinstance(value, float) and value != int(value) else 1234567 if not isinstance(value, str) else '1234567'}, plain=True)
    said = lambda name: isinstance(given[name], str) and re.search(r'[A-Za-z]{2}', given[name]) and kind_of(given[name], parts_of(name)) in ('', 'text') and (
        ' ' in given[name].strip() or set(words(matching.leaf(parts_of(name)))) & {'name', 'description', 'note', 'message', 'reason', 'text', 'narration', 'remark', 'address'})
    texts = [name for name in used if name not in ruled and '.0' not in name and said(name)][:5]
    if texts:
        fields = {row['target_field']: TEXT for row in rows if row['kind'] == 'field' and row['source_field'] in texts and not row.get('format_label')}
        add('Quotes, & and < in ' + (leaf(texts[0]) if len(texts) == 1 else 'the texts'), {name: TEXT for name in texts}, fields=fields)


def _by_guards(part, template, shown, checks, given, found):
    """For a check that depends on a condition: one input that it stops, and one that is just as wrong but where the condition is not met."""
    value_of = lambda name: 200 if name == http_status.name() and name not in given else given.get(name, MISSING)

    def met(when, yes):
        """What has to change for this condition to be met, or not."""
        asked = tests(when)
        if yes:
            wanted = [one for one in asked if not _holds(one, value_of(one['field']))]
            return {} if when.get('any') and len(wanted) < len(asked) else {one['field']: _fitting(one, value_of(one['field'])) for one in (wanted[:1] if when.get('any') else wanted)}
        holding = [one for one in asked if _holds(one, value_of(one['field']))]
        if not when.get('any') and len(holding) < len(asked):
            return {}
        other = lambda one: next(value for value in (_refused('' if value_of(one['field']) is MISSING else value_of(one['field'])), 0, 10 ** 9, MISSING) if not _holds(one, value))
        return {one['field']: 'x' if one['operator'] == 'not_exists' else other(one) for one in (holding if when.get('any') else holding[:1])}
    for one, (*_, code, message) in list(zip(shown, checks))[:6]:
        if not one.get('when') or any(probe['name'] == f'Stopped: {message}' for probe in found) and one['whole']:
            continue
        base = part
        if not one['whole']:
            # The input that the check itself refuses, whatever the condition says.
            own = _apart(code, '&&')[1]
            probe = _probes(part, template.replace(code, own, 1)).get(' '.join(own.split()))
            field = re.match(r'[(!]*(body[\w.\[\]"\'-]+)', own)
            field = next((name for name in given if field and name.split('.')[-1] == _field(field[1]).split('.')[-1]), None)
            limit = re.search(r'\?(?:number|length) (gt|lt) (-?\d+(?:\.\d+)?)\)', own)
            if probe:
                base = part.model_copy(update={key: probe[key] for key in ('source', 'headers', 'properties')})
            elif field and limit and '?number' in own:
                base = part.model_copy(update=_with(part, {field: _fitting({'operator': limit[1], 'value': float(limit[2])}, None)}))
            elif field:
                base = part.model_copy(update=_with(part, {field: MISSING}))
            else:
                continue
        try:
            if not any(probe['name'] == f'Stopped: {message}' for probe in found):
                found.append({'name': f'Stopped: {message}', **_with(base, met(one['when'], True)), 'expect': {'kind': 'stops', 'text': message}})
            if not one['whole']:
                found.append({'name': f'Not stopped: {message.split(" when ")[0]}, but not when {one["when_text"]}', **_with(base, met(one['when'], False)), 'expect': {'kind': 'passes'}})
        except (KeyError, IndexError, TypeError, ValueError, etree.XMLSyntaxError):
            continue  # The sample has no place for it.


def _by_branches(part, template, probes, found):
    """Parts of the template that are only there under a condition."""
    for condition, probe in list(probes.items())[:6]:
        if condition.startswith('All earlier') or any(one['source'] == probe['source'] and one['headers'] == probe['headers'] and one['properties'] == probe['properties'] for one in found):
            continue
        found.append({'name': f'When {_said(condition)}', **probe, 'expect': {'kind': 'works'}})


# ------------------------------------------------------------------ running them

def _about(error):
    """The expression that an error of FreeMarker is about."""
    return next((_bare(re.sub(r'\s*\[in template .*$', '', line.strip()[3:])) for line in str(error).splitlines() if line.strip().startswith('==>')), '')


def _blames(error, field):
    """Did it fail because this field is missing? A renderer that does not say what it was about gets the benefit of the doubt."""
    about = _about(error)
    return field in (about or error) or not about and not re.search(r'(?i)not valid|convert|number|syntax|encountered', str(error))


def _first(error):
    """What a person needs of an error: its first line, and what it was about."""
    lines, about = [line.strip() for line in str(error).splitlines() if line.strip()], _about(error)
    unread = re.match(r'(The (?:saved sample|input|output)) is not valid (JSON|XML)', lines[0]) if lines else None
    if unread:
        place = re.search(r'line (\d+)', lines[0])
        return f"{unread[1].replace('saved sample', 'input')} is not valid {unread[2]}" + (f", see line {place[1]}{' of what it writes' if 'output' in unread[1] else ''}" if place else '')
    line = re.sub(r'^The saved sample', 'The input', lines[0]) if lines else 'The template could not be run.'
    if about and 'null or missing' in line:
        return f'{_field(about)} is missing in the input'
    return f'{line.rstrip(":")}: {about}' if about and about not in line else line


def _field(expression):
    """body.request.payer.msisdn?string is payer.msisdn."""
    return re.sub(r'^body\.(?:request\.)?', '', re.sub(r'[?!].*$', '', expression, flags=re.S).strip('() '))


def _said(condition):
    """A condition for a person, when it is a simple one."""
    condition = _bare(condition)
    simple = re.fullmatch(r'(!?)\(?([\w.\[\]"]+)\)?(\?\?|\?has_content)', condition)
    if simple:
        return f'{_field(simple[2])} is {"missing" if simple[1] else "there"}'
    return re.sub(r'\bbody\.(?:request\.)?', '', condition)[:80]


NULL = re.compile(r'\$\{([^{}]*)\}')


def _fixes(part, tried, error, given, left_out=''):
    """[{'title', 'before', 'after', 'start', 'end', 'line'}]: changes of the template that could put this right. A person decides.
    left_out: this field is missing on purpose, so no other one is meant."""
    text, about, found = part.template, _about(error) or left_out, []

    def add(title, start, end, after):
        found.append({'title': title, 'before': text[start:end], 'after': after, 'start': start, 'end': end, 'line': text.count('\n', 0, start) + 1})
    # 1500 as 1,500 is no JSON where it stands without quotes.
    commas = part.target_format == 'JSON' and 'not valid JSON' in error and 'input' not in error and any(isinstance(value, (int, float)) and abs(value) >= 1000 for value in given.values()) and re.search(r'[:\[,]\s*\$\{(?![^}]*\?c\b)', text)
    if (re.search(r'\d,\d{3}|1,234', error) or commas) and 'number_format' not in text:
        add('Write numbers without commas, everywhere in the template', 0, 0, '<#setting number_format="computer">\n')
        return found
    others = diagnostics.suggest(text, tried.source, part.source_format, part.target_format, error, part.direction, tried.properties, tried.headers)
    if about and (left_out or 'null or missing' in error):
        for one in others:
            if one['category'] == 'mapping' and not left_out:
                add('Read ' + _field(one['after'].strip('${}')) + ' instead', one['start'], one['end'], one['after'])
        for one in NULL.finditer(text):
            if about in one[1] and '!' not in one[1]:
                quoted = part.target_format != 'JSON' or text[one.start() - 1:one.start()] == '"' or text[one.end():one.end() + 1] == '"'
                add(f'Leave it empty when {left_out or _field(about)} is missing', one.start(), one.end(), '${(' + one[1].strip() + ')!' + ('' if quoted else '"null"') + '}')
        return found
    if 'trailing comma' in error:
        wanted = [one for one in others if one['category'] == 'collection']
    elif 'not valid' in error and 'input' not in error and 'sample' not in error:
        # Only where something is written that needs it.
        special = re.compile(r'[&<>]' if part.target_format == 'XML' else r'["\\\n\r\t]')
        odd = {name for name, value in given.items() if special.search(str(value))}
        for start, end, code in _unescaped(part, given, odd):
            add('Escape ' + _field(code) + ', so that quotes in it do no harm' if part.target_format == 'JSON' else f'Escape {_field(code)}, so that & and < in it do no harm', start, end,
                '${' + (f'({code})' if re.search(r'[^\w.]', code) and _bare(code) == code else code) + ('?json_string}' if part.target_format == 'JSON' else '?xml}'))
        wanted = [] if found else [one for one in others if one['title'].startswith('Escape') and any(name.split('.')[-1] in one['before'] for name in odd)]
    else:
        wanted = [one for one in others if one['category'] == 'initialization' or one['title'].startswith('Use the native')]
    for one in wanted:
        add(one['title'], one['start'], one['end'], one['after'])
    return found


def _unescaped(part, given, odd):
    """(start, end, expression) of every value that is written as it comes, although one of these fields can have something in it that breaks the output."""
    try:
        editor = template_work._editor(part, given)
    except Unreadable:
        return []
    found = []
    for row in editor.now.rows:
        for value, origin in row.marks if row.how in ('direct', 'changed', 'combined') and row.fmt in ('JSON', 'XML') else ():
            if not origin or origin[4] or part.template[origin[0]:origin[0] + 2] != '${' or re.search(r'\?(?:json_string|js_string|xml|html|xhtml|c|url)\b', origin[2]) or row.fmt == 'JSON' and not row.quoted:
                continue
            if any((name := reader._source(path, part.direction)) and editor.own_name(name) in odd for path in value.paths) and (origin[0], origin[1]) not in [one[:2] for one in found]:
                found.append((origin[0], origin[1], origin[2].strip()))
    return found


def _run(part, one):
    tried = part.model_copy(update={'source': one.source, 'headers': one.headers, 'properties': one.properties, 'made': False})
    there = address_work.look(tried)
    if tried.source.strip() and (there or tried.direction == 'REQUEST' and part.url and address_work.writes_nothing(part.template)):
        done = template_work.with_address(tried, there, address_work.writes_nothing(part.template))
    elif tried.source.strip():
        whole, _ = correct_bare_references(part.template)
        done = sculpt.render(whole, part.direction, tried.source, tried.headers, http_status.bag(tried.properties, whole) if part.direction == 'RESPONSE' else tried.properties, part.source_format, part.target_format)
    else:
        done = {'status': 'failed', 'error': 'The input is empty.', 'output': '', 'note': ''}
    status, error, expect = done['status'], done['error'], one.expect or {}
    stops = [message for message in (''.join(re.findall(r'"((?:\\.|[^"\\])*)"', text)).replace('\\"', '"') for text in STOP.findall(part.template)) if message]
    stopped = next((message for message in stops if message in error), '') if status == 'failed' else ''
    made = {**{PREFIX + name: value for name, value in template_work._written(done.get('parts') or '', 'JSON').items()}, **template_work._written(done['output'], part.target_format)}
    ok, said, fixes = _judged(part, expect, status, error, done['output'], stopped, done['note'], made)
    if (ok is False or ok is None and status == 'failed') and not stopped and not (there and part.template.strip() == ''):
        fixes = _fixes(part, tried, error if status == 'failed' else said, template_work._given(tried), str(expect.get('field') or '') if expect.get('kind') == 'missing' else '')
    return {'id': one.id, 'status': 'stopped' if stopped else status, 'ok': ok, 'said': said, 'error': re.sub(r'^The saved sample', 'The input', error), 'output': done['output'], 'url': done.get('url') or '', 'fixes': fixes[:3],
            'values': {name: None if value is None else _text(value) for name, value in list(made.items())[:300]} if status == 'passed' else {}}


def _judged(part, expect, status, error, output, stopped, note, made):
    """(is it as it should be, in one sentence, no fixes). ok is None when nobody can say."""
    kind = expect.get('kind', '')
    if status == 'untested':
        return None, note or 'It could not be run.', []
    if kind == 'own':
        return _as_wanted(expect, status, error, stopped, made)
    if kind == 'stops':
        return bool(stopped), 'Stopped, as it should be' if stopped else 'It was not stopped' if status == 'passed' else _first(error), []
    if kind == 'missing' and status == 'failed' and (stopped or _blames(error, str(expect.get('field')).split('.')[-1])):
        if stopped or expect.get('key'):
            return True, f'Stopped: {stopped}' if stopped else 'Nothing is sent without it', []
        return None, f'It fails when {expect["field"]} is missing', []  # Whether that can happen, only a person knows.
    if stopped and expect.get('plain'):
        return True, f'Stopped: {stopped}', []  # A check for the amount does what it is for.
    if status == 'failed':
        return False if kind else bool(stopped), f'Stopped by a check: {stopped}' if stopped else _first(error), []
    if kind == 'failure':
        name, good = str(expect.get('field') or ''), expect.get('good')
        if name in made and good not in (None, '') and _alike(made[name] or '', good):
            return False, f'The partner refuses, and {spoken(name)} is still {_text(good)}', []
        return True, f'{spoken(name)} is {made[name] or "empty"}' if name in made else 'Works', []
    if kind == 'missing':
        empty = [name for name in expect.get('outputs') or [] if not next((value for target, value in made.items() if spoken(target) == name), '')]
        return True, f'Works, and {" and ".join(empty)} {"is" if len(empty) == 1 else "are"} empty' if empty else 'Works', []
    wrong = [f'{spoken(name)} is {made.get(name) or "empty"}, not {_text(value) or "empty"}' for name, value in (expect.get('fields') or {}).items() if value is not None and name in made and not _alike(made[name], value)]
    if wrong:
        return False, '. '.join(wrong[:2]), []
    if expect.get('plain') and (re.search(r'1,234,567', output) or any('1,234,567' in str(value) for value in made.values())):
        return False, 'The amount is written as 1,234,567', []
    if (expect.get('sample') or not kind) and part.target.strip():
        different = sculpt._differences(output, part.target, part.target_format)
        if different:
            return None, f'Works. Compared with the sample, {different[0]}' + (f', and {len(different) - 1} more' if len(different) > 1 else ''), []
    return True, 'Works', []


def _as_wanted(expect, status, error, stopped, made):
    """A test case that a person wrote: it says whether it works or stops, and what stands in the output."""
    if expect.get('stops'):
        said = str(expect.get('text') or '').strip()
        if status != 'failed':
            return False, 'It should stop, and it works', []
        about = stopped or _first(error)
        return (True, f'Stopped, as it should be: {about}', []) if said.lower() in (error + about).lower() else (False, f'It stops with another message: {about}', [])
    if status == 'failed':
        return False, f'Stopped by a check: {stopped}' if stopped else _first(error), []
    wrong, checks = [], [one for one in expect.get('checks') or [] if isinstance(one, dict) and one.get('field')]
    for one in checks[:200]:
        name, operator, value = str(one['field']), one.get('operator') or 'eq', one.get('value')
        is_ = made.get(name)
        try:
            check_test({'field': name, 'operator': operator, 'value': value})
        except ValueError:
            return False, f'The check of {spoken(name)} is not complete', []
        fine = is_ in (None, '') if operator == 'eq' and value == '' else _alike(is_ or '', value) if operator == 'eq' else holds({'operator': operator, 'value': value}, is_)
        if not fine:
            wrong.append(f'{spoken(name)} is {is_ or ("empty" if name in made else "not in the output")}' + ('' if 'exists' in operator else f', and should be {SAYS[operator][3:] + " " if operator != "eq" else ""}{", ".join(map(_text, value)) if isinstance(value, list) else _text(value) or "empty"}'))
    if wrong:
        return False, '. '.join(wrong[:3]) + (f'. And {len(wrong) - 3} more' if len(wrong) > 3 else ''), []
    return True, f'As it should be, {len(checks)} {"value" if len(checks) == 1 else "values"} checked' if checks else 'Works', []


def _alike(made, value):
    return made == _text(value) or _number(made) is not None and _number(made) == _number(value)


@traced('app.services.template_tests.run', level=20)
def run(request):
    """What the template writes for each of these inputs, and whether that is as it should be. Without inputs: those worth trying."""
    part = request.part
    if not part.template.strip() and not (part.direction == 'REQUEST' and part.url):
        raise HTTPException(422, 'There is no template to test yet.')
    if not request.inputs:
        return {'inputs': suggested(part, request.opco), 'runs': []}
    runs = []
    for start in range(0, len(request.inputs), AT_ONCE):
        some = request.inputs[start:start + AT_ONCE]
        done = together({n: lambda one=one: _run(part, one) for n, one in enumerate(some)})
        runs += [done[n] for n in range(len(some))]
    wrong = sum(one['ok'] is False for one in runs)
    activity.step('template.tried', f"Tried a {part.direction.lower()} template with {len(runs)} {'input' if len(runs) == 1 else 'inputs'}: " + (f'{wrong} not as expected' if wrong else 'all as expected'))
    return {'inputs': [], 'runs': runs}
