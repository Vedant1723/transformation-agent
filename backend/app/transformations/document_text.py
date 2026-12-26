"""Web pages, Markdown, plain text, CSV, RTF and OpenDocument as the same blocks that Word and PDF files give."""
import csv
import re
from html import unescape

import lxml.html
from lxml import etree

from app.transformations import document_links
from app.transformations.document_reader import MAX_CELL, Block, archive, column, grid, part

CODE_CLASS = re.compile(r'(?i)syntaxhighlighter|code-?(?:block|panel|content|sample|box)|codehilite|highlight-source|codemirror|\bhljs\b|\bprism\b|\bcode\b')
MENU = re.compile(r'(?i)side-?bar|side-?nav|nav-?bar|navigation|\btoc\b|table-of-contents|breadcrumb|\bmenu\b|cookie')
SKIP = {'script', 'style', 'nav', 'noscript', 'template', 'svg', 'head', 'iframe', 'button', 'select', 'footer', 'object', 'canvas', 'video', 'audio', 'map'}
BLOCKS = {'p', 'div', 'li', 'ul', 'ol', 'dl', 'dt', 'dd', 'section', 'article', 'main', 'header', 'blockquote', 'figure', 'figcaption', 'form', 'fieldset', 'address', 'details', 'summary', 'hr', 'body', 'html', 'aside',
          'center', 'tbody', 'thead', 'tfoot', 'tr', 'td', 'th', 'caption', 'legend', 'label', 'hgroup', 'nav', 'font-block'}


def decode(data):
    """The text of a file in any of the encodings that editors write."""
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        order = ('utf-16',)
    elif b'\x00' in data[:400] and data[1:2] == b'\x00':
        order = ('utf-16-le',)
    else:
        order = ('utf-8-sig', 'cp1252', 'latin-1')
    for encoding in order:
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError('This text file uses an unsupported encoding. Save it as UTF-8.')
    if text.count('\x00') > len(text) / 50 or sum(text[:4000].count(c) for c in '\x01\x02\x03\x04\x05\x06\x0e\x0f\x10') > 8:
        raise ValueError('This is not a text file. Save it as a PDF, Word or text document and upload that.')
    return text.replace('\r\n', '\n').replace('\r', '\n').replace('\x00', '')


# ---------------------------------------------------------------- web pages

