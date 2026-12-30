"""The rule for our status, from what the values of the partner's fields mean.

value_meanings finds what the document says about the values of a field and outcome_reader reads whether that is a success, a failure or neither. Here the field that
tells how it went is chosen among them, and its values become the branches of a condition: SUCCESS, PENDING, and everything else is a failure.
"""
import re
from dataclasses import dataclass, field

from app.transformations import value_meanings as values_
from app.transformations.outcome_reader import split

KNOWN = {'done': {'y', 'yes', 'ok', 'okay', 'true', 'oui', 'sim', 's', 'o', 'success', 'successful', 'completed', 'ndiyo'}, 'waits': {'pending', 'requested', 'submitted', 'initiated', 'queued', 'processing', 'in_progress'},
         'refused': {'failed', 'rejected', 'declined', 'n', 'no', 'nok', 'ko', 'false', 'non', 'nao', 'não', 'fail', 'hapana'}}
# These say something about the call or the thing, and nothing about how the payment went.
_CALL = re.compile(r'(?i)\b(?:says? nothing about|only (?:says|tells|means) that|received the (?:message|request)|reached us|syntax|http|transport)\b')
_STATE = {'status', 'state', 'phase', 'stage', 'step', 'etape', 'etat', 'statut', 'estado', 'situacao', 'standing', 'disposition', 'progress', 'outcome'}


@dataclass
class Sense:
    """What the values of one field mean."""
    name: str
    values: list                                  # [{value | from, to | starts, means}]
    kinds: list                                   # [done, waits, refused, other or ''], one for each
    sure: float = 0.0                             # Of the least sure one that is used.
    said: str = ''                                # The words of the document.
    left: list = field(default_factory=list)      # The values that nobody can read.
    live: int = 0                                 # How many partners that are live say it, when the document does not.
    accepted: bool = False                        # Nothing is paid yet, whatever it answers: “done” is then a payment that was taken on.

    def of(self, kind):
        return [one for one, what in zip(self.values, self.kinds) if what == kind]

    @property
    def state(self):
        return bool(self.of('waits')) or bool(set(split(self.name.split('.')[-1])) & _STATE)


_MADE = {'created', 'opened', 'registered', 'new', 'exists', 'joined', 'enrolled', 'onboarded', 'existing', 'cree', 'criado', 'criada', 'ouvert', 'aberta'}


def sensed(name, values, shown, makes=False, taught=None):
    """The Sense of a field with these values, or None when they do not say how something went. shown: the value of the example, '' when nobody wrote it.
    makes: the API opens an account, so that CREATED and EXISTS are what was asked for.
    taught: what live templates know, as template_outcomes.Taught has it."""
    if len(values) < 2 and not (values and isinstance(shown, bool)):
        return None
    kinds, sure = [], []
    for one, kind, how in values_.together(values, shown):
        word = str(one.get('value') or '').strip().lower()
        plain = next((kind_ for kind_, words in KNOWN.items() if word in words), '')
        if plain and (how < values_.MAYBE or not one['means']):
            kind, how = plain, .9
        if how < values_.MAYBE and taught and word:
            kind, how = taught.word(word) if taught.word(word)[0] else (kind, how)
        if makes and set(split(word) or split(one['means'])) & _MADE and 'not' not in split(one['means']):
            kind, how = 'done', .9
        kinds.append(kind if how >= (values_.MAYBE if kind == 'done' else .45) else '')
        sure.append(how)
    if isinstance(shown, bool) and len(values) == 1:
        # “true when we refuse the premium”: the other one is what remains.
        turned = {'done': 'refused', 'refused': 'done', 'waits': 'done'}.get(kinds[0])
        if not turned:
            return None
        values, kinds, sure = [*values, {'value': 'false' if values[0].get('value') == 'true' else 'true', 'means': ''}], [*kinds, turned], [*sure, sure[0]]
    told = {kind for kind in kinds if kind and kind != 'other'}
    # The example of a document is nearly always one that worked. When its words are unknown and the others are failures, it is the good one.
    mine = [i for i, one in enumerate(values) if shown not in ('', None) and values_.holds(one, shown)]
    # A first answer of PENDING is no such word: nothing has been paid yet.
    word = str(shown).strip().lower()
    if mine and kinds[mine[0]] == '' and word in KNOWN['waits'] | KNOWN['refused']:
        kinds[mine[0]], sure[mine[0]] = 'waits' if word in KNOWN['waits'] else 'refused', .9
        told.add(kinds[mine[0]])
    if told & {'refused', 'waits'} and mine and kinds[mine[0]] == '':
        kinds[mine[0]], sure[mine[0]] = 'done', .7
        told.add('done')
    if 'done' not in told or not told & {'refused', 'waits'}:
        return None
    other = sum(kind in ('other', '') for kind in kinds)
    if other * 2 > len(kinds) or mine and kinds[mine[0]] == 'refused' and len(mine) == 1:
        return None
    used = [how for how, kind in zip(sure, kinds) if kind in ('done', 'waits', 'refused')]
    text = ', '.join(shown_as(one) + (f' = {one["means"]}' if one['means'] else '') for one in values)
    return Sense(name, values, kinds, min(used), text, [shown_as(one) for one, kind in zip(values, kinds) if kind in ('', 'other')])


