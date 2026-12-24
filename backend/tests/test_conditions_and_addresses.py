"""Conditions (typed, found by themselves, with the HTTP status), test cases of one's own, and the address of the partner."""
import json
import os

import pytest

from app.biller_ai import sculpt
from app.schemas.workbench import ChangeRequest, Part, TestInput, TryRequest
from app.services import template_tests, template_work
from app.services.template_work import _named
from app.transformations import business_conditions, condition_ideas, http_status
from app.transformations.document_parser import parse_document
from app.transformations.template_edit import Cannot, Editor, shown_checks
from app.transformations.template_outline import conditions, describe

java = pytest.mark.skipif(os.getenv('RUN_JAVA_ACCEPTANCE') != '1', reason='needs the Java FreeMarker renderer')
HTTP = 'addProps.httpStatusCode'


# ------------------------------------------------------------------ the address of the partner

BLOCK = '```\n'
ADDRESSES = {
    'full url': ('', 'POST https://api.volta.com/v1/pay', 'https://api.volta.com/v1/pay'),
    'base url para': ('Base URL: https://api.volta.com/v1', 'POST /pay', 'https://api.volta.com/v1/pay'),
    'base url own line': ('Base URL\n\nhttps://api.volta.com/v1', 'POST /pay', 'https://api.volta.com/v1/pay'),
    'domain word': ('Domain: api.volta.com', 'POST /v1/pay', 'https://api.volta.com/v1/pay'),
    'domain https': ('Domain: https://api.volta.com', 'URL: /v1/pay', 'https://api.volta.com/v1/pay'),
    'host': ('Host: https://api.volta.com', 'Endpoint: /v1/pay\nMethod: POST', 'https://api.volta.com/v1/pay'),
    'env table': ('| Environment | URL |\n|---|---|\n| UAT | https://uat.volta.com/api |\n| Production | https://api.volta.com/api |', 'POST /pay', 'https://uat.volta.com/api/pay'),
    'env lines': ('Sandbox: https://sandbox.volta.com\n\nProduction: https://api.volta.com', 'POST /v1/pay', 'https://sandbox.volta.com/v1/pay'),
    'test url': ('Test URL: https://test.volta.com:8443/gw', 'Path: /pay', 'https://test.volta.com:8443/gw/pay'),
    'ip': ('Server: http://10.20.30.40:8080', 'POST /pay', 'http://10.20.30.40:8080/pay'),
    'prose': ('All requests are sent to https://api.volta.com/v1 over TLS.', 'POST /pay', 'https://api.volta.com/v1/pay'),
    'prose endpoint': ('The API is available at https://api.volta.com.', 'API: /v1/pay', 'https://api.volta.com/v1/pay'),
    'variable': ('Base URL: https://api.volta.com/v1', 'POST {{baseUrl}}/pay', 'https://api.volta.com/v1/pay'),
    'variable2': ('BASE_URL = https://api.volta.com/v1', 'POST {BASE_URL}/pay', 'https://api.volta.com/v1/pay'),
    'variable3': ('Base URL: https://api.volta.com/v1', 'POST <base_url>/pay', 'https://api.volta.com/v1/pay'),
    'no slash': ('Base URL: https://api.volta.com/v1/', 'Endpoint: pay', 'https://api.volta.com/v1/pay'),
    'only base': ('Base URL: https://api.volta.com/v1/pay', '', 'https://api.volta.com/v1/pay'),
    'overlap': ('Base URL: https://api.volta.com/v1', 'POST /v1/pay', 'https://api.volta.com/v1/pay'),
    'url after': ('', 'Endpoint URL: https://api.volta.com/v1/pay', 'https://api.volta.com/v1/pay'),
    'www': ('Base URL: api.volta.com/v1', 'POST /pay', 'https://api.volta.com/v1/pay'),
    'only path': ('', 'POST /pay', None),
    'none': ('', '', None),
}


def volta(before, line, name='Pay Bill'):
    sample = lambda text: BLOCK + text + '\n' + BLOCK
    text = f'# Volta API\n\n{before}\n\n## 1. {name}\nPays a bill.\n\n{line}\n\nRequest:\n\n' + sample('{"meterNo":"1","amount":5}') + '\nResponse:\n\n' + sample('{"status":"00","receiptNo":"R"}')
    return parse_document('volta.md', text.encode())


