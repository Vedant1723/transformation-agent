"""How a transformation is worked out, written, opened and changed: names in several languages, values, formats, and changes that touch one thing."""
import json
import os
import re
import sys
from pathlib import Path

import pytest

from app.schemas.transformations import TransformationChatRequest
from app.services import paste, template_work
from app.schemas.workbench import BuildRequest, ChangeRequest, Part
from app.transformations import conversions, field_model, matching, meaning
from app.transformations.request_context import runtime_template
from app.transformations.runtime_client import FreeMarkerRuntimeClient
from app.transformations.template_edit import Cannot, Editor
from app.transformations.template_outline import describe, outline
from app.transformations.template_words import NotUnderstood, Question, understand
from app.transformations.workbench import generate

PLAIN_ANSWERS = True  # See conftest.py.

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'local-app'))

java = pytest.mark.skipif(os.getenv('RUN_JAVA_ACCEPTANCE') != '1', reason='needs the Java FreeMarker renderer')
LOAD = '<#assign body = JsonUtils.getJsonAsMap(input)>\n'


def render(template, given, direction='REQUEST', source='JSON', target='JSON', headers=None, properties=None):
    done = FreeMarkerRuntimeClient().execute(template, given, direction, additionalProperties=properties, headers=headers, source_format=source, target_format=target)
    assert done['success'], done
    return done['output']


# ------------------------------------------------------------------ names

def test_names_mean_the_same_in_every_language_partners_use():
    same = {'phone': 'phoneNumber numeroTelephone MSISDN customer_mobile_no nambaSimu telefone', 'amount': 'txnAmt montantTotal kiasi valorTotal TXNAMT', 'account': 'accountNo numeroCompte acctno nroConta cuenta', 'currency': 'ccy devise moeda CURR sarafu'}
    for word, names in same.items():
        assert all(word in meaning.words(name) for name in names.split()), word
    # In English a client calls an API; in French it is the customer.
    assert 'customer' in meaning.words('numeroClient') and 'client' in meaning.words('clientReference') and 'date' in meaning.words('dataPagamento') and 'data' in meaning.words('dataType')
    assert meaning.words('montantDu')[-1] == 'due' and 'due' not in meaning.words('dateDuPaiement')


# ------------------------------------------------------------------ partners as they come

P, T, C, R, D, N, A, H, B, X = ('payer.account.details.msisdn', 'payer.txnAmount.total', 'payer.txnAmount.currency', 'txn.ref', 'txn.ts', 'txn.note', 'orderDetails.accountNumber', 'meta.channel', 'payee.code', 'orderDetails.customerName')
OURS = {'payer': {'account': {'details': {'msisdn': '788123456'}}, 'txnAmount': {'total': '2500', 'currency': 'RWF'}}, 'payee': {'code': 'WATERCO'}, 'txn': {'ref': 'CI261222001', 'ts': '2026-12-22T14:30:00Z', 'note': 'Bill payment'},
        'orderDetails': {'accountNumber': '14200887', 'customerName': 'Jane Uwase'}, 'meta': {'channel': 'USSD'}}
