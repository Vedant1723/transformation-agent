"""Contracts of partners as they write them, each with what an expert would send and answer for new inputs. test_generation_exam.py runs them.

All of them were written for this exam: the partners, names and numbers are made up. The first two parts are contracts of many kinds, the third
follows the way in which payment hubs, utilities, tax offices and wallets describe their APIs. They were also used to improve how documents are
read, so a full score says that nothing got worse, and not how good it is with a document that it has never seen.
"""
import json
import re
from datetime import datetime, timezone

# What we send. Every value is another one than in the samples of the presets, so that a constant shows.
PAY = {'meta.channel': 'ussd', 'meta.keyId': '91', 'payer.account.addrType': 'MOBILE', 'payer.account.details.msisdn': '0733111222', 'payer.countryCode': 'UG', 'payer.credentials.0.data': 'OTHER-PIN',
       'payer.credentials.0.subType': 'MPIN', 'payer.credentials.0.type': 'PIN', 'payer.seq': 0, 'payer.txnAmount.currency': 'UGX', 'payer.txnAmount.total': '25000', 'payer.type': 'INDIVIDUAL',
       'payee.code': 'voltex_power', 'payee.countryCode': 'UG', 'payee.name': 'voltex_power', 'payee.payAddrType': 'ALIAS', 'payee.payAddress': 'voltex_power', 'payee.seq': 0, 'payee.type': 'PARTNER',
       'txn.ref': '5b0e7c52-90aa-4c11-8d02-7a1c33aa9f10', 'txn.countryCode': 'UG', 'txn.externalId': 'AT26X0099', 'txn.note': 'Voltex bill', 'txn.td': 'PUSH', 'txn.ts': '2026-12-27T09:15:30.000Z',
        'txn.txnType': 'TXN_MERCHPAY'}
LOOK = {'channel': 'ussd', 'msisdn': '0733111222', 'tenantId': 'UG', 'customerReferenceNo': '04411998877', 'customerParameters.user_id': '0733111222'}
STAT = {'transactionId': 'AT26X0099', 'billerCode': 'VOLTEX'}
MAKE = {'transactionId': 'AT26X0099', 'partnerCode': 'VOLTEX', 'customer.firstName': 'Grace', 'customer.lastName': 'Atim', 'customer.msisdn': '0733111222', 'account.type': 'WALLET', 'account.currency': 'UGX',
        'account.externalReference': 'EXT-552'}
STATE = {'transactionId': 'AT26X0099', 'partnerCode': 'VOLTEX', 'account.accountNumber': '04411998877', 'account.type': 'WALLET', 'customer.msisdn': '0733111222'}
OURS = {'ProcessTxn': PAY, 'LookupDetails': LOOK, 'TxnStatus': STAT, 'CreateAccount': MAKE, 'AccountStatus': STATE}
WHEN = datetime(2026, 12, 27, 9, 15, 30, tzinfo=timezone.utc)
MS, S = int(WHEN.timestamp() * 1000), int(WHEN.timestamp())
CASES = []


class Ask:
    """The document cannot answer it. Right when a person is asked, whatever is sent."""


class Add:
    """A field that our request needs for this partner: whatever carries it, by the name it got."""
    def __init__(self, like):
        self.like = like


def either(*what):
    return list(what)


def date(pattern):
    return WHEN.strftime(pattern)


ASK, REF = Ask(), either(PAY['txn.ref'], PAY['txn.externalId'])
ACC = Add(r'(?i)account|acc|customer|cust|meter|card|policy|bill|student|member|number|reference|ref|subscriber|loan|prn|numero|client|compteur|contract|control|invoice|id$')


def nested(flat):
    """{'a.b': 1, 'c.0.d': 2} as an object."""
    root = {}
    for path, value in flat.items():
        node, parts = root, path.split('.')
        for at, part in enumerate(parts):
            key, last = int(part) if part.isdigit() else part, at == len(parts) - 1
            fresh = value if last else [] if parts[at + 1].isdigit() else {}
            if isinstance(node, list) and key >= len(node):
                node.append(fresh)
            elif last or not isinstance(node, list) and key not in node:
                node[key] = fresh
            node = node[key]
    return root


def xml(root, flat, ns=''):
    def show(value, name, pad):
        if isinstance(value, dict):
            return f'{pad}<{name}>\n' + ''.join(show(v, k, pad + '  ') for k, v in value.items()) + f'{pad}</{name}>\n'
        return ''.join(show(v, name, pad) for v in value) if isinstance(value, list) else f'{pad}<{name}>{value}</{name}>\n'
    return show(nested(flat), root, '').strip().replace(f'<{root}>', f'<{root}{ns}>', 1)


def document(partner, name, what, url, ask, answer, good, bad, style='table', words=None, notes='', method='POST', wrap=None, answer_wrap=None, sample=None):
    """The contract as text. ask, answer: [(field, type, needed, description, example)]; style: how the fields are listed; wrap: the element around an XML message."""
    say = {'request': 'Request', 'response': 'Response', 'failed': 'Failed response', 'field': 'Field', 'type': 'Type', 'needed': 'Mandatory', 'about': 'Description', 'yes': 'Yes', 'no': 'No',
           'fields': 'Request parameters', 'back': 'Response parameters', **(words or {})}

    def called(field):
        return re.sub(r'\.\d+(?=\.|$)', '[]', field)

    def fields(rows, title):
        if not rows or style == 'samples':
            return ''
        if style == 'table':
            return (f"\n{title}:\n\n| {say['field']} | {say['type']} | {say['needed']} | {say['about']} |\n|---|---|---|---|\n"
                    + ''.join(f"| {called(field)} | {kind} | {say['yes'] if needed else say['no']} | {about} |\n" for field, kind, needed, about, _ in rows))
        if style == 'examples':
            return f"\n{title}:\n\n| {say['field']} | {say['about']} | Example |\n|---|---|---|\n" + ''.join(f"| {called(field)} | {about}{'' if needed else ' (optional)'} | {example} |\n" for field, _, needed,
             about, example in rows)
        return f'\n{title}:\n\n' + ''.join(f"- {called(field)} ({kind.lower()}, {'mandatory' if needed else 'optional'}): {about}\n" for field, kind, needed, about, _ in rows)

    def shown(flat, box):
        return xml(box, flat) if box else json.dumps(nested(flat) if isinstance(flat, dict) and any('.' in key for key in flat) else flat, indent=2, ensure_ascii=False)

    text = f"# {partner}\n\n## {name}\n{what}\n\n{method} {url}\n{fields(ask, say['fields'])}"
    if method != 'GET':
        text += f"\n{say['request']}:\n\n```\n{shown(sample if sample is not None else {field: example for field, _, _, _, example in ask}, wrap)}\n```\n"
    text += f"{fields(answer, say['back'])}\n{say['response']}:\n\n```\n{shown(good, answer_wrap)}\n```\n"
    if bad:
        text += f"\n{say['failed']}:\n\n```\n{shown(bad, answer_wrap)}\n```\n"
    return text + (f'\n{notes}\n' if notes else '')


def case(name, api, doc, want, replies, **more):
    """want: {partner field: what is sent for the input above}; replies: [(an answer of the partner, what of it we want in ours)]."""
    CASES.append({'id': name, 'api': api, 'doc': doc, 'want': want, 'replies': replies, **more})


# ---------------- Contracts of many kinds

case('volta-cents', 'ProcessTxn', document('Volta Power API', 'Vend Token', 'Sells prepaid electricity units to a customer.', 'https://uat.volta.example/v1/vend',
  [('requestId', 'String', 1, 'Unique id of the request, generated by the mobile operator', 'R1001'), ('meterNo', 'String', 1, 'Meter number of the customer', '04127765512'),
   ('amount', 'Number', 1, 'Amount in cents', 50000), ('currency', 'String', 1, 'ISO currency code', 'KES'),
   ('phone', 'String', 1, 'Phone number of the customer in international format without +', '254733000111'), ('source', 'String', 1, 'Always AIRTEL', 'AIRTEL'),
    ('requestTime', 'String', 1, 'Time of the request, yyyyMMddHHmmss', '20260101101500')],
  [('responseCode', 'String', 1, '00 means approved', '00'), ('responseMessage', 'String', 1, 'Text of the result', 'Approved'), ('token', 'String', 0, 'The token to key into the meter', ''),
   ('receiptNo', 'String', 0, 'Receipt of Volta', ''), ('units', 'Number', 0, 'Units in kWh', 0)],
  {'responseCode': '00', 'responseMessage': 'Approved', 'token': '1234 5678 9012 3456 7890', 'receiptNo': 'RC-1', 'units': 12.5}, {'responseCode': '05', 'responseMessage': 'Invalid meter'}),
  {'requestId': REF, 'meterNo': ACC, 'amount': 2500000, 'currency': 'UGX', 'phone': '256733111222', 'source': 'AIRTEL', 'requestTime': date('%Y%m%d%H%M%S')},
  [({'responseCode': '00', 'responseMessage': 'OK vended', 'token': '9999 8888 7777 6666 5555', 'receiptNo': 'RC-77', 'units': 3.4},
   {'status': 'SUCCESS', 'message': 'OK vended', 'partnerReference': 'RC-77', 'token': '9999 8888 7777 6666 5555'}),
   ({'responseCode': '12', 'responseMessage': 'Meter blocked'}, {'status': 'FAILED', 'message': 'Meter blocked', 'token': ''})])

case('aqua-codes', 'ProcessTxn', document('Aqua Nationale - Postpaid bills', 'Post Bill Payment', 'Posts a payment that was made for a water bill.', 'https://uat.aqua.example/rest/payments',
  [('ref_no', 'String', 1, 'Reference of the payment at the mobile money operator', 'MM-1'), ('customer_no', 'String', 1, 'Customer number printed on the bill', '300412'),
   ('amount_paid', 'String', 1, 'Amount with two decimals', '1500.00'), ('currency_code', 'String', 1, 'Numeric ISO 4217 code of the currency, for example 404 for KES', '404'),
   ('msisdn', 'String', 1, 'Phone that paid, in national format with the leading zero', '0722000111'), ('pay_date', 'String', 1, 'Date of the payment, dd/MM/yyyy', '01/01/2026'),
    ('pay_time', 'String', 1, 'Time of the payment, HH:mm', '10:15'), ('pay_channel', 'String', 1, '01 = Cash, 02 = Mobile money, 03 = Card', '01')],
  [('success', 'Boolean', 1, 'true when the payment was posted', True), ('message', 'String', 1, 'What happened', ''), ('data.receipt_number', 'String', 0, 'Number of the receipt', '')],
  {'success': True, 'message': 'Posted', 'data': {'receipt_number': 'W-1'}}, {'success': False, 'message': 'Unknown customer', 'data': None}, style='bullets'),
  {'ref_no': REF, 'customer_no': ACC, 'amount_paid': '25000.00', 'currency_code': '800', 'msisdn': '0733111222', 'pay_date': date('%d/%m/%Y'), 'pay_time': date('%H:%M'), 'pay_channel': '02'},
  [({'success': True, 'message': 'Thank you', 'data': {'receipt_number': 'W-99'}}, {'status': 'SUCCESS', 'message': 'Thank you', 'partnerReference': 'W-99'}),
   ({'success': False, 'message': 'Bill is closed', 'data': None}, {'status': 'FAILED', 'message': 'Bill is closed'})])

case('starview-renew', 'ProcessTxn', document('Starview TV', 'Renew Subscription', 'Renews the package of a subscriber after a payment.', 'https://uat.starview.example/api/renew',
  [('smartcard', 'String', 1, 'Number of the smart card in the decoder', '7029991112'), ('packageCode', 'String', 1, 'Code of the package, as returned by Get Packages', 'COMPE36'),
   ('months', 'Integer', 1, 'Number of months that are paid. Send 1 when nothing was chosen', 1), ('amount', 'Integer', 1, 'Amount paid in the local currency, without decimals', 95000),
   ('paymentRef', 'String', 1, 'Unique reference of the payment', 'P-1'), ('phone', 'String', 1, 'Phone of the payer, E.164 format, e.g. +254722000111', '+254722000111'),
    ('agentId', 'String', 1, 'Id that Starview gave to the partner. For Airtel it is 5521', '5521')],
  [('status', 'String', 1, '0 = successful, any other value is an error', '0'), ('statusDesc', 'String', 1, 'Description of the status', ''), ('transactionId', 'String', 0, 'Reference of Starview', '')],
  {'status': '0', 'statusDesc': 'Success', 'renewalDate': '2026-02-01', 'transactionId': 'SV-1'}, {'status': '14', 'statusDesc': 'Unknown smart card'}),
  {'smartcard': ACC, 'packageCode': ASK, 'months': 1, 'amount': 25000, 'paymentRef': REF, 'phone': '+256733111222', 'agentId': '5521'},
  [({'status': '0', 'statusDesc': 'Renewed', 'renewalDate': '2027-01-27', 'transactionId': 'SV-55'}, {'status': 'SUCCESS', 'message': 'Renewed', 'partnerReference': 'SV-55'}),
   ({'status': '20', 'statusDesc': 'Card is blocked'}, {'status': 'FAILED', 'message': 'Card is blocked'})])

