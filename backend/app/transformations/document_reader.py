"""Read partner documents into ordered text and tables. Nothing is stored or sent anywhere.

Word, Excel, PowerPoint, PDF, OpenDocument, RTF, web pages, mail, archives, text and spreadsheets as text are read here with what
they show on the page. The contracts that programs read (OpenAPI, Postman, WSDL ...) are in document_specs.py.
"""
import io
import os
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field

from lxml import etree

from app.transformations import document_links, ocr



def setting(name, usual, least, most):
    """A whole number from an optional environment variable. Whatever else stands there, the usual one counts."""
    found = re.match(r'\s*(\d{1,6})\s*$', os.getenv(name, ''))
    return min(max(int(found[1]), least), most) if found else usual


MAX_MB = setting('DOCUMENT_MAX_MB', 10, 1, 200)
MAX_BYTES = MAX_MB * 1_000_000
MAX_UNPACKED = max(60_000_000, 3 * MAX_BYTES)
MAX_PAGES = setting('DOCUMENT_MAX_PAGES', 400, 1, 5000)  # Of a PDF: one processor reads about ten in a second.
MAX_SECONDS = 35          # For a PDF while somebody waits for the answer: a gateway in front of the server waits 60 seconds. See document_pages.Reading.
MAX_FILES = 40            # Documents that are read from one archive or mail.
MAX_CELL = 20_000         # Characters of one cell.
WORD = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
SHEET = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RELATION = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
DRAWING = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
SLIDE = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
FALLBACK = '{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback'
SUPPORTED = 'Upload a PDF, Word, Excel, PowerPoint, OpenDocument, web page, mail, ZIP, Postman, OpenAPI, WSDL or text file.'


@dataclass
class Block:
    kind: str                     # heading, text, code, table, image (text is then what OCR read, if anything) or note (for the person who uploads)
    text: str = ''
    rows: list = field(default_factory=list)
    page: int | None = None
    level: int | None = None      # of a heading, when the document has levels: 1 is the highest
    strong: bool = False          # printed in bold as a whole
    gap: bool = False             # an empty line comes before it
    scanned: bool = False         # read by OCR from a scanned page
    links: list = field(default_factory=list)  # [(words, address)] of links that the text does not show


class Printed(list):
    """The blocks of a document, and what stands at the top or the bottom of its pages: who it is from, most of the time."""
    running = ()


def under_its_header(rows):
    """A table whose cells were printed over, or have space around their lines, comes with empty columns. Its cells belong below the four titles that it has."""
    wide, head = max((len(row) for row in rows), default=0), next(((i, row) for i, row in enumerate(rows) if any((c or '').strip() for c in row)), None)
    titles = [at for at, cell in enumerate(head[1]) if (cell or '').strip()] if head else []
    if len(titles) < 2 or wide < 2 * len(titles) or len(rows) < 2:
        return rows
    edges = [(one + other) / 2 for one, other in zip(titles, titles[1:])]
    found, split = [], 0
    for row in rows:
        cells = [''] * len(titles)
        for at, cell in enumerate(row):
            cell = (cell or '').strip()
            if cell:
                place = sum(at >= edge for edge in edges)
                split += bool(cells[place])
                # An address that something was printed over is in pieces.
                cells[place] += ('' if not cells[place] or cells[place].endswith(('.', '/')) or cell.startswith(('/', '.')) else ' ') + cell
        if any(cells):
            found.append(cells)
    return found if split <= max(2, .2 * len(found)) else rows


def with_headers(blocks, headers, running=()):
    """Blocks with what the header or footer of every page says about the address, right below the title."""
    blocks = Printed(blocks)
    blocks.running = [line for line, _ in Counter(running).most_common(6)]
    if headers:
        at = 1 if blocks and blocks[0].kind == 'heading' else 0
        blocks[at:at] = [Block('text', text, page=blocks[0].page if blocks else None, gap=True) for text in dict.fromkeys(headers)]
    return blocks


def targets_of(package, name):
    """{id: target} of the links and pictures of a part of an Office file."""
    folder, _, file = name.rpartition('/')
    try:
        return {r.get('Id'): r.get('Target') for r in part(package, f'{folder}/_rels/{file}.rels')}
    except (KeyError, ValueError, etree.XMLSyntaxError):
        return {}


def xml(data):
    return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False))


def archive(data):
    try:
        package = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError('This file is damaged or password protected. Save it again without a password.') from exc
    if sum(item.file_size for item in package.infolist()) > MAX_UNPACKED:
        raise ValueError('This document is too large once unpacked. Split it and upload the API sections.')
    return package


def part(package, name):
    try:
        return xml(package.read(name))
    except KeyError as exc:
        raise ValueError('This Office file is missing its main content. Save it again and retry.') from exc
    except (RuntimeError, zipfile.BadZipFile) as exc:
        raise ValueError('This file is damaged or password protected. Save it again without a password.') from exc


# ---------------------------------------------------------------- Word

def word_styles(package):
    """{style id: (heading level or None, is it a table of contents)}: the names inside are English in every language of Word."""
    try:
        root = part(package, 'word/styles.xml')
    except (ValueError, etree.XMLSyntaxError):
        return {}
    own, parents = {}, {}
    for style in root.iter(WORD + 'style'):
        key, named = style.get(WORD + 'styleId'), style.find(WORD + 'name')
        name = (named.get(WORD + 'val') if named is not None else '') or ''
        based, outline = style.find(WORD + 'basedOn'), style.find(f'{WORD}pPr/{WORD}outlineLvl')
        parents[key] = based.get(WORD + 'val') if based is not None else None
        heading = re.match(r'(?i)heading (\d)', name)
        level = int(heading[1]) if heading else 0 if re.fullmatch(r'(?i)(?:sub)?title', name) else None
        if level is None and outline is not None and (outline.get(WORD + 'val') or '9').isdigit() and int(outline.get(WORD + 'val')) < 9:
            level = int(outline.get(WORD + 'val')) + 1
        own[key] = (level, bool(re.match(r'(?i)toc\b|table of (?:contents|figures)', name)))
    def resolve(key, depth=0):
        level, contents = own.get(key, (None, False))
        if (level is None and not contents) and parents.get(key) and depth < 8:
            return resolve(parents[key], depth + 1)
        return level, contents
    return {key: resolve(key) for key in own}