REQUESTS = {
 'flat camel': ({'msisdn': '250780000000', 'accountNo': '0102030405', 'amount': 1000, 'currency': 'RWF', 'transactionId': 'TXN0001', 'channel': 'MOBILE', 'narration': 'Payment'}, dict(msisdn=P, accountNo=A, amount=T, currency=C, transactionId=R, channel=H, narration=N)),
 'snake': ({'customer_msisdn': '0780000000', 'meter_number': '04040404', 'paid_amount': '1000', 'payment_currency': 'KES', 'external_ref': 'ABC', 'payment_date': '2025-01-31 10:00:00', 'customer_name': 'JOHN DOE'}, dict(customer_msisdn=P, meter_number=A, paid_amount=T, payment_currency=C, external_ref=R, payment_date=D, customer_name=X)),
 'nested': ({'header': {'requestId': 'a1b2', 'timestamp': '20250131100000', 'version': '2.0', 'channelId': 'AIRTEL'}, 'body': {'subscriber': {'number': '7010203040', 'phone': '0780000000'}, 'payment': {'value': 1000.0, 'ccy': 'UGX', 'reference': 'INV-1'}}},
            {'header.requestId': R, 'header.timestamp': D, 'header.version': '=', 'header.channelId': H, 'body.subscriber.number': A, 'body.subscriber.phone': P, 'body.payment.value': T, 'body.payment.ccy': C, 'body.payment.reference': R}),
 'credentials': ({'username': 'airtel', 'password': 'xxxx', 'apiKey': 'k-1', 'custRef': '4455', 'amt': '500', 'txnRef': 'T1', 'mobile': '0780000000', 'txnDate': '31/01/2025'}, dict(username='=', password='?', apiKey='?', custRef=A, amt=T, txnRef=R, mobile=P, txnDate=D)),
 'french': ({'numeroClient': '1234', 'montantPaye': 5000, 'devise': 'XAF', 'telephone': '066000000', 'idTransaction': 'X', 'dateOperation': '31/01/2025 10:00:00', 'libelle': 'Paiement facture', 'nomClient': 'Dupont'}, dict(numeroClient=A, montantPaye=T, devise=C, telephone=P, idTransaction=R, dateOperation=D, libelle=N, nomClient=X)),
 'french 2': ({'num_compteur': '01', 'montant_total': '5000', 'monnaie': 'CDF', 'num_tel': '+243990000000', 'ref_paiement': 'P1', 'canal': 'APP', 'horodatage': '2025-01-31T10:00:00'}, dict(num_compteur=A, montant_total=T, monnaie=C, num_tel=P, ref_paiement=R, canal=H, horodatage=D)),
 'portuguese': ({'numeroConta': '99', 'valor': 10.5, 'moeda': 'AOA', 'telefone': '900000000', 'referencia': 'r', 'dataPagamento': '2025-01-31'}, dict(numeroConta=A, valor=T, moeda=C, telefone=P, referencia=R, dataPagamento=D)),
 'swahili': ({'nambaSimu': '0700000000', 'kiasi': 100, 'sarafu': 'TZS', 'kumbukumbu': 'k', 'tarehe': '2025-01-31'}, dict(nambaSimu=P, kiasi=T, sarafu=C, kumbukumbu=R, tarehe=D)),
 'caps': ({'MSISDN': '256700000000', 'ACCNO': '1', 'TXNAMT': '1000', 'CURR': 'UGX', 'TXNREFNO': 'x', 'TRANTIME': '20250131100000', 'NARRATION': 'x'}, dict(MSISDN=P, ACCNO=A, TXNAMT=T, CURR=C, TXNREFNO=R, TRANTIME=D, NARRATION=N)),
 'pascal soap': ({'Envelope': {'Body': {'PayBill': {'CustomerAccountNumber': '1', 'PayerPhoneNumber': '0780000000', 'AmountPaid': '1.00', 'CurrencyCode': 'ZMW', 'ExternalTransactionId': 'x', 'PaymentMode': 'MOBILE', 'BillerCode': 'WTR'}}}},
                 {'Envelope.Body.PayBill.CustomerAccountNumber': A, 'Envelope.Body.PayBill.PayerPhoneNumber': P, 'Envelope.Body.PayBill.AmountPaid': T, 'Envelope.Body.PayBill.CurrencyCode': C, 'Envelope.Body.PayBill.ExternalTransactionId': R, 'Envelope.Body.PayBill.PaymentMode': '=', 'Envelope.Body.PayBill.BillerCode': B}),
 'school': ({'studentId': 'S1', 'amount': '10', 'payerMobile': '0780000000', 'paymentRef': 'p', 'payerName': 'x y', 'term': '1'}, dict(studentId=A, amount=T, payerMobile=P, paymentRef=R, payerName=X, term='?')),
 'tv': ({'smartCardNumber': '1', 'productCode': 'PREMIUM', 'amount': 10, 'transactionNumber': 'x', 'phoneNumber': '0780000000', 'currency': 'NGN'}, dict(smartCardNumber=A, productCode='?', amount=T, transactionNumber=R, phoneNumber=P, currency=C)),
 'tax': ({'controlNumber': '1', 'paidAmt': '10', 'ccyCode': 'TZS', 'payRefId': 'x', 'trxDtTm': '2025-01-31T10:00:00', 'usdPayChnl': 'x', 'pyrCellNum': '255700000000'}, dict(controlNumber=A, paidAmt=T, ccyCode=C, payRefId=R, trxDtTm=D, usdPayChnl='?', pyrCellNum=P)),
 'generic': ({'accountReference': 'x', 'partyA': '254700000000', 'transactionAmount': 1, 'transactionDesc': 'x', 'timestamp': '20250131100000', 'commandId': 'PayBill'}, dict(accountReference=A, partyA=P, transactionAmount=T, transactionDesc=N, timestamp=D, commandId='=')),
 'xml ns': ({'request': {'customerIdentifier': '1', 'paymentAmount': {'amount': '1.00', 'currency': 'KES'}, 'clientTransactionId': 'x', 'contact': {'mobileNumber': '0700000000', 'email': 'a@b.co'}}},
            {'request.customerIdentifier': A, 'request.paymentAmount.amount': T, 'request.paymentAmount.currency': C, 'request.clientTransactionId': R, 'request.contact.mobileNumber': P, 'request.contact.email': '?'}),
 'dates': ({'billDueDate': '2025-01-31', 'transactionTimestamp': 1738300000000, 'expiry_date': '31/12/2025', 'dob': '1990-01-01', 'ref': 'x'}, dict(billDueDate='?', transactionTimestamp=D, expiry_date='?', dob='?', ref=R)),
 'other amounts': ({'amount': 1, 'feeAmount': 0, 'taxAmount': 0, 'discount': 0, 'totalAmount': 1, 'balanceBefore': 3, 'account': '1'}, dict(amount=T, feeAmount='?', taxAmount='?', discount='?', totalAmount=T, balanceBefore='?', account=A)),
 'parties': ({'sender': {'phone': '0780000000', 'name': 'x y'}, 'receiver': {'code': 'W', 'account': '1'}, 'payeeName': 'Water Company', 'initiator': 'x'}, {'sender.phone': P, 'sender.name': X, 'receiver.code': B, 'receiver.account': A, 'payeeName': '?', 'initiator': '?'}),
}
S = {'responseCode': '00', 'responseMessage': 'Transaction successful', 'receiptNumber': 'RC0091', 'customer': {'fullName': 'Jane Uwase', 'balanceDue': '3500.50'}, 'token': '1234-5678', 'expiryDate': '31-12-2026'}
OUR_REPLY = {'status': 'SUCCESS', 'code': '200', 'message': 'Success', 'partnerReference': 'REF0001', 'token': '', 'customer': {'name': 'Demo'}, 'amountDue': 100.5, 'dueDate': '2026-01-31'}
REPLIES = {
 'flat': (S, dict(status='!responseCode', code='!responseCode', message='responseMessage', partnerReference='receiptNumber', token='token', dueDate='expiryDate', **{'customer.name': 'customer.fullName', 'amountDue': 'customer.balanceDue'})),
 'status word': ({'status': 'SUCCESS', 'statusDesc': 'ok', 'providerRef': 'x', 'energyToken': '11', 'custName': 'a b', 'outstanding_amount': 1}, dict(status='status', code='!status', message='statusDesc', partnerReference='providerRef', token='energyToken', dueDate='?', **{'customer.name': 'custName', 'amountDue': 'outstanding_amount'})),
 'TS': ({'transaction': {'status': 'TS', 'message': 'done', 'id': 'x', 'airtel_money_id': 'y'}}, dict(status='!transaction.status', code='!transaction.status', message='transaction.message', partnerReference='?', token='?', dueDate='?', **{'customer.name': '?', 'amountDue': '?'})),
 'french': ({'codeRetour': '0', 'libelleRetour': 'Succès', 'numeroRecu': '77', 'nomAbonne': 'Dupont', 'montantDu': 15000, 'dateEcheance': '31/12/2026'}, dict(status='!codeRetour', code='!codeRetour', message='libelleRetour', partnerReference='numeroRecu', token='?', dueDate='dateEcheance', **{'customer.name': 'nomAbonne', 'amountDue': 'montantDu'})),
 'success flag': ({'success': True, 'data': {'reference': 'R', 'name': 'x', 'due': 5}, 'error': None}, dict(status='!success', code='!success', message='?', partnerReference='data.reference', token='?', dueDate='?', **{'customer.name': 'data.name', 'amountDue': 'data.due'})),
 'no code': ({'accountName': 'x', 'amountOutstanding': '5.00', 'billNo': '1'}, dict(status='?', code='?', message='?', partnerReference='?', token='?', dueDate='?', **{'customer.name': 'accountName', 'amountDue': 'amountOutstanding'})),
}


