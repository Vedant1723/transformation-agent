"""What the live templates are good for besides learning names: how a new one is called, what is worth a look, and the same change in every country."""
import json

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.base import Base
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.schemas.workbench import Part
from app.services import live_templates, naming, presets, same_change, template_review
from app.transformations.runtime_client import FreeMarkerRuntimeClient
from tests.test_biller_ai import org  # noqa: F401
from tests.test_template_learning import J, java, learn, of  # noqa: F401

import org_templates  # noqa: E402  test_template_learning put local-app on the path

WORK = '/transformation-agent/api/v2/workbench/'
REAL = FreeMarkerRuntimeClient.execute


# ------------------------------------------------------------------ names

def habits(flows):
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        for flow, country in flows:
            db.add(Item(**live_templates.EVERYONE, knowledge_type=live_templates.TEMPLATE, key=f'{country}/{country}/{flow}', source='sculpt', value={}, metadata_json={'country': country, 'flow': flow}))
        db.commit()
        return naming.habits(db, presets.built_in())


def test_a_new_template_is_called_like_the_live_ones():
    found = habits([(record['flowName'], country) for country, record, _ in org_templates.templates()])
    assert {api: habit['pattern'] for api, habit in found.items()} == {'LookupDetails': '{partner}-{cc}-LookupDetails', 'ProcessTxn': '{partner}-{cc}-ProcessTxn', 'TxnStatus': '{partner}-{cc}-TxnStatus'}
    assert naming.compose('Kilima Power', 'KE', 'ProcessTxn', found['ProcessTxn']) == 'kilima-power-ke-ProcessTxn' == naming.compose('Kilima Power Kenya', 'KE', 'ProcessTxn', found['ProcessTxn'])
    assert naming.compose("Société d'Électricité", 'CD', 'LookupDetails', found['LookupDetails']) == 'societe-delectricite-cd-LookupDetails' and naming.compose('!?', 'KE', 'ProcessTxn') == ''


@pytest.mark.parametrize('write,name', [(lambda p, c: f'{p.upper()}_BILL_PAYMENT_{c}', 'KILIMA_POWER_BILL_PAYMENT_TZ'), (lambda p, c: f'{c}.{p}.pay', 'TZ.kilima.power.pay'), (lambda p, c: f'{p.title()}Payment', 'KilimaPowerPayment')])
def test_whatever_the_habit_is(write, name):
    partners = 'umeme yaka nwsc dstv gotv startimes ura nssf'.split()
    found = habits([(write(partner, country), country) for partner in partners for country in ('UG', 'KE')] + [('payment-test', 'UG'), ('one-more-payment', 'KE')])
    assert naming.compose('Kilima Power', 'TZ', 'ProcessTxn', found['ProcessTxn']) == name


def test_a_few_names_are_no_habit():
    assert habits([('acme-pay-ug', 'UG'), ('other_payment', 'KE')]) == {} and naming.compose('Acme', 'UG', 'ProcessTxn') == 'acme-ug-ProcessTxn'


# ------------------------------------------------------------------ what is worth a look

@pytest.fixture
def bare(monkeypatch):
    monkeypatch.setattr(template_review, 'prints_bare', lambda ask=None: True)


REPLY = [
    ('{"status": "SUCCESS", "message": "${body.msg}"}', ['always']), ('{"code": "200", "message": "${body.status_desc}", "ref": "${body.receipt}"}', ['always']),
    ('{"status": "<#if body.code == "00">SUCCESS<#else>FAILED</#if>"}', []), ('{"status": "SUCCESS", "code": "${body.responseCode}"}', []), ('{"status": "${body.status}", "message": "Success"}', []),
    # What a condition does to the whole answer is for a person to judge, and a failure that is always reported is no false success.
    ('<#if body.error??>{"status": "FAILED"}<#else>{"status": "SUCCESS"}</#if>', []), ('{"status": "FAILED", "message": "${body.msg}"}', []), ('{"message": "$body.msg"}', ['bare']),
]


@pytest.mark.parametrize('template,kinds', REPLY)
def test_replies_that_are_worth_a_look(bare, template, kinds):
    assert [one['kind'] for one in template_review.look('RESPONSE', J + template, 'JSON')] == kinds


