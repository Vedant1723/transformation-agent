"""Trying a template with an input of your own, and with inputs that are worth trying."""
import json

import pytest

from app.schemas.workbench import Part, TestInput, TryRequest
from app.services import template_tests
from test_smart_templates import java, part_of, work  # noqa: F401

LOAD = '<#assign body = JsonUtils.getJsonAsMap(input)>\n'
SAMPLE = {'canal': 'USSD', 'externalRef': 'PP-1', 'telephone': '+243990000000', 'montant': 1500, 'devise': 'CDF', 'nom': 'Jane Doe', 'compteur': '5550001112', 'dateOperation': '22/12/2026'}
REPLY = {'codeRetour': '00', 'libelle': 'Succes', 'numeroRecu': 'RC-1', 'token': '1234-5678'}
CARELESS = LOAD + '''<#if !(body.request.payer.msisdn)?has_content><#stop "payer.msisdn is required"></#if>
{
  "ref": "${body.request.txn.ref}",
  "msisdn": "${body.request.payer.msisdn}",
  "amount": "${body.request.txn.amount}",
  "name": "${body.request.payer.name!}",
  "note": "${body.request.note}",
  "lines": [<#list body.request.lines as l>{"code": "${l.code}"},</#list>]
}'''
OURS = {'payer': {'msisdn': '0788', 'name': 'Jane Doe'}, 'txn': {'ref': 'R1', 'amount': 1500}, 'note': 'Bill for May', 'lines': [{'code': 'A'}, {'code': 'B'}]}


def inputs(part):
    return template_tests.run(TryRequest(part=part))['inputs']


def runs(part, *some):
    return template_tests.run(TryRequest(part=part, inputs=[TestInput(**one) for one in some]))['runs']


def told(part):
    """{name: (is it as it should be, what it says)} of every suggested input."""
    some = inputs(part)
    return {one['name']: (ran['ok'], ran['said']) for one, ran in zip(some, runs(part, *some), strict=True)}


def mended(part):
    """The first suggestion of every input that does not work, as the page does it, until nothing is suggested any more."""
    for _ in range(5):
        found, text = {}, part.template
        for one in runs(part, *inputs(part)):
            if one['ok'] is not True and one['fixes']:
                found.setdefault((one['fixes'][0]['start'], one['fixes'][0]['end']), one['fixes'][0])
        if not found:
            break
        for (start, end), fix in sorted(found.items(), reverse=True):
            assert text[start:end] == fix['before']
            text = text[:start] + fix['after'] + text[end:]
        part = part.model_copy(update={'template': text})
    return part


@java
def test_what_was_built_stands_every_input_that_is_worth_trying(work):
    built = work[0](request=json.dumps(SAMPLE), response=json.dumps(REPLY))['sides']
    sent, answered = told(part_of(built['request'])), told(part_of(built['response']))
    assert all(ok for ok, _ in [*sent.values(), *answered.values()]), (sent, answered)
    assert sent['Without ref'][1] == 'Nothing is sent without it' and sent['Without customerName'] == (True, 'Works, and nom is empty')
    assert {'The sample', 'total is 1234567', 'Quotes, & and < in customerName', 'Without accountNumber'} <= set(sent)
    # A refusal of the partner is no success.
    assert answered['codeRetour is 99'] == (True, 'Works') and answered['Without numeroRecu'][1] == 'Works, and txnRes.partnerResponse.numeroRecu and txnRes.authCode are empty'


@java
def test_what_would_go_wrong_one_day_is_found_and_put_right():
    part = Part(template=CARELESS, source=OURS)
    found = told(part)
    assert found['The sample'] == (False, 'The output is not valid JSON, see line 7 of what it writes')
    assert found['lines is empty'][0] and found['Stopped: payer.msisdn is required'] == (True, 'Stopped, as it should be')
    better = mended(part)
    assert all(ok for ok, _ in told(better).values()), told(better)
    assert '<#setting number_format="computer">' in better.template and '<#sep>,</#sep>' in better.template and better.template.count('?json_string') >= 2
    # What was right stays right: with the sample it writes what was meant.
    assert json.loads(runs(better, {'source': json.dumps(OURS)})[0]['output']) == {'ref': 'R1', 'msisdn': '0788', 'amount': '1500', 'name': 'Jane Doe', 'note': 'Bill for May', 'lines': [{'code': 'A'}, {'code': 'B'}]}


@java
def test_a_missing_field_is_for_a_person_to_judge():
    part = Part(template=LOAD + '{"zone": "${body.request.zone}", "ref": "${body.request.txn.ref}"}', source={'zone': 'N', 'txn': {'ref': 'R1'}})
    some = {one['name']: one for one in inputs(part)}
    zone, ref = runs(part, some['Without zone'], some['Without ref'])
    assert (zone['ok'], zone['said']) == (None, 'It fails when zone is missing') and zone['fixes'][0]['title'] == 'Leave it empty when zone is missing'
    assert (ref['ok'], ref['said'], ref['fixes']) == (True, 'Nothing is sent without it', [])


