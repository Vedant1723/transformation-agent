"""How it reads what a document says about a field, and what it does with that. The whole way of a contract is in test_generation_exam.py."""
import base64
import json
import time

import pytest

import generation_exam as exam
from app.main import CONTEXT_PATH
from app.transformations import conversions, document_formats, document_plan, field_reader, field_sense, purpose, roles
from test_generation_acceptance import client  # noqa: F401 - the fixture
from test_generation_exam import flat, written

API = CONTEXT_PATH + '/api/v2/transformations/'


# ---------------------------------------------------------------- the reader

@pytest.mark.parametrize('says,part', [
    ("Unique reference of the transaction in the partner's system", 'reference'), ('Number printed on the meter', 'account'), ('Phone that paid', 'phone'), ('Name of the account holder', 'customer name'),
    ('Last day to pay', 'other date'), ('How many months are paid', 'count'), ('Where we send the result', 'link'), ('The secret that signs the request', 'secret'),
    ('Numéro du compteur du client', 'account'), ('Valor do pagamento', 'amount'), ('ISO code of the currency', 'currency'), ('Charge of the operator for the payment', 'fee')])
def test_a_sentence_says_what_a_field_is(says, part):
    assert field_reader.reader().read(('fieldOne',), says)[0][0] == part


@pytest.mark.parametrize('says,part', [('Amount that is still owed', 'amount due'), ('Number of our receipt', 'partner reference'), ('What went wrong, in words', 'error text'), ('00 means approved', 'result code')])
def test_an_answer_is_read_as_one(says, part):
    assert field_reader.reader().read(('fieldOne',), says, side='response')[0][0] == part


@pytest.mark.parametrize('says', ['The frobnication of the quux', 'Mark of the zorgle', 'See the attached form', 'To be confirmed', ''])
def test_words_that_it_does_not_know_are_no_ground_to_be_sure(says):
    assert field_reader.reader().read(('fieldOne',), says)[0][1] < .75


def test_reading_is_quick():
    field_reader.reader.cache_clear()
    begun = time.perf_counter()
    read = field_reader.reader().read
    for number in range(500):
        read((f'field{number}',), f'Unique reference of the payment number {number} at the partner, never repeated')
    assert time.perf_counter() - begun < 3


@pytest.mark.parametrize('says,value', [
    ('Always AIRTEL', 'AIRTEL'), ('Fixed value 01', '01'), ('Fixed to 01', '01'), ('Fix to 0: natural person', '0'), ('Constant: "PAY"', 'PAY'), ('Must be XML', 'XML'), ('Hardcoded to X1', 'X1'), ('AIRTELMONEY for Airtel Money', 'AIRTELMONEY'),
    ('Use MOBILE for mobile money', ''), ('Amount paid', ''), ('The version, currently 1.0', ''), ('Must be unique', ''), ('Use 1 for cash, 2 for mobile money', ''), ('Must be 12 digits', '')])
def test_a_value_that_the_document_gives(says, value):
    assert field_sense.fixed(says) == value


@pytest.mark.parametrize('says,value', [('Default 30', '30'), ('Defaults to EN', 'EN'), ('SPOT or MARGIN,default SPOT', 'SPOT'), ('Send 1 when nothing was chosen', '1'), ('The default account', None), ('Name of the customer', None)])
def test_a_value_for_when_there_is_none(says, value):
    assert field_sense.default(says) == value


@pytest.mark.parametrize('says,codes', [
    ('00 - Success, 01 - Failed, 02 - Pending', {'00': 'Success', '01': 'Failed', '02': 'Pending'}), ('1 = cash; 2 = mobile money', {'1': 'cash', '2': 'mobile money'}), ('PENDING, SUCCESSFUL or FAILED', {'PENDING': '', 'SUCCESSFUL': '', 'FAILED': ''}),
    ('Length 10', {}), ('Number of the meter', {})])
def test_a_list_of_values(says, codes):
    assert field_sense.codes(says) == codes


@pytest.mark.parametrize('part,says,other', [
    ('reference', 'Billing profile id to which this belongs', True), ('reference', 'Unique identifier of a related party', True), ('customer name', 'Name of the tariff', True),
    ('reference', 'Unique id of the payment', False), ('reference', 'Unique 12 digit reference, starting with your prefix', False), ('account', 'Meter serial number', False), ('partner reference', 'Receipt number', False),
    ('customer name', 'Full name', False), ('reference', 'Globally unique id for every request', False)])
def test_the_id_of_something_else(part, says, other):
    assert field_sense._of_something_else(part, says, field_reader.reader().known) is other


