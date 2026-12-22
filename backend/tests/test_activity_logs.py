"""What the readable logs show, and what they must never show."""
import io
import json
import logging
import re
import shlex

import httpx
import pytest

from app.core import activity, observability as obs
from app.core.runtime_settings import RuntimeSettings
from app.transformations.runtime_client import FreeMarkerRuntimeClient

TOKEN = 'abc.SECRET-TOKEN.xyz'
BODY = {'msisdn': '250788000111', 'customer': {'name': "Asha O'Neil"}, 'amount': 1500, 'pin': '4321', 'cardNumber': '4111111111111111'}


@pytest.fixture(params=['json', 'text'])
def stream(request, monkeypatch):
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(obs.TextFormatter() if request.param == 'text' else obs.JsonFormatter())
    previous, level = list(obs.logger.handlers), obs.logger.level
    monkeypatch.setenv('LOG_LEVEL', 'INFO')
    obs.logger.handlers = [handler]
    out.json = request.param == 'json'
    yield out
    obs.logger.handlers = previous
    obs.logger.setLevel(level)


def call(monkeypatch, answer, direction='REQUEST', template='<a>${body.request.msisdn}</a>\n<#-- it\'s -->', payload=BODY, fmt='JSON'):
    sent = {}
    def post(method, url, **kwargs):
        sent.update(url=url, **kwargs)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer[0], json=answer[1], request=httpx.Request('POST', url))
    monkeypatch.setattr('app.core.connections.send', post)
    client = FreeMarkerRuntimeClient(settings=RuntimeSettings(protocol='sculpt', request_path='/sculpt/template/validate/v3', response_path='/sculpt/template/validate/v2', base_url='https://sculpt.example', bearer_token=TOKEN))
    try:
        client.execute(template, payload, direction, source_format=fmt, target_format='XML')
    except httpx.HTTPError:
        pass
    return sent


def rows(stream):
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_full_mode_logs_a_curl_that_repeats_the_call(stream, monkeypatch):
    monkeypatch.setenv('LOG_PAYLOADS', 'full')
    sent = call(monkeypatch, (200, {'st': True, 'data': '<a>250788000111</a>'}))
    text = stream.getvalue()
    assert TOKEN not in text and '4321' not in text and '4111111111111111' not in text
    if not stream.json:
        assert 'Calling Sculpt: POST https://sculpt.example/sculpt/template/validate/v3' in text and 'Sculpt rendered the template' in text
        return
    parts = shlex.split(rows(stream)[0]['curl'])
    assert parts[:4] == ['curl', '-X', 'POST', sent['url']] and 'Authorization: Bearer YOUR-TOKEN' in parts
    logged, real = json.loads(parts[-1]), json.loads(json.dumps(sent['json']))
    assert logged['input']['inputRequest'].pop('pin') == '***' and logged['input']['inputRequest'].pop('cardNumber') == '***'
    for key in ('pin', 'cardNumber'):
        real['input']['inputRequest'].pop(key)
    assert logged == real


def test_logging_never_changes_what_is_sent(stream, monkeypatch):
    sent = []
    for mode in ('off', 'masked', 'full'):
        monkeypatch.setenv('LOG_PAYLOADS', mode)
        sent.append(call(monkeypatch, (200, {'st': True, 'data': 'x'})))
    assert sent[0] == sent[1] == sent[2] and sent[0]['json']['input']['inputRequest'] == BODY


def test_masked_mode_shows_structure_only(stream, monkeypatch):
    monkeypatch.delenv('LOG_PAYLOADS', raising=False)
    call(monkeypatch, (200, {'st': True, 'data': '<a>250788000111</a>'}))
    call(monkeypatch, (200, {'st': True, 'data': 'x'}), 'RESPONSE', payload='<r ref="R-77"><name>Asha</name><pin>4321</pin></r>', fmt='XML')
    text = stream.getvalue()
    for hidden in ('250788000111', 'Asha', '1500', '4321', 'R-77', TOKEN, 'body.request.msisdn'):
        assert hidden not in text
    assert 'msisdn' in text and 'JSONTOXML' in text and '<name>***' in text


def test_off_mode_has_no_bodies(stream, monkeypatch):
    monkeypatch.setenv('LOG_PAYLOADS', 'off')
    call(monkeypatch, (200, {'st': True, 'data': 'x'}))
    assert 'curl' not in stream.getvalue() and 'msisdn' not in stream.getvalue() and 'Calling Sculpt' in stream.getvalue()


@pytest.mark.parametrize('answer,expected', [
    ((401, {'msg': 'no'}), 'JAVA_RUNTIME_BEARER_TOKEN'), ((404, {}), 'JAVA_RUNTIME_URL'),
    (httpx.ReadTimeout('slow'), 'JAVA_RUNTIME_TIMEOUT_SECONDS'), (httpx.ConnectError('[SSL: CERTIFICATE_VERIFY_FAILED]'), 'certificate'),
    (httpx.ConnectError('dns'), 'firewall'), ((200, {'nope': 1}), 'st and data')])
