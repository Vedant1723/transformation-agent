"""Contracts whose fields say little and whose descriptions say it all: of banks and savings societies, of a lamp, a bus card and a burial society. More cases for generation_exam.py.

They were written in four rounds, with what an expert would send put down before the first run. The second round got 85 % of the fields at once and the third 97 %, after what
the rounds before had shown was put right. The fourth, of insurance, tax, ferries and betting, some of it told in sentences, got 91 %. Now they keep it that way."""
import json

from generation_exam import ACC, ASK, MS, PAY, REF, Add, S, case, date, document, either, nested, xml

NOTE, FULL, NINE = either('Voltex bill', ASK), '256733111222', '733111222'


def asked(like=None, *more):
    """The document cannot answer it: a question is right, or a field of our request that is made for it."""
    return either(ASK, *([Add(like)] if like else []), *more)


def pretty(flat):
    return json.dumps(nested(flat), indent=2)


def lines(title, about, url, ask, req, answer, good, bad, notes='', method='POST', head=''):
    """Tables with ATTRIBUTE and DESCRIPTION, the type and mandatory below the name, as banks print them."""
    t = lambda rows: '| ATTRIBUTE | DESCRIPTION |\n|---|---|\n' + ''.join(f'| {n}<br>{ty}<br>{"mandatory" if m else "optional"} | {d} |\n' for n, ty, m, d in rows)
    return f'# {head or "Bank Integrator"}\n\n## {title}\n\n{method}: {url}\n\n{about}\n\nRequest Body\n\n{t(ask)}\nSample Request\n\n```\n{req}\n```\n\nResponse Body\n\n{t(answer)}\nSample Response\n\n```\n{good}\n```\n' + (f'\nFailed Response\n\n```\n{bad}\n```\n' if bad else '') + (f'\n{notes}\n' if notes else '')

case('K01-w2b-short', 'ProcessTxn', lines('Wallet to Bank Transfer', 'Credits the bank account of a customer after his wallet was debited.', 'https://uat.bank.example/api/w2b',
  [('DrAcct', 'string', 1, 'Settlement account of the MNO held with the bank. It is shared during onboarding.'), ('CrAcct', 'string', 1, 'Account of the customer that receives the money.'), ('TrnAmt', 'decimal', 1, 'Value of the transfer.'), ('TrnCcy', 'string', 1, 'ISO currency code.'), ('ValDt', 'string', 1, 'Value date in the format yyyyMMdd.'), ('ChnRef', 'string', 1, 'Unique reference of the channel, used to detect duplicates.'), ('Nar1', 'string', 0, 'Text shown on the statement of the customer.'), ('SndrMob', 'string', 1, 'Mobile number of the sender with the country code and without a plus.'), ('TrnTyp', 'string', 1, 'W2B for wallet to bank, B2W for bank to wallet.')],
  xml('TransferRq', {'DrAcct': '1100009999', 'CrAcct': '1100001234', 'TrnAmt': '50000', 'TrnCcy': 'UGX', 'ValDt': '20230115', 'ChnRef': 'MP2300001', 'Nar1': 'Wallet to bank', 'SndrMob': '256700000001', 'TrnTyp': 'W2B'}),
  [('RspCd', 'string', 1, '000 when the transfer was posted, any other code is a failure.'), ('RspTxt', 'string', 1, 'Explanation of the code.'), ('CbsRef', 'string', 0, 'Reference of the core banking system.')], xml('TransferRs', {'RspCd': '000', 'RspTxt': 'Posted', 'CbsRef': 'FT2301'}), xml('TransferRs', {'RspCd': '051', 'RspTxt': 'Insufficient funds'})),
  {'DrAcct': ASK, 'CrAcct': ACC, 'TrnAmt': either('25000', '25000.00'), 'TrnCcy': 'UGX', 'ValDt': '20261227', 'ChnRef': REF, 'Nar1': NOTE, 'SndrMob': FULL, 'TrnTyp': 'W2B'},
  [({'RspCd': '000', 'RspTxt': 'Done', 'CbsRef': 'FT77'}, {'status': 'SUCCESS', 'message': 'Done', 'partnerReference': 'FT77'}), ({'RspCd': '014', 'RspTxt': 'No such account'}, {'status': 'FAILED', 'message': 'No such account'})], xml='TransferRs')

case('K02-names-in-parts', 'LookupDetails', lines('Customer Inquiry', 'Returns who owns a meter and what is owed on it.', 'https://uat.umeme.example/inquiry',
  [('CUST_REF', 'string', 1, 'The number the customer keys in, from his bill or meter.'), ('MOB', 'string', 1, 'The phone the customer is calling from, 10 digits.'), ('REQ_DT', 'string', 1, 'When the request was made, dd/MM/yyyy HH:mm:ss'), ('REQ_ID', 'string', 1, 'A number that is never used twice.')], pretty({'CUST_REF': '204455', 'MOB': '0772000111', 'REQ_DT': '15/01/2023 10:20:30', 'REQ_ID': '99001'}),
  [('RES', 'int', 1, '1 = customer found, 0 = customer not found'), ('RES_MSG', 'string', 1, ''), ('SURNAME', 'string', 0, 'Family name'), ('OTHERNAMES', 'string', 0, 'First and middle names'), ('CURR_CHG', 'decimal', 0, 'Charges of this month'), ('ARREARS', 'decimal', 0, 'Unpaid from earlier months'), ('TOT_PAYABLE', 'decimal', 0, 'Charges of this month and what is unpaid from earlier months')],
  pretty({'RES': 1, 'RES_MSG': 'OK', 'SURNAME': 'OKELLO', 'OTHERNAMES': 'JOHN PETER', 'CURR_CHG': 1000, 'ARREARS': 500, 'TOT_PAYABLE': 1500}), pretty({'RES': 0, 'RES_MSG': 'Not found'})),
  {'CUST_REF': '04411998877', 'MOB': '0733111222'},
  [({'RES': 1, 'RES_MSG': 'Fine', 'SURNAME': 'ATIM', 'OTHERNAMES': 'GRACE', 'CURR_CHG': 10, 'ARREARS': 7, 'TOT_PAYABLE': 17}, {'status': 'SUCCESS', 'message': 'Fine', 'customer.name': either('GRACE ATIM', 'ATIM GRACE'), 'amountDue': 17}), ({'RES': 0, 'RES_MSG': 'Nobody'}, {'status': 'FAILED', 'message': 'Nobody'})])

case('K03-pension', 'ProcessTxn', lines('Post Contribution', 'Books the contribution of a member of the fund.', 'https://uat.pension.example/contributions',
  [('member_no', 'string', 1, 'Membership number of the person whose account is credited'), ('period', 'string', 1, 'Month that the contribution is for, MMyyyy'), ('contribution', 'string', 1, 'Amount with two decimals, for example 1500.00'), ('mode', 'string', 1, 'How the member paid: CASH, CHEQUE, MOBILE or EFT'), ('receipt_no', 'string', 1, 'Receipt number of the collecting agent, unique'), ('collected_on', 'string', 1, 'yyyy-MM-dd HH:mm:ss'), ('depositor_phone', 'string', 0, '9 digits, without 0 or country code')], pretty({'member_no': 'M-778', 'period': '012023', 'contribution': '1500.00', 'mode': 'CASH', 'receipt_no': 'R-1', 'collected_on': '2023-01-15 10:20:30', 'depositor_phone': '772000111'}),
  [('posted', 'boolean', 1, ''), ('voucher', 'string', 0, 'Our number for this posting'), ('remark', 'string', 0, '')], pretty({'posted': True, 'voucher': 'V-1', 'remark': 'Thank you'}), pretty({'posted': False, 'remark': 'Unknown member'})),
  {'member_no': ACC, 'period': either('122026', ASK), 'contribution': '25000.00', 'mode': 'MOBILE', 'receipt_no': REF, 'collected_on': '2026-12-27 09:15:30', 'depositor_phone': NINE},
  [({'posted': True, 'voucher': 'V-9', 'remark': 'Booked'}, {'status': 'SUCCESS', 'message': 'Booked', 'partnerReference': 'V-9'}), ({'posted': False, 'remark': 'Closed'}, {'status': 'FAILED', 'message': 'Closed'})])

case('K04-header-body', 'ProcessTxn', document('Regional Bank Gateway', 'Deposit', 'Deposits money from a mobile wallet into an account.', 'https://uat.rbg.example/deposit',
  [('header.messageId', 'String', 1, 'Unique per message', 'm1'), ('header.sentAt', 'Long', 1, 'Unix time in seconds', 1673778030), ('header.origin', 'String', 1, 'Fixed value MNO', 'MNO'), ('header.version', 'String', 1, 'Version of this interface', '2.1'), ('body.beneficiary.account', 'String', 1, 'Where the money goes', '110022'), ('body.beneficiary.bank', 'String', 1, 'Sort code of the bank of the beneficiary', '040147'), ('body.sum.value', 'Number', 1, 'How much is deposited', 5000), ('body.sum.unit', 'String', 1, 'Currency, numeric ISO 4217 code', '404'), ('body.origin.wallet', 'String', 1, 'Number of the mobile wallet that was debited, E.164 with a plus', '+254700000001'), ('body.purpose', 'String', 0, 'Free text', 'Deposit')],
  [('header.messageId', 'String', 1, 'That of the request', 'm1'), ('outcome.state', 'String', 1, 'ACCEPTED or REJECTED', 'ACCEPTED'), ('outcome.why', 'String', 0, 'Reason of a rejection', ''), ('outcome.bankRef', 'String', 0, 'Reference of the deposit at the bank', '')], {'header': {'messageId': 'm1'}, 'outcome': {'state': 'ACCEPTED', 'bankRef': 'B-1'}}, {'header': {'messageId': 'm1'}, 'outcome': {'state': 'REJECTED', 'why': 'Account closed'}}),
  {'header.messageId': REF, 'header.sentAt': S, 'header.origin': 'MNO', 'header.version': '2.1', 'body.beneficiary.account': ACC, 'body.beneficiary.bank': asked('(?i)bank|sort'), 'body.sum.value': 25000, 'body.sum.unit': '404', 'body.origin.wallet': '+254733111222', 'body.purpose': NOTE},
  [({'header': {'messageId': 'm9'}, 'outcome': {'state': 'ACCEPTED', 'bankRef': 'B-9'}}, {'status': 'SUCCESS', 'partnerReference': 'B-9'}), ({'header': {'messageId': 'm9'}, 'outcome': {'state': 'REJECTED', 'why': 'Dormant'}}, {'status': 'FAILED', 'message': 'Dormant'})], country='KE')

case('K05-joined-text', 'ProcessTxn', document('Trust SACCO', 'Credit Member', 'Credits the savings of a member.', 'https://uat.trust.example/credit',
  [('acc', 'String', 1, 'Savings account to credit', '7001'), ('value', 'Integer', 1, 'Amount in cents, so 150.00 is 15000', 15000), ('details', 'String', 1, 'Account and reference of the operator with a slash between them, for example 7001/MP2300001', '7001/MP2300001'), ('operator', 'String', 1, 'AIRTEL, MTN or VODA', 'MTN'), ('operatorRef', 'String', 1, 'Reference of the operator', 'MP2300001'), ('day', 'String', 1, 'Date of the payment, dd-MMM-yyyy', '15-Jan-2023'), ('hash', 'String', 1, 'SHA-256 over acc, value and operatorRef with the shared key', 'ab12')],
  [('rc', 'String', 1, '0 success, 1 pending, 2 failed', '0'), ('rd', 'String', 1, 'Description of rc', 'Success'), ('tid', 'String', 0, 'Transaction id of the SACCO', '')], {'rc': '0', 'rd': 'Success', 'tid': 'T1'}, {'rc': '2', 'rd': 'Failed'}),
  {'acc': ACC, 'value': 2500000, 'details': '7330/' + REF[0], 'operator': 'AIRTEL', 'operatorRef': REF, 'day': '27-Dec-2026', 'hash': ASK},
  [({'rc': '0', 'rd': 'Good', 'tid': 'T9'}, {'status': 'SUCCESS', 'message': 'Good', 'partnerReference': 'T9'}), ({'rc': '2', 'rd': 'Bad'}, {'status': 'FAILED', 'message': 'Bad'})])