def read_html(text):
    """What a page shows, top to bottom. Menus, scripts and footers are left out."""
    text = re.sub(r'^\s*<\?xml[^>]*\?>', '', text)
    try:
        root = lxml.html.document_fromstring(text, parser=lxml.html.HTMLParser(recover=True, no_network=True, huge_tree=False, remove_comments=True))
    except (etree.ParserError, etree.XMLSyntaxError, ValueError) as exc:
        raise ValueError('This web page could not be read. Save it again, or as a PDF.') from exc
    blocks, line, state, uris = [], [], {'gap': True, 'strong': True}, []

    def flush(gap=False):
        written = re.sub(r'\s+', ' ', ''.join(line)).strip()
        if written:
            blocks.append(Block('text', written, strong=state['strong'] and len(written) < 200, gap=state['gap']))
            state['gap'] = False
        line.clear()
        state['strong'], state['gap'] = True, state['gap'] or gap

    def raw(node):
        """The text of a sample as it is laid out, one line for each line element."""
        out = []
        def walk(item):
            if not isinstance(item.tag, str) or item.tag in ('script', 'style', 'button'):
                return
            own = item.tag in ('div', 'li', 'p', 'tr', 'br')
            if own and out and not out[-1].endswith('\n'):
                out.append('\n')
            out.append(item.text or '')
            for child in item:
                walk(child)
                if own and child.tag in ('div', 'li', 'p', 'tr') and out and not out[-1].endswith('\n'):
                    out.append('\n')
                out.append(child.tail or '')
        # Highlighters write the line numbers into a column of their own.
        gutter = [g for g in node.iter('td') if re.search(r'(?i)gutter|line-?numbers?|\blinenos\b', g.get('class') or '')]
        for cell in gutter:
            cell.text = ''
            for child in list(cell):
                cell.remove(child)
        walk(node)
        return ''.join(out).replace('\xa0', ' ').strip('\n')

    def cell_text(cell):
        out = []
        def walk(item, keep=False):
            keep = keep or item.tag in ('pre', 'textarea')
            tidy = (lambda t: t) if keep else (lambda t: re.sub(r'\s+', ' ', t))
            out.append(tidy(item.text or ''))
            for child in item:
                if isinstance(child.tag, str) and child.tag not in SKIP:
                    if (child.tag == 'br' or child.tag in BLOCKS or child.tag in ('pre', 'textarea')) and out and out[-1].strip():
                        out.append('\n')
                    begin = len(out)
                    walk(child, keep)
                    if child.tag == 'a' and child.get('href'):
                        out[begin:] = [document_links.mark(''.join(out[begin:]), child.get('href'), uris)]
                    if (child.tag in BLOCKS or child.tag in ('pre', 'textarea')) and out and not out[-1].endswith('\n'):
                        out.append('\n')
                out.append(tidy(child.tail or ''))
        walk(cell)
        return re.sub(r'[ \t]+\n', '\n', ''.join(out).replace('\xa0', ' ')).strip()[:MAX_CELL]

    def table(node):
        flush()
        rows = []
        def done():
            if rows:
                blocks.append(Block('table', rows=list(rows)))
                rows.clear()
        for row in node.iter('tr'):
            if next(a for a in row.iterancestors('table')) is not node:
                continue
            cells = [c for c in row if c.tag in ('td', 'th')]
            if any(next(iter(c.iter('table')), None) is not None for c in cells):
                # A table that lays out the page, or one inside a cell: what is in it follows in order.
                done()
                for cell in cells:
                    walk(cell)
                    flush()
                continue
            found = []
            for cell in cells:
                wide = int(cell.get('colspan')) if (cell.get('colspan') or '').isdigit() else 1
                found += [cell_text(cell)] + [''] * min(wide - 1, 30)
            if any(found):
                rows.append(found)
        done()

    def walk(node, bold=False):
        if not isinstance(node.tag, str) or node.tag in SKIP or node.get('role') == 'navigation':
            return
        tag, named = node.tag, f'{node.get("class") or ""} {node.get("id") or ""}'
        if MENU.search(named) and tag in ('div', 'ul', 'aside', 'section', 'header'):
            links = sum(len(a.text_content()) for a in node.iter('a'))
            if links > .7 * len(node.text_content().strip() or 'x'):
                return
        if re.fullmatch(r'h[1-6]', tag):
            flush()
            heading = re.sub(r'\s+', ' ', node.text_content()).strip(' ¶#')
            if heading:
                blocks.append(Block('heading', heading, level=int(tag[1])))
            return
        if tag == 'table' and not CODE_CLASS.search(named):
            table(node)
            return
        many_lines = tag == 'code' and '\n' in node.text_content().strip()
        if tag in ('pre', 'textarea') or many_lines or tag in ('div', 'table', 'figure') and CODE_CLASS.search(named) and (tag == 'table' or node.find('.//pre') is not None or node.find('.//table') is not None):
            flush()
            sample = raw(node)
            if sample.strip():
                blocks.append(Block('code', sample))
            return
        if tag == 'br':
            flush()
            return
        if tag == 'dl':
            flush()
            term = ''
            for child in node.iter('dt', 'dd'):
                said = re.sub(r'\s+', ' ', child.text_content()).strip()
                if child.tag == 'dt':
                    term = said
                elif said and not child.xpath('.//pre|.//table'):
                    blocks.append(Block('text', f'{term}: {said}' if term else said))
                    term = ''
                else:
                    if term:
                        blocks.append(Block('text', term + ':'))
                    walk(child)
                    flush()
            return
        own = tag in BLOCKS
        if own:
            flush(gap=tag in ('p', 'div', 'section', 'article', 'hr', 'ul', 'ol', 'table'))
        bold = bold or tag in ('b', 'strong')
        def add(text):
            if text and text.strip():
                state['strong'] = state['strong'] and bold
            line.append(text or '')
        begin, seen = len(line), len(blocks)
        add(node.text)
        for child in node:
            walk(child, bold)
            add(child.tail)
        if tag == 'a' and node.get('href') and len(blocks) == seen:
            line[begin:] = [document_links.mark(''.join(line[begin:]), node.get('href'), uris)]
        if own:
            flush(gap=tag in ('p', 'div', 'section', 'article', 'ul', 'ol'))
    body = root.find('body')
    walk(body if body is not None else root)
    flush()
    return document_links.resolved(blocks, uris)