@pytest.mark.parametrize('before, line, whole', ADDRESSES.values(), ids=ADDRESSES)
def test_every_api_gets_its_whole_address(before, line, whole):
    found = volta(before, line)['operations'][0]
    if whole:
        assert (found['url'], found.get('dummyUrl')) == (whole, None)
    else:
        assert found['dummyUrl'] and found['url'].startswith('https://dummy.partner.example/') and 'dummy' in found['addressNote']


def test_both_domains_are_there_to_choose_from_and_the_one_for_tests_comes_first():
    assert volta('Production: https://api.volta.com\n\nUAT: https://uat.volta.com', 'POST /pay')['domains'] == [{'label': 'UAT', 'url': 'https://uat.volta.com'}, {'label': 'Production', 'url': 'https://api.volta.com'}]


@pytest.mark.parametrize('host, url', [('41.0.0.10:8080', 'http://41.0.0.10:8080/pay'), ('api.volta.com', 'https://api.volta.com/pay')])
def test_http_or_https_is_said_to_be_a_guess_where_the_document_has_neither(host, url):
    found = volta('', f'Endpoint: {host}/pay')['operations'][0]
    assert (found['url'], 'is a guess' in found['addressNote']) == (url, True)


def test_the_dummy_domain_is_configuration(monkeypatch):
    monkeypatch.setenv('PARTNER_DUMMY_URL', 'https://to-do.example/')
    assert volta('', 'POST /v1/pay')['operations'][0]['url'] == 'https://to-do.example/v1/pay'


# ------------------------------------------------------------------ conditions: written, read back, and run

RULES = [
    {'branches': [{'field': 'phone', 'operator': 'exists', 'from': 'phone'}], 'else': '', 'else_from': 'alt.phone'},
    {'branches': [{'field': 'phone', 'operator': 'exists', 'from': 'phone', 'format': 'phone:+254'}], 'else': 'none'},
    {'branches': [{'field': 'amount', 'operator': 'gt', 'value': 1000, 'then': 'HIGH'}], 'else': 'LOW'},
    {'branches': [{'field': 'amount', 'operator': 'eq', 'value': '1500', 'then': 'X'}], 'else': 'Y'},
    {'branches': [{'field': 'amount', 'operator': 'in', 'value': ['1500', '20'], 'then': 'X'}], 'else': 'Y'},
    {'branches': [{'field': 'code', 'operator': 'eq', 'value': '00', 'also': [{'field': 'amount', 'operator': 'exists'}, {'field': 'alt.phone', 'operator': 'ne', 'value': '1'}], 'then': 'OK'}, {'field': 'code', 'operator': 'in', 'value': ['01', '02'], 'then': 'WAIT'}], 'else': 'BAD'},
    {'branches': [{'field': 'code', 'operator': 'eq', 'value': '99', 'also': [{'field': 'empty', 'operator': 'not_exists'}], 'any': True, 'then': 'OK'}], 'else': 'BAD'},
    {'branches': [{'field': 'empty', 'operator': 'exists', 'then': 'there'}], 'else': 'gone'},
    {'branches': [{'field': 'nothere', 'operator': 'exists', 'from': 'nothere'}], 'else': 'dflt'},
    {'branches': [{'field': 'code', 'operator': 'not_in', 'value': ['00'], 'then': 'a "q" & <b>'}], 'else': 'fine "q"'},
    {'branches': [{'field': 'code', 'operator': 'exists', 'from': 'amount'}], 'else': '0'},
]
BY_HTTP = [
    {'branches': [{'field': HTTP, 'operator': 'gte', 'value': 400, 'then': 'FAILED'}, {'field': 'code', 'operator': 'eq', 'value': '00', 'then': 'SUCCESS'}], 'else': 'FAILED2'},
    {'branches': [{'field': HTTP, 'operator': 'in', 'value': ['500', '502'], 'also': [{'field': 'code', 'operator': 'exists'}], 'then': 'RETRY'}], 'else': 'OK'},
    {'branches': [{'field': HTTP, 'operator': 'eq', 'value': '200', 'then': 'A'}], 'else': 'B'},
]
SAMPLES = {
    'JSON': '{"phone":"0712345678","amount":1500,"code":"00","empty":"","alt":{"phone":"0799"}}',
    'XML': '<r><phone>0712345678</phone><amount>1500</amount><code>00</code><empty/><alt><phone>0799</phone></alt></r>',
}
TEMPLATES = {'JSON': '{\n  "x": "v",\n  "y": "1"\n}', 'XML': '<o><x>v</x><y>1</y></o>', 'ISO': '3=v\n4=5'}


