"""What an XML message says in its attributes is filled, read, shown and changed like everything else: <pay ref="…" when="…">."""
import json

import pytest

from app.schemas.workbench import ChangeRequest, Part
from app.services import template_work
from app.transformations.workbench import leaves, normalize, path_name, placed_in, xml_root
from app.schemas.transformations import TransformationChatRequest
from app.transformations.workbench import generate
from test_smart_templates import part_of

ASKED = '<ft ref="1001" when="20230115102030" type="FT"><from>256700000001</from><value cur="UGX">50000</value></ft>'
OURS = {'txn': {'ref': 'R-1', 'ts': '2026-12-27T09:15:30.000Z'}, 'msisdn': '0733111222', 'currency': 'UGX', 'amount': '500'}


def names(payload):
    return {path_name(path): value for path, value in leaves(normalize(payload, 'XML'))}


@pytest.mark.parametrize('payload, wanted', [
    (ASKED, {'ft.@ref': '1001', 'ft.@when': '20230115102030', 'ft.@type': 'FT', 'ft.from': '256700000001', 'ft.value': '50000', 'ft.value.@cur': 'UGX'}),
    ('<r code="0" text="Accepted" id="SW-1"/>', {'r.@code': '0', 'r.@text': 'Accepted', 'r.@id': 'SW-1'}),
    ('<r><operator code="OP"/></r>', {'r.operator': '', 'r.operator.@code': 'OP'}),
    # These say which field it is, or belong to XML itself.
    ('<r><p name="msisdn">1</p><p name="amount">2</p></r>', {'r.p.0': '1', 'r.p.1': '2'}),
    ('<r><f id="1">a</f><f id="2">b</f></r>', {'r.f.0': 'a', 'r.f.1': 'b'}),
    ('<r xmlns:i="urn:i" i:type="x"><a i:nil="true">1</a></r>', {'r.a': '1'})])
def test_attributes_are_fields(payload, wanted):
    assert names(payload) == wanted


def test_a_value_is_written_into_an_attribute():
    from lxml import etree
    root = xml_root(ASKED)
    placed_in(root, ('ft', '@ref'), 'X')
    placed_in(root, ('ft', 'value', '@cur'), 'KES')
    placed_in(root, ('ft', 'new', '@a'), 5)
    text = etree.tostring(root, encoding='unicode')
    assert 'ref="X"' in text and '<value cur="KES">50000</value>' in text and '<new a="5"/>' in text


def test_a_template_fills_them():
    made = generate(TransformationChatRequest(direction='REQUEST', source={'format': 'JSON', 'payload': OURS}, target={'format': 'XML', 'payload': ASKED},
                                              mappings={'ft.@ref': 'txn.ref', 'ft.@when': 'txn.ts', 'ft.@type': '=W2B', 'ft.from': 'msisdn', 'ft.value': 'amount', 'ft.value.@cur': 'currency'}))
    text = made['template']
    assert '<ft ref="${' in text and 'body.request.txn.ref' in text.split('when=')[0] and 'type="W2B"' in text and '<value cur="${' in text
    assert '1001' not in text and '20230115' not in text


def part(template, source=None, **more):
    return Part(**{'template': template, 'source': json.dumps(OURS), 'target_format': 'XML', **({'source': source} if source else {}), **more})


TEMPLATE = '<#assign body = JsonUtils.getJsonAsMap(input)>\n<ft ref="${body.request.txn.ref?xml}" when="20230115" type="FT">\n  <value cur="${(body.request.currency?xml)!}">${body.request.amount?xml}</value>\n</ft>'


def change(view, *items):
    return template_work.change(ChangeRequest(part=part_of(view), changes=list(items), text=''))


def test_they_can_be_changed_on_the_page():
    view = template_work.view(part(TEMPLATE))
    rows = {row['target_field']: row for row in view['rows']}
    assert rows['ft.@ref']['source_field'] == 'txn.ref' and rows['ft.@when']['source_field'] == '=20230115' and rows['ft.value.@cur']['source_field'] == 'currency'
    view = change(view, {'target': 'ft.@when', 'source': 'txn.ts'}, {'target': 'ft.@type', 'source': '=W2B'}, {'target': 'ft.value.@cur', 'source': '=KES'})
    assert view['test']['output'].startswith('<ft ref="R-1" when="2026-12-27T09:15:30.000Z" type="W2B">') and '<value cur="KES">500</value>' in view['test']['output']
    view = change(view, {'target': 'ft.@type', 'rule': {'branches': [{'field': 'currency', 'operator': 'eq', 'value': 'UGX', 'then': 'A"<'}], 'else': 'B'}})
    assert 'type="A&quot;&lt;"' in view['test']['output']
    assert 'when=' not in change(view, {'target': 'ft.@when', 'remove': True})['test']['output']


def test_an_answer_in_attributes():
    template = '<#assign body = xml[\'child::node()\']>\n{"status":"<#if (body["@code"]!"")?string == "0">SUCCESS<#else>FAILED</#if>","message":"${body["@text"]!""}"}'
    view = template_work.view(part(template, '<r code="0" text="Accepted" id="SW-1"/>', direction='RESPONSE', source_format='XML', target_format='JSON'))
    assert {row['target_field']: row.get('source_field') for row in view['rows']}['message'] == 'r.@text'
    view = change(view, {'target': 'message', 'source': 'r.@id'})
    assert json.loads(view['test']['output']) == {'status': 'SUCCESS', 'message': 'SW-1'}
