"""A mapping plan for a partner document, built to the rules of prompts/document_plan.md.

The same rules are applied here, by fixed code, so the plan is grounded by construction:
every operation, rule and result code carries an exact quote from the document, nothing is
guessed, secrets are replaced with "REDACTED", and the prompt's final check runs last. The
final check (`check`) also validates a plan written by a model from that prompt.
"""
import copy
import json
import re
from pathlib import Path
from types import SimpleNamespace

from lxml import etree

from app.transformations import billing_terms
from app.transformations.document_parser import canonical
from app.transformations.structure import ALIASES, local_name, opposite
from app.transformations.workbench import leaves, normalize, path_name

PROMPT = Path(__file__).with_name('prompts') / 'document_plan.md'
CATEGORIES = ('LOOKUP', 'PROCESS_TRANSACTION')

# What an operation does, in the document's own words. Names, URLs and methods are never read.
DOES = {
    'LOOKUP': [
        (3, r'\b(?:status of (?:a |an |the )?(?:\w+ ){0,2}(?:payment|transaction|request|order|transfer)s?|(?:payment|transaction|txn|order) status|check(?:s|ing)? (?:the )?status)\b'),
        (2, r'\b(?:validat\w*|verif\w*|look ?ups?|enquir\w*|inquir\w*|retriev\w*|fetch\w*)\b'),
        (2, r'\b(?:gets?|returns?|reads?|shows?|queries|query) (?:the |a |an )?(?:customer|account|bill|biller|balance|amount due|outstanding|details?|name|status)\b'),
        (1, r'\b(?:balance|amount due|outstanding amount|customer details|account details|bill details)\b'),
        (2, r'\b(?:changes nothing|read[- ]only|does not change)\b'),
    ],
    'PROCESS_TRANSACTION': [
        (3, r'\b(?:revers\w*|refund\w*|cancel\w* (?:a |the )?(?:payment|transaction))\b'),
        (2, r'\b(?:pays?|paying|purchas\w*|debits?|debiting|credits? (?:the|a|an)|top ?ups?|recharg\w*|vend\w*|transfers?|settl\w*)\b'),
        (2, r'\b(?:post\w*|process\w*|confirm\w*|record\w*|initiat\w*|start\w*|complet\w*|submit\w*|make\w*|execut\w*) (?:a |the |an )?(?:bill )?(?:payment|transaction|purchase|order|transfer)s?\b'),
        (1, r'\bpayments?\b(?! status)'),
    ],
    'OTHER': [
        (3, r'\b(?:creat\w*|open\w*|regist\w*|onboard\w*) (?:a |an |the )?(?:new )?(?:account|customer|user|wallet|subscriber)s?\b'),
        (3, r'\b(?:log ?in|sign ?in|authenticat\w*|(?:generat\w*|get\w*|obtain\w*|refresh\w*) (?:an? |the )?(?:access )?token)\b'),
        (2, r'\b(?:updat\w*|delet\w*|remov\w*|chang\w*) (?:the |a |an )?(?:customer|profile|account|user|subscriber|details?)\b'),
    ],
}
STANDARD = {'LookupDetails': 'LOOKUP', 'TxnStatus': 'LOOKUP', 'AccountStatus': 'LOOKUP', 'ProcessTxn': 'PROCESS_TRANSACTION', 'CreateAccount': 'OTHER'}
SECRET = re.compile(r'(?i)^(?:pass(?:word|wd)?|pwd|secret|.*token|api[-_]?key|apikey|access[-_]?key|private[-_]?key|client[-_]?secret|'
                    r'signature|pin|mpin|otp|cvv2?|authorization|credentials?|x-api-key)$')
AUTH = re.compile(r'(?i)\b(?:bearer|basic auth\w*|oauth\w*|api[- ]key|x-api-key|authori[sz]ation|access token|client[- ]credentials|hmac|signature|signed)\b')
CRYPTO = re.compile(r'(?i)\b(?:encrypt\w*|decrypt\w*|aes|rsa|pgp|tls|ssl certificate|mutual tls|mtls|cipher\w*|sha-?\d+|md5|hash\w*)\b')
FIXED = re.compile(r'(?i)\b(?:fixed|constant|static|hard-?coded|always)(?: value)?\b\W{0,4}(?:to |as |is |=|:)?\s*["“\'`]?([A-Za-z0-9_.:-]{1,40})["”\'`]?')


