"""How a payment went, from whatever field the partner says it in, in answers that keep our own form. The documents and the companies in them are invented."""
import base64
import json

import pytest

from app.freemarker.explain import Story
from app.main import CONTEXT_PATH
from app.services.presets import built_in
from app.transformations import document_links, document_partner, document_prose, purpose, iso20022, reply_outcome
from app.transformations.document_reader import under_its_header
from app.transformations.document_sections import in_one_box
from app.transformations.request_gaps import _called
from app.transformations.structure import plural_wrapper
from test_generation_acceptance import client  # noqa: F401 - the fixture
from test_generation_exam import written

PLAIN_ANSWERS = True  # See conftest.py.

API = CONTEXT_PATH + '/api/v2/transformations/'

FUND = """# Harvest Fund API

Sandbox: https://sandbox.harvest-fund.example/v1
Live: https://harvest-fund.example/v1

## 1. Login

### 1.1 Get a token

The client id and secret are exchanged for a bearer token.

POST /auth/token
Authorization: Basic base64(client_id:client_secret)
Content-Type: application/x-www-form-urlencoded

grant_type=client_credentials

Response 200 OK

```json
{"access_token": "demo-token", "token_type": "Bearer", "expires_in": 3600}
```

Every API call carries the bearer token in the Authorization header.

## 2. Projects

### 2.1 Get Project Detail

Returns the details of one project.

GET /projects/{projectId}

Path parameter: projectId — the projectId of the list (e.g. PRJ-77).

Response 200 OK

```json
{"projectId": "PRJ-77", "name": "Demo Well", "currency": "ZMW"}
```

### 2.2 Start a Contribution

This call reserves a contribution of the subscriber.

POST /contributions

Request

```json
{"projectId": "PRJ-77", "msisdn": "260971234567", "amount": 50, "currency": "ZMW"}
```

• projectId must reference an existing project; otherwise 404
• amount — a whole number, at least 1

Response 201 Created

```json
{"contributionRef": "HF-1001", "state": "WAITING", "expiresAt": "2026-05-01T10:00:00Z"}
```

### 2.3 Get Contribution Status

Tells whether the contribution was paid.

GET /contributions/{contributionRef}

Path parameter: contributionRef — the value returned by Section 2.2.

Response 200 OK

```json
{"contributionRef": "HF-1001", "state": "DONE", "projectId": "PRJ-77"}
```

state is one of WAITING, DONE, FAILED or EXPIRED.

## 3. Errors

Every error response of any API uses the same envelope:

```json
{"error": {"code": "PROJECT_CLOSED", "message": "This project takes no more contributions."}}
```
"""

SENT = """<Document><FIToFICstmrCdtTrf><GrpHdr><MsgId>LK-1</MsgId><CreDtTm>2026-05-01T10:00:00Z</CreDtTm><NbOfTxs>1</NbOfTxs><SttlmInf><SttlmMtd>CLRG</SttlmMtd></SttlmInf>
<InstgAgt><FinInstnId><Othr><Id>LAKE-A</Id></Othr></FinInstnId></InstgAgt><InstdAgt><FinInstnId><Othr><Id>LAKE-B</Id></Othr></FinInstnId></InstdAgt></GrpHdr>
<CdtTrfTxInf><PmtId><EndToEndId>E2E-1</EndToEndId></PmtId><IntrBkSttlmAmt Ccy="RWF">1500</IntrBkSttlmAmt><ChrgBr>SLEV</ChrgBr>
<Dbtr><Nm>Demo Payer</Nm></Dbtr><CdtrAcct><Id><Othr><Id>770011</Id></Othr></Id></CdtrAcct></CdtTrfTxInf></FIToFICstmrCdtTrf></Document>"""
REPORT = """<Document><FIToFIPmtStsRpt><GrpHdr><MsgId>LK-2</MsgId></GrpHdr><TxInfAndSts><OrgnlEndToEndId>E2E-1</OrgnlEndToEndId><TxSts>%s</TxSts></TxInfAndSts></FIToFIPmtStsRpt></Document>"""
SWITCH = f"""# Lakeside Switch

## 1. Credit Transfer

The sender submits a credit transfer that pays the beneficiary.

POST https://test.lakeside-switch.example/api/credit/transfer

| Field / XML path | In | M/O | Description |
|---|---|---|---|
| FIToFICstmrCdtTrf/CdtTrfTxInf/IntrBkSttlmAmt | request | M | Transaction amount |
| FIToFIPmtStsRpt/TxInfAndSts/TxSts | response | M | Transaction status, e.g. ACSP |

Request

```xml
{SENT}
```

Response

```xml
{REPORT % 'ACSP'}
```
"""