def matched(model=None):
    """[(case, field, what was found, what is right)]. '=' is a value that is the same for every payment, '?' an open question, '!' a rule on that field."""
    for direction, cases in (('REQUEST', REQUESTS), ('RESPONSE', REPLIES)):
        for name, (sample, truth) in cases.items():
            source, target = (OURS, sample) if direction == 'REQUEST' else (sample, OUR_REPLY)
            result = generate(TransformationChatRequest(direction=direction, source=source, target=target), model=model)
            rules = {c['target']: c['branches'][0]['field'] for c in result['conditions']}
            for row in result['mappings']:
                field = row['target_field']
                found = '!' + rules[field] if field in rules else '@now' if row['source_field'].startswith('@now') else row['source_field'] or ('=' if row.get('fixed') else '?')
                right = '=' if truth[field] == '?' and target.get(field) == '' else truth[field]
                yield name, field, found, right, row


def test_partner_fields_are_found_and_nothing_is_guessed_wrongly():
    found = list(matched())
    wrong = [(name, field, got, right) for name, field, got, right, _ in found if got != right and got != '?']
    right = sum(got == want for *_, got, want, _ in found)
    # One reply has a single id that may be the partner's reference. It is offered, and marked to be checked.
    assert wrong == [('TS', 'partnerReference', 'transaction.id', '?')] and right >= len(found) - 1, [f for f in found if f[2] != f[3]]
    # A person is only asked about what is open or weak.
    assert sum(bool(row.get('check')) for *_, got, want, row in found if got == want and want[0] not in '?!') <= 3


def test_a_learned_model_does_not_guess_about_words_it_never_saw():
    model = field_model.train([([('txnAmount', T), ('trxId', R), ('txnDate', D), ('custName', X)], [T, R, D, X, P, A, C])] * 3)
    pool = {name: tuple(name.split('.')) for name in (T, R, D, X, P, A, C)}
    assert model.best(('transactionAmt',), pool)[0] == T and model.best(('montant',), pool)[0] == T
    assert all(model.best((name,), pool) is None for name in ('feeAmount', 'expiryDate', 'studentId', 'commandId', 'payeeName'))
    assert not [f for f in matched(model) if f[2] != f[3] and f[2] != '?' and f[0] != 'TS']


def test_equal_values_say_what_a_name_does_not():
    ours = {'payer': {'msisdn': '0788123456', 'amount': '1500'}, 'ref': 'CI2612221', 'account': '5550001112', 'cur': 'RWF'}
    rows = generate(TransformationChatRequest(direction='REQUEST', source=ours, target={'f1': '+250788123456', 'f3': 'CI2612221', 'f4': '5550001112', 'f5': 'RWF', 'f6': '1'}))['mappings']
    assert [row['source_field'] for row in rows] == ['payer.msisdn', 'ref', 'account', 'cur', ''] and rows[0]['format'] == 'phone:+250' and rows[-1]['check']


def test_a_secret_is_never_guessed():
    row = generate(TransformationChatRequest(direction='REQUEST', source={'meta': {'keyId': '45'}, 'pinCode': 'x'}, target={'apiKey': 'abc'}))['mappings'][0]
    assert not row['source_field'] and row['reason'] == matching.SECRET and row['check']


def test_our_status_follows_the_result_of_the_partner():
    result = generate(TransformationChatRequest(direction='RESPONSE', source={'responseCode': '00', 'x': 'y'}, target={'status': 'SUCCESS', 'code': '200', 'ok': True}, mappings={'ok': ''}))
    assert result['conditions'][0] == {'target': 'status', 'branches': [{'field': 'responseCode', 'operator': 'eq', 'value': '00', 'then': 'SUCCESS'}], 'else': 'FAILED'}
    # What 00 means is known everywhere. The number for a failure is a guess, so a person looks at it.
    assert [row.get('check') for row in result['mappings']][:2] == [False, True] and result['mappings'][0]['rule'] == 'SUCCESS when responseCode is 00, otherwise FAILED'
    same = generate(TransformationChatRequest(direction='RESPONSE', source={'status': 'SUCCESS'}, target={'status': 'SUCCESS'}))
    assert not same['conditions'] and same['mappings'][0]['source_field'] == 'status'


# ------------------------------------------------------------------ how values are written

