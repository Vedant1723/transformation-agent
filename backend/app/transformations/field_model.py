"""The agent's own field-matching model, trained on the organisation's live templates and on approved mappings.

A logistic regression over word pairs (“acct” with “account”) and name similarity.
It starts from what the live templates taught, when they were read, and is rebuilt from
the approvals in the database on top of that. So every instance is up to date as soon as
a mapping is approved, replaced approvals stop counting, and there are no weight files,
GPU jobs or third-party services. It ranks fields; it does not write templates.
"""
import hashlib
import math
import random
import re
from difflib import SequenceMatcher

from app.transformations import meaning

# Raise it when features() changes: a saved model knows only the features it was trained with.
FEATURES = 2
EPOCHS, RATE, DECAY = 14, .35, .0004
MIN_PROBABILITY, MIN_MARGIN = .62, .3


def words(part):
    """The words of a name in one language. A number in a name, as in line2, says nothing; an ISO field is only a number."""
    found = meaning.words(part)
    return [w for w in found if not w.isdigit()] or list(found)


# Words that come with any field of a payment, and so do not change which one it is.
LOOSE = {'transaction', 'payment', 'request', 'customer', 'payer', 'number', 'value', 'data', 'info', 'detail', 'field', 'text'}


def split(path):
    """Business names only: no namespaces, list positions or document plumbing."""
    if isinstance(path, str):
        path = re.sub(r'\{[^}]*\}', '', path).split('.')
    parts = [str(p) for p in path if not isinstance(p, int) and str(p) not in ('*', '0')]
    return parts or [str(path[-1])]


def features(target, source):
    target, source = split(target), split(source)
    left, right = words(target[-1]), words(source[-1])
    result = {'bias': 1.0}
    for a in left:
        for b in right:
            result[f'w:{a}|{b}'] = 1.2
    whole = ''.join(left), ''.join(right)
    result['n:' + '|'.join(whole)] = .4
    for a in (words(target[-2]) if len(target) > 1 else []):
        for b in (words(source[-2]) if len(source) > 1 else ['-']) + right:
            result[f'p:{a}|{b}'] = .5
    similar = SequenceMatcher(None, *whole).ratio()
    result['same'] = 1.0 if whole[0] == whole[1] else 0.0
    result['similar'] = similar
    result[f'near:{int(similar * 5)}'] = 1.0
    shared = set(left) & set(right)
    result['shared'] = len(shared) / max(len(set(left) | set(right)), 1)
    return result


class FieldModel:
    def __init__(self, weights=None, examples=0, mappings=0, version='', indicators=()):
        self.weights, self.examples, self.mappings, self.version = weights or {}, examples, mappings, version
        # Names of the fields that live templates ask whether a payment worked, the most used first.
        self.indicators = list(indicators or ())

    def score(self, target, source):
        total = sum(self.weights.get(k, 0.0) * v for k, v in features(target, source).items())
        return 1 / (1 + math.exp(-max(min(total, 30), -30)))

    def best(self, target, candidates):
        """Return (name, probability), or None unless approvals clearly support one field."""
        if not self.weights or not candidates:
            return None
        ranked = sorted(((self.score(target, path), name) for name, path in candidates.items()), reverse=True)
        probability, name = ranked[0]
        if probability < MIN_PROBABILITY or (len(ranked) > 1 and probability - ranked[1][0] < MIN_MARGIN):
            return None
        # Similar spelling alone is the rule-based matcher's job; require learned evidence.
        learned = sum(self.weights.get(k, 0.0) * v for k, v in features(target, candidates[name]).items() if k[:2] in ('w:', 'n:', 'p:'))
        return (name, probability) if learned > .5 and self.knows(target, candidates[name]) else None

    def seen(self, target, source):
        """Was exactly this name mapped from this field before, in whatever way it is written?"""
        return self.weights.get('n:' + ''.join(words(split(target)[-1])) + '|' + ''.join(words(split(source)[-1])), 0.0) > .3

    def knows(self, target, source):
        """Was every word that matters seen with this field? feeAmount is no amount just because amount is, so a word nobody taught stops a guess."""
        left, right = words(split(target)[-1]), words(split(source)[-1])
        if self.seen(target, source):
            return True
        taught = lambda a, b: self.weights.get(f'w:{a}|{b}', 0.0) > .1
        matter = lambda found: [w for w in found if w not in LOOSE] or found
        # The same the other way round: a receipt number is no account number, although account numbers are often called number.
        return all(a in right or any(taught(a, b) for b in right) for a in matter(left)) and all(b in left or any(taught(a, b) for a in left) for b in matter(right))


