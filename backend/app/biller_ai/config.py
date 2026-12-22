"""Where the organisation's APIs are and how to call them. Existing settings are reused wherever possible."""
import os
import re
from urllib.parse import urlsplit

from app.biller_ai.countries import OPCOS
from app.core.runtime_settings import RuntimeSettings

# Each operation and the values its path needs. The addresses themselves are only ever in configuration.
OPERATIONS = {
    'biller.list': (), 'biller.categories': (), 'biller.get': ('code',), 'biller.create': (), 'biller.update': ('code',),
    'route.get': (), 'route.create': (), 'route.update': (),
    'passthrough.get': (), 'passthrough.create': (), 'passthrough.update': ('id',),
    'template.get': (), 'template.create': (), 'template.update': (), 'template.list': (),
}
TEST_LABELS = {'uat', 'dev', 'sit', 'qa', 'test', 'staging', 'localhost', '127'}


def setting(operation):
    """biller.get is configured by ESB_PATH_BILLER_GET."""
    return 'ESB_PATH_' + operation.replace('.', '_').upper()


def path(operation):
    """The configured path, or an empty string when it is not set."""
    name, value = setting(operation), os.getenv(setting(operation), '').strip()
    if not value:
        return ''
    if not value.startswith('/') or value.startswith('//') or any(c in value for c in '?#\\') or '..' in value:
        raise ValueError(f'{name} must be a path that starts with /, without a query.')
    if set(re.findall(r'\{([^}]*)\}', value)) != set(OPERATIONS[operation]):
        wanted = ' and '.join('{' + part + '}' for part in OPERATIONS[operation])
        raise ValueError(f'{name} must contain {wanted}.' if wanted else f'{name} must not contain braces.')
    return value


def route_prefix():
    """Where the gateway publishes routes: a new route “acme” listens on this path followed by /acme."""
    value = os.getenv('ESB_ROUTE_PREFIX', '').strip().rstrip('/')
    if value and not re.fullmatch(r'(/[\w.\-]+)+', value):
        raise ValueError('ESB_ROUTE_PREFIX must be a path that starts with /.')
    return value


def missing():
    """Properties that still have to be set, by name."""
    return ([] if address() else ['ESB_BASE_URL']) + [setting(operation) for operation in OPERATIONS if not path(operation)] + ([] if route_prefix() else ['ESB_ROUTE_PREFIX'])


def address():
    """The base URL with an {opco} placeholder, or an empty string when it is not known.

    Without ESB_BASE_URL it is taken from JAVA_RUNTIME_URL by replacing the country in the host name.
    """
    given = os.getenv('ESB_BASE_URL', '').strip().rstrip('/')
    if given:
        url = urlsplit(given.replace('{opco}', 'xx'))
        if '{opco}' not in given or url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError('ESB_BASE_URL must be an HTTP(S) address with {opco} where the country code goes, without credentials.')
        return given
    url = urlsplit(RuntimeSettings.from_environment().base_url)
    labels = (url.hostname or '').split('.')
    found = [i for i, label in enumerate(labels) if label.upper() in OPCOS]
    if len(found) != 1:
        return ''
    labels[found[0]] = '{opco}'
    return f"{url.scheme}://{'.'.join(labels)}" + (f':{url.port}' if url.port else '')


def writes_allowed():
    """Changes are on for test environments. Anywhere else they must be switched on deliberately."""
    value = os.getenv('ESB_ALLOW_WRITES', '').strip().lower()
    if value not in ('', 'true', 'false'):
        raise ValueError('ESB_ALLOW_WRITES must be true or false.')
    if value:
        return value == 'true'
    host = urlsplit(address().replace('{opco}', 'xx')).hostname or ''
    return bool(set(host.split('.')) & TEST_LABELS)


def learning_hours():
    """How often live templates are read again to learn from them. 0: only when a person starts it."""
    value = os.getenv('TEMPLATE_LEARNING_EVERY_HOURS', '').strip() or '0'
    if not re.fullmatch(r'\d{1,4}', value):
        raise ValueError('TEMPLATE_LEARNING_EVERY_HOURS must be a whole number of hours, or 0.')
    return int(value)


def simulated():
    """The launcher's own stand-in runs on this computer; a real system never does."""
    return urlsplit(address().replace('{opco}', 'xx')).hostname in ('127.0.0.1', 'localhost')


def service_id():
    return os.getenv('ESB_SERVICE_ID', '').strip() or os.getenv('INGRESS_SERVICE_ID', '').strip()


def headers(opco):
    """Exactly the headers the organisation agreed on, plus the JSON content type."""
    token = os.getenv('ESB_BEARER_TOKEN', '').strip()
    token = token[7:].strip() if token.lower().startswith('bearer ') else token
    token = token or RuntimeSettings.from_environment().bearer_token
    result = {'x-service-id': service_id(),
              'x-channel-name': os.getenv('ESB_CHANNEL_NAME', '').strip() or os.getenv('INGRESS_CHANNEL_NAME', '').strip(),
              'x-app-version': os.getenv('ESB_APP_VERSION', '').strip() or '1.0.0',
              'x-opco-id': opco, 'x-country': opco}
    if token:
        result['Authorization'] = 'Bearer ' + token
    return result


def validate():
    missing(), writes_allowed(), learning_hours()