CONVERSIONS = [  # target sample, source sample, target name, source name, expected output for the source sample (None: unchanged)
 ('22/12/2026 14:30:00', '2026-12-22T14:30:00Z', 'timestamp', 'ts', '22/12/2026 14:30:00'), ('20261222', '2026-12-22T14:30:00.123+03:00', 'paymentDate', 'ts', '20261222'),
 ('2026-12-31', '31-12-2026', 'dueDate', 'expiry', '2026-12-31'), ('2026-01-05T00:00:00Z', '05/01/2026', 'date', 'date', '2026-01-05T00:00:00Z'), ('2026-01-05', '2026-12-22', 'd', 'e', None),
 ('2026-12-22T14:30:00', '2026-12-22T14:30:00Z', 'date', 'ts', '2026-12-22T14:30:00'), ('2026-12-22T14:30:00.000Z', '2026-12-22 14:30:00', 'date', 'ts', '2026-12-22T14:30:00.000Z'), ('2026-01-01T10:00:00+00:00', '2026-12-22 14:30:00', 'date', 'ts', '2026-12-22T14:30:00+05:30'), ('2026-01-01 10:00:00', '2026-12-22T14:30:00Z', 'date', 'ts', '2026-12-22 14:30:00'), ('2026-01-01T10:00:00+03:00', '2026-12-22T14:30:00Z', 'date', 'ts', None), ('2026-01-01T10:00:00.000+0300', '2026-12-22T14:30:00Z', 'date', 'ts', None), ('2026-01-05T10:00:00Z', '2026-12-22T14:30:00Z', 'date', 'ts', None),
 (1766413800000, '2026-12-22T14:30:00Z', 'timestamp', 'ts', '1797930000000'), ('22 Dec 2026', '2026-12-22T14:30:00Z', 'date', 'ts', '22 Dec 2026'), ('12/31/2026', '2026-12-22', 'expiryDate', 'date', '12/22/2026'),
 ('2026-12-22 14:30:00', 1797930000000, 'date', 'time', '2026-12-22 14:30:00'), ('20261222143000', '2026-12-22 14:30:00', 'txnDate', 'ts', '20261222143000'),
 ('+250788000000', '0788123456', 'phone', 'msisdn', '+250788123456'), ('250788000000', '788123456', 'msisdn', 'msisdn', '250788123456'), ('0788000000', '250788123456', 'phone', 'msisdn', '0788123456'), ('788000000', '250788123456', 'msisdn', 'msisdn', '788123456'),
 ('788000000', '0788123456', 'msisdn', 'msisdn', '788123456'), ('0788000000', '788123456', 'mobileNo', 'msisdn', '0788123456'), ('+243990000000', '+243991234567', 'phone', 'msisdn', None), (788000000, '0788123456', 'phone', 'msisdn', '788123456'), ('00250788000000', '0788123456', 'phone', 'msisdn', '00250788123456'),
 ('100.00', '1500', 'amount', 'total', '1500.00'), ('100.00', 1500, 'amount', 'total', '1500.00'), ('100.00', '1500.00', 'amount', 'total', None), ('150000', '1500.00', 'amount', 'total', '150000'), ('10', '1500.50', 'amountInCents', 'total', '150050'), ('1500.00', '150000', 'amount', 'amount', '1500'),
 (100, '1500.50', 'amount', 'total', None), ('RWF', 'rwf', 'currency', 'cur', 'RWF'), ('jane doe', 'Jane Doe', 'name', 'name', 'jane doe'), ('ABC', 'xyz', 'a', 'b', None), ('5550001112', '123', 'account', 'amount', None),
]


@pytest.mark.parametrize('target,source,name,origin,expected', CONVERSIONS)
def test_a_conversion_is_seen_in_the_samples(target, source, name, origin, expected):
    found = conversions.propose(target, source, (name,), (origin,))
    assert (found is None) == (expected is None)
    if found:
        assert conversions.valid(found[0]) and conversions.label(found[0])
        written = '<#setting locale="en_US">\n' + LOAD + '{"x": ' + conversions.place('body.request.v', 'text', found[0], strict=True) + '}'
        # The editor reads back what generation wrote.
        assert next(iter(outline(written).rows)).format == found[0]


@java
def test_conversions_in_freemarker():
    for target, source, name, origin, expected in CONVERSIONS:
        found = conversions.propose(target, source, (name,), (origin,))
        if not found or 'XXX' in found[0] or 'epoch' in found[0]:
            continue  # These depend on the time zone of the server.
        for strict in (True, False):
            written = '<#setting locale="en_US">\n' + LOAD + '{"x": ' + conversions.place('body.request.v', 'text', found[0], strict=strict, number=isinstance(source, (int, float))) + ', "y": ' + conversions.place('body.request.gone', 'text', found[0]) + '}'
            assert json.loads(render(written, {'v': source})) == {'x': expected, 'y': ''}, (target, source, written)
    phone = '{"x": ' + conversions.place('body.request.v', 'text', 'phone:+250', strict=True) + '}'
    plain = '<#setting number_format="computer">\n' + LOAD + phone
    assert {json.loads(render(plain, {'v': v}))['x'] for v in ('0788123456', '+250788123456', '250788123456', '788123456', '00250788123456', 788123456)} == {'+250788123456'}


@java
def test_a_number_stays_a_number_in_a_template_without_a_number_setting():
    # FreeMarker writes 1500 as 1,500 unless it is told otherwise, and an edit must not tell it for the whole template.
    template = LOAD + '{"a": "x", "b": 1, "c": "${body.request.big}", "d": "${body.request.day}"}'
    for change, expected in (({'target': 'a', 'source': 'big'}, '1234567'), ({'target': 'b', 'source': 'big'}, 1234567), ({'target': 'a', 'source': 'big', 'format': 'decimals:2'}, '1234567.00'), ({'target': 'a', 'source': '@text:No {big}'}, 'No 1234567'),
                             ({'target': 'a', 'source': 'big', 'format': 'times:100'}, '123456700'), ({'target': 'a', 'source': 'day', 'format': 'date:yyyyMMdd>dd/MM/yyyy'}, '22/12/2026'), ({'target': 'd', 'source': 'big'}, '1234567')):
        edited = Editor(template, given={'big': 1234567, 'day': 20261222})
        edited.apply(change)
        assert json.loads(render(edited.template, {'big': 1234567, 'day': 20261222}))[change['target']] == expected, edited.template
        assert '"c": "${body.request.big}"' in edited.template and 'number_format' not in edited.template


def test_only_known_conversions_are_accepted():
    assert not any(conversions.valid(text) for text in ('date:yyyy>"', 'date:yyyy-MM-dd>${x}', 'phone:abc', 'times:0', 'decimals:9', 'other'))
    with pytest.raises(ValueError, match='not known'):
        generate(TransformationChatRequest(direction='REQUEST', source={'a': 'x'}, target={'a': 'x'}, formats={'a': 'upper_case'}))
    raw = generate(TransformationChatRequest(direction='REQUEST', source={'phone': '0788123456'}, target={'phone': '+250788000000'}, formats={'phone': 'none'}))
    assert 'replace' not in raw['template'] and 'format' not in raw['mappings'][0]


