"""The URL of a flow template is a template as well. Sculpt fills it from the same input as the message, so an API that asks everything in its URL can be built, tested and changed like any other."""
import base64
import json

import pytest
from fastapi import HTTPException

from app.biller_ai import learning, sculpt
from app.freemarker.explain import Story
from app.schemas.onboarding import DocumentRequest, OnboardRequest
from app.schemas.workbench import ChangeRequest, DraftRequest, Part, TestInput, TryRequest
from app.services import address_work, onboarding, replicate, same_change, template_tests, template_work
from app.transformations import address_template as url_template
from test_smart_templates import part_of, work  # noqa: F401

LOAD = '<#assign body=JsonUtils.getJsonAsMap(input)>'
# As it is live in one country: a path that changes twice, and a number that must not get commas.
LIVE = LOAD + '/Resellertest/webresources/portal/${body.request.customerReferenceNo}/<#if body.request.customerParameters.number?is_number>${body.request.customerParameters.number?string.computer}<#else>${body.request.customerParameters.number}</#if>'
QUERY = LOAD + 'https://api.acme.example/v1/bills?meterNo=${body.request.orderDetails.accountNumber}&type=WATER<#if (body.request.msisdn)?has_content>&phone=${body.request.msisdn}</#if>'
OURS = {'customerReferenceNo': 'A 12', 'msisdn': '0788000111', 'customerParameters': {'number': 1234567}, 'orderDetails': {'accountNumber': '5550001', 'type': 'A'}}


def part(url, **more):
    return Part(**{'template': '', 'url': url, 'source': json.dumps(OURS), **more})


def rows(view):
    return {row['target_field']: row for row in view['rows']}


def change(view, *items, text=''):
    return template_work.change(ChangeRequest(part=part_of(view), changes=list(items), text=text))


# ------------------------------------------------------------------ taking it apart

@pytest.mark.parametrize('text', [
    LIVE, QUERY, 'https://api.acme.example/v1/pay', 'https://api.acme.example/v1/pay?type=WATER&lang=en#top', '/only/a/path', '', 'https://api.acme.example/{a}/{{b}}/<c>/:d/[e]/$f/%7Bg%7D?h={h}&i=&j',
    LOAD + 'http://llm.biller:8080/llm/v1/partner/${body.request.code}', '<#assign b=JsonUtils.getJsonAsMap(input)><#assign host="x.example">https://${host}/${b.request.a}?a=1&amp;b=2',
    LOAD + 'https://x.example/a?<#if (body.request.a)?has_content>a=${body.request.a}&</#if>b=${body.request.b}', LOAD + 'https://x.example:8443/254${body.request.msisdn?substring(1)}/~u/a;b=c?x=%20y+z',
])
def test_a_url_that_nobody_changed_stays_letter_for_letter(text):
    address = url_template.read(text)
    assert url_template.write(address) == text and url_template.write(url_template.with_message(address, url_template.message(address))) == text


@pytest.mark.parametrize('text, people', [
    (LIVE, '/Resellertest/webresources/portal/{customerReferenceNo}/{number}'), (QUERY, 'https://api.acme.example/v1/bills?meterNo={meterNo}&type=WATER&phone={phone}'),
    ('https://api.acme.example/{a}?b=1', 'https://api.acme.example/{a}?b=1'), (LOAD + 'https://x.example/${broken', LOAD + 'https://x.example/${broken'),
])
def test_how_people_read_it(text, people):
    assert url_template.pattern(text) == people


@pytest.mark.parametrize('text, site', [
    (QUERY, 'https://api.acme.example'), (LIVE, ''), (LOAD + 'https://${body.request.host}/a', ''), ('https://api.acme.example:8443?x=1', 'https://api.acme.example:8443'), ('', ''), (None, ''),
])
def test_where_the_partner_is(text, site):
    assert url_template.site(text) == site


