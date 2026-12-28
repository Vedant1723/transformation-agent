"""What is worth a look in a live template, found by reading it.

A template can work for years and still be wrong: it says SUCCESS whatever the partner answers, prints $body.x as that text, holds a password,
sends a payment without any reference of ours, or reads a field that nobody else has. That only shows when something goes wrong.

Only names leave this module, so what is found can be kept beside what was learned. No values, no texts of the template.
"""
import re
from collections import Counter
from difflib import SequenceMatcher

import httpx
from lxml import etree

from app.core.observability import quietly
from app.services import template_check
from app.transformations import conversions, matching, roles
from app.transformations.meaning import KNOWN, PLACEHOLDERS, words
from app.transformations.runtime_client import FreeMarkerRuntimeClient
from app.transformations.structure import IS_PAID, PAYS
from app.transformations.template_corrections import correct_bare_references
from app.transformations.template_outline import literal_value, outline
from app.transformations.template_reader import Unreadable

# The kinds of findings, the most serious first: what it is called in the list, and what it means.
KINDS = {
    'broken': ('Cannot run', 'FreeMarker stops at a mistake in the template, so every call with it fails.'),
    'number': ('Account number changed', 'The number of a meter, a policy or an account gets another start, as if it were a phone number. The partner gets the number of somebody else.'),
    'always': ('Always answers success', 'The answer to our side is a fixed success. When this partner reports a failure in its reply, nobody notices.'),
    'typo': ('Field name with a typo', 'A letter is different from the field that the other templates use, so it is probably empty.'),
    'beside': ('Asks for one field and sends another', 'A value is only sent when a different field is there. When that one is missing, the value is missing too, although we have it.'),
    'bare': ('References without braces', 'FreeMarker prints $body.x as that text. Only ${body.x} becomes the value.'),
    'reference': ('A payment without a reference of ours', 'When it is sent twice, the partner cannot tell that it is the same payment.'),
    'secret': ('A password or key in the template', 'Everyone who can read the template can read it, and changing it means changing the template.'),
}
SERIOUS = ('broken', 'number', 'always', 'typo')
OURS = KNOWN | PAYS | IS_PAID | {word for kind in roles.THINGS for word in kind} | roles.EVENT
_prints = {}


def ask_bare():
    """Does the renderer print $body.x as that text? FreeMarker does. Raises httpx.HTTPError when it cannot be used."""
    client = FreeMarkerRuntimeClient()
    with quietly(50):
        ran = client.execute('<#assign body = JsonUtils.getJsonAsMap(input)>\n{"a": "$body.b"}', {'b': '7'}, 'RESPONSE', source_format='JSON', target_format='JSON')
    if not ran.get('success'):
        return None
    _prints[client.base_url] = '$body.b' in str(ran.get('output'))
    return _prints[client.base_url]


def prints_bare(ask=None):
    """The same, asked once for every renderer. None when it cannot be asked now. ask: how to ask, for someone who counts failures."""
    known = _prints.get(FreeMarkerRuntimeClient().base_url)
    if known is not None:
        return known
    try:
        return (ask or ask_bare)()
    except (httpx.HTTPError, ValueError):
        return None


def _path(name):
    return tuple(int(p) if p.isdigit() else p for p in re.findall(r'(?:\{[^}]*\})?[^.{}]+', name))


def _depends(template):
    """Does the text have any condition? Then failures may be handled in a way that only a person can judge."""
    return bool(re.search(r'<#(?:if|switch|attempt|stop)\b|\?(?:then|switch|has_content)\b|\?\?', template))


def _tells(name):
    """Is this the field that says how it went? A text about it, such as status_desc, is for people, and no program reads that."""
    path = _path(name)
    return matching.speaks_of_outcome(path) and not set(words(matching.leaf(path))) & {'message', 'text', 'description', 'reason', 'detail', 'note'}