case('K06-status-words', 'TxnStatus', document('Regional Bank Gateway', 'Transaction Enquiry', 'Tells what happened to an earlier deposit.', 'https://uat.rbg.example/enquiry',
  [('origRef', 'String', 1, 'messageId of the deposit that is asked about', 'm1'), ('origin', 'String', 1, 'Fixed value MNO', 'MNO'), ('asOf', 'String', 1, 'Time of this enquiry, ISO 8601', '2023-01-15T10:20:30Z')],
  [('state', 'String', 1, 'POSTED = the account was credited, HELD = waiting for approval, RETURNED = the money went back', 'POSTED'), ('stateText', 'String', 0, '', ''), ('bankRef', 'String', 0, 'Reference of the bank', '')], {'state': 'POSTED', 'stateText': 'Credited', 'bankRef': 'B1'}, {'state': 'RETURNED', 'stateText': 'Account closed'}),
  {'origRef': 'AT26X0099', 'origin': 'MNO'},
  [({'state': 'POSTED', 'stateText': 'Yes', 'bankRef': 'B7'}, {'status': 'SUCCESS', 'transactionStatus': either('POSTED', 'COMPLETED', 'SUCCESS'), 'partnerReference': 'B7'}), ({'state': 'RETURNED', 'stateText': 'Closed'}, {'transactionStatus': either('RETURNED', 'FAILED')})])

case('K07-errors-list', 'LookupDetails', document('Metro Rates', 'Property Search', 'Finds a property and what is owed for it.', 'https://uat.metro.example/properties/search',
  [('propertyNumber', 'String', 1, 'Number on the demand note', 'P-1'), ('requester.phone', 'String', 0, 'Phone of who asks, 256XXXXXXXXX', '256700000001'), ('language', 'String', 0, 'en or lg', 'en')],
  [('data.owner', 'String', 0, 'Registered owner', ''), ('data.outstanding', 'String', 0, 'What is owed, as text', ''), ('errors[].code', 'String', 0, '', ''), ('errors[].detail', 'String', 0, 'What went wrong', '')], {'data': {'owner': 'Jane Doe', 'outstanding': '1200.50'}, 'errors': []}, {'data': None, 'errors': [{'code': 'E1', 'detail': 'No such property'}]}),
  {'propertyNumber': '04411998877', 'requester.phone': FULL, 'language': either('en', ASK)},
  [({'data': {'owner': 'Grace Atim', 'outstanding': '77.70'}, 'errors': []}, {'status': 'SUCCESS', 'customer.name': 'Grace Atim', 'amountDue': 77.7}), ({'data': None, 'errors': [{'code': 'E2', 'detail': 'Sold'}]}, {'status': 'FAILED', 'message': 'Sold'})])

case('K08-yes-no', 'AccountStatus', document('Unity Bank', 'Account Check', 'Says whether an account can receive money.', 'https://uat.unity.example/check',
  [('acctNbr', 'String', 1, 'Account number, 10 digits', '1100001234'), ('chnl', 'String', 1, 'MOB for mobile operators', 'MOB'), ('rqUid', 'String', 1, 'Unique id of the request', 'u-1')],
  [('valid', 'String', 1, 'Y or N', 'Y'), ('acctSts', 'String', 0, 'A active, D dormant, C closed', 'A'), ('acctNm', 'String', 0, 'Name of the account holder', ''), ('errDesc', 'String', 0, '', '')], {'valid': 'Y', 'acctSts': 'A', 'acctNm': 'Jane Doe'}, {'valid': 'N', 'errDesc': 'Unknown account'}, style='examples'),
  {'acctNbr': '04411998877', 'chnl': 'MOB', 'rqUid': 'AT26X0099'},
  [({'valid': 'Y', 'acctSts': 'A', 'acctNm': 'Grace'}, {'status': 'SUCCESS', 'accountStatus': either('ACTIVE', 'A')}), ({'valid': 'N', 'errDesc': 'Nope'}, {'status': 'FAILED', 'message': 'Nope'})])

case('K09-open-savings', 'CreateAccount', document('Unity Bank', 'Open Savings Account', 'Opens a savings account for a wallet customer.', 'https://uat.unity.example/open',
  [('holder', 'String', 1, 'Full name as on the ID', 'Jane Doe'), ('mobile', 'String', 1, '+256XXXXXXXXX', '+256700000001'), ('nationalId', 'String', 1, 'Number of the national ID', 'CM90'), ('ccy', 'String', 1, 'Currency of the account', 'UGX'), ('productCode', 'String', 1, 'SAV for savings, CUR for current', 'SAV'), ('agent', 'String', 1, 'Code that the bank gave to the operator', 'AG-7'), ('extRef', 'String', 1, 'Reference of the operator', 'x-1')],
  [('status', 'Integer', 1, '201 when it was opened, else an error code', 201), ('description', 'String', 1, '', ''), ('newAccount', 'String', 0, 'Number of the account that was opened', '')], {'status': 201, 'description': 'Created', 'newAccount': '110077'}, {'status': 409, 'description': 'Exists already'}),
  {'holder': 'Grace Atim', 'mobile': '+256733111222', 'nationalId': asked('(?i)id'), 'ccy': 'UGX', 'productCode': either('SAV', ASK), 'agent': either(ASK, 'VOLTEX'), 'extRef': either('AT26X0099', 'EXT-552')},
  [({'status': 201, 'description': 'Yes', 'newAccount': '110099'}, {'status': 'SUCCESS', 'message': 'Yes', 'accountNumber': '110099'}), ({'status': 409, 'description': 'Twice'}, {'status': 'FAILED', 'message': 'Twice'})])

case('K10-soap-bank', 'ProcessTxn', '''# Core Banking Web Service

## PostDeposit
Posts a deposit from the wallet of a customer.

POST https://uat.cbs.example/services/DepositService

| Element | Type | M/O | Remarks |
|---|---|---|---|
| acctNo | string | M | Beneficiary account |
| amt | decimal | M | Transaction amount |
| ccy | string | M | Three letter currency |
| custTel | string | M | Telephone of the depositor (2567XXXXXXXX) |
| extRef | string | M | External reference, unique per transaction |
| txnDt | dateTime | M | Transaction date and time (yyyy-MM-dd'T'HH:mm:ss) |
| branch | string | M | Always 001 for mobile deposits |

Request:

```
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:dep="http://cbs.example/deposit">
  <soapenv:Header/>
  <soapenv:Body>
    <dep:postDeposit>
      <dep:acctNo>1100001234</dep:acctNo>
      <dep:amt>50000</dep:amt>
      <dep:ccy>UGX</dep:ccy>
      <dep:custTel>256700000001</dep:custTel>
      <dep:extRef>MP1</dep:extRef>
      <dep:txnDt>2023-01-15T10:20:30</dep:txnDt>
      <dep:branch>001</dep:branch>
    </dep:postDeposit>
  </soapenv:Body>
</soapenv:Envelope>
```

Response:

```
<postDepositResponse>
  <result>SUCCESS</result>
  <narrative>Deposit posted</narrative>
  <receipt>RC-1</receipt>
</postDepositResponse>
```

Failed response:

```
<postDepositResponse>
  <result>ERROR</result>
  <narrative>Invalid account</narrative>
</postDepositResponse>
```
''', {'Body.postDeposit.acctNo': ACC, 'Body.postDeposit.amt': either('25000', '25000.00'), 'Body.postDeposit.ccy': 'UGX', 'Body.postDeposit.custTel': FULL, 'Body.postDeposit.extRef': REF, 'Body.postDeposit.txnDt': '2026-12-27T09:15:30', 'Body.postDeposit.branch': '001'},
  [({'result': 'SUCCESS', 'narrative': 'In', 'receipt': 'RC-9'}, {'status': 'SUCCESS', 'message': 'In', 'partnerReference': 'RC-9'}), ({'result': 'ERROR', 'narrative': 'Out'}, {'status': 'FAILED', 'message': 'Out'})], xml='postDepositResponse')

case('K11-french-bank', 'ProcessTxn', document('Banque du Fleuve', 'Virement portefeuille vers compte', "Crédite le compte bancaire d'un client à partir de son portefeuille mobile.", 'https://uat.fleuve.example/virement',
  [('compteBeneficiaire', 'Chaîne', 1, 'Compte du client à créditer', '001'), ('montant', 'Décimal', 1, 'Montant du virement', 1000), ('devise', 'Chaîne', 1, 'Code ISO de la devise', 'CDF'), ('telephoneEmetteur', 'Chaîne', 1, "Numéro du client avec l'indicatif, sans +", '243970000001'), ('refOperateur', 'Chaîne', 1, "Référence unique de l'opérateur", 'r1'), ('dateOperation', 'Chaîne', 1, 'jj/MM/aaaa', '15/01/2023'), ('motif', 'Chaîne', 0, 'Motif du virement', 'Dépôt'), ('codeOperateur', 'Chaîne', 1, 'AIRTEL, ORANGE ou VODACOM', 'ORANGE')],
  [('codeRetour', 'Chaîne', 1, '00 succès, autre valeur échec', '00'), ('libelle', 'Chaîne', 1, 'Libellé du code retour', ''), ('refBanque', 'Chaîne', 0, 'Référence de la banque', '')], {'codeRetour': '00', 'libelle': 'Succès', 'refBanque': 'BF1'}, {'codeRetour': '12', 'libelle': 'Compte inconnu'}, words={'request': 'Requête', 'response': 'Réponse', 'failed': "Réponse d'échec", 'field': 'Champ', 'needed': 'Obligatoire', 'yes': 'Oui', 'no': 'Non', 'fields': 'Paramètres de la requête', 'back': 'Paramètres de la réponse'}),
  {'compteBeneficiaire': ACC, 'montant': 25000, 'devise': 'UGX', 'telephoneEmetteur': FULL, 'refOperateur': REF, 'dateOperation': '27/12/2026', 'motif': NOTE, 'codeOperateur': 'AIRTEL'},
  [({'codeRetour': '00', 'libelle': 'Bien', 'refBanque': 'BF9'}, {'status': 'SUCCESS', 'message': 'Bien', 'partnerReference': 'BF9'}), ({'codeRetour': '13', 'libelle': 'Bloqué'}, {'status': 'FAILED', 'message': 'Bloqué'})], country='CD')

case('K12-portuguese-lookup', 'LookupDetails', document('Banco do Índico', 'Consulta de Conta', 'Devolve o titular de uma conta.', 'https://uat.indico.example/consulta',
  [('numeroConta', 'Texto', 1, 'Número da conta do cliente', '001'), ('telefone', 'Texto', 1, 'Telefone do cliente com o indicativo 258', '258840000001'), ('idPedido', 'Texto', 1, 'Identificador único do pedido', 'p1')],
  [('codigo', 'Inteiro', 1, '0 = sucesso, outro valor = erro', 0), ('mensagem', 'Texto', 1, 'Descrição do resultado', ''), ('titular', 'Texto', 0, 'Nome do titular da conta', ''), ('valorEmDivida', 'Decimal', 0, 'Valor em dívida', 0)], {'codigo': 0, 'mensagem': 'Sucesso', 'titular': 'Ana', 'valorEmDivida': 10.5}, {'codigo': 5, 'mensagem': 'Conta inexistente'}, words={'request': 'Pedido', 'response': 'Resposta', 'failed': 'Resposta de erro', 'field': 'Campo', 'type': 'Tipo', 'needed': 'Obrigatório', 'about': 'Descrição', 'yes': 'Sim', 'no': 'Não', 'fields': 'Parâmetros do pedido', 'back': 'Parâmetros da resposta'}),
  {'numeroConta': '04411998877', 'telefone': FULL},
  [({'codigo': 0, 'mensagem': 'Bom', 'titular': 'Rui', 'valorEmDivida': 7.5}, {'status': 'SUCCESS', 'message': 'Bom', 'customer.name': 'Rui', 'amountDue': 7.5}), ({'codigo': 8, 'mensagem': 'Mau'}, {'status': 'FAILED', 'message': 'Mau'})], country='MZ')