PAY = '"amt": "${body.request.payer.txnAmount.total}", "acct": "${body.request.orderDetails.accountNumber}"'
SENT = [
    ('{' + PAY + '}', '', ['reference']), ('{' + PAY + ', "trxId": "${body.request.txn.ref}"}', '', []), ('{' + PAY + ', "trxId": "${.now?long?c}"}', '', []), ('{' + PAY + '}', 'https://acme.example/${body.request.txn.ref}', []),
    # Asking for a bill is no payment.
    ('{"acct": "${body.request.customerReferenceNo}"}', '', []), ('{"acct": "${body.request.customerReferenceNo}", "apiKey": "k-1234567"}', '', ['secret']), ('{"acct": "${body.request.customerReferenceNo}", "password": "${body.addProps.password}", "pin": ""}', '', []),
]


@pytest.mark.parametrize('template,address,kinds', SENT)
def test_requests_that_are_worth_a_look(bare, template, address, kinds):
    found = template_review.look('REQUEST', J + template, 'JSON', address=address)
    assert [one['kind'] for one in found] == kinds and 'k-1234567' not in json.dumps(found)


LINE = '{"trxId": "${body.request.txn.ref}", "%s": "%s"}'
AS_PHONE, NO_CODE = '0${body.request.orderDetails.accountNumber?replace("^(\\\\+?1|001|0)", "", "r")}', '0${body.request.orderDetails.accountNumber?replace("^0", "", "r")}'


@pytest.mark.parametrize('name,value,found', [
    ('meterNo', AS_PHONE, True), ('meter_no', NO_CODE, True), ('policyNumber', NO_CODE, True), ('customerNo', AS_PHONE, True), ('meterNo', '${body.request.orderDetails.accountNumber}', False),
    # The account of a wallet is a phone number, and so is what a phone is called.
    ('customerNo', NO_CODE, False), ('accountNo', AS_PHONE.replace('?1|001', '?254|00254'), False), ('msisdn', AS_PHONE, False), ('walletNo', NO_CODE, False), ('meterOwnerPhone', NO_CODE, False),
    ('meterNo', '${body.request.orderDetails.accountNumber?replace("-", "")}', False)])
def test_the_number_of_a_meter_is_no_phone_number(bare, name, value, found):
    assert [one['kind'] for one in template_review.look('REQUEST', J + LINE % (name, value), 'JSON')] == (['number'] if found else [])
    side = {'fields': {name: 'orderDetails.accountNumber'}, 'sources': ['orderDetails.accountNumber', 'txn.ref']}
    learned = live_templates.details('REQUEST', J + LINE % (name, value), 'JSON', side)['formats']
    assert not found or name not in learned  # And nobody learns it from there.


def test_a_slip_of_the_pen_is_told_from_another_field():
    known = {'orderDetails.accountNumber': 90, 'payer.account.details.msisdn': 80, 'payee.name': 40, 'txn.ref': 90, 'customerParameters.address1': 9}
    assert template_review.like('orderDetails.acountNumber', known) == 'orderDetails.accountNumber' == template_review.like('orderDetails.accountnumber', known) and template_review.like('payer.acount.details.msisdn', known) == 'payer.account.details.msisdn'
    # Two words, two numbers, another way of writing it, and names that are too short to tell.
    assert not any(template_review.like(name, known) for name in ('payer.name', 'customerParameters.address2', 'orderDetails.account_number', 'txn.rel', 'orderDetails.packageId', 'txn.ref'))
    assert template_review.typos('REQUEST', ['orderDetails.acountNumber', 'orderDetails.accountNumber'], {'REQUEST': known}) == []


@pytest.mark.parametrize('line, found', [
    ('"phone": <#if (body.request.payerPhone)?has_content>"${body.request.msisdn}"<#else>""</#if>', [('beside', 'phone', 'payerPhone', 'msisdn')]),
    ('"phone": <#if (body.request.msisdn)?has_content>"${body.request.msisdn}"<#else>""</#if>', []),
    ('"name": <#if (body.request.payer)?has_content>"${body.request.payer.name}"<#else>""</#if>', []),  # The payer has the name in it.
    ('"phone": <#if (body.request.payerPhone)?has_content>"${body.request.msisdn}"<#else>"${body.request.other}"</#if>', [])])
