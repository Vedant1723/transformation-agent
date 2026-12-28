"""What a partner's document says about a field: our own model that reads its description, its name and its example together.

“Phone number of the player. It is his account number” is a phone number, whatever the field is called, and “Who the payment is for” is the account.
A name says the same in one word; a description says it in endless ways. So this is learned, from the sentences in training/field_corpus.py, and the
result is the small file field_reader.json.gz beside this one: a weight for each word in its place. No third-party model, no service, and nothing of a
partner's document is kept. read() gives what the field is and how sure that is, and why() the words that decided.
"""
import functools
import gzip
import json
import math
import re
import unicodedata
from pathlib import Path

from app.transformations.meaning import CURRENCIES, LITTLE, SAME, kind_of, words

FILE = Path(__file__).with_name('field_reader.json.gz')
# Words that end the thing itself and start what is said about it: "number | of the meter", "phone | that paid".
JOINS = set('of for that which who whom whose when where to in at on from by with without within used as is are was were be if once after before until under per about into through during between via while so then than because and or '
            'du de des pour qui que dont a au aux en dans par chez avec sans sur lors ou et est sont do da dos das para em com sem por no na nos nas ao e se quando'.split())
DROPPED = LITTLE | set('a an it its this these those there here has have had been being will would shall should must can could may might do does did not un une uma um o os as il elle ce cette ces son sa ses leur le la les l y'.split())
SIDES = {'request': 0, 'response': 1}
# A pair of words that is one thing.
PAIRS = {('mobile', 'money'): 'wallet', ('airtel', 'money'): 'airtel', ('smart', 'card'): 'smartcard', ('user', 'name'): 'username', ('e', 'mail'): 'email', ('top', 'up'): 'topup', ('topped', 'up'): 'topup', ('log', 'in'): 'login', ('call', 'back'): 'callback', ('pay', 'bill'): 'paybill',
         ('data', 'bundle'): 'bundle', ('meio', 'pagamento'): 'method', ('mot', 'passe'): 'password', ('palavra', 'passe'): 'password', ('carteira', 'movel'): 'wallet', ('id', 'card'): 'identity'}
FIRST = re.compile(r'\.\s|[;\n]|\.$|:\s|\s[-–—]\s|,\s(?=(?:e\.?g|for example|such as|max|up to|as |without|with|in |\d|yyyy|dd))|\s?\(|\s(?=e\.g\.?|i\.e\.?|for example|par exemple|por exemplo|ex\.)')


def _plain(text):
    text = unicodedata.normalize('NFKD', text)
    return ''.join(c for c in text if not unicodedata.combining(c))


@functools.lru_cache(maxsize=32768)
def _one(raw):
    """A word of a sentence as the vocabulary has it: Montants is amount, and customers is customer."""
    word = raw.lower()
    if word in SAME:
        return SAME[word]
    if len(word) > 3 and word.endswith('s') and not word.endswith('ss'):
        short = word[:-3] + 'y' if word.endswith('ies') else word[:-2] if word.endswith(('sses', 'xes', 'ches', 'shes')) else word[:-1]
        return SAME.get(short, short)
    return word


def tokens(text, known=None):
    """The words of a sentence in one language. A name that the vocabulary does not have, such as the one of the partner, is BRAND."""
    raw = re.findall(r"[A-Za-z]+(?:'(?=[a-z]{1,2}\b)[a-z]+)?|\d+", re.sub(r'([a-z])([A-Z])', r'\1 \2', _plain(text)))
    found = []
    for one in raw:
        one = re.sub(r"'s$|'$", '', one)
        word = re.sub(r"^[dlnscjm]'", '', one.lower()) if re.match(r"[dlnscjm]'", one.lower()) else one.lower()
        if word.isdigit():
            found.append('#' if len(word) > 2 else word)
            continue
        said = _one(word)
        if known is not None and said not in known and len(one) > 3 and one.upper() == one:
            # “MSGID of the transfer”: the name of a field in a sentence is read like any name.
            named = words(one)
            if len(named) > 1 and all(part in known for part in named):
                found += named
                continue
        if known is not None and said not in known and one[:1].isupper() and word not in JOINS:
            said = 'BRAND'
        if found and (found[-1], word) in PAIRS:
            found[-1] = PAIRS[found[-1], word]
        elif not (said == 'BRAND' and found and found[-1] == 'BRAND'):
            found.append(said)
    return found