# ---------------------------------------------------------------- Markdown and plain text

ENTITY = re.compile(r'(?i)&(?:[a-z]{2,10}\d{0,2}|#\d{1,6}|#x[0-9a-f]{1,5});')


def unmark(text, uris=None):
    """Markdown without its marks: **Description**: `code` [name](address). Names such as customer_id stay as they are.

    uris: where the addresses of links go, for document_links.resolved."""
    if len(text) > 20_000:
        return text  # A line that long is data, and nobody marked it up.
    text = re.sub(r'(?i)<br\s{0,9}/?>', '\n', text)
    if '&' in text:
        # &nbsp; and &lt; are signs to read, but the &amp; of an XML message belongs to it.
        kept = ('&amp;', '&lt;', '&gt;') if re.search(r'</\w', text) else ()
        text = ENTITY.sub(lambda m: m[0] if m[0].lower() in kept else unescape(m[0]).replace('\xa0', ' '), text)
    text = re.sub(r'!\[([^\]]{0,400})\]\([^)]{0,2000}\)', r'\1', text)
    text = re.sub(r'\[([^\]]{1,400})\]\(((?:[^()\s]|\([^()]{0,400}\)){0,2000})(?:\s+"[^"]{0,400}")?\)', lambda m: m[1] if uris is None else document_links.mark(m[1], m[2], uris), text)
    text = re.sub(r'(\*\*|__)(?=\S)(.{1,1000}?)(?<=\S)\1', r'\2', text)
    text = re.sub(r'(?<![\w*])\*(?=[^\s*])([^*\n]{1,1000}?)(?<=[^\s*])\*(?![\w*])', r'\1', text)
    text = re.sub(r'(`{1,9})(.{1,1000}?)\1', r'\2', text)
    return re.sub(r'\\([\\`*_{}\[\]()#+.!|<>~-])', r'\1', text)


def pipes(line, uris=None):
    """The cells of a Markdown table row."""
    inner = re.sub(r'^\s*\||(?<!\\)\|\s*$', '', line)
    return [unmark(cell, uris).strip() for cell in re.split(r'(?<!\\)\|', inner)]


RULE = re.compile(r'\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*')
HEAD = re.compile(r'(?i)\s*(?:s/?n|no|#|field|param|attribute|element|tag|name|key|property|column|champ|param[eè]tre|campo|par[aâ]metro|nome|nom)\b')


def spaced(lines, start):
    """A table that is laid out with tabs or spaces, from its header line: (rows, the line after it), or None."""
    from app.transformations.document_parser import columns
    first = lines[start]
    if '\t' in first.strip():
        split = lambda line: [cell.strip() for cell in line.strip('\n').split('\t')]
    else:
        starts = [0] + [m.end() for m in re.finditer(r'(?<=\S)\s{2,}(?=\S)', first)]
        def split(line):
            # Each cell begins where its column does; a longer cell pushes nothing, because the writer padded for the longest.
            cells = [line[a:b].strip() for a, b in zip(starts, starts[1:] + [None])]
            aligned = all(len(line) <= at or at == 0 or line[at - 1] == ' ' for at in starts)
            return cells if aligned else [cell.strip() for cell in re.split(r'\s{2,}|\t', line.strip())]
    header = split(first)
    found = columns(header)
    if len(header) < 2 or 'name' not in found or len(found) < 2:
        return None
    rows, at = [header], start + 1
    while at < len(lines) and lines[at].strip():
        cells = split(lines[at])
        if RULE.fullmatch(lines[at]) or not re.sub(r'[-=+|\s]', '', lines[at]):
            at += 1
            continue
        if len([c for c in cells if c]) < 2:
            break
        rows.append(cells)
        at += 1
    return (rows, at) if len(rows) > 1 else None