def test_a_value_that_is_only_sent_when_another_field_is_there(line, found):
    """An earlier version left the old field in the condition, when somebody changed what fills an optional field."""
    seen = [one for one in template_review.look('REQUEST', J + '{\n  ' + line + '\n}', 'JSON') if one['kind'] == 'beside']
    assert [(one['kind'], one['field'], one['asks'], one['like']) for one in seen] == found
    assert all('phone is filled from msisdn, and only sent when payerPhone is there.' == template_review.said(one) for one in seen)



@java
def test_the_renderer_says_whether_it_can_run_and_what_it_prints(monkeypatch):
    template_review._prints.clear()
    assert template_review.prints_bare() is True
    broken = lambda text: template_review.broken(text, 'RESPONSE', 'JSON', 'JSON')
    assert broken(J + '{\n"a": <#if body.x??>"1"\n}') == 4 and broken(J + '{"a": "${body.x"}') == 2
    # A value that is missing is no mistake in the writing.
    assert broken(J + '{"a": "${body.x}"}') == 0 == broken(J + '{"a": "${(body.x)!}"}')
    monkeypatch.setenv('JAVA_RUNTIME_URL', 'http://127.0.0.1:9')
    with pytest.raises(httpx.HTTPError):
        broken(J + '{}')


def test_what_was_found_is_listed_after_learning(learn, bare):  # noqa: F811
    state = learn(opcos=['KE', 'UG', 'TZ', 'RW', 'CD', 'MG'])
    assert of(state, 'KE')['state'] == 'done'
    post = lambda path, **body: learn.org.client.post(f'/transformation-agent/api/v2/{path}', json=body).json()['data']
    found = post('biller-ai/review')
    kinds = {kind['kind']: kind for kind in found['kinds']}
    assert [kind for kind in template_review.KINDS if kind in kinds] == list(kinds) and found['read'] and found['serious'] == kinds['always']['count'] + kinds['typo']['count']
    assert [(i['flow'], i['side'], i['field']) for i in kinds['always']['items']] == [('okra-water-ke-ProcessTxn', 'response', 'status'), ('okra-water-ug-ProcessTxn', 'response', 'status')]
    assert [(i['flow'], i['field'], i['like']) for i in kinds['typo']['items']] == [('sorrel-tv-tz-ProcessTxn', 'orderDetails.acountNumber', 'orderDetails.accountNumber')] and [i['flow'] for i in kinds['reference']['items']] == ['fennel-net-rw-ProcessTxn']
    assert [i['opco'] for i in {k['kind']: k for k in post('biller-ai/review', opco='UG')['kinds']}['always']['items']] == ['UG']
    kept = json.dumps([[row.value, row.metadata_json] for row in learn.db.query(Item)])
    # What was read is kept as it is, and the mistake is not learned from.
    model = live_templates._model_row(learn.db)
    value = learn.db.scalar(model).value
    assert 'acountNumber' in json.dumps(value['typos']) and 'acountNumber' not in json.dumps({name: said for name, said in value.items() if name != 'typos'})
    assert not any('acountNumber' in json.dumps(row.value) for row in learn.db.query(Item) if row.knowledge_type == live_templates.PATTERN)
    assert 'demo-key' not in kept and 'api.okra-water' not in kept


def test_templates_that_an_earlier_version_read_are_not_called_fine(learn, bare):  # noqa: F811
    get = lambda path: learn.org.client.get(f'/transformation-agent/api/v2/{path}').json()['data']
    review = lambda **body: learn.org.client.post('/transformation-agent/api/v2/biller-ai/review', json=body).json()['data']
    assert (review()['read'], review()['before'], review()['running']) == (False, 0, False)
    learn(opcos=['KE', 'UG'])
    assert review()['before'] == 0 and review()['kinds'] and not any(c['before'] for c in get('biller-ai/learning')['countries'])
    # This is what the database looks like when a new version was deployed: nobody looked for mistakes in Kenya yet.
    for row in learn.db.query(Item).filter(Item.knowledge_type.in_((live_templates.TEMPLATE, 'LEARNING_RUN'))):
        if row.key.startswith('KE'):
            row.metadata_json = {k: v for k, v in row.metadata_json.items() if k not in ('found', 'version')}
    learn.db.commit()
    assert review(opco='KE')['before'] > 20 and review(opco='UG')['before'] == 0 and review(opco='KE')['read']
    assert [c['opco'] for c in get('biller-ai/learning')['countries'] if c['before']] == ['KE']