@pytest.mark.parametrize('says,part', [('Unique identifier of the merchant', ''), ('Unique number of the meter', 'account'), ('Unique identifier for this request', 'reference'), ('Unique transaction id of the client', 'reference'),
                                       ('Number of the meter', 'account'), ('Name of the customer', 'customer name'), ('Number of days', ''), ('Balance of the account', '')])
def test_whose_number_it_is(says, part):
    assert roles.by_description(says)[0] == part


# ---------------------------------------------------------------- how a value is written

@pytest.mark.parametrize('says,limits', [('6-12 characters', {'min_length': 6, 'max_length': 12}), ('(22 digits)', {'length': 22}), ('max 20', {'max_length': 20}), ('between 10 and 30 characters', {'min_length': 10, 'max_length': 30}),
                                         ('30 days', {}), ('2 decimals', {}), ('Amount paid', {})])
def test_how_long_a_value_is(says, limits):
    assert document_formats.limits(says) == limits


@pytest.mark.parametrize('says,name,cents', [('Amount in cents', '', True), ('Cents.', '', True), ('x100 integer', '', True), ('', 'amount_cents', True), ('Lower denomination, e.g. 1000 for NGN 10.00', '', True),
                                             ('Amount in shillings', '', False), ('Per cent', '', False), ('Amount paid', 'amount', False)])
def test_amounts_in_cents(says, name, cents):
    assert document_formats.in_cents(says, name) is cents


@pytest.mark.parametrize('conversion,value,like,writes', [
    ('country:alpha3', 'KE', None, 'KEN'), ('country:dial', 'UG', None, '256'), ('country:number', 'KE', None, '404'), ('currency:number', 'UGX', None, '800'), ('country:alpha3', 'FR', None, 'FR'),
    ('max:8', '5b0e7c52-90aa', None, '5b0e7c52'), ('phone:256', '0733111222', None, '256733111222'), ('phone:+256', '256733111222', None, '+256733111222'), ('phone:/256', '256733111222', None, '733111222')])
def test_a_conversion_writes_what_it_says(conversion, value, like, writes):
    from app.freemarker.run import run
    assert conversions.valid(conversion)
    assert conversions.label(conversion)
    made = run('<#assign body=JsonUtils.getJsonAsMap(input)><#assign x=body.x>${' + conversions.write(conversion, 'x') + '}', json.dumps({'x': value}))
    assert made.output == writes


# ---------------------------------------------------------------- what an API does

@pytest.mark.parametrize('says,does', [
    ('This service performs account validation', 'LookupDetails'), ('Carries out a balance enquiry', 'LookupDetails'), ('Performs payment validation', 'LookupDetails'), ('Returns the processing status for a potential transaction', 'LookupDetails'),
    ('Performs a transaction enquiry', 'TxnStatus'), ('Returns the status of a transaction', 'TxnStatus'), ('This operation carries out the payment of an invoice', 'ProcessTxn'), ('Validates the account and posts the payment', 'ProcessTxn')])
def test_what_is_done_can_stand_in_the_noun(says, does):
    assert set(purpose.says(says)[0]) == {does}


def test_a_quote_is_cut_to_what_the_document_has_in_one_piece():
    document = document_plan.plain('"summary": "The validator returns the status of a possible payment", "tags": [], "description": "It performs a validation"')
    assert document_plan.exact('The validator returns the status of a possible payment It performs a validation', document) == 'The validator returns the status of a possible payment'
    assert document_plan.exact('Something that nobody wrote there', document) == 'Something that nobody wrote there'


# ---------------------------------------------------------------- the whole way

ANSWER = [('code', 'String', 1, '00 means success', '00'), ('text', 'String', 1, 'Description of the result', 'Posted')]


@pytest.fixture
def made(client):  # noqa: F811
    """made(fields): {partner field: (what is sent for the input of the exam, its row)} of a payment with these fields."""
    def build(fields, preset='ProcessTxn', country='UG', answer=ANSWER, side='request', what='Posts a payment of a bill.', **more):
        doc = exam.document('Umoja Billing', 'Post payment', what, 'https://uat.umoja.example/pay', fields, answer, {name: example for name, _, _, _, example in answer}, {'code': '05', 'text': 'Unknown account'}, **more)
        read = client.post(API + 'documents', json={'filename': 'umoja.md', 'content': base64.b64encode(doc.encode()).decode()}).json()['data']['operations'][0]
        built = client.post(API + 'onboard', json={'preset': preset, 'plan': read['plan'], 'country': country, **{one: read[one] for one in ('request', 'response', 'errorResponse')}}).json()['data'][side]
        rows = {row['target_field']: row for row in built['result']['mappings']}
        if side == 'response':
            return built, rows
        ours = {**flat(built['source']), **exam.OURS[preset]}
        sent = written(built['result']['template'], exam.nested({k: v for k, v in ours.items() if k in flat(built['source'])}), 'REQUEST', built['target_format'])
        return {name: (sent.get(name), row) for name, row in rows.items()}
    return build


