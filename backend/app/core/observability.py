"""Structured operational logging to stderr. Payload content only enters through app.core.activity."""
import contextlib
import contextvars
import functools
import inspect
import json
import logging
import os
import re
import sys
import time
from datetime import datetime, timezone
from uuid import uuid4

from app.core import person

correlation_id = contextvars.ContextVar('correlation_id', default='')
logger = logging.getLogger('transformation_agent')
# Steps up to this level are only logged with LOG_LEVEL=DEBUG; see quietly().
quiet = contextvars.ContextVar('quiet', default=0)


@contextlib.contextmanager
def quietly(level=logging.INFO):
    """While many records are read in the background: they do not fill the log, and payloads are not logged in any mode."""
    token = quiet.set(level)
    try:
        yield
    finally:
        quiet.reset(token)


class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({'timestamp': datetime.now(timezone.utc).isoformat(),
            'level': record.levelname, 'event': record.getMessage(),
            'correlation_id': correlation_id.get() or os.getenv('TRANSFORMATION_TRACE_ID', ''),
            **getattr(record, 'safe_fields', {})}, ensure_ascii=True)


class TextFormatter(logging.Formatter):
    """One readable line per step, for a terminal. Set LOG_FORMAT=text."""
    details = ('curl', 'body', 'output', 'error', 'hint', 'mappings')

    def format(self, record):
        fields = dict(getattr(record, 'safe_fields', {}))
        name = record.getMessage()
        message = fields.pop('message', None) or ' '.join(str(part) for part in (name, fields.get('operation'), fields.get('exception_type')) if part)
        if fields.get('frames'):
            last = fields['frames'][-1]
            message += f" at {last['file']}:{last['line']}"
        if fields.get('reason'):
            message += f" ({fields['reason']})"
        where = correlation_id.get() or os.getenv('TRANSFORMATION_TRACE_ID', '')
        # A payload must not be able to fake a log line, so continuation lines are indented.
        lines = [f"{datetime.now():%H:%M:%S} {record.levelname:<7} [{where[:8] or '-'}] " + ' '.join(message.split())]
        for key in self.details:
            if fields.get(key):
                value = fields[key]
                for line in (value if isinstance(value, list) else [f'{key}: {value}']):
                    lines.append('         ' + '\n           '.join(str(line).splitlines()))
        return '\n'.join(lines)


_configured = None  # (what was asked for, the level that it gave)


def configure_logging():
    # This runs with every step, and reading a large document takes hundreds of thousands of them.
    global _configured
    asked = os.environ.get('LOG_LEVEL'), os.environ.get('LOG_FORMAT')
    if _configured == (asked, logger.level) and logger.handlers and not logger.propagate:
        return
    level = os.getenv('LOG_LEVEL', 'INFO').upper()
    if level not in ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'):
        raise ValueError('LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL.')
    style = os.getenv('LOG_FORMAT', 'json').strip().lower()
    if style not in ('json', 'text'):
        raise ValueError('LOG_FORMAT must be json or text.')
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(TextFormatter() if style == 'text' else JsonFormatter())
        logger.addHandler(handler)
    # This runs with every step, and setting a level makes all of logging forget what it knows. So only when it is another one.
    if logger.level != logging.getLevelNamesMapping()[level]:
        logger.setLevel(level)
    logger.propagate = False
    _configured = asked, logger.level


def event(name, level=logging.INFO, **fields):
    if not logger.isEnabledFor(level):
        return
    # Never accept payloads, arbitrary objects, exception messages or credentials.
    allowed = {'operation', 'duration_ms', 'status_code', 'method', 'route', 'exception_type',
               'frames', 'job_id', 'message', 'passed', 'stage', 'steps', 'outcome', 'reason'}
    logger.log(level, name, extra={'safe_fields': {k: v for k, v in fields.items() if k in allowed and (k != 'reason' or v)}})


def exception_event(operation, exc=None, handled=False, step=False):
    """step: a small step, such as reading a text as JSON. Whoever asked for it knows what to do, or fails and says so."""
    exc = exc if exc is not None else sys.exception()
    status = getattr(exc, 'status_code', None)
    # A refusal, such as words that were not understood, is an answer. It is told with its reason when it is sent.
    refused = type(status) is int and status < 500
    frames = []
    tb = getattr(exc, '__traceback__', None)
    while tb is not None:
        # File name/line/function only; never source lines, locals or exception text.
        frames.append({'file': os.path.basename(tb.tb_frame.f_code.co_filename),
                       'line': tb.tb_lineno, 'function': tb.tb_frame.f_code.co_name})
        tb = tb.tb_next
    event('exception.handled' if handled else 'operation.failed',
          # Read quietly, one record that fails is no error of the service. Whoever goes on with the others says so.
          logging.WARNING if handled else logging.DEBUG if quiet.get() or step or refused else logging.ERROR, operation=operation,
          exception_type=type(exc).__name__, frames=frames[-8:], reason=reason(exc).strip(' ()'))


