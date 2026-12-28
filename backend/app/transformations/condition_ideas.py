"""Conditions that fit a template, found without being asked for.

Three things give them away. The document says it: "required when paymentMode is CARD", "KES if it is not given". The input has two fields for the same
thing, so the second one can step in. And the answer of a partner comes with an HTTP status, which says that a call failed even when its body says nothing.
What the document says in so many words is added by itself when a template is built, the rest is offered. Each says why.
"""
import re

from app.transformations import business_conditions, http_status, matching, roles
from app.transformations.document_payloads import canonical

_VALUE = r'(?:"[^"]{1,40}"|\'[^\']{1,40}\'|“[^”]{1,40}”|[A-Z0-9][\w.-]{0,39})'
_NAME = r'(?:the\s+)?(?:field\s+|parameter\s+|value of\s+)?["\'“`]?(?P<field>[A-Za-z_][\w.-]{1,60})["\'”`]?(?:\s+(?:field|parameter))?'
_WHEN = r'(?:if|when|where|whenever|in case|only (?:if|when|for)|for|provided(?: that)?)'
_IS = re.compile(rf'(?i:\b{_WHEN}\s+{_NAME}\s*(?P<not>is not|!=|<>|is|=+|equals(?: to)?|:|(?<=\s))\s*(?:equal to\s+|set to\s+|one of\s+)?)(?P<values>{_VALUE}(?:\s*(?:,|/|\bor\b)\s*(?:or\s+)?{_VALUE})*)')
# "Only when" says that it is left out otherwise. "Required when" does not, so that is offered and not done.
_ONLY = re.compile(r'(?i)\bonly\b|\bnot (?:sent|send|used|allowed|applicable) (?:otherwise|in other)|\botherwise (?:empty|blank|null|leave|omit|do not)')
_GONE = re.compile(rf'(?i)\b(?:required|mandatory|needed|compulsory|used|send|sent|provided?|include[ds]?)\b[^.;\n]{{0,40}}?\b(?:if|when|where|in case)\s+(?:no\s+(?P<none>[A-Za-z_][\w.-]{{1,60}})\s+(?:is|was)\s+(?:given|provided|sent|available)|{_NAME}\s+(?:is|was)\s+(?:not\s+(?:given|provided|sent|present|available|supplied|there|set)|missing|empty|absent|blank|null))')
_DEFAULT = re.compile(rf'(?i:\b(?:defaults?(?:\s+value)?(?:\s+is|\s+to|\s*[:=])?|if\s+(?:not\s+(?:given|provided|sent|present|specified|supplied)|omitted|missing|empty)[^.;\n]{{0,30}}?(?:use[ds]?|is|=|taken as|assumed(?: to be)?))\s*(?:is\s+|to\s+|:\s*)?)(?P<value>{_VALUE}|-?\d+(?:\.\d+)?)(?=[\s.,;)]|$)')
_TAKEN = re.compile(rf'(?i:\bif\s+(?:it\s+is\s+)?(?:not\s+(?:given|provided|sent|present|specified|supplied)|omitted|missing|empty)\s*,?\s*(?:then\s+)?(?:the\s+(?:default|value)\s+)?)(?P<value>{_VALUE})(?i:\s+(?:is|will be)\s+(?:used|sent|taken|assumed|applied))')
_WORDS = [(re.compile(one, re.I), said) for one, said in ((r'\b(?:obligatoire|obrigat[óo]rio|requis|exigido)\b', 'required'), (r'\bseulement\b|\bsomente\b|\bapenas\b|\buniquement\b', 'only'), (r'\b(?:si|se|quand|lorsque|quando)\b', 'if'), (r'\b(?:n[’\']est pas|n[ãa]o [ée])\b', 'is not'),
          (r'\best\b|\bé\b', 'is'), (r'\bpar d[ée]faut\b|\bpor (?:defeito|omiss[ãa]o)\b|\bvalor padr[ãa]o\b|\bpadr[ãa]o\b', 'default'), (r'\bou\b', 'or'))]
_NO_VALUE = {'null', 'none', 'empty', 'blank', 'false', 'true', 'the', 'a', 'an', 'current', 'today', 'no', 'not', 'n'}
_MUST = re.compile(r'(?i)\b(?:required|mandatory|needed|compulsory)\b')
SAID = 'The document says'
STEPS_IN = 'has the same meaning, so it can step in'
HTTP = 'An HTTP error is never a success, whatever the answer says'


def _quoted(text):
    return re.sub(r'\s+', ' ', text).strip()[:160]


