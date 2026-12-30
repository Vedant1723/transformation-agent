"""What a template made from a partner's document sends and answers: what the document says, what every request of its kind has, and what is left open."""
import pytest

from app.transformations import billing_terms, matching, reply_outcome, roles
from app.transformations.request_gaps import EXAMPLE
from partner_contracts import PARTNERS, write
from test_generation_acceptance import client  # noqa: F401
from test_onboarding import post

PLAIN_ANSWERS = True  # See conftest.py.


def built(client, partner, name, form='docx', **changes):  # noqa: F811
    import base64
    document = post(client, 'documents', {'filename': f'contract.{form}', 'content': base64.b64encode(write(form, PARTNERS[partner])).decode()})
    item = next(o for o in document['operations'] if o['name'] == name)
    return post(client, 'onboard', {'preset': item['preset'], 'plan': item['plan'], 'run_tests': False, **{k: item[k] for k in ('request', 'response', 'errorResponse')}, **changes})


def onboard(client, preset, request=None, response=None, failed=None, fields=(), listed=None):  # noqa: F811
    """listed: {field of the answer: the values that the document lists for it}."""
    side = lambda payload, rows=(): payload and {'format': 'XML' if isinstance(payload, str) else 'JSON', 'payload': payload, 'fields': [{'name': n, 'path': n, 'description': d, 'required': r} for n, d, r in rows]}
    answer = side(response)
    if listed:
        answer['fields'] = [{'name': name, 'path': name, 'enum': values} for name, values in listed.items()]
    return post(client, 'onboard', {'preset': preset, 'run_tests': False, 'request': side(request, fields), 'response': answer, 'errorResponse': side(failed)})


rows = lambda side: {r['target_field']: r for r in side['result']['mappings']}
sources = lambda side: {name: r['source_field'] or r.get('rule', '') for name, r in rows(side).items()}


# ---------------------------------------------------------------- requests

def test_a_payment_takes_its_account_from_the_order_details(client):  # noqa: F811
    """Our request keeps what the customer typed in orderDetails, and that is empty until a partner needs something."""
    data = built(client, 'energy', 'Token Purchase')
    assert sources(data['request']) == {'requestId': 'txn.ref', 'meterNumber': 'orderDetails.accountNumber', 'amount': 'payer.txnAmount.total', 'currency': 'payer.txnAmount.currency', 'payer.msisdn': 'payer.account.details.msisdn'}
    assert data['request']['source']['orderDetails'] == {'accountNumber': '04127765512'}
    assert not any(r.get('check') for r in rows(data['request']).values()) and data['open'] == []


@pytest.mark.parametrize('form', ['md', 'xlsx', 'pdf', 'openapi.yaml', 'postman.json'])
def test_the_form_of_the_document_changes_nothing(client, form):  # noqa: F811
    assert sources(built(client, 'energy', 'Token Purchase', form)['request']) == sources(built(client, 'energy', 'Token Purchase')['request'])


def test_the_description_says_what_a_name_does_not(client):  # noqa: F811
    request = {'p1': 'A-1', 'p2': '7781', 'p3': 250, 'p4': '0733000111'}
    fields = [('p1', 'Unique reference of the payment', True), ('p2', 'Number printed on the meter', True), ('p3', 'Amount paid by the customer', True), ('p4', 'Phone number that receives the token', False)]
    data = onboard(client, 'ProcessTxn', request | {'meterNo': '99'}, fields=fields)
    found = rows(data['request'])
    assert [found[p]['source_field'] for p in ('p1', 'p3', 'p4')] == ['txn.ref', 'payer.txnAmount.total', 'payer.account.details.msisdn']
    assert found['p1']['reason'] == 'The document says: “Unique reference of the payment”' and not found['p1']['check']