case('K13-attributes', 'ProcessTxn', '''# Switch Interface

## Funds Transfer
Moves money from a mobile wallet into a bank account.

POST https://uat.switch.example/ft

| Field | Required | Meaning |
|---|---|---|
| ref | Yes | Unique number of the transaction |
| when | Yes | Time of the transaction, yyyyMMddHHmmss |
| type | Yes | FT for a funds transfer |
| from | Yes | Wallet that is debited, 12 digits |
| to | Yes | Account that is credited |
| value | Yes | Amount |
| cur | Yes | Currency |
| memo | No | Shown to the receiver |

Request:

```
<ft ref="1001" when="20230115102030" type="FT">
  <from>256700000001</from>
  <to>1100001234</to>
  <value cur="UGX">50000</value>
  <memo>Hello</memo>
</ft>
```

Response:

```
<ftResult code="0" text="Accepted" id="SW-1"/>
```

Failed response:

```
<ftResult code="91" text="Issuer not available" id=""/>
```
''', {'@ref': REF, '@when': '20261227091530', '@type': 'FT', 'from': FULL, 'to': ACC, 'value': either('25000', '25000.00'), 'value.@cur': 'UGX', 'memo': NOTE},
  [('<ftResult code="0" text="Moved" id="SW-9"/>', {'status': 'SUCCESS', 'message': 'Moved', 'partnerReference': 'SW-9'}), ('<ftResult code="14" text="No account" id=""/>', {'status': 'FAILED', 'message': 'No account'})])

case('K14-bullets', 'ProcessTxn', document('Afya Health Cover', 'Pay Premium', 'A member pays for his health cover with mobile money.', 'https://uat.afya.example/premium',
  [('policy', 'String', 1, 'Policy that the money is for', 'P1'), ('paid', 'Decimal', 1, 'What the member paid', 10.0), ('telco', 'String', 1, 'Name of the mobile network', 'Airtel'), ('telcoTxn', 'String', 1, 'The id of the payment at the mobile network', 'a1'), ('payerTel', 'String', 1, 'Phone the money came from (07XXXXXXXX)', '0700000001'), ('smsTel', 'String', 0, 'Phone that gets the receipt by SMS (07XXXXXXXX)', '0700000001'), ('renew', 'Boolean', 0, 'true to renew for another year', False)],
  [('ok', 'Boolean', 1, '', True), ('info', 'String', 0, 'Message for the member', ''), ('receipt', 'String', 0, '', ''), ('validUntil', 'String', 0, 'The cover ends on this day', '')], {'ok': True, 'info': 'Paid', 'receipt': 'AF-1', 'validUntil': '2024-01-01'}, {'ok': False, 'info': 'Policy lapsed'}, style='bullets'),
  {'policy': ACC, 'paid': 25000, 'telco': either('Airtel', 'AIRTEL'), 'telcoTxn': REF, 'payerTel': '0733111222', 'smsTel': '0733111222', 'renew': either(False, ASK)},
  [({'ok': True, 'info': 'Thanks', 'receipt': 'AF-9'}, {'status': 'SUCCESS', 'message': 'Thanks', 'partnerReference': 'AF-9'}), ({'ok': False, 'info': 'No'}, {'status': 'FAILED', 'message': 'No'})])

case('K15-samples-short', 'LookupDetails', document('Unity Bank', 'Name Enquiry', 'Gets the name behind an account number.', 'https://uat.unity.example/ne', [('an', 'String', 1, '', '1100001234'), ('bc', 'String', 1, '', '04'), ('rrn', 'String', 1, '', '230115000001')], [], {'rc': '00', 'an': '1100001234', 'nm': 'JANE DOE', 'rm': 'Approved'}, {'rc': '14', 'rm': 'Invalid account'}, style='samples', notes='an = account number, bc = bank code, rrn = retrieval reference number (12 digits), nm = name of the account holder, rm = response message. rc 00 means approved.'),
  {'an': '04411998877', 'bc': asked('(?i)bank|bc')},
  [({'rc': '00', 'an': '1', 'nm': 'GRACE', 'rm': 'Good'}, {'status': 'SUCCESS', 'message': 'Good', 'customer.name': 'GRACE'}), ({'rc': '25', 'rm': 'None'}, {'status': 'FAILED', 'message': 'None'})])

case('K16-tuition', 'ProcessTxn', document('Campus Pay', 'Notify Tuition Payment', 'Tells the university that a student paid.', 'https://uat.campus.example/notify',
  [('regNo', 'String', 1, 'Registration number of the student', 'S1'), ('semester', 'Integer', 1, '1 or 2', 1), ('amountPaid', 'Decimal', 1, 'Total amount received from the student', 100.0), ('charge', 'Decimal', 0, 'Fee that the operator kept, 0 when none', 0), ('netAmount', 'Decimal', 1, 'What the university will receive', 100.0), ('paymentDate', 'String', 1, 'yyyy/MM/dd', '2023/01/15'), ('paymentTime', 'String', 1, 'HH:mm', '10:20'), ('provider', 'String', 1, 'Airtel Money or MTN MoMo', 'MTN MoMo'), ('phone', 'String', 1, 'Phone of the student or parent who paid', '0700000001')],
  [('success', 'Integer', 1, '1 yes, 0 no', 1), ('error', 'String', 0, 'Only when success is 0', ''), ('slip', 'String', 0, 'Number of the payment slip', '')], {'success': 1, 'slip': 'SL-1'}, {'success': 0, 'error': 'Not registered'}),
  {'regNo': ACC, 'semester': asked('(?i)semester'), 'amountPaid': 25000, 'charge': either(0, ASK), 'netAmount': 25000, 'paymentDate': '2026/12/27', 'paymentTime': '09:15', 'provider': 'Airtel Money', 'phone': '0733111222'},
  [({'success': 1, 'slip': 'SL-9'}, {'status': 'SUCCESS', 'partnerReference': 'SL-9'}), ({'success': 0, 'error': 'Left'}, {'status': 'FAILED', 'message': 'Left'})])

case('K17-cents-back', 'LookupDetails', document('Lakeside Water', 'Balance', 'What a customer owes.', 'https://uat.lakeside.example/balance',
  [('customerCode', 'String', 1, 'Code on the bill', 'C1'), ('source', 'String', 1, 'AIRTEL', 'AIRTEL')],
  [('state', 'String', 1, 'FOUND or MISSING', 'FOUND'), ('customer.first', 'String', 0, 'First name', ''), ('customer.last', 'String', 0, 'Last name', ''), ('owedCents', 'Integer', 0, 'What is owed, in cents', 0), ('dueOn', 'String', 0, 'Last day to pay', '')], {'state': 'FOUND', 'customer': {'first': 'Jane', 'last': 'Doe'}, 'owedCents': 150050, 'dueOn': '2023-01-31'}, {'state': 'MISSING'}),
  {'customerCode': '04411998877', 'source': 'AIRTEL'},
  [({'state': 'FOUND', 'customer': {'first': 'Grace', 'last': 'Atim'}, 'owedCents': 7770, 'dueOn': '2027-01-01'}, {'status': 'SUCCESS', 'customer.name': 'Grace Atim', 'amountDue': 77.7}), ({'state': 'MISSING'}, {'status': 'FAILED'})])

case('K18-two-codes', 'ProcessTxn', document('National Clearing', 'Instant Credit', 'Sends an instant credit to another bank.', 'https://uat.clearing.example/credit',
  [('initiator.name', 'String', 1, 'Name of the person who sends the money', 'Jane'), ('initiator.wallet', 'String', 1, 'Wallet number of the sender with country code', '256700000001'), ('target.iban', 'String', 1, 'Account of the receiver', 'UG01'), ('target.name', 'String', 1, 'Name of the receiver', 'John'), ('target.bic', 'String', 1, 'BIC of the bank of the receiver', 'STANUGKA'), ('settlement.amount', 'String', 1, 'Amount with two decimals', '100.00'), ('settlement.currency', 'String', 1, '', 'UGX'), ('endToEndId', 'String', 1, 'Id that travels with the payment, given by the sender', 'e1'), ('remittance', 'String', 0, 'Information for the receiver', 'Rent')],
  [('accepted', 'Boolean', 1, 'Whether the message could be read', True), ('final.code', 'String', 0, 'ACSC settled, RJCT rejected, PDNG pending', 'ACSC'), ('final.reason', 'String', 0, '', ''), ('clearingId', 'String', 0, 'Id at the clearing house', '')], {'accepted': True, 'final': {'code': 'ACSC', 'reason': 'Settled'}, 'clearingId': 'C1'}, {'accepted': True, 'final': {'code': 'RJCT', 'reason': 'Closed account'}, 'clearingId': 'C2'}),
  {'initiator.name': asked('(?i)name'), 'initiator.wallet': FULL, 'target.iban': ACC, 'target.name': asked('(?i)name'), 'target.bic': asked('(?i)bic|bank'), 'settlement.amount': '25000.00', 'settlement.currency': 'UGX', 'endToEndId': REF, 'remittance': NOTE},
  [({'accepted': True, 'final': {'code': 'ACSC', 'reason': 'ok'}, 'clearingId': 'C9'}, {'status': 'SUCCESS', 'partnerReference': 'C9', 'message': 'ok'}), ({'accepted': True, 'final': {'code': 'RJCT', 'reason': 'Frozen'}, 'clearingId': 'C8'}, {'status': 'FAILED', 'message': 'Frozen'})])

case('K19-fuel', 'ProcessTxn', document('Petro Station', 'Fuel Voucher', 'Buys a fuel voucher that is sent by SMS.', 'https://uat.petro.example/voucher',
  [('amountUgx', 'Integer', 1, 'Value of the voucher', 20000), ('sendTo', 'String', 1, 'Phone that gets the voucher', '256700000001'), ('buyer', 'String', 1, 'Phone that pays', '256700000001'), ('orderNo', 'String', 1, 'Chosen by the caller, unique', 'o1'), ('expiresInDays', 'Integer', 0, '30 unless agreed otherwise', 30), ('fuel', 'String', 1, 'PMS or AGO', 'PMS')],
  [('result', 'String', 1, 'OK or NOK', 'OK'), ('voucher.code', 'String', 0, 'The code for the pump', ''), ('voucher.serial', 'String', 0, 'Serial number of the voucher', ''), ('reason', 'String', 0, 'When the result is NOK', '')], {'result': 'OK', 'voucher': {'code': '1234-5678', 'serial': 'S1'}}, {'result': 'NOK', 'reason': 'Sold out'}),
  {'amountUgx': 25000, 'sendTo': either(FULL, Add('(?i)phone|msisdn|send|mobile')), 'buyer': FULL, 'orderNo': REF, 'expiresInDays': either(30, ASK), 'fuel': asked('(?i)fuel')},
  [({'result': 'OK', 'voucher': {'code': '99', 'serial': 'S9'}}, {'status': 'SUCCESS', 'partnerReference': either('S9', '99')}), ({'result': 'NOK', 'reason': 'Dry'}, {'status': 'FAILED', 'message': 'Dry'})])

