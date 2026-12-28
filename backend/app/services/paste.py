"""What a pasted text is: a template, a Sculpt record, a cURL command, samples of a partner, a whole API description, or just words."""
import json
import re
from urllib.parse import urlsplit

from lxml import etree

from app.transformations import contracts, document_address, document_curl, document_iso, document_parameters, matching
from app.transformations.document_dots import closed_quotes
from app.transformations.document_parser import carried_by
from app.transformations.document_payloads import QUOTES, find_payloads
from app.transformations.meaning import words
from app.transformations.workbench import leaves, normalize

FREEMARKER = re.compile(r'<#(?:assign|if|list|setting|macro|function|ftl|include|import|escape)\b|\$\{[^{}]+\}|<@\w')
REQUEST_WORDS = re.compile(r'(?i)\b(?:request|req|input|we send|to partner|sent|body)\b')
RESPONSE_WORDS = re.compile(r'(?i)\b(?:response|resp|reply|output|result|answer|we get|returned|returns)\b')
FAILED_WORDS = re.compile(r'(?i)\b(?:fail\w*|error|declined|rejected|unsuccessful|negative)\b')


def recognise(text):
    text = text.replace('\r\n', '\n').strip().lstrip('\ufeff')
    if 'curl' in text.lower():
        commands = document_curl.find(text)
        if len(commands) == 1 and commands[0].start < 600 and len(samples_in(text[commands[0].end:])) <= 3:
            return curl(commands[0], text)
        if commands:
            return {'kind': 'document', 'text': text, 'name': 'curl.txt'}  # Several APIs, each with its own request.
    record = _json(text)
    if isinstance(record, dict) and (record.get('requestTemplate') or record.get('responseTemplate')):
        return {'kind': 'record', 'record': record}
    if isinstance(record, dict) and isinstance(record.get('data'), dict) and (record['data'].get('requestTemplate') or record['data'].get('responseTemplate')):
        return {'kind': 'record', 'record': record['data']}
    if FREEMARKER.search(text) and record is None:
        return template(text)
    if isinstance(record, dict) and (record.get('openapi') or record.get('swagger') or 'item' in record and 'info' in record):
        return {'kind': 'document', 'text': text, 'name': 'api.json'}
    whole = readable(text)
    if isinstance(record, (dict, list)) or _xml(whole) or _lines(whole):
        found = sort([('', whole)])
        return {'kind': 'samples' if len(found) > ('ours' in found) else 'ours', **found}
    blocks = samples_in(text)
    if len(blocks) == 1 and len(text) - len(blocks[0][1]) < 400 or 1 < len(blocks) <= 3 and _one_api(blocks):
        return {'kind': 'samples', **sort(blocks), 'name': _title(text, blocks), 'url': _url(text)}
    if blocks or re.search(r'https?://\S+', text) and len(text) > 300:
        return {'kind': 'document', 'text': text, 'name': 'pasted.txt'}
    return {'kind': 'words', 'text': text}


def _json(text):
    if text[:1] not in '{[':
        return None
    try:
        return json.loads(text)
    except ValueError:
        try:
            from app.transformations.document_parser import parse_json
            found = parse_json(text)
            return found[0] if isinstance(found, tuple) else found
        except (ValueError, TypeError, IndexError):
            return None


def _xml(text):
    if text[:1] != '<' or FREEMARKER.search(text):
        return False
    try:
        etree.fromstring(text.encode(), etree.XMLParser(resolve_entities=False, no_network=True))
        return True
    except (etree.XMLSyntaxError, ValueError):
        return False


def _lines(text):
    lines = [line for line in text.splitlines() if line.strip()]
    return len(lines) > 1 and all(re.fullmatch(r'\s*\d{1,3}\s*=.*', line) for line in lines)


def template(text):
    """Which side a FreeMarker text is for, and what it reads and writes."""
    request = bool(re.search(r'\b(?:request|headers|header|addProps|additionalProperties)\s*[.\[]', text)) or bool(re.search(r'\bbody\.request\b', text))
    body = re.sub(r'<#--.*?-->|</?[#@][^>]*>', '', re.sub(r'\$\{[^{}]*\}', 'x', text), flags=re.S).strip()
    target = 'XML' if body.startswith('<') else 'ISO' if re.match(r'\d{1,3}=', body) else 'JSON'
    return {'kind': 'template', 'template': text, 'direction': 'REQUEST' if request else 'RESPONSE', 'source_format': 'XML' if re.search(r'\bxml\s*\[', text) else 'JSON', 'target_format': target}