def read_docx(data):
    package = archive(data)
    body = part(package, 'word/document.xml').find(WORD + 'body')
    if body is None:
        raise ValueError('This Office file is missing its main content. Save it again and retry.')
    links, uris = targets_of(package, 'word/document.xml'), []
    styles, pictures = word_styles(package), ocr.Allowance()

    def picture(node):
        """The text OCR reads in a picture of the paragraph, or '' when there is none or it cannot be read."""
        found = node.find('.//' + DRAWING + 'blip')
        if found is None:
            return None
        target = links.get(found.get(RELATION + 'embed'), '')
        if not pictures.another() or not target:
            return ''
        name = 'word/' + target.lstrip('/').removeprefix('word/')
        try:
            info = package.getinfo(name)
        except KeyError:
            return ''
        return ocr.read(package.read(name)) if info.file_size <= 8_000_000 else ''

    def words(node):
        """The text of a paragraph or cell. Text boxes count once: Word writes them twice, for old and new readers."""
        out, fields = [], []
        def link(begin, uri):
            shown = ''.join(out[begin:])
            out[begin:] = [document_links.mark(shown, uri, uris)]
        def walk(item):
            for child in item:
                tag = child.tag
                if tag == WORD + 't':
                    out.append(child.text or '')
                elif tag == WORD + 'hyperlink' and links.get(child.get(RELATION + 'id')):
                    begin = len(out)
                    walk(child)
                    link(begin, links[child.get(RELATION + 'id')])
                elif tag == WORD + 'fldSimple':
                    begin, said = len(out), re.search(r'HYPERLINK\s+"([^"]+)"', child.get(WORD + 'instr') or '')
                    walk(child)
                    if said:
                        link(begin, said[1])
                elif tag == WORD + 'fldChar':
                    # A link as a field: what it does, and then the words that are shown for it.
                    step = child.get(WORD + 'fldCharType')
                    if step == 'begin':
                        fields.append(['', None])
                    elif fields and step == 'separate':
                        fields[-1][1] = len(out)
                    elif fields and step == 'end':
                        code, begin = fields.pop()
                        said = re.search(r'HYPERLINK\s+"([^"]+)"', code)
                        if said and begin is not None:
                            link(begin, said[1])
                elif tag == WORD + 'instrText':
                    if fields:
                        fields[-1][0] += child.text or ''
                elif tag == WORD + 'tab':
                    out.append('\t')
                elif tag in (WORD + 'br', WORD + 'cr'):
                    out.append('\n')
                elif tag == WORD + 'noBreakHyphen':
                    out.append('-')
                elif tag in (FALLBACK, WORD + 'pPr', WORD + 'rPr', WORD + 'del'):
                    continue
                else:
                    if tag == WORD + 'p' and out and not out[-1].endswith('\n'):
                        out.append('\n')
                    walk(child)
        walk(node)
        return ''.join(out)

    def bold(node):
        runs = [run for run in node.iter(WORD + 'r') if any((t.text or '').strip() for t in run.iter(WORD + 't'))]
        def on(run):
            mark = run.find(f'{WORD}rPr/{WORD}b')
            return mark is not None and mark.get(WORD + 'val') not in ('0', 'false')
        return bool(runs) and all(on(run) for run in runs)

    def cells(row):
        found = []
        for cell in row.iter(WORD + 'tc'):
            if next(a for a in cell.iterancestors(WORD + 'tr')) is not row:
                continue
            span = cell.find(f'{WORD}tcPr/{WORD}gridSpan')
            wide = int(span.get(WORD + 'val')) if span is not None and (span.get(WORD + 'val') or '').isdigit() else 1
            found += [words(cell).strip()[:MAX_CELL]] + [''] * min(wide - 1, 30)
        return found

    blocks, gap = [], False
    def table(node):
        """A table; a table inside one of its cells follows on its own, after the text of the cell's row."""
        rows = []
        def flush():
            if rows:
                blocks.append(Block('table', rows=list(rows)))
                rows.clear()
        for row in node.iter(WORD + 'tr'):
            if next(a for a in row.iterancestors(WORD + 'tbl')) is not node:
                continue
            inner = [t for t in row.iter(WORD + 'tbl') if next(a for a in t.iterancestors(WORD + 'tbl')) is node]
            if not inner:
                rows.append(cells(row))
                continue
            flush()
            for cell in row.findall(WORD + 'tc'):
                walk(cell)
        flush()

    def walk(parent):
        nonlocal gap
        for node in parent:
            if node.tag == WORD + 'p':
                style, outline = node.find(f'{WORD}pPr/{WORD}pStyle'), node.find(f'{WORD}pPr/{WORD}outlineLvl')
                name = (style.get(WORD + 'val') or '') if style is not None else ''
                level, contents = styles.get(name, (None, False))
                if level is None and re.match(r'(?i)heading|title', name):
                    level = int((re.search(r'\d', name) or ['1'])[0]) if 'eading' in name else 0
                if level is None and outline is not None and (outline.get(WORD + 'val') or '').isdigit() and int(outline.get(WORD + 'val')) < 9:
                    level = int(outline.get(WORD + 'val')) + 1
                text = words(node)
                if text.strip() and not contents:
                    # A "heading" with a whole sample or paragraph in it is a style that was applied by mistake.
                    heading = level is not None and len(text) < 200 and not re.search(r'[{<]', document_links.without(text))
                    blocks.append(Block('heading' if heading else 'text', text, level=level if heading else None, strong=not heading and len(text) < 200 and bold(node), gap=gap))
                gap = not text.strip()
                seen = picture(node)
                if seen is not None:
                    blocks.append(Block('image', seen))
            elif node.tag == WORD + 'tbl':
                table(node)
                gap = False
            elif node.tag == WORD + 'sdt':
                content = node.find(WORD + 'sdtContent')
                if content is not None:
                    walk(content)
            elif node.tag in (WORD + 'ins', WORD + 'smartTag', WORD + 'customXml'):
                walk(node)
    walk(body)
    said, running = [], []
    for name in package.namelist():
        if re.fullmatch(r'word/(?:header|footer)\d*\.xml', name):
            try:
                lines = [words(node).strip() for node in part(package, name).iter(WORD + 'p')]
            except (ValueError, etree.XMLSyntaxError):
                continue
            running += [piece.strip() for line in lines for piece in re.split(r'\t+|\s{3,}', line) if re.search(r'[A-Za-z]{3}', piece)]
            said += [line for line in (block.text for block in document_links.resolved([Block('text', line) for line in lines], uris)) if document_links.says_address(line)]
    return with_headers(document_links.resolved(blocks, uris), said, running)


# ---------------------------------------------------------------- Excel

def column(letters):
    index = 0
    for letter in letters:
        index = index * 26 + ord(letter) - 64
    return index


def opens_table(rows, at):
    """Whether a row is the header of a table of its own: it names what fields or APIs have, or fields that are numbered."""
    from app.transformations import document_iso
    from app.transformations.document_sections import CARD, columns, label_kind
    header = columns(rows[at])
    if len(header) >= 2 and 'name' in header or len({label_kind(c) for c in rows[at] if c} & CARD) >= 2:
        return True
    found = document_iso.numbered(rows[at:at + 40])
    return found is not None and found[0] == 0


def grid(name, rows):
    """A sheet as blocks. rows: (number, cells). A gap in the numbers ends a table, and runs of one column are notes or samples."""
    blocks, table, last = [Block('heading', name or 'Sheet', level=1)], [], 0

    def write(part):
        if not part:
            return
        if max(len([c for c in r if c]) for r in part) >= 2:
            blocks.append(Block('table', rows=part))
        else:
            for row in part:
                text = next((c for c in row if c), '')
                blocks.append(Block('text', text, gap=not re.match(r'\s*[{}\[\]"<]', text)))  # Every row of a sheet stands on its own.

    def flush():
        part, start, at = list(table), 0, 0
        table.clear()
        alone = [sum(bool(c) for c in row) == 1 for row in part]
        while at < len(part):
            end = at
            while end < len(part) and alone[end]:
                end += 1
            if end > at:
                # "Bill Payment", what it does, and then its table: titles and samples between two tables of one sheet.
                sampled = any(re.match(r'\s*[{<\[]', c) for row in part[at:end] for c in row if c)
                if (at or end > 1) and end < len(part) and opens_table(part, end) or sampled or end == len(part) and end - at > 1:
                    write(part[start:at])
                    write(part[at:end])
                    start = end
            at = end + 1 if end == at else end
        write(part[start:])
    for number, cells in rows:
        if number > last + 1:
            flush()
        last = number
        if any(cells):
            table.append(cells)
        else:
            flush()
    flush()
    return blocks


MAX_ROWS = 20_000  # Of one sheet.


def sheet_rows(package, name):
    """The rows of a sheet, one after the other: a large one as a whole takes most of the memory of a server."""
    with package.open(name) as file:
        for _, row in etree.iterparse(file, tag=SHEET + 'row', resolve_entities=False, no_network=True, load_dtd=False):
            yield row
            row.clear()
            while row.getprevious() is not None:
                del row.getparent()[0]


