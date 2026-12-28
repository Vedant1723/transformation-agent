"""Contracts that programs read: Postman, OpenAPI and Swagger, Insomnia, HAR, WSDL, SoapUI, RAML, API Blueprint and plain JSON.

Every function returns the APIs of one file in the same form that document_sections gives for a document.
"""
import json
import re
from urllib.parse import parse_qsl, urlsplit
from xml.sax.saxutils import escape

from lxml import etree

from app.transformations import document_formats, document_links, document_parameters
from app.transformations.document_payloads import find_payloads, looks_failed, looks_like_response, new_operation
from app.transformations.document_reader import xml
from app.transformations.document_sections import VERB, is_generic, title

URL_FIELDS = document_parameters.ONLY_ADDRESS


def sample(text):
    """The first sample in a text as a record, or None."""
    if not isinstance(text, str) or not text.strip():
        return None
    found = next((f for f in find_payloads(text) if f[2] is not None), None)
    return {'format': found[1], 'payload': found[2], 'page': None} if found else None


def spoken(name):
    """payment_request and paymentRequest as words."""
    return re.sub(r'\s+', ' ', re.sub(r'[_\-.]+', ' ', re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', str(name or '')))).strip()


def answers(item, found):
    """found: (status code or None, record). The first good one and the first failed one."""
    for code, record in found:
        if not record:
            continue
        bad = code >= 400 if isinstance(code, int) else looks_failed(record['payload'], record['format'])
        if not bad and isinstance(code, int) and item['response'] is None and looks_failed(record['payload'], record['format']) and any(c == code and r and not looks_failed(r['payload'], r['format']) for c, r in found):
            bad = True  # Some partners answer 200 and say "failed" inside.
        side = 'errorResponse' if bad else 'response'
        item[side] = item[side] or record


# ---------------------------------------------------------------- Postman, Insomnia, HAR

def from_postman(data):
    operations = []
    variables = {v.get('key'): str(v.get('value') or '') for v in data.get('variable') or [] if isinstance(v, dict)}
    fill = lambda text: re.sub(r'\{\{([^}]+)\}\}', lambda m: variables.get(m[1].strip()) or m[1], str(text or ''))
    # Text about the whole collection or a folder says nothing about one request, but a saved example may be all there is.
    def body(text):
        return sample(fill(text))

    def parameters(url, item):
        """The fields that the address carries, for a request without a body."""
        if not isinstance(url, dict):
            return {}
        for kind, place in (('variable', 'path'), ('query', 'query')):
            for one in url.get(kind) or []:
                if isinstance(one, dict) and one.get('key') and not one.get('disabled'):
                    told = one.get('description')
                    told = told.get('content') if isinstance(told, dict) else told
                    item['carried'].append({'name': str(one['key']), 'place': place, 'example': fill(one.get('value')), **({'description': str(told)[:300]} if told else {})})
        return {one['name']: one['example'] for one in item['carried']}

    def walk(items, depth=0):
        for entry in items or []:
            if not isinstance(entry, dict):
                continue
            if 'item' in entry and depth < 12:
                walk(entry['item'], depth + 1)
            request = entry.get('request')
            if isinstance(request, str):
                request = {'method': 'GET', 'url': request}
            if not isinstance(request, dict):
                continue
            item = new_operation(titled(entry.get('name'), entry['request'].get('url') if isinstance(entry.get('request'), dict) else entry.get('request')))
            told = request.get('description') or entry.get('description')
            told = told.get('content') if isinstance(told, dict) else told
            item['text'] = [item['name']] + ([str(told)] if told else [])
            url = request.get('url')
            item['url'] = fill(url.get('raw') if isinstance(url, dict) else url)
            item['method'] = str(request.get('method') or '').upper()
            item['headers'] = [{'name': h['key'], 'example': 'Bearer …' if 'auth' in h['key'].lower() else fill(h.get('value'))}
                               for h in request.get('header') or [] if isinstance(h, dict) and h.get('key')]
            content = request.get('body') or {}
            mode = content.get('mode')
            if mode in ('urlencoded', 'formdata'):
                form = {p['key']: fill(p.get('value')) for p in content.get(mode) or [] if isinstance(p, dict) and p.get('key') and not p.get('disabled')}
                item['request'] = {'format': 'JSON', 'payload': form, 'page': None} if form else None
            elif mode == 'graphql':
                item['request'] = body((content.get('graphql') or {}).get('variables'))
            else:
                item['request'] = body(content.get('raw'))
            saved = [r for r in entry.get('response') or [] if isinstance(r, dict)]
            if item['request'] is None:
                # Some people save the body only with an example.
                item['request'] = next((r for r in (body(((s.get('originalRequest') or {}).get('body') or {}).get('raw')) for s in saved if isinstance(s.get('originalRequest'), dict)) if r), None)
            if item['request'] is None:
                carried = parameters(url, item)
                if carried:
                    item['request'] = {'format': 'JSON', 'payload': carried, 'page': None}
                    item['warnings'].append(URL_FIELDS)
            answers(item, [(s.get('code') if isinstance(s.get('code'), int) else None, body(s.get('body'))) for s in saved])
            if not item['response']:
                # Without a saved example the answer is sometimes written into the description or a test.
                shown = [f for f in find_payloads(str(told or ''))] if told else []
                extra = [{'format': f[1], 'payload': f[2], 'page': None} for f in shown if f[2] is not None and (looks_like_response(f[2], f[1]) or item['request'])]
                extra = [e for e in extra if not item['request'] or e['payload'] != item['request']['payload']]
                answers(item, [(None, e) for e in extra[:4]])
            if item['request'] and not item['response']:
                item['warnings'].append('This request has no saved response. Save an example response in Postman, or paste one.')
            operations.append(item)
    if isinstance(data.get('requests'), list) and 'item' not in data:  # Version 1.
        for old in data['requests']:
            if isinstance(old, dict):
                form = [{'key': p.get('key'), 'value': p.get('value')} for p in old.get('data') or [] if isinstance(p, dict)] if isinstance(old.get('data'), list) else []
                walk([{'name': old.get('name'), 'request': {'method': old.get('method'), 'url': old.get('url'), 'description': old.get('description'),
                       'body': {'mode': 'urlencoded', 'urlencoded': form} if form else {'mode': 'raw', 'raw': old.get('rawModeData') or (old.get('data') if isinstance(old.get('data'), str) else '')}},
                       'response': [{'code': (r.get('responseCode') or {}).get('code'), 'body': r.get('text')} for r in old.get('responses') or [] if isinstance(r, dict)]}])
    walk(data.get('item'))
    return operations


def from_insomnia(data):
    """An Insomnia export: a flat list of resources (version 4), or a tree (version 5). It holds no answers."""
    operations, values = [], {}
    if isinstance(data.get('collection'), list):
        entries, todo = [], [(e, 0) for e in data['collection'] if isinstance(e, dict)]
        while todo:
            entry, depth = todo.pop(0)
            if entry.get('children') and depth < 12:
                todo = [(c, depth + 1) for c in entry['children'] if isinstance(c, dict)] + todo
            elif entry.get('url') is not None:
                entries.append({**entry, 'description': (entry.get('meta') or {}).get('description') or entry.get('description')})
        values = ((data.get('environments') or {}).get('data') or {}) if isinstance(data.get('environments'), dict) else {}
    else:
        found = [r for r in data.get('resources') or [] if isinstance(r, dict)]
        entries = [r for r in found if r.get('_type') == 'request']
        for r in found:
            if r.get('_type') == 'environment' and isinstance(r.get('data'), dict):
                values = {**r['data'], **values}
    fill = lambda text: re.sub(r'\{\{\s*(?:_\.)?([\w.-]+)\s*\}\}', lambda m: str(values.get(m[1]) or '{' + m[1] + '}'), str(text or ''))
    for entry in entries:
        item = new_operation(str(entry.get('name') or 'Request')[:90])
        item['text'] = [item['name']] + ([str(entry['description'])] if entry.get('description') else [])
        item['method'], item['url'] = str(entry.get('method') or '').upper(), fill(entry.get('url'))
        item['headers'] = [{'name': h['name'], 'example': 'Bearer …' if 'auth' in str(h['name']).lower() else fill(h.get('value'))} for h in entry.get('headers') or [] if isinstance(h, dict) and h.get('name')]
        body = entry.get('body') or {}
        form = {p['name']: fill(p.get('value')) for p in body.get('params') or [] if isinstance(p, dict) and p.get('name')} if isinstance(body, dict) else {}
        item['request'] = {'format': 'JSON', 'payload': form, 'page': None} if form else sample(fill(body.get('text') if isinstance(body, dict) else body))
        carried = {p['name']: fill(p.get('value')) for p in entry.get('parameters') or [] if isinstance(p, dict) and p.get('name')}
        if item['request'] is None and carried:
            item['request'] = {'format': 'JSON', 'payload': carried, 'page': None}
            item['warnings'].append(URL_FIELDS)
        operations.append(item)
    return operations


def from_har(data):
    """A recording of a browser: only calls that carry data, each address once."""
    operations, seen = [], {}
    for entry in (data.get('log') or {}).get('entries') or []:
        ask, answer = entry.get('request') or {}, entry.get('response') or {}
        url, method = str(ask.get('url') or ''), str(ask.get('method') or '').upper()
        content = answer.get('content') or {}
        if method in ('OPTIONS', 'HEAD') or content.get('encoding') == 'base64' or re.search(r'(?i)\.(?:js|css|png|jpe?g|gif|svg|ico|woff2?|ttf|map|html?)(?:\?|$)', url):
            continue
        posted = ask.get('postData') or {}
        form = {p['name']: str(p.get('value') or '') for p in posted.get('params') or [] if isinstance(p, dict) and p.get('name')}
        sent = sample(posted.get('text')) or ({'format': 'JSON', 'payload': form, 'page': None} if form else None)
        query = {q['name']: str(q.get('value') or '') for q in ask.get('queryString') or [] if isinstance(q, dict) and q.get('name')} or dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
        got = sample(content.get('text'))
        if not (sent or got):
            continue
        # SOAP messages all go to one address, so what is asked for tells them apart.
        soap = message_name(sent['payload']) if sent and sent['format'] == 'XML' else ''
        place = (method, url.split('?')[0], soap)
        item = seen.get(place)
        if item is None:
            note = str(entry.get('comment') or ask.get('comment') or '').strip()  # What the person who made the recording called it.
            item = seen[place] = new_operation(((note if re.fullmatch(r'[^\n]{3,90}', note) else '') or soap or name_from_address(url) or f'{method} {urlsplit(url).path}')[:90])
            item['text'] = [item['name']]
            item['method'], item['url'] = method, url
            item['headers'] = [{'name': h['name'], 'example': 'Bearer …' if 'auth' in h['name'].lower() else str(h.get('value') or '')[:200]} for h in ask.get('headers') or []
                               if isinstance(h, dict) and h.get('name') and re.match(r'(?i)x-|auth|content-type|soapaction|api', h['name']) and not re.search(r'(?i)cookie', h['name'])]
            operations.append(item)
        if item['request'] is None:
            item['request'] = sent
            if sent is None and query:
                item['request'] = {'format': 'JSON', 'payload': query, 'page': None}
                item['warnings'].append(URL_FIELDS)
        answers(item, [(answer.get('status') if isinstance(answer.get('status'), int) and answer['status'] else None, got)])
    return operations


def message_name(payload):
    """payBill of a SOAP message with <ns:payBillRequest> in its body."""
    tags = [t for t in re.findall(r'<(?:[\w.-]+:)?([A-Za-z_][\w.-]*)', payload) if t.lower() not in ('envelope', 'header', 'body', 'xml')]
    bare = re.sub(r'(?i)(?<=\w)[_-]?(?:request|req|rq|input|response|resp|rs|result|output|return)(?:message|msg|type)?$', '', tags[0]) if tags else ''
    return '' if is_generic(spoken(bare)) else bare


def name_from_address(url):
    """Words for an API that has no name: /api/v2/bills/enquiry is "Bills enquiry"."""
    path = re.sub(r'(?i)^(?:https?://[^/]+|\{\{?[^}]*\}?\}|<[^>]*>|\[[^\]]*\]|[\w-]+(?:\.[\w-]+)+(?::\d+)?(?=/|$))', '', str(url or '').split('?')[0])
    parts = [p for p in path.split('/') if p and not re.match(r'[{:<\[$]', p) and not re.fullmatch(r'(?i)v\d+(?:[._]\d+)*|api|rest|ws|services?|index|[\d-]+|[0-9a-f]{8}-[0-9a-f-]{20,}|(?=\w*\d)[0-9a-f]{12,}|[a-z]{0,6}[-_]?\d{4,}[\w-]*|[A-Z]{1,4}[-_]?\d{1,3}', p)]
    words = ' '.join(spoken(re.sub(r'\.\w{2,5}$', '', p)) for p in parts[-2:])
    return (words[:1].upper() + words[1:])[:90]


def titled(name, url):
    """The name that a tool gives a request. Many are only its address, and then the last words of that say more."""
    name = re.sub(r'\s+', ' ', str(name or '')).strip()
    if re.match(r'(?i)(?:(?:get|post|put|patch|delete)\s+)?(?:https?://|\{\{|www\.|localhost\b)', name):
        raw = url.get('raw') if isinstance(url, dict) else url
        name = name_from_address(raw if isinstance(raw, str) and raw else name.split(' ')[0]) or name
    return name[:90] or 'Request'


# ---------------------------------------------------------------- OpenAPI

def from_openapi(data):
    def resolve(node, seen=()):
        while isinstance(node, dict) and '$ref' in node:
            reference = node['$ref']
            if reference in seen or not isinstance(reference, str) or not reference.startswith('#/'):
                return {}
            seen += (reference,)
            node = data
            for name in reference[2:].split('/'):
                node = node.get(name.replace('~1', '/').replace('~0', '~'), {}) if isinstance(node, dict) else {}
        return node if isinstance(node, dict) else {}
    build = lambda schema, fields: schema_sample(schema, fields, resolve)

    def side(content):
        media = content.get('content') if isinstance(content.get('content'), dict) else {}
        chosen = next((media[m] for m in media if 'json' in m), None) or next((media[m] for m in media if isinstance(media[m], dict)), None) or {}
        schema = chosen.get('schema') or content.get('schema')
        fields = []
        payload = build(schema, fields) if schema else None
        named = [resolve(e).get('value') for e in (chosen.get('examples') or {}).values()] if isinstance(chosen.get('examples'), dict) else []
        examples = content.get('examples') if isinstance(content.get('examples'), dict) else {}
        # Swagger 2.0 keeps examples under the response, by content type, or on the schema itself.
        for example in [chosen.get('example')] + named + [examples[m] for m in examples if 'json' in m] + list(examples.values()) + ([resolve(schema).get('example')] if schema else []):
            if isinstance(example, str):
                read = sample(example)
                if read:
                    return read, fields
            if isinstance(example, (dict, list)) and example:
                payload, schema = example, None
                break
        if isinstance(payload, list) and payload and isinstance(payload[0], dict) or isinstance(payload, dict) and payload:
            return {'format': 'JSON', 'payload': payload, 'page': None, **({'built': True} if schema else {})}, fields
        return None, []
    operations, common = [], places_of(data)
    for path, methods in (data.get('paths') or {}).items():
        methods = resolve(methods) if isinstance(methods, dict) else {}
        shared = [resolve(p) for p in methods.get('parameters') or []]
        for method, spec in methods.items():
            if method not in ('get', 'post', 'put', 'patch', 'delete') or not isinstance(spec, dict):
                continue
            called = str(spec.get('summary') or spec.get('operationId') or f'{method.upper()} {path}').strip().split('\n')[0]
            item = new_operation(called[:90].strip(' .') or f'{method.upper()} {path}'[:90])
            item['text'] = [str(spec[k]) for k in ('summary', 'description') if spec.get(k)]
            places = places_of(spec) or common
            item['method'], item['url'] = method.upper(), (places[0][1] if places else '') + str(path)
            own = [resolve(p) for p in spec.get('parameters') or []]
            parameters = own + [p for p in shared if (p.get('name'), p.get('in')) not in {(q.get('name'), q.get('in')) for q in own}]
            content = resolve(spec.get('requestBody')) or next((p for p in parameters if p.get('in') == 'body'), {})
            item['request'], item['tables']['request'] = side(content)
            item['headers'] = [{'name': p['name'], 'required': bool(p.get('required'))} for p in parameters if p.get('in') == 'header' and p.get('name')]
            query = [p for p in parameters if p.get('in') in ('query', 'path', 'formData') and p.get('name')]
            for p in query:
                if p['in'] != 'formData':
                    fields = []
                    schema_sample({**(resolve(p.get('schema')) or {k: v for k, v in p.items() if k != 'required'}), **{k: p[k] for k in ('description', 'example') if p.get(k)}}, fields, resolve, str(p['name']), required=bool(p.get('required')))
                    item['carried'] += [{**f, 'name': str(p['name']), 'place': p['in']} for f in fields[:1]]
            if item['request'] is None and query:
                schema = {'type': 'object', 'properties': {p['name']: {**(p.get('schema') or p), **{k: p[k] for k in ('description', 'example') if p.get(k)}} for p in query}, 'required': [p['name'] for p in query if p.get('required') is True]}
                item['request'] = {'format': 'JSON', 'payload': build(schema, item['tables']['request']), 'page': None, 'built': True}
                if any(p.get('in') != 'formData' for p in query):
                    item['warnings'].append(URL_FIELDS)
            for code, answer in (spec.get('responses') or {}).items():
                record, fields = side(resolve(answer))
                good = str(code).startswith('2') or str(code) == 'default' and not item['response']
                if record and good and not item['response']:
                    item['response'], item['tables']['response'] = record, fields
                elif record and not item['errorResponse'] and not good:
                    item['errorResponse'] = record
            operations.append(item)
    return operations


def places_of(data):
    """[(environment, address)] of the servers in an OpenAPI file, the one to test with first. What runs on the computer of the writer comes last."""
    if data.get('host') and not data.get('servers'):  # Swagger 2.0
        schemes = data.get('schemes') if isinstance(data.get('schemes'), list) and data.get('schemes') else ['https']
        servers = [{'url': f"{'https' if 'https' in schemes else schemes[0]}://{data['host']}{data.get('basePath') or ''}"}]
    else:
        servers = [server for server in data.get('servers') or [] if isinstance(server, dict)] if isinstance(data.get('servers'), list) else []
    found = []
    for server in servers:
        url = str(server.get('url') or '')
        for name, held in (server.get('variables') or {}).items() if isinstance(server.get('variables'), dict) else ():
            # https://{environment}.partner.com with the values sandbox and api.
            values = [held.get('default'), *(held.get('enum') if isinstance(held.get('enum'), list) else [])] if isinstance(held, dict) else []
            url = url.replace('{' + str(name) + '}', str(next((value for value in values if document_links.environment(str(value)) == 'UAT'), values[0] if values else '') or ''))
        found.append((document_links.environment(str(server.get('description') or ''), url), url.rstrip('/')))
    here = re.compile(r'(?i)https?://(?:localhost|127\.|0\.0\.0\.0|\[?::1|host\.docker)')
    return sorted(found, key=lambda one: (bool(here.match(one[1])), not one[1].lower().startswith('http'), {'UAT': 0, '': 1, 'Production': 2}[one[0]]))


def schema_sample(schema, fields, resolve=lambda node: node if isinstance(node, dict) else {}, path='', depth=0, required=False, inside=()):
    """An example of a JSON schema; every plain field is added to fields with its rules."""
    reference = schema.get('$ref') if isinstance(schema, dict) else None
    if reference and reference in inside or depth > 12:
        return {} if reference else ''
    inside = inside + (reference,) if reference else inside
    schema = resolve(schema)
    if schema.get('allOf'):
        merged = {'properties': {}, 'required': []}
        for option in map(resolve, schema['allOf']):
            merged['properties'].update(option.get('properties') or {})
            merged['required'] += option.get('required') or []
        schema = {**schema, 'properties': {**merged['properties'], **(schema.get('properties') or {})}, 'required': merged['required'] + (schema.get('required') if isinstance(schema.get('required'), list) else [])}
    for option in ('oneOf', 'anyOf'):
        if schema.get(option) and not schema.get('properties'):
            usable = [o for o in map(resolve, schema[option]) if o.get('type') != 'null']
            schema = usable[0] if usable else {}
    kind = schema.get('type')
    kind = next((k for k in kind if k != 'null'), 'string') if isinstance(kind, list) else kind
    if kind == 'object' or schema.get('properties'):
        needed = schema.get('required') if isinstance(schema.get('required'), list) else []
        if not schema.get('properties') and isinstance(schema.get('example'), dict):
            return schema['example']
        return {name: schema_sample(child, fields, resolve, f'{path}.{name}'.strip('.'), depth + 1, name in needed, inside)
                for name, child in (schema.get('properties') or {}).items()}
    if kind == 'array':
        if isinstance(schema.get('example'), list) and schema['example'] and not isinstance(schema['example'][0], dict):
            return schema['example']
        return [schema_sample(schema.get('items') or {}, fields, resolve, path + '.0', depth + 1, False, inside)]
    item = {'name': path, 'type': {'integer': 'number', 'number': 'number', 'boolean': 'boolean'}.get(kind, 'string'), 'required': required}
    for source, target in (('maxLength', 'max_length'), ('minLength', 'min_length'), ('minimum', 'min'), ('maximum', 'max')):
        if isinstance(schema.get(source), (int, float)):
            item[target] = schema[source]
    if isinstance(schema.get('enum'), list):
        item['enum'] = [str(v) for v in schema['enum'] if v is not None][:30]
    if schema.get('description'):
        item['description'] = str(schema['description'])[:300]
        if item['type'] == 'string' and 'max_length' not in item:
            item.update(document_formats.limits(item['description']))
    fields.append(item)
    listed = schema.get('examples') if isinstance(schema.get('examples'), list) else []
    example = schema.get('example', schema.get('default', schema.get('const', (listed or schema.get('enum') or [None])[0])))
    if example is not None and not isinstance(example, (dict, list)) and any(k in schema for k in ('example', 'examples', 'default', 'const')):
        item['example'] = str(example).lower() if isinstance(example, bool) else str(example)[:200]
    if example is None and (shown := document_formats.example(schema.get('description'), item['type'])):
        item['example'] = shown
        example = shown.lower() == 'true' if item['type'] == 'boolean' else (float if '.' in shown else int)(shown) if item['type'] == 'number' else shown
    if example is None or isinstance(example, (dict, list)):
        return 0 if item['type'] == 'number' else False if item['type'] == 'boolean' else ''
    return str(example) if item['type'] == 'string' and not isinstance(example, (str, bool)) else example


# ---------------------------------------------------------------- RAML and API Blueprint

def from_raml(data):
    types = {**(data.get('types') or data.get('schemas') or {})} if isinstance(data.get('types') or data.get('schemas') or {}, dict) else {}
    base = str(data.get('baseUri') or '').replace('{version}', str(data.get('version') or '')).rstrip('/')

    def as_schema(node, depth=0):
        """A RAML type as a JSON schema."""
        if depth > 10:
            return {}
        if isinstance(node, str):
            name = node.strip()
            if name.startswith('{'):
                try:
                    return json.loads(name)
                except ValueError:
                    return {}
            if name.endswith('[]'):
                return {'type': 'array', 'items': as_schema(name[:-2], depth + 1)}
            if name in types:
                return as_schema(types[name], depth + 1)
            return {'type': {'number': 'number', 'integer': 'integer', 'boolean': 'boolean'}.get(name, 'string')}
        if not isinstance(node, dict):
            return {'type': 'string'}
        if isinstance(node.get('properties'), dict):
            found, needed = {}, []
            parent = as_schema(node['type'], depth + 1) if isinstance(node.get('type'), str) and node['type'] in types else {}
            for name, value in node['properties'].items():
                bare = str(name).rstrip('?')
                found[bare] = as_schema(value, depth + 1)
                if not str(name).endswith('?') and not (isinstance(value, dict) and value.get('required') is False):
                    needed.append(bare)
            return {'type': 'object', 'properties': {**(parent.get('properties') or {}), **found}, 'required': needed + (parent.get('required') or [])}
        kind = as_schema(node.get('type') or 'string', depth + 1)
        if kind.get('type') == 'array' and node.get('items'):
            kind = {'type': 'array', 'items': as_schema(node['items'], depth + 1)}
        return {**kind, **{k: node[k] for k in ('description', 'enum', 'maxLength', 'minLength', 'example', 'default') if k in node}}

    def side(body):
        if not isinstance(body, dict):
            return (None, []) if not isinstance(body, str) else describe({'type': body})
        chosen = next((v for k, v in body.items() if 'json' in str(k)), None) or next((v for k, v in body.items() if '/' in str(k)), None)
        return describe(chosen if chosen is not None else body)

    def describe(media):
        if isinstance(media, str):
            media = {'type': media}
        if not isinstance(media, dict):
            return None, []
        shown = [media.get('example')] + [e.get('value', e) if isinstance(e, dict) else e for e in (list(media['examples'].values()) if isinstance(media.get('examples'), dict) else media.get('examples') or [])]
        fields = []
        if isinstance(media.get('formParameters') or media.get('properties'), dict):
            schema = as_schema({'properties': media.get('formParameters') or media.get('properties')})
        else:
            schema = as_schema(media.get('type') or media.get('schema') or {})
        built = schema_sample(schema, fields) if schema.get('properties') else None
        for example in shown:
            record = sample(example) if isinstance(example, str) else {'format': 'JSON', 'payload': example, 'page': None} if isinstance(example, dict) and example else None
            if record:
                return record, fields
        return ({'format': 'JSON', 'payload': built, 'page': None, 'built': True} if built else None), fields
    operations = []

    def walk(node, path, depth=0):
        for name, value in node.items():
            if str(name).startswith('/') and isinstance(value, dict) and depth < 12:
                walk({**({'uriParameters': {**(node.get('uriParameters') or {}), **(value.get('uriParameters') or {})}} if node.get('uriParameters') or value.get('uriParameters') else {}), **{k: v for k, v in value.items() if k != 'uriParameters'}}, path + str(name), depth + 1)
            elif str(name) in ('get', 'post', 'put', 'patch', 'delete') and isinstance(value, (dict, type(None))):
                spec = value or {}
                item = new_operation(str(spec.get('displayName') or node.get('displayName') or (name_from_address(path) if not spec.get('description') else '') or f'{str(name).upper()} {path}')[:90])
                item['text'] = [item['name']] + ([str(spec['description'])] if spec.get('description') else [])
                item['method'], item['url'] = str(name).upper(), base + path
                item['headers'] = [{'name': str(h)} for h in spec.get('headers') or {}] if isinstance(spec.get('headers'), dict) else []
                item['request'], item['tables']['request'] = side(spec.get('body'))
                carried = {**(node.get('uriParameters') or {}), **(spec.get('queryParameters') or {})}
                for name_, held in carried.items():
                    fields = []
                    schema_sample(as_schema(held), fields, path=str(name_).rstrip('?'), required=not str(name_).endswith('?') and not (isinstance(held, dict) and held.get('required') is False))
                    item['carried'] += [{**f, 'name': str(name_).rstrip('?'), 'place': 'query' if name_ in (spec.get('queryParameters') or {}) else 'path'} for f in fields[:1]]
                if item['request'] is None and carried:
                    fields = []
                    item['request'] = {'format': 'JSON', 'payload': schema_sample(as_schema({'properties': carried}), fields), 'page': None, 'built': True}
                    item['tables']['request'] = fields
                    item['warnings'].append(URL_FIELDS)
                for code, answer in (spec.get('responses') or {}).items() if isinstance(spec.get('responses'), dict) else ():
                    record, fields = side((answer or {}).get('body')) if isinstance(answer, dict) else (None, [])
                    good = str(code).startswith('2')
                    if record and good and not item['response']:
                        item['response'], item['tables']['response'] = record, fields
                    elif record and not good:
                        item['errorResponse'] = item['errorResponse'] or record
                operations.append(item)
    walk(data, '')
    return operations


def from_blueprint(text):
    """API Blueprint: Markdown with "+ Request" and "+ Response 200", and the samples indented below them."""
    lines, operations = text.split('\n'), []
    host = next((m[1].strip().rstrip('/') for m in (re.match(r'HOST:\s*(\S+)', line) for line in lines[:40]) if m), '')
    path, current, side, code, held, shared, prose, attributes = '', None, None, None, [], [], [], []
    group = ''

    def store():
        nonlocal held, attributes
        if current is not None and side:
            record = sample('\n'.join(held))
            if record is None and attributes:
                from app.transformations.document_parser import sample_from_fields
                built = sample_from_fields(attributes)
                record = {'format': 'JSON', 'payload': built, 'page': None} if built else None
            if side == 'request':
                current['request'] = current['request'] or record
                current['tables']['request'] += attributes
            elif side == 'response':
                answers(current, [(code, record)])
                current['tables']['response'] += attributes if not code or code < 400 else []
        held, attributes = [], []
    parameters = []
    for line in lines:
        heading = re.match(r'(#{1,6})\s+(.*?)\s*#*\s*$', line)
        if heading:
            store()
            side = None
            name = heading[2]
            place = re.search(rf'\[(?:({VERB})\s*)?([^\]\s]*)\]\s*$', name) or re.match(rf'({VERB})\s+(\S+)()', name)
            called = re.sub(r'\s*\[[^\]]*\]\s*$', '', name).strip()
            if place and (place[1] or place[2]):
                if place[2]:
                    path = place[2]
                    shared = [] if not place[1] else shared
                if place[1]:
                    current = new_operation((called if called and not re.fullmatch(rf'{VERB}(?:\s+\S+)?', called) else group or name_from_address(path) or f'{place[1]} {path}')[:90])
                    current['method'], current['url'] = place[1], host + re.sub(r'\{[?&][^}]*\}', '', path)
                    current['text'], current['_carried'] = [current['name']], list(shared) + [{'name': p, 'type': 'string'} for q in re.findall(r'\{[?&]([^}]*)\}', path) for p in q.split(',')]
                    operations.append(current)
                else:
                    current, group = None, called
            else:
                current = None
            continue
        section = re.match(r'\s{0,3}[+*-]\s+(Request|Response|Parameters?|Attributes?|Model|Body|Headers|Schema)\b\s*(\d{3})?(.*)$', line)
        nested = re.match(r'\s{4,}[+*-]\s+(Body|Headers|Attributes?|Schema|Parameters?)\b', line)
        if section and section[1] in ('Request', 'Response', 'Model'):
            store()
            side, code = section[1].lower(), int(section[2]) if section[2] else None
            continue
        if section or nested:
            kind = (section or nested)[1].lower()
            if kind.startswith('parameter'):
                store()
                side = 'parameters'
            elif kind.startswith('attribute'):
                side = side if side in ('request', 'response') else 'request'
            elif kind in ('headers', 'schema'):
                held.append('')
            continue
        field = re.match(r'\s+[+*-]\s+`?([\w.\[\]-]+)`?\s*(?::\s*(.*?))?\s*(?:\(([^)]*)\))?\s*(?:-\s*(.*))?$', line)
        if side == 'parameters' or field and side in ('request', 'response') and not re.match(r'\s+[+*-]\s+[{<"]', line):
            if field:
                kinds = (field[3] or '').lower()
                item = {'name': field[1], 'type': 'number' if re.search(r'number|integer', kinds) else 'boolean' if 'bool' in kinds else 'array' if 'array' in kinds else 'object' if 'object' in kinds else 'string', 'evidence': line.strip()[:300]}
                if 'required' in kinds or 'optional' in kinds:
                    item['required'] = 'required' in kinds
                if field[2]:
                    item['example'] = field[2].strip('` "')
                if field[4]:
                    item['description'] = field[4].strip()[:300]
                if side == 'parameters':
                    (current['_carried'] if current is not None else shared).append(item)
                else:
                    attributes.append(item)
            continue
        if side in ('request', 'response'):
            held.append(line)
        elif current is not None and line.strip():
            current['text'].append(line.strip())
    store()
    from app.transformations.document_parser import sample_from_fields
    for item in operations:
        carried = {f['name']: f for f in item.pop('_carried')}
        item['carried'] = [dict(f) for f in carried.values()]
        if item['request'] is None and carried:
            item['request'] = {'format': 'JSON', 'payload': sample_from_fields(list(carried.values())), 'page': None}
            item['tables']['request'] = list(carried.values())
            item['warnings'].append(URL_FIELDS)
    return operations


# ---------------------------------------------------------------- WSDL and SoapUI

XSD = '{http://www.w3.org/2001/XMLSchema}'
SOAP_HEAD = 'http://schemas.xmlsoap.org/soap/envelope/'
NUMBERS = {'int', 'integer', 'long', 'short', 'decimal', 'double', 'float', 'byte', 'positiveinteger', 'nonnegativeinteger', 'unsignedint', 'unsignedlong', 'unsignedshort'}


class Schemas:
    """The types of a WSDL or XSD, to write an example message."""

    def __init__(self, roots):
        self.elements, self.types, self.groups = {}, {}, {}
        for schema in roots:
            space = schema.get('targetNamespace') or ''
            for node in schema:
                if not isinstance(node.tag, str) or not node.get('name'):
                    continue
                store = {XSD + 'element': self.elements, XSD + 'complexType': self.types, XSD + 'simpleType': self.types, XSD + 'group': self.groups}.get(node.tag)
                if store is not None:
                    store[(space, node.get('name'))] = node
        self.fields = []

    def name(self, node, value):
        """(namespace, local name) of a value such as tns:payRequest."""
        prefix, _, local = value.rpartition(':')
        return node.nsmap.get(prefix or None, ''), local

    def look(self, table, node, value):
        space, local = self.name(node, value)
        return table.get((space, local)) if (space, local) in table else next((v for (_, n), v in table.items() if n == local), None)

    def schema_of(self, node):
        while node is not None and node.tag != XSD + 'schema':
            node = node.getparent()
        return node

    def about(self, node):
        found = node.find(f'{XSD}annotation/{XSD}documentation')
        return re.sub(r'\s+', ' ', ''.join(found.itertext())).strip()[:300] if found is not None else ''

    def element(self, node, prefixes, path='', depth=0, inside=()):
        """The lines of one element with everything in it."""
        needed = node.get('minOccurs', '1') != '0'
        if node.get('ref'):
            target = self.look(self.elements, node, node.get('ref'))
            if target is None:
                return []
            node = target
            top = True
        else:
            top = depth == 0
        name, schema = node.get('name'), self.schema_of(node)
        if not name:
            return []
        space = schema.get('targetNamespace') or '' if schema is not None else ''
        qualified = top or node.get('form') == 'qualified' or (schema is not None and schema.get('elementFormDefault') == 'qualified' and node.get('form') != 'unqualified')
        prefix = prefixes.setdefault(space, f'ns{len(prefixes) + 1}' if len(prefixes) else 'ns') + ':' if qualified and space else ''
        path = f'{path}.{name}'.strip('.')
        typed = self.look(self.types, node, node.get('type')) if node.get('type') and not self.plain(node, node.get('type')) else None
        inner = typed if typed is not None else node.find(XSD + 'complexType') if node.find(XSD + 'complexType') is not None else node.find(XSD + 'simpleType')
        pad = '  ' * depth
        if inner is not None and inner.tag == XSD + 'complexType' and depth < 10 and inside.count(id(inner)) < 1:
            lines, attributes = self.content(inner, prefixes, path, depth + 1, inside + (id(inner),))
            text = ''.join(f' {a}=""' for a in attributes)
            if isinstance(lines, str):
                self.fields.append({'name': path, 'type': 'string', 'required': needed})
                return [f'{pad}<{prefix}{name}{text}>{lines}</{prefix}{name}>']
            return [f'{pad}<{prefix}{name}{text}>'] + lines + [f'{pad}</{prefix}{name}>'] if lines else [f'{pad}<{prefix}{name}{text}/>']
        item = {'name': path, 'type': 'string', 'required': needed}
        value = self.simple(node, inner, item)
        about = self.about(node)
        if about:
            item['description'] = about
        self.fields.append(item)
        return [f'{pad}<{prefix}{name}>{escape(value)}</{prefix}{name}>']

    def plain(self, node, value):
        return self.name(node, value)[0] == XSD[1:-1]

    def simple(self, node, inner, item, depth=0):
        if node.get('default') or node.get('fixed'):
            item['example'] = node.get('default') or node.get('fixed')
            return item['example']
        kind = node.get('type') or ''
        if inner is not None and inner.tag == XSD + 'simpleType' and depth < 6:
            limits = inner.find(XSD + 'restriction')
            if limits is not None:
                choice = [e.get('value') for e in limits.findall(XSD + 'enumeration') if e.get('value') is not None]
                for tag, field in (('maxLength', 'max_length'), ('minLength', 'min_length'), ('length', 'length')):
                    found = limits.find(XSD + tag)
                    if found is not None and (found.get('value') or '').isdigit() and int(found.get('value')) <= 5000:
                        item[field] = int(found.get('value'))
                if choice:
                    item['enum'] = choice[:30]
                    return choice[0]
                base = limits.get('base') or ''
                if base and not self.plain(limits, base):
                    return self.simple(node, self.look(self.types, limits, base), item, depth + 1)
                kind = base
        local = kind.rpartition(':')[2].lower()
        if local in NUMBERS:
            item['type'] = 'number'
            return '0'
        if local == 'boolean':
            item['type'] = 'boolean'
            return 'false'
        return {'datetime': '2026-01-01T00:00:00', 'date': '2026-01-01', 'time': '00:00:00'}.get(local, '')

    def content(self, node, prefixes, path, depth, inside):
        """(lines or the plain text, attribute names) of a complexType."""
        attributes = [a.get('name') for a in node.findall(XSD + 'attribute') if a.get('name')]
        for wrapper in ('complexContent', 'simpleContent'):
            held = node.find(XSD + wrapper)
            if held is None:
                continue
            grown = held.find(XSD + 'extension') if held.find(XSD + 'extension') is not None else held.find(XSD + 'restriction')
            if grown is None:
                return [], attributes
            attributes += [a.get('name') for a in grown.findall(XSD + 'attribute') if a.get('name')]
            if wrapper == 'simpleContent':
                return '', attributes
            parent = self.look(self.types, grown, grown.get('base') or '')
            lines = []
            if parent is not None and id(parent) not in inside:
                above, more = self.content(parent, prefixes, path, depth, inside + (id(parent),))
                lines, attributes = above if isinstance(above, list) else [], more + attributes
            return lines + self.particles(grown, prefixes, path, depth, inside), attributes
        return self.particles(node, prefixes, path, depth, inside), attributes

    def particles(self, node, prefixes, path, depth, inside):
        lines = []
        for child in node:
            if child.tag in (XSD + 'sequence', XSD + 'all'):
                lines += self.particles(child, prefixes, path, depth, inside)
            elif child.tag == XSD + 'choice':
                options = [c for c in child if isinstance(c.tag, str) and c.tag != XSD + 'annotation']
                many = child.get('maxOccurs', '1') != '1'
                for option in options if many else options[:1]:
                    lines += self.element(option, prefixes, path, depth, inside) if option.tag == XSD + 'element' else self.particles(option, prefixes, path, depth, inside)
            elif child.tag == XSD + 'element':
                lines += self.element(child, prefixes, path, depth, inside)
            elif child.tag == XSD + 'group' and child.get('ref'):
                held = self.look(self.groups, child, child.get('ref'))
                if held is not None and id(held) not in inside:
                    lines += self.particles(held, prefixes, path, depth, inside + (id(held),))
        return lines


def local(node):
    return etree.QName(node).localname if isinstance(node.tag, str) else ''


def from_wsdl(text):
    """The operations of a WSDL (or the messages of an XSD), each with an example message written from its types."""
    try:
        root = xml(re.sub(r'^\s*<\?xml[^>]*\?>', '', text).strip().encode())
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise ValueError('This WSDL is not valid XML. Export it again.') from exc
    schemas = [root] if local(root) == 'schema' else [n for n in root.iter(XSD + 'schema')]
    types = Schemas(schemas)

    def message(lines, prefixes):
        spaces = ''.join(f' xmlns:{p}="{s}"' for s, p in prefixes.items())
        inner = '\n'.join('    ' + line for line in lines)
        return f'<soapenv:Envelope xmlns:soapenv="{SOAP_HEAD}"{spaces}>\n  <soapenv:Header/>\n  <soapenv:Body>\n{inner}\n  </soapenv:Body>\n</soapenv:Envelope>'

    def example(node):
        types.fields, prefixes = [], {}
        lines = types.element(node, prefixes)
        return lines, prefixes, types.fields
    operations = []
    if local(root) == 'schema':
        # A schema alone: elements that come as pairs, payRequest and payResponse.
        for (space, name), node in types.elements.items():
            asked = re.fullmatch(r'(?i)(.+?)_?(request|req|response|resp|result)(?:type|msg|message)?', name)
            base, side = (asked[1], 'request' if asked[2].lower().startswith('req') else 'response') if asked else (name, 'request')
            item = next((o for o in operations if o['name'] == base), None)
            if item is None:
                item = new_operation(base)
                item['text'] = [base] + ([types.about(node)] if types.about(node) else [])
                operations.append(item)
            lines, prefixes, fields = example(node)
            if lines and len(lines) > 1:
                text_ = '\n'.join(lines)
                text_ = re.sub(r'^(\s*<[^\s/>]+)', lambda m: m[1] + ''.join(f' xmlns:{p}="{s}"' for s, p in prefixes.items()), text_, count=1)
                item[side] = {'format': 'XML', 'payload': text_, 'page': None}
        used = [o for o in operations if o['request'] or o['response']]
        return used
    find = lambda parent, name: [n for n in parent if local(n) == name]
    messages = {m.get('name'): m for m in find(root, 'message')}
    addresses = [n.get('location') for n in root.iter() if local(n) == 'address' and n.get('location')]
    address = next((one for one in addresses if not re.match(r'(?i)https?://(?:localhost|127\.)', one)), (addresses or [''])[0])
    actions, styles = {}, {}
    for binding in find(root, 'binding'):
        style = next((n.get('style') for n in binding if local(n) == 'binding'), None)
        for operation in find(binding, 'operation'):
            soap = next((n for n in operation if local(n) == 'operation'), None)
            name = operation.get('name')
            if soap is not None and soap.get('soapAction'):
                actions.setdefault(name, soap.get('soapAction'))
            styles.setdefault(name, (soap.get('style') if soap is not None else None) or style or 'document')
    seen = set()
    for port in find(root, 'portType') + find(root, 'interface'):
        for operation in find(port, 'operation'):
            name = operation.get('name') or ''
            if name in seen or not name:
                continue
            seen.add(name)
            item = new_operation(name[:90])
            about = next((re.sub(r'\s+', ' ', ''.join(n.itertext())).strip() for n in operation if local(n) == 'documentation'), '')
            item['text'] = [name] + ([about] if about else [])
            item['method'], item['url'] = 'POST', address
            if name in actions:
                item['headers'] = [{'name': 'SOAPAction', 'example': actions[name]}]
            for tag, side in (('input', 'request'), ('output', 'response'), ('fault', 'errorResponse'), ('outfault', 'errorResponse')):
                part_of = next(iter(find(operation, tag)), None)
                if part_of is None or item[side]:
                    continue
                prefixes, lines, fields = {}, [], []
                if part_of.get('element'):  # WSDL 2.0
                    node = types.look(types.elements, part_of, part_of.get('element'))
                    if node is not None:
                        lines, prefixes, fields = example(node)
                else:
                    parts = find(messages.get((part_of.get('message') or '').rpartition(':')[2], []), 'part')
                    rpc = styles.get(name) == 'rpc' or parts and not any(p.get('element') for p in parts)
                    for piece in parts:
                        if piece.get('element'):
                            node = types.look(types.elements, piece, piece.get('element'))
                            if node is not None:
                                more, prefixes, held = example(node)
                                lines += more
                                fields += held
                        else:
                            kind = piece.get('type') or ''
                            typed = types.look(types.types, piece, kind) if kind and not types.plain(piece, kind) else None
                            types.fields = []
                            if typed is not None and typed.tag == XSD + 'complexType':
                                inner, _ = types.content(typed, prefixes, piece.get('name'), 2, (id(typed),))
                                lines += [f'  <{piece.get("name")}>'] + (inner if isinstance(inner, list) else []) + [f'  </{piece.get("name")}>']
                            else:
                                held = {'name': piece.get('name'), 'type': 'string'}
                                value = types.simple(etree.Element('x', type=kind), typed, held)
                                types.fields.append(held)
                                lines.append(f'  <{piece.get("name")}>{escape(value)}</{piece.get("name")}>')
                            fields += types.fields
                    if rpc and tag != 'fault':
                        space = root.get('targetNamespace') or ''
                        prefix = prefixes.setdefault(space, f'ns{len(prefixes) + 1}' if prefixes else 'ns') + ':' if space else ''
                        wrapper = prefix + name + ('Response' if tag == 'output' else '')
                        lines = [f'<{wrapper}>'] + lines + [f'</{wrapper}>'] if lines else [f'<{wrapper}/>']
                if not lines:
                    continue
                if tag in ('fault', 'outfault'):
                    lines = ['<soapenv:Fault>', '  <faultcode>soapenv:Server</faultcode>', '  <faultstring>Error</faultstring>', '  <detail>'] + ['    ' + line for line in lines] + ['  </detail>', '</soapenv:Fault>']
                item[side] = {'format': 'XML', 'payload': message(lines, prefixes), 'page': None, 'built': True}
                if side != 'errorResponse':
                    item['tables'][side] = fields
            if item['request'] or item['response']:
                item['warnings'].append('The samples were written from the types in the WSDL, so their values are placeholders.')
            operations.append(item)
    return operations


def from_soapui(text):
    """A SoapUI project: the saved requests, and the answers from its mock services or its copy of the WSDL."""
    try:
        root = xml(re.sub(r'^\s*<\?xml[^>]*\?>', '', text).strip().encode())
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise ValueError('This SoapUI project is not valid XML. Save it again.') from exc
    known = {}
    for held in root.iter():
        if local(held) == 'content' and (held.text or '').lstrip().startswith('<') and re.search(r'<(?:\w+:)?definitions\b', held.text[:3000]):
            try:
                known.update({o['name']: o for o in from_wsdl(held.text) if o['name'] not in known})
            except ValueError:
                continue
    said = lambda node, name: next((n for n in node if local(n) == name), None)
    operations, by_name = [], {}

    def add(name, about):
        item = new_operation(name[:90])
        item['text'] = [name] + ([about] if about else [])
        operations.append(item)
        by_name[name] = item
        return item
    for service in (n for n in root.iter() if local(n) == 'interface'):
        ends = said(service, 'endpoints')
        base = next(((n.text or '').strip() for n in ends if local(n) == 'endpoint'), '') if ends is not None else ''
        for operation in (n for n in service.iter() if local(n) in ('operation', 'method')):
            rest = local(operation) == 'method'
            path = ''.join(reversed([a.get('path') or '' for a in operation.iterancestors() if local(a) == 'resource']))
            name = operation.get('name') or operation.get('bindingOperationName') or path
            about = said(operation, 'description')
            item = add(name, re.sub(r'\s+', ' ', about.text or '').strip() if about is not None else '')
            item['method'], item['url'] = operation.get('method') or 'POST', (base.rstrip('/') + '/' + path.lstrip('/')).rstrip('/') if rest else base
            if operation.get('action'):
                item['headers'] = [{'name': 'SOAPAction', 'example': operation.get('action')}]
            for call in (n for n in operation.iter() if local(n) in ('call', 'request') and said(n, 'request') is not None):
                record = sample(said(call, 'request').text or '')
                if record:
                    item['request'] = item['request'] or record
                    where = said(call, 'endpoint')
                    if where is not None and (where.text or '').strip():
                        item['url'] = (where.text.strip().rstrip('/') + '/' + path.lstrip('/')).rstrip('/') if rest else where.text.strip()
                    break
            wsdl = known.get(name)
            if wsdl:
                item['request'], item['response'], item['errorResponse'] = item['request'] or wsdl['request'], wsdl['response'], wsdl['errorResponse']
                item['tables'] = wsdl['tables']
                item['text'] = wsdl['text'] if len(wsdl['text']) > len(item['text']) else item['text']
    for mock in (n for n in root.iter() if local(n) in ('mockOperation', 'mockResponse', 'restMockResponse')):
        if local(mock) == 'mockOperation':
            continue
        above = next((a for a in mock.iterancestors() if local(a) in ('mockOperation', 'restMockAction')), None)
        config = next((a for a in [above] if a is not None), None)
        named = (config.get('operation') or config.get('name') or '') if config is not None else ''
        held = said(mock, 'responseContent')
        if named in by_name and held is not None and by_name[named]['response'] is None:
            by_name[named]['response'] = sample(held.text or '')
    return operations


# ---------------------------------------------------------------- any other JSON

ASKS, GIVES = re.compile(r'(?i)(?:sample|example)?[ _-]?(?:request|req|input|payload)(?:[ _-]?(?:body|sample|example|payload|json))?$'), re.compile(r'(?i)(?:sample|example|success)?[ _-]?(?:response|resp|output|reply)(?:[ _-]?(?:body|sample|example|payload|json))?$')


def from_json(data, name):
    """A list of APIs that somebody wrote as JSON: entries with a request and a response. Otherwise the file is one sample."""
    operations = []

    def record(value):
        if isinstance(value, str):
            return sample(value)
        if isinstance(value, dict) and len(value) == 1 and next(iter(value)).lower() in ('body', 'example', 'sample', 'payload', 'json'):
            return record(next(iter(value.values())))
        if isinstance(value, dict) and isinstance(value.get('body'), (dict, str)) and {k.lower() for k in value} & {'headers', 'method', 'url', 'status', 'statuscode'}:
            return record(value['body'])
        return {'format': 'JSON', 'payload': value, 'page': None} if isinstance(value, dict) and value or isinstance(value, list) and value and isinstance(value[0], dict) else None

    def walk(node, label, depth=0):
        if depth > 8:
            return
        if isinstance(node, list):
            for index, value in enumerate(node[:400]):
                walk(value, f'{label} {index + 1}'.strip(), depth + 1)
            return
        if not isinstance(node, dict):
            return
        asks = next((k for k in node if ASKS.match(str(k))), None)
        gives = next((k for k in node if GIVES.match(str(k))), None)
        sent, got = record(node[asks]) if asks else None, record(node[gives]) if gives else None
        if asks and gives and (sent or got):
            low = {str(k).lower().replace('_', '').replace('-', ''): v for k, v in node.items()}
            pick = lambda *names: next((str(low[n]) for n in names if isinstance(low.get(n), str) and low[n].strip()), '')
            called = pick('name', 'title', 'api', 'apiname', 'operation', 'operationname', 'service', 'servicename', 'summary') or spoken(label) or f'Operation {len(operations) + 1}'
            item = new_operation(called[:90])
            item['text'] = [item['name']] + [t for t in (pick('description', 'purpose', 'about', 'summary'),) if t and t != called]
            item['method'], item['url'] = pick('method', 'httpmethod', 'verb').upper()[:7], pick('url', 'endpoint', 'uri', 'path', 'address')
            item['request'] = sent
            answers(item, [(None, got)] + [(400, record(v)) for k, v in node.items() if re.match(r'(?i)(?:error|fail\w*)[ _-]?(?:response|sample|example)?$', str(k))])
            operations.append(item)
            return
        for key, value in node.items():
            walk(value, str(key), depth + 1)
    if isinstance(data, dict) and '$schema' in data and isinstance(data.get('properties'), dict):
        fields, item = [], new_operation(title(str(data.get('title') or spoken(name)))[:90] or 'Operation 1')
        definitions = data
        def resolve(node, seen=()):
            while isinstance(node, dict) and '$ref' in node and node['$ref'] not in seen and str(node['$ref']).startswith('#/'):
                seen, target = seen + (node['$ref'],), definitions
                for step in node['$ref'][2:].split('/'):
                    target = target.get(step, {}) if isinstance(target, dict) else {}
                node = target
            return node if isinstance(node, dict) else {}
        payload = schema_sample(data, fields, resolve)
        side = 'response' if looks_like_response(payload, 'JSON') or re.search(r'(?i)respon', name) else 'request'
        item['text'] = [item['name']] + ([str(data['description'])] if data.get('description') else [])
        item[side], item['tables'][side] = {'format': 'JSON', 'payload': payload, 'page': None}, fields
        return [item]
    walk(data, '')
    return operations

