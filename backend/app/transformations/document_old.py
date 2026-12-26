"""Files of old Office versions: .doc, .xls and Outlook's .msg. They are small file systems (OLE2) with binary records inside.

Only text, headings and tables are taken out; macros, objects and formatting are never looked at.
"""
import re
import struct

from app.transformations import document_links
from app.transformations.document_reader import MAX_CELL, Block, grid

FREE = 0xFFFFFFFA  # Sector numbers from here on have a special meaning.
LOCKED = 'This file is password protected. Save it again without a password.'
DAMAGED = 'This old Office file is damaged or cannot be read here. Save it as .docx or .xlsx and upload that.'


class Storage:
    """The streams inside an OLE2 file by their path."""

    def __init__(self, data):
        self.data = data
        try:
            shift, small = struct.unpack_from('<HH', data, 0x1E)
            fats, first_dir = struct.unpack_from('<I', data, 0x2C)[0], struct.unpack_from('<I', data, 0x30)[0]
            self.cutoff, first_mini, _, first_more, more = struct.unpack_from('<IIIII', data, 0x38)
            self.size, self.small = 1 << shift, 1 << small
            sectors = [s for s in struct.unpack_from('<109I', data, 0x4C) if s < FREE]
            seen = set()
            while first_more < FREE and first_more not in seen and more:
                seen.add(first_more)
                table = struct.unpack(f'<{self.size // 4}I', self.sector(first_more))
                sectors += [s for s in table[:-1] if s < FREE]
                first_more = table[-1]
            self.fat = [n for s in sectors[:fats or None] for n in struct.unpack(f'<{self.size // 4}I', self.sector(s))]
            entries, raw = [], self.chain(first_dir)
            for at in range(0, len(raw) - 127, 128):
                length = struct.unpack_from('<H', raw, at + 64)[0]
                left, right, child, = struct.unpack_from('<III', raw, at + 68)
                start, size = struct.unpack_from('<II', raw, at + 116)
                entries.append((raw[at:at + max(length - 2, 0)].decode('utf-16-le', 'replace'), raw[at + 66], left, right, child, start, size))
            self.mini_fat = [n for n in struct.unpack(f'<{len(self.chain(first_mini)) // 4}I', self.chain(first_mini))] if first_mini < FREE else []
            self.mini = self.chain(entries[0][5]) if entries and entries[0][5] < FREE else b''
            self.streams = {}
            self.walk(entries, entries[0][4], '', set())
        except (struct.error, IndexError, UnicodeDecodeError) as exc:
            raise ValueError(DAMAGED) from exc

    def sector(self, number):
        start = 512 + number * self.size if self.size == 512 else (number + 1) * self.size
        found = self.data[start:start + self.size]
        return found if len(found) == self.size else found.ljust(self.size, b'\0')

    def chain(self, start):
        out, seen = [], set()
        while start < FREE and start not in seen and start < len(self.fat):
            seen.add(start)
            out.append(self.sector(start))
            start = self.fat[start]
        return b''.join(out)

    def walk(self, entries, index, path, seen):
        todo = [index]
        while todo:
            index = todo.pop()
            if index >= len(entries) or index in seen:
                continue
            seen.add(index)
            name, kind, left, right, child, start, size = entries[index]
            todo += [left, right]
            if kind == 1:
                self.walk(entries, child, f'{path}{name}/', seen)
            elif kind == 2:
                self.streams[path + name] = (start, size)

    def read(self, name):
        if name not in self.streams:
            return b''
        start, size = self.streams[name]
        if size >= self.cutoff:
            return self.chain(start)[:size]
        out, seen = [], set()
        while start < FREE and start not in seen and start < len(self.mini_fat):
            seen.add(start)
            out.append(self.mini[start * self.small:(start + 1) * self.small])
            start = self.mini_fat[start]
        return b''.join(out)[:size]


# ---------------------------------------------------------------- Word 97-2003

