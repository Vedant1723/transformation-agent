"""Inputs and templates that are not as neat as a sample in a document. Each of these went wrong once."""
import json
import os

import pytest
from fastapi import HTTPException

from app.schemas.workbench import ChangeRequest, Part, TestInput, TryRequest
from app.services import template_tests, template_work
from app.transformations import matching
from app.transformations.template_edit import Cannot, Editor

java = pytest.mark.skipif(os.getenv('RUN_JAVA_ACCEPTANCE') != '1', reason='needs the Java FreeMarker renderer')
LOAD = '<#assign body = JsonUtils.getJsonAsMap(input)>\n'
IF_THERE = lambda field: {'branches': [{'field': field, 'operator': 'exists', 'then': 'yes'}], 'else': 'no'}


def part(template, source, direction='REQUEST', of='JSON', to='JSON', **more):
    return Part(direction=direction, source_format=of, target_format=to, template=template, source=source if isinstance(source, str) else json.dumps(source), **more)


def change(one, *changes):
    return template_work.change(ChangeRequest(part=one, changes=list(changes)))


def row(view, target):
    return next(one for one in view['rows'] if one['target_field'] == target)


def out(view):
    assert view['test']['status'] == 'passed', view['test']['error'] + view['template']
    return json.loads(view['test']['output'])


# ------------------------------------------------------------------ names

ISO = part(LOAD + '{\n  "code": "${(body["39"])!}",\n  "ref": "x"\n}', '0=0210\n37=R-1\n39=00', 'RESPONSE', 'ISO')


@java
def test_field_39_of_an_iso_answer_is_no_place_in_a_list():
    view = change(ISO, {'target': 'ref', 'source': '37'})
    assert out(view) == {'code': '00', 'ref': 'R-1'} and row(view, 'ref')['source_field'] == '37'
    view = change(ISO, {'target': 'ref', 'rule': {'branches': [{'field': '39', 'operator': 'eq', 'value': '00', 'then': 'OK'}], 'else': 'NO'}})
    assert out(view)['ref'] == 'OK' and row(view, 'ref')['rule_text'] == 'OK when 39 is 00, otherwise NO'
    assert out(change(ISO, {'check': {'field': '37', 'type': 'required'}}))
    ran = template_tests.run(TryRequest(part=ISO, inputs=[TestInput(**one) for one in template_tests.run(TryRequest(part=ISO))['inputs']]))['runs']
    assert ran and all(one['ok'] for one in ran)


SOAP = '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><r:Resp xmlns:r="urn:r"><r:status>OK</r:status><r:receipt>RC1</r:receipt></r:Resp></s:Body></s:Envelope>'
RECEIPT = '{http://schemas.xmlsoap.org/soap/envelope/}Envelope.{http://schemas.xmlsoap.org/soap/envelope/}Body.{urn:r}Resp.{urn:r}receipt'


@java
def test_names_with_namespaces_in_conditions_and_texts():
    one = part("<#assign body = xml['child::node()']>\n" + '{"a": "1", "b": "2"}', SOAP, 'RESPONSE', 'XML')
    view = change(one, {'target': 'a', 'rule': IF_THERE(RECEIPT)}, {'target': 'b', 'source': '@text:No. {%s}.' % RECEIPT})
    assert out(view) == {'a': 'yes', 'b': 'No. RC1.'} and row(view, 'a')['rule_text'] == 'yes when receipt is there, otherwise no'


@java
@pytest.mark.parametrize('source, field', [({'resp.code': '00'}, 'resp.code'), ({'response code': '00'}, 'response code'), ({'data': {'receipt.no': '00'}}, 'data.receipt.no'), ({'codes': {'00': '00'}}, 'codes.00'), ({'1st': '00'}, '1st')])
def test_names_with_dots_spaces_and_digits(source, field):
    one = part(LOAD + '{"a": "1", "b": "2"}', source, 'RESPONSE')
    view = change(one, {'target': 'a', 'source': field}, {'target': 'b', 'rule': IF_THERE(field)})
    assert out(view) == {'a': '00', 'b': 'yes'} and row(view, 'b')['kind'] == 'rule'


# ------------------------------------------------------------------ lists

@java
def test_a_condition_inside_a_list_is_read_back():
    one = part(LOAD + '{"items": [<#list body.request.lines as l>{"c": "${l.sku}"}<#sep>,</#list>], "codes": [<#list body.request.lines as l>"${l.sku}"<#sep>,</#list>]}', {'lines': [{'sku': 'A'}, {'sku': ''}]})
    for target in ('items.0.c', 'codes.0'):
        view = change(one, {'target': target, 'rule': IF_THERE('lines.0.sku')})
        found = out(view)
        assert ([item['c'] for item in found['items']] if target[0] == 'i' else found['codes']) == ['yes', 'no'] and row(view, target)['rule_text'] == 'yes when sku is there, otherwise no'


