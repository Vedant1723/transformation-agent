"""Text inside pictures, read with Tesseract when it is installed on the server.

Optional by design: without Tesseract a picture is reported, never guessed at. Set DOCUMENT_OCR=off
to turn it off where it is installed. Runs as a separate process with a time limit, reading only the
picture's bytes; nothing leaves the server.
"""
import io
import math
import os
import re
import shutil
import subprocess
import time

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageStat, UnidentifiedImageError

MAX_PICTURES = 600         # Per document. What limits it is the time.
MAX_PIXELS = 12_000_000    # Larger pictures are scaled down first.
TIMEOUT = 20
# Samples and tables are written with straight quotes. Left to itself, Tesseract mixes in curly ones, often both at once.
NOT_IN_SAMPLES = '“”‘’«»„'
BUDGET = 30                # Seconds from the start of a document in which pictures are still read while somebody waits: proxies usually stop waiting after 60.


def available():
    return os.getenv('DOCUMENT_OCR', 'auto').lower() not in ('off', 'false', '0', 'no') and shutil.which('tesseract') is not None


class Allowance:
    """How many pictures of one document may still be read. The rest are reported like any unreadable picture, never guessed."""

    def __init__(self, seconds=None):
        """seconds: the time for the whole document, when it is read in the background."""
        self.seen, self.until = 0, time.monotonic() + (seconds or BUDGET)

    def another(self):
        self.seen += 1
        return self.seen <= MAX_PICTURES and time.monotonic() < self.until and available()


def worth_reading(width, height):
    """Icons, logos and thin rules hold no sample."""
    return width >= 160 and height >= 50 and width / max(height, 1) < 25


STEP = 40  # Pixels: no letter has a straight line as long as three of these.


def opened(data):
    """The picture in grey, large enough and with dark letters on a light ground, or None."""
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return None
    if not worth_reading(*image.size):
        return None
    image = image.convert('L')
    if image.width * image.height > MAX_PIXELS:
        scale = (MAX_PIXELS / (image.width * image.height)) ** .5
        image = image.resize((int(image.width * scale), int(image.height * scale)))
    elif image.width < 1200 or image.width * image.height * 4 <= MAX_PIXELS and image.width < 2000:
        # Small screenshots read far better at twice the size.
        image = image.resize((image.width * 2, image.height * 2), Image.LANCZOS)
    if ImageStat.Stat(image).mean[0] < 110:
        image = ImageOps.invert(image)  # Light letters on a dark editor.
    return ImageOps.expand(image, 30, fill=int(image.getpixel((1, 1))))  # Letters at the very edge are lost.


def recognise(image, *how, way='6'):
    png = io.BytesIO()
    image.save(png, 'PNG')
    try:
        # --psm 6: one block of text, which keeps a sample's lines and indentation in order.
        done = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', way, '-c', 'preserve_interword_spaces=1', '-c', f'tessedit_char_blacklist={NOT_IN_SAMPLES}', *how],
                              input=png.getvalue(), capture_output=True, timeout=TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return done.stdout.decode('utf-8', errors='replace') if done.returncode == 0 else ''


# A line of a JSON sample: "name": value, a brace, or a value of a list. What only begins like one was read wrong.
_SAMPLE_LINE = re.compile(r'\s*(?:["\'*]|[\w.*\'"]+"\s*[:;?]|[{}\[\]].{0,3}$|<[A-Za-z/])')
_WHOLE_LINE = re.compile(r'\s*(?:[{}\[\]]{1,2}\s*,?|[}\]],\s*[{\[]|"[\w@$][\w.@$:-]*"\s*:\s*(?:"[^"]*"|-?\d+(?:\.\d+)?|true|false|null|[{\[]|\[\s*\]|\{\s*\})\s*,?|"[^":]*"\s*,?|-?\d+\s*,?)\s*$')
_XML_LINE = re.compile(r'\s*(?:<([\w:.-]+)(?:\s[^<>]*)?>[^<>]*</\1>|</?[\w:.-]+(?:\s+[\w:.-]+="[^"]*")*\s*/?>)\s*$')


def sound(text):
    return bool(_WHOLE_LINE.match(text) or _XML_LINE.match(text))


AGAIN = 24  # Lines of one page that are looked at once more.


