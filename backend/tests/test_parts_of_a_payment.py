"""What a field is in a payment, for names nobody has seen before: from the thing it is about, from what is left over, and from who it belongs to."""
import json

import pytest

from app.schemas.workbench import ChangeRequest, DraftRequest, Part
from app.services import presets, template_work
from app.transformations import conversions, matching, meaning, roles
from app.transformations.structure import opposite, party
from app.transformations.template_outline import moment_of
from tests.partner_payloads import A, B, D, H, LOOK, N, P, PAY, R, REPLY, T, X
from tests.test_smart_templates import part_of, work  # noqa: F401

PLAIN_ANSWERS = True  # See conftest.py.

SAME = {R: {R, 'txn.externalId'}, B: {B, '=', 'payee.payAddress', 'payee.name'}, 'c': {'=', 'payer.countryCode', 'payee.countryCode', 'txn.countryCode'}, 'customerReferenceNo': {'customerReferenceNo', 'customerParameters.user_id', 'customerParameters.accountNumber'},
        'tenantId': {'tenantId', '='}, '@now': {'@now'}, '?id': {'?', '@now'}, '?=': {'?', '='}, '?A': {'?', A}, '?P': {'?', P}, '?R': {'?', R, N}, '?X': {'?', X}, D: {D, '@now'}}


def judge(rows, truth):
    """(right, wrong and said to be sure, wrong but shown to be looked at, left open) of a side."""
    right, wrong, shown, left = 0, [], [], []
    for row in rows:
        want = truth.get(row['target_field'], '?')
        got = '!' + row['rule']['branches'][0]['field'] if row.get('rule') else {'field': row['source_field'], 'now': '@now', 'fixed': '?' if row.get('check') or not row['source_field'][1:] else '='}.get(row['kind'], row['kind'])
        if row.get('check') and 'was added to our request: the partner needs it' in row['reason']:
            got = '?'  # It is there, and waits for somebody who knows.
        if row['target_field'] in ('code', 'message') and want.lstrip('?')[:1] in ('', '!') and (row.get('rule') or got.lower().endswith(('code', 'code_erreur'))):
            got = want  # Goes with our status, or is the code that says the same.
        fits = row['target_field'] in ('code', 'message') and got[:1] == '!' and got[1:] in want.split('|') or row['source_field'] == '=null' and want[0] == '?' or got in SAME.get(want, {want}) or got in want.split('|') or want[0] == '!' and got == want[1:] or want[0] == '?' and (got == want[1:] or got == '=' and not row['source_field'][1:])
        if fits:
            right += 1
        else:
            (left if got == '?' else shown if row.get('check') else wrong).append(f"{row['target_field']}: {got}, not {want}")
    return right, wrong, shown, left


def test_partners_are_understood_without_having_been_learned(work):  # noqa: F811
    build, _ = work
    right, wrong, shown, left = 0, [], [], []
    for kind, preset, sets in (('request', 'ProcessTxn', PAY), ('request', 'LookupDetails', LOOK), ('response', 'ProcessTxn', REPLY), ('response', 'LookupDetails', REPLY)):
        for name, (payload, truth) in sets.items():
            found = judge(build(**{kind: json.dumps(payload)}, preset=preset)['sides'][kind]['rows'], truth)
            right += found[0]
            for all_, some in ((wrong, found[1]), (shown, found[2]), (left, found[3])):
                all_ += [f'{name}, {line}' for line in some]
    # The few that are wrong are open to argument, such as a name that comes in two parts.
    assert len(wrong) <= 3, wrong
    assert right >= .95 * (right + len(wrong) + len(shown) + len(left)), (right, wrong, shown, left)


def test_the_right_standard_api_is_chosen_from_the_parts(work):  # noqa: F811
    build, _ = work
    chosen = {name: build(request=json.dumps(payload))['preset']['id'] for name, (payload, _) in {**PAY, **LOOK}.items()}
    assert {name for name in PAY if chosen[name] != 'ProcessTxn'} == set() == {name for name in LOOK if chosen[name] != 'LookupDetails'}
    assert presets.by_parts({'transactionId': 'x', 'partnerCode': 'y'}, 'JSON') == 'TxnStatus' and presets.by_parts({'firstName': 'x', 'email': 'a@b.co', 'address': 'y', 'phone': '0780000000'}, 'JSON') == 'CreateAccount'


