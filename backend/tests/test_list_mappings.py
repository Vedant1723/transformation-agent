"""List fields: a template opened from Sculpt names them items.code, the workbench names them items.0.code."""
import json

from app.biller_ai import sculpt
from test_generation_acceptance import client  # noqa: F401

SOURCE = {'referenceId': 'TXN-10023', 'customer': {'msisdn': '250788000111', 'firstName': 'Asha', 'lastName': 'Rao'},
          'amount': 1500.5, 'currency': 'RWF', 'items': [{'code': 'ELEC', 'qty': 1}, {'code': 'WATER', 'qty': 2}]}
TARGET = '<Payment><referenceId>TXN-10023</referenceId><items><item><code>ELEC</code><quantity>1</quantity></item></items></Payment>'
TEMPLATE = '''<#assign body=JsonUtils.getJsonAsMap(input)>
<Payment>
  <referenceId>${body.request.referenceId}</referenceId>
  <items>
  <#list (body.request.items)![] as line>
    <item><code>${line.code}</code><quantity>${line.qty}</quantity></item>
  </#list>
  </items>
</Payment>'''


def generate(client, mappings):
    response = client.post('/transformation-agent/api/v2/transformations/generate', json={
        'direction': 'REQUEST', 'type': 'JSONTOXML', 'source': SOURCE, 'target': TARGET, 'mappings': mappings})
    assert response.status_code == 200, response.text
    return response.json()['data']


def test_list_fields_named_without_their_index(client):
    data = generate(client, {'Payment.items.item.code': 'items.code', 'Payment.items.item.quantity': 'items.qty'})
    rows = {r['target_field']: r['source_field'] for r in data['mappings']}
    assert rows['Payment.items.item.code'] == 'items.0.code' and rows['Payment.items.item.quantity'] == 'items.0.qty'
    assert '<#list' in data['template'] and '.code' in data['template']


def test_sculpt_template_maps_fields_inside_its_loop(monkeypatch):
    record = {'requestTemplate': TEMPLATE, 'requestTransformationType': 'JSONTOXML',
              'requestInput': json.dumps({'inputRequest': SOURCE, 'inputHeaders': {}, 'additionalProperties': {}}),
              'idealRequestOutput': TARGET}
    monkeypatch.setattr(sculpt, 'test', lambda record: [{'side': 'request', 'status': 'untested', 'input': '', 'output': ''}])
    [side] = sculpt.workbench(record)
    rows = {r['target_field']: r['source_field'] for r in side['rows']}
    assert rows['Payment.items.item.code'] == 'items.0.code' and rows['Payment.items.item.quantity'] == 'items.0.qty'
    assert 'items.0.code' in side['sourceFields'] and 'items.1.code' not in side['sourceFields']


import os
import pytest


@pytest.mark.skipif(os.getenv('RUN_JAVA_ACCEPTANCE') != '1', reason='needs the Java FreeMarker renderer')
def test_every_list_item_is_rendered(client):
    from app.transformations.runtime_client import FreeMarkerRuntimeClient
    template = generate(client, {'Payment.items.item.code': 'items.code', 'Payment.items.item.quantity': 'items.qty'})['template']
    output = FreeMarkerRuntimeClient().execute(template, json.dumps(SOURCE), 'REQUEST', {}, {}, 'JSON', 'XML')
    text = (output if isinstance(output, str) else json.dumps(output)).replace('\\n', '').replace(' ', '')
    assert '<item><code>ELEC</code><quantity>1</quantity></item><item><code>WATER</code><quantity>2</quantity></item>' in text, text