def test_what_it_calls():
    assert url_template.called(QUERY, json.dumps(OURS)) == ('https://api.acme.example/v1/bills?meterNo=5550001&type=WATER&phone=0788000111', '')
    assert url_template.called(QUERY, json.dumps({**OURS, 'msisdn': ''}))[0].endswith('?meterNo=5550001&type=WATER')
    url, why = url_template.called(LIVE, '{}')
    assert url == '' and 'customerReferenceNo is missing' in why


# ------------------------------------------------------------------ on the page

def test_its_parts_are_rows_of_the_request():
    view = template_work.view(part(LIVE))
    assert [(row['target_field'], row['source_field'], row['value'], row['where']) for row in view['rows']] == [
        ('URL.customerReferenceNo', 'customerReferenceNo', 'A 12', 'path'), ('URL.number', 'customerParameters.number', '1234567', 'path')]
    assert view['test']['status'] == 'passed' and view['test']['url'] == '/Resellertest/webresources/portal/A 12/1234567' and view['url'] == LIVE and not view['unreadable']


def test_a_part_that_nothing_fills_is_to_be_looked_at():
    view = template_work.view(part('https://api.acme.example/customers/{accountNumber}?lang=en'))
    assert rows(view)['URL.accountNumber']['check'] and view['to_check'] == 1 and rows(view)['URL.lang']['source_field'] == '=en'
    assert rows(view)['URL.accountNumber']['suggestions'][0] == 'orderDetails.accountNumber'
    filled = change(view, {'target': 'URL.accountNumber', 'source': 'orderDetails.accountNumber'})
    assert filled['test']['url'] == 'https://api.acme.example/customers/5550001?lang=en' and not filled['to_check'] and filled['pattern'] == 'https://api.acme.example/customers/{accountNumber}?lang=en'


@pytest.mark.parametrize('items, called', [
    ([{'target': 'URL.meterNo', 'source': 'customerReferenceNo'}], '?meterNo=A 12&type=WATER&phone=0788000111'),
    ([{'target': 'URL.type', 'source': '=GAS & OIL'}], '?meterNo=5550001&type=GAS%20%26%20OIL&phone=0788000111'),
    ([{'target': 'URL.type', 'source': 'orderDetails.type'}, {'target': 'URL.type', 'rename': 'kind'}], '?meterNo=5550001&kind=A&phone=0788000111'),
    ([{'target': 'URL.type', 'remove': True}, {'target': 'URL.phone', 'remove': True}], '?meterNo=5550001'),
    ([{'add': 'URL.channel', 'source': '=APP'}], '?meterNo=5550001&type=WATER&channel=APP&phone=0788000111'),
    ([{'target': 'URL.type', 'rule': {'branches': [{'field': 'orderDetails.type', 'operator': 'eq', 'value': 'A', 'then': 'WATER'}], 'else': 'POWER'}}], '?meterNo=5550001&type=WATER&phone=0788000111'),
])
def test_a_part_is_changed_like_a_field(items, called):
    view = change(template_work.view(part(QUERY)), *items)
    assert view['test']['url'] == 'https://api.acme.example/v1/bills' + called and view['test']['status'] == 'passed' and view['said']


def test_it_can_be_changed_in_words():
    view = change(template_work.view(part(QUERY)), text='set type to GAS and fill meterNo with customerReferenceNo')
    assert view['test']['url'] == 'https://api.acme.example/v1/bills?meterNo=A 12&type=GAS&phone=0788000111'


def test_a_part_of_the_path_cannot_go():
    with pytest.raises(HTTPException, match='part of the path') as refused:
        change(template_work.view(part(LIVE)), {'target': 'URL.number', 'remove': True})
    assert refused.value.status_code == 422