def _phrases(text, known=None):
    """(the thing itself, what is said about it, the rest of the first sentence, the other sentences), each as words."""
    text = re.sub(r'\s+', ' ', str(text or '')).strip()
    text = re.sub(r'(?i)^(?:(?:mandatory|required|optional|conditional|string|integer|number|yes|no|m|o)\s*[.:,;-]\s*)+', '', text)
    text = re.sub(r"(?i)^(?:this (?:field |parameter |value )?(?:is|contains|holds|represents|indicates|specifies|denotes)|(?:it )?(?:contains|holds|specifies|represents|denotes|carries|provides?|enter|pass|send|must (?:be|contain)|should be|to be|used as|the value of)|(?:c'est|contient|indique|cont[ée]m|indica))\s+(?=the |a |an |your |our |la |le |l'|o |a |unique )", '', text)
    parts = FIRST.split(text, 1)
    first, rest = parts[0], text[len(parts[0]):]
    if not re.search(r'[A-Za-zÀ-ÿ]', first):
        first, rest = text, ''
    said = tokens(first, known)
    at = next((i for i, w in enumerate(said) if i and w in JOINS), len(said))
    head, after = said[:at], said[at + 1:]
    end = next((i for i, w in enumerate(after) if w in JOINS and any(x not in DROPPED | JOINS for x in after[:i])), len(after))
    keep = lambda some: [w for w in some if w not in DROPPED]
    return keep(head), (said[at] if at < len(said) else ''), keep(after[:end]), keep(after[end:]), keep(tokens(rest[:240], known))


def look(value, path=()):
    """What kind of thing an example is, a little finer than kind_of: a word in capitals, a small number, one with decimals."""
    if value in (None, ''):
        return ''
    text = str(value).strip()
    kind = kind_of(value, path)
    if kind in ('number', 'digits'):
        return 'small number' if len(text) < 3 else 'decimals' if '.' in text else 'long number' if len(text) > 9 else 'number'
    if kind == 'text':
        return 'word' if ' ' not in text and text.upper() == text else 'one word' if ' ' not in text else 'sentence'
    return kind


def features(path, text='', value='', kind='', side='request', known=None):
    """{feature: weight} of a field. path: its name with what is around it; text: its description; kind: its type."""
    found = {'bias': 1.0}

    def add(key, weight=1.0):
        found[key] = max(found.get(key, 0), weight)
    parts = [str(p) for p in path if not isinstance(p, int) and not str(p).isdigit()]
    name, around = (words(parts[-1]) if parts else ()), (words(parts[-2]) if len(parts) > 1 else ())
    text = str(text or '').strip()
    says = bool(text) and _plain(text).lower().replace(' ', '') != ''.join(parts[-1:]).lower().replace('_', '')
    # A name counts less where there is a sentence that says what it is.
    mine = .55 if says else 1.0
    for word in name:
        add(f'n:{word}', mine)
    if name:
        add('N:' + '_'.join(name), mine)
        add(f'{side}|N:' + '_'.join(name), mine)
    for word in around:
        add(f'p:{word}', .5)
    if says:
        head, join, whose, rest, others = _phrases(text, known)
        # What the vocabulary does not have counts as that: “name of the thoroughfare” is the name of something, and hardly of a customer.
        strange = lambda some: [word if known is None or word in known else '?' for word in some]
        head, whose, rest, others = strange(head), strange(whose), strange(rest), [word for word in strange(others) if word != '?']
        for word in head:
            add(f'h:{word}')
        if head:
            add('H:' + '_'.join(head[-3:]))
            add(f'{side}|H:' + '_'.join(head[-3:]))
            add(f'L:{head[-1]}')
            if join:
                add(f'J:{head[-1]}_{join}', .7)
        for word in whose:
            add(f'c:{word}')
            if head:
                add(f'x:{head[-1]}_{word}', .8)
        for word in rest:
            add(f'r:{word}', .6)
        line = head + whose + rest
        for one, two in zip(line, line[1:]):
            add(f'b:{one}_{two}', .6)
        for word in dict.fromkeys(line):
            add(f't:{word}', .5)
        for word in dict.fromkeys(others[:24]):
            add(f'o:{word}', .35)
    shown = look(value, tuple(path))
    if shown:
        add(f'k:{shown}', .8)
    if kind:
        add('y:' + re.sub(r'[^a-z]', '', str(kind).lower())[:12], .5)
    add(f's:{side}', .6)
    return found