case('K20-status-old-ref', 'TxnStatus', lines('Get Transaction Status', 'Checks a transfer that was sent before.', 'https://uat.bank.example/api/status',
  [('OrigChnRef', 'string', 1, 'ChnRef of the transfer.'), ('InqRef', 'string', 1, 'Unique reference of this inquiry.'), ('InqDt', 'string', 1, 'Date of this inquiry in the format yyyyMMdd.')], xml('StatusRq', {'OrigChnRef': 'MP2300001', 'InqRef': 'Q1', 'InqDt': '20230115'}),
  [('RspCd', 'string', 1, '000 when the transfer was found.'), ('RspTxt', 'string', 1, 'Explanation of the code.'), ('TrnSts', 'string', 0, 'S = successful, F = failed, P = in progress'), ('CbsRef', 'string', 0, 'Reference of the core banking system.')], xml('StatusRs', {'RspCd': '000', 'RspTxt': 'Found', 'TrnSts': 'S', 'CbsRef': 'FT1'}), xml('StatusRs', {'RspCd': '025', 'RspTxt': 'Not found'})),
  {'OrigChnRef': 'AT26X0099'},
  [({'RspCd': '000', 'RspTxt': 'Here', 'TrnSts': 'S', 'CbsRef': 'FT8'}, {'status': 'SUCCESS', 'transactionStatus': either('S', 'SUCCESS', 'COMPLETED', 'SUCCESSFUL'), 'partnerReference': 'FT8'}), ({'RspCd': '000', 'RspTxt': 'Here', 'TrnSts': 'F', 'CbsRef': 'FT8'}, {'transactionStatus': either('F', 'FAILED')}), ({'RspCd': '025', 'RspTxt': 'Gone'}, {'status': 'FAILED', 'message': 'Gone'})], xml='StatusRs')

case('L01-prose-only', 'ProcessTxn', '''# Mwalimu Teachers Fund

## Receive member contribution

Once a teacher has paid by phone, call this service so that his savings are updated.

POST https://uat.mwalimu.example/api/contributions

Send the TSC number of the teacher as `tsc`, what he paid as `paid`, the day on which he paid as `paidOn` (yyyy-MM-dd), your own transaction number as `ourTxn`, and the phone he used as `line` with 254 in front.

Request:
```
{"tsc": "554433", "paid": 1500, "paidOn": "2023-01-15", "ourTxn": "QA12BC", "line": "254722000111"}
```
Response when everything is fine:
```
{"answer": "OK", "entry": "E-1001"}
```
Response when it is not:
```
{"answer": "NO", "because": "Teacher not known"}
```
''', {'tsc': ACC, 'paid': 25000, 'paidOn': '2026-12-27', 'ourTxn': REF, 'line': '254733111222'},
 [({'answer': 'OK', 'entry': 'E-7'}, {'status': 'SUCCESS', 'partnerReference': 'E-7'}), ({'answer': 'NO', 'because': 'Retired'}, {'status': 'FAILED', 'message': 'Retired'})], country='KE')

case('L02-host-format', 'ProcessTxn', document('Coastal Bank Host', 'FT Posting', 'Posts a funds transfer from the trust account to a customer account.', 'https://uat.coastal.example/ft',
 [('FTRQ.HDR.MSGID', 'an35', 1, 'Message identification, unique', 'M1'), ('FTRQ.HDR.CREDTTM', 'an19', 1, 'Creation date and time, yyyy-MM-ddTHH:mm:ss', '2023-01-15T10:20:30'), ('FTRQ.HDR.SRC', 'an10', 1, 'Source system, AIRTELMNY', 'AIRTELMNY'), ('FTRQ.DBT.ACCTNO', 'n13', 1, 'Trust account of the mobile money operator', '1000000000001'), ('FTRQ.CDT.ACCTNO', 'n13', 1, 'Account to be credited', '1000000000002'), ('FTRQ.AMT.VAL', 'n15', 1, 'Amount in the smallest unit of the currency', '5000000'), ('FTRQ.AMT.CCY', 'an3', 1, 'Currency', 'KES'), ('FTRQ.RMT', 'an140', 0, 'Remittance information', 'Deposit')],
 [('FTRS.STS', 'an4', 1, 'ACCP accepted, RJCT rejected', 'ACCP'), ('FTRS.RSN', 'an70', 0, 'Reason for a rejection', ''), ('FTRS.HOSTREF', 'an16', 0, 'Host reference', '')], {'FTRS': {'STS': 'ACCP', 'HOSTREF': 'H1'}}, {'FTRS': {'STS': 'RJCT', 'RSN': 'Closed'}}),
 {'FTRQ.HDR.MSGID': either(*REF, PAY['txn.ref'][:35]), 'FTRQ.HDR.CREDTTM': '2026-12-27T09:15:30', 'FTRQ.HDR.SRC': 'AIRTELMNY', 'FTRQ.DBT.ACCTNO': ASK, 'FTRQ.CDT.ACCTNO': ACC, 'FTRQ.AMT.VAL': '2500000', 'FTRQ.AMT.CCY': 'KES', 'FTRQ.RMT': NOTE},
 [({'FTRS': {'STS': 'ACCP', 'HOSTREF': 'H9'}}, {'status': 'SUCCESS', 'partnerReference': 'H9'}), ({'FTRS': {'STS': 'RJCT', 'RSN': 'Frozen'}}, {'status': 'FAILED', 'message': 'Frozen'})], country='KE')

case('L03-insurance-lookup', 'LookupDetails', document('Tulivu Insurance', 'Policy Details', 'Gives the cover and the premium that has to be paid for a policy.', 'https://uat.tulivu.example/policy',
 [('policyRef', 'String', 1, 'As printed on the policy schedule', 'TL/1'), ('askedBy', 'String', 1, 'Phone of the person asking, +2557XXXXXXXX', '+255700000001'), ('transactionTime', 'String', 1, 'ddMMyyyyHHmmss', '15012023102030')],
 [('found', 'Boolean', 1, '', True), ('insured', 'String', 0, 'Who is covered', ''), ('premium.instalment', 'Decimal', 0, 'Premium for the next period', 0), ('premium.overdue', 'Decimal', 0, 'Premiums that were not paid', 0), ('premium.toPayNow', 'Decimal', 0, 'Next instalment plus what is overdue', 0), ('say', 'String', 0, 'Text for the customer', '')], {'found': True, 'insured': 'Asha', 'premium': {'instalment': 10.0, 'overdue': 5.0, 'toPayNow': 15.0}, 'say': 'Welcome'}, {'found': False, 'say': 'No such policy'}, style='bullets'),
 {'policyRef': '04411998877', 'askedBy': '+255733111222'},
 [({'found': True, 'insured': 'Rehema', 'premium': {'instalment': 3, 'overdue': 4, 'toPayNow': 7}, 'say': 'Hi'}, {'status': 'SUCCESS', 'message': 'Hi', 'customer.name': 'Rehema', 'amountDue': 7}), ({'found': False, 'say': 'Unknown'}, {'status': 'FAILED', 'message': 'Unknown'})], country='TZ')

case('L04-lottery-xml', 'ProcessTxn', '''# Bahati Games

## Load player wallet
Adds money to the wallet of a player.

POST https://uat.bahati.example/load

| Parameter | Presence | Remarks |
|---|---|---|
| operator/@code | M | Your code at Bahati |
| player | M | Player number, it is his phone number without the leading zero |
| stake | M | Money that the player loaded |
| txn | M | Your id for this load. A repeated id is refused |
| at | M | dd-MM-yyyy HH:mm |

Request:
```
<load>
  <operator code="OP-1"/>
  <player>700000001</player>
  <stake>1000</stake>
  <txn>T1</txn>
  <at>15-01-2023 10:20</at>
</load>
```
Response:
```
<loaded ok="yes" ticket="B-1"/>
```
Error response:
```
<loaded ok="no" reason="Player is barred"/>
```
''', {'operator.@code': ASK, 'player': '733111222', 'stake': either('25000', '25000.00'), 'txn': REF, 'at': '27-12-2026 09:15'},
 [('<loaded ok="yes" ticket="B-9"/>', {'status': 'SUCCESS', 'partnerReference': 'B-9'}), ('<loaded ok="no" reason="Closed"/>', {'status': 'FAILED', 'message': 'Closed'})])

case('L05-tax', 'ProcessTxn', document('Revenue Office', 'Confirm Tax Payment', 'Confirms that the tax on a payment slip was paid.', 'https://uat.revenue.example/confirm',
 [('slipNumber', 'String', 1, 'Payment slip that was issued to the taxpayer', 'S1'), ('paidAmount', 'String', 1, 'Plain number, no decimals', '15000'), ('paidCurrency', 'String', 1, 'UGX or USD', 'UGX'), ('collector', 'String', 1, 'Name of the collecting institution', 'Some Bank'), ('collectorReceipt', 'String', 1, 'Receipt number of the collecting institution', 'R1'), ('means', 'Integer', 1, '1 cash, 2 cheque, 3 mobile money, 4 transfer', 1), ('valueDate', 'String', 1, 'yyyy.MM.dd', '2023.01.15'), ('payerTin', 'String', 0, 'TIN of the person who paid, when it is known', '')],
 [('confirmation.code', 'Integer', 1, '100 confirmed, 200 already confirmed before, 300 slip unknown, 400 slip expired', 100), ('confirmation.words', 'String', 1, 'What the code means', '')], {'confirmation': {'code': 100, 'words': 'Confirmed'}}, {'confirmation': {'code': 300, 'words': 'Slip unknown'}}),
 {'slipNumber': ACC, 'paidAmount': '25000', 'paidCurrency': 'UGX', 'collector': either(ASK, 'Airtel', 'Airtel Money'), 'collectorReceipt': REF, 'means': 3, 'valueDate': '2026.12.27', 'payerTin': asked('(?i)tin', '')},
 [({'confirmation': {'code': 100, 'words': 'Good'}}, {'status': 'SUCCESS', 'message': 'Good'}), ({'confirmation': {'code': 400, 'words': 'Too late'}}, {'status': 'FAILED', 'message': 'Too late'})])

case('L06-sms-units', 'ProcessTxn', document('Nuru Solar', 'Buy Days', 'Buys days of light for a solar lamp.', 'https://uat.nuru.example/days',
 [('lamp', 'String', 1, 'Number under the lamp', 'L1'), ('money', 'Number', 1, 'Shillings paid', 500), ('who', 'String', 1, 'Number of the buyer, starts with 0', '0700000001'), ('smsTo', 'String', 0, 'Number that gets the unlock code, starts with 0', '0700000001'), ('uniq', 'String', 1, 'Anything that you never send twice', 'u1'), ('test', 'Boolean', 0, 'true on the test system only', False)],
 [('done', 'Boolean', 1, '', True), ('unlock', 'String', 0, 'Code that the buyer types into the lamp', ''), ('days', 'Integer', 0, 'Days that were added', 0), ('sale', 'String', 0, 'Number of the sale', ''), ('trouble', 'String', 0, 'What went wrong', '')], {'done': True, 'unlock': '123 456 789', 'days': 30, 'sale': 'N-1'}, {'done': False, 'trouble': 'Lamp not found'}, style='examples'),
 {'lamp': ACC, 'money': 25000, 'who': '0733111222', 'smsTo': either('0733111222', Add('(?i)sms|phone|msisdn')), 'uniq': REF, 'test': either(False, ASK)},
 [({'done': True, 'unlock': '999 888', 'days': 3, 'sale': 'N-9'}, {'status': 'SUCCESS', 'partnerReference': 'N-9', 'token': '999 888'}), ({'done': False, 'trouble': 'Broken'}, {'status': 'FAILED', 'message': 'Broken'})])