def place(exc):
    """TypeError at learning.py:121. It says where to look, and nothing about the data."""
    last, tb = None, exc.__traceback__
    while tb is not None:
        last, tb = tb, tb.tb_next
    return type(exc).__name__ + (f' at {os.path.basename(last.tb_frame.f_code.co_filename)}:{last.tb_lineno}' if last else '') + reason(exc)


# What a database says about itself: connections, resources, someone stepping in, locks. Everything else can have data in it.
STATES = ('08', '25P', '40', '53', '54', '55', '57', '58')


def reason(exc):
    """Why the database refused or went away: ' (57014, canceling statement due to statement timeout)'. '' for every other error."""
    cause = getattr(exc, 'orig', None)
    if cause is None or not hasattr(cause, 'sqlstate'):
        return ''
    state, said = cause.sqlstate or '', (str(cause).splitlines() or [''])[0]
    if state and not state.startswith(STATES):
        return f' ({state})'
    said = re.sub(r'"[^"]*"|\d+(?:\.\d+){3}|\bhost\S*\s*\S+', '…', said)[:120]
    return f" ({', '.join(part for part in (state, said) if part)})"


def traced(operation, level=logging.DEBUG):
    """Preserve signatures and behavior; never log arguments or returned objects."""
    def decorate(function):
        signature = inspect.signature(function)
        has_job_id = 'job_id' in signature.parameters
        def start():
            configure_logging()
            event('operation.started', level, operation=operation)
            return time.monotonic()

        def finish(started, result):
            if not logger.isEnabledFor(level):
                return
            fields = {'operation': operation, 'duration_ms': round((time.monotonic()-started)*1000, 2)}
            if isinstance(result, dict):
                data = result.get('data', result)
                if isinstance(data, dict) and type(data.get('passed')) is bool:
                    fields['passed'] = data['passed']
                if isinstance(data, dict) and data.get('status') in ('queued', 'running', 'completed', 'failed', 'disabled', 'preparation_blocked', 'waiting_for_benchmark'):
                    fields['outcome'] = data['status']
            event('operation.completed', level, **fields)

        if inspect.iscoroutinefunction(function):
            @functools.wraps(function)
            async def asynchronous(*args, **kwargs):
                started = start()
                try:
                    result = await function(*args, **kwargs)
                    finish(started, result)
                    return result
                except Exception as exc:
                    exception_event(operation, exc, step=level <= logging.DEBUG)
                    raise
            return asynchronous

        @functools.wraps(function)
        def synchronous(*args, **kwargs):
            started = start()
            token = None
            try:
                if has_job_id:
                    bound = signature.bind_partial(*args, **kwargs)
                    job_id = bound.arguments.get('job_id')
                    if type(job_id) is int:
                        token = correlation_id.set('job-' + str(job_id))
                        event('job.step', level, operation=operation, job_id=job_id)
                result = function(*args, **kwargs)
                finish(started, result)
                return result
            except Exception as exc:
                exception_event(operation, exc, step=level <= logging.DEBUG)
                raise
            finally:
                if token is not None: correlation_id.reset(token)
        return synchronous
    return decorate


class RequestLoggingMiddleware:
    def __init__(self, app, routes=()):
        self.app = app
        # Do not log arbitrary paths or query strings: either may contain secrets.
        self.known = {'/health', '/ready', *routes}

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        token = correlation_id.set(uuid4().hex)
        started, status = time.monotonic(), 500
        # Mounted applications receive the full path; compare without the context path.
        path = scope.get('path', '').removeprefix(scope.get('root_path', ''))
        route = path if path in self.known else 'unmatched'
        # Kubernetes probes call these every few seconds; show them only when they fail.
        probe = route in ('/health', '/ready', '/api/v2/health')
        shown = scope.get('root_path', '') + route if route != 'unmatched' else 'an unknown path'
        # Which person used the UI, checked so that a header cannot write anything else into the log.
        auuid = person.clean(dict(scope.get('headers', [])).get(b'x-auuid', b'').decode('latin-1'))
        event('request.started', logging.DEBUG if probe else logging.INFO, method=scope['method'], route=route,
              message=f"Received {scope['method']} {shown}" + (f" from {auuid}" if auuid else ''))

        async def wrapped_send(message):
            nonlocal status
            if message['type'] == 'http.response.start':
                status = message['status']
                message = {**message, 'headers': [(k, v) for k, v in message.get('headers', []) if k.lower() != b'x-request-id'] +
                           [(b'x-request-id', correlation_id.get().encode('ascii'))]}
            await send(message)
        try:
            await self.app(scope, receive, wrapped_send)
        except Exception as exc:
            exception_event('http.request', exc)
            raise
        finally:
            event('request.completed', logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.DEBUG if probe else logging.INFO,
                  method=scope['method'], route=route, status_code=status,
                  message=f"Answered {scope['method']} {shown} with {status} in {round((time.monotonic()-started)*1000)} ms",
                  duration_ms=round((time.monotonic()-started)*1000, 2))
            correlation_id.reset(token)


def child_environment():
    return {**os.environ, 'TRANSFORMATION_TRACE_ID': correlation_id.get() or os.getenv('TRANSFORMATION_TRACE_ID', '')}