# ---------------------------------------------------------------- text, quotes and secrets

def plain(text):
    return re.sub(r'\s+', ' ', str(text or '')).strip()


def redact_text(text):
    """Secrets written in prose or examples: tokens after Bearer/Basic, key=value pairs, long opaque strings."""
    # What follows Bearer or Basic is a credential, unless it is one of the words people write about them.
    text = re.sub(r'(?i)\b(bearer|basic)\s+(?!(?:tokens?|auth\w*|scheme|credentials?|header|access|http|over|in|with|and|or|the|a|an)\b)'
                  r'[A-Za-z0-9._~+/=-]{3,}', r'\1 REDACTED', str(text or ''))
    text = re.sub(r'(?i)\b(password|passwd|pwd|secret|token|api[-_ ]?key|apikey|client[-_ ]?secret|pin|mpin|otp)(["\']?\s*[:=]\s*["\']?)([^\s"\',;&}<]{3,})',
                  r'\1\2REDACTED', text)
    return re.sub(r'(?<![A-Za-z0-9/+])[A-Za-z0-9+/_-]{32,}={0,2}(?![A-Za-z0-9/+])', 'REDACTED', text)


def redact(value):
    """A sample with every password, token, key and PIN replaced; the structure and names stay."""
    if isinstance(value, str) and value.lstrip().startswith('<'):
        try:
            root = etree.fromstring(value.strip().encode(), etree.XMLParser(resolve_entities=False, no_network=True))
        except etree.XMLSyntaxError:
            return redact_text(value)
        for node in root.iter():
            if isinstance(node.tag, str) and SECRET.match(etree.QName(node).localname) and len(node) == 0 and (node.text or '').strip():
                node.text = 'REDACTED'
            for key in list(node.attrib):
                if SECRET.match(etree.QName(key).localname):
                    node.attrib[key] = 'REDACTED'
        return etree.tostring(root, encoding='unicode')

    def walk(node, secret=False):
        if isinstance(node, dict):
            return {k: walk(v, secret or bool(SECRET.match(str(k)))) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, secret) for v in node]
        if secret and node not in (None, '', 0, False):
            return 'REDACTED'
        return redact_text(node) if isinstance(node, str) else node
    return walk(copy.deepcopy(value))


def sentences(lines, name):
    """Prose only: not the heading, not samples, not field-table rows."""
    # A PDF gives each printed line on its own. A long line that does not end a sentence wraps onto the next one.
    joined = []
    for row in '\n'.join(str(l or '') for l in lines).splitlines():
        before = joined[-1] if joined else ''
        if len(before) >= 50 and before.strip() != name and not re.search(r'[.!?:|}\]]\s*$', before) and re.match(r'\s*[A-Za-z(]', row) \
                and ' | ' not in before and ' | ' not in row and not re.match(r'\s*[A-Z][\w ]{0,40}:', row):
            joined[-1] = before.rstrip() + ' ' + row.strip()
        else:
            joined.append(row)
    for line in ['\n'.join(joined)]:
        for piece in re.split(r'(?<=[.!?])\s+|\n', line):
            piece = piece.strip(' \t-•*–')
            # The prompt forbids judging by URL or method, so their lines are not read.
            if len(piece) < 8 or piece == name or ' | ' in piece or re.match(r'\s*[{}<\["]', piece) or re.search(r'[{}<>]', piece) \
                    or re.search(r'(?i)https?://|^\s*(?:url|uri|endpoint|method|path|curl)\b', piece):
                continue
            yield piece


def describes(lines, name):
    """Sentences that say what an operation does: labelled lines about security or headers say how to call it."""
    for piece in sentences(lines, name):
        if re.match(r'(?i)\s*(?:authentication|authori[sz]ation|security|encryption|signing|headers?|notes?|important)\s*[:-]', piece):
            continue
        yield piece


def quote(text, limit=200):
    """A short quote that is still exact: a whole sentence, or its start up to a word boundary."""
    text = plain(text)
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(' ', 1)[0]
    return cut if len(cut) > 40 else text[:limit]


