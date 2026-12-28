"""People teach it by how they fill the fields: the same message again, the next partner with words like these, and the names of the live templates."""
import base64
import json

import pytest
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.main import CONTEXT_PATH, app
from app.models.user import UserModel
from app.services import field_lessons, live_templates
from app.transformations import field_reader
from test_generation_acceptance import client  # noqa: F401 - the fixture

PLAIN_ANSWERS = True  # See conftest.py.

API = CONTEXT_PATH + '/api/v2/'

MARKET = '''# Soko Market Dues API

## Pay stall dues

Pays the dues of a market stall.

POST https://api.soko.example/v1/dues/pay

| Field | Type | Mandatory | Description |
|---|---|---|---|
| pitchMark | String | Yes | Mark painted on the pitch |
| dues | Number | Yes | Amount to pay |
| payerLine | String | Yes | Phone number of the customer |
| slip | String | Yes | Unique reference of the transaction |
| desk | String | Yes | Desk that serves the caller |

Request:

{"pitchMark": "PT-7731", "dues": 1500, "payerLine": "254788000111", "slip": "SLP-0001", "desk": "MAIN"}

Response:

{"rspCode": "00", "rspText": "Accepted", "docket": "DK-551"}
'''


@pytest.fixture
def desk(client):  # noqa: F811
    """What the page does with a document: read, build, change, save. As one of several people."""
    api = app.state.integration_api
    db = api.dependency_overrides[next(k for k in api.dependency_overrides if k is not get_current_user)]()
    db = db if isinstance(db, Session) else next(db)
    users = {}
    for name in ('first', 'second'):
        users[name] = UserModel(username=name, email=f'{name}@lessons.test', password_hash='!disabled')
        db.add(users[name])
    db.commit()

    class Desk:
        session = db

        def be(self, name):
            api.dependency_overrides[get_current_user] = lambda: users[name]
            self.user = users[name]
            return self

        def post(self, path, body):
            answer = client.post(API + path, json=body, headers={'x-auuid': 'b0123456'})
            assert answer.status_code == 200, answer.text
            return answer.json()['data']

        def read(self, text, name='partner.md'):
            return self.post('transformations/documents', {'filename': name, 'content': base64.b64encode(text.encode()).decode()})['operations'][0]

        def build(self, text, preset='ProcessTxn', **more):
            one = self.read(text)
            sides = {side: one[side] and {k: one[side][k] for k in ('format', 'payload', 'fields', 'built') if k in one[side]} for side in ('request', 'response', 'errorResponse')}
            return self.post('transformations/onboard', {'preset': preset, 'plan': one.get('plan'), 'run_tests': False, 'use_learned': True, **sides, **more})

        def part(self, built, side='request'):
            made, text = built[side], lambda value: value if isinstance(value, str) else json.dumps(value)
            return {'direction': side.upper(), 'source_format': made['source_format'], 'target_format': made['target_format'], 'template': made['result']['template'], 'source': text(made['source']), 'headers': {}, 'properties': {}, 'target': text(made['target']), 'notes': {}}

        def change(self, part, *changes):
            view = self.post('workbench/change', {'part': part, 'changes': list(changes)})
            return {**part, 'template': view['view']['template'] if 'view' in view else view['template'], 'source': (view.get('view') or view)['source']}

        def approve(self, *parts):
            return self.post('workbench/approve', {'parts': list(parts)})['saved']
    return Desk().be('first')


def rows_of(built, side='request'):
    return {row['target_field']: row for row in built[side]['result']['mappings']}


def test_the_same_message_is_filled_as_it_was_saved(desk):
    first = desk.build(MARKET)
    rows = rows_of(first)
    assert rows['dues']['source_field'] == 'payer.txnAmount.total' and rows['payerLine']['source_field'] == 'payer.account.details.msisdn'
    # It does not know what the mark on a pitch is, so it asks for it as one more field, and says so.
    assert rows['pitchMark']['source_field'] == 'orderDetails.pitchMark'
    part = desk.change(desk.part(first), {'target': 'desk', 'source': '=NAIROBI-2'}, {'target': 'slip', 'source': 'txn.externalId'}, {'target': 'payerLine', 'source': 'payer.account.details.msisdn', 'format': 'none'})
    assert desk.approve(part) == ['request']

    again = rows_of(desk.build(MARKET))
    assert (again['desk']['source_field'], again['slip']['source_field']) == ('=NAIROBI-2', 'txn.externalId')
    assert not again['payerLine'].get('format')
    for name in ('desk', 'slip', 'payerLine', 'pitchMark'):
        assert again[name]['reason'] == field_lessons.BEFORE and not again[name]['check'], again[name]
    # Somebody else decides for himself.
    other = rows_of(desk.be('second').build(MARKET))
    assert other['slip']['source_field'] == 'txn.ref' and other['desk']['source_field'] != '=NAIROBI-2'
    # And whoever wants none of what was learned gets none of it.
    assert rows_of(desk.be('first').build(MARKET, use_learned=False))['slip']['source_field'] == 'txn.ref'


