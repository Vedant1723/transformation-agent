"""Fields inside fields: groups and lists that a person adds to a template, and a table that has everything a template writes."""
import json

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.workbench import ChangeRequest, DraftRequest, Part
from app.services import template_work
from app.transformations.template_edit import Cannot, Editor
from app.transformations.template_outline import describe, outline
from app.transformations.workbench import leaves, path_name
from test_smart_templates import java, render, work  # noqa: F401

PLAIN_ANSWERS = True  # See conftest.py.

LOAD = '<#assign body = JsonUtils.getJsonAsMap(input)>\n'
SAMPLE = '{\n  "id": "${body.request.id}",\n  "payment": {\n    "amount": "${body.request.amount?c}"\n  },\n  "extra": {},\n  "tags": [],\n  "note": ""\n}'
OURS = {'id': 'T1', 'amount': 5, 'payer': {'name': 'Asha'}, 'lines': [{'sku': 'A1', 'count': 5, 'taxes': [{'rate': 18}, {'rate': 2}]}, {'sku': 'B2', 'count': 1, 'taxes': []}], 'labels': ['x', 'y']}


def names(value):
    return {path_name(path): said for path, said in leaves(value)}


def edit(template, *changes, given=OURS, wanted=None, way='REQUEST', target='JSON'):
    editor = Editor(LOAD + template, way, 'JSON', target, names(given), names(wanted) if wanted else None)
    for change in changes:
        editor.apply(change if isinstance(change, dict) else {'add': change, 'source': 'payer.name', 'exact': True})
    return editor


def after(editor):
    return editor.template.removeprefix(LOAD)


def sent(editor, given=OURS, way='REQUEST'):
    return json.loads(render(editor.template, given, way))


# ------------------------------------------------------------------ adding

@java
def test_a_field_is_added_at_any_depth_with_what_is_missing_around_it():
    editor = edit(SAMPLE, 'customer.name', 'customer.address.city', 'payment.fee.value', 'extra.zone', 'channel')
    assert sent(editor) == {'id': 'T1', 'payment': {'amount': '5', 'fee': {'value': 'Asha'}}, 'extra': {'zone': 'Asha'}, 'tags': [], 'note': '', 'customer': {'name': 'Asha', 'address': {'city': 'Asha'}}, 'channel': 'Asha'}
    # It is written like everything around it.
    assert '  "customer": {\n    "name": "${(body.request.payer.name' in editor.template and '\n    "address": {\n      "city": "' in editor.template
    assert after(edit('{"id": "1"}', {'add': 'customer.name', 'source': '=A'})) == '{"id": "1", "customer": {"name": "A"}}'
    assert editor.said[:2] == ['customer.name is added', 'customer.address.city is added']


def test_what_is_empty_or_null_makes_room():
    for empty in ('{}', '{\n}', ''):
        assert after(edit(empty, {'add': 'customer.name', 'source': '=A'})).split() == ['{', '"customer":', '{', '"name":', '"A"', '}', '}'] or empty == '{}', empty
    assert after(edit('{"a": null, "b": ""}', {'add': 'a.name', 'source': '=A'}, {'add': 'b.c', 'source': '=B'})) == '{"a": {"name": "A"}, "b": {"c": "B"}}'
    # The end of a name is enough when it is clear, and a name alone goes where the others are.
    assert [r.target for r in edit('{"data": {"payment": {"x": "1"}}}', {'add': 'payment.y'}, {'add': 'z'}).now.rows] == ['data.payment.x', 'data.payment.y', 'data.payment.z']