def in_document(evidence, document):
    return bool(evidence) and plain(evidence) in document


# ---------------------------------------------------------------- what an operation does

def classify(item):
    """(category, evidence, reason). Judged on what the document says the operation does."""
    best, scores = {}, {kind: 0 for kind in DOES}
    for sentence in describes(item.get('text') or [], item['name']):
        low = sentence.lower()
        hits = {kind: sum(weight for weight, pattern in rules if re.search(pattern, low)) for kind, rules in DOES.items()}
        # "Check the status of a payment" reads a status: the word payment does not make it a payment.
        if re.search(DOES['LOOKUP'][0][1], low):
            hits['PROCESS_TRANSACTION'] = 0
        for kind, hit in hits.items():
            scores[kind] += hit
            if hit and (kind not in best or hit > best[kind][0]):
                best[kind] = (hit, sentence)
    ranked = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
    (top, score), (_, second) = ranked[0], ranked[1]
    if not score:
        return 'UNCERTAIN', None, 'The document does not say what this operation does.'
    if score == second:
        return 'UNCERTAIN', None, 'The document describes this operation in ways that fit more than one category.'
    if top == 'OTHER':
        return 'OTHER', quote(best[top][1]), 'It neither reads data nor handles a transaction.'
    return top, quote(best[top][1]), ''


def preset_category(preset):
    if preset['id'] in STANDARD and not preset.get('custom'):
        return STANDARD[preset['id']]
    category, _, _ = classify({'name': '', 'text': [preset.get('name', '') + ' ' + (preset.get('keywords') or '').replace('|', ', ')]})
    if category in CATEGORIES:
        return category
    from app.transformations import contracts
    kind = contracts.classify(preset.get('request'))['kind']
    return {'lookup': 'LOOKUP', 'payment': 'PROCESS_TRANSACTION'}.get(kind)


UNDOES = re.compile(r'(?i)\b(?:revers\w*|refund\w*|cancel\w*|void\w*|roll ?back)\b')


def choose_preset(item, category, evidence, presets):
    """The standard API with the same business purpose, by its keywords. None when nothing fits."""
    from app.services.presets import suggest
    fitting = {key: p for key, p in presets.items() if preset_category(p) == category}
    # Undoing a transaction is its own purpose: only a standard API made for that fits.
    if evidence and UNDOES.search(evidence):
        fitting = {key: p for key, p in fitting.items() if UNDOES.search(p.get('name', '') + ' ' + (p.get('keywords') or ''))}
    if not fitting:
        return None
    # The operation's own description says its purpose; its name is a hint only when the description agrees.
    return suggest(evidence or '', fitting) or (suggest(item['name'], fitting) if evidence else None)


# ---------------------------------------------------------------- mapping

def fields(payload, fmt):
    """{name: path} of leaf fields, the first list item only."""
    try:
        return {path_name(path): path for path, _ in leaves(normalize(payload, fmt)) if path and not any(isinstance(p, int) and p > 0 for p in path)}
    except (ValueError, TypeError, RecursionError, etree.XMLSyntaxError):
        return {}


def in_list(path):
    return any(isinstance(p, int) for p in path)


def described_concept(text):
    """The billing concept a field description names, such as "your unique transaction reference"."""
    words = re.findall(r'[a-z0-9]+', str(text or '').lower())
    found = []
    for size in (3, 2, 1):
        for start in range(len(words) - size + 1):
            hit = billing_terms.ORDER.get(''.join(words[start:start + size]))
            if hit and (size > 1 or words[start] not in ('name', 'number', 'id', 'code', 'reference', 'ref', 'message', 'description')):
                found.append(hit[0])
    return found[0] if len(set(found)) == 1 else None


def concept_of(path, description=None):
    found = billing_terms.concept(tuple(p for p in path if not isinstance(p, int)))
    return found[0] if found else described_concept(description)


