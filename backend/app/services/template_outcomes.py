"""How the live response templates decide whether something worked: which field of the partner they ask, and what each of its values gives.

A template can say that in any way: <#if>, <#switch>, a list with seq_contains, a flag that was assigned before. So nothing is read out of its text but the values it
compares with. Our own FreeMarker runs the template with each of them, and what comes out says what the value means. That is what
an engineer of this organisation decided for a real partner, so it teaches more than any sentence.

Only codes and single words are kept, such as 00, TS or IN_PROGRESS, with the name of their field.
"""
import json
import re
from collections import Counter

from app.freemarker.explain import Story, _core
from app.freemarker.parse import Mistake, read as parsed, walk
from app.transformations import outcome_reader
from app.transformations.payload_generator import generate_payload
from app.transformations.template_corrections import correct_bare_references
from app.transformations.workbench import leaves, path_name

CODE = re.compile(r'-?\d{1,5}|[A-Za-z]{1,5}[-_.]?\d{1,5}|[A-Za-z][A-Za-z_-]{0,29}(?: [A-Za-z_-]{1,20}){0,2}')
MOST_FIELDS, MOST_VALUES, MOST_RUNS = 5, 12, 30
NONE_OF_THEM = 'ZZ9'
# Words that our own status, code and message have.
OURS = {'ts': 'done', 'tf': 'refused', 'tip': 'waits', 'ta': 'waits', '200': 'done', '202': 'waits', '400': 'refused', '500': 'refused', '00': 'done', '000': 'done', 'true': 'done', 'false': 'refused', '0': 'done', '1': 'refused', 'processed': 'done', 'rejected': 'refused', 'queued': 'waits'}


def word(value):
    """What a value of our own answer says: done, waits, refused or ''."""
    text = str(value or '').strip()
    if text.lower() in OURS:
        return OURS[text.lower()]
    if not text or len(text) > 60 or not re.search(r'[A-Za-z]{2}', text):
        return ''
    kind, sure = outcome_reader.meaning('', text) if re.fullmatch(r'[\w-]+', text) else outcome_reader.meaning(text)
    return kind if sure >= .7 and kind != 'other' else ''


def compared(story):
    """{field of the input: the values that the template compares it with}, in the order of the template."""
    found, constants = {}, story.constants

    def values(node):
        node = _core(node) if node.kind == 'brackets' else node
        if node.kind == 'name' and node.name in constants:
            node = constants[node.name]
        if node.kind == 'value' and node.value is not None:
            return [node.value]
        return [one.value for one in node.items if one.kind == 'value'] if node.kind == 'list' else []

    def add(node, some):
        name = story.called(_core(node))
        name = next((one for one in story.given() if one == name or one.endswith('.' + str(name))), None) if name else None
        for value in some:
            text = str(value).lower() if isinstance(value, bool) else str(value)
            if name and CODE.fullmatch(text) and len(found.setdefault(name, [])) < MOST_VALUES and text not in found[name]:
                found[name].append(text)
    for node in walk(story.tree.root):
        if node.kind == 'compare' or node.kind == 'pair' and node.op in ('==', '!=', '='):
            for one, other in ((node.a, node.b), (node.b, node.a)):
                if values(other) and not values(one):
                    add(one, values(other))
        elif node.kind == 'call' and node.a.kind == 'builtin' and node.a.name == 'seq_contains' and node.args:
            add(node.args[0], values(node.a.a))
        elif node.kind == 'call' and node.a.kind == 'builtin' and node.a.name in ('contains', 'equals', 'equalsIgnoreCase', 'starts_with') and node.args:
            add(node.a.a, values(node.args[0]))
        elif node.kind == 'switch':
            add(node.a, [value for case in node.cases for code in (case[1] if isinstance(case[1], (list, tuple)) else [case[1]]) if code is not None and hasattr(code, 'kind') for value in values(code)])
    # <#if body.posted>: a yes or no is compared with nothing.
    if story.source_format == 'JSON':
        asked = {story.called(node) for node in walk(story.tree.root) if node.kind in ('dot', 'key')}
        for path, value in leaves(json.loads(story.source)):
            name = path_name(path)
            if isinstance(value, bool) and (name in asked or any(str(name).endswith(f'.{one}') for one in asked if one)):
                found[name] = ['true', 'false']
    return {name: some for name, some in found.items() if some}


def _asked_as_flags(node):
    """The fields that a condition takes as a yes or no, each as its names from the outside in."""
    if node.kind in ('brackets', 'not', 'or'):
        return _asked_as_flags(node.a)
    if node.kind == 'pair' and node.op in ('&&', '||', '&', '|'):
        return _asked_as_flags(node.a) + _asked_as_flags(node.b)
    if node.kind == 'call' and node.a.kind == 'builtin' and node.a.name == 'then':
        return _asked_as_flags(node.a.a)
    names = []
    while node.kind == 'dot':
        names.insert(0, node.name)
        node = node.a
    return [names] if names and node.kind == 'name' else []


def _with_flags(payload, tree):
    """The payload that was made for a template, with a yes where the template asks for a yes or no."""
    for node in walk(tree):
        for code in [one for one, _ in node.branches if one is not None] if node.kind == 'if' else [node] if node.kind == 'call' and node.a.kind == 'builtin' and node.a.name == 'then' else []:
            for names in _asked_as_flags(code):
                inside = payload
                for name in names[:-1]:
                    inside = inside.get(name) if isinstance(inside, dict) else None
                if isinstance(inside, dict) and isinstance(inside.get(names[-1]), str):
                    inside[names[-1]] = True
    return payload