def look(direction, template, target_format, rows=None, address='', headers=None, ask=None):
    """[{'kind', 'field'}] of one side of a template, without the ones that need to know the others. `rows`: its outline, when it is known already. `ask`: see prints_bare."""
    found = []
    whole, completed = correct_bare_references(template)
    if completed and prints_bare(ask):
        found.append({'kind': 'bare', 'field': completed[0]['before'].removeprefix('$'), 'count': len(completed)})
    try:
        rows = outline(whole, direction, target_format).rows if rows is None else rows
    except (Unreadable, etree.XMLSyntaxError, RecursionError, ValueError, IndexError):
        return found
    found += [{'kind': 'number', 'field': row.target} for row in rows if conversions.misplaced(row.format, row.target, row.source)]
    fixed = {row.target: str(literal_value(row.text)) for row in rows if row.how == 'fixed'}
    reads = {name for row in rows for name in [*(row.sources or []), row.source] if name}
    if direction == 'RESPONSE':
        says = [name for name, value in fixed.items() if matching.says_outcome(_path(name), value) and value.strip().casefold() in matching.SUCCESS_CODES]
        if says and not _depends(whole) and not any(_tells(name) for name in reads):
            found.append({'kind': 'always', 'field': min(says, key=lambda name: (name.count('.'), matching.INDICATORS.index(name.lower()) if name.lower() in matching.INDICATORS else 99))})
        return found
    for name, value in fixed.items():
        if matching.SECRETS.search(str(matching.leaf(_path(name)))) and len(value.strip()) >= 4 and value.strip().lower() not in PLACEHOLDERS:
            found.append({'kind': 'secret', 'field': name})
    for row in rows:
        one = row.rule['branches'][0] if row.rule and len(row.rule['branches']) == 1 and row.rule['else'] == '' and not row.rule.get('else_from') else {}
        asks, sends = one.get('field', ''), one.get('from')
        # “When payer is there, payer.name” is no mistake.
        if one.get('operator') == 'exists' and sends and not one.get('also') and sends != asks and not sends.startswith(asks + '.'):
            found.append({'kind': 'beside', 'field': row.target, 'asks': asks, 'like': sends})
    known = all(row.how in ('direct', 'changed', 'fixed', 'made', 'combined', 'empty') for row in rows)
    parts = {roles.role(_path(name))[0] for name in reads}
    made = any(row.how == 'made' and roles.by_name(_path(row.target))[0] == 'reference' for row in rows)
    if known and 'amount' in parts and 'reference' not in parts and not made and not re.search(r'[${]', address + str(headers or '')) and not any(roles.by_name(_path(name))[0] == 'reference' for name in fixed):
        found.append({'kind': 'reference', 'field': ''})
    return found


def broken(template, direction, source_format, target_format):
    """The line where FreeMarker stops while it reads the template, 0 when it can read it. Only a mistake in the writing counts, not a value that is missing.

    Raises httpx.HTTPError when the renderer cannot be used."""
    try:
        with quietly(50):
            ran = FreeMarkerRuntimeClient().execute(correct_bare_references(template)[0], '<a/>' if source_format == 'XML' else {}, direction, source_format=source_format, target_format=target_format)
        said = '' if ran.get('success') else str(ran.get('error') or '')
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in template_check.DOWN:
            raise
        said = exc.response.text[:4000]
    except (ValueError, TypeError):
        return 0
    if not re.search(r'(?i)syntax error|parse(?:exception| error)|unclosed|encountered\s+"|lexical error|unexpected end of file', said):
        return 0
    line = re.search(r'(?i)in line (\d+)|at line (\d+)|line (\d+)', said)
    return int(next(g for g in line.groups() if g)) if line else 1


# ------------------------------------------------------------------ names that nobody else has

def common(uses):
    """The fields that many templates of several partners use: {direction: {name: how many}}. uses: {(direction, name): (templates, partners)}."""
    found = {'REQUEST': {}, 'RESPONSE': {}}
    for (direction, name), (templates, partners) in uses.items():
        if templates >= 5 and partners >= 3:
            found[direction][name] = templates
    return found


def _one_slip(one, two):
    """Is one of these the other with a letter or two wrong? payee and payer are two words, and address1 and address2 two fields."""
    if one == two or not min(len(one), len(two)) > 3 or re.sub(r'\d', '', one) == re.sub(r'\d', '', two):
        return False
    if one.lower() == two.lower():
        return True  # Names in JSON are read with their capitals.
    if set(words(one)) != set(words(two)) and set(words(one)) <= OURS:
        return False
    if words(one) == words(two):
        return False  # account_no for accountNumber: another way of writing it, on purpose.
    blocks = SequenceMatcher(None, one.lower(), two.lower(), autojunk=False)
    slips = sum(max(b - a, d - c) for tag, a, b, c, d in blocks.get_opcodes() if tag != 'equal')
    return slips <= (1 if min(len(one), len(two)) < 8 else 2)


