"""What the value of a result means: our own model that reads the words beside it.

“2 = the draw is being checked, ask again later” is no success and no failure, although neither pending nor processing stands there. Partners say that in endless
ways, so this is learned, from the sentences in training/outcome_corpus.py. The result is the small file outcome_reader.json.gz beside this one: a weight for each word
in its place. No third-party model, no service, and nothing of a partner's document is kept.
"""
import functools
import gzip
import json
import math
import re
import unicodedata
from pathlib import Path

FILE = Path(__file__).with_name('outcome_reader.json.gz')
KINDS = ('done', 'waits', 'refused', 'other')

_SMALL = set('the a an it its this that these those is are was were be been being has have had of in by for to from and or as we us our you your he his her their them they there which who some any all then than see '
             'le la les l un une des du de d est a ete au aux en et ou par pour sur dans ce cette nous vous o os as um uma do da dos das foi e no na nos nas em por para com ya wa za ni kwa na'.split())
_NOT = {'not', 'no', 'never', 'without', 'cannot', 'nothing', 'nobody', 'none', 'unable', 'non', 'pas', 'ne', 'n', 'aucune', 'aucun', 'sans', 'nao', 'sem', 'nenhum', 'nenhuma'}
_WILL = {'will', 'shall', 'must', 'still', 'yet', 'needs', 'need', 'requires', 'require', 'required', 'awaiting', 'awaits', 'waits', 'wait', 'waiting', 'pending', 'until', 'encore', 'sera', 'ainda', 'aguarda', 'aguardando', 'espera', 'attente', 'bado', 'before'}
_ENDINGS = ('ations', 'ation', 'ingly', 'ements', 'ement', 'ments', 'ment', 'ings', 'ing', 'ied', 'ies', 'ed', 'es', 'er', 'ly', 'al', 's', 'ees', 'ee', 'adas', 'ados', 'ada', 'ado', 'idas', 'idos', 'ida', 'ido', 'e', 'a', 'o')


@functools.lru_cache(maxsize=16384)
def stem(word):
    """refused, refuse and refusal are one word here. Rough, and the same for what it learned and for what it reads."""
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            word = word[:-len(ending)]
            break
    return word[:-1] if len(word) > 4 and word[-1] == word[-2] else word


def split(text):
    """The words of a text or a value: ACCEPTED_SETTLEMENT, acceptedSettlement and “accepted settlement” are the same two."""
    text = unicodedata.normalize('NFKD', str(text or ''))
    text = ''.join(c for c in text if not unicodedata.combining(c)).replace('’', "'")
    text = re.sub(r"(?i)\b(is|are|was|were|has|have|had|do|does|did|can|could|will|would)n't\b", r'\1 not', text)
    text = re.sub(r'([a-z])([A-Z])', r'\1 \2', text)
    return re.findall(r'[a-z]+', re.sub(r"(?i)\b(?:it|he|that|there)'s\b", 'is', text).lower().replace("'", ' '))


def features(said, value=''):
    found = {'bias': 1.0}

    def add(key, weight=1.0):
        found[key] = max(found.get(key, 0), weight)
    raw = split(said)
    words, denied, coming, now, last = [], 0, 0, False, ''
    for i, word in enumerate(raw):
        if word in _NOT:
            denied, last = 5, 'not'
            add('w:not')
            continue
        if word in _WILL or word == 'to' and raw[i + 1:i + 2] == ['be'] or word in ('has', 'have') and raw[i + 1:i + 2] == ['to']:
            coming = 6
            add('w:~' if word in ('to', 'has', 'have') else f'w:{stem(word)}')
            if denied:
                add('w:not_yet')
            continue
        if word in ('but', 'mais', 'mas'):
            denied = coming = 0
            continue
        if word in _SMALL:
            now = now or word == 'being'  # Being processed is not processed.
            continue
        one = stem(word)
        words.append(one)
        add(f'w:{one}')
        if denied:
            add(f'not:{one}')
            add('not:any')
            denied -= 1
        elif coming:
            add(f'will:{one}')
            add('will:any')
            coming -= 1
        elif now or word.endswith('ing') and len(word) > 5:
            add(f'doing:{one}')  # MATCHING and matched are not the same.
            add('doing:any')
        else:
            add(f'is:{one}')
        if last:
            add(f'b:{last}_{one}', .8)
        last, now = one, False
    # As it is written, with the small words: “with the bank”, “we do not know yet”.
    whole = ['^', *raw[:14], '$'] if raw else []
    for one, two in zip(whole, whole[1:]):
        add(f'r:{one}_{two}', .5)
    if words:
        add(f'f:{words[0]}', .6)
        add(f'l:{words[-1]}', .4)
        add('n:' + str(min(len(words), 5)), .4)
        if len(words) <= 3:
            add('W:' + '_'.join(words) + ('_not' if 'w:not' in found else ''))
    # A value is a word as well: QUEUED - the token follows. It counts less than what is said about it, and alone it is all there is.
    much = .8 if words else 1.0
    if str(value or '').lower() not in ('', 'true', 'false') and not re.fullmatch(r'[A-Z]{0,3}[-_]?\d*', str(value)):
        named = split(value)
        for word in named:
            if word in _NOT:
                add('w:not', much)
            elif word not in _SMALL:
                one = stem(word)
                add(f'w:{one}', much)
                add(f"{'not' if set(named) & _NOT else 'doing' if word.endswith('ing') and len(word) > 5 else 'is'}:{one}", much)
                if word.endswith('ing') and len(word) > 5:
                    add('doing:any', much)
    return found


class Reader:
    def __init__(self, data):
        self.weights = {key: [(line[i], line[i + 1]) for i in range(0, len(line), 2)] for key, line in data['weights'].items()}

    def read(self, said, value=''):
        """({kind: how likely}, is there a word that it knows)."""
        total, known = [0.0] * len(KINDS), False
        for key, much in features(said, value).items():
            line = self.weights.get(key)
            if line:
                known = known or key[:2] in ('w:', 'W:') and max(abs(weight) for _, weight in line) > .3
                for at, weight in line:
                    total[at] += weight * much
        top = max(total)
        chance = [math.exp(one - top) for one in total]
        return dict(zip(KINDS, (one / sum(chance) for one in chance))), known


@functools.lru_cache(maxsize=1)
def reader():
    with gzip.open(FILE, 'rt', encoding='utf-8') as file:
        return Reader(json.load(file))


@functools.lru_cache(maxsize=4096)
def chances(said, value=''):
    """{kind: how likely}, or {} when it has no word that it knows."""
    chance, known = reader().read(said, value)
    return chance if known else {}


@functools.lru_cache(maxsize=4096)
def meaning(said, value=''):
    """(done, waits, refused, other or '', how sure). '' when it has no word that it knows."""
    chance, known = reader().read(said, value)
    best = max(chance, key=chance.get)
    return (best, chance[best]) if known else ('', 0.0)