def test_a_renderer_that_does_not_say_what_was_missing(monkeypatch):
    """Which words a failure comes with is not ours to choose."""
    part = Part(template=LOAD + '{"zone": "${body.request.zone}", "ref": "${body.request.txn.ref}"}', source={'zone': 'N', 'txn': {'ref': 'R1'}})
    failed = lambda why: monkeypatch.setattr(template_tests.sculpt, 'render', lambda *_: {'status': 'failed', 'error': why, 'output': '', 'note': ''})
    zone = {'source': '{}', 'expect': {'kind': 'missing', 'field': 'zone', 'key': False}}
    failed('Template processing failed')
    one = runs(part, zone)[0]
    assert (one['ok'], one['said']) == (None, 'It fails when zone is missing') and one['fixes'][0]['before'] == '${body.request.zone}' and one['fixes'][0]['after'] == '${(body.request.zone)!}'
    failed('Syntax error in line 3')
    assert runs(part, zone)[0]['ok'] is False


@java
def test_an_input_of_your_own():
    part = Part(template=CARELESS.replace(',</#list>', '<#sep>,</#sep></#list>').replace('{\n', '<#if (body.request.txn.amount?c)?number lt 100><#stop "The amount is too small"></#if>\n{\n', 1), source=OURS)
    ours = lambda **more: json.dumps({**OURS, **more})
    small, big, broken, empty, short = runs(part, {'id': 'a', 'source': ours(txn={'ref': 'R1', 'amount': 50})}, {'id': 'b', 'source': ours(txn={'ref': 'R2', 'amount': 500})}, {'source': '{"payer": '}, {'source': ''}, {'source': '{"payer": {"msisdn": "0788"}, "txn": {"ref": "R1", "amount": 500}}'})
    assert (small['id'], small['status'], small['ok'], small['said']) == ('a', 'stopped', True, 'Stopped by a check: The amount is too small')
    assert big['ok'] and json.loads(big['output'])['ref'] == 'R2' and not big['error']
    assert (broken['ok'], broken['said'], broken['fixes']) == (False, 'The input is not valid JSON, see line 1', []) and empty['said'] == 'The input is empty.'
    assert short['ok'] is False and short['said'] == 'note is missing in the input'


@java
def test_headers_and_additional_properties_of_an_input_are_used():
    part = Part(template=LOAD + '{"country": "${(headers["x-country"])!""}", "partner": "${(body.addProps.partnerCode)!""}"}', source={'a': 1})
    one = runs(part, {'source': '{"a": 1}', 'headers': {'x-country': 'RW'}, 'properties': {'partnerCode': 'KILIMA'}})[0]
    assert json.loads(one['output']) == {'country': 'RW', 'partner': 'KILIMA'}


@java
def test_conditions_and_xml():
    part = Part(direction='RESPONSE', source_format='XML', source='<R><code>00</code><receipt>RC 9 x</receipt></R>', template="<#assign body = xml['child::node()']>\n" + '{"status": "<#if (body.code[0]!"") == "00">SUCCESS<#elseif (body.code[0]!"") == "01">PENDING<#else>FAILED</#if>", "receipt": "${(body.receipt[0]?json_string)!}"}')
    found = told(part)
    assert all(ok for ok, _ in found.values()) and {'code is 01', 'code is 99', 'Without receipt'} <= set(found), found
    # A rule that is wrong is noticed, whatever the template says about it.
    ran = runs(part, {'source': '<R><code>01</code></R>', 'expect': {'kind': 'works', 'fields': {'status': 'SUCCESS'}}})[0]
    assert (ran['ok'], ran['said']) == (False, 'status is PENDING, not SUCCESS')


def test_a_template_is_needed_and_the_number_of_inputs_is_limited():
    from fastapi import HTTPException
    from pydantic import ValidationError
    with pytest.raises(HTTPException) as error:
        template_tests.run(TryRequest(part=Part(template=' ')))
    assert error.value.status_code == 422 and 'no template' in error.value.detail
    with pytest.raises(ValidationError):
        TryRequest(part=Part(template='x'), inputs=[TestInput()] * 41)


@java
def test_a_field_in_a_list_is_called_like_in_the_table():
    part = Part(template=LOAD + '{"lines": [<#list body.request.lines as l>{"code": "${(l.code)!}", "n": "${(l.no)!}"}<#sep>,</#sep></#list>]}', source={'lines': [{'code': 'A', 'no': '1'}, {'code': 'B', 'no': '2'}]})
    names = [one['name'] for one in inputs(part)]
    assert 'Without lines[].code' in names and 'lines is empty' in names and 'lines has 3 items' in names, names
