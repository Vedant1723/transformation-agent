"""What a template works with. Every value knows the kind that FreeMarker sees in it, and which input fields it was made of."""
import re
from datetime import datetime, timedelta, timezone
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_UP, Decimal, InvalidOperation, localcontext

from lxml import etree

NOTHING = frozenset()
KINDS = {'text': 'a text', 'number': 'a number', 'switch': 'true or false', 'date': 'a date', 'list': 'a list', 'object': 'an object', 'xml': 'XML', 'function': 'a function', 'macro': 'a macro', 'markup': 'markup', 'empty': 'empty', 'matches': 'what a pattern found'}


class Val:
    """k: its kind. v: the value. o: the input fields it was made of, as paths. path: where it stands in the input itself. made: the parts of a text that was put together in the template."""
    __slots__ = ('k', 'v', 'o', 'path', 'made')

    def __init__(self, k, v, o=NOTHING, path=None, made=None):
        self.k, self.v, self.o, self.path, self.made = k, v, o, path, made

    def __repr__(self):
        return f'{self.k}:{self.v!r}'


class Failure(Exception):
    """The template stops here. sort: missing, kind, convert, place, unknown or other. node: the expression it is about."""
    def __init__(self, sort, message, node=None, **more):
        super().__init__(message)
        self.sort, self.message, self.node, self.more = sort, message, node, more


def text(value, *of):
    return Val('text', value, from_(*of))


def number(value, *of):
    return Val('number', value if isinstance(value, Decimal) else Decimal(value), from_(*of))


def switch(value, *of):
    return Val('switch', bool(value), from_(*of))


def listed(items, *of):
    return Val('list', list(items), from_(*of))


def from_(*values):
    found = NOTHING
    for value in values:
        if value is not None and value.o:
            found = found | value.o if found else value.o
    return found


def wrap(raw, path=()):
    """A value of the JSON input."""
    if isinstance(raw, Val):
        return raw
    if raw is None:
        return None
    here = frozenset((path,)) if path else NOTHING
    if isinstance(raw, bool):
        return Val('switch', raw, here, path)
    if isinstance(raw, (int, Decimal)):
        return Val('number', Decimal(raw), here, path)
    if isinstance(raw, float):
        return Val('number', Decimal(repr(raw)), here, path)
    if isinstance(raw, str):
        return Val('text', raw, here, path)
    if isinstance(raw, dict):
        return Val('object', raw, here, path)
    if isinstance(raw, (list, tuple)):
        return Val('list', raw, here, path)
    if isinstance(raw, etree._Element):
        return Val('xml', [raw], here, path)
    raise TypeError(type(raw))


def items_of(value):
    """The entries of a list, each as a value."""
    if value.k == 'empty':
        return []
    if value.k == 'xml':
        return [Val('xml', [node], frozenset((path,)), path) for node in value.v for path in [way(node)]]
    if value.k == 'matches':
        return value.v['found']
    base = value.path
    return [one if isinstance(one, Val) else wrap(one, (*base, at) if base is not None else ()) for at, one in enumerate(value.v)]


def pairs_of(value):
    """(name, value) of an object."""
    if value.k == 'empty':
        return []
    base = value.path
    return [(name, one if isinstance(one, Val) else wrap(one, (*base, name) if base is not None else ())) for name, one in value.v.items()]


def field_of(value, name, prefixes=None):
    """value.name, or None when it is not there."""
    if value.k == 'empty':
        return None
    if value.k == 'xml':
        return within(value, name, prefixes or {})
    if value.k == 'object':
        one = value.v.get(name)
        return one if isinstance(one, Val) or one is None else wrap(one, (*value.path, name) if value.path is not None else ())
    return None


# ------------------------------------------------------------------ XML

def way(node):
    """The path of an element, as the rest of the app names it: ('{urn:x}Pay', 'ref'), with a number where several are alike."""
    if isinstance(node, Attribute):
        return (*way(node.owner), '@' + node.name)
    if not isinstance(node, etree._Element):
        return ()
    steps = []
    while node is not None and isinstance(node.tag, str):
        parent = node.getparent()
        alike = [one for one in parent if one.tag == node.tag] if parent is not None else []
        steps[:0] = [node.tag, alike.index(node)] if len(alike) > 1 else [node.tag]
        node = parent
    return tuple(steps)


