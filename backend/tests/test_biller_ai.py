"""Biller AI against the organisation API simulator, over real HTTP."""
import json
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.biller_ai import config, countries, prompts, records, sculpt
from app.transformations.runtime_client import FreeMarkerRuntimeClient
from app.core.auth import get_current_user
from app.database.base import Base
from app.database.session import get_db
from app.main import app, service
from app.models.user import UserModel

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'local-app'))
from org_simulator import PATHS, serve  # noqa: E402

BASE = '/transformation-agent/api/v2/biller-ai/'


@pytest.fixture
def org(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    server = serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv('ESB_BASE_URL', f'http://127.0.0.1:{server.server_port}/{{opco}}')
    for name, path in PATHS.items():
        monkeypatch.setenv('ESB_PATH_' + name, path)
    for key, value in {'ESB_ROUTE_PREFIX': '/partners', 'ESB_BEARER_TOKEN': 'Bearer demo', 'ESB_SERVICE_ID': 'demo_web', 'ESB_CHANNEL_NAME': 'demo'}.items():
        monkeypatch.setenv(key, value)
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine)
    def database():
        with make() as db:
            yield db
    api = service.state.integration_api
    api.dependency_overrides[get_db] = database
    api.dependency_overrides[get_current_user] = lambda: UserModel(id=1, username='t', email='t@example.com', password_hash='x', is_active=True)
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', fake_render)
    client = TestClient(app, headers={'x-auuid': 'b0123456'})
    def post(path, body, status=200):
        answer = client.post(BASE + path, json=body)
        assert answer.status_code == status, answer.text
        return answer.json()['data']
    post.client, post.server = client, server
    yield post
    api.dependency_overrides.clear()
    server.shutdown()


def fake_render(self, template, payload, direction='REQUEST', *args, **kwargs):
    """Enough FreeMarker for these tests: ${body.a.b} from the input, directives removed."""
    import re
    def value(match):
        node = payload
        for part in match[1].split('.')[2 if match[1].startswith('body.request.') else 1:]:
            if not isinstance(node, dict) or part not in node:
                raise KeyError(match[1])
            node = node[part]
        return str(node)
    try:
        return {'success': True, 'output': re.sub(r'\$\{(body(?:\.\w+)+)\}', value, re.sub(r'<#[^>]*>', '', template))}
    except KeyError as exc:
        return {'success': False, 'output': '', 'error': f'The following has evaluated to null or missing: {exc.args[0]}'}


def ask(org, prompt, **extra):
    return org('ask', {'prompt': prompt, **extra})


# --- Understanding ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('prompt,action,kind,ident,places', [
    ('fetch biller vcn-cd from DRC', 'read', 'biller', 'vcn-cd', ['CD']), ('fetch this biller vcn-cd from that opco CD', 'read', 'biller', 'vcn-cd', ['CD']),
    ('Get me the route acme-tz in Tanzania', 'read', 'route', 'acme-tz', ['TZ']), ('fecth biler demo-power-ke in kenya', 'read', 'biller', 'demo-power-ke', ['KE']),
    ('show template vcn-cd-AccountStatus for CD', 'read', 'template', 'vcn-cd-AccountStatus', ['CD']), ('open the vcn-cd biller in democratic republic of the congo', 'read', 'biller', 'vcn-cd', ['CD']),
    ('compare biller demo in Uganda and Kenya', 'compare', 'biller', 'demo', ['UG', 'KE']), ('copy route acme-tz from TZ to UG', 'copy', 'route', 'acme-tz', ['TZ', 'UG']),
    ('disable biller "umeme" in UG', 'disable', 'biller', 'umeme', ['UG']), ('turn off route acme-1 in zambia', 'disable', 'route', 'acme-1', ['ZM']),
    ('create a route acme-zm in Zambia', 'create', 'route', 'acme-zm', ['ZM']), ('list billers in category ET in Uganda', 'list', 'biller', '', ['UG']),
    ('show categories in Malawi', 'read', 'category', '', ['MW']), ('show the route of biller vcn-cd in CD', 'read', 'route', 'vcn-cd', ['CD']),
    ('what is biller umeme in congo brazzaville', 'read', 'biller', 'umeme', ['CG']), ('get pass-throughs on route acme-1 in Gabon', 'read', 'passthrough', 'acme-1', ['GA'])])
def test_understands(prompt, action, kind, ident, places):
    intent = prompts.parse(prompt)
    assert (intent['action'], intent['kind'], intent['id'], intent['opcos']) == (action, kind, ident, places)


