"""The address of a flow template is a FreeMarker template too. Sculpt writes it from the same input as the message:

    <#assign body=JsonUtils.getJsonAsMap(input)>https://api.partner.com/customers/${body.request.orderDetails.accountNumber}?type=WATER

An address is taken apart here into what never changes and the parts that do, and put together again. As a message the parts are
{"accountNumber": "${…}", "type": "WATER"}, so everything that can be done with a field of a message can be done with a part of an address.
"""
import json
import re
from urllib.parse import quote, unquote

from app.freemarker import parse
from app.freemarker.explain import Story
from app.transformations.template_outline import outline
from app.transformations.template_reader import Unreadable

PREFIX = 'URL.'  # What a part of the address is called among the fields of the request.
ASSIGN = '<#assign body=JsonUtils.getJsonAsMap(input)>'
NUMBERS = '<#setting number_format="computer">'  # Without it, 1234567 is written as 1,234,567.
KNOWN = {'body', 'input', 'xml', 'headers', 'header', 'addProps', 'additionalProperties', 'JsonUtils', 'null'}
SETUP = {'assign', 'capture', 'setting', 'comment', 'macro', 'function', 'import', 'include', 'trim'}
MARK = 0xE100
_MARKS = '[\ue100-\uf8ff]'
_WHOLE = re.compile(r'(?P<site>[A-Za-z][\w+.-]*://[^/?#]*)?(?P<path>[^?#]*)(?:\?(?P<query>[^#]*))?(?P<rest>#.*)?', re.S)
# {accountNumber}, {{accountNumber}}, <accountNumber>, :accountNumber, [accountNumber], $accountNumber and what a browser makes of the first.
_HOLDER = re.compile(r'\{\{?\s*(?P<a>[\w.\- ]{1,60}?)\s*\}?\}|%7B(?P<b>[\w.\-]{1,60}?)%7D|<(?P<c>[\w.\- ]{1,60})>|(?<=/):(?P<d>[A-Za-z_]\w*)|(?<=/)\[(?P<e>[A-Za-z_][\w-]*)\]|(?<=/)\$(?P<f>[A-Za-z_]\w*)', re.I)
_IN_QUERY = re.compile(r'\{\{?\s*([\w.\- ]{1,60}?)\s*\}?\}|%7B([\w.\-]{1,60}?)%7D|<([\w.\- ]{1,60})>|\[([\w.\- ]{1,60})\]|:([A-Za-z_]\w*)|\$([A-Za-z_]\w*)', re.I)
# A parameter that is left out when there is nothing for it: <#if (body.request.x)?has_content>&from=${body.request.x}</#if>
_OPTIONAL = re.compile(r'(<#if\s(?:[^>"\']|"[^"]*"|\'[^\']*\')*>)(&(?:amp;)?)?([\w.\[\]$@-]+)=((?:(?!</?#(?:if|else|elseif)\b)[^&])*)(&(?:amp;)?)?</#if>', re.S)
_BLANK = re.compile(r'(<#if\s(?:[^>"\']|"[^"]*"|\'[^\']*\')*>)((?:(?!</?#(?:if|else|elseif)\b).)*)<#else>\s*</#if>', re.S)
# A country code that stands right in front belongs to the number: 254${…}.
_PIECE = re.compile(rf'(?:[+\d]*{_MARKS})+')


class Part:
    """One part that changes, or a parameter behind the question mark. code: what fills it, as it stands in the address, '' when nothing does. name: what the
    address calls it. raw: how the name is written behind the question mark."""
    __slots__ = ('key', 'where', 'code', 'raw', 'holder')

    def __init__(self, key, where, code='', raw='', holder=''):
        self.key, self.where, self.code, self.raw, self.holder = key, where, code, raw, holder

    @property
    def open(self):
        return not self.code


class Address:
    """setup: what stands in front. bits: the site and the path, texts and Parts. query: texts for what has no value, and Parts. rest: what follows a #.
    new: what was filled in another way here. sign: what stands between two parameters, & or &amp;."""
    def __init__(self, setup, bits, query, rest, new=(), sign='&'):
        self.setup, self.bits, self.query, self.rest, self.new, self.sign = setup, bits, query, rest, new, sign

    @property
    def parts(self):
        return [one for one in [*self.bits, *self.query] if isinstance(one, Part)]

    @property
    def names(self):
        """What the parts of the path are called, in their order. The address itself does not say it, so whoever knows the names keeps them."""
        return [part.key for part in self.bits if isinstance(part, Part) and (part.open or is_code(part.code))]

    @property
    def changing(self):
        """Is anything in it filled at run time, or waiting for that?"""
        return any(part.open or is_code(part.code) for part in self.parts)


