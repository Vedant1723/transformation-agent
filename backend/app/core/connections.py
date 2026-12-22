"""Connections to the organisation's systems stay open for a while.

A new one for every call means reading all certificates and a handshake, which on the way to UAT can take longer than the call itself.
Nothing else is kept with them: no cookies and no headers, so every call carries exactly what it was given.
"""
import os
import threading
from http.cookiejar import CookieJar, DefaultCookiePolicy

import httpx

# Seconds without a call. Gateways and firewalls drop silent connections after a minute or more, so none of these is dropped under a call.
IDLE = 20
_clients = {}
_lock = threading.Lock()


def _client(verify):
    key = (verify, os.getenv('SSL_CERT_FILE', ''))
    with _lock:
        if key not in _clients:
            _clients[key] = httpx.Client(verify=verify, cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
                                         limits=httpx.Limits(max_connections=None, max_keepalive_connections=20, keepalive_expiry=IDLE))
        return _clients[key]


def send(method, url, *, verify, again=False, **given):
    """again: asking twice does no harm, so this call may use an open connection, and is repeated on a new one if that was closed at the same moment.

    A call that changes something gets a connection of its own: nobody can tell whether one that broke off was done."""
    if not again:
        return httpx.request(method, url, verify=verify, **given)
    try:
        return _client(verify).request(method, url, **given)
    except (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError, httpx.CloseError):
        return httpx.request(method, url, verify=verify, **given)
