"""Partner documents, standard APIs, one-click onboarding and the field model."""
import base64
import json
from pathlib import Path
import httpx
import pytest
from app.main import CONTEXT_PATH
from app.schemas.transformations import TransformationChatRequest
from app.transformations import billing_terms
from app.transformations.document_parser import find_payloads, parse_document, parse_json, read_fields
from app.transformations.field_model import evaluate, examples_from, train
from app.transformations.runtime_client import FreeMarkerRuntimeClient
from app.transformations.workbench import generate
from test_generation_acceptance import client

PLAIN_ANSWERS = True  # See conftest.py.

API = CONTEXT_PATH + '/api/v2/transformations/'
DOCUMENTS = Path(__file__).resolve().parents[2] / 'sample-data' / 'partner-documents'


def post(client, operation, body, status=200):
    response = client.post(API + operation, json=body)
    assert response.status_code == status, response.text
    return response.json()['data']


@pytest.mark.parametrize('name', ['demo-power.pdf', 'demo-power.docx', 'demo-power.xlsx', 'demo-power.postman_collection.json'])
def test_reads_every_operation(name):
    result = parse_document(name, (DOCUMENTS / name).read_bytes())
    assert [o['name'] for o in result['operations']] == ['Account Validation API', 'Bill Payment API', 'Payment Status API']
    payment = result['operations'][1]
    assert payment['method'] == 'POST'
    assert payment['request']['payload']['payer'] == {'mobileNumber': '254700000111', 'name': 'Asha Rao'}
    assert payment['response']['payload']['receiptNumber'] == 'RCP-88121'
    if 'postman' not in name:
        rules = {f['name']: f for f in payment['request']['fields']}
        assert (rules['meterNumber']['min_length'], rules['meterNumber']['max_length']) == (11, 13)
        assert rules['currency']['enum'] == ['KES', 'RWF', 'UGX']
        assert rules['payer.name']['required'] is False and rules['payer.mobileNumber']['path'] == 'payer.mobileNumber'
    if name.endswith(('pdf', 'docx')):
        assert payment['errorResponse']['payload']['responseCode'] == '51'


def test_postman_secrets_are_not_returned():
    name = 'demo-power.postman_collection.json'
    assert 'Bearer secret' not in json.dumps(parse_document(name, (DOCUMENTS / name).read_bytes()))


def test_repairs_are_limited_and_reported():
    value, repairs = parse_json('{"a": "x\n y", "b": <amount>, // note\n "c": 007,}')
    assert value == {'a': 'xy', 'b': '<amount>', 'c': '007'}
    assert len(repairs) == 5 or len(repairs) == 4
    with pytest.raises(ValueError):
        parse_json('{"a": "b" "c"}')
    assert list(find_payloads('{"a": 1'))[0][4]
    assert [p[1] for p in find_payloads('text <a><b>1</b></a> and {"x": 1} and {id}')] == ['XML', 'JSON']


def test_field_table_variants():
    rows = [['Field Name', 'Format', 'M/O/C', 'Remarks'], ['a', 'AN(20)', 'M', ''], ['b', 'N', 'O', 'Allowed values: 1, 2'], ['c', 'Date', 'C', '']]
    a, b, c = read_fields(rows)
    assert a['required'] and a['max_length'] == 20
    assert b['required'] is False and b['type'] == 'number' and b['enum'] == ['1', '2']
    assert 'required' not in c
    assert read_fields([['Version', 'Date'], ['1', 'x']]) == []


@pytest.mark.parametrize('name,content,expected', [
    ('a.pdf', b'%PDF-broken', 'damaged'), ('a.docx', b'PK\x03\x04junk', 'damaged'), ('a.doc', b'\xd0\xcf\x11\xe0x', 'Save it as'),
    ('a.txt', b'nothing here', 'No request or response'), ('a.exe', b'MZ', 'Upload a PDF')])
def test_unreadable_documents_explain_what_to_do(client, name, content, expected):
    response = client.post(API + 'documents', json={'filename': name, 'content': base64.b64encode(content).decode()})
    assert response.status_code == 422
    assert expected in response.json()['data']['detail']


def test_document_endpoint_suggests_standard_apis(client):
    data = post(client, 'documents', {'filename': 'demo-power.pdf', 'content': base64.b64encode((DOCUMENTS / 'demo-power.pdf').read_bytes()).decode()})
    assert [o['preset'] for o in data['operations']] == ['LookupDetails', 'ProcessTxn', 'TxnStatus']


