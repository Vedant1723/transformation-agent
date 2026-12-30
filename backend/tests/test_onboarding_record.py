"""A contract in our documentation standard, and the onboarding record that is made from it. The partner and everything about it is invented."""
import base64
import copy
import json

import pytest

from app.biller_ai import onboarding
from app.freemarker.explain import Story
from app.main import CONTEXT_PATH
from test_generation_acceptance import client  # noqa: F401 - the fixture

API = CONTEXT_PATH + '/api/v2/'
CONTRACT = '''# Juniper Pay Add Money

| Item | Specification |
|---|---|
| Partner name | Juniper Pay |
| Retry count | 6 attempts |

| Layer | Component | Role |
|---|---|---|
| Channels | Wallet Selfcare App, Retailer USSD, Kiosk | Where it starts |
| Egress | Gateway | Calls the partner |

## Control Room Biller Configurations

| Configuration Parameter | Value | Description |
|---|---|---|
| Biller Name | Juniper Pay | Shown to the customer |
| Biller Code | juniper-pay | Its code |
| Category | %s | Category |
| Provisioning Mode | ASYNC | The result comes later |
| Transaction Direction | PULL | From the bank |
| Payment Modes | Airtel Money, Bank USSD | Ways to pay |
| Integration Type | Archway | Gateway |
| Default Currency | KES | Currency |
| Order detail mapping | orderDetails.bankCode, orderDetails.branchCode | Mapping |

## Environment

| Item | UAT | PROD |
|---|---|---|
| Base domain | https://test.juniper.example | https://api.juniper.example |
| Merchant ID | 7001JNP000009 | 7001JNP000001 |
| Authentication | %s | %s |

## API Inventory

| API Name | Method and Path | Purpose |
|---|---|---|
| login | POST /gw/login | obtain a token for the other APIs |
| getbanks | GET /gw/banks | fetch supported banks |
| makeref | POST /gw/reference | create the payment reference |
| askstatus | POST /gw/status | poll for the final transaction state |
| refund | POST /gw/refund | reverse the partner leg |
| payhook | POST /gw/callback | tell us the result |
| rates | POST /gw/rates | publish the colours of the season |

login

Purpose: obtain a token for the other APIs.

Method: POST

Path: /gw/login

Request Schema

{"Username": "string", "Password": "string"}

Response Schema

{"token": "abc", "expires": 3600}

getbanks

Purpose: fetch supported banks and bank codes for channel selection.

Method: GET

Path: /gw/banks

Response Schema

[{"bankName": "Acacia Bank", "bankCode": "058"}, {"bankName": "Baobab Bank", "bankCode": "033"}]

makeref

Purpose: create the reference code that the customer dials.

Method: POST

Path: /gw/reference

formFieldMapping

| Field | Mapped To | Type | Rule |
|---|---|---|---|
| bankCode | orderDetails.bankCode | STRING | Mandatory, selected from supported banks list |
| amount | payer.txnAmount.total | BIGDECIMAL | Mandatory, minimum 100, maximum 150000 |

Request Schema

{"merchantId": "string", "transactionId": "string", "amount": 1000.00, "bankCode": "string", "msisdn": "string"}

Response Schema

{"responseCode": "00", "responseMessage": "Successful", "referenceCode": "1424", "transactionId": "TXN_9"}

Usecase Scenarios

| Usecase | Request Body | Response Body | Outcome |
|---|---|---|---|
| Success reference creation | {"merchantId":"7001JNP000009","transactionId":"TXN_9","amount":1000.00,"bankCode":"058","msisdn":"0711000222"} | {"responseCode":"00","responseMessage":"Successful","referenceCode":"1424","transactionId":"TXN_9"} | Mark transaction queued and enqueue for status polling |
| Invalid bank code | {"merchantId":"7001JNP000009","amount":1000.00,"bankCode":"999"} | {"responseCode":"25","responseMessage":"Bank not supported"} | Fail immediately and return an error |
| Invalid amount | {"merchantId":"7001JNP000009","amount":0,"bankCode":"058"} | {"responseCode":"13","responseMessage":"Invalid amount"} | Reject transaction |

askstatus

Purpose: poll Juniper Pay for the final transaction state.

Method: POST

Path: /gw/status

Request Schema

{"merchantId": "string", "transactionId": "string", "referenceCode": "string"}

Response Schema

{"responseCode": "string", "transactionStatus": "SUCCESS | PENDING | FAILED | EXPIRED", "partnerTxnId": "string"}

Usecase Scenarios

| Usecase | Request Body | Response Body | Resulting Action |
|---|---|---|---|
| Successful authorization | {"merchantId":"7001JNP000009","transactionId":"TXN_9","referenceCode":"1424"} | {"responseCode":"00","transactionStatus":"SUCCESS","partnerTxnId":"JP_8"} | Publish processed status |
| Pending user action | {"merchantId":"7001JNP000009","transactionId":"TXN_9","referenceCode":"1424"} | {"responseCode":"09","transactionStatus":"PENDING"} | Keep queued |
| User rejection | {"merchantId":"7001JNP000009","transactionId":"TXN_9","referenceCode":"1424"} | {"responseCode":"55","transactionStatus":"FAILED"} | Mark transaction failed |

refund

Purpose: reverse the partner leg if the wallet credit fails.

Method: POST

Path: /gw/refund

Request Schema

{"merchantId": "7001JNP000009", "originalTransactionId": "TXN_9", "originalReferenceCode": "1424", "refundAmount": 1000.00}

Response Schema

{"responseCode": "00", "refundId": "RF_1"}

payhook

Purpose: tell us the result of a payment.

Method: POST

Path: /gw/callback

Request Schema

{"referenceCode": "1424", "status": "SUCCESS"}

Response Schema

{"received": true}

rates

Purpose: publish the colours of the season.

Method: POST

Path: /gw/rates

Request Schema

{"season": "dry"}

Response Schema

{"colours": "red"}
'''


