"""Contracts that follow the organisation's own documentation standard: the same tables and the same parts for every API, whoever the partner is.

Such a contract names its APIs in a list, and says about each of them the method, the path, the schemas and what comes back in which case. It also holds the settings of the
biller. What is not written in this form is read by document_sections.py, as every other document. Nothing is taken from a contract that is not written in it.
"""
import json
import re

from app.transformations.document_payloads import new_operation

LABEL = re.compile(r'(?i)^(purpose|domain|base domain|method|path|endpoint|headers?|trigger|operational rule)\s*:\s*(.*)$')
SCHEMA = re.compile(r'(?i)^(?:decrypted\s+|sample\s+)?(request|response)\s+(?:schema|body|payload|sample)\s*:?$')
CASES = re.compile(r'(?i)^use\s*-?\s*cases?(?:\s+scenarios?)?$|^scenarios?$')
METHOD = r'(GET|POST|PUT|PATCH|DELETE)'
# What the standard says that we do in a case, and what that makes of the payment. The first that is found counts.
OUTCOMES = (('QUEUED', r'\b(?:queued?|enqueue|keep\s+(?:it\s+)?pending|schedule\s+next|poll(?:ing)?|reconcil\w*)\b'),
            ('REJECTED', r'\b(?:fail(?:ed|s|ure)?|reject(?:ed|s)?|declined?|timed?\s+out|expired?|close\s+transaction)\b'),
            ('PROCESSED', r'\b(?:processed|success(?:ful(?:ly)?)?|credit(?:ed)?|completed?|store|cache|reuse|reversed)\b'))


def _clean(text):
    return re.sub(r'\s+', ' ', re.sub(r'(?<=\w)-\s*\n\s*(?=\w)', '-', str(text or '').replace('`', ' '))).strip()


def _address(text):
    """An address or a path that a narrow column broke over its lines."""
    return re.sub(r'\s+', '', str(text or '').replace('`', ''))


def _filled(row):
    return [cell for cell in row if (cell or '').strip()]


def _tables(blocks):
    """[(index of the block, title row, rows)]: a table goes on when the next block, on the next page, is one of the same width without a title."""
    found = []
    for at, block in enumerate(blocks):
        if block.kind != 'table':
            continue
        rows, start = block.rows, 0
        while start < len(rows):
            # A table that was read together with the text around it: its title is the first row that has at least two short cells.
            title = next((i for i in range(start, len(rows)) if len(_filled(rows[i])) >= 2 and all(len(c) < 60 for c in _filled(rows[i]))), None)
            if title is None:
                break
            goes_on = not start and rows and not _filled(rows[0]) and found and len(rows[title]) == len(found[-1][1]) and not re.search(r'(?i)^(?:use\s*case|field|api name)$', _clean(rows[title][0]))
            if goes_on:
                found[-1][2].extend(rows)
            else:
                found.append((at, [_clean(c) for c in rows[title]], list(rows[title + 1:])))
            break
    return found


def _named(title, *patterns):
    """The columns of a table by what their titles say, or None when one is missing. The words of a cell that lost its first or last letters still count."""
    places = []
    for pattern in patterns:
        at = next((i for i, cell in enumerate(title) if i not in places and re.search(pattern, cell, re.I)), None)
        if at is None:
            return None
        places.append(at)
    return places


def settings_of(blocks):
    """{name of a setting: what stands beside it, or {column: value} when there is one for each environment}."""
    found = {}
    for _, title, rows in _tables(blocks):
        pair = _named(title, r'^(?:field|configuration parameter|parameter|item|behaviou?r item|account type)$', r'^(?:value|specification|uat)$')
        if not pair or _named(title, r'mapped to'):
            continue
        name, value = pair
        live = _named(title, r'^prod(?:uction)?$')
        for row in rows:
            key = _clean(row[name]) if name < len(row) else ''
            if not key or len(key) > 60 or value >= len(row) or not _clean(row[value]):
                continue
            read = (lambda text: _address(text) if re.match(r'\s*`?\s*(?:https?://|/)', text or '') else _clean(text))
            found.setdefault(key, {'UAT': read(row[value]), 'PROD': read(row[live[0]]) if live[0] < len(row) else ''} if live else read(row[value]))
    for _, title, rows in _tables(blocks):
        # Who asks for the payment stands in the list of components, and in no table of settings.
        if pair := _named(title, r'^layer$', r'^component$'):
            for row in rows:
                if max(pair) < len(row) and re.fullmatch(r'(?i)channels?', _clean(row[pair[0]])) and _clean(row[pair[1]]):
                    found.setdefault('Channels', _clean(row[pair[1]]))
    return found