def test_what_only_the_customer_knows_is_asked_for(client):  # noqa: F811
    """A package from the document's example would be bought for everybody, so our request has to carry it."""
    data = onboard(client, 'ProcessTxn', {'txnId': 'T1', 'smartcard': '7012', 'amount': 5, 'package_code': 'FAM', 'months': 1})
    found = rows(data['request'])
    assert (found['package_code']['source_field'], found['months']['source_field']) == ('orderDetails.packageCode', 'orderDetails.months')
    assert found['package_code']['check'] and 'was added to our request' in found['package_code']['reason'] and '"FAM"' not in data['request']['result']['template']
    assert data['request']['source']['orderDetails'] == {'accountNumber': '7012', 'packageCode': 'FAM', 'months': 1}


def test_a_bill_beside_its_customer_has_a_place_of_its_own(client):  # noqa: F811
    found = sources(onboard(client, 'ProcessTxn', {'txnId': 'T1', 'customerNumber': 'C-9', 'invoiceNumber': 'INV-7', 'amount': 5})['request'])
    assert (found['customerNumber'], found['invoiceNumber']) == ('orderDetails.accountNumber', 'orderDetails.invoiceNumber')


def test_a_list_that_we_do_not_send_is_added_whole(client):  # noqa: F811
    data = onboard(client, 'ProcessTxn', {'orderId': 'O-1', 'amount': 5, 'items': [{'sku': 'A', 'qty': 2}, {'sku': 'B', 'qty': 1}]})
    assert data['request']['source']['orderDetails']['items'] == [{'sku': 'A', 'qty': 2}, {'sku': 'B', 'qty': 1}]
    assert '<#list' in data['request']['result']['template'] and rows(data['request'])['items.0.sku']['source_field'] == 'orderDetails.items.0.sku'


def test_a_new_customer(client):  # noqa: F811
    request = {'surname': 'Akello', 'otherNames': 'Grace', 'msisdn': '256770000111', 'dateOfBirth': '1994-02-11', 'idNumber': 'CM94001', 'address': {'line1': 'Plot 4', 'city': 'Gulu'}}
    found = sources(onboard(client, 'CreateAccount', request)['request'])
    assert found == {'surname': 'customer.lastName', 'otherNames': 'customer.firstName', 'msisdn': 'customer.msisdn', 'dateOfBirth': 'customer.dateOfBirth', 'idNumber': 'customer.idNumber',
                     'address.line1': 'customer.addressLine1', 'address.city': 'customer.addressCity'}
    assert sources(onboard(client, 'CreateAccount', {'name': 'Grace Akello', 'phone': '256770000111'})['request'])['name'] == '@text:{customer.firstName} {customer.lastName}'


@pytest.mark.parametrize('preset, field, ours', [('LookupDetails', 'numero', 'customerReferenceNo'), ('AccountStatus', 'loginName', 'account.accountNumber'), ('TxnStatus', 'id', 'transactionId')])
def test_the_only_field_of_an_enquiry_says_which_one_it_is_about(client, preset, field, ours):  # noqa: F811
    assert sources(onboard(client, preset, {field: 'x9912'})['request'])[field] == ours


def test_who_calls_is_no_customer(client):  # noqa: F811
    """A login with a password beside it is ours. The value in the document is an example, so a person has to enter the real one."""
    data = onboard(client, 'LookupDetails', {'login': 'demo', 'password': 'x', 'meter': '7781'})
    found = rows(data['request'])
    assert (found['meter']['source_field'], found['login']['source_field']) == ('customerReferenceNo', '')
    assert found['login']['check'] and found['login']['reason'] == EXAMPLE and 'login' in data['open'] and 'meter' not in data['open']


def test_a_field_without_an_example_gets_one(client):  # noqa: F811
    """A field table often shows no values. Our own example has to pass the checks that come from the same table."""
    data = onboard(client, 'LookupDetails', {'branchCode': '', 'pageSize': 0, 'meterNo': ''}, fields=[('branchCode', 'Code of the branch', True), ('pageSize', '', True), ('meterNo', 'Meter of the customer', True)])
    example = data['request']['source']
    assert sources(data['request']) == {'branchCode': 'customerParameters.branchCode', 'pageSize': 'customerParameters.pageSize', 'meterNo': 'customerReferenceNo'}
    assert example['customerParameters']['branchCode'] and example['customerReferenceNo']


