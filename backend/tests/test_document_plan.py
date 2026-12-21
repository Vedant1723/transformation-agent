"""The document plan follows prompts/document_plan.md: grounded, quoted, redacted, and checked."""
import base64
import json

from app.services.presets import built_in
from app.transformations import document_plan
from app.transformations.document_parser import parse_document
from test_generation_acceptance import client  # noqa: F401

API = '/transformation-agent/api/v2/transformations/'
# The prompt's own example, as a partner document.
EXAMPLE = '''# Acme Bills
## Pay Bill
Posts a bill payment to the customer account.
Authentication: send a Bearer token abcdefghijklmnopqrstuvwxyz0123456789 in the Authorization header.

| Field | Type | Mandatory | Description |
|---|---|---|---|
| AccountNo | String | M | AccountNo: mandatory, max 13 |
| ExtRef | String | M | ExtRef: your unique transaction reference |
| TerminalId | String | M | |

Sample request
<Payment><AccountNo>123</AccountNo><ExtRef>T1</ExtRef><TerminalId>T01</TerminalId></Payment>

Sample response
{"resultCode": "0", "resultText": "Success", "receipt": "R-1"}

| Field | Type | Description |
|---|---|---|
| resultCode | String | 0 means success, 9 means pending |

## Register Customer
Creates a new customer account at Acme.

Sample request
{"name": "A"}
'''
PRESETS = {**built_in(), 'Pay': {'id': 'Pay', 'name': 'Pay bill', 'keywords': 'payment|pay bill|bill payment', 'custom': True,
                                 'request': {'transactionId': 'T1', 'customer': {'accountNumber': '123'}},
                                 'response': {'status': 'SUCCESS', 'partnerReference': ''},
                                 'status': {'field': 'status', 'success': 'SUCCESS', 'failure': 'FAILED'}}}


def plan_of(text, presets=PRESETS):
    return document_plan.build(parse_document('acme.md', text.encode()), presets)


def test_the_prompts_own_example():
    plan = plan_of(EXAMPLE)
    [op] = plan['operations']
    assert (op['category'], op['evidence']) == ('PROCESS_TRANSACTION', 'Posts a bill payment to the customer account.')
    assert op['preset'] in ('Pay', 'ProcessTxn')
    plan = plan_of(EXAMPLE, {'Pay': PRESETS['Pay']})
    [op] = plan['operations']
    request = op['request_plan']
    assert request['mappings'] == {'Payment.AccountNo': 'customer.accountNumber', 'Payment.ExtRef': 'transactionId'}
    assert request['unmapped'] == ['Payment.TerminalId']
    assert {(r['field'], r['type'], r['value']) for r in request['rules']} >= {('customer.accountNumber', 'required', None), ('customer.accountNumber', 'max_length', 13)}
    assert all(r['evidence'] for r in request['rules'])
    assert {'operation': 'Pay Bill', 'field': 'Payment.TerminalId', 'blocking': True}.items() <= next(r for r in plan['review'] if r['field'] == 'Payment.TerminalId').items()


def test_result_codes_need_a_quote_and_pending_is_never_success():
    [op] = plan_of(EXAMPLE, {'Pay': PRESETS['Pay']})['operations']
    [condition] = op['response_plan']['conditions']
    assert condition['branches'] == [{'field': 'resultCode', 'operator': 'eq', 'value': '0', 'then': 'SUCCESS'}] and condition['else'] == 'FAILED'
    assert condition['evidence'] == 'resultCode | String | 0 means success, 9 means pending'
    assert 'status' not in op['response_plan']['mappings'] and 'status' not in op['response_plan']['unmapped']
    no_quote = EXAMPLE.replace('| resultCode | String | 0 means success, 9 means pending |', '| resultCode | String | |')
    [op] = plan_of(no_quote, {'Pay': PRESETS['Pay']})['operations']
    assert op['response_plan']['conditions'] == [] and 'status' in op['response_plan']['unmapped']


def test_other_and_uncertain_are_skipped_with_a_reason():
    plan = plan_of(EXAMPLE)
    assert plan['skipped'] == [{'name': 'Register Customer', 'category': 'OTHER', 'reason': 'It neither reads data nor handles a transaction.'}]
    named_only = plan_of('# X\n## Payment API\nSample request\n{"amount": 1}\n')
    assert named_only['operations'] == [] and named_only['skipped'][0]['category'] == 'UNCERTAIN'


def test_status_checks_are_lookups_and_urls_are_not_read():
    text = '# X\n## Status\nReturns the status of an earlier payment.\nURL: https://x.example/payments/pay\nSample request\n{"transactionId": "1"}\n'
    [op] = plan_of(text, built_in())['operations']
    assert (op['category'], op['preset']) == ('LOOKUP', 'TxnStatus')