# ------------------------------------------------------------------ put right with one click, and in every country

@pytest.fixture
def everywhere(learn, monkeypatch, bare):  # noqa: F811
    learn(opcos=['KE', 'UG', 'TZ', 'RW', 'CD', 'MG'])
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', REAL)
    def post(path, **body):
        answer = learn.org.client.post(WORK + path, json=body)
        assert answer.status_code == 200, answer.text
        return answer.json()['data']
    post.server = learn.org.server
    return post


def part(view):
    return {name: view[name] for name in Part.model_fields}


@java
def test_one_click_puts_it_right_here_and_there(everywhere):
    live = everywhere('live', opco='KE', flow='okra-water-ke-ProcessTxn')
    one, = live['found']
    assert (one['side'], one['kind'], one['fix']['label']) == ('response', 'always', 'Make it depend on result_code')
    fixed = everywhere('change', part=part(live['sides']['response']), changes=one['fix']['changes'])
    assert {row['target_field']: row.get('rule_text') for row in fixed['rows'][:2]} == {'status': 'SUCCESS when result_code is 00, otherwise FAILED', 'code': '200 when result_code is 00, otherwise 400'}
    there, = everywhere('elsewhere', opco='KE', parts=[part(fixed)], params=live['params'])['places']
    assert (there['opco'], there['flow'], there['state'], there['done']) == ('UG', 'okra-water-ug-ProcessTxn', 'ready', ['status', 'code'])
    changed = [line['text'].strip() for line in there['draft']['lines']['response'] if line['kind'] in '+-']
    assert len(changed) == 4 and '"status": "SUCCESS",' in changed and there['draft']['fingerprint'] and [c['path'] for c in there['draft']['changes']] == ['responseTemplate']
    # Fields with a slip get the name that the others use.
    one, = everywhere('live', opco='TZ', flow='sorrel-tv-tz-ProcessTxn')['found']
    assert one['fix']['changes'] == [{'target': 'smartcard', 'source': 'orderDetails.accountNumber'}] and 'nobody else' in one['text']


@java
def test_a_meter_that_was_written_like_a_phone_is_put_right(everywhere):
    flow = 'okra-water-ke-ProcessTxn'
    mine = everywhere.server.countries['KE'].templates[flow]
    assert '"${body.request.orderDetails.accountNumber}"' in mine['requestTemplate']
    mine['requestTemplate'] = mine['requestTemplate'].replace('"${body.request.orderDetails.accountNumber}"', f'"{AS_PHONE}"')
    live = everywhere('live', opco='KE', flow=flow)
    one = next(one for one in live['found'] if one['kind'] == 'number')
    assert (one['side'], one['field'], one['fix']['label']) == ('request', 'meter_no', 'Send it as it is') and 'somebody else' in one['text']
    fixed = everywhere('change', part=part(live['sides']['request']), changes=one['fix']['changes'])
    line = next(line for line in fixed['template'].splitlines() if '"meter_no"' in line)
    assert 'replace' not in line and 'orderDetails.accountNumber' in line and not next(row for row in fixed['rows'] if row['target_field'] == 'meter_no').get('format')


