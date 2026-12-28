"""A template as a table: every output value, what fills it, and where it stands in the text.

template_reader says which field goes where, for learning. This says it for a person who wants to see or change one template, whoever wrote it:
fixed texts, conditions and calculations are in the table too, in the order of the output.
"""
import json
import re

from lxml import etree

from app.transformations import business_conditions, conversions, template_reader as reader
from app.transformations.request_context import without
from app.transformations.template_corrections import correct_bare_references
from app.transformations.template_reader import AT, CLOSE, MARKER, OPEN, PLACE, TA, Unreadable
from app.transformations.workbench import path_name

ANY = re.compile(f'{OPEN}(\\d+){CLOSE}|{AT}(\\d+){TA}')
SETUP = re.compile(r'(?:\s|<#--.*?-->|<#(?:setting|ftl|import|include)\b[^>]*>)*', re.S)


class Row:
    """One output value. `start` and `end` are where its text stands in the template, quotes included."""
    __slots__ = ('path', 'target', 'how', 'source', 'sources', 'start', 'end', 'key', 'marks', 'text', 'env', 'quoted', 'rule', 'format', 'fmt')

    def __init__(self, **values):
        for name in self.__slots__:
            setattr(self, name, values.get(name))


class Holder:
    """An object or a list of the output. `start` and `end` are where its brackets stand in the template, `count` is how many things are in it."""
    __slots__ = ('path', 'target', 'kind', 'key', 'start', 'end', 'count')

    def __init__(self, *values):
        for name, value in zip(self.__slots__, values, strict=True):
            setattr(self, name, value)


class Outline:
    """The rows of a template, and what is needed to change it."""

    def __init__(self, template, direction, rows, fmt, whole, blocks, free, env, begin=0, holders=()):
        self.template, self.direction, self.rows, self.format, self.whole, self.blocks, self.free, self.env = template, direction, rows, fmt, whole, blocks, free, env
        self.holders = list(holders)
        self.begin = begin  # Where the output starts, after everything that only sets up variables.


def _blocks(pieces):
    """(name, parameters, start, end) of every condition and list, the outer ones first."""
    found, open_ = [], []
    for piece in pieces:
        if piece[0] == 'open' and piece[1] in ('if', 'list', 'foreach', 'switch', 'attempt', 'macro', 'function', 'compress', 'escape'):
            open_.append((piece[1], piece[2], piece[3]))
        elif piece[0] == 'close' and open_ and any(name == piece[1] for name, *_ in open_):
            while open_[-1][0] != piece[1]:
                open_.pop()
            name, code, start = open_.pop()
            found.append((name, code, start, piece[3]))
    return sorted(found, key=lambda block: block[2])


class _Places:
    """Which place in the template each position of the written text comes from."""

    def __init__(self, written, origins, calls=None):
        self.marks = [(m.start(), m.end(), m[1], m[2]) for m in ANY.finditer(written)]
        self.origins, self.calls, self.written = origins, calls or {}, written

    def _before(self, at):
        low, high = 0, len(self.marks)
        while low < high:
            middle = (low + high) // 2
            low, high = (middle + 1, high) if self.marks[middle][0] <= at else (low, middle)
        return self.marks[low - 1] if low else None

    def start(self, at):
        """In the template, where the written character at `at` begins."""
        mark = self._before(at)
        if not mark:
            return None
        if mark[2] is not None:
            origin = self.origins[int(mark[2])]
            return origin[0] if origin and at < mark[1] else None
        if at < mark[1]:
            return int(mark[3])
        return int(mark[3]) + at - mark[1]

    def end(self, at):
        """In the template, where the written character before `at` ends."""
        after = PLACE.match(self.written, at)
        if after and int(after[1]) in self.calls.values():
            return int(after[1])  # A macro wrote it, so it ends where the call does.
        mark = self._before(at - 1)
        if not mark:
            return None
        if mark[2] is not None:
            origin = self.origins[int(mark[2])]
            return origin[1] if origin else None
        return int(mark[3]) + max(at - mark[1], 0)


def _start_at(match):
    """What stands before the output, setup lines and calls of helpers, as one mark that says where the output starts."""
    last = None
    for last in PLACE.finditer(match[0]):
        pass
    return f'{AT}{int(last[1]) + len(match[0]) - last.end()}{TA}' if last else ''


def _strip_places(text):
    return PLACE.sub('', text)


def _xml_places(text):
    """Position marks only where text may stand: not inside a tag, and not around the document."""
    text = re.sub(r'^[\s\S]*?<\?xml[^>]*\?>', '', text, count=1) if '<?xml' in text else text
    text = re.sub(r'<[^<>]*>', lambda m: _strip_places(m[0]), text)
    first, last = re.search(r'<[^!?]', text), text.rfind('>')
    return text[first.start():last + 1] if first and last > 0 else text


def name_of(path):
    """What a value is called in the table. Learning leaves out names that could be data; a person sees every one: with a space, with a dot, or with many digits."""
    found = reader._target(path)
    if found is None:
        path = path[1:] if path and isinstance(path[0], int) else path
        found = path_name(path) if path and not any(OPEN in str(part) or part == '' for part in path) else None
    return found