def read_text(text, marked=True):
    """marked: the text may be Markdown. Plain text is read the same way, since people paste one into the other."""
    lines = text.split('\n')
    marked = marked or bool(re.search(r'(?m)^\s{0,3}(?:```|~~~|#{1,6}\s+\S|\|.+\|\s*\n\s*\|[\s:|-]+\|)', text))
    uris = []
    clean = (lambda t: unmark(t, uris)) if marked else (lambda t: t)
    blocks, at, gap = [], 0, True
    # The settings that some generators write above the first line.
    if lines and lines[0].strip() == '---' and '---' in [l.strip() for l in lines[1:40]]:
        at = 2 + [l.strip() for l in lines[1:40]].index('---')
    while at < len(lines):
        line = lines[at]
        plain = line.strip()
        if not plain:
            gap, at = True, at + 1
            continue
        fence = re.match(r'\s*(`{3,}|~{3,})', line) if marked else None
        if fence:
            end = at + 1
            while end < len(lines) and not re.match(r'\s*' + re.escape(fence[1][0]) + '{3,}\\s*$', lines[end]):
                end += 1
            sample = '\n'.join(lines[at + 1:end])
            if sample.strip():
                blocks.append(Block('code', sample, gap=gap))
            at, gap = end + 1, False
            continue
        if marked and re.match(r'(?i)\s*<table\b', line):
            end = next((i for i in range(at, len(lines)) if re.search(r'(?i)</table>', lines[i])), None)
            if end is not None:
                blocks += read_html('\n'.join(lines[at:end + 1]))
                at, gap = end + 1, True
                continue
        heading = re.match(r'\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$', line)
        if heading and marked:
            blocks.append(Block('heading', clean(heading[2]), level=len(heading[1]), gap=True))
            at, gap = at + 1, False
            continue
        following = lines[at + 1].strip() if at + 1 < len(lines) else ''
        if re.fullmatch(r'=+|-{3,}|~{3,}|\*{3,}', following) and len(plain) <= 120 and not re.search(r'[{}<>|;]|^[-=*#]', plain) and len(following) >= min(3, len(plain)):
            blocks.append(Block('heading', clean(plain), level=1 if following[0] == '=' else 2, gap=True))
            at, gap = at + 2, False
            continue
        if re.match(r'\s*\|.*\|\s*$', line) or '|' in line and RULE.fullmatch(following or 'x') and '|' in following:
            rows = []
            while at < len(lines) and '|' in lines[at] and lines[at].strip():
                if not (RULE.fullmatch(lines[at]) or re.fullmatch(r'[\s|+=-]+', lines[at])):
                    rows.append(pipes(lines[at], uris))
                at += 1
            if rows:
                blocks.append(Block('table', rows=rows, gap=gap))
            gap = False
            continue
        if HEAD.match(line) and re.search(r'\S(?:\s{2,}|\t)\S', plain):
            table = spaced(lines, at)
            if table:
                blocks.append(Block('table', rows=table[0], gap=gap))
                at, gap = table[1], False
                continue
        if re.fullmatch(r'[-=_*~#+\s]{3,}', plain):
            gap, at = True, at + 1
            continue
        strong = bool(marked and re.fullmatch(r'(?:\*\*|__)(?!\s)[^*]+(?:\*\*|__)\s*:?', plain))
        shown = clean(re.sub(r'^\s{0,3}>\s?', '', line) if marked else line)
        if marked:
            shown = re.sub(r'(?i)</?(?:p|div|b|strong|em|i|details|summary|a|span|center|ul|ol|li|h[1-6]|img|kbd|sub|sup|code)\b[^<>]*>', '', shown)
        if shown.strip():
            blocks.append(Block('text', shown, strong=strong, gap=gap))
        at, gap = at + 1, False
    return document_links.resolved(blocks, uris)