case('L07-status', 'TxnStatus', document('Coastal Bank Host', 'Where is my transfer', 'Tells how far an earlier funds transfer has come.', 'https://uat.coastal.example/trace',
 [('MSGID', 'an35', 1, 'Identification of this enquiry', 'Q1'), ('ORGMSGID', 'an35', 1, 'MSGID of the funds transfer', 'M1')],
 [('TRACE', 'an4', 1, 'ACSC credited, PDNG not yet credited, RJCT rejected, NOTF not found', 'ACSC'), ('REMARK', 'an70', 0, 'More about it', ''), ('HOSTREF', 'an16', 0, 'Host reference of the funds transfer', '')], {'TRACE': 'ACSC', 'REMARK': 'Credited', 'HOSTREF': 'H1'}, {'TRACE': 'NOTF', 'REMARK': 'Not found'}),
 {'ORGMSGID': 'AT26X0099'},
 [({'TRACE': 'ACSC', 'REMARK': 'Yes', 'HOSTREF': 'H8'}, {'status': 'SUCCESS', 'transactionStatus': either('ACSC', 'COMPLETED', 'SUCCESS'), 'partnerReference': 'H8', 'message': 'Yes'}), ({'TRACE': 'RJCT', 'REMARK': 'No'}, {'transactionStatus': either('RJCT', 'FAILED', 'REJECTED')})])

case('L08-french-school', 'LookupDetails', document('Lycée Horizon', "Recherche d'un élève", "Retourne le nom de l'élève et les frais à payer.", 'https://uat.horizon.example/eleve',
 [('matricule', 'Chaîne', 1, "Matricule de l'élève", '001'), ('tel', 'Chaîne', 0, 'Téléphone du parent, format local', '0970000001')],
 [('trouve', 'Booléen', 1, "Vrai si l'élève existe", True), ('nomComplet', 'Chaîne', 0, "Nom et prénom de l'élève", ''), ('fraisDus', 'Décimal', 0, 'Frais restant à payer', 0), ('observation', 'Chaîne', 0, 'Message', '')], {'trouve': True, 'nomComplet': 'Kabila Jean', 'fraisDus': 100.0, 'observation': 'Trouvé'}, {'trouve': False, 'observation': 'Élève inconnu'}, words={'request': 'Requête', 'response': 'Réponse', 'failed': "Réponse d'échec", 'field': 'Champ', 'needed': 'Obligatoire', 'yes': 'Oui', 'no': 'Non', 'fields': 'Paramètres de la requête', 'back': 'Paramètres de la réponse'}),
 {'matricule': '04411998877', 'tel': '0733111222'},
 [({'trouve': True, 'nomComplet': 'Ilunga Marie', 'fraisDus': 55.5, 'observation': 'Oui'}, {'status': 'SUCCESS', 'message': 'Oui', 'customer.name': 'Ilunga Marie', 'amountDue': 55.5}), ({'trouve': False, 'observation': 'Non'}, {'status': 'FAILED', 'message': 'Non'})], country='CD')

case('L09-list-of-one', 'ProcessTxn', document('Payswitch', 'Bulk Credit', 'Credits one or more accounts. A mobile money operator sends one entry.', 'https://uat.payswitch.example/bulk',
 [('batchId', 'String', 1, 'Identifies the batch', 'b1'), ('batchTotal', 'Decimal', 1, 'Sum of all entries', 100.0), ('batchCount', 'Integer', 1, 'Number of entries', 1), ('entries[].seq', 'Integer', 1, 'Position in the batch, from 1', 1), ('entries[].toAccount', 'String', 1, 'Account that is credited', '001'), ('entries[].toBank', 'String', 1, 'Code of the bank of that account', '03'), ('entries[].value', 'Decimal', 1, 'Amount of the entry', 100.0), ('entries[].text', 'String', 0, 'Narration', 'x')],
 [('batchId', 'String', 1, '', 'b1'), ('accepted', 'Boolean', 1, 'Whether the batch was taken in', True), ('message', 'String', 0, '', '')], {'batchId': 'b1', 'accepted': True, 'message': 'Taken in'}, {'batchId': 'b1', 'accepted': False, 'message': 'Totals differ'},
 sample={'batchId': 'b1', 'batchTotal': 100.0, 'batchCount': 1, 'entries': [{'seq': 1, 'toAccount': '001', 'toBank': '03', 'value': 100.0, 'text': 'x'}]}),
 {'batchId': REF, 'batchTotal': 25000, 'batchCount': 1, 'entries.0.seq': 1, 'entries.0.toAccount': ACC, 'entries.0.toBank': asked('(?i)bank'), 'entries.0.value': 25000, 'entries.0.text': NOTE},
 [({'batchId': 'b7', 'accepted': True, 'message': 'Yes'}, {'status': 'SUCCESS', 'message': 'Yes'}), ({'batchId': 'b7', 'accepted': False, 'message': 'No'}, {'status': 'FAILED', 'message': 'No'})])

case('L10-open', 'CreateAccount', document('Akiba Digital', 'Enrol Saver', 'Enrols a mobile money customer as a saver.', 'https://uat.akiba.example/enrol',
 [('givenName', 'String', 1, '', 'Jane'), ('familyName', 'String', 1, '', 'Doe'), ('contact.mobile', 'String', 1, 'E.164', '+256700000001'), ('contact.mail', 'String', 0, '', ''), ('consent', 'Boolean', 1, 'The customer agreed to the terms', True), ('enrolRef', 'String', 1, 'Your reference of this enrolment', 'e1'), ('money', 'String', 1, 'Currency in which he saves', 'UGX')],
 [('enrolled', 'Boolean', 1, '', True), ('saverNo', 'String', 0, 'Number under which he saves', ''), ('problem', 'String', 0, '', '')], {'enrolled': True, 'saverNo': 'SV1'}, {'enrolled': False, 'problem': 'Too young'}, style='bullets'),
 {'givenName': 'Grace', 'familyName': 'Atim', 'contact.mobile': '+256733111222', 'contact.mail': asked('(?i)mail', ''), 'consent': either(True, ASK), 'enrolRef': either('AT26X0099', 'EXT-552'), 'money': 'UGX'},
 [({'enrolled': True, 'saverNo': 'SV9'}, {'status': 'SUCCESS', 'accountNumber': 'SV9'}), ({'enrolled': False, 'problem': 'Blocked'}, {'status': 'FAILED', 'message': 'Blocked'})])

case('L11-codes-table', 'ProcessTxn', document('Metro Bus', 'Load Travel Card', 'Loads money on a travel card.', 'https://uat.metrobus.example/cards/load',
 [('cardSerial', 'String', 1, '16 digits on the card', '6000000000000001'), ('fare', 'Integer', 1, 'Value to load, in cents', 5000), ('loader', 'String', 1, 'Company that takes the money: 01 Airtel, 02 MTN, 03 Cash office', '03'), ('loaderRef', 'String', 1, 'Number of the payment at the loader', 'x'), ('stamp', 'Long', 1, 'Milliseconds since 1970', 1673778030000)],
 [('code', 'String', 1, 'See the list of codes', '00'), ('newBalance', 'Integer', 0, 'Money on the card after loading, in cents', 0), ('slipNo', 'String', 0, 'Slip of the load', '')], {'code': '00', 'newBalance': 6000, 'slipNo': 'MB-1'}, {'code': '12', 'newBalance': 0},
 notes='## Codes\n\n| Code | Meaning |\n|---|---|\n| 00 | Card was loaded |\n| 12 | Card is blocked |\n| 14 | Card does not exist |\n| 68 | Still being processed |'),
 {'cardSerial': ACC, 'fare': 2500000, 'loader': '01', 'loaderRef': REF, 'stamp': MS},
 [({'code': '00', 'newBalance': 6, 'slipNo': 'MB-9'}, {'status': 'SUCCESS', 'partnerReference': 'MB-9'}), ({'code': '14', 'newBalance': 0}, {'status': 'FAILED'})])

case('L12-account-state', 'AccountStatus', document('Akiba Digital', 'Can this saver be paid', 'Tells whether the account of a saver may receive money.', 'https://uat.akiba.example/saver/check',
 [('saverNo', 'String', 1, 'Number under which he saves', 'SV1'), ('callId', 'String', 1, 'Different for each call', 'c1')],
 [('answer', 'String', 1, 'YES or NO', 'YES'), ('standing', 'String', 0, 'O open, F frozen, X closed', 'O'), ('note', 'String', 0, 'Why not', '')], {'answer': 'YES', 'standing': 'O'}, {'answer': 'NO', 'standing': 'F', 'note': 'Court order'}),
 {'saverNo': '04411998877', 'callId': 'AT26X0099'},
 [({'answer': 'YES', 'standing': 'O'}, {'status': 'SUCCESS', 'accountStatus': either('ACTIVE', 'O', 'OPEN')}), ({'answer': 'NO', 'standing': 'F', 'note': 'Court'}, {'status': 'FAILED', 'message': 'Court'})])

case('M01-hfb-like', 'ProcessTxn', '''# Savings Bank Integrator

The integrator is a REST API, accepting XML requests.
Base URL ({baseurlK):
Staging: https://w2b-uat.savings.example.co.ug
Production: https://live.savings.example.co.ug

## 4 DEPOSIT TO ACCOUNT

POST: {baseurlK/api/Mno/Deposit

This API is used to deposit money into the account of a customer from his mobile wallet.

Request Body

| ATTRIBUTE | DESCRIPTION |
|---|---|
| Channel<br>string<br>mandatory | The channel name that was configured for the MNO by the bank, e.g. AIRTELUG |
| CustomerAccount<br>string<br>mandatory | The account the customer wants to deposit to. |
| DepositorPhone<br>string<br>mandatory | The phone number from which the money was deducted. Example: 256700000001 |
| DepositorName<br>string<br>optional | The name of the owner of the wallet. |
| TransactionAmount<br>decimal<br>mandatory | The amount that was deducted, without the charges of the MNO. |
| MnoReference<br>string<br>mandatory | The receipt number of the MNO. |
| TransactionDate<br>string<br>mandatory | Format: yyyy-MM-dd HH:mm:ss |

Sample Request

```
<?xml version="1.0" encoding="UTF-8"?>
<DepositRequest>
  <Channel>AIRTELUG</Channel>
  <CustomerAccount>1100001234</CustomerAccount>
  <DepositorPhone>256700000001</DepositorPhone>
  <DepositorName>JANE DOE</DepositorName>
  <TransactionAmount>50000</TransactionAmount>
  <MnoReference>MP230001</MnoReference>
  <TransactionDate>2023-01-15 10:20:30</TransactionDate>
</DepositRequest>
```

Sample Response

```
<?xml version="1.0" encoding="UTF-8"?>
<DepositResponse>
  <Code>200</Code>
  <Status>Success</Status>
  <Narrative>Deposit was successful</Narrative>
  <BankReceipt>SB0001</BankReceipt>
</DepositResponse>
```

Failed Response

```
<DepositResponse>
  <Code>404</Code>
  <Status>Failed</Status>
  <Narrative>Account not found</Narrative>
</DepositResponse>
```
''', {'Channel': either('AIRTELUG'), 'CustomerAccount': ACC, 'DepositorPhone': FULL, 'DepositorName': asked('(?i)name'), 'TransactionAmount': either('25000', '25000.00'), 'MnoReference': REF, 'TransactionDate': '2026-12-27 09:15:30'},
 [('<DepositResponse><Code>200</Code><Status>Success</Status><Narrative>Fine</Narrative><BankReceipt>SB9</BankReceipt></DepositResponse>', {'status': 'SUCCESS', 'message': 'Fine', 'partnerReference': 'SB9'}), ('<DepositResponse><Code>500</Code><Status>Failed</Status><Narrative>Down</Narrative></DepositResponse>', {'status': 'FAILED', 'message': 'Down'})])

