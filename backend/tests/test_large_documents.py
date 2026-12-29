"""Manuals of a hundred pages and more: every API of them is found, by several helpers at once and in the background."""
import json
import threading
import time
import uuid

import pytest
from sqlalchemy import update

from app.core.auth import get_current_user
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import onboarding, readings, uploads
from app.transformations import document_pages, document_reader, document_shared, ocr, value_meanings
from app.transformations.document_parser import parse_document
from app.transformations.document_sections import DUTY, role_of
from partner_contracts import Printer
from test_generation_acceptance import client  # noqa: F401
from test_uploads import API, b64, cut, db, read, send  # noqa: F401

DUTIES = ('The acquirer reviews every month the result of the daily reconciliation. The support desk must inform\nthe other party about the response times that are stated in this manual, and attaches the error\n'
          'code, the request and the response. Each party keeps all records of payments for ten years.')
NAMES = ['Meter Enquiry', 'Pay Bill', 'Buy Token', 'Payment Status', 'Find Member', 'Pay Fees']


def row(page, cells, places=(60, 200, 290), size=9):
    top = page.at['left']
    for x, value in zip(places, cells):
        page.at['left'] = top
        page.write(x, value, size)
        page.at['left'] = min(page.at['left'], top - 17)


def rule(page, above=0, cells=((60, 200), (200, 290), (290, 540))):
    """A line below a row, in pieces as web pages print them."""
    y = page.at['left'] + 11 - above
    for left, right in cells:
        page.pages[-1].append(b'%d %d %d 1 re f' % (left, y, right - left))


def manual(apis=24, codes='state'):
    """[(name, code field)], and a manual with contents, a chapter of duties before every API, tables without lines at the side, and a header and a footer on each page."""
    page, wanted = Printer(), []
    titles = [f'7.{i} {NAMES[i % len(NAMES)]} {"ABCDEFGHIJKLMNOPQRSTUVWXYZ"[i]}{i:02}' for i in range(1, apis + 1)]
    page.new_page()
    page.write(60, 'Interfaces', 20, 'bold')
    for title in titles:
        page.write(60, title, 10)
    for number, title in enumerate(titles, 1):
        page.new_page()
        page.write(60, title, 15, 'bold')
        page.write(60, DUTIES, 10)
        page.write(60, 'Takes a request of the wallet of a customer.', 10)
        page.write(60, f'POST https://api.example.com/v{number}/run', 10)
        page.write(60, 'Request:', 10, 'bold')
        page.write(60, json.dumps({'reference': f'R{number}', 'amount': 100}, indent=2), 8, 'code')
        page.write(60, 'Response parameters:', 10, 'bold')
        page.at['left'] -= 6
        for cells in (('Field', 'Type', 'Description'), (codes, 'String', 'What became of it'), ('note', 'String', 'Text')):
            row(page, cells)
            rule(page)
        page.at['left'] -= 6
        for at, cells in enumerate(((codes, 'Meaning'), ('BOOKED', 'The payment is on the account'), ('IN_LINE', 'It waits for the night run'), ('THROWN_BACK', 'It was refused'))):
            row(page, cells, (60, 200))
            rule(page, cells=((60, 200), (200, 540)))
        page.write(60, 'Response:', 10, 'bold')
        page.write(60, json.dumps({codes: 'BOOKED', 'note': 'Fine'}, indent=2), 8, 'code')
        wanted.append(title.split(' ', 1)[1])
    for number, _ in enumerate(page.pages, 1):
        page.pages[number - 1].append(b'BT /text 8 Tf 60 815 Td (Example Switch - Integration Manual) Tj ET BT /text 8 Tf 280 25 Td (Page %d of %d) Tj ET' % (number, len(page.pages)))
    return wanted, page.bytes()


@pytest.fixture(scope='module')
def book():
    return manual()


# ---------------------------------------------------------------- what is in it

def test_every_api_of_a_long_manual_is_read(book):
    names, data = book
    found = parse_document('manual.pdf', data)
    document_shared.meanings(found['operations'], [])
    assert [item['name'] for item in found['operations']] == names
    for number, item in enumerate(found['operations'], 1):
        assert (item['method'], item['url']) == ('POST', f'https://api.example.com/v{number}/run')
        assert item['request']['payload'] == {'reference': f'R{number}', 'amount': 100} and set(item['response']['payload']) == {'state', 'note'}
        [state] = [f for f in item['response']['fields'] if f['name'] == 'state']
        assert [(one['value'], one['means']) for one in state['values']] == [('BOOKED', 'The payment is on the account'), ('IN_LINE', 'It waits for the night run'), ('THROWN_BACK', 'It was refused')]