# A lesson is about the words of one description. What comes with any field, such as its type or its example, is not changed by it.
_LEARNS = ('h:', 'H:', 'c:', 'x:', 'b:', 't:', 'n:', 'N:', 'request|H:', 'response|H:', 'request|N:', 'response|N:')


class Reader:
    def __init__(self, data):
        self.names, self.sides, self.weights = data['names'], data['sides'], data['weights']
        self.known, self.heat = set(data['known']), data.get('heat', 1.0)
        self.extra, self.called = {}, {}

    def scores(self, found, side):
        total = [0.0] * len(self.names)
        part = self.called.get((side, next((key[2:] for key in found if key.startswith('N:')), None))) if self.called else None
        for key, much in found.items():
            if part and '?' in key:
                continue  # Words that nobody knows say nothing against a name that the live templates know.
            for at, weight in self.weights.get(key, ()):
                total[at] += weight * much
            for at, weight in self.extra.get(key, {}).items():
                total[at] += weight * much
        if part in self.names:
            total[self.names.index(part)] += 3
        allowed = self.sides[side]
        return {self.names[i]: total[i] for i in allowed}

    def taught(self, lessons, called=None):
        """A reader that also knows these lessons: [{side, name, words, part}], and the names that live templates use: {(side, words of a name): part}.

        A word that was unknown gets its meaning from a lesson, wherever it stands. The words that everybody uses keep theirs: there only the whole
        phrase is learned, so that nothing else changes. Each lesson is gone through in small steps until it is read right."""
        other = Reader.__new__(Reader)
        other.__dict__.update(self.__dict__, extra={}, called=dict(called or {}))
        lessons = [one for one in lessons if one['part'] in self.names]
        if not lessons:
            return other
        other.known = self.known | {word for one in lessons for word in tokens(one['words']) if len(word) > 2}
        at_of = {name: i for i, name in enumerate(self.names)}
        seen = []
        for one in lessons:
            side = one['side']
            if at_of[one['part']] in self.sides[side]:
                found = features((one['name'],), one['words'], '', '', side, other.known)
                learns = {}
                for key, much in found.items():
                    if key.startswith(_LEARNS):
                        said = key.split(':', 1)[1].split('_')
                        new, single = any(word not in self.known for word in said), len(said) == 1 and '|' not in key
                        learns[key] = much * ((1.0 if new else .1) if single else (.25 if new else 1.0))
                        if new and single and key[0] in 'hct':
                            for place in 'hcrt':
                                learns.setdefault(f'{place}:{said[0]}', much)
                seen.append((side, one['part'], found, learns))
        for _ in range(3):
            settled = True
            for side, part, found, learns in seen:
                for _ in range(25):
                    scores = other.scores(found, side)
                    top = max(scores.values())
                    chance = {name: math.exp((score - top) * self.heat) for name, score in scores.items()}
                    whole = sum(chance.values())
                    if chance[part] / whole >= .95:
                        break
                    settled = False
                    for name, much in chance.items():
                        gap = (name == part) - much / whole
                        if abs(gap) > .02:
                            for key, value in learns.items():
                                there = other.extra.setdefault(key, {})
                                there[at_of[name]] = there.get(at_of[name], 0.0) + .7 * gap * value
            if settled:
                break
        return other

    def read(self, path, text='', value='', kind='', side='request'):
        """[(what it is, how likely)], the likeliest first."""
        scores = self.scores(features(path, text, value, kind, side, self.known), side)
        top = max(scores.values())
        chance = {name: math.exp((score - top) * self.heat) for name, score in scores.items()}
        whole = sum(chance.values())
        return sorted(((name, one / whole) for name, one in chance.items()), key=lambda pair: -pair[1])

    def why(self, path, text='', value='', kind='', side='request', most=3):
        """The words that say most that it is what read() answers."""
        found = features(path, text, value, kind, side, self.known)
        best = self.names.index(self.read(path, text, value, kind, side)[0][0])
        votes = sorted((((dict(self.weights.get(key, ())).get(best, 0.0) + self.extra.get(key, {}).get(best, 0.0)) * much, key) for key, much in found.items() if key != 'bias'), reverse=True)
        return [key.split(':', 1)[1].replace('_', ' ') for vote, key in votes[:most] if vote > 0]


@functools.lru_cache(maxsize=1)
def reader():
    with gzip.open(FILE, 'rt', encoding='utf-8') as file:
        data = json.load(file)
    data['weights'] = {key: [(at[i], at[i + 1]) for i in range(0, len(at), 2)] for key, at in data['weights'].items()}
    return Reader(data)