def inventory(blocks):
    """[(name, method, path, purpose)] of the list of APIs, in its order."""
    for _, title, rows in _tables(blocks):
        columns = _named(title, r'^api(?:\s+name)?$', r'method|path|endpoint', r'purpose|description')
        if not columns:
            continue
        found = []
        for row in rows:
            name, call, purpose = (_clean(row[at]) if at < len(row) else '' for at in columns)
            method = re.match(METHOD + r'\b\s*(.*)', call)
            if name and method:
                found.append((name, method[1], _address(method[2]), purpose))
        if found:
            return found
    return []


def fits(blocks):
    """Is this one of ours? It lists its APIs, and has the parts of the standard for at least one of them."""
    apis = inventory(blocks)
    if not apis:
        return False
    lines = [line.strip() for block in blocks if block.kind != 'table' for line in block.text.split('\n')]
    says = lambda word: any((LABEL.match(line) or [None, ''])[1].lower() == word for line in lines)
    return says('method') and says('path') and any(SCHEMA.match(line) for line in lines)


def whole(cell, width):
    """A sample that a narrow column broke. A full line was cut anywhere; a shorter one ended at a space, which only matters inside of a text."""
    text, quoted = '', False
    lines = (cell or '').split('\n')
    for at, line in enumerate(lines):
        text += line
        quoted ^= len(re.findall(r'(?<!\\)"', line)) % 2 == 1
        if quoted and at + 1 < len(lines) and len(line) < width and not line.endswith('"'):
            text += ' '
    return text.strip()


def _json(text):
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, (dict, list)) else None


def _schema(lines):
    """The first sample in these lines, without the numbers that the page prints beside it. (sample, how many lines it takes), or (None, 0)."""
    text = ''
    for at, line in enumerate(lines):
        text += re.sub(r'^\s*\d{1,3}\s+(?=["{}\[\]])', '', line) + '\n'
        if at == 0 and not text.lstrip().startswith(('{', '[')):
            return None, 0
        value = _json(text)
        if value is not None:
            return value, at + 1
    return None, 0


def _cases(rows, title):
    """[{name, request, response, action, outcome}] of a table of use cases. A row without a name goes on with the one above it, over the end of a page."""
    columns = _named(title, r'use\s*-?case|scenario', r'^request', r'^response', r'handling|outcome|action|acti$|result')
    if not columns:
        return []
    merged = []
    for row in rows:
        cells = [(row[at] or '') if at < len(row) else '' for at in columns]
        if not any(cell.strip() for cell in cells):
            continue
        if cells[0].strip() or not merged:
            merged.append(cells)
        else:
            merged[-1] = [one + ('\n' if one and other else '') + other for one, other in zip(merged[-1], cells)]
    found = []
    width = max((len(line) for row in merged for cell in row[1:3] if cell.lstrip().startswith(('{', '[')) for line in cell.split('\n')), default=0)
    for name, request, response, action in merged:
        action = _clean(action)
        outcome = next((kind for said in (action, _clean(name)) for kind, words in OUTCOMES if re.search(words, said, re.I)), None)
        found.append({'name': _clean(name), 'request': _json(whole(request, width)), 'response': _json(whole(response, width)), 'said': '' if _json(whole(response, width)) is not None else _clean(response),
                      'action': action, 'outcome': outcome})
    return found


def _limits(rule):
    """{mandatory, minimum, maximum} as the rule of a field says them. What it does not say is not in there."""
    found = {}
    if re.search(r'(?i)\bmandatory\b|\brequired\b', rule):
        found['mandatory'] = not re.search(r'(?i)\bnot\s+(?:mandatory|required)\b', rule)
    elif re.search(r'(?i)\boptional\b', rule):
        found['mandatory'] = False
    for name, words in (('minimum', r'min(?:imum)?'), ('maximum', r'max(?:imum)?')):
        number = re.search(words + r'\.?\s*(?:of|is|:|=)?\s*([\d,]+(?:\.\d+)?)', rule, re.I)
        if number and not re.search(words + r'\.?\s*(?:of|is|:|=)?\s*[\d,.]+\s*(?:char|digit|length)', rule, re.I):
            value = float(number[1].replace(',', ''))
            found[name] = int(value) if value.is_integer() else value
    return found


