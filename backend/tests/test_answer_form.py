"""The organisation's own form of an answer: st, msgid and msg, with additionalInfo for a lookup and txnRes for a payment and its status. Partners and documents are invented."""
import base64
import json

import pytest

import generation_exam as exam
from app.biller_ai import learning
from app.database.session import get_db
from app.freemarker.explain import Story
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.main import CONTEXT_PATH, app
from app.services import answer_form, field_lessons, live_templates, presets, template_outcomes
from test_business_outcomes import build, rows, upload
from test_generation_acceptance import client  # noqa: F401 - the fixture
from test_field_lessons import desk, rows_of  # noqa: F401 - the fixture

API = CONTEXT_PATH + '/api/v2/transformations/'
PAY = '# Nimbus\n\n## Post payment\n\nPosts a payment for a customer.\n\nPOST https://uat.nimbus.example/pay\n\nRequest:\n\n```\n{"account": "1", "amount": 10, "ref": "r"}\n```\n\nResponse:\n\n```\n%s\n```\n\n%s\n'
XML = '<COMMAND><STATUS>200</STATUS><TXNID>T1</TXNID><MESSAGE>Payment received</MESSAGE></COMMAND>'
CODES = '| STATUS | Meaning |\n|---|---|\n| 200 | Payment successful |\n| 400 | Invalid request |\n| 401 | Wrong credentials |\n'
LOOK = '# Nimbus\n\n## Validate account\n\nValidates the account of a customer.\n\nPOST https://uat.nimbus.example/validate\n\nRequest:\n\n```\n{"CUST_AC_NO": "1"}\n```\n\nResponse:\n\n```\n%s\n```\n\nFailed response:\n\n```\n{"message": "Account not found"}\n```\n\n| Field | Description |\n|---|---|\n| CUST_AC_NO | Account number of the customer |\n| AC_DESC | Name of the account holder |\n'


def answered(made, reply):
    part = made['response']
    story = Story(part['result']['template'], reply if isinstance(reply, str) else json.dumps(reply), 'RESPONSE', part['source_format'], 'JSON')
    assert story.result.fine, story.end()
    return json.loads(story.result.output)


def paid(client, answer, words, name='Post payment', preset='ProcessTxn', title=None):  # noqa: F811
    text = PAY % (answer if isinstance(answer, str) else json.dumps(answer), words)
    if title:
        text = text.replace('Post payment', title[0]).replace('Posts a payment for a customer.', title[1])
        name = title[0]
    return build(client, upload(client, 'nimbus.md', text)[name], preset)


def test_a_lookup_passes_on_all_details(client):  # noqa: F811
    good = {'CUST_AC_NO': '100200300', 'AC_DESC': 'JANE DOE', 'BRANCH': 'Kampala', 'ARREARS': 12500, 'ACTIVE': True, 'METERS': [{'no': 'M1'}, {'no': 'M2'}]}
    made = build(client, upload(client, 'nimbus.md', LOOK % json.dumps(good))['Validate account'], 'LookupDetails')
    assert answered(made, {**good, 'AC_DESC': 'Atim "G" Grace'}) == {'st': True, 'msgid': '200', 'msg': 'Atim "G" Grace', 'additionalInfo': {
        'customerReferenceNo': '100200300', 'fullName': 'Atim "G" Grace', 'BRANCH': 'Kampala', 'ARREARS': '12500', 'ACTIVE': 'true', 'METERS': [{'no': 'M1'}, {'no': 'M2'}]}}
    failed = answered(made, {'message': 'Account not found'})
    assert (failed['st'], failed['msgid'], failed['msg']) == (False, '400', 'Account not found') and not any(failed['additionalInfo'].values())
    assert all(test['ok'] for test in made['response']['tests']) and len(made['response']['tests']) > 1


