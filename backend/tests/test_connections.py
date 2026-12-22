"""Connections stay open between calls, and nothing but the connection is shared."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from app.core import connections


@pytest.fixture
def server(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *args):
            pass

        def answer(self):
            body = self.rfile.read(int(self.headers.get('Content-Length') or 0)).decode()
            seen.append({'from': self.client_address[1], 'cookie': self.headers.get('Cookie'), 'body': body, 'method': self.command})
            if rude.pop('close', None):
                self.close_connection = True  # As a gateway does that was just restarted.
                return
            out = json.dumps({'n': len(seen)}).encode()
            self.send_response(200)
            self.send_header('Set-Cookie', 'JSESSIONID=of-somebody; Path=/')
            self.send_header('Content-Length', str(len(out)))
            self.end_headers()
            self.wfile.write(out)
        do_GET = do_POST = answer
    seen, rude = [], {}
    http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    monkeypatch.setattr(connections, '_clients', {})
    http.seen, http.rude, http.url = seen, rude, f'http://127.0.0.1:{http.server_port}/x'
    yield http
    for client in connections._clients.values():
        client.close()
    http.shutdown()
    http.server_close()


def test_one_connection_serves_many_reads_and_carries_no_cookie(server):
    for _ in range(4):
        assert connections.send('GET', server.url, verify=True, again=True, timeout=5).status_code == 200
    assert len({call['from'] for call in server.seen}) == 1 and {call['cookie'] for call in server.seen} == {None}


def test_a_change_has_a_connection_of_its_own(server):
    connections.send('GET', server.url, verify=True, again=True, timeout=5)
    for _ in range(2):
        connections.send('POST', server.url, verify=True, json={'a': 1}, timeout=5)
    assert len({call['from'] for call in server.seen}) == 3


def test_a_read_is_repeated_when_the_connection_was_just_closed_and_a_change_is_not(server):
    connections.send('GET', server.url, verify=True, again=True, timeout=5)
    server.rude['close'] = True
    assert connections.send('POST', server.url, verify=True, again=True, json={'template': 't'}, timeout=5).json() == {'n': 3}
    assert [call['body'] for call in server.seen[1:]] == ['{"template":"t"}'] * 2
    server.rude['close'] = True
    with pytest.raises(httpx.RemoteProtocolError):
        connections.send('POST', server.url, verify=True, json={'a': 1}, timeout=5)
    assert len(server.seen) == 4


def test_many_at_once_do_not_wait_for_each_other(server):
    threads = [threading.Thread(target=connections.send, args=('GET', server.url), kwargs={'verify': True, 'again': True, 'timeout': 5}) for _ in range(30)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert len(server.seen) == 30 and len(connections._clients) == 1