@java
def test_a_missing_optional_field_is_blank_and_a_missing_amount_is_an_error():
    source = {'txnAmount': '1500', 'note': 'x', 'count': 3, 'flag': True}
    template = generate(TransformationChatRequest(direction='REQUEST', source=source, target={'amount': 1, 'note': 'y', 'count': 1, 'flag': False}))['template']
    assert json.loads(render(template, {'txnAmount': '1500'})) == {'amount': 1500, 'note': '', 'count': None, 'flag': None}
    assert not FreeMarkerRuntimeClient().execute(template, {'note': 'x'}, 'REQUEST')['success']


@java
def test_the_output_starts_at_the_first_character():
    # An empty line in front of <?xml ...?> is no XML.
    template = LOAD + '<?xml version="1.0" encoding="UTF-8"?>\n<a>${body.request.v}</a>'
    assert render(template, {'v': '1'}, target='XML').startswith('<?xml') and runtime_template(template, 'REQUEST') != template


# ------------------------------------------------------------------ a template as a table

MIXED = LOAD + '''<#assign phone = body.request.payer.msisdn>
<#macro text value>"${value}"</#macro>
{
  "version": "1.0", "n": 5,
  "a": "${(body.request.txn.ref)!""}",
  "phone": "+250${phone?replace("^(\\\\+?250|00250|0)", "", "r")}",
  "when": "${body.request.ts?datetime("yyyy-MM-dd")?string("yyyyMMdd")}",
  "status": "<#if body.request.code == "00">SUCCESS<#else>FAILED</#if>",
  "code": <#if (body.request.code!"") == "00" || body.request.code == "0">"200"<#else>"400"</#if>,
  "called": <@text value=body.request.acct/>,
  <#if body.request.opt??>"opt": "${body.request.opt}",</#if>
  "note": "Payment for ${body.request.acct}",
  "items": [<#list body.request.items as it>{"sku": "${it.code}", "fixed": "x"}<#sep>,</#list>],
  "sent": "${.now?string("yyyy")}"
}'''
SAMPLE = {'payer': {'msisdn': '0788123456'}, 'txn': {'ref': 'R1'}, 'ts': '2026-12-22', 'code': '00', 'acct': '555', 'opt': 'o', 'items': [{'code': 'A'}, {'code': 'B'}], 'other': 'O'}


def editor():
    from app.transformations.workbench import leaves, path_name
    return Editor(MIXED, 'REQUEST', 'JSON', 'JSON', {path_name(path): value for path, value in leaves(SAMPLE)})


def test_a_template_is_read_as_a_table_with_places():
    result = outline(MIXED)
    rows = {row['target_field']: row for row in describe(result)}
    assert {name: row['kind'] for name, row in rows.items()} == {'version': 'fixed', 'n': 'fixed', 'a': 'field', 'phone': 'field', 'when': 'field', 'status': 'rule', 'code': 'rule', 'called': 'field', 'opt': 'field', 'note': 'text',
                                                                  'items.0.sku': 'field', 'items.0.fixed': 'fixed', 'sent': 'now'}
    assert rows['phone']['source_field'] == 'payer.msisdn' and rows['phone']['format'] == 'phone:+250' and rows['when']['format'] == 'date:yyyy-MM-dd>yyyyMMdd'
    assert rows['code']['rule']['branches'] == [{'field': 'code', 'operator': 'in', 'value': ['00', '0'], 'then': '200'}] and rows['note']['source_field'] == '@text:Payment for {acct}' and rows['items.0.sku']['source_field'] == 'items.0.code'
    places = {row.target: result.template[row.start:row.end] for row in result.rows}
    assert places['version'] == '"1.0"' and places['called'] == '<@text value=body.request.acct/>' and places['items.0.fixed'] == '"x"' and places['code'].startswith('<#if') and places['code'].endswith('</#if>')


@pytest.mark.parametrize('change,expected', [
    ({'target': 'a', 'source': 'other'}, '"a": "${(body.request.other)!""}"'),  # Only the name changes; the default stays.
    ({'target': 'phone', 'source': 'acct', 'format': 'none'}, '"phone": "${body.request.acct?json_string}"'),
    ({'target': 'called', 'source': 'other'}, '"called": <@text value=body.request.other/>'),
    ({'target': 'items.0.sku', 'source': 'other'}, '"sku": "${body.request.other}"'),
    ({'target': 'version', 'source': '=2 "x" ${y}'}, '"version": ${("\\"2 \\\\\\"x\\\\\\" $" + "{y}\\"")}'),
    ({'target': 'n', 'source': '=7'}, '"n": 7'),
    ({'target': 'status', 'source': '@text:Ref {txn.ref}'}, '"status": "Ref ${(body.request.txn.ref?json_string)!}"'),
    ({'target': 'n', 'remove': True}, '"version": "1.0",'),
    ({'target': 'version', 'rename': 'v'}, '"v": "1.0"'),
    ({'add': 'branch', 'source': '=HQ'}, '"branch": "HQ"'),
    ({'target': 'version', 'rule': {'branches': [{'field': 'code', 'operator': 'eq', 'value': '00', 'then': 'A'}], 'else': 'B'}}, '"version": <#if ((body.request.code)?has_content && (body.request.code?string == "00"))>"A"<#else>"B"</#if>'),
    ({'check': {'field': 'acct', 'type': 'required'}}, '<#stop "acct is required"></#if>\n{'),
])
def test_a_change_touches_one_thing(change, expected):
    edited = editor()
    before = edited.template
    edited.apply(change)
    assert expected in edited.template and edited.said
    # Everything else is the same text, line by line.
    gone = [line for line in before.splitlines() if line not in edited.template.splitlines()]
    assert len(gone) <= 1, gone


def test_a_change_that_would_move_something_else_is_refused():
    shared = LOAD + '<#macro two v>"a": "${v}", "b": "${v}"</#macro>\n{<@two v=body.request.x/>, <#list ["c"] as k>"c": 1</#list>}'
    with pytest.raises(Cannot, match='too'):
        Editor(LOAD + '<#macro line n v>"${v}"</#macro>\n<#macro both v>"a": "${v}x", "a2": "${v}x"</#macro>\n{<@both v=body.request.x/>, "z": {<@both v=body.request.y/>}}').apply({'target': 'a', 'source': '=1'})
    with pytest.raises(Cannot, match='no field'):
        Editor(shared).apply({'target': 'nothing', 'source': '=1'})
    with pytest.raises(Cannot, match='The input has no field'):
        editor().apply({'target': 'a', 'source': 'not.there'})