def second_look(image, box, text):
    """The text of a line of a sample. When it makes no sense, the line alone is read again, larger and smaller."""
    if len(text) > 200:
        return text
    left, top, right, bottom = box
    high = bottom - top
    line = image.crop((max(left - high, 0), max(top - high // 4, 0), min(right + high, image.width), min(bottom + high // 4, image.height)))
    for scale in (1, 1.6, .8, 2.2):
        larger = ImageOps.expand(line.resize((max(1, int(line.width * scale)), max(1, int(line.height * scale))), Image.LANCZOS), 20, fill=255)
        again = recognise(larger, way='7').strip()
        if sound(again) and 2 * abs(len(again) - len(text)) <= max(len(text), 6):
            return again
        # Two short lines were taken for one.
        both = [one.strip() for one in recognise(larger).splitlines() if one.strip()] if high > 45 else []
        if len(both) == 2 and all(map(sound, both)):
            return '\n'.join(both)
    return text


def read(data):
    """The picture's text, or '' when it cannot be read."""
    image = opened(data) if available() else None
    return recognise(image).strip() if image is not None else ''


# ---------------------------------------------------------------- pages with tables

def straight(image):
    """The long horizontal lines of a picture: [(y, from, to, how much it falls from left to right)]."""
    # Thin grey lines are not dark. They are darker than the paper around them.
    apart = ImageChops.subtract(image.filter(ImageFilter.BoxBlur(7)), image).point(lambda v: 255 if v > 24 else 0)
    marks = ImageChops.lighter(image.point(lambda v: 255 if v < 150 else 0), apart)
    dark = marks.reduce((STEP, 1)).point(lambda v: 255 if v > 205 else 0)
    wide, rows, found = dark.width, dark.tobytes(), []
    for y in range(dark.height):
        row = rows[y * wide:(y + 1) * wide]
        if b'\xff' not in row:
            continue
        for run in re.finditer(rb'\xff+', row):
            # A line that is not quite level goes on one or two rows further down.
            before = next((line for line in found if y - line[-1][0] <= 4 and run.start() <= line[-1][2] + 1 and run.end() >= line[0][1] - 1), None)
            if before is not None:
                before.append((y, run.start(), run.end()))
            else:
                found.append([(y, run.start(), run.end())])
    lines = []
    for line in found:
        left, right = min(line, key=lambda one: one[1]), max(line, key=lambda one: one[2])
        if right[2] - left[1] >= 3 and line[-1][0] - line[0][0] < 40:
            # Large print has rows that are almost as dark, with the rest of its letters right above or below. A line stands alone.
            boxes = [(a * STEP, y + by, min(b * STEP, image.width), y + by + 3) for y, a, b in (line[0], line[-1]) for by in ((-10,) if y == line[0][0] else ()) + ((8,) if y == line[-1][0] else ())]
            if any(0 <= box[1] and box[3] <= image.height and ImageStat.Stat(marks.crop(box)).mean[0] > 36 for box in boxes):
                continue
            lines.append(((line[0][0] + line[-1][0]) / 2, left[1] * STEP, right[2] * STEP, right[0] - left[0]))
    whole = []
    for y, left, right, fall in sorted(lines, key=lambda one: one[1]):
        # A faint line is lost here and there, and one that is not level comes in steps. It is one line for all that.
        before = next((n for n, one in enumerate(whole) if abs(one[0] + one[3] / 2 - y + fall / 2) <= 9 and left - one[2] <= 5 * STEP and right > one[2] - STEP), None)
        if before is None:
            whole.append((y, left, right, fall))
        else:
            first, start, end, _ = whole[before]
            top, bottom = first - whole[before][3] / 2, y + fall / 2
            whole[before] = ((top + bottom) / 2, start, max(right, end), bottom - top)
    return sorted(whole)


def ruled(image):
    """(tables as (columns, rows) of their lines, the picture without the lines)."""
    across = straight(image)
    longest = max(across, key=lambda line: line[2] - line[1], default=None)
    if longest and abs(longest[3]) >= 3 and longest[2] - longest[1] > 400:
        # The page lies a little askew.
        image = image.rotate(math.degrees(math.atan2(longest[3], longest[2] - longest[1])), fillcolor=255, resample=Image.BICUBIC)
        across = straight(image)
    turned = image.transpose(Image.Transpose.TRANSPOSE)
    down = straight(turned)
    if not across or not down:
        return [], image
    tables = []
    for y, left, right, _ in sorted(across):
        crossing = [n for n, (x, top, bottom, _) in enumerate(down) if left - STEP <= x <= right + STEP and top - STEP <= y <= bottom + STEP]
        if len(crossing) < 2:
            continue
        table = next((t for t in tables if set(t[0]) & set(crossing)), None)
        if table is None:
            tables.append([list(crossing), [y]])
        else:
            table[0] = list(dict.fromkeys(table[0] + crossing))
            table[1].append(y)
    for at in range(len(tables) - 1, 0, -1):
        # Halves of one table, side by side: their lines stand at the same height.
        same = next((other for other in tables[:at] if sum(any(abs(y - z) <= 6 for z in other[1]) for y in tables[at][1]) >= .7 * max(len(tables[at][1]), len(other[1]))), None)
        if same:
            same[0], same[1] = list(dict.fromkeys(same[0] + tables[at][0])), same[1] + tables[at][1]
            del tables[at]
    draw = ImageDraw.Draw(image)
    apart = lambda places: [p for i, p in enumerate(places) if not i or p - places[i - 1] > 8]
    out = []
    for columns, rows in tables:
        columns, rows = apart(sorted(down[n][0] for n in columns)), apart(sorted(rows))
        if len(columns) >= 2 and len(rows) >= 2:
            out.append((columns, rows))
            for top, bottom in zip(rows, rows[1:]):
                for left, right in zip(columns, columns[1:]):
                    # White letters in a dark header.
                    box = (int(left) + 4, int(top) + 4, int(right) - 3, int(bottom) - 3)
                    if box[2] - box[0] > 10 and box[3] - box[1] > 10:
                        cell = image.crop(box)
                        if ImageStat.Stat(cell).mean[0] < 130:
                            image.paste(ImageOps.invert(cell), box)
    for y, left, right, fall in across:
        draw.rectangle((left - STEP, y - 3 - abs(fall) / 2, right + STEP, y + 3 + abs(fall) / 2), fill=255)
    for x, top, bottom, fall in down:
        draw.rectangle((x - 3 - abs(fall) / 2, top - STEP, x + 3 + abs(fall) / 2, bottom + STEP), fill=255)
    return out, image


def page(data):
    """What a picture of a page holds, from top to bottom: [('line', text, is there space above, how large it is printed) or ('table', rows, False, 0)]."""
    image = opened(data) if available() else None
    if image is None:
        return []
    tables, image = ruled(image)
    lines = {}
    for row in recognise(image, 'tsv').splitlines()[1:]:
        cells = row.split('\t')
        if len(cells) >= 12 and cells[0] == '5' and cells[11].strip():
            left, top, wide, high = map(int, cells[6:10])
            lines.setdefault(tuple(cells[2:5]), []).append((left, top, wide, high, cells[11].strip()))
    out, held, again = [], {}, 0
    for words in lines.values():
        rest = []
        for left, top, wide, high, word in words:
            x, y = left + wide / 2, top + high / 2
            inside = next((n for n, (columns, rows) in enumerate(tables) if columns[0] <= x <= columns[-1] and rows[0] <= y <= rows[-1]), None)
            if inside is None:
                rest.append((left, top, wide, high, word))
                continue
            columns, rows = tables[inside]
            if inside not in held:
                held[inside] = {}
                out.append((rows[0], 'table', inside))
            place = sum(y >= r for r in rows) - 1, sum(x >= c for c in columns) - 1
            held[inside].setdefault(place, []).append((top + high / 2, left, high, word))
        if rest:
            text, end = '', None
            for left, top, wide, high, word in sorted(rest):
                text += ('' if end is None else '    ' if left - end > 1.8 * max(high, 12) else ' ') + word
                end = left + wide
            if again < AGAIN and _SAMPLE_LINE.match(text) and not sound(text):
                again += 1
                text = second_look(image, (min(one[0] for one in rest), min(one[1] for one in rest), max(one[0] + one[2] for one in rest), max(one[1] + one[3] for one in rest)), text)
            # Letters are as high as they are large only from the line to the top of a capital, so words with a tail below it say nothing.
            tall = sorted(high for _, _, _, high, word in rest if re.fullmatch(r'[A-Za-z0-9.:-]+', word) and re.search(r'[A-Zbdfhklt0-9]', word) and not re.search(r'[gjpqyQJ]', word))
            out.append((min(one[1] for one in rest), 'line', (text, max(one[1] + one[3] for one in rest), tall[len(tall) // 2] if tall else 0)))

    def cell(words):
        """The words of a cell, line by line."""
        rows = []
        for y, left, high, word in sorted(words):
            if rows and y - rows[-1][0] < .6 * max(high, 12):
                rows[-1][1].append((left, word))
            else:
                rows.append((y, [(left, word)]))
        return '\n'.join(' '.join(word for _, word in sorted(row)) for _, row in rows)
    found, ended, usual = [], None, sorted(value[1] - top for top, kind, value in out if kind == 'line') or [20]
    for top, kind, value in sorted(out, key=lambda one: one[0]):
        if kind == 'line':
            # An empty line, or more space than between two lines of a paragraph.
            for part in value[0].split('\n'):
                found.append(('line', part, ended is None or top - ended > .9 * usual[len(usual) // 2], value[2]))
                ended = value[1]
            ended = value[1]
            continue
        columns, rows = tables[value]
        ended = rows[-1]
        found.append(('table', [row for row in ([cell(held[value].get((r, c), [])) for c in range(len(columns) - 1)] for r in range(len(rows) - 1)) if any(row)], False, 0))
    return found