case('edupay-fees', 'ProcessTxn', document('EduPay School Fees', 'Pay Fees', 'Records the payment of school fees for a student.', 'https://uat.edupay.example/fees/pay',
  [('studentNumber', 'String', 1, 'Registration number of the student', 'ST-2210'), ('payerName', 'String', 0, 'Name of the person who pays, if it is known', ''),
   ('payerPhone', 'String', 1, 'Phone number of the person who pays', '0722000111'), ('amount', 'Number', 1, 'Amount paid', 450000),
   ('transactionDate', 'String', 1, 'Day of the payment (ISO 8601 date)', '2026-01-01'),
   ('bankCode', 'String', 1, 'Fixed code of the partner: AIRTELUG', 'AIRTELUG'), ('transactionReference', 'String', 1, 'Transaction id of the partner, at most 50 characters', 'TX-1'),
    ('narration', 'String', 0, 'Free text of the payer', 'Fees')],
  [('code', 'Integer', 1, 'HTTP like code: 200 is a success', 200), ('description', 'String', 1, 'Text', ''), ('reference', 'String', 0, 'Reference of EduPay', '')],
  {'code': 200, 'description': 'Posted', 'reference': 'EDU-1'}, {'code': 404, 'description': 'Student not found'}, style='examples'),
  {'studentNumber': ACC, 'payerName': either('', Add('(?i)name'), ASK), 'payerPhone': either('0733111222', '256733111222'), 'amount': 25000, 'transactionDate': date('%Y-%m-%d'),
   'bankCode': 'AIRTELUG', 'transactionReference': REF, 'narration': 'Voltex bill'},
  [({'code': 200, 'description': 'Recorded', 'reference': 'EDU-9'}, {'status': 'SUCCESS', 'message': 'Recorded', 'partnerReference': 'EDU-9'}), ({'code': 409, 'description': 'Already paid'},
   {'status': 'FAILED', 'message': 'Already paid'})])

case('faulu-repay', 'ProcessTxn', document('Faulu Credit', 'Loan Repayment', 'Posts a repayment to the loan account of a borrower.', 'https://uat.faulu.example/loans/repayment',
  [('loanAccount', 'String', 1, 'Loan account of the borrower', 'LN-4410'), ('installmentAmount', 'Decimal(18,2)', 1, 'Amount that was repaid', 300.5),
   ('txnType', 'String', 1, 'REPAYMENT for loan repayments, SAVINGS for deposits to a savings account', 'REPAYMENT'), ('externalRef', 'String', 1, 'Your unique transaction reference', 'X-1'),
   ('currency', 'String', 1, 'Three letter currency code', 'ZMW'), ('valueDate', 'String', 1, 'yyyy-MM-dd', '2026-01-01'),
   ('customerPhone', 'String', 1, 'Mobile number of the borrower who paid, 12 digits', '260970000111')],
  [('resultCode', 'Integer', 1, '0 accepted, 1 rejected', 0), ('resultText', 'String', 1, 'Reason', ''), ('balanceAfter', 'Decimal', 0, 'Balance of the loan after the repayment', 0),
   ('postingId', 'String', 0, 'Id of the posting in our ledger', '')],
  {'resultCode': 0, 'resultText': 'Accepted', 'balanceAfter': 1200.5, 'postingId': 'PST-1'}, {'resultCode': 1, 'resultText': 'Loan is closed'}),
  {'loanAccount': ACC, 'installmentAmount': 25000, 'txnType': 'REPAYMENT', 'externalRef': REF, 'currency': 'UGX', 'valueDate': date('%Y-%m-%d'), 'customerPhone': '256733111222'},
  [({'resultCode': 0, 'resultText': 'Fine', 'balanceAfter': 10, 'postingId': 'PST-7'}, {'status': 'SUCCESS', 'message': 'Fine', 'partnerReference': 'PST-7'}), ({'resultCode': 1, 'resultText': 'Amount too high'},
   {'status': 'FAILED', 'message': 'Amount too high'})])

case('jubilee-premium', 'ProcessTxn', document('Jubilee Cover', 'Premium Payment Notification', 'Tells Jubilee that a customer paid the premium of a policy.', 'https://uat.jubilee.example/premium/notify',
  [('policyNumber', 'String', 1, 'Policy that the premium is for', 'POL-77812'), ('premium', 'Number', 1, 'Premium that was paid', 1200),
   ('paymentMethod', 'String', 1, 'One of MOBILE_MONEY, CARD, BANK_TRANSFER', 'CARD'), ('mobileNumber', 'String', 1, 'Nine digits, without the leading zero and without the country code', '722000111'),
   ('receiptNo', 'String', 1, 'Receipt number of the operator', 'QX1'),
   ('operator', 'String', 1, 'Name of the mobile operator: AIRTEL, MTN or SAFARICOM', 'SAFARICOM'), ('paidAt', 'String', 1, 'Date and time of the payment, yyyy-MM-dd HH:mm:ss', '2026-01-01 10:15:00')],
  [('acknowledged', 'String', 1, 'Y or N', 'Y'), ('remark', 'String', 0, 'Reason when it is N', '')], {'acknowledged': 'Y', 'remark': ''}, {'acknowledged': 'N', 'remark': 'Policy lapsed'}),
  {'policyNumber': ACC, 'premium': 25000, 'paymentMethod': 'MOBILE_MONEY', 'mobileNumber': '733111222', 'receiptNo': REF, 'operator': 'AIRTEL', 'paidAt': date('%Y-%m-%d %H:%M:%S')},
  [({'acknowledged': 'Y', 'remark': ''}, {'status': 'SUCCESS'}), ({'acknowledged': 'N', 'remark': 'No such policy'}, {'status': 'FAILED', 'message': 'No such policy'})])

case('tax-xml', 'ProcessTxn', document('Revenue Authority - Payment Notification', 'Notify Payment', 'The bank or operator notifies the authority of a tax payment.', 'https://uat.revenue.example/soap/notify',
  [('PRN', 'String', 1, 'Payment registration number that the taxpayer got from the authority', '2260001771'), ('AmountPaid', 'Decimal', 1, 'Amount paid by the taxpayer', '150000'),
   ('PaymentDate', 'DateTime', 1, 'yyyy-MM-ddTHH:mm:ss', '2026-01-01T10:15:00'), ('BankReference', 'String', 1, 'Reference of the payment at the bank or operator', 'BR1'),
   ('PaymentMode', 'String', 1, 'CA = cash, CQ = cheque, MM = mobile money', 'CA'),
   ('PayerMobile', 'String', 0, 'Mobile number of the payer, 256XXXXXXXXX', '256772000111')],
  [('StatusCode', 'String', 1, '000 when the notification was accepted', '000'), ('StatusDescription', 'String', 1, 'Text', ''), ('ReceiptNumber', 'String', 0, 'Receipt of the authority', '')],
  {'StatusCode': '000', 'StatusDescription': 'Accepted', 'ReceiptNumber': 'RA-1'}, {'StatusCode': '113', 'StatusDescription': 'PRN expired'}, wrap='PaymentNotification', answer_wrap='PaymentNotificationResponse'),
  {'PRN': ACC, 'AmountPaid': either('25000', '25000.00'), 'PaymentDate': date('%Y-%m-%dT%H:%M:%S'), 'BankReference': REF, 'PaymentMode': 'MM', 'PayerMobile': '256733111222'},
  [({'StatusCode': '000', 'StatusDescription': 'Received', 'ReceiptNumber': 'RA-77'}, {'status': 'SUCCESS', 'message': 'Received', 'partnerReference': 'RA-77'}),
   ({'StatusCode': '114', 'StatusDescription': 'PRN is paid already'}, {'status': 'FAILED', 'message': 'PRN is paid already'})], xml='PaymentNotificationResponse')