@java
def test_changes_do_what_they_say_in_freemarker():
    edited = editor()
    for change in ({'target': 'a', 'source': 'other'}, {'target': 'called', 'source': 'txn.ref', 'format': 'lower'}, {'target': 'items.0.fixed', 'source': 'items.0.code'}, {'target': 'version', 'source': '=2 "x" <#if> ${y}'},
                   {'target': 'opt', 'remove': True}, {'add': 'items.0.note', 'source': 'acct'}, {'check': {'field': 'acct', 'type': 'required'}}):
        edited.apply(change)
    written = json.loads(render(edited.template, SAMPLE))
    assert written['a'] == 'O' and written['called'] == 'r1' and written['version'] == '2 "x" <#if> ${y}' and 'opt' not in written
    assert written['items'] == [{'sku': 'A', 'fixed': 'A', 'note': '555'}, {'sku': 'B', 'fixed': 'B', 'note': '555'}] and written['phone'] == '+250788123456' and written['status'] == 'SUCCESS'
    assert not FreeMarkerRuntimeClient().execute(edited.template, {**SAMPLE, 'acct': ''}, 'REQUEST')['success']


# ------------------------------------------------------------------ in plain words

TARGETS = {'header.requestId': 'R1', 'header.timestamp': '20260101', 'payment.phoneNumber': '+250780000000', 'payment.amount': 100, 'payment.currencyCode': 'RWF', 'payment.meterNo': '1', 'payment.remarks': 'x', 'payment.channel': 'WEB', 'status': 'SUCCESS', 'sender.name': 'a', 'receiver.name': 'b'}
INPUTS = {'payer.account.details.msisdn': '0788123456', 'payer.txnAmount.total': '1500', 'payer.txnAmount.currency': 'RWF', 'txn.ref': 'CI1', 'txn.ts': '2026-12-22T14:30:00Z', 'txn.note': 'Bill', 'orderDetails.accountNumber': '555', 'meta.channel': 'USSD', 'responseCode': '00', 'payer.name': 'Jane'}
ROWS = [{'target_field': 'header.timestamp', 'source_field': 'txn.ts'}, {'target_field': 'payment.phoneNumber', 'source_field': 'payer.account.details.msisdn', 'format': 'phone:+250'}, {'target_field': 'payment.amount', 'source_field': 'payer.txnAmount.total'}, {'target_field': 'payment.currencyCode', 'source_field': 'payer.txnAmount.currency'}, {'target_field': 'payment.meterNo', 'source_field': 'orderDetails.accountNumber'}, {'target_field': 'payment.remarks', 'source_field': 'txn.note'}, {'target_field': 'header.requestId', 'source_field': 'txn.ref'}]
ACCOUNT, REF, TIME, NOTE, PHONE = 'orderDetails.accountNumber', 'txn.ref', 'txn.ts', 'txn.note', 'payer.account.details.msisdn'
ok = lambda **k: [k]
SENTENCES = [
 ('use txn.ref for requestId', ok(target='header.requestId', source=REF)), ('map txn.ref to requestId', ok(target='header.requestId', source=REF)), ('map requestId to txn.ref', ok(target='header.requestId', source=REF)), ('requestId = txn.ref', ok(target='header.requestId', source=REF)),
 ('requestId comes from the reference', ok(target='header.requestId', source=REF)), ('fill remarks with note', ok(target='payment.remarks', source=NOTE)), ('set channel to USSD', ok(target='payment.channel', source='=USSD')), ('channel is always "MOBILE APP"', ok(target='payment.channel', source='=MOBILE APP')),
 ('set the channel to meta.channel', ok(target='payment.channel', source='meta.channel')), ('send USSD as channel', ok(target='payment.channel', source='=USSD')), ('send msisdn as meter number', ok(target='payment.meterNo', source=PHONE)), ('please send the timestamp as 22/12/2026', ok(target='header.timestamp', format="date:yyyy-MM-dd'T'HH:mm:ss>dd/MM/yyyy")),
 ('timestamp as yyyyMMddHHmmss', ok(target='header.timestamp', format="date:yyyy-MM-dd'T'HH:mm:ss>yyyyMMddHHmmss")), ('write timestamp in dd/mm/yyyy hh:mm', ok(target='header.timestamp', format="date:yyyy-MM-dd'T'HH:mm:ss>dd/MM/yyyy HH:mm")), ('timestamp is now', ok(target='header.timestamp', source='@now')), ('set timestamp to the current time', ok(target='header.timestamp', source='@now')),
 ('phone without country code', ok(target='payment.phoneNumber', format='phone:/250')), ('send phoneNumber with country code', ok(target='payment.phoneNumber', format='phone:+250')), ('phone with +256', ok(target='payment.phoneNumber', format='phone:+256')), ('phone number with leading zero', ok(target='payment.phoneNumber', format='phone:0/250')),
 ('amount in cents', ok(target='payment.amount', format='times:100')), ('amount with 2 decimals', ok(target='payment.amount', format='decimals:2')), ('make currency lower case', ok(target='payment.currencyCode', format='lower')), ('remarks as it is', ok(target='payment.remarks', format='none')), ('remarks with max 20 characters', ok(target='payment.remarks', format='max:20')),
 ('remove remarks', ok(target='payment.remarks', remove=True)), ('remove remarks and channel', [dict(target='payment.remarks', remove=True), dict(target='payment.channel', remove=True)]), ("don't send the meter number", ok(target='payment.meterNo', remove=True)), ('rename meterNo to accountNo', ok(target='payment.meterNo', rename='accountNo')),
 ('add branch = "HQ"', [dict(add='branch', source='=HQ')]), ('add payment.customerName from payer.name', [dict(add='payment.customerName', source='payer.name')]), ('add a field msisdn', [dict(add='msisdn', source=PHONE)]), ('add country with value RW', [dict(add='country', source='=RW')]),
 ('accountNumber is required', [dict(check=dict(field=ACCOUNT, type='required'))]), ('require phone', [dict(check=dict(field=PHONE, type='required'))]), ('msisdn must be 10 digits', [dict(check=dict(field=PHONE, type='length', value='10'))]), ('amount must be between 100 and 5000', [dict(check=dict(field='payer.txnAmount.total', type='min', value='100')), dict(check=dict(field='payer.txnAmount.total', type='max', value='5000'))]),
 ('amount must be at least 100', [dict(check=dict(field='payer.txnAmount.total', type='min', value='100'))]), ('currency must be one of RWF, USD', [dict(check=dict(field='payer.txnAmount.currency', type='enum', value='RWF,USD'))]),
 ('status is SUCCESS when responseCode is 00, otherwise FAILED', [dict(target='status', rule=dict(branches=[dict(field='responseCode', operator='eq', value='00', then='SUCCESS')], **{'else': 'FAILED'}))]),
 ('if responseCode is 00 or 000 then status is OK else NOK', [dict(target='status', rule=dict(branches=[dict(field='responseCode', operator='in', value=['00', '000'], then='OK')], **{'else': 'NOK'}))]),
 ('swap sender.name and receiver.name', None), ('swap requestId and meterNo', [dict(target='header.requestId', source=ACCOUNT), dict(target='payment.meterNo', source=REF)]),
 ('use payer.name for name', '?'), ('set channel to USSD and remove remarks; amount in cents', [dict(target='payment.channel', source='=USSD'), dict(target='payment.remarks', remove=True), dict(target='payment.amount', format='times:100')]),
 ('remarks = "Payment for {accountNumber}"', ok(target='payment.remarks', source='@text:Payment for {orderDetails.accountNumber}')), ('remarks: Payment for {accountNumber}', ok(target='payment.remarks', source='@text:Payment for {orderDetails.accountNumber}')), ('set remarks to empty', ok(target='payment.remarks', source='=')), ('hello there', None), ('set currency to KES', ok(target='payment.currencyCode', source='=KES')),
 ('numero compteur vient de accountNumber', None), ('set phone to 0788', ok(target='payment.phoneNumber', source='=0788')), ('change amount to txnAmount.total', ok(target='payment.amount', source='payer.txnAmount.total')), ('Set amount from total', ok(target='payment.amount', source='payer.txnAmount.total')), ('currencycode from currency', ok(target='payment.currencyCode', source='payer.txnAmount.currency')),
 ('take the account number for meterNo', ok(target='payment.meterNo', source=ACCOUNT)), ('note should be in capitals', ok(target='payment.remarks', format='upper')), ('remarks in capitals', ok(target='payment.remarks', format='upper')), ('txn.note -> remarks', ok(target='payment.remarks', source=NOTE)), ('send phone without 0', ok(target='payment.phoneNumber', format='phone:')),
]


