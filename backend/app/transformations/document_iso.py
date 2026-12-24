"""Messages of numbered fields, the way ISO 8583 interfaces describe them.

A table of bits or data elements, one table with a column for each message that marks which fields it has, and dumps with one
field on each line. The result is the same as for any other table or sample: fields, or a payload keyed by field number.
Messages may also be written as <isomsg>, as JSON with a key for each field, or the way they are sent: type, bitmap and values in one line.
"""
import re

from lxml import etree

from app.transformations.document_dots import DOTS, ONLY
from app.transformations.languages import english

LAST = 128
# Numbers that nearly every message has, so that a column which only counts its rows is not taken for one.
USUAL = {0, 3, 4, 7, 11, 12, 13, 32, 37, 39, 41, 42, 48, 49, 54, 70, 102, 103}
# Amounts, dates and times get the form of the message, so its length says nothing about our value.
WRITTEN_ANEW = {4, 5, 6, 7, 8, 12, 13, 14, 15, 16, 17, 28, 73}
_HEAD = re.compile(r'(?:(?:bit|field|de|d\.e|data ?elements?|elements?|iso(?: ?field)?|fld)(?: ?(?:no|number|num|nr|id|position|pos))?|no|number|nr|bit ?map|position|)')
_NUMBER = re.compile(r'(?i)(?:(?:DE|D\.E\.?|F|P|S|Bit|Field|Fld)\s*[-.#]?\s*)?0{0,2}(\d{1,3})(?:\.0)?')
_TYPE = re.compile(r'(?i)(?:x\s*\+\s*)?(?:a|n|an|ans|as|ns|b|z|s|anp)\b[\s.\-(]*(?:l{1,3}var)?[\s.\-(]*(\d{1,3})?\s*\)?(?:[\s,;(]*l{1,3}var\)?)?')
_MARK = re.compile(r'(?i)(?:m|o|c|ce|me|oe|r|x|y|n|e|yes|no|mandatory|optional|conditional|required|present|echo|✓|✔|√|●|\*|-+|–|—|n/?a|not present|absent)?')
_ABSENT = re.compile(r'(?i)(?:n|no|-+|–|—|n/?a|not present|absent)?')
_LINE = r'[ \t]*(?:(?:DE|F|P|S|Bit|Field|Fld)[ \t]*[-.#]?[ \t]*)?\d{1,3}[ \t]*(?:\([^)\n]{1,60}\)[ \t]*)?(?:[=:|]|-|–)[ \t]*[^\s=:|{<][^\n]*'
# "[003] 500000", "DE3 500000", "Field 3 [500000]" and "DE 3 Processing code: 500000": the way the field is written says enough without a sign behind it.
_MARKED = (r'[ \t]*(?:\[[ \t]*(?:DE|F|Bit|Field)?[ \t]*\d{1,3}[ \t]*\]|(?:DE|Bit|Field|Fld|Data[ \t]*Element)[ \t]*[-.#]?[ \t]*\d{1,3}(?!\d))[ \t]*'
           r'(?:\([^)\n]{1,60}\)|[A-Za-z][A-Za-z /,-]{1,50}(?=[ \t]*[=:]))?[ \t]*[=:|–-]?[ \t]*[^\s=:|{<][^\n]*')
_TYPE_LINE = r'[ \t]*\[?[ \t]*(?:(?:DE|F|Bit|Field)?[ \t]*0{1,3}|MTI|Message[ \t]*Type(?:[ \t]*(?:Indicator|Identifier|ID))?)[ \t]*\]?[ \t]*[=:|–-]?[ \t]*[\["\']?[012]\d{3}[\]"\']?[ \t]*'
_GAP = rf'[ \t]*{DOTS}[ \t]*'  # Lines that are left out.
_ANY = f'(?:{_TYPE_LINE}|{_LINE}|{_MARKED})'
DUMP = re.compile(rf'(?mi)^{_ANY}(?:\n(?:{_ANY}|{_GAP})){{3,}}$')