def is_code(text):
    """Is any of it filled at run time?"""
    return bool(re.search(r'\$\{|<#|<@', text))


def _reads(code):
    """What an expression reads, by its last name: customerReferenceNo of ${body.request.customerReferenceNo}."""
    found = re.search(r'\b(?:body|headers?|addProps|additionalProperties)((?:\.\w+|\["[^"]*"\]|\[\d+\])+)', code)
    names = [one for one in re.findall(r'[A-Za-z_][\w-]*', found[1])] if found else re.findall(r'[A-Za-z_]\w*', re.sub(r'"[^"]*"|\?\w+', '', code))
    return names[-1] if names else 'part'


def read(text, names=()):
    """The address as its parts. Raises Unreadable when it is no valid FreeMarker. names: what the parts of its path are called, when that is known."""
    text, names = str(text or '').strip(), list(names or ())
    try:
        tree = parse.read(text)
    except parse.Mistake as exc:
        raise Unreadable(f'the address is no valid FreeMarker: {exc.message}') from exc
    nodes, start = list(tree.root), 0
    while nodes and (nodes[0].kind in SETUP or nodes[0].kind == 'text' and not text[nodes[0].at:nodes[0].end].strip()):
        start = nodes.pop(0).end
    setup = text[:start]
    set_here = KNOWN | set(re.findall(r'<#(?:assign|global|macro|function)\s+(\w+)', setup))
    flat, codes = '', []
    for node in nodes:
        said = text[node.at:node.end]
        alone = re.fullmatch(r'\$\{\s*([A-Za-z_][\w-]*)\s*\}', said) if node.kind == 'write' else None
        if node.kind == 'text':
            flat += said
        elif alone and alone[1] not in set_here:
            flat += '{' + alone[1] + '}'  # https://…/${accountNumber} as a document writes it: nothing of that name is there.
        else:
            flat += chr(MARK + len(codes))
            codes.append(said)
    whole, taken = _WHOLE.fullmatch(flat), set()
    code = lambda marked: re.sub(_MARKS, lambda m: codes[ord(m[0]) - MARK], marked)

    def key(name):
        name = name.strip() or 'part'
        free, n = name, 2
        while free in taken:
            free, n = f'{name}_{n}', n + 1
        taken.add(free)
        return free

    def pieces(text, where):
        found, at = [], 0
        spots = sorted([(m.start(), m.end(), m, True) for m in _HOLDER.finditer(text)] + [(m.start(), m.end(), m, False) for m in _PIECE.finditer(text)], key=lambda one: one[0])
        for begin, end, match, holds in spots:
            if begin < at:
                continue
            found.append(code(text[at:begin]))
            if holds:
                found.append(Part(key(next(filter(None, match.groups()))), where, holder=match[0]))
            else:
                found.append(Part(key(_reads(code(match[0]))), where, code(match[0])))
            at = end
        return [one for one in [*found, code(text[at:])] if one != '']
    bits = pieces(whole['site'] or '', 'site') + pieces(whole['path'] or '', 'path')
    inside = [one for one in bits if isinstance(one, Part)]
    if len(names) == len(inside) == len(set(names)):
        taken = set(names)
        for part, name in zip(inside, names, strict=True):
            part.key = name
    query = []
    # What is only there when it has a value stands between the others as one piece of code, with a sign of its own.
    may = {at: one for at, said in enumerate(codes) if (one := _OPTIONAL.fullmatch(said)) and bool(one[2]) != bool(one[5])}
    apart = re.sub(_MARKS, lambda m: f'\0{m[0]}\0' if ord(m[0]) - MARK in may else m[0], whole['query'] or '')
    for pair in [one for one in re.split(r'&(?:amp;)?|\0', apart) if one] if whole['query'] is not None else ():
        optional = may.get(ord(pair) - MARK) if re.fullmatch(_MARKS, pair) else None
        if optional:
            query.append(Part(key(unquote(optional[3])), 'query', f'{optional[1]}{optional[4]}<#else></#if>', optional[3]))
            continue
        name, equals, value = pair.partition('=')
        if not equals or not name.strip():
            query.append(code(pair))
            continue
        holds = _IN_QUERY.fullmatch(value.strip())
        filled = '' if holds or not value.strip() else code(value)
        query.append(Part(key(unquote(code(name))), 'query', filled, code(name), value.strip()))
    return Address(setup, bits, query, code(whole['rest'] or ''), sign='&amp;' if '&amp;' in ''.join([whole['query'] or '', *(codes[at] for at in may)]) else '&')