class Attribute:
    __slots__ = ('owner', 'name', 'value')

    def __init__(self, owner, name, value):
        self.owner, self.name, self.value = owner, name, value


class Paper:
    """What is above the first element: the document itself."""
    __slots__ = ('root',)

    def __init__(self, root):
        self.root = root

    def __iter__(self):
        yield self.root

    def iter(self):
        return self.root.iter()

    def xpath(self, code, namespaces):
        # lxml starts at the first element, and the way from the document begins above it.
        if code[:1] == '.':
            code = code[1:] or '/'
        elif re.match(r'(?:child|descendant|descendant-or-self|self)::|[\w*.-]+(?::[\w*.-]+)?(?:[\[/|]|$)', code):
            code = '/' + code
        return self.root.xpath(code, namespaces=namespaces)


def within(value, name, prefixes):
    """The children with this name, the attributes with @, or what an XPath finds. Never missing: there can be none of them."""
    found = []
    for node in value.v:
        if not isinstance(node, (etree._Element, Paper)):
            continue
        if name == '*':
            found += [child for child in node if isinstance(child.tag, str)]
        elif name == '**':
            found += [child for child in node.iter() if isinstance(child.tag, str) and child is not node]
        elif isinstance(node, Paper) and name[:1] == '@':
            found += []
        elif name in ('@@text', '@@markup', '@@nested_markup', '@@qname', '@@local_name', '@@namespace'):
            said = {'@@text': lambda: ''.join(node.itertext()), '@@local_name': lambda: etree.QName(node).localname, '@@qname': lambda: node.prefix + ':' + etree.QName(node).localname if node.prefix else etree.QName(node).localname,
                    '@@namespace': lambda: etree.QName(node).namespace or ''}.get(name, lambda: etree.tostring(node, encoding='unicode', with_tail=False))()
            return Val('text', said, frozenset((way(node),)))
        elif name == '@@':
            found.append(None)
        elif name[:1] == '@':
            found += [Attribute(node, key, one) for key, one in node.attrib.items() if name == '@*' or etree.QName(key).localname == name[1:].split(':')[-1] and (('}' in key) == (':' in name))]
        elif re.fullmatch(r'[\w.-]+', name):
            space = '{%s}' % prefixes['D'] if prefixes.get('D') else ''
            found += [child for child in node if child.tag == space + name]
        elif re.fullmatch(r'[\w.-]+:[\w.-]+', name) and name.split(':')[0] in ('N', 'D', *prefixes):
            space, own = prefixes.get(name.split(':')[0], ''), name.split(':')[1]
            found += [child for child in node if child.tag == ('{%s}' % space if space else '') + own]
        elif re.fullmatch(r'[\w.-]+:[\w.-]+', name):
            pass  # Nobody said what the prefix stands for, so FreeMarker finds nothing.
        else:
            try:
                got = node.xpath(name, namespaces={key: one for key, one in prefixes.items() if key})
            except etree.XPathError as exc:
                raise Failure('unknown', f'{name} is no XPath: {exc}.') from exc
            if not isinstance(got, list):
                return Val('switch', got) if isinstance(got, bool) else Val('number', Decimal(repr(got))) if isinstance(got, float) else Val('text', str(got), frozenset((way(node),)))
            found += [one if isinstance(one, etree._Element) else Attribute(one.getparent(), one.attrname if one.is_attribute else 'text()', str(one)) for one in got if isinstance(one, etree._Element) and isinstance(one.tag, str) or hasattr(one, 'is_attribute')]
    return Val('xml', found, frozenset(way(node) for node in found), None)


def said_by(node):
    """The text of an element. None for one that has other elements in it: FreeMarker does not write that."""
    if isinstance(node, Attribute):
        return node.value
    return None if isinstance(node, Paper) or any(isinstance(child.tag, str) for child in node) else ''.join(node.itertext())


# ------------------------------------------------------------------ numbers as text