def number(cell):
    """The number of a field: "DE 48", "F048", "P-48" and "48" are 48, and "MTI" is 0."""
    cell = str(cell or '').strip(' .:*#\t\n')
    if re.fullmatch(r'(?i)mti|message\s*type(?:\s*(?:id|identifier|indicator))?', cell):
        return 0
    found = _NUMBER.fullmatch(cell)
    return int(found[1]) if found and int(found[1]) <= LAST else None


def _field_numbers(values):
    """Whether these are numbers of fields, and not a count of the rows."""
    counted = values[:6] == list(range(values[0], values[0] + len(values[:6]))) if values else True
    return len(values) >= 3 and len(set(values) & USUAL) >= 2 and not (counted and len(values) > 4) and not (counted and values[0] == 1)


def numbered(rows):
    """(header row, column) of a table of numbered fields, or None."""
    for head, row in enumerate(rows[:3]):
        for at, cell in enumerate(row):
            if not _HEAD.fullmatch(re.sub(r'\s+', ' ', english(str(cell)[:60])).strip(' .:#').lower()):
                continue
            cells = [r[at] for r in rows[head + 1:] if at < len(r) and r[at].strip()]
            values = [v for v in map(number, cells) if v is not None]
            if len(values) >= .7 * len(cells) and _field_numbers(values):
                return head, at
    return None


def side_of(cell):
    """request or response for "0200", "0210 (Response)" and "Request"."""
    found = re.search(r'\b[012][1-8](\d)[0-5]\b', cell)
    if found:
        return 'request' if found[1] in '024' else 'response'
    from app.transformations.document_sections import role_of
    said = role_of(cell)
    return said[0] if said and said[2] else None


def marked(rows, head):
    """{column: side} when a table marks for each field in which message it is, with a column for each of them."""
    found = {}
    for at, cell in enumerate(rows[head]):
        side = side_of(cell) if cell.strip() and len(cell) < 60 else None
        if side:
            values = [(r[at] if at < len(r) else '').strip() for r in rows[head + 1:]]
            if any(values) and all(_MARK.fullmatch(v) for v in values):
                found[at] = side
    return found if len(set(found.values())) == 2 else {}


def present(mark):
    """(is the field in this message, is it required) from its mark."""
    mark = mark.strip()
    if _ABSENT.fullmatch(mark):
        return False, None
    return True, True if re.fullmatch(r'(?i)m|me|r|x|y|yes|mandatory|required|present|✓|✔|√|●|\*', mark) else False if re.fullmatch(r'(?i)o|oe|optional', mark) else None


def sides(rows, head, at, text_of):
    """[(request, response or None, fields)] of a table of numbered fields. text_of(row): the row as the document writes it."""
    from app.transformations.document_sections import columns, is_required, role_of
    title, body = rows[head], rows[head + 1:]
    header = {kind: index for kind, index in columns([c if i != at else '' for i, c in enumerate(title)]).items()}
    wide = max(len(r) for r in rows)
    cell = lambda row, index: (row[index] or '').strip() if index is not None and index < len(row) else ''
    shapes = {index: sum(bool(cell(r, index) and _TYPE.fullmatch(cell(r, index))) for r in body) for index in range(wide) if index != at}
    shape = max(shapes, key=shapes.get, default=None)
    shape = shape if shape is not None and shapes[shape] >= .6 * len(body) and shape != header.get('required') else header.get('type')
    label = next((i for i in (header.get('name'), header.get('description')) if i is not None and i != shape), None)
    marks = marked(rows, head)
    above = ' '.join(c for c in rows[head - 1] if c) if head else ''
    lead = role_of(above) if head else None
    found, types = {}, {}

    def kind_in(text, side):
        """The table names the type of its message, 0200 for example, in a title. Not every table has a row for it as well."""
        said = re.search(r'\b[012][1-8]\d[0-5]\b', text)
        if said:
            types.setdefault(side, (said[0], text.strip()))
    for index, side in marks.items():
        kind_in(title[index], side)
    if lead:
        kind_in(above, lead[0])
    for row in body:
        name = number(cell(row, at))
        if name is None:
            only = ' '.join(dict.fromkeys(c.strip() for c in row if c.strip())) if sum(bool(c.strip()) for c in set(row)) == 1 else ''
            turned = role_of(only) if only else None
            lead = turned if turned and turned[2] else lead
            if turned and turned[2]:
                kind_in(only, lead[0])
            continue
        item = {'name': str(name), 'evidence': text_of(row), 'type': 'string'}
        kind = _TYPE.fullmatch(cell(row, shape))
        if kind and kind[1] and name not in WRITTEN_ANEW:
            item['max_length'] = int(kind[1])  # A shorter value is padded when the message is packed.
        about = [t for t in dict.fromkeys((cell(row, label), cell(row, header.get('description')))) if t]
        if about:
            item['description'] = re.sub(r'\s+', ' ', ': '.join(about))[:300]
        needed = is_required(cell(row, header.get('required')), title[header['required']]) if 'required' in header and header['required'] not in marks else None
        if needed is not None:
            item['required'] = needed
        example = cell(row, header.get('example'))
        if example and len(example) <= 200:
            # A narrow column breaks a long number anywhere.
            item['example'] = re.sub(r'\s*\n\s*', '' if re.search(r'\d', example) and ' ' not in example else ' ', example).strip('"')
        if marks:
            for index, side in marks.items():
                there, needed = present(cell(row, index))
                if there:
                    one = {**item, **({'required': needed} if needed is not None else {})}
                    found.setdefault(side, []).append(one)
        else:
            found.setdefault(lead[0] if lead else None, []).append(item)
    for side, (kind, said) in types.items():
        own = next((f for f in found.get(side, []) if f['name'] == '0'), None)
        if own:
            own.setdefault('example', kind)
        elif found.get(side):
            found[side].insert(0, {'name': '0', 'evidence': said, 'type': 'string', 'description': 'Message type', 'required': True, 'example': kind})
    return [(side, fields) for side, fields in found.items() if fields]