case('M02-two-people', 'ProcessTxn', document('Family Remit', 'Send School Money', 'A parent sends money for a child to the account of the school.', 'https://uat.remit.example/school',
 [('from.phone', 'String', 1, 'Parent, 256XXXXXXXXX', '256700000001'), ('from.fullName', 'String', 1, 'Parent', 'Jane Doe'), ('for.childNo', 'String', 1, 'Admission number of the child', 'A-1'), ('for.childName', 'String', 0, 'Child', 'Tom Doe'), ('to.schoolCode', 'String', 1, 'School that is paid, code from our list of schools', 'SC-9'), ('to.item', 'String', 1, 'TUITION, MEALS or UNIFORM', 'TUITION'), ('how.much', 'Number', 1, '', 100), ('how.currency', 'String', 1, '', 'UGX'), ('ref', 'String', 1, 'Yours', 'r')],
 [('ok', 'Boolean', 1, '', True), ('schoolReceipt', 'String', 0, '', ''), ('msg', 'String', 0, '', '')], {'ok': True, 'schoolReceipt': 'S-1', 'msg': 'Thank you'}, {'ok': False, 'msg': 'Child unknown'}, style='bullets'),
 {'from.phone': FULL, 'from.fullName': asked('(?i)name'), 'for.childNo': ACC, 'for.childName': asked('(?i)name'), 'to.schoolCode': either(ASK, Add('(?i)school')), 'to.item': asked('(?i)item'), 'how.much': 25000, 'how.currency': 'UGX', 'ref': REF},
 [({'ok': True, 'schoolReceipt': 'S-9', 'msg': 'Hi'}, {'status': 'SUCCESS', 'message': 'Hi', 'partnerReference': 'S-9'}), ({'ok': False, 'msg': 'No'}, {'status': 'FAILED', 'message': 'No'})])

case('M03-flat-params', 'ProcessTxn', document('Prime Cable', 'Reactivate Decoder', 'Reactivates a decoder after the subscription was paid.', 'https://uat.prime.example/reactivate',
 [('p_iuc', 'VARCHAR2(12)', 1, 'IUC number', '10203040'), ('p_amt', 'NUMBER(12,2)', 1, 'Amount paid', 500.00), ('p_dt', 'VARCHAR2(8)', 1, 'YYYYMMDD', '20230115'), ('p_tm', 'VARCHAR2(6)', 1, 'HH24MISS', '102030'), ('p_ref', 'VARCHAR2(40)', 1, 'Vendor transaction reference', 'V1'), ('p_vendor', 'VARCHAR2(10)', 1, 'Vendor id assigned by Prime', 'VND01'), ('p_months', 'NUMBER(2)', 0, 'Number of months, default 1', 1)],
 [('o_status', 'NUMBER', 1, '0 ok, -1 error', 0), ('o_msg', 'VARCHAR2(200)', 1, 'Error text or OK', 'OK'), ('o_recpt', 'VARCHAR2(20)', 0, 'Receipt', '')], {'o_status': 0, 'o_msg': 'OK', 'o_recpt': 'P-1'}, {'o_status': -1, 'o_msg': 'IUC does not exist'}),
 {'p_iuc': ACC, 'p_amt': 25000, 'p_dt': '20261227', 'p_tm': '091530', 'p_ref': REF, 'p_vendor': ASK, 'p_months': either(1, ASK)},
 [({'o_status': 0, 'o_msg': 'OK', 'o_recpt': 'P-9'}, {'status': 'SUCCESS', 'message': 'OK', 'partnerReference': 'P-9'}), ({'o_status': -1, 'o_msg': 'Blocked'}, {'status': 'FAILED', 'message': 'Blocked'})])

case('M04-loan', 'LookupDetails', document('Boda Credit', 'Get Loan', 'Gets the running loan of a rider.', 'https://uat.boda.example/loan',
 [('riderPhone', 'String', 1, '07XXXXXXXX', '0700000001'), ('riderNo', 'String', 1, 'Number of the rider at Boda Credit', 'R1'), ('traceId', 'String', 1, 'UUID', '7c9e6679-7425-40de-944b-e07fc1f90ae7')],
 [('rider', 'String', 0, 'Rider', ''), ('loan.lent', 'Decimal', 0, 'What he got', 0), ('loan.repaid', 'Decimal', 0, 'What he paid back until today', 0), ('loan.left', 'Decimal', 0, 'What he still has to pay back', 0), ('loan.thisWeek', 'Decimal', 0, 'Instalment of this week', 0), ('error', 'String', 0, 'Only when the rider or the loan was not found', '')], {'rider': 'Okot James', 'loan': {'lent': 1000, 'repaid': 400, 'left': 600, 'thisWeek': 50}}, {'error': 'No rider with this number'}),
 {'riderPhone': '0733111222', 'riderNo': '04411998877'},
 [({'rider': 'Akello Ann', 'loan': {'lent': 9, 'repaid': 4, 'left': 5, 'thisWeek': 1}}, {'status': 'SUCCESS', 'customer.name': 'Akello Ann', 'amountDue': 5}), ({'error': 'Never seen'}, {'status': 'FAILED', 'message': 'Never seen'})])

case('M05-soap-lookup', 'LookupDetails', '''# Water Works SOAP Service

## GetConsumer

Returns the consumer behind a water account.

Endpoint: https://uat.waterworks.example/ConsumerService.svc

Request:

```
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
  <soap:Body>
    <GetConsumer xmlns="http://waterworks.example/">
      <auth user="airtel" pass="secret1"/>
      <accountNo>WW-100</accountNo>
      <callerPhone>+256700000001</callerPhone>
    </GetConsumer>
  </soap:Body>
</soap:Envelope>
```

Response:

```
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
  <soap:Body>
    <GetConsumerResponse xmlns="http://waterworks.example/">
      <GetConsumerResult found="true">
        <name>JANE DOE</name>
        <zone>Central</zone>
        <balanceDue currency="UGX">12000</balanceDue>
      </GetConsumerResult>
    </GetConsumerResponse>
  </soap:Body>
</soap:Envelope>
```
''', {'Body.GetConsumer.accountNo': '04411998877', 'Body.GetConsumer.callerPhone': '+256733111222', 'Body.GetConsumer.auth.@user': either('airtel', ASK), 'Body.GetConsumer.auth.@pass': ASK},
 [('<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body><GetConsumerResponse xmlns="http://waterworks.example/"><GetConsumerResult found="true"><name>GRACE</name><zone>East</zone><balanceDue currency="UGX">77</balanceDue></GetConsumerResult></GetConsumerResponse></soap:Body></soap:Envelope>', {'status': 'SUCCESS', 'customer.name': 'GRACE', 'amountDue': 77})])

case('M06-agro', 'ProcessTxn', document('Shamba Inputs', 'Pay Order', 'Pays an order of a farmer for seeds and fertiliser.', 'https://uat.shamba.example/orders/pay',
 [('order', 'String', 1, 'Order that the farmer pays, as on his SMS', 'O1'), ('farmer', 'String', 1, 'Farmer, by his phone: 2547XXXXXXXX', '254700000001'), ('kes', 'Integer', 1, 'Whole shillings', 100), ('paymentService', 'String', 1, 'mpesa, airtelmoney or tkash', 'mpesa'), ('receipt', 'String', 1, 'Receipt of the payment service', 'QX1'), ('partPayment', 'Boolean', 0, 'true when more will follow', False), ('notifyFarmer', 'Boolean', 0, 'Whether we send him an SMS, true by default', True)],
 [('state', 'String', 1, 'PAID, PARTLY_PAID or REFUSED', 'PAID'), ('openAmount', 'Integer', 0, 'What is left to pay', 0), ('refusal', 'String', 0, 'Reason of REFUSED', ''), ('booking', 'String', 0, 'Our booking number', '')], {'state': 'PAID', 'openAmount': 0, 'booking': 'BK1'}, {'state': 'REFUSED', 'refusal': 'Order was paid already'}, style='examples'),
 {'order': ACC, 'farmer': '254733111222', 'kes': 25000, 'paymentService': 'airtelmoney', 'receipt': REF, 'partPayment': either(False, ASK), 'notifyFarmer': True},
 [({'state': 'PAID', 'openAmount': 0, 'booking': 'BK9'}, {'status': 'SUCCESS', 'partnerReference': 'BK9'}), ({'state': 'REFUSED', 'refusal': 'Late'}, {'status': 'FAILED', 'message': 'Late'})], country='KE')

case('M07-table-only', 'ProcessTxn', '''# Umoja Burial Society

## Pay Subscription

Pays the monthly subscription of a member.

Endpoint: https://uat.umoja.example/api/subscription
Method: POST

Request

| Name | Data type | Mandatory | Notes |
|---|---|---|---|
| membership | varchar(15) | M | Membership card number |
| months | int | O | How many months are paid, 1 if omitted |
| amount | decimal(10,2) | M | |
| currency | char(3) | M | ISO 4217 |
| msisdn | varchar(15) | M | In international format without + |
| externalReference | varchar(64) | M | |
| paymentDateTime | varchar(25) | M | ISO 8601 with time zone |

Response

| Name | Data type | Mandatory | Notes |
|---|---|---|---|
| success | boolean | M | |
| errorMessage | varchar(255) | O | Present if success is false |
| receiptNumber | varchar(20) | O | |
''', {'membership': ACC, 'amount': either(25000, '25000'), 'currency': 'UGX', 'msisdn': FULL, 'externalReference': REF, 'paymentDateTime': either('2026-12-27T09:15:30.000Z', '2026-12-27T09:15:30Z', '2026-12-27T09:15:30+00:00')},
 [({'success': True, 'receiptNumber': 'U9'}, {'status': 'SUCCESS', 'partnerReference': 'U9'}), ({'success': False, 'errorMessage': 'Not a member'}, {'status': 'FAILED', 'message': 'Not a member'})], country='UG')

case('M08-open-wallet', 'CreateAccount', document('Hifadhi Pension', 'Join', 'A mobile money customer joins the pension fund.', 'https://uat.hifadhi.example/join',
 [('person.names', 'String', 1, 'First name and surname', 'Jane Doe'), ('person.cell', 'String', 1, '256 and nine digits', '256700000001'), ('person.born', 'String', 1, 'yyyy-MM-dd', '1990-01-01'), ('person.sex', 'String', 1, 'F or M', 'F'), ('plan', 'String', 1, 'BASIC or PLUS', 'BASIC'), ('joinedThrough', 'String', 1, 'AIRTEL for Airtel Money', 'AIRTEL'), ('joinRef', 'String', 1, 'Unique', 'j1')],
 [('joined', 'Boolean', 1, '', True), ('pensionNo', 'String', 0, 'His number in the fund', ''), ('whyNot', 'String', 0, '', '')], {'joined': True, 'pensionNo': 'HP1'}, {'joined': False, 'whyNot': 'Under age'}),
 {'person.names': 'Grace Atim', 'person.cell': FULL, 'person.born': asked('(?i)born|birth'), 'person.sex': asked('(?i)sex|gender'), 'plan': asked('(?i)plan'), 'joinedThrough': 'AIRTEL', 'joinRef': either('AT26X0099', 'EXT-552')},
 [({'joined': True, 'pensionNo': 'HP9'}, {'status': 'SUCCESS', 'accountNumber': 'HP9'}), ({'joined': False, 'whyNot': 'Twice'}, {'status': 'FAILED', 'message': 'Twice'})])

