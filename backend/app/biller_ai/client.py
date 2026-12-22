"""One call to an organisation API: addressing, headers, logging and errors in one place."""
import logging
import re
import time
from urllib.parse import quote, urlencode

import httpx
from fastapi import HTTPException

from app.biller_ai import config, countries
from app.core import activity, connections
from app.core.runtime_settings import RuntimeSettings


class NotFound(Exception):
    """The organisation API answered, and there is no such record."""


class Refused(HTTPException):
    """The token or service may not use this API. Asking again does not help."""


def call(operation, opco, *, ids=None, params=None, body=None, extra=None):
    base = config.address()
    if not base:
        raise HTTPException(503, 'The address of the organisation APIs is not set. Set ESB_BASE_URL, with {opco} where the country code goes.')
    path = config.path(operation)
    if not path:
        raise HTTPException(503, f'The address of this API is not set. Set {config.setting(operation)}.')
    path = re.sub(r'\{(\w+)\}', lambda m: quote(str((ids or {})[m[1]]), safe=''), path)
    url = base.replace('{opco}', opco.lower()) + path
    method = 'GET' if body is None else 'POST'
    settings, headers = RuntimeSettings.from_environment(), {**config.headers(opco), **(extra or {})}
    shown = url + ('?' + urlencode(params) if params else '')
    where = f'{operation} in {countries.name(opco)}'
    activity.step('esb.request', f'Calling {where}: {method} {shown}', method=method, url=shown,
                  curl=activity.curl(shown, body, 'Authorization' in headers, {k: v for k, v in headers.items() if k != 'Authorization'}))
    started = time.monotonic()
    try:
        response = connections.send(method, url, params=params, headers=headers, timeout=settings.timeout_seconds, verify=settings.tls_verify, again=body is None,
                                    **({} if body is None else {'json': body}))
    except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as exc:
        activity.step('esb.unreachable', f'{where} did not answer in {settings.timeout_seconds:g} seconds', logging.ERROR, url=shown)
        raise HTTPException(504, f'The organisation API did not answer in {settings.timeout_seconds:g} seconds. '
                            + ('The change may still have been made, so look at the record before trying again.' if body is not None else 'Try again.')) from exc
    except httpx.RequestError as exc:
        untrusted = 'CERTIFICATE_VERIFY_FAILED' in str(exc)
        activity.step('esb.unreachable', f'Could not reach {where}: {type(exc).__name__}', logging.ERROR, url=shown, error=activity.reason(exc) if untrusted else None)
        raise HTTPException(503, f'The {countries.name(opco)} API could not be reached. ' + (
            'Its certificate was not accepted. Set SSL_CERT_FILE to your CA certificates.' if untrusted else 'Check the address, network and firewall.')) from exc
    took = round((time.monotonic() - started) * 1000)
    try:
        answer = response.json()
    except ValueError:
        answer = None
    message = _message(answer)
    level = logging.INFO if response.status_code < 400 else logging.WARNING
    activity.step('esb.response', f'{where} answered {response.status_code} in {took} ms', level, status_code=response.status_code, duration_ms=took,
                  url=shown if response.status_code >= 400 else None,
                  output=activity.dump(answer) if answer is not None else None)
    if response.status_code in (401, 403):
        raise Refused(502, f'The {countries.name(opco)} API refused this call ({response.status_code}). Check that the token is valid and that '
                            f'x-service-id “{config.service_id() or "not set"}” may use it.')
    if response.status_code == 404 or (response.status_code < 500 and re.search(r'not found|no (?:data|record|biller|route|template)|does ?n.t exist|not exist', message, re.I)):
        raise NotFound(message)
    if response.status_code >= 300 or answer is None:
        raise HTTPException(504 if response.status_code == 504 else 502, f'The {countries.name(opco)} API answered {response.status_code}' + (f': {message}' if message else ' without a usable message.'))
    if isinstance(answer, dict) and answer.get('st') is False:
        raise HTTPException(422, message or 'The organisation API rejected this request without a reason.')
    if isinstance(answer, dict) and 'data' in answer and ('st' in answer or len(answer) <= 4):
        return answer['data']
    return answer


def _message(answer):
    if not isinstance(answer, dict):
        return ''
    for key in ('validationError', 'devErrorMessage', 'msg', 'message', 'error'):
        value = answer.get(key)
        if value and not (key == 'msg' and str(value).upper() == 'SUCCESS'):
            return activity.hide_secrets(value if isinstance(value, str) else str(value))[:500]
    return ''