def read_http(text):
    """A .http or .rest file: requests between ### lines, with # comments and @variables."""
    values = dict(re.findall(r'(?m)^@([\w.-]+)\s*=\s*(.+?)\s*$', text))
    for _ in range(3):  # A variable may use another one.
        text = re.sub(r'\{\{\s*([\w.-]+)\s*\}\}', lambda m: values.get(m[1], m[0]), text)
    blocks, held, named = [], [], None
    def done():
        if ''.join(held).strip():
            blocks.append(Block('code', '\n'.join(held)))
        held.clear()
    for line in text.split('\n'):
        if line.startswith('###'):
            done()
            name = line.strip('# \t')
            named = Block('heading', name, level=2) if name else None
            if named:
                blocks.append(named)
            continue
        said = re.match(r'\s*(?:#|//)\s?(.*)$', line)
        if said and not any(h.strip() for h in held):
            called = re.match(r'@name\s*[= ]\s*(.+)$', said[1].strip())
            if called and named is None:
                named = Block('heading', called[1], level=2)
                blocks.append(named)
            elif said[1].strip() and not said[1].strip().startswith('@'):
                blocks.append(Block('text', said[1]))
            continue
        if re.match(r'@[\w.-]+\s*=', line) or re.match(r'\s*(?:<@?\s+\S|>\s*\{?%?|>>)', line) and not any(h.strip().startswith('<') for h in held):
            continue  # Variables, scripts and files that are not here.
        ask = re.match(r'\s*(GET|POST|PUT|PATCH|DELETE)\s+(\S+)\s*$', line)
        held.append(f'{ask[1]} {ask[2]} HTTP/1.1' if ask else line)
    done()
    return blocks


# ---------------------------------------------------------------- CSV

def read_csv(text, name):
    sample = text[:20_000]
    try:
        style = csv.Sniffer().sniff(sample, delimiters=',;\t|')
        style.doublequote = True
    except csv.Error:
        style = csv.excel
    # The separator that gives the header line the most cells: a sniffer can be misled by the commas of a sample.
    first = next((l for l in text.split('\n') if l.strip()), '')
    separator = max(',;\t|', key=first.count) if any(first.count(c) for c in ',;\t|') else style.delimiter
    csv.field_size_limit(MAX_CELL * 10)
    rows = csv.reader(text.split('\n') if '"' not in text else text.splitlines(keepends=True), delimiter=separator, quotechar='"', doublequote=True)
    try:
        cells = [(number, [cell.strip()[:MAX_CELL] for cell in row]) for number, row in enumerate(rows, 1)]
    except csv.Error as exc:
        raise ValueError('This CSV file could not be read. Save it as .xlsx.') from exc
    return grid(re.sub(r'\.\w+$', '', name), cells)


# ---------------------------------------------------------------- RTF

_IGNORED = {'fonttbl', 'colortbl', 'stylesheet', 'info', 'pict', 'object', 'header', 'headerl', 'headerr', 'headerf', 'footer', 'footerl', 'footerr', 'footerf', 'listtable', 'listoverridetable', 'revtbl', 'rsidtbl', 'generator', 'themedata',
            'colorschememapping', 'latentstyles', 'datastore', 'xmlnstbl', 'fldinst', 'bkmkstart', 'bkmkend', 'footnote', 'annotation', 'nonshppict', 'mmathPr', 'pgdsctbl', 'filetbl'}
_CHARS = {'tab': '\t', 'line': '\n', 'lquote': '‘', 'rquote': '’', 'ldblquote': '“', 'rdblquote': '”', 'emdash': '—', 'endash': '–', 'bullet': '•', 'emspace': ' ', 'enspace': ' '}