def test_the_url_is_changed_the_way_it_is_read():
    view = template_work.view(part(LIVE))
    # What fills {number} goes along to its new place, and one of our fields can be named as it is.
    moved = change(view, {'address': 'https://uat.acme.example/v2/{number}/of/{customerReferenceNo}?lang=en&phone={msisdn}'})
    assert moved['test']['url'] == 'https://uat.acme.example/v2/1234567/of/A 12?lang=en&phone=0788000111' and not moved['to_check']
    plain = change(moved, {'address': 'https://uat.acme.example/v3/pay'})
    assert plain['url'] == 'https://uat.acme.example/v3/pay' and plain['rows'] == [] and plain['test']['status'] == 'passed'


def test_a_mistake_in_the_url_is_said():
    view = template_work.view(part(LOAD + 'https://x.example/${body.request.a'))
    assert view['test']['status'] == 'failed' and view['test']['error'].startswith('The address is no valid FreeMarker')


def test_a_request_with_a_message_and_a_url():
    template = LOAD + '\n<#if !(body.request.msisdn)?has_content><#stop "msisdn is required"></#if>\n{\n  "phone": "${body.request.msisdn}"\n}'
    view = template_work.view(part(QUERY.replace('/v1/bills', '/v1/${body.request.customerReferenceNo}/bills'), template=template))
    assert list(rows(view)) == ['URL.customerReferenceNo', 'URL.meterNo', 'URL.type', 'URL.phone', 'phone'] and view['test']['output'].count('0788000111') == 1
    both = change(view, {'target': 'phone', 'source': 'customerReferenceNo'}, {'target': 'URL.meterNo', 'source': 'msisdn'})
    assert json.loads(both['test']['output']) == {'phone': 'A 12'} and 'meterNo=0788000111' in both['test']['url']


def test_a_field_that_only_the_customer_knows_can_be_asked_for():
    view = change(template_work.view(part('https://api.acme.example/plans?month={month}')), {'target': 'URL.month', 'ask': 'orderDetails.month'})
    assert rows(view)['URL.month']['source_field'] == 'orderDetails.month' and 'month' in json.loads(view['source'])['orderDetails'] and '?month={month}' in view['pattern']


# ------------------------------------------------------------------ trying it

def test_what_is_worth_trying_with_a_url():
    built = part(QUERY, template=LOAD + '\n<#if !(body.request.orderDetails.accountNumber)?has_content><#stop "meterNo is required"></#if>\n')
    some = template_tests.run(TryRequest(part=built))['inputs']
    ran = {one['name']: run for one, run in zip(some, template_tests.run(TryRequest(part=built, inputs=[TestInput(**one) for one in some]))['runs'], strict=True)}
    assert ran['The sample']['url'].endswith('?meterNo=5550001&type=WATER&phone=0788000111') and ran['Without accountNumber']['status'] == 'stopped'
    assert ran['Without msisdn']['url'].endswith('?meterNo=5550001&type=WATER') and all(run['ok'] for run in ran.values()), ran


def test_a_test_case_can_say_what_the_url_should_have():
    wanted = {'kind': 'own', 'checks': [{'field': 'URL.meterNo', 'operator': 'eq', 'value': '5550001'}, {'field': 'URL.type', 'operator': 'eq', 'value': 'GAS'}]}
    run = template_tests.run(TryRequest(part=part(QUERY), inputs=[TestInput(source=json.dumps(OURS), expect=wanted)]))['runs'][0]
    assert run['ok'] is False and 'URL.type is WATER' in run['said'] and run['values']['URL.meterNo'] == '5550001'


# ------------------------------------------------------------------ from a document

DOCUMENT = '''# Simba Water API

Base URL (UAT): https://uat.simba-water.example/api/v1

## 1. Get customer
Returns the name and the balance of a customer.

GET /customers/{accountNumber}

Path parameters

| Name | Type | Required | Description |
|---|---|---|---|
| accountNumber | String | Yes | Account number of the customer |

Response

{"status": "00", "message": "Found", "customerName": "Amina Otieno", "balance": 1250.50}

## 2. Payment status
Status of a payment that was sent before.

GET /payments/status?reference=AT123&channel=AIRTEL

Response

{"status": "00", "message": "SUCCESS", "receiptNo": "RC-9912", "reference": "AT123"}

## 3. Pay a bill
Pays the bill of a customer.

POST /customers/{accountNumber}/payments

| Name | In | Type | Required | Description |
|---|---|---|---|---|
| accountNumber | path | String | Yes | Account number of the customer |
| amount | body | Number | Yes | Amount paid |
| reference | body | String | Yes | Our unique reference |

Request

{"amount": 100, "reference": "R1"}

Response

{"status": "00", "message": "Paid", "receiptNo": "RC-1"}
'''