def test_what_is_added_fits_what_the_partner_allows(client):  # noqa: F811
    side = {'format': 'JSON', 'payload': {'meterNo': '7781', 'tariffClass': '', 'units': 0},
            'fields': [{'name': 'tariffClass', 'path': 'tariffClass', 'type': 'string', 'enum': ['T1', 'T2'], 'required': True}, {'name': 'units', 'path': 'units', 'type': 'number', 'required': True}]}
    source = post(client, 'onboard', {'preset': 'ProcessTxn', 'run_tests': False, 'request': side})['request']['source']
    assert source['orderDetails']['tariffClass'] == 'T1' and isinstance(source['orderDetails']['units'], (int, float))


def test_a_switch_is_no_account(client):  # noqa: F811
    found = sources(onboard(client, 'ProcessTxn', {'meterNo': '7781', 'debtorAccountRelease': True, 'amount': 5})['request'])
    assert found['meterNo'] == 'orderDetails.accountNumber' and found['debtorAccountRelease'] == 'orderDetails.debtorAccountRelease'


def test_a_count_is_no_amount(client):  # noqa: F811
    assert sources(onboard(client, 'ProcessTxn', {'meterNo': '7781', 'recvWindow': 5000})['request'])['recvWindow'] == 'orderDetails.recvWindow'


def test_a_moment_as_a_number(client):  # noqa: F811
    """"timestamp": 0 in a sample wants a number, and ours is written as 2026-01-01T00:00:00.000Z."""
    row = rows(onboard(client, 'ProcessTxn', {'meterNo': '7781', 'amount': 5, 'timestamp': 0})['request'])['timestamp']
    assert row['source_field'] == 'txn.ts' and row['format'].endswith('XXX>epoch milliseconds') and row['check']


def test_lists_in_a_list_that_is_added(client):  # noqa: F811
    """What an item shows no field of is left out, and items that are built in another way too: a list has one form."""
    orders = [{'sku': '', 'qty': 2, 'parts': [{'part': {}}], 'note': {}}, {'sku': 'B', 'qty': 1, 'parts': [], 'note': {}}, {'bundle': 'X'}]
    added = onboard(client, 'ProcessTxn', {'meterNo': '7781', 'amount': 5, 'orders': orders})['request']['source']['orderDetails']['orders']
    assert [list(one) for one in added] == [['sku', 'qty'], ['sku', 'qty']] and added[0]['sku']


# ---------------------------------------------------------------- answers

def status_of(data):
    row = rows(data['response'])['status']
    return row.get('rule') or row['source_field'], bool(row.get('check'))


@pytest.mark.parametrize('preset, good, failed, expected', [
    ('ProcessTxn', {'responseCode': '00', 'receipt': 'R1'}, {'responseCode': '51'}, 'SUCCESS when responseCode is 00, otherwise FAILED'),
    ('ProcessTxn', {'codeRetour': '00', 'recu': 'R1'}, None, 'SUCCESS when codeRetour is 00, otherwise FAILED'),
    ('ProcessTxn', {'Ack': {'TrxStsCode': '7101'}}, None, 'SUCCESS when TrxStsCode is 7101, otherwise FAILED'),
    ('ProcessTxn', {'posted': True, 'receiptNumber': 'R1'}, {'posted': False, 'error': 'x'}, 'SUCCESS when posted is true, otherwise FAILED'),
    # No result code: what only a good answer has.
    ('ProcessTxn', {'requestId': '1', 'receiptNumber': 'R1'}, {'requestId': '1', 'error': 'x'}, 'SUCCESS when receiptNumber is not empty, otherwise FAILED'),
    ('CreateAccount', {'memberNumber': 'M1'}, None, 'SUCCESS when memberNumber is not empty, otherwise FAILED'),
    # The state of a bill or an account says nothing about the call.
    ('LookupDetails', {'status': 'UNPAID', 'amount': 5}, {'status': 'NOT_FOUND'}, 'FAILED when status is NOT_FOUND, otherwise SUCCESS'),
    ('AccountStatus', {'state': 'SUSPENDED'}, None, 'SUCCESS when state is not empty, otherwise FAILED'),
    # Samples that were made from a schema have false and nothing everywhere.
    ('ProcessTxn', {'message': '', 'status': False, 'data': {'id': 'A1'}}, {'message': '', 'status': False, 'data': ''}, 'SUCCESS when status is true, otherwise FAILED'),
    ('ProcessTxn', {'error': False, 'receipt': 'R1'}, {'error': True}, 'SUCCESS when error is false, otherwise FAILED'),
])
def test_which_answers_are_good(client, preset, good, failed, expected):  # noqa: F811
    assert status_of(onboard(client, preset, response=good, failed=failed))[0] == expected