def dump(text):
    """The payload of lines such as "4=000000050000", or None when they are something else, a numbered list for example."""
    found, typed, words, marked_ = {}, False, 0, 0
    for line in text.splitlines():
        if ONLY.fullmatch(line):
            continue
        kind = re.match(rf'(?i)(?:{_TYPE_LINE})$', line)
        if kind:
            found.setdefault('0', re.search(r'(\d{4})\W*$', line)[1])
            typed = True
            continue
        split = re.match(r'\s*([^=:|–]+?)\s*(?:\([^)]*\)\s*)?(?:[=:|–]|-(?=\s*\S))\s*(.*?)\s*$', line)
        name = number(split[1]) if split else None
        if name is None:
            split = re.match(r'(?i)\s*(\[[^\]]*\]|(?:DE|Bit|Field|Fld|Data\s*Element)\s*[-.#]?\s*\d{1,3}(?!\d))\s*(?:\([^)]*\)|[A-Za-z][A-Za-z /,-]{1,50}(?=\s*[=:]))?\s*[=:|–-]?\s*(.*?)\s*$', line)
            name = number(re.sub(r'(?i)^data\s*element', 'DE', split[1].strip('[] \t'))) if split else None
            marked_ += 1
        if name is None or str(name) in found:
            return None
        value = split[2]
        value = value[1:-1].strip() if re.fullmatch(r'\[.*\]', value) else value.strip('"\'')
        value = '' if ONLY.fullmatch(value) else value
        words += bool(value) and not re.search(r'\d', value)
        found[str(name)] = value
    values = [int(name) for name in found]
    if not _field_numbers(sorted(values)) or words * 2 > len(found) or marked_ and words * 3 > len(found) + 2:
        return None  # The second is a list of what the fields mean, not a message.
    if values != sorted(values) and not typed:
        return None
    if '0' not in found and any(' ' in v and len(v) > 40 for v in found.values()):
        return None
    return in_order(found)


def in_order(found):
    return {name: found[name] for name in sorted(found, key=int)}


# ---------------------------------------------------------------- messages in another shape

_FIELD_TAG = r'<(?:field|bit|de|element|fld|dataelement)\s[^<>]*'
_TAG_LINES = re.compile(rf'(?i)(?:{_FIELD_TAG}/>\s*|{_FIELD_TAG}>[^<>]*</[A-Za-z]+>\s*){{4,}}')
_NAMES = ('id', 'no', 'num', 'number', 'nr', 'bit', 'field', 'de', 'index', 'pos', 'name')