def where(item):
    """The address that goes into the template. Without an address of its own for that, it is the one of the document."""
    return item.get('templateUrl') or item['url']


def built(item, db):
    request = OnboardRequest(**{'preset': item['preset'], 'plan': item['plan'], 'request': item.get('request'), 'response': item.get('response'), 'url': where(item), 'parameters': item['parameters']})
    return onboarding.onboard(request, *db)['data']


@pytest.fixture
def who():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database.base import Base
    from app.models.user import UserModel
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    user = UserModel(id=1, username='t', email='t@example.com', password_hash='x', is_active=True)
    with sessionmaker(bind=engine)() as db:
        yield user, db


@pytest.fixture
def read(who):
    found = onboarding.read_document(DocumentRequest(filename='simba.md', content=base64.b64encode(DOCUMENT.encode()).decode()), *who)
    return {item['name'].split('. ')[-1]: item for item in found['data']['operations']}


def test_what_belongs_to_the_url_is_no_field_of_the_answer(read):
    customer, status, pay = read['Get customer'], read['Payment status'], read['Pay a bill']
    assert [(one['name'], one['in']) for one in customer['parameters']] == [('accountNumber', 'path')] and customer['request']['inAddress'] and 'accountNumber' not in json.dumps(customer['response'])
    assert where(customer) == 'https://uat.simba-water.example/api/v1/customers/{accountNumber}'
    assert [(one['name'], one['in'], one['example']) for one in status['parameters']] == [('reference', 'query', 'AT123'), ('channel', 'query', 'AIRTEL')]
    assert [one['name'] for one in pay['parameters']] == ['accountNumber'] and pay['request']['payload'] == {'amount': 100, 'reference': 'R1'} and not pay['request'].get('inAddress')


def test_an_api_that_asks_everything_in_its_url(read, who):
    made = built(read['Get customer'], who)['request']
    url = made['result']['url']
    assert url.endswith('https://uat.simba-water.example/api/v1/customers/${body.request.customerReferenceNo}') and '"accountNumber"' not in made['result']['template']
    assert made['result']['names'] == ['accountNumber'] and [row['target_field'] for row in made['result']['mappings']] == ['URL.accountNumber'] and made['tests']
    assert url_template.pattern(url, made['result']['names']) == 'https://uat.simba-water.example/api/v1/customers/{accountNumber}'
    # The check for what the partner requires stands in the request template, which writes nothing.
    assert 'customerReferenceNo is required by the partner' in made['result']['template'] and address_work.writes_nothing(made['result']['template'])


def test_the_example_of_a_url_says_what_changes_in_it(read, who):
    url = built(read['Payment status'], who)['request']['result']['url']
    assert url.endswith('/payments/status?reference=${body.request.txn.ref}&channel=AIRTEL') or '&channel=AIRTEL' in url and '?reference=${body.request.' in url


def test_a_message_and_a_part_of_the_url(read, who):
    made = built(read['Pay a bill'], who)['request']
    sent = {row['target_field']: row['source_field'] for row in made['result']['mappings']}
    assert set(sent) == {'URL.accountNumber', 'amount', 'reference'} and sent['URL.accountNumber'].endswith('accountNumber') and '/customers/${body.request.' in made['result']['url']
    story = Story(made['result']['template'], json.dumps(made['source']) if isinstance(made['source'], dict) else made['source'], 'REQUEST')
    assert json.loads(story.result.output).keys() == {'amount', 'reference'}


