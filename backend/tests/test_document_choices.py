"""What people say about the APIs of a document is remembered: for the same API at once, for one that is only called the same as a hint."""
import base64

import pytest
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.knowledge.db_models import KnowledgeItemModel
from app.main import CONTEXT_PATH, app
from app.models.user import UserModel
from app.services import document_choices
from test_generation_acceptance import client  # noqa: F401 - the fixture

API = CONTEXT_PATH + '/api/v2/transformations/'
CONTRACT = '''# Upepo API

## Line Probe

POST https://api.upepo.example/v1/line/probe

Request:

{"loginName": "upepo8812", "zone": "N"}

Response:

{"rspCode": "0000", "grade": "A", "zone": "N"}

## Recharge

Buys airtime for a subscriber.

POST https://api.upepo.example/v1/recharge

Request:

{"loginName": "upepo8812", "amount": 3000, "reference": "AM-1"}

Response:

{"rspCode": "0000", "receipt": "R-1"}
'''


def read(client, text=CONTRACT, name='upepo.md'):
    answer = client.post(API + 'documents', json={'filename': name, 'content': base64.b64encode(text.encode()).decode()})
    assert answer.status_code == 200, answer.text
    return {o['name']: o for o in answer.json()['data']['operations']}


def choose(client, operation, preset):
    answer = client.post(API + 'documents/choice', json={'name': operation['name'], 'url': operation['url'], 'request': operation['request'], 'response': operation['response'], 'preset': preset})
    assert answer.status_code == 200, answer.text
    return answer.json()['data']


@pytest.fixture
def people(client):
    """client as one of several people."""
    api = app.state.integration_api
    db = next(iter([api.dependency_overrides[next(k for k in api.dependency_overrides if k is not get_current_user)]()]))
    assert isinstance(db, Session)
    users = {}
    for name in ('first', 'second', 'third'):
        users[name] = UserModel(username=name, email=f'{name}@example.test', password_hash='!disabled')
        db.add(users[name])
    db.commit()

    def as_one(name):
        api.dependency_overrides[get_current_user] = lambda: users[name]
        return client
    return as_one


def test_a_choice_counts_the_next_time_the_api_is_read(people):
    one = people('first')
    before = read(one)
    assert before['Line Probe']['preset'] is None and before['Line Probe']['skipped']
    assert before['Recharge']['preset'] == 'ProcessTxn' and before['Recharge']['plan']['basis'] == ['description']
    assert choose(one, before['Line Probe'], 'AccountStatus') == {'learned': True}
    after = read(one)
    assert after['Line Probe']['preset'] == 'AccountStatus'
    assert after['Line Probe']['plan']['basis'] == ['learned'] and after['Line Probe']['plan']['category'] == 'LOOKUP'
    assert after['Line Probe']['plan']['evidence'] == 'Line Probe' and not after['Line Probe']['skipped']
    assert after['Recharge']['plan'] == before['Recharge']['plan']


def test_none_of_ours_is_a_choice_too_and_the_latest_one_counts(people):
    one = people('first')
    choose(one, read(one)['Recharge'], None)
    marked = read(one)['Recharge']
    assert marked['preset'] is None and marked['skipped']['category'] == 'OTHER' and 'marked before' in marked['skipped']['reason']
    assert marked['request'] and marked['response']  # What the partner sends and gets is still there.
    choose(one, marked, 'ProcessTxn')
    assert read(one)['Recharge']['preset'] == 'ProcessTxn'


def test_the_same_api_is_known_again_under_another_name_address_or_with_other_fields(people):
    one = people('first')
    choose(one, read(one)['Line Probe'], 'AccountStatus')
    moved = CONTRACT.replace('https://api.upepo.example/v1/line/probe', 'https://apps.tz.example/partner/probe')
    renamed = CONTRACT.replace('## Line Probe', '## Check the line')
    grown = CONTRACT.replace('"zone": "N"}\n\nResponse', '"zone": "N", "agent": "X"}\n\nResponse')
    for text in (moved, renamed, grown):
        found = read(one, text, 'next version.md')
        assert found.get('Line Probe', found.get('Check the line'))['preset'] == 'AccountStatus', text
    other = CONTRACT.replace('/line/probe', '/coverage').replace('loginName', 'district').replace('grade', 'signal')
    hinted = read(one, other)['Line Probe']
    assert hinted['preset'] == 'AccountStatus' or hinted['skipped']['suggestion'] == 'AccountStatus'


def test_other_people_get_what_most_chose_and_their_own_choice_comes_first(people):
    line = read(people('first'))['Line Probe']
    choose(people('first'), line, 'AccountStatus')
    assert read(people('third'))['Line Probe']['preset'] == 'AccountStatus'
    choose(people('second'), line, 'LookupDetails')
    assert read(people('third'))['Line Probe']['preset'] is None  # One against one says nothing.
    assert read(people('second'))['Line Probe']['preset'] == 'LookupDetails'
    assert read(people('first'))['Line Probe']['preset'] == 'AccountStatus'


def test_a_standard_api_of_ones_own_stays_ones_own(people):
    one = people('first')
    saved = one.post(API + 'presets', json={'name': 'Line quality', 'keywords': 'quality', 'request': {'line': '1'}, 'response': {'grade': 'A'}})
    mine = next(p for p in saved.json()['data']['presets'] if p['name'] == 'Line quality')
    choose(one, read(one)['Line Probe'], mine['id'])
    assert read(one)['Line Probe']['preset'] == mine['id']
    assert read(people('second'))['Line Probe']['preset'] != mine['id']


def test_only_names_are_kept_and_a_deleted_standard_api_teaches_nothing(people):
    one = people('first')
    operation = read(one)['Recharge']
    assert choose(one, operation, 'NoSuchApi') == {'learned': False}
    choose(one, operation, 'LookupDetails')
    db = app.state.integration_api.dependency_overrides[next(k for k in app.state.integration_api.dependency_overrides if k is not get_current_user)]()
    rows = db.query(KnowledgeItemModel).filter_by(knowledge_type=document_choices.KIND).all()
    assert len(rows) == 4 and all(set(row.value) == {'preset', 'purpose', 'name'} for row in rows)
    assert not any('upepo8812' in str(row.value) + row.key for row in rows)