def test_a_field_that_was_added_to_our_request_is_added_again(desk):
    part = desk.change(desk.part(desk.build(MARKET)), {'target': 'desk', 'ask': 'orderDetails.deskName'})
    desk.approve(part)
    built = desk.build(MARKET)
    assert rows_of(built)['desk']['source_field'] == 'orderDetails.deskName'
    assert built['request']['source']['orderDetails']['deskName'] == 'MAIN'  # The value of the partner's sample, to try it with.


def test_a_fixed_value_that_the_sample_had_is_the_one_of_the_new_sample(desk):
    """Two services of a partner have the same fields, and another code each."""
    text = MARKET.replace('| desk | String | Yes | Desk that serves the caller |', '| service | String | Yes | Service code, always DUES |').replace('"desk": "MAIN"', '"service": "DUES"')
    first = desk.build(text)
    assert rows_of(first)['service']['source_field'] == '=DUES'
    desk.approve(desk.part(first))
    second = rows_of(desk.build(text.replace('always DUES', 'always RENT').replace('"service": "DUES"', '"service": "RENT"')))
    assert second['service']['source_field'] == '=RENT'
    assert second['slip']['reason'] == field_lessons.BEFORE


def test_the_number_of_a_meter_gets_no_other_start_again(desk):
    # An earlier version took a meter number that starts with 0 for a phone number, and people saved what it made.
    power = MARKET.replace('pitchMark', 'meterNo').replace('Mark painted on the pitch', 'Meter number').replace('PT-7731', '04128837465')
    part = desk.change(desk.part(desk.build(power)), {'target': 'meterNo', 'source': 'orderDetails.accountNumber', 'format': 'phone:0/1'}, {'target': 'slip', 'source': 'txn.externalId'})
    assert '"0${' in next(line for line in part['template'].splitlines() if '"meterNo"' in line) and desk.approve(part) == ['request']
    again = desk.build(power)
    rows, line = rows_of(again), next(line for line in again['request']['result']['template'].splitlines() if '"meterNo"' in line)
    assert 'replace' not in line and rows['meterNo']['check'] and rows['meterNo']['reason'] == field_lessons.MOVED
    assert rows['slip']['source_field'] == 'txn.externalId' and not rows['slip']['check']


def test_an_answer_is_filled_as_it_was_saved(desk):
    first = desk.build(MARKET)
    part = desk.change(desk.part(first, 'response'), {'target': 'message', 'source': '=Thank you'}, {'target': 'status', 'rule': {'branches': [{'field': 'rspCode', 'operator': 'in', 'value': ['00', '08'], 'then': 'SUCCESS'}], 'else': 'FAILED'}})
    desk.approve(part)
    built = desk.build(MARKET)
    rows = rows_of(built, 'response')
    assert rows['message']['source_field'] == '=Thank you' and rows['message']['reason'] == field_lessons.BEFORE
    rule = next(c for c in built['response']['result']['conditions'] if c['target'] == 'status')
    assert rule['branches'][0]['value'] == ['00', '08'] and not rows['status']['check'], rule


def test_the_next_partner_with_such_words_is_understood(desk):
    """Who the mark on a pitch stands for was said once. Another partner says it with other words around it, and in another field."""
    other = MARKET.replace('Soko Market Dues', 'Gulio Traders').replace('pitchMark', 'traderSign').replace('Mark painted on the pitch', 'Mark that is painted on the pitch').replace('PT-7731', 'G/118').replace('soko', 'gulio').replace('slip', 'trace')
    row = rows_of(desk.build(other))['traderSign']
    assert row['check'] and 'pitch' not in row['reason'], row  # At best a guess, because nothing else is left.
    desk.approve(desk.change(desk.part(desk.build(MARKET)), {'target': 'pitchMark', 'ask': 'orderDetails.accountNumber'}))
    kept = [one.value for one in desk.session.query(Item).filter_by(knowledge_type=field_lessons.LESSON)]
    assert [one['part'] for one in kept] == ['account'] and 'pitch' in kept[0]['words'], kept
    row = rows_of(desk.build(other))['traderSign']
    assert row['source_field'] == 'orderDetails.accountNumber' and 'painted on the pitch' in row['reason'], row
    # Somebody else learns from it as well, and the one who says something else about the same words keeps to that.
    assert rows_of(desk.be('second').build(other))['traderSign']['source_field'] == 'orderDetails.accountNumber'


def test_lessons_change_what_they_are_about_and_nothing_else():
    reader = field_reader.reader()
    lessons = [{'side': 'request', 'name': 'pitchMark', 'words': 'mark painted on the pitch', 'part': 'account'}]
    taught = reader.taught(lessons)
    assert taught.read(('pitchMark',), 'Mark painted on the pitch')[0][0] == 'account'
    assert taught.read(('sign',), 'The mark that is painted on the pitch', 'G/118')[0][0] == 'account'
    for name, text, value in (('msisdn', 'Phone number of the customer', '254788000111'), ('total', 'Amount to pay', 1500), ('trx', 'Unique reference of the transaction', 'SLP-0001'), ('channel', 'Channel of the request', 'USSD'), ('currency', 'Currency code', 'KES')):
        before, after = reader.read((name,), text, value)[0], taught.read((name,), text, value)[0]
        assert before[0] == after[0] and abs(before[1] - after[1]) < .05, (name, before, after)
    # Nothing that it learned stays in the reader of everybody.
    assert not reader.extra and reader.read(('pitchMark',), 'Mark painted on the pitch')[0][0] != 'account'


