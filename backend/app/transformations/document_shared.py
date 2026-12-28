"""What a document says once and means for several of its APIs: the values of a status, and how to log in."""
import json
import re

from app.transformations import value_meanings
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


# Fields whose values are never explained: a list of amounts beside a name is no list of results.
_PLAIN = re.compile(r'(?i)amount|balance|price|(?:^|[^a-z])fee|total|msisdn|phone|mobile|(?:date|time)(?:stamp)?$|email|address|(?:first|last|full|customer|account)_?name|token')
MOST_FIELDS = 80


_WHEN_NOT = re.compile(r'(?i)\b(?:cannot|can not|could not|not|no|instead|otherwise|fails?|failed|failure|errors?|wrong|refused?|rejected|declined|invalid|unknown|problem|échec|erreur|sinon|falha|erro|caso contrário)\b')


def in_passing(operations):
    """“If it cannot be paid you get {"problem": "Ride was cancelled"} instead”: the failed answer of an API, shown in the middle of a sentence."""
    for item in operations:
        if item.get('errorResponse') or not item.get('response') or not isinstance(item['response'].get('payload'), dict):
            continue
        lines = [one.strip() for text in item.get('text') or [] for one in str(text).splitlines() if one.strip()]
        for at, line in enumerate(lines):
            found = re.search(r'\{\s*"[^{}]{3,400}\}', line)
            # The sample can stand in a line of its own, with the sentence before and behind it.
            around = found and ' '.join([lines[at - 1] if at and found.start() < 3 else '', line[:found.start()], line[found.end():]])
            if not found or not _WHEN_NOT.search(around) or len(around.split()) < 4 or re.search(r'[{}<>|]', around):
                continue
            try:
                payload = json.loads(found[0])
            except ValueError:
                continue
            if isinstance(payload, dict) and payload and payload != item['response']['payload'] and payload != ((item.get('request') or {}).get('payload')):
                item['errorResponse'] = {'format': 'JSON', 'payload': payload, 'page': item.get('page'), 'fields': []}
                break


def paragraphs(lines):
    """A sentence that a PDF broke over several lines is one again. A line goes on in the next one when it is a long one without an end, and the next is no list, no heading and no sample."""
    found, wide = [], max((len(line) for line in lines if '|' not in line and line[:1] not in '{<['), default=0)
    for line in lines:
        # Only its last line is looked at, so a long text costs no more than its lines. No sentence has more than 40.
        parts = found[-1] if found else []
        last = parts[-1] if parts else ''
        goes_on = parts and len(parts) < 40 and '|' not in line and '|' not in last and last[-1:] not in '.!?:' and len(last) >= max(45, .72 * wide) and parts[0][:1] not in '{<[' and not re.match(
            r'[{}<>\[\]"]|[•▪‣◦●○■*–-]\s|(?:GET|POST|PUT|PATCH|DELETE)\b' if last[-1:] in ',;(' else r'[{}<>\[\]"]|[•▪‣◦●○■*–-]\s|\d+(?:\.\d+)*[.)]?\s|(?:GET|POST|PUT|PATCH|DELETE)\b|https?:|-?\w{1,12}\s*(?:[:=–—]|-\s)', line)
        if goes_on:
            parts.append(line)
        else:
            found.append([line])
    return [' '.join(parts) for parts in found]


def meanings(operations, general):
    """Gives each field of an answer its values as the document explains them, wherever it does: [{value | from, to | starts, means}] in “values” of its row.

    general: the lines of the document outside all APIs, where many have their list of codes."""
    shared = paragraphs([line.strip() for line in general if line.strip()])
    in_passing(operations)
    for item in operations:
        record = item.get('response')
        if not record:
            continue
        own = paragraphs([line.strip() for text in item.get('text') or [] for line in str(text).splitlines() if line.strip()])
        for side in ('request', 'response', 'errorResponse'):
            for field in ((item.get(side) or {}).get('fields') or []):
                if '\n' in str(field.get('description') or ''):
                    field['description'] = re.sub(r'\s*\n\s*', ' ', field['description']).strip()  # A narrow column breaks a sentence anywhere.
        rows = {field.get('path'): field for field in record.get('fields') or [] if field.get('path')}
        for name, value in list(_shown(record).items())[:MOST_FIELDS]:
            row, leaf = rows.get(name) or {}, name.split('.')[-1]
            shown = value
            if value in ('', None) or record.get('built'):
                shown = row.get('example') or next(iter(row.get('enum') or []), value)
            if isinstance(value, (dict, list)) or _PLAIN.search(leaf) or not value_meanings.kind_of(shown) or re.search(r'\.[1-9]\d*(?:\.|$)', name):
                continue
            found = value_meanings.of_field(name, shown, row.get('description') or '', own, shared)
            # “Any other code is an error”, said in its description, in a line that names it, or right behind one.
            near = [f'{line} {own[at + 1] if at + 1 < len(own) else ""}' for at, line in enumerate(own) if line.lstrip()[:1] not in '{[<' and value_meanings._mentions(line, value_meanings._names(name))]
            if any(value_meanings.others_refused(text) for text in (row.get('description') or '', *near)):
                if not row:
                    row = {'name': leaf, 'path': name}
                    record.setdefault('fields', []).append(row)
                row['others'] = 'refused'
            allowed = [str(one) for one in row.get('enum') or []]
            if len(allowed) > 1 and len(found) < len(allowed):
                told = {one.get('value'): one['means'] for one in found}
                found = [{'value': one, 'means': told.get(one, '')} for one in allowed]
            if len(found) > 1 or found and isinstance(shown, bool):
                if not row:
                    row = {'name': leaf, 'path': name}
                    record.setdefault('fields', []).append(row)
                row['values'] = found[:60]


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
