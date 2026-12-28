"""What a document says about its result codes, and what our status becomes when it has names only and no sample."""
import base64

import pytest

from app.transformations import document_codes as codes, reply_outcome
from test_generation_acceptance import client  # noqa: F401
from test_onboarding import post

PLAIN_ANSWERS = True  # See conftest.py.


@pytest.mark.parametrize('text, good', [
    ('200 means success', ['200']), ('0 = success, 1 = failed', ['0']), ('1 for success, 0 for failure', ['1']), ('00 (success)', ['00']), ('Success = 0, Failed = 1', ['0']), ('S1000 on success', ['S1000']),
    ('0: Pending, 1: Paid, 2: Failed', ['1']), ('Result code. 0 if successful', ['0']), ('Y = valid, N = invalid', ['Y']), ('00 : Succès, 99 : Echec', ['00']), ('0 = Sucesso; 1 = Erro', ['0']),
    ('PENDING - waiting for the customer, SUCCESSFUL - money was taken', ['SUCCESSFUL']),
    ('Status code', []), ('Code, 2 digits', []), ('Amount in KES: 500', []), ('1 = active, 2 = blocked', []), ('0 = not successful', [])])
def test_what_a_description_says_about_a_code(text, good):
    assert [value for value, said in codes.meanings(text).items() if codes.says_good(said)] == good


@pytest.mark.parametrize('row, lines, expected', [
    ({'type': 'string', 'max_length': 2}, ['200 | OK', '404 | Not found', '00 | Success', '14 | Meter not found'], ['00']),
    ({'type': 'number'}, ['200 | OK', '404 | Not found'], ['200']),
    ({'type': 'string'}, ['200 | OK', '404 | Not found'], None),  # The codes of HTTP say nothing about a text of the partner.
    ({}, ['00 Successful', '05 Do not honour', '51 Insufficient funds'], ['00']),
    ({}, ['00 - Success'], None),  # One line is no list.
    ({}, ['1 Introduction', '4 Successful payments', '5 Failed payments'], None),  # Headings.
    ({}, ['AMOUNT | Number | M | Amount paid', 'STATUS | String | M | Status'], None),
    ({'description': '1 = accepted, 0 = refused'}, ['00 | Success', '14 | Meter not found'], ['1'])])  # The field's own words come first.
def test_the_list_of_result_codes(row, lines, expected):
    told = codes.success(row, codes.rows_of(lines))
    assert (told and told[0]) == expected


DOCUMENT = '''# Mto Water API

## Bill Enquiry
Returns the bill of a customer.
POST https://mto.example/bill

| Field | Type | Mandatory | Description |
|---|---|---|---|
| customerNo | String | M | Number of the customer |

Response

| Field | Type | Description |
|---|---|---|
| {code} | {kind} | {about} |
| customerName | String | Name of the customer |
| amountDue | Number | Amount to be paid |

## Pay Bill
Posts a payment for a bill.
POST https://mto.example/pay

| Field | Type | Mandatory | Description |
|---|---|---|---|
| customerNo | String | M | Number of the customer |
| amount | Number | M | Amount paid |
| txnRef | String | M | Your unique reference |

Response

| Field | Type | Description |
|---|---|---|
| {code} | {kind} | {about} |
| {more} | String | {told} |

{end}
'''
LIST = '## Response codes\n\n| Code | Meaning |\n|---|---|\n| 00 | Success |\n| 14 | Unknown customer |\n'
FRENCH = '## Codes de retour\n\n| Code | Libellé |\n|---|---|\n| 00 | Succès |\n| 14 | Client inconnu |\n'
LINES = '## Errors\n\n00 - Success\n\n14 - Unknown customer\n\n51 - Not enough money\n'