@java
def test_the_same_change_only_where_it_was_the_same(everywhere):
    flow = lambda country: f'okra-water-{country}-ProcessTxn'
    live = everywhere('live', opco='KE', flow=flow('ke'))
    request = part(live['sides']['request'])
    change = lambda *changes: part(everywhere('change', part=request, changes=list(changes)))
    ask = lambda changed: everywhere('elsewhere', opco='KE', parts=[changed], params=live['params'])
    # The template of Uganda differs in one field already.
    there = everywhere.server.countries['UG'].templates[flow('ug')]
    there['requestTemplate'] = there['requestTemplate'].replace('"${body.request.payer.txnAmount.total}"', '"5"')
    place, = ask(change({'target': 'amt', 'format': 'decimals:2'}))['places']
    assert place['state'] == 'different' and place['why'] == 'amt is different there: it is always 5.' and place['draft'] is None
    place, = ask(change({'target': 'amt', 'format': 'decimals:2'}, {'target': 'mobile', 'format': 'phone:+254'}))['places']
    assert place['state'] == 'ready' and place['done'] == ['mobile'] and 'amt is different' in place['why']
    # A new field, a new name and a field that goes.
    place, = ask(change({'add': 'channel', 'source': 'meta.channel'}, {'target': 'meter_no', 'rename': 'meterNo'}, {'target': 'mobile', 'remove': True}))['places']
    assert place['done'] == ['meter_no', 'channel', 'mobile'] and '"meterNo"' in place['draft']['body']['requestTemplate'] and '"mobile"' not in place['draft']['body']['requestTemplate'] and '"5"' in place['draft']['body']['requestTemplate']
    # A field that our request gets for the first time is asked for there too.
    place, = ask(change({'target': 'trx_ref', 'ask': 'orderDetails.receiptNo'}))['places']
    assert place['state'] == 'ready' and 'body.request.orderDetails.receiptNo' in place['draft']['body']['requestTemplate']
    # What is there already needs nothing, and nothing changed means nothing to do.
    there['requestTemplate'] = there['requestTemplate'].replace('body.request.txn.ref', 'body.request.meta.channel')
    assert ask(change({'target': 'trx_ref', 'source': 'meta.channel'}))['places'][0]['state'] == 'already' and ask(request)['places'] == []


@java
def test_a_country_that_does_not_answer_is_said(everywhere):
    live = everywhere('live', opco='KE', flow='okra-water-ke-ProcessTxn')
    changed = part(everywhere('change', part=part(live['sides']['request']), changes=[{'target': 'amt', 'format': 'decimals:2'}]))
    everywhere.server.trouble = lambda code, path, query: 503 if code == 'UG' else None
    place, = everywhere('elsewhere', opco='KE', parts=[changed], params=live['params'])['places']
    assert place['state'] == 'failed' and place['why'] and place['draft'] is None
    everywhere.server.trouble = None
    # A partner that is live in one country only has nowhere else to go.
    live = everywhere('live', opco='TZ', flow='sorrel-tv-tz-ProcessTxn')
    assert everywhere('elsewhere', opco='TZ', parts=[changed], params=live['params'])['places'] == []


@java
def test_a_new_template_is_named_after_the_partner(everywhere):
    built = everywhere('build', request='{"meterNo": "1", "amount": 10}', preset='ProcessTxn')
    ask = lambda **more: everywhere('draft', opco='RW', parts=[part(built['sides']['request'])], values={'url': 'https://kilima.example/pay'}, **more)
    assert ask(partner='Kilima Power', api='ProcessTxn')['name'] == 'kilima-power-rw-ProcessTxn' == ask(partner='Kilima Power', api='ProcessTxn')['body']['flowName']
    assert ask(partner='Kilima Power', api='ProcessTxn', name='my-own')['name'] == 'my-own' and ask()['missing'] == ['Add flowName.']


def test_moves_are_worked_out_field_by_field():
    side = lambda text: Part(direction='REQUEST', template=J + text, source='{"a": "1", "b": "2", "c": "3"}')
    before, after = side('{"x": "${body.request.a}", "y": "Z", "gone": "${body.request.c}"}'), side('{"x": "${body.request.b}", "y2": "Z", "new": "${body.request.c}"}')
    found, unclear = same_change.moves(before, after)
    assert [change for change, *_ in found] == [{'target': 'y', 'rename': 'y2'}, {'target': 'gone', 'rename': 'new'}, {'target': 'x', 'source': 'b', 'format': 'none'}] and unclear == []
    found, unclear = same_change.moves(before, side('{"x": "${body.request.a?keep_after("-")}", "y": "Z", "gone": "${body.request.c}"}'))
    assert found == [] and unclear == ['x']