def test_a_curl_command_of_a_get(work):  # noqa: F811
    answer = '{"status": "SUCCESS", "receipt": "R-1"}'
    made = work[0](text="curl -X GET 'https://api.tuma.example/v1/payments/TX-100234/status?merchant=AIRTEL' -H 'Authorization: Bearer abc'\n\n" + answer)
    sent = made['sides']['request']
    assert sent['pattern'].startswith('https://api.tuma.example/v1/payments/{') and sent['pattern'].endswith('/status?merchant=AIRTEL') and sent['test']['status'] == 'passed' and 'TX-100234' not in sent['url']


def test_samples_typed_by_hand_with_a_url(work):  # noqa: F811
    made = work[0](request='', response='{"name": "Amina", "status": "00"}', url='https://api.acme.example/customers/{accountNumber}', method='GET', preset='LookupDetails')
    assert rows(made['sides']['request'])['URL.accountNumber']['source_field'] and made['sides']['request']['test']['url'].startswith('https://api.acme.example/customers/')


def test_what_filled_it_once_fills_it_again(read, who):
    first = built(read['Get customer'], who)['request']
    view = template_work.view(Part(template=first['result']['template'], source=json.dumps(first['source']), url=first['result']['url'], names=first['result']['names']))
    other = change(view, {'target': 'URL.accountNumber', 'source': 'orderDetails.accountNumber'} if 'orderDetails.accountNumber' in {one['name'] for one in view['sources']} else {'target': 'URL.accountNumber', 'ask': 'orderDetails.accountNumber'})
    assert template_work.approve(type('R', (), {'parts': [part_of(other)]})(), *who) == {'saved': ['request']}
    again = built(read['Get customer'], who)['request']['result']
    assert '${body.request.orderDetails.accountNumber}' in again['url'] and 'accountNumber is required' in again['template']


# ------------------------------------------------------------------ live

RECORD = {'flowName': 'acme-ke-LookupDetails', 'tenantId': 'KE', 'httpMethod': 'GET', 'status': 'ENABLED', 'url': LIVE, 'requestTemplate': '', 'requestInput': json.dumps({'inputRequest': OURS}), 'requestTransformationType': 'JSONTOJSON',
          'responseTemplate': LOAD + '{"name": "${body.name}"}', 'responsePayload': '{"name": "Amina"}', 'responseTransformationType': 'JSONTOJSON', 'optlock': 3}


def test_a_live_get_template_opens_with_what_it_asks():
    sides = template_work.of_record(RECORD, 'KE')
    assert list(sides) == ['request', 'response'] and sides['request']['test']['url'] == '/Resellertest/webresources/portal/A 12/1234567' and not sides['request']['made']
    # One without anything in its URL has no request, as before.
    assert list(template_work.of_record({**RECORD, 'url': 'https://api.acme.example/plans'}, 'KE')) == ['response']


def draft(view, live=RECORD, **more):
    return template_work.draft_live(DraftRequest(opco='KE', parts=[part_of(view)], params={'id': 'acme-ke-LookupDetails'}, **more), live)


@pytest.fixture
def sculpted(monkeypatch):
    """The live templates of some countries, without a server."""
    live = {'KE': RECORD, 'UG': {**RECORD, 'flowName': 'acme-ug-LookupDetails', 'tenantId': 'UG', 'url': LIVE.replace('/Resellertest', '/Ugandatest')}, 'RW': {**RECORD, 'flowName': 'acme-rw-LookupDetails', 'tenantId': 'RW', 'url': 'https://rw.acme.example/plans'}}
    monkeypatch.setattr(template_work.service, 'fetch', lambda kind, opco, params: json.loads(json.dumps(live[opco])))
    monkeypatch.setattr(same_change, 'siblings', lambda db, opco, flow, tenant='': [(one, record['flowName'], one) for one, record in live.items() if one != opco])
    return live