def test_a_payment_has_the_answer_of_the_partner_and_how_it_stands(client):  # noqa: F811
    made = paid(client, XML, CODES)
    say = lambda status, more='': answered(made, f'<COMMAND>{f"<STATUS>{status}</STATUS>" if status else ""}{more}</COMMAND>')
    assert say('200', '<TXNID>T9</TXNID><MESSAGE>Fine</MESSAGE>') == {'st': True, 'msgid': '200', 'msg': 'Fine', 'txnRes': {'partnerResponse': {'STATUS': '200', 'TXNID': 'T9', 'MESSAGE': 'Fine'}, 'authCode': 'T9', 'processingStatus': 'PROCESSED'}}
    assert [(say(code)['st'], say(code)['msgid'], say(code)['txnRes']['processingStatus']) for code in ('400', '401', '503', '')] == [(False, '400', 'REJECTED'), (False, '400', 'REJECTED'), (False, '400', 'QUEUED'), (False, '400', 'QUEUED')]


@pytest.mark.parametrize('answer, words, stands', [
    ({'rc': '00', 'no': 'B1'}, 'rc: 00 = paid, 01 = being processed, 05 = refused by the bank, 91 = time out at the bank, 96 = system malfunction', {'00': 'PROCESSED', '01': 'QUEUED', '05': 'REJECTED', '91': 'QUEUED', '96': 'QUEUED', '77': 'QUEUED'}),
    ({'rc': '00', 'no': 'B1'}, 'rc 00 means that the payment was posted. Any other code is an error.', {'00': 'PROCESSED', '05': 'REJECTED'}),
    ({'rc': '00', 'no': 'B1'}, 'rc: 00 succès, autre valeur échec', {'00': 'PROCESSED', '05': 'REJECTED'}),
    ({'rc': 1500, 'no': 'B1'}, 'rc: 1000 to 1999 the payment was posted, 2000 to 2999 it is being processed, 3000 and above it was refused', {1500: 'PROCESSED', 2500: 'QUEUED', 3100: 'REJECTED', 10: 'QUEUED'}),
    ({'posted': True, 'no': 'B1'}, 'posted is true when the payment was taken', {True: 'PROCESSED', False: 'REJECTED'})])
def test_only_what_is_surely_refused_is_rejected(client, answer, words, stands):  # noqa: F811
    made, field = paid(client, answer, words), next(iter(answer))
    said = {value: answered(made, {**answer, field: value}) for value in stands}
    assert {value: one['txnRes']['processingStatus'] for value, one in said.items()} == stands
    assert all(one['st'] is (one['txnRes']['processingStatus'] == 'PROCESSED') and one['msgid'] == ('200' if one['st'] else '400') for one in said.values())
    assert answered(made, {'no': 'B1'})['txnRes']['processingStatus'] == 'QUEUED'


def test_a_document_without_refusals_is_a_question(client):  # noqa: F811
    row = rows(paid(client, {'rc': '00', 'no': 'B1'}, 'rc 00 means that the payment was posted.'), 'response')['txnRes.processingStatus']
    assert row['check'] and 'does not say which answers are a refusal' in row['reason']


def test_a_question_that_failed_says_nothing_about_the_payment(client):  # noqa: F811
    title = 'Payment status', 'Returns the status of a payment that was made before.'
    made = paid(client, {'rc': '00', 'no': 'B1'}, 'rc: 00 = paid, 02 = still processing, 05 = payment refused, 25 = payment not found, 97 = invalid credentials', preset='TxnStatus', title=title)
    assert {code: answered(made, {'rc': code})['txnRes']['processingStatus'] for code in ('00', '02', '05', '25', '97')} == {'00': 'PROCESSED', '02': 'QUEUED', '05': 'REJECTED', '25': 'QUEUED', '97': 'QUEUED'}
    # The call worked, and the payment is still going on.
    made = paid(client, {'success': True, 'payment': {'state': 'COMPLETED', 'no': 'B1'}}, 'state is one of PENDING, COMPLETED or FAILED.', preset='TxnStatus', title=title)
    say = lambda ok, state: (lambda one: (one['st'], one['txnRes']['processingStatus']))(answered(made, {'success': ok, 'payment': {'state': state} if state else None}))
    assert [say(True, 'COMPLETED'), say(True, 'PENDING'), say(True, 'FAILED'), say(False, '')] == [(True, 'PROCESSED'), (True, 'QUEUED'), (True, 'REJECTED'), (False, 'QUEUED')]


