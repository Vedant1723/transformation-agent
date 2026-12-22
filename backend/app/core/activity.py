"""Readable log steps, and the only place where payload content may reach a log.

LOG_PAYLOADS decides how much of a payload is shown:
  masked  field names and structure only (default)
  full    real values, for test environments
  off     sizes and results only
Credentials are hidden in every mode.
"""
import json
import logging
import os
import re

from app.core.observability import configure_logging, logger, quiet

LIMIT = 32000
CODES = re.compile(r'(?:JSON|XML|ISO)(?:TO(?:JSON|XML|ISO))?|REQUEST|RESPONSE')
SECRET_WORDS = {'password', 'passwd', 'pwd', 'passcode', 'passphrase', 'pin', 'mpin', 'tpin', 'cvv', 'cvv2', 'cvc', 'otp', 'pan', 'secret',
                'token', 'authorization', 'credential', 'credentials', 'signature', 'cookie'}
SECRET_JOINED = ('password', 'apikey', 'accesskey', 'privatekey', 'secretkey', 'gatewaykey', 'cardnumber', 'cardno', 'accesstoken', 'clientsecret')
# ISO 8583: card number, tracks 1-3, PIN block and chip data.
SECRET_ISO = {'2', '35', '36', '45', '52', '55'}


def payload_mode():
    mode = os.getenv('LOG_PAYLOADS', 'masked').strip().lower()
    if mode not in ('masked', 'full', 'off'):
        raise ValueError('LOG_PAYLOADS must be masked, full or off.')
    return 'off' if quiet.get() else mode


def secret(key):
    key = str(key)
    words = re.findall(r'[A-Z]+(?![a-z])\d*|[A-Z]?[a-z]+\d*', key)
    joined = re.sub(r'[^a-z0-9]', '', key.lower())
    return bool({w.lower() for w in words} & SECRET_WORDS) or joined in SECRET_WORDS or any(part in joined for part in SECRET_JOINED)


def hide_secrets(text, iso=False):
    """Hide credential values inside JSON, XML or ISO text; template expressions stay readable."""
    def json_value(match):
        return match[1] + '"***"' if secret(match[2]) and '${' not in match[3] else match[0]
    def xml_value(match):
        return match[1] + '***' if secret(match[2]) and '${' not in match[3] else match[0]
    text = re.sub(r'("([^"\\]+)"\s*:\s*)("(?:\\.|[^"\\])*"|-?\d[\d.]*)', json_value, text)
    text = re.sub(r'(<(?:[\w.-]+:)?([\w.-]+)(?:\s[^<>]*)?>)([^<]+)(?=</)', xml_value, text)
    text = re.sub(r'(\s([\w:.-]+)\s*=\s*)("[^"]*"|\'[^\']*\')', lambda m: m[1] + '"***"' if secret(m[2]) and '${' not in m[3] else m[0], text)
    if iso:
        text = re.sub(r'(?m)^(\s*0*(\d+)\s*=)(.+)$', lambda m: m[1] + '***' if m[2] in SECRET_ISO else m[0], text)
    return re.sub(r'(?i)\bbearer\s+[\w.~+/=-]{8,}', 'Bearer ***', text)


def shape(text):
    """The structure of a text value without its content."""
    if text.lstrip().startswith('<') and '<#' not in text and '${' not in text:
        text = re.sub(r'<!--.*?-->|<!\[CDATA\[.*?\]\]>', '***', text, flags=re.S)
        text = re.sub(r'=\s*("[^"]*"|\'[^\']*\')', '="***"', text)
        return re.sub(r'>[^<]*[^<\s][^<]*(?=<|$)', '>***', text)
    lines = [line for line in text.splitlines() if line.strip()]
    if lines and all(re.match(r'\s*\d+\s*=', line) for line in lines):
        return '\n'.join(line.partition('=')[0] + '=***' for line in lines)
    return f'<{len(text)} characters>'


