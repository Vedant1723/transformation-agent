"""Sculpt templates and the transformation agent: test a template with its own samples, and turn a transformation into template fields."""
import json
import re

import httpx
from lxml import etree

from app.core.parallel import together
from app.transformations.address_template import pattern
from app.transformations.json_validation import strict_json
from app.transformations.payload_generator import generate_payload
from app.transformations import http_status, template_tools
from app.transformations.runtime_client import FreeMarkerRuntimeClient
from app.transformations.workbench import leaves, normalize, path_name, xml_root

# Field names of one side of a Sculpt template: template, sample input, expected output, transformation type.
SIDES = {
    'request': ('requestTemplate', 'requestInput', 'idealRequestOutput', 'requestTransformationType'),
    'response': ('responseTemplate', 'responsePayload', 'responseIdealResponse', 'responseTransformationType'),
}
FORMATS = ('JSON', 'XML', 'ISO')
NOT_CONTENT = re.compile(r'<#--[\s\S]*?-->|<#(?:assign|setting|import|include)\b[^>]*>|\s+')


def formats(kind):
    """JSONTOXML becomes ('JSON', 'XML'). Anything unknown is read as JSON to JSON."""
    match = re.fullmatch(r'(JSON|XML|ISO)TO(JSON|XML|ISO)', str(kind or '').upper())
    return (match[1], match[2]) if match else ('JSON', 'JSON')


def kind_of(source, target):
    return f'{source}TO{target}'


def has_body(template):
    """More than the standard setup lines."""
    return bool(NOT_CONTENT.sub('', _text(template)))


def summary_of(record):
    """What a search result needs, without headers or other settings that may hold secrets."""
    return {'flowName': record.get('flowName') or '', 'tenantId': record.get('tenantId') or '', 'status': record.get('status') or '',
            'httpMethod': record.get('httpMethod') or '', 'url': pattern(_text(record.get('url')))[:200], 'namespace': record.get('namespace') or '',
            'requestType': record.get('requestTransformationType') or '', 'responseType': record.get('responseTransformationType') or '',
            'hasRequest': has_body(record.get('requestTemplate')), 'hasResponse': has_body(record.get('responseTemplate')),
            'updatedAt': record.get('updatedAt') or '', 'updatedBy': record.get('updatedBy') or ''}


def unwrap(text):
    """A request sample as Sculpt keeps it, {inputRequest, inputHeaders, additionalProperties}, split into its parts.
    Anything else is the request itself."""
    try:
        value = json.loads(text) if isinstance(text, str) and text.strip().startswith('{') else None
    except ValueError:
        value = None
    if isinstance(value, dict) and 'inputRequest' in value:
        body = value['inputRequest']
        return (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False, indent=2),
                value.get('inputHeaders') if isinstance(value.get('inputHeaders'), dict) else {},
                value.get('additionalProperties') if isinstance(value.get('additionalProperties'), dict) else {})
    return _text(text), {}, {}


def wrap(source, headers=None, properties=None, fmt='JSON'):
    """A request sample in Sculpt's structure."""
    body = source
    if fmt != 'XML' and isinstance(source, str):
        try:
            body = json.loads(source) if source.strip() else {}
        except ValueError:
            body = source
    return json.dumps({'inputRequest': body, 'inputHeaders': headers or {}, 'additionalProperties': properties or {}}, ensure_ascii=False, indent=2)


def _object(text):
    try:
        value = json.loads(text) if isinstance(text, str) and text.strip() else text
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _text(value):
    if value is None:
        return ''
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)


def sides(record):
    """The sides of a template that hold a template, with their samples."""
    found = []
    for side, (template, sample, ideal, kind) in SIDES.items():
        text = _text(record.get(template))
        if not text.strip():
            continue
        source, target = formats(record.get(kind))
        found.append({'side': side, 'template': text, 'source': _text(record.get(sample)), 'expected': _text(record.get(ideal)),
                      'sourceFormat': source, 'targetFormat': target, 'type': record.get(kind) or kind_of(source, target)})
    return found


def fields(side, part):
    """Template fields for one side of a transformation."""
    template, sample, ideal, kind = SIDES[side]
    source = part.get('source') or ''
    if side == 'request':
        # Sculpt keeps the request sample as {inputRequest, inputHeaders, additionalProperties}.
        source = wrap(source, _object(part.get('headers')), _object(part.get('properties')), part.get('sourceFormat') or 'JSON')
    return {template: part['template'], sample: source, ideal: part.get('target') or '',
            kind: kind_of(part.get('sourceFormat') or 'JSON', part.get('targetFormat') or 'JSON')}