def read_rtf(data):
    text = data.decode('latin-1')
    page = re.search(r'\\ansicpg(\d+)', text[:2000])
    codepage = f'cp{page[1]}' if page and page[1] in ('1250', '1251', '1252', '1253', '1254', '1256', '437', '850') else 'cp1252'
    # Style numbers that are headings, from the style sheet: "{\s1 ... heading 1;}".
    styles = {number: int(level) for number, level in re.findall(r'(?i)\{\\s(\d+)\b[^{}]*?heading (\d);', text[:400_000])}
    blocks, out, rows = [], [], []
    stack, state = [], {'skip': False, 'bold': False, 'uc': 1, 'level': None, 'table': False}
    marks, pending, skip_chars, gap = [], bytearray(), 0, False

    def put(value):
        if not state['skip'] and value:
            out.append(value)
            if value.strip():
                marks.append(state['bold'])

    def bytes_out():
        if pending:
            put(bytes(pending).decode(codepage, errors='replace'))
            pending.clear()

    def table_done():
        if rows:
            blocks.append(Block('table', rows=list(rows)))
            rows.clear()

    def paragraph():
        nonlocal gap
        if state['table']:
            # Several paragraphs in one cell: the cell ends with \cell.
            out.append('\n')
            return
        written = ''.join(out)
        out.clear()
        table_done()
        if written.strip():
            level = state['level']
            heading = level is not None and len(written) < 200 and '{' not in written
            blocks.append(Block('heading' if heading else 'text', written, level=level if heading else None, strong=bool(marks) and all(marks) and len(written) < 200 and not heading, gap=gap))
        gap = not written.strip()
        marks.clear()
    row, uris, fields = [], [], []
    for token in re.finditer(r"\\'([0-9a-fA-F]{2})|\\([a-zA-Z]+)(-?\d+)? ?|\\([^a-zA-Z])|([{}])|([^\\{}\r\n]+)|[\r\n]+", text):
        hexa, word, number, symbol, brace, plain = token.groups()
        if skip_chars and (hexa or plain):
            if hexa:
                skip_chars -= 1
                continue
            taken = min(skip_chars, len(plain))
            plain, skip_chars = plain[taken:], skip_chars - taken
        if hexa:
            if not state['skip']:
                pending.append(int(hexa, 16))
            continue
        bytes_out()
        if brace == '{':
            stack.append(dict(state))
        elif brace == '}':
            if stack:
                state = stack.pop()
            if fields and len(stack) < fields[-1][2]:
                # The field ends: what it does, and since when its words are shown.
                code, begin, _ = fields.pop()
                said = re.search(r'HYPERLINK\s+"([^"]+)"', code)
                if said and begin is not None and begin <= len(out):
                    out[begin:] = [document_links.mark(''.join(out[begin:]), said[1], uris)]
        elif symbol:
            if symbol == '*':
                state['skip'] = True
            elif symbol in '{}\\':
                put(symbol)
            elif symbol == '~':
                put(' ')
            elif symbol == '_':
                put('-')
        elif word:
            if word == 'field':
                fields.append(['', None, len(stack)])
            elif word == 'fldrslt' and fields:
                fields[-1][1] = len(out)
            elif word == 'fldinst':
                state['code'] = True
            if word in _IGNORED:
                state['skip'] = True
            elif word == 'u' and number:
                put(chr(int(number) % 65536))
                skip_chars = state['uc']
            elif word == 'uc' and number:
                state['uc'] = int(number)
            elif word == 'b':
                state['bold'] = number != '0'
            elif word == 'plain':
                state['bold'] = False
            elif word == 'pard':
                state['level'], state['table'] = None, False
            elif word == 's' and number:
                state['level'] = styles.get(number, state['level'])
            elif word == 'outlinelevel' and number:
                state['level'] = int(number) + 1 if int(number) < 9 else None
            elif word == 'intbl':
                state['table'] = True
            elif word in ('par', 'sect', 'page') and not state['skip']:
                paragraph()
            elif word == 'cell' and not state['skip']:
                row.append(''.join(out).strip()[:MAX_CELL])
                out.clear()
                marks.clear()
            elif word == 'row' and not state['skip']:
                if any(row):
                    rows.append(list(row))
                row.clear()
            elif word in _CHARS:
                put(_CHARS[word])
        elif plain:
            if state.get('code') and fields:
                fields[-1][0] += plain
            put(plain)
    bytes_out()
    state['table'] = False
    paragraph()
    table_done()
    return document_links.resolved(blocks, uris)