@java
@pytest.mark.parametrize('to', TEMPLATES)
@pytest.mark.parametrize('of', SAMPLES)
@pytest.mark.parametrize('direction', ['REQUEST', 'RESPONSE'])
def test_a_condition_does_what_it_says_and_is_read_back(direction, of, to):
    given, target = _named(SAMPLES[of], of), {'JSON': 'x', 'XML': 'o.x', 'ISO': '3'}[to]
    load = "xml['child::node()']" if of == 'XML' else 'JsonUtils.getJsonAsMap(input)'
    values = {**given, HTTP: 502}
    for rule in RULES + (BY_HTTP if direction == 'RESPONSE' else []):
        rule = business_conditions.renamed(json.loads(json.dumps(rule)), lambda name: name if name == HTTP or of == 'JSON' else 'r.' + name)
        editor = Editor(f'<#assign body = {load}>\n' + TEMPLATES[to], direction, of, to, dict(given), {})
        editor.apply({'target': target, 'rule': rule})
        back = next(row for row in describe(editor.now, editor.own_name) if row['target_field'] == target)['rule']
        assert business_conditions.same_tests(back, rule) and [b.get('from') for b in back['branches']] == [b.get('from') for b in rule['branches']], (rule, back)
        fixed, source = business_conditions.chosen(rule, values.get)
        wanted = '+254712345678' if any(b.get('format') for b in rule['branches']) else given.get(source) if source else fixed
        done = sculpt.render(editor.template, direction, SAMPLES[of], {}, {'httpStatusCode': 502}, of, to)
        assert (done['status'], str(_named(done['output'], to).get(target))) == ('passed', str(wanted)), (business_conditions.in_words(rule), done)


def test_a_field_that_is_only_sent_when_it_is_there_is_shown_as_the_field():
    template = '<#assign body = JsonUtils.getJsonAsMap(input)>\n{"mail": <#if (body.request.email)?has_content>"${body.request.email?json_string}"<#else>""</#if>, "x": <#if (body.request.email)?has_content>"${body.request.email?json_string}"<#else>"none"</#if>}'
    rows = {row['target_field']: row for row in template_work.view(Part(direction='REQUEST', source_format='JSON', target_format='JSON', template=template, source='{"email": "a@b.c"}'))['rows']}
    assert [(rows[name]['kind'], rows[name]['source_field']) for name in ('mail', 'x')] == [('field', 'email'), ('rule', '')]


@pytest.mark.parametrize('code, asked', {
    'body.code!="00"': ('ne', '00'), '(body.code)!="00"': ('ne', '00'), 'body.code! == "00"': ('eq', '00'), '((body.code)!"") == "00"': ('eq', '00'),
    '["00","01"]?seq_contains(body.code)': ('in', ['00', '01']), '(body.code?number) gt 100': ('gt', 100), '(body.code!0)?number gt 100': ('gt', 100),
    '(body.code >= 100)': ('gte', 100), 'body.code': ('eq', 'true'), '(body.code!false)': ('eq', 'true'), '!body.code': ('eq', 'false'),
    # Where a missing field would fulfil it, it is not one of ours.
    '(body.code!0)?number == 0': None, '!(body.code!false)': None, 'body.code!="00" == "00"': None,
}.items())
def test_every_way_to_write_a_condition_is_read_as_what_it_means(code, asked):
    found = conditions(code)
    assert (found[0][0][1:] if found else None) == asked