def test_samples_in_an_annex_belong_to_their_api():
    found = parse_document('manual.md', b'''# 10 Interfaces
## 10.4 Send Payments Toucan
Pays bills in one message.
POST https://api.example.com/batch

| Field | Description |
|---|---|
| batchRef | Unique reference of the batch |
| payments[].bill | Bill number |

## 10.5 Pay Ride Impala
Pays a taxi ride.
POST https://api.example.com/ride

| Name | Description |
|---|---|
| ride | Number of the ride |

If the ride cannot be paid you get no receipt but {"problem": "Ride was cancelled"} instead.

# Annex D Sample messages
## D.4 Send Payments Toucan
Request:

{"batchRef": "B", "payments": [{"bill": "1"}]}

Response:

{"batchRef": "B", "outcome": "OK"}

## D.5 Pay Ride Impala
Request:

{"ride": "R1"}

Response:

{"receipt": "IR-1"}
''')['operations']
    assert [(o['name'], o['request']['payload'], o['response']['payload']) for o in found] == [
        ('Send Payments Toucan', {'batchRef': 'B', 'payments': [{'bill': '1'}]}, {'batchRef': 'B', 'outcome': 'OK'}), ('Pay Ride Impala', {'ride': 'R1'}, {'receipt': 'IR-1'})]
    assert found[1]['errorResponse']['payload'] == {'problem': 'Ride was cancelled'}


def test_a_description_goes_on_in_the_next_line():
    [item] = parse_document('manual.md', b'''# Pay Bill Quartz
POST https://api.example.com/pay

Fields of the request:

- billNumber (string, mandatory): number of the bill

{"billNumber": "B-1"}

Fields of the response:

- rc (integer): 1000 to 1999 the payment was posted, 2000 to 2999 it is being processed,
3000 and above it was refused
- rcText (string): text for the operator

{"rc": 1000, "rcText": "Posted"}
''')['operations']
    document_shared.meanings([item], [])
    assert item['errorResponse'] is None and item['response']['payload'] == {'rc': 1000, 'rcText': 'Posted'}
    [rc] = [f for f in item['response']['fields'] if f['name'] == 'rc']
    assert [(one['from'], one['means']) for one in rc['values']] == [(1000, 'the payment was posted'), (2000, 'being processed'), (3000, 'it was refused')]


@pytest.mark.parametrize('line', ['The settlement bank monitors around the clock the result of the daily reconciliation', 'Each party shall keep the request and the response', 'The support desk must inform the other party about the response times'])
def test_the_duties_of_somebody_are_no_label(line):
    assert DUTY.match(line) and role_of(line) is None


def test_the_next_sentence_is_not_about_the_last_value():
    said = value_meanings.values_in('phase: 10 = received, 40 = paid out, 90 = returned to sender The support desk answers in writing within a day', 40)
    assert [one['means'] for one in said] == ['received', 'paid out', 'returned to sender']


# ---------------------------------------------------------------- several helpers

@pytest.fixture
def few(monkeypatch):
    monkeypatch.setattr(document_pages, 'FEW', 4)
    monkeypatch.setenv('DOCUMENT_WORKERS', '2')


def test_helpers_read_the_same_as_one(book, few, monkeypatch):
    steps = []
    with document_pages.reading(lambda page, pages: steps.append((page, pages)), 60):
        together = document_reader.read_pdf(book[1])
    monkeypatch.setenv('DOCUMENT_WORKERS', '0')
    assert together == document_reader.read_pdf(book[1])
    pages = steps[0][1]
    assert steps == [(page, pages) for page in range(pages + 1)]


def test_a_page_that_stops_its_helper_costs_only_that_page(book, few, monkeypatch, tmp_path):
    """The helper is ended from outside while it reads page 6, twice. All other pages are there, and the page is named."""
    (tmp_path / 'sitecustomize.py').write_text('import os\nfrom app.transformations import document_reader as d\nreal = d.read_page\n'
                                               'd.read_page = lambda page, number, pictures: os._exit(9) if number == 6 else real(page, number, pictures)\n')
    monkeypatch.syspath_prepend(str(tmp_path))
    pages, cut_off, damaged = document_pages.of(book[1])
    assert damaged == [6] and not cut_off and [page.number for page in pages] == [n for n in range(1, len(pages) + 2) if n != 6]
    assert [b.text for b in document_reader.read_pdf(book[1]) if b.kind == 'note'] == ['Page 6 could not be read. Check whether an API is missing.']