def test_presets_can_be_replaced_added_and_removed(client):
    saved = {'id': 'ProcessTxn', 'name': 'Process transaction', 'request': '{"ref": "1"}', 'response': {'st': 'OK'},
             'status': {'field': 'st', 'success': 'OK', 'failure': 'KO'}}
    presets = {p['id']: p for p in post(client, 'presets', saved)['presets']}
    assert presets['ProcessTxn']['request'] == {'ref': '1'} and presets['ProcessTxn']['custom']
    post(client, 'presets', {'name': 'Process refund', 'request': {'a': 1}, 'response': {'b': 1}})
    assert client.post(API + 'presets', json={'name': 'Process refund', 'request': {'a': 1}, 'response': {'b': 1}}).status_code == 409
    assert client.post(API + 'presets', json={**saved, 'status': {'field': 'nope'}}).status_code == 422
    assert client.post(API + 'presets', json={**saved, 'request': '{bad'}).status_code == 422
    presets = {p['id']: p for p in post(client, 'presets', {'action': 'delete', 'id': 'ProcessTxn'})['presets']}
    assert presets['ProcessTxn']['custom'] is False and presets['Process-refund']['custom']


def operation(name='demo-power.pdf', index=1):
    item = parse_document(name, (DOCUMENTS / name).read_bytes())['operations'][index]
    return {k: item[k] for k in ('request', 'response', 'errorResponse') if item[k]}


def test_onboarding_builds_both_directions_without_a_renderer(client, monkeypatch):
    def down(*a, **k):
        raise httpx.ConnectError('down')
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', down)
    # Pin the organisation side to a fixed shape: this test is about onboarding, not the built-in contract.
    post(client, 'presets', {'id': 'ProcessTxn', 'name': 'Process transaction', 'request': {
        'transactionId': 'TXN1000000001', 'channel': 'USSD', 'billerCode': 'DEMO_BILLER',
        'customer': {'name': 'Demo Customer', 'msisdn': '254700000000', 'accountNumber': '1234567890'}, 'payment': {'amount': 100.5, 'currency': 'KES'}},
        'response': {'status': 'SUCCESS', 'code': '200', 'message': 'Success', 'partnerReference': 'REF0001', 'token': ''},
        'status': {'field': 'status', 'success': 'SUCCESS', 'failure': 'FAILED'}})
    data = post(client, 'onboard', {'preset': 'ProcessTxn', **operation()})
    sent = data['request']
    assert {r['target_field']: r['source_field'] for r in sent['result']['mappings']} == {
        'transactionReference': 'transactionId', 'meterNumber': 'customer.accountNumber', 'amount': 'payment.amount',
        'currency': 'payment.currency', 'payer.mobileNumber': 'customer.msisdn', 'payer.name': 'customer.name'}
    assert sent['source']['customer']['accountNumber'] == '04128837465'
    assert sent['result']['unmapped_fields'] == [] and sent['tests'] == [] and 'unavailable' in sent['test_problem']
    rules = {(r['field'], r['type']): r for r in sent['result']['validations']}
    assert rules[('customer.accountNumber', 'max_length')]['value'] == 13
    assert rules[('customer.name', 'required')]['on_failure'] == 'fallback'
    condition = data['response']['result']['conditions'][0]
    assert condition == {'target': 'status', 'branches': [{'field': 'responseCode', 'operator': 'eq', 'value': '00', 'then': 'SUCCESS'}], 'else': 'FAILED'}


def test_fixed_values_are_typed_and_learned():
    request = TransformationChatRequest(direction='REQUEST', source={'a': 'x'}, target={'channel': 'WEB', 'n': 1, 'b': True, 'name': ''},
                                        mappings={'channel': '=USSD ${x}', 'n': '=7', 'b': '=false', 'name': '='})
    result = generate(request)
    template = result['template'].split('\n')[-1]
    assert [r['reason'] for r in result['mappings']] == ['Fixed value'] * 4
    assert '"WEB"' not in result['template'] and '"n": 7,' in result['template'] and '"b": false,' in result['template'], template
    with pytest.raises(ValueError, match='must be a number'):
        generate(request.model_copy(update={'mappings': {'n': '=many'}}))


def test_billing_terms_prefer_the_specific_name_and_never_guess_between_equals():
    path = lambda text: tuple(text.split('.'))
    pool = {p: path(p) for p in ('transactionId', 'payment.reference', 'customer.accountNumber', 'customer.name')}
    assert billing_terms.suggest(path('requestId'), pool) == 'transactionId'
    assert billing_terms.suggest(path('meterNumber'), pool) == 'customer.accountNumber'
    assert billing_terms.suggest(path('payer.name'), pool) == 'customer.name'
    assert billing_terms.suggest(path('colour'), pool) is None
    assert billing_terms.suggest(path('x'), {'a.msisdn': path('a.msisdn'), 'b.msisdn': path('b.msisdn')}) is None


SOURCES = ['transactionId', 'customer.msisdn', 'customer.accountNumber', 'payment.amount', 'zoneCode', 'planCode']