@pytest.mark.parametrize('rule', [
    {'branches': [], 'else': 'x'},
    {'branches': [{'field': 'a', 'operator': 'gt', 'value': 'many', 'then': '1'}], 'else': ''},
    {'branches': [{'field': '', 'operator': 'eq', 'value': '1', 'then': '1'}], 'else': ''},
    {'branches': [{'field': 'a', 'operator': 'looks like', 'value': '1', 'then': '1'}], 'else': ''},
])
def test_a_condition_that_is_not_complete_is_refused(rule):
    with pytest.raises(ValueError):
        business_conditions.check(rule)


# ------------------------------------------------------------------ conditions that the document says

ROWS = [{'target_field':t,'source_field':s,'kind':'field'} for t,s in [('cardNumber','payer.card'),('paymentMode','payment.mode'),('currency','amount.currency'),('phone','payer.phone'),('email','payer.email'),('bankCode','bank.code'),('ref','txn.id')]]
SAID = [
    ('cardNumber', 'Required when paymentMode is CARD', 'payment.mode eq CARD'),
    ('cardNumber', 'Mandatory if paymentMode = "CARD" or "VISA"', 'in'),
    ('bankCode', 'Conditional. Only required if the paymentMode is BANK', 'eq'),
    ('phone', 'Customer phone. Required if email is not provided', ''),
    ('currency', 'Currency code. Default KES', 'exists'),
    ('currency', 'ISO currency, defaults to UGX.', 'exists'),
    ('currency', 'If not given, KES is used', 'exists'),
    ('currency', 'Devise. Par défaut XAF', 'exists'),
    ('bankCode', 'Only sent when paymentMode is BANK', 'eq'),
    ('ref', 'The status when paid is PAID', ''),
    ('phone', 'For NAIROBI customers only', ''),
    ('currency', 'Default value: "TZS"', 'exists'),
    ('bankCode', 'Mandatory for paymentMode BANK', 'eq'),
    ('bankCode', 'Obligatoire si paymentMode est BANK', 'eq'),
    ('phone', 'The phone number of the customer', ''),
    ('ref', 'Your unique reference. Required.', ''),
    ('phone', 'Required when the customer pays by mobile', ''),
    ('email', 'Optional', ''),
    ('phone', 'Only sent if email is not provided', 'not_exists'),
    ('cardNumber', 'Required if paymentMode is not CASH', 'ne'),
    ('currency', 'Default: null', ''),
    ('phone', 'Required if no email is provided', ''),
    ('bankCode', 'Required only for BANK payments', ''),
    ('bankCode', 'Bank code (when paymentMode is BANK)', 'eq'),
]


@pytest.mark.parametrize('name, said, wanted', SAID, ids=[one[1] for one in SAID])
def test_a_condition_is_taken_from_what_the_document_says(name, said, wanted):
    found = [one for one in condition_ideas.from_document([{'name': name, 'description': said}], ROWS).get(name, []) if 'rule' in one]
    assert bool(found) == bool(wanted)
    if wanted:
        assert all(word in str(found[0]['rule']) for word in wanted.split())


def test_a_condition_is_said_as_short_as_it_can_be():
    there = {'field': 'txn.ref', 'operator': 'exists', 'from': 'txn.ref'}
    assert business_conditions.in_words({'branches': [there], 'else': '', 'else_from': 'externalId'}) == 'ref, or externalId when it is missing'
    assert business_conditions.in_words({'branches': [{'field': HTTP, 'operator': 'gte', 'value': 400, 'then': 'FAILED'}, there], 'else': ''}) == 'FAILED when HTTP status is at least 400, ref when ref is there, otherwise empty'


def test_only_what_the_document_is_sure_of_is_added_by_itself():
    sure = lambda name, said: condition_ideas.from_document([{'name': name, 'description': said}], ROWS)[name][0]['sure']
    assert [sure('currency', 'Default KES'), sure('bankCode', 'Only sent when paymentMode is BANK'), sure('cardNumber', 'Required when paymentMode is CARD')] == [True, True, False]


# ------------------------------------------------------------------ checks that depend on a condition