@java
def test_a_list_that_is_begun_by_hand_is_sent_for_every_item():
    editor = edit('{\n}', {'add': 'items[].code', 'source': '='}, {'target': 'items.0.code', 'source': 'lines.0.sku'}, {'add': 'items[].quantity', 'source': 'lines.0.count'}, {'add': 'items[].taxes[].percent', 'source': 'lines.0.taxes.0.rate'}, {'add': 'items[].order', 'source': 'id'})
    assert sent(editor) == {'items': [{'code': 'A1', 'quantity': '5', 'taxes': [{'percent': '18'}, {'percent': '2'}], 'order': 'T1'}, {'code': 'B2', 'quantity': '1', 'taxes': [], 'order': 'T1'}]}
    assert sent(editor, {**OURS, 'lines': []}) == {'items': []} and sent(editor, {'id': '1'}) == {'items': []}
    assert editor.said == ['items[].code is added', 'items[].code now comes from lines[].sku, for each of lines', 'items[].quantity is added', 'items[].taxes[].percent is added, for each of lines[].taxes', 'items[].order is added']
    assert sorted(editor.lists(), key=lambda one: one['target']) == [{'target': 'items', 'each': 'lines', 'one': False}, {'target': 'items.0.taxes', 'each': 'lines.0.taxes', 'one': False}]
    # Numbers stay numbers when the partner's sample has them, and a list of plain values works like one of groups.
    assert sent(edit('{}', {'add': 'items[].n', 'source': 'lines.0.count'}, wanted={'items': [{'n': 1}]})) == {'items': [{'n': 5}, {'n': 1}]}
    assert sent(edit(SAMPLE, {'add': 'tags[]', 'source': 'labels.0'}))['tags'] == ['x', 'y']


@java
def test_a_list_with_a_single_item_is_only_repeated_when_someone_says_so():
    live = '{\n  "rows": [\n    {"type": "X", "code": "${(body.request.lines[0].sku)!}", "all": "${body.request.amount?c}"}\n  ]\n}'
    # Someone wrote it for the first one, so another field of it changes nothing about that.
    editor = edit(live, {'target': 'rows.0.type', 'source': 'lines.0.count'})
    assert '<#list' not in editor.template and editor.lists() == [{'target': 'rows', 'each': '', 'one': True}]
    editor.apply({'target': 'rows', 'each': 'lines'})
    assert sent(editor) == {'rows': [{'type': '5', 'code': 'A1', 'all': '5'}, {'type': '1', 'code': 'B2', 'all': '5'}]} and editor.said[-1] == 'rows has one item for each of lines'
    for template, change, why in ((live, {'target': 'rows', 'each': 'nothing'}, 'The input has no list nothing'), ('{"a": [{"x": "1"}, {"x": "2"}]}', {'target': 'a', 'each': 'lines'}, 'has 2 items of its own'),
                                  ('{"a": {"x": "1"}}', {'target': 'a', 'each': 'lines'}, 'a is no list'), ('{"a": [<#list body.request.lines as l>{"x": "${l.sku}"}<#sep>,</#list>]}', {'target': 'a', 'each': 'lines'}, 'filled from a list already')):
        with pytest.raises(Cannot, match=why):
            edit(template, change)


def test_items_of_a_list_are_added_one_by_one():
    editor = edit('{"tags": ["a"], "rows": [{"x": "1"}]}', {'add': 'tags[1]', 'source': '=b'}, {'add': 'rows[1].x', 'source': '=2'})
    assert after(editor) == '{"tags": ["a", "b"], "rows": [{"x": "1"}, {"x": "2"}]}'


def test_every_answer_of_a_template_gets_the_new_field():
    two = '<#if body.x == "1">\n{\n  "code": "200"\n}\n<#else>\n{\n  "code": "400"\n}\n</#if>'
    editor = edit(two, {'add': 'customer.name', 'source': 'n'}, {'add': 'trace', 'source': 'n', 'exact': True}, given={'x': '1', 'n': 'A'}, way='RESPONSE')
    assert editor.template.count('"customer": {') == 2 and editor.template.count('"trace": ') == 2 and [r.target for r in editor.now.rows] == ['code', 'customer.name', 'trace']