def status(client, name, **words):  # noqa: F811
    text = DOCUMENT.format(**{'code': 'respCode', 'kind': 'String', 'about': 'Result of the call', 'more': 'receiptNo', 'told': 'Receipt number', 'end': ''} | words)
    document = post(client, 'documents', {'filename': 'mto.md', 'content': base64.b64encode(text.encode()).decode()})
    item = next(o for o in document['operations'] if o['name'] == name)
    data = post(client, 'onboard', {'preset': item['preset'], 'plan': item['plan'], 'run_tests': False, **{k: item[k] for k in ('request', 'response', 'errorResponse')}})
    row = next(r for r in data['response']['result']['mappings'] if r['target_field'] == 'status')
    return row.get('rule') or row['source_field'], row, data


@pytest.mark.parametrize('end', [LIST, FRENCH, LINES])
@pytest.mark.parametrize('name', ['Bill Enquiry', 'Pay Bill'])
def test_a_list_of_codes_at_the_end_is_used(client, name, end):  # noqa: F811
    rule, row, data = status(client, name, end=end)
    assert rule == 'SUCCESS when respCode is 00, otherwise FAILED' and not row['check'] and 'status' not in data['open']
    assert row['reason'].startswith('The document says: “00') and data['response']['source']['respCode'] == '00'


def test_the_description_of_the_code_is_used(client):  # noqa: F811
    rule, row, data = status(client, 'Pay Bill', kind='Integer', code='code', about='1 = accepted, 0 = refused')
    assert rule == 'SUCCESS when code is 1, otherwise FAILED' and not row['check'] and data['response']['source']['code'] == 1


def test_without_an_explanation_a_code_is_a_question(client):  # noqa: F811
    """0 in the sample stands for "a number". It would be success for one partner and failure for the next."""
    for code, kind in (('code', 'Integer'), ('respCode', 'String')):
        rule, row, data = status(client, 'Bill Enquiry', code=code, kind=kind)
        assert rule == '=' and row['check'] and 'status' in data['open']
        assert row['reason'] == f'The document does not say which value of “{code}” means success' and row['suggestions'][0] == code


def test_a_yes_or_no(client):  # noqa: F811
    assert status(client, 'Pay Bill', code='accepted', kind='Boolean', about='Was it accepted?')[0] == 'SUCCESS when accepted is true, otherwise FAILED'


def test_the_state_of_a_payment(client):  # noqa: F811
    explained = {'code': 'state', 'about': '0 = pending, 1 = paid, 2 = failed', 'kind': 'Integer', 'more': 'note', 'told': 'Remark'}
    assert status(client, 'Pay Bill', **explained)[0] == 'SUCCESS when state is 1, PENDING when state is 0, otherwise FAILED'
    listed = {'code': 'state', 'about': 'Values: PENDING, SUCCESSFUL, FAILED, EXPIRED', 'more': 'note', 'told': 'Remark'}
    assert status(client, 'Pay Bill', **listed)[0] == 'SUCCESS when state is SUCCESSFUL, PENDING when state is PENDING, otherwise FAILED'
    # A receipt is only there when it worked. Without one, only a word for success counts.
    assert status(client, 'Pay Bill', code='state', about='State')[0] == 'SUCCESS when receiptNo is not empty, otherwise FAILED'
    assert status(client, 'Pay Bill', code='state', about='State', more='note', told='Remark')[0].startswith('SUCCESS when state is one of SUCCESS, SUCCESSFUL, COMPLETED, PAID, Success')


def test_what_a_list_of_values_settles(client):  # noqa: F811
    """PENDING in the list is neither a success nor a failure, so our status says PENDING too. Nobody has to be asked."""
    rule, row, data = status(client, 'Pay Bill', code='state', about='Values: PENDING, PAID, FAILED', more='note', told='Remark')
    assert rule == 'SUCCESS when state is PAID, PENDING when state is PENDING, otherwise FAILED' and not row['check'] and row['reason'] == 'The document says about state: PENDING, PAID, FAILED' and data['open'] == []
    rule, row, data = status(client, 'Pay Bill', code='state', about='PAID or FAILED', more='note', told='Remark')
    assert rule == 'SUCCESS when state is PAID, otherwise FAILED' and not row['check'] and data['open'] == []