def test_without_helpers_it_is_read_here(book, few, monkeypatch):
    monkeypatch.setattr(document_pages.sys, 'executable', '/nowhere/python')
    assert len(document_pages.of(book[1])[0]) >= 25


def test_a_small_server_starts_fewer_helpers(monkeypatch):
    monkeypatch.setenv('DOCUMENT_WORKERS', 'auto')
    monkeypatch.setattr(document_pages, 'processors', lambda: 4)
    for free, count in ((None, 4), (document_pages.MEMORY * 2, 2), (10_000_000, 0)):
        monkeypatch.setattr(document_pages, 'free_memory', lambda free=free: free)
        assert document_pages.helpers(200) == count
    assert document_pages.helpers(5) == 0


# ---------------------------------------------------------------- in the background

def finished(client, job, seconds=30):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        answer = client.get(API + f'documents/jobs/{job}')
        if answer.status_code != 200 or 'operations' in answer.json()['data']:
            return answer
        assert answer.json()['data']['state'] in ('waiting', 'reading', 'sorting')
        time.sleep(.05)
    raise AssertionError('It is still being read.')


def test_a_small_document_is_answered_at_once(client, book):
    answer = read(client, 'manual.md', content=b64(b'# Pay Bill\nPOST https://api.example.com/pay\n\n{"bill": "1"}\n'), background=True)
    assert [one['name'] for one in answer.json()['data']['operations']] == ['Pay Bill']


def test_a_large_one_is_answered_with_a_job(client, db, book, monkeypatch):
    monkeypatch.setattr(readings, 'AT_ONCE', 0)
    upload = send(client, cut(book[1]))
    first = read(client, 'manual.pdf', upload=upload, parts=3, background=True).json()['data']
    assert first['job'] == upload and first['state'] in ('waiting', 'reading')
    answer = finished(client, first['job'])
    assert [one['name'] for one in answer.json()['data']['operations']] == book[0]
    db.expire_all()
    # The file is gone, and the answer stays for as long as a page may need to ask for it again.
    assert [row.knowledge_type for row in db.query(Item).filter(Item.source == 'upload')] == [readings.KIND]
    db.execute(update(Item).where(Item.knowledge_type == readings.KIND).values(updated_at=readings._now() - 2 * readings.KEPT))
    assert readings.expire(db) == 1 and client.get(API + f'documents/jobs/{upload}').status_code == 410


def test_asking_twice_reads_it_once(client, monkeypatch):
    monkeypatch.setattr(readings, 'AT_ONCE', 0)
    go, seen = threading.Event(), []
    monkeypatch.setattr(onboarding, 'parse_document', lambda name, data: (seen.append(name), go.wait(20))[1] and {'operations': [], 'warnings': [], 'text': '', 'partner': ''})
    upload = send(client, cut(b'x' * 100))
    answers = [read(client, 'one.pdf', upload=upload, parts=3, background=True).json()['data']['job'] for _ in range(2)]
    assert answers == [upload, upload]
    go.set()
    finished(client, upload)
    assert len(seen) == 1 and not readings.running


def test_asking_twice_reads_it_once_when_the_database_is_busy(client, monkeypatch):
    monkeypatch.setattr(readings, 'AT_ONCE', 0)
    go, seen, note = threading.Event(), [], readings.Job.note
    monkeypatch.setattr(readings.Job, 'note', lambda *a, **k: None)
    monkeypatch.setattr(onboarding, 'parse_document', lambda name, data: (seen.append(name), go.wait(20))[1] and {'operations': [], 'warnings': [], 'text': '', 'partner': ''})
    upload = send(client, cut(b'x' * 100))
    assert [read(client, 'one.pdf', upload=upload, parts=3, background=True).json()['data']['job'] for _ in range(2)] == [upload, upload]
    monkeypatch.setattr(readings.Job, 'note', note)
    go.set()
    finished(client, upload)
    assert len(seen) == 1