case('bet-deposit', 'ProcessTxn', document('GoalBet Wallet', 'Deposit', 'Credits the wallet of a player with money that he paid.', 'https://uat.goalbet.example/wallet/deposit',
  [('accountId', 'String', 1, 'The phone number of the player. It is his account number at GoalBet', '256752000111'), ('amount', 'Integer', 1, 'Amount in whole shillings', 5000),
   ('transactionId', 'String', 1, 'Id of the transaction at the operator. A second call with the same id is ignored', 'T-1'), ('timestamp', 'Long', 1, 'Unix time of the payment in milliseconds', 1767262500000),
   ('signature', 'String', 1, 'SHA-256 of accountId, amount, transactionId and the secret key', 'ab12cd')],
  [('status', 'String', 1, 'OK, DUPLICATE or ERROR', 'OK'), ('info', 'String', 0, 'More about an error', ''), ('depositId', 'String', 0, 'Id of the deposit', '')], {'status': 'OK', 'info': '', 'depositId': 'D-1'},
   {'status': 'ERROR', 'info': 'No such player'}, style='bullets'),
  {'accountId': '256733111222', 'amount': 25000, 'transactionId': REF, 'timestamp': either(MS, MS // 1000 * 1000), 'signature': ASK},
  [({'status': 'OK', 'info': '', 'depositId': 'D-88'}, {'status': 'SUCCESS', 'partnerReference': 'D-88'}), ({'status': 'ERROR', 'info': 'Player is blocked'}, {'status': 'FAILED', 'message': 'Player is blocked'})])

case('bundle-buy', 'ProcessTxn', document('Netlink Data Bundles', 'Purchase Bundle', 'Buys a data bundle for a phone number.', 'https://uat.netlink.example/bundles/purchase',
  [('beneficiary', 'String', 1, 'Phone number that gets the bundle', '256752000111'), ('payer', 'String', 1, 'Phone number that pays', '256752000111'),
   ('productId', 'String', 1, 'Id of the bundle from the catalogue', 'DATA-1GB'), ('price', 'Number', 1, 'Price of the bundle', 2000), ('currency', 'String', 1, 'Currency of the price', 'UGX'),
   ('partnerTxnId', 'String', 1, 'Your id for this purchase', 'N-1'), ('comment', 'String', 0, 'Any text', '')],
  [('state', 'String', 1, 'DELIVERED, or REJECTED with a reason', 'DELIVERED'), ('reason', 'String', 0, '', ''), ('orderId', 'String', 1, 'Id of the order at Netlink', '')],
   {'state': 'DELIVERED', 'reason': '', 'orderId': 'O-1'}, {'state': 'REJECTED', 'reason': 'Unknown product', 'orderId': 'O-2'}),
  {'beneficiary': '256733111222', 'payer': '256733111222', 'productId': ASK, 'price': 25000, 'currency': 'UGX', 'partnerTxnId': REF, 'comment': either('Voltex bill', '')},
  [({'state': 'DELIVERED', 'reason': '', 'orderId': 'O-91'}, {'status': 'SUCCESS', 'partnerReference': 'O-91'}), ({'state': 'REJECTED', 'reason': 'No stock', 'orderId': 'O-92'},
   {'status': 'FAILED', 'message': 'No stock'})])

FR = {'request': 'Requête', 'response': 'Réponse', 'failed': "Réponse en cas d'échec", 'field': 'Champ', 'type': 'Type', 'needed': 'Obligatoire', 'about': 'Description', 'yes': 'Oui', 'no': 'Non',
 'fields': 'Paramètres de la requête', 'back': 'Paramètres de la réponse'}
case('snel-french', 'ProcessTxn', document('SNEL - Achat de crédit électrique', 'Achat de jeton', "Achète un jeton d'électricité pour un compteur prépayé.", 'https://recette.snel.example/api/achat',
  [('numeroCompteur', 'Chaîne', 1, 'Numéro du compteur du client', '04127765512'), ('montant', 'Nombre', 1, 'Montant payé, toutes taxes comprises', 5000), ('devise', 'Chaîne', 1, 'Code ISO de la devise', 'CDF'),
   ('telephone', 'Chaîne', 1, 'Téléphone du client au format international sans le signe +', '243970000111'), ('dateOperation', 'Chaîne', 1, "Date de l'opération au format jj/mm/aaaa hh:mm", '01/01/2026 10:15'),
   ('referenceOperation', 'Chaîne', 1, "Référence unique de l'opération chez l'opérateur", 'OP-1'), ('canal', 'Chaîne', 1, 'Toujours MOBILE', 'MOBILE')],
  [('codeRetour', 'Chaîne', 1, '00 = succès', '00'), ('libelle', 'Chaîne', 1, 'Libellé du résultat', ''), ('jeton', 'Chaîne', 0, 'Le jeton à saisir', ''), ('numeroRecu', 'Chaîne', 0, 'Numéro du reçu', '')],
  {'codeRetour': '00', 'libelle': 'Paiement enregistré', 'jeton': '1111 2222 3333 4444 5555', 'numeroRecu': 'R-1'}, {'codeRetour': '51', 'libelle': 'Compteur inconnu'}, words=FR),
  {'numeroCompteur': ACC, 'montant': 25000, 'devise': 'UGX', 'telephone': '256733111222', 'dateOperation': date('%d/%m/%Y %H:%M'), 'referenceOperation': REF, 'canal': 'MOBILE'},
  [({'codeRetour': '00', 'libelle': 'Merci', 'jeton': '5555 4444 3333 2222 1111', 'numeroRecu': 'R-9'}, {'status': 'SUCCESS', 'message': 'Merci', 'partnerReference': 'R-9', 'token': '5555 4444 3333 2222 1111'}),
   ({'codeRetour': '60', 'libelle': 'Montant insuffisant'}, {'status': 'FAILED', 'message': 'Montant insuffisant'})])

PT = {'request': 'Pedido', 'response': 'Resposta', 'failed': 'Resposta de erro', 'field': 'Campo', 'type': 'Tipo', 'needed': 'Obrigatório', 'about': 'Descrição', 'yes': 'Sim', 'no': 'Não',
 'fields': 'Parâmetros do pedido', 'back': 'Parâmetros da resposta'}
case('fipag-portuguese', 'ProcessTxn', document('Águas de Moçambique', 'Registar Pagamento', 'Regista o pagamento de uma factura de água.', 'https://testes.aguas.example/api/pagamentos',
  [('numeroCliente', 'Texto', 1, 'Número do cliente na factura', '300412'), ('valor', 'Decimal', 1, 'Valor pago', 750.0), ('moeda', 'Texto', 1, 'Moeda do pagamento', 'MZN'),
   ('dataHora', 'Texto', 1, 'Data e hora do pagamento, yyyy-MM-dd HH:mm:ss', '2026-01-01 10:15:00'), ('referencia', 'Texto', 1, 'Referência da transacção na operadora', 'RF-1'),
   ('telefone', 'Texto', 1, 'Telefone de quem pagou, com o indicativo do país', '258860000111')],
  [('estado', 'Texto', 1, 'SUCESSO ou ERRO', 'SUCESSO'), ('mensagem', 'Texto', 1, 'Mensagem', ''), ('recibo', 'Texto', 0, 'Número do recibo', '')],
   {'estado': 'SUCESSO', 'mensagem': 'Pagamento registado', 'recibo': 'RB-1'}, {'estado': 'ERRO', 'mensagem': 'Cliente não encontrado'}, words=PT),
  {'numeroCliente': ACC, 'valor': 25000, 'moeda': 'UGX', 'dataHora': date('%Y-%m-%d %H:%M:%S'), 'referencia': REF, 'telefone': '256733111222'},
  [({'estado': 'SUCESSO', 'mensagem': 'Obrigado', 'recibo': 'RB-7'}, {'status': 'SUCCESS', 'message': 'Obrigado', 'partnerReference': 'RB-7'}), ({'estado': 'ERRO', 'mensagem': 'Factura fechada'},
   {'status': 'FAILED', 'message': 'Factura fechada'})])

case('meter-lookup-get', 'LookupDetails', document('Volta Power API', 'Meter Details', 'Returns the customer of a meter and what he still owes.', 'https://uat.volta.example/v1/meters/{meterNo}?phone={phone}',
  [('meterNo', 'String', 1, 'Meter number that the customer typed', '04127765512'), ('phone', 'String', 0, 'Phone of the customer, 2547XXXXXXXX', '254733000111')],
  [('name', 'String', 1, 'Name of the customer', ''), ('meterNo', 'String', 1, 'The meter number', ''), ('outstanding', 'Integer', 1, 'What the customer owes, in cents', 0),
   ('active', 'Boolean', 1, 'false when the meter is blocked', True)],
  {'name': 'Asha Rao', 'meterNo': '04127765512', 'outstanding': 350000, 'active': True}, {'error': 'METER_NOT_FOUND', 'message': 'No such meter'}, method='GET'),
  {'meterNo': '04411998877', 'phone': '256733111222'},
  [({'name': 'John Okello', 'meterNo': '04411998877', 'outstanding': 125050, 'active': True}, {'status': 'SUCCESS', 'customer.name': 'John Okello', 'customer.accountNumber': '04411998877', 'amountDue': 1250.5}),
   ({'error': 'METER_BLOCKED', 'message': 'This meter is blocked'}, {'status': 'FAILED', 'message': 'This meter is blocked'})], country='KE')

case('soap-lookup', 'LookupDetails', document('City Water - Billing Service', 'Validate Account', 'Checks an account and returns its owner and balance.', 'https://uat.citywater.example/BillingService',
  [('Username', 'string', 1, 'User of the partner', 'airtel'), ('AccountNo', 'string', 1, 'Account number to check', '300412'), ('ServiceCode', 'string', 1, 'WATER for water, SEWER for sewerage only', 'WATER'),
   ('RequestDate', 'dateTime', 1, 'Date and time of the request', '2026-01-01T10:15:00')],
  [('ResultCode', 'int', 1, '0 = the account exists', 0), ('ResultDesc', 'string', 1, '', ''), ('FirstName', 'string', 0, '', ''), ('LastName', 'string', 0, '', ''),
   ('BalanceDue', 'decimal', 0, 'Amount that is due today', 0)],
  {'ResultCode': '0', 'ResultDesc': 'Valid', 'FirstName': 'Asha', 'LastName': 'Rao', 'BalanceDue': '1200.50'}, {'ResultCode': '7', 'ResultDesc': 'Account does not exist'},
   wrap='ValidateAccountRequest', answer_wrap='ValidateAccountResponse'),
  {'Username': 'airtel', 'AccountNo': '04411998877', 'ServiceCode': 'WATER', 'RequestDate': ASK},
  [({'ResultCode': '0', 'ResultDesc': 'Found', 'FirstName': 'John', 'LastName': 'Okello', 'BalanceDue': '88.00'}, {'status': 'SUCCESS', 'message': 'Found', 'customer.name': 'John Okello', 'amountDue': 88}),
   ({'ResultCode': '9', 'ResultDesc': 'Account closed'}, {'status': 'FAILED', 'message': 'Account closed'})], xml='ValidateAccountResponse')

case('status-query', 'TxnStatus', document('Volta Power API', 'Query Payment', 'Tells what became of a payment that was sent before.', 'https://uat.volta.example/v1/payments/query',
  [('originalReference', 'String', 1, 'The requestId of the payment that is asked about', 'R1001'), ('operator', 'String', 1, 'Always AIRTEL', 'AIRTEL')],
  [('responseCode', 'String', 1, '00 when the payment was found', '00'), ('paymentStatus', 'String', 0, 'POSTED, PENDING or REVERSED', 'POSTED'), ('receipt', 'String', 0, 'Receipt of Volta', ''),
   ('responseMessage', 'String', 1, '', '')],
  {'responseCode': '00', 'responseMessage': 'Found', 'paymentStatus': 'POSTED', 'receipt': 'RC-1'}, {'responseCode': '25', 'responseMessage': 'No such payment'}),
  {'originalReference': 'AT26X0099', 'operator': 'AIRTEL'},
  [({'responseCode': '00', 'responseMessage': 'Here it is', 'paymentStatus': 'POSTED', 'receipt': 'RC-31'}, {'status': 'SUCCESS', 'message': 'Here it is', 'transactionStatus': either('POSTED', 'COMPLETED'),
   'partnerReference': 'RC-31'}), ({'responseCode': '25', 'responseMessage': 'Nothing found'}, {'status': 'FAILED', 'message': 'Nothing found'})])

case('open-account', 'CreateAccount', document('Akiba Savings', 'Register Member', 'Registers a new member and opens a savings account.', 'https://uat.akiba.example/members',
  [('fullName', 'String', 1, 'First and last name of the member', 'Jane Doe'), ('mobile', 'String', 1, 'Mobile number with country code', '254722000111'),
   ('accountType', 'String', 1, 'W for wallet, S for savings', 'S'), ('currency', 'String', 1, 'Currency of the account', 'KES'), ('partnerReference', 'String', 1, 'Your reference for this request', 'A-1'),
   ('nationalId', 'String', 1, 'Number of the national identity card', '22100417')],
  [('result', 'String', 1, 'OK or NOK', 'OK'), ('customerNumber', 'String', 0, 'Number of the new account', ''), ('errorText', 'String', 0, 'Why it was refused', '')],
   {'result': 'OK', 'customerNumber': 'C-1', 'errorText': None}, {'result': 'NOK', 'customerNumber': None, 'errorText': 'Member exists'}),
  {'fullName': 'Grace Atim', 'mobile': '256733111222', 'accountType': 'W', 'currency': 'UGX', 'partnerReference': either('AT26X0099', 'EXT-552'), 'nationalId': ASK},
  [({'result': 'OK', 'customerNumber': 'C-991', 'errorText': None}, {'status': 'SUCCESS', 'accountNumber': 'C-991'}), ({'result': 'NOK', 'customerNumber': None, 'errorText': 'Too young'},
   {'status': 'FAILED', 'message': 'Too young'})])

case('account-state', 'AccountStatus', document('Akiba Savings', 'Account Status', 'Says whether an account can be used.', 'https://uat.akiba.example/accounts/status',
  [('accountNo', 'String', 1, 'Account number', 'C-1'), ('requestRef', 'String', 1, 'Your reference', 'A-1')],
  [('rc', 'Integer', 1, '0 = found, 1 = not found', 0), ('state', 'String', 0, 'A = active, S = suspended, C = closed', 'A'), ('text', 'String', 1, '', '')], {'rc': 0, 'state': 'A', 'text': 'Found'},
   {'rc': 1, 'text': 'Unknown account'}, style='bullets'),
  {'accountNo': '04411998877', 'requestRef': 'AT26X0099'},
  [({'rc': 0, 'state': 'A', 'text': 'There'}, {'status': 'SUCCESS', 'accountStatus': 'ACTIVE', 'message': 'There'}), ({'rc': 0, 'state': 'S', 'text': 'There'}, {'status': 'SUCCESS', 'accountStatus': 'SUSPENDED'}),
   ({'rc': 1, 'text': 'No account'}, {'status': 'FAILED', 'message': 'No account'})])

case('bills-with-total', 'LookupDetails', document('City Council', 'Get Bills', 'Returns the open bills of a customer.', 'https://uat.council.example/bills/search',
  [('customerId', 'String', 1, 'Customer number', '300412'), ('msisdn', 'String', 0, 'Phone of the caller', '0722000111')],
  [('status', 'String', 1, 'OK or ERROR', 'OK'), ('customer.name', 'String', 0, 'Name of the customer', ''), ('bills.0.billNo', 'String', 0, 'Number of the bill', ''),
   ('bills.0.dueAmount', 'Number', 0, 'Open amount of the bill', 0), ('totalDue', 'Number', 0, 'Sum of all open bills', 0)],
  {'status': 'OK', 'customer': {'name': 'Asha Rao'}, 'bills': [{'billNo': 'B1', 'dueAmount': 1200.5}, {'billNo': 'B2', 'dueAmount': 300}], 'totalDue': 1500.5}, {'status': 'ERROR', 'message': 'Customer not found'}),
  {'customerId': '04411998877', 'msisdn': either('0733111222', '256733111222')},
  [({'status': 'OK', 'customer': {'name': 'John Okello'}, 'bills': [{'billNo': 'B7', 'dueAmount': 10}, {'billNo': 'B8', 'dueAmount': 20}], 'totalDue': 30},
   {'status': 'SUCCESS', 'customer.name': 'John Okello', 'amountDue': 30}), ({'status': 'ERROR', 'message': 'Try later'}, {'status': 'FAILED', 'message': 'Try later'})])

case('payments-in-a-list', 'ProcessTxn', document('Payhub Aggregator', 'Submit Payments', 'Submits one or more payments. Airtel sends one payment in each call.', 'https://uat.payhub.example/payments/batch',
  [('batchId', 'String', 1, 'Unique id of the batch', 'B-1'), ('payments.0.account', 'String', 1, 'Account of the customer at the biller', '300412'), ('payments.0.amount', 'Number', 1, 'Amount paid', 1500),
   ('payments.0.currency', 'String', 1, 'ISO code', 'KES'), ('payments.0.reference', 'String', 1, 'Unique reference of the payment', 'P-1'),
   ('payments.0.biller', 'String', 1, 'Code of the biller that is paid', 'KPLC')],
  [('batchStatus', 'String', 1, 'ACCEPTED or REFUSED', 'ACCEPTED'), ('results.0.reference', 'String', 1, '', ''), ('results.0.receipt', 'String', 0, 'Receipt of the payment', ''),
   ('error', 'String', 0, 'Reason of a refusal', '')],
  {'batchStatus': 'ACCEPTED', 'results': [{'reference': 'P-1', 'receipt': 'RC-1'}]}, {'batchStatus': 'REFUSED', 'error': 'Unknown biller'}),
  {'batchId': REF, 'payments.0.account': ACC, 'payments.0.amount': 25000, 'payments.0.currency': 'UGX', 'payments.0.reference': REF, 'payments.0.biller': either('voltex_power', ASK)},
  [({'batchStatus': 'ACCEPTED', 'results': [{'reference': 'P-9', 'receipt': 'RC-91'}]}, {'status': 'SUCCESS', 'partnerReference': 'RC-91'}), ({'batchStatus': 'REFUSED', 'error': 'Account closed'},
   {'status': 'FAILED', 'message': 'Account closed'})])

case('with-fees', 'ProcessTxn', document('Lipa Gateway', 'Capture Payment', 'Captures a payment that the operator has collected.', 'https://uat.lipa.example/capture',
  [('order.id', 'String', 1, 'Order that is paid, as the customer typed it', 'ORD-1'), ('order.amount', 'Number', 1, 'Amount of the order', 1500),
   ('order.fee', 'Number', 1, 'Fee of the operator, 0 when there is none', 0), ('order.total', 'Number', 1, 'Amount and fee together', 1500),
   ('customer.phone', 'String', 1, 'Phone in the format +CCNNNNNNNNN', '+254722000111'), ('customer.country', 'String', 1, 'Two letter ISO code of the country', 'KE'),
   ('meta.reference', 'String', 1, 'Reference of the operator', 'L-1'), ('meta.createdAt', 'String', 1, 'ISO 8601 with time zone', '2026-01-01T10:15:00Z'),
    ('meta.provider', 'String', 1, 'airtel_money', 'airtel_money')],
  [('result.code', 'String', 1, 'S means success, E means error, P means that it is still being processed', 'S'), ('result.text', 'String', 1, '', ''), ('payment.id', 'String', 0, 'Id of the payment at Lipa', '')],
  {'result': {'code': 'S', 'text': 'Captured'}, 'payment': {'id': 'LP-1'}}, {'result': {'code': 'E', 'text': 'Order is paid'}}),
  {'order.id': ACC, 'order.amount': 25000, 'order.fee': 0, 'order.total': 25000, 'customer.phone': '+256733111222', 'customer.country': 'UG', 'meta.reference': REF,
   'meta.createdAt': either('2026-12-27T09:15:30.000Z', '2026-12-27T09:15:30Z', '2026-12-27T09:15:30+00:00'), 'meta.provider': 'airtel_money'},
  [({'result': {'code': 'S', 'text': 'Done'}, 'payment': {'id': 'LP-8'}}, {'status': 'SUCCESS', 'message': 'Done', 'partnerReference': 'LP-8'}), ({'result': {'code': 'E', 'text': 'No order'}},
   {'status': 'FAILED', 'message': 'No order'})])

case('error-object', 'ProcessTxn', document('Solaris Pay-as-you-go', 'Add Credit', 'Adds days of light to a solar kit after a payment.', 'https://uat.solaris.example/credit',
  [('serialNumber', 'String', 1, 'Serial number of the solar kit', 'SK-99812'), ('amount', 'Number', 1, 'Amount paid', 1500), ('txn', 'String', 1, 'Your transaction id', 'S-1'),
   ('msisdn', 'String', 1, 'Phone that paid, digits only, starting with the country code', '254722000111')],
  [('credit.id', 'String', 0, 'Id of the credit', ''), ('credit.days', 'Integer', 0, 'Days that were added', 7), ('error.code', 'String', 0, 'Only when it failed', ''),
   ('error.message', 'String', 0, 'Only when it failed', '')],
  {'credit': {'id': 'CR-1', 'days': 7}}, {'error': {'code': 'E12', 'message': 'Unknown kit'}}, style='examples'),
  {'serialNumber': ACC, 'amount': 25000, 'txn': REF, 'msisdn': '256733111222'},
  [({'credit': {'id': 'CR-71', 'days': 30}}, {'status': 'SUCCESS', 'partnerReference': 'CR-71'}), ({'error': {'code': 'E30', 'message': 'Kit is locked'}}, {'status': 'FAILED', 'message': 'Kit is locked'})])

case('country-codes', 'ProcessTxn', document('Remit Africa', 'Pay Out', 'Pays money to the wallet of a receiver.', 'https://uat.remit.example/payout',
  [('receiver.dialCode', 'Integer', 1, 'Country dialling code, for example 254', 254), ('receiver.localNumber', 'String', 1, 'Phone without dialling code and without the leading zero', '722000111'),
   ('receiver.country', 'String', 1, 'ISO 3166 alpha-3, for example KEN', 'KEN'), ('money.minorUnits', 'Integer', 1, 'Amount in the smallest unit of the currency', 150000),
   ('money.currency', 'String', 1, 'ISO 4217', 'KES'), ('language', 'String', 0, 'en or fr. Default en', 'en'), ('ourRef', 'String', 1, 'Unique for each payout', 'O-1')],
  [('ok', 'Boolean', 1, '', True), ('payoutId', 'String', 0, '', ''), ('why', 'String', 0, 'Reason when ok is false', '')], {'ok': True, 'payoutId': 'PO-1'}, {'ok': False, 'why': 'Limit exceeded'}),
  {'receiver.dialCode': 256, 'receiver.localNumber': '733111222', 'receiver.country': 'UGA', 'money.minorUnits': either(2500000, ASK), 'money.currency': 'UGX', 'language': 'en', 'ourRef': REF},
  [({'ok': True, 'payoutId': 'PO-55'}, {'status': 'SUCCESS', 'partnerReference': 'PO-55'}), ({'ok': False, 'why': 'Wallet closed'}, {'status': 'FAILED', 'message': 'Wallet closed'})])

case('pending-codes', 'ProcessTxn', document('Bima Micro Insurance', 'Pay Contribution', 'Takes the monthly contribution of a member.', 'https://uat.bima.example/contribution',
  [('memberNo', 'String', 1, 'Membership number', 'M-1'), ('contribution', 'Number', 1, 'Amount of the contribution', 200), ('period', 'String', 1, 'Month that is paid for, yyyyMM', '202601'),
   ('paymentId', 'String', 1, 'Id of the payment at the operator', 'B-1'), ('paidBy', 'String', 1, 'Phone number, local format 07XXXXXXXX', '0722000111')],
  [('responseCode', 'String', 1, 'See the table of codes', '000'), ('responseDescription', 'String', 1, '', ''), ('contributionId', 'String', 0, '', '')],
   {'responseCode': '000', 'responseDescription': 'Posted', 'contributionId': 'CB-1'}, {'responseCode': '091', 'responseDescription': 'Member unknown'},
  notes='## Response codes\n\n| Code | Meaning |\n|---|---|\n| 000 | Success |\n| 010 | Success, but the member is in arrears |\n| 050 | Pending, ask again later |\n| 091 | Unknown member |\n| 099 | System error |'),
  {'memberNo': ACC, 'contribution': 25000, 'period': either(date('%Y%m'), ASK), 'paymentId': REF, 'paidBy': '0733111222'},
  [({'responseCode': '000', 'responseDescription': 'Thanks', 'contributionId': 'CB-5'}, {'status': 'SUCCESS', 'message': 'Thanks', 'partnerReference': 'CB-5'}),
   ({'responseCode': '010', 'responseDescription': 'Arrears', 'contributionId': 'CB-6'}, {'status': 'SUCCESS', 'partnerReference': 'CB-6'}), ({'responseCode': '099', 'responseDescription': 'Down'},
   {'status': 'FAILED', 'message': 'Down'})])

case('samples-only', 'ProcessTxn', document('Kopa Fuel Cards', 'Top Up Card', 'Adds money to a fuel card.', 'https://uat.kopa.example/cards/topup',
  [('header.msgId', 'String', 1, '', 'MSG-20260101-0001'), ('header.sentAt', 'String', 1, '', '2026-01-01T10:15:00'), ('header.sender', 'String', 1, '', 'AIRTELMONEY'),
   ('body.cardNumber', 'String', 1, '', '6399100012345678'), ('body.topUpAmount', 'String', 1, '', '1500.00'), ('body.ccy', 'String', 1, '', 'KES'), ('body.payerPhone', 'String', 1, '', '254722000111'),
   ('body.txnRef', 'String', 1, '', 'TXR0001')], [],
  {'header': {'msgId': 'MSG-20260101-0001'}, 'body': {'result': 'APPROVED', 'approvalCode': '771203', 'narrative': 'Card topped up'}}, {'header': {'msgId': 'MSG-20260101-0001'},
   'body': {'result': 'DECLINED', 'narrative': 'Card expired'}}, style='samples'),
  {'header.msgId': REF, 'header.sentAt': date('%Y-%m-%dT%H:%M:%S'), 'header.sender': 'AIRTELMONEY', 'body.cardNumber': ACC, 'body.topUpAmount': '25000.00', 'body.ccy': 'UGX', 'body.payerPhone': '256733111222',
   'body.txnRef': REF},
  [({'header': {'msgId': 'X'}, 'body': {'result': 'APPROVED', 'approvalCode': '900001', 'narrative': 'Fine'}}, {'status': 'SUCCESS', 'message': 'Fine', 'partnerReference': '900001'}), ({'header': {'msgId': 'X'},
   'body': {'result': 'DECLINED', 'narrative': 'Card stolen'}}, {'status': 'FAILED', 'message': 'Card stolen'})])

case('name-and-units', 'LookupDetails', document('Mazao Farm Inputs', 'Find Farmer', 'Looks up a farmer and his open order.', 'https://uat.mazao.example/farmers/find',
  [('farmerCode', 'String', 1, 'Code of the farmer', 'F-1'), ('requestedBy', 'String', 1, 'Phone of the person who asks, in international format', '254722000111'),
   ('country', 'String', 1, 'ISO country code', 'KE')],
  [('found', 'Boolean', 1, '', True), ('farmer.surname', 'String', 0, 'Family name', ''), ('farmer.otherNames', 'String', 0, 'First and middle names', ''),
   ('order.balance', 'String', 0, 'Balance with thousands separators', '1,200.00'), ('order.currency', 'String', 0, '', ''), ('reason', 'String', 0, 'Why nothing was found', '')],
  {'found': True, 'farmer': {'surname': 'Rao', 'otherNames': 'Asha Lina'}, 'order': {'balance': '1,200.00', 'currency': 'KES'}}, {'found': False, 'reason': 'No such farmer'}),
  {'farmerCode': '04411998877', 'requestedBy': '256733111222', 'country': 'UG'},
  [({'found': True, 'farmer': {'surname': 'Okello', 'otherNames': 'John P'}, 'order': {'balance': '13,450.75', 'currency': 'UGX'}}, {'status': 'SUCCESS', 'customer.name': either('John P Okello', 'Okello John P'),
   'amountDue': 13450.75}), ({'found': False, 'reason': 'Code is old'}, {'status': 'FAILED', 'message': 'Code is old'})])


# ---------------- Contracts of many kinds, the second part: written after the first one was read well

case('H-iso-message', 'ProcessTxn', document('Umeme Switch - ISO 8583', 'Payment 0200', 'A payment for an electricity account is sent as a financial request.', 'https://uat.umeme.example/iso',
  [('0', 'n4', 1, 'Message type, 0200', '0200'), ('3', 'n6', 1, 'Processing code, 500000 for bill payments', '500000'), ('4', 'n12', 1, 'Amount in minor units, zero filled', '000000150000'),
   ('7', 'n10', 1, 'Transmission date and time MMddHHmmss', '0101101500'), ('11', 'n6', 1, 'System trace audit number', '000123'), ('37', 'an12', 1, 'Retrieval reference number', '600110000123'),
   ('49', 'n3', 1, 'Currency code, numeric', '800'), ('102', 'ans28', 1, 'Account of the customer at Umeme', '2001997761')],
  [('39', 'an2', 1, 'Response code, 00 approved', '00'), ('38', 'an6', 0, 'Approval code', '')], {'0': '0210', '39': '00', '38': '771203', '102': '2001997761'}, {'0': '0210', '39': '14', '102': '2001997761'}),
  {'0': '0200', '3': '500000', '4': either('000002500000', ASK), '7': date('%m%d%H%M%S'), '11': either(ASK, REF[0], REF[1]), '37': either(ASK, REF[0], REF[1]), '49': '800', '102': ACC},
  [({'0': '0210', '39': '00', '38': '900111', '102': '1'}, {'status': 'SUCCESS', 'partnerReference': '900111'}), ({'0': '0210', '39': '51', '102': '1'}, {'status': 'FAILED'})])

case('H-thebe', 'ProcessTxn', document('Botswana Prepaid Utilities', 'Credit Vend', 'Vends a credit token.', 'https://uat.bpu.example/vend',
  [('ClientRef', 'String', 1, 'Reference of the client for this vend', 'C1'), ('MeterSerial', 'String', 1, 'Serial number of the meter', '04127765512'),
   ('TenderAmount', 'Integer', 1, 'Tendered amount in thebe (1 pula = 100 thebe)', 5000), ('TenderCurrency', 'String', 1, 'BWP', 'BWP'),
   ('CustomerCell', 'String', 1, 'Cellphone, digits only with country code', '26771000111'), ('TerminalTime', 'String', 1, 'ISO local date and time without zone', '2026-01-01T10:15:00')],
  [('Outcome', 'String', 1, 'Success or Failure', 'Success'), ('Reason', 'String', 0, '', ''), ('TokenNumber', 'String', 0, '20 digits', ''), ('ReceiptNumber', 'String', 0, '', '')],
   {'Outcome': 'Success', 'Reason': '', 'TokenNumber': '12345678901234567890', 'ReceiptNumber': 'BR-1'}, {'Outcome': 'Failure', 'Reason': 'Meter not registered'}),
  {'ClientRef': REF, 'MeterSerial': ACC, 'TenderAmount': 2500000, 'TenderCurrency': either('UGX', 'BWP'), 'CustomerCell': '256733111222', 'TerminalTime': date('%Y-%m-%dT%H:%M:%S')},
  [({'Outcome': 'Success', 'Reason': '', 'TokenNumber': '99990000111122223333', 'ReceiptNumber': 'BR-8'}, {'status': 'SUCCESS', 'token': '99990000111122223333', 'partnerReference': 'BR-8'}),
   ({'Outcome': 'Failure', 'Reason': 'Below minimum'}, {'status': 'FAILED', 'message': 'Below minimum'})])

case('H-pesewas', 'ProcessTxn', document('GhanaPost Rent', 'Receive Rent', 'Receives the rent that a tenant pays.', 'https://uat.gprent.example/api/v2/rent',
  [('tenant_code', 'String', 1, 'Code of the tenant', 'T-1'), ('amt', 'Integer', 1, 'Amount in pesewas, i.e. GHS 1.00 is sent as 100', 5000),
   ('channel', 'String', 1, 'The channel that the customer used: USSD, APP or WEB', 'USSD'), ('momo_number', 'String', 1, 'Mobile money number that paid (233XXXXXXXXX)', '233261000111'),
   ('txn_ref', 'String', 1, 'Unique, used to find duplicates', 'G-1'), ('callback', 'String', 0, 'URL that we call when the payment is settled', 'https://client.example/cb')],
  [('statusCode', 'String', 1, 'RENT-200 is a success, everything else is an error', 'RENT-200'), ('msg', 'String', 1, '', ''), ('rentReceipt', 'String', 0, '', '')],
   {'statusCode': 'RENT-200', 'msg': 'Received', 'rentReceipt': 'RR-1'}, {'statusCode': 'RENT-404', 'msg': 'No such tenant'}, style='bullets'),
  {'tenant_code': ACC, 'amt': 2500000, 'channel': either('USSD', 'ussd'), 'momo_number': '256733111222', 'txn_ref': REF, 'callback': either('', ASK)},
  [({'statusCode': 'RENT-200', 'msg': 'Thank you', 'rentReceipt': 'RR-9'}, {'status': 'SUCCESS', 'message': 'Thank you', 'partnerReference': 'RR-9'}), ({'statusCode': 'RENT-500', 'msg': 'Try later'},
   {'status': 'FAILED', 'message': 'Try later'})])

case('H-new-client', 'CreateAccount', document('Ubora Microfinance', 'Create Client', 'Creates a client and his first account.', 'https://uat.ubora.example/clients',
  [('client.first_name', 'String', 1, '', 'Jane'), ('client.surname', 'String', 1, '', 'Doe'), ('client.phone', 'String', 1, 'Local format, 10 digits', '0722000111'), ('client.gender', 'String', 1, 'M or F', 'F'),
   ('client.dob', 'String', 1, 'Date of birth, yyyy-MM-dd', '1990-01-01'), ('account.product', 'String', 1, 'WALLET or FIXED', 'FIXED'), ('account.ccy', 'String', 1, 'ISO currency', 'KES'),
   ('requestId', 'String', 1, 'Unique id of the request', 'U-1'), ('source', 'String', 1, 'Code of the partner: AIRTEL_AFRICA', 'AIRTEL_AFRICA')],
  [('created', 'Boolean', 1, '', True), ('accountId', 'String', 0, 'Id of the new account', ''), ('failureReason', 'String', 0, '', '')], {'created': True, 'accountId': 'AC-1'},
   {'created': False, 'failureReason': 'Phone is registered already'}, style='examples'),
  {'client.first_name': 'Grace', 'client.surname': 'Atim', 'client.phone': '0733111222', 'client.gender': ASK, 'client.dob': ASK, 'account.product': 'WALLET', 'account.ccy': 'UGX', 'requestId': either('AT26X0099',
   'EXT-552'), 'source': 'AIRTEL_AFRICA'},
  [({'created': True, 'accountId': 'AC-61'}, {'status': 'SUCCESS', 'accountNumber': 'AC-61'}), ({'created': False, 'failureReason': 'Blacklisted'}, {'status': 'FAILED', 'message': 'Blacklisted'})])

case('H-loan-lookup', 'LookupDetails', document('Faulu Credit', 'Loan Enquiry', 'Returns the state of a loan before a repayment is made.', 'https://uat.faulu.example/loans/enquiry',
  [('loanAccount', 'String', 1, 'Loan account that the borrower typed', 'LN-1'), ('initiatorPhone', 'String', 1, 'Phone of the borrower, 12 digits', '260970000111'),
   ('countryCode', 'String', 1, 'ISO alpha-2', 'ZM')],
  [('resultCode', 'Integer', 1, '0 found, 1 not found, 2 closed', 0), ('resultText', 'String', 1, '', ''), ('borrower.fullName', 'String', 0, '', ''), ('loan.principal', 'Decimal', 0, 'Amount that was lent', 0),
   ('loan.instalment', 'Decimal', 0, 'Next instalment', 0), ('loan.totalOutstanding', 'Decimal', 0, 'Everything that is still to be repaid', 0)],
  {'resultCode': 0, 'resultText': 'Found', 'borrower': {'fullName': 'Asha Rao'}, 'loan': {'principal': 5000, 'instalment': 450, 'totalOutstanding': 1200.5}}, {'resultCode': 1, 'resultText': 'No such loan'}),
  {'loanAccount': '04411998877', 'initiatorPhone': '256733111222', 'countryCode': 'UG'},
  [({'resultCode': 0, 'resultText': 'Yes', 'borrower': {'fullName': 'John Okello'}, 'loan': {'principal': 9000, 'instalment': 100, 'totalOutstanding': 777.7}},
   {'status': 'SUCCESS', 'message': 'Yes', 'customer.name': 'John Okello', 'amountDue': 777.7}), ({'resultCode': 2, 'resultText': 'Closed'}, {'status': 'FAILED', 'message': 'Closed'})])

case('H-status-numbers', 'TxnStatus', document('Starview TV', 'Get Payment Status', 'Returns the state of an earlier payment.', 'https://uat.starview.example/api/status',
  [('paymentRef', 'String', 1, 'The paymentRef of the earlier request', 'P-1'), ('agentId', 'String', 1, 'For Airtel it is 5521', '5521')],
  [('error', 'Integer', 1, '0 = no error', 0), ('errorText', 'String', 1, '', ''), ('paymentState', 'Integer', 0, '1 = paid, 2 = still open, 3 = failed', 1),
   ('starviewId', 'String', 0, 'Our id of the payment', '')], {'error': 0, 'errorText': '', 'paymentState': 1, 'starviewId': 'SV-1'}, {'error': 4, 'errorText': 'Unknown reference'}),
  {'paymentRef': 'AT26X0099', 'agentId': '5521'},
  [({'error': 0, 'errorText': '', 'paymentState': 1, 'starviewId': 'SV-7'}, {'status': 'SUCCESS', 'transactionStatus': either('COMPLETED', 'PAID', 'SUCCESS', '1'), 'partnerReference': 'SV-7'}),
   ({'error': 0, 'errorText': '', 'paymentState': 3, 'starviewId': 'SV-8'}, {'transactionStatus': either('FAILED', '3')}), ({'error': 4, 'errorText': 'Never seen'}, {'status': 'FAILED', 'message': 'Never seen'})])

case('H-blocked-flag', 'AccountStatus', document('City Water - Billing Service', 'Check Account', 'Tells whether an account is blocked.', 'https://uat.citywater.example/accounts/check',
  [('account', 'String', 1, 'Account number', '300412'), ('phone', 'String', 0, 'Phone of the customer, 256XXXXXXXXX', '256772000111')], [('exists', 'Boolean', 1, '', True),
   ('blocked', 'Boolean', 0, 'true when the account may not be used', False), ('note', 'String', 0, '', '')],
  {'exists': True, 'blocked': False, 'note': 'Fine'}, {'exists': False, 'note': 'No such account'}, style='bullets'),
  {'account': '04411998877', 'phone': '256733111222'},
  [({'exists': True, 'blocked': False, 'note': 'Good'}, {'status': 'SUCCESS', 'accountStatus': 'ACTIVE'}), ({'exists': True, 'blocked': True, 'note': 'Unpaid'},
   {'status': 'SUCCESS', 'accountStatus': either('BLOCKED', 'INACTIVE', 'SUSPENDED')}), ({'exists': False, 'note': 'Gone'}, {'status': 'FAILED', 'message': 'Gone'})])

case('H-date-parts', 'ProcessTxn', document('Metro Parking', 'Pay Parking', 'Pays for the parking of a vehicle.', 'https://uat.metropark.example/pay',
  [('plate', 'String', 1, 'Number plate of the vehicle', 'UBD 123X'), ('payDate', 'String', 1, 'ddMMyyyy', '01012026'), ('payHour', 'String', 1, 'HHmm', '1015'),
   ('epoch', 'Long', 1, 'Unix time in seconds', 1767262500), ('charge', 'String', 1, 'Amount, two decimals, no separators', '2000.00'), ('mobile', 'String', 1, 'Phone with + and country code', '+256772000111'),
   ('ticket', 'String', 1, 'Your transaction number', 'MP-1')],
  [('res', 'String', 1, 'ACK or NACK', 'ACK'), ('cause', 'String', 0, 'Only with NACK', ''), ('permit', 'String', 0, 'Number of the parking permit', '')], {'res': 'ACK', 'permit': 'PM-1'},
   {'res': 'NACK', 'cause': 'Plate is not registered'}),
  {'plate': either(ACC, Add('(?i)plate|vehicle'), ASK), 'payDate': date('%d%m%Y'), 'payHour': date('%H%M'), 'epoch': S, 'charge': '25000.00', 'mobile': '+256733111222', 'ticket': REF},
  [({'res': 'ACK', 'permit': 'PM-31'}, {'status': 'SUCCESS', 'partnerReference': 'PM-31'}), ({'res': 'NACK', 'cause': 'Zone closed'}, {'status': 'FAILED', 'message': 'Zone closed'})])

case('H-prose-rules', 'ProcessTxn', document('Uhuru Gas', 'Refill Order', 'Orders and pays the refill of a gas cylinder.', 'https://uat.uhurugas.example/refill',
  [('cust', 'String', 1, '', 'UG-10'), ('amt', 'Number', 1, '', 1500), ('svc', 'String', 1, '', 'LPG'), ('ph', 'String', 1, '', '254722000111'), ('extRef', 'String', 1, '', 'E-1'),
   ('ts', 'String', 1, '', '20260101101500')], [], {'rc': '0', 'rd': 'OK', 'rcpt': 'UG-1'}, {'rc': '9', 'rd': 'Customer unknown'}, style='samples',
  notes='Notes:\n\n- cust is the customer number that is printed on the cylinder card.\n- svc is always LPG.\n- ph is the phone of the customer with the country code.\n- rc is 0 when the order was taken. Any other value means that it failed, and rd says why.\n- rcpt is the number of the receipt.'),
  {'cust': ACC, 'amt': 25000, 'svc': 'LPG', 'ph': '256733111222', 'extRef': REF, 'ts': date('%Y%m%d%H%M%S')},
  [({'rc': '0', 'rd': 'Coming', 'rcpt': 'UG-71'}, {'status': 'SUCCESS', 'message': 'Coming', 'partnerReference': 'UG-71'}), ({'rc': '5', 'rd': 'No cylinders'}, {'status': 'FAILED', 'message': 'No cylinders'})])

case('H-credentials', 'ProcessTxn', document('Zeta Lotto', 'Buy Ticket', 'Buys a lottery ticket for a player.', 'https://uat.zeta.example/tickets',
  [('auth.username', 'String', 1, 'User name that Zeta gives to the partner', 'airtel_uat'), ('auth.password', 'String', 1, 'Password that Zeta gives to the partner', 'secret'),
   ('ticket.player', 'String', 1, 'Phone number of the player with country code', '254722000111'), ('ticket.stake', 'Number', 1, 'Stake of the player', 50), ('ticket.game', 'String', 1, 'JACKPOT or QUICK', 'QUICK'),
   ('ticket.count', 'Integer', 0, 'Number of tickets, 1 by default', 1), ('ticket.reference', 'String', 1, 'Unique reference of the operator', 'Z-1')],
  [('status.code', 'Integer', 1, '1 = sold, 0 = refused', 1), ('status.text', 'String', 1, '', ''), ('ticketNumber', 'String', 0, '', '')], {'status': {'code': 1, 'text': 'Sold'}, 'ticketNumber': 'ZT-1'},
   {'status': {'code': 0, 'text': 'Game is closed'}}),
  {'auth.username': either('airtel_uat', ASK), 'auth.password': ASK, 'ticket.player': '256733111222', 'ticket.stake': 25000, 'ticket.game': either('QUICK', ASK), 'ticket.count': 1, 'ticket.reference': REF},
  [({'status': {'code': 1, 'text': 'Good luck'}, 'ticketNumber': 'ZT-88'}, {'status': 'SUCCESS', 'message': 'Good luck', 'partnerReference': 'ZT-88'}), ({'status': {'code': 0, 'text': 'Stake too low'}},
   {'status': 'FAILED', 'message': 'Stake too low'})])

case('H-short-names', 'ProcessTxn', document('NHC Mortgage Host', 'MRTPAY', 'Mortgage payment message.', 'https://uat.nhc.example/host',
  [('ACNO', 'AN(20)', 1, 'Mortgage account number', '0010022003'), ('AMT', 'N(13,2)', 1, 'Payment amount', 1500.0), ('CCY', 'A(3)', 1, 'Currency', 'TZS'), ('TXID', 'AN(40)', 1, 'Unique transaction id', 'H1'),
   ('MOB', 'N(12)', 1, 'Payer mobile, country code first', '255784000111'), ('VDT', 'N(8)', 1, 'Value date yyyyMMdd', '20260101'), ('CHN', 'A(3)', 1, 'Channel: MOB for mobile money, BRN for branch, ATM', 'BRN'),
   ('NARR', 'AN(35)', 0, 'Narration', 'MORTGAGE')],
  [('RSP', 'N(3)', 1, '000 OK, others see table of errors', '000'), ('RMSG', 'AN(60)', 1, 'Response text', ''), ('HREF', 'AN(20)', 0, 'Host reference', '')], {'RSP': '000', 'RMSG': 'POSTED', 'HREF': 'H-1'},
   {'RSP': '114', 'RMSG': 'INVALID ACCOUNT'}),
  {'ACNO': ACC, 'AMT': 25000, 'CCY': 'UGX', 'TXID': REF, 'MOB': '256733111222', 'VDT': date('%Y%m%d'), 'CHN': 'MOB', 'NARR': 'Voltex bill'},
  [({'RSP': '000', 'RMSG': 'DONE', 'HREF': 'H-72'}, {'status': 'SUCCESS', 'message': 'DONE', 'partnerReference': 'H-72'}), ({'RSP': '116', 'RMSG': 'CLOSED'}, {'status': 'FAILED', 'message': 'CLOSED'})])

case('H-typed-ids', 'ProcessTxn', document('Interop Hub', 'Transfer', 'Transfers money from a mobile wallet to an account at a bank.', 'https://uat.interop.example/transfers',
  [('transferId', 'UUID', 1, 'Unique id of the transfer', '7c9e6679-7425-40de-944b-e07fc1f90ae7'), ('payer.partyIdType', 'String', 1, 'MSISDN', 'MSISDN'),
   ('payer.partyIdentifier', 'String', 1, 'Number of the wallet, country code first', '254722000111'), ('payee.partyIdType', 'String', 1, 'ACCOUNT_ID', 'ACCOUNT_ID'),
   ('payee.partyIdentifier', 'String', 1, 'Account number at the bank', '0100223344'), ('amount.amount', 'String', 1, 'Decimal as a string', '1500'), ('amount.currency', 'String', 1, 'ISO 4217', 'KES'),
   ('expiration', 'String', 0, 'When the transfer is no longer valid', '')],
  [('transferState', 'String', 1, 'COMMITTED, RESERVED or ABORTED', 'COMMITTED'), ('fulfilment', 'String', 0, '', ''), ('errorInformation.errorDescription', 'String', 0, '', '')],
   {'transferState': 'COMMITTED', 'fulfilment': 'FF-1'}, {'transferState': 'ABORTED', 'errorInformation': {'errorCode': '5104', 'errorDescription': 'Payee refused'}}),
  {'transferId': REF[0], 'payer.partyIdType': 'MSISDN', 'payer.partyIdentifier': '256733111222', 'payee.partyIdType': 'ACCOUNT_ID', 'payee.partyIdentifier': ACC, 'amount.amount': '25000', 'amount.currency': 'UGX',
   'expiration': either('', ASK)},
  [({'transferState': 'COMMITTED', 'fulfilment': 'FF-77'}, {'status': 'SUCCESS', 'partnerReference': either('FF-77', '')}),
   ({'transferState': 'ABORTED', 'errorInformation': {'errorCode': '5104', 'errorDescription': 'Limit'}}, {'status': 'FAILED', 'message': 'Limit'})])

case('H-card-balance', 'LookupDetails', document('Kopa Fuel Cards', 'Card Statement', 'Returns the holder of a card and what he has to pay.', 'https://uat.kopa.example/cards/statement',
  [('cardNumber', 'String', 1, 'Number of the card', '6399100012345678'), ('askedAt', 'String', 1, 'Time of the request, yyyyMMddHHmmss', '20260101101500')],
  [('result', 'String', 1, 'APPROVED or DECLINED', 'APPROVED'), ('narrative', 'String', 1, '', ''), ('holder', 'String', 0, 'Name on the card', ''), ('minimumPayment', 'Integer', 0, 'Smallest payment, in cents', 0),
   ('statementBalance', 'Integer', 0, 'Amount to pay in full, in cents', 0), ('paymentDueDate', 'String', 0, '', '')],
  {'result': 'APPROVED', 'narrative': 'OK', 'holder': 'ASHA RAO', 'minimumPayment': 5000, 'statementBalance': 120050, 'paymentDueDate': '2026-02-01'}, {'result': 'DECLINED', 'narrative': 'Card unknown'}),
  {'cardNumber': '04411998877', 'askedAt': ASK},
  [({'result': 'APPROVED', 'narrative': 'Hello', 'holder': 'JOHN OKELLO', 'minimumPayment': 100, 'statementBalance': 98765, 'paymentDueDate': '2027-02-01'},
   {'status': 'SUCCESS', 'message': 'Hello', 'customer.name': 'JOHN OKELLO', 'amountDue': 987.65}), ({'result': 'DECLINED', 'narrative': 'Card lost'}, {'status': 'FAILED', 'message': 'Card lost'})])

case('H-two-indicators', 'ProcessTxn', document('PesaLink Gateway', 'Bill Settlement', 'Settles a bill with the biller.', 'https://uat.pesalink.example/settle',
  [('billRef', 'String', 1, 'Bill that is settled', 'BL-1'), ('settleAmount', 'Number', 1, '', 1500), ('payerMsisdn', 'String', 1, 'E.164 without +', '254722000111'), ('clientTxnId', 'String', 1, '', 'PL-1')],
  [('errorCode', 'Integer', 1, '0 when the request could be processed. That does not mean that the bill was settled', 0),
   ('transactionStatus', 'String', 0, 'SETTLED when the money reached the biller, REJECTED when the biller refused it', 'SETTLED'), ('rejectReason', 'String', 0, '', ''), ('settlementId', 'String', 0, '', '')],
  {'errorCode': 0, 'transactionStatus': 'SETTLED', 'settlementId': 'ST-1'}, {'errorCode': 0, 'transactionStatus': 'REJECTED', 'rejectReason': 'Bill was paid before'}),
  {'billRef': ACC, 'settleAmount': 25000, 'payerMsisdn': '256733111222', 'clientTxnId': REF},
  [({'errorCode': 0, 'transactionStatus': 'SETTLED', 'settlementId': 'ST-41'}, {'status': 'SUCCESS', 'partnerReference': 'ST-41'}), ({'errorCode': 0, 'transactionStatus': 'REJECTED', 'rejectReason': 'Wrong biller'},
   {'status': 'FAILED', 'message': 'Wrong biller'})])

case('H-advice-flags', 'ProcessTxn', document('ERP Finance Interface', 'Payment Advice', 'Posts an advice of a payment to the ledger.', 'https://uat.erpfin.example/advice',
  [('advice.documentType', 'String', 1, 'DZ for customer payments, KZ for vendor payments', 'DZ'), ('advice.customer', 'String', 1, 'Customer account in the ledger', '1000022'),
   ('advice.amount', 'String', 1, 'Amount with a decimal point and two decimals', '1500.00'), ('advice.currencyKey', 'String', 1, 'Currency key (ISO)', 'KES'),
   ('advice.postingDate', 'String', 1, 'YYYYMMDD', '20260101'), ('advice.isReversal', 'Boolean', 1, 'true only when an earlier advice is taken back', False), ('advice.quantity', 'Integer', 1, 'Always 1', 1),
   ('advice.headerText', 'String', 0, 'At most 25 characters', 'Payment'), ('advice.externalKey', 'String', 1, 'Key of the payment in the system of the sender', 'K-1')],
  [('type', 'String', 1, 'S = success, E = error, W = warning (posted)', 'S'), ('message', 'String', 1, '', ''), ('documentNumber', 'String', 0, 'Number of the document', '')],
   {'type': 'S', 'message': 'Document posted', 'documentNumber': '1400001'}, {'type': 'E', 'message': 'Customer is blocked'}),
  {'advice.documentType': 'DZ', 'advice.customer': ACC, 'advice.amount': '25000.00', 'advice.currencyKey': 'UGX', 'advice.postingDate': date('%Y%m%d'),
   'advice.isReversal': False, 'advice.quantity': 1, 'advice.headerText': 'Voltex bill', 'advice.externalKey': REF},
  [({'type': 'S', 'message': 'Posted', 'documentNumber': '1400099'}, {'status': 'SUCCESS', 'message': 'Posted', 'partnerReference': '1400099'}), ({'type': 'W', 'message': 'Posted late', 'documentNumber': '1400100'},
   {'status': 'SUCCESS', 'partnerReference': '1400100'}), ({'type': 'E', 'message': 'Period closed'}, {'status': 'FAILED', 'message': 'Period closed'})])


# ---------------- The way in which payment hubs, utilities, tax offices and wallets describe their APIs

case('R-c2b-confirm', 'ProcessTxn', document('Mobile C2B API', 'Payment Confirmation', 'Sends the merchant the confirmation of a customer payment to a paybill.', 'https://sandbox.c2b.example/c2b/v1/confirmation',
  [('TransactionType', 'String', 1, 'The transaction type specified during the payment request.', 'Pay Bill'),
   ('TransID', 'Alpha-Numeric', 1, 'This is the unique transaction ID for the payment request. This is the same value sent to customer over SMS upon successful processing.', 'LHG31AA5TX'),
   ('TransTime', 'YYYYMMDDHHmmss', 1, 'This is the Timestamp of the transaction, in the format of YEAR+MONTH+DATE+HOUR+MINUTE+SECOND (YYYYMMDDHHMMSS)', '20170816190243'),
    ('TransAmount', 'Numeric', 1, 'This is the amount transacted, normally a numeric value. Money that the customer pays to the shortcode.', '200.00'),
   ('BusinessShortCode', 'Numeric', 1, "This is the organization's shortcode (Paybill or Buygoods - a 5 to 6-digit account number) used to identify an organization and receive the transaction.", '600610'),
    ('BillRefNumber', 'Alpha-Numeric', 1, 'This is the account number for which the customer is making the payment. This is only applicable to Customer PayBill Transactions.', 'account'),
   ('InvoiceNumber', 'Alpha-Numeric', 0, '', ''), ('OrgAccountBalance', 'Decimal', 0, 'The current utility account balance of the payment-receiving organization shortcode.', ''),
    ('ThirdPartyTransID', 'Alpha-Numeric', 0,
    'This is a transaction ID that the partner can use to identify the transaction. When a validation request is sent, the partner can respond with ThirdPartyTransID and this will be sent back with the Confirmation notification.', ''),
   ('MSISDN', 'Numeric', 1, 'This is the mobile number of the customer making the payment.', '254708374149'),
    ('FirstName', 'Alpha-Numeric', 0, "This is the customer's first name as per the register. This parameter can be empty.", ''),
    ('LastName', 'Alpha-Numeric', 0, "This is the customer's last name as per the register. This parameter can be empty.", '')],
  [('ResultCode', 'Numeric', 1, '0 when the confirmation was accepted, any other value rejects it', '0'), ('ResultDesc', 'String', 1, 'Short validation result description', 'Accepted')],
  {'ResultCode': '0', 'ResultDesc': 'Accepted'}, {'ResultCode': 'C2B00012', 'ResultDesc': 'Rejected, invalid account number'}),
  {'TransID': REF, 'TransTime': date('%Y%m%d%H%M%S'), 'TransAmount': '25000.00', 'BusinessShortCode': either('voltex_power', ASK),
   'BillRefNumber': ACC, 'MSISDN': '256733111222', 'FirstName': either('', ASK, Add('(?i)first')), 'TransactionType': either('Pay Bill', ASK)},
  [({'ResultCode': '0', 'ResultDesc': 'Accepted'}, {'status': 'SUCCESS', 'message': 'Accepted'}), ({'ResultCode': 'C2B00011', 'ResultDesc': 'Invalid MSISDN'}, {'status': 'FAILED', 'message': 'Invalid MSISDN'})])

case('R-gepg', 'ProcessTxn', document('Government Payment Gateway', 'Payment Post', 'Used by the Payment Service Provider to post payment information of a bill to the gateway.',
 'https://uat1.gepg.example/api/payment/post',
  [('TrxId', 'String', 1, 'Unique Transaction Id from the Payment Service Provider', '99234'), ('SpCode', 'String', 1, 'Service Provider Code as registered in the gateway', 'SP108'),
   ('PayCtrNum', 'BigInt', 1, 'Customer control number for the bill', '991080000012'), ('BillAmt', 'Decimal', 1, 'Bill amount', '5000'), ('PaidAmt', 'Decimal', 1, 'Amount paid by the payer', '5000'),
   ('BillPayOpt', 'Integer', 1, 'Payment option of the bill: 1 - Full, 2 - Partial, 3 - Exact', '3'),
   ('CCy', 'String', 1, 'Currency code, TZS for Tanzanian Shilling, USD for US Dollar', 'TZS'), ('TrxDtTm', 'DateTime', 1, 'Transaction date and time, format YYYY-MM-DDTHH:mm:ss', '2019-12-06T13:22:00'),
    ('UsdPayChnl', 'String', 1, 'Used payment channel: MOB for mobile, BANK for a branch, ATM, POS', 'BANK'), ('PyrCellNum', 'String', 0, "Payer's cell phone number, 255XXXXXXXXX", '255712000111'),
   ('PyrName', 'String', 0, "Payer's name", ''), ('PyrEmail', 'String', 0, "Payer's email", ''), ('PspReceiptNumber', 'String', 1, 'Receipt number issued by the PSP', 'RC992'),
    ('PspName', 'String', 1, 'Name of the PSP, as registered: AIRTEL MONEY', 'AIRTEL MONEY')],
  [('TrxStsCode', 'Integer', 1, 'Transaction status code: 7101 is Successful, others are errors', '7101')], {'TrxStsCode': '7101'}, {'TrxStsCode': '7204'}, wrap='PmtSpInfo', answer_wrap='PmtSpInfoAck'),
  {'TrxId': REF, 'PayCtrNum': ACC, 'PaidAmt': either('25000', '25000.00'), 'BillAmt': either('25000', '25000.00', ASK), 'CCy': 'UGX', 'TrxDtTm': date('%Y-%m-%dT%H:%M:%S'),
   'UsdPayChnl': 'MOB', 'PyrCellNum': '256733111222', 'PspReceiptNumber': REF, 'PspName': 'AIRTEL MONEY', 'SpCode': ASK, 'BillPayOpt': either('3', ASK), 'PyrEmail': either('', ASK)},
  [({'TrxStsCode': '7101'}, {'status': 'SUCCESS'}), ({'TrxStsCode': '7242'}, {'status': 'FAILED'})], xml='PmtSpInfoAck')

case('R-tax-prn', 'LookupDetails', document('Revenue Authority e-Tax', 'Validate PRN', 'Validates a payment registration number (PRN) and returns the tax head and the amount that the taxpayer has to pay.',
 'https://test.etax.example/services/prn/validate',
  [('strPRN', 'String', 1, 'The payment registration number presented by the taxpayer', '2210000450123'),
   ('concatenatedUserNamePasswordSignature', 'String', 1, 'Base64 of the signature over user name and password with the private key of the bank', 'c2lnbmF0dXJl'),
   ('userName', 'String', 1, 'User name of the bank as registered with the authority', 'AIRTELUG')],
  [('StatusCode', 'String', 1, 'A - available for payment, T - already paid, R - reconciled, X - expired, N - not found', 'A'), ('StatusDesc', 'String', 1, 'Status description', ''),
   ('TaxpayerName', 'String', 0, 'Name of the taxpayer', ''), ('Amount', 'String', 0, 'Amount payable for the PRN', ''), ('ExpiryDate', 'String', 0, 'dd/MM/yyyy', ''),
   ('TIN', 'String', 0, 'Tax identification number', '')],
  {'StatusCode': 'A', 'StatusDesc': 'AVAILABLE', 'TaxpayerName': 'DEMO LTD', 'Amount': '150000', 'ExpiryDate': '20/02/2026', 'TIN': '1000099'}, {'StatusCode': 'N', 'StatusDesc': 'PRN NOT FOUND'}),
  {'strPRN': '04411998877', 'concatenatedUserNamePasswordSignature': ASK, 'userName': 'AIRTELUG'},
  [({'StatusCode': 'A', 'StatusDesc': 'READY', 'TaxpayerName': 'OKELLO JOHN', 'Amount': '88000', 'ExpiryDate': '20/02/2027', 'TIN': '1000123'},
   {'status': 'SUCCESS', 'message': 'READY', 'customer.name': 'OKELLO JOHN', 'amountDue': 88000}), ({'StatusCode': 'T', 'StatusDesc': 'ALREADY PAID'}, {'status': 'FAILED', 'message': 'ALREADY PAID'})])

case('R-water-pay', 'ProcessTxn', document('National Water Corporation', 'PostTransaction', 'Post a payment transaction made by a customer at the vendor.', 'https://uat.nwc.example/epayment/post',
  [('custRef', 'String', 1, "Customer's NWC reference number", '2168147'), ('custName', 'String', 1, "Customer's name returned by QueryCustomerDetails", 'DEMO CUSTOMER'),
   ('area', 'String', 1, 'Area where the customer is located e.g. Kampala, Entebbe', 'Kampala'), ('custTel', 'String', 0, 'Customer telephone number', '0772000111'),
   ('paymentDate', 'String', 1, 'Date of payment in the format dd/MM/yyyy', '05/12/2026'),
   ('transactionAmount', 'String', 1, 'Amount of the transaction. No commas', '20000'), ('transactionID', 'String', 1, "Unique identifier of the transaction in the vendor's system", 'V-1'),
    ('transactionType', 'String', 1, 'CASH or CHEQUE or MOBILE', 'CASH'), ('vendorCode', 'String', 1, 'Code assigned to the vendor by the Corporation', 'AIRTEL'),
    ('password', 'String', 1, 'Password of the vendor', 'secret')],
  [('PostError', 'String', 1, 'Status code of the post. 0 if the transaction was posted, 100 for a general error, 20 for a duplicate vendor reference', '0'),
   ('ErrorDesc', 'String', 0, 'Description of the status', ''), ('ReceiptNo', 'String', 0, 'Receipt number from the billing system', '')],
  {'PostError': '0', 'ErrorDesc': 'SUCCESS', 'ReceiptNo': '881203'}, {'PostError': '100', 'ErrorDesc': 'GENERAL ERROR'}, style='bullets'),
  {'custRef': ACC, 'custName': either(ASK, Add('(?i)name')), 'area': ASK, 'custTel': either('0733111222', '256733111222'), 'paymentDate': date('%d/%m/%Y'),
   'transactionAmount': '25000', 'transactionID': REF, 'transactionType': 'MOBILE', 'vendorCode': 'AIRTEL', 'password': ASK},
  [({'PostError': '0', 'ErrorDesc': 'OK POSTED', 'ReceiptNo': '991204'}, {'status': 'SUCCESS', 'message': 'OK POSTED', 'partnerReference': '991204'}), ({'PostError': '20', 'ErrorDesc': 'DUPLICATE VENDOR REFERENCE'},
   {'status': 'FAILED', 'message': 'DUPLICATE VENDOR REFERENCE'})])

case('R-paytv-submit', 'ProcessTxn', document('PayTV Self Care', 'SubmitPaymentBySmartCard', 'Submits a payment for the subscription that belongs to a smart card.', 'https://uat.paytv.example/SelfCareService',
  [('paymentVendorCode', 'String', 1, 'Unique identifier of the payment vendor, supplied by PayTV', 'RTPP_Airtel_Uganda'), ('smartCardNumber', 'String', 1, "The customer's smart card number", '7029998812'),
   ('amount', 'Decimal', 1, 'The amount that the customer is paying', 48000.0), ('invoicePeriod', 'Integer', 1, 'Number of months the payment covers. The default is 1', 1),
   ('currency', 'String', 1, 'The currency of the payment, e.g. UGX', 'UGX'),
   ('transactionNumber', 'String', 1, 'The reference that uniquely identifies the transaction on the vendor side', 'AM1'),
    ('productUserkey', 'String', 1, 'Userkey of the product that is paid for, from GetAvailableProducts', 'COMPLE36'), ('methodofPayment', 'String', 1, 'Method of payment: CASH, CHEQUE, CREDITCARD, MOBILE', 'CASH'),
    ('language', 'String', 0, 'Language of the response, default English', 'English'), ('ipAddress', 'String', 0, 'IP address of the caller', '')],
  [('receiptNumber', 'String', 0, 'The number of the receipt that was created for the payment', ''), ('transactionDateTime', 'DateTime', 0, 'Date and time on which the payment was processed', ''),
   ('status', 'Boolean', 1, 'True when the payment was processed', True), ('errorMessage', 'String', 0, 'Empty when the payment was processed', '')],
  {'receiptNumber': '88120044', 'transactionDateTime': '2026-12-05T10:15:00', 'status': True, 'errorMessage': ''}, {'status': False, 'errorMessage': 'Smart card not found'}),
  {'paymentVendorCode': 'RTPP_Airtel_Uganda', 'smartCardNumber': ACC, 'amount': 25000, 'invoicePeriod': 1, 'currency': 'UGX', 'transactionNumber': REF, 'productUserkey': ASK, 'methodofPayment': 'MOBILE',
   'language': 'English', 'ipAddress': either('', ASK)},
  [({'receiptNumber': '99100', 'transactionDateTime': '2026-12-27T10:15:00', 'status': True, 'errorMessage': ''}, {'status': 'SUCCESS', 'partnerReference': '99100'}),
   ({'status': False, 'errorMessage': 'Customer is terminated'}, {'status': 'FAILED', 'message': 'Customer is terminated'})])

case('R-aggregator-bill', 'ProcessTxn', document('Selcom style Utility API', 'Utility payment', 'Process a utility payment for a customer.', 'https://apigwtest.selpay.example/v1/utilitypayment/process',
  [('transid', 'String', 1, 'Unique transaction id. Max 20 characters', 'F10002'), ('utilitycode', 'String', 1, 'Utility code from the list of billers', 'LUKU'),
   ('utilityref', 'String', 1, 'Utility reference like a meter number, a smart card number or an account', '654944949'), ('amount', 'Integer', 1, 'Amount to be paid', 8000),
   ('vendor', 'String', 1, 'Vendor id, the float account that is debited', 'VENDORTILL'), ('pin', 'String', 1, 'Vendor pin', '3452'),
   ('msisdn', 'String', 0, "Customer's mobile number for the SMS notification", '255654944949')],
  [('reference', 'String', 1, 'Gateway reference of the payment', ''), ('transid', 'String', 1, 'The transid of the request', ''),
   ('resultcode', 'String', 1, '000 success, 111 in progress, 927 in progress, 999 ambiguous, everything else is a failure', '000'), ('result', 'String', 1, 'SUCCESS, PENDING or FAIL', 'SUCCESS'),
   ('message', 'String', 1, 'Message of the utility', ''), ('data.0.token', 'String', 0, 'Prepaid token', '')],
  {'reference': '0289999288', 'transid': 'F10002', 'resultcode': '000', 'result': 'SUCCESS', 'message': 'Luku payment', 'data': [{'token': '1122-3344-5566'}]},
   {'reference': '0289999289', 'transid': 'F10002', 'resultcode': '403', 'result': 'FAIL', 'message': 'Invalid meter', 'data': []}),
  {'transid': REF[1], 'utilitycode': either('voltex_power', ASK), 'utilityref': ACC, 'amount': 25000, 'vendor': either('VENDORTILL', ASK), 'pin': ASK, 'msisdn': '256733111222'},
  [({'reference': '771', 'transid': 'AT26X0099', 'resultcode': '000', 'result': 'SUCCESS', 'message': 'Thank you', 'data': [{'token': '9988-7766'}]},
   {'status': 'SUCCESS', 'message': 'Thank you', 'partnerReference': '771', 'token': '9988-7766'}),
   ({'reference': '772', 'transid': 'AT26X0099', 'resultcode': '111', 'result': 'PENDING', 'message': 'Wait', 'data': []}, {'status': either('FAILED', 'PENDING')}),
   ({'reference': '773', 'transid': 'AT26X0099', 'resultcode': '412', 'result': 'FAIL', 'message': 'Utility is down', 'data': []}, {'status': 'FAILED', 'message': 'Utility is down'})])

case('R-switch-advice', 'ProcessTxn', document('Interbank Switch Bills Payment', 'Send Payment Advice', 'Notifies the biller of a payment that was collected from the customer.',
 'https://sandbox.switch.example/api/v2/quickteller/payments/advices',
  [('TerminalId', 'String', 1, 'Terminal ID assigned to you by the switch', '3AIR0001'), ('paymentCode', 'String', 1, 'Payment code of the payment item. Use GetPaymentItems to retrieve it', '10401'),
   ('customerId', 'String', 1, 'The unique identifier of the customer at the biller, for example the phone number for a recharge or the meter number', '0000000001'),
   ('customerMobile', 'String', 0, 'The mobile number of the customer', '2348056731576'), ('customerEmail', 'String', 0, 'The email address of the customer', ''),
   ('amount', 'String', 1, 'The amount of the transaction in lower denomination, e.g. 1000 for NGN 10.00', '360000'),
    ('requestReference', 'String', 1, 'Unique 12 digit reference, starting with the 4 digit prefix that was given to you', '119493984777')],
  [('responseCode', 'String', 1, '90000 when the transaction was successful, 90009 when it is in progress', '90000'), ('responseMessage', 'String', 1, 'Message', ''),
   ('transactionRef', 'String', 0, 'Reference of the switch', ''), ('rechargePIN', 'String', 0, 'PIN or token for prepaid services', '')],
  {'responseCode': '90000', 'responseMessage': 'Success', 'transactionRef': 'ISW|1', 'rechargePIN': ''}, {'responseCode': '10001', 'responseMessage': 'Invalid customer'}),
  {'TerminalId': either('3AIR0001', ASK), 'paymentCode': ASK, 'customerId': ACC, 'customerMobile': '256733111222', 'customerEmail': either('', ASK), 'amount': either('2500000', 2500000),
   'requestReference': either(ASK, *REF)},
  [({'responseCode': '90000', 'responseMessage': 'Done', 'transactionRef': 'ISW|77', 'rechargePIN': '1234-5678'}, {'status': 'SUCCESS', 'message': 'Done', 'partnerReference': 'ISW|77', 'token': '1234-5678'}),
   ({'responseCode': '10002', 'responseMessage': 'Biller not reachable'}, {'status': 'FAILED', 'message': 'Biller not reachable'})])

case('R-momo-style', 'ProcessTxn', document('Open Wallet Collections', 'Request to pay', 'This operation is used to request a payment from a consumer (Payer).',
 'https://sandbox.openwallet.example/collection/v1_0/requesttopay',
  [('amount', 'string', 1, 'Amount that will be debited from the payer account.', '5.0'), ('currency', 'string', 1, 'ISO4217 Currency', 'EUR'),
   ('externalId', 'string', 0,
   'External id is used as a reference to the transaction. External id is used for reconciliation. The external id will be included in transaction history report. External id is not required to be unique.',
   '6353636'), ('payer.partyIdType', 'string', 1, 'MSISDN, EMAIL or PARTY_CODE', 'MSISDN'), ('payer.partyId', 'string', 1,
   'The party number. Validated according to the party id type (case sensitive). MSISDN - Mobile Number validated according to ITU-T E.164.', '46733123453'),
   ('payerMessage', 'string', 0, 'Message that will be written in the payer transaction history message field.', 'Bill'),
    ('payeeNote', 'string', 0, 'Message that will be written in the payee transaction history note field.', '')],
  [('financialTransactionId', 'string', 0, 'Financial transactionIdd from the wallet platform. Used to connect to the specific financial transaction made in the account', '23503452'),
   ('status', 'string', 1, 'PENDING, SUCCESSFUL or FAILED', 'SUCCESSFUL'), ('reason.code', 'string', 0, '', ''), ('reason.message', 'string', 0, '', '')],
  {'financialTransactionId': '23503452', 'status': 'SUCCESSFUL'}, {'status': 'FAILED', 'reason': {'code': 'PAYER_NOT_FOUND', 'message': 'Payee does not exist'}}),
  {'amount': either('25000', '25000.0'), 'currency': 'UGX', 'externalId': REF, 'payer.partyIdType': 'MSISDN', 'payer.partyId': '256733111222', 'payerMessage': 'Voltex bill', 'payeeNote': either('Voltex bill', '')},
  [({'financialTransactionId': '661', 'status': 'SUCCESSFUL'}, {'status': 'SUCCESS', 'partnerReference': '661'}), ({'status': 'FAILED', 'reason': {'code': 'NOT_ENOUGH_FUNDS', 'message': 'Not enough funds'}},
   {'status': 'FAILED', 'message': 'Not enough funds'})], country='UG')

case('R-airtel-style', 'TxnStatus', document('Wallet Open API', 'Transaction Enquiry', 'Transaction enquiry API is used to check the status of a transaction.',
 'https://openapiuat.wallet.example/standard/v1/payments/{id}',
  [('id', 'String', 1, 'Partner unique transaction id to identify the transaction', '83**88')],
  [('data.transaction.airtel_money_id', 'String', 0, 'A unique identifier generated by the wallet', 'C36*******67'), ('data.transaction.id', 'String', 1, 'Transaction id that was sent by the partner', '83**88'),
   ('data.transaction.message', 'String', 1, 'Message about the transaction', 'success'), ('data.transaction.status', 'String', 1,
   'TS (Transaction Success), TF (Transaction Failed), TA (Transaction Ambiguous), TIP (Transaction in Progress), TE (Transaction Expired)', 'TS'), ('status.code', 'String', 1, 'HTTP status code', '200'),
   ('status.message', 'String', 1, 'Message of the call', 'SUCCESS'), ('status.success', 'Boolean', 1, 'Whether the call was successful', True)],
  {'data': {'transaction': {'airtel_money_id': 'C36*******67', 'id': '83**88', 'message': 'success', 'status': 'TS'}}, 'status': {'code': '200', 'message': 'SUCCESS', 'success': True}},
   {'status': {'code': '404', 'message': 'Transaction not found', 'success': False}}, method='GET'),
  {'id': 'AT26X0099'},
  [({'data': {'transaction': {'airtel_money_id': 'MP99', 'id': 'AT26X0099', 'message': 'Paid', 'status': 'TS'}}, 'status': {'code': '200', 'message': 'SUCCESS', 'success': True}},
   {'status': 'SUCCESS', 'transactionStatus': either('COMPLETED', 'TS'), 'partnerReference': 'MP99'}),
   ({'data': {'transaction': {'airtel_money_id': 'MP98', 'id': 'AT26X0099', 'message': 'Waiting', 'status': 'TIP'}}, 'status': {'code': '200', 'message': 'SUCCESS', 'success': True}},
   {'status': 'SUCCESS', 'transactionStatus': either('PENDING', 'TIP')}), ({'status': {'code': '404', 'message': 'No such transaction', 'success': False}}, {'status': 'FAILED', 'message': 'No such transaction'})])

case('R-tingg-style', 'ProcessTxn', document('Payments Hub', 'postPayment', 'Used by payer clients to post payments that they collected for a service.', 'https://uat.paymentshub.example/hub/api/postPayment',
  [('credentials.username', 'String', 1, 'The API username that was created for the client', 'airtel_api'), ('credentials.password', 'String', 1, 'The API password that was created for the client', 'secret'),
   ('packet.0.serviceCode', 'String', 1, 'Code of the service (biller) that the payment is for, as configured on the hub', 'KPLC-PRE'),
   ('packet.0.MSISDN', 'String', 1, 'Mobile number of the customer that paid, in international format', '254700000000'),
   ('packet.0.invoiceNumber', 'String', 0, 'Invoice that is being paid. Send 1 if the service has no invoices', '1'),
   ('packet.0.accountNumber', 'String', 1, 'Account number of the customer with the biller', '100-200'), ('packet.0.payerTransactionID', 'String', 1, "The payment's unique id in the payer client's system", 'MPE1'),
   ('packet.0.amount', 'Decimal', 1, 'Amount paid', 150), ('packet.0.currencyCode', 'String', 1, 'ISO currency code of the amount', 'KES'),
   ('packet.0.datePaymentReceived', 'String', 1, 'Date and time when the client received the payment. Format YYYY-MM-DD HH:MM:SS', '2013-01-01 00:00:00'),
   ('packet.0.narration', 'String', 1, 'Narration of the payment', 'Test'), ('packet.0.customerNames', 'String', 0, 'Names of the customer, if they are known', ''),
   ('countryCode', 'String', 1, 'ISO code of the country in which the payment was made', 'KE')],
  [('authStatus.authStatusCode', 'Integer', 1, '131 when the authentication was successful', 131),
   ('results.0.statusCode', 'Integer', 1, '139 - payment was logged and is pending acknowledgement, 109 - an unhandled error', 139), ('results.0.statusDescription', 'String', 1, 'Description of the status', ''),
   ('results.0.beepTransactionID', 'String', 0, 'Id that the hub gave to the payment', '')],
  {'authStatus': {'authStatusCode': 131}, 'results': [{'statusCode': 139, 'statusDescription': 'Payment logged', 'beepTransactionID': '4411'}]}, {'authStatus': {'authStatusCode': 132}, 'results': []}),
  {'credentials.username': either('airtel_api', ASK), 'credentials.password': ASK, 'packet.0.serviceCode': either('voltex_power', ASK), 'packet.0.MSISDN': '256733111222', 'packet.0.invoiceNumber': either('1', ASK),
   'packet.0.accountNumber': ACC, 'packet.0.payerTransactionID': REF, 'packet.0.amount': 25000, 'packet.0.currencyCode': 'UGX', 'packet.0.datePaymentReceived': date('%Y-%m-%d %H:%M:%S'),
   'packet.0.narration': 'Voltex bill', 'packet.0.customerNames': either('', ASK, Add('(?i)name')), 'countryCode': 'UG'},
  [({'authStatus': {'authStatusCode': 131}, 'results': [{'statusCode': 139, 'statusDescription': 'Logged', 'beepTransactionID': '4499'}]}, {'status': 'SUCCESS', 'message': 'Logged', 'partnerReference': '4499'}),
   ({'authStatus': {'authStatusCode': 132}, 'results': []}, {'status': 'FAILED'})])

case('R-pension', 'LookupDetails', document('Social Security Fund', 'Employer verification', 'Verify an employer and get the outstanding contributions before payment.', 'https://test.ssf.example/employers/verify',
  [('employerNo', 'String', 1, 'NSSF employer number', '01234567'), ('payrollMonth', 'String', 1, 'Payroll month in the format MMYYYY', '122026'),
   ('sourceId', 'String', 1, 'Identification of the source. AIRTELMONEY for Airtel Money', 'BANKX')],
  [('response_code', 'String', 1, '00 success, 01 invalid employer number, 02 invalid month', '00'), ('response_msg', 'String', 1, 'Response message', ''),
   ('employer_name', 'String', 0, 'Registered name of the employer', ''), ('total_contribution', 'Decimal', 0, 'Contribution that is payable for the month', ''),
   ('penalty', 'Decimal', 0, 'Penalty for late payment', ''), ('total_due', 'Decimal', 0, 'Contribution and penalty', '')],
  {'response_code': '00', 'response_msg': 'Valid', 'employer_name': 'DEMO LTD', 'total_contribution': 40000, 'penalty': 2000, 'total_due': 42000}, {'response_code': '01', 'response_msg': 'Invalid employer number'},
   style='bullets'),
  {'employerNo': '04411998877', 'payrollMonth': ASK, 'sourceId': 'AIRTELMONEY'},
  [({'response_code': '00', 'response_msg': 'Found', 'employer_name': 'OKELLO LTD', 'total_contribution': 100, 'penalty': 5, 'total_due': 105},
   {'status': 'SUCCESS', 'message': 'Found', 'customer.name': 'OKELLO LTD', 'amountDue': 105}), ({'response_code': '02', 'response_msg': 'Month is closed'}, {'status': 'FAILED', 'message': 'Month is closed'})])

case('R-regideso', 'ProcessTxn', document('REGIDESO - Interface de paiement', 'Enregistrer un paiement', "Ce service permet à l'opérateur d'enregistrer le paiement d'une facture d'eau.",
 'https://recette.regideso.example/api/paiements',
  [('ref_abonne', 'Chaîne', 1, "Référence de l'abonné figurant sur la facture", '0110-2210'), ('montant_paye', 'Numérique', 1, 'Montant réglé par le client', 12000),
   ('code_devise', 'Chaîne', 1, 'CDF ou USD', 'CDF'), ('date_paiement', 'Chaîne', 1, 'Date et heure du paiement (JJ/MM/AAAA HH:MM:SS)', '05/12/2026 10:15:00'),
   ('num_transaction', 'Chaîne', 1, "Numéro unique de la transaction attribué par l'opérateur", 'OP-1'), ('tel_payeur', 'Chaîne', 1, 'Numéro de téléphone du payeur, au format 243XXXXXXXXX', '243990000111'),
   ('canal', 'Chaîne', 1, "Canal d'encaissement : 1 = guichet, 2 = mobile money, 3 = banque", '1'), ('identifiant_operateur', 'Chaîne', 1, "Identifiant de l'opérateur fourni par la REGIDESO", 'AIRTEL_CD')],
  [('code', 'Chaîne', 1, "00 si le paiement est enregistré, un autre code en cas d'erreur", '00'), ('libelle', 'Chaîne', 1, 'Libellé du code', ''), ('num_quittance', 'Chaîne', 0, 'Numéro de la quittance', '')],
   {'code': '00', 'libelle': 'Paiement enregistré', 'num_quittance': 'Q-1'}, {'code': '12', 'libelle': 'Abonné inconnu'},
  words={'request': 'Requête', 'response': 'Réponse', 'failed': "Réponse en cas d'erreur", 'field': 'Champ', 'needed': 'Obligatoire', 'yes': 'Oui', 'no': 'Non', 'fields': 'Paramètres de la requête',
   'back': 'Paramètres de la réponse'}),
  {'ref_abonne': ACC, 'montant_paye': 25000, 'code_devise': 'CDF', 'date_paiement': date('%d/%m/%Y %H:%M:%S'),
   'num_transaction': REF, 'tel_payeur': '243733111222', 'canal': '2', 'identifiant_operateur': 'AIRTEL_CD'},
  [({'code': '00', 'libelle': 'Merci', 'num_quittance': 'Q-81'}, {'status': 'SUCCESS', 'message': 'Merci', 'partnerReference': 'Q-81'}), ({'code': '15', 'libelle': 'Facture soldée'},
   {'status': 'FAILED', 'message': 'Facture soldée'})], country='CD')

case('R-school-lookup', 'LookupDetails', document('SchoolPay', 'Get Student Details', 'Get the details of a student by the payment code.', 'https://sandbox.schoolpay.example/uatpaymentapi/AndroidRS/studentDetails',
  [('schoolCode', 'String', 1, 'Code of the school', '1000'), ('paymentCode', 'String', 1, 'The unique ten digit payment code of the student, given on the pay slip', '1003456789'),
   ('requestSource', 'String', 1, 'System from where the request is sent. Should be AIRTEL_USSD', 'AIRTEL_USSD')],
  [('returnCode', 'Integer', 1, '0 for success; -1 for an error', 0), ('returnMessage', 'String', 1, 'Message of the result', ''), ('student.firstName', 'String', 0, '', ''),
   ('student.middleName', 'String', 0, '', ''), ('student.lastName', 'String', 0, '', ''), ('student.studentClass', 'String', 0, 'Class the student is in', ''),
   ('student.outstandingFees', 'Number', 0, 'Fees that the student has not paid', 0), ('school.name', 'String', 0, 'Name of the school', '')],
  {'returnCode': 0, 'returnMessage': 'OK', 'student': {'firstName': 'Asha', 'middleName': '', 'lastName': 'Rao', 'studentClass': 'P.6', 'outstandingFees': 350000}, 'school': {'name': 'Demo School'}},
   {'returnCode': -1, 'returnMessage': 'Unknown payment code'}),
  {'schoolCode': ASK, 'paymentCode': '04411998877', 'requestSource': 'AIRTEL_USSD'},
  [({'returnCode': 0, 'returnMessage': 'Fine', 'student': {'firstName': 'Joy', 'middleName': '', 'lastName': 'Atim', 'studentClass': 'S.1', 'outstandingFees': 120000}, 'school': {'name': 'Hill School'}},
   {'status': 'SUCCESS', 'message': 'Fine', 'customer.name': 'Joy Atim', 'amountDue': 120000}), ({'returnCode': -1, 'returnMessage': 'Code is blocked'}, {'status': 'FAILED', 'message': 'Code is blocked'})])

case('R-power-vend', 'ProcessTxn', document('ZETDC Prepaid Vending Host', 'Vend Request', 'Request to vend an electricity token to a meter. Fields follow the host message guide.',
 'https://uat.vendhost.example/vend',
  [('mti', 'n4', 1, 'Message type indicator: 0200 for a vend request', '0200'), ('vendorReference', 'an12', 1, 'Unique per vendor. Use this in case of a resend', '000000000123'),
   ('processingCode', 'n6', 1, 'U50000 to vend a token, 310000 for a customer info request', 'U50000'), ('transactionAmount', 'n12', 1, 'Amount in cents', 10000),
   ('transmissionDate', 'n14', 1, 'MMDDYYHHMMSS', '120526101500'), ('vendorNumber', 'an15', 1, 'Allocated by the vending host', 'V0001'),
   ('terminalID', 'an8', 1, 'Terminal of the vendor, POS001 when there are no terminals', 'POS001'), ('merchantName', 'an20', 1, 'Name of the utility that is vended for', 'ZETDC'),
   ('utilityAccount', 'an11', 1, 'Meter number', '01234567890'), ('aggregator', 'an20', 1, 'Name of the aggregator, POWERTEL for all vendors', 'POWERTEL'),
   ('productName', 'an20', 1, 'ZETDC_PREPAID', 'ZETDC_PREPAID'), ('currencyCode', 'an3', 1, 'Currency in which the token is sold', 'ZWG')],
  [('responseCode', 'n2', 1, '00 approved, 09 in progress, 05 general error, 68 no answer from the utility in time', '00'), ('narrative', 'an99', 1, 'Meaning of the response code', ''),
   ('token', 'an99', 0, 'Token, units and tariff separated by |', ''), ('receiptNumber', 'an20', 0, 'Receipt number of the vend', ''), ('utilityCustomerData', 'an99', 0, 'Name and address of the customer', '')],
  {'responseCode': '00', 'narrative': 'Transaction processed', 'token': '12345678901234567890|45.2 kWh', 'receiptNumber': 'RCT1', 'utilityCustomerData': 'DEMO|HARARE'},
   {'responseCode': '14', 'narrative': 'Invalid meter number'}),
  {'mti': '0200', 'vendorReference': REF[1], 'processingCode': 'U50000', 'transactionAmount': 2500000, 'transmissionDate': date('%m%d%y%H%M%S'), 'vendorNumber': either('V0001', ASK),
   'terminalID': 'POS001', 'merchantName': either('ZETDC', 'voltex_power'), 'utilityAccount': ACC, 'aggregator': 'POWERTEL', 'productName': 'ZETDC_PREPAID', 'currencyCode': 'UGX'},
  [({'responseCode': '00', 'narrative': 'OK', 'token': '99998888|12 kWh', 'receiptNumber': 'RCT9', 'utilityCustomerData': 'X|Y'},
   {'status': 'SUCCESS', 'message': 'OK', 'partnerReference': 'RCT9', 'token': '99998888|12 kWh'}), ({'responseCode': '05', 'narrative': 'General error'}, {'status': 'FAILED', 'message': 'General error'})])

case('R-savings-group', 'CreateAccount', document('Chama Digital', 'Member onboarding', 'Onboards a new member of a savings group.', 'https://staging.chama.example/api/members/onboard',
  [('external_reference', 'string', 1, 'Unique reference that you generate, max 32 chars', 'CH-1'), ('phone_number', 'string', 1, "Member's phone number in E.164 format", '+254712000111'),
   ('first_name', 'string', 1, 'As on the national ID', 'Jane'), ('last_name', 'string', 1, 'As on the national ID', 'Doe'), ('id_type', 'string', 1, 'NATIONAL_ID, PASSPORT or ALIEN_ID', 'NATIONAL_ID'),
   ('id_number', 'string', 1, 'Number of the document chosen in id_type', '22100417'), ('group_code', 'string', 1, 'Code of the group that the member joins', 'GRP-9'),
   ('base_currency', 'string', 1, 'Currency in which the member saves', 'KES'), ('source', 'string', 1, 'Constant: "AIRTEL"', 'AIRTEL')],
  [('success', 'boolean', 1, 'Outcome of the request', True), ('member_number', 'string', 0, 'Number under which the member saves from now on', ''),
   ('errors.0', 'string', 0, 'What was wrong, one line for each problem', '')], {'success': True, 'member_number': 'M-100', 'errors': []},
   {'success': False, 'member_number': None, 'errors': ['Phone number is taken']}),
  {'external_reference': either('AT26X0099', 'EXT-552'), 'phone_number': '+256733111222', 'first_name': 'Grace', 'last_name': 'Atim', 'id_type': either('NATIONAL_ID', ASK),
   'id_number': ASK, 'group_code': ASK, 'base_currency': 'UGX', 'source': 'AIRTEL'},
  [({'success': True, 'member_number': 'M-188', 'errors': []}, {'status': 'SUCCESS', 'accountNumber': 'M-188'}), ({'success': False, 'member_number': None, 'errors': ['Too young']},
   {'status': 'FAILED', 'message': 'Too young'})])