def test_answers_are_filled_by_what_the_descriptions_say(client):  # noqa: F811
    found = status(client, 'Pay Bill', about='00 = success', more='postingNo', told='Our reference of the payment')[2]['response']['result']['mappings']
    row = next(r for r in found if r['target_field'] == 'partnerReference')
    assert (row['source_field'], row['reason'], row['check']) == ('postingNo', 'The document says: “Our reference of the payment”', False)
    row = next(r for r in status(client, 'Pay Bill', about='00 = success', more='extNo', told='Your reference of the payment')[2]['response']['result']['mappings'] if r['target_field'] == 'partnerReference')
    assert row['source_field'] == '='


@pytest.mark.parametrize('text, part', [
    ('Our transaction reference', 'partner reference'), ('Your unique reference', 'our reference'), ('Reference sent in the request', 'our reference'), ('Transaction ID generated by the system', 'partner reference'),
    ('Numéro du reçu', 'partner reference'), ('Name of the patient', 'customer name'), ('Number of the meter', 'account'), ('Outstanding balance', 'amount due'), ('Montant à payer', 'amount due'), ('20 digit token', 'token'),
    ('Token to enter on the meter', 'token'), ('Access token to use', ''), ('ID of the terminal', ''), ('Session id', ''), ('Reference', ''), ('Text for the customer', '')])
def test_whose_number_it_is(text, part):
    """In a document of the partner, "your" is us and "our" is the partner."""
    assert reply_outcome.answer_part(text) == part


def test_the_example_of_a_payment_has_an_amount(client):  # noqa: F811
    """The field table says "Number", and 0 stands for that in the sample. Our example keeps its own amount."""
    source = status(client, 'Pay Bill')[2]['request']['source']
    assert float(source['payer']['txnAmount']['total']) > 0


def test_a_partner_that_counts_its_references(client):  # noqa: F811
    """Its reference is a number, so our example has to be one as well. TXN1000000001 would stop our own example."""
    side = {'format': 'JSON', 'built': True, 'payload': {'id': 0}, 'fields': [{'name': 'id', 'path': 'id', 'type': 'number', 'required': True}]}
    data = post(client, 'onboard', {'preset': 'TxnStatus', 'run_tests': False, 'request': side})['request']
    assert data['source']['transactionId'].isdigit() and any(rule['message'] == 'id must be a number' for rule in data['result']['validations'])


def test_a_section_with_a_list_of_codes_is_not_left_out(client):  # noqa: F811
    document = post(client, 'documents', {'filename': 'mto.md', 'content': base64.b64encode(DOCUMENT.format(code='rc', kind='String', about='Result', more='receiptNo', told='Receipt number', end=LINES).encode()).decode()})
    assert 'Errors' not in document['leftOut']


@pytest.mark.parametrize('text, values', [
    ('Allowed values: MOBILE_MONEY, CARD, CASH', ['MOBILE_MONEY', 'CARD', 'CASH']), ('One of A, B or C.', ['A', 'B', 'C']), ('Values: PENDING, SUCCESSFUL, FAILED', ['PENDING', 'SUCCESSFUL', 'FAILED']),
    ('State of the payment. Can be PENDING, PAID or FAILED', ['PENDING', 'PAID', 'FAILED']), ('PENDING | SUCCESS | FAILED', ['PENDING', 'SUCCESS', 'FAILED']), ('SUCCESS/FAILED', ['SUCCESS', 'FAILED']),
    ('Valeurs possibles : ACTIF, BLOQUE', ['ACTIF', 'BLOQUE']), ('Valores permitidos: PAGO ou PENDENTE', ['PAGO', 'PENDENTE']), ('possible values are active and blocked', ['active', 'blocked']),
    ('Can be null or empty', []), ('Name and surname', []), ('Amount paid, in KES', []), ('Values: 0 = pending, 1 = paid', []), ('10, 2', []), ('MSISDN', []), ('ID of the customer, or the MSISDN', []), ('Is it active or not', [])])
def test_the_values_that_a_description_allows(text, values):
    assert codes.listed(text) == values