def samples_in(text):
    """[(the words before it, sample)] of every JSON, XML and ISO block in a text."""
    text, found, at = closed_quotes(text.translate(QUOTES)), [], 0
    for start, fmt, payload, repairs, problem, end in find_payloads(text, ends=True):
        if payload is None or isinstance(payload, list) or end - start <= 8:
            continue
        found.append((text[at:start].strip()[-200:], _written(fmt, payload, repairs, text[start:end].strip())))
        at = end
        if len(found) > 40:
            break
    return found


def _written(fmt, payload, repairs, said):
    """A sample the way templates are tested with it: as it was given when nothing is wrong with it."""
    if fmt == 'ISO':
        return '\n'.join(f'{name}={value}' for name, value in payload.items())
    if fmt == 'XML':
        return payload if repairs else said
    message = document_iso.spoken(payload)
    if message:
        return _written('ISO', message, [], '')
    return json.dumps(payload, ensure_ascii=False, indent=2) if repairs else said


def readable(text):
    """A pasted sample as clean JSON, XML or field=value lines, whichever of them it is: without "....", with the tags and braces that are missing.

    It stays as it is when it is none, or more than one."""
    text = text.replace('\r\n', '\n')
    plain = closed_quotes(text.translate(QUOTES)).strip()
    if len(plain) > 300_000 or re.match(r'\[', plain) and _json(plain) is not None:
        return text
    found = [one for one in find_payloads(plain, ends=True) if one[2] is not None]
    if len(found) != 1 or found[0][5] - found[0][0] < .8 * len(plain):
        return text
    start, fmt, payload, repairs, _, end = found[0]
    return _written(fmt, payload, repairs, plain[start:end].strip())


def reply(text):
    """Is this what a partner answers? It says how it went."""
    if _lines(text):
        return document_iso.answers(dict(line.strip().split('=', 1) for line in text.splitlines() if line.strip()))
    fields = {}
    value = _json(text)
    try:
        payload = value if value is not None else text
        fields = {'.'.join(map(str, path)): (path, v) for path, v in leaves(normalize(payload, 'JSON' if value is not None else 'XML' if text.lstrip().startswith('<') else 'ISO'))}
    except (ValueError, TypeError, KeyError, etree.XMLSyntaxError):
        return False
    names = {w for path, _ in fields.values() for p in path if not isinstance(p, int) for w in words(p)}
    if re.search(r'(?i)<(?:\w+:)?\w*(?:response|result|reply)\b', text[:600]):
        return True
    if re.search(r'(?i)<(?:\w+:)?\w*request\b', text[:600]):
        return False
    # The code of an item in a list says nothing about how the call went.
    says = any(matching.speaks_of_outcome(path) and v not in ('', None) and not any(isinstance(p, int) for p in path) for path, v in fields.values())
    return says and not {'amount', 'currency'} <= names or matching.indicator(fields) is not None and not {'phone', 'amount'} <= names


def failed(text):
    from app.transformations.document_parser import looks_failed
    if _lines(text):
        return document_iso.failed(dict(line.strip().split('=', 1) for line in text.splitlines() if line.strip()))
    value = _json(text)
    if looks_failed(value if value is not None else text, 'JSON' if value is not None else 'XML'):
        return True
    try:
        fields = list(leaves(normalize(value if value is not None else text, 'JSON' if value is not None else 'XML')))
    except (ValueError, TypeError, KeyError, etree.XMLSyntaxError):
        return False
    said = [v for path, v in fields if matching.speaks_of_outcome(path) and v not in ('', None)]
    return bool(said) and not any(matching._good(v) for v in said)


def _mended(text):
    """JSON with a comma too many or a comment in it, as the JSON it was meant to be."""
    try:
        json.loads(text)
        return text
    except ValueError:
        value = _json(text)
        return text if value is None else json.dumps(value, ensure_ascii=False, indent=2)