def test_an_answer_that_is_wrapped_in_a_list_tells_how_it_went():
    named = lambda sample: {'.'.join(map(str, path)): (path, value) for path, value in template_work.leaves(sample)}
    assert matching.indicator(named({'result': [{'code': '00', 'receipt': 'R'}]})) == ('result.0.code', '00')
    # One of several, or beside something else, it is about that item only.
    assert matching.indicator(named({'result': [{'code': '00'}, {'code': '00'}]})) is None
    assert matching.indicator(named({'id': '1', 'bills': [{'status': 'SUCCESS'}]})) is None


def test_the_response_code_of_an_iso_answer_tells_how_it_went():
    assert matching.indicator({name: ((name,), value) for name, value in {'0': '0210', '37': 'R-1', '39': '00'}.items()}) == ('39', '00')


def test_a_list_at_the_top_says_what_to_do():
    with pytest.raises(ValueError, match='Leave one of its entries'):
        template_work.normalize('[{"a": 1}]', 'JSON')


# ------------------------------------------------------------------ values

@java
def test_true_and_false_can_be_written_without_a_setting():
    one = part(LOAD + '{"a": "1", "b": "2"}', {'paid': True})
    assert out(change(one, {'target': 'a', 'source': 'paid'}, {'target': 'b', 'source': '@text:paid: {paid}'})) == {'a': 'true', 'b': 'paid: true'}


@java
@pytest.mark.parametrize('code', ['${body.request.n?c}', '${body.request.n}', '${body.request.n?string("0.00")}', '${body.request.lines?size}'])
def test_a_field_of_another_kind_is_not_written_like_the_number_before(code):
    one = part(LOAD + '{"a": %s, "b": "x"}' % code, {'n': 15, 'name': 'Jane "J"', 'phone': '0712', 'lines': [1, 2]})
    assert out(change(one, {'target': 'a', 'source': 'name'})) == {'a': 'Jane "J"', 'b': 'x'}
    assert out(change(one, {'target': 'a', 'source': 'phone'}))['a'] in ('0712', '712.00')  # With two decimals, where someone asked for them.


@java
def test_a_line_break_does_not_end_a_field_of_an_iso_message():
    one = part(LOAD + '0=0200\n48=x', {'note': 'first\nsecond'}, to='ISO')
    assert change(one, {'target': '48', 'source': 'note'})['test']['output'].splitlines()[-1] == '48=first second'


def test_ok_beside_OK_does_not_make_every_message_small():
    from app.transformations.conversions import propose
    assert propose('ok', 'OK', ('message',), ('message',)) is None and propose('kes', 'KES', ('currency',), ('currency',)) == ('lower', True)


# ------------------------------------------------------------------ a template that works keeps working

@java
def test_a_field_goes_with_its_comma_although_there_is_a_comment_between():
    one = part(LOAD + '{\n  "a": "1", <#-- the first -->\n  <#-- the last -->\n  "b": "2"\n}', {'x': 1})
    view = change(one, {'target': 'b', 'remove': True})
    assert out(view) == {'a': '1'} and '<#-- the first -->' in view['template']


@java
@pytest.mark.parametrize('template, target', [
    ('{\n "a": "1"\n <#if body.request.x??>, "b": "2"</#if>\n}', 'a'),
    ('<#macro f n v>"${n}": "${v}"</#macro>{<@f n="a" v="1"/>, "b": "2"}', 'a'),
])
def test_nothing_is_removed_that_the_rest_counts_on(template, target):
    with pytest.raises(HTTPException) as said:
        change(part(LOAD + template, {'x': '1'}), {'target': target, 'remove': True})
    assert said.value.status_code == 422 and 'code' in said.value.detail


def test_a_field_of_an_iso_message_has_a_number():
    for wrong in ({'target': '48', 'rename': 'note'}, {'add': 'note', 'source': '=1'}, {'add': '129', 'source': '=1'}):
        with pytest.raises(Cannot, match='from 0 to 128'):
            Editor('0=0200\n48=x', 'REQUEST', 'JSON', 'ISO', {}, {}).apply(wrong)


# ------------------------------------------------------------------ trying it

@java
def test_a_number_with_a_comma_in_json_is_put_right():
    one = part(LOAD + '{"n": ${body.request.n}}', {'n': 1500})
    ran = template_tests.run(TryRequest(part=one, inputs=[TestInput(id='1', source=one.source)]))['runs'][0]
    assert ran['ok'] is False and ran['fixes'][0]['title'].startswith('Write numbers without commas')
    assert out(template_work.view(one.model_copy(update={'template': ran['fixes'][0]['after'] + one.template}))) == {'n': 1500}


@java
def test_the_mark_that_windows_puts_in_front_is_ignored():
    one = part(LOAD + '{"x": "${body.request.x}"}', '\ufeff{"x": "1"}')
    assert out(template_work.view(one)) == {'x': '1'}
    assert template_tests.run(TryRequest(part=one, inputs=[TestInput(id='1', source='\ufeff{"x": "2"}')]))['runs'][0]['output'] == '{"x": "2"}'