@pytest.mark.parametrize('name,part', [
    ('meterSerial', 'account'), ('pupil_reg_no', 'account'), ('abonne.reference', 'account'), ('BillCtrNum', 'account'), ('codeClient', 'account'), ('login_client', 'account'), ('CDTRACCT', 'account'), ('customer.id', 'account'),
    ('uniqueNo', 'reference'), ('PspReceiptNumber', 'reference'), ('clientTransactionId', 'reference'), ('customerTransactionId', 'reference'), ('id_operation', 'reference'), ('our_ref', 'reference'), ('ENDTOENDID', 'reference'),
    ('amtTendered', 'amount'), ('INSTDAMT', 'amount'), ('montantePago', 'amount'), ('kiasiKilicholipwa', 'amount'), ('vendDateTime', 'date'), ('dob', 'other date'), ('billDueDate', 'other date'),
    ('clientId', 'caller'), ('auth.user', 'caller'), ('vendorCode', 'caller'), ('debitAccount', 'own account'), ('accountName', 'customer name'), ('firstName', 'part of a name'), ('paymentCode', ''), ('operationType', ''), ('accountType', '')])
def test_what_a_name_is_about(name, part):
    assert roles.by_name(tuple(name.split('.')))[0] == part


def test_abbreviations_and_word_order():
    # Without its vowels, a word is still the word.
    assert [meaning.words(n)[0] for n in ('CHNL_ID', 'BLR_ID', 'mtr', 'cstmr_no', 'RCPT_NO')] == ['channel', 'biller', 'meter', 'customer', 'receipt']
    # codeClient is French and the number of a customer. clientCode is English and a system that calls.
    assert meaning.words('codeClient') == ('code', 'customer') and meaning.words('clientCode') == ('client', 'code') and meaning.words('nomPrenom') == ('name', 'full') and meaning.words('TermId') == ('terminal', 'id')
    assert meaning.words('prepaid') == ('prepaid',) and meaning.words('validate') == ('validate',)


def test_a_customer_is_never_the_biller_and_a_customer_number_never_a_payment():
    assert party(('client', 'nom')) == 'pays' == party(('payerName',)) and party(('payee', 'name')) == 'is paid' == party(('merchantName',)) and party(('orderDetails', 'accountNumber')) == '' == party(('customerBillerId',))
    assert opposite(('customer_name',), ('payee', 'name')) and not opposite(('customer_name',), ('orderDetails', 'customerName')) and not opposite(('receiver', 'code'), ('payee', 'code'))
    assert roles.clash(('requestId',), ('customerReferenceNo',)) and roles.clash(('studentName',), ('orderDetails', 'accountNumber')) and not roles.clash(('customerId',), ('payer', 'account', 'details', 'msisdn'))


def test_what_is_left_over_is_worked_out(work):  # noqa: F811
    build, _ = work
    rows = {row['target_field']: row for row in build(request='{"policyNo": "P-1", "premium": "15000", "payerPhone": "0780000000", "vref": "8871", "term": 12}', preset='ProcessTxn')['sides']['request']['rows']}
    # Nobody calls it an amount, but nothing else can be it.
    assert rows['premium']['source_field'] == T and not rows['premium']['check'] and 'Nothing else' in rows['premium']['reason']
    assert rows['term']['check'] and rows['term']['source_field'] == 'orderDetails.term'
    # A bill number is the account only while there is nothing better.
    rows = {row['target_field']: row for row in build(request='{"meterNo": "1", "billNo": "7", "amount": 5}', preset='ProcessTxn')['sides']['request']['rows']}
    assert rows['meterNo']['source_field'] == A and not rows['meterNo']['check'] and rows['billNo']['check'] and rows['billNo']['source_field'] == 'orderDetails.billNo'
    # With no customer at all, what looked like the code of the biller may be it.
    rows = {row['target_field']: row for row in build(request='{"billersCode": "1111", "amount": 5, "request_id": "x"}', preset='ProcessTxn')['sides']['request']['rows']}
    assert rows['billersCode']['check'] and 'which customer' in rows['billersCode']['reason']