def _left_out(one):
    """Is this a parameter that is not sent when there is nothing for it?"""
    return isinstance(one, Part) and one.where == 'query' and _BLANK.fullmatch(one.code) or False


def write(address):
    """The address as Sculpt keeps it."""
    shown = lambda part: part.code or part.holder or ('{' + part.key + '}' if part.where != 'query' else '')
    line = ''.join(one if isinstance(one, str) else shown(one) for one in address.bits)
    if address.query:
        line, sign = line + '?', address.sign
        for one in sorted(address.query, key=lambda one: bool(_left_out(one))) if address.new else address.query:
            blank, first = _left_out(one), line.endswith(('?', f'{sign}</#if>'))
            if blank:
                line += f'{blank[1]}{one.raw}={blank[2]}{sign}</#if>' if first else f'{blank[1]}{sign}{one.raw}={blank[2]}</#if>'
            else:
                line += ('' if first else sign) + (one if isinstance(one, str) else f'{one.raw}={shown(one)}')
    line += address.rest
    setup, used = address.setup, ''.join(part.code for part in address.parts)
    if not is_code(line):
        return line if not re.sub(re.escape(ASSIGN) + '|' + re.escape(NUMBERS) + r'|\s', '', setup) else setup + line
    if address.new and re.search(r'\bbody\b', used) and not re.search(r'<#assign\s+body\b', setup):
        setup += ASSIGN
    if 'number_format' not in setup and any(re.search(r'\$\{[^{}?]*\}', code) and '?is_number' not in code for code in address.new):
        setup = NUMBERS + setup
    return setup + line


# ------------------------------------------------------------------ the parts as a message

def _pieces(code):
    return [(one['kind'], code[one['at']:one['end']]) for one in parse.Template(code).pieces]


def _quoted(part):
    """What fills a part as a value of JSON."""
    return '"' + ''.join(json.dumps(unquote(said), ensure_ascii=False)[1:-1] if kind == 'text' else said for kind, said in _pieces(part.code)) + '"'


def _unquoted(value):
    """A value of JSON as it stands in an address."""
    out = ''
    for kind, said in _pieces(value.strip()):
        if kind != 'text':
            out += re.sub(r'\?(?:json_string|js_string)\b', '', said)
            continue
        if said.strip() == 'null':
            continue  # A number that is not there.
        said = re.sub(r'(?<!\\)((?:\\\\)*)"', r'\1', said)  # The quotes around it, also the ones inside of a condition.
        try:
            said = json.loads('"' + said + '"')
        except ValueError:
            pass
        out += quote(said, safe="-._~!$'()*,;:@+/")
    return out


def plain(code):
    """A fixed value as people write it: Bill Payment for Bill%20Payment."""
    return unquote(code)


def message(address):
    """The parts as the template of a small message."""
    setup = address.setup if re.search(r'<#assign\s+body\b', address.setup) else address.setup + ASSIGN
    return setup.rstrip() + '\n{\n  ' + ',\n  '.join(f'{json.dumps(part.key, ensure_ascii=False)}: {_quoted(part)}' for part in address.parts) + '\n}'


def asked(address):
    """What stands behind the question mark as a message of its own, and '' when nothing in it is filled at run time. Only there does an address say what the partner calls something."""
    inside = [part for part in address.query if isinstance(part, Part)]
    return message(Address(address.setup, [], inside, '')) if any(is_code(part.code) for part in inside) else ''


class NotThere(ValueError):
    """The path of an address cannot do without one of its parts."""