def read_xlsx(data):
    package = archive(data)
    names = set(package.namelist())
    shared = []
    if 'xl/sharedStrings.xml' in names:
        shared = [''.join(t.text or '' for t in item.iter(SHEET + 't') if t.getparent().tag != SHEET + 'rPh') for item in part(package, 'xl/sharedStrings.xml')]
    targets = {r.get('Id'): r.get('Target') for r in part(package, 'xl/_rels/workbook.xml.rels')}
    blocks = []
    for sheet in part(package, 'xl/workbook.xml').iter(SHEET + 'sheet'):
        target = targets.get(sheet.get(RELATION + 'id'), '')
        path = target.lstrip('/') if target.startswith('/') else 'xl/' + target
        if path not in names or sheet.get('state') == 'veryHidden':
            continue
        # {'B3': address} of the cells with a link.
        behind, places, uris = {}, targets_of(package, path), []
        if any(re.match(r'(?i)https?:', place or '') for place in places.values()):
            for found in re.findall(rb'<(?:\w+:)?hyperlink\b[^>]{1,2000}>', package.read(path)):
                cell, place = re.search(rb'\bref="([A-Z]+\d+)', found), re.search(rb':id="([^"]+)"', found)
                if cell and place:
                    behind[cell[1].decode()] = places.get(place[1].decode())
        def rows():
            last = 0
            for number, row in enumerate(sheet_rows(package, path)):
                if number >= MAX_ROWS:
                    return  # A list of data. No API is described in that many rows.
                last = int(row.get('r') or last + 1)
                cells = []
                for cell in row.findall(SHEET + 'c'):
                    letters = re.match(r'[A-Z]+', cell.get('r') or '')
                    index = column(letters[0]) if letters else 0
                    if index > 60:
                        break
                    while index and len(cells) < index - 1:
                        cells.append('')
                    value = cell.find(SHEET + 'v')
                    if cell.get('t') == 'inlineStr':
                        text = ''.join(t.text or '' for t in cell.iter(SHEET + 't'))
                    else:
                        text = (value.text or '') if value is not None else ''
                        if cell.get('t') == 's' and text.isdigit() and int(text) < len(shared):
                            text = shared[int(text)]
                        elif cell.get('t') == 'b':
                            text = 'true' if text == '1' else 'false'
                    text = text.strip()[:MAX_CELL]
                    cells.append(document_links.mark(text, behind[cell.get('r')], uris) if cell.get('r') in behind else text)
                yield last, cells
        blocks += document_links.resolved(grid(sheet.get('name'), rows()), uris)
    return blocks


# ---------------------------------------------------------------- PowerPoint

def read_pptx(data):
    package = archive(data)
    names = set(package.namelist())
    targets = {r.get('Id'): r.get('Target') for r in part(package, 'ppt/_rels/presentation.xml.rels')}
    order = [targets.get(s.get(RELATION + 'id'), '') for s in part(package, 'ppt/presentation.xml').iter(SLIDE + 'sldId')]
    places, uris = {}, []

    def shown(run):
        if run.tag == DRAWING + 'br':
            return '\n'
        link = run.getparent().find(f'{DRAWING}rPr/{DRAWING}hlinkClick') if run.getparent() is not None else None
        return document_links.mark(run.text or '', places.get(link.get(RELATION + 'id')) or '', uris) if link is not None else run.text or ''

    def words(node):
        return '\n'.join(''.join(shown(run) for run in line.iter(DRAWING + 't', DRAWING + 'br')) for line in node.iter(DRAWING + 'p'))
    blocks = []
    for number, target in enumerate(order, 1):
        path = 'ppt/' + target.lstrip('/').removeprefix('ppt/')
        if path not in names:
            continue
        places, shapes = targets_of(package, path), []
        for shape in part(package, path).iter(SLIDE + 'sp', SLIDE + 'graphicFrame'):
            place = next(iter(shape.iter(DRAWING + 'off')), None)
            at = (int(place.get('y') or 0), int(place.get('x') or 0)) if place is not None else (0, 0)
            kind = next((h.get('type') for h in shape.iter(SLIDE + 'ph')), None)
            if kind in ('ftr', 'dt', 'sldNum'):
                continue
            shapes.append((not (kind or '').lower().endswith('title'), at, len(shapes), shape))
        for plain, _, _, shape in sorted(shapes, key=lambda s: s[:3]):
            table = next(iter(shape.iter(DRAWING + 'tbl')), None)
            if table is not None:
                blocks.append(Block('table', rows=[[words(cell).strip()[:MAX_CELL] for cell in row.iter(DRAWING + 'tc')] for row in table.iter(DRAWING + 'tr')], page=number))
                continue
            text = words(shape)
            if text.strip():
                if not plain:
                    blocks.append(Block('heading', re.sub(r'\s+', ' ', text).strip(), page=number, level=1))
                else:
                    blocks += [Block('text', line, page=number, gap=i == 0) for i, line in enumerate(text.splitlines()) if line.strip()]
    return document_links.resolved(blocks, uris)


# ---------------------------------------------------------------- PDF

def open_sample(text):
    """Whether a sample goes on after this text: its braces or its first tag are still open."""
    if text.count('{') > text.count('}'):
        return True
    first = re.search(r'<([A-Za-z_][\w:.-]*)[\s>]', text)
    return bool(first) and f'</{first[1]}>' not in text


def gutter(rows, width):
    """The x between two columns of text, or None. rows: for each line of the page its pieces as (text, from, to).

    A table without lines has gaps too, but there the cells of a row stand on one line; two columns run on their own. A right column
    that holds samples is no table, however its lines stand."""
    from app.transformations.document_sections import columns
    if len(rows) < 5:
        return None
    # ATTRIBUTE and DESCRIPTION on one line are the header of a table without lines, whose descriptions take more lines than its names.
    headers = [pieces for pieces in rows if 2 <= len(pieces) <= 9 and len(found := columns([text for text, *_ in pieces])) >= 2 and 'name' in found]
    best = None
    for x in range(int(width * .3), int(width * .7), 5):
        left = right = both = crossed = samples = 0
        for pieces in rows:
            if any(a < x - 4 and b > x + 4 for _, a, b in pieces):
                crossed += 1
                continue
            on_left, on_right = any(b <= x + 4 for *_, b in pieces), [text for text, a, _ in pieces if a >= x - 4]
            left += on_left
            right += bool(on_right)
            both += on_left and bool(on_right)
            samples += bool(on_right) and on_right[0][0] in '{}[]<"'
        headed = any(pieces[0][2] <= x + 4 and pieces[-1][1] >= x - 4 for pieces in headers)
        apart = len(rows) >= 12 and right >= 6 and left >= 4 and both < .7 * min(left, right) and not headed or left >= 2 and right >= 4 and samples >= .6 * right
        if apart and crossed <= .12 * len(rows) and (best is None or crossed < best[0]):
            best = (crossed, x)
    if not best:
        return None
    # The right column starts where most of its lines start.
    starts = Counter(round(a) for pieces in rows for _, a, _ in pieces if a >= best[1] - 4)
    start = min((x for x, n in starts.items() if n > 1), default=best[1])
    return start - 2 if start < width * .75 else best[1]


def pieces_of(chars, size, gap=.95):
    """[(text, from, to)] of one printed line, split where the gap is wider than a space can be."""
    found = []
    for char in chars:
        if found and char['x0'] - found[-1][2] <= size * gap:
            last = found[-1]
            space = ' ' if char['x0'] - last[2] > size * .18 and not last[0].endswith(' ') and char['text'] != ' ' else ''
            found[-1] = (last[0] + space + char['text'], last[1], max(char['x1'], last[2]))
        elif char['text'].strip():
            found.append((char['text'], char['x0'], char['x1']))
    return [(re.sub(r'\s+', ' ', text).strip(), a, b) for text, a, b in found]


def words_of(chars, size):
    """[(word, from, to)] of one printed line."""
    found, open_ = [], False
    for char in chars:
        if not char['text'].strip():
            open_ = False
        elif open_ and char['x0'] - found[-1][2] <= size * .18:
            found[-1] = (found[-1][0] + char['text'], found[-1][1], char['x1'])
        else:
            found.append((char['text'], char['x0'], char['x1']))
            open_ = True
    return found


def below_name(text):
    """Is this what a document prints below the name of a field, "string" or "mandatory"?"""
    from app.transformations.document_sections import NEED_WORD, TYPE_WORD
    return len(text) > 2 and bool(TYPE_WORD.fullmatch(text) or NEED_WORD.fullmatch(text))


def labels(text):
    """Is this line a label, "Sample Request", and no row of the table above it?"""
    from app.transformations.document_sections import role_of
    said = role_of(text)
    return bool(said and said[2])