@pytest.mark.parametrize('prompt,changes', [
    ('change response timeout to 20 seconds on route acme-tz in TZ', [['response timeout', '20 seconds']]),
    ('update biller umeme in UG set max retries to 3 and status to disabled', [['max retries', '3'], ['status', 'disabled']]),
    ('set uri = https://new.example/api for route acme-tz in TZ', [['uri', 'https://new.example/api']]),
    ('in TZ change the connect timeout of route acme-tz from 5000 to 7000', [['connect timeout', '7000']]),
    ('set name to Water and Power for biller acme-tz in TZ', [['name', 'Water and Power']])])
def test_understands_changes(prompt, changes):
    intent = prompts.parse(prompt)
    assert intent['action'] == 'update' and intent['changes'] == changes and intent['id'] in ('acme-tz', 'umeme') and intent['opcos'][0] in ('TZ', 'UG')


def test_asks_only_for_what_is_missing():
    asked = prompts.parse('fetch biller umeme')
    assert asked['pending']['need'] == 'opco' and 'Uganda (UG)' in asked['options']
    assert prompts.answer('Uganda (UG)', asked['pending'])['opcos'] == ['UG']
    assert prompts.answer('mars', asked['pending'])['reply'].startswith('I do not know')
    asked = prompts.parse('show me a route', 'KE')
    assert asked['pending']['need'] == 'id' and prompts.answer('acme-ke', asked['pending'])['id'] == 'acme-ke'
    assert prompts.parse('delete biller umeme in UG')['action'] == 'delete'
    assert prompts.parse('hello there')['action'] == 'unknown'


def test_follow_ups_use_the_open_record():
    context = {'kind': 'biller', 'opco': 'UG', 'id': 'umeme-ug', 'routeId': ''}
    assert prompts.parse('disable it', 'KE', context) | {} and prompts.parse('disable it', 'KE', context)['opcos'] == ['UG']
    route = prompts.parse('show its route', 'UG', context)
    assert (route['kind'], route['owner'], route['id']) == ('route', 'biller', 'umeme-ug')
    assert prompts.parse('copy it to Kenya', 'UG', context)['opcos'] == ['UG', 'KE']
    assert prompts.parse('set max retries to 2', 'UG', context)['id'] == 'umeme-ug'


def test_open_question_does_not_swallow_a_new_request(org):
    asked = ask(org, 'show me a route', opco='KE')
    assert ask(org, 'fetch biller demo-power-ug from Uganda', pending=asked['pending'])['kind'] == 'trace'
    through = {'kind': 'passthrough', 'opco': 'UG', 'id': 'abc', 'routeId': 'demo-power-ug'}
    draft = ask(org, 'change response timeout to 20 seconds on its route', opco='KE', context=through)['draft']
    assert (draft['params']['id'], draft['opco'], draft['changes'][0]['after']) == ('demo-power-ug', 'UG', '20000')
    biller = {'kind': 'biller', 'opco': 'UG', 'id': 'demo-power-ug', 'routeId': ''}
    assert ask(org, 'set the connect timeout of its route to 7s', context=biller)['draft']['changes'][0]['after'] == '7000'


# --- Records --------------------------------------------------------------------------------------------------------

def test_passwords_are_hidden_and_restored_by_name():
    live = {'filters': [{'name': 'A', 'args': {'x': 1}}, {'name': 'Auth', 'args': {'password': 'p1', 'tokenCacheTtl': '10'}}, {'name': 'AddRequestHeader', 'args': {'name': 'Authorization', 'value': 'k1'}}]}
    shown = records.hide(live)
    assert 'p1' not in json.dumps(shown) and 'k1' not in json.dumps(shown) and shown['filters'][1]['args']['tokenCacheTtl'] == '10'
    del shown['filters'][0]
    assert records.restore(shown, live)['filters'][0]['args']['password'] == 'p1'
    with pytest.raises(ValueError):
        records.restore({'password': records.HIDDEN}, {})


def test_field_names_and_types():
    route = {'uri': 'u', 'metadata': {'connect-timeout': '5000', 'response-timeout': '1'}, 'active': True, 'a.b': {'c': 1}}
    assert records.resolve('response timeout', route, 'route') == ['metadata.response-timeout'] and records.resolve('url', route, 'route') == ['uri']
    assert len(records.resolve('timeout', {'x': {'connect-timeout': 1, 'read-timeout': 2}}, 'biller')) == 2 and records.resolve('colour', route, 'route') == []
    assert records.typed('20 seconds', '5000', 'metadata.response-timeout') == '20000' and records.typed('off', True) is False and records.typed('3', 5) == 3
    assert records.put(route, 'a.b.c', 2)['a.b']['c'] == 2 and route['a.b']['c'] == 1
    assert records.typed('disabled', 'ENABLED') == 'DISABLED'
    with pytest.raises(ValueError):
        records.typed('lots', 5, 'maxRetries')