def test_model_learns_names_and_applies_them_to_other_payloads():
    rows = examples_from([{'key': str(i), 'sources': SOURCES, 'mappings': m} for i, m in enumerate([
        {'distrito': 'zoneCode', 'paquete': 'planCode'}, {'body.distrito': 'zoneCode'}, {'x.paqueteId': 'planCode'}])])
    model = train(rows)
    pool = {s: tuple(s.split('.')) for s in SOURCES}
    assert model.best(('data', 'distritoCodigo'), pool)[0] == 'zoneCode'
    assert model.best(('paquete',), pool)[0] == 'planCode'
    assert model.best(('colour',), pool) is None
    assert train(rows).weights == model.weights


def test_replaced_approval_stops_teaching():
    old = {'key': 'same', 'sources': SOURCES, 'mappings': {'distrito': 'planCode'}}
    new = {'key': 'same', 'sources': SOURCES, 'mappings': {'distrito': 'zoneCode'}}
    model = train(examples_from([old, new]))
    assert model.best(('distrito',), {s: tuple(s.split('.')) for s in SOURCES})[0] == 'zoneCode'


def test_evaluation_needs_enough_approvals():
    row = lambda i: {'key': str(i), 'sources': SOURCES, 'mappings': {f'distrito{i}': 'zoneCode'}}
    assert evaluate(examples_from([row(i) for i in range(4)])) is None
    result = evaluate(examples_from([row(i) for i in range(10)]))
    assert result['correct'] == result['tested'] == 2 and result['correct_by_name_only'] == 0


def approve(client, context, output):
    template = post(client, 'generate', context)['template']
    return post(client, 'feedback', {'context': context, 'template': template, 'expected_output': output, 'approved': True, 'sanitized': True}, 201)


def test_approval_updates_the_model_for_a_different_partner(client, monkeypatch):
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda self, *a, **k: {'success': True, 'output': '{}'})
    source = {'transactionId': '1', 'zoneCode': 'Z', 'planCode': 'P'}
    other = {'direction': 'REQUEST', 'source': source, 'target': {'a': '', 'b': '', 'c': '', 'wrapper': {'distrito': ''}}, 'use_learned': True}
    before = post(client, 'generate', other)
    assert before['model_mapping_count'] == 0
    assert approve(client, {'direction': 'REQUEST', 'source': source, 'target': {'distrito': '', 'paquete': ''},
                            'mappings': {'distrito': 'zoneCode', 'paquete': 'planCode'}}, '{}')['learning']['saved']
    after = post(client, 'generate', other)
    assert after['learned_match'] == 'none' and after['model_mapping_count'] == 1
    row = next(r for r in after['mappings'] if r['target_field'] == 'wrapper.distrito')
    assert row['source_field'] == 'zoneCode' and row['confidence'] < .95
    status = client.get(API + 'model').json()['data']['field_model']
    assert status['learned_mappings'] == 2 and status['approved_payloads'] == 1


def test_conditions_filters_and_fixed_values_are_remembered(client, monkeypatch):
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda self, *a, **k: {'success': True, 'output': '{}'})
    context = {'direction': 'RESPONSE', 'source': {'code': '0', 'rows': [{'q': 1}]}, 'target': {'state': '', 'fixed': '', 'rows': [{'q': 0}]},
               'mappings': {'fixed': '=ABC'}, 'filters': [{'field': 'rows.0.q', 'mode': 'include', 'operator': 'gte', 'values': [1]}],
               'conditions': [{'target': 'state', 'branches': [{'field': 'code', 'operator': 'eq', 'value': '0', 'then': 'OK'}], 'else': 'KO'}]}
    assert approve(client, context, '{}')['learning']['saved']
    again = post(client, 'generate', {k: context[k] for k in ('direction', 'source', 'target')} | {'use_learned': True})
    assert again['conditions'] == context['conditions'] and again['filters'] == context['filters'] and again['unmapped_fields'] == []
    changed = post(client, 'generate', {k: context[k] for k in ('direction', 'source', 'target')} | {'use_learned': True, 'mappings': {'state': 'code'}})
    assert changed['conditions'] == []


def test_operations_are_classified_by_what_the_document_says_they_do(client):
    def read(description):
        text = f'# X\n## Operacion\n{description}\nRequest\n{json.dumps({"txnRef": "1", "acctNo": "2", "paidAmount": 5, "ccy": "KES"})}'
        return post(client, 'documents', {'filename': 'x.md', 'content': base64.b64encode(text.encode()).decode()})
    paid = read('Posts a bill payment to the customer account.')['operations'][0]
    assert paid['preset'] == 'ProcessTxn' and paid['plan']['category'] == 'PROCESS_TRANSACTION'
    assert paid['plan']['evidence'] == 'Posts a bill payment to the customer account.'
    # Without a description the fields can tell it, and then it says so. When they do not, there is not enough information.
    told = read('')['operations'][0]
    assert told['preset'] == 'ProcessTxn' and told['plan']['basis'] == ['fields'] and told['plan']['evidence'] in ('paidAmount', 'ccy', 'txnRef', 'acctNo')
    text = '# X\n## Operacion\nRequest\n{"colour": "red", "size": 5}'
    unknown = post(client, 'documents', {'filename': 'x.md', 'content': base64.b64encode(text.encode()).decode()})['operations'][0]
    assert unknown['preset'] is None and unknown['skipped']['category'] == 'UNCERTAIN' and unknown['request']['payload'] == {'colour': 'red', 'size': 5}


