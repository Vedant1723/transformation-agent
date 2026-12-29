"""A contract as partners print it: a list to choose from, a promise that answers PENDING, a status question and a callback. Everything in it is invented."""
import pytest

from app.transformations import billing_terms, conversions, document_prose, value_meanings
from app.transformations.document_facts import HOLDS_OF, NOT_FOUND, STATED, passages
from app.transformations.document_reader import Block
from test_answer_form import answered
from test_business_outcomes import build, rows, upload
from test_generation_acceptance import client  # noqa: F401 - the fixture

TEXT = '''# Harambee Projects API

## 1 Conventions

- All monetary amounts are numbers in the project's currency's minor-unit-free form (e.g. 2000 means KES 2,000, not 2,000 cents).
- Times are ISO 8601 UTC, e.g. 2026-07-12T14:31:42Z.
- INTERNAL_ERROR: unexpected server error; safe to retry with backoff.
- On 401 TOKEN_EXPIRED, get a new token and retry the call once.
- A duplicate callback for a pledge that is resolved returns 200 OK.

## 2 List Projects

Returns every project that takes pledges, to choose from.

GET https://uat.harambee.example/projects

Response:

```
{"count": 2, "projects": [{"projectId": "P-1", "name": "Well", "owner": "Trust A", "open": true}]}
```

## 3 Project Details

Returns the details of one project.

GET https://uat.harambee.example/projects/{projectId}

Response:

```
{"projectId": "P-1", "name": "Well", "organisation": "Trust A", "status": "ACTIVE"}
```

## 4 Make Pledge

Makes a payment towards a project for a customer.

POST https://uat.harambee.example/pledges

Request:

```
{"projectId": "P-1", "msisdn": "254722000111", "amount": 2000, "currency": "KES"}
```

Response:

```
{"pledgeRef": "PL-88-44", "status": "PENDING", "expiresAt": "2026-07-12T14:32:00Z"}
```

All four request fields are required.

## 5 Pledge Status

Returns the status of a payment that was made before.

GET https://uat.harambee.example/pledges/{pledgeRef}

Path parameter: pledgeRef — the value returned by Section 4.

Response:

```
{"pledgeRef": "PL-88-44", "status": "SUCCESS", "amount": 2000, "completedAt": "2026-07-12T14:31:42Z"}
```

status is one of PENDING, SUCCESS, FAILED, or EXPIRED. completedAt is null while status is PENDING or EXPIRED.

## 6 Payment Callback

Called once the payment of the customer has been made.

POST https://uat.harambee.example/callback

Request:

```
{"pledgeRef": "PL-88-44", "walletTxnId": "AM-1", "status": "SUCCESS", "amount": 2000, "msisdn": "254722000111"}
```

Response:

```
{"received": true, "pledgeRef": "PL-88-44"}
```

6.1 Required fields

- pledgeRef — the value that you received back from Section 4. The callback returns 404 when it is unknown.
- walletTxnId — the reference of the wallet for this transaction.
- status — must be exactly "SUCCESS" or "FAILED".
- amount — the amount that was debited.
- msisdn — optional, the subscriber that paid.

6.2 Repeats

- amount is compared again on every repeat.
'''


@pytest.fixture
def read(client):  # noqa: F811
    return upload(client, 'harambee.md', TEXT)


def test_a_first_answer_of_pending_is_queued_and_no_success(client, read):  # noqa: F811
    made = build(client, read['Make Pledge'], 'ProcessTxn')
    state = lambda word: answered(made, {'pledgeRef': 'PL-1', 'status': word, 'expiresAt': ''})
    assert [(state(word)['st'], state(word)['txnRes']['processingStatus']) for word in ('PENDING', 'SUCCESS', 'FAILED', 'EXPIRED')] == [(False, 'QUEUED'), (True, 'PROCESSED'), (False, 'REJECTED'), (False, 'REJECTED')]
    assert 'completedAt' not in rows(made, 'response')['txnRes.processingStatus']['reason']


def test_the_items_of_a_list_stay_whole_and_the_text_is_the_name(client, read):  # noqa: F811
    listed = answered(build(client, read['List Projects'], 'LookupDetails'), {'count': 2, 'projects': [{'projectId': 'P-1', 'name': 'Well', 'owner': 'A', 'open': True}, {'projectId': 'P-2', 'name': 'School', 'owner': 'B', 'open': True}]})
    assert [one['name'] for one in listed['additionalInfo']['projects']] == ['Well', 'School'] and listed['additionalInfo']['count'] == '2'
    one = answered(build(client, read['Project Details'], 'LookupDetails'), {'projectId': 'P-1', 'name': 'Well', 'organisation': 'Trust A', 'status': 'ACTIVE'})
    assert one['msg'] == 'Well' and one['additionalInfo']['organisation'] == 'Trust A'


def test_the_number_of_the_partner_is_never_filled_with_ours(client, read):  # noqa: F811
    made = rows(build(client, read['Payment Callback'], 'ProcessTxn'), 'request')
    assert made['pledgeRef']['source_field'].endswith('.pledgeRef') and made['pledgeRef']['check']
    assert made['walletTxnId']['source_field'] == 'txn.ref'