def upload(client, name, text):  # noqa: F811
    answer = client.post(API + 'documents', json={'filename': name, 'content': base64.b64encode(text.encode()).decode()})
    assert answer.status_code == 200, answer.text
    return {one['name'].split('. ')[-1]: one for one in answer.json()['data']['operations']}


def build(client, one, preset=None):  # noqa: F811
    answer = client.post(API + 'onboard', json={'preset': preset or one['preset'], 'plan': one['plan'], 'country': 'ZM', 'url': one['url'], 'parameters': one.get('parameters') or [],
                                                **{side: one[side] for side in ('request', 'response', 'errorResponse')}})
    assert answer.status_code == 200, answer.text
    return answer.json()['data']


def answered(made, reply):
    side = made['response']
    return written(side['result']['template'], reply, 'RESPONSE', 'JSON')


def rows(made, side):
    return {row['target_field']: row for row in made[side]['result']['mappings']}


@pytest.fixture
def fund(client):  # noqa: F811
    return upload(client, 'fund.md', FUND)


@pytest.fixture
def switch(client):  # noqa: F811
    return upload(client, 'switch.md', SWITCH)


# ---------------------------------------------------------------- a payment is good, refused or still going on

def test_a_state_that_is_explained_at_another_api_counts_here_too(client, fund):  # noqa: F811
    one = fund['Start a Contribution']
    assert one['preset'] == 'ProcessTxn'
    assert (one['outcome']['field'], one['outcome']['success'], one['outcome']['pending']) == ('state', ['DONE'], ['WAITING'])
    made = build(client, one)
    said = lambda state: answered(made, {'contributionRef': 'HF-1', 'state': state})
    assert [said(state)['status'] for state in ('DONE', 'WAITING', 'FAILED', 'EXPIRED')] == ['SUCCESS', 'PENDING', 'FAILED', 'FAILED']
    assert said('WAITING')['message'] == 'Pending' and said('WAITING')['code'] == '202' and rows(made, 'response')['code']['check']


def test_an_error_that_all_apis_share_is_the_failed_answer_of_each(client, fund):  # noqa: F811
    assert [name for name, one in fund.items() if one['errorResponse']] == ['Get Project Detail', 'Start a Contribution', 'Get Contribution Status'] or all(
        fund[name]['errorResponse'] for name in ('Get Project Detail', 'Start a Contribution', 'Get Contribution Status'))
    assert not [name for name in fund if 'rror' in name]
    refused = answered(build(client, fund['Start a Contribution']), {'error': {'code': 'PROJECT_CLOSED', 'message': 'No more.'}})
    assert (refused['status'], refused['code'], refused['message']) == ('FAILED', 'PROJECT_CLOSED', 'No more.')


def test_the_status_of_a_payment_keeps_the_reference_of_the_partner(client, fund):  # noqa: F811
    one = fund['Get Contribution Status']
    assert one['preset'] == 'TxnStatus'
    row = rows(build(client, one), 'response')
    assert row['partnerReference']['source_field'] == 'contributionRef'


@pytest.mark.parametrize('code, status', [('ACSC', 'SUCCESS'), ('ACCC', 'SUCCESS'), ('ACSP', 'PENDING'), ('PDNG', 'PENDING'), ('RCVD', 'PENDING'), ('RJCT', 'FAILED'), ('CANC', 'FAILED'), ('XXXX', 'FAILED')])
def test_a_status_report_of_iso_20022(client, switch, code, status):  # noqa: F811
    made = build(client, switch['Credit Transfer'])
    assert answered(made, REPORT % code)['status'] == status


def test_a_status_that_is_not_final_in_the_example_is_a_question(client, switch):  # noqa: F811
    row = rows(build(client, switch['Credit Transfer']), 'response')['status']
    assert row['check'] and 'Ask the partner' in row['reason']


def test_what_the_document_says_comes_before_the_standard(client):  # noqa: F811
    said = upload(client, 'switch.md', SWITCH.replace('Transaction status, e.g. ACSP', 'Transaction status: ACSP - completed, ACTC - pending, RJCT - rejected'))['Credit Transfer']
    made = build(client, said)
    assert [answered(made, REPORT % code)['status'] for code in ('ACSP', 'ACTC', 'RJCT')] == ['SUCCESS', 'PENDING', 'FAILED']