def answer(payload):
    return {'format': 'JSON', 'payload': payload}


def test_a_failed_answer_in_another_form_does_not_stop_the_template(client):
    """Many partners send "data": "" or "data": [] when something went wrong. Reading data.name would then end in an error."""
    good = {'code': '00', 'data': {'customerName': 'Asha Rao', 'amountDue': 120}}
    for failed in ('', []):
        built = post(client, 'onboard', {'preset': 'LookupDetails', 'response': answer(good), 'errorResponse': answer({'code': '14', 'data': failed}), 'run_tests': False})['response']
        assert '<#if (body.data)?? && !body.data?is_hash><#assign body = body + {"data": {}}></#if>' in built['result']['template']
    # Nothing is added where the failed answer has the same form.
    built = post(client, 'onboard', {'preset': 'LookupDetails', 'response': answer(good), 'errorResponse': answer({'code': '14', 'data': {}}), 'run_tests': False})['response']
    assert 'is_hash' not in built['result']['template']


def test_what_the_partner_does_not_answer_stays_empty(client):
    """Values of our own example would look as if the partner had sent them."""
    built = post(client, 'onboard', {'preset': 'LookupDetails', 'response': answer({'code': '00', 'customerName': 'Asha Rao', 'balance': 5, 'dueNow': 7}), 'run_tests': False})['response']
    rows = {row['target_field']: row for row in built['result']['mappings']}
    assert (rows['customer.name']['source_field'], rows['customer.accountNumber']['source_field']) == ('customerName', '=')
    assert '"accountNumber": ""' in built['result']['template'] and '1234567890' not in built['result']['template'] and '100.5' not in built['result']['template']


def test_the_example_keeps_to_the_limits_of_the_partner(client):
    """The input that is shown is one that works: a reference of ten characters where the partner takes ten."""
    request = answer({'ref': 'A1', 'account': '7781', 'amount': 5})
    request['fields'] = [{'name': 'ref', 'path': 'ref', 'required': True, 'max_length': 10, 'evidence': 'ref | String(10) | M | Our reference'}]
    built = post(client, 'onboard', {'preset': 'ProcessTxn', 'request': request, 'run_tests': False})['request']
    source = {row['target_field']: row['source_field'] for row in built['result']['mappings']}['ref']
    node = built['source']
    for part in source.split('.'):
        node = node[part]
    assert 0 < len(node) <= 10


def test_a_list_alone_is_explained(client):
    data = post(client, 'onboard', {'preset': 'LookupDetails', 'request': answer({'account': '7781'}), 'response': answer([{'code': 'DOM'}]), 'run_tests': False})
    assert data['request'] and 'response' not in data and 'It is a list without an object around it' in data['problems']['response']


def test_an_amount_with_commas_becomes_a_number():
    from app.transformations.conversions import propose, write
    assert propose(120.5, '37,600.00', ('amountDue',), ('balance',)) == ('plain', True) and write('plain', 'body.balance') == 'body.balance?replace(",", "")'


REFUSED = {'format': 'JSON', 'payload': {'statusCode': '17', 'statusDescription': 'Insufficient balance'}}


@pytest.mark.parametrize('preset', ['ProcessTxn', 'LookupDetails', 'Own'])
def test_a_document_with_only_a_failed_reply_still_gets_a_response_template(client, monkeypatch, preset):
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda *a, **k: {'success': True, 'output': '{}'})
    data = post(client, 'onboard', {'preset': preset, 'errorResponse': REFUSED})
    made = data['response']['result']
    assert data['problems'] == {} and 'body.statusDescription' in made['template']
    # The code of a refusal is never taken for the one of a success.
    assert '"17"' not in made['template'] and 'only what a refused call returns' in ' '.join(made['warnings'])


def test_a_failed_reply_uses_the_success_code_that_the_document_names(client, monkeypatch):
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda *a, **k: {'success': True, 'output': '{}'})
    fields = [{'name': 'statusCode', 'path': 'statusCode', 'description': '00 means success, any other value is a failure'}]
    template = post(client, 'onboard', {'preset': 'ProcessTxn', 'errorResponse': {**REFUSED, 'fields': fields}})['response']['result']['template']
    assert 'body.statusCode?string == "00"' in template and '"17"' not in template