def loose_rows(lines, at, starts, rows, last, size):
    """Adds the printed lines from `at` on to rows as long as they keep to the columns. Gives back where they end."""
    begun = len(rows)
    while at < len(lines):
        here, said, its_size, bold, _, _, cells, words = lines[at]
        if last is not None and here - last > size * 3.2 or its_size > size * 1.12 or bold and len(cells) == 1 or re.match(r'\s*[{}<\[]', said) or not words:
            break
        row = [''] * len(starts)
        for value, a, b in words:
            place = max((i for i, start in enumerate(starts) if start <= a + 3), default=0)
            if place + 1 < len(starts) and b > starts[place + 1] + 4:
                row = None  # A sentence that runs over the columns.
                break
            row[place] = f'{row[place]} {value}'.strip()
        if row is None or not any(row):
            break
        if not row[0] and len(rows) > max(begun - 1, 0) and rows and (len(rows) > 1 or not begun):
            rows[-1] = [f'{a} {b}'.strip() for a, b in zip(rows[-1], row)]
        elif row[0] and not any(row[1:]) and len(rows) > 1 and here - (last or here) < size * 1.6 and re.fullmatch(r'[\w.\[\]-]+', row[0]):
            rows[-1][0] += ('\n' if below_name(row[0]) else '') + row[0]  # A long name that the column breaks, or the type below it.
        elif row[0] and not any(row[1:]) and (len(starts) > 2 or labels(said)):
            break
        else:
            rows.append(row)
        last, at = here, at + 1
    return at


PAGE_NUMBER = re.compile(r'(?i)[\s|•·–—-]*(?:page\s*)?(\d+)(?:\s*(?:of|/|de|sur)\s*\d+)?[\s|•·–—-]*')


def loose_tables(lines, height, carry=None):
    """Tables that are printed without lines: a header that names fields, and rows that keep to its columns.

    lines: [(top, text, size, bold, mono, reach, pieces, words)] in reading order.
    carry: the (starts, size, only the header was printed) of a table that the page before ended in.
    Gives back ([(line or table, value)], the carry for the next page, whether the rows of the carry go on here)."""
    from app.transformations.document_sections import columns
    out, at, goes_on, left = [], 0, False, None
    ended = lambda end: all(line[0] > height * .91 or line[0] > height * .85 and PAGE_NUMBER.fullmatch(line[1]) for line in lines[end:])
    if carry:
        first = next((i for i, line in enumerate(lines) if line[0] >= height * .08), len(lines))
        for begin in dict.fromkeys((0, first)):
            if begin < len(lines) and len(columns([p[0] for p in lines[begin][6]])) >= 2:
                break  # The header is printed again.
            rows = []
            end = loose_rows(lines, begin, carry[0], rows, None, carry[1])
            # One line can keep to the columns by chance, so it has to look like a field.
            if rows and (not rows[0][0] or re.fullmatch(r'[\w.@$\[\]:/-]+', rows[0][0]) and any(rows[0][1:])):
                out = [('line', line) for line in lines[:begin]] + [('table', (lines[begin][0], rows))]
                at, goes_on = end, True
                left = (carry[0], carry[1], False) if ended(end) else None
                break
    while at < len(lines):
        top, _, size, _, mono, _, pieces, _ = lines[at]
        header = columns([p[0] for p in pieces]) if 2 <= len(pieces) <= 9 and not mono else {}
        if len(header) < 2 or 'name' not in header:
            out.append(('line', lines[at]))
            at += 1
            continue
        starts, rows = [p[1] for p in pieces], [[p[0] for p in pieces]]
        end = loose_rows(lines, at + 1, starts, rows, top, size)
        left = (starts, size, len(rows) == 1) if ended(end) else None
        if len(rows) > 1:
            out.append(('table', (top, rows)))
            at = end
        else:
            out.append(('line', lines[at]))
            at += 1
    return out, left, goes_on


def mended(blocks):
    """Scanned lines with what OCR breaks in samples put right. A sample can go on over the page, so all lines are looked at together."""
    from app.transformations.document_payloads import ocr_repair, reopen
    out, at = [], 0
    while at < len(blocks):
        end = at
        while end < len(blocks) and blocks[end].kind == 'text' and blocks[end].scanned:
            end += 1
        if end == at:
            out.append(blocks[at])
            at += 1
            continue
        lines = reopen(ocr_repair('\n'.join(b.text.replace('\n', ' ') for b in blocks[at:end]), alone=False).split('\n'))
        for line, number in lines:
            if line.strip():
                origin = blocks[at + min(number, end - at - 1)]
                out.append(Block('text', line, page=origin.page, scanned=True, gap=origin.gap))
        at = end
    return out


def links_on(page):
    """The links of a page to somewhere else, with the place of each."""
    try:
        return [{key: link[key] for key in ('uri', 'x0', 'x1', 'top', 'bottom')} for link in page.hyperlinks if isinstance(link.get('uri'), str)][:500]
    except Exception:  # A link that is written wrong is no reason to refuse a document.
        return []


def whole_cells(page, table, links):
    """The rows of a table, with addresses in one piece, and the links that stay behind their words."""
    rows, kept = [[cell or '' for cell in row] for row in table.extract()], []
    named = [document_links.about_address(cell) for cell in rows[0]] if rows else []
    for y, row in enumerate(table.rows):
        for x, box in enumerate(row.cells):
            if box is None or y >= len(rows) or x >= len(rows[y]) or not rows[y][x].strip():
                continue
            here = [link for link in links if link['x0'] < box[2] and link['x1'] > box[0] and link['top'] < box[3] and link['bottom'] > box[1]]
            if not here and not ('\n' in rows[y][x] and re.search(r'://|\.\w+[/:]|/[\w{}-]+/|www\.', rows[y][x])):
                continue
            lines = page.within_bbox((max(box[0] - 1, page.bbox[0]), max(box[1] - 1, page.bbox[1]), min(box[2] + 1, page.bbox[2]), min(box[3] + 1, page.bbox[3])), strict=False).extract_text_lines(return_chars=True)
            whole, more = document_links.printed(lines, here, (box[0], box[2]), named[x] if y and x < len(named) and named[x] else x > 0 and document_links.about_address(rows[y][x - 1]))
            if whole:
                rows[y][x] = '\n'.join(line['text'] for line in whole)
                # "Account Validation" with a link behind it: the first words of the row say what it is, when the link itself does not.
                kept += [(words, uri) for words, uri in more]
    return rows, kept


def slanted(chars):
    """The print of a page that runs across it, by its id: CONFIDENTIAL behind the text. Its letters would land in the lines, one here and one there."""
    def across(char):
        a, b, c, d = char.get('matrix', (1, 0, 0, 1))[:4]
        return min(abs(a) + abs(d), abs(b) + abs(c)) > .1 * max(abs(a) + abs(d), abs(b) + abs(c))
    # Italic letters lean, and still stand in their line.
    found = {id(char) for char in chars if across(char) and abs(char.get('matrix', (1, 0))[1]) > .05 * abs(char.get('matrix', (1, 0))[0])}
    return found if len(found) * 2 < len(chars) else set()


def levels_of(page, tables):
    """The horizontal lines of a page that no table has yet, from top to bottom: [(y, [(from, to)])]. Next to each other they are the cells of one row."""
    found = {}
    for item in [*page.rects, *page.lines]:
        wide, high = item['x1'] - item['x0'], abs(item['bottom'] - item['top'])
        if wide < 12 or high > 3 or any(t.bbox[1] - 2 <= item['top'] <= t.bbox[3] + 2 for t in tables):
            continue
        found.setdefault(round(item['top'] + item.get('height', 0) / 2), []).append((item['x0'], item['x1']))
    levels = []
    for y in sorted(found):
        if levels and y - levels[-1][0] <= 2:
            levels[-1][1].extend(found[y])
        else:
            levels.append([y, list(found[y])])
    return [(y, sorted(set((round(a), round(b)) for a, b in some))) for y, some in levels]


