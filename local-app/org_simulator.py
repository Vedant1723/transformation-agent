"""Stands in for the organisation's biller, route, pass-through and Sculpt APIs on one computer.

Invented data only, kept in memory. It is not the organisation's system: it follows the real
bodies, uses its own addresses (PATHS), and refuses calls without the agreed headers. Never deploy it.
"""
import copy
import functools
import json
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

import org_templates

CURRENCY = {'CD': 'CDF', 'CG': 'XAF', 'GA': 'XAF', 'KE': 'KES', 'MG': 'MGA', 'MW': 'MWK', 'NE': 'XOF', 'NG': 'NGN', 'RW': 'RWF', 'SC': 'SCR', 'TD': 'XAF', 'TZ': 'TZS', 'UG': 'UGX', 'ZM': 'ZMW'}
# What the launcher puts in the ESB_PATH_ settings.
PATHS = {
    'BILLER_LIST': '/billers', 'BILLER_CATEGORIES': '/biller-categories', 'BILLER_GET': '/billers/{code}', 'BILLER_CREATE': '/billers', 'BILLER_UPDATE': '/billers/{code}',
    'ROUTE_GET': '/routes', 'ROUTE_CREATE': '/routes', 'ROUTE_UPDATE': '/routes/update',
    'PASSTHROUGH_GET': '/pass-throughs', 'PASSTHROUGH_CREATE': '/pass-throughs', 'PASSTHROUGH_UPDATE': '/pass-throughs/{id}',
    'TEMPLATE_GET': '/templates', 'TEMPLATE_CREATE': '/templates', 'TEMPLATE_UPDATE': '/templates/update', 'TEMPLATE_LIST': '/templates/search',
}
HEADERS = ('authorization', 'x-service-id', 'x-channel-name', 'x-app-version', 'x-opco-id', 'x-country')


def mapping(i, name, seq, url, passthrough=None, flow=None, status='ENABLED'):
    return {'partnerId': 1, 'apiName': name, 'seq': seq, 'url': url, 'id': 600 + i, 'optlock': 3, 'passthroughId': passthrough, 'integrationType': 'BACKBONE' if flow else 'ARCHWAY',
            'partnerFlowName': flow, 'status': status, 'skipAPISequence': False}


@functools.lru_cache(maxsize=1)
def partner_templates():
    return org_templates.templates() + org_templates.everyday() + org_templates.flawed() + org_templates.local()