def test_a_lookup_without_a_reference_gets_a_new_number(work):  # noqa: F811
    build, _ = work
    side = build(request='{"meterNumber": "1", "requestId": "8812", "timestamp": "2026-12-22T10:00:00"}', preset='LookupDetails')['sides']['request']
    rows = {row['target_field']: row for row in side['rows']}
    assert rows['requestId']['source_field'] == '@now:epoch milliseconds' and rows['requestId']['check'] and '.now?long?c' in side['template']
    assert rows['timestamp']['source_field'] == "@now:yyyy-MM-dd'T'HH:mm:ss" and not rows['timestamp']['check']


@pytest.mark.parametrize('code,pattern', [('.now?string("yyyyMMdd")?json_string', 'yyyyMMdd'), (".now?datetime?string['dd/MM/yyyy']", 'dd/MM/yyyy'), ('(.now?string("yyyy-MM-dd\'T\'HH:mm:ss"))?xml', "yyyy-MM-dd'T'HH:mm:ss"), ('.now?long?c', 'epoch milliseconds'), ('(.now?long / 1000)?floor?c', 'epoch seconds'), ('body.x?string("a")', None)])
def test_the_time_of_sending_is_recognised(code, pattern):
    assert moment_of(code) == pattern


def test_replies_with_lists_two_part_names_and_codes_of_their_own(work):  # noqa: F811
    build, _ = work
    def rows(reply):
        return {row['target_field']: row for row in build(response=json.dumps(reply), preset='LookupDetails')['sides']['response']['rows']}
    found = rows({'result': {'code': 200, 'description': 'Accepted'}, 'bills': [{'customerName': 'x', 'dueAmount': '10'}, {'customerName': 'y', 'dueAmount': '20'}]})
    assert found['amountDue']['source_field'] == 'bills.0.dueAmount' and found['amountDue']['check'] and 'first entry of bills' in found['amountDue']['reason']
    assert rows({'customer': {'firstName': 'Jane', 'surname': 'Uwase'}, 'status': 'OK'})['customer.name']['source_field'] == '@text:{customer.firstName} {customer.surname}'
    # 7101 is no code that means success anywhere else, but the text beside it says so.
    found = rows({'StatusCode': '7101', 'StatusDesc': 'Success'})
    assert found['status']['rule']['branches'][0] == {'field': 'StatusCode', 'operator': 'eq', 'value': '7101', 'then': 'SUCCESS'} and found['message']['rule']['branches'][0]['from'] == 'StatusDesc'
    # An unusual word for success is asked, not copied, and 1 means yes in a field called success.
    assert rows({'status': 'delivered'})['status']['rule']['branches'][0]['value'] == 'delivered' and rows({'success': 1})['status']['rule']['branches'][0]['value'] == '1'
    # Our own reference that comes back is not the reference of the partner.
    echo = build(response='{"code": "00", "requestId": "x", "transactionId": "y"}', preset='ProcessTxn')['sides']['response']['rows']
    assert {row['target_field']: row['source_field'] for row in echo}['partnerReference'] == 'transactionId'


def test_a_code_that_many_fields_hold_proves_nothing():
    sources = {'payer.type': (('payer', 'type'), 'MOBILE'), 'meta.channel': (('meta', 'channel'), 'selfcare')}
    assert matching.find(('canal',), 'MOBILE', sources, matching.Samples(sources), None, 'REQUEST')[0] == 'meta.channel'
    assert matching.find(('PaymentMode',), 'MOBILE', sources, matching.Samples(sources), None, 'REQUEST')[0] == ''
    # Every system has its own types. Ours is only right when both samples show the same.
    kinds = {'txn.txnType': (('txn', 'txnType'), 'MERCHPAY')}
    assert not matching.find(('TransactionType',), 'PayBill', kinds, matching.Samples(kinds), None, 'REQUEST')[0] and matching.find(('TransactionType',), 'MERCHPAY', kinds, matching.Samples(kinds), None, 'REQUEST')[0]