@java
def test_elements_are_added_in_xml_too():
    pay = '<Pay>\n  <Amount>${body.request.amount?c}</Amount>\n  <Items>\n    <Item>\n      <A>x</A>\n    </Item>\n  </Items>\n</Pay>'
    editor = edit(pay, 'Customer.Name', 'Customer.Address.City', 'Items.Item.B', target='XML')
    assert render(editor.template, OURS, target='XML').split() == '<Pay> <Amount>5</Amount> <Items> <Item> <A>x</A> <B>Asha</B> </Item> </Items> <Customer> <Name>Asha</Name> <Address> <City>Asha</City> </Address> </Customer> </Pay>'.split()
    # From nothing, with the element around everything, and with the prefix of an envelope.
    assert after(edit('', {'add': 'Payment.reference', 'source': '=R'}, {'add': 'Payment.customer.name', 'source': '=A'}, target='XML')) == '<Payment>\n  <reference>R</reference>\n  <customer>\n    <name>A</name>\n  </customer>\n</Payment>'
    soap = edit('<s:Envelope xmlns:s="http://x"><s:Body><u:Pay xmlns:u="urn:p"><u:A>1</u:A></u:Pay></s:Body></s:Envelope>', {'add': 'Customer.Name', 'source': '=B'}, target='XML')
    assert '<u:A>1</u:A><u:Customer><u:Name>B</u:Name></u:Customer></u:Pay>' in soap.template
    with pytest.raises(Cannot, match='Around everything in XML is one element'):
        edit('', {'add': 'reference', 'source': '=R'}, target='XML')


@pytest.mark.parametrize('template, change, why', [
    (SAMPLE, 'payment', 'payment is there already'), (SAMPLE, 'payment.amount', 'payment.amount is there already'), (SAMPLE, 'id.part', 'id has a value of its own'), (SAMPLE, 'x/y', 'letters, digits'), (SAMPLE, '', 'Give the new field a name'),
    (SAMPLE, 'tags[3]', 'tags has 0 items, so the next one is'), ('{"a": [<#list body.request.lines as l>{"x": "${l.sku}"}<#sep>,</#list>]}', 'a[1].x', 'a is filled with every item'),
    ('{<#if body.request.id??>"b": "${body.request.id}"</#if>}', 'c.d', 'depends on a condition')])
def test_what_cannot_be_added_says_why(template, change, why):
    with pytest.raises(Cannot, match=why.replace('[', r'\[')):
        edit(template, {'add': change, 'source': '=1', 'exact': True})


def test_a_group_or_a_list_is_removed_with_everything_in_it():
    editor = edit(SAMPLE, {'target': 'payment', 'remove': True}, {'target': 'id', 'remove': True})
    assert after(editor) == '{\n  "extra": {},\n  "tags": [],\n  "note": ""\n}' and editor.said == ['payment is no longer sent', 'id is no longer sent']
    # The last field of a group leaves it empty, and it can be filled again.
    assert after(edit('{"a": {"b": "1"}}', {'target': 'a.b', 'remove': True}, {'add': 'a.c', 'source': '=2'})) == '{"a": {"c": "2"}}'
    listed = edit('{"n": "1", "a": [<#list body.request.lines as l>{"x": "${l.sku}"}<#sep>,</#list>]}', {'target': 'a', 'remove': True})
    assert after(listed) == '{"n": "1"}'


# ------------------------------------------------------------------ a complete table

@java
@pytest.mark.parametrize('template, source, wanted', [
    ('{"id": "${body.request.id}", "additionalInfo": {}, "items": [], "extra": {"list": [], "map": {}}, "n": null}', {'id': '1'}, ['id', 'additionalInfo', 'items', 'extra.list', 'extra.map', 'n']),
    ('{"customer name": "${body.request.id}", "a.b": "1", "field123456": "2", "@type": "5", "$ref": "6", "2": "8", "é": "9"}', {'id': '1'}, ['customer name', 'a.b', 'field123456', '@type', '$ref', '2', 'é']),
    ('<#macro dump v>{<#list v?keys as k>"${k}": "${v[k]}"<#sep>,</#list>}</#macro>{"id": "${body.request.id}", "customer": <@dump body.request.customer/>}', {'id': '1', 'customer': {'name': 'A', 'zone': 'B'}}, ['id', 'customer.name', 'customer.zone']),
    ('{"items": [<#list body.request.lines as l>{"code": "${l.sku}", "taxes": [<#list l.taxes as t>{"rate": "${t}"}<#sep>,</#list>]}<#sep>,</#list>]}', {'lines': [{'sku': 'A', 'taxes': ['1']}, {'sku': 'B', 'taxes': []}]}, ['items.0.code', 'items.0.taxes.0.rate']),
    ('{<#list body.request.params?keys as k>"${k}": "${body.request.params[k]}"<#sep>,</#list>}', {'params': {'meterNo': '1', 'zone': 'B'}}, ['meterNo', 'zone']),
])
def test_everything_a_template_writes_is_in_the_table(template, source, wanted):
    shown = template_work.view(Part(template=LOAD + template, source=source))
    assert [row['target_field'] for row in shown['rows']] == wanted and shown['test']['status'] == 'passed', shown['test']


