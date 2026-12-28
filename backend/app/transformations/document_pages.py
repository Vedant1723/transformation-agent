"""The pages of a PDF, read by several processes at once when there are many of them.

A page takes a tenth of a second, and a scanned one some seconds. A manual of 200 pages keeps one processor busy for 20 seconds, in which
everybody else who uses the server would have to wait. So long documents are read by helpers of their own: programs that get the
document over a pipe, answer page by page, and end with it. Nothing is written to a disk.

A page that a helper cannot read, or that it is stuck in, costs that page and not the document. Without helpers (DOCUMENT_WORKERS=0, or
where they cannot be started) the pages are read right here, one after the other, as short documents always are.
"""
import contextlib
import os
import pickle
import queue
import struct
import subprocess
import sys
import threading
import time
from contextvars import ContextVar
from pathlib import Path

from app.transformations import ocr

FEW = 16                 # Pages that are read right here: starting a helper takes most of a second.
AT_ONCE = 5              # Pages that a helper gets in one go.
STUCK = 90               # Seconds that a page may take, with what OCR has to do.
MOST_HELPERS = 6
MEMORY = 260_000_000     # Bytes that a helper may need, next to the document.


class Reading:
    """How a document is read: told(page, pages) hears how far it is, and seconds is the time for it."""

    def __init__(self, told=None, seconds=None):
        self.told, self.seconds = told, seconds


READING = ContextVar('reading', default=None)


@contextlib.contextmanager
def reading(told=None, seconds=None):
    """While somebody waits for the answer there are only some seconds. In the background there is all the time that a document needs."""
    token = READING.set(Reading(told, seconds))
    try:
        yield
    finally:
        READING.reset(token)


# ---------------------------------------------------------------- what the server has

def _number(path):
    try:
        text = Path(path).read_text().split()
        return [None if one == 'max' else int(one) for one in text]
    except (OSError, ValueError):
        return []