BASICS = [('amount', 'Number', 1, 'Amount paid', 1500), ('meterNo', 'String', 1, 'Number printed on the meter', '04127765512')]


def test_an_account_of_ours_is_asked_and_never_the_one_of_the_customer(made):
    sent = made([*BASICS, ('tillAccount', 'String', 1, 'Account number of the partner that is debited', '900100')])
    assert sent['tillAccount'][1]['check'] and sent['tillAccount'][1]['source_field'] != sent['meterNo'][1]['source_field']
    assert not sent['meterNo'][1].get('check')


def test_a_pin_is_never_filled_with_the_account(made):
    sent = made([('amount', 'Number', 1, 'Amount paid', 1500), ('pin', 'String', 1, 'PIN code of the merchant', '1234')])
    assert not str(sent['pin'][1].get('source_field') or '').endswith('accountNumber')


def test_who_gets_it_may_be_somebody_else_than_who_pays(made):
    sent = made([*BASICS, ('phone', 'String', 1, 'Phone number of the customer that pays', '256733000111'), ('receiverPhone', 'String', 1, 'Phone number that gets the token', '256733000222')])
    assert sent['phone'][0] == '256733111222' and not sent['phone'][1].get('check')
    assert sent['receiverPhone'][1]['check']


def test_a_meter_number_that_looks_like_a_phone_stays_as_it_is(made):
    sent = made([('amount', 'Number', 1, 'Amount paid', 1500), ('meterNo', 'String', 1, 'Meter number of the customer', '04128837465')])
    assert not sent['meterNo'][1].get('format')


def test_the_value_for_us_in_a_list(made):
    sent = made([*BASICS, ('payMode', 'String', 1, '01 = Cash, 02 = Mobile money, 03 = Card', '01'), ('area', 'String', 1, 'Area of the customer: 1 - North, 2 - South', '1')])
    assert sent['payMode'][0] == '02'
    assert sent['area'][1]['check'] or not sent['area'][1].get('fixed')


def test_the_country_that_is_chosen_decides_the_codes(made):
    fields = [*BASICS, ('phone', 'String', 1, 'Phone number of the customer in international format', '254733000111'), ('country', 'String', 1, 'ISO 3166 alpha-3 code of the country', 'KEN')]
    sent = made(fields)
    assert (sent['phone'][0], sent['country'][0]) == ('256733111222', 'UGA')


def test_a_reference_has_the_length_that_the_partner_takes(made):
    value, row = made([*BASICS, ('txnId', 'String', 1, 'Unique id of the payment, max 20 characters', 'T-1')])['txnId']
    assert value == exam.PAY['txn.externalId']  # The shorter one of our two.
    value, row = made([*BASICS, ('txnId', 'String', 1, 'Unique id of the payment, 15 to 20 characters', 'T-1000000000000')])['txnId']
    assert value and 15 <= len(value) <= 20 and row['check']  # Neither fits, so a part of the longer one is proposed.


def test_a_sample_that_can_be_no_constant_is_asked(made):
    sent = made([*BASICS, ('walletKey', 'String', 1, '', 'c56a4180-65aa-42ec-a945-5fd21dec0538')])
    assert sent['walletKey'][1]['check']


def test_the_message_is_the_text_of_the_partner_also_when_it_fails(made):
    built, rows = made(BASICS, side='response')
    ours = written(built['result']['template'], {'code': '05', 'text': 'Unknown account'}, 'RESPONSE', 'JSON')
    assert (ours['status'], ours['message']) == ('FAILED', 'Unknown account')
    ours = written(built['result']['template'], {'code': '00', 'text': 'Posted'}, 'RESPONSE', 'JSON')
    assert (ours['status'], ours['message']) == ('SUCCESS', 'Posted')


def test_the_id_of_something_else_is_asked(made):
    answer = [*ANSWER, ('profileId', 'String', 1, 'Billing profile id to which this customer belongs', 'BP-1')]
    _, rows = made(BASICS, side='response', answer=answer)
    row = rows['partnerReference']
    assert row.get('source_field') != 'profileId' or row['check']