def from_xml(text):
    """The payload of <isomsg><field id="3" value="000000"/>…</isomsg>, or None for any other XML."""
    if not re.search(rf'(?i){_FIELD_TAG}', text):
        return None
    try:
        root = etree.fromstring(text.encode(), etree.XMLParser(resolve_entities=False, no_network=True, remove_comments=True, remove_pis=True))
    except (etree.XMLSyntaxError, ValueError):
        return None
    found, holder = {}, next((node for node in [root, *root] if sum(1 for one in node if _numbered_tag(one) is not None) >= 3), None)
    if holder is None:
        return None
    for node in holder:
        name = _numbered_tag(node)
        if name is None:
            continue
        said = {key.lower(): value for key, value in node.attrib.items()}
        value = next((said[key] for key in ('value', 'val', 'v', 'data') if key in said), None)
        # A field with parts of its own: their values, one after the other, as they are sent.
        value = value if value is not None else ''.join(part.get('value') or part.text or '' for part in node) if len(node) else node.text or ''
        found.setdefault(str(name), '' if ONLY.fullmatch(value) else value.strip())
    mti = next((node.text or node.get('value') for node in root.iter() if isinstance(node.tag, str) and etree.QName(node).localname.lower() in ('mti', 'messagetype')), None)
    if mti and re.fullmatch(r'\s*\d{4}\s*', mti):
        found.setdefault('0', mti.strip())
    return in_order(found) if _field_numbers(sorted(map(int, found))) else None


def _numbered_tag(node):
    if not isinstance(node.tag, str) or etree.QName(node).localname.lower() not in ('field', 'bit', 'de', 'element', 'fld', 'dataelement', 'isomsg'):
        return None
    said = {key.lower(): value for key, value in node.attrib.items()}
    return next((number(said[key]) for key in _NAMES if key in said), None)


def spoken(payload):
    """The payload of JSON that has a key for each field, "3", "DE3" or "F003", with the type as "MTI" or "0", or None."""
    if not isinstance(payload, dict):
        return None
    parts, found = dict(payload), {}
    for key, value in payload.items():
        if isinstance(value, dict) and len(value) >= 3 and all(number(name) is not None for name in value):
            parts.pop(key)  # {"mti": "0200", "fields": {"3": …}}
            parts.update(value)
            break
    for key, value in parts.items():
        name = number(key)
        if name is None or isinstance(value, (dict, list)) or str(name) in found:
            return None
        found[str(name)] = '' if value is None else str(value)
    return in_order(found) if '0' in found and _field_numbers(sorted(map(int, found))) else None


def named(text):
    """Whether a text says that it is about ISO 8583 messages."""
    return bool(re.search(r'(?i)\bISO[\s_-]*8583\b|\bjpos\b|<isomsg\b', text))


# ---------------------------------------------------------------- the message as it is sent

# Fields of a fixed length, and how many digits say the length of the others (ISO 8583:1987, as text).
_FIXED = {3: 6, 4: 12, 5: 12, 6: 12, 7: 10, 8: 8, 9: 8, 10: 8, 11: 6, 12: 6, 13: 4, 14: 4, 15: 4, 16: 4, 17: 4, 18: 4, 19: 3, 20: 3, 21: 3, 22: 3, 23: 3, 24: 3, 25: 2, 26: 2, 27: 1, 28: 9, 29: 9, 30: 9, 31: 9,
          37: 12, 38: 6, 39: 2, 40: 3, 41: 8, 42: 15, 43: 40, 49: 3, 50: 3, 51: 3, 52: 16, 53: 16, 64: 16, 66: 1, 67: 2, 68: 3, 69: 3, 70: 3, 71: 4, 72: 4, 73: 6, 74: 10, 75: 10, 76: 10, 77: 10, 78: 10, 79: 10, 80: 10, 81: 10,
          82: 12, 83: 12, 84: 12, 85: 12, 86: 16, 87: 16, 88: 16, 89: 16, 90: 42, 91: 1, 92: 2, 93: 5, 94: 7, 95: 42, 96: 16, 97: 17, 98: 25, 128: 16}