def test_pending_is_never_a_success(client):  # noqa: F811
    rule, check = status_of(onboard(client, 'ProcessTxn', response={'state': 'PENDING', 'message': 'We are working on it'}))
    assert rule == 'SUCCESS when state is one of SUCCESS, SUCCESSFUL, COMPLETED, PAID, OK, PENDING when state is PENDING, otherwise FAILED' and check
    found = rows(onboard(client, 'TxnStatus', response={'code': '0', 'transactionState': 'PAID_OUT'})['response'])
    assert found['transactionStatus']['rule'] == 'COMPLETED when transactionState is PAID_OUT, PENDING when transactionState is one of PENDING, PROCESSING, IN_PROGRESS, otherwise FAILED'


def test_our_code_and_text_follow_the_status(client):  # noqa: F811
    found = rows(onboard(client, 'ProcessTxn', response={'resultCode': 0, 'receipt': 'R1'}, failed={'resultCode': 7})['response'])
    assert (found['code']['rule'], found['message']['rule']) == ('200 when resultCode is 0, otherwise 400', 'Success when resultCode is 0, otherwise Failed')
    # The partner's own text is better than ours.
    assert rows(onboard(client, 'ProcessTxn', response={'resultCode': 0, 'resultDesc': 'Accepted'})['response'])['message']['rule'].startswith('resultDesc')


def test_only_the_status_is_looked_at(client):  # noqa: F811
    """Code and message depend on the same condition, so that one question is enough. Only the code for PENDING is a proposal, because our example has none."""
    found = rows(onboard(client, 'ProcessTxn', response={'state': 'PENDING', 'note': 'x'})['response'])
    assert [found[name]['check'] for name in ('status', 'code', 'message')] == [True, True, False] and found['code']['reason'].startswith(reply_outcome.WITH_STATUS) and '202' in found['code']['reason']
    found = rows(onboard(client, 'ProcessTxn', response={'state': 'DONE', 'note': 'x'})['response'])
    assert [found[name]['check'] for name in ('code', 'message')] == [False, False] and found['code']['reason'] == reply_outcome.WITH_STATUS


def test_the_state_of_an_account_is_passed_on(client):  # noqa: F811
    found = rows(onboard(client, 'AccountStatus', response={'resultCode': 0, 'membershipStatus': 'LAPSED'}, failed={'resultCode': 9})['response'])
    assert (found['accountStatus']['source_field'], found['status']['rule']) == ('membershipStatus', 'SUCCESS when resultCode is 0, otherwise FAILED')
    assert rows(onboard(client, 'AccountStatus', response={'result': True})['response'])['accountStatus']['rule'] == 'ACTIVE when result is true, otherwise INACTIVE'


def test_a_documented_result_code_is_quoted(client):  # noqa: F811
    row = rows(built(client, 'energy', 'Token Purchase')['response'])['status']
    assert row['rule'] == 'SUCCESS when responseCode is 00, otherwise FAILED' and row['reason'].startswith('The document says: “') and not row['check']


