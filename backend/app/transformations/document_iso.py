"""Messages of numbered fields, the way ISO 8583 interfaces describe them.

A table of bits or data elements, one table with a column for each message that marks which fields it has, and dumps with one
field on each line. The result is the same as for any other table or sample: fields, or a payload keyed by field number.
"""
import re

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
_TYPE_LINE = r'[ \t]*(?:(?:DE|F|Bit|Field)?[ \t]*0{1,3}|MTI|Message[ \t]*Type(?:[ \t]*(?:Indicator|Identifier|ID))?)[ \t]*[=:|–-]?[ \t]*[012]\d{3}[ \t]*'
DUMP = re.compile(rf'(?mi)^(?:{_TYPE_LINE}|{_LINE})(?:\n(?:{_TYPE_LINE}|{_LINE})){{3,}}$')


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
    found = {}
    for line in text.splitlines():
        kind = re.match(rf'(?i)(?:{_TYPE_LINE})$', line)
        if kind:
            found.setdefault('0', re.search(r'(\d{4})\s*$', line)[1])
            continue
        split = re.match(r'\s*([^=:|–]+?)\s*(?:\([^)]*\)\s*)?(?:[=:|–]|-(?=\s*\S))\s*(.*?)\s*$', line)
        name = number(split[1]) if split else None
        if name is None or str(name) in found:
            return None
        found[str(name)] = split[2].strip('"\'')
    values = [int(name) for name in found]
    return found if _field_numbers(values) and values == sorted(values) and ('0' in found or not any(' ' in v and len(v) > 40 for v in found.values())) else None


def is_message(payload):
    """Whether a payload is keyed by field numbers."""
    return isinstance(payload, dict) and len(payload) >= 3 and all(str(k).isdigit() and int(k) <= LAST for k in payload) and not any(isinstance(v, (dict, list)) for v in payload.values())


def answers(payload):
    """Whether a message is the answer to another: its type says so, or it carries a response code."""
    kind = str(payload.get('0') or '')
    return kind[2] in '135' if re.fullmatch(r'\d{4}', kind) else '39' in payload


def failed(payload):
    return str(payload.get('39') or '00').strip('0') != ''