def _fields(rows, title):
    columns = _named(title, r'^field', r'mapped\s*to', r'^type', r'rule|constraint|validation')
    if not columns:
        return []
    found = []
    for row in rows:
        name, to, kind, rule = ((row[at] or '') if at < len(row) else '' for at in columns)
        if name.strip() and to.strip():
            found.append({'name': _clean(name), 'to': _address(to), 'type': _clean(kind).upper(), 'rule': _clean(rule), **_limits(_clean(rule))})
    return found


def _stream(blocks):
    """The document from top to bottom: ('line', text, page) and ('table', index, page). A sample that stands in the frame of a table is lines again."""
    for at, block in enumerate(blocks):
        if block.kind != 'table':
            for line in block.text.split('\n'):
                if line.strip():
                    yield 'line', line.strip(), block.page
            continue
        rest = False
        for row in block.rows:
            cells = _filled(row)
            if len(cells) == 1 and re.match(r'\s*\d{1,3}\s+["{}\[\]]', cells[0]):
                for line in cells[0].split('\n'):
                    yield 'line', line.strip(), block.page
            elif cells:
                rest = True
        if rest:
            yield 'table', at, block.page


def _meaning(cases):
    """{field: 'value: what the contract does with it'} for the fields of an answer whose value is another one in every kind of case."""
    good = [case for case in cases if isinstance(case['response'], dict) and case['outcome']]
    found = {}
    for name in dict.fromkeys(name for case in good for name in case['response']):
        values = {}
        for case in good:
            value = case['response'].get(name)
            if isinstance(value, (str, int, bool)) and value != '':
                values.setdefault(str(value), {})[case['outcome']] = case
        kinds = [next(iter(of)) for of in values.values()]
        # A number of a payment says nothing: the same value stands in several cases, or a value has two meanings.
        if len(values) >= 1 and all(len(of) == 1 for of in values.values()) and all(re.fullmatch(r'[\w.\- ]{1,24}', value) for value in values) and (len(set(kinds)) > 1 or len(good) == 1) and re.search(r'(?i)code|status|state|result', name):
            found[name] = {value: next(iter(of.items())) for value, of in values.items()}
    return found


WORDS = {'PROCESSED': 'success', 'QUEUED': 'pending', 'REJECTED': 'failed'}