def test_only_what_was_changed_is_saved(sculpted):
    view = template_work.of_record(RECORD, 'KE')['request']
    assert draft(view, was={'request': '', 'url': LIVE})['changes'] == []
    saved = draft(change(view, {'target': 'URL.number', 'source': 'msisdn'}), was={'request': '', 'url': LIVE})
    assert [one['path'] for one in saved['changes']] == ['url'] and 'customerParameters' not in saved['body']['url'] and '${body.request.msisdn}' in saved['body']['url'] and saved['warnings'] == []


def test_what_somebody_else_changed_in_the_url_is_kept_or_said(sculpted):
    view = template_work.of_record(RECORD, 'KE')['request']
    sculpted['KE'] = {**RECORD, 'url': LIVE.replace('Resellertest', 'Reseller')}
    assert draft(view, sculpted['KE'], was={'request': '', 'url': LIVE})['changes'] == []
    said = draft(change(view, {'target': 'URL.number', 'source': 'msisdn'}), sculpted['KE'], was={'request': '', 'url': LIVE})['warnings']
    assert said[0].startswith('The URL was changed in Sculpt by somebody else')


def test_a_part_that_nothing_fills_is_said_before_it_is_saved(sculpted):
    view = change(template_work.of_record(RECORD, 'KE')['request'], {'address': 'https://x.example/{customerReferenceNo}/{branch}'})
    assert draft(view)['warnings'][0] == 'Nothing fills {branch} in the URL yet. The partner would get it like that.'


def test_the_same_change_fits_other_countries(sculpted):
    view = change(template_work.of_record(RECORD, 'KE')['request'], {'target': 'URL.customerReferenceNo', 'source': 'orderDetails.accountNumber'})
    found = {place['opco']: place for place in same_change.elsewhere(DraftRequest(opco='KE', parts=[part_of(view)], params={'id': 'acme-ke-LookupDetails', 'tenantId': 'KE'}), None)['places']}
    assert found['UG']['state'] == 'ready' and '/Ugandatest/webresources/portal/${body.request.orderDetails.accountNumber}/' in found['UG']['draft']['body']['url']
    assert found['RW']['state'] == 'different' and found['RW']['why'] == 'Nothing in its URL changes.'


@pytest.mark.parametrize('url, near, there, how', [
    (LOAD + 'https://api.ke.acme.example/c/${body.request.a}?country=KE&currency=KES', None, LOAD + 'https://api.ug.acme.example/c/${body.request.a}?country=UG&currency=UGX', 'changed'),
    (LOAD + 'https://api.ke.acme.example/c/${body.request.a}', {'url': LOAD + 'https://acme.co.ug/other/${body.request.b}'}, LOAD + 'https://acme.co.ug/c/${body.request.a}', 'sibling'),
    (LIVE, None, LIVE, 'same'), ('https://api.acme-ke.example/pay', None, 'https://api.acme-ug.example/pay', 'changed'),
])
def test_a_url_in_another_country(url, near, there, how):
    assert replicate._address(url, near, 'KE', 'UG') == (there, how)


def test_lists_show_it_the_way_people_read_it():
    assert sculpt.summary_of(RECORD)['url'] == '/Resellertest/webresources/portal/{customerReferenceNo}/{number}'


# ------------------------------------------------------------------ learning and answering

def test_the_names_behind_the_question_mark_are_learned():
    record = {**RECORD, 'url': QUERY}
    asked = next(side for side in learning.read_record(record)[0] if side.get('from') == 'url')
    assert asked['fields'] == {'meterNo': 'orderDetails.accountNumber', 'phone': 'msisdn'} and asked['shape'] == ['meterNo', 'phone', 'type']
    assert learning._partner(record) and learning._partner(record) == learning._partner({**record, 'url': 'https://api.acme.example/other'})
    # The parts of a path have no name that the partner gave them, and what cannot be read is no reason to fail.
    for url in (LIVE, 'https://api.acme.example/plans?type=A', LOAD + 'https://x.example/?a=${broken', '', None):
        assert learning._read_address({**RECORD, 'url': url}) is None
    assert learning.fingerprint(record) != learning.fingerprint(RECORD)