@pytest.mark.parametrize('text,expected', SENTENCES)
def test_plain_words(text, expected):
    if expected is None:
        with pytest.raises(NotUnderstood):
            understand(text, TARGETS, INPUTS, ROWS)
    elif expected == '?':
        with pytest.raises(Question) as asked:
            understand(text, TARGETS, INPUTS, ROWS)
        assert asked.value.options == ['sender.name', 'receiver.name'] and '{}' in asked.value.sentence
    else:
        assert understand(text, TARGETS, INPUTS, ROWS) == expected


def test_the_payer_is_never_the_payee():
    with pytest.raises(Question):
        understand('use payer name for remarks', TARGETS, {'payee.name': 'x', 'txn.ref': 'y'}, ROWS)


# ------------------------------------------------------------------ what was pasted

def test_what_a_pasted_text_is():
    kind = lambda text: paste.recognise(text)['kind']
    assert kind(MIXED) == 'template' and kind('{"flowName": "a", "requestTemplate": "x"}') == 'record' and kind('show umeme in uganda') == 'words'
    assert kind('{"inputRequest": {"txn": {"ref": "1"}}}') == 'ours' and kind('{"openapi": "3.0.0", "paths": {}}') == 'document'
    found = paste.recognise('Pay bill\nPOST https://api.example/v1/pay\nRequest\n{"acct": "1", "amount": 10}\nResponse\n<r><code>00</code></r>\nError response\n<r><code>51</code></r>')
    assert found['kind'] == 'samples' and found['name'] == 'Pay bill' and found['url'] == 'https://api.example/v1/pay'
    assert (found['request'][:7], found['response'], found['failure']) == ('{"acct"', '<r><code>00</code></r>', '<r><code>51</code></r>')
    # Without labels, a reply is known by what it says.
    found = paste.recognise('{"acct": "1", "amount": 10}\n\n{"responseCode": "00", "receipt": "x"}')
    assert 'acct' in found['request'] and 'receipt' in found['response']
    assert paste.recognise('{"a": 1,}')['request'] == '{\n  "a": 1\n}'


@pytest.mark.parametrize('text,sent,response,failure', [
    ("curl -X POST https://p.example/pay -d '{\"meterNo\": \"1\"}'\n\n{\"code\": \"00\", \"message\": \"OK\"}", '{"meterNo": "1"}', '{"code": "00", "message": "OK"}', None),
    ("curl https://p.example/pay\n-H \"Content-Type: application/json\"\n-d '{\"meterNo\": \"1\",\n \"amount\": 5}'\nResponse: 200 OK\n{\"code\": \"00\"}\nError:\n{\"code\": \"17\", \"message\": \"Unknown\"}", '{"meterNo": "1",\n "amount": 5}', '{"code": "00"}', '{"code": "17", "message": "Unknown"}'),
    ("curl --location 'https://p.example/pay' \\\n--data '{\"note\": \"it'\"'\"'s\"}'", '{"note": "it\'s"}', None, None), ('curl -H “X-A: b” https://p.example/pay -d ‘{"a": "1"}’', '{"a": "1"}', None, None)])
def test_a_curl_command_with_its_reply_below(text, sent, response, failure):
    found = paste.recognise(text)
    assert (found['kind'], found['request'], found['response'] or None, found['failure'] or None) == ('curl', sent, response, failure) and found['url'] == 'https://p.example/pay'