# ---------------------------------------------------------------- OpenDocument (LibreOffice)

ODF = 'urn:oasis:names:tc:opendocument:xmlns:'
TEXT, TABLE, STYLE, FO, OFFICE = (f'{{{ODF}{n}:1.0}}' for n in ('text', 'table', 'style', 'xsl-fo-compatible', 'office'))


def read_odf(data):
    root, uris = part(archive(data), 'content.xml'), []
    bold = {s.get(STYLE + 'name') for s in root.iter(STYLE + 'style') if any(p.get(FO + 'font-weight') == 'bold' for p in s.iter(STYLE + 'text-properties'))}

    def words(node):
        out = [node.text or '']
        for child in node:
            if child.tag == TEXT + 'line-break':
                out.append('\n')
            elif child.tag == TEXT + 'tab':
                out.append('\t')
            elif child.tag == TEXT + 's':
                out.append(' ' * int(child.get(TEXT + 'c') or 1))
            elif child.tag in (TEXT + 'note', OFFICE + 'annotation'):
                pass
            elif isinstance(child.tag, str):
                if child.tag == TEXT + 'p' and out and ''.join(out).strip():
                    out.append('\n')
                out.append(document_links.mark(words(child), child.get('{http://www.w3.org/1999/xlink}href') or '', uris) if child.tag == TEXT + 'a' else words(child))
            out.append(child.tail or '')
        return ''.join(out)

    def strong(node):
        if node.get(TEXT + 'style-name') in bold:
            return True
        said = [c for c in node if (words(c) or '').strip()]
        return bool(said) and not (node.text or '').strip() and all(c.get(TEXT + 'style-name') in bold and not (c.tail or '').strip() for c in said)

    def rows(table):
        for row in table.iter(TABLE + 'table-row'):
            if next(a for a in row.iterancestors(TABLE + 'table')) is not table:
                continue
            cells = []
            for cell in row:
                if cell.tag not in (TABLE + 'table-cell', TABLE + 'covered-table-cell'):
                    continue
                times = int(cell.get(TABLE + 'number-columns-repeated') or 1)
                cells += [words(cell).strip()[:MAX_CELL]] * min(times, 60 - len(cells) if len(cells) < 60 else 0)
            yield cells
    blocks, gap = [], False
    sheets = root.find(f'{OFFICE}body/{OFFICE}spreadsheet')
    if sheets is not None:
        for table in sheets.findall(TABLE + 'table'):
            numbered, at = [], 0
            for row, cells in zip((r for r in table.iter(TABLE + 'table-row')), rows(table)):
                at += 1
                if any(cells):
                    numbered.append((at, cells))
                at += int(row.get(TABLE + 'number-rows-repeated') or 1) - 1
            blocks += grid(table.get(TABLE + 'name'), numbered)
        return document_links.resolved(blocks, uris)

    def walk(parent):
        nonlocal gap
        for node in parent:
            if node.tag in (TEXT + 'h', TEXT + 'p'):
                said = words(node)
                if said.strip():
                    level = int(node.get(TEXT + 'outline-level') or 1) if node.tag == TEXT + 'h' else None
                    heading = level is not None and len(said) < 200
                    blocks.append(Block('heading' if heading else 'text', said, level=level if heading else None, strong=not heading and len(said) < 200 and strong(node), gap=gap))
                gap = not said.strip()
            elif node.tag == TABLE + 'table':
                blocks.append(Block('table', rows=[r for r in rows(node) if any(r)]))
                gap = False
            elif node.tag in (TEXT + 'table-of-content', TEXT + 'tracked-changes'):
                continue
            elif isinstance(node.tag, str):
                walk(node)
    text = root.find(f'{OFFICE}body/{OFFICE}text')
    if text is None:
        text = root.find(f'{OFFICE}body')
    walk(text if text is not None else root)
    return document_links.resolved([b for b in blocks if b.kind != 'table' or b.rows], uris)


__all__ = ['column', 'decode', 'read_csv', 'read_html', 'read_odf', 'read_rtf', 'read_text']