# --- Settings --------------------------------------------------------------------------------------------------------

def test_address_is_taken_from_the_sculpt_address(monkeypatch):
    monkeypatch.delenv('ESB_BASE_URL', raising=False)
    monkeypatch.setenv('JAVA_RUNTIME_URL', 'https://apps.cd.uat.example.test')
    assert config.address() == 'https://apps.{opco}.uat.example.test' and config.writes_allowed()
    monkeypatch.setenv('JAVA_RUNTIME_URL', 'https://apps.cd.example.com')
    assert not config.writes_allowed()
    monkeypatch.setenv('ESB_ALLOW_WRITES', 'true')
    assert config.writes_allowed()
    monkeypatch.setenv('JAVA_RUNTIME_URL', 'http://java:8080')
    assert config.address() == ''
    for bad in ('https://apps.example.com', 'https://u:p@{opco}.example.com', 'ftp://{opco}.example.com'):
        monkeypatch.setenv('ESB_BASE_URL', bad)
        with pytest.raises(ValueError):
            config.address()


def test_only_the_agreed_headers_are_sent(monkeypatch):
    monkeypatch.setenv('INGRESS_SERVICE_ID', 'svc')
    monkeypatch.setenv('INGRESS_CHANNEL_NAME', 'chan')
    monkeypatch.setenv('JAVA_RUNTIME_BEARER_TOKEN', 'Bearer abc')
    assert config.headers('TZ') == {'x-service-id': 'svc', 'x-channel-name': 'chan', 'x-app-version': '1.0.0', 'x-opco-id': 'TZ', 'x-country': 'TZ', 'Authorization': 'Bearer abc'}


def test_addresses_are_only_in_configuration(org, monkeypatch):
    assert {config.setting(o) for o in config.OPERATIONS} == {'ESB_PATH_' + name for name in PATHS} and config.missing() == []
    code = ' '.join(p.read_text(encoding='utf-8') for p in Path(config.__file__).parent.glob('*.py'))
    assert not any(part in code for part in ('/abps', '/arch', '/sculpt', '/gateway', 'https://apps'))
    monkeypatch.delenv('ESB_PATH_BILLER_GET')
    assert config.missing() == ['ESB_PATH_BILLER_GET'] and org.client.get(BASE + 'status').json()['data']['missing'] == ['ESB_PATH_BILLER_GET']
    assert 'ESB_PATH_BILLER_GET' in org('ask', {'prompt': 'get biller demo-power-ke in KE'}, 503)['detail']
    for wrong in ('/billers', 'billers/{code}', 'https://x/{code}', '/a/../{code}', '/billers/{code}/{id}'):
        monkeypatch.setenv('ESB_PATH_BILLER_GET', wrong)
        with pytest.raises(ValueError, match='ESB_PATH_BILLER_GET'):
            config.missing()


def test_country_is_part_of_the_host(monkeypatch):
    import httpx
    from app.biller_ai import client
    called = []
    monkeypatch.setenv('ESB_BASE_URL', 'https://apps.{opco}.uat.example.test')
    monkeypatch.setenv('ESB_PATH_BILLER_GET', '/billers/{code}')
    monkeypatch.setattr('app.core.connections.send', lambda method, url, **kw: called.append((url, kw['headers']['x-opco-id'])) or httpx.Response(200, json={'st': True, 'data': {'code': 'a'}}, request=httpx.Request(method, url)))
    for opco in ('TZ', 'CD'):
        client.call('biller.get', opco, ids={'code': 'a'})
    assert called == [('https://apps.tz.uat.example.test/billers/a', 'TZ'), ('https://apps.cd.uat.example.test/billers/a', 'CD')]


def test_auuid_is_required_recorded_and_not_passed_on(org, monkeypatch):
    for wrong in ('', 'a b', 'ab', "x'; drop", 'me@example.com', 'A' * 33):
        answer = org.client.get(BASE + 'status', headers={'x-auuid': wrong})
        assert answer.status_code == 401 and 'AUUID' in answer.json()['data']['detail']
    assert org.client.post(BASE + 'apply', json={}, headers={'x-auuid': ''}).status_code == 401
    draft = ask(org, 'change response timeout to 21 seconds on route demo-water-ug in UG')['draft']
    sent = []
    from app.core import connections
    real = connections.send
    monkeypatch.setattr(connections, 'send', lambda *a, **kw: sent.append({k.lower() for k in kw['headers']}) or real(*a, **kw))
    body = {k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}
    org('apply', {**body, 'confirmed': True})
    assert sent and not any('x-auuid' in headers for headers in sent)
    mine, theirs = (org.client.get(BASE + 'history', headers={'x-auuid': who}).json()['data']['changes'] for who in ('B0123456', 'B0999999'))
    assert len(mine) == 1 and theirs == []