def test_sentences_say_which_fields_are_required(client, read):  # noqa: F811
    checks = build(client, read['Make Pledge'], 'ProcessTxn')['request']['result']['validations']
    assert {one['field'].split('.')[-1] for one in checks if one['type'] == 'required'} == {'projectId', 'msisdn', 'total', 'currency'}
    assert all(one['message'].endswith('is required by the partner') for one in checks)
    needed = lambda line, names=('a1', 'b2', 'c3'): {name: yes for name, (yes, _) in document_prose.needed([line], names).items()}
    assert needed('All request fields are mandatory.') == {'a1': True, 'b2': True, 'c3': True}
    assert needed('All fields are mandatory except b2.') == {'a1': True, 'b2': False, 'c3': True}
    assert needed('All fields are required unless stated otherwise.') == needed('Not all fields are required.') == needed('All response fields are required.') == {}
    listed = document_prose.needed(TEXT[TEXT.index('6.1'):].replace('\n- ', '\n• ').splitlines(), ['pledgeRef', 'walletTxnId', 'status', 'amount', 'msisdn'])
    assert set(listed) == {'pledgeRef', 'walletTxnId', 'status', 'amount', 'msisdn'}
    [callback] = [document_prose.with_need([{'name': 'msisdn', 'description': 'optional, the subscriber', 'required': False}], TEXT[TEXT.index('6.1'):].replace('\n- ', '\n• ').splitlines(), ['msisdn'])]
    assert callback[0]['required'] is False


def test_what_is_said_about_another_field_is_no_meaning_of_a_value():
    said = value_meanings.values_in('status is one of PENDING, SUCCESS or FAILED. completedAt is null while status is PENDING.', 'SUCCESS')
    assert [(one['value'], one['means']) for one in said] == [('PENDING', ''), ('SUCCESS', ''), ('FAILED', '')]


def test_facts_name_the_right_sentence(read):
    fact = lambda api, topic: next(one for one in read[api]['facts'] if one['topic'] == topic)
    assert fact('Make Pledge', 'amount_unit')['status'] == STATED and HOLDS_OF['amount_unit'](fact('Make Pledge', 'amount_unit')['quote']) == {'whole'}
    assert fact('Make Pledge', 'timezone')['quote'].endswith('2026-07-12T14:31:42Z.')
    assert 'backoff' in fact('Make Pledge', 'timeout_retry')['quote']
    assert 'PENDING' in fact('Make Pledge', 'pending_status')['quote']
    assert fact('Make Pledge', 'duplicate_handling')['status'] == NOT_FOUND and 'callback' in fact('Payment Callback', 'duplicate_handling')['quote']


@pytest.mark.parametrize('text, says', [('Amounts are in cents.', {'minor'}), ('Amounts are whole, not in cents and without decimals.', {'whole'}), ('The amount is never in minor units.', None)])
def test_a_unit_that_is_denied_is_not_the_unit(text, says):
    assert HOLDS_OF['amount_unit'](text) == says


def test_words_on_the_screen_of_a_customer_are_no_rule_about_retries():
    assert HOLDS_OF['timeout_retry']('Show “Service unavailable. Please try again shortly.”') is None
    assert HOLDS_OF['timeout_retry']('INVALID_STATUS will not resolve on retry.') is None
    assert HOLDS_OF['timeout_retry']('Retry after a time-out of 30 seconds.') == {'retry', '30 s'}


def test_a_sentence_goes_on_behind_an_abbreviation():
    assert [one.text for one in passages([Block('text', 'Wait a while, e.g. 5 minutes, i.e. 300 seconds. Then ask again.', 1)])] == ['Wait a while, e.g. 5 minutes, i.e. 300 seconds.', 'Then ask again.']


def test_a_fresh_time_that_ends_in_z_is_written_in_utc():
    fresh = '${.now?string("yyyy-MM-dd\'T\'HH:mm:ss\'Z\'")}'
    assert conversions.in_world_time(fresh) == conversions.UTC + fresh == conversions.in_world_time(conversions.UTC + fresh)
    assert conversions.in_world_time('${.now?string("yyyy-MM-dd HH:mm:ss")}') == '${.now?string("yyyy-MM-dd HH:mm:ss")}'


ASK = '''# Kati Switch

## Payment Status Query

Returns the status of a payment that was made before.

POST https://uat.kati.example/status

Request:

```
<Document><FIToFIPmtStsReq><GrpHdr><MsgId>KATI-Q-0001</MsgId><CreDtTm>2026-01-15T10:06:00Z</CreDtTm></GrpHdr><TxInf><OrgnlEndToEndId>KATI-E2E-0001</OrgnlEndToEndId></TxInf></FIToFIPmtStsReq></Document>
```

Response:

```
<Document><FIToFIPmtStsRpt><TxInfAndSts><OrgnlEndToEndId>KATI-E2E-0001</OrgnlEndToEndId><TxSts>ACSC</TxSts></TxInfAndSts></FIToFIPmtStsRpt></Document>
```

| Field | Mandatory | Description |
|---|---|---|
| FIToFIPmtStsReq/GrpHdr/MsgId | M | Unique status request identifier |
| FIToFIPmtStsReq/TxInf/OrgnlEndToEndId | M | Original end-to-end payment ID |
'''


def test_every_question_about_a_payment_has_a_number_of_its_own(client):  # noqa: F811
    made = build(client, upload(client, 'kati.md', ASK)['Payment Status Query'], 'TxnStatus')
    found = {name.split('.')[-1]: row['source_field'] for name, row in rows(made, 'request').items()}
    assert found['OrgnlEndToEndId'] == 'transactionId' and found['MsgId'].startswith('@now')
    assert made['request']['result']['template'].startswith('<#setting time_zone="UTC">') and made['request']['result']['template'].count('<#stop') == 1


def test_a_number_that_we_issue_is_not_the_one_of_the_partner():
    ours, theirs = ('Receipt number issued by the PSP', 'Generated by the bank', 'Number assigned by the vendor'), ('Issued by the gateway', 'The value returned by Section 4', 'Generated by the biller')
    assert not any(map(billing_terms.from_before, ours)) and all(map(billing_terms.from_before, theirs))