def test_a_curl_command_keeps_no_secret():
    found = paste.recognise("curl -X POST 'https://p.example/v1/vend' \\\n -H 'Authorization: Bearer abc' -H 'x-client: airtel' -d '{\"meterNo\": \"1\"}'")
    assert found['url'] == 'https://p.example/v1/vend' and found['request'] == '{"meterNo": "1"}' and found['headers'] == {'Authorization': '', 'x-client': 'airtel'} and 'abc' not in json.dumps(found)


# ------------------------------------------------------------------ all of it together

PARTNER = '''Request:
{"header": {"requestId": "REQ-778", "timestamp": "22/12/2026 14:30:00", "version": "1.0"},
 "payment": {"phoneNumber": "+250788123456", "amount": 1500.00, "currencyCode": "RWF", "meterNo": "14200887", "channel": "AIRTEL"}}
Response:
{"responseCode": "00", "responseMessage": "Approved", "receiptNo": "RC-991"}
Failed response:
{"responseCode": "51", "responseMessage": "Insufficient funds"}'''


@pytest.fixture
def work():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.base import Base
    from app.models.user import UserModel
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    user = UserModel(id=1, username='t', email='t@example.com', password_hash='x', is_active=True)
    with sessionmaker(bind=engine)() as db:
        yield lambda **request: template_work.build(BuildRequest(**request), user, db), lambda *parts: template_work.approve(type('R', (), {'parts': parts})(), user, db)


def part_of(side):
    return Part(**{name: side[name] for name in Part.model_fields})


@java
def test_from_a_paste_to_tested_templates(work):
    build, approve = work
    built = build(text=PARTNER)
    sent, answered = built['sides']['request'], built['sides']['response']
    # Every value of the partner's sample comes out again, and nobody has to look at anything.
    assert sent['test']['status'] == 'passed' and all(row['same'] for row in sent['rows']) and not sent['to_check'] and sent['added'] == ['orderDetails.accountNumber']
    assert not answered['to_check'] and {row['target_field']: row['value'] for row in answered['rows']} == {'status': 'SUCCESS', 'code': '200', 'message': 'Approved', 'partnerReference': 'RC-991', 'token': ''}
    assert json.loads(answered['failure_output'])['status'] == 'FAILED'
    # Changed in plain words, approved without an expected output, and used for the next one.
    changed = template_work.change(ChangeRequest(part=part_of(sent), text='send the timestamp as yyyyMMddHHmmss and fill meterNo with reference'))
    assert {row['target_field']: row['value'] for row in changed['rows'] if row['same'] is False} == {'header.timestamp': '20261222143000', 'payment.meterNo': 'REQ-778'}
    assert approve(part_of(changed), part_of(answered)) == {'saved': ['request', 'response']}
    again = {row['target_field']: row for row in build(text=PARTNER)['sides']['request']['rows']}
    assert again['payment.meterNo']['source_field'] == 'txn.ref' and 'saved for this message' in again['payment.meterNo']['reason']


@java
def test_every_live_template_opens_with_its_mapping():
    import org_templates
    seen = 0
    for country, record, truth in org_templates.templates()[::3]:
        for name, side in template_work.of_record(record).items():
            if side['unreadable'] or name not in truth:
                continue
            rows = {row['target_field']: row for row in side['rows']}
            assert {t: rows[t]['source_field'].split('.')[-1] for t in truth[name] if t in rows and rows[t]['kind'] == 'field'} == {t: s.split('.')[-1] for t, s in truth[name].items() if t in rows and rows[t]['kind'] == 'field'}
            seen += len(rows)
    assert seen > 500


def test_a_text_message_is_no_mistake(monkeypatch):
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda *a, **k: {'success': True, 'output': 'Dear Jane, you paid 10'})
    shown = template_work.view(Part(template=LOAD + 'Dear ${body.request.name}, you paid ${body.request.amount}', source='{"name": "Jane", "amount": 10}'))
    assert shown['test']['status'] == 'passed' and 'plain text' in shown['unreadable'] and not shown['rows']


def test_a_pasted_text_is_read_with_what_it_says(work):  # noqa: F811
    build, _ = work
    text = '''## Pay School Fees
POST https://uat.school.example/fees

| Field | Type | Mandatory | Description |
|---|---|---|---|
| f1 | String | Yes | Admission number of the student |
| f2 | Number | Yes | Amount in cents |
| f3 | String | Yes | Phone of the parent, 256XXXXXXXXX |

Request:
{"f1": "A-1", "f2": 100000, "f3": "256700000001"}

Response:
{"success": 1, "slip": "SL-1"}

Failed response:
{"success": 0, "error": "Unknown student"}'''
    built = build(text=text)
    rows = {row['target_field']: row for row in built['sides']['request']['rows']}
    assert [(rows[f]['source_field'], rows[f].get('format', '')) for f in ('f1', 'f2', 'f3')] == [('orderDetails.accountNumber', ''), ('payer.txnAmount.total', 'times:100'), ('payer.account.details.msisdn', 'phone:256')]
    answered = {row['target_field']: row for row in built['sides']['response']['rows']}
    assert answered['status']['rule']['branches'][0]['value'] == '1' and answered['message']['rule']['branches'][0]['from'] == 'error'
    assert json.loads(built['sides']['response']['failure_output'])['message'] == 'Unknown student'


def test_what_is_only_in_the_samples_is_understood_too(work):  # noqa: F811
    build, _ = work
    reply = build(request='{"transid": "X1", "utilityref": "1", "amount": 5}', response='{"RES": 0, "SURNAME": "Atim", "OTHERNAMES": "Grace", "transid": "X1", "bookingNumber": "B1"}',
                  failure='{"error_code": "KIT_UNKNOWN", "error_text": "We do not know this kit"}', preset='ProcessTxn')['sides']['response']
    rows = {row['target_field']: row for row in reply['rows']}
    # Our own number that comes back is none of the partner, and its code says more than our 400.
    assert rows['partnerReference']['source_field'] == 'bookingNumber' and rows['message']['rule']['branches'][0]['from'] == 'error_text'
    assert json.loads(reply['failure_output'])['code'] == 'KIT_UNKNOWN'
