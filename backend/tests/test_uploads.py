"""How documents arrive: whole, gzipped or in parts, and that nothing of them is left behind, mixed up or logged."""
import base64
import gzip
import json
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from app.core.auth import get_current_user
from app.database.session import get_db
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.schemas.onboarding import MAX_PARTS
from app.services import onboarding, uploads
from test_generation_acceptance import client  # noqa: F401

API = '/transformation-agent/api/v2/transformations/'
PDF = (Path(__file__).resolve().parents[2] / 'sample-data' / 'partner-documents' / 'kilima-power.pdf').read_bytes()
APIS = ['Bill Enquiry', 'Bill Payment']
b64 = lambda data: base64.b64encode(data).decode()


def cut(data, parts=3):
    size = -(-len(data) // parts)
    return [data[i:i + size] for i in range(0, len(data), size)]


def send(client, pieces, upload=None, order=None):
    upload = upload or uuid.uuid4().hex
    for index in order or range(len(pieces)):
        answer = client.post(API + 'documents/parts', json={'upload': upload, 'index': index, 'content': b64(pieces[index])})
        assert answer.status_code == 200 and answer.json()['data']['size'] == len(pieces[index]), answer.text
    return upload


def read(client, name='kilima-power.pdf', **body):
    return client.post(API + 'documents', json={'filename': name, **body})


def names(answer):
    assert answer.status_code == 200, answer.text
    return [o['name'] for o in answer.json()['data']['operations']]


@pytest.fixture
def db(client):
    return client.app.state.integration_api.dependency_overrides[get_db]()


def kept(db):
    db.expire_all()
    return [row.key for row in db.query(Item).filter(Item.knowledge_type == uploads.KIND).order_by(Item.key)]


def test_parts_are_joined_in_any_order_and_not_kept(client, db):
    pieces = cut(PDF)
    upload = send(client, pieces, order=[2, 0, 1])
    assert len(kept(db)) == 3
    assert names(read(client, upload=upload, parts=3, size=len(PDF))) == APIS
    assert kept(db) == []


def test_what_did_not_arrive_is_reported_and_never_read_as_a_shorter_file(client, db):
    pieces = cut(PDF)
    upload = send(client, pieces, order=[0, 2])
    lost = read(client, upload=upload, parts=3, size=len(PDF))
    # 409, so that the page knows to send the document again.
    assert lost.status_code == 409 and 'did not arrive' in lost.json()['data']['detail'] and kept(db) == []
    short = send(client, [pieces[0], pieces[1], pieces[2][:-10]])
    assert read(client, upload=short, parts=3, size=len(PDF)).status_code == 409


def test_a_part_sent_twice_counts_once(client, db):
    pieces = cut(PDF)
    upload = send(client, [b'broken half', pieces[1], pieces[2]])
    send(client, pieces, upload, order=[0])
    assert len(kept(db)) == 3
    # Two instances can save the same part at the same moment; the later one counts and both are deleted.
    user = client.app.state.integration_api.dependency_overrides[get_current_user]()
    db.add(Item(knowledge_type=uploads.KIND, key=f'{upload}:1', value={'content': b64(pieces[1])}, confidence=0, scope='USER', user_id=user.id, source='upload', metadata_json={}))
    db.commit()
    assert names(read(client, upload=upload, parts=3, size=len(PDF))) == APIS and kept(db) == []


def test_two_people_behind_one_ingress_identity_do_not_mix(client, db):
    other = b'# Other\n## Pay Bill\nPosts a bill payment.\nSample request\n{"amount": 1, "ref": "2"}\n'
    mine, theirs = uuid.uuid4().hex, uuid.uuid4().hex
    for index in range(3):  # Sent at the same time, part by part.
        send(client, cut(PDF), mine, order=[index])
        send(client, cut(other), theirs, order=[index])
    assert names(read(client, 'other.md', upload=theirs, parts=3, size=len(other))) == ['Pay Bill']
    assert len(kept(db)) == 3  # Reading theirs leaves mine alone.
    assert names(read(client, upload=mine, parts=3, size=len(PDF))) == APIS


def test_a_contract_zipped_and_in_parts(client):
    spec = {'openapi': '3.0.1', 'info': {'title': 'K', 'version': '1', 'description': 'meter token payment ' * 60_000}, 'paths': {'/enquiry': {'post': {
        'summary': 'Bill Enquiry', 'description': 'Validates the meter number.', 'requestBody': {'content': {'application/json': {'example': {'meterNo': '1'}}}}}}}}
    packed = gzip.compress(json.dumps(spec).encode())
    assert names(read(client, 'contract.json', content=b64(packed), encoding='gzip')) == ['Bill Enquiry']
    upload = send(client, cut(packed))
    assert names(read(client, 'contract.json', upload=upload, parts=3, size=len(packed), encoding='gzip')) == ['Bill Enquiry']


def test_there_is_one_limit_however_it_is_sent(client, monkeypatch):
    sizes = []
    monkeypatch.setattr(onboarding, 'parse_document', lambda name, data: sizes.append(len(data)) or {'operations': [], 'warnings': [], 'text': ''})
    whole = b' ' * uploads.MAX_DOCUMENT
    piece = lambda data: [data[i:i + 700_000] for i in range(0, len(data), 700_000)]
    for data in (whole, whole + b' '):
        fits = len(data) == uploads.MAX_DOCUMENT
        for answer in (read(client, content=b64(gzip.compress(data)), encoding='gzip'), read(client, content=b64(data)),
                       read(client, upload=send(client, piece(data)), parts=len(piece(data)))):
            assert answer.status_code == (200 if fits else 422) and (fits or f'larger than {uploads.MAX_MB} MB' in answer.text), answer.text[:200]
    assert sizes == [uploads.MAX_DOCUMENT] * 3
    # A small file that unzips to something huge is stopped early.
    assert f'larger than {uploads.MAX_MB} MB' in read(client, content=b64(gzip.compress(b' ' * (uploads.MAX_DOCUMENT + 20_000_000))), encoding='gzip').text


@pytest.mark.parametrize('body, says', [
    ({'content': b64(b'not gzip'), 'encoding': 'gzip'}, 'did not arrive intact'),
    ({'content': b64(gzip.compress(PDF)[:-200]), 'encoding': 'gzip'}, 'did not arrive intact'),
    ({'content': 'not base64!'}, 'did not arrive intact'),
    ({}, 'Send the file as content'),
    ({'content': 'AA==', 'upload': 'a' * 32, 'parts': 1}, 'Send the file as content'),
    ({'upload': 'a' * 32}, 'Send the file as content')])
def test_damaged_or_unclear_requests_say_so(client, body, says):
    answer = read(client, **body)
    assert answer.status_code == 422 and says in answer.json()['data']['detail']


@pytest.mark.parametrize('part', [{'upload': 'not-an-id'}, {'upload': 'a%' * 16}, {'index': MAX_PARTS}, {'index': -1}, {'content': ''}, {'content': 'x' * 1_000_001}, {'content': '%%%'}])
def test_bad_parts_are_refused(client, db, part):
    assert client.post(API + 'documents/parts', json={'upload': 'a' * 32, 'index': 0, 'content': 'AA==', **part}).status_code == 422
    assert kept(db) == []


def test_an_unreadable_document_is_not_kept_either(client, db):
    upload = send(client, cut(b'\x00\x01 not a pdf at all' * 100))
    assert read(client, upload=upload, parts=3).status_code == 422 and kept(db) == []


def test_a_database_failure_is_not_blamed_on_the_document(client, monkeypatch):
    def down(*_):
        raise OperationalError('select', {}, Exception('connection lost'))
    monkeypatch.setattr(uploads, '_joined', down)
    answer = TestClient(client.app, raise_server_exceptions=False).post(API + 'documents', json={'filename': 'a.pdf', 'upload': 'a' * 32, 'parts': 1})
    assert answer.status_code == 500 and 'could not be read' not in answer.text


def test_saving_a_part_reads_no_other_part(client, db):
    send(client, cut(PDF))
    statements = []
    engine = db.get_bind()
    listen = lambda conn, cursor, statement, *_: statements.append(statement)
    event.listen(engine, 'before_cursor_execute', listen)
    try:
        send(client, [b'one more'])
    finally:
        event.remove(engine, 'before_cursor_execute', listen)
    assert statements and not [s for s in statements if s.lstrip().upper().startswith('SELECT') and 'knowledge_items' in s]


def test_unfinished_uploads_are_deleted_without_a_new_upload(client, db, monkeypatch):
    import app.database.session as session
    old, new = send(client, cut(PDF)), send(client, cut(PDF))
    db.query(Item).filter(Item.key.startswith(old)).update({'created_at': datetime.utcnow() - uploads.LIFETIME - timedelta(seconds=5)}, synchronize_session=False)
    learned = Item(knowledge_type='TRANSFORMATION_PATTERN', key='k', value={}, confidence=1, scope='USER', user_id=1, source='user-feedback', metadata_json={},
                   created_at=datetime.utcnow() - timedelta(days=90))
    db.add(learned)
    db.commit()
    from sqlalchemy.orm import sessionmaker
    monkeypatch.setattr(session, 'SessionLocal', sessionmaker(bind=db.get_bind()))
    uploads.clean()
    assert kept(db) == [f'{new}:{i}' for i in range(3)]
    assert db.query(Item).filter_by(knowledge_type='TRANSFORMATION_PATTERN').count() == 1  # Only uploads expire.


def test_cleaning_starts_with_the_service(monkeypatch):
    import time
    from app.main import app
    looks = []
    monkeypatch.setattr(uploads, 'clean', lambda: looks.append(1))
    with TestClient(app) as running:
        assert running.get('/transformation-agent/health').status_code == 200
        for _ in range(50):
            if looks:
                break
            time.sleep(.02)
    assert looks == [1]


@pytest.mark.parametrize('mode', ['full', 'masked', 'off'])
def test_a_document_never_reaches_the_log(client, monkeypatch, mode):
    import io
    import logging
    from app.core.observability import JsonFormatter, logger
    monkeypatch.setenv('LOG_PAYLOADS', mode)
    written = io.StringIO()
    handler = logging.StreamHandler(written)
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    level = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        secret = b'CONFIDENTIAL PARTNER AGREEMENT 1234567 ' * 300
        upload = send(client, [secret])
        read(client, 'secret.txt', upload=upload, parts=1)
        read(client, 'secret.txt', content=b64(secret))
        client.post(API + 'documents/plan', json={'filename': 'secret.txt', 'content': b64(secret)})
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
    log = written.getvalue()
    # It says what happened, by name...
    for path in ('documents/parts', 'documents', 'documents/plan'):
        assert f'Received POST /transformation-agent/api/v2/transformations/{path}"' in log, path
    assert ('secret.txt' in log) == (mode == 'full') and 'unknown path' not in log
    # ...and shows nothing of the file.
    assert b64(secret)[:40] not in log and 'CONFIDENTIAL' not in log


def test_large_documents_take_turns_and_a_waiting_one_keeps_its_parts(client, db, monkeypatch):
    """The page asks again after a 429, so what it sent must still be here. Small documents never wait."""
    monkeypatch.setattr(onboarding, 'LARGE', 100)
    turn = onboarding.turn
    monkeypatch.setattr(onboarding, 'turn', lambda size: turn(size, patience=0.01))
    upload = send(client, cut(PDF))
    whole = {'upload': upload, 'parts': 3, 'size': len(PDF)}
    with turn(1000):
        answer = read(client, **whole)
        assert (answer.status_code, len(kept(db))) == (429, 3) and 'Try again in a minute' in answer.text
        assert read(client, 'a.txt', content=b64(b'Pay')).status_code == 422  # Read, and there is nothing in it.
    assert names(read(client, **whole)) == APIS and kept(db) == []


def test_only_a_few_wait_in_line(monkeypatch):
    large = 10_000_000
    with onboarding.turn(large), onboarding.turn(1000):
        monkeypatch.setattr(onboarding, 'line', threading.BoundedSemaphore(1))
        onboarding.line.acquire()
        with pytest.raises(HTTPException) as refused, onboarding.turn(large):
            pass
        assert refused.value.status_code == 429  # At once, without waiting.
        onboarding.line.release()
    with onboarding.turn(large):
        pass


@pytest.mark.parametrize('problem', [ValueError('This file is damaged.'), RuntimeError('Something else')])
def test_the_next_one_gets_its_turn_when_a_document_cannot_be_read(client, monkeypatch, problem):
    def fail(*_):
        raise problem
    monkeypatch.setattr(onboarding, 'LARGE', 100)
    monkeypatch.setattr(onboarding, 'parse_document', fail)
    assert read(client, content=b64(PDF)).status_code == 422
    monkeypatch.undo()
    monkeypatch.setattr(onboarding, 'LARGE', 100)
    assert names(read(client, content=b64(PDF))) == APIS


def test_no_connection_of_the_database_waits_while_a_document_is_read(client, db, monkeypatch):
    """There are 15 of them. With 15 people uploading, everybody else would wait for theirs to be read."""
    open_ones = []
    parse, build = onboarding.parse_document, onboarding.document_plan.build
    monkeypatch.setattr(onboarding, 'parse_document', lambda *a: (open_ones.append(db.in_transaction()), parse(*a))[1])
    monkeypatch.setattr(onboarding.document_plan, 'build', lambda *a: (open_ones.append(db.in_transaction()), build(*a))[1])
    upload = send(client, cut(PDF))
    assert names(read(client, upload=upload, parts=3, size=len(PDF))) == APIS
    assert open_ones == [False, False]