def test_ten_and_a_thousand_are_not_cents():
    assert conversions.propose('1000.00', '10', ('amount',), ('total',)) == ('decimals:2', True) and conversions.propose('1000', '10', ('amount',), ('total',)) is None
    assert conversions.propose('1575', '15.75', ('amount',), ('total',))[0] == 'times:100' and conversions.propose('1000', '10', ('amountInCents',), ('total',)) == ('times:100', True)


# ------------------------------------------------------------------ on the page

def test_what_only_the_customer_knows_becomes_a_field_of_our_request(work):  # noqa: F811
    build, _ = work
    side = build(request='{"smartcard": "1", "bouquetCode": "COMPACT", "amount": 10, "apiKey": "demo-key"}', preset='ProcessTxn')['sides']['request']
    rows = {row['target_field']: row for row in side['rows']}
    # It is in our request already, and waits for somebody who knows. A key is asked for beside the request.
    assert rows['bouquetCode']['source_field'] == 'orderDetails.bouquetCode' and rows['bouquetCode']['check'] and rows['apiKey'].get('ask') == 'addProps.apiKey' and not rows['amount']['check']
    asked = template_work.change(ChangeRequest(part=part_of(side), changes=[{'target': 'apiKey', 'ask': 'addProps.apiKey'}]))
    assert json.loads(asked['source'])['orderDetails'] == {'accountNumber': '1', 'bouquetCode': 'COMPACT'} and asked['properties'] == {'apiKey': 'demo-key'}
    # A secret is passed with the call and no longer stands in the template.
    assert 'demo-key' not in asked['template'] and {row['target_field']: row['source_field'] for row in asked['rows']}['apiKey'] == 'addProps.apiKey'


def test_a_new_field_is_filled_by_itself(work):  # noqa: F811
    build, _ = work
    side = build(request='{"meterNo": "1", "amount": 10}', preset='ProcessTxn')['sides']['request']
    added = template_work.change(ChangeRequest(part=part_of(side), changes=[{'add': 'transactionDate'}, {'add': 'wibble'}]))
    rows = {row['target_field']: row for row in added['rows']}
    assert rows['transactionDate']['source_field'] == D and rows['wibble']['check'] and rows['wibble']['source_field'] == '='


def test_only_the_line_that_changed_is_different(monkeypatch):
    live = '<#assign body = JsonUtils.getJsonAsMap(input)>\n{\n  "a": "$body.request.a",\n  "b": "$body.request.b"\n}\n'
    record = {'flowName': 'acme-ke-Pay', 'tenantId': 'KE', 'url': 'https://acme.example', 'requestTemplate': live, 'requestInput': '{"inputRequest": {"a": "1", "b": "2"}}', 'requestTransformationType': 'JSONTOJSON'}
    monkeypatch.setattr(template_work.service, 'fetch', lambda *a: record)
    side = template_work.of_record(record)['request']
    changed = template_work.change(ChangeRequest(part=part_of(side), text='set b to X'))
    draft = lambda **more: template_work.draft(DraftRequest(opco='KE', parts=[Part(**{k: changed[k] for k in Part.model_fields})], params={'id': 'acme-ke-Pay'}, **more))
    said = [(line['kind'], line['text'].strip()) for line in draft()['lines']['request'] if line['kind'] in '+-']
    assert said == [('-', '"b": "$body.request.b"'), ('+', '"b": "X"')] and draft()['bare'] == 1
    # Only when someone asks for it, the others get their braces.
    assert draft(complete=True)['bare'] == 0 and '"a": "${body.request.a}"' in draft(complete=True)['body']['requestTemplate']