def told(view, question):
    found = change(view, text=question)['answer']
    return found['title'], [line['text'] for line in found['lines']]


def test_questions_about_a_request_that_is_only_a_url():
    view = template_work.view(part(QUERY))
    assert told(view, 'what does this template do?')[1][:3] == ['It calls https://api.acme.example/v1/bills?meterNo={meterNo}&type=WATER&phone={phone}',
                                                                'In the URL, meterNo is orderDetails.accountNumber, type is always “WATER” and phone is msisdn.', 'It sends no message. Everything that it asks is in the URL.']
    assert told(view, 'where is accountNumber used?')[1][0] == 'It fills meterNo in the URL.' and told(view, 'is anything wrong with it?')[0] == 'Nothing is wrong with it'
    assert told(view, 'why is URL.meterNo like this?')[1] == ['It comes from accountNumber, which is “5550001” in this input.']
    assert told(view, 'why is branchCode like this?') == ('branchCode is not in it', ['Neither the template nor its input has a field called branchCode.'])


def test_one_answer_about_the_message_and_the_url():
    template = LOAD + '\n<#if !(body.request.msisdn)?has_content><#stop "msisdn is required"></#if>\n{\n  "phone": "${body.request.msisdn}"\n}'
    view = template_work.view(part(QUERY, template=template))
    lines = told(view, 'where is msisdn used?')[1]
    assert lines[:2] == ['It fills phone.', 'Without it: the template stops with the message “msisdn is required”.'] and 'It fills phone in the URL.' in lines
    assert 'It writes 1 field as JSON from JSON.' in told(view, 'what does it do?')[1] and told(view, 'when does it stop?')[1][0] == 'When msisdn is missing or empty: “msisdn is required”.'


# ------------------------------------------------------------------ a check goes along with what fills its output

CHECKED = LOAD + '''
<#if !(body.request.customerReferenceNo)?has_content || !(body.request.customerReferenceNo?string?trim)?has_content><#stop "customerReferenceNo is required by the partner"></#if>
<#if !(body.request.msisdn)?has_content><#stop "phone is required by the partner"></#if>
<#if body.request.msisdn?length != 10><#stop "Only numbers with ten digits are ours"></#if>
{
  "account": "${body.request.customerReferenceNo}",
  "phone": "${body.request.msisdn}"
}'''


def checks(view):
    return [(check['message'], sorted(set(__import__('re').findall(r'body\.request\.([\w.]+)\)', check['condition'] + ')')))) for check in view['checks']]


def test_a_check_is_about_what_fills_the_output():
    view = template_work.view(part('', template=CHECKED))
    other = change(view, {'target': 'account', 'source': 'orderDetails.accountNumber'})
    assert other['checks'][0]['message'] == 'accountNumber is required by the partner' and 'customerReferenceNo' not in other['template'] and other['test']['status'] == 'passed'
    assert other['said'] == ['account now comes from orderDetails.accountNumber', 'The check of customerReferenceNo is for accountNumber now']
    # A rule for the old field that is not about being there stays: whether it fits the new one, only a person knows.
    phone = change(view, {'target': 'phone', 'source': 'orderDetails.accountNumber'})
    assert [check['message'] for check in phone['checks']] == ['customerReferenceNo is required by the partner', 'phone is required by the partner', 'Only numbers with ten digits are ours']
    assert phone['template'].count('body.request.orderDetails.accountNumber') == 2 and phone['template'].count('body.request.msisdn') == 1