class Country:
    def __init__(self, code):
        self.code, self.billers, self.routes, self.passthroughs, self.templates = code, {}, {}, {}, {}
        low = code.lower()
        for name, title, category, calls in (
                ('demo-power', 'Demo Power', 'ELECTRICITY', ('LookupDetails', 'ProcessTxn', 'TxnStatus', 'ReverseTxn')),
                ('demo-water', 'Demo Water', 'WATER', ('LookupDetails', 'ProcessTxn')),
                ('demo-cards', 'Demo Cards', 'SAVINGS', ('CreateAccount', 'BalanceInquiry', 'ProcessTxn', 'TxnStatus', 'MiniStatement', 'ListCard', 'GetLimits', 'UpdateLimits'))):
            ident = f'{name}-{low}'
            self.routes[ident] = {'routeId': ident, 'uri': f'https://api.{name}.example', 'active': True, 'optLock': 2, 'createdBy': 'demo', 'createdAt': 1790000000000, 'order': 0, 'serviceNames': ['Archway'],
                'predicates': [{'name': 'Path', 'args': {'pattern': f'/partners/{ident}/**'}}],
                'filters': [{'name': 'RewritePath', 'args': {'_genkey_0': f'/partners/{ident}/(?<segment>.*)', '_genkey_1': '/$\\{segment}'}},
                            {'name': 'AuthenticationFilter', 'args': {'username': 'demo-user', 'password': 'demo-password', 'authenticationType': 'BASIC_AUTH'}}],
                'metadata': {'connect-timeout': '5000', 'response-timeout': '15000', 'sslCertificatesConfig': {'skipHostCertificateVerification': name == 'demo-water'}, 'addPayloadInResponseHeaders': False},
                'namespace': 'Billers'}
            rows = []
            for i, call in enumerate(calls):
                if call == 'CreateAccount':
                    flow = f'{ident}-CreateAccount'
                    rows.append(mapping(i, call, 0, None, flow=flow))
                    self.templates[flow] = {'id': uuid.uuid5(uuid.NAMESPACE_URL, flow).hex[:24], 'flowName': flow, 'tenantId': code, 'optLock': 1, 'status': 'ENABLED', 'url': f'https://api.{name}.example/accounts', 'httpMethod': 'POST',
                        'connectionType': 'REST', 'headers': {}, 'requestTransformationType': 'JSONTOJSON', 'requestTemplate': '<#assign body=JsonUtils.getJsonAsMap(input)>{"phone":"${body.request.msisdn}"}',
                        'requestInput': '{"msisdn":"255712345678"}', 'idealRequestOutput': '{"phone":"255712345678"}',
                        'responseTransformationType': None, 'responseTemplate': None, 'namespace': 'Biller', 'serviceNames': [], 'version': '1.0'}
                    continue
                key = uuid.uuid5(uuid.NAMESPACE_URL, ident + call).hex[:24]
                path = '/' + ''.join('-' + c.lower() if c.isupper() else c for c in call).strip('-')
                self.passthroughs[key] = {'id': key, 'name': f'{ident}{path.replace("/", "-")}', 'routeId': ident, 'serviceId': ['demo_web'], 'method': 'POST', 'domain': f'https://api.{name}.example', 'apiUrl': path, 'requestUrl': path,
                    'valid': True, 'deleted': False, 'appVersion': '1.0.0', 'useRewritePathAsApiUrl': False, 'skipReqBodyTransformation': False, 'skipResBodyTransformation': False, 'description': f'{title} {call}'}
                rows.append(mapping(i, call, 0, path, key))
            if name == 'demo-water':
                rows.append(mapping(9, 'TxnStatus', 0, '/txn-status', 'missing-passthrough'))
            self.billers[ident] = {'id': 300 + len(self.billers), 'optlock': 12, 'createdBy': 'demo', 'tenantId': code, 'name': title, 'code': ident, 'status': 'ENABLED', 'channels': ['selfcare'], 'categoryCode': category,
                'routeId': ident, 'integrationType': 'ARCHWAY', 'retryAllowed': name != 'demo-water', 'reversalAllowed': False, 'retryConfigDetails': {'maxRetries': 5, 'delayInRetryInMs': 10000, 'executionPolicy': 'EXPONENTIAL', 'multiplier': 2.0},
                'flows': list(calls), 'flowSeq': {'0': 'LookupDetails', '1': 'ProcessTxn'} if 'LookupDetails' in calls else {'0': 'ProcessTxn'}, 'apiMappings': rows, 'formMappings': [], 'paymentModes': ['Wallet'],
                'acceptsAdhoc': True, 'catalogSupported': False, 'sendForApproval': False, 'defaultCurrency': CURRENCY[code], 'supportedCurrency': [CURRENCY[code]], 'integrationStandard': 'BILLER_STANDARD'}

        for country, record, _ in partner_templates():
            if country == code:
                self.templates[record['flowName']] = copy.deepcopy(record)

    def categories(self):
        return [{'code': c, 'name': c.capitalize()} for c in dict.fromkeys(b['categoryCode'] for b in self.billers.values())]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data=None, status=200, message='SUCCESS'):
        body = json.dumps({'st': status == 200, 'msgid': f'DEMO_{status}', 'msg': message, 'devErrorMessage': None, 'validationError': None, 'data': data}).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_call(self, body=None):
        url = urlsplit(self.path)
        if url.path == '/health':
            return self.reply({'service': 'org-simulator'})
        _, code, path = url.path.split('/', 2)
        code, path = code.upper(), '/' + path
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        absent = [h for h in HEADERS if not self.headers.get(h)]
        if absent:
            return self.reply(status=401, message='Missing header: ' + ', '.join(absent))
        if code not in CURRENCY or self.headers['x-opco-id'] != code or self.headers['x-country'] != code:
            return self.reply(status=400, message='The country in the address and headers is different.')
        # A test can make a country fail: trouble(code, path, query) returns a status, or None.
        failed = self.server.trouble(code, path, query) if self.server.trouble else None
        if failed:
            return self.reply(status=failed, message='This country has a problem.')
        here = self.server.countries.setdefault(code, None) or self.server.countries.__setitem__(code, Country(code)) or self.server.countries[code]
        if body is None:
            if path == '/billers':
                rows = [b for b in here.billers.values() if b['categoryCode'].lower() == query.get('categoryCode', '').lower()]
                return self.reply([{k: b[k] for k in ('code', 'name', 'status', 'categoryCode', 'routeId')} for b in rows])
            if path.startswith('/billers/'):
                found = here.billers.get(unquote(path.rsplit('/', 1)[1]))
                return self.reply(found) if found else self.reply(status=404, message='Record not found')
            if path == '/biller-categories':
                return self.reply(here.categories())
            if path == '/templates/search':
                # Like the real listing: a page without a data wrapper, and the country also in an “opco” header.
                if self.headers.get('opco') != code:
                    return self.reply(status=400, message='opco header is required')
                words = (query.get('flowName') or query.get('name') or '').lower()
                rows = sorted((t for t in here.templates.values() if words in t['flowName'].lower()), key=lambda t: t['flowName'])
                page, size = int(query.get('page', 0)), min(int(query.get('size', 10)), self.server.largest_page)
                chunk = rows[page * size:(page + 1) * size]
                body = json.dumps({'st': True, 'msgid': 'SPINE_200', 'msg': 'SPINE_200.SUCCESS', 'totalElements': len(rows), 'totalPages': max(1, -(-len(rows) // size)),
                                   'size': size, 'numberOfElements': len(chunk), 'number': page, 'last': (page + 1) * size >= len(rows), 'first': page == 0, 'content': chunk}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            if path == '/routes':
                found = here.routes.get(query.get('routeId'))
                found = [found] if found else None
            elif path == '/pass-throughs':
                found = [p for p in here.passthroughs.values() if p['routeId'] == query.get('routeId')] or None
            elif path == '/templates':
                found = here.templates.get(query.get('flowName'))
                found = found if found and str(found.get('tenantId')) == query.get('tenantId') else None
            else:
                return self.reply(status=404, message='No such API')
            return self.reply(found) if found else self.reply(status=404, message='Record not found')
        now = int(time.time() * 1000)
        def create(store, key, extra):
            if not body.get(key):
                return self.reply(status=400, message=f'{key} is required')
            if body[key] in store:
                return self.reply(status=409, message='Already exists')
            store[body[key]] = {**body, **extra}
            return self.reply(store[body[key]])
        def update(store, ident, lock):
            live = store.get(ident)
            if live is None:
                return self.reply(status=404, message='Record not found')
            if lock and body.get(lock) != live.get(lock):
                return self.reply(status=409, message='Record was changed by someone else')
            store[ident] = {**live, **body, **({lock: live[lock] + 1} if lock and lock in live else {})}
            return self.reply(store[ident])
        if path == '/billers':
            return create(here.billers, 'code', {'id': now % 100000, 'optlock': 0, 'tenantId': code, 'status': body.get('status', 'ENABLED')})
        if path.startswith('/billers/'):
            return update(here.billers, unquote(path.rsplit('/', 1)[1]), 'optlock')
        if path == '/routes':
            return create(here.routes, 'routeId', {'optLock': 0, 'createdAt': now})
        if path == '/routes/update':
            return update(here.routes, body.get('routeId'), 'optLock')
        if path == '/pass-throughs':
            body['id'] = uuid.uuid4().hex[:24]
            return create(here.passthroughs, 'id', {})
        if path.startswith('/pass-throughs/'):
            names = {'api_url': 'apiUrl', 'request_url': 'requestUrl', 'app-version': 'appVersion', 'service_id': 'serviceId', 'use_rewrite_path_as_api_url': 'useRewritePathAsApiUrl'}
            for old, new in names.items():
                if old in body:
                    body[new] = body.pop(old)
            return update(here.passthroughs, unquote(path.rsplit('/', 1)[1]), None)
        if path == '/templates':
            return create(here.templates, 'flowName', {'id': uuid.uuid4().hex[:24], 'optLock': 0})
        if path == '/templates/update':
            return update(here.templates, body.get('flowName'), 'optLock')
        return self.reply(status=404, message='No such API')

    def do_GET(self):
        self.handle_call()

    def do_POST(self):
        self.handle_call(json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or '{}'))


def serve(port):
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.countries, server.trouble, server.largest_page = {}, None, 200
    return server


if __name__ == '__main__':
    number = int(sys.argv[1]) if len(sys.argv) > 1 else 8100
    running = serve(number)
    print(f'Organisation API simulator ready on port {number}', flush=True)
    running.serve_forever()