def _bare(value):
    return value.strip().strip('"\'“”').rstrip('.,;')


def _required(source, when, why):
    """“Required when …” as a check: it stops when the field is missing then."""
    return {'check': {'field': source, 'type': 'required', 'when': when}, 'why': why, 'sure': False}


def from_document(rules, rows):
    """{our output field: [idea]} for the conditions that the descriptions of the partner's fields say. rules: its fields with their descriptions, rows: what fills them."""
    found, filled = {}, {}
    for row in rows:
        filled.setdefault(canonical(row['target_field'].split('.')[-1]), row)
    plain = lambda row: row and row.get('source_field') and row['source_field'][0] not in '@=' and not row.get('format')
    for rule in rules or []:
        name = re.sub(r'\{[^}]*\}', '', str(rule.get('path') or rule.get('name') or ''))
        row = next((r for r in rows if re.sub(r'\{[^}]*\}', '', r['target_field']) == name), None) or filled.get(canonical(name.split('.')[-1]))
        text = str(rule.get('description') or '')
        if not text or not row or row.get('rule') or not row.get('source_field') or row['source_field'][0] in '@=' or '.0' in row['source_field']:
            continue
        said, source = text, row['source_field']
        if re.search(r'(?i)obligatoire|obrigat|requis|exigid|par d[ée]faut|padr[ãa]o|por defeito', text):
            for pattern, word in _WORDS:
                said = pattern.sub(word, said)
        gives = {'from': source, **({'format': row['format']} if row.get('format') else {})}
        why = f'{SAID}: “{_quoted(text)}”'
        when, gone, given = _IS.search(said), _GONE.search(said), _DEFAULT.search(said) or _TAKEN.search(said)
        if when:
            asked = filled.get(canonical(when['field'].split('.')[-1]))
            values = [_bare(v) for v in re.findall(_VALUE, when['values'])]
            if plain(asked) and asked is not row and values and not {v.lower() for v in values} & _NO_VALUE:
                negative = when['not'].lower() in ('is not', '!=', '<>')
                operator = ('not_in' if negative else 'in') if len(values) > 1 else 'ne' if negative else 'eq'
                test = {'field': asked['source_field'], 'operator': operator, 'value': values if len(values) > 1 else values[0]}
                found.setdefault(row['target_field'], []).append({'rule': {'branches': [{**test, **gives}], 'else': ''}, 'why': why, 'sure': bool(_ONLY.search(said))})
                if _MUST.search(said):
                    found[row['target_field']].append(_required(source, test, why))
                continue
        if gone:
            asked = filled.get(canonical((gone['none'] or gone['field']).split('.')[-1]))
            # “Required if there is no email” does not say to leave the phone out when there is one, only to check it. “Only sent” does.
            if plain(asked) and asked is not row and not _ONLY.search(said):
                if _MUST.search(said):
                    found.setdefault(row['target_field'], []).append(_required(source, {'field': asked['source_field'], 'operator': 'not_exists'}, why))
                continue
            if plain(asked) and asked is not row:
                found.setdefault(row['target_field'], []).append({'rule': {'branches': [{'field': asked['source_field'], 'operator': 'not_exists', **gives}], 'else': ''}, 'why': why, 'sure': True})
                continue
        if given and _bare(given['value']).lower() not in _NO_VALUE:
            found.setdefault(row['target_field'], []).append({'rule': {'branches': [{'field': source, 'operator': 'exists', **gives}], 'else': _bare(given['value'])}, 'why': why, 'sure': True})
    return found


def _role(name, value):
    part, sure = roles.role(tuple(int(p) if p.isdigit() else p for p in name.split('.')), value)
    return part if sure else ''


def _most(source, checks):
    """The most characters that a check allows for a field, or None."""
    leaf = re.escape(source.split('.')[-1])
    found = [int(float(one[1])) for check in checks if (one := re.search(rf'\b{leaf}\b[^|&]*\?length\s*(?:gt|&gt;|>)\s*(\d+(?:\.0)?)', check['condition']))]
    return min(found) if found else None