case('M09-trace', 'TxnStatus', document('Shamba Inputs', 'Order Payment Status', 'Says if a payment for an order arrived.', 'https://uat.shamba.example/payments/status',
 [('receipt', 'String', 1, 'Receipt that was sent with the payment', 'QX1')],
 [('arrived', 'Boolean', 1, '', True), ('arrivedAt', 'String', 0, '', ''), ('booking', 'String', 0, 'Our booking number', ''), ('comment', 'String', 0, '', '')], {'arrived': True, 'arrivedAt': '2023-01-15T10:20:30Z', 'booking': 'BK1', 'comment': 'Booked'}, {'arrived': False, 'comment': 'Nothing with this receipt'}),
 {'receipt': 'AT26X0099'},
 [({'arrived': True, 'arrivedAt': 'x', 'booking': 'BK7', 'comment': 'Yes'}, {'status': 'SUCCESS', 'transactionStatus': either('COMPLETED', 'SUCCESS'), 'partnerReference': 'BK7', 'message': 'Yes'}), ({'arrived': False, 'comment': 'No'}, {'status': 'FAILED', 'message': 'No'})])

case('M10-portuguese-pay', 'ProcessTxn', document('Energia do Sul', 'Compra de Energia', 'Vende energia pré-paga ao cliente.', 'https://uat.energiasul.example/compra',
 [('nrContador', 'Texto', 1, 'Número do contador (11 dígitos)', '01234567890'), ('valor', 'Decimal', 1, 'Valor pago pelo cliente', 100.0), ('moeda', 'Texto', 1, '', 'MZN'), ('telemovel', 'Texto', 1, 'Telemóvel do cliente, sem indicativo', '840000001'), ('refTransaccao', 'Texto', 1, 'Referência da transacção no operador', 'r1'), ('dataHora', 'Texto', 1, 'dd-MM-yyyy HH:mm:ss', '15-01-2023 10:20:30'), ('operador', 'Texto', 1, 'MPESA, EMOLA ou AIRTEL', 'MPESA')],
 [('resultado', 'Texto', 1, 'OK ou ERRO', 'OK'), ('codigoRecarga', 'Texto', 0, 'Código de 20 dígitos para o contador', ''), ('kwh', 'Decimal', 0, 'Energia comprada', 0), ('erro', 'Texto', 0, 'Descrição do erro', ''), ('nrRecibo', 'Texto', 0, 'Número do recibo', '')], {'resultado': 'OK', 'codigoRecarga': '12345678901234567890', 'kwh': 10.5, 'nrRecibo': 'RC1'}, {'resultado': 'ERRO', 'erro': 'Contador inexistente'}, words={'request': 'Pedido', 'response': 'Resposta', 'failed': 'Resposta de erro', 'field': 'Campo', 'type': 'Tipo', 'needed': 'Obrigatório', 'about': 'Descrição', 'yes': 'Sim', 'no': 'Não', 'fields': 'Parâmetros do pedido', 'back': 'Parâmetros da resposta'}),
 {'nrContador': ACC, 'valor': 25000, 'moeda': 'MZN', 'telemovel': '733111222', 'refTransaccao': REF, 'dataHora': '27-12-2026 09:15:30', 'operador': 'AIRTEL'},
 [({'resultado': 'OK', 'codigoRecarga': '99998888777766665555', 'kwh': 1, 'nrRecibo': 'RC9'}, {'status': 'SUCCESS', 'token': '99998888777766665555', 'partnerReference': 'RC9'}), ({'resultado': 'ERRO', 'erro': 'Bloqueado'}, {'status': 'FAILED', 'message': 'Bloqueado'})], country='MZ')


case('N01-insurance', 'ProcessTxn', document('Tumaini Assurance', 'Premium Collection', 'Books a premium that a policyholder has paid with his phone.', 'https://uat.tumaini.example/premiums',
 [('premium.policyNumber', 'String', 1, 'Policy the premium is for', 'TA-77-1'), ('premium.paidAmount', 'Number', 1, 'Whole shillings', 15000), ('premium.paidOn', 'Date', 1, 'DD/MM/YYYY', '15/01/2023'), ('premium.collector', 'String', 1, 'Always MNO', 'MNO'), ('premium.collectorReceipt', 'String', 1, 'Receipt of the collector', 'R1'), ('payerMobile', 'String', 1, 'MSISDN of the person who paid, e.g. 256700000001', '256700000001'), ('remark', 'String', 0, 'Free text, up to 50 characters', 'Premium January')],
 [('booked', 'Boolean', 1, '', True), ('bookingNumber', 'String', 0, '', ''), ('coverUntil', 'Date', 0, 'Cover is valid until', ''), ('problem', 'String', 0, '', '')], {'booked': True, 'bookingNumber': 'B1', 'coverUntil': '28/02/2023'}, {'booked': False, 'problem': 'Policy lapsed'}),
 {'premium.policyNumber': ACC, 'premium.paidAmount': 25000, 'premium.paidOn': '27/12/2026', 'premium.collector': 'MNO', 'premium.collectorReceipt': REF, 'payerMobile': FULL, 'remark': NOTE},
 [({'booked': True, 'bookingNumber': 'B9', 'coverUntil': 'x'}, {'status': 'SUCCESS', 'partnerReference': 'B9'}), ({'booked': False, 'problem': 'Gone'}, {'status': 'FAILED', 'message': 'Gone'})])
case('N02-tax', 'LookupDetails', document('Revenue Office', 'Get Assessment', 'Returns the assessment behind a payment registration number (PRN).', 'https://uat.revenue.example/assessment',
 [('prn', 'String', 1, 'Payment registration number', '2230000012345'), ('requestTime', 'String', 1, 'yyyyMMddHHmmss', '20230115102030'), ('bankCode', 'String', 1, 'Code of your institution, issued by the Revenue Office', 'AML')],
 [('header.code', 'String', 1, 'E000 for success, everything else is an error', 'E000'), ('header.text', 'String', 1, '', 'OK'), ('assessment.taxpayer', 'String', 0, 'Name of the taxpayer', ''), ('assessment.tin', 'String', 0, '', ''), ('assessment.payable', 'Decimal', 0, 'Amount to be paid', 0), ('assessment.expires', 'String', 0, '', '')], {'header': {'code': 'E000', 'text': 'OK'}, 'assessment': {'taxpayer': 'ABC Ltd', 'tin': '1000', 'payable': 500000, 'expires': '2023-02-01'}}, {'header': {'code': 'E012', 'text': 'PRN expired'}}),
 {'prn': '04411998877', 'bankCode': ASK},
 [({'header': {'code': 'E000', 'text': 'Fine'}, 'assessment': {'taxpayer': 'Zed Ltd', 'tin': '2', 'payable': 70, 'expires': 'x'}}, {'status': 'SUCCESS', 'customer.name': 'Zed Ltd', 'amountDue': 70, 'message': 'Fine'}), ({'header': {'code': 'E099', 'text': 'Down'}}, {'status': 'FAILED', 'message': 'Down'})])
case('N03-prose-only', 'ProcessTxn', '''# Mlimani Water Users Association

## Paying for water

When a member has paid, call `https://uat.mlimani.example/api/receive` with POST. We need the member number (`mem`), the amount in Uganda shillings (`amt`), the phone that paid (`ph`, with 256 in front), and your own transaction ID (`tid`), which must never repeat. In `t` you put the time of the payment as seconds since 1970.

Example of what we expect:

```
{"mem": "0441", "amt": 5000, "ph": "256700000001", "tid": "AB12", "t": 1673778030}
```

We answer with `ok` set to 1 and our receipt in `rcpt`:

```
{"ok": 1, "rcpt": "MW-1"}
```

If something is wrong, `ok` is 0 and `why` tells you the reason:

```
{"ok": 0, "why": "No such member"}
```
''', {'mem': ACC, 'amt': 25000, 'ph': FULL, 'tid': REF, 't': either(S, str(S))},
 [({'ok': 1, 'rcpt': 'MW-9'}, {'status': 'SUCCESS', 'partnerReference': 'MW-9'}), ({'ok': 0, 'why': 'Closed'}, {'status': 'FAILED', 'message': 'Closed'})])
case('N04-betting', 'ProcessTxn', document('Simba Bet', 'Deposit Notification', 'We are told that a player has put money on his betting account.', 'https://uat.simbabet.example/deposit',
 [('playerPhone', 'string', 1, 'Player is known by his phone number, 256 format', '256700000001'), ('stakeAccount', 'string', 1, 'Betting account number that the player typed', '9001'), ('value', 'string', 1, 'Amount with two decimals', '1000.00'), ('ccy', 'string', 1, 'ISO 4217', 'UGX'), ('extRef', 'string', 1, 'Unique per deposit', 'e1'), ('network', 'string', 1, 'mtn | airtel', 'mtn'), ('stamp', 'string', 1, 'ISO 8601 with Z', '2023-01-15T10:20:30Z')],
 [('result', 'string', 1, 'ACCEPTED, DUPLICATE or REJECTED', 'ACCEPTED'), ('depositId', 'string', 0, '', ''), ('info', 'string', 0, '', '')], {'result': 'ACCEPTED', 'depositId': 'D1', 'info': 'Deposit booked'}, {'result': 'REJECTED', 'info': 'Player unknown'}, style='examples'),
 {'playerPhone': FULL, 'stakeAccount': ACC, 'value': '25000.00', 'ccy': 'UGX', 'extRef': REF, 'network': 'airtel', 'stamp': '2026-12-27T09:15:30Z'},
 [({'result': 'ACCEPTED', 'depositId': 'D9', 'info': 'ok'}, {'status': 'SUCCESS', 'partnerReference': 'D9', 'message': 'ok'}), ({'result': 'REJECTED', 'info': 'No'}, {'status': 'FAILED', 'message': 'No'})])
case('N05-soap-pay', 'ProcessTxn', '''# Kivuko Ferry SOAP Interface

## Operation PayTicket

Endpoint: https://uat.kivuko.example/services/Ticketing.asmx
Method: POST, Content-Type text/xml

Pays a reserved ferry ticket.

| Element | Occurs | Meaning |
|---|---|---|
| ReservationNo | 1..1 | Number of the reservation |
| Fare | 1..1 | What the passenger paid |
| PassengerTel | 1..1 | Phone of the passenger, e.g. +256700000001 |
| PaidAt | 1..1 | xs:dateTime |
| OperatorTxn | 1..1 | Transaction number at the mobile operator |
| OperatorName | 1..1 | AIRTEL or MTN |

```
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:k="http://kivuko.example/ticketing">
  <soapenv:Header/>
  <soapenv:Body>
    <k:PayTicket>
      <k:ReservationNo>KF-1</k:ReservationNo>
      <k:Fare>12000</k:Fare>
      <k:PassengerTel>+256700000001</k:PassengerTel>
      <k:PaidAt>2023-01-15T10:20:30</k:PaidAt>
      <k:OperatorTxn>OP1</k:OperatorTxn>
      <k:OperatorName>MTN</k:OperatorName>
    </k:PayTicket>
  </soapenv:Body>
</soapenv:Envelope>
```

Response:

```
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:k="http://kivuko.example/ticketing">
  <soapenv:Body>
    <k:PayTicketResponse>
      <k:ReturnCode>0</k:ReturnCode>
      <k:ReturnText>Ticket issued</k:ReturnText>
      <k:TicketNo>T-1</k:TicketNo>
    </k:PayTicketResponse>
  </soapenv:Body>
</soapenv:Envelope>
```

ReturnCode 0 means the ticket was issued. 1 = reservation not found, 2 = reservation expired, 9 = technical error.
''', {'Body.PayTicket.ReservationNo': ACC, 'Body.PayTicket.Fare': either('25000', '25000.00'), 'Body.PayTicket.PassengerTel': '+256733111222', 'Body.PayTicket.PaidAt': '2026-12-27T09:15:30', 'Body.PayTicket.OperatorTxn': REF, 'Body.PayTicket.OperatorName': 'AIRTEL'},
 [('<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:k="http://kivuko.example/ticketing"><soapenv:Body><k:PayTicketResponse><k:ReturnCode>0</k:ReturnCode><k:ReturnText>Go</k:ReturnText><k:TicketNo>T-9</k:TicketNo></k:PayTicketResponse></soapenv:Body></soapenv:Envelope>', {'status': 'SUCCESS', 'message': 'Go', 'partnerReference': 'T-9'}),
  ('<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:k="http://kivuko.example/ticketing"><soapenv:Body><k:PayTicketResponse><k:ReturnCode>2</k:ReturnCode><k:ReturnText>Late</k:ReturnText></k:PayTicketResponse></soapenv:Body></soapenv:Envelope>', {'status': 'FAILED', 'message': 'Late'})])