def _xml_rows(written):
    """[(path, content with marks)] of XML output, attributes included."""
    options = dict(resolve_entities=False, no_network=True, remove_comments=True, remove_pis=True)
    text = _xml_places(written)
    try:
        root = etree.fromstring(text.encode(), etree.XMLParser(**options))
        whole = True
    except etree.XMLSyntaxError:
        whole = False
        root = etree.fromstring(text.encode(), etree.XMLParser(recover=True, **options))
    if root is None:
        raise Unreadable('its output is not XML')
    found = []

    def walk(node, path):
        children = [child for child in node if isinstance(child.tag, str)]
        found.extend((path + ('@' + reader._bare(name),), value) for name, value in node.attrib.items())
        if not children:
            found.append((path, node.text or ''))
            return
        names, seen = [reader._element(child.tag) for child in children], {}
        for child, name in zip(children, names):
            step = (name,)
            if names.count(name) > 1:
                step += (seen.get(name, 0),)
                seen[name] = seen.get(name, 0) + 1
            walk(child, path + step)
    walk(root, (reader._element(root.tag),))
    return found, whole


def _string(token):
    """The text that a value of JSON stands for: say \\"hi\\" is say "hi"."""
    try:
        return json.loads(token) if token[:1] == '"' else token
    except ValueError:
        return token.strip('"')


def written_in(text, target_format):
    """{name: text} of everything in a real output, with the names of the table. Attributes and what is empty are in it too."""
    start, found = text.lstrip()[:1], {}
    if start in ('{', '['):
        held = []
        found = {name_of(path): _string(value) for path, value in reader._json_leaves(text, None, held)[0]}
        found.update({name_of(path): bracket + '}]'[bracket == '['] for path, bracket, *_, count in held if not count and path})
    elif start == '<':
        found = {name_of(path): value for path, value in _xml_rows(text)[0]}
    elif start:
        found = {name: value for name, (_, value) in reader.fields_in(text, target_format)[1].items()}
    return {name: value for name, value in found.items() if name}


def _lines(written):
    """[(path, start, end, key start)] of ISO lines and form pairs."""
    found = []
    for match in re.finditer(r'[^\n&]+', written):
        line = match[0]
        key, equals, _ = line.partition('=')
        # The first pair of an address stands behind its question mark.
        before = key.rfind('?') + 1
        name = _strip_places(key[before:]).strip()
        if equals and re.fullmatch(r'\d+|[A-Za-z_][\w.\-]*(?:\[\w*\])*', name):
            found.append(((name,), match.start() + len(key) + 1, match.end(), match.start() + before))
    return found


# ------------------------------------------------------------------ reading a condition

# A field as a template writes it: body.payer.name, body["x-ref"].lines[0], or with the namespaces of XML body["*[local-name()='Body' and …]"].
REF = r'''(?:[\w.@$-]|\[(?:"[^"]*"|'[^']*'|\d+)\])+?'''


def _pattern(text):
    return re.compile(text.replace('REF', REF))


SIMPLE = _pattern(r'''^(?P<ref>REF)(?:!(?!=)(?:""|\'\'|\(\s*""\s*\))?)?(?P<calls>(?:\?(?:string|trim|upper_case|lower_case|c|number|replace\(","\s*,\s*""\)))*)\s*(?P<op>==|!=|>=|<=|=|>|<|gte|gt|lte|lt)\s*(?:"(?P<a>[^"]*)"|'(?P<b>[^']*)'|(?P<c>-?\d+(?:\.\d+)?|true|false))$''')
ONE_OF = _pattern(r'''^\[(?P<values>[^\]]*)\]\?seq_contains\(\s*(?P<ref>REF)(?:!"")?(?:\?(?:string|trim|upper_case|lower_case|c|replace\(","\s*,\s*""\)))*\s*\)$''')
STARTS = _pattern(r'''^(?P<ref>REF)(?:!"")?(?:\?(?:string|trim|c|replace\(","\s*,\s*""\)))*\?starts_with\(\s*(?:"(?P<a>[^"]*)"|'(?P<b>[^']*)')\s*\)$''')
THERE = _pattern(r'^\(*(?P<ref>REF)\)*(?:\?\?|(?:\?string)?(?:\?trim)?\)*\?has_content)$')
# How a comparison of numbers makes sure that there is a number.
NUMBER = _pattern(r'^\(*(?P<ref>REF)\)*\?(?:string|c)(?:\?replace\(",",\s*""\))?\?matches\("\[\+-\]\?\([^"]*"\)$')
ONCE = _pattern(r'^\(*(?P<ref>REF)\)*\?size == 1$')
OPS = {'==': 'eq', '=': 'eq', '!=': 'ne', 'gt': 'gt', 'gte': 'gte', 'lt': 'lt', 'lte': 'lte', '>': 'gt', '>=': 'gte', '<': 'lt', '<=': 'lte'}
# A field in brackets, with what stands in for it: ((body.code)!""), (body.amount!0), (body.amount?number).
BRACKETS = _pattern(r'''(?<![\w?\])])\(\s*(?P<ref>REF)(?P<calls>(?:\?(?:string|trim|c|number))*)\s*(?:!(?P<other>""|\'\'|0|false)?)?\s*\)''')
WHETHER = re.compile(r'^(?P<ref>[A-Za-z_]\w*(?:\.[\w@$]+|\[(?:\d+|"[^"]*")\])+)$')


def _bare(code):
    """Without brackets around the whole."""
    code = code.strip()
    while code.startswith('('):
        depth = 0
        for i, char in enumerate(code):
            depth += (char == '(') - (char == ')')
            if not depth:
                break
        if i != len(code) - 1:
            return code
        code = code[1:-1].strip()
    return code