@java
def test_attributes_of_xml_are_in_the_table_and_are_compared():
    template = LOAD + '<Pay version="1.0"><Amount currency="${body.request.cur}">${body.request.amount}</Amount><Empty/></Pay>'
    shown = template_work.view(Part(target_format='XML', template=template, source={'cur': 'KES', 'amount': '5'}, target='<Pay version="1.0"><Amount currency="UGX">5</Amount><Empty/></Pay>'))
    rows = {row['target_field']: (row['value'], row['same']) for row in shown['rows']}
    assert rows['Pay.@version'] == ('1.0', True) and rows['Pay.Amount.@currency'] == ('KES', False) and rows['Pay.Amount'] == ('5', True) and 'Pay.Empty' in rows
    # An attribute is a field like any other: it takes a fixed value or one of our fields.
    changed = template_work.change(ChangeRequest(part=Part(target_format='XML', template=template, source={'cur': 'KES', 'amount': '5'}), changes=[{'target': 'Pay.@version', 'source': '=2'}]))
    assert '<Pay version="2">' in changed['template'] and '<Amount currency="${' in changed['template']


def test_lines_that_only_prepare_the_request_are_read_past():
    from app.transformations.request_context import runtime_template
    for load, given in (("xml['child::node()']", 'XML'), ('JsonUtils.getJsonAsMap(input)', 'JSON')):
        template = runtime_template(f'<#assign body = {load}>\n{{"ref": "${{(body.request.id)!}}", "till": "${{(body.headers.till)!}}"}}', 'REQUEST')
        assert [(r.target, r.source) for r in outline(template).rows] == [('ref', 'id'), ('till', 'headers.till')], given


# ------------------------------------------------------------------ on the page

@java
def test_a_new_field_takes_what_fits_and_a_changed_request_brings_new_suggestions():
    part = Part(template=LOAD + '{\n}', source=OURS)
    shown = template_work.change(ChangeRequest(part=part, changes=[{'add': 'customer.fullName', 'exact': True}]))
    assert [(row['target_field'], row['source_field']) for row in shown['rows']] == [('customer.fullName', 'payer.name')]
    shown = template_work.change(ChangeRequest(part=part, changes=[{'add': 'meter.owner', 'exact': True}]))
    assert shown['rows'][0]['check'] and shown['rows'][0]['kind'] == 'fixed'
    again = template_work.open_part(Part(**{**{name: shown[name] for name in Part.model_fields}, 'source': json.dumps({'id': '1', 'meterOwner': 'Jane'})}))
    assert again['rows'][0]['suggestions'] == ['meterOwner'] and again['lists'] == []


def test_settings_of_a_live_template_can_change_without_a_template():
    assert DraftRequest(opco='KE', parts=[], params={'id': 'acme-ke-Pay'}, values={'status': 'DISABLED'}).parts == []
    with pytest.raises(ValidationError, match='needs a request or a response template'):
        DraftRequest(opco='KE', parts=[], name='acme-ke-Pay')


# ------------------------------------------------------------------ our own side, entered by a person

SENT = {'requestId': 'REQ-77', 'subscriber': {'phone': '0788123456', 'meter': '5550001112'}, 'charge': {'value': 1500, 'cur': 'RWF'}, 'requestedAt': '2026-12-23T10:15:00Z', 'orderDetails': {}, 'lines': [{'sku': 'A1', 'count': 2}, {'sku': 'B2', 'count': 1}]}
THEIRS = {'reference': 'REQ-77', 'msisdn': '250788123456', 'meterNumber': '5550001112', 'amount': 1500, 'currency': 'RWF', 'date': '23/12/2026', 'positions': [{'code': 'A1', 'quantity': 2}]}
ANSWER, RETURNED = {'resultCode': '0', 'resultDesc': 'Accepted', 'receipt': 'RC-991', 'units': 12.5}, {'outcome': {'state': 'SUCCESS', 'text': 'Accepted', 'partnerRef': 'RC-991'}, 'energy': {'kwh': 12.5}}