def test_auuid_is_optional_for_transformations_and_safe_in_logs(org):
    from app.core import person
    assert org.client.get('/transformation-agent/api/v2/transformations/presets', headers={'x-auuid': ''}).status_code == 200
    assert person.clean(' b0123456 ') == 'B0123456' and person.clean('a\nFAKE') == ''


# --- Sculpt templates are tested --------------------------------------------------------------------------------

FLOW = 'demo-cards-ke-CreateAccount'


def test_reading_a_template_tests_it(org):
    data = ask(org, f'show template {FLOW} in KE')
    [test] = data['tests']
    assert test['side'] == 'request' and test['status'] == 'passed' and test['output'] == '{"phone":"255712345678"}'
    assert 'request template works' in data['reply'] and 'same fields as the expected output' in test['note']
    assert org('read', {'kind': 'template', 'opco': 'KE', 'id': FLOW})['tests'][0]['status'] == 'passed'


def test_saving_a_template_does_not_test_it_again(org):
    """Transformations are tested when they are built, so a draft is not rendered a second time."""
    record = org('read', {'kind': 'template', 'opco': 'KE', 'id': FLOW})['record']
    wrong = {**record, 'requestTemplate': '<#assign body=JsonUtils.getJsonAsMap(input)>{"phone":"${body.request.mobile}"}'}
    draft = org('draft', {'action': 'update', 'kind': 'template', 'opco': 'KE', 'params': {'id': FLOW}, 'body': wrong})
    assert 'tests' not in draft and not any('test' in w for w in draft['warnings']) and draft['changes']
    # Only keys are compared: a different value is not a wrong mapping, a different field is.
    other = {**record, 'requestTemplate': '<#assign body=JsonUtils.getJsonAsMap(input)>{"phone":"0${body.request.msisdn}"}'}
    assert org('template-test', {'body': other})['tests'][0]['status'] == 'passed'
    renamed = {**record, 'requestTemplate': '<#assign body=JsonUtils.getJsonAsMap(input)>{"mobile":"${body.request.msisdn}"}'}
    [test] = org('template-test', {'body': renamed})['tests']
    assert test['status'] == 'different' and test['differences'] == ['phone is missing', 'mobile is not expected']


def test_keys_not_values_are_compared():
    assert sculpt._differences('{"a": 1, "b": {"c": [1, 2]}, "items": [{"x": 1}, {"x": 2}]}', '{"a": 9, "b": {"c": []}, "items": [{"x": 0}]}', 'JSON') == []
    assert sculpt._differences('{"a": 1}', '{"a": 1, "b": {"c": 1}}', 'JSON') == ['b is missing', 'b.c is missing']
    assert sculpt._differences('<r><a>1</a><z/></r>', '<r><a>2</a></r>', 'XML') == ['r.z is not expected']
    assert sculpt._differences('plain text', 'other text', 'ISO') == []


@pytest.mark.parametrize('record,status,note', [
    ({'requestTemplate': '<#assign body=JsonUtils.getJsonAsMap(input)>', 'requestInput': '{}'}, 'untested', 'nothing to test'),
    ({'requestTemplate': '<#assign body=JsonUtils.getJsonAsMap(input)>{"a":"${body.request.code}"}', 'requestInput': '{}'}, 'passed', 'made one'),
    ({'requestTemplate': '{"a":1}', 'requestInput': '{not json'}, 'failed', ''),
    ({'responseTemplate': '{"ok":true}', 'responsePayload': '{"x":1}', 'responseIdealResponse': '{"ok": true}', 'responseTransformationType': 'JSONTOJSON'}, 'passed', 'same fields'),
    ({'requestTemplate': '<root/>', 'requestInput': '{}', 'requestTransformationType': 'JSONTOXML'}, 'passed', 'check the values')])
def test_template_cases(monkeypatch, record, status, note):
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', fake_render)
    [test] = sculpt.test(record)
    assert test['status'] == status and note in test['note'] + test['error']


def test_renderer_unavailable_is_not_a_failure(monkeypatch):
    import httpx
    def down(*a, **k):
        raise httpx.ConnectError('refused')
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', down)
    [test] = sculpt.test({'requestTemplate': '{"a":1}', 'requestInput': '{"b":2}'})
    assert test['status'] == 'untested' and 'renderer is not available' in test['note']