PAYER = {'JSON': '{"mode":"CARD","card":"","phone":"","email":"","amount":1500,"code":"00"}', 'XML': '<r><mode>CARD</mode><card/><phone/><email/><amount>1500</amount><code>00</code></r>'}
CARD = {'field': 'mode', 'operator': 'eq', 'value': 'CARD'}
# The check, whether it stops this input, and what it says.
CHECKS = [
    ({'field': 'card', 'type': 'required', 'when': CARD}, True, 'card is required when mode is CARD'),
    ({'field': 'card', 'type': 'required', 'when': {**CARD, 'value': 'CASH'}}, False, 'card is required when mode is CASH'),
    ({'when': {'field': 'phone', 'operator': 'not_exists', 'also': [{'field': 'email', 'operator': 'not_exists'}]}}, True, 'phone is missing and email is missing'),
    ({'when': {'field': 'phone', 'operator': 'exists', 'any': True, 'also': [CARD]}}, True, 'phone is there or mode is CARD'),
    ({'field': 'amount', 'type': 'max', 'value': '1000', 'when': {**CARD, 'also': [{'field': 'amount', 'operator': 'gte', 'value': 1000}]}}, True, 'amount must be at most 1000 when mode is CARD and amount is at least 1000'),
    ({'field': 'amount', 'type': 'min', 'value': '1', 'when': CARD}, False, 'amount must be at least 1 when mode is CARD'),
    # 1500 is written as 1,500 where the template does not say otherwise. It is a number all the same.
    ({'field': 'amount', 'type': 'min', 'value': '1'}, False, 'amount must be at least 1'),
    ({'field': 'amount', 'type': 'max', 'value': '1000'}, True, 'amount must be at most 1000'),
    ({'field': 'amount', 'type': 'length', 'value': '4'}, False, 'amount must have exactly 4 characters'),
    ({'field': 'amount', 'type': 'enum', 'value': '1500,20'}, False, 'amount must be one of 1500,20'),
    ({'field': 'code', 'type': 'enum', 'value': '00,02', 'when': {**CARD, 'any': True, 'also': [{'field': 'phone', 'operator': 'exists'}]}}, False, 'code must be one of 00,02 when mode is CARD or phone is there'),
    ({'when': {'field': 'amount', 'operator': 'gt', 'value': 1000}}, True, 'amount is more than 1000'),
]


@java
@pytest.mark.parametrize('of', PAYER)
@pytest.mark.parametrize('direction', ['REQUEST', 'RESPONSE'])
@pytest.mark.parametrize('check, stops, says', CHECKS, ids=[one[2] for one in CHECKS])
def test_a_check_counts_only_under_its_condition(check, stops, says, direction, of):
    of_sample = lambda name: name if of == 'JSON' else 'r.' + name
    check, load = json.loads(json.dumps(check)), "xml['child::node()']" if of == 'XML' else 'JsonUtils.getJsonAsMap(input)'
    if 'field' in check:
        check['field'] = of_sample(check['field'])
    if 'when' in check:
        check['when'] = {**check['when'], 'field': of_sample(check['when']['field']), **({'also': [{**one, 'field': of_sample(one['field'])} for one in check['when']['also']]} if check['when'].get('also') else {})}
    editor = Editor(f'<#assign body = {load}>\n{{"x": "1"}}', direction, of, 'JSON', _named(PAYER[of], of), {})
    ran = lambda: sculpt.render(editor.template, direction, PAYER[of], {}, {}, of, 'JSON')
    editor.apply({'check': check})
    shown, done = shown_checks(editor)[0], ran()
    assert (done['status'], done['error'].endswith(shown['message'])) == (('failed', True) if stops else ('passed', False)), done
    assert shown['message'].removeprefix('r.') == says
    if 'when' in check:
        assert business_conditions.tests(shown['when']) == business_conditions.tests(check['when']) and shown['whole'] == ('field' not in check)
    # Another condition, and none.
    editor.apply({'recheck': 0, 'when': {'field': of_sample('mode'), 'operator': 'ne', 'value': 'CARD'}})
    assert ran()['status'] == 'passed' and shown_checks(editor)[0]['when_text'] == 'mode is not CARD'
    if 'field' in check:
        editor.apply({'recheck': 0, 'when': None, 'message': 'Mine'})
        assert shown_checks(editor)[0]['message'] == 'Mine' and 'when' not in shown_checks(editor)[0]