_VARIABLE = {2: 2, 32: 2, 33: 2, 34: 2, 35: 2, 44: 2, 45: 2, 99: 2, 100: 2, 101: 2, 102: 2, 103: 2}  # All others: three digits.
_DIGITS = {3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 32, 33, 53, 70, 73, 90}
# What the versions of 1993 and 2003 changed.
_LATER = {12: 12, 22: 12, 24: 3, 25: 4, 26: 4, 28: 6, 29: 3, 30: 24, 39: 3}
_WIRE = re.compile(r'(?<![0-9A-Za-z])(?:ISO\d{9}|[0-9A-Fa-f]{4}(?=[012][1-8][0-9][0-5][0-9A-Fa-f]{16}))?([012][1-8][0-9][0-5])([0-9A-Fa-f]{16})(?=[0-9A-Za-z])')


def unpack(text):
    """(payload, its length) of a message that starts the text, or None when its values do not add up."""
    head = re.match(r'([012]\d{3})([0-9A-Fa-f]{16})', text)
    if not head:
        return None
    bits, start = f'{int(head[2], 16):064b}', 20
    if bits[0] == '1':
        more = re.match(r'[0-9A-Fa-f]{16}', text[20:36])
        if not more:
            return None
        bits, start = bits + f'{int(more[0], 16):064b}', 36
    fields = [at for at, bit in enumerate(bits, 1) if bit == '1' and at not in (1, 65)]
    if len(fields) < 3 or not set(fields) & USUAL:
        return None
    for later in ({}, _LATER) if head[1][0] == '0' else (_LATER, {}):
        found, at = {'0': head[1]}, start
        for name in fields:
            size = later.get(name) or _FIXED.get(name)
            if size is None:
                digits = _VARIABLE.get(name, 3)
                said = text[at:at + digits]
                if not re.fullmatch(r'\d+', said):
                    break
                at, size = at + digits, int(said)
            value = text[at:at + size]
            if len(value) < size and (name != fields[-1] or len(value) < size - 3 and not value.strip()) or '\n' in value or name in _DIGITS and not re.fullmatch(r'\d+', value):
                break
            found[str(name)], at = value.strip() if name in (41, 42, 43) else value, at + size
        else:
            return found, at
    return None


def others(text):
    """[(start, end, payload, note)] of messages that are tags without an element around them, or written the way they are sent."""
    found = []
    if re.search(rf'(?i){_FIELD_TAG}', text):
        for tags in _TAG_LINES.finditer(text):
            payload = from_xml(f'<isomsg>{tags[0]}</isomsg>')
            if payload and not re.search(r'(?i)<isomsg[^<>]*>\s*(?:<!--[^<>]*-->\s*)?$', text[max(tags.start() - 400, 0):tags.start()]):
                found.append((tags.start(), tags.end(), payload, ''))
    for wire in _WIRE.finditer(text):
        if found and found[-1][1] > wire.start(1):
            continue
        # A long line that runs over the edge of the page goes on below.
        lines = text[wire.start(1):wire.start(1) + 6000].split('\n')
        for count in range(1, min(len(lines), 40) + 1):
            whole = ''.join(lines[:count])
            read = unpack(whole)
            if read and not whole[read[1]:].strip(' "\'|,;'):
                found.append((wire.start(), wire.start(1) + sum(map(len, lines[:count])) + count - 1, read[0], 'read the fields from the bitmap of the message'))
                break
            if count < len(lines) and not lines[count].strip():
                break
    return sorted(found, key=lambda one: one[0])


def is_message(payload):
    """Whether a payload is keyed by field numbers."""
    return isinstance(payload, dict) and len(payload) >= 3 and all(str(k).isdigit() and int(k) <= LAST for k in payload) and not any(isinstance(v, (dict, list)) for v in payload.values())


def answers(payload):
    """Whether a message is the answer to another: its type says so, or it carries a response code."""
    kind = str(payload.get('0') or '')
    return kind[2] in '135' if re.fullmatch(r'\d{4}', kind) else '39' in payload


def failed(payload):
    return str(payload.get('39') or '00').strip('0') != ''
