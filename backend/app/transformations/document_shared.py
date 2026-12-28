"""What a document says once and means for several of its APIs: the values of a status, and how to log in."""
import re

from app.transformations.document_payloads import canonical
from app.transformations.workbench import leaves, normalize, path_name

# A list of values in the text of a field: “one of PENDING, SUCCESS, FAILED, or EXPIRED”.
_VALUE = re.compile(r'(?<![\w-])[A-Z][A-Z0-9_]{2,}(?![\w-])')
_LOGIN = re.compile(r'(?i)\b(?:bearer|access) token\b|\bauthori[sz]ation(?: header|\s*:)|\bbearer[- ]token\b')
_EVERY = re.compile(r'(?i)\b(?:every|each|all)\b[^.;]{0,60}\b(?:api calls?|calls?|requests?|end-?points?|operations?|apis?|services?)\b')
_NEEDS = re.compile(r'(?i)\b(?:requires?|required|needs?|must (?:carry|send|include|have|present)|carr(?:y|ies)|protected|authenticated)\b')


def _shown(record):
    try:
        return {path_name(path): value for path, value in leaves(normalize(record['payload'], record['format']))}
    except (ValueError, TypeError, RecursionError):
        return {}


def explain(operations):
    """“status is one of PENDING, SUCCESS, FAILED” stands at one API, and another one answers with the same field: it has the same values.

    Only for a field of the same name whose value in the sample is one of those that are listed."""
    told = {}
    for item in operations:
        for field in (item.get('response') or {}).get('fields') or []:
            values = set(_VALUE.findall(str(field.get('description') or '')))
            if field.get('path') and len(values) > 1:
                told.setdefault(canonical(field['path'].split('.')[-1]), []).append((len(values), values, field, item))
    for item in operations:
        record = item.get('response')
        if not record or isinstance(record.get('payload'), str) and not told:
            continue
        said = {field.get('path') for field in record.get('fields') or [] if field.get('description')}
        for name, value in _shown(record).items():
            known = [one for one in told.get(canonical(name.split('.')[-1]), []) if one[3] is not item and str(value) in one[1]]
            if name in said or not known or len({frozenset(one[1]) for one in known}) > 1:
                continue
            field = known[0][2]
            record.setdefault('fields', []).append({**{key: field[key] for key in ('description', 'evidence') if field.get(key)}, 'name': name.split('.')[-1], 'path': name})


def access(operations, text):
    """Adds the header that the document asks for with every call, to the calls that it does not say it at again. The one that gives the token has none."""
    pieces = [piece for piece in re.split(r'(?<=[.;!?])\s+|\n(?=\s*[•▪‣◦●○■*–-]\s)', re.sub(r'(?<![.;:!?])\n(?!\s*[•▪‣◦●○■*–-]\s)', ' ', text)) if len(piece) < 600]
    every = next((piece for piece in pieces if _LOGIN.search(piece) and _EVERY.search(piece)), None)
    for item in operations:
        named = {str(h.get('name') or '').lower() for h in item.get('headers') or []}
        answer = _shown(item['response']) if item.get('response') else {}
        gives = any(re.search(r'(?i)token|jwt', name.split('.')[-1]) for name in answer) and re.search(r'(?i)token|auth|log-?in|session', f"{item['name']} {item.get('url')}")
        if named & {'authorization', 'x-api-key', 'api-key', 'apikey'} or gives:
            continue
        own = next((line for line in re.split(r'(?<=[.;!?])\s+', ' '.join(str(one) for one in item.get('text') or [])) if _LOGIN.search(line) and _NEEDS.search(line) and len(line) < 600), None)
        if own or every:
            item.setdefault('headers', []).append({'name': 'Authorization', 'example': 'Bearer …', 'required': True, 'description': re.sub(r'\s+', ' ', own or every).strip()[:300]})