def test_a_message_that_was_made_from_the_condition_goes_along_with_it():
    editor = Editor('<#assign body = JsonUtils.getJsonAsMap(input)>\n{"x": "1"}', 'REQUEST', 'JSON', 'JSON', {'mode': 'CARD', 'card': ''}, {})
    editor.apply({'check': {'field': 'card', 'type': 'required', 'when': CARD}})
    editor.apply({'recheck': 0, 'when': {**CARD, 'operator': 'in', 'value': ['CARD', 'VISA']}})
    assert shown_checks(editor)[0]['message'] == 'card is required when mode is one of CARD, VISA'
    editor.apply({'recheck': 0, 'when': None})
    assert shown_checks(editor)[0]['message'] == 'card is required'
    editor.apply({'recheck': 0, 'message': 'A card is needed'})
    assert [one['message'] for one in shown_checks(editor)] == ['A card is needed']
    for wrong in ({'recheck': 5, 'when': None}, {'check': {'when': {'field': 'mode', 'operator': 'gt', 'value': 'x'}}}, {'check': {'when': {'field': 'mode', 'operator': 'eq', 'value': 'x', 'then': '<#stop>'}}}):
        with pytest.raises(Cannot):
            editor.apply(wrong)


@pytest.mark.parametrize('text, says', {
    'card is required when mode is CARD': ['card is required when mode is CARD'],
    'make sure card is there if mode is CARD': ['card is required when mode is CARD'],
    'stop when phone and email are missing': ['phone is missing and email is missing'],
    'stop when phone is missing or mode is CASH': ['phone is missing or mode is CASH'],
    'stop if amount is more than 1000': ['amount is more than 1000'],
    'amount must be between 5 and 10 when phone is there': ['amount must be at least 5 when phone is there', 'amount must be at most 10 when phone is there'],
    'stop when phone is missing': ['phone is required'],
}.items())
def test_a_check_with_a_condition_can_be_said_in_words(text, says):
    template = '<#assign body = JsonUtils.getJsonAsMap(input)>\n{"m": "${(body.request.mode)!}", "p": "${(body.request.phone)!}"}'
    part = Part(direction='REQUEST', source_format='JSON', target_format='JSON', template=template, source='{"mode":"CARD","card":"4","phone":"07","email":"a@b.c","amount":15}')
    assert [one['message'] for one in template_work.change(ChangeRequest(part=part, text=text))['checks']] == says


def test_required_under_a_condition_is_offered_as_a_check():
    said = condition_ideas.from_document([{'name': 'phone', 'description': 'Required if email is not provided'}, {'name': 'cardNumber', 'description': 'Required when paymentMode is CARD'}], ROWS)
    assert [one.get('check') for one in said['phone']] == [{'field': 'payer.phone', 'type': 'required', 'when': {'field': 'payer.email', 'operator': 'not_exists'}}]
    assert [('check' in one, one['sure']) for one in said['cardNumber']] == [(False, False), (True, False)]


@java
def test_a_check_with_a_condition_gets_an_input_it_stops_and_one_it_does_not():
    template = '<#setting number_format="computer">\n<#assign body = JsonUtils.getJsonAsMap(input)>\n{"m": "${(body.request.mode)!}", "c": "${(body.request.card)!}"}'
    part = Part(direction='REQUEST', source_format='JSON', target_format='JSON', template=template, source='{"mode":"CARD","card":"4","phone":"07","amount":15}')
    for check in ({'field': 'card', 'type': 'required', 'when': CARD}, {'field': 'amount', 'type': 'max', 'value': '5000', 'when': {'field': 'phone', 'operator': 'exists'}}):
        made = part.model_copy(update={'template': template_work.change(ChangeRequest(part=part, changes=[{'check': check}]))['template']})
        inputs = template_tests.run(TryRequest(part=made))['inputs']
        some = [one for one in inputs if 'topped: ' in one['name']]
        assert [one['name'].split(':')[0] for one in some] == ['Stopped', 'Not stopped']
        assert [one['ok'] for one in template_tests.run(TryRequest(part=made, inputs=[TestInput(**one) for one in inputs]))['runs']] == [True] * len(inputs)