def ruled_tables(page, tables):
    """Tables that only have lines between their rows, as web pages and modern documents print them: [a table of pdfplumber].

    Where every cell has a line of its own, the lines say where the columns are. A line over the whole width leaves that to the words of the header."""
    levels = levels_of(page, tables)
    if len(levels) < 2:
        return []
    lines, found, at = sorted(page.extract_text_lines(return_chars=True), key=lambda one: one['top']), [], 0
    span = lambda some: (some[0][0], max(b for _, b in some))

    def one_row(above, below, cells):
        """Is what stands between two lines one row of this table? Between two tables of the same width there are sentences and samples."""
        here = [line for line in lines if line['top'] >= above - 1 and line['bottom'] <= below + 2]
        if not here:
            return below - above < 40
        size = max(here[0]['bottom'] - here[0]['top'], 6)
        # A sample in a cell, and another one in the cell beside it.
        beside = lambda line: any(a['x1'] <= cut + 1 and b['x0'] >= cut - 1 for a, b in zip(line['chars'], line['chars'][1:]) for _, cut in cells[:-1])
        if here[0]['top'] - above > 1.5 * size or any(re.match(r'\s*[{}<\[]', line['text']) for line in here) and not beside(here[0]) or any(b['top'] - a['bottom'] > 1.2 * size for a, b in zip(here, here[1:])):
            return False
        inner = [b for _, b in cells[:-1]]
        return not any(a['x1'] < cut + 1 and b['x0'] > cut - 1 and b['x0'] - a['x1'] < size * .4 for line in here for a, b in zip(line['chars'], line['chars'][1:]) for cut in inner) \
            and not any(char['x0'] < cut - 1 and char['x1'] > cut + 1 for line in here for char in line['chars'] if char['text'].strip() for cut in inner)
    while at < len(levels):
        y, cells = levels[at]
        end = at + 1
        # The rows of one table have the same width, and the same cells.
        while end < len(levels) and all(abs(a - b) <= 3 for a, b in zip(span(levels[end][1]), span(cells))) and (len(cells) < 2 or len(levels[end][1]) == len(cells) and all(abs(a[1] - b[1]) <= 3 for a, b in zip(levels[end][1], cells))) and one_row(levels[end - 1][0], levels[end][0], cells):
            end += 1
        run, at = levels[at:end], end
        left, right = span(cells)
        if end == len(levels) and len(cells) > 1:
            # Samples side by side that go on over the page have no line below them here.
            rest = [line for line in lines if line['top'] >= run[-1][0] - 1 and line['x0'] >= left - 6 and line['top'] < .93 * page.height]
            if rest and re.match(r'\s*[{<\[]', rest[0]['text']) and rest[-1]['bottom'] - rest[0]['top'] < 1.9 * sum(line['bottom'] - line['top'] for line in rest) and one_row(run[-1][0], rest[-1]['bottom'] + 1, cells):
                run = [*run, (rest[-1]['bottom'] + 2, cells)]
        if len(run) < 2 and len(cells) < 2 or right - left < 90 or len(cells) > 12:
            continue
        inside = lambda line: line['x0'] >= left - 6 and line['x1'] <= right + 6
        # The header stands above the first line, close to it, unless that line is the upper edge of the table.
        top, header = run[0][0], []
        for line in sorted((one for one in lines if one['bottom'] <= run[0][0] + 2 and inside(one)), key=lambda one: -one['bottom']):
            size = max(line['bottom'] - line['top'], 6)
            if top - line['bottom'] > (1.3 if not header else .45) * size:
                break
            header.append(line)
            top = line['top']
        if not header and len(run) < 3:
            continue
        if len(cells) > 1:
            columns = [left, *(b for _, b in cells[:-1]), right]
        else:
            first = sorted(header or [one for one in lines if run[0][0] - 1 <= one['top'] and one['bottom'] <= run[1][0] + 2 and inside(one)], key=lambda one: one['top'])[:1]
            pieces = pieces_of(document_links.glyphs(first[0]['chars']), first[0]['bottom'] - first[0]['top']) if first else []
            if not 2 <= len(pieces) <= 9 or len(run) < 2:
                continue
            columns = [min(left, pieces[0][1] - 1), *(a - 2 for _, a, _ in pieces[1:]), right]
            # Words that run over a column say that these are no columns.
            body = [char for line in lines if line['top'] >= run[0][0] and line['bottom'] <= run[-1][0] + 2 and inside(line) for char in line['chars'] if char['text'].strip()]
            if sum(char['x0'] < c < char['x1'] - .5 for char in body for c in columns[1:-1]) > .03 * len(body):
                continue
        rows = [*([top - 1] if header else []), *(y for y, _ in run)]
        if len(rows) < 3 and not (len(cells) > 1 and len(rows) == 2 and header):
            continue
        box = (max(columns[0] - 1, page.bbox[0]), max(rows[0] - 1, page.bbox[1]), min(columns[-1] + 1, page.bbox[2]), min(rows[-1] + 1, page.bbox[3]))
        some = page.crop(box, strict=False).find_tables({'vertical_strategy': 'explicit', 'horizontal_strategy': 'explicit', 'explicit_vertical_lines': columns, 'explicit_horizontal_lines': rows, 'snap_tolerance': 1, 'join_tolerance': 1})
        for table in some[:1]:
            text = [cell or '' for row in table.extract() for cell in row]
            if sum(bool(cell.strip()) for cell in text) >= .4 * len(text):
                found.append(table)
    return found


@dataclass
class Page:
    """What one page of a PDF shows, before it is seen together with the others."""
    number: int
    height: float
    parts: list                                  # Lines [(top, text, size, ...)] in the order they are read. Two columns are one part.
    columns: bool = False
    tables: list = field(default_factory=list)   # [(top, rows)] with lines around them.
    links: list = field(default_factory=list)    # [(words, address)] that the text does not show.
    pictures: list = field(default_factory=list) # [(top, what OCR read)]
    scan: list | None = None                     # What OCR read, when the whole page is a picture. Empty: nothing.


def open_pdf(data):
    import pdfplumber
    from pdfplumber.utils.exceptions import PdfminerException
    try:
        document = pdfplumber.open(io.BytesIO(data))
        return document, len(document.pages)
    except (PdfminerException, ValueError, KeyError, TypeError) as exc:
        raise ValueError('This PDF is damaged or password protected. Save it again without a password.') from exc


def scan_of(page, picture, box):
    """The picture of a scanned page as the scanner made it, enlarged to what OCR reads best. Drawing the page first makes its letters softer."""
    from PIL import Image
    dots, png = 260, io.BytesIO()
    try:
        whole = box[2] - box[0] > .97 * page.width and box[3] - box[1] > .97 * page.height
        if whole and not page.rotation and str(picture['stream'].get('Filter', '')).strip("/'") == 'DCTDecode':
            image = Image.open(io.BytesIO(picture['stream'].get_rawdata())).convert('L')
            dots_of_it = image.width * 72 / float(page.width)
            scale = 300 / dots_of_it if dots_of_it < 170 else 1
            if abs(image.height / image.width - page.height / page.width) < .02 and image.width > 700:
                (image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS) if scale > 1 else image).save(png, 'PNG', compress_level=1)
                return png.getvalue()
    except (OSError, ValueError, TypeError, KeyError, Image.DecompressionBombError):
        png = io.BytesIO()
    page.to_image(resolution=dots).original.convert('L').save(png, 'PNG', compress_level=1)
    return png.getvalue()