def taken_on(name, values, shown):
    """The Sense of an answer that only says that a payment was taken on: 00 = queued, 25 = the bank is not known. None when a value means that it was paid, or when that is not sure.

    A state in a word, such as PENDING, says it itself and is read elsewhere. This is for a code that looks like a success."""
    if shown in ('', None) or str(shown).strip().lower() in KNOWN['waits'] | KNOWN['refused'] or len(values) < 2:
        return None
    judged = values_.judged(values)
    kinds = [kind if how >= values_.SURE - .1 else '' for _, kind, how in judged]
    mine = [kind for one, kind in zip(values, kinds) if values_.holds(one, shown)]
    if mine != ['waits'] or 'done' in kinds or '' in kinds or 'refused' not in kinds:
        return None
    text = ', '.join(shown_as(one) + (f' = {one["means"]}' if one['means'] else '') for one in values)
    return Sense(name, values, ['done' if kind == 'waits' else kind for kind in kinds], min(how for *_, how in judged), text, accepted=True)


def from_live(name, values, partners):
    """The Sense of a field that no document explains, from the templates of partners that are live."""
    kinds = [one['kind'] for one in values]
    if 'done' not in kinds:
        return None
    text = ', '.join(f'{one["value"]} = {dict(done="worked", waits="still going on", refused="failed")[one["kind"]]}' for one in values)
    return Sense(name, values, kinds, .95 if partners > 2 else .7, text, [], partners)


def shown_as(one):
    if 'value' in one:
        return str(one['value'])
    if 'starts' in one:
        return f'{one["starts"]}…'
    return f'{one["from"]} to {one["to"]}' if 'to' in one else f'{one["from"]} and above'


def branches(sense, kind, then):
    """The branches of a condition for the values of one kind."""
    some, found = sense.of(kind), []
    plain = list(dict.fromkeys(str(one['value']) for one in some if 'value' in one))
    if plain:
        found.append({'field': sense.name, 'operator': 'in', 'value': plain[:50], 'then': then} if len(plain) > 1 else {'field': sense.name, 'operator': 'eq', 'value': plain[0], 'then': then})
    for one in some:
        if 'starts' in one:
            found.append({'field': sense.name, 'operator': 'starts', 'value': one['starts'], 'then': then})
        elif 'from' in one:
            also = {'also': [{'field': sense.name, 'operator': 'lte', 'value': one['to']}]} if 'to' in one else {}
            found.append({'field': sense.name, 'operator': 'gte', 'value': one['from'], **also, 'then': then})
    return found


def flags(senses, best_one):
    """The other yes-or-no fields that say something about the same payment: “rejected” beside “stillChecking”. Together they decide."""
    yes_no = lambda one: {str(value.get('value')) for value in one.values} == {'true', 'false'}
    return [one for one in senses if one is not best_one and yes_no(one)] if yes_no(best_one) else []


def rule(sense, target, good, waits, bad, others=()):
    """The condition for a field of ours: good, waits and bad are our words. waits is None for one that only knows good and bad."""
    made = branches(sense, 'done', good) + (branches(sense, 'waits', waits) if waits is not None else [])
    if others:
        # Good is what every flag calls good. Refused comes before “still going on”.
        no = [(one, value) for one in [sense, *others] for value in one.of('refused')]
        open_ = [(one, value) for one in [sense, *others] for value in one.of('waits')]
        test = lambda one, value: {'field': one.name, 'operator': 'eq', 'value': str(value['value'])}
        first, *more = [test(one, one.of('done')[0]) for one in [sense, *others]]
        made = [{**first, 'also': more, 'then': good}] + [{**test(one, value), 'then': bad} for one, value in no] + ([{**test(one, value), 'then': waits} for one, value in open_] if waits is not None else [])
    return {'target': target, 'branches': made[:10], 'else': bad}


def is_plain(sense):
    """Nobody has to look at it: every value was read without a doubt."""
    return sense.sure >= values_.SURE - .1 and not sense.left


def why(sense, told=None):
    """What a person reads about the rule: the words of the document, and what could not be read."""
    called = re.sub(r'\{[^}]*\}', '', sense.name).split('.')[-1]
    if sense.live:
        return f'The document does not say it. {sense.live} partner{"" if sense.live == 1 else "s"} in Sculpt with the same field and value: {sense.said[:240]}' + ('' if is_plain(sense) else '. Is it the same here?')
    quoted = f'The document says about {called}: {sense.said[:260]}' + ('…' if len(sense.said) > 260 else '')
    read = lambda kind: ', '.join(shown_as(one) for one in sense.of(kind)[:6])
    doubt = f'. {", ".join(sense.left[:6])} could not be read, and count{"s" if len(sense.left) == 1 else ""} as a failure' if sense.left else ''
    if not doubt and not is_plain(sense):
        doubt = f'. Read as: {read("done")} worked' + (f', {read("waits")} is still going on' if sense.of('waits') else '') + (f', {read("refused")} failed' if sense.of('refused') else '') + '. Is that right?'
    return quoted + doubt


def best(senses, preset, texts, bad):
    """The sense that says how it went. texts: {field: its description}; bad: {field: value} of the failed example."""
    pays = preset == 'ProcessTxn'

    def rank(sense):
        about = texts.get(sense.name) or ''
        differs = sense.name in bad and any(values_.holds(one, bad[sense.name]) for one in sense.of('refused'))
        same = sense.name in bad and any(values_.holds(one, bad[sense.name]) for one in sense.of('done'))
        # For a payment, the field that also knows “still going on” says more than the code of the call.
        return (not same, not _CALL.search(about), differs or not bad, bool(sense.of('waits')) == pays, len(set(sense.kinds) - {'', 'other'}), sense.sure)
    ranked = sorted(senses, key=rank, reverse=True)
    if not ranked or sense_same(ranked[0], bad) or _CALL.search(texts.get(ranked[0].name) or ''):
        return None
    return ranked[0]


def sense_same(sense, bad):
    return sense.name in bad and any(values_.holds(one, bad[sense.name]) for one in sense.of('done'))