@java
def test_a_template_is_built_from_our_own_request_and_response(work):
    built = work[0](request=json.dumps(THEIRS), response=json.dumps(ANSWER), ours={'request': SENT, 'response': json.dumps(RETURNED)})
    request, response = built['sides']['request'], built['sides']['response']
    assert built['preset'] is None and request['added'] == [] and json.loads(request['source']) == SENT, 'What a person entered is not changed.'
    assert {row['target_field']: row['source_field'] for row in request['rows']} == {'reference': 'requestId', 'msisdn': 'subscriber.phone', 'meterNumber': 'subscriber.meter', 'amount': 'charge.value', 'currency': 'charge.cur', 'date': 'requestedAt',
                                                                                     'positions.0.code': 'lines.0.sku', 'positions.0.quantity': 'lines.0.count'}
    assert json.loads(request['test']['output'])['positions'] == [{'code': 'A1', 'quantity': 2}, {'code': 'B2', 'quantity': 1}] and request['lists'] == [{'target': 'positions', 'each': 'lines', 'one': False}]
    # One small number that is the same in both is worth a look.
    assert [row['target_field'] for row in request['rows'] if row.get('check')] == ['positions.0.quantity']
    assert json.loads(response['test']['output']) == RETURNED and response['rows'][0]['rule_text'] == 'SUCCESS when resultCode is 0, otherwise FAILED'


@java
def test_one_side_can_be_ours_and_the_other_a_standard_api(work):
    built = work[0](request=json.dumps(THEIRS), response=json.dumps(ANSWER), ours={'request': json.dumps(SENT)}, preset='ProcessTxn')
    assert built['preset']['id'] == 'ProcessTxn' and 'charge.value' in {row['source_field'] for row in built['sides']['request']['rows']} and 'partnerReference' in {row['target_field'] for row in built['sides']['response']['rows']}
    # The way Sculpt keeps a sample, with headers and extra properties, and XML.
    whole = {'inputRequest': {'requestId': 'REQ-77'}, 'inputHeaders': {'x-channel': 'USSD'}, 'additionalProperties': {'terminalId': 'T1'}}
    side = work[0](request='{"ref": "REQ-77", "channel": "USSD", "terminal": "T1"}', ours={'request': json.dumps(whole)})['sides']['request']
    assert [row['source_field'] for row in side['rows']] == ['requestId', 'headers.x-channel', 'addProps.terminalId'] and (side['headers'], side['properties']) == ({'x-channel': 'USSD'}, {'terminalId': 'T1'})
    side = work[0](request='{"ref": "REQ-77", "channel": "USSD"}', ours={'request': '<Pay><requestId>REQ-77</requestId><channel>USSD</channel></Pay>'})['sides']['request']
    assert [row['source_field'] for row in side['rows']] == ['Pay.requestId', 'Pay.channel'] and json.loads(side['test']['output']) == {'ref': 'REQ-77', 'channel': 'USSD'}


@pytest.mark.parametrize('ours, why', [('{"a": 1', 'Line 1 has a mistake in it'), ('{"a":\n 1 "b": 2}', 'Line 2 has a mistake in it'), ('hello', 'neither JSON nor XML'), ('{}', 'has no fields'), ('<a><b></a>', 'not complete')])
def test_our_own_sample_that_cannot_be_read_says_where(work, ours, why):
    with pytest.raises(HTTPException) as refused:
        work[0](request='{"ref": "1"}', ours={'request': ours})
    assert refused.value.status_code == 422 and refused.value.detail.startswith('Our request could not be read.') and why in refused.value.detail