def _second(rows, given, checks=()):
    """The input has another field that means the same as the one that is sent."""
    taken = {row['source_field'] for row in rows if row['kind'] == 'field'}
    parts = {name: _role(name, value) for name, value in given.items() if not name.startswith(('headers.', 'addProps.')) and '.0' not in name and value not in (None, '')}
    found = []
    for row in rows:
        own = parts.get(row['source_field']) if row['kind'] == 'field' else ''
        # A date or an amount beside another one is about something else.
        if not own or own in ('date', 'amount', 'status', 'code', 'currency') or row.get('format_label') == 'changed by the template' or matching.SECRETS.search(row['target_field']):
            continue
        others = [name for name, part in parts.items() if part == own and name not in taken and not roles.clash(tuple(name.split('.')), tuple(row['source_field'].split('.')))]
        most = _most(row['source_field'], checks)
        if len(others) == 1 and (most is None or len(str(given[others[0]])) <= most):  # One that is too long for the partner cannot step in.
            rule = {'branches': [{'field': row['source_field'], 'operator': 'exists', 'from': row['source_field'], **({'format': row['format']} if row.get('format') else {})}], 'else': '', 'else_from': others[0]}
            found.append({'title': '', 'why': f'{others[0].split(".")[-1]} {STEPS_IN}', 'changes': [{'target': row['target_field'], 'rule': rule}]})
    return found


def _by_http(rows, given):
    """Our status, code and message when the partner answers with an HTTP error."""
    status = http_status.name()
    if any(row.get('rule') and status in business_conditions.fields(row['rule']) for row in rows):
        return []
    changes, failed = [], {'field': status, 'operator': 'gte', 'value': 400}
    for row in rows:
        words, rule = set(matching.words(matching.leaf(tuple(row['target_field'].split('.'))))), row.get('rule')
        if row['target_field'].endswith('processingStatus') and rule and rule['else'] == 'QUEUED' and len(rule['branches']) < 10:
            # After an error of their server nobody knows what became of the payment. A 400 is explained by the answer itself.
            changes.append({'target': row['target_field'], 'rule': {'branches': [{**failed, 'value': 500, 'then': 'QUEUED'}, *rule['branches']], 'else': 'QUEUED'}})
            continue
        if row['target_field'] in ('st', 'msgid', 'msg'):
            words |= {'status'}
        if '.0' in row['target_field'] or '.partnerResponse.' in row['target_field'] or row['target_field'].endswith('processingStatus') or not words & {'status', 'success', 'code', 'result', 'message', 'description'}:
            continue
        if rule and not rule.get('else_from') and len(rule['branches']) < 10:
            changes.append({'target': row['target_field'], 'rule': {'branches': [{**failed, 'then': rule['else']}, *rule['branches']], 'else': rule['else']}})
        elif row['kind'] == 'fixed' and matching.says_outcome(tuple(row['target_field'].split('.')), row['source_field'][1:]) and words & {'status', 'success', 'code', 'result'}:
            good = row['source_field'][1:]
            changes.append({'target': row['target_field'], 'rule': {'branches': [{**failed, 'then': str(matching.failure_of(good))}], 'else': good}})
    if not any(one['target'] == 'st' or set(matching.words(one['target'].split('.')[-1])) & {'status', 'success', 'code', 'result'} for one in changes):
        return []
    return [{'title': 'Fail when the partner answers with an HTTP error', 'why': HTTP, 'changes': changes}]


def ideas(direction, rows, given, notes, checks=()):
    """[{'id', 'title', 'text', 'why', 'changes'}] for the page. title: '' when the text of the condition says it all."""
    found, seen, guards = [], set(), []
    for row in rows:
        for one in (notes.get(row['target_field']) or {}).get('ideas') or []:
            if one.get('check'):
                when, field = one['check']['when'], one['check']['field']
                there = any(c.get('when') and business_conditions.tests(c['when']) == business_conditions.tests(when) and field.split('.')[-1] in c['condition'] for c in checks)
                if not there and field in given:
                    text = f"{field.split('.')[-1]} is required when {business_conditions.asked_in_words(when)}"
                    guards.append({'title': '', 'why': one['why'], 'changes': [{'check': one['check']}], 'targets': [row['target_field']], 'text': text, 'check': True})
            elif not row.get('rule') and row['kind'] == 'field':
                found.append({'title': '', 'why': one['why'], 'changes': [{'target': row['target_field'], 'rule': one['rule']}]})
                seen.add(row['target_field'])
    more = _second(rows, given, checks) if direction == 'REQUEST' else _by_http(rows, given)
    found += [one for one in more if not any(change['target'] in seen for change in one['changes'])]
    return [{'id': str(at), **one, 'targets': [change['target'] for change in one['changes']], 'text': business_conditions.in_words(one['changes'][0]['rule'])} for at, one in enumerate(found[:12])] + [{'id': f'check{at}', **one} for at, one in enumerate(guards[:12])]