def test_an_answer_that_only_has_a_list(client):  # noqa: F811
    data = onboard(client, 'LookupDetails', response={'tariffs': [{'code': 'A', 'price': 5}]})
    assert status_of(data) == ('SUCCESS when code is there, otherwise FAILED', True) and data['open'] == ['status']  # Nothing in it is no success.


STATES = {'status': ['pending', 'unconfirmed', 'succeeded', 'failed', 'expired']}


def test_the_document_lists_what_a_state_can_be(client):  # noqa: F811
    """The sample of a schema shows the first value of the list, and that is often the one for pending."""
    data = onboard(client, 'ProcessTxn', response={'id': '', 'status': 'pending'}, listed=STATES)
    assert status_of(data) == ('SUCCESS when status is succeeded, PENDING when status is one of pending, unconfirmed, otherwise FAILED', False)
    assert data['response']['source']['status'] == 'succeeded'
    found = rows(onboard(client, 'TxnStatus', response={'id': '', 'status': 'pending'}, listed=STATES)['response'])
    assert found['transactionStatus']['rule'] == 'COMPLETED when status is succeeded, PENDING when status is one of pending, unconfirmed, otherwise FAILED'


@pytest.mark.parametrize('listed, wins, waits', [
    (['PENDING', 'SUCCESS', 'FAILED'], ['SUCCESS'], ['PENDING']),
    (['ACCEPTED', 'COMPLETED', 'REJECTED'], ['COMPLETED'], ['ACCEPTED']),  # Accepted is only on its way when there is a word for done.
    (['ACCEPTED', 'REJECTED'], ['ACCEPTED'], ['PENDING', 'PROCESSING', 'IN_PROGRESS']),
    (['AcceptedSettlementInProcess', 'AcceptedSettlementCompleted', 'Rejected'], ['AcceptedSettlementCompleted'], ['AcceptedSettlementInProcess']),
    (['PAYMENT_STATUS_UNSPECIFIED', 'PAYMENT_STATUS_PAID', 'PAYMENT_STATUS_UNPAID', 'PAYMENT_STATUS_PARTIALLY_PAID'], ['PAYMENT_STATUS_PAID'], ['PAYMENT_STATUS_UNSPECIFIED']),
    (['Completed', 'CompletedWithErrors', 'InProgress'], ['Completed'], ['InProgress'])])
def test_values_that_a_document_lists(listed, wins, waits):
    assert reply_outcome.meanings(listed[0], {value: value for value in listed}) == (wins, waits)


def test_a_payment_that_is_pending_is_no_success(client):  # noqa: F811
    """It has a transaction number already, and that says nothing."""
    rule, check = status_of(onboard(client, 'ProcessTxn', response={'transactionId': 'T1', 'status': 'PENDING'}))
    assert rule == 'SUCCESS when status is one of SUCCESS, SUCCESSFUL, COMPLETED, PAID, OK, PENDING when status is PENDING, otherwise FAILED' and check
    # A new customer whose account still has to be activated was created.
    assert status_of(onboard(client, 'CreateAccount', response={'memberNumber': 'M1', 'status': 'PENDING'}))[0] == 'SUCCESS when memberNumber is not empty, otherwise FAILED'


def test_what_only_a_failed_answer_has(client):  # noqa: F811
    good = {'tariffs': [{'code': 'A', 'price': 5}]}
    data = onboard(client, 'LookupDetails', response=good, failed={'error': {'code': 'E1', 'message': 'Not found'}})
    assert status_of(data) == ('FAILED when code is not empty, otherwise SUCCESS', True)
    assert data['response']['source'] == {**good, 'error': {'code': '', 'message': ''}} and '“code” is only in the failed answer' in data['response']['result']['warnings'][-1]
    envelope = lambda body: f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Header/><s:Body>{body}</s:Body></s:Envelope>'
    data = onboard(client, 'LookupDetails', response=envelope('<answer><ids><id>77</id></ids></answer>'), failed=envelope('<s:Fault><faultcode>s:Server</faultcode><faultstring>Down</faultstring></s:Fault>'))
    assert status_of(data)[0] == 'FAILED when faultcode is not empty, otherwise SUCCESS' and 'Fault' in data['response']['source']