def test_lists_belong_together_when_the_same_is_in_them():
    from app.transformations.structure import alike, collections, plan_loops
    ours = {'credentials': [{'data': 'X9', 'type': 'PIN', 'subType': 'MPIN'}], 'lines': [{'sku': 'A1', 'count': 2}]}
    found, _ = plan_loops({'positions': [{'code': 'A1', 'quantity': 2}]}, collections(ours), False, ours)
    assert found[('positions', 0)]['source'] == ('lines',)
    # A type alone, one small number, or nothing in common is not enough.
    assert not plan_loops({'positions': [{'type': 'Z', 'quantity': 7, 'price': 9}]}, collections(ours), False, ours)[0]
    assert alike({'n': 2}, {'m': 2}) == 0 and alike({'code': 'A1'}, {'sku': 'A1'}) == 1 and alike({}, {'a': 'x'}) == 0
    # A list of words goes with a list of objects only when every item has its word, and not because both have an "en".
    cases = {'cases': [{'no': 'C1', 'language': 'en'}, {'no': 'C2', 'language': 'bn'}]}
    assert not plan_loops({'allowed': ['en', 'fr']}, collections(cases), False, cases)[0]
    assert plan_loops({'numbers': ['C1', 'C2']}, collections(cases), False, cases)[0][('numbers', 0)]['source'] == ('cases',)


@java
def test_elements_of_an_xml_reply_keep_their_names(work):
    reply = '<R><code>0</code><receipt>RC9</receipt><bills><bill><id>1</id></bill><bill><id>2</id></bill></bills></R>'
    side = work[0](response=reply, ours={'response': {'status': 'SUCCESS', 'receipt': 'RC9', 'bills': [{'no': '1'}]}})['sides']['response']
    assert [(row['target_field'], row['source_field'], row.get('missing')) for row in side['rows']] == [('status', '', None), ('receipt', 'R.receipt', None), ('bills.0.no', 'R.bills.bill.0.id', None)]
    assert side['lists'] == [{'target': 'bills', 'each': 'R.bills.bill', 'one': False}] and json.loads(side['test']['output']) == {'status': 'SUCCESS', 'receipt': 'RC9', 'bills': [{'no': '1'}, {'no': '2'}]}


# ------------------------------------------------------------------ what the old page could do as well

@java
def test_what_is_sent_when_the_input_does_not_have_it():
    template = '{\n  "ref": "${body.request.id}",\n  "name": "${(body.request.payer.name?json_string)!""}",\n  "amount": ${(body.request.amount)!"null"}\n}'
    editor = edit(template)
    absent = lambda: {row['target_field']: row.get('absent', '?') for row in describe(editor.now, editor.own_name)}
    assert absent() == {'ref': None, 'name': '', 'amount': ''}
    for change in ({'target': 'name', 'absent': 'No "name"'}, {'target': 'amount', 'absent': '0'}, {'target': 'ref', 'absent': 'NONE'}):
        editor.apply(change)
    assert absent() == {'ref': 'NONE', 'name': 'No "name"', 'amount': '0'} and sent(editor) == {'ref': 'T1', 'name': 'Asha', 'amount': 5}
    assert sent(editor, {'x': 1}) == {'ref': 'NONE', 'name': 'No "name"', 'amount': 0} and editor.said[-1] == 'ref is NONE when id is missing'
    # It stays, however the value is written and wherever it comes from.
    editor.apply({'target': 'name', 'format': 'upper'})
    editor.apply({'target': 'ref', 'source': 'payer.name'})
    assert absent()['name'] == 'No "name"' and absent()['ref'] == 'NONE' and sent(editor)['name'] == 'ASHA'
    editor.apply({'target': 'ref', 'absent': None})
    assert absent()['ref'] is None
    with pytest.raises(Cannot, match='amount is a number, so it cannot be abc'):
        editor.apply({'target': 'amount', 'absent': 'abc'})


