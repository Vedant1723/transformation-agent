"""What a new template is called: the way the live ones are, learned from their names.

acacia-power-ke-ProcessTxn, dune-gas-ug-ProcessTxn and many like them say that a payment is called {partner}-{cc}-ProcessTxn here.
Someone who saves a new one then only has to name the partner.
"""
import re
import time
import unicodedata
import weakref
from collections import Counter

from sqlalchemy import select

from app.biller_ai import countries
from app.knowledge.db_models import KnowledgeItemModel as Item

TEMPLATE = 'LIVE_TEMPLATE'
LEAST = 5  # Names it takes to call something a habit.
FRESH = 300
_known = weakref.WeakKeyDictionary()  # Habits change slowly, and someone who types a name asks for them with every pause.


def _pieces(flow, opco):
    """The words of a flow name and what stands between them, with the country as {cc} or {CC}."""
    places = {opco.lower(), re.sub(r'\W+', '', countries.name(opco)).lower()}
    found = []
    for piece in re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|[^A-Za-z0-9]+', flow):
        if piece.lower() == opco.lower():
            piece = '{CC}' if piece.isupper() else '{cc}'
        elif piece.lower() in places:
            piece = '{country}'
        found.append(piece)
    return found


def _pattern(pieces, usual):
    """acme-power-{cc}-ProcessTxn as {partner}-{cc}-ProcessTxn: what many names have stays, and what is left is the partner."""
    kept, partner, between = [], [], []
    for i, piece in enumerate(pieces):
        if not piece[0].isalnum() and piece[0] != '{':
            continue
        before = pieces[i - 1] if i and not pieces[i - 1][0].isalnum() and pieces[i - 1][0] != '{' else ''
        if piece[0] == '{' or piece.lower() in usual:
            kept += [before, piece]
            continue
        partner.append(piece)
        if kept and kept[-1] == '{partner}':
            between.append(before)
        elif '{partner}' in kept:
            return None  # The partner's name stands in two places, so this one is no example.
        else:
            kept += [before, '{partner}']
    if not partner:
        return None
    case = 'lower' if all(p == p.lower() for p in partner) else 'upper' if all(p == p.upper() for p in partner) else ''
    return (''.join(kept), case, Counter(between).most_common(1)[0][0] if between else '') if len(kept) > 2 else None


def usual(db, presets):
    """habits(), read again after a few minutes."""
    engine = db.get_bind()
    at, found = _known.get(engine, (0, None))
    if found is None or time.monotonic() - at > FRESH:
        found = habits(db, presets)
        _known[engine] = (time.monotonic(), found)
    return found


def habits(db, presets):
    """{standard API: {'pattern', 'case', 'join', 'of', 'like'}} of the APIs that enough live templates are named after."""
    from app.services.presets import suggest
    groups = {}
    for flow, opco in db.execute(select(Item.metadata_json['flow'].as_string(), Item.metadata_json['country'].as_string()).where(Item.knowledge_type == TEMPLATE)):
        if flow and opco in countries.OPCOS and (api := suggest(flow, presets)):
            groups.setdefault(api, []).append((flow, _pieces(flow, opco)))
    found = {}
    for api, named in groups.items():
        words = Counter(word for _, pieces in named for word in {p.lower() for p in pieces if p[0].isalnum()})
        usual = {word for word, count in words.items() if count >= max(3, len(named) * .25)}
        seen, examples = Counter(), {}
        for flow, pieces in named:
            if pattern := _pattern(pieces, usual):
                seen[pattern[0]] += 1
                examples.setdefault(pattern[0], []).append((flow, pattern))
        if not seen:
            continue
        best, count = seen.most_common(1)[0]
        if count < LEAST or count < len(named) * .3:
            continue
        case = Counter(p[1] for _, p in examples[best]).most_common(1)[0][0]
        # Between the words of a partner stands what stands between the parts, and nothing in KilimaPowerPayment.
        near = re.search(r'\{partner\}([^A-Za-z0-9{]*)(?=.)|([^A-Za-z0-9}]*)\{partner\}$', best)
        joined = Counter(p[2] for _, p in examples[best] if p[2]).most_common(1)
        found[api] = {'pattern': best, 'case': case, 'join': joined[0][0] if joined else next((g for g in near.groups() if g is not None), '-'), 'of': count, 'like': sorted(flow for flow, _ in examples[best])[0]}
    return found