def test_samples_without_values(client):  # noqa: F811
    """An OpenAPI file without examples only has names. The example that is tried gets a value where the rule looks."""
    data = onboard(client, 'ProcessTxn', response={'transactionId': '', 'narration': ''}, failed={'error': ''})
    assert status_of(data) == ('SUCCESS when transactionId is not empty, otherwise FAILED', True) and data['response']['source']['transactionId']


def test_the_reference_of_the_partner_is_not_our_own(client):  # noqa: F811
    request = {'meterNo': '7781', 'reference': 'R1', 'amount': 5}
    found = rows(onboard(client, 'ProcessTxn', request, {'status': 'SUCCESS', 'reference': 'R1', 'operator_reference': 'OP-9'})['response'])
    assert (found['partnerReference']['source_field'], found['partnerReference']['reason']) == ('operator_reference', reply_outcome.OWN)
    found = rows(onboard(client, 'ProcessTxn', response={'status': 'SUCCESS', 'transactionId': 'txn_1', 'processorTransactionId': 'pi_2'})['response'])
    assert found['partnerReference']['source_field'] == 'transactionId' and found['partnerReference']['check']
    found = rows(onboard(client, 'ProcessTxn', response={'success': True, 'paymentId': 1, 'transactionUuid': 'x-1'})['response'])
    assert found['partnerReference']['source_field'] == '=' and found['partnerReference']['check'] and found['partnerReference']['suggestions'] == ['paymentId', 'transactionUuid']


def test_names_that_mean_something_else(client):  # noqa: F811
    found = rows(onboard(client, 'ProcessTxn', response={'status': 'SUCCESS', 'data': {'productCode': 'INS', 'amount': 5, 'description': 'Order 12'}})['response'])
    assert (found['code']['rule'], found['message']['rule']) == ('200 when status is SUCCESS, otherwise 400', 'Success when status is SUCCESS, otherwise Failed')
    assert rows(onboard(client, 'ProcessTxn', response={'code': '00', 'amount': 5, 'description': 'Approved'})['response'])['message']['rule'].startswith('description')
    # The state of an address is no result.
    assert status_of(onboard(client, 'LookupDetails', response={'FirstName': 'A', 'City': 'B', 'State': ''}))[0] != 'State'


def test_an_empty_header_of_soap_is_no_question(client):  # noqa: F811
    request = '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Header/><s:Body><pay><meterNo>7781</meterNo><amount>5</amount></pay></s:Body></s:Envelope>'
    assert onboard(client, 'ProcessTxn', request)['open'] == []


def test_an_answer_in_xml_that_only_has_a_list(client):  # noqa: F811
    """<ids><id>: one item in the sample, and still a list."""
    data = onboard(client, 'LookupDetails', response='<answer><ids><id>77</id></ids></answer>')
    assert data['problems'] == {} and status_of(data) == ('=SUCCESS', True)


# ---------------------------------------------------------------- the parts

@pytest.mark.parametrize('text, part', [
    ('Number printed on the meter', 'account'), ('Login name of the subscriber', 'account'), ('Number of the bill that was paid', 'account'), ('Numéro du compteur du client', 'account'),
    ('Unique transaction reference of the partner', 'reference'), ('Amount paid by the customer', 'amount'), ('Phone number that receives the token', 'phone'), ('Name of the customer', 'customer name'),
    ('Number of passengers', ''), ('ID of the terminal where the customer pays', ''), ('Code given by the partner', ''), ('Name of the bank', ''), ('Total amount due', ''), ('', '')])