def test_open_a_template_as_a_transformation(org):
    record = org('read', {'kind': 'template', 'opco': 'KE', 'id': FLOW})['record']
    [side] = org('template-open', {'body': record})['sides']
    assert side['side'] == 'request' and side['source'] == '{"msisdn":"255712345678"}' and side['target'] == '{"phone":"255712345678"}'
    assert side['rows'] == [{'target_field': 'phone', 'source_field': 'msisdn', 'confidence': 1, 'reason': 'In the live template'}]
    assert side['sourceFields'] == ['msisdn'] and side['targetFields'] == ['phone'] and side['test']['status'] == 'passed'


@pytest.mark.parametrize('prompt,studio', [(f'open template {FLOW} in Kenya in Transform', True), (f'edit template {FLOW} in KE in the workbench', True), (f'show template {FLOW} in KE', False)])
def test_ask_to_open_a_template_in_transform(org, prompt, studio):
    data = ask(org, prompt)
    assert data['kind'] == 'record' and data['tests'][0]['status'] == 'passed' and (data.get('open') == 'studio') is studio


@pytest.mark.parametrize('prompt,ident,tenant,places', [
    ('show template acme-Pay tenant MW in Kenya', 'acme-Pay', 'MW', ['KE']), ('get template acme-Pay in KE with tenantId=ug', 'acme-Pay', 'UG', ['KE']),
    ('show template acme-Pay in KE', 'acme-Pay', '', ['KE'])])
def test_understands_tenant(prompt, ident, tenant, places):
    intent = prompts.parse(prompt)
    assert (intent['kind'], intent['id'], intent['tenantId'], intent['opcos']) == ('template', ident, tenant, places)


