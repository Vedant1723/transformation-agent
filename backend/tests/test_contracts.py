"""Lookup and process-transaction contracts: recognition, presets and appending fields."""
import json

import pytest

from app.knowledge.db_models import KnowledgeItemModel as Item
from app.transformations import contracts
from test_generation_acceptance import client  # noqa: F401

API = '/transformation-agent/api/v2/transformations/'
# The organisation's contracts, with made-up values.
LOOKUP = {'channel': 'leap', 'msisdn': '0788000000', 'tenantId': 'RW', 'customerReferenceNo': '0788000000',
          'customerParameters': {'user_id': '0788000000'}}
PAYMENT = {'meta': {'channel': 'selfcare', 'keyId': '45'},
           'payer': {'account': {'addrType': 'MOBILE', 'details': {'msisdn': '0788000000'}}, 'countryCode': 'KE',
                     'credentials': [{'data': 'PIN-BLOCK', 'subType': 'MPIN', 'type': 'PIN'}], 'seq': 0,
                     'txnAmount': {'currency': 'KES', 'total': '10'}, 'type': 'INDIVIDUAL'},
           'payee': {'code': 'biller', 'countryCode': 'KE', 'name': 'biller', 'payAddrType': 'ALIAS', 'payAddress': 'biller', 'seq': 0, 'type': 'PARTNER'},
           'txn': {'ref': 'R-1', 'countryCode': 'KE', 'externalId': 'E-1', 'note': 'Bill payment', 'td': 'PUSH', 'ts': '2026-01-01T00:00:00Z', 'txnType': 'TXN_MERCHPAY'},
           'orderDetails': {}}


@pytest.mark.parametrize('payload, kind', [
    (LOOKUP, 'lookup'), (PAYMENT, 'payment'), ({'inputRequest': LOOKUP, 'inputHeaders': {}}, 'lookup'),
    # Different names, same meaning.
    ({'mobileNumber': '1', 'meterNo': '2'}, 'lookup'), ({'txnRef': '1', 'paidAmount': 5, 'ccy': 'KES'}, 'payment'),
    ('<Payment><referenceId/><amount>0</amount><currency/></Payment>', 'payment'),
    ({'a': 1, 'b': 2}, 'other'), ('not a payload', 'other')])
def test_contract_is_recognised_by_meaning(payload, kind):
    found = contracts.classify(json.dumps(payload) if isinstance(payload, dict) else payload)
    assert found['kind'] == kind, found


def test_the_bag_is_found_or_reported_missing():
    assert contracts.classify(LOOKUP)['bag'] == {'name': 'customerParameters', 'present': True, 'path': 'customerParameters', 'fields': ['user_id']}
    nested = {'request': {**PAYMENT, 'orderDetails': {'bundleId': 'B'}}}
    assert contracts.classify(nested)['bag']['path'] == 'request.orderDetails'
    assert contracts.classify({'txnRef': '1', 'amount': 5, 'currency': 'KES'})['bag']['present'] is False


def test_append_keeps_existing_values_long_numbers_and_order():
    text = '{"big": 12345678901234567890123, "customerParameters": {"user_id": "keep"}}'
    out, added, kept, path = contracts.append(text, 'JSON', {'user_id': 'new', 'meterNumber': '1'}, 'customerParameters')
    assert '12345678901234567890123' in out and json.loads(out)['customerParameters'] == {'user_id': 'keep', 'meterNumber': '1'}
    assert (added, kept, path) == (['meterNumber'], ['user_id'], 'customerParameters')
    out, added, _, path = contracts.append('<r><a>1</a></r>', 'XML', {'units': 2, 'on': True}, 'orderDetails')
    assert '<orderDetails>' in out and '<units>2</units>' in out and '<on>true</on>' in out and path == 'r.orderDetails'
    with pytest.raises(ValueError):
        contracts.append('{"customerParameters": "text"}', 'JSON', {'a': 1}, 'customerParameters')