def test_secrets_are_redacted_everywhere():
    text = EXAMPLE.replace('{"resultCode": "0"', '{"password": "hunter2", "credentials": [{"data": "PINBLOCK", "type": "PIN"}], "resultCode": "0"')
    plan = plan_of(text, {'Pay': PRESETS['Pay']})
    dumped = json.dumps(plan)
    assert 'hunter2' not in dumped and 'PINBLOCK' not in dumped and 'abcdefghijklmnopqrstuvwxyz0123456789' not in dumped
    [op] = plan['operations']
    assert op['samples']['response']['password'] == 'REDACTED' and op['samples']['response']['credentials'][0]['data'] == 'REDACTED'
    assert op['authentication'] == 'Authentication: send a Bearer token REDACTED in the Authorization header.'


def test_two_fields_with_one_meaning_are_unclear():
    presets = {'Pay': {**PRESETS['Pay'], 'request': {'txn': {'ref': 'R', 'externalId': 'E'}, 'customer': {'accountNumber': '1'}}}}
    [op] = plan_of(EXAMPLE, presets)['operations']
    assert 'Payment.ExtRef' in op['request_plan']['unmapped']
    question = next(r['question'] for r in plan_of(EXAMPLE, presets)['review'] if r['field'] == 'Payment.ExtRef')
    assert 'txn.ref' in question and 'txn.externalId' in question


def test_final_check_cleans_a_model_written_plan():
    document = parse_document('acme.md', EXAMPLE.encode())
    written = {'operations': [
        {'name': 'Pay Bill', 'category': 'PROCESS_TRANSACTION', 'evidence': 'Posts a bill payment to the customer account.', 'preset': 'Pay', 'extra': 1,
         'samples': {'format': 'XML', 'request': '<Payment><AccountNo>123</AccountNo><ExtRef>T1</ExtRef><TerminalId>T01</TerminalId></Payment>', 'response': None, 'error': None},
         'request_plan': {'mappings': {'Payment.AccountNo': 'customer.accountNumber', 'Payment.Made': 'transactionId', 'Payment.ExtRef': 'invented'},
                          'unmapped': [], 'optional': ['nope'],
                          'rules': [{'field': 'customer.accountNumber', 'type': 'max_length', 'value': 13, 'evidence': 'AccountNo: mandatory, max 13'},
                                    {'field': 'customer.accountNumber', 'type': 'max_length', 'value': 99, 'evidence': 'not in the document'}]},
         'response_plan': {'mappings': {}, 'unmapped': [], 'conditions': []}},
        {'name': 'Ghost', 'category': 'LOOKUP', 'evidence': 'A sentence the document never says.', 'preset': 'Pay'}],
        'skipped': [], 'review': []}
    plan, notes = document_plan.check(written, document['text'], {'Pay': PRESETS['Pay']})
    [op] = plan['operations']
    assert 'extra' not in op and op['response_plan'] is None
    assert op['request_plan']['mappings'] == {'Payment.AccountNo': 'customer.accountNumber'}
    assert op['request_plan']['unmapped'] == ['Payment.ExtRef', 'Payment.TerminalId']  # Each target exactly once.
    assert [r['value'] for r in op['request_plan']['rules']] == [13] and op['request_plan']['optional'] == []
    assert plan['skipped'] == [{'name': 'Ghost', 'category': 'UNCERTAIN', 'reason': 'No quote from the document shows what it does.'}]
    assert len(notes) >= 4


def test_endpoints_and_building_from_the_plan(client):
    content = base64.b64encode(EXAMPLE.encode()).decode()
    data = client.post(API + 'documents/plan', json={'filename': 'acme.md', 'content': content, 'include_prompt': True}).json()['data']
    assert data['plan']['operations'][0]['name'] == 'Pay Bill' and '{{PRESETS_JSON}}' not in data['prompt'] and 'Posts a bill payment' in data['prompt']
    assert 'abcdefghijklmnopqrstuvwxyz0123456789' not in data['prompt']
    read = client.post(API + 'documents', json={'filename': 'acme.md', 'content': content}).json()['data']
    pay = read['operations'][0]
    assert 'text' not in pay and 'text' not in read and pay['plan']['category'] == 'PROCESS_TRANSACTION' and pay['review']
    assert read['operations'][1]['skipped']['category'] == 'OTHER'
    built = client.post(API + 'onboard', json={'preset': pay['preset'], 'request': pay['request'], 'response': pay['response'], 'run_tests': False,
                                              'plan': pay['plan']}).json()['data']
    rows = {r['target_field']: r['source_field'] for r in built['request']['result']['mappings']}
    assert rows['Payment.TerminalId'] == ''  # Unmapped in the plan stays unmapped: nothing is guessed.
    assert all(rows[t] == s for t, s in pay['plan']['request_plan']['mappings'].items())