def test_only_words_are_kept(desk):
    text = MARKET.replace('Mark painted on the pitch', 'Mark painted on the pitch of Wanjiru Kamau, e.g. PT-7731. Call 0722000999 for help')
    desk.approve(desk.change(desk.part(desk.build(text)), {'target': 'pitchMark', 'ask': 'orderDetails.accountNumber'}))
    kept = json.dumps([one.value for one in desk.session.query(Item).filter(Item.knowledge_type.in_([field_lessons.SEEN, field_lessons.LESSON]))])
    assert 'pitch' in kept
    for secret in ('Wanjiru', 'wanjiru', 'Kamau', '7731', '0722', 'SLP', 'MAIN'):
        assert secret not in kept, secret


def test_live_templates_teach_the_names(desk, monkeypatch):
    glossary = [{'field': 'orderDetails.accountNumber', 'side': 'request', 'uses': 12, 'names': [{'name': 'traderSign', 'uses': 12, 'partners': 3}]}]
    monkeypatch.setattr(live_templates, 'glossary', lambda db: glossary)
    monkeypatch.setattr(live_templates, 'base_model', lambda db: type('Base', (), {'version': 'one'})())
    before, after = field_reader.reader().read(('traderSign',), 'Sign of the trader'), field_lessons.reader_for(desk.user, desk.session).read(('traderSign',), 'Sign of the trader')
    chance = lambda ranked: dict(ranked)['account']
    assert chance(after) > chance(before) and after[0][0] == 'account', (before[:2], after[:2])


def test_checks_that_were_taken_out_or_added_stay_that_way(desk):
    def checks(part):
        return {one['message'] for one in desk.post('workbench/open', part)['checks']}
    row, sample = '| desk | String | Yes | Desk that serves the caller |', '"desk": "MAIN"'
    extra = ['gate', 'zone', 'clerk', 'shift', 'lane']
    text = MARKET.replace(row, row + ''.join(f'\n| {name} | String | No | The {name} of the market |' for name in extra)).replace(sample, sample + ''.join(f', "{name}": "{name[0].upper()}1"' for name in extra))
    part = desk.part(desk.build(text))
    before = checks(part)
    assert len(before) > 1, before
    part = desk.change(part, {'drop_check': 0}, {'check': {'field': 'payer.txnAmount.total', 'type': 'min', 'value': 10, 'message': 'Pay at least 10'}})
    saved = checks(part)
    assert 'Pay at least 10' in saved and len(before - saved) == 1
    desk.approve(part)
    assert checks(desk.part(desk.build(text))) == saved
    # Somebody else gets what the document says.
    assert checks(desk.part(desk.be('second').build(text))) == before
    # A field that is new in the document brings its own check.
    more = text.replace(row, row + '\n| levy | Number | Yes | Levy of the city |').replace(sample, sample + ', "levy": 5')
    again = checks(desk.part(desk.be('first').build(more)))
    assert saved <= again and not (before - saved) & again and any('levy' in one for one in again)


LOOKUP = '''# Lakeshore Savings Bank

## Customer Details by Phone Number

This provides information about the account holder of a phone number.

POST https://uat.lakeshore.example/api/customerInfobyPhone

Request:

{"phoneNumber": "705000003"}

Response:

{"ACCOUNT_NUMBER": "1100000854", "CLIENT_NAME": "DOE JANE ATIM"}
'''


def test_the_same_lookup_again_after_it_was_saved(desk):
    """Our reply has an amount that the partner does not send. It was saved as null, and null is no number."""
    first = desk.build(LOOKUP, 'LookupDetails')
    assert '"amountDue": null' in first['response']['result']['template']
    assert desk.approve(desk.part(first), desk.part(first, 'response')) == ['request', 'response']
    again = desk.build(LOOKUP, 'LookupDetails')
    assert again['problems'] == {} and '"amountDue": null' in again['response']['result']['template']
    assert rows_of(again, 'response')['customer.name']['source_field'] == 'CLIENT_NAME'


def test_what_was_saved_never_stands_in_the_way(desk, monkeypatch):
    monkeypatch.setattr(field_lessons, 'filled_before', lambda *_: {'mappings': {'amountDue': '=a lot'}, 'conditions': [], 'formats': {}, 'lacking': {}, 'checks': None, 'known': set(), 'moved': set()})
    built = desk.build(LOOKUP, 'LookupDetails')
    assert built['problems'] == {} and rows_of(built, 'response')['customer.name']['source_field'] == 'CLIENT_NAME'
    assert any('could not be used here' in warning for warning in built['response']['result']['warnings'])
