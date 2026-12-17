"""Configuration for the organisation's Java execution service."""
import math
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass(frozen=True)
class RuntimeSettings:
    protocol: str = 'legacy'
    request_path: str = ''
    response_path: str = ''
    base_url: str = 'http://127.0.0.1:8090'
    transform_path: str = '/transform'
    health_path: str = '/health'
    timeout_seconds: float = 10.0
    bearer_token: str = field(default='', repr=False)
    tls_verify: bool = True

    def __post_init__(self):
        if self.protocol not in ('legacy', 'sculpt'):
            raise ValueError('JAVA_RUNTIME_PROTOCOL must be legacy or sculpt.')
        url = urlsplit(self.base_url)
        if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError('JAVA_RUNTIME_URL must be an HTTP(S) service URL without credentials, query or fragment.')
        if self.protocol == 'sculpt' and not (self.request_path and self.response_path):
            raise ValueError('Set JAVA_RUNTIME_REQUEST_PATH and JAVA_RUNTIME_RESPONSE_PATH for the sculpt protocol.')
        for path in filter(None, (self.transform_path, self.health_path, self.request_path, self.response_path)):
            if not path.startswith('/') or path.startswith('//') or '?' in path or '#' in path or '..' in path or '\\' in path:
                raise ValueError('Java runtime paths must be absolute service paths, not URLs or traversal paths.')
        if not math.isfinite(self.timeout_seconds) or not 0 < self.timeout_seconds <= 120:
            raise ValueError('JAVA_RUNTIME_TIMEOUT_SECONDS must be greater than zero and at most 120.')
        if '\r' in self.bearer_token or '\n' in self.bearer_token:
            raise ValueError('Java runtime bearer token must not contain line breaks.')

    @classmethod
    def from_environment(cls, env=None):
        env = os.environ if env is None else env
        try:
            timeout = float(env.get('JAVA_RUNTIME_TIMEOUT_SECONDS', '10'))
        except (ValueError, TypeError):
            raise ValueError('JAVA_RUNTIME_TIMEOUT_SECONDS must be numeric.') from None
        verify = env.get('JAVA_RUNTIME_TLS_VERIFY', 'true').strip().lower()
        if verify not in ('true', 'false'):
            raise ValueError('JAVA_RUNTIME_TLS_VERIFY must be true or false.')
        return cls(
            tls_verify=verify == 'true',
            protocol=env.get('JAVA_RUNTIME_PROTOCOL', 'legacy'),
            request_path=env.get('JAVA_RUNTIME_REQUEST_PATH', '').strip(),
            response_path=env.get('JAVA_RUNTIME_RESPONSE_PATH', '').strip(),
            base_url=env.get('JAVA_RUNTIME_URL', 'http://127.0.0.1:8090').rstrip('/'),
            transform_path=env.get('JAVA_RUNTIME_TRANSFORM_PATH', '/transform'),
            health_path=env.get('JAVA_RUNTIME_HEALTH_PATH', '/health'),
            timeout_seconds=timeout,
            # Accept a token copied with its scheme; headers() adds 'Bearer ' itself.
            bearer_token=re.sub(r'^\s*bearer\s+', '', env.get('JAVA_RUNTIME_BEARER_TOKEN', ''), flags=re.I),
        )

    def headers(self):
        return {'Authorization': 'Bearer ' + self.bearer_token} if self.bearer_token else {}
