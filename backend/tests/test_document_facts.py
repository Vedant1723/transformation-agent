"""What a document says about units, formats, time-outs and the like: quoted with its page, or not found, and never guessed."""
import json

import pytest

from app.transformations import document_facts
from app.transformations.document_facts import NOT_FOUND, STATED, TOPICS, safe
from app.transformations.document_parser import parse_document
from partner_contracts import Printer
from test_generation_acceptance import client  # noqa: F401
from test_uploads import b64, read

HOLDS = {topic.name: topic.holds for topic in TOPICS}


def printed():
    """A PDF with rules for all calls on page 1, a payment on page 2, an enquiry on page 3, and errors on page 4."""
    page = Printer()
    def section(title, lines, request=None, response=None):
        page.new_page()
        page.write(60, title, 15, 'bold')
        for line in lines:
            page.write(60, line, 10)
        if request:
            page.write(60, 'Request:', 10, 'bold')
            page.write(60, json.dumps(request, indent=2), 8, 'code')
            page.write(60, 'Response:', 10, 'bold')
            page.write(60, json.dumps(response, indent=2), 8, 'code')
    section('2 Security', ['Every request carries the header Authorization with a bearer token.', 'All times are in EAT.', 'The time-out is 60 seconds.', 'The password is Xy12abc9 for the sandbox.'])
    section('3 Bill Payment', ['Pays a bill for a customer.', 'POST https://api.kilima.example/pay', 'The amount is in whole shillings, without decimals.', 'A reference that was already processed is refused.',
                               'PENDING means that the payment is still being processed. Call 0722123456 then.'], {'account': '04', 'amount': 100, 'phone': '0722000111', 'reference': 'R1'}, {'status': 'OK', 'receipt': 'K1'})
    section('4 Bill Enquiry', ['Finds the customer of a meter.', 'POST https://api.kilima.example/find', 'The phone number is in the local format, 07XXXXXXXX.'], {'account': '04', 'phone': '0722000111'}, {'name': 'Jane'})
    section('5 Errors', ['When there is no answer after 30 seconds, the time-out is reached.'])
    return page.bytes()


@pytest.fixture(scope='module')
def found():
    result = parse_document('kilima.pdf', printed())
    result['asked'] = document_facts.read(result, {'Bill Payment': 'ProcessTxn', 'Bill Enquiry': 'LookupDetails'})
    return result


def fact(found, api, topic):
    [item] = [item for item in found['operations'] if item['name'] == api]
    [entry] = [entry for entry in item['facts'] if entry['topic'] == topic]
    return entry


def test_each_topic_is_quoted_with_its_page(found):
    assert fact(found, 'Bill Payment', 'amount_unit') == {'topic': 'amount_unit', 'status': STATED, 'page': 2, 'quote': 'The amount is in whole shillings, without decimals.', 'heading': '3 Bill Payment', 'confidence': pytest.approx(.9, abs=.1)}
    assert [fact(found, 'Bill Payment', topic)['page'] for topic in ('authentication', 'timezone', 'duplicate_handling', 'pending_status')] == [1, 1, 2, 2]
    assert fact(found, 'Bill Enquiry', 'msisdn_format')['page'] == 3


def test_another_api_says_nothing_about_this_one(found):
    for topic in ('amount_unit', 'duplicate_handling', 'pending_status'):
        assert fact(found, 'Bill Enquiry', topic) == {'topic': topic, 'status': NOT_FOUND, 'page': None, 'quote': None, 'confidence': 0.0}
    assert fact(found, 'Bill Payment', 'msisdn_format')['status'] == NOT_FOUND


def test_statements_that_contradict_each_other_are_both_given(found):
    entry = fact(found, 'Bill Payment', 'timeout_retry')
    assert entry['status'] == STATED and entry['quote'] is None and entry['page'] is None
    assert sorted(one['page'] for one in entry['conflicts']) == [1, 4] and entry['confidence'] <= .5