def habit_of(names, opco):
    """How most of these codes of one country are written: demo-power-ke and demo-water-ke are {partner}-{cc} in small letters. None when they have no habit."""
    seen, examples = Counter(), {}
    for name in names:
        if pattern := _pattern(_pieces(name, opco), set()):
            seen[pattern[0]] += 1
            examples.setdefault(pattern[0], []).append(pattern)
        elif name and re.fullmatch(r'[\w.\- ]+', name):
            # Without the country in it: only how the words are written.
            words = [p for p in _pieces(name, opco) if p[0].isalnum()]
            between = [p for p in _pieces(name, opco) if not p[0].isalnum() and p[0] != '{']
            seen['{partner}'] += 1
            examples.setdefault('{partner}', []).append(('{partner}', 'lower' if name == name.lower() else 'upper' if name == name.upper() else '', between[0] if between else '' if len(words) > 1 else None))
    if not seen:
        return None
    best, count = seen.most_common(1)[0]
    if count < min(LEAST, len(names)) or count < len(names) * .3:
        return None
    joins = Counter(p[2] for p in examples[best] if p[2] is not None and p[2] != '' or best == '{partner}' and p[2] == '').most_common(1)
    near = re.search(r'\{partner\}([^A-Za-z0-9{]+)|([^A-Za-z0-9}]+)\{partner\}', best)
    return {'pattern': best, 'case': Counter(p[1] for p in examples[best]).most_common(1)[0][0], 'join': joins[0][0] if joins else next((g for g in near.groups() if g), '-') if near else '-', 'of': count}


def compose(partner, opco, api, habit=None):
    """Kilima Power for a payment in Kenya: kilima-power-ke-ProcessTxn."""
    plain = ''.join(c for c in unicodedata.normalize('NFKD', partner) if not unicodedata.combining(c)).replace("'", '').replace('’', '')
    words = re.findall(r'[A-Za-z0-9]+', plain)
    # The country is added by itself, so “Kilima Power Kenya” does not name it twice.
    place = re.findall(r'[A-Za-z0-9]+', countries.name(opco).lower()) if opco else []
    if place and len(words) > len(place) and [w.lower() for w in words[-len(place):]] == place:
        words = words[:-len(place)]
    if not words:
        return ''
    habit = habit or {'pattern': '{partner}-{cc}-' + (api or 'template'), 'case': 'lower', 'join': '-'}
    name = habit['join'].join(words if habit['join'] or habit['case'] else [w[:1].upper() + w[1:] for w in words])
    name = name.lower() if habit['case'] == 'lower' else name.upper() if habit['case'] == 'upper' else name
    values = {'{partner}': name, '{cc}': opco.lower(), '{CC}': opco.upper(), '{country}': '-'.join(place)}
    return re.sub(r'\{\w+\}', lambda m: values[m[0]], habit['pattern'])[:120]


# ------------------------------------------------------------------ what an API does, as one word of a name

# What a heading says about itself, and nothing about what the API does.
_SAYS_NOTHING = set('''api apis endpoint endpoints service services method methods request requests response responses operation function call calls url uri rest soap json xml post get put patch delete http https the a an and or of for to
your our this that is are be will used use uses using it its with via by in on at from into new sample example examples section step v1 v2 v3 web'''.split())
_VERBS = {'validates': 'Validate', 'gets': 'Get', 'returns': 'Get', 'retrieves': 'Get', 'fetches': 'Get', 'checks': 'Check', 'credits': 'Credit', 'debits': 'Debit', 'posts': 'Post', 'creates': 'Create', 'registers': 'Register', 'pays': 'Pay', 'sends': 'Send',
          'transfers': 'Transfer', 'reverses': 'Reverse', 'confirms': 'Confirm', 'initiates': 'Initiate', 'queries': 'Query', 'verifies': 'Verify', 'buys': 'Buy', 'settles': 'Settle', 'books': 'Book', 'notifies': 'Notify', 'records': 'Record'}
_PURPOSE = re.compile(r"(?i)^(?:(?:this|the)\b[^.]{0,60}?\b(?:used|meant|called|there|responsible|allows?|enables?|lets?|helps?)\b[^.]{0,40}?\b(?:to|for)\s+|(?:it is |is )?used (?:to|for)\s+|(?:allows?|enables?|lets?)\b[^.]{0,40}?\bto\s+|(?:this|the) (?:\w+ )?(?:api|service|endpoint|method|operation|call|request)\s+|it\s+)")
_VERBS |= {base.lower(): base for base in _VERBS.values()}
MOST_WORDS = 5