def plain(value):
    """1500.0 is 1500."""
    said = format(value, 'f')
    said = said.rstrip('0').rstrip('.') if '.' in said else said
    return '0' if said in ('-0', '') else said


ROUND = {'up': ROUND_UP, 'down': ROUND_DOWN, 'ceiling': ROUND_CEILING, 'floor': ROUND_FLOOR, 'halfDown': ROUND_HALF_DOWN, 'halfEven': ROUND_HALF_EVEN, 'halfUp': ROUND_HALF_UP}


def by_pattern(value, pattern):
    """A number by a pattern of Java's DecimalFormat: 0.00, #,##0.##, 000000, 0%."""
    pattern, _, more = pattern.partition(';;')
    options = dict(re.findall(r"(\w+)=(?:'([^']*)'|\"([^\"]*)\"|(\S+))", more) and [(m[0], m[1] or m[2] or m[3]) for m in re.findall(r"(\w+)=(?:'([^']*)'|\"([^\"]*)\"|(\S+))", more)])
    rounding = ROUND.get(options.get('roundingMode', options.get('ro', 'halfEven')), ROUND_HALF_EVEN)
    parts, quoted, now = [''], False, 0
    for char in pattern:
        if char == "'":
            quoted = not quoted
        if char == ';' and not quoted:
            parts.append('')
            now += 1
            continue
        parts[now] += char

    def cut(part):
        before, body, after, where, i = '', '', '', 0, 0
        while i < len(part):
            char = part[i]
            if char == "'":
                close = part.find("'", i + 1)
                said = part[i + 1:close if close > 0 else len(part)] or "'"
                before, after = (before + said, after) if where == 0 else (before, after + said)
                where = 2 if where else 0
                i = (close if close > 0 else len(part)) + 1
                continue
            if char in '#0,.' and where < 2 or char == 'E' and where == 1 and part[i + 1:i + 2] == '0':
                where = 1
                body += char
                if char == 'E':
                    while part[i + 1:i + 2] == '0':
                        body += '0'
                        i += 1
            else:
                where = 2 if where else 0
                before, after = (before + char, after) if where == 0 else (before, after + char)
            i += 1
        return before, body, after
    before, body, after = cut(parts[0])
    if not body:
        # With no 0 and no # in it, the number is written as it is behind the text.
        return ('-' if value < 0 else '') + before + after + format(abs(value).quantize(Decimal(1), rounding=rounding), 'f')
    if '%' in before + after:
        value *= 100
    elif '‰' in before + after:
        value *= 1000
    number_, _, power = body.partition('E')
    whole, _, rest = number_.partition('.')
    least, most, fewest = whole.replace(',', '').count('0'), len(rest.replace(',', '')), rest.count('0')
    group = len(whole) - whole.rfind(',') - 1 if ',' in whole else 0
    minus = value < 0
    amount, exponent = abs(value), ''
    if power:
        shift = amount.adjusted() - max(least, 1) + 1 if amount else 0
        amount, exponent = amount.scaleb(-shift), 'E' + ('-' if shift < 0 else '') + str(abs(shift)).zfill(len(power))
    with localcontext() as context:
        context.prec = 400
        amount = (-amount if minus else amount).quantize(Decimal(1).scaleb(-most), rounding=rounding)
    minus = amount < 0 or minus and not amount
    digits, _, decimals = format(abs(amount), 'f').partition('.')
    digits = digits.lstrip('0').zfill(least) if least or digits.strip('0') else ''
    decimals = decimals.rstrip('0').ljust(fewest, '0')
    if group:
        digits = ','.join(reversed([digits[max(0, i - group):i] for i in range(len(digits), 0, -group)])) if digits else ''
    if not digits and not decimals:
        digits = '0'
    said = digits + ('.' + decimals if decimals else '') + exponent
    if minus and len(parts) > 1:
        first, _, last = cut(parts[1])
        return first + said + last
    return ('-' if minus else '') + before + said + after


def as_computer(value):
    """?c: digits as every program reads them."""
    if value == value.to_integral_value():
        whole = int(value)
        return str(whole) if abs(whole) < 10 ** 100 else format(value, 'E')
    return plain(value)