@java
def test_only_some_items_of_a_list_are_sent():
    template = '{"items": [\n<#list (body.request.lines)![] as line>{"code": "${(line.sku)!""}"}<#sep>,</#sep></#list>]}'
    codes = lambda editor: [item['code'] for item in sent(editor)['items']]
    for rule, kept in (({'operator': 'eq', 'value': 'B2', 'field': 'lines.0.sku'}, ['B2']), ({'operator': 'not_in', 'value': ['B2', 'C3'], 'field': 'lines.0.sku'}, ['A1']), ({'operator': 'gte', 'value': 5, 'field': 'lines.0.count'}, ['A1']), ({'operator': 'not_exists', 'field': 'lines.0.count'}, [])):
        editor = edit(template, {'target': 'items', 'only': rule})
        # The condition is read back as it was given, so it can be changed again.
        assert codes(editor) == kept and editor.lists() == [{'target': 'items', 'each': 'lines', 'one': False, 'only': rule}], (rule, editor.lists())
        editor.apply({'target': 'items', 'only': None})
        assert codes(editor) == ['A1', 'B2'] and 'only' not in editor.lists()[0] and editor.said[-1] == 'items has all of lines'
    assert edit(template, {'target': 'items', 'only': {'field': 'lines.0.sku', 'operator': 'in', 'value': ['A1', 'X']}}).said == ['items has only those of lines where sku is one of A1, X']
    for rule in ({'field': 'id', 'operator': 'eq', 'value': '1'}, {'field': 'lines.0.sku', 'operator': 'like', 'value': '1'}):
        with pytest.raises(Cannot, match='Choose a field that each of lines has'):
            edit(template, {'target': 'items', 'only': rule})
    own = edit('{"items": [<#list body.request.lines?filter(l -> l.sku?starts_with("A") || l.count == 1) as line>{"code": "${line.sku}"}<#sep>,</#sep></#list>]}')
    assert own.lists()[0]['only']['code'].startswith('l.sku?starts_with')


@java
def test_items_of_an_xml_list_can_be_chosen_too():
    reply = '<R><bills><bill><no>1</no><state>OPEN</state></bill><bill><no>2</no><state>PAID</state></bill></bills></R>'
    given = {'R.bills.bill.0.no': '1', 'R.bills.bill.0.state': 'OPEN', 'R.bills.bill.1.no': '2', 'R.bills.bill.1.state': 'PAID'}
    editor = Editor("<#assign body = xml['child::node()']>\n" + '{"bills": [<#list (body.bills.bill)![] as b>{"no": "${(b.no[0])!""}"}<#sep>,</#sep></#list>]}', 'RESPONSE', 'XML', 'JSON', given)
    editor.apply({'target': 'bills', 'only': {'field': 'R.bills.bill.0.state', 'operator': 'eq', 'value': 'OPEN'}})
    assert editor.lists()[0]['only'] == {'field': 'R.bills.bill.0.state', 'operator': 'eq', 'value': 'OPEN'}, editor.lists()
    assert json.loads(render(editor.template, reply, 'RESPONSE', 'XML')) == {'bills': [{'no': '1'}]}


@java
def test_a_check_says_what_a_person_wants_it_to_say():
    said = {'required': 'id is required', 'length': 'id must have exactly 2 characters', 'min_length': 'id must have at least 2 characters', 'max_length': 'id must have at most 2 characters', 'regex': 'id does not look as it should', 'email': 'id must be an email address', 'enum': 'id must be one of 2'}
    for kind, message in said.items():
        editor = edit(SAMPLE, {'check': {'field': 'id', 'type': kind, **({} if kind in ('required', 'email') else {'value': '2'})}})
        assert [found[3] for found in editor.checks()] == [message]
    editor = edit(SAMPLE, {'check': {'field': 'amount', 'type': 'min', 'value': '10', 'message': 'Pay at least "10"'}})
    with pytest.raises(AssertionError, match='Pay at least'):
        sent(editor)
    for rule, why in (({'type': 'min', 'value': 'ten'}, 'Enter a number'), ({'type': 'length', 'value': '1.5'}, 'whole number'), ({'type': 'regex', 'value': '[0-9'}, 'This pattern cannot be read'), ({'type': 'odd'}, 'Unsupported')):
        with pytest.raises(Cannot, match=why):
            edit(SAMPLE, {'check': {'field': 'amount', **rule}})