def read(blocks):
    """{'operations': [...], 'settings': {...}} of a contract that follows the standard. Call it when fits() says so."""
    settings, listed = settings_of(blocks), inventory(blocks)
    tables = {at: (title, rows) for at, title, rows in _tables(blocks)}
    names = {name.lower(): (name, method, path, purpose) for name, method, path, purpose in listed}
    sections, current, past = [], None, False
    for kind, value, page in _stream(blocks):
        if kind == 'table' and value in tables and _named(tables[value][0], r'^api(?:\s+name)?$', r'method|path|endpoint', r'purpose|description'):
            past = True
            continue
        if not past:
            continue
        if kind == 'line' and value.rstrip(':').lower() in names:
            current = {'api': names.pop(value.rstrip(':').lower()), 'parts': [], 'page': page}
            sections.append(current)
        elif kind == 'line' and re.match(r'\d+\.\s+[A-Z]', value) and any(block.kind == 'heading' and block.text.strip() == value for block in blocks):
            current = None  # The next chapter: what comes there is about no API any more.
        elif current is not None:
            current['parts'].append((kind, value))
    operations = []
    base = settings.get('Base domain') or settings.get('Base URL') or {}
    for section in sections:
        name, method, path, purpose = section['api']
        item = new_operation(name, section['page'])
        said, samples, cases, fields, waits, lines = {}, {}, [], [], '', [value if kind == 'line' else None for kind, value in section['parts']]
        for at, (kind, value) in enumerate(section['parts']):
            if kind == 'table':
                if value in tables:
                    title, rows = tables[value]
                    more = _cases(rows, title)
                    cases, fields = cases + more, fields + _fields(rows, title)
                continue
            if label := LABEL.match(value):
                told = label[2].replace('`', '').strip()
                follows = lines[at + 1] if at + 1 < len(lines) else None
                if label[1].lower() == 'purpose' and follows and not told.endswith('.') and not (LABEL.match(follows) or SCHEMA.match(follows)):
                    told += ' ' + follows  # It goes on in the next line.
                said.setdefault(label[1].lower(), told)
            elif schema := SCHEMA.match(value):
                waits = schema[1].lower()
            elif waits and re.match(r'(?:\d{1,3}\s+)?[{\[]', value):
                end = next((i for i in range(at, len(lines)) if lines[i] is None or SCHEMA.match(lines[i]) or CASES.match(lines[i])), len(lines))
                sample, _ = _schema(lines[at:end])
                samples.setdefault(waits, sample)
                waits = ''
        host = _address(said.get('domain') or said.get('base domain') or (base.get('UAT') if isinstance(base, dict) else base) or '')
        item.update(method=(said.get('method') or method).split()[0].upper(), url=host.rstrip('/') + _address(said.get('path') or said.get('endpoint') or path))
        if said.get('headers') or said.get('header'):
            item['headers'] = [{'name': n, 'value': v} for n, v in re.findall(r'([A-Za-z][\w-]*)\s*:\s*([^,;]+?)(?=\s+with\b|\.?\s*$|[,;])', said.get('headers') or said.get('header'))]
        worked = next((case for case in cases if isinstance(case['response'], (dict, list)) and case['outcome'] != 'REJECTED'), None)
        refused = next((case for case in cases if isinstance(case['response'], dict) and case['outcome'] == 'REJECTED'), None)
        side = lambda payload: {'format': 'JSON', 'payload': payload, 'page': section['page'], 'fields': []}
        sent = next((case['request'] for case in cases if case is worked and case['request']), None) or samples.get('request')
        if sent and item['method'] != 'GET':
            # The schema may name a field that the example left out.
            item['request'] = side({**samples['request'], **sent} if isinstance(samples.get('request'), dict) and isinstance(sent, dict) else sent)
        back = (worked or {}).get('response')
        back = samples.get('response') if back is None else back
        if back is not None:
            whole_answer = {**{k: '' if isinstance(v, str) else v for k, v in samples['response'].items()}, **back} if isinstance(samples.get('response'), dict) and isinstance(back, dict) else back
            meaning = _meaning(cases)
            told = [{'name': field, 'path': field, 'description': ', '.join(f'{value} = {WORDS[kind]} ({case["name"]})' for value, (kind, case) in values.items())} for field, values in meaning.items()]
            item['response'] = side(whole_answer)
            item['tables']['response'] = told
        if refused:
            item['errorResponse'] = side(refused['response'])
        item['tables']['request'] = [{'name': field['name'], 'type': field['type'].lower(), 'required': field.get('mandatory', False), 'description': field['rule']} for field in fields]
        # The number that the partner gave us as a merchant stands in the settings, one for each environment. It is the same in every request.
        ours = {str(v['UAT'] if isinstance(v, dict) else v): key for key, v in settings.items() if re.search(r'(?i)\b(?:id|code|number|key)$', key) and not re.search(r'(?i)^biller code$|product', key)}
        constant = {name: ours[value] for name, value in (sent if isinstance(sent, dict) else {}).items() if isinstance(value, str) and len(value) > 3 and value in ours}
        item['tables']['request'] += [{'name': name, 'description': f'Always "{sent[name]}" ({key})'} for name, key in constant.items() if name not in {field['name'] for field in fields}]
        item['standard'] = {'constant': constant, 'purpose': _clean(said.get('purpose') or purpose), 'trigger': _clean(said.get('trigger')), 'rule': _clean(said.get('operational rule')), 'encrypted': bool(re.search(r'(?i)pgp|encrypt', ' '.join(said.values()))),
                            'fields': fields, 'cases': [{k: case[k] for k in ('name', 'said', 'action', 'outcome')} | {'codes': {n: v for n, v in case['response'].items() if n in _meaning(cases)} if isinstance(case['response'], dict) else {}} for case in cases]}
        item['text'] = [item['standard']['purpose'], *(f'{k}: {v}' for k, v in said.items() if k != 'purpose')]
        operations.append(item)
    missing = [name for name, *_ in names.values()]
    return {'operations': operations, 'settings': settings, 'missing': missing}