def formatted(value, form):
    """A number the way the setting number_format says."""
    if form in ('computer', 'c'):
        return as_computer(value)
    if form in ('number', ''):
        return by_pattern(value, '#,##0.###')
    if form == 'integer':
        return by_pattern(value, '#,##0')
    if form == 'percent':
        return by_pattern(value, '#,##0%')
    if form == 'currency':
        return by_pattern(value, '¤#,##0.00'.replace('¤', '$'))
    return by_pattern(value, form)


# ------------------------------------------------------------------ dates

MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December')
DAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
PART = re.compile(r"'((?:[^']|'')*)'|([A-Za-z])\2*|[^A-Za-z']+")


def zone(name):
    """The time zone of a setting: Africa/Nairobi, GMT+3, UTC."""
    if not name:
        return datetime.now().astimezone().tzinfo
    found = re.fullmatch(r'(?:GMT|UTC)?([+-])(\d{1,2}):?(\d{2})?', name)
    if found:
        return timezone((1 if found[1] == '+' else -1) * timedelta(hours=int(found[2]), minutes=int(found[3] or 0)))
    if name in ('GMT', 'UTC', 'Z'):
        return timezone.utc
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo(name)
    except Exception as exc:
        raise Failure('convert', f'“{name}” is no time zone.') from exc


