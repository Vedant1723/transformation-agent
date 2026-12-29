from app.core.observability import traced as _log_traced, exception_event as _log_exception
from typing import Any, Dict
import json
import logging
import re
import time

import httpx
from dataclasses import replace
from app.core import activity, connections
from app.core.runtime_settings import RuntimeSettings
from app.transformations.request_context import runtime_template


STOP = re.compile(r'''<#stop\s+(\(?\s*"(?:\\.|[^"\\])*"(?:\s*\+\s*"(?:\\.|[^"\\])*")*\s*\)?)\s*>''')


def stop_message(template, error):
    """Return the template's own <#stop> message reported by Sculpt, or None.

    Sculpt has no typed validation error. FreeMarker puts the stop message at the start
    of its error text, so only a message declared in this template, at the start of a
    line and not followed by more words, is accepted. Anything else stays a render failure.
    """
    for match in STOP.finditer(template):
        try:
            message = ''.join(json.loads(part) for part in re.findall(r'"(?:\\.|[^"\\])*"', match[1]))
        except ValueError:
            continue
        if message.strip() and re.search(r'(?:^|\n|Cause given:\s*)' + re.escape(message) + r'\s*(?:\n|$)', error):
            return message
    return None


def refusal(response):
    """Sculpt's own answer about the template, when it came with an error status: {'st': False, ...}. None when the answer is not about the template.

    A gateway, a missing token or a wrong address says nothing about the template, whatever the answer looks like."""
    if response.status_code < 400 or response.status_code in (401, 403, 404, 405, 408, 413, 429, 502, 503, 504):
        return None
    try:
        said = response.json()
    except ValueError:
        return None
    return said if isinstance(said, dict) and said.get('st') is False and (said.get('validationError') or said.get('devErrorMessage')) else None


def why_unavailable(exc, direction):
    """Why a template could not be tried, in words that say what to look at. Never holds an address, a token or an answer."""
    which = 'JAVA_RUNTIME_REQUEST_PATH' if direction == 'REQUEST' else 'JAVA_RUNTIME_RESPONSE_PATH'
    if isinstance(exc, httpx.TimeoutException):
        return f'the renderer is not available: it did not answer in time ({type(exc).__name__})'
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if 'incompatible' in str(exc):
            return f'the renderer is not available: what it answered for a {direction.lower()} is not in the form that is expected. Check {which}'
        return f'the renderer is not available: it answered {code} for a {direction.lower()}' + {
            401: '. The token is missing, wrong or expired. Check JAVA_RUNTIME_BEARER_TOKEN', 403: '. The token may not use this API',
            404: f'. Nothing is at its address. Check {which}', 413: '. The sample is too large for it'}.get(code, '')
    if isinstance(exc, httpx.RequestError):
        return f'the renderer is not available: it could not be reached ({type(exc).__name__}). Check JAVA_RUNTIME_URL and the network'
    return f'the renderer is not available ({type(exc).__name__})'