def like(name, known):
    """The common field that this one was probably meant to be, or ''."""
    if name in known:
        return ''
    mine = name.split('.')
    best = ''
    for other in known:
        # Most are of another object, so few names are really compared.
        if other.count('.') != len(mine) - 1 or known[other] <= known.get(best, 0):
            continue
        apart = [(a, b) for a, b in zip(mine, other.split('.')) if a != b]
        if len(apart) == 1 and _one_slip(*apart[0]):
            best = other
    return best


def typos(direction, names, known):
    """[{'kind': 'typo', 'field', 'like'}] of the fields of ours that a template uses."""
    names = [n for n in dict.fromkeys(names) if n and n[0] not in '@=' and not n.startswith(('headers.', 'header.', 'addProps.'))]
    return [{'kind': 'typo', 'field': name, 'like': other} for name in names if (other := like(name, known.get(direction) or {})) and other not in names]


# ------------------------------------------------------------------ for a person

def said(finding, known=None):
    """What was found, in a sentence, for the page of one template."""
    kind, field = finding['kind'], finding.get('field', '')
    leaf = field.split('.')[-1]
    if kind == 'always':
        return f'{leaf} always says that it worked, whatever the partner answers.'
    if kind == 'number':
        return f'{leaf} is written like a phone number: its start is taken away and another one put there. That makes it the number of somebody else.'
    if kind == 'typo':
        uses = (known or {}).get(finding['like'], 0)
        return f"It uses {field}, and nobody else does. {str(uses) + ' templates use ' if uses else 'The usual name is '}{finding['like']}."
    if kind == 'beside':
        return f"{leaf} is filled from {finding['like'].split('.')[-1]}, and only sent when {finding['asks'].split('.')[-1]} is there."
    if kind == 'bare':
        count = finding.get('count', 1)
        return f"{count} reference{' has' if count == 1 else 's have'} no braces, such as ${field}, so {'it is' if count == 1 else 'they are'} sent as that text."
    if kind == 'reference':
        return 'It sends a payment without a reference of ours. When it is sent twice, the partner cannot tell.'
    if kind == 'secret':
        return f'{leaf} stands in the template, where everyone can read it.'
    return KINDS[kind][1]


def listing(db, opco='', most=300):
    """Everything that is worth a look in the live templates, as it was found when they were last read, the most serious first."""
    from app.services import live_index, live_templates
    row = db.scalar(live_templates._model_row(db))
    typed = {}
    for item in (row.value.get('typos') or []) if row else []:
        typed.setdefault(item['key'], []).append({k: v for k, v in item.items() if k != 'key'})
    groups, templates, first, before = {kind: [] for kind in KINDS}, set(), set(), 0
    lives = {f'{live.opco}/{live.tenant}/{live.flow}'[:500]: live for live in live_index.entries(db) if not opco or live.opco == opco}
    for key, live in sorted(lives.items(), key=lambda item: item[0]):
        before += live.found is None  # Read by a version that did not look for mistakes, so nothing can be said about it.
        for finding in [*(live.found or []), *typed.get(key, [])]:
            if finding['kind'] in groups:
                (first if finding['kind'] in SERIOUS else templates).add(key)
                groups[finding['kind']].append({'opco': live.opco, 'flow': live.flow, 'tenant': live.tenant, **{k: v for k, v in finding.items() if k != 'kind'}})
    kinds = [{'kind': kind, 'title': title, 'why': why, 'serious': kind in SERIOUS, 'count': len(groups[kind]), 'items': groups[kind][:most]} for kind, (title, why) in KINDS.items() if groups[kind]]
    # first: templates with a mistake. better: those that work, and have something else that could be better.
    return {'kinds': kinds, 'templates': len(templates | first), 'first': len(first), 'better': len(templates - first), 'serious': sum(k['count'] for k in kinds if k['serious']), 'read': bool(row), 'before': before}


def used(sides):
    """The fields of ours that a template reads and writes: [(direction, name)]."""
    return [(side['direction'], name) for side in sides for name in (side['fields'].values() if side['direction'] == 'REQUEST' else side['fields']) if name[0] not in '@=']


def tally(rows):
    """{(direction, name): (templates, partners)} over [(template, its used(), partner)]."""
    templates, partners = Counter(), {}
    for _, names, partner in rows:
        for one in set(names):
            templates[one] += 1
            partners.setdefault(one, set()).add(partner)
    return {one: (count, len(partners[one])) for one, count in templates.items()}