def _apart(code, sign):
    """The parts between && or ||, outside brackets and quotes."""
    parts, depth, quote, start, i = [], 0, '', 0, 0
    while i < len(code):
        char = code[i]
        if quote:
            i += char == '\\'
            quote = '' if char == quote else quote
        elif char in '"\'':
            quote = char
        elif char in '([{':
            depth += 1
        elif char in ')]}':
            depth -= 1
        elif not depth and code.startswith(sign, i):
            parts.append(code[start:i])
            start = i = i + len(sign)
            continue
        i += 1
    return [part.strip() for part in [*parts, code[start:]]]


def _refused(operator, value):
    """Whether 0 does not fulfil this comparison."""
    try:
        limit = float(value)
    except ValueError:
        return operator != 'ne'
    return not {'eq': limit == 0, 'ne': limit != 0, 'gt': 0 > limit, 'gte': 0 >= limit, 'lt': 0 < limit, 'lte': 0 <= limit}[operator]


def condition(code):
    """(reference, operator, value) of a simple comparison, or None."""
    code = _bare(code)
    either = _apart(code, '||')
    if len(either) > 1:
        found = [condition(part) for part in either]
        if all(found) and len({f[0] for f in found}) == 1 and all(f[1] == 'eq' for f in found):
            return found[0][0], 'in', [f[2] for f in found]
        return None
    parts = [_bare(part) for part in _apart(code, '&&')]
    if len(parts) > 1:
        said = {part: THERE.match(part) or NUMBER.match(part) or ONCE.match(part) for part in parts}
        rest = [part for part in parts if not said[part] and part != 'true']
        if len(rest) != 1:
            # A field that is there once is a field that is there.
            return (next(iter({m['ref'] for m in said.values() if m})), 'exists', None) if not rest and len({m['ref'] for m in said.values() if m}) == 1 else None
        found, there = condition(rest[0]), {m['ref'] for m in said.values() if m}
        return found if found and there <= {found[0]} else None
    # (body.code!"") == "00" is body.code == "00" for a reader.
    others = set()

    def shorter(match):
        others.add((match['other'] or '').strip('"\''))
        return match['ref'] + match['calls']
    for _ in range(3):
        code = _bare(BRACKETS.sub(shorter, code))
    match = SIMPLE.match(code)
    if match:
        value = next(v for v in (match['a'], match['b'], match['c']) if v is not None)
        if '0' in others and not _refused(OPS[match['op']], value) or 'false' in others and (match['op'] not in ('=', '==') or value != 'true'):
            return None  # A missing field counts as 0 there, and that fulfils it. Our conditions never do that.
        value = next(v for v in (match['a'], match['b'], match['c']) if v is not None)
        number = match['c'] is not None and re.fullmatch(r'-?\d+(\.\d+)?', value)
        return match['ref'], OPS[match['op']], (float(value) if '.' in value else int(value)) if number else value
    match = ONE_OF.match(code)
    if match:
        return match['ref'], 'in', [a or b for a, b in re.findall(r'"([^"]*)"|\'([^\']*)\'', match['values'])]
    match = STARTS.match(code)
    if match:
        return match['ref'], 'starts', match['a'] if match['a'] is not None else match['b']
    match = THERE.match(code)
    if match:
        return match['ref'], 'exists', None
    match = re.match(r'^!\s*(.+)$', code, re.S)
    there = condition(match[1]) if match and match[1].startswith('(') else None
    if there and there[1] == 'exists':
        return there[0], 'not_exists', None
    there = THERE.match(_bare(match[1])) if match else None
    if there:
        return there['ref'], 'not_exists', None
    # Only a list in brackets: !a == "b" would be about the a.
    asked = re.sub(r'!false$', '', code)
    if WHETHER.match(asked):
        return asked, 'eq', 'true'  # <#if body.success>
    if match and not others and WHETHER.match(match[1].strip()):
        return match[1].strip(), 'eq', 'false'
    inner = ONE_OF.match(_bare(match[1])) if match else None
    return (inner['ref'], 'not_in', [a or b for a, b in re.findall(r'"([^"]*)"|\'([^\']*)\'', inner['values'])]) if inner else None


def conditions(code):
    """([(reference, operator, value), …], is one of them enough) of a condition that asks for one or more simple things, or None."""
    one = condition(code)
    if one:
        return [one], False
    code = _bare(code)
    either, both = _apart(code, '||'), _apart(code, '&&')
    if len(either) > 1 and len(both) > 1 and not all(part.startswith(('(', '!(')) for part in either):
        return None
    found = [condition(part) for part in (either if len(either) > 1 else both)]
    if len(found) < 2 or not all(found):
        return None
    if len(either) == 1:
        # a?? && a == "x" && b == "y": that a is there goes without saying.
        compared = {ref for ref, operator, _ in found if operator != 'exists'}
        found = [test for test in found if test[1] != 'exists' or test[0] not in compared]
    return found, len(either) > 1


CONSTANT = re.compile(r"""\s*(?:"[^"]*"|'[^']*'|[\d.]+)\s*""")
FILLED = re.compile('\1(\\d+)\1')


def scope(outlined, at):
    """The variables at a place in the template: those it sets, and those of the lists around it."""
    env = dict(outlined.env)
    for name, code, start, end in outlined.blocks:
        if name in ('list', 'foreach') and start < at < end:
            found = re.match(r'(.*\S)\s+as\s+(\w+)(?:\s*,.*)?$', code, re.S)
            value = reader._read(found[1], env, outlined.free) if found else None
            if value and len(value.paths) == 1:
                env[found[2]] = reader.Value([value.paths[0] + (0,)], 'direct')
    return env


