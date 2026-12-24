"""The part after a question mark. Each takes the value before it, and what stands in brackets behind it."""
import functools
import json
import math
import re
import struct
from datetime import datetime, timezone
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from urllib.parse import quote

from lxml import etree

from app.freemarker import values as V
from app.freemarker.values import Failure, Val, from_, items_of, listed, number, pairs_of, said_by, switch, text, wrap

DO, ARGS = {}, {}
# These also answer when there is no value.
CALM = {'has_content', 'exists', 'default', 'if_exists', 'cn'}


def built_in(names, least=0, most=0, optional=False):
    """least, most: how many values stand in brackets. optional: the brackets can be left out."""
    def keep(function):
        for name in names.split():
            DO[name], ARGS[name] = function, (least, most, optional)
        return function
    return keep


def said(env, value, node):
    return env.text(value, node)


def of_kind(value, node, *kinds):
    if value.k not in kinds and not (value.k == 'empty' and ('text' in kinds or 'list' in kinds or 'object' in kinds)) and not (value.k == 'matches' and ('list' in kinds or 'switch' in kinds)) and not (value.k == 'xml' and 'list' in kinds):
        raise Failure('kind', f'{V.KINDS[kinds[0]].capitalize()} is needed here, and this is {V.KINDS[value.k]}.', node.a, wanted=kinds[0], got=value.k)
    return value


def num(env, value, node):
    if value.k != 'number':
        raise Failure('kind', f'A number is needed here, and this is {V.KINDS[value.k]}.', node, wanted='number', got=value.k)
    return value.v


# ------------------------------------------------------------------ is something there

@built_in('has_content')
def has_content(env, node, value, args):
    return switch(value is not None and filled(value), value)


def filled(value):
    if value.k in ('text', 'markup'):
        return bool(value.v)
    if value.k == 'empty':
        return False
    if value.k in ('list', 'object', 'xml'):
        return bool(value.v)
    if value.k == 'matches':
        return bool(value.v['found'])
    return True


@built_in('exists')
def exists(env, node, value, args):
    return switch(value is not None, value)


@built_in('if_exists')
def if_exists(env, node, value, args):
    return value if value is not None else Val('empty', '')


@built_in('default', 1, 99)
def default(env, node, value, args):
    return next((one for one in (value, *args) if one is not None), None)


# ------------------------------------------------------------------ texts

def of_text(names, least=0, most=0, optional=False):
    """A built-in that takes a text and gives something made of it."""
    def keep(function):
        @built_in(names, least, most, optional)
        def run(env, node, value, args):
            if value.k == 'markup':
                raise Failure('kind', 'This is markup already, and no text any more.', node.a, wanted='text', got='markup')
            made = function(env, node, said(env, value, node.a), args or [])
            return made if isinstance(made, Val) else Val('switch' if isinstance(made, bool) else 'number' if isinstance(made, (int, Decimal)) else 'text', Decimal(made) if isinstance(made, int) and not isinstance(made, bool) else made, from_(value, *(args or [])))
        return function
    return keep


def arg(env, node, args, at, other=None):
    if len(args) <= at or args[at] is None:
        return other
    value = args[at]
    if value.k not in ('text', 'empty', 'xml') and not (value.k == 'matches' and value.v['text'] is not None) and node.name not in ANY:
        raise Failure('kind', f'?{node.name} needs a text in the brackets, and this is {V.KINDS[value.k]}.', node, wanted='text', got=value.k)
    return said(env, value, node)


# Whatever stands in the brackets of these is written as a text first.
ANY = {'string', 'date', 'time', 'datetime', 'replace', 'split', 'matches', 'url', 'url_path'}