def offset(moment, colon=False, short=False):
    minutes = int(moment.utcoffset().total_seconds() // 60)
    sign, hours, rest = '-' if minutes < 0 else '+', abs(minutes) // 60, abs(minutes) % 60
    return f'{sign}{hours:02d}' + ('' if short and not rest else (':' if colon else '') + f'{rest:02d}')


def date_text(moment, pattern):
    """A moment by a pattern of Java's SimpleDateFormat."""
    out = []
    for match in PART.finditer(pattern):
        said = match[0]
        if said[0] == "'":
            out.append(match[1].replace("''", "'") if match[1] else "'")
        elif match[2]:
            letter, n = match[2], len(said)
            hour = moment.hour % 12 or 12
            made = {'y': lambda: f'{moment.year % 100:02d}' if n == 2 else str(moment.year).zfill(n), 'u': lambda: str(moment.isoweekday()).zfill(n), 'Y': lambda: f'{moment.year % 100:02d}' if n == 2 else str(moment.year).zfill(n),
                    'M': lambda: MONTHS[moment.month - 1] if n > 3 else MONTHS[moment.month - 1][:3] if n == 3 else str(moment.month).zfill(n), 'L': lambda: str(moment.month).zfill(n), 'd': lambda: str(moment.day).zfill(n), 'D': lambda: str(moment.timetuple().tm_yday).zfill(n),
                    'H': lambda: str(moment.hour).zfill(n), 'k': lambda: str(moment.hour or 24).zfill(n), 'h': lambda: str(hour).zfill(n), 'K': lambda: str(moment.hour % 12).zfill(n), 'm': lambda: str(moment.minute).zfill(n), 's': lambda: str(moment.second).zfill(n),
                    'S': lambda: str(moment.microsecond // 1000).zfill(n), 'a': lambda: 'AM' if moment.hour < 12 else 'PM', 'E': lambda: DAYS[moment.weekday()] if n > 3 else DAYS[moment.weekday()][:3], 'Z': lambda: offset(moment),
                    'X': lambda: 'Z' if not moment.utcoffset() else offset(moment, n == 3, n == 1), 'z': lambda: moment.tzname() or offset(moment), 'G': lambda: 'AD'}.get(letter)
            if not made:
                raise Failure('convert', f'“{letter}” means nothing in a date pattern.', None, pattern=pattern)
            out.append(made())
        else:
            out.append(said)
    return ''.join(out)


READ = {'y': r'(\d+)', 'M': r'(\d{1,2})', 'd': r'(\d{1,2})', 'H': r'(\d{1,2})', 'k': r'(\d{1,2})', 'h': r'(\d{1,2})', 'K': r'(\d{1,2})', 'm': r'(\d{1,2})', 's': r'(\d{1,2})', 'S': r'(\d+)', 'a': r'([AaPp][Mm])', 'E': r'([A-Za-z]+)', 'Z': r'([+-]\d{4}|GMT|UTC)', 'X': r'(Z|[+-]\d{2}(?::?\d{2})?)', 'z': r'([A-Za-z/_]+(?:[+-]\d{1,2}:?\d{2})?|[+-]\d{4})'}


def read_date(said, pattern, where):
    """The moment that a text means by a pattern. Like Java, it reads what is at the front and does not mind more behind it."""
    if pattern in ('', 'iso', 'xs') or pattern.startswith(('iso ', 'xs ')):
        found = re.fullmatch(r'(\d{4})-?(\d\d)-?(\d\d)(?:[T ](\d\d):?(\d\d)(?::?(\d\d)(?:[.,](\d+))?)?(Z|[+-]\d\d(?::?\d\d)?)?)?', said.strip())
        if not found:
            raise ValueError
        year, month, day, hour, minute, second = (int(found[n] or 0) for n in range(1, 7))
        zone_ = timezone.utc if found[8] == 'Z' else zone('GMT' + found[8]) if found[8] else where
        return datetime(year, month, day, hour, minute, second, int((found[7] or '0').ljust(6, '0')[:6]), zone_)
    letters, look, parts = [], '', [m for m in PART.finditer(pattern)]
    if re.search(r'[A-Za-z]', re.sub(r"'[^']*'|[GyYMLwWDdFEuaHkKhmsSzZX]", '', pattern)):
        raise ValueError
    for n, match in enumerate(parts):
        if match[2]:
            letters.append((match[2], len(match[0])))
            tight = n + 1 < len(parts) and parts[n + 1][2]  # yyyyMMdd: every number has as many digits as letters.
            look += r'(\d{%d})' % len(match[0]) if tight and match[2] in 'yMdHhkKmsS' and not (match[2] == 'M' and len(match[0]) > 2) else r'([A-Za-z]+)' if match[2] == 'M' and len(match[0]) > 2 else READ.get(match[2], r'(\S+)')
        else:
            look += re.escape(match[1].replace("''", "'") if match[0][0] == "'" and match[1] else "'" if match[0][0] == "'" else match[0])
    found = re.match(look, said.lstrip() if pattern[:1] != ' ' else said)
    if not found:
        raise ValueError
    got, zone_ = {'y': 1970, 'M': 1, 'd': 1, 'H': 0, 'm': 0, 's': 0, 'S': 0}, where
    half = None
    for (letter, n), value in zip(letters, found.groups()):
        if letter == 'M' and n > 2:
            names = [i for i, name in enumerate(MONTHS, 1) if name.lower().startswith(value.lower()[:3])]
            if not names:
                raise ValueError
            got['M'] = names[0]
        elif letter == 'y' and n == 2 and len(value) == 2:
            year = datetime.now().year
            got['y'] = next(y for y in range(year - 79, year + 21) if y % 100 == int(value))
        elif letter == 'a':
            half = value.upper()
        elif letter in 'ZXz':
            zone_ = timezone.utc if value in ('Z', 'GMT', 'UTC') else zone(value if '/' in value else 'GMT' + value if value[0] in '+-' else value)
        elif letter in 'yMdHmsS':
            got[letter] = int(value)
        elif letter in 'hK':
            got['H'] = int(value) % 12
        elif letter == 'k':
            got['H'] = int(value) % 24
    if half == 'PM':
        got['H'] = got['H'] % 12 + 12
    # The 32nd of January is the 1st of February for Java.
    first = datetime(got['y'] + (got['M'] - 1) // 12, (got['M'] - 1) % 12 + 1, 1, tzinfo=zone_)
    naive = first.replace(tzinfo=None) + timedelta(days=got['d'] - 1, hours=got['H'], minutes=got['m'], seconds=got['s'], milliseconds=got['S'])
    return naive.replace(tzinfo=zone_)


def to_number(said):
    """The number that a text is for ?number, or None."""
    said = said.strip()
    if not re.fullmatch(r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?', said):
        return None
    try:
        return Decimal(said)
    except InvalidOperation:
        return None