def test_a_check_stays_as_long_as_its_field_is_sent_somewhere():
    both = template_work.view(part('https://x.example/${body.request.customerReferenceNo}', template=CHECKED))
    assert change(both, {'target': 'account', 'source': 'msisdn'})['checks'] == both['checks']
    # Now nothing takes it any more, and the field that does has a check already.
    last = change(change(both, {'target': 'account', 'source': 'msisdn'}), {'target': 'URL.customerReferenceNo', 'source': 'msisdn'})
    assert [check['message'] for check in last['checks']] == ['msisdn is required by the partner', 'phone is required by the partner', 'Only numbers with ten digits are ours'] and 'customerReferenceNo' not in last['template']


def test_a_check_goes_with_its_output():
    view = template_work.view(part('', template=CHECKED))
    gone = change(view, {'target': 'account', 'remove': True})
    assert [check['message'] for check in gone['checks']] == ['phone is required by the partner', 'Only numbers with ten digits are ours'] and gone['said'][-1] == 'Its check “customerReferenceNo is required by the partner” is gone too'
    assert [check['message'] for check in change(view, {'target': 'phone', 'source': '=0788000111'})['checks']] == ['customerReferenceNo is required by the partner', 'Only numbers with ten digits are ours']
    assert len(change(view, {'target': 'account', 'rename': 'customer'})['checks']) == 3


# ------------------------------------------------------------------ when there is no value

def test_a_parameter_without_a_value_is_left_out_and_a_path_stops():
    view = change(template_work.view(part('https://api.acme.example/c/{id}?type={type}&lang=en')), {'target': 'URL.id', 'source': 'customerReferenceNo'}, {'target': 'URL.type', 'source': 'orderDetails.type'})
    assert view['test']['url'] == 'https://api.acme.example/c/A 12?lang=en&type=A' and [rows(view)[name]['absent'] for name in ('URL.id', 'URL.type')] == [None, '']
    called = lambda view, source: url_template.called(view['url'], json.dumps(source))
    assert called(view, {'customerReferenceNo': '7'}) == ('https://api.acme.example/c/7?lang=en', '') and called(view, {'orderDetails': {'type': 'A'}})[0] == ''
    stops = change(view, {'target': 'URL.type', 'absent': None})
    assert called(stops, {'customerReferenceNo': '7'})[0] == '' and stops['test']['url'].endswith('?lang=en&type=A')
    assert change(stops, {'target': 'URL.type', 'absent': ''})['said'] == ['type is left out when orderDetails.type is missing']
    instead = change(view, {'target': 'URL.type', 'absent': 'B & C'})
    assert called(instead, {'customerReferenceNo': '7'})[0] == 'https://api.acme.example/c/7?lang=en&type=B%20%26%20C'
    with pytest.raises(HTTPException, match='no name of its own'):
        change(view, {'target': 'URL.id', 'rename': 'customer'})


OPTIONAL = {  # How a field is written that may be missing, and what stands there then.
    '<#if (body.request.msisdn)?has_content>"${body.request.msisdn?json_string}"<#else>""</#if>': '', '"<#if body.request.msisdn??>${body.request.msisdn}</#if>"': '',
    '<#if (body.request.customerParameters.number)?has_content>${body.request.customerParameters.number?c}<#else>null</#if>': None,
}


@pytest.mark.parametrize('code, nothing', OPTIONAL.items())
def test_what_an_optional_field_has_without_a_value_can_be_changed(code, nothing):
    view = template_work.view(part('', template=f'{LOAD}\n{{"a": {code}, "b": 1}}'))
    assert (rows(view)['a']['kind'], rows(view)['a']['absent']) == ('field', '')
    written = lambda view: Story(view['template'], '{}', 'REQUEST').result
    assert json.loads(written(view).output)['a'] == nothing
    assert not written(change(view, {'target': 'a', 'absent': None})).fine
    assert str(json.loads(written(change(view, {'target': 'a', 'absent': '7'})).output)['a']) == '7'
    assert json.loads(written(change(change(view, {'target': 'a', 'absent': None}), {'target': 'a', 'absent': ''})).output)['a'] == nothing