class FreeMarkerRuntimeClient:

    @_log_traced('app.transformations.runtime_client.FreeMarkerRuntimeClient.__init__', level=10)
    def __init__(self, base_url: str | None = None, *, settings: RuntimeSettings | None = None):
        self.settings = settings or RuntimeSettings.from_environment()
        if base_url is not None:
            self.settings = replace(self.settings, base_url=base_url.rstrip('/'))
        self.base_url = self.settings.base_url

    @_log_traced('app.transformations.runtime_client.FreeMarkerRuntimeClient.health', level=10)
    def health(self, timeout=3.0):
        if self.settings.protocol == 'sculpt':
            return {'status': 'NOT_CHECKED', 'reason': 'Sculpt has no health endpoint.'}
        response = httpx.get(
            self.base_url + self.settings.health_path,
            headers=self.settings.headers(), timeout=min(timeout, self.settings.timeout_seconds),
            verify=self.settings.tls_verify,
        )
        response.raise_for_status()
        return response.json()

    @_log_traced('app.transformations.runtime_client.FreeMarkerRuntimeClient.execute', level=10)
    def execute(
        self,
        template: str,
        input_payload: Any,
        direction: str = 'RESPONSE',
        additionalProperties=None,
        headers=None,
        source_format='JSON',
        target_format='JSON',
        ideal_object=None,
    ) -> Dict[str, Any]:

        path = self.settings.transform_path
        body = {
                "template": runtime_template(template, direction),
                "input": input_payload,
                "direction": direction,
                "additionalProperties": additionalProperties or {},
                "headers": headers or {},
            }
        if self.settings.protocol == 'sculpt':
            if direction not in ('REQUEST', 'RESPONSE'):
                raise ValueError('Direction must be REQUEST or RESPONSE.')
            source_format, target_format = source_format.upper(), target_format.upper()
            if source_format not in ('JSON', 'XML', 'ISO') or target_format not in ('JSON', 'XML', 'ISO'):
                raise ValueError('Unsupported transformation format.')
            body = {'type': source_format + 'TO' + target_format,
                    'template': runtime_template(template, direction)}
            if direction == 'REQUEST':
                path = self.settings.request_path
                body['input'] = {'inputRequest': input_payload, 'inputHeaders': headers or {},
                                 'additionalProperties': additionalProperties or {}}
            else:
                path = self.settings.response_path
                body.update(responseObj=input_payload,
                    # Sculpt renders only; expected-output comparison stays local.
                    idealObject='',
                    input={'additionalProperties': additionalProperties or {}})
        response, started = self._send(path, body, direction)
        if self.settings.protocol != 'sculpt' or refusal(response) is None:
            response.raise_for_status()

        try:
            result = response.json()
            if self.settings.protocol == 'sculpt':
                if not isinstance(result, dict) or type(result.get('st')) is not bool:
                    raise ValueError('Invalid Sculpt response.')
                if result['st']:
                    if not isinstance(result.get('data'), str):
                        raise ValueError('Sculpt output must be text.')
                    result = {'success': True, 'output': result['data']}
                else:
                    detail = result.get('validationError') or result.get('devErrorMessage') or result.get('msg') or 'Sculpt rejected the transformation.'
                    detail = detail if isinstance(detail, str) else json.dumps(detail)
                    result = {'success': False, 'output': '', 'error': detail}
                    message = stop_message(template, detail)
                    if message is not None:
                        result.update(error_kind='validation_stop', validation_message=message)
            if not isinstance(result, dict) or not isinstance(result.get('success'), bool):
                raise ValueError('Invalid execution response.')
            if result['success'] and not isinstance(result.get('output'), str):
                raise ValueError('Execution output must be text.')
        except ValueError:
            # Treat a broken upstream contract as unavailable infrastructure, not a bad template.
            _log_exception('app.transformations.runtime_client:55', handled=True)
            activity.step('renderer.bad_answer', f'{self.name} answered {response.status_code}, but not in the expected format', logging.ERROR,
                          status_code=response.status_code, hint='Expected JSON with st and data.' if self.settings.protocol == 'sculpt' else 'Expected JSON with success and output.')
            raise httpx.HTTPStatusError(
                'Java execution service returned an incompatible response.',
                request=response.request,
                response=httpx.Response(502, json={'message':'Incompatible Java execution response.'}, request=response.request),
            ) from None
        took = round((time.monotonic() - started) * 1000)
        if result['success']:
            activity.step('renderer.rendered', f"{self.name} rendered the template in {took} ms ({len(result['output'])} characters)",
                          duration_ms=took, passed=True, output=activity.dump(result['output']))
        else:
            stopped = result.get('error_kind') == 'validation_stop'
            activity.step('renderer.rejected', f"{self.name} {'stopped on a validation rule' if stopped else 'could not render the template'} after {took} ms",
                          logging.INFO if stopped else logging.WARNING, duration_ms=took, passed=False,
                          error=activity.reason(result.get('error') or result.get('message') or 'No reason given.'))
        return result

    @property
    def name(self):
        return 'Sculpt' if self.settings.protocol == 'sculpt' else 'The Java renderer'

    def _send(self, path, body, direction):
        """Post to the renderer and log the call, the answer and the likely cause of a failure."""
        url, token = self.base_url + path, bool(self.settings.bearer_token)
        kind = body.get('type')
        activity.step('renderer.request', f"Calling {self.name}: POST {url} ({direction.lower()}{', ' + kind if kind else ''}, {'with' if token else 'without'} a token)",
                      method='POST', url=url, direction=direction, type=kind, curl=activity.curl(url, body, token))
        started = time.monotonic()
        try:
            response = connections.send('POST', url, json=body, headers=self.settings.headers(), timeout=self.settings.timeout_seconds,
                                        verify=self.settings.tls_verify, again=True)
        except httpx.RequestError as exc:
            took = round((time.monotonic() - started) * 1000)
            untrusted = 'CERTIFICATE_VERIFY_FAILED' in str(exc)
            hint = ('It did not answer in time. Check JAVA_RUNTIME_TIMEOUT_SECONDS and the network path.' if isinstance(exc, httpx.TimeoutException) else
                    'Its certificate was not accepted. Set SSL_CERT_FILE to a PEM file with your CA certificates.' if untrusted else
                    'Check JAVA_RUNTIME_URL, DNS and the firewall.')
            activity.step('renderer.unreachable', f'Could not reach {self.name} after {took} ms: {type(exc).__name__}', logging.ERROR,
                          url=url, exception_type=type(exc).__name__, duration_ms=took, hint=hint,
                          # A TLS reason describes the certificate, never the payload.
                          error=activity.reason(exc) if untrusted else None)
            raise
        if response.status_code >= 400:
            hint = {401: 'The token was refused. Check JAVA_RUNTIME_BEARER_TOKEN.' if token else 'No token was sent. Set JAVA_RUNTIME_BEARER_TOKEN.',
                    403: 'The token is valid but not allowed to use this API.',
                    404: 'Nothing at this address. Check JAVA_RUNTIME_URL and the request and response paths.'}.get(response.status_code)
            activity.step('renderer.http_error', f'{self.name} answered {response.status_code}', logging.ERROR,
                          url=url, status_code=response.status_code, duration_ms=round((time.monotonic() - started) * 1000),
                          hint=hint, error=activity.reason(getattr(response, 'text', '')) if activity.payload_mode() != 'off' else None)
        return response, started