def processors():
    """How many processors this server may use. In a container that is less than the machine has."""
    count = len(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else os.cpu_count() or 1
    limit = _number('/sys/fs/cgroup/cpu.max') or [*_number('/sys/fs/cgroup/cpu/cpu.cfs_quota_us'), *_number('/sys/fs/cgroup/cpu/cpu.cfs_period_us')]
    if len(limit) == 2 and limit[0] and limit[0] > 0 and limit[1]:
        count = min(count, max(1, round(limit[0] / limit[1])))
    return count


def free_memory():
    """Bytes that this container may still take, or None when nothing says so."""
    for most, used in (('/sys/fs/cgroup/memory.max', '/sys/fs/cgroup/memory.current'), ('/sys/fs/cgroup/memory/memory.limit_in_bytes', '/sys/fs/cgroup/memory/memory.usage_in_bytes')):
        limit, now = _number(most), _number(used)
        if limit and now and limit[0] and limit[0] < 1 << 50:
            return limit[0] - now[0]
    return None


def helpers(pages, size=0):
    """How many helpers read a document of so many pages and bytes. 0: it is read right here."""
    said = os.getenv('DOCUMENT_WORKERS', 'auto').strip().lower()
    if said.isdigit():
        most = min(int(said), 16)
    else:
        most, room = min(processors(), MOST_HELPERS), free_memory()
        if room is not None:
            most = min(most, int(room // (MEMORY + 2 * size)))
    return 0 if pages <= FEW and not (pages > 3 and size > 150_000 * pages) else min(most, -(-pages // 3))


# ---------------------------------------------------------------- the pipe between them

def _send(stream, value):
    data = pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)
    stream.write(struct.pack('>Q', len(data)))
    stream.write(data)
    stream.flush()


def _receive(stream):
    head = stream.read(8)
    if len(head) < 8:
        raise EOFError
    size, = struct.unpack('>Q', head)
    data = stream.read(size)
    if len(data) < size:
        raise EOFError
    return pickle.loads(data)  # noqa: S301 - from our own helper, or from the server that started this one.


def help_out():
    """What a helper does: gets the document, then the numbers of pages, and answers each with the page."""
    source, answers = sys.stdin.buffer, os.fdopen(os.dup(1), 'wb')
    os.dup2(2, 1)  # What a library prints must not land between the answers.
    from app.transformations import document_reader
    try:
        data, seconds = _receive(source)
        document, _ = document_reader.open_pdf(data)
        pictures = ocr.Allowance(seconds)
        while True:
            for number in _receive(source):
                try:
                    _send(answers, (number, document_reader.read_page(document.pages[number - 1], number, pictures)))
                except (OSError, EOFError):
                    return
                except Exception as exc:  # Whatever is wrong with one page: the others are still wanted.
                    _send(answers, (number, type(exc).__name__))
    except (EOFError, OSError):
        return


class Helper:
    """One of these programs, with the thread that listens to it."""

    def __init__(self, data, seconds, heard):
        keep = {name: os.environ[name] for name in ('PATH', 'LANG', 'LC_ALL', 'SYSTEMROOT', 'TEMP', 'TMP', 'TMPDIR', 'HOME', 'LD_LIBRARY_PATH', 'TESSDATA_PREFIX', 'DOCUMENT_OCR', 'MALLOC_ARENA_MAX') if name in os.environ}
        self.program = subprocess.Popen([sys.executable, '-c', 'from app.transformations.document_pages import help_out; help_out()'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        cwd=Path(__file__).resolve().parents[2], env={**keep, 'PYTHONPATH': os.pathsep.join(one for one in sys.path if one), 'LOG_LEVEL': 'CRITICAL', 'OMP_THREAD_LIMIT': '1'})
        self.waiting, self.since, self.heard = [], time.monotonic(), heard
        threading.Thread(target=self._listen, args=((data, seconds),), daemon=True).start()

    def _listen(self, start):
        try:
            _send(self.program.stdin, start)
            self.heard.put((self, 'ready', None))
            while True:
                self.heard.put((self, *_receive(self.program.stdout)))
        except (EOFError, OSError, ValueError, pickle.UnpicklingError):
            self.heard.put((self, 'gone', None))

    def ask(self, numbers):
        self.waiting, self.since = list(numbers), time.monotonic()
        try:
            _send(self.program.stdin, self.waiting)
        except (OSError, ValueError):
            pass  # It is gone, which its thread says too.

    def end(self):
        self.program.kill()
        self.program.wait()
        for stream in (self.program.stdin, self.program.stdout):
            with contextlib.suppress(OSError, ValueError):
                stream.close()


def _together(data, total, count, seconds, until, told):
    """{number: page, or None for one that cannot be read} from several helpers. Raises OSError when there is no way to start one."""
    heard, found, alone = queue.Queue(), {}, []
    left, at_work, died = list(range(1, total + 1)), [], 0
    try:
        at_work = [Helper(data, seconds, heard) for _ in range(count)]
        while at_work and len(found) < total:
            try:
                helper, what, page = heard.get(timeout=1)
            except queue.Empty:
                helper = None
            now = time.monotonic()
            for one in at_work:
                if one is not helper and one.waiting and now - one.since > STUCK:
                    one.program.kill()  # Its thread says that it is gone.
            if helper is None or helper not in at_work:
                if now > until:
                    break
                continue
            if what == 'gone':
                at_work.remove(helper)
                helper.end()
                died += 1
                if helper.waiting:
                    # The page that it was at gets one more try, alone. The others go on as before.
                    first, *others = helper.waiting
                    if first in alone:
                        found[first] = None
                    else:
                        alone.append(first)
                        left.insert(0, first)
                    left[:0] = others
                if died > 12 or not found and died >= 2 * count:
                    raise OSError('The helpers do not start.')
                if left or any(one.waiting for one in at_work):
                    at_work.append(Helper(data, seconds, heard))
                continue
            if what != 'ready':
                helper.waiting, helper.since = [one for one in helper.waiting if one != what], now
                found[what] = page if not isinstance(page, str) else None
                if told:
                    told(len(found), total)
            if not helper.waiting:
                if now > until:
                    break
                numbers = [left.pop(0) for _ in range(1 if left and left[0] in alone else min(AT_ONCE, max(1, len(left) // count)) if left else 0)]
                if numbers:
                    helper.ask(numbers)
                else:
                    at_work.remove(helper)
                    helper.end()
        return found
    finally:
        for helper in at_work:
            helper.end()


def _here(data, total, seconds, until, told):
    """The same without helpers."""
    from app.transformations import document_reader
    document, _ = document_reader.open_pdf(data)
    found, pictures = {}, ocr.Allowance(seconds)
    with document:
        for number, page in enumerate(document.pages[:total], 1):
            if number > 1 and time.monotonic() > until:
                break
            try:
                found[number] = document_reader.read_page(page, number, pictures)
            except Exception:
                if total == 1:
                    raise
                found[number] = None
            if told:
                told(number, total)
    return found


def of(data):
    """(the pages in their order, what was left out or '', the numbers of pages that cannot be read)."""
    from app.transformations import document_reader
    how = READING.get() or Reading()
    seconds = how.seconds or document_reader.MAX_SECONDS
    until, started = time.monotonic() + seconds, how.told
    document, every = document_reader.open_pdf(data)
    document.close()
    total = min(every, document_reader.MAX_PAGES)
    count, found = helpers(total, len(data)), None
    if started:
        started(0, total)
    if count:
        try:
            found = _together(data, total, count, how.seconds, until, how.told)
        except OSError:
            found = None
    if found is None:
        found = _here(data, total, how.seconds, until, how.told)
    last = next((number - 1 for number in range(1, total + 1) if number not in found), total)
    pages = [found[number] for number in range(1, last + 1) if found[number] is not None]
    if last and not pages:
        raise ValueError('This PDF is damaged. Save it again, or upload the original Word or Excel file.')
    cut = f'Only the first {last} of {every} pages were read. Upload the pages that describe the other APIs on their own.' if last < every else ''
    return pages, cut, [number for number in range(1, last + 1) if found[number] is None]