def test_the_same_in_words():
    from app.transformations.template_words import Reader
    rows = [{'target_field': 'payment.currency', 'source_field': 'cur', 'kind': 'field'}, {'target_field': 'ref', 'source_field': 'transactionRef', 'kind': 'field'}, {'target_field': 'status', 'source_field': '', 'kind': 'rule'}]
    reader = Reader({'payment.currency': 'KES', 'ref': 'A', 'status': 'OK'}, {'cur': 'KES', 'transactionRef': 'A', 'code': '00'}, rows)
    assert reader.sentence('send KES when currency is missing') == [{'target': 'payment.currency', 'absent': 'KES'}]
    assert reader.sentence('if transactionRef is empty, use "none given"') == [{'target': 'ref', 'absent': 'none given'}]
    assert reader.sentence('when ref is missing send nothing') == [{'target': 'ref', 'absent': ''}]
    assert reader.sentence('status is FAILED when code is missing otherwise OK') == [{'target': 'status', 'rule': {'branches': [{'field': 'code', 'operator': 'not_exists', 'then': 'FAILED'}], 'else': 'OK'}}]
    assert reader.sentence('status is FAILED when code is "missing"')[0]['rule']['branches'][0]['value'] == 'missing'


@java
def test_headers_and_additional_properties_without_a_request_of_our_own(work):
    """Our standard API is used, and the partner's fields can be filled from what comes along with it."""
    partner = json.dumps({'reference': 'PP-1', 'amount': 1500, 'countryCode': 'RW', 'partnerCode': 'KILIMA'})
    ours = json.dumps({'inputRequest': '', 'inputHeaders': {'x-country': 'RW'}, 'additionalProperties': {'partnerCode': 'KILIMA'}})
    built = work[0](request=partner, ours={'request': ours})
    rows = {row['target_field']: row for row in built['sides']['request']['rows']}
    assert built['preset'] and rows['partnerCode']['source_field'] == 'addProps.partnerCode' and rows['partnerCode']['value'] == 'KILIMA', rows['partnerCode']
    assert built['sides']['request']['headers'] == {'x-country': 'RW'} and rows['reference']['source_field'] == 'txn.ref'


def test_code_and_message_go_along_when_the_condition_of_the_status_changes():
    """All three depend on the same condition. Changing only one of them would answer SUCCESS with 400."""
    when = lambda yes, no: f'<#if ((body.rc)?? && (body.rc?string == "00"))>"{yes}"<#else>"{no}"</#if>'
    template = LOAD + '{"status": ' + when('SUCCESS', 'FAILED') + ', "code": ' + when('200', '400') + ', "message": ' + when('Success', 'Failed') + ', "colour": ' + when('green', 'red') + '}'
    editor = Editor(template, 'RESPONSE', 'JSON', 'JSON', {'rc': '00', 'error': ''})
    rules = lambda: {row.target: row.rule for row in editor.now.rows}
    editor.apply({'target': 'status', 'rule': {'branches': [{'field': 'rc', 'operator': 'in', 'value': ['00', '08'], 'then': 'SUCCESS'}], 'else': 'FAILED'}})
    assert [rules()[name]['branches'][0]['operator'] for name in ('status', 'code', 'message', 'colour')] == ['in', 'in', 'in', 'eq'] and editor.said == ['status now depends on rc, and code and message with it']
    # The other way round, FAILED comes first.
    editor.apply({'target': 'status', 'rule': {'branches': [{'field': 'error', 'operator': 'ne', 'value': '', 'then': 'FAILED'}], 'else': 'SUCCESS'}})
    assert (rules()['code']['branches'][0]['then'], rules()['code']['else'], rules()['message']['else']) == ('400', '200', 'Success')
    # A message of its own is changed alone.
    editor.apply({'target': 'message', 'rule': {'branches': [{'field': 'rc', 'operator': 'eq', 'value': '01', 'then': 'Try again'}], 'else': 'Success'}})
    assert rules()['status']['branches'][0]['field'] == 'error' and editor.said[-1] == 'message now depends on rc'
    editor.apply({'target': 'status', 'rule': {'branches': [{'field': 'rc', 'operator': 'eq', 'value': '00', 'then': 'SUCCESS'}], 'else': 'FAILED'}})
    assert rules()['message']['branches'][0]['value'] == '01' and rules()['code']['branches'][0]['value'] == '00'