of_text('upper_case')(lambda env, node, s, a: s.upper())
of_text('lower_case')(lambda env, node, s, a: s.lower())
of_text('c_upper_case')(lambda env, node, s, a: s.upper())
of_text('c_lower_case')(lambda env, node, s, a: s.lower())
of_text('trim')(lambda env, node, s, a: s.strip(''.join(map(chr, range(33)))))
of_text('length')(lambda env, node, s, a: len(s))
of_text('cap_first')(lambda env, node, s, a: re.sub(r'\S', lambda m: m[0].upper(), s, count=1))
of_text('uncap_first')(lambda env, node, s, a: re.sub(r'\S', lambda m: m[0].lower(), s, count=1))
of_text('capitalize')(lambda env, node, s, a: re.sub(r'\S+', lambda m: m[0][:1].upper() + m[0][1:].lower(), s))
of_text('chop_linebreak')(lambda env, node, s, a: re.sub(r'(?:\r\n|\r|\n)$', '', s))
of_text('contains', 1, 1)(lambda env, node, s, a: arg(env, node, a, 0) in s)
of_text('starts_with', 1, 1)(lambda env, node, s, a: s.startswith(arg(env, node, a, 0)))
of_text('ends_with', 1, 1)(lambda env, node, s, a: s.endswith(arg(env, node, a, 0)))
of_text('ensure_ends_with', 1, 1)(lambda env, node, s, a: s if s.endswith(arg(env, node, a, 0)) else s + arg(env, node, a, 0))
of_text('remove_beginning', 1, 1)(lambda env, node, s, a: s[len(arg(env, node, a, 0)):] if s.startswith(arg(env, node, a, 0)) else s)
of_text('remove_ending', 1, 1)(lambda env, node, s, a: s[:-len(arg(env, node, a, 0))] if arg(env, node, a, 0) and s.endswith(arg(env, node, a, 0)) else s)
of_text('word_list')(lambda env, node, s, a: listed([text(word) for word in s.split()]))
of_text('index_of', 1, 2)(lambda env, node, s, a: s.find(arg(env, node, a, 0), max(0, int(num(env, a[1], node)) if len(a) > 1 else 0)))
of_text('last_index_of', 1, 2)(lambda env, node, s, a: s.rfind(arg(env, node, a, 0), 0, int(num(env, a[1], node)) + len(arg(env, node, a, 0)) if len(a) > 1 else None))


@of_text('ensure_starts_with', 1, 3)
def ensure_starts_with(env, node, s, a):
    look = arg(env, node, a, 0)
    if len(a) == 1:
        return s if s.startswith(look) else look + s
    flags = arg(env, node, a, 2, '')
    return s if pattern(look if len(a) == 2 or 'r' in flags else re.escape(look), flags, node).match(s) else arg(env, node, a, 1) + s


@of_text('substring', 1, 2)
def substring(env, node, s, a):
    first, last = int(num(env, a[0], node)), int(num(env, a[1], node)) if len(a) > 1 else len(s)
    if not 0 <= first <= last <= len(s):
        raise Failure('place', f'This text has only {len(s)} characters.', node)
    return s[first:last]


JAVA = re.compile(r'\\([pP])\{(\w+)\}')
CLASSES = {'Digit': r'\d', 'Alpha': 'A-Za-z', 'Alnum': 'A-Za-z0-9', 'Upper': 'A-Z', 'Lower': 'a-z', 'Space': r'\s', 'L': r'^\W\d_', 'Lu': 'A-Z', 'Ll': 'a-z', 'N': r'\d', 'Nd': r'\d', 'Punct': r'!-/:-@\[-`{-~', 'IsAlphabetic': r'^\W\d_', 'ASCII': r'\x00-\x7f'}


@functools.lru_cache(maxsize=512)
def compiled(look, flags):
    look = JAVA.sub(lambda m: ('[' + ('^' if m[1] == 'P' else '') + CLASSES[m[2]] + ']') if m[2] in CLASSES else m[0], look)
    look = re.sub(r'\\Q(.*?)(?:\\E|$)', lambda m: re.escape(m[1]), look)
    look = re.sub(r'\(\?<([A-Za-z]\w*)>', r'(?P<\1>', look).replace('\\z', '\\Z').replace('\\h', '[ \\t\\xa0]')
    return re.compile(look, (re.I if 'i' in flags else 0) | (re.M if 'm' in flags else 0) | (re.S if 's' in flags else 0) | (re.X if 'c' in flags else 0) | re.ASCII)


def pattern(look, flags, node=None):
    try:
        return compiled(look, ''.join(sorted(set(flags) & set('imsc'))))
    except re.error as exc:
        raise Failure('convert', f'“{look}” is no pattern that can be read: {exc}.', node) from exc


@of_text('replace', 2, 3)
def replace(env, node, s, a):
    look, other, flags = arg(env, node, a, 0), arg(env, node, a, 1), arg(env, node, a, 2, '')
    first = 1 if 'f' in flags else 0
    if 'r' not in flags:
        if 'i' in flags:
            return re.sub(re.escape(look), lambda _: other, s, count=first, flags=re.I)
        return s.replace(look, other, 1 if first else -1) if look or not s else other + ''.join(char + other for char in s)
    found = pattern(look, flags, node)

    def write(match):
        def group(m):
            if m[1]:
                return m[1]
            at = int(m[2])
            while at > match.re.groups and at > 9:
                at //= 10
            if at > match.re.groups:
                raise Failure('place', f'The pattern has no group {at}.', node)
            return (match[at] or '') + m[2][len(str(at)):]
        return re.sub(r'\\(.)|\$(\d{1,2})', group, other)
    return found.sub(write, s, count=first)