def match(target, targets_described, pool, pool_described):
    """The one source that is clearly the same field, or None. Never a guess."""
    leaf = canonical(local_name(str(target[-1])))
    allowed = {n: p for n, p in pool.items() if in_list(p) == in_list(target) and not opposite(target, p)}
    same = [n for n, p in allowed.items() if canonical(local_name(str(p[-1]))) == leaf]
    if len(same) == 1:
        return same[0]
    if len(same) > 1:
        return None
    alias = [n for n, p in allowed.items() if canonical(local_name(str(p[-1]))) in ALIASES.get(leaf, ())]
    if len(alias) == 1:
        return alias[0]
    wanted = concept_of(target, targets_described.get(path_name(target)))
    if not wanted:
        return None
    hits = [n for n, p in allowed.items() if concept_of(p, pool_described.get(n)) == wanted]
    # Two fields with the same meaning is unclear, so neither is chosen.
    return hits[0] if len(hits) == 1 else None


def candidates(target, pool, description=None):
    """Fields that could fill an unmapped target, named in its review question so people can pick quickly."""
    wanted = concept_of(target, description)
    return [n for n, p in pool.items() if wanted and concept_of(p) == wanted and in_list(p) == in_list(target) and not opposite(target, p)][:4]


def plan_side(target_payload, target_fmt, source_payload, source_fmt, target_rows=(), source_rows=()):
    """mappings and unmapped for one side; target_rows and source_rows are the partner's field tables."""
    targets, sources = fields(target_payload, target_fmt), fields(source_payload, source_fmt)
    described = lambda rows: {r['path']: r.get('description', '') for r in rows if r.get('path')}
    target_text, source_text = described(target_rows), described(source_rows)
    mappings, unmapped, constants = {}, [], {}
    for name, path in targets.items():
        row = next((r for r in target_rows if r.get('path') == name), None)
        fixed = FIXED.search(row.get('description', '')) if row else None
        if fixed:
            mappings[name], constants[name] = '=' + fixed[1], row
            continue
        found = match(path, target_text, sources, source_text)
        if found:
            mappings[name] = found
        else:
            unmapped.append(name)
    return mappings, unmapped, constants


def rules_of(mappings, rows):
    """The partner's documented rules for mandatory fields, on the SOURCE fields that fill them."""
    rules, optional = [], []
    for row in rows:
        source = mappings.get(row.get('path'))
        if not source or source.startswith('='):
            continue
        if row.get('required') is False:
            optional.append(source)
            continue
        if not row.get('required'):
            continue
        def add(kind, value=None):
            # No quote, no rule: a field taken from a schema is quoted by its definition, its required list for "required".
            evidence = (row.get('required_evidence') if kind == 'required' else None) or row.get('evidence')
            if evidence:
                rules.append({'field': source, 'type': kind, 'value': value, 'evidence': evidence})
        add('required')
        for kind in ('length', 'min_length', 'max_length', 'min', 'max'):
            if row.get(kind) is not None:
                add(kind, row[kind])
        if row.get('enum'):
            add('enum', ','.join(row['enum']))
    return rules, list(dict.fromkeys(optional))


def result_code(item, success, failure, preset, document_lines):
    own = [plain(line) for text in item.get('text') or [] for line in str(text).splitlines() if plain(line)]
    """Our status from the partner's result code, with the line of the document that says so."""
    from app.services.onboarding import status_condition
    status = preset.get('status') or {}
    if not status.get('field') or not success:
        return None
    wrap = lambda sample: SimpleNamespace(payload=sample['payload'], format=sample['format']) if sample else None
    condition, _ = status_condition(wrap(success), wrap(failure), preset, set())
    if not condition:
        return None
    branch = condition['branches'][0]
    name, value = local_name(branch['field'].split('.')[-1]), re.escape(str(branch['value']))
    says = lambda line, named: re.search(rf'(?<![\w.]){value}(?![\w.])', line) and not re.search(r'[{}<>]', line) \
        and (re.search(rf'(?<![\w]){re.escape(name)}(?![\w])', line, re.I) or (not named and re.search(r'(?i)\b(success\w*|approved|ok|completed?)\b', line)))
    # Its own text may describe success in words; another operation's text counts only where it names the same field.
    sample = lambda line: bool(re.search(r'"\s*:|^\s*["”“]', line))
    # Words beat a line of a sample: the operation's own, then the document's where they name the same field.
    tiers = ([l for l in own if says(l, False) and not sample(l)], [l for l in document_lines if says(l, True) and not sample(l)],
             [l for l in own if says(l, False)], [l for l in document_lines if says(l, True)])
    said = next((tier for tier in tiers if tier), None)
    if not said:
        return None
    best = sorted(said, key=lambda line: (not re.search(re.escape(name), line, re.I), len(line)))[0]
    return {**condition, 'evidence': quote(best)}