def with_message(address, changed):
    """The address with its parts as this message has them. A parameter that the message has besides them comes behind the question mark, and one that is gone goes."""
    now = outline(changed, 'REQUEST', 'JSON')
    rows = [('.'.join(str(step) for step in row.path), changed[row.start:row.end]) for row in now.rows]
    values, before = dict(rows), {part.key: (part, _quoted(part)) for part in address.parts}

    def filled(key):
        """What stands in the address for this part. It stays letter for letter when the message has it as it was."""
        part, was = before.get(key, (None, None))
        if part and values[key].strip() == was:
            return part.code
        code = _unquoted(values[key])
        # Empty when it is missing: behind the question mark, its name is left out with it.
        may = re.fullmatch(r'\$\{[^{}]*?(\((\w+(?:\.\w+|\["[^"]*"\]|\[\d+\])+)\)!(?:"")?)(?![\w"(.])[^{}]*\}', code) if part is None or part.where == 'query' else None
        return f'<#if ({may[2]})?has_content>{code.replace(may[1], may[2])}<#else></#if>' if may else code
    for part in address.parts:
        if part.where != 'query' and part.key not in values and not part.open:
            raise NotThere(f'{part.key} is a part of the path, so it cannot be taken away. Put a fixed value there instead.')
    same = lambda one: one if isinstance(one, str) or one.key not in values else Part(one.key, one.where, filled(one.key), one.raw, one.holder)
    bits, path = [same(one) for one in address.bits], {part.key for part in address.parts if part.where != 'query'}
    old, renamed = [part for part in address.query if isinstance(part, Part)], {}
    new = [key for key, _ in rows if key not in path]
    if len(new) == len(old):
        renamed = {key: part for key, part in zip(new, old, strict=True) if key != part.key and key not in before and part.key not in values}
    query, waiting = [], list(new)
    for one in address.query:
        if isinstance(one, str):
            query.append(one)
            continue
        key = next((key for key, part in renamed.items() if part is one), one.key)
        if key in waiting:
            waiting.remove(key)
            query.append(Part(key, 'query', filled(key), one.raw if key == one.key else _name(key), one.holder))
    query += [Part(key, 'query', filled(key), _name(key)) for key in waiting]
    made = Address(address.setup, bits, query, address.rest, sign=address.sign)
    made.new = [*address.new, *(part.code for part in made.parts if part.code not in {one.code for one in address.parts})]
    return made


def _name(key):
    return quote(key, safe='-._~$@[]')


# ------------------------------------------------------------------ what it calls

def called(text, source, source_format='JSON', headers=None, properties=None):
    """(the address for this input, why there is none)."""
    try:
        story = Story(text, source, 'REQUEST', source_format, 'ISO', headers, properties)
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        return '', str(exc)
    return ('', story.end()) if story.end() else (story.result.output.strip(), '')


def retyped(old, typed, names=()):
    """(the address, the names in its path) after a person changed it as it is read: what stood behind {accountNumber} is behind it again, wherever it stands now."""
    known, fresh = {part.key: part for part in read(old, names).parts if part.code and is_code(part.code)}, read(typed)
    for part in fresh.parts:
        # A name in braces is what the page shows for what is filled at run time.
        if part.open and part.holder and part.key in known:
            part.code = known[part.key].code
    setup = read(old).setup if any(is_code(part.code) for part in fresh.parts) else ''
    made = Address(fresh.setup or setup, fresh.bits, fresh.query, fresh.rest, sign=fresh.sign)
    return write(made), [part.key for part in made.bits if isinstance(part, Part) and (part.open or is_code(part.code))]


def site(text):
    """https://api.partner.com of an address, also of one that is a template. '' for one that has only a path, or that is put together from parts."""
    found = re.match(r'(?i)\s*(https?://[^/?#\s<>${}]+)(?=[/?#<]|$)', re.sub(r'<#(?:assign|setting|--)(?:[^>"\']|"[^"]*"|\'[^\']*\')*>', '', str(text or '')))
    return found[1] if found else ''


def pattern(text, names=()):
    """The address as people read it: https://api.partner.com/customers/{accountNumber}?type=WATER."""
    if not is_code(str(text or '')):
        return str(text or '')
    try:
        address = read(text, names)
    except Unreadable:
        return str(text or '')
    shown = lambda one: one if isinstance(one, str) else '{' + one.key + '}' if one.open or is_code(one.code) else one.code
    behind = [one if isinstance(one, str) else f'{one.raw}={shown(one)}' for one in address.query]
    return ''.join(map(shown, address.bits)) + ('?' + '&'.join(behind) if behind else '') + address.rest