def test_a_word_that_nobody_explains_is_said(client):  # noqa: F811
    text = FUND.replace('state is one of WAITING, DONE, FAILED or EXPIRED.', '').split('### 2.3')[0]
    one = upload(client, 'fund.md', text)['Start a Contribution']
    assert one['outcome']['success'] == [] and one['outcome']['pending'] == ['WAITING'] and one['outcome']['check']
    row = rows(build(client, one), 'response')['status']
    assert row['check'] and 'does not say which value of state means success' in row['reason']


def test_the_outcome_of_an_api_that_none_of_ours_fits(client, fund):  # noqa: F811
    token = next(one for one in fund.values() if one['url'].endswith('/auth/token'))
    assert not token['preset'] and token['outcome']['field'] == 'access_token' and token['outcome']['present']


def test_a_guess_is_known_as_one():
    rule = {'branches': [{'field': 'a.Sts', 'operator': 'in', 'value': ['SUCCESS', 'SUCCESSFUL', 'COMPLETED', 'PAID', 'OK'], 'then': 'SUCCESS'}]}
    assert reply_outcome.is_guess(rule, {'a.Sts': 'PDNG'}) and not reply_outcome.is_guess(rule, {'a.Sts': 'COMPLETED'})
    assert not reply_outcome.is_guess(rule, {'a.Sts': 'PDNG'}, {'PAID': 'paid', 'PDNG': 'waits'})


# ---------------------------------------------------------------- our answer keeps its form

SAMPLES = [('fund.md', FUND), ('switch.md', SWITCH)]


@pytest.mark.parametrize('name, text', SAMPLES)
def test_our_answer_has_our_fields_in_our_order_and_nothing_else(client, name, text):  # noqa: F811
    presets = built_in()
    for one in upload(client, name, text).values():
        if not one['preset']:
            continue
        made, ours = build(client, one), presets[one['preset']]['response']
        assert made['response']['target'] == ours
        for reply in filter(None, (one['response'], one['errorResponse'])):
            story = Story(made['response']['result']['template'], reply['payload'] if isinstance(reply['payload'], str) else json.dumps(reply['payload']), 'RESPONSE', reply['format'], 'JSON')
            out = json.loads(story.result.output)
            assert shape(out) == shape(ours), one['name']


def shape(node):
    return [(key, shape(value)) for key, value in node.items()] if isinstance(node, dict) else None


# ---------------------------------------------------------------- the request

def test_what_is_paid_for_is_no_reference_of_ours(client, fund):  # noqa: F811
    row = rows(build(client, fund['Start a Contribution']), 'request')
    assert row['projectId']['source_field'].endswith('projectId') and row['projectId']['check']
    assert row['msisdn']['source_field'] == 'payer.account.details.msisdn'


def test_the_number_of_another_country_is_said(client, fund):  # noqa: F811
    one = fund['Start a Contribution']
    made = client.post(API + 'onboard', json={'preset': 'ProcessTxn', 'plan': one['plan'], 'country': 'UG', 'request': one['request']}).json()['data']
    row = rows(made, 'request')['msisdn']
    assert row['check'] and 'another country' in row['reason'] and '256' in made['request']['result']['template']


def test_iso_20022_fills_what_the_standard_says(client, switch):  # noqa: F811
    row = {name.split('.', 2)[-1]: one for name, one in rows(build(client, switch['Credit Transfer']), 'request').items()}
    assert row['GrpHdr.NbOfTxs']['source_field'] == '=1' and row['CdtTrfTxInf.ChrgBr']['source_field'] == '=SLEV'
    assert row['CdtTrfTxInf.PmtId.EndToEndId']['source_field'] == 'txn.ref'
    ours, theirs = row['GrpHdr.InstgAgt.FinInstnId.Othr.Id'], row['GrpHdr.InstdAgt.FinInstnId.Othr.Id']
    assert ours['source_field'] == '=LAKE-A' and ours['check'] and theirs['source_field'].endswith('receivingInstitution') and theirs['check']


@pytest.mark.parametrize('path, name', [(('Document', 'FIToFICstmrCdtTrf', 'GrpHdr', 'InstdAgt', 'FinInstnId', 'Othr', 'Id'), 'receivingInstitution'), (('customer', 'id'), 'customerId')])
def test_a_name_that_says_something(path, name):
    assert name in _called(path)