def _only_when_there(rule, nothing=False):
    """“email when email is there, otherwise empty” is simply the field: that is what a missing one gives anyway. nothing: its “null” is the one of JSON, and no text."""
    one = rule['branches'][0]
    return len(rule['branches']) == 1 and one['operator'] == 'exists' and one.get('from') == one['field'] and not one.get('also') and (nothing or not rule.get('else')) and not rule.get('else_from')


def _rule(text, name_of, reads=lambda code: None, fmt='JSON'):
    """{branches, else} of <#if a == "00">SUCCESS<#else>FAILED</#if>, when it only chooses between fixed values and single fields. None otherwise.

    reads(code): (field, format) of an expression that writes one field."""
    try:
        pieces = reader._pieces(text)
    except Unreadable:
        return None
    if sum(piece[0] == 'open' and piece[1] == 'if' for piece in pieces) != 1:
        return None
    before, branches, inside, after, current, fields = '', [], False, '', None, []
    for piece in pieces:
        if piece[0] == 'open' and piece[1] in ('if', 'elseif', 'else'):
            current, inside = [piece[2] if piece[1] != 'else' else None, ''], True
            branches.append(current)
        elif piece[0] == 'close':
            inside = False
        elif piece[0] in ('text', 'out'):
            said = piece[1]
            if piece[0] == 'out' and not CONSTANT.fullmatch(said):
                fields.append(reads(said.strip()))
                if not fields[-1]:
                    return None
                said = f'\1{len(fields) - 1}\1'
            elif piece[0] == 'out':
                said = reader._unquoted(said.strip()) if said.strip()[:1] in '"\'' else said
            if inside:
                current[1] += said
            elif branches:
                after += said
            else:
                before += said
        else:
            return None

    def gives(said, plain, source, form):
        """What a branch writes: a fixed value, or one field and nothing else. None for a text around a field."""
        value = (before + said + after).strip()
        field = FILLED.search(value)
        if not field:
            return {plain: literal_value(value) if value[:1] == '"' else re.sub('&(lt|gt|amp);', lambda m: {'lt': '<', 'gt': '>', 'amp': '&'}[m[1]], value) if fmt == 'XML' else value}
        value = value[1:-1] if len(value) > 1 and value[0] == value[-1] == '"' else value
        field = FILLED.search(value)
        name, conversion = fields[int(field[1])]
        around = value[:field.start()]
        if value[field.end():] or around and not (re.fullmatch(r'\+?\d{1,5}|0', around) and str(conversion).startswith('phone:')):
            return None
        if around:
            rest = conversion[6:]
            conversion = f'phone:{around}' + ('' if around.endswith(rest.lstrip('/')) and rest.lstrip('/') else rest)
            if not conversions.valid(conversion):
                return None
        return {plain: '', source: name, **({form: conversion} if conversion else {})}
    made, other = [], {'else': ''}
    for code, said in branches:
        written = gives(said, *(('else', 'else_from', 'else_format') if code is None else ('then', 'from', 'format')))
        if written is None:
            return None
        if code is None:
            other = written
            continue
        found = conditions(code)
        asked = [{'field': name_of(ref), 'operator': operator, **({'value': value} if value is not None else {})} for ref, operator, value in found[0]] if found else []
        if not asked or not all(test['field'] for test in asked):
            return None
        made.append({**asked[0], **({'also': asked[1:]} if asked[1:] else {}), **({'any': True} if found[1] else {}), **written})
    return {'branches': made, **other} if made else None


# ------------------------------------------------------------------ the conversions this app writes

FORMS = [
    (re.compile(r'^(?P<ref>.+?)(?:\?string|\?c)?\?(?:datetime|date)\("(?P<a>[^"]+)"\)\?string\("(?P<b>[^"]+)"\)$'), lambda m: f"date:{m['a']}>{m['b']}"),
    (re.compile(r'^(?P<ref>.+?)(?:\?string|\?c)?\?(?:datetime|date)\("(?P<a>[^"]+)"\)\?long\?c$'), lambda m: f"date:{m['a']}>epoch milliseconds"),
    (re.compile(r'^(?P<ref>.+?)(?:\?number)?\?number_to_datetime\?string\("(?P<b>[^"]+)"\)$'), lambda m: f"date:epoch milliseconds>{m['b']}"),
    (re.compile(r'^(?:"(?P<start>[+\d]*)" \+ )?(?P<ref>[^"]+?)(?:\?string|\?c)?\?replace\("\^\(\\\\\+\?(?P<code>\d+)[^"]*"\s*,\s*""\s*,\s*"r"\)$'), lambda m: f"phone:{m['start'] or ''}" + ('' if (m['start'] or '').endswith(m['code']) else f"/{m['code']}")),
    (re.compile(r'^(?:"(?P<start>0)" \+ )?(?P<ref>[^"]+?)(?:\?string|\?c)?\?replace\("\^0"\s*,\s*""\s*,\s*"r"\)$'), lambda m: f"phone:{m['start'] or ''}"),
    (re.compile(r'^(?P<ref>.+?)(?:\?number)?\?string\("0(?:\.(?P<zeros>0+))?"\)$'), lambda m: f"decimals:{len(m['zeros'] or '')}"),
    (re.compile(r'^\((?P<ref>.+?)(?:\?number)? \* 100\)\?string\("(?P<zeros>0{2,19})"\)$'), lambda m: f"minor:{len(m['zeros'])}"),
    (re.compile(r'^\((?P<ref>.+?)(?:\?number)? \* (?P<by>\d+)\)(?:\?c|\?string\("0"\))?$'), lambda m: f"times:{m['by']}"),
    (re.compile(r'^\((?P<ref>.+?)(?:\?number)? / 100\)(?:\?c)?$'), lambda m: 'times:0.01'),
    (re.compile(r'^(?P<ref>.+?)(?:\?string|\?c)?\?(?P<case>upper_case|lower_case|trim)$'), lambda m: {'upper_case': 'upper', 'lower_case': 'lower', 'trim': 'trim'}[m['case']]),
    (re.compile(r'^(?P<ref>.+?)(?:\?string|\?c)?\[0\.\.\*(?P<most>\d+)\]$'), lambda m: f"max:{m['most']}"),
    (re.compile(r'^\{(?P<pairs>"[^"]*": "[^"]*"(?:, "[^"]*": "[^"]*")*)\}\[(?P<ref>.+?)(?:\?string|\?c)?\?upper_case\](?:!.+)?$'), lambda m: conversions.of_table(dict(re.findall(r'"([^"]*)": "([^"]*)"', m['pairs']))) or 'unknown'),
    (re.compile(r'^(?P<ref>.+?)(?:\?string|\?c)?\?trim\?keep_(?P<side>before|after)\(" "\)$'), lambda m: {'before': 'first', 'after': 'rest'}[m['side']]),
    (re.compile(r'^(?P<ref>.+?)(?:\?string|\?c)?\?replace\(","\s*,\s*""\)$'), lambda m: 'plain'),
]
TAIL = re.compile(r'(?:\?(?:json_string|xml|xhtml|html|url|string|c|number|js_string))+$')