def read(template, source_format, target_format, sample=''):
    """{our field: {'field': the partner's, 'values': {value: done, waits or refused}, 'other': what any other value gives}} of a response template. {} when it shows nothing."""
    source = sample
    if not source:
        try:
            made = generate_payload(template, source_format, 'RESPONSE')['input_payload']
        except (ValueError, KeyError, TypeError):
            return {}
        if isinstance(made, dict) and source_format == 'JSON':
            try:
                made = _with_flags(made, parsed(correct_bare_references(template)[0]).root)
            except Mistake:
                return {}
        source = made if isinstance(made, str) else json.dumps(made)
    story = Story(correct_bare_references(template)[0], source, 'RESPONSE', source_format, target_format)
    if story.mistake or not story.result or not story.result.fine:
        return {}
    asked, runs, found = compared(story), 0, {}
    for name in list(asked)[:MOST_FIELDS]:
        gave = {}
        for value in [*asked[name], NONE_OF_THEM]:
            if runs >= MOST_RUNS:
                break
            runs += 1
            try:
                other = story.with_(name, value == 'true' if asked[name] == ['true', 'false'] and value != NONE_OF_THEM else value)
            except (ValueError, RecursionError, KeyError, TypeError):
                other = None
            if other is not None and other.result and other.result.fine:
                gave[value] = other.fields
        for target in {field for fields in gave.values() for field in fields}:
            kinds = {value: word(fields.get(target)) for value, fields in gave.items()}
            told = {kind for kind in kinds.values() if kind}
            if len(told) > 1 and 'done' in told and len({str(fields.get(target)) for fields in gave.values()}) > 1 and all(str(fields.get(target)).lower() != value.lower() for value, fields in gave.items() if value != NONE_OF_THEM):
                known = {value: kind for value, kind in kinds.items() if kind and value != NONE_OF_THEM}
                if known and (target not in found or len(known) > len(found[target]['values'])):
                    found[target] = {'field': name, 'values': known, 'other': kinds.get(NONE_OF_THEM, '')}
    # “st” is false for a payment that is still going on as well. Where another field of ours knows three ways, such as processingStatus, that one says what a value means.
    ways = lambda one: len({*one['values'].values(), one['other']} - {''})
    return {target: one for target, one in found.items() if not any(other['field'] == one['field'] and ways(other) > ways(one) for other in found.values())}


# ------------------------------------------------------------------ all of them together

def _leaf(name):
    parts = [part for part in re.sub(r'\{[^}]*\}', '', str(name)).split('.') if not part.isdigit()]
    return parts[-1].lstrip('@').lower() if parts else ''


def together(groups):
    """What most partners' templates agree on: {'codes': {field: {value: [kind, partners]}}, 'words': {word: [kind, partners]}}. groups: [(partner, outcomes of one template)]."""
    codes, words_ = {}, {}
    for partner, outcomes in groups:
        # Our status, code and message ask the same thing. One of them is enough.
        for (name, some) in {(one['field'], tuple(sorted(one['values'].items()))) for one in outcomes.values()}:
            for value, kind in some:
                codes.setdefault((_leaf(name), value), {}).setdefault(kind, set()).add(partner)
                if re.search(r'[A-Za-z]{2}', value):
                    words_.setdefault(value.lower(), {}).setdefault(kind, set()).add(partner)

    def agreed(kinds):
        kind, who = max(kinds.items(), key=lambda one: len(one[1]))
        return [kind, len(who)] if len(who) >= .8 * len(set().union(*kinds.values())) else None
    known = {}
    for (name, value), kinds in codes.items():
        if best := agreed(kinds):
            known.setdefault(name, {})[value] = best
    plain = {value: best for value, kinds in words_.items() if (best := agreed(kinds))}
    top = lambda some, most: dict(Counter({key: (sum(n for _, n in one.values()) if isinstance(one, dict) else one[1]) for key, one in some.items()}).most_common(most))
    return {'codes': {name: known[name] for name in top(known, 400)}, 'words': {name: plain[name] for name in top(plain, 1500)}}


class Taught:
    """What the live templates know about the values of results. Empty when nothing was learned yet."""

    def __init__(self, value=None):
        self.codes, self.words = (value or {}).get('codes') or {}, (value or {}).get('words') or {}

    def __bool__(self):
        return bool(self.codes)

    def word(self, value):
        """(kind, how sure) of a word such as TIP, or ('', 0)."""
        kind, partners = self.words.get(str(value).lower(), ('', 0))
        return (kind, .95 if partners > 1 else .8) if kind else ('', 0.0)

    def values(self, name, shown):
        """(the values that live templates know for a field of this name, how many partners) when the value of the example is one that means success there. Else ([], 0)."""
        some = self.codes.get(_leaf(name)) or {}
        kind, partners = some.get(str(shown).lower() if isinstance(shown, bool) else str(shown), ('', 0))
        if kind != 'done':
            return [], 0
        like = lambda value: bool(re.fullmatch(r'-?\d+', value)) == bool(re.fullmatch(r'-?\d+', str(shown)))
        return [{'value': value, 'means': '', 'kind': what} for value, (what, _) in some.items() if like(value)], partners