def test_an_order_that_was_taken_is_not_paid_yet(client):  # noqa: F811
    made = paid(client, {'status': 'success', 'data': {'no': 'B1', 'payment_status': 'pending'}}, '')
    state = lambda one: answered(made, {'status': 'success', 'data': {'no': 'B1', 'payment_status': one}})
    assert (state('pending')['txnRes']['processingStatus'], state('pending')['st'], state('pending')['msg'], state('paid')['txnRes']['processingStatus']) == ('QUEUED', False, 'Pending', 'PROCESSED')


def test_what_only_a_failed_answer_has_is_passed_on_too(client):  # noqa: F811
    text = PAY.replace('```\n\n%s', '```\n\nFailed response:\n\n```\n{"error_code": "KIT_UNKNOWN", "error_text": "No such kit"}\n```\n\n%s') % ('{"token": "11-22", "no": "B1"}', '')
    made = build(client, upload(client, 'nimbus.md', text)['Post payment'], 'ProcessTxn')
    reply = answered(made, {'error_code': 'X1', 'error_text': 'Off'})
    assert reply['msg'] == 'Off' and reply['txnRes'] == {'partnerResponse': {'token': '', 'no': '', 'error_code': 'X1', 'error_text': 'Off'}, 'authCode': '', 'processingStatus': 'REJECTED'}


def test_names_in_a_map():
    shown, sources = answer_form.details({'a': {'id': 1, 'x': None}, 'b': {'id': 2}, 'items': [{'n': 1}, {'n': 2}], 'tags': ['t'], 'apiKey': 'k', 'smsToken': 't', 'odd name': 1, 'fullName': 'F'}, 'JSON', taken={'fullName'})
    assert shown == {('a_id',): '1', ('x',): '', ('b_id',): '2', ('items', 0, 'n'): '1', ('tags', 0): 't', ('smsToken',): 't', ('partner_fullName',): 'F'} and sources[('a_id',)] == 'a.id'
    shown, _ = answer_form.details('<r xmlns:p="urn:p"><p:Ref code="7">X</p:Ref></r>', 'XML')
    assert shown == {('Ref',): 'X', ('code',): '7'}


def test_a_key_that_somebody_added_is_filled_by_what_it_means(client):  # noqa: F811
    mine = presets.built_in()['LookupDetails']
    mine['response']['additionalInfo']['amountDue'] = '100'
    assert client.post(API + 'presets', json={'action': 'save', 'id': 'LookupDetails', 'name': 'Customer details', 'request': mine['request'], 'response': mine['response'], 'status': mine['status']}).status_code == 200
    made = build(client, upload(client, 'nimbus.md', (LOOK % '{"CUST_AC_NO": "1", "AC_DESC": "J", "ARREARS": 125}') + '| ARREARS | Outstanding amount that the customer has to pay |\n')['Validate account'], 'LookupDetails')
    assert answered(made, {'CUST_AC_NO': '1', 'AC_DESC': 'J', 'ARREARS': 7})['additionalInfo'] == {'customerReferenceNo': '1', 'fullName': 'J', 'amountDue': '7'}