def _properties(raw):
    """{code: value} of the paragraph settings (sprms) that matter here."""
    found, at = {}, 0
    while at + 2 <= len(raw):
        code = struct.unpack_from('<H', raw, at)[0]
        at += 2
        size = (1, 1, 2, 4, 2, 2, 0, 3)[code >> 13]
        if not size:
            if at >= len(raw):
                break
            size = struct.unpack_from('<H', raw, at)[0] + 1 if code == 0xD608 and at + 2 <= len(raw) else raw[at] + 1
        found[code] = raw[at:at + size]
        at += size
    return found


def read_doc(storage):
    main = storage.read('WordDocument')
    if len(main) < 0x200 or struct.unpack_from('<H', main)[0] != 0xA5EC:
        raise ValueError(DAMAGED)
    flags = struct.unpack_from('<H', main, 0x0A)[0]
    if flags & 0x0100:
        raise ValueError(LOCKED)
    table = storage.read('1Table' if flags & 0x0200 else '0Table')
    length = struct.unpack_from('<I', main, 0x4C)[0]
    at, size = struct.unpack_from('<II', main, 0x1A2)
    try:
        clx, at = table[at:at + size], 0
        while at < len(clx) and clx[at] == 1:
            at += 3 + struct.unpack_from('<H', clx, at + 1)[0]
        count = (struct.unpack_from('<I', clx, at + 1)[0] - 4) // 12
        places = struct.unpack_from(f'<{count + 1}I', clx, at + 5)
        pieces = []
        for i in range(count):
            where = struct.unpack_from('<I', clx, at + 5 + 4 * (count + 1) + 8 * i + 2)[0]
            pieces.append((places[i], places[i + 1], (where & 0x3FFFFFFF) // 2 if where & 0x40000000 else where, 1 if where & 0x40000000 else 2))
        # Where each paragraph ends in the file, with its style and whether it is in a table.
        at, size = struct.unpack_from('<II', main, 0x102)
        ends = []
        pages = (size - 4) // 8
        for number in struct.unpack_from(f'<{pages}I', table, at + 4 * (pages + 1)):
            page = main[(number & 0x3FFFFF) * 512:(number & 0x3FFFFF) * 512 + 512]
            many = page[511] if len(page) == 512 else 0
            limits = struct.unpack_from(f'<{many + 1}I', page)
            for i in range(many):
                offset = page[4 * (many + 1) + 13 * i] * 2
                style, settings = 0, {}
                if offset:
                    words = page[offset] * 2 - 1 if page[offset] else page[offset + 1] * 2
                    begin = offset + (1 if page[offset] else 2)
                    held = page[begin:begin + words]
                    if len(held) >= 2:
                        style, settings = struct.unpack_from('<H', held)[0], _properties(held[2:])
                ends.append((limits[i], limits[i + 1], style, settings))
    except (struct.error, IndexError) as exc:
        raise ValueError(DAMAGED) from exc
    ends.sort(key=lambda e: e[0])
    starts = [e[0] for e in ends]

    from bisect import bisect_right

    def settings_at(position):
        found = bisect_right(starts, position) - 1
        return ends[found][2:] if found >= 0 and ends[found][0] <= position < ends[found][1] else (0, {})
    blocks, out, cells, rows, gap, fields, uris = [], [], [], [], False, [], []

    def table_done():
        if rows:
            blocks.append(Block('table', rows=list(rows)))
            rows.clear()
    for start, end, where, wide in pieces:
        if start >= length:
            break
        end = min(end, length)
        raw = main[where:where + (end - start) * wide]
        text = raw.decode('cp1252', 'replace') if wide == 1 else raw.decode('utf-16-le', 'replace')
        for offset, char in enumerate(text):
            # A field holds its instruction, then what is shown: \x13 HYPERLINK ... \x14 text \x15.
            if char == '\x13':
                fields.append(['', None])
            elif char == '\x14' and fields:
                fields[-1][1] = len(out)
            elif char == '\x15' and fields:
                code, begin = fields.pop()
                said = re.search(r'HYPERLINK\s+"([^"]+)"', code)
                if said and begin is not None and begin <= len(out):
                    out[begin:] = [document_links.mark(''.join(out[begin:]), said[1], uris)]
            elif any(begin is None for _, begin in fields):
                fields[-1][0] += char
            elif char in '\r\x07\x0c':
                style, settings = settings_at(where + offset * wide)
                written = ''.join(out)
                out.clear()
                on = lambda code: settings.get(code, b'\0')[:1] not in (b'', b'\0')
                if char == '\x07' or on(0x2416):
                    if on(0x2417):  # The mark that ends the row.
                        if any(c.strip() for c in cells):
                            rows.append([c.strip()[:MAX_CELL] for c in cells])
                        cells.clear()
                    elif char == '\x07':
                        cells.append(written)
                    else:
                        out.append(written + '\n')
                    gap = False
                    continue
                table_done()
                level = style if 1 <= style <= 9 else settings[0x2640][0] + 1 if settings.get(0x2640, b'\x09')[:1] < b'\x09' else None
                if written.strip():
                    heading = level is not None and len(written) < 200 and '{' not in written
                    blocks.append(Block('heading' if heading else 'text', written, level=level if heading else None, gap=gap))
                gap = not written.strip()
            elif char == '\x0b':
                out.append('\n')
            elif char in '\t\n' or char >= ' ':
                out.append({'\x1e': '-', '\x1f': '', '\xa0': ' '}.get(char, char))
    table_done()
    if ''.join(out).strip():
        blocks.append(Block('text', ''.join(out)))
    return document_links.resolved(blocks, uris)


# ---------------------------------------------------------------- Excel 97-2003

def read_xls(storage):
    book = storage.read('Workbook') or storage.read('Book')
    records, at = [], 0
    while at + 4 <= len(book):
        code, size = struct.unpack_from('<HH', book, at)
        if code == 0x2F:
            raise ValueError(LOCKED)
        records.append((at, code, book[at + 4:at + 4 + size]))
        at += 4 + size
    if not records or records[0][1] != 0x809:
        raise ValueError(DAMAGED)
    try:
        sheets = []
        for at, code, body in records:
            if code == 0x85:
                start, hidden, _, count, wide = struct.unpack_from('<IBBBB', body)
                name = body[8:8 + count * (2 if wide & 1 else 1)].decode('utf-16-le' if wide & 1 else 'cp1252', 'replace')
                sheets.append((start, hidden, name))
        shared, order = _strings(records), {at: i for i, (at, _, _) in enumerate(records)}
        blocks = []
        for start, hidden, name in sheets:
            if start not in order or hidden == 2:
                continue
            table, waiting = {}, None

            def put(row, col, value):
                if col < 60 and value not in (None, ''):
                    table.setdefault(row, {})[col] = str(value).strip()[:MAX_CELL]
            for _, code, body in records[order[start] + 1:]:
                if code == 0x0A:
                    break
                if code == 0xFD:
                    row, col, _, index = struct.unpack_from('<HHHI', body)
                    put(row, col, shared[index] if index < len(shared) else '')
                elif code == 0x204:
                    row, col, _, count = struct.unpack_from('<HHHH', body)
                    put(row, col, body[9:9 + count * 2].decode('utf-16-le', 'replace') if body[8:9] == b'\x01' else body[9:9 + count].decode('cp1252', 'replace'))
                elif code == 0x203:
                    row, col, _, value = struct.unpack_from('<HHHd', body)
                    put(row, col, _number(value))
                elif code == 0x27E:
                    row, col, _, value = struct.unpack_from('<HHHI', body)
                    put(row, col, _number(_packed(value)))
                elif code == 0xBD:
                    row, col = struct.unpack_from('<HH', body)
                    for i in range((len(body) - 6) // 6):
                        put(row, col + i, _number(_packed(struct.unpack_from('<I', body, 6 + 6 * i)[0])))
                elif code == 0x06:
                    row, col = struct.unpack_from('<HH', body)
                    if body[12:14] == b'\xff\xff':
                        waiting = (row, col) if body[6] == 0 else None
                        if body[6] == 1:
                            put(row, col, 'true' if body[8] else 'false')
                    else:
                        put(row, col, _number(struct.unpack_from('<d', body, 6)[0]))
                elif code == 0x207 and waiting:
                    count, wide = struct.unpack_from('<HB', body)
                    put(*waiting, body[3:3 + count * (2 if wide & 1 else 1)].decode('utf-16-le' if wide & 1 else 'cp1252', 'replace'))
                    waiting = None
            blocks += grid(name, ((row + 1, [cells.get(c, '') for c in range(max(cells) + 1)]) for row, cells in sorted(table.items())))
        return blocks
    except (struct.error, IndexError) as exc:
        raise ValueError(DAMAGED) from exc


def _number(value):
    return str(int(value)) if value == int(value) and abs(value) < 1e15 else repr(value)


def _packed(value):
    number = float(struct.unpack('<i', struct.pack('<I', value))[0] >> 2) if value & 2 else struct.unpack('<d', b'\0\0\0\0' + struct.pack('<I', value & 0xFFFFFFFC))[0]
    return number / 100 if value & 1 else number


def _strings(records):
    """The shared texts. A long table runs over several records, and a text may be cut anywhere, with a new width byte after the cut."""
    parts = []
    for index, (_, code, body) in enumerate(records):
        if code == 0xFC:
            parts = [body]
            for _, following, more in records[index + 1:]:
                if following != 0x3C:
                    break
                parts.append(more)
            break
    if not parts:
        return []
    total = struct.unpack_from('<I', parts[0], 4)[0]
    found, part, at = [], 0, 8

    def take(size):
        nonlocal part, at
        out = b''
        while size and part < len(parts):
            here = parts[part][at:at + size]
            out += here
            size -= len(here)
            at += len(here)
            if size:
                part, at = part + 1, 0
        return out
    for _ in range(min(total, 200_000)):
        if part < len(parts) and at >= len(parts[part]):
            part, at = part + 1, 0
        if part >= len(parts):
            break
        count, flags = struct.unpack('<HB', take(3))
        runs = struct.unpack('<H', take(2))[0] if flags & 8 else 0
        extra = struct.unpack('<I', take(4))[0] if flags & 4 else 0
        wide, text = flags & 1, []
        while count and part < len(parts):
            here = parts[part][at:at + count * (2 if wide else 1)]
            text.append(here.decode('utf-16-le' if wide else 'latin-1', 'replace'))
            at += len(here)
            count -= len(here) // (2 if wide else 1)
            if count:
                part, at = part + 1, 1
                wide = parts[part][0] & 1 if part < len(parts) and parts[part] else 0
        take(runs * 4 + extra)
        found.append(''.join(text))
    return found


# ---------------------------------------------------------------- Outlook

def read_msg(storage):
    """[(file name, bytes)] of a saved mail: its text first, then what is attached."""
    def text(path, code):
        wide, narrow = storage.read(f'{path}__substg1.0_{code}001F'), storage.read(f'{path}__substg1.0_{code}001E')
        return wide.decode('utf-16-le', 'replace') if wide else narrow.decode('cp1252', 'replace')
    page = storage.read('__substg1.0_10130102') or text('', '1013').encode()
    files = [('mail.html', page)] if page.strip() else [('mail.txt', text('', '1000').encode())]
    for path in sorted({re.match(r'(__attach_version1\.0_#[0-9A-F]+/)', name)[1] for name in storage.streams if name.startswith('__attach_version1.0_#')}):
        data = storage.read(f'{path}__substg1.0_37010102')
        if data:
            files.append((text(path, '3707') or text(path, '3704') or 'attachment', data))
    return files


def kind_of(storage):
    names = set(storage.streams)
    if 'EncryptedPackage' in names:
        raise ValueError(LOCKED)
    return 'doc' if 'WordDocument' in names else 'xls' if names & {'Workbook', 'Book'} else 'msg' if any(n.startswith('__properties_version1.0') or n.startswith('__substg1.0_') for n in names) else None