def test_find_a_template_by_flow_name_and_tenant(org):
    draft = org('new', {'kind': 'template', 'opco': 'KE', 'values': {'flowName': 'acme-Pay', 'url': 'https://api.acme.example/pay', 'tenantId': 'MW', 'requestTemplate': '{"a":1}'}})
    assert draft['params'] == {'id': 'acme-Pay', 'routeId': '', 'tenantId': 'MW'} and not draft['missing'] and any('tenantId is MW' in w for w in draft['warnings'])
    saved = org('apply', {**{k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True})
    assert saved['record']['tenantId'] == 'MW'
    org('read', {'kind': 'template', 'opco': 'KE', 'id': 'acme-Pay'}, 404)
    assert 'with tenant UG' in org.client.post(BASE + 'read', json={'kind': 'template', 'opco': 'KE', 'id': 'acme-Pay', 'tenantId': 'UG'}).json()['data']['detail']
    found = org('read', {'kind': 'template', 'opco': 'KE', 'id': 'acme-Pay', 'tenantId': 'mw'})
    assert found['record']['tenantId'] == 'MW' and found['params']['tenantId'] == 'MW' and 'tenant MW' in found['reply']
    assert ask(org, 'show template acme-Pay tenant MW in Kenya')['record']['flowName'] == 'acme-Pay'
    # "it" keeps the tenant
    data = ask(org, 'set httpMethod to PUT', context={'kind': 'template', 'opco': 'KE', 'id': 'acme-Pay', 'tenantId': 'MW'})
    assert data['kind'] == 'draft' and data['draft']['params']['tenantId'] == 'MW'


def test_search_templates_by_flow_name(org):
    found = org('templates', {'opco': 'KE', 'query': 'cards'})
    assert found['total'] >= 1 and found['page'] == 0 and found['items'][0]['flowName'] == FLOW
    item = found['items'][0]
    assert item['tenantId'] == 'KE' and item['hasRequest'] is True and item['requestType'] == 'JSONTOJSON' and 'headers' not in item and 'requestTemplate' not in item
    assert org('templates', {'opco': 'KE', 'query': 'nothing-like-this'})['items'] == []
    assert org('templates', {'opco': 'KE', 'query': '', 'size': 1})['items'].__len__() == 1


@pytest.mark.parametrize('prompt,words', [('find templates cards in Kenya', 'cards'), ('list templates in KE', ''), ('search template "CreateAccount" in Kenya', 'CreateAccount')])
def test_ask_to_search_templates(org, prompt, words):
    data = ask(org, prompt)
    assert data['kind'] == 'list' and data['of'] == 'template' and data['query'] == words and data['items'][0]['flowName'] == FLOW


def test_request_samples_use_sculpts_structure(monkeypatch):
    seen = {}
    def render(self, template, payload, direction='REQUEST', additionalProperties=None, headers=None, **kw):
        seen.update(payload=payload, headers=headers, properties=additionalProperties)
        return {'success': True, 'output': '{"a":"1"}'}
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', render)
    wrapped = '{"inputRequest": {"msisdn": "1"}, "inputHeaders": {"x-id": "7"}, "additionalProperties": {"lang": "en"}}'
    [test] = sculpt.test({'requestTemplate': '{"a":"${body.request.msisdn}"}', 'requestInput': wrapped, 'idealRequestOutput': '{"a":"1"}'})
    assert test['status'] == 'passed' and seen == {'payload': {'msisdn': '1'}, 'headers': {'x-id': '7'}, 'properties': {'lang': 'en'}}
    [side] = sculpt.workbench({'requestTemplate': '{"a":"${body.request.msisdn}"}', 'requestInput': wrapped})
    assert json.loads(side['source']) == {'msisdn': '1'} and json.loads(side['headers']) == {'x-id': '7'} and json.loads(side['properties']) == {'lang': 'en'}
    sent = json.loads(sculpt.fields('request', {'template': 't', 'source': '{"msisdn": "1"}', 'headers': '{"x-id": "7"}', 'properties': '', 'sourceFormat': 'JSON', 'targetFormat': 'XML'})['requestInput'])
    assert sent == {'inputRequest': {'msisdn': '1'}, 'inputHeaders': {'x-id': '7'}, 'additionalProperties': {}}
    assert 'inputRequest' not in sculpt.fields('response', {'template': 't', 'source': '<a/>', 'sourceFormat': 'XML', 'targetFormat': 'JSON'})['responsePayload']
    # A sample made from the template is kept in Sculpt's structure.
    [made] = sculpt.test({'requestTemplate': '{"a":"${body.request.code}"}', 'requestInput': ''})
    assert set(json.loads(made['input'])) == {'inputRequest', 'inputHeaders', 'additionalProperties'}


def test_transformation_types():
    assert sculpt.formats('XMLTOJSON') == ('XML', 'JSON') and sculpt.formats(None) == ('JSON', 'JSON') and sculpt.formats('odd') == ('JSON', 'JSON')
    assert sculpt.fields('response', {'template': 't', 'source': 's', 'target': 'x', 'sourceFormat': 'XML', 'targetFormat': 'JSON'}) == {
        'responseTemplate': 't', 'responsePayload': 's', 'responseIdealResponse': 'x', 'responseTransformationType': 'XMLTOJSON'}


# --- Journeys ----------------------------------------------------------------------------------------------------------

def test_status_lists_every_country(org):
    data = org.client.get(BASE + 'status').json()['data']
    assert data['connected'] and data['writes'] and len(data['opcos']) == len(countries.OPCOS) == 14


def test_fetch_a_biller_with_everything_linked(org):
    data = ask(org, 'fetch biller demo-cards-cd from DRC')
    assert data['kind'] == 'trace' and data['biller']['tenantId'] == 'CD' and data['route']['routeId'] == 'demo-cards-cd'
    assert len(data['passthroughs']) == 7 and data['templates'][0]['flowName'] == 'demo-cards-cd-CreateAccount' and 'demo-password' not in json.dumps(data)
    assert any('Retries are on' in f['text'] for f in data['findings'])
    water = ask(org, 'get biller demo-water-ug in Uganda')
    assert water['findings'][0]['level'] == 'bad' and 'TxnStatus' in water['findings'][0]['text']


@pytest.mark.parametrize('prompt,kind,count', [('list categories in Chad', 'category', 3), ('list billers in category WATER in Chad', 'biller', 1), ('show pass-throughs on route demo-power-td in Chad', 'passthrough', 4),
                                              ('show the pass-throughs of biller demo-power-td in Chad', 'passthrough', 4)])
def test_lists(org, prompt, kind, count):
    data = ask(org, prompt)
    assert (data['kind'], data['of'], len(data['items'])) == ('list', kind, count)


def test_change_confirm_and_read_back(org):
    data = ask(org, 'change response timeout to 20 seconds on route demo-power-tz in TZ')
    draft = data['draft']
    assert draft['changes'] == [{'path': 'metadata.response-timeout', 'before': '15000', 'after': '20000', 'kind': 'changed'}] and 'demo-password' not in json.dumps(data)
    live = org.server.countries['TZ'].routes['demo-power-tz']
    assert live['metadata']['response-timeout'] == '15000', 'a draft must not change anything'
    request = {k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}
    org('apply', request, 422)  # not confirmed
    saved = org('apply', {**request, 'confirmed': True})
    live = org.server.countries['TZ'].routes['demo-power-tz']
    assert live['metadata']['response-timeout'] == '20000' and live['filters'][1]['args']['password'] == 'demo-password' and saved['unsaved'] == []
    org('apply', {**request, 'confirmed': True}, 409)  # the record moved on
    changes = org.client.get(BASE + 'history').json()['data']['changes']
    assert changes[0]['changes'][0]['after'] == '20000' and 'demo-password' not in json.dumps(changes)


def test_password_can_be_replaced_but_is_never_shown(org):
    record = ask(org, 'show route demo-power-tz in TZ')['record']
    record['filters'][1]['args']['password'] = 'new-one'
    draft = org('draft', {'action': 'update', 'kind': 'route', 'opco': 'TZ', 'params': {'id': 'demo-power-tz'}, 'body': record})
    assert 'demo-password' not in json.dumps(draft) and 'new-one' not in json.dumps(draft['changes'])
    org('apply', {**{k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True})
    assert org.server.countries['TZ'].routes['demo-power-tz']['filters'][1]['args']['password'] == 'new-one'
    assert 'new-one' not in org.client.get(BASE + 'history').text


@pytest.mark.parametrize('kind,ident,change', [('biller', 'demo-power-ke', ('name', 'Power Kenya')), ('template', 'demo-cards-ke-CreateAccount', ('httpMethod', 'PUT')), ('passthrough', '', ('apiUrl', '/v2/pay'))])
def test_every_kind_can_be_updated(org, kind, ident, change):
    params = {'id': ident, 'routeId': ''}
    if kind == 'passthrough':
        item = ask(org, 'pass-throughs on route demo-power-ke in KE')['items'][0]
        params = {'id': item['id'], 'routeId': 'demo-power-ke'}
    record = org('read', {'kind': kind, 'opco': 'KE', 'id': params['id'], 'routeId': params['routeId']})
    record = record['biller'] if kind == 'biller' else record['record']
    draft = org('draft', {'action': 'update', 'kind': kind, 'opco': 'KE', 'params': params, 'body': {**record, change[0]: change[1]}})
    saved = org('apply', {**{k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True})
    assert saved['record'][change[0]] == change[1] and saved['unsaved'] == []


def test_create_by_prompt(org):
    data = ask(org, 'create route acme-zm in Zambia with uri = https://api.acme.example and response timeout to 9 seconds')
    draft = data['draft']
    assert draft['missing'] == [] and draft['body']['uri'] == 'https://api.acme.example' and draft['body']['metadata']['response-timeout'] == '9000'
    request = {**{k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True}
    assert org('apply', request)['unsaved'] == []
    assert 'already' in org('apply', request, 409)['detail']
    unfinished = ask(org, 'create a biller acme-zm in Zambia')['draft']
    assert unfinished['missing'] == ['Add name.'] and unfinished['body']['defaultCurrency'] == 'ZMW'
    org('apply', {**{k: unfinished[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True}, 422)
    for kind, values in (('passthrough', {'name': 'acme-pay', 'routeId': 'acme-zm', 'domain': 'https://api.acme.example', 'apiUrl': '/pay'}), ('template', {'flowName': 'acme-zm-Pay', 'url': 'https://api.acme.example/pay'}),
                         ('biller', {'code': 'acme-zm', 'name': 'Acme', 'routeId': 'acme-zm'})):
        made = org('new', {'kind': kind, 'opco': 'ZM', 'values': values})
        assert org('apply', {**{k: made[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True})['record']


@pytest.mark.parametrize('prompt, kind, name, ident, values, address', [
    ('create biller Kilima Power in Kenya with category ELECTRICITY and address https://api.kilima.example.', 'biller', 'Kilima Power', '', {'name': 'Kilima Power', 'code': '', 'categoryCode': 'ELECTRICITY'}, 'https://api.kilima.example'),
    ('add a biller called Lake Water in Kenya with route lake-water-ke', 'biller', 'Lake Water', '', {'name': 'Lake Water', 'routeId': 'lake-water-ke'}, ''),
    ('create biller lake-water-ke', 'biller', '', 'lake-water-ke', {'code': 'lake-water-ke', 'name': ''}, ''),
    ('new route Kilima in Kenya to https://api.kilima.example', 'route', 'Kilima', '', {'routeId': '', 'uri': 'https://api.kilima.example'}, ''),
    ('create a pass-through on route demo-power-ke in Kenya to https://api.demo.example/v1/pay', 'passthrough', '', '', {'routeId': 'demo-power-ke', 'domain': 'https://api.demo.example', 'apiUrl': '/v1/pay', 'requestUrl': '/v1/pay', 'name': ''}, ''),
    ('create a template for “Kilima Power” in Kenya', 'template', 'Kilima Power', '', {'flowName': ''}, '')])
def test_a_new_record_in_words(org, prompt, kind, name, ident, values, address):
    """People say the name, and the form makes the code from it. Values need no “to”."""
    draft = ask(org, prompt)['draft']
    assert (draft['kind'], draft['name'], draft['address']) == (kind, name, address) and {key: draft['body'][key] for key in values} == values
    assert draft['params']['id'] == (ident or draft['body'].get('name') or '') and not any('could not place' in warning for warning in draft['warnings'])


def test_a_category_is_changed_or_listed_or_given():
    said = lambda text: (lambda i: (i['action'], i['id'], i['category'], i['changes']))(prompts.parse(text))
    assert said('set biller acme-ke category to WATER') == ('update', 'acme-ke', '', [['category', 'WATER']])
    assert said('list billers in category WATER in Kenya')[:3] == ('list', '', 'WATER') and said('create biller acme-ke with category WATER') == ('create', 'acme-ke', '', [['category', 'WATER']])


def test_copy_to_another_country(org):
    data = ask(org, 'copy template demo-cards-cd-CreateAccount from CD to UG')
    draft = data['draft']
    assert draft['opco'] == 'UG' and draft['body']['tenantId'] == 'UG' and 'id' not in draft['body'] and 'optLock' not in draft['body']
    route = ask(org, 'copy route demo-power-cd from CD to UG as power-two')['draft']
    assert route['body']['routeId'] == 'power-two' and '/power-two/' in json.dumps(route['body']['filters']) and any('Passwords' in w for w in route['warnings'])
    org('apply', {**{k: route[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True}, 422)
    biller = ask(org, 'copy biller demo-power-cd from CD to UG')['draft']
    assert biller['body']['defaultCurrency'] == 'UGX' and any('pass-throughs' in w for w in biller['warnings'])


def test_compare_ignores_what_always_differs(org):
    org.client.post(BASE + 'ask', json={'prompt': 'show route demo-power-ug in UG'})
    data = ask(org, 'compare template demo-cards-cd-CreateAccount in CD and CD')
    assert data['kind'] == 'question'
    org.server.countries['UG'].billers['demo-power-cd'] = {**org.server.countries['UG'].billers['demo-power-ug'], 'code': 'demo-power-cd', 'optlock': 99}
    data = ask(org, 'compare biller demo-power-cd in CD and UG')
    paths, usual = {c['path'] for c in data['changes']}, {c['path'] for c in data['usual']}
    assert 'optlock' not in paths | usual and 'id' not in paths | usual
    # What every two countries differ in is counted, and does not hide what someone looks for.
    assert {'defaultCurrency', 'routeId'} <= usual and not paths & usual and f'{len(usual)} more are only the country' in data['reply']
    org.server.countries['UG'].billers['demo-power-cd']['retryAllowed'] = not org.server.countries['CD'].billers['demo-power-cd'].get('retryAllowed')
    assert 'retryAllowed' in {c['path'] for c in ask(org, 'compare biller demo-power-cd in CD and UG')['changes']}


def test_ambiguous_field_is_asked_and_then_answered(org):
    asked = ask(org, 'change delay to 3 on biller demo-power-ke in KE')
    assert asked['kind'] == 'draft' or asked['kind'] == 'question'
    asked = ask(org, 'change colour to 3 on biller demo-power-ke in KE')
    assert asked['kind'] == 'question' and asked['pending']['need'] == 'field:0'
    assert ask(org, 'max retries', pending=asked['pending'])['draft']['changes'][0]['after'] == 3


@pytest.mark.parametrize('prompt,status,text', [('get biller nobody-1 in Kenya', 404, 'no biller'), ('get route nobody-1 in Kenya', 404, 'no route'), ('get template nobody-1 in Kenya', 404, 'no template')])
def test_missing_records(org, prompt, status, text):
    assert text in org('ask', {'prompt': prompt}, status)['detail']


def test_refused_token_and_writes_off(org, monkeypatch):
    draft = ask(org, 'disable biller demo-power-ke in KE')['draft']
    assert any('disabled' in w for w in draft['warnings'])
    monkeypatch.setenv('ESB_ALLOW_WRITES', 'false')
    assert 'switched off' in org('apply', {**{k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True}, 422)['detail']
    monkeypatch.setenv('ESB_BEARER_TOKEN', '')
    monkeypatch.setenv('JAVA_RUNTIME_BEARER_TOKEN', '')
    assert 'token' in org('ask', {'prompt': 'get biller demo-power-ke in KE'}, 502)['detail']


def test_countries_and_kinds_are_checked(org):
    org('read', {'kind': 'biller', 'opco': 'XX', 'id': 'a'}, 422)
    org('read', {'kind': 'user', 'opco': 'KE', 'id': 'a'}, 422)
    org('ask', {'prompt': 'x', 'pending': {'need': '__class__', 'intent': {'action': 'read'}}}, 422)


def test_ids_cannot_leave_their_path(org):
    org('read', {'kind': 'biller', 'opco': 'KE', 'id': '../../../sculpt/v1/template?x='}, 404)