def test_what_was_saved_is_used_again(desk):  # noqa: F811
    text = PAY % ('{"rc": "00", "ourNo": "B1", "slip": "S1"}', 'rc: 00 = paid, 05 = refused')
    part = desk.change(desk.part(desk.build(text), 'response'), {'target': 'txnRes.authCode', 'source': 'ourNo'},
                       {'target': 'txnRes.processingStatus', 'rule': {'branches': [{'field': 'rc', 'operator': 'in', 'value': ['00', '08'], 'then': 'PROCESSED'}], 'else': 'QUEUED'}})
    desk.approve(part)
    built = desk.build(text)
    found = rows_of(built, 'response')
    assert found['txnRes.authCode']['source_field'] == 'ourNo' and found['txnRes.authCode']['reason'] == field_lessons.BEFORE
    assert answered(built, {'rc': '08', 'ourNo': 'B9', 'slip': 'S9'})['txnRes'] == {'partnerResponse': {'rc': '08', 'ourNo': 'B9', 'slip': 'S9'}, 'authCode': 'B9', 'processingStatus': 'PROCESSED'}


STATUS = """<#assign body = xml['child::node()']>
{"st" : <#if body.STATUS?has_content && body.STATUS =="TS">true<#else>false</#if>, "msgid": <#if body.STATUS?has_content && body.STATUS =="TS">"200"<#else>"400"</#if>, "msg": <#if body.MESSAGE?has_content>"${body.MESSAGE}"<#else>"FAILED"</#if>,
"txnRes" : {"partnerResponse": {"STATUS": <#if body.STATUS?has_content>"${body.STATUS}"<#else>""</#if>}, "authCode": <#if body.TXNID?has_content>"${body.TXNID}"<#else>""</#if>,
"processingStatus":<#if body.STATUS?has_content && body.STATUS == "TS">"PROCESSED"<#elseif body.STATUS?has_content && body.STATUS == "TF">"REJECTED"<#elseif body.STATUS?has_content && body.STATUS == "TIP">"QUEUED"<#else>"QUEUED"</#if>}}"""


def test_a_live_template_of_this_form_teaches_three_ways():
    """“st” is false for TIP and for TF. processingStatus knows the difference."""
    found = template_outcomes.read(STATUS, 'XML', 'JSON', '')
    assert list(found) == ['txnRes.processingStatus'] and found['txnRes.processingStatus']['values'] == {'TS': 'done', 'TF': 'refused', 'TIP': 'waits'} and found['txnRes.processingStatus']['other'] == 'waits'


def test_names_of_live_lookups_fill_what_a_document_leaves_open(client):  # noqa: F811
    db = app.state.integration_api.dependency_overrides[get_db]()
    template = '<#assign body=JsonUtils.getJsonAsMap(input)>\n{"st": <#if body.KUNO??>true<#else>false</#if>, "msgid": "200", "msg": "x", "additionalInfo": {"customerReferenceNo": "${body.KUNO!}", "fullName": "${body.KUBEZ!}", "%s": "${body.%s!}"}}'
    for partner in ('alpha', 'beta', 'gamma', 'delta', 'epsilon', 'zeta'):
        sides, _ = learning.read_record({'flowName': f'{partner}-ug-LookupDetails', 'responseTransformationType': 'JSONTOJSON', 'requestTransformationType': 'JSONTOJSON', 'responseTemplate': template % (partner, partner), 'responsePayload': '{"KUNO": "1", "KUBEZ": "x", "%s": "2"}' % partner})
        db.add(Item(**live_templates.EVERYONE, knowledge_type=live_templates.TEMPLATE, key=f'UG/UG/{partner}', source='sculpt', value={'sides': sides}, metadata_json={'family': partner, 'partner': partner, 'country': 'UG', 'flow': partner}))
    db.commit()
    live_templates.rebuild(db)
    text = LOOK.replace('| CUST_AC_NO | Account number of the customer |\n| AC_DESC | Name of the account holder |\n', '| x | y |\n') % '{"KUNO": "1", "KUBEZ": "Q", "ORT": "K"}'
    made = build(client, upload(client, 'nimbus.md', text)['Validate account'], 'LookupDetails')
    assert answered(made, {'KUNO': '7', 'KUBEZ': 'Atim', 'ORT': 'Z'})['additionalInfo'] == {'customerReferenceNo': '7', 'fullName': 'Atim', 'ORT': 'Z'}