def read(client, category='banking', login='Bearer JWT from login', text=None):  # noqa: F811
    text = text or CONTRACT % (category, login, login)
    answer = client.post(API + 'transformations/documents', json={'filename': 'juniper.md', 'content': base64.b64encode(text.encode()).decode()})
    assert answer.status_code == 200, answer.text
    return answer.json()['data']


def record(client, document, status=200, **more):  # noqa: F811
    answer = client.post(API + 'biller-ai/onboarding', json={'opco': 'KE', 'document': document, **more}, headers={'x-auuid': 'b0123456'})
    assert answer.status_code == status, answer.text
    return answer.json()['data']


@pytest.fixture
def made(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv('ESB_ROUTE_PREFIX', '/gate/web')
    return record(client, read(client))


def api(made, name):
    return next(one for one in made['record']['apis'] if one['name'] == name)


def template(made, name):
    return api(made, name)['apiMappings'][0]['passthrough']['template']


def fields(made, name):
    return {one['parentHierarchy']: one for one in api(made, name)['formMapping']['form']['fields']}


def about(made, part):
    return {one['field']: one for one in made['report'][part]}


def reply(made, name, answer):
    story = Story(template(made, name)['responseTemplate'], json.dumps(answer), 'RESPONSE', 'JSON', 'JSON')
    assert story.result.fine, story.end()
    return json.loads(story.result.output)


def test_every_part_has_every_key_in_its_place(made):
    rules, whole = onboarding.rules(), made['record']
    assert list(whole) == list(rules['biller']) and list(whole['route']) == list(rules['route']) and list(whole['account'][0]) == list(rules['account'])
    assert list(whole['account'][0]['details']) == list(rules['accountDetails']) and list(whole['metadata']) == list(rules['metadata'])
    for one in whole['apis']:
        mapping = one['apiMappings'][0]
        assert list(mapping) == list(rules['mapping']) and list(mapping['passthrough']) == list(rules['passthrough']) and list(mapping['passthrough']['template']) == list(rules['template'])
        for field in one.get('formMapping', {}).get('form', {}).get('fields', []):
            assert list(field) == list(rules['formField'])


def test_the_contract_counts_and_the_rest_is_what_every_biller_has(made):
    whole = made['record']
    assert (whole['name'], whole['code'], whole['routeId'], whole['partnerForm'], whole['categoryCode']) == ('Juniper Pay', 'juniper-pay', 'juniper-pay', 'juniper-pay', 'banking')
    assert (whole['txnDirection'], whole['provisioningMode'], whole['integrationType'], whole['channels']) == (['PULL'], 'ASYNC', 'ARCHWAY', ['selfcare', 'retailer'])
    assert (whole['status'], whole['circuitState'], whole['retryConfigDetails']['maxRetries'], whole['merchantType'], whole['defaultCurrency'], whole['tenantId']) == ('DISABLED', 'CLOSED', 5, 'ONLINE', 'KES', 'KE')
    assert whole['customFlowSeqFlag'] is False and whole['customFlowSeq'] is None and whole['icon'] == [{}]
    said, usual = about(made, 'fromContract'), about(made, 'defaults')
    assert said['code']['said'] == 'Biller Code: juniper-pay' and 'merchantType' in usual and 'txnDirection' not in usual


def test_the_flow_is_the_lookup_and_the_payment(made):
    whole = made['record']
    assert whole['flows'] == ['LookupDetails', 'ProcessTxnPull', 'TxnStatusPull', 'ReverseTxn'] and whole['flowSeq'] == {'0': 'LookupDetails', '1': 'ProcessTxnPull'} and whole['fetchRequirement'] == 'MANDATORY'
    assert [one['apiMappings'][0]['url'] for one in whole['apis']] == ['/lookup-details', '/process-txn-pull', '/txn-status-pull', '/reverse-txn']
    assert whole['route']['predicates'][0]['args']['pattern'] == '/gate/web/juniper-pay/**' and whole['route']['uri'] == 'https://test.juniper.example'
    assert whole['route']['passthroughURLList'] == [one['apiMappings'][0]['passthrough'] for one in whole['apis']]


def test_what_is_missing_is_asked_for_and_never_made_up(made):
    missing, confirm = about(made, 'missing'), about(made, 'confirm')
    assert set(missing) == {'msisdn', 'nickName', 'api:rates'} and made['report']['complete'] is False
    assert made['record']['msisdn'] is None and made['record']['account'][0]['details']['nickName'] is None
    assert 'Bearer JWT' in about(made, 'later')['route.filters.AuthenticationFilter']['why'] and [one['name'] for one in made['record']['route']['filters']] == ['RewritePath', 'CircuitBreaker']
    assert 'Bank USSD' in confirm['paymentModes']['why'] and made['record']['paymentModes'] == ['AirtelMoney']
    assert 'Kiosk' in confirm['channels']['why'] and '6 attempts' in confirm['retryConfigDetails']['why'] and 'orderDetails.branchCode' in ' '.join(one['why'] for one in made['report']['confirm'])
    assert not {'flows', 'route.metadata', 'passthrough.serviceId'} & set(confirm) and 'payhook' in confirm['callbackConfigDetails']['why'] and confirm['Merchant ID']['value'] == '7001JNP000009' and 'apis.ReverseTxn' in confirm
    assert next(one for one in made['report']['derived'] if one['field'] == 'api:login')['value'] is None


def test_the_customer_chooses_from_the_list_of_the_lookup(made):
    assert 'formMapping' not in api(made, 'LookupDetails') and 'formMapping' not in api(made, 'TxnStatusPull')
    form = fields(made, 'ProcessTxnPull')
    bank, amount = form['orderDetails.bankCode'], form['payer.txnAmount.total']
    assert (bank['type'], bank['prevFlowName'], bank['prevResKey'], bank['prevResDisplayKey'], bank['prevResKeyHierarchy'], bank['label']) == ('array', 'LookupDetails', 'bankCode', 'bankName', 'additionalInfo.responseBody', 'Choose Bank')
    assert (amount['type'], amount['dataType'], amount['fieldMin'], amount['fieldMax'], amount['name'], amount['visible']) == ('number', 'BIGDECIMAL', 100, 150000, 'amount', True)
    assert set(form) == {'orderDetails.bankCode', 'payer.txnAmount.total'}


def test_a_list_without_an_object_is_read_and_an_empty_one_is_no_success(made):
    passthrough = api(made, 'LookupDetails')['apiMappings'][0]['passthrough']
    assert passthrough['config']['accessRequestParams'] is True and passthrough['transformURL'] is True and passthrough['method'] == 'POST' and passthrough['template']['httpMethod'] == 'GET'
    good, none = reply(made, 'LookupDetails', {'responseBody': [{'bankName': 'A', 'bankCode': '1'}]}), reply(made, 'LookupDetails', {'responseBody': []})
    assert good['st'] is True and good['msg'] == 'Success' and good['additionalInfo']['responseBody'] == [{'bankName': 'A', 'bankCode': '1'}]
    assert (none['st'], none['msgid'], none['additionalInfo']['responseBody']) == (False, '400', [])


def test_a_payment_that_was_only_taken_on_is_queued(made):
    said = {code: reply(made, 'ProcessTxnPull', {'responseCode': code, 'responseMessage': 'x', 'referenceCode': '9'}) for code in ('00', '25', '13', '77')}
    assert {code: (one['st'], one['txnRes']['processingStatus']) for code, one in said.items()} == {'00': (True, 'QUEUED'), '25': (False, 'REJECTED'), '13': (False, 'REJECTED'), '77': (False, 'QUEUED')}
    states = {word: reply(made, 'TxnStatusPull', {'responseCode': code, 'transactionStatus': word})['txnRes']['processingStatus'] for word, code in (('SUCCESS', '00'), ('PENDING', '09'), ('FAILED', '55'))}
    assert states == {'SUCCESS': 'PROCESSED', 'PENDING': 'QUEUED', 'FAILED': 'REJECTED'}


def test_the_number_of_the_partner_is_not_our_own(made):
    for name, theirs in (('TxnStatusPull', 'referenceCode'), ('ReverseTxn', 'originalReferenceCode')):
        text = template(made, name)['requestTemplate']
        assert f'"{theirs}": "${{(body.request.{theirs}?json_string)!}}"' in text and '"merchantId": "7001JNP000009"' in text
        assert f'apis.{name}.request.{theirs}' in about(made, 'confirm')


def test_a_reversal_answers_like_a_payment(made):
    said = reply(made, 'ReverseTxn', {'responseCode': '00', 'refundId': 'RF_1'})
    assert list(said) == ['st', 'msgid', 'msg', 'txnRes'] and set(said['txnRes']) == {'partnerResponse', 'authCode', 'processingStatus'}
    assert said['txnRes']['partnerResponse'] == {'responseCode': '00', 'refundId': 'RF_1'} and not any('plain structure' in one['why'] for one in made['report']['confirm'])


def test_money_that_goes_both_ways_is_asked_about(client):  # noqa: F811
    text = (CONTRACT % ('banking', 'None', 'None')).replace('| PULL |', '| PUSH, PULL |')
    done = record(client, read(client, text=text))
    assert done['record']['txnDirection'] == ['PUSH', 'PULL'] and 'ProcessTxn' in done['record']['flows'] and 'ProcessTxnPull' in about(done, 'confirm')['flows']['why']


def test_without_a_lookup_nothing_is_fetched(client):  # noqa: F811
    whole = record(client, read(client, text=BILL[:BILL.index('## Get bill')] + BILL[BILL.index('## Pay bill'):]))['record']
    assert whole['fetchRequirement'] == 'UNSUPPORTED' and whole['flowSeq'] == {'0': 'ProcessTxn'}


def test_a_person_can_answer_what_was_asked(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv('ESB_ROUTE_PREFIX', '/gate/web')
    document = read(client, 'banking / savings', 'None')
    asked = about(record(client, document), 'missing')
    assert asked['categoryCode']['suggestion'] == ['banking', 'savings'] and 'route.filters.AuthenticationFilter' not in asked
    done = record(client, document, answers={'msisdn': '100200300', 'nickName': '555', 'categoryCode': 'savings', 'api:refund': None, 'api:rates': 'GetLimits', 'sortOrder': 7})
    assert done['report']['complete'] and done['record']['flows'] == ['LookupDetails', 'ProcessTxnPull', 'TxnStatusPull', 'GetLimits']
    assert (done['record']['categoryCode'], done['record']['sortOrder'], done['record']['account'][0]['details']['msisdn']) == ('savings', 7, '100200300')
    assert 'colour' not in record(client, document, 422, answers={'colour': 'red'})['detail'].replace('colour in', '')
    record(client, document, 422, answers={'api:rates': 'ProcessTxnPull', 'api:makeref': 'ProcessTxnPull'})
    assert record(client, document, answers={'api:rates': 'ProcessTxnPull'})['record']['flows'][1:3] == ['ProcessTxnPull', 'ProcessTxnPull1']


def test_a_user_and_a_password_are_asked_for_and_never_copied(client):  # noqa: F811
    done = record(client, read(client, login='Basic authentication, user shop and password demo-word-1'))
    basic = next(one for one in done['record']['route']['filters'] if one['name'] == 'AuthenticationFilter')['args']
    assert (basic['username'], basic['password'], basic['authenticationType']) == (None, None, 'BASIC_AUTH') and 'demo-word-1' not in json.dumps(done)


def test_backbone_has_no_pass_through(client):  # noqa: F811
    done = record(client, read(client, text=(CONTRACT % ('banking', 'None', 'None')).replace('| Archway |', '| BACKBONE |')))
    mapping = done['record']['apis'][1]['apiMappings'][0]
    assert (mapping['integrationType'], mapping['url'], mapping['passthrough'], mapping['partnerFlowName']) == ('BACKBONE', None, None, 'juniper-pay-juniper-pay-ProcessTxnPull-0')
    assert {one['flowName'] for one in done['templates']} == {one['apiMappings'][0]['partnerFlowName'] for one in done['record']['apis']} and done['record']['route']['passthroughURLList'] == []


BILL = '''# Marula Water

## Get bill

Gets the bill of a customer.

GET https://uat.marula.example/v1/bills/{meterNumber}

Response:

```
{"code": "00", "customerName": "JANE DOE", "amountDue": 1500}
```

code: 00 = found, 14 = unknown meter

## Pay bill

Posts a payment for a bill.

POST https://uat.marula.example/v1/payments

Request:

```
{"meterNumber": "0412", "amount": 1500, "reference": "R1", "apiPin": "1234"}
```

Response:

```
{"code": "00", "receipt": "B1"}
```

code: 00 = paid, 05 = refused
'''


def test_an_ordinary_contract_gives_a_record_too(client):  # noqa: F811
    document = read(client, text=BILL)
    done = record(client, document)
    whole, form = done['record'], fields(done, 'ProcessTxn')
    assert whole['flowSeq'] == {'0': 'LookupDetails', '1': 'ProcessTxn'} and whole['txnDirection'] == ['PUSH'] and whole['fetchRequirement'] == 'MANDATORY'
    look = api(done, 'LookupDetails')['apiMappings'][0]['passthrough']
    assert look['apiUrl'] == '/v1/bills/' and look['transformURL'] is True and '/v1/bills/${' in look['template']['url'] and 'marula.example' not in look['template']['url']
    assert len(form) == 2 and 'apis.ProcessTxn.request.apiPin' in about(done, 'missing')
    meter = next(field for path, field in form.items() if path != 'payer.txnAmount.total')
    assert (meter['prevFlowName'], meter['prevResKeyHierarchy'], meter['visible'], meter['requirePrevResData']) == ('LookupDetails', 'additionalInfo.lookupRequest', False, True)
    assert {'channels', 'categoryCode', 'provisioningMode', 'msisdn', 'nickName'} <= set(about(done, 'missing')) and whole['channels'] is None
    assert '1234' not in json.dumps(whole)


def requirement(client, text, **more):  # noqa: F811
    done = record(client, read(client, text=text), **more)
    return done['record']['fetchRequirement'], about(done, 'derived').get('fetchRequirement', {}).get('how', ''), about(done, 'confirm').get('fetchRequirement', {}).get('why', ''), done


def test_the_lookup_is_mandatory_when_the_payment_needs_its_answer(client):  # noqa: F811
    plain = CONTRACT % ('banking', 'None', 'None')
    value, how, asked, _ = requirement(client, plain)
    assert (value, asked) == ('MANDATORY', '') and how == 'ProcessTxnPull cannot be called without bankCode from the answer of LookupDetails.'
    # The contract says something that cannot work. Both are shown.
    value, how, asked, done = requirement(client, plain.replace('| Integration Type |', '| Fetch Requirement | UNSUPPORTED | Lookup |\n| Integration Type |'))
    assert value == 'MANDATORY' and 'The contract says UNSUPPORTED' in asked and 'bankCode' in asked and 'fetchRequirement' not in about(done, 'fromContract')
    # A person decides in the end, and hears what it means.
    value, how, asked, _ = requirement(client, plain, answers={'fetchRequirement': 'OPTIONAL'})
    assert (value, how) == ('OPTIONAL', '') and 'You chose OPTIONAL' in asked


def test_the_words_of_the_contract_make_the_lookup_optional(client):  # noqa: F811
    value, how, asked, _ = requirement(client, BILL)
    assert (value, asked) == ('MANDATORY', '') and 'ProcessTxn goes on with' in how
    value, how, asked, done = requirement(client, BILL.replace('Gets the bill of a customer.', 'Gets the bill of a customer. This call is optional.'))
    assert (value, asked) == ('OPTIONAL', '') and 'This call is optional' in how
    # Without the lookup nobody gave the meter yet, so the payment asks for it.
    meter = next(field for path, field in fields(done, 'ProcessTxn').items() if path != 'payer.txnAmount.total')
    assert (meter['visible'], meter['showExpression'], meter['editable']) == (True, 'true', True)


@pytest.mark.parametrize('text, value', [
    ('The lookup must be called before the payment.', 'MANDATORY'), ('This step is not mandatory.', 'OPTIONAL'), ('The validation call can be skipped.', 'OPTIONAL'),
    ('meterNumber is mandatory in this call.', None), ('The field account is optional in the API.', None), ('The customer is optional.', None), ('The call is optional. The call is mandatory for banks.', None),
])
def test_only_words_about_the_call_say_whether_it_can_be_left_out(text, value):
    from app.transformations import document_sequence
    assert (document_sequence.said([text]) or {}).get('value') == value


def test_a_lookup_that_nothing_uses_is_optional_and_somebody_confirms_it(client):  # noqa: F811
    document = read(client, text=BILL.replace('/bills/{meterNumber}', '/tariffs').replace('"customerName": "JANE DOE", "amountDue": 1500', '"tariffs": [{"season": "DRY", "colour": "red"}]').replace('Get bill', 'Get tariffs').replace('Gets the bill of a customer', 'Lists the tariffs'))
    done = record(client, document, answers={f'api:{document["operations"][0]["id"]}': 'LookupDetails'})
    asked = about(done, 'confirm')['fetchRequirement']['why']
    assert done['record']['fetchRequirement'] == 'OPTIONAL' and 'No later call uses anything' in asked and 'Can the customer pay without it?' in asked


@pytest.mark.parametrize('extra, code, possible', [
    ('Country: Kenya', 'KE', []),
    ('Amounts are in UGX.', 'UG', []),
    ('This service is offered in Zambia.', 'ZM', []),
    ('The payer has the phone number +255712345678.', 'TZ', []),
    ('Country: Rwanda. The company has its seat in Nairobi, Kenya.', 'RW', []),
    ('| Country | Currency |\n|---|---|\n| Malawi | MWK |', 'MW', []),
    ('Amounts are in XAF.', None, ['Chad', 'Congo Brazzaville', 'Gabon']),
    ('Amounts are in XAF. The service runs in Gabon.', 'GA', []),
    ('Supported currencies: KES, UGX.', None, ['Kenya', 'Uganda']),
    ('Country: Kenya. Amounts are in NGN.', None, ['Kenya', 'Nigeria']),
    ('The office is in Niger State, Nigeria.', 'NG', []),
    ('Le service est offert en Congo.', None, ['Congo Brazzaville', 'DR Congo']),
    ('Country: Ghana', None, []),
    ('The word ne in a sentence, and the codes KE and NG alone.', None, []),
    ('', None, []),
])
def test_the_country_comes_from_the_contract_or_from_a_person(client, extra, code, possible):  # noqa: F811
    from app.biller_ai import countries
    found = read(client, text=BILL.replace('## Get bill', f'{extra}\n\n## Get bill', 1))['country']
    assert (found['code'], sorted(countries.name(one['code']) for one in found['candidates'])) == (code, possible), found
    assert not code or found['evidence']
    assert '712345678' not in json.dumps(found)


def test_nothing_of_one_biller_is_in_the_rules():
    text = json.dumps(onboarding.rules()).lower()
    assert '://' not in text and not any(word in text for word in ('-----begin', '@', '.com'))
    assert all(rule['kind'] in ('default', 'contract', 'derived', 'system') for part in ('biller', 'mapping', 'passthrough', 'template', 'formMapping', 'form', 'formField', 'route', 'account', 'accountDetails', 'metadata') for rule in onboarding.rules()[part].values())
    before = copy.deepcopy(onboarding.rules())
    onboarding._made('biller', {})['retryConfigDetails']['maxRetries'] = 99
    assert onboarding.rules() == before


def test_a_document_without_an_api_is_refused(client):  # noqa: F811
    assert 'no API' in record(client, {'operations': []}, 422)['detail']
    record(client, {'operations': [{'method': 'POST'}]}, 422)


def parts(one, **more):
    """The templates of an API as the page sends them back."""
    return {side: {'direction': side.upper(), 'source_format': one[side]['source_format'], 'target_format': one[side]['target_format'], 'template': one[side]['result']['template'], 'source': one[side]['source'], 'target': one[side]['target'],
                   **({'url': one[side]['result'].get('url') or ''} if side == 'request' else {}), **more.get(side, {})} for side in ('request', 'response') if side in one}


def test_the_page_gets_every_api_with_its_templates_and_why_others_are_left_out(made):
    assert [(one['name'], one['api']) for one in made['apis']] == [('LookupDetails', 'getbanks'), ('ProcessTxnPull', 'makeref'), ('TxnStatusPull', 'askstatus'), ('ReverseTxn', 'refund')]
    assert {one['api'] for one in made['leftOut']} == {'login', 'payhook', 'rates'} and all(one['why'] for one in made['leftOut'])
    assert made['apis'][1]['request']['result']['template'] == template(made, 'ProcessTxnPull')['requestTemplate']


def test_verified_templates_are_in_the_record_exactly_as_they_are(client, made):  # noqa: F811
    document, pay = read(client), next(one for one in made['apis'] if one['name'] == 'ProcessTxnPull')
    changed = parts(pay, request={'template': pay['request']['result']['template'].replace('orderDetails.bankCode', 'orderDetails.bankFormatCode'), 'source': json.dumps({'txn': {'ref': 'T1'}, 'msisdn': '0711', 'payer': {'txnAmount': {'total': 5}}, 'orderDetails': {'bankFormatCode': '058'}})})
    again = record(client, document, templates={document['operations'][[one['name'] for one in document['operations']].index('makeref')]['id']: changed, 'askstatus': parts(next(one for one in made['apis'] if one['api'] == 'askstatus'))})
    now = template(again, 'ProcessTxnPull')
    assert now['requestTemplate'] == changed['request']['template'] and '"bankFormatCode": "058"' in now['requestInput'] and '"inputRequest"' in now['requestInput']
    in_route = next(one for one in again['record']['route']['passthroughURLList'] if one['requestUrl'] == '/process-txn-pull')
    assert in_route['template'] == now and again['record']['flows'] == made['record']['flows']
    # The form follows what the verified template reads, and the contract's own table still counts for the limits.
    assert fields(again, 'ProcessTxnPull')['payer.txnAmount.total']['fieldMax'] == 150000
    assert template(again, 'TxnStatusPull') == template(made, 'TxnStatusPull') and not any(one['field'].startswith('apis.TxnStatusPull.request') for one in again['report']['confirm'])


def test_a_verified_template_that_goes_wrong_is_no_complete_record(client, made):  # noqa: F811
    wrong = parts(next(one for one in made['apis'] if one['api'] == 'askstatus'), response={'template': '<#assign body = JsonUtils.getJsonAsMap(input)>\n{"st": ${body.nothing.here}}'})
    assert 'apis.TxnStatusPull.response' in about(record(client, read(client), templates={'askstatus': wrong}), 'missing')


def test_a_change_by_hand_counts_more_and_never_makes_a_place(client):  # noqa: F811
    form = ['apis', 'ProcessTxnPull', 'formMapping', 'form', 'fields', 'amount']
    done = record(client, read(client), changes=[{'path': [*form, 'label'], 'value': 'How much?'}, {'path': ['route', 'order'], 'value': 4}, {'path': ['apis', 'LookupDetails', 'apiMappings', '0', 'passthrough', 'vpnRoute'], 'value': True}, {'path': ['apis', 'Gone', 'name'], 'value': 'x'}, {'path': ['colour'], 'value': 'red'}])
    assert fields(done, 'ProcessTxnPull')['payer.txnAmount.total']['label'] == 'How much?' and done['record']['route']['order'] == 4 and 'colour' not in done['record']
    assert done['record']['route']['passthroughURLList'][0]['vpnRoute'] is True and sum(one['field'] == 'changes' for one in done['report']['confirm']) == 2


def test_the_name_that_a_person_gives_decides_what_the_api_is(client):  # noqa: F811
    done = record(client, read(client), answers={'api:rates': 'LookupDetails'})
    assert done['record']['flows'][:2] == ['LookupDetails', 'LookupDetails1'] and api(done, 'LookupDetails')['apiMappings'][0]['passthrough']['apiUrl'] == '/gw/rates'
    assert list(reply(done, 'LookupDetails', {'colours': 'red'})) == ['st', 'msgid', 'msg', 'additionalInfo']
    gone = record(client, read(client), answers={'api:refund': None})
    assert 'refund' in {one['api'] for one in gone['leftOut']} and 'ReverseTxn' not in gone['record']['flows']


def test_other_fields_of_a_flow_template_go_along(client, made):  # noqa: F811
    settings = {'serviceNames': ['ABPS'], 'flowName': 'my-flow', 'httpMethod': 'PUT', 'headers': {'Content-Type': 'text/plain'}, 'requireValidation': False, 'tenantId': 'UG', 'requestTemplate': 'x', 'colour': 'red'}
    done = record(client, read(client), templates={'makeref': {**parts(next(one for one in made['apis'] if one['api'] == 'makeref')), 'settings': settings}})
    now, passthrough = template(done, 'ProcessTxnPull'), api(done, 'ProcessTxnPull')['apiMappings'][0]['passthrough']
    assert (now['serviceNames'], now['flowName'], now['httpMethod'], now['headers'], now['requireValidation'], now['tenantId']) == (['ABPS'], 'my-flow', 'PUT', {'Content-Type': 'text/plain'}, False, 'KE')
    assert passthrough['config']['transformation']['flowName'] == 'my-flow' and now['requestTemplate'] == template(made, 'ProcessTxnPull')['requestTemplate'] and 'colour' not in now
    assert next(one for one in done['record']['route']['passthroughURLList'] if one['requestUrl'] == '/process-txn-pull')['template'] == now
