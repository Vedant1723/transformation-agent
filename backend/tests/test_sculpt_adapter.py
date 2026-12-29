import httpx
import pytest
from app.core.runtime_settings import RuntimeSettings
from app.transformations.runtime_client import FreeMarkerRuntimeClient


@pytest.fixture
def client():
    return FreeMarkerRuntimeClient(settings=RuntimeSettings(protocol='sculpt', request_path='/sculpt/template/validate/v3', response_path='/sculpt/template/validate/v2', base_url='https://example.test', bearer_token='synthetic-token'))


def capture(monkeypatch, payload):
    calls = []
    def post(method, url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(200, json=payload, request=httpx.Request('POST', url))
    monkeypatch.setattr('app.core.connections.send', post)
    return calls


def test_request_contract(client, monkeypatch):
    calls = capture(monkeypatch, {'st': True, 'data': '{"test":"value"}'})
    result = client.execute('template', {'test': 'value'}, 'REQUEST', {'prop': 'p'}, {'header': 'h'})
    assert calls[0][0].endswith('/sculpt/template/validate/v3')
    assert calls[0][1]['json'] == {'type': 'JSONTOJSON', 'template': 'template', 'input': {
        'inputRequest': {'test': 'value'}, 'inputHeaders': {'header': 'h'}, 'additionalProperties': {'prop': 'p'}}}
    assert calls[0][1]['headers']['Authorization'] == 'Bearer synthetic-token'
    assert result == {'success': True, 'output': '{"test":"value"}'}


@pytest.mark.parametrize('expected', [None, '', '{"total":25}', {'total': 25}])
def test_response_contract(client, monkeypatch, expected):
    calls = capture(monkeypatch, {'st': True, 'data': '{"total":25}'})
    client.execute('template', {'amount': 25}, 'RESPONSE', ideal_object=expected)
    assert calls[0][0].endswith('/sculpt/template/validate/v2')
    assert calls[0][1]['json'] == {'type': 'JSONTOJSON', 'template': 'template',
        'responseObj': {'amount': 25}, 'idealObject': '', 'input': {'additionalProperties': {}}}


@pytest.mark.parametrize('source,target', [('JSON','XML'),('XML','JSON'),('XML','XML'),('ISO','JSON')])
def test_format_forwarding(client, monkeypatch, source, target):
    calls = capture(monkeypatch, {'st': True, 'data': 'output'})
    client.execute('template', '<root/>', 'REQUEST', source_format=source, target_format=target)
    assert calls[0][1]['json']['type'] == source+'TO'+target
    assert calls[0][1]['json']['input']['inputRequest'] == '<root/>'


def test_failure(client, monkeypatch):
    capture(monkeypatch, {'st': False, 'validationError': 'Missing amount'})
    assert client.execute('template', {})['error'] == 'Missing amount'


@pytest.mark.parametrize('payload', [{}, {'st':'true','data':'{}'}, {'st':True,'data':{}}])
def test_bad_contract(client, monkeypatch, payload):
    capture(monkeypatch, payload)
    with pytest.raises(httpx.HTTPStatusError):
        client.execute('template', {})


def test_health_does_not_call_network(client, monkeypatch):
    monkeypatch.setattr(httpx, 'get', lambda *a, **k: pytest.fail('No Java health request allowed'))
    assert client.health()['status'] == 'NOT_CHECKED'


def test_readiness_does_not_call_java(monkeypatch):
    from app.services import readiness
    monkeypatch.setattr(httpx, 'get', lambda *a, **k: pytest.fail('No Java health request allowed'))
    result = readiness.readiness()
    assert result['data']['java_execution'] == 'not_checked'
    assert 'java_execution' not in result['data']['checks']


def test_sculpt_paths_have_defaults_so_the_backend_always_starts():
    from app.core.runtime_settings import RuntimeSettings
    settings = RuntimeSettings.from_environment({'JAVA_RUNTIME_PROTOCOL': 'sculpt', 'JAVA_RUNTIME_URL': 'https://sculpt.example'})
    assert (settings.request_path, settings.response_path) == ('/sculpt/template/validate/v3', '/sculpt/template/validate/v2')


def answering(monkeypatch, status, **answer):
    monkeypatch.setattr('app.core.connections.send', lambda method, url, **kwargs: httpx.Response(status, request=httpx.Request('POST', url), **answer))


@pytest.mark.parametrize('status', [400, 422, 500])
def test_a_template_that_sculpt_refuses_with_an_error_status_is_a_wrong_template(client, monkeypatch, status):
    answering(monkeypatch, status, json={'st': False, 'devErrorMessage': 'Syntax error in template "t" in line 3, column 5'})
    assert client.execute('template', {}) == {'success': False, 'output': '', 'error': 'Syntax error in template "t" in line 3, column 5'}


@pytest.mark.parametrize('status,answer', [(401, {'json': {'st': False, 'devErrorMessage': 'no token'}}), (404, {'text': '<html/>'}), (500, {'json': {'message': 'broken'}}), (400, {'json': ['x']}), (502, {'json': {'st': False, 'devErrorMessage': 'x'}})])
def test_an_answer_that_is_not_about_the_template_is_no_wrong_template(client, monkeypatch, status, answer):
    answering(monkeypatch, status, **answer)
    with pytest.raises(httpx.HTTPStatusError):
        client.execute('template', {})


@pytest.mark.parametrize('status,answer,words', [
    (401, {'text': ''}, 'it answered 401 for a response. The token is missing, wrong or expired. Check JAVA_RUNTIME_BEARER_TOKEN.'),
    (404, {'text': ''}, 'it answered 404 for a response. Nothing is at its address. Check JAVA_RUNTIME_RESPONSE_PATH.'),
    (500, {'text': 'secret 123'}, 'it answered 500 for a response.'),
    (200, {'json': {'ok': 1}}, 'what it answered for a response is not in the form that is expected. Check JAVA_RUNTIME_RESPONSE_PATH.')])
def test_it_says_why_a_response_could_not_be_tested(monkeypatch, status, answer, words):
    from app.biller_ai import sculpt
    monkeypatch.setenv('JAVA_RUNTIME_PROTOCOL', 'sculpt')
    answering(monkeypatch, status, **answer)
    done = sculpt.render('{"a": 1}', 'RESPONSE', '{"b": 1}', {}, {}, 'JSON', 'JSON')
    assert done['status'] == 'untested' and done['note'] == 'The template could not be tested, because the renderer is not available: ' + words