def test_what_is_missing_becomes_a_question(found):
    asked = {one['topic']: one for one in found['asked']}
    assert asked['msisdn_format']['operations'] == ['Bill Payment'] and 'country code' in asked['msisdn_format']['question']
    assert asked['timeout_retry']['question'].startswith('The document says different things on pages 1 and 4.') and asked['reversal']['operations'] == ['Bill Payment']
    assert 'amount_unit' not in asked and 'timezone' not in asked


def test_quotes_hold_no_secrets_and_no_customers(found):
    everything = json.dumps([item['facts'] for item in found['operations']])
    assert 'Xy12abc9' not in everything and '0722123456' not in everything
    assert safe('The password is Xy12abc9 and the PIN: 4471').rstrip('.') == 'The password is REDACTED and the PIN: REDACTED'
    assert safe('Authorization: Bearer abc.def.123456') == 'Authorization: Bearer REDACTED'
    assert safe('Write to jane@bank.example or 254722000111') == 'Write to REDACTED or REDACTED'
    assert safe('The token is sent in the header. Format 2547XXXXXXXX') == 'The token is sent in the header. Format 2547XXXXXXXX'
    assert safe('apiKey | String | Yes | Ab12Cd34') == 'apiKey | String | Yes | REDACTED'


@pytest.mark.parametrize('topic, text, says', [
    ('amount_unit', 'Amounts are sent in cents', {'minor'}), ('amount_unit', 'Montant sans décimales', {'whole'}), ('amount_unit', 'The amount to pay', None), ('amount_unit', 'amount: value with two decimals', {'decimals'}),
    ('amount_unit', 'Amount in kwacha', None), ('duplicate_handling', 'A number that is never used twice', None), ('currency', 'All amounts are in UGX', {'UGX'}), ('currency', 'The currency, for example UGX', None), ('currency', 'Currency: ISO 4217 code', None), ('currency', 'Montants en francs congolais', {'CDF'}),
    ('date_format', 'paidOn | Payment date, dd/MM/yyyy', {'dd/mm/yyyy'}), ('date_format', 'Dates follow ISO 8601', {'iso 8601'}), ('date_format', 'The date of the payment', None),
    ('timezone', 'All times are in GMT+3', {'GMT+3'}), ('timezone', 'The time of the payment', None),
    ('msisdn_format', 'Phone number with the country code, without plus', {'with the country code'}), ('msisdn_format', 'Phone number of the customer', None),
    ('authentication', 'Requests are signed with HMAC-SHA256', {'signature'}), ('authentication', 'The secure connection is monitored', None),
    ('timeout_retry', 'The time-out is one minute, 60 seconds', {'60 s'}), ('timeout_retry', 'The time-out is 2 minutes', {'120 s'}), ('timeout_retry', 'The meeting takes 30 minutes', None),
    ('duplicate_handling', 'Une référence déjà traitée est refusée', {'said'}), ('duplicate_handling', 'The reference of the payment', None),
    ('reversal', 'A payment can be reversed within a day', {'said'}), ('reversal', 'The customer cancels his subscription', None),
    ('pending_status', 'status 2 = the payment is still being processed', {'said'}), ('pending_status', 'status 0 = paid', None)])
def test_a_sentence_counts_only_when_it_says_the_thing_itself(topic, text, says):
    assert HOLDS[topic](text) == (frozenset(says) if says else None)


def test_the_page_gets_facts_and_questions_and_no_passages(client):
    data = read(client, 'kilima.pdf', content=b64(printed())).json()['data']
    assert 'passages' not in data and 'text' not in data and {'topic', 'question', 'operations'} == set(data['questions'][0])
    assert {'timeout_retry', 'reversal'} <= {one['topic'] for one in data['questions']} and all(len(item['facts']) == len(TOPICS) for item in data['operations'])


def test_the_layout_of_a_file_is_no_format_of_the_calls():
    result = parse_document('a.md', b'''# Pay API
## 1 Settlement file
The date in the file is written as yyyyMMdd and the amount in cents.
## 2 Bill Payment
Pays a bill.
POST https://api.kilima.example/pay

{"account": "04", "amount": 100, "paidOn": ""}

{"status": "OK"}
''')
    document_facts.read(result)
    assert {fact(result, 'Bill Payment', topic)['status'] for topic in ('date_format', 'amount_unit')} == {NOT_FOUND}