def read_page(page, number, pictures):
    """One page of a PDF. pictures: how many of them OCR may still read."""
    from app.transformations.document_sections import label_kind
    width, height, whole, behind = page.width, page.height, page, []

    def lines_of(area):
        found = []
        printed, kept = document_links.printed([{**line, 'width': width} for line in area.extract_text_lines(return_chars=True)], links)
        behind.extend(kept)
        for line in printed:
            chars = document_links.glyphs(line['chars'])
            size = sorted(c['size'] for c in chars)[len(chars) // 2]
            bold = sum('bold' in c['fontname'].lower() for c in chars) > len(chars) / 2
            mono = bool(re.search(r'(?i)courier|mono|consol|menlo', chars[0]['fontname']))
            pieces, text = pieces_of(chars, size), line['text']
            close = pieces_of(chars, size, .5) if len(chars) < 160 else pieces
            if len(pieces) == 2 and not mono and label_kind(pieces[0][0]) and not re.search(r'[:=]\s*$', pieces[0][0]):
                text = f'{pieces[0][0]}: {pieces[1][0]}'  # "Method          POST"
            found.append((line['top'], text, round(size, 1), bold, mono, line['x1'] / width, close, words_of(chars, size)))
        return found
    hidden = document_links.unseen(page.chars) | slanted(page.chars)
    if hidden:
        page = page.filter(lambda item: id(item) not in hidden)
    # Drawings with thousands of lines are no tables, and looking for one in them takes minutes.
    tables = page.find_tables() if len(page.edges) < 6000 else []
    tables += ruled_tables(page, tables) if len(page.edges) < 6000 else []
    links = links_on(page)

    def outside(item):
        x, y = (item['x0'] + item['x1']) / 2, (item['top'] + item['bottom']) / 2
        return not any(t.bbox[0] <= x <= t.bbox[2] and t.bbox[1] <= y <= t.bbox[3] for t in tables)
    rest = page.filter(lambda o: o['object_type'] != 'char' or outside(o)) if tables else page
    rows = {}
    for char in rest.chars:
        if char['text'].strip():
            rows.setdefault(round(char['bottom'] / 4), []).append(char)
    spans, kept_in = [], []
    for row in rows.values():
        row.sort(key=lambda c: c['x0'])
        spans.append([one for one in pieces_of(row, row[0]['size']) if one[0]])
        kept_in.append(row)
    middle = gutter(spans, width) if not tables else None
    if middle:
        # Two columns: what stands on the right belongs to the heading on the left at the same height.
        # A line that runs over both of them, such as a long address, stays in one piece on the left.
        over = {id(char) for row, pieces in zip(kept_in, spans) for _, a, b in pieces if a < middle - 4 and b > middle + 4 for char in row if a - 1 <= char['x0'] <= b + 1}
        left, right = (lines_of(rest.filter(lambda o, side=side: o['object_type'] != 'char' or (id(o) in over or o['x0'] + o['x1'] < 2 * middle) == side)) for side in (True, False))
        size = sorted(l[2] for l in left)[len(left) // 2]
        samples = sum(bool(l[4] or re.match(r'\s*[{}<\[\]"]', l[1])) for l in right) >= .4 * len(right)
        tops = [l[0] for l in left if l[2] > size * 1.08 or l[3] and len(l[1]) < 90] if samples else []
        lines = []
        for low, high in zip([-1] + tops, tops + [height + 1]):
            lines += [l for l in left if low - 4 <= l[0] < high - 4] + [l for l in right if low - 4 <= l[0] < high - 4]
        whole.close()
        return Page(number, height, lines, columns=True, links=behind)
    found = Page(number, height, lines_of(rest), links=behind)
    for table in tables:
        cells, kept = whole_cells(page, table, links)
        behind.extend(kept)
        found.tables.append((table.bbox[1], cells))
    printed = sum(len(line[1]) for line in found.parts) + sum(len(c) for _, cells in found.tables for row in cells for c in row)
    for picture in page.images:
        # Pictures inside a table are part of the table; tiny ones are icons.
        box = (max(picture['x0'], 0), max(picture['top'], 0), min(picture['x1'], width), min(picture['bottom'], height))
        if box[2] - box[0] < 40 or box[3] - box[1] < 15 or not outside({'x0': box[0], 'x1': box[2], 'top': box[1], 'bottom': box[3]}):
            continue
        if printed < 40 and (box[2] - box[0]) * (box[3] - box[1]) > .5 * width * height:
            found.scan = []  # The page is a scan.
            if pictures.another():
                found.scan = ocr.page(scan_of(page, picture, box))
            break
        text = ''
        if pictures.another():
            # Pictures are read now, while the page is open; only as many as OCR will look at.
            png = io.BytesIO()
            page.crop(box).to_image(resolution=200).original.save(png, 'PNG')
            text = ocr.read(png.getvalue())
        found.pictures.append((box[1], text))
    whole.close()
    return found


_SECTION = re.compile(r'\s*(?:[A-Z]\.)?(\d{1,3}(?:\.\d{1,3}){1,4})\.?\s+[A-ZÀ-Þ]')


def scanned_lines(scans):
    """[(page number, [what OCR read])] without the lines at the top and at the bottom that every page has, and with the headings as ('heading', text, True, level).

    OCR says neither how large nor how bold something is printed. How high its letters are tells the first."""
    # “7.3 Pay Bill” and “7.4 Pay Bill” are two headings, while “Page 3 of 9” and “Page 4 of 9” are one line.
    letters = lambda text: text.strip() if _SECTION.match(text) else re.sub(r'[^a-zà-ÿ]', '', text.lower())[:60]
    ends = Counter(key for _, some in scans for key in {letters(one[1]) for one in (*some[:2], *some[-2:]) if one[0] == 'line'} if len(key) > 5)
    sizes = Counter()
    for _, some in scans:
        for one in some:
            if one[0] == 'line' and one[3]:
                sizes[one[3]] += len(one[1])
    body = sizes.most_common(1)[0][0] if sizes else 0
    # Pages are not all scanned alike, so its neighbours count for as much as it does.
    body = sum(size * count for size, count in sizes.items() if abs(size - body) <= 2) / max(1, sum(count for size, count in sizes.items() if abs(size - body) <= 2))
    found = []
    for number, some in scans:
        kept = []
        for at, one in enumerate(some):
            if one[0] == 'line' and len(scans) > 2 and (at < 2 or at >= len(some) - 2) and ends[letters(one[1])] >= max(3, .3 * len(scans)):
                continue
            text = one[1].strip() if one[0] == 'line' else ''
            section = _SECTION.match(text)
            if text and (one[2] or not kept) and len(text) < 90 and not re.search(r'[{}<>"|=]|://|[.;,:]$|\s{3,}|(?:\. ?){4}', text) and re.search(r'[A-Za-zÀ-ÿ]{3}', text) and body and \
                    (one[3] >= 1.14 * body or section and (not one[3] or one[3] >= .94 * body)):
                kept.append(('heading', text, True, section[1].count('.') + 1 if section else 1 if one[3] >= 1.5 * body else None))
            else:
                kept.append(one)
        found.append((number, kept))
    return dict(found)


def begins(row, before):
    """Is the first row of a page the header of another table than the one before? That one goes on without a header, or with its own once more."""
    from app.transformations.document_sections import columns, role_of
    if row == before[0]:
        return False
    sides = {found[0] for cell in row if cell.strip() and len(cell) < 60 for found in [role_of(cell)] if found and found[2]}
    return len(sides) == 2 and len([cell for cell in row if cell.strip()]) <= 3 or 'name' in columns(row) and len(columns(row)) >= 2 and len(columns(row)) == sum(bool(cell.strip()) for cell in row) and columns(row) != columns(before[0])


def read_pdf(data):
    from app.transformations import document_pages
    from app.transformations.document_sections import is_generic, label_kind
    pages, scanned, unread, carry, behind = [], 0, 0, None, {}
    found, cut, damaged = document_pages.of(data)

    def with_tables(lines, height):
        """[(top, line or table, value)] of a page; a table without lines may go on from the page before."""
        nonlocal carry
        before = carry
        some, carry, goes_on = loose_tables(lines, height, before)
        if goes_on and before[2] and pages:
            # Only the header stood on the page before.
            items = pages[-1][2]
            at = next((i for i in range(len(items) - 1, -1, -1) if items[i][1] == 'line' and len(items[i][2][5]) == len(before[0]) and abs(items[i][2][5][0][1] - before[0][0]) < .1), None)
            if at is not None:
                items[at] = (items[at][0], 'table', [[piece[0] for piece in items[at][2][5]]])
        return [(value[0], 'line', value[1:]) if kind == 'line' else (value[0], 'table', value[1]) for kind, value in some]
    read = scanned_lines([(page.number, page.scan) for page in found if page.scan])
    for page in found:
        behind[page.number] = page.links
        items = with_tables(page.parts, page.height)
        if page.columns:
            pages.append((page.number, page.height, [(page.height / 2 if kind == 'table' else top, kind, value) for top, kind, value in items]))
            continue
        items += [(top, 'table', rows) for top, rows in page.tables] + [(top, 'image', text) for top, text in page.pictures]
        if page.scan is not None:
            scanned += 1
            unread += not page.scan
            items = [(index, 'scan', one) for index, one in enumerate(read.get(page.number, []))]
        pages.append((page.number, page.height, sorted(items, key=lambda item: item[0])))
    # Samples are often printed smaller than the prose, so they must not define the body size. Neither do headings that are long because an address is in them.
    sizes = Counter(value[1] for _, _, items in pages for _, kind, value in items if kind == 'line' and not value[3] for _ in document_links.without(value[0])[::2 if value[2] else 1]) or \
        Counter(value[1] for _, _, items in pages for _, kind, value in items if kind == 'line' for _ in value[0])
    if not sizes and not any(kind in ('table', 'scan') for _, _, items in pages for _, kind, _ in items):
        raise ValueError('This PDF is scanned, and its pages could not be read. Upload the original Word, Excel or text PDF.' if scanned and ocr.available() else
                         'This PDF is scanned, and this server has no OCR to read pictures with. Upload the original Word, Excel or text PDF, or have OCR installed on the server.' if scanned else
                         'This PDF has no readable text. Upload the original Word, Excel or text PDF.')
    body = sizes.most_common(1)[0][0] if sizes else 10

    def edge(top, height):
        return top < height * .08 or top > height * .91
    # Running headers and footers would otherwise land in the middle of a payload.
    # The lines of a sample can stand there too, so only prose at the same height on several pages counts.
    # A line of the contents is no running header because its heading stands at the same height: that one is printed larger.
    running = lambda text, top, mono, size: None if mono or re.match(r'\s*[{}\[\]"<]|\s*[\w.]+"\s*:', text) or label_kind(text) in ('request', 'response', 'error') else (re.sub(r'(?<!\d)(?<!\d\.)\d+(?!\.?\d)', '#', text), round(top / 6), size)
    repeated = Counter(running(value[0], top, value[3], value[1]) for _, height, items in pages
                       for top, kind, value in items if kind == 'line' and edge(top, height))

    def is_heading(value):
        text, size, bold, mono = value[:4]
        if '://' in text:
            # "Account Validation (https://...)" is a heading, "Endpoint: https://..." is none.
            name = document_links.without(text)
            text = text if label_kind(name) or is_generic(name) or document_links.environment(name) or not re.search(r'[A-Za-zÀ-ÿ]{3}', name) else name
        return not mono and len(text) < 90 and not re.search(r'[{}<>"]|://|[.;,]\s*$', text) and (size > body * 1.08 or (bold and not re.search(r'[:;,]', text)))
    # The larger the print, the higher the heading.
    ranks = sorted({value[1] for _, _, items in pages for _, kind, value in items if kind == 'line' and is_heading(value) and value[1] > body * 1.08}, reverse=True)
    blocks, above, below, said, top_and_bottom = [], None, 0, [], []
    wide_line = (0, 0.0, 0)  # The page, how far to the right and how large the last line was.
    for number, height, items in pages:
        for top, kind, value in items:
            if kind != 'line':
                above = None
            if kind == 'scan' and value[0] == 'heading':
                blocks.append(Block('heading', value[1], page=number, level=value[3], scanned=True))
                continue
            if kind == 'scan' and value[0] == 'line':
                blocks.append(Block('text', value[1], page=number, scanned=True, gap=value[2]))
                continue
            if kind in ('table', 'scan'):
                value = value if kind == 'table' else value[1]
                previous = blocks[-1] if blocks else None
                # A table that continues on the next page repeats no header row.
                if previous and previous.kind == 'table' and previous.page == number - 1 and previous.rows and value and \
                        len(previous.rows[0]) == len(value[0]) and not begins(value[0], previous.rows):
                    rows = value[1:] if value[0] == previous.rows[0] else value
                    last = previous.rows[-1]
                    if rows and (len(last) > 1 and not rows[0][0].strip() and any(c.strip() for c in rows[0]) and last[0].strip() or any(open_sample(cell) for cell in last)):
                        # The page ended in the middle of a row, so its cells go on.
                        previous.rows[-1] = [f'{a}\n{b}' if a.strip() and b.strip() else a or b for a, b in zip(last, rows[0])]
                        rows = rows[1:]
                    previous.rows.extend(rows)
                    previous.page = number
                else:
                    blocks.append(Block('table', rows=under_its_header(value) if kind != 'scan' else value, page=number, scanned=kind == 'scan'))
                continue
            if kind == 'image':
                blocks.append(Block('image', value, page=number))
                continue
            text, size, bold, mono, reach = value[:5]
            printed = PAGE_NUMBER.fullmatch(text)
            footer = re.fullmatch(r'(?i)[^{}<>:]{0,60}\bpage\s+(\d+)(?:\s*(?:of|/)\s*\d+)?', text)
            if edge(top, height) and (printed or footer and int(footer[1]) == number or running(text, top, mono, size) and repeated[running(text, top, mono, size)] > 1) or printed and top > height * .85 and not mono and abs(int(printed[1]) - number) <= 1:
                if document_links.says_address(text):
                    said.append(text)
                elif not printed:
                    top_and_bottom.append(re.sub(r'\s*\b(?:page\s*)?\d+(?:\s*(?:of|/)\s*\d+)?$', '', text).strip())
                continue
            heading = is_heading(value)
            if heading and above and above[:3] == (number, size, bold) and 0 < top - above[3] < size * 1.7 and (above[4] > .75 or size > body * 1.3 and re.match(r'[a-zà-ÿ]', text)) and not re.match(r'\s*\d+(?:\.\d+)*[.)]?\s', text):
                # A long heading goes on in the next line.
                blocks[-1].text += ('' if re.search(r'/\S*$', blocks[-1].text) and ' ' in text.strip() and not re.match(r'[A-Z]', text) else ' ') + text
                above = (number, size, bold, top, reach)
                continue
            last = blocks[-1] if blocks else None
            if heading and last is not None and last.kind == 'text' and last.page == number and 0 < top - below < size * 1.7 and re.match(r'(?:GET|POST|PUT|PATCH|DELETE)\s+/\S+\s+\w', last.text) and not re.match(r'(?:GET|POST|PUT|PATCH|DELETE)\b', text):
                # The name of an API goes on below its address: "GET /accounts/{id} Get Account" and "Details".
                last.kind, last.text, last.level = 'heading', f'{last.text} {text}', (ranks.index(size) if size in ranks else len(ranks)) + 1
                above, below = (number, size, bold, top, reach), top
                continue
            if (not heading and not mono and last is not None and last.kind == 'text' and last.page == number and wide_line[0] == number and 0 < top - below < size * 1.7 and wide_line[1] >= .8 and wide_line[2] == size
                    and re.match(r'[a-zà-ÿ(]', text) and not re.search(r'[.!?:;{}\[\]<>|]\s*$', last.text) and len(last.text) > 40 and not re.match(r'https?:|[\w.-]+\s*(?:[:=]|\s-\s)|[\w.]+\(', text)
                    and not re.search(r'[{}<>]|"\s*:', last.text)
                    and not re.search(r'\s{3,}|\t', text) and not re.search(r'\s{3,}|\t', last.text) and '://' not in last.text.rsplit(' ', 1)[-1]):
                last.text += ' ' + text  # A sentence that goes on in the next line.
                below, wide_line = top, (number, reach, size)
                continue
            wide_line = (number, reach, size)
            above, below = (number, size, bold, top, reach) if heading else None, top
            level = (ranks.index(size) if size in ranks else len(ranks)) + 1 if heading else None
            blocks.append(Block('heading' if heading else 'text', text, page=number, level=level))
    if scanned:
        blocks = mended(blocks)
    for number, kept in behind.items():
        first = next((block for block in blocks if block.page == number), None)
        if kept and first is not None:
            first.links = kept
    blocks = with_headers(blocks, said, top_and_bottom)
    if cut:
        blocks.append(Block('note', cut))
    if damaged:
        blocks.append(Block('note', f'Page{"s" if len(damaged) > 1 else ""} {", ".join(map(str, damaged[:12]))} could not be read. Check whether an API is missing.'))
    if unread:
        blocks.append(Block('note', f'{unread} scanned page{"s" if unread > 1 else ""} could not be read' + ('' if ocr.available() else ', because this server has no OCR') + '. Upload the original document if an API is missing.'))
    return blocks


# ---------------------------------------------------------------- which kind of file it is

IMAGES = (b'\x89PNG', b'\xff\xd8\xff', b'GIF8', b'BM', b'II*\x00', b'MM\x00*')
READABLE = re.compile(r'(?i)\.(?:pdf|docx?|docm|dotx|xlsx?|xlsm|pptx?|odt|ods|odp|rtf|html?|mht(?:ml)?|eml|msg|csv|tsv|txt|text|log|md|markdown|json|ya?ml|xml|wsdl|xsd|har|http|rest|apib|raml|zip|postman_collection|postman_environment)$')
MAIL = re.compile(r'(?:[A-Za-z][A-Za-z-]*:[^\n]*\n(?:[ \t][^\n]*\n)*){2,}')


def text_kind(name, text):
    """What a text file holds: a contract that programs read, a web page, a mail, a table or a document that people read."""
    extension = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    start = text[:6000].lstrip('\ufeff \t\n')
    if start.startswith('{\\rtf'):
        return 'rtf'
    if start[:1] in ('{', '['):
        return 'json'
    if start.startswith('<'):
        start = re.sub(r'(?s)<\?.*?\?>|<!--.*?(?:-->|$)', '', text[:60_000]).lstrip('\ufeff \t\n')[:6000]
        if re.match(r'(?i)<(?:!doctype\s+html|html|head|body|div|table|h[1-6]|p)\b', start) or extension in ('html', 'htm'):
            return 'html'
        root = re.search(r'<([A-Za-z_][\w.-]*:)?([A-Za-z_][\w.-]*)[\s>/]', start)
        if root and root[2] in ('definitions', 'soapui-project', 'schema'):
            return {'definitions': 'wsdl', 'schema': 'wsdl'}.get(root[2], 'soapui')
        return 'text'
    if start.startswith('#%RAML'):
        return 'raml'
    if re.match(r'(?:openapi|swagger)\s*:', start) or extension in ('yaml', 'yml') or re.search(r'(?m)^(?:openapi|swagger):\s*[\'"]?\d', text[:3000]):
        return 'yaml'
    if extension == 'apib' or re.match(r'FORMAT:\s*1A', start):
        return 'apib'
    if extension in ('eml', 'mht', 'mhtml') or MAIL.match(start) and re.search(r'(?im)^(?:mime-version|content-type|received|message-id):', start):
        return 'mail'
    if extension in ('csv', 'tsv'):
        return 'csv'
    return 'text'


def mail_files(data):
    """[(file name, bytes)] of a mail or a web page saved as one file: its text first, then what is attached."""
    import email
    from email import policy
    message = email.message_from_bytes(data, policy=policy.default)
    files, plain, page = [], [], []
    for piece in message.walk():
        if piece.is_multipart():
            continue
        try:
            held = piece.get_payload(decode=True) or b''
        except (LookupError, ValueError):
            continue
        name = piece.get_filename()
        if name and (piece.get_content_disposition() == 'attachment' or READABLE.search(name)):
            files.append((name, held))
        elif piece.get_content_type() in ('text/plain', 'text/html'):
            charset = piece.get_content_charset() or 'utf-8'
            try:
                text = held.decode(charset, 'replace')
            except LookupError:
                text = held.decode('utf-8', 'replace')
            (page if piece.get_content_type() == 'text/html' else plain).append(text)
    # A mail holds the same text twice, as a web page and as plain text. The page keeps headings and tables.
    body = [('mail.html', p.encode()) for p in page] if page else [('mail.txt', p.encode()) for p in plain]
    return body + files


def read(filename, data, depth=0):
    """[(name, kind, content)] of the documents in a file: one, or several for an archive or a mail.

    content is a list of blocks, or the text of a contract that programs read (json, yaml, raml, wsdl, soapui, apib)."""
    from app.transformations import document_old, document_text
    if not data:
        raise ValueError('This file is empty.')
    if len(data) > MAX_BYTES:
        raise ValueError(f'Upload a document of at most {MAX_MB} MB.')
    one = lambda kind, content: [(filename, kind, content)]
    if b'%PDF-' in data[:1024]:
        return one('pdf', read_pdf(data))
    if data[:4] == b'PK\x03\x04':
        package = archive(data)
        names = set(package.namelist())
        if 'word/document.xml' in names:
            return one('docx', read_docx(data))
        if 'xl/workbook.xml' in names:
            return one('xlsx', read_xlsx(data))
        if 'ppt/presentation.xml' in names:
            return one('pptx', read_pptx(data))
        if 'content.xml' in names and 'mimetype' in names:
            return one('odt', document_text.read_odf(data))
        if 'xl/workbook.bin' in names:
            raise ValueError('This is a binary Excel file. Save it as .xlsx and upload that.')
        if any(n.startswith('Index/') and n.endswith('.iwa') for n in names) or 'Index.zip' in names:
            raise ValueError('This is a Pages, Numbers or Keynote file. Export it as Word, Excel or PDF and upload that.')
        if re.search(r'(?i)\.(?:docx|docm|xlsx|xlsm|pptx)$', filename):
            raise ValueError('This Office file is missing its main content. Save it again and retry.')
        if any(item.flag_bits & 1 for item in package.infolist()):
            raise ValueError('This archive is password protected. Unpack it and upload the documents.')
        held = [(re.split(r'[\\/]', item.filename)[-1], package, item) for item in package.infolist()
                if not item.is_dir() and READABLE.search(item.filename) and not re.search(r'(?:^|/)(?:__MACOSX/|\.|~\$|node_modules/)', item.filename)]
        return several(filename, [(name, lambda p=p, i=i: p.read(i)) for name, p, i in held], depth)
    if data[:4] == b'\xd0\xcf\x11\xe0':
        storage = document_old.Storage(data)
        kind = document_old.kind_of(storage)
        if kind == 'doc':
            return one('docx', document_old.read_doc(storage))
        if kind == 'xls':
            return one('xlsx', document_old.read_xls(storage))
        if kind == 'msg':
            return several(filename, [(name, lambda d=d: d) for name, d in document_old.read_msg(storage)], depth)
        raise ValueError('This is an old Office file that cannot be read here. Save it as .docx, .xlsx or .pdf and upload that.')
    if data.startswith(IMAGES) or data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        if not ocr.available():
            raise ValueError('This is a picture, and this server has no OCR to read it. Paste its text into a document and upload that.')
        found = ocr.page(data)
        if not found:
            raise ValueError('No text could be read in this picture. Paste its text into a document and upload that.')
        return one('image', mended([Block('text', value, scanned=True, gap=gap) if kind == 'line' else Block('table', rows=value, scanned=True) for kind, value, gap, _ in found]))
    if data[:4] == b'Rar!' or data[:6] == b"7z\xbc\xaf'\x1c" or data[:2] == b'\x1f\x8b':
        raise ValueError('This archive cannot be opened here. Pack the documents as a ZIP, or upload them one by one.')
    if data[:5] == b'{\\rtf':
        return one('rtf', document_text.read_rtf(data))
    extension = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if data[:2] == b'MZ' or data[:4] == b'\x7fELF' or extension and not READABLE.search(filename) and b'\x00' in data[:2000]:
        raise ValueError(SUPPORTED)
    try:
        text = document_text.decode(data)
    except ValueError as exc:
        raise ValueError(SUPPORTED if not READABLE.search(filename) else str(exc)) from exc
    kind = text_kind(filename, text)
    if kind == 'mail':
        return several(filename, [(name, lambda d=d: d) for name, d in mail_files(data)], depth)
    if kind == 'html':
        return one('html', document_text.read_html(text))
    if kind == 'csv':
        return one('xlsx', document_text.read_csv(text, filename))
    if kind in ('json', 'yaml', 'raml', 'wsdl', 'soapui', 'apib'):
        return one(kind, text)
    if extension in ('http', 'rest'):
        return one('text', document_text.read_http(text))
    return one('text', document_text.read_text(text, marked=extension in ('md', 'markdown')))


def several(filename, files, depth):
    """The documents inside an archive or a mail. One that cannot be read does not stop the others."""
    if depth >= 3:
        return []
    found, problems = [], []
    for name, load in files[:MAX_FILES]:
        try:
            found += read(name, load(), depth + 1)
        except (ValueError, RuntimeError, zipfile.BadZipFile) as exc:
            problems.append((name, str(exc)))
    if not found:
        if len(problems) == 1 or problems and not depth:
            raise ValueError(f'{problems[0][0]}: {problems[0][1]}')
        raise ValueError('No document was found in this file. It needs a PDF, Word, Excel, text, Postman or OpenAPI file inside.')
    return found + [(name, 'problem', text) for name, text in problems]