def visible(value, mode=None, key='', iso=False):
    """A copy of a payload that is safe to log in the current mode."""
    mode = mode or payload_mode()
    if key and secret(key) and not isinstance(value, (dict, list)):
        return '***' if value not in (None, '') else value
    if isinstance(value, dict):
        # Only an all-numeric object can be an ISO message.
        numeric = bool(value) and all(re.fullmatch(r'\d+', str(k)) for k in value)
        return {k: '***' if numeric and str(int(k)) in SECRET_ISO and v not in (None, '') else visible(v, mode, k, iso) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [visible(v, mode, key, iso) for v in value]
    if value is None or isinstance(value, bool) or value == '':
        return value
    if isinstance(value, str):
        if mode == 'full':
            return hide_secrets(value, iso or bool(re.match(r'\s*\d+\s*=', value)))
        return value if CODES.fullmatch(value) else shape(value)
    return value if mode == 'full' else '<number>'


def clip(text):
    return text if len(text) <= LIMIT else text[:LIMIT] + f' ...[cut, {len(text)} characters in total]'


def dump(value):
    """One line of JSON, or None when payload logging is off."""
    if payload_mode() == 'off':
        return None
    shown = visible(value)
    return clip(shown if isinstance(shown, str) else json.dumps(shown, ensure_ascii=False, default=str))


def reason(text, limit=1000):
    """An error message. Quoted values and long numbers are hidden unless payloads are shown."""
    text = str(text)
    if '\n----' in text:
        # FreeMarker adds general tips and a stack trace; the cause and the failing expression are enough.
        failed = re.search(r'Failed at:.*', text)
        text = text.partition('\n----')[0].rstrip() + ('\n' + failed[0] if failed else '')
    text = hide_secrets(text)
    if payload_mode() != 'full':
        text = re.sub(r'"[^"\n]*"', '"***"', text)
        text = re.sub(r"(?<!\w)'[^'\n]*'", "'***'", text)
        text = re.sub(r'\d{4,}', '#', text)
    return text[:limit]


def curl(url, body, authorized, headers=None):
    """The call as a curl command that can be pasted in a terminal or Postman. Never contains the token."""
    mode = payload_mode()
    if mode == 'off':
        return None
    quoted = lambda text: "'" + str(text).replace("'", '%27') + "'"
    parts = ['curl', *(['-X POST'] if body is not None else []), quoted(url), *(f"-H {quoted(f'{k}: {v}')}" for k, v in (headers or {}).items())]
    if body is not None:
        parts.append("-H 'Content-Type: application/json'")
    if authorized:
        parts.append("-H 'Authorization: Bearer YOUR-TOKEN'")
    if body is not None:
        shown = visible(body, mode)
        if mode != 'full' and isinstance(body.get('template'), str):
            shown['template'] = f"<template, {len(body['template'].splitlines())} lines>"
        # \u0027 keeps single quotes from ending the shell string and is still valid JSON.
        parts.append("-d '" + clip(json.dumps(shown, ensure_ascii=False, default=str).replace("'", '\\u0027')) + "'")
    return ' '.join(parts)


def step(name, message, level=logging.INFO, **fields):
    """Log what is happening in plain words. Payload content must go through dump(), curl() or reason()."""
    configure_logging()
    if level <= quiet.get():
        level = logging.DEBUG
    logger.log(level, name, extra={'safe_fields': {'message': message, **{k: v for k, v in fields.items() if v is not None}}})


def mapping_list(rows):
    """'msisdn -> mobileNumber' lines; constants are payload content, so they follow the mode."""
    if payload_mode() == 'off':
        return None
    def source(value):
        return 'nothing' if not value else value if not value.startswith('=') or payload_mode() == 'full' else '=***'
    return [f"{source(r['source_field'])} -> {r['target_field']}" + (f" ({r['reason']})" if r.get('reason') else '') for r in rows]