def test_what_is_wrong_with_a_document_is_said_either_way(client, monkeypatch):
    for wait in (4, 0):
        monkeypatch.setattr(readings, 'AT_ONCE', wait)
        answer = read(client, 'one.pdf', content=b64(b'\x00\x01 nothing' * 9), background=True)
        if answer.status_code == 200:
            answer = finished(client, answer.json()['data']['job'])
        assert answer.status_code == 422 and 'document' in answer.text.lower()
    assert read(client, 'one.pdf', upload=uuid.uuid4().hex, parts=2, background=True).status_code == 409


def test_a_job_whose_server_is_gone_says_so(client, db, monkeypatch):
    monkeypatch.setattr(readings, 'AT_ONCE', 0)
    go = threading.Event()
    monkeypatch.setattr(onboarding, 'parse_document', lambda *_: go.wait(20) and {'operations': [], 'warnings': [], 'text': '', 'partner': ''})
    job = read(client, 'one.pdf', content=b64(b'x'), background=True).json()['data']['job']
    db.execute(update(Item).where(Item.knowledge_type == readings.KIND).values(updated_at=readings._now() - uploads.LIFETIME / 20))
    db.commit()
    answer = client.get(API + f'documents/jobs/{job}')
    assert answer.status_code == 410 and 'restarted' in answer.text
    go.set()


def test_nobody_else_gets_the_answer(client, monkeypatch):
    monkeypatch.setattr(readings, 'AT_ONCE', 0)
    monkeypatch.setattr(onboarding, 'parse_document', lambda *a: (time.sleep(.3), parse_document(*a))[1])
    job = read(client, 'manual.md', content=b64(b'# Pay Bill\nPOST https://api.example.com/pay\n\n{"bill": "1"}\n'), background=True).json()['data']['job']
    assert finished(client, job).status_code == 200
    app = client.app.state.integration_api
    me = app.dependency_overrides[get_current_user]()
    other = type(me)(**{column.name: getattr(me, column.name) for column in me.__table__.columns if column.name != 'id'}, id=me.id + 77) if hasattr(me, '__table__') else type(me)(**{**vars(me), 'id': me.id + 77})
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: other)
    assert client.get(API + f'documents/jobs/{job}').status_code == 410


def test_only_so_many_at_a_time(client, monkeypatch):
    monkeypatch.setattr(readings, 'places', threading.BoundedSemaphore(1))
    readings.places.acquire()
    assert read(client, 'one.pdf', content=b64(b'x'), background=True).status_code == 429


# ---------------------------------------------------------------- scanned pages

def test_the_lines_that_every_scanned_page_has_are_left_out():
    line = lambda text, gap=False, size=20: ('line', text, gap, size)
    scans = [(n, [line('Example Switch - Manual', True), line(f'7.{n} Pay Bill', True, 27), line('It pays a bill, and says whether that has worked for the customer.'), line(f'He asked for it with the reference R{"abcde"[n - 1] * 6}.', True), line(f'Page {n} of 9', True)]) for n in range(1, 6)]
    found = document_reader.scanned_lines(scans)
    assert [[one[:2] for one in some] for some in found.values()] == [
        [('heading', f'7.{n} Pay Bill'), ('line', 'It pays a bill, and says whether that has worked for the customer.'), ('line', f'He asked for it with the reference R{"abcde"[n - 1] * 6}.')] for n in range(1, 6)]
    assert {some[0][3] for some in found.values()} == {2}


@pytest.mark.parametrize('read_as, meant', [
    ('*accountType": "S",', '"accountType": "S",'), ('"final"? {', '"final": {'), ('"RES": O,', '"RES": 0,'), ('}.', '}'), ('} \'', '}'),
    ('POST hittps://api.example.com/pay', 'POST https://api.example.com/pay'), ('hitps://api.example.com', 'https://api.example.com')])
def test_what_ocr_breaks_is_put_right(read_as, meant):
    from app.transformations.document_payloads import ocr_repair
    assert ocr_repair(read_as, alone=False) == meant


def test_thin_grey_lines_of_a_page_that_lies_askew_are_a_table():
    from PIL import Image, ImageDraw
    image = Image.new('L', (2400, 1200), 255)
    draw = ImageDraw.Draw(image)
    for y in range(200, 801, 100):
        draw.line((200, y, 2200, y - 14), fill=170, width=2)
    for x in (200, 900, 2200):
        draw.line((x, 200 - (x - 200) * 14 / 2000, x + 4, 800 - (x - 200) * 14 / 2000), fill=170, width=2)
    tables, _ = ocr.ruled(image)
    assert [(len(columns), len(rows)) for columns, rows in tables] == [(3, 7)]