# ---------------------------------------------------------------- the plan

def build(document, presets):
    """The plan for a parsed document: {operations, skipped, review}."""
    text = redact_text(document.get('text') or '')
    lines = [plain(line) for line in text.splitlines() if plain(line)]
    plan = {'operations': [], 'skipped': [], 'review': []}
    review = lambda name, field, question, blocking=True: plan['review'].append({'operation': name, 'field': field, 'question': question, 'blocking': blocking})
    inside = {plain(line) for item in document['operations'] for t in item.get('text') or [] for line in redact_text(t).splitlines()}
    general = [s for s in sentences([line for line in text.splitlines() if plain(line) not in inside], '')]
    every_call = lambda pattern: next((quote(s) for s in general if pattern.search(s)), None)
    for item in document['operations']:
        own = {**item, 'text': [redact_text(t) for t in item.get('text') or []]}
        category, evidence, reason = classify(own)
        if category not in CATEGORIES:
            plan['skipped'].append({'name': item['name'], 'category': category, 'reason': reason})
            continue
        preset_id = choose_preset(item, category, evidence, presets)
        request, response, error = item.get('request'), item.get('response'), item.get('errorResponse')
        fmt = (request or response or {}).get('format', 'JSON')
        samples = {'format': fmt, 'request': redact(request['payload']) if request else None,
                   'response': redact(response['payload']) if response else None, 'error': redact(error['payload']) if error else None}
        entry = {'name': item['name'], 'category': category, 'evidence': evidence,
                 'method': item.get('method') or None, 'url': redact_text(item.get('url')) or None,
                 'headers': [h['name'] for h in item.get('headers') or [] if h.get('name')],
                 'authentication': next((quote(s) for s in sentences(own['text'], item['name']) if AUTH.search(s)), None) or every_call(AUTH),
                 'encryption': next((quote(s) for s in sentences(own['text'], item['name']) if CRYPTO.search(s)), None) or every_call(CRYPTO),
                 'preset': preset_id, 'samples': samples, 'request_plan': None, 'response_plan': None}
        for seen in item.get('pictures') or []:
            where = f' on page {seen["page"]}' if seen.get('page') else ''
            side = {'errorResponse': 'failure'}.get(seen['side'], seen['side'])
            if not seen['read']:
                review(item['name'], None, f'The {side} sample{where} is a picture that could not be read. Paste it into the document as text, then upload it again.')
            else:
                fixed = ', '.join(f'{a} → {b}' for a, b in seen['corrected'])
                unsure = ', '.join(seen['unconfirmed'][:8])
                review(item['name'], None, f'The {side} sample{where} was read from a picture. Check that its field names and values are right.'
                       + (f' Corrected from the field table: {fixed}.' if fixed else '') + (f' No field table confirms: {unsure}.' if unsure else ''),
                       bool(seen['unconfirmed']))
        for side, sample in (('request', request), ('response', response)):
            if not sample and not any(p['side'] == side and not p['read'] for p in item.get('pictures') or []):
                review(item['name'], None, f'The document has no {side} sample for this operation. Add one so the {side} can be mapped.')
        if preset_id is None:
            review(item['name'], None, f'No standard API has the same purpose as this operation: “{evidence.rstrip(".")}”. Add one under Standard APIs, or say which one to use.')
            plan['operations'].append(entry)
            continue
        preset = presets[preset_id]
        ours = lambda side: (preset[side], 'XML' if isinstance(preset[side], str) else 'JSON')
        for warning in item.get('warnings') or []:
            if warning.startswith('Mandatory in the'):
                review(item['name'], None, f'The field table and the sample disagree, so the sample was used. {warning}', False)
        if request:
            rows = request.get('fields') or []
            mappings, unmapped, _ = plan_side(request['payload'], request['format'], *ours('request'), target_rows=rows)
            rules, optional = rules_of(mappings, rows)
            entry['request_plan'] = {'mappings': mappings, 'unmapped': unmapped, 'optional': optional, 'rules': rules}
            # A row the sample lacks has no path; it is already reported as a conflict.
            known_optional = {r.get('path') for r in rows if r.get('required') is False and r.get('path')}
            pool = fields(*ours('request'))
            for name in unmapped:
                options = candidates(fields(request['payload'], request['format'])[name], pool, next((r.get('description') for r in rows if r.get('path') == name), None))
                hint = f' It could be {" or ".join(options)}; the document does not say which.' if options else ' The document does not say which of our fields fills it.'
                review(item['name'], name, f'What should {name} contain?{hint}', name not in known_optional)
        if response:
            rows = response.get('fields') or []
            mappings, unmapped, _ = plan_side(*ours('response'), response['payload'], response['format'], source_rows=rows)
            conditions = []
            condition = result_code(item, response, error, preset, lines)
            status = (preset.get('status') or {}).get('field')
            if condition:
                conditions.append(condition)
                mappings.pop(condition['target'], None)
                unmapped = [u for u in unmapped if u != condition['target']]
            elif status:
                mappings.pop(status, None)
                if status not in unmapped:
                    unmapped.append(status)
            entry['response_plan'] = {'mappings': mappings, 'unmapped': unmapped, 'conditions': conditions}
            for name in unmapped:
                question = (f'Which result codes mean success, so that {name} can be set? The document does not say.' if name == status
                            else f'Where does {name} come from? The partner response has no field that clearly matches it.')
                review(item['name'], name, question, name == status)
        plan['operations'].append(entry)
    return check(plan, text, presets)[0]