case('N06-french-lookup', 'LookupDetails', document('Eau du Fleuve', 'Consultation Facture', 'Donne le nom de l’abonné et le montant à payer.', 'https://uat.eaufleuve.example/facture',
 [('refAbonne', 'Chaîne', 1, 'Référence de l’abonné figurant sur la facture', 'AB1'), ('canal', 'Chaîne', 1, 'Toujours MOBILE', 'MOBILE'), ('idRequete', 'Chaîne', 1, 'Identifiant unique de la requête (UUID)', '7c9e6679-7425-40de-944b-e07fc1f90ae7')],
 [('codeRetour', 'Chaîne', 1, '000 = succès, 101 = abonné inconnu, 999 = erreur interne', '000'), ('libelle', 'Chaîne', 1, '', 'Succès'), ('nomAbonne', 'Chaîne', 0, '', ''), ('montantDu', 'Nombre', 0, 'Reste à payer', 0), ('dateLimite', 'Date', 0, '', '')], {'codeRetour': '000', 'libelle': 'Succès', 'nomAbonne': 'Diallo Awa', 'montantDu': 12500, 'dateLimite': '31/01/2023'}, {'codeRetour': '101', 'libelle': 'Abonné inconnu'}, words={'request': 'Requête', 'response': 'Réponse', 'failed': 'Réponse en erreur', 'field': 'Champ', 'type': 'Type', 'needed': 'Obligatoire', 'about': 'Description', 'yes': 'Oui', 'no': 'Non', 'fields': 'Paramètres de la requête', 'back': 'Paramètres de la réponse'}),
 {'refAbonne': '04411998877', 'canal': 'MOBILE'},
 [({'codeRetour': '000', 'libelle': 'Bon', 'nomAbonne': 'Ba Ali', 'montantDu': 9, 'dateLimite': 'x'}, {'status': 'SUCCESS', 'customer.name': 'Ba Ali', 'amountDue': 9, 'message': 'Bon'}), ({'codeRetour': '999', 'libelle': 'Panne'}, {'status': 'FAILED', 'message': 'Panne'})])
case('N07-attributes', 'ProcessTxn', '''# PayHub XML gateway

## purchase

Buys airtime or bundles for a subscriber. POST https://uat.payhub.example/xml

| Attribute or element | M/O | Description |
|---|---|---|
| request/@id | M | Request number of the sender, unique |
| request/@time | M | yyyy-MM-ddTHH:mm:ssZ |
| subscriber/@msisdn | M | Number that gets the airtime, 256XXXXXXXXX |
| amount | M | Face value |
| amount/@currency | M | UGX |
| product | M | AIRTIME or BUNDLE |

```
<request id="1" time="2023-01-15T10:20:30Z">
  <subscriber msisdn="256700000001"/>
  <amount currency="UGX">500</amount>
  <product>AIRTIME</product>
</request>
```

Answer:

```
<response id="1" result="0" text="Done"><voucher>V1</voucher></response>
```

When it did not work:

```
<response id="1" result="17" text="Number not active"/>
```
''', {'request.@id': REF, 'request.@time': '2026-12-27T09:15:30Z', 'subscriber.@msisdn': either(ACC, FULL, ASK), 'amount': either('25000', '25000.00'), 'amount.@currency': 'UGX', 'product': either(ASK, Add('(?i)product'))},
 [('<response id="5" result="0" text="Fine"><voucher>V9</voucher></response>', {'status': 'SUCCESS', 'message': 'Fine'}), ('<response id="5" result="4" text="Off"/>', {'status': 'FAILED', 'message': 'Off'})])
case('N08-status-list-of-words', 'TxnStatus', document('Tumaini Assurance', 'Premium Status', 'Tells whether a premium was booked.', 'https://uat.tumaini.example/premiums/status',
 [('collectorReceipt', 'String', 1, 'Receipt number that was sent with the premium', 'R1')],
 [('state', 'String', 1, 'BOOKED = premium is on the policy, WAITING = will be booked tonight, REFUSED = was sent back, UNKNOWN = never arrived', 'BOOKED'), ('bookingNumber', 'String', 0, '', ''), ('note', 'String', 0, '', '')], {'state': 'BOOKED', 'bookingNumber': 'B1', 'note': 'On policy'}, {'state': 'UNKNOWN', 'note': 'No such receipt'}),
 {'collectorReceipt': 'AT26X0099'},
 [({'state': 'BOOKED', 'bookingNumber': 'B7', 'note': 'y'}, {'status': 'SUCCESS', 'transactionStatus': either('COMPLETED', 'SUCCESS'), 'partnerReference': 'B7', 'message': 'y'}), ({'state': 'REFUSED', 'note': 'n'}, {'status': either('FAILED', 'SUCCESS'), 'transactionStatus': 'FAILED', 'message': 'n'})])
case('N09-create-fund', 'CreateAccount', document('Akiba Fund', 'New Saver', 'Registers a new saver for our fund.', 'https://uat.akiba.example/savers',
 [('saver.first', 'String', 1, 'Given name', 'Jane'), ('saver.last', 'String', 1, 'Family name', 'Doe'), ('saver.phone', 'String', 1, 'International without +', '256700000001'), ('saver.idCard', 'String', 1, 'National identity card number', 'CM1'), ('source', 'String', 1, 'Fixed: AIRTELMONEY', 'AIRTELMONEY'), ('messageId', 'String', 1, 'Unique', 'm1')],
 [('status', 'Integer', 1, '201 when the saver was created, 409 when he exists already, 400 for wrong data', 201), ('saverId', 'String', 0, 'Number to save to', ''), ('detail', 'String', 0, '', '')], {'status': 201, 'saverId': 'AK1', 'detail': 'Created'}, {'status': 409, 'detail': 'Exists'}),
 {'saver.first': 'Grace', 'saver.last': 'Atim', 'saver.phone': FULL, 'saver.idCard': asked('(?i)id|card|national'), 'source': 'AIRTELMONEY', 'messageId': either('AT26X0099', 'EXT-552')},
 [({'status': 201, 'saverId': 'AK9', 'detail': 'Yes'}, {'status': 'SUCCESS', 'accountNumber': 'AK9', 'message': 'Yes'}), ({'status': 400, 'detail': 'Bad'}, {'status': 'FAILED', 'message': 'Bad'})])
case('N10-account-state', 'AccountStatus', document('Akiba Fund', 'Saver State', 'Tells whether the account of a saver is active, blocked or closed.', 'https://uat.akiba.example/savers/state',
 [('saverId', 'String', 1, 'Number of the saver', 'AK1'), ('messageId', 'String', 1, 'Unique', 'm1')],
 [('status', 'Integer', 1, '200 OK, 404 no such saver', 200), ('saverState', 'String', 0, 'ACTIVE, BLOCKED, CLOSED', ''), ('detail', 'String', 0, '', '')], {'status': 200, 'saverState': 'ACTIVE', 'detail': 'Found'}, {'status': 404, 'detail': 'No such saver'}),
 {'saverId': '04411998877', 'messageId': 'AT26X0099'},
 [({'status': 200, 'saverState': 'BLOCKED', 'detail': 'F'}, {'status': 'SUCCESS', 'accountStatus': 'BLOCKED', 'message': 'F'}), ({'status': 404, 'detail': 'G'}, {'status': 'FAILED', 'message': 'G'})])
case('N11-hospital-nested-lists', 'ProcessTxn', document('Afya Hospitals', 'Settle Invoice', 'Settles one or more invoices of a patient.', 'https://uat.afya.example/settlements',
 [('settlement.patient', 'String', 1, 'Patient number', 'P1'), ('settlement.invoices.0.number', 'String', 1, 'Invoice number', 'I1'), ('settlement.invoices.0.amount', 'Decimal', 1, 'Part of the payment for this invoice', 700.5), ('settlement.total', 'Decimal', 1, 'Sum', 700.5), ('settlement.payment.kind', 'String', 1, 'CASH, CARD or MOBILE', 'CASH'), ('settlement.payment.msisdn', 'String', 1, 'For MOBILE only, 256XXXXXXXXX', '256700000001'), ('settlement.payment.externalId', 'String', 1, 'ID at the operator', 'x1')],
 [('outcome.success', 'Boolean', 1, '', True), ('outcome.receipt', 'String', 0, '', ''), ('outcome.errors.0.code', 'String', 0, '', ''), ('outcome.errors.0.message', 'String', 0, '', '')], {'outcome': {'success': True, 'receipt': 'AR1', 'errors': []}}, {'outcome': {'success': False, 'errors': [{'code': 'E1', 'message': 'Invoice paid already'}]}}),
 {'settlement.patient': ACC, 'settlement.invoices.0.number': asked('(?i)invoice|number'), 'settlement.invoices.0.amount': 25000, 'settlement.total': 25000, 'settlement.payment.kind': 'MOBILE', 'settlement.payment.msisdn': FULL, 'settlement.payment.externalId': REF},
 [({'outcome': {'success': True, 'receipt': 'AR9', 'errors': []}}, {'status': 'SUCCESS', 'partnerReference': 'AR9'}), ({'outcome': {'success': False, 'errors': [{'code': 'E2', 'message': 'No'}]}}, {'status': 'FAILED', 'message': 'No'})])
case('N12-cents', 'ProcessTxn', document('Nguvu Solar', 'Token Purchase', 'Buys days of light for a solar kit.', 'https://uat.nguvu.example/tokens',
 [('kit_serial', 'string', 1, 'Serial number printed on the kit', 'NS1'), ('amount_cents', 'integer', 1, 'Amount in cents', 100000), ('currency_code', 'string', 1, 'Three letters', 'UGX'), ('buyer', 'string', 1, 'Phone number of the buyer in E.164 format', '+256700000001'), ('idempotency_key', 'string', 1, 'Repeat the same key when you repeat the request', 'k1'), ('paid_at_ms', 'integer', 1, 'Epoch milliseconds', 1673778030000), ('sandbox', 'boolean', 0, 'true on the test system', True)],
 [('token', 'string', 0, 'Digits to type into the kit', ''), ('days', 'integer', 0, '', 0), ('purchase_id', 'string', 0, '', ''), ('error_code', 'string', 0, '', ''), ('error_text', 'string', 0, '', '')], {'token': '123 456 789', 'days': 7, 'purchase_id': 'p1'}, {'error_code': 'KIT_UNKNOWN', 'error_text': 'We do not know this kit'}, style='bullets'),
 {'kit_serial': ACC, 'amount_cents': 2500000, 'currency_code': 'UGX', 'buyer': '+256733111222', 'idempotency_key': REF, 'paid_at_ms': MS, 'sandbox': asked('(?i)sandbox', True)},
 [({'token': '9 9 9', 'days': 3, 'purchase_id': 'p9'}, {'status': 'SUCCESS', 'token': '9 9 9', 'partnerReference': 'p9'}), ({'error_code': 'X', 'error_text': 'Off'}, {'status': 'FAILED', 'message': 'Off', 'code': 'X'})])