def simple(got, api):
    """The answer in the words of the exam."""
    stands = got.get('txnRes', {}).get('processingStatus')
    state = {'PROCESSED': 'SUCCESS', 'QUEUED': 'PENDING', 'REJECTED': 'FAILED'}.get(stands)
    return {'status': state if api == 'ProcessTxn' else 'SUCCESS' if got['st'] else 'FAILED', 'message': got['msg'], 'partnerReference': got.get('txnRes', {}).get('authCode'), 'transactionStatus': {'SUCCESS': 'COMPLETED'}.get(state, state),
            'customer.name': got.get('additionalInfo', {}).get('fullName')}


def test_the_contracts_of_the_exam_in_this_form(client):  # noqa: F811
    """What was decided with plain names is not lost. A code that no document mentions stays QUEUED instead of being refused."""
    from test_generation_exam import land_of
    checked, wrong = 0, []
    for case in [one for one in exam.CASES if one['api'] in ('LookupDetails', 'ProcessTxn', 'TxnStatus') and one['replies']][:40]:
        found = client.post(API + 'documents', json={'filename': case['id'] + '.md', 'content': base64.b64encode(case['doc'].encode()).decode()}).json()['data']['operations'][0]
        made = client.post(API + 'onboard', json={'preset': case['api'], 'plan': found['plan'], 'country': land_of(case['doc']) if isinstance(case['doc'], str) else 'UG', 'response': found['response'], 'errorResponse': found['errorResponse'], 'request': found['request']}).json()['data']
        for reply, want in case['replies']:
            got = answered(made, exam.xml(case['xml'], reply) if case.get('xml') else reply)
            said = simple(got, case['api'])
            assert got['msgid'] == ('200' if got['st'] else '400') and (case['api'] != 'ProcessTxn' or got['st'] is (got['txnRes']['processingStatus'] == 'PROCESSED'))
            for field, one in want.items():
                if field not in said:
                    continue
                checked += 1
                if said[field] not in (one if isinstance(one, list) else [one]) and not (one == 'FAILED' and said[field] == 'PENDING'):
                    wrong.append((case['id'], field, said[field], one))
    assert checked > 80 and not wrong


def test_a_sample_of_this_form_that_somebody_entered(desk):  # noqa: F811
    """Its fields stay the ones that were entered, and st, msgid and the others are known."""
    own = json.dumps({'st': True, 'msgid': '200', 'msg': 'Success', 'additionalInfo': {'customerReferenceNo': '1', 'fullName': 'J', 'town': 'K'}})
    side = desk.post('workbench/build', {'response': json.dumps({'acctNo': '1', 'holderName': 'J', 'balance': 5}), 'failure': '{"message": "no"}', 'ours': {'response': own}})['sides']['response']
    said = json.loads(Story(side['template'], '{"acctNo": "7", "holderName": "Atim", "balance": 5}', 'RESPONSE', 'JSON', 'JSON').result.output)
    assert said == {'st': True, 'msgid': '200', 'msg': 'Atim', 'additionalInfo': {'customerReferenceNo': '7', 'fullName': 'Atim', 'town': ''}}
    assert next(row for row in side['rows'] if row['target_field'] == 'additionalInfo.town')['check']


def test_an_http_error_is_no_success_and_a_broken_server_leaves_it_open(desk):  # noqa: F811
    side = desk.post('workbench/build', {'request': '{"account": "1", "amount": 10}', 'response': '{"rc": "00", "no": "B1"}', 'failure': '{"rc": "05"}', 'preset': 'ProcessTxn'})['sides']['response']
    changes = {one['target']: one['rule']['branches'][0] for one in side['ideas'][0]['changes']}
    assert {name: (one['operator'], one['value'], str(one['then']).lower()) for name, one in changes.items() if name != 'msg'} == {'st': ('gte', 400, 'false'), 'msgid': ('gte', 400, '400'), 'txnRes.processingStatus': ('gte', 500, 'queued')}
