"""The country that a contract is for, from what the contract itself says: a row such as “Country: Kenya”, its currency, the countries that
it names, and the dialling code of its phone numbers. When these point to one country it is that one. When they do not agree, or fit
several countries, nothing is chosen: the countries that are possible come back, with the reason of each, and a person decides."""
import json
import re
from collections import Counter

from app.biller_ai import countries
from app.transformations.places import COUNTRIES

FRENCH = {'CD': ('rdc', 'république démocratique du congo', 'republique democratique du congo', 'congo-kinshasa'), 'CG': ('congo-brazzaville', 'république du congo', 'republique du congo'), 'TZ': ('tanzanie',), 'UG': ('ouganda',),
          'ZM': ('zambie',), 'NG': ('nigéria',), 'KE': ('quénia', 'quênia')}
# {how it is written, in small letters: its codes}. “Congo” alone can be two countries.
NAMES = {'congo': ('CD', 'CG')}
for _code, (_name, _, _others) in countries.OPCOS.items():
    for _one in (_name.lower(), *_others, *FRENCH.get(_code, ())):
        NAMES[_one] = (_code,)
NAMED = re.compile(r'(?i)(?<![\w-])(' + '|'.join(re.escape(one) for one in sorted(NAMES, key=len, reverse=True)) + r')(?![\w-])(?!\s+(?:state|delta|river|basin)\b)')
CURRENCY = {}
for _code, (_, _money, _) in countries.OPCOS.items():
    CURRENCY.setdefault(_money, []).append(_code)
MONEY = '|'.join(sorted({one[4] for one in COUNTRIES.values()} | set(CURRENCY)))
# A currency counts where the text speaks of one, or beside an amount. Three capitals alone can be anything.
OF_MONEY = re.compile(r'(?i)currenc|\bccy\b|\bcurr\b|devise|monnaie|moeda|\bamounts?\b|montant')
CODE = re.compile(rf'(?<![A-Za-z0-9])({MONEY})(?![A-Za-z0-9])')
PRICE = re.compile(rf'(?<![A-Za-z0-9])({MONEY})\s?\d[\d,. ]*|\d[\d,.]*\s?({MONEY})(?![A-Za-z0-9])')
STATED = re.compile(r'''(?i)(?<![\w])(?:x-)?(?:country(?:[ _-]?(?:code|name|of operation|iso))?|op[ -]?co(?:[ _-]?id)?|tenant(?:[ _-]?id)?|market|pays|país)["'*]*\s*(?:[:=|]|\bis\b)\s*["'*]*([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ ()-]{1,40})''')
PHONE = re.compile(r'(?<![\w.+-])(\+|00)?(' + '|'.join(fact[0] for fact in countries.FACTS.values()) + r')[ -]?(\d[\d -]{6,11}\d|[Xx*#]{7,10})(?!\w|\.\d)')
ABOUT_PHONES = re.compile(r'(?i)phone|msisdn|mobile|t[ée]l|subscriber|customer|contact|payer|\+')
MOST = 400_000  # Characters. A country that is not in them is not what the contract is about.


def _codes_of(text):
    """The country that a value names: KE, KEN or Kenya. A country that we do not work in is one too, so that it is not taken for another."""
    said = re.sub(r'\s+', ' ', str(text or '')).strip(' .()-')
    if len(said) == 2 and said.isupper() and said in COUNTRIES:
        return (said,)
    if len(said) == 3 and said.isupper() and (found := next((code for code, one in COUNTRIES.items() if one[0] == said), None)):
        return (found,)
    if found := NAMED.match(said):
        return NAMES[found[1].lower()]
    return next(((code,) for code, one in COUNTRIES.items() if re.match(rf'{re.escape(one[3].lower())}\b', said.lower())), ())


def _name(code):
    return countries.OPCOS[code][0] if code in countries.OPCOS else COUNTRIES[code][3]


def _called(count):
    return 'once' if count == 1 else 'twice' if count == 2 else f'{count} times'


def read(lines, settings=None, samples=()):
    """{'code', 'evidence': [what says so], 'candidates': [{'code', 'why'}]}. code is None when nobody but a person can say it.

    lines: the lines of the document. settings: {name: value} that it states about the partner. samples: its messages."""
    said = [f'{key}: {value.get("UAT") if isinstance(value, dict) else value}' for key, value in (settings or {}).items()]
    text = '\n'.join([*said, *map(str, lines), *(one if isinstance(one, str) else json.dumps(one, ensure_ascii=False, indent=0) for one in samples if one)])[:MOST]
    votes, foreign = {'stated': {}, 'currency': {}, 'named': {}, 'phones': {}}, []

    def vote(kind, codes, why):
        for code in codes:
            if code in countries.OPCOS:
                votes[kind].setdefault(code, why)
            elif why not in foreign:
                foreign.append(why)
    for match in STATED.finditer(text):
        vote('stated', _codes_of(match[1]), f'It says “{re.sub(r"[^\w ()-]+", " ", match[0]).strip()[:60]}”')
    money = Counter(code for line in text.splitlines() if OF_MONEY.search(line) for code in set(CODE.findall(line)))
    money.update(one or two for one, two in PRICE.findall(text))
    for code in money:
        vote('currency', CURRENCY.get(code) or [next(place for place, one in COUNTRIES.items() if one[4] == code)], f'Its currency is {code}')
    named = Counter(match[1].lower() for match in NAMED.finditer(text) if match[1][0].isupper())
    for word, count in named.items():
        vote('named', NAMES[word], f'It names {" and ".join(map(_name, NAMES[word]))} {_called(count)}')
    phones = Counter(dial for line in text.splitlines() if ABOUT_PHONES.search(line) for dial in (match[2] for match in PHONE.finditer(line) if len(re.sub(r'[ -]', '', match[3])) in range(7, 11)))
    for dial in phones:
        vote('phones', [code for code, fact in countries.FACTS.items() if fact[0] == dial], f'Its phone numbers start with {dial}')
    known = {kind: found for kind, found in votes.items() if found}
    together = set.intersection(*(set(found) for found in known.values())) if known else set()
    # What is stated is about the contract. A country in passing, such as the address of the partner, does not change it. Its currency does.
    if len(together) != 1 and len(known.get('stated', ())) == 1 and next(iter(known['stated'])) in (known.get('currency') or known['stated']):
        together = set(known['stated'])
    votes_of = lambda code: [found[code] for found in known.values() if code in found]
    if len(together) == 1 and not (foreign and 'stated' not in known):
        code = together.pop()
        return {'code': code, 'evidence': votes_of(code), 'candidates': []}
    possible = sorted({code for found in known.values() for code in found}, key=lambda code: (-len(votes_of(code)), _name(code)))
    return {'code': None, 'evidence': foreign[:3], 'candidates': [{'code': code, 'why': votes_of(code)} for code in possible]}