@of_text('split', 1, 2)
def split(env, node, s, a):
    look, flags = arg(env, node, a, 0), arg(env, node, a, 1, '')
    if 'r' in flags or 'i' in flags:
        parts = pattern(look if 'r' in flags else re.escape(look), flags, node).split(s)
        while parts and not parts[-1] and 'r' in flags:
            parts.pop()
    elif not look:
        parts = list(s)
    else:
        parts = s.split(look)
    return listed([text(part) for part in parts])


@built_in('matches', 1, 2)
def matches(env, node, value, args):
    s, flags = said(env, value, node.a), arg(env, node, args, 1, '')
    look = pattern(arg(env, node, args, 0), flags, node)

    def one(match):
        return Val('object' if False else 'matches', {'whole': None, 'text': match[0], 'groups': [match[0], *[g if g is not None else '' for g in match.groups()]], 'found': []}, value.o)
    found = [one(m) for m in look.finditer(s)]
    whole = look.fullmatch(s)
    return Val('matches', {'whole': whole is not None, 'text': None, 'groups': one(whole).v['groups'] if whole else [s], 'found': found}, value.o)


@built_in('groups')
def groups(env, node, value, args):
    if value.k != 'matches':
        raise Failure('kind', '?groups needs what ?matches found.', node.a, wanted='matches', got=value.k)
    return listed([text(group, value) for group in value.v['groups']], value)


def keep_(name, function):
    @of_text(name, 1, 2)
    def run(env, node, s, a):
        look, flags = arg(env, node, a, 0), arg(env, node, a, 1, '')
        if 'r' in flags or 'i' in flags:
            spots = [m.span() for m in pattern(look if 'r' in flags else re.escape(look), flags, node).finditer(s)]
        else:
            spots = [m.span() for m in re.finditer(re.escape(look), s)]
        return function(s, spots, look)


keep_('keep_before', lambda s, spots, look: s[:spots[0][0]] if spots else s)
keep_('keep_before_last', lambda s, spots, look: s[:spots[-1][0]] if spots else s)
keep_('keep_after', lambda s, spots, look: s[spots[0][1]:] if spots else '')
keep_('keep_after_last', lambda s, spots, look: s[spots[-1][1]:] if spots else '')