# ------------------------------------------------------------------ the HTTP status, and test cases of one's own

ANSWER = """<#assign body = JsonUtils.getJsonAsMap(input)>
{"status": <#if ((body.code)!"") == "00">"SUCCESS"<#else>"FAILED"</#if>, "note": "${(body.note)!}"}"""


def answer(template=ANSWER, **more):
    return Part(direction='RESPONSE', source_format='JSON', target_format='JSON', template=template, source='{"code": "00", "note": "fine"}', target='{"status": "SUCCESS", "note": "fine"}', **more)


def test_the_name_of_the_status_is_configuration(monkeypatch):
    assert http_status.name() == HTTP
    monkeypatch.setenv('HTTP_STATUS_PROPERTY', 'statusOfPartner')
    assert (http_status.name(), http_status.used('${(additionalProperties.statusOfPartner)!}'), http_status.used('${(additionalProperties.httpStatusCode)!}')) == ('addProps.statusOfPartner', True, False)
    monkeypatch.setenv('HTTP_STATUS_PROPERTY', 'a}<#stop>')
    assert http_status.name() == HTTP


def run(part, **case):
    ready = {'id': 'c1', 'name': 'Mine', 'source': part.source, 'headers': {}, 'properties': {}, 'expect': {'kind': 'own', 'checks': []}, **case}
    return template_tests.run(TryRequest(part=part, inputs=[TestInput(**ready)]))['runs'][0]


@java
def test_an_http_error_is_a_failure_whatever_the_answer_says():
    shown = template_work.view(answer())
    idea = next(one for one in shown['ideas'] if 'HTTP' in one['title'])
    editor = Editor(ANSWER, 'RESPONSE', 'JSON', 'JSON', {'code': '00', 'note': 'fine'}, {})
    for change in idea['changes']:
        editor.apply({'target': change['target'], 'rule': change['rule']})
    part = answer(editor.template)
    checks = lambda value: {'kind': 'own', 'checks': [{'field': 'status', 'operator': 'eq', 'value': value}]}
    assert run(part, properties={'httpStatusCode': 500}, expect=checks('FAILED'))['ok'] is True
    assert run(part, properties={'httpStatusCode': 201}, expect=checks('SUCCESS'))['ok'] is True
    # Without a status it is decided the way it was before.
    done = sculpt.render(editor.template, 'RESPONSE', part.source, {}, {}, 'JSON', 'JSON')
    assert json.loads(done['output'])['status'] == 'SUCCESS'


@java
def test_a_test_case_says_what_is_not_as_it_should_be():
    check = lambda *checks: {'kind': 'own', 'checks': [dict(zip(('field', 'operator', 'value'), one)) for one in checks]}
    good = run(answer(), expect=check(('status', 'eq', 'SUCCESS'), ('note', 'exists')))
    assert (good['ok'], good['said'], good['values']) == (True, 'As it should be, 2 values checked', {'status': 'SUCCESS', 'note': 'fine'})
    bad = run(answer(), source='{"code": "07"}', expect=check(('status', 'eq', 'SUCCESS'), ('note', 'eq', '')))
    assert (bad['ok'], bad['said']) == (False, 'status is FAILED, and should be SUCCESS')
    stopping = answer(ANSWER.replace('\n{', '\n<#if !(body.code)?has_content><#stop "code is missing"></#if>\n{', 1))
    assert run(stopping, source='{}', expect={'kind': 'own', 'stops': True, 'text': 'code is missing'})['ok'] is True
    assert run(stopping, source='{}', expect={'kind': 'own', 'stops': True, 'text': 'something else'})['ok'] is False
    assert run(stopping, expect={'kind': 'own', 'stops': True})['said'] == 'It should stop, and it works'


@java
def test_there_is_an_input_worth_trying_for_every_branch():
    template = ANSWER.replace('((body.code)!"") == "00"', '(((additionalProperties.httpStatusCode)!200)?string?replace(",", "")?number < 400) && ((body.code)!"") == "00"')
    found = template_tests.run(TryRequest(part=answer(template)))['inputs']
    assert found and len({one['id'] for one in found}) == len(found)