def examples_from(patterns):
    """Newest approval per payload shape; a replaced approval must not keep teaching."""
    latest = {}
    for pattern in patterns:
        latest[pattern['key']] = pattern
    rows = []
    for pattern in latest.values():
        pairs = [(t, s) for t, s in pattern['mappings'].items() if s and s[0] not in '@=']
        sources = list(dict.fromkeys([re.sub(r'\.\*', '.0', s) for s in pattern.get('sources') or [] if not s.startswith('header.')]
                                     + [s for _, s in pairs]))
        if pairs:
            rows.append((pairs, sources))
    return rows


def train(rows, version='', start=None, most_wrong=12):
    """Learn from (mappings, input fields) rows, with an optional weight. `start`: a model to go on from.

    The same two names meet in many templates. They are learned from once, with how often they belong together. That takes
    seconds for thousands of templates, and a name that only one partner uses counts as much as one that all of them use.
    """
    weights, met, chooser, known = dict(start.weights) if start else {}, {}, random.Random(23), {}

    def name(path):
        # features() looks at no more than this.
        if path not in known:
            known[path] = tuple(split(path)[-2:])
        return known[path]
    for mapped, sources, *weight in rows:
        weight = weight[0] if weight else 1.0
        named = [name(s) for s in sources]
        for target, source in mapped:
            target, source = name(target), name(source)
            wrong = [s for s in named if s != source]
            wrong = chooser.sample(wrong, most_wrong) if len(wrong) > most_wrong else wrong
            met.setdefault((target, source), [0.0, 0.0])[0] += max(len(wrong) / 2, 1.0) * weight
            for s in wrong:
                met.setdefault((target, s), [0.0, 0.0])[1] += weight
    at = {key: i for i, key in enumerate(weights)}
    # What a person approved has to win over what the live templates taught, so it counts for more.
    pairs = [([(at.setdefault(key, len(at)), value) for key, value in features(*names).items()], yes / (yes + no), min(max(yes, no), 4) if start else 1.0)
             for names, (yes, no) in met.items()]
    values = [*weights.values(), *[0.0] * (len(at) - len(weights))]
    for epoch in range(EPOCHS):
        chooser.shuffle(pairs)
        rate = RATE / (1 + epoch * .25)
        keep = 1 - rate * DECAY
        for has, answer, importance in pairs:
            total = 0.0
            for i, value in has:
                total += values[i] * value
            step = rate * importance * (answer - 1 / (1 + math.exp(-max(min(total, 30), -30))))
            for i, value in has:
                values[i] = values[i] * keep + step * value
    weights = dict(zip(at, values))
    return FieldModel(weights, len(rows), sum(len(row[0]) for row in rows), version, start.indicators if start else ())


def path_of(name):
    return tuple(int(p) if p.isdigit() else p for p in re.sub(r'\{[^}]*\}', '', name).split('.'))


def check(model, rows):
    """How often generation picks the right field, with this model and without it. Only names are compared: no sample values are kept."""
    from app.transformations import matching
    from app.transformations.structure import opposite
    nothing = matching.Samples({})
    tested = correct = baseline = 0
    for mapped, sources, *_ in rows:
        pool = {s: (path_of(s), '') for s in sources}
        for target, source in mapped:
            path = path_of(target)
            fits = {name: found for name, found in pool.items() if not opposite(path, found[0])}
            direction = 'REQUEST' if any(s.startswith(('payer.', 'txn.', 'orderDetails.', 'customerParameters.', 'headers.', 'addProps.')) for s in sources) else 'RESPONSE'
            tested += 1
            baseline += matching.find(path, '', fits, nothing, None, direction)[0] == source
            correct += matching.find(path, '', fits, nothing, model, direction)[0] == source
    return {'tested': tested, 'correct': correct, 'correct_by_name_only': baseline}


def evaluate(rows, start=None):
    """Hold out every fifth approval, learn from the others, and check on what was held out."""
    if len(rows) < 5:
        return None
    held = rows[::5]
    return {**check(train([row for i, row in enumerate(rows) if i % 5], start=start), held), 'held_out_approvals': len(held)}


def version_of(rows):
    return hashlib.sha256(repr(rows).encode()).hexdigest()[:12]