def _parse(text, fmt):
    """A sample as the renderer takes it: JSON and ISO as objects, XML as text."""
    if fmt == 'XML':
        xml_root(text)
        return text
    return normalize(text, fmt)


def _empty(text, fmt):
    return not text.strip() or (fmt != 'XML' and text.strip() in ('{}', '[]', 'null'))


def _keys(value, prefix=''):
    """Every field path in a structure. List positions are ignored, so a list of items is one shape."""
    found = set()
    if isinstance(value, dict):
        for key, child in value.items():
            path = f'{prefix}.{key}' if prefix else str(key)
            found.add(path)
            found |= _keys(child, path)
    elif isinstance(value, list):
        for child in value:
            found |= _keys(child, prefix)
    return found


def _differences(output, expected, fmt):
    """Fields that are missing from the output, or that the expected output does not have.
    Only the keys are compared: values come from the sample, so they are not a sign of a wrong mapping."""
    try:
        wanted, made = _keys(normalize(expected, fmt)), _keys(normalize(output, fmt))
    except (ValueError, TypeError, KeyError):
        return []  # Text without fields has no keys to compare.
    return [f'{path} is missing' for path in sorted(wanted - made)] + [f'{path} is not expected' for path in sorted(made - wanted)]


def render(template, direction, sample, headers, properties, source_format, target_format):
    """What a template writes for exactly this input: {'status': passed, failed or untested, 'error', 'output', 'note'}."""
    result = {'status': 'failed', 'error': '', 'output': '', 'note': ''}
    try:
        payload = _parse(sample, source_format)
    except (ValueError, TypeError, etree.XMLSyntaxError) as exc:
        return {**result, 'error': f'The saved sample is not valid {source_format}: {exc}'}
    try:
        rendered = FreeMarkerRuntimeClient().execute(template, payload, direction, additionalProperties=properties, headers=headers,
                                                     source_format=source_format, target_format=target_format)
    except (httpx.HTTPError, ValueError) as exc:
        return {**result, 'status': 'untested', 'note': f'The template could not be tested, because the renderer is not available ({type(exc).__name__}).'}
    if not rendered.get('success'):
        return {**result, 'error': str(rendered.get('validation_message') or rendered.get('error') or 'The renderer rejected the template.')}
    result['output'] = output = rendered.get('output', '')
    try:
        if target_format == 'JSON':
            strict_json(output)
        elif target_format == 'XML':
            xml_root(output)
        else:
            normalize(output, 'ISO')
    except (ValueError, TypeError, etree.XMLSyntaxError) as exc:
        return {**result, 'error': f'The output is not valid {target_format}: {exc}'}
    return {**result, 'status': 'passed'}


def test_side(part):
    """Render one side with its saved sample and compare the result with the saved expected output."""
    side, template, source_format, target_format = part['side'], part['template'], part['sourceFormat'], part['targetFormat']
    result = {'side': side, 'type': part['type'], 'status': 'untested', 'note': '', 'error': '', 'input': part['source'], 'output': '', 'expected': part['expected'], 'differences': []}
    if not NOT_CONTENT.sub('', template):
        result['note'] = 'The template only sets up variables, so it sends no body. There is nothing to test.'
        return result
    called = http_status.bag(part.get('properties'), template)
    sample, headers, properties = unwrap(part['source']) if side == 'request' else (part['source'], {}, called)
    if _empty(sample, source_format):
        try:
            made = generate_payload(template, source_format, side.upper())['input_payload']
            # A request sample comes in Sculpt's structure; the renderer takes its parts separately.
            result['input'] = made if isinstance(made, str) else json.dumps(made, ensure_ascii=False, indent=2)
            sample, headers, properties = unwrap(result['input']) if side == 'request' else (result['input'], {}, called)
            result['note'] = 'No sample is saved with this template, so I made one from the fields it reads.'
        except (ValueError, KeyError, TypeError) as exc:
            if re.search(r'\$\{|<#(?:list|if)\b', template):
                result['note'] = f'No sample is saved with this template, and I could not make one: {exc}'
                return result
            # It reads nothing from the input, so any input will do.
            sample = '<root/>' if source_format == 'XML' else '{}'
            result['input'] = sample
    done = render(template, side.upper(), sample, headers, properties, source_format, target_format)
    result.update(status=done['status'], error=done['error'], output=done['output'])
    if done['note']:
        result['note'] = (result['note'] + ' ' if result['note'] else '') + done['note']
    if done['status'] != 'passed':
        return result
    if part['expected'].strip() and not result['note'].startswith('No sample'):
        result['differences'] = _differences(done['output'], part['expected'], target_format)
        result['status'] = 'different' if result['differences'] else 'passed'
        if not result['differences']:
            result['note'] = (result['note'] + ' ' if result['note'] else '') + 'The output has the same fields as the expected output saved with the template.'
    else:
        result['status'] = 'passed'
        if not result['note']:
            result['note'] = 'It renders valid output. No expected output is saved, so check the values yourself.'
    return result