# ---------------------------------------------------------------- the final check

SHAPE = {
    'operation': ('name', 'category', 'evidence', 'method', 'url', 'headers', 'authentication', 'encryption', 'preset', 'samples', 'request_plan', 'response_plan'),
    'samples': ('format', 'request', 'response', 'error'),
    'request_plan': ('mappings', 'unmapped', 'optional', 'rules'),
    'response_plan': ('mappings', 'unmapped', 'conditions'),
    'rule': ('field', 'type', 'value', 'evidence'),
    'condition': ('target', 'branches', 'else', 'evidence'),
    'branch': ('field', 'operator', 'value', 'then'),
    'skipped': ('name', 'category', 'reason'),
    'review': ('operation', 'field', 'question', 'blocking'),
}
RULE_TYPES = {'required', 'length', 'min_length', 'max_length', 'min', 'max', 'regex', 'enum'}
OPERATORS = {'eq', 'ne', 'in', 'not_in', 'exists', 'not_exists'}


def only(value, keys):
    return {k: value.get(k) for k in keys} if isinstance(value, dict) else None


def check(plan, document_text, presets):
    """The prompt's final check, for any plan: (clean plan, notes on what was removed).

    Removes paths that are not in their sample or preset and entries whose quote is not in the
    document, keeps only the documented keys, and makes every target field appear exactly once.
    """
    document, notes = plain(redact_text(document_text)), []
    plan = plan if isinstance(plan, dict) else {}
    clean = {'operations': [], 'skipped': [], 'review': []}
    for raw in plan.get('operations') or []:
        op = only(raw, SHAPE['operation'])
        if not op or not op.get('name'):
            continue
        if op.get('category') not in CATEGORIES or not in_document(op.get('evidence'), document):
            notes.append(f'{op["name"]}: removed, because its evidence is not a quote from the document.')
            clean['skipped'].append({'name': op['name'], 'category': 'UNCERTAIN', 'reason': 'No quote from the document shows what it does.'})
            continue
        op['evidence'] = plain(op['evidence'])
        op['headers'] = [str(h) for h in op.get('headers') or []]
        for key in ('authentication', 'encryption'):
            if op.get(key) and not in_document(op[key], document):
                notes.append(f'{op["name"]}: {key} removed, because it is not a quote from the document.')
                op[key] = None
        if op.get('preset') not in presets:
            if op.get('preset'):
                notes.append(f'{op["name"]}: the standard API {op["preset"]} does not exist.')
            op['preset'], op['request_plan'], op['response_plan'] = None, None, None
        samples = only(op.get('samples'), SHAPE['samples']) or {k: None for k in SHAPE['samples']}
        samples['format'] = samples.get('format') if samples.get('format') in ('JSON', 'XML', 'ISO') else 'JSON'
        samples = {**samples, **{k: redact(samples[k]) for k in ('request', 'response', 'error') if samples.get(k) is not None}}
        op['samples'] = samples
        preset = presets.get(op['preset']) if op['preset'] else None
        fmt = lambda value: 'XML' if isinstance(value, str) and value.lstrip().startswith('<') else samples['format'] if isinstance(value, str) else 'JSON'
        for side, target, source in (('request_plan', 'request', None), ('response_plan', None, 'response')):
            part = only(op.get(side), SHAPE[side])
            if not part or not preset:
                op[side] = None
                continue
            ours = preset['request' if side == 'request_plan' else 'response']
            theirs = samples['request' if side == 'request_plan' else 'response']
            if theirs is None:
                op[side] = None
                continue
            targets = fields(theirs, fmt(theirs)) if side == 'request_plan' else fields(ours, fmt(ours))
            sources = fields(ours, fmt(ours)) if side == 'request_plan' else fields(theirs, fmt(theirs))
            mappings = {}
            for t, s in (part.get('mappings') or {}).items():
                if t in targets and isinstance(s, str) and (s in sources or s.startswith('=')):
                    mappings[t] = s
                else:
                    notes.append(f'{op["name"]}: mapping {t} ← {s} removed, because a path is not in its sample or standard API.')
            part['mappings'] = mappings
            if side == 'request_plan':
                rules = []
                for rule in part.get('rules') or []:
                    rule = only(rule, SHAPE['rule'])
                    if rule and rule['field'] in sources and rule['type'] in RULE_TYPES and in_document(rule.get('evidence'), document):
                        rules.append({**rule, 'evidence': plain(rule['evidence'])})
                    elif rule:
                        notes.append(f'{op["name"]}: rule {rule.get("type")} on {rule.get("field")} removed, because its field or quote does not check out.')
                part['rules'] = rules
                part['optional'] = [p for p in dict.fromkeys(part.get('optional') or []) if p in sources]
                controlled = set()
            else:
                conditions = []
                for condition in part.get('conditions') or []:
                    condition = only(condition, SHAPE['condition'])
                    branches = [only(b, SHAPE['branch']) for b in (condition or {}).get('branches') or []]
                    good = condition and condition['target'] in targets and branches and in_document(condition.get('evidence'), document) \
                        and all(b and b['field'] in sources and b['operator'] in OPERATORS for b in branches)
                    if good:
                        conditions.append({**condition, 'branches': branches, 'evidence': plain(condition['evidence'])})
                    elif condition:
                        notes.append(f'{op["name"]}: condition on {condition.get("target")} removed, because its fields or quote do not check out.')
                part['conditions'] = conditions
                controlled = {c['target'] for c in conditions}
                for target in controlled:
                    part['mappings'].pop(target, None)
            # Every target field appears exactly once: in mappings, in conditions, or in unmapped.
            placed = set(part['mappings']) | controlled
            part['unmapped'] = [t for t in targets if t not in placed]
            op[side] = part
        clean['operations'].append(op)
    for raw in plan.get('skipped') or []:
        item = only(raw, SHAPE['skipped'])
        if item and item.get('name') and item.get('category') in ('OTHER', 'UNCERTAIN'):
            clean['skipped'].append(item)
    for raw in plan.get('review') or []:
        item = only(raw, SHAPE['review'])
        if item and item.get('question'):
            clean['review'].append({**item, 'blocking': bool(item.get('blocking'))})
    return clean, notes


def prompt(presets, document_text):
    """The planning prompt, filled in, for a model that writes the plan instead of this code."""
    listed = [{k: p.get(k) for k in ('id', 'name', 'keywords', 'request', 'response', 'status')} for p in presets.values()]
    return (PROMPT.read_text(encoding='utf-8').replace('{{PRESETS_JSON}}', json.dumps(listed, ensure_ascii=False))
            .replace('{{PARTNER_DOCUMENT}}', redact_text(document_text)))