def test_a_field_that_tells_the_partner_how_it_went(client):  # noqa: F811
    text = """# Harvest Fund API

## Payment Notice

This call posts the payment of the subscriber to the fund.

POST https://harvest-fund.example/v1/notice

Request (Wallet -> Fund API)

```json
{"contributionRef": "HF-1001", "state": "SUCCESS", "amount": 50, "msisdn": "260971234567"}
```

• state — must be exactly "SUCCESS" or "FAILED"; anything else is refused

Response

```json
{"received": true}
```
"""
    row = rows(build(client, upload(client, 'notice.md', text)['Payment Notice']), 'request')['state']
    assert row['source_field'] == '=SUCCESS' and row['check'] and 'how the payment went' in row['reason']


# ---------------------------------------------------------------- how to call it

def test_the_login_that_every_call_needs(client, fund):  # noqa: F811
    login = {name: [h['name'] for h in one['headers']] for name, one in fund.items()}
    assert all('Authorization' in login[name] for name in ('Get Project Detail', 'Start a Contribution', 'Get Contribution Status'))
    token = next(one for one in fund.values() if one['url'].endswith('/auth/token'))
    assert token['request']['payload'] == {'grant_type': 'client_credentials'} and any(h['example'].startswith('Basic') for h in token['headers'] if h['name'] == 'Authorization')


def test_nobody_says_that_a_login_is_needed(client, switch):  # noqa: F811
    assert not switch['Credit Transfer']['headers']


@pytest.mark.parametrize('before, url, kind', [('Live:', 'https://pay.demo.example/v1', 'Production'), ('Production', 'https://uat.pay.example', 'UAT'), ('', 'https://pay-sandbox.demo.example', 'UAT'), ('', 'https://demo.pay.example', 'UAT'), ('Sandbox (test) and live', 'https://demo.pay.example', 'UAT')])
def test_what_an_address_is_for(before, url, kind):
    assert document_links.environment(before, url) == kind


@pytest.mark.parametrize('name, url, partner', [('Lakeside_Fund_API_With_Field_Descriptions_1.pdf', 'https://x.example', 'Lakeside Fund'), ('Payment_Switch_API_With_Field_Descriptions.pdf', 'https://test.lakeside-switch.example/a', 'Lakeside Switch')])
def test_who_it_is_from(name, url, partner):
    assert document_partner.name_of('', name, [], [url]) == partner


# ---------------------------------------------------------------- reading

def test_fields_in_a_list_of_points():
    lines = ['• status — must be exactly "OK" or', 'NOK; anything else is refused', '• amount must be a whole number', '• note: optional, shown to the payer', 'Something else']
    found = {row['name']: row for row in document_prose.fields(lines, ['status', 'amount', 'note', 'else'], lambda name: True)}
    assert found['status']['description'] == 'must be exactly "OK" or NOK; anything else is refused' and found['amount']['description'].startswith('must be a whole')
    assert found['note']['required'] is False and 'required' not in found['amount'] and 'else' not in found


def test_what_an_answer_is_used_for_is_not_what_the_api_does():
    assert set(purpose.says('Returns full detail and the possible amounts for one project, used to render the screen where the customer pays.')[0]) == {'LookupDetails'}
    assert set(purpose.says('This service is used to post the payment.')[0]) == {'ProcessTxn'}


def test_a_status_between_two_words_is_no_list():
    assert not plural_wrapper('TxInfAndSts', 'TxSts') and plural_wrapper('Payments', 'Payment')


def test_a_report_of_iso_20022_is_seen_by_its_root():
    values = {'Document.FIToFIPmtStsRpt.GrpHdr.GrpSts': 'ACTC', 'Document.FIToFIPmtStsRpt.TxInfAndSts.TxSts': 'RJCT'}
    assert iso20022.outcome(values)[0].endswith('TxSts') and iso20022.outcome({'Reply.TxSts': 'RJCT'}) is None


def test_a_table_that_was_printed_over():
    rows = [['', 'Field', '', '', 'In', '', 'Type', '', ''], ['', 'https://pay.', 'example.com/a', '', 'request', '', 'String', '', ''], ['', 'status', '', '', 'response', '', 'Code', '', '']]
    assert under_its_header(rows) == [['Field', 'In', 'Type'], ['https://pay.example.com/a', 'request', 'String'], ['status', 'response', 'Code']]
    plain = [['Field', 'Type'], ['status', 'Code']]
    assert under_its_header(plain) == plain


def test_a_sample_in_a_box_that_was_printed_over():
    rows = [['{', '', ''], ['"status": "OK",', '', ''], ['"na', 'me": "Demo"', ''], ['}', '', '']]
    assert [row[0] for row in in_one_box(rows)] == ['{', '"status": "OK",', '"name": "Demo"', '}']
    table = [['Field', 'Type'], ['status', 'Code']]
    assert in_one_box(table) == table