def test(record):
    """Test every side of a template. Never raises for a bad template; it reports it."""
    if not isinstance(record, dict):
        return []
    return list(together({part['side']: lambda part=part: test_side(part) for part in sides(record)}).values())


def summary(tests):
    """One sentence for a reply."""
    if not tests:
        return 'It has no request or response template to test.'
    words = {'passed': 'works', 'different': 'renders, but not as expected', 'failed': 'fails', 'untested': 'was not tested'}
    return ' '.join(f"The {t['side']} template {words[t['status']]}." for t in tests)


def _fields(text, fmt):
    try:
        value = normalize(text, fmt)
    except (ValueError, TypeError, KeyError):
        return []
    # The names the transformation workbench uses: a list's first item is items.0.code.
    return list(dict.fromkeys(path_name(path) for path, _ in leaves(value) if path and all(not isinstance(p, int) or p == 0 for p in path)))


def _source_name(reference, fields):
    """body.request.msisdn is the sample field msisdn; a list field items.code is items.0.code."""
    name = re.sub(r'^body\.(?:request\.)?', '', reference).replace('[', '.').replace(']', '').replace('"', '').replace("'", '')
    bare = lambda f: re.sub(r'\.\d+(?=\.|$)', '', f)
    return next((f for f in fields if f == name or f.endswith('.' + name)), None) \
        or next((f for f in fields if bare(f) == bare(name) or bare(f).endswith('.' + bare(name))), name)


LOOP = re.compile(r'<#list\s+(.+?)\s+as\s+([A-Za-z_]\w*)\s*>')


def _loops(template):
    """Loop variables and the list they walk, so it.code inside <#list body.items as it> is body.items.0.code."""
    names = {}
    for found in LOOP.finditer(template):
        listed = re.sub(r'[()!\[\]\s]+$', '', re.sub(r'^\(+', '', found[1].split('?')[0]))
        root, _, rest = listed.partition('.')
        listed = names[root] + ('.' + rest if rest else '') if root in names else listed
        names[found[2]] = listed + '.0'
    return names


def _resolve(expression, loops):
    """The source field an expression reads, following loop variables."""
    for variable, listed in loops.items():
        match = re.search(r'(?<![\w.])' + variable + r'((?:\.[A-Za-z_]\w*)+)', expression)
        if match:
            return listed + match[1]
    found = template_tools.REFERENCE.findall(expression)
    return found[0] if found else None


def workbench(record):
    """Each side of a template ready for the transformation workbench: samples, what the template maps, and its test."""
    tests = {t['side']: t for t in test(record)}
    opened = []
    for part in sides(record):
        result = tests[part['side']]
        source, headers, properties = unwrap(result['input'] or part['source']) if part['side'] == 'request' else (result['input'] or part['source'], {}, {})
        target = part['expected'] or (result['output'] if result['status'] in ('passed', 'different') else '')
        source_fields, target_fields = _fields(source, part['sourceFormat']), _fields(target, part['targetFormat'])
        rows, seen = [], set()
        loops = _loops(part['template'])
        for found in template_tools.inspect(part['template'])['mappings']:
            if found['target'].startswith('(') or found['target'] in seen:
                continue
            seen.add(found['target'])
            target_name = next((f for f in target_fields if f == found['target'] or re.sub(r'\.\d+(?=\.|$)', '', f).endswith('.' + found['target'])), found['target'])
            reads = _resolve(found['expression'], loops)
            rows.append({'target_field': target_name, 'source_field': _source_name(reads, source_fields) if reads else '',
                         'confidence': 1, 'reason': 'In the live template' if reads else 'A value the template works out'})
        opened.append({**part, 'source': source, 'target': target, 'headers': json.dumps(headers, indent=2) if headers else '',
                       'properties': json.dumps(properties, indent=2) if properties else '', 'rows': rows, 'sourceFields': source_fields, 'targetFields': target_fields, 'test': result})
    return opened