def _words(text):
    plain = ''.join(c for c in unicodedata.normalize('NFKD', str(text or '')) if not unicodedata.combining(c)).replace("'", '').replace('’', '')
    return re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+', plain)


def _camel(words):
    shouted = all(word.isupper() for word in words if word.isalpha())  # In a heading in capitals, only a word without vowels is a short form.
    return ''.join(word if word.isupper() and len(word) < 4 and not (shouted and re.search(r'[AEIOUY]', word)) else word[:1].upper() + word[1:].lower() for word in words)


def topic(title='', said='', url=''):
    """What an API does as one word: “2. WALLET TO BANK TRANSFER” is WalletToBankTransfer. Without a telling title, the description says it, and then the address."""
    title = re.sub(r'^\s*(?:\d+(?:\.\d+)*[.):]?\s+)?', '', str(title or ''))
    if not re.search(r'/|https?:|^(?:GET|POST|PUT|PATCH|DELETE)\b|\{', title):
        words = [word for word in _words(title) if word.lower() not in ('api', 'apis', 'endpoint', 'service', 'request', 'response', 'operation', 'method', 'v')]
        if any(word.lower() not in _SAYS_NOTHING and not word.isdigit() for word in words):
            return _camel(words[:MOST_WORDS])
    sentence = re.split(r'(?<=[.;:!?])\s|\n', str(said or '').strip())[0]
    words = _words(_PURPOSE.sub('', sentence))
    if words:
        first = _VERBS.get(words[0].lower())
        kept = [word for word in words[1 if first else 0:] if word.lower() not in _SAYS_NOTHING]
        kept = ([first] if first else []) + kept
        if len(kept) > 1:
            return _camel(kept[:3])
    path = [part for part in re.sub(r'[?#].*$', '', re.sub(r'^https?://[^/]+', '', str(url or ''))).split('/') if part and '{' not in part and not re.fullmatch(r'(?i)v\d+(?:\.\d+)*|apis?|rest|services?|\d+', part)]
    return _camel(_words(re.sub(r'\.\w+$', '', path[-1]))[:MOST_WORDS]) if path else ''


def live(db, opco):
    """The names that this country has already, in small letters."""
    return {flow.lower() for flow, in db.execute(select(Item.metadata_json['flow'].as_string()).where(Item.knowledge_type == TEMPLATE, Item.metadata_json['country'].as_string() == opco)) if flow}


def propose(partner, opco, api, title, said, url, taken, db, presets):
    """{'name', 'others', 'like', 'why'}: a flow name for an API, and other ones that fit as well. taken: names that new templates here have already.

    Named like the live templates of the same kind, when those have a habit. The second API of a partner of one kind, and an API of no known kind, gets its name from what it does."""
    habits = usual(db, presets)
    habit, about = habits.get(api), topic(title, said, url)
    another = max(habits.values(), key=lambda one: one['of'], default=None)  # How partner and country are written, by the largest group.
    of_kind = compose(partner, opco, api, habit) if api else ''
    if another and about and (of := next((name for name, one in habits.items() if one is another), '')) and of.lower() in another['pattern'].lower():
        of_topic = compose(partner, opco, about, {**another, 'pattern': re.sub(re.escape(of), about, another['pattern'], flags=re.I)})
    else:
        of_topic = compose(partner, opco, about) if about else ''
    used = {name.lower() for name in taken} | (live(db, opco) if opco else set())
    # The live ones say how a kind is called. Without them, what the document says is the better name.
    order = [of_kind, of_topic] if habit else [of_topic, of_kind]
    order = [name for name in dict.fromkeys(order) if name]
    free = [name for name in order if name.lower() not in used]
    if order and not free:
        free = [next(f'{order[-1]}-{n}' for n in range(2, 100) if f'{order[-1]}-{n}'.lower() not in used)]
    if not free:
        return {'name': '', 'others': [], 'like': '', 'why': ''}
    best = free[0]
    like = habit['like'] if habit and best == of_kind else ''
    why = f'Named like {like}, which is live' if like else 'From what the document says the API does' if best == of_topic and about else 'From the partner, the country and the kind of API'
    if order[0].lower() in used and best != order[0]:
        why = f'{order[0]} is taken already, so it says what the API does'
    return {'name': best, 'others': free[1:], 'like': like, 'why': why}