def test_failures_say_what_to_check(stream, monkeypatch, answer, expected):
    call(monkeypatch, answer)
    assert expected in stream.getvalue()


def test_sculpt_error_is_logged_without_values_unless_full(stream, monkeypatch):
    monkeypatch.delenv('LOG_PAYLOADS', raising=False)
    error = {'st': False, 'validationError': 'Cannot convert "250788000111" to number: body.request.amount'}
    call(monkeypatch, (200, error))
    assert 'body.request.amount' in stream.getvalue() and '250788000111' not in stream.getvalue()
    monkeypatch.setenv('LOG_PAYLOADS', 'full')
    call(monkeypatch, (200, error))
    assert '250788000111' in stream.getvalue()


@pytest.mark.parametrize('text,iso', [('{"userPassword": "hunter2", "a": 1}', False), ('<x:pin t="1">hunter2</x:pin>', False), ('4=10\n52=hunter2', True),
                                      ('02=hunter2', True), ('{"accessToken":"hunter2"}', False), ('<a apiKey="hunter2"/>', False), ('Bearer hunter2hunter2', False)])
def test_credentials_are_hidden_in_text(text, iso):
    assert 'hunter2' not in activity.hide_secrets(text, iso)


def test_ordinary_names_and_expressions_stay_readable():
    for text in ('{"shipping": "fast", "opinion": "ok"}', '<token>${body.token}</token>', '{"pin": "${body.pin}"}', '52=000'):
        assert activity.hide_secrets(text) == text
    assert activity.visible({'4': '10', '52': 'hunter2'}, 'full') == {'4': '10', '52': '***'}
    assert activity.visible({'secrets': {'a': 'b'}}, 'full') == {'secrets': {'a': 'b'}}


def test_text_lines_cannot_be_forged(monkeypatch):
    record = logging.makeLogRecord({'msg': 'x', 'levelname': 'INFO', 'safe_fields': {'message': 'a\n12:00:00 INFO fake', 'error': 'b\n12:00:00 INFO fake'}})
    lines = obs.TextFormatter().format(record).split('\n')
    assert sum(bool(re.match(r'\d\d:', line)) for line in lines) == 1


def test_bad_settings_stop_startup(monkeypatch):
    monkeypatch.setenv('LOG_PAYLOADS', 'everything')
    with pytest.raises(ValueError, match='LOG_PAYLOADS'):
        activity.payload_mode()


def test_uploaded_file_and_probe_are_not_logged(stream, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    stream.seek(0), stream.truncate()
    monkeypatch.setenv('LOG_PAYLOADS', 'full')
    client = TestClient(app)
    client.get('/transformation-agent/health')
    assert stream.getvalue() == ''
    client.post('/transformation-agent/api/v2/transformations/documents', json={'filename': 'a.pdf', 'content': 'UFJJVkFURQ=='})
    assert 'UFJJVkFURQ' not in stream.getvalue() and 'a.pdf' in stream.getvalue() and 'Refused with' in stream.getvalue()


def test_freemarker_error_is_shortened():
    text = activity.reason('Missing:\n==> body.request.a  [line 1]\n\n----\nTip: long advice\n----\nFTL stack trace:\n\t- Failed at: ${body.request.a}  [line 1]\n----')
    assert text == 'Missing:\n==> body.request.a  [line 1]\nFailed at: ${body.request.a}  [line 1]'


def test_tls_check_is_on_unless_switched_off(stream, monkeypatch):
    for value, expected in ((None, True), ('true', True), ('False', False)):
        assert RuntimeSettings.from_environment({} if value is None else {'JAVA_RUNTIME_TLS_VERIFY': value}).tls_verify is expected
    with pytest.raises(ValueError, match='JAVA_RUNTIME_TLS_VERIFY'):
        RuntimeSettings.from_environment({'JAVA_RUNTIME_TLS_VERIFY': 'no'})
    assert call(monkeypatch, (200, {'st': True, 'data': 'x'}))['verify'] is True
    call(monkeypatch, httpx.ConnectError('[SSL: CERTIFICATE_VERIFY_FAILED] certificate has expired'))
    assert 'certificate has expired' in stream.getvalue() and 'SSL_CERT_FILE' in stream.getvalue()


def test_switching_the_check_off_is_announced(stream, monkeypatch):
    from app.application import create_application
    create_application()
    assert 'NOT checked' not in stream.getvalue()
    monkeypatch.setenv('JAVA_RUNTIME_TLS_VERIFY', 'false')
    create_application()
    assert 'NOT checked' in stream.getvalue()