def test_names_nobody_has_seen(work):  # noqa: F811
    build, _ = work
    def rows(request, preset='ProcessTxn'):
        return {row['target_field']: row for row in build(request=json.dumps(request), preset=preset)['sides']['request']['rows']}
    # A card is loaded: the value is the amount, its currency is the currency, and the long number is when. The station is none of ours.
    found = rows({'cardNo': '6003', 'loadValue': 100, 'loadCurrency': 'ZMW', 'driverPhone': '260970000000', 'stationId': 'S1', 'loadedAt': 1766390400000, 'gatewayRef': 'x'})
    assert {name: row['source_field'] for name, row in found.items()} == {'cardNo': A, 'loadValue': T, 'loadCurrency': 'payer.txnAmount.currency', 'driverPhone': P, 'stationId': 'orderDetails.stationId', 'loadedAt': D, 'gatewayRef': R}
    assert [name for name, row in found.items() if row['check']] == ['stationId'] and found['loadedAt']['format'].endswith('>epoch milliseconds')
    # Mobile money is no phone, a wallet number is one, and people have many names.
    found = rows({'mobileMoneyRef': 'x', 'walletNumber': '260970000000', 'memberName': 'x', 'memberNo': '1', 'amount': '5'})
    assert [row['source_field'] for row in found.values()] == [R, P, X, A, T] and not any(row['check'] for row in found.values())
    # The one who pays is known by a phone number, and the kind of number is the same every time.
    found = rows({'amount': '5.0', 'currency': 'EUR', 'externalId': '6353636', 'payer': {'partyIdType': 'MSISDN', 'partyId': '256773123454'}})
    assert found['payer.partyId']['source_field'] == P and found['payer.partyIdType']['kind'] == 'fixed' and not any(row['check'] for row in found.values())
    # The number of the message itself, beside what it carries.
    found = rows({'jsonrpc': '2.0', 'method': 'payment.post', 'id': 1, 'params': {'account': '1', 'amount': 5, 'txn': 'x'}})
    assert found['id']['source_field'] == '@now:epoch milliseconds' and found['id']['check'] and found['jsonrpc']['kind'] == found['method']['kind'] == 'fixed'
    # The shortest names there are.
    assert [row['source_field'] for row in rows({'an': '1', 'am': '5', 'ph': '254700000000', 'tx': 'x'}).values()] == [A, T, P, R]


def test_what_goes_with_a_password_is_our_login(work):  # noqa: F811
    build, _ = work
    rows = {row['target_field']: row for row in build(request='{"payerID": "x", "payerPwd": "p", "spId": "7", "spPassword": "q", "smartCardCode": "1", "transactionNo": "x", "customerId": "5", "customerPin": "1"}', preset='ProcessTxn')['sides']['request']['rows']}
    # The login of the example is the one of somebody else, so it is asked for.
    assert rows['payerID']['kind'] == rows['spId']['kind'] == 'fixed' and rows['payerID']['check'] and rows['spId']['check'] and rows['payerPwd']['check'] and rows['spPassword']['check']
    # The PIN of a customer is no login of ours. Of two numbers of the customer, one waits to be looked at.
    assert rows['customerId']['kind'] == 'field' and rows['customerId']['check'] and rows['smartCardCode']['source_field'] == A


def test_what_the_partner_left_empty_stays_empty(work):  # noqa: F811
    build, _ = work
    def rows(request):
        return {row['target_field']: row for row in build(request=json.dumps(request), preset='ProcessTxn')['sides']['request']['rows']}
    found = rows({'MSISDN': '254708374149', 'TransAmount': '10', 'TransID': 'R1', 'BillRefNumber': 'i8', 'OrgAccountBalance': '', 'extraData': '', 'accountNo': '', 'password': '', 'isReversal': False})
    assert not found['OrgAccountBalance']['check'] and found['OrgAccountBalance']['reason'] == matching.EMPTY and not found['extraData']['check'] and not found['isReversal']['check']
    # An account, or a secret, is asked for all the same, and a sample without any values says nothing.
    assert found['accountNo']['source_field'] == A and found['password']['check']
    assert rows({'msisdn': '', 'amount': '', 'extraData': ''})['extraData']['check']