def test_presets_are_learned_from_field_names_only(client):
    from app.core.auth import get_current_user
    from app.database.session import get_db
    api = client.app.state.integration_api
    db, user = api.dependency_overrides[get_db](), api.dependency_overrides[get_current_user]()
    for paths, source in ((['customerParameters.user_id', 'customerParameters.meterNumber', 'msisdn'], 'user-feedback'),
                          (['customerParameters.user_id', 'customerParameters.meterNumber'], 'generated-candidate'),
                          (['orderDetails.bundleId'], 'generated-candidate'),
                          (['customerParameters.secret'], 'user-feedback')):
        db.add(Item(knowledge_type='TRANSFORMATION_PATTERN', key='k' + str(len(paths)) + source, value={'mappings': {}},
                    confidence=1, scope='USER', user_id=user.id, source=source,
                    metadata_json={'source_paths': paths, 'status': 'rejected' if 'customerParameters.secret' in paths else 'candidate'}))
    db.commit()
    data = client.get(API + 'contracts/presets', params={'kind': 'lookup'}).json()['data']
    learned = [p for p in data['presets'] if p.get('learned')]
    assert learned[0]['fields'].keys() == {'meterNumber', 'user_id'} and learned[0]['uses'] == 3
    assert all('secret' not in p['fields'] for p in learned)  # A rejected transformation teaches nothing.
    assert all(p['kind'] == 'lookup' for p in data['presets'])


def test_custom_presets_save_and_delete(client):
    saved = client.post(API + 'contracts/presets', json={'name': 'Water account', 'kind': 'lookup', 'fields': {'waterAccount': 'W-1'}}).json()['data']
    mine = next(p for p in saved['presets'] if p.get('custom'))
    assert mine == {'id': 'mine-water-account', 'name': 'Water account', 'kind': 'lookup', 'fields': {'waterAccount': 'W-1'}, 'custom': True}
    assert client.post(API + 'contracts/presets', json={'name': 'Water account', 'kind': 'lookup', 'fields': {'x': 1}}).status_code == 409
    assert client.post(API + 'contracts/presets', json={'name': 'Empty', 'kind': 'lookup', 'fields': {}}).status_code == 422
    left = client.post(API + 'contracts/presets', json={'action': 'delete', 'id': 'mine-water-account'}).json()['data']['presets']
    assert not any(p.get('custom') for p in left)


def test_append_endpoint_and_contract_on_generate(client):
    response = client.post(API + 'contracts/append', json={'payload': json.dumps(PAYMENT), 'format': 'JSON', 'kind': 'payment', 'fields': {'bundleId': 'B-1'}})
    data = response.json()['data']
    assert response.status_code == 200 and json.loads(data['payload'])['orderDetails'] == {'bundleId': 'B-1'} and data['contract']['kind'] == 'payment'
    assert client.post(API + 'contracts/append', json={'payload': '{bad', 'format': 'JSON', 'kind': 'payment', 'fields': {'a': 1}}).status_code == 422
    made = client.post(API + 'generate', json={'direction': 'REQUEST', 'type': 'JSONTOJSON', 'source': LOOKUP,
                                              'target': {'account': '', 'phone': ''}}).json()['data']
    assert made['contract']['kind'] == 'lookup'
    back = client.post(API + 'generate', json={'direction': 'RESPONSE', 'type': 'JSONTOJSON', 'source': {'status': 'OK'},
                                              'target': PAYMENT}).json()['data']
    assert back['contract']['kind'] == 'payment'  # A response is judged by the organisation's side: its target.


def test_payer_never_maps_from_payee(client):
    made = client.post(API + 'generate', json={'direction': 'REQUEST', 'type': 'JSONTOJSON', 'source': PAYMENT,
                                              'target': {'payer': {'name': '', 'mobileNumber': ''}, 'amount': ''}}).json()['data']
    rows = {r['target_field']: r['source_field'] for r in made['mappings']}
    assert not rows['payer.name'].startswith('payee') and rows['payer.mobileNumber'] == 'payer.account.details.msisdn'


def test_lookup_reference_fills_the_partners_account(client):
    made = client.post(API + 'generate', json={'direction': 'REQUEST', 'type': 'JSONTOJSON', 'source': LOOKUP,
                                              'target': {'meterNumber': '', 'mobile': ''}}).json()['data']
    rows = {r['target_field']: r['source_field'] for r in made['mappings']}
    assert rows == {'meterNumber': 'customerReferenceNo', 'mobile': 'msisdn'}