def pad(name, left):
    @of_text(name, 1, 2)
    def run(env, node, s, a):
        width, fill = int(num(env, a[0], node)), arg(env, node, a, 1, ' ')
        if not fill:
            raise Failure('convert', 'A text is not filled up with nothing.', node)
        more = width - len(s)
        if more <= 0:
            return s
        if left:
            return (fill * (more // len(fill) + 1))[:more] + s
        # On the right the filling goes on from where it would stand if it began with the text.
        whole = fill * (width // len(fill) + 2)
        return s + whole[len(s) % len(fill):][:more]


pad('left_pad', True)
pad('right_pad', False)


def shorten(s, most, room, way, dots):
    """The front of a text that is left when it is cut, the way FreeMarker finds a good place for that."""
    def word_ends(at):
        return at + 1 >= len(s) or s[at + 1].isspace()
    if way != 'c':
        least = max(math.ceil(Decimal(most) * Decimal('0.75')) - room - 2, 0) if way == 'auto' else 0
        for at in range(min(most - room - 2, len(s) - 1), least - 1, -1):
            if not s[at].isspace() and word_ends(at):
                return s[:at + 1] + ' '
        if way == 'w':
            return ''
    at = most - room - 1
    if at >= 0 and word_ends(at):
        at -= 1
    while at >= 0 and (s[at].isspace() or dots and s[at] in '.\u2026' and not word_ends(at)):
        at -= 1
    return s[:at + 1] + (' ' if word_ends(at) else '') if at >= 0 else ''


@built_in('truncate truncate_w truncate_c truncate_m truncate_w_m truncate_c_m', 1, 3)
def truncate(env, node, value, args):
    s, most, rich = said(env, value, node.a), int(num(env, args[0], node)), node.name.endswith('_m')
    if most < 0:
        raise Failure('place', 'A text cannot be shorter than nothing.', node)
    if rich and len(args) < 2:
        end, room = "<span class='truncateTerminator'>[&#8230;]</span>", 3
    else:
        end = args[1].v if rich and len(args) > 1 and args[1].k == 'markup' else arg(env, node, args, 1, '[...]')
        room = len(end)
    room = int(num(env, args[2], node)) if len(args) > 2 else room
    if len(s) <= most:
        return text(s, value)
    front = shorten(s, most, room, {'truncate_w': 'w', 'truncate_c': 'c'}.get(node.name.removesuffix('_m'), 'auto'), end[:1] in ('.', '\u2026') if not end.startswith('<span') else True)
    if rich and (len(args) < 2 or args[1].k == 'markup'):
        return Val('markup', re.sub(r'[&<>"\']', lambda m: HTML[m[0]], front) + end, from_(value))
    return text(front + end, value, *args[1:2])


# ------------------------------------------------------------------ writing a text safely

def as_json(s, script=False):
    out = []
    for i, c in enumerate(s):
        code = ord(c)
        near = s[i - 1] if i else ''
        after = s[i + 1:i + 2]
        hexed = f'\\x{code:02X}' if script and code < 0x100 else f'\\u{code:04X}'
        if code <= 0x1f:
            out.append({'\n': '\\n', '\r': '\\r', '\f': '\\f', '\b': '\\b', '\t': '\\t'}.get(c, hexed))
        elif c in '"\\' or c == "'" and script or c == '/' and (not i or near == '<'):
            out.append('\\' + c)
        elif c == '>' and (not i or near in ']-' and (i == 1 or s[i - 2] == near)):
            out.append('\\>' if script else hexed)
        elif c == '<' and (not after or after in '!?') or 0x7f <= code <= 0x9f or code in (0x2028, 0x2029):
            out.append(hexed)
        else:
            out.append(c)
    return ''.join(out)


HTML = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}
of_text('json_string')(lambda env, node, s, a: as_json(s))
of_text('js_string')(lambda env, node, s, a: as_json(s, True))
of_text('html xhtml web_safe')(lambda env, node, s, a: re.sub(r'[&<>"\']', lambda m: HTML[m[0]], s))
of_text('xml')(lambda env, node, s, a: re.sub(r'[&<>"\']', lambda m: '&apos;' if m[0] == "'" else HTML[m[0]], s))
of_text('rtf')(lambda env, node, s, a: re.sub(r'[\\{}]', lambda m: '\\' + m[0], s))
of_text('j_string')(lambda env, node, s, a: ''.join('\\' + {'\n': 'n', '\r': 'r', '\t': 't', '\f': 'f', '\b': 'b', '"': '"', '\\': '\\'}[c] if c in '\n\r\t\f\b"\\' else f'\\u{ord(c):04x}' if ord(c) < 32 else c for c in s))


def address(env, node, s, a, safe):
    charset = arg(env, node, a, 0) or env.settings.get('url_escaping_charset')
    if not charset:
        raise Failure('other', '?url needs to know the character set, such as ?url("UTF-8").', node)
    return quote(s, safe=safe, encoding=charset)


of_text('url', 0, 1, True)(lambda env, node, s, a: address(env, node, s, a, "_-.!~'()*"))
of_text('url_path', 0, 1, True)(lambda env, node, s, a: address(env, node, s, a, "_-.!~'()*/"))


@built_in('esc no_esc')
def esc(env, node, value, args):
    form = env.output
    if form not in ('HTML', 'XML', 'XHTML'):
        raise Failure('other', f'?{node.name} needs an output format, such as <#ftl output_format="XML">.', node)
    if value.k == 'markup':
        return value
    s = said(env, value, node.a)
    return Val('markup', env.escaped(s) if node.name == 'esc' else s, value.o)


@built_in('markup_string')
def markup_string(env, node, value, args):
    return text(of_kind(value, node, 'markup').v, value)


# ------------------------------------------------------------------ from one kind to another

@built_in('string', 0, 99, True)
def string(env, node, value, args):
    few = 2 if value.k == 'switch' else 1
    if args is not None and len(args) != few:
        raise Failure('other', f'?string takes {few} {"value" if few == 1 else "values"} for {V.KINDS[value.k]}, and gets {len(args)}.', node)
    if value.k == 'switch':
        if args is not None:
            return text(said(env, args[0] if value.v else args[1], node), value, *args)
        form = env.settings.get('boolean_format', 'true,false')
        yes, _, no = ('true,false' if form == 'c' else form).partition(',')
        return text(yes if value.v else no, value)
    if value.k == 'number':
        return text(V.formatted(value.v, arg(env, node, args, 0) if args else env.settings.get('number_format', 'number')), value)
    if value.k == 'date':
        return text(env.date_text(value, arg(env, node, args, 0) if args else None, node), value)
    if args is not None:
        raise Failure('kind', f'?string("…") formats a number or a date, and this is {V.KINDS[value.k]}.', node.a, wanted='number', got=value.k)
    return text(said(env, value, node.a), value)


@built_in('c cn')
def c(env, node, value, args):
    if value is None:
        return text('null')
    if value.k in ('switch', 'matches'):
        return text('true' if env.is_true(value, node.a) else 'false', value)
    if value.k == 'number':
        return text(V.as_computer(value.v), value)
    if value.k in ('text', 'empty') or value.k == 'xml':
        return text('"' + as_json(said(env, value, node.a)) + '"', value)
    raise Failure('kind', f'?c writes a number, a text or true and false, and this is {V.KINDS[value.k]}.', node.a, wanted='number', got=value.k)


@built_in('number')
def to_number(env, node, value, args):
    # Also a number goes through its text: 1500 is written as 1,500 where nothing else is set, and that is no number.
    s = said(env, value, node.a)
    made = V.to_number(s) if s == s.strip() else None
    if made is None:
        raise Failure('convert', f'“{s}” is no number.', node.a, to='number', text=s)
    return number(made, value)


@built_in('boolean')
def to_switch(env, node, value, args):
    s = said(env, value, node.a)
    if s not in ('true', 'false'):
        raise Failure('convert', f'“{s}” is neither true nor false.', node.a, to='switch', text=s)
    return switch(s == 'true', value)


def moment(name, sort):
    @built_in(name, 0, 1, True)
    def run(env, node, value, args):
        if value.k == 'date':
            if args is not None:
                raise Failure('kind', f'This is a date already, so ?{node.name} has nothing to read. ?string("…") writes it in another form.', node.a, wanted='text', got='date')
            if sort != value.v[1] and value.v[1] != 'datetime':
                raise Failure('kind', f'A {value.v[1]} alone is no {sort}.', node.a, wanted=sort, got=value.v[1])
            return Val('date', (value.v[0], sort), value.o)
        s, form = said(env, value, node.a), arg(env, node, args or [], 0, env.settings.get(sort + '_format', ''))
        try:
            return Val('date', (V.read_date(s, form, env.zone()), sort), from_(value, *(args or [])))
        except ValueError as exc:
            raise Failure('convert', f'“{s}” is no {"date" if sort == "date" else "time" if sort == "time" else "date with a time"}' + (f' like {form}.' if form else '.'), node.a, to=sort, text=s, form=form) from exc


moment('date', 'date')
moment('time', 'time')
moment('datetime', 'datetime')


@built_in('date_if_unknown time_if_unknown datetime_if_unknown')
def if_unknown(env, node, value, args):
    when, sort = of_kind(value, node, 'date').v
    return Val('date', (when, node.name.split('_')[0] if sort == 'unknown' else sort), value.o)


@built_in('number_to_date number_to_time number_to_datetime')
def from_epoch(env, node, value, args):
    return Val('date', (datetime.fromtimestamp(int((num(env, value, node.a) + Decimal('0.5')).to_integral_value(ROUND_FLOOR)) / 1000, timezone.utc).astimezone(env.zone()), node.name[10:]), value.o)


@built_in('long int short byte double float')
def whole(env, node, value, args):
    if value.k == 'date' and node.name == 'long':
        return number(int(value.v[0].timestamp() * 1000), value)
    made = num(env, value, node.a)
    if node.name in ('double', 'float'):
        near = struct.unpack('f', struct.pack('f', float(made)))[0] if node.name == 'float' else float(made)
        return number(Decimal(repr(near)) if node.name == 'double' else Decimal(near), value)
    size = {'long': 64, 'int': 32, 'short': 16, 'byte': 8}[node.name]
    made = int(made) & ((1 << size) - 1)
    return number(made - (1 << size) if made >> (size - 1) else made, value)


def iso(name):
    # Only ?iso itself, with nothing said about the zone, needs one in the brackets.
    asks = 0 if 'utc' in name or 'local' in name else 1

    @built_in(name, asks, asks)
    def run(env, node, value, args):
        when, sort = of_kind(value, node, 'date').v
        rest = name.replace('iso_utc', '').replace('iso_local', '').replace('iso', '').strip('_').split('_')
        at = when.astimezone(timezone.utc) if 'utc' in name else when.astimezone(V.zone(arg(env, node, args, 0))) if args else when.astimezone(env.zone())
        clock = '%H' if 'h' in rest else '%H:%M' if 'm' in rest else '%H:%M:%S'
        said_ = at.strftime(clock) + (f'.{at.microsecond // 1000:03d}' if 'ms' in rest and at.microsecond else '')
        shift = '' if 'nz' in rest or sort == 'date' or sort == 'time' and 'fz' not in rest and not args and False else 'Z' if not at.utcoffset() else V.offset(at, True)
        return text(at.strftime('%Y-%m-%d') if sort == 'date' else said_ + shift if sort == 'time' else at.strftime('%Y-%m-%dT') + said_ + shift, value)


for one in 'iso iso_h iso_h_nz iso_local iso_local_h iso_local_h_nz iso_local_m iso_local_m_nz iso_local_ms iso_local_ms_nz iso_local_nz iso_m iso_m_nz iso_ms iso_ms_nz iso_nz iso_utc iso_utc_fz iso_utc_h iso_utc_h_nz iso_utc_m iso_utc_m_nz iso_utc_ms iso_utc_ms_nz iso_utc_nz'.split():
    iso(one)


@built_in('eval')
def evaluate(env, node, value, args):
    from app.freemarker.parse import Expressions, Mistake
    s = said(env, value, node.a)
    try:
        return env.value(Expressions(s).whole())
    except Mistake as exc:
        raise Failure('convert', f'“{s[:60]}” is no expression: {exc.message}', node.a) from exc


@built_in('eval_json')
def evaluate_json(env, node, value, args):
    s = said(env, value, node.a)
    try:
        return wrap(json.loads(s, parse_float=Decimal), value.path if value.path is not None else ())
    except ValueError as exc:
        raise Failure('convert', 'This text is no JSON.', node.a, to='json', text=s) from exc


@built_in('interpret')
def interpret(env, node, value, args):
    from app.freemarker.parse import read
    return Val('macro', ('text', read(said(env, value, node.a))), value.o)


# ------------------------------------------------------------------ numbers

def of_number(name, function, least=0, most=0):
    built_in(name, least, most)(lambda env, node, value, args: number(function(num(env, value, node.a)), value))


of_number('abs', abs)
of_number('floor', lambda n: n.to_integral_value(ROUND_FLOOR))
of_number('ceiling', lambda n: n.to_integral_value(ROUND_CEILING))
of_number('round', lambda n: (n + Decimal('0.5')).to_integral_value(ROUND_FLOOR))
built_in('is_nan is_infinite')(lambda env, node, value, args: switch(num(env, value, node.a) is None, value))


@built_in('lower_abc upper_abc')
def abc(env, node, value, args):
    n, out = num(env, value, node.a), ''
    if n != int(n) or n >= 2 ** 31:
        raise Failure('convert', 'Only whole numbers can be written with letters.', node.a)
    n = int(n)
    if n < 1:
        raise Failure('convert', 'Only 1 and more can be written with letters.', node.a)
    while n:
        n, rest = divmod(n - 1, 26)
        out = chr((97 if node.name[0] == 'l' else 65) + rest) + out
    return text(out, value)


# ------------------------------------------------------------------ yes and no, and choosing

@built_in('then', 2, 2)
def then(env, node, value, args):
    raise AssertionError('The runner does this one: only the chosen side is worked out.')


@built_in('switch', 2, 99)
def choose(env, node, value, args):
    raise AssertionError('The runner does this one.')


KIND_OF = {'is_string': ('text', 'xml', 'empty', 'matches'), 'is_number': ('number',), 'is_boolean': ('switch', 'matches'), 'is_date': ('date',), 'is_date_like': ('date',), 'is_sequence': ('list', 'xml', 'empty', 'matches'), 'is_enumerable': ('list', 'xml', 'empty', 'matches'), 'is_indexable': ('list', 'xml', 'empty', 'matches'),
           'is_collection': (), 'is_collection_ex': ('xml', 'empty'), 'is_hash': ('object', 'xml', 'empty', 'namespace'), 'is_hash_ex': ('object', 'empty', 'namespace'), 'is_method': ('function',), 'is_macro': ('macro',), 'is_directive': ('macro',), 'is_node': ('xml',), 'is_markup_output': ('markup',), 'is_transform': ()}


@built_in(' '.join(KIND_OF))
def is_kind(env, node, value, args):
    if value.k == 'xml':
        # One element is a text, a node and an object at once. Several of them are a list, and an object.
        one = len(value.v) == 1
        return switch({'is_string': one, 'is_node': one, 'is_sequence': True, 'is_enumerable': True, 'is_indexable': True, 'is_hash': True, 'is_collection_ex': True}.get(node.name, False), value)
    if value.k == 'matches' and value.v['text'] is not None:
        return switch(node.name in ('is_string',), value)
    return switch(value.k in KIND_OF[node.name], value)


@built_in('is_date_only is_time is_datetime is_unknown_date_like')
def is_sort(env, node, value, args):
    return switch(value.k == 'date' and value.v[1] == {'is_date_only': 'date', 'is_time': 'time', 'is_datetime': 'datetime'}.get(node.name, 'unknown'), value)


built_in('has_api')(lambda env, node, value, args: switch(value.k in ('object', 'list') and value.path is not None, value))


# ------------------------------------------------------------------ lists

def entries(env, value, node):
    if value.k not in ('list', 'empty', 'xml', 'matches'):
        raise Failure('kind', f'A list is needed here, and this is {V.KINDS[value.k]}.', node, wanted='list', got=value.k)
    return items_of(value)


@built_in('size')
def size(env, node, value, args):
    if value.k == 'object':
        return number(len(value.v), value)
    return number(len(entries(env, value, node.a)), value)


@built_in('first last')
def first(env, node, value, args):
    found = entries(env, value, node.a)
    return (found[0] if node.name == 'first' else found[-1]) if found else None


built_in('reverse')(lambda env, node, value, args: listed(reversed(entries(env, value, node.a)), value))
built_in('sequence')(lambda env, node, value, args: listed(entries(env, value, node.a), value))


@built_in('join', 1, 3)
def join(env, node, value, args):
    parts = []
    for one in entries(env, value, node.a):
        if one is not None:
            parts.append(one)
    between, empty, after = arg(env, node, args, 0), arg(env, node, args, 1, ''), arg(env, node, args, 2, '')
    return text(between.join(said(env, one, node.a) for one in parts) + after if parts else empty, value, *parts)


@built_in('chunk', 1, 2)
def chunk(env, node, value, args):
    found, many = entries(env, value, node.a), int(num(env, args[0], node))
    if many < 1:
        raise Failure('convert', 'A part has at least one entry.', node)
    parts = [found[i:i + many] for i in range(0, len(found), many)]
    if len(args) > 1 and parts:
        parts[-1] = parts[-1] + [args[1]] * (many - len(parts[-1]))
    return listed([listed(part, value) for part in parts], value)


def same(env, a, b, node):
    """== for looking something up: other kinds are simply different."""
    try:
        return a is not None and b is not None and env.compare(a, '==', b, node)
    except Failure:
        return False


@built_in('seq_contains', 1, 1)
def seq_contains(env, node, value, args):
    return switch(any(same(env, one, args[0], node) for one in entries(env, value, node.a)), value, args[0])


@built_in('seq_index_of seq_last_index_of', 1, 2)
def seq_index_of(env, node, value, args):
    found = entries(env, value, node.a)
    start = int(num(env, args[1], node)) if len(args) > 1 else None
    order = range(max(0, start or 0), len(found)) if node.name == 'seq_index_of' else range(min(len(found) - 1, start if start is not None else len(found)), -1, -1)
    return number(next((at for at in order if same(env, found[at], args[0], node)), -1), value, args[0])


def sorting(env, one, node):
    if one is None:
        raise Failure('missing', 'An entry has nothing to sort by.', node)
    if one.k == 'number':
        return 0, one.v
    if one.k == 'date':
        return 0, one.v[0]
    if one.k == 'switch':
        return 0, one.v
    s = said(env, one, node)
    # Java's alphabet: small and capital letters together, the small one first.
    return 0, [char.casefold() for char in s], [char.isupper() for char in s]


def in_order(env, node, found, key):
    keys = [key(one) for one in found]
    kinds = {one.k for one in keys if one is not None}
    if len(kinds) > 1 and not kinds <= {'text', 'xml', 'empty'}:
        raise Failure('kind', 'Texts and numbers cannot be sorted together.', node, wanted='text', got='number')
    return [one for _, one in sorted(zip([sorting(env, one, node) for one in keys], range(len(found))), key=lambda pair: pair[0])]


@built_in('sort')
def sort(env, node, value, args):
    found = entries(env, value, node.a)
    return listed([found[i] for i in in_order(env, node, found, lambda one: one)], value)


@built_in('sort_by', 1, 1)
def sort_by(env, node, value, args):
    found = entries(env, value, node.a)
    path = [said(env, one, node) for one in items_of(args[0])] if args[0].k == 'list' else [said(env, args[0], node)]

    def key(one):
        for name in path:
            one = V.field_of(one, name) if one is not None else None
        return one
    return listed([found[i] for i in in_order(env, node, found, key)], value)


@built_in('min max')
def least(env, node, value, args):
    found = [one for one in entries(env, value, node.a) if one is not None]
    best = None
    for one in found:
        if best is None or env.compare(one, '<' if node.name == 'min' else '>', best, node):
            best = one
    return best


# What stands before these is a list, and before all others that need something in brackets a text.
LISTS = {'chunk', 'join', 'seq_contains', 'seq_index_of', 'seq_last_index_of', 'sort_by'}
FUNCTIONS = {'filter', 'map', 'take_while', 'drop_while'}


def half_done(env, node, value):
    """${x?left_pad}, without the brackets."""
    if node.name in LISTS:
        entries(env, value, node.a)
    elif node.name.startswith('iso'):
        of_kind(value, node, 'date')
    elif node.name not in CALM:
        said(env, value, node.a)
    return Val('function', ('open', node, value))


def with_function(name):
    @built_in(name, 1, 1)
    def run(env, node, value, args):
        found, out, going = entries(env, value, node.a), [], True
        if args[0].k not in ('function', 'macro'):
            raise Failure('kind', f'?{name} needs a function in the brackets, such as x -> x.name, and this is {V.KINDS[args[0].k]}.', node, wanted='function', got=args[0].k)
        for one in found:
            made = env.call_with(args[0], [one], node)
            if name == 'map':
                if made is None:
                    raise Failure('missing', 'The function of ?map gave nothing for one of the entries.', node)
                out.append(made)
                continue
            if made is None or made.k != 'switch':
                raise Failure('kind', f'The function of ?{name} has to give true or false.', node, wanted='switch', got=made.k if made else 'missing')
            if name == 'filter' and made.v:
                out.append(one)
            elif name == 'take_while':
                if not made.v:
                    break
                out.append(one)
            elif name == 'drop_while':
                going = going and made.v
                if not going:
                    out.append(one)
        return listed(out, value)


for one in ('filter', 'map', 'take_while', 'drop_while'):
    with_function(one)


# ------------------------------------------------------------------ objects and XML

@built_in('keys values')
def keys(env, node, value, args):
    if value.k == 'xml':
        raise Failure('kind', 'XML has no ?keys. Go through its children with ?children.', node.a, wanted='object', got='xml')
    of_kind(value, node, 'object')
    return listed([text(name) if node.name == 'keys' else one for name, one in pairs_of(value)], value)


def nodes(env, value, node):
    if value.k != 'xml':
        raise Failure('kind', f'This is about XML, and this is {V.KINDS[value.k]}.', node.a, wanted='xml', got=value.k)
    if len(value.v) != 1:
        raise Failure('missing', 'There is no such element.' if not value.v else f'There are {len(value.v)} such elements.', node.a)
    return value.v[0]


def xml(found):
    return Val('xml', found, frozenset(V.way(one) for one in found))


built_in('children')(lambda env, node, value, args: listed([xml([child]) for child in nodes(env, value, node) if isinstance(child.tag, str)], value))
def above(one):
    if isinstance(one, V.Paper):
        return None
    if isinstance(one, V.Attribute):
        return one.owner
    parent = one.getparent()
    return parent if parent is not None else V.Paper(one)


@built_in('parent')
def parent(env, node, value, args):
    one = above(nodes(env, value, node))
    return xml([one]) if one is not None else None


@built_in('root ancestors')
def ancestors(env, node, value, args):
    one, found = nodes(env, value, node), []
    while (one := above(one)) is not None:
        found.append(xml([one]))
    return listed(found, value) if node.name == 'ancestors' else found[-1] if found else value


built_in('node_name')(lambda env, node, value, args: text(one.name if isinstance(one := nodes(env, value, node), V.Attribute) else '@document' if isinstance(one, V.Paper) else etree.QName(one).localname, value))
built_in('node_type')(lambda env, node, value, args: text('attribute' if isinstance(one := nodes(env, value, node), V.Attribute) else 'document' if isinstance(one, V.Paper) else 'element', value))
built_in('node_namespace')(lambda env, node, value, args: text(etree.QName(nodes(env, value, node)).namespace or '', value))
built_in('next_sibling previous_sibling')(lambda env, node, value, args: xml([one]) if (one := (nodes(env, value, node).getnext() if node.name[0] == 'n' else nodes(env, value, node).getprevious())) is not None else None)


# ------------------------------------------------------------------ in a list: about the variable, not its value

LOOP = {'index': lambda l: number(l.at), 'counter': lambda l: number(l.at + 1), 'has_next': lambda l: switch(l.at + 1 < l.size), 'is_first': lambda l: switch(l.at == 0), 'is_last': lambda l: switch(l.at + 1 == l.size), 'is_even_item': lambda l: switch(l.at % 2 == 1), 'is_odd_item': lambda l: switch(l.at % 2 == 0),
        'item_parity': lambda l: text('odd' if l.at % 2 == 0 else 'even'), 'item_parity_cap': lambda l: text('Odd' if l.at % 2 == 0 else 'Even')}

# Known, and not run here: they need the server, or are about the program around the template.
OUTSIDE = {'api', 'new', 'namespace', 'absolute_template_name', 'with_args', 'with_args_last', 'item_cycle'}
NAMES = set(DO) | set(LOOP) | OUTSIDE