def sort(blocks):
    """Which sample is the request, the response and the failed response."""
    blocks = [(before, _mended(sample)) for before, sample in blocks]
    found = {'request': '', 'response': '', 'failure': ''}
    for before, sample in blocks:
        label = before.splitlines()[-1] if before.strip() else ''
        answers = bool(RESPONSE_WORDS.search(label)) if bool(RESPONSE_WORDS.search(label)) != bool(REQUEST_WORDS.search(label)) else reply(sample)
        if not answers:
            found['request'] = found['request'] or sample
        elif FAILED_WORDS.search(label) or found['response'] and failed(sample):
            found['failure'] = found['failure'] or sample
        elif found['response'] and failed(found['response']):
            found['failure'], found['response'] = found['response'], sample
        else:
            found['response'] = found['response'] or sample
    # The same envelope that Sculpt keeps is our own request, not the partner's.
    value = _json(found['request']) if found['request'] else None
    if isinstance(value, dict) and isinstance(value.get('inputRequest'), (dict, str)):
        body = value['inputRequest']
        found['ours'] = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False, indent=2)
        found['request'] = ''
    elif isinstance(value, dict) and contracts.classify(value, 'JSON')['kind'] != 'other' and {'payer', 'txn'} & set(value) | {'customerParameters', 'orderDetails'} & set(value):
        found['ours'], found['request'] = found['request'], ''
    return {k: v for k, v in found.items() if v}


def _one_api(blocks):
    """At most one request and one or two replies: samples of one call."""
    replies = [bool(RESPONSE_WORDS.search(b.splitlines()[-1])) if b.strip() and RESPONSE_WORDS.search(b.splitlines()[-1]) else reply(s) for b, s in blocks]
    return replies.count(False) <= 1


def _url(text):
    match = re.search(r'https?://[^\s"\'<>)]+', re.sub(r'xmlns(?::\w+)?="[^"]*"', '', text))
    return match[0].rstrip('.,;') if match else ''


def _title(text, blocks):
    first = text.split(blocks[0][1][:20])[0].strip().splitlines()
    name = next((line.strip(' #*:-') for line in first if 3 < len(line.strip()) < 80 and not re.search(r'https?://|^\W*(?:request|response|sample|example|post|get)\b', line, re.I)), '')
    return name


def curl(command, text):
    """The address, headers and body of a cURL command, and the reply when it stands below. Values of secret headers are left out."""
    hidden = lambda name: matching.SECRETS.search(name) or name.lower() in ('authorization', 'cookie', 'x-api-key', 'apikey')
    path = urlsplit(re.sub(r'^(?:\{\{?[^}]*\}\}?|\$\{?\w+\}?|<[^>]*>)', '', command.url)).path
    found = {'kind': 'curl', 'request': '', 'response': '', 'failure': '', 'url': '', 'method': command.method,
             'headers': {name: '' if hidden(name) else value for name, value in command.headers if name.lower() not in ('content-length', 'host', 'user-agent', 'accept-encoding')},
             'name': ' '.join(p for p in re.split(r'[/_\-.]', path) if p and not re.fullmatch(r'v?\d+|api|rest|service|services', p, re.I))[:60]}
    # What a GET sends stands in its address.
    fields = command.fields or (not command.body and (carried_by(command.url) or document_curl.written_id(command.url))) or None
    found['request'] = json.dumps(fields, ensure_ascii=False, indent=2) if fields else readable(command.body) if command.body else ''
    sent = fields or re.findall(r'["<]([\w.-]+)[">]', command.body or '')
    found['url'] = document_address.for_template(command.url, {re.sub(r'[\W_]', '', name).lower() for name in sent})
    if not command.body and command.method in document_parameters.ASKS:
        found['url'], _, asked = document_parameters.of_call(command.method, command.url, fields, command=True)
        found['request'] = json.dumps(asked, ensure_ascii=False, indent=2) if asked else found['request']
    below = text[command.end:].strip()
    if below:
        replies = [(before if RESPONSE_WORDS.search(before) else 'response', sample) for before, sample in samples_in(below)[:3]]
        found.update({k: v for k, v in sort(replies).items() if k in ('response', 'failure')})
    title = _title(text[:command.start] + '\0', [('', '\0')])
    if title:
        found['title'] = re.sub(r'(?i)\s*\b(?:request|sample|example|curl)\b\s*$', '', title).strip() or title
    return found