def test_a_description_names_the_part(text, part):
    assert roles.by_description(text)[0] == part


def test_parts_of_a_name():
    both = [('customer', 'surname'), ('customer', 'otherNames'), ('customer', 'idNumber')]
    assert [roles.part_of_name(one, both) for one in both] == ['last', 'first', '']
    assert [roles.part_of_name(one, [('nom',), ('prenom',)]) for one in (('nom',), ('prenom',), ('payee', 'surname'))] == ['last', 'first', '']


def test_outcome_words_are_not_the_reference_of_the_partner():
    pool = {'TrxStsCode': (('TrxStsCode',), '7101')}
    assert matching.find(('partnerReference',), 'REF0001', pool, matching.Samples(pool))[0] == ''


def test_nothing_is_decided_without_a_status_of_ours():
    assert reply_outcome.settle(None, {'a': 1}, {'b': 2}, {}, {'id': 'x'}) == {}


def test_a_number_that_the_partner_gave_us_before(client):  # noqa: F811
    """Payments in two steps: the lookup gives a number, and the payment has to bring it back. Our own reference would be refused."""
    fields = [('transactionId', 'Transaction ID returned by the validation call', True), ('requestRef', 'Your unique reference', True)]
    data = onboard(client, 'ProcessTxn', {'transactionId': 'VAL-9', 'requestRef': 'A-1', 'meterNo': '7781', 'amount': 5}, fields=fields)
    found = rows(data['request'])
    assert found['transactionId']['source_field'] == 'orderDetails.transactionId' and found['requestRef']['source_field'] == 'txn.ref'
    assert found['transactionId']['check'] and found['transactionId']['reason'].startswith('The document says: “Transaction ID returned by the validation call”')


@pytest.mark.parametrize('text, before', [
    ('Returned from Biller Items as paymentCode', True), ('Our reference of the quotation', True), ('ID generated by Acme', True), ('BILL-generated ID of the bill', True), ('Reference from the previous step', True),
    ('Your unique reference', False), ('Unique ID generated by the client', False), ('Reference of the payment', False), ('Amount paid', False), ('', False)])
def test_who_gave_the_number(text, before):
    assert billing_terms.from_before(text) == before


# ---------------------------------------------------------------- what decides, and what goes with it

def test_the_field_that_says_received_or_the_reason_gives_both(client):  # noqa: F811
    item = post(client, 'documents', {'filename': 'fees.md', 'content': __import__('base64').b64encode(b'''# Highland Fees

## Fee Payment
Pays the fees of a student.

POST https://uat.highland.example/fees/pay

```
{"admissionNo": "ADM/1", "fee": 1500, "ref": "x1"}
```

| Field | Description |
|---|---|
| response | RECEIVED when it was booked, otherwise the reason |

Response:

```
{"response": "RECEIVED", "slip": "SL1"}
```
''').decode()})['operations'][0]
    data = post(client, 'onboard', {'preset': 'ProcessTxn', 'plan': item['plan'], 'run_tests': False, **{k: item[k] for k in ('request', 'response', 'errorResponse')}})
    found = rows(data['response'])
    assert found['status']['rule'] == 'SUCCESS when response is RECEIVED, otherwise FAILED'
    assert 'response' in found['message']['rule'] and '${(body.response?json_string)!}' in data['response']['result']['template']


def test_an_answer_that_only_has_the_customer_worked_when_it_has_one(client):  # noqa: F811
    data = onboard(client, 'LookupDetails', {'phoneNumber': '705000003'}, {'ACCOUNT_NUMBER': '1100000854', 'CLIENT_NAME': 'DOE JANE ATIM'})
    found = rows(data['response'])
    assert found['status']['rule'] == 'SUCCESS when CLIENT_NAME is not empty, otherwise FAILED' and found['status']['check']
    assert (found['customer.name']['source_field'], found['customer.accountNumber']['source_field']) == ('CLIENT_NAME', 'ACCOUNT_NUMBER')
