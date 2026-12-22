"""What a pasted text is: a template, a Sculpt record, a cURL command, samples of a partner, a whole API description, or just words."""
import json
import re
import shlex
from urllib.parse import urlsplit

from lxml import etree

from app.transformations import contracts, matching
from app.transformations.meaning import words
from app.transformations.workbench import leaves, normalize

FREEMARKER = re.compile(r'<#(?:assign|if|list|setting|macro|function|ftl|include|import|escape)\b|\$\{[^{}]+\}|<@\w')
REQUEST_WORDS = re.compile(r'(?i)\b(?:request|req|input|we send|to partner|sent|body)\b')
RESPONSE_WORDS = re.compile(r'(?i)\b(?:response|resp|reply|output|result|answer|we get|returned|returns)\b')
FAILED_WORDS = re.compile(r'(?i)\b(?:fail\w*|error|declined|rejected|unsuccessful|negative)\b')


def recognise(text):
    text = text.replace('\r\n', '\n').strip().lstrip('\ufeff')
    if re.match(r'(?i)^(?:\$\s*)?curl\s', text):
        return curl(text)
    record = _json(text)
    if isinstance(record, dict) and (record.get('requestTemplate') or record.get('responseTemplate')):
        return {'kind': 'record', 'record': record}
    if isinstance(record, dict) and isinstance(record.get('data'), dict) and (record['data'].get('requestTemplate') or record['data'].get('responseTemplate')):
        return {'kind': 'record', 'record': record['data']}
    if FREEMARKER.search(text) and record is None:
        return template(text)
    if isinstance(record, dict) and (record.get('openapi') or record.get('swagger') or 'item' in record and 'info' in record):
        return {'kind': 'document', 'text': text, 'name': 'api.json'}
    if isinstance(record, (dict, list)) or _xml(text) or _lines(text):
        found = sort([('', text)])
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
    """[(the words before it, sample)] of every JSON and XML block in a text."""
    from app.transformations.document_parser import balanced
    found, at = [], 0
    for match in re.finditer(r'[{<]', text):
        if match.start() < at:
            continue
        if match[0] == '{':
            end = balanced(text, match.start())
            end = end if isinstance(end, int) else match.start() + len(end) if isinstance(end, str) else None
            block = text[match.start():end] if end else ''
            good = len(block) > 8 and isinstance(_json(block), dict)
        else:
            tag = re.match(r'<\?xml|<([A-Za-z_][\w.\-]*(?::[\w.\-]+)?)[\s>/]', text[match.start():])
            if not tag:
                continue
            root = tag[1] or (re.search(r'<([A-Za-z_][\w.\-:]*)', text[match.start() + 2:]) or ['', ''])[1]
            end = text.find(f'</{root}>', match.start()) if root else -1
            block = text[match.start():end + len(root) + 3] if end > 0 else ''
            good = bool(block) and _xml(block.strip())
        if good:
            found.append((text[at:match.start()].strip()[-200:], block.strip()))
            at = match.start() + len(block)
        if len(found) > 40:
            break
    return found


def reply(text):
    """Is this what a partner answers? It says how it went."""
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
    says = any(matching.speaks_of_outcome(path) and v not in ('', None) for path, v in fields.values())
    return says and not {'amount', 'currency'} <= names or matching.indicator(fields) is not None and not {'phone', 'amount'} <= names


def failed(text):
    from app.transformations.document_parser import looks_failed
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


def _command(text):
    """(a cURL command, what stands below it). It ends with its line, unless that goes on: in quotes, after a backslash, or with another option on the next line."""
    quote, i = '', 0
    while i < len(text):
        char = text[i]
        if quote:
            i += 1 if char == '\\' and quote == '"' else 0
            quote = '' if char == quote else quote
        elif char in '\'"':
            quote = char
        elif char == '\\':
            i += 1
        elif char == '\n' and not re.search(r'[\\^`][ \t]*$', text[:i]) and not re.match(r'\s*-{1,2}[A-Za-z]', text[i:]):
            return text[:i], text[i:].strip()
        i += 1
    return text, ''


def curl(text):
    """The address, headers and body of a cURL command, and the reply when it stands below. Values of secret headers are left out."""
    if re.search(r'(?:-d|--data[\w-]*|-H|--header)\s+[‘“]', text):
        text = text.translate(str.maketrans('‘’“”', '\'\'""'))  # Copied from a document that made its quotes pretty.
    text, below = _command(text.lstrip('$ ').strip())
    line = re.sub(r'\\\s*\n|\^\s*\n|`\s*\n|\n(?=\s*-)', ' ', text)
    try:
        parts = shlex.split(line)
    except ValueError:
        parts = line.split()
    found, i = {'kind': 'curl', 'request': '', 'response': '', 'failure': '', 'url': '', 'method': '', 'headers': {}, 'name': ''}, 1
    while i < len(parts):
        part, value = parts[i], parts[i + 1] if i + 1 < len(parts) else ''
        if part in ('-X', '--request'):
            found['method'], i = value.upper(), i + 1
        elif part in ('-H', '--header'):
            name, _, said = value.partition(':')
            if name.strip().lower() not in ('content-length', 'host', 'user-agent', 'accept-encoding'):
                found['headers'][name.strip()] = '' if matching.SECRETS.search(name.strip()) or name.strip().lower() in ('authorization', 'cookie', 'x-api-key', 'apikey') else said.strip()
            i += 1
        elif part in ('-d', '--data', '--data-raw', '--data-binary', '--data-ascii', '--data-urlencode', '--json'):
            found['request'], i = (found['request'] + '&' if found['request'] else '') + value, i + 1
        elif part in ('-u', '--user', '-b', '--cookie', '-o', '--output', '--connect-timeout', '-m', '--max-time', '--cert', '--key', '-A', '--user-agent'):
            i += 1
        elif not part.startswith('-') and not found['url']:
            found['url'] = part
        i += 1
    found['method'] = found['method'] or ('POST' if found['request'] else 'GET')
    found['name'] = ' '.join(p for p in re.split(r'[/_\-.]', urlsplit(found['url']).path) if p and not re.fullmatch(r'v?\d+|api|rest|service|services', p, re.I))[:60]
    if below:
        replies = [(before if RESPONSE_WORDS.search(before) else 'response', sample) for before, sample in samples_in(below)[:3]]
        found.update({k: v for k, v in sort(replies).items() if k in ('response', 'failure')})
    return found