FIXED = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\d+(?:\.\d+)?''')


def default_of(code):
    """(before, after, text) of an expression: ${(body.currency)!"KES"} writes KES when there is no currency. text is None when it has no default: then the
    template stops. None when it has several, or one that is no fixed text."""
    tokens = [(m[0], *m.span()) for m in reader.TOKEN.finditer(code) if not m[0].isspace()]
    found = []
    for i, (word, start, end) in enumerate(tokens):
        if word == '??' or word in ('&&', '||', '+') or word == '?' and i + 1 < len(tokens) and tokens[i + 1][0] in ('then', 'switch', 'has_content'):
            return None  # It chooses in its own way.
        before = tokens[i - 1][0] if i else ''
        if word != '!' or not (before in (')', ']') or reader._quoted(before or '-') or reader.NAME.match(before)):
            continue
        after = [token[0] for token in tokens[i + 1:i + 4]]
        if after and FIXED.fullmatch(after[0]):
            found.append((code[:start], code[tokens[i + 1][2]:], reader._unquoted(after[0]) if reader._quoted(after[0]) else after[0]))
        elif after and after[0] == '(' and len(after) == 3 and FIXED.fullmatch(after[1]) and after[2] == ')':
            found.append((code[:start], code[tokens[i + 3][2]:], reader._unquoted(after[1]) if reader._quoted(after[1]) else after[1]))
        elif not after or after[0] in (')', ']', ','):
            found.append((code[:start], code[end:], ''))
        else:
            return None
    return (code, '', None) if not found else found[0] if len(found) == 1 else None


def format_of(code):
    """The conversion in an expression, when it is one that conversions.py knows. '' when the value goes as it is, None when something else happens to it."""
    code = code.strip()
    given = default_of(code)
    code = _bare(given[0] + given[1] if given else re.sub(r'!(?:""|\'\'|"null"|0|\(\s*""\s*\))?$', '', code))
    for attempt in (code, TAIL.sub('', code)):
        for form, name in FORMS:
            match = form.match(_bare(attempt))
            if match:
                found = name(match)
                return found if conversions.valid(found) else None
    rest = TAIL.sub('', code)
    rest = _bare(re.sub(r'!(?:""|\'\'|\(\s*""\s*\))?$', '', rest))
    return '' if re.fullmatch(r'''[\w@$]+(?:\.[\w@$]+|\[(?:"[^"]*"|'[^']*'|\d+)\])*''', rest) else None


# ------------------------------------------------------------------ the outline

def outline(template, direction='REQUEST', target_format='JSON'):
    """The table. Raises Unreadable when the template cannot be followed, with the reason."""
    if len(template) > reader.MAX_TEMPLATE:
        raise Unreadable('it is too long')
    template, _ = correct_bare_references(template)
    pieces = reader._pieces(without(template))
    nodes = reader._Tree(pieces).inside()
    macros = {reader._macro(n[1])[0]: (reader._macro(n[1])[1], n[2]) for n in nodes if n[0] == 'macro'}
    env = {'#printers': frozenset(reader._macro(n[1])[0] for n in nodes if n[0] in ('macro', 'function') and reader._prints_any(n)),
           '#functions': frozenset(reader._macro(n[1])[0] for n in nodes if n[0] == 'function'),
           'body': reader.INPUT, 'input': reader.INPUT, 'xml': reader.INPUT,
           **{n: reader.Value([('headers',)], 'direct') for n in reader.HEADERS}, **{n: reader.Value([('addProps',)], 'direct') for n in reader.PROPERTIES}}
    free = not re.search(r'\bbody\b|\binput\b|\bxml\s*\[', template)
    blocks = _blocks(pieces)
    rows, seen, fmt, whole, problem, last_env, begin, holders = {}, {}, target_format, True, None, env, None, {}
    for choice in range(min(reader._widest(nodes), reader.MAX_VARIANTS)):
        writer = reader._Writer(dict(env), dict(macros), free, places=True)
        try:
            written = writer.write(nodes, choice)
            written = re.sub(rf'^(?:\s|{AT}\d+{TA}|{OPEN}\d+{CLOSE})+(?=[{{\[<])', _start_at, written)
            made, fmt, complete, held = _rows(written, writer, direction, target_format, template)
            if begin is None:
                first = re.search(rf'^(?:\s|{AT}\d+{TA})*', written).end()
                begin = _Places(written, writer.origins, writer.calls).start(first) if first < len(written) else len(template)
        except reader.TooDeep:
            raise
        except (Unreadable, etree.XMLSyntaxError) as exc:
            problem, whole = problem or exc, False
            continue
        whole = whole and complete and not writer.partly
        last_env = writer.env
        for row in made:
            if row.target not in rows:
                rows[row.target] = row
            seen.setdefault(row.target, []).append(row)
        for holder in held:
            # What is empty in one branch can have something in it in another.
            known = holders.setdefault((holder.path, holder.start, holder.end), holder)
            known.count = max(known.count, holder.count)
    filled = {path[:n] for path in (row.path for row in rows.values()) for n in range(len(path))}
    rows = {target: row for target, row in rows.items() if not (row.how == 'empty' and row.path in filled)}
    if not rows and not problem and not _strip_places(written).strip():
        return Outline(template, direction, [], fmt, whole, blocks, free, last_env, len(template))  # It only sets up variables, so it sends no body.
    if not rows and not problem and holders and not any(holder.count for holder in holders.values()):
        return Outline(template, direction, [], fmt, whole, blocks, free, last_env, begin or 0, holders.values())  # {}: the first field can be added.
    if not rows:
        raise problem if isinstance(problem, Unreadable) else Unreadable('its output could not be read') if problem else reader.NoFields('It writes no fields')
    result = Outline(template, direction, [], fmt, whole, blocks, free, last_env, begin or 0, [holder for holder in holders.values() if holder.start is not None and holder.end is not None])
    for target, row in rows.items():
        _finish(row, seen[target], result)
        result.rows.append(row)
    # In the order of the output. What has no place in the text stays behind what comes before it.
    order, at = {}, 0
    for row in result.rows:
        at = at if row.start is None else row.start
        order[row.target] = at
    result.rows.sort(key=lambda row: order[row.target])
    return result


def _rows(written, writer, direction, target_format, template=''):
    plain = _strip_places(written)
    start = plain.lstrip()[:1]
    places, found, whole, holders = _Places(written, writer.origins, writer.calls), [], True, []
    if start in ('{', '['):
        fmt, spans, held = 'JSON', [], []
        leaves, whole = reader._json_leaves(written, spans, held)
        for (path, text), (key, (first, last)) in zip(leaves, spans):
            found.append((path, text, places.start(first), places.end(last), key and (places.start(key[0]), places.end(key[1]))))
        for path, bracket, key, first, last, count in held:
            at = (places.start(first[0]), places.end(last[1]), key and (places.start(key[0]), places.end(key[1])))
            holders.append(Holder(path, name_of(path) or '', bracket, at[2], *at[:2], count))
            if not count and path:
                found.append((path, bracket + '}]'[bracket == '['], *at))
    elif start == '<':
        fmt = 'XML'
        leaves, whole = _xml_rows(written)
        for path, text in leaves:
            marks = [m for m in ANY.finditer(text)]
            if str(path[-1])[:1] == '@':
                # Inside a tag there are no marks of places, so only a value that is one expression can be found again.
                origin = writer.origins[int(marks[0][1])] if len(marks) == 1 and marks[0][0] == text and marks[0][1] is not None else None
                if not marks and not origin:
                    # A fixed text can be found when it stands there once: when="20230115".
                    same = list(re.finditer(rf'(?<=\s){re.escape(str(path[-1])[1:])}\s*=\s*(["\'])(?P<text>{re.escape(text)})\1', template))
                    origin = same[0].span('text') if len(same) == 1 else None
                found.append((path, text, *(origin[:2] if origin else (None, None)), None))
                continue
            first = next((int(m[2]) for m in marks if m[2] is not None), None)
            last = max((int(m[2]) for m in marks if m[2] is not None), default=None)
            found.append((path, text, first, last, None))
    elif not start:
        return [], target_format, True, []
    else:
        fmt = 'ISO' if target_format == 'ISO' else 'FORM'
        for path, first, last, key in _lines(written):
            found.append((path, written[first:last], places.start(first) if first < last else places.end(first), places.end(last), (places.start(key), None)))
        if not found:
            raise reader.NoFields(reader.PLAIN_TEXT)
        fmt = 'ISO' if all(path[0].isdigit() for path, *_ in found) else fmt
    rows = []
    for path, text, first, last, key in found:
        target = name_of(path)
        if target is None:
            whole = False
            continue
        whole = whole and reader._target(path) is not None
        marks = [(writer.values[int(n)], writer.origins[int(n)]) for n in MARKER.findall(text)]
        clean = _strip_places(text)
        how, source = ('empty', None) if text in ('{}', '[]') and fmt == 'JSON' else reader._content(clean, writer.values, direction)
        rows.append(Row(path=path, target=target, how=how, source=source, start=first, end=last, key=key, marks=marks, text=clean, fmt=fmt))
    return rows, fmt, whole, holders


_ANY = r'(?:[\w.@$-]|\[(?:"[^"]*"|\'[^\']*\'|\d+)\])+?'
# <#if x?is_number>${x?string.computer}<#else>${x}</#if>, as live templates have it, and the other way round.
EITHER_WAY = re.compile(rf"""<#if\s+\(*(?P<a>{_ANY})\)*\?is_number\)*\s*>\s*"?\$\{{\(*(?P=a)\)*\?(?:c|string\.computer|string\["computer"\]|string\("(?:0|computer|\#)"\))\}}"?\s*<\#else>\s*"?\$\{{\(*(?P=a)\)*(?:\?string|\?trim|\?json_string)*\}}"?\s*</\#if>"""
                        rf"""|<\#if\s+\(*(?P<b>{_ANY})\)*\?is_string\)*\s*>\s*"?\$\{{\(*(?P=b)\)*(?:\?json_string|\?trim)*\}}"?\s*<\#else>\s*"?\$\{{\(*(?P=b)\)*\?(?:c|string\.computer|string\["computer"\]|string\("(?:0|computer|\#)"\)|string)\}}"?\s*</\#if>""")


def _finish(row, variants, result):
    """Join what the branches of a condition say about one value, and describe it."""
    template = result.template
    row.sources = list(dict.fromkeys(name for v in variants for value, _ in v.marks for path in value.paths if (name := reader._source(path, result.direction))))
    texts = {MARKER.sub('\0', v.text) for v in variants}
    named = {v.source for v in variants if v.how in ('direct', 'changed') and v.source}
    if len(variants) > 1 and (len(texts) > 1 or len({(v.how, v.source) for v in variants}) > 1):
        only = [v for v in variants if v.how in ('direct', 'changed') and v.source]
        empty = all(v in only or v.how == 'fixed' and v.text.strip('"\' ') in ('', 'null') for v in variants)
        if len(named) == 1 and empty:
            row.how, row.source = 'changed', only[0].source  # Only written when it is there.
            row.marks = only[0].marks
        else:
            row.how, row.source = 'conditional', None
    if row.fmt == 'XML' and row.start is not None and str(row.path[-1])[:1] != '@':
        # A text inside one element has a mark in front only; it ends where the element closes.
        row.end = max(row.end, template.find('</', row.end) if '</' in template[row.end:] else row.end)
    if row.start is None or row.end is None or row.end < row.start:
        row.start = row.end = None
        return
    # A condition around the whole value belongs to it: "code": <#if ok>"200"<#else>"400"</#if>.
    left = row.key[1] if row.key and row.key[1] else row.key[0] if row.key and row.fmt in ('ISO', 'FORM') else None
    for name, _, first, last in result.blocks:
        if name in ('if', 'switch') and first <= row.start and last >= row.end and (first >= left if left is not None else row.fmt == 'XML' and first >= row.start or row.path and isinstance(row.path[-1], int) and '<#else>' in template[first:last] and re.fullmatch(r'<#if\b[^\n]*>\s*', template[first:row.start])):
            row.start, row.end = first, last
            break
    said = template[row.start:row.end]
    row.quoted = said[:1] in '"\''
    if len(named) == 1 and '<#if' in said and EITHER_WAY.fullmatch(said.strip('"')):
        row.how, row.source, row.format = 'direct', next(iter(named)), ''  # A number and a text, each written so that it comes out as it is.
        return
    if row.how == 'fixed' and row.marks:
        row.how = 'made'  # At run time, from no input: the time, a counter, a text put together.
    if row.how == 'conditional' or '<#if' in said and '<#else>' in said and (row.how in ('fixed', 'conditional', 'unknown') or row.how == 'changed' and len(variants) > 1):
        env = next((origin[3] for _, origin in row.marks if origin), None) or scope(result, row.start)

        def name_of(reference):
            value = reader._read(reference, env, result.free)
            return reader._source(value.paths[0], result.direction) if len(value.paths) == 1 else None

        def reads(code):
            given = default_of(code)
            if given and given[2] not in (None, '', 'null'):
                return None  # It has a value of its own for when the field is missing.
            name, conversion = name_of(code), format_of(code)
            return (name, conversion) if name and conversion is not None else None
        row.rule = _rule(said, name_of, reads, row.fmt)
        if row.rule and _only_when_there(row.rule, row.fmt == 'JSON' and re.search(r'<#else>\s*null\s*</#if>\s*$', said)):
            only = row.rule['branches'][0]
            row.rule, row.how, row.source, row.format = None, 'changed', only['from'], only.get('format', '')
        elif row.rule:
            row.how = 'conditional'
            row.sources = list(dict.fromkeys(business_conditions.fields(row.rule) + row.sources))
    elif row.how in ('direct', 'changed') and len(row.marks) == 1 and row.marks[0][1]:
        code = row.marks[0][1][2]
        around = MARKER.sub('', row.text).strip('"\'')
        row.format = format_of(code)
        if row.format and row.format.startswith('phone:') and around:
            row.format = f'phone:{around}' + ('' if around.endswith(row.format[6:].lstrip('/')) and row.format[6:].lstrip('/') else row.format[6:]) if re.fullmatch(r'\+?\d{1,5}|0', around) else None
            row.format = row.format if row.format and conversions.valid(row.format) else None
        elif around:
            row.format = None


def literal_value(text):
    """The value of a fixed text as it stands in the output: quotes and escapes removed."""
    text = text.strip()
    if text[:1] == '"':
        try:
            return json.loads(text)
        except ValueError:
            return text.strip('"')
    if text[:1] == "'":
        return text.strip("'")
    return text


NOW = re.compile(r"""\.now(?:\?(?:datetime|date|time))?\?string\s*(?:\(\s*(?:"([^"]+)"|'([^']+)')\s*\)|\[\s*(?:"([^"]+)"|'([^']+)')\s*\])""")
ENDING = re.compile(r"""\?(?:json_string|js_string|xml|html|xhtml|trim|string|url(?:\((?:"[^"]*"|'[^']*')\))?)$""")


def moment_of(code):
    """The date pattern of an expression that writes the time of sending, or None."""
    code = _bare(code)
    while (end := ENDING.search(code)) and code[:end.start()].strip('( ') != '.now':
        code = _bare(code[:end.start()])
    code = re.sub(r'\?c\?number(?:\?c)?$', '?c', code)
    if re.fullmatch(r'\.now\?long(?:\?c)?', code):
        return 'epoch milliseconds'
    if re.fullmatch(r'\(\.now\?long\s*/\s*1000\)\?(?:floor|int|round)(?:\?c)?', code):
        return 'epoch seconds'
    match = NOW.fullmatch(code)
    return next(found for found in match.groups() if found) if match else None


def when_there(said):
    """(the quotes around it, what is asked, the value, what is written otherwise) of <#if x?has_content>"${x}"<#else>""</#if> and "<#if x??>${x}</#if>". None for anything else."""
    found = re.fullmatch(r'("?)<#if\s+((?:[^>"\']|"[^"]*"|\'[^\']*\')+?)\s*>((?:(?!<#|</#).)*\$\{(?:(?!<#|</#).)*)(?:<#else>((?:(?!<#|</#).)*))?</#if>\1', said.strip(), re.S)
    return (found[1], found[2], found[3], found[4] or '') if found and THERE.match(found[2].strip()) else None


def absent(row, said):
    """{'absent': what is written when the input does not have this field}. None: the template stops there. Nothing at all when that is worked out in another way."""
    parts = when_there(said) if '<#if' in said and row.how in ('direct', 'changed') else None
    if parts:
        other = parts[3].strip()
        return {'absent': '' if other == 'null' else str(literal_value(other if not parts[0] and row.fmt == 'JSON' else f'"{other}"' if row.fmt == 'JSON' else other)) if other else ''}
    if len(row.marks) != 1 or not row.marks[0][1] or row.marks[0][1][4] or '<#if' in said:
        return {}
    found = default_of(row.marks[0][1][2])
    if not found or not found[2]:
        return {'absent': found[2]} if found else {}
    if found[2] == 'null' and not row.quoted and row.fmt == 'JSON':
        return {'absent': ''}
    # What is not escaped behind it stands escaped in the template.
    said, escaped = found[2], re.search(r'\?(?:json_string|js_string|xml|html|xhtml)\b', found[1])
    if not escaped and row.fmt == 'JSON' and row.quoted:
        said = literal_value(f'"{said}"')
    elif not escaped and row.fmt == 'XML':
        said = said.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&amp;', '&')
    return {'absent': said}


def describe(outlined, names=None):
    """The table for a person: one dictionary per output value. `names` turns a field the template reads into the sample's own name for it."""
    names = names or (lambda name: name)
    found = []
    for row in outlined.rows:
        said = outlined.template[row.start:row.end] if row.start is not None else ''
        item = {'target_field': row.target, 'source_field': '', 'kind': 'code', 'confidence': 1, 'reason': 'In the template', 'line': outlined.template.count('\n', 0, row.start) + 1 if row.start is not None else None}
        around = MARKER.sub('\0', row.text)
        if row.how == 'conditional':
            item.update(kind='rule' if row.rule else 'code', rule=row.rule and {'target': row.target, **business_conditions.renamed(row.rule, names)}, reads=[names(s) for s in row.sources])
        elif row.how == 'empty':
            item.update(kind='empty', source_field='=' + row.text)
        elif row.how == 'fixed':
            item.update(kind='fixed', source_field='=' + str(literal_value(row.text)))
        elif row.how == 'made':
            code = row.marks[0][1][2].strip() if len(row.marks) == 1 and row.marks[0][1] else ''
            pattern = moment_of(code) if around.strip('"\'') == '\0' else None
            item.update(kind='now' if pattern else 'code', source_field='@now:' + pattern if pattern else '')
        elif row.how in ('direct', 'changed') and row.source and not row.source.startswith('@') and row.format is not None:
            item.update(kind='field', source_field=names(row.source), **({'format': row.format, 'format_label': conversions.label(row.format)} if row.format else {}), **absent(row, said))
        elif row.how in ('direct', 'changed', 'combined') and row.marks and all(v.how in ('direct', 'changed') and len(v.paths) == 1 and origin and format_of(origin[2]) == '' and (default_of(origin[2]) or ('', '', '?'))[2] in (None, '') for v, origin in row.marks) and '<#' not in said:
            sources = iter([reader._source(v.paths[0], outlined.direction) for v, _ in row.marks])
            text = ''.join('{' + names(next(sources) or '?') + '}' if piece == '\0' else piece for piece in re.split('(\0)', literal_value(around)) if piece)
            item.update(kind='text', source_field='@text:' + text) if '{?}' not in text else item.update(reads=[names(s) for s in row.sources])
        elif row.how in ('direct', 'changed', 'taken') and row.source:
            item.update(kind='field', source_field=names(row.source), format_label='changed by the template', reads=[names(s) for s in row.sources])
        else:
            item['reads'] = [names(s) for s in row.sources]
        if item['kind'] == 'code' or item.get('format_label') == 'changed by the template':
            item['code'] = said[:400]
        found.append(item)
    return found