def test_texts_codes_and_names_in_replies(work):  # noqa: F811
    build, _ = work
    def rows(reply):
        return {row['target_field']: row for row in build(response=json.dumps(reply), preset='LookupDetails')['sides']['response']['rows']}
    # The code of a product is not the code that says how it went.
    found = rows({'status': 'success', 'data': {'product_code': 'P1', 'biller_code': 'B1', 'name': 'x', 'customer': '0025'}})
    assert found['code']['rule']['branches'][0]['field'] == 'status' and found['customer.name']['source_field'] == 'data.name'
    # In French the last name is just the name.
    assert rows({'code': '00', 'abonne': {'nom': 'x', 'prenom': 'y', 'police': '1'}})['customer.name']['source_field'] == '@text:{abonne.prenom} {abonne.nom}'
    assert rows({'code': '00', 'abonne': {'nom': 'x', 'police': '1'}})['customer.name']['source_field'] == 'abonne.nom'
    found = rows({'state': 'COMPLETED', 'stateReason': 'done', 'invoice': {'holder': 'x', 'openAmount': '10.00'}})
    assert found['message']['rule']['branches'][0]['from'] == 'stateReason' and not found['message']['check'] and found['amountDue']['source_field'] == 'invoice.openAmount'
    found = rows({'code': '0', 'errorDescription': 'x', 'saldoDevedor': 5})
    assert found['message']['rule']['branches'][0]['from'] == 'errorDescription' and found['message']['check'] and found['amountDue']['source_field'] == 'saldoDevedor'


@pytest.mark.parametrize('target,format,sample', [
    ({'transaction_time': '22-12-2026 10:00'}, 'dd-MM-yyyy HH:mm', '22-12-2026 14:30'), ({'transDate': '20261222'}, 'yyyyMMdd', '20261222'), ({'transTime': '101530'}, 'HHmmss', '143000'), ({'txnTime': '10:15:30'}, 'HH:mm:ss', '14:30:00'),
    ({'date': '21/12/26'}, 'dd/MM/yy', '22/12/26'), ({'when': '2026-12-22T10:00'}, "yyyy-MM-dd'T'HH:mm", '2026-12-22T14:30'), ({'timestamp': '20261222T101530'}, "yyyyMMdd'T'HHmmss", '20261222T143000'), ({'paid_at': '22 Dec 2026 10:15:30'}, 'dd MMM yyyy HH:mm:ss', '22 Dec 2026 14:30:00'),
    ({'7': '1221101530', '4': '000000150000'}, 'MMddHHmmss', '1222143000')])
def test_dates_and_times_as_partners_write_them(target, format, sample):
    from app.schemas.transformations import TransformationChatRequest
    from app.transformations.workbench import generate
    name = next(iter(target))
    row = next(r for r in generate(TransformationChatRequest(direction='REQUEST', source={'txn': {'ts': '2026-12-22T14:30:00Z'}, 'amount': '1500'}, target=target))['mappings'] if r['target_field'] == name)
    assert row['source_field'] == 'txn.ts' and row['format'] == f"date:yyyy-MM-dd'T'HH:mm:ss>{format}" and not row['check']
    python = next(p for _, p, pattern in [*meaning.DATES, *meaning.PLAIN_DATES, *meaning.CLOCK, *meaning.ISO_DATES['7']] if pattern == format)
    assert meaning.read_date('2026-12-22T14:30:00Z')[0].strftime(python) == sample


def test_a_date_that_cannot_be_read_is_asked(work):  # noqa: F811
    build, _ = work
    row = build(request='{"TRXDATE": "22-DEC-2026", "amount": "5", "account": "1"}', preset='ProcessTxn')['sides']['request']['rows'][0]
    assert row['source_field'] == D and row['check'] and row['reason'] == matching.UNREAD
    # Six digits that every ISO 8583 message has, counted by the clock.
    from app.schemas.transformations import TransformationChatRequest
    from app.transformations.workbench import generate
    row = generate(TransformationChatRequest(direction='REQUEST', source={'txn': {'id': 'x'}}, target={'0': '0200', '11': '123456'}))['mappings'][1]
    assert row['source_field'] == '@now:HHmmss' and row['check'] and row['reason'] == matching.TRACE
