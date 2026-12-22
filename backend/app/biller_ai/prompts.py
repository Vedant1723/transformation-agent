"""Understanding a request in plain words. It follows rules the team can read and test; no outside AI service is involved."""
import difflib
import itertools
import re

from app.biller_ai.countries import OPCOS, spoken

NOUNS = {'biller': 'biller', 'billers': 'biller', 'merchant': 'biller', 'route': 'route', 'routes': 'route', 'gateway': 'route',
         'passthrough': 'passthrough', 'passthroughs': 'passthrough', 'template': 'template', 'templates': 'template', 'sculpt': 'template', 'flow': 'template',
         'category': 'category', 'categories': 'category'}
VERBS = {**dict.fromkeys(('get', 'fetch', 'show', 'find', 'open', 'see', 'view', 'give', 'display', 'load', 'read', 'check', 'inspect', 'what', 'bring', 'pull', 'search', 'trace', 'explain', 'look'), 'read'),
         **dict.fromkeys(('list', 'all'), 'list'),
         **dict.fromkeys(('create', 'add', 'new', 'make', 'onboard', 'register', 'build'), 'create'),
         **dict.fromkeys(('update', 'change', 'set', 'edit', 'modify', 'increase', 'decrease', 'raise', 'lower', 'reduce', 'switch', 'turn', 'rename'), 'update'),
         **dict.fromkeys(('enable', 'activate'), 'enable'), **dict.fromkeys(('disable', 'deactivate', 'stop', 'block'), 'disable'),
         **dict.fromkeys(('compare', 'diff', 'difference', 'differences', 'versus'), 'compare'), **dict.fromkeys(('copy', 'clone', 'duplicate', 'replicate'), 'copy'),
         **dict.fromkeys(('delete', 'remove', 'drop'), 'delete'), 'help': 'help'}
FILLER = {'the', 'a', 'an', 'this', 'that', 'for', 'me', 'called', 'named', 'code', 'with', 'id', 'of', 'in', 'from', 'on', 'to', 'please', 'and', 'its', 'it', 'is', 'my', 'at', 'as', 'by', 'under',
          'details', 'detail', 'info', 'status', 'opco', 'country', 'between', 'into', 'name', 'what', 'which', 'linked', 'everything', 'their', 'there', 'all', 'about', 'exist', 'exists', 'available', 'are', 'do', 'does', 'have', 'has', 'any', 'active', 'enabled', 'disabled', 'timeout', 'where', 'using', 'out', 'off', 'up', 'wrong', 'problem', 'problems', 'issue', 'issues', 'working', 'broken', 'happening', 'going', 'how', 'why', 'be', 'should', 'can', 'you', 'we', 'i', 'our', 'want', 'need', 'would', 'like', 'hello', 'hi', 'hey', 'thanks', 'thank', 'ok', 'okay', 'good', 'morning'}


def question(reply, need, intent, options=()):
    return {'kind': 'question', 'reply': reply, 'options': list(options), 'pending': {'need': need, 'intent': intent}}


def _countries(text):
    """Countries in the order they are mentioned, and the text without them."""
    found, rest = [], text
    for words, code in spoken():
        # A code inside an identifier such as vcn-cd is not a country.
        for match in re.finditer(r'(?<![\w.\-/:])' + re.escape(words) + r'(?![\w\-/]|\.\w)', rest, re.I):
            if len(words) == 2 and match[0] != match[0].upper() and not re.search(r'\b(?:in|from|for|to|of|opco|country|and|on|at)\s+$', rest[:match.start()], re.I) and rest.strip().lower() != words:
                continue
            found.append((match.start(), code))
            rest = rest[:match.start()] + '\0' * len(match[0]) + rest[match.end():]
    return [code for _, code in sorted(found)], rest


def _in_name(ident):
    """The country that a name such as demo-power-ke has in it, or ''."""
    found = {part.upper() for part in re.split(r'[-_.]', ident or '')[1:] if part.upper() in OPCOS}
    return found.pop() if len(found) == 1 else ''


def _noun(word):
    word = word.lower()
    if word in NOUNS:
        return NOUNS[word]
    close = difflib.get_close_matches(word, NOUNS, 1, .84) if len(word) > 4 else []
    return NOUNS[close[0]] if close else None


def _verb(word):
    word = word.lower()
    if word in VERBS:
        return VERBS[word]
    if word in FILLER:
        return None
    close = difflib.get_close_matches(word, [v for v in VERBS if len(v) > 3], 1, .8) if len(word) > 3 else []
    return VERBS[close[0]] if close else None


def _looks_like_id(word):
    return bool(re.fullmatch(r'[A-Za-z0-9][\w.\-]*', word)) and bool(re.search(r'[-_]|\d|[a-z][A-Z]', word)) and not re.fullmatch(r'\d+(?:\.\d+)?(?:ms|s|m)?', word)


def _usable(word):
    return bool(re.fullmatch(r'[A-Za-z0-9][\w.\-]*', word)) and word.lower() not in FILLER and _noun(word) is None and word.lower() not in VERBS


def parse(prompt, opco='', context=None):
    """Turn a request into an intent, or into a question about the one thing that is missing."""
    context = context or {}
    text = ' '.join(prompt.replace('pass through', 'passthrough').replace('pass-through', 'passthrough').replace('Pass-through', 'passthrough').replace('Pass through', 'passthrough').split())
    # "tenant UG" or "tenantId=UG" names a template's tenant, which is not the country the call goes to.
    tenant = re.search(r'\btenant(?:[\s_-]*id)?\s*(?:is|=|:)?\s*["“]?([A-Za-z0-9_\-]{1,20})["”]?', text, re.I)
    if tenant:
        text = ' '.join((text[:tenant.start()] + ' ' + text[tenant.end():]).split())
    places, rest = _countries(text)
    # “find templates acme”, “search template pay in Kenya”, “list templates”: a search by flow name.
    search = re.match(r'\s*(?:(?:find|search(?:\s+for)?|look\s+for)\s+(?:sculpt\s+)?templates?|(?:list|show)\s+(?:all\s+)?(?:sculpt\s+)?templates)\b(.*)$', rest.replace('\0', ' '), re.I)
    if search:
        words = re.sub(r'^\s*(?:named|called|matching|like|with|for|containing)\b', '', search[1].strip(), flags=re.I)
        words = re.sub(r'(?:^|\s+)(?:in|from|for|of|on)\s*$', '', words.strip(), flags=re.I).strip(' "“”.?')
        return complete({'action': 'search', 'kind': 'template', 'id': words, 'owner': None, 'opcos': places or ([opco] if opco else []), 'changes': [],
                         'category': '', 'copyId': '', 'routeId': '', 'tenantId': ''})
    tokens = re.findall(r'"[^"]+"|“[^”]+”|https?://\S+|[^\s,;()?!“”"]+', rest.replace('\0', ' '))
    tokens = [t.rstrip('.:') if not t.startswith(('"', '“')) else t for t in tokens]
    plain = [t for t in tokens if t]
    verbs = [v for v in (_verb(t) for t in plain if not _looks_like_id(t)) if v]
    if 'help' in verbs or not plain and not places:
        return {'action': 'help'}
    if 'delete' in verbs:
        return {'action': 'delete'}
    nouns = [(i, n) for i, n in ((i, _noun(t)) for i, t in enumerate(plain) if not _looks_like_id(t)) if n]
    order = ('compare', 'copy', 'create', 'enable', 'disable', 'update', 'list', 'read')
    action = next((v for v in order if v in verbs), None)
    if action == 'create' and verbs[0] in ('read', 'update', 'list'):
        action = verbs[0]
    if action == 'list' and verbs[0] == 'update':
        action = 'update'
    ident, owner, spoken_name = '', None, ''
    for i, noun in nouns:
        for word in plain[i + 1:i + 4]:
            bare = word.strip('"“”')
            if word.lower() in ('to', 'as', '='):
                break  # “change route to X” names a new value
            if word.startswith(('"', '“')) or _usable(bare):
                ident, owner = bare, noun
                more = [w for w in itertools.takewhile(_usable, plain[plain.index(word, i + 1) + 1:])] if not word.startswith(('"', '“')) and not _looks_like_id(bare) else []
                spoken_name = ' '.join([bare, *more]) if more else ''
                break
            if _noun(word) or word.lower() not in FILLER:
                break
        if ident:
            break
        if i and (bare := plain[i - 1].strip('"“”')) and (plain[i - 1].startswith(('"', '“')) or _usable(bare)):
            ident, owner = bare, noun
            break
    changes = []
    if 'update' in verbs or action == 'create':
        left = re.sub(r'\b(?:in|from|for|to|of|on|at)\s+\0+|\0+', ' ', rest)
        if owner == 'category' and spoken_name:
            ident = spoken_name  # “the category of demo water”: the words after the field are the name, all of them.
        if ident:
            left = re.sub(r'(?:\b(?:of|for|on|in)\s+)?(?:\bthe\s+)?(?:\b(?:\w+)\s+(?:called\s+|named\s+)?)?["“]?' + re.escape(ident) + r'["”]?(?:\'s)?(?:\s+(?:biller|route|passthrough|template|flow)\b)?', _keep_verb, left, count=1)
        changes = _changes(left)
        if action == 'create':
            changes += _given(left, [value for _, value in changes])
        renamed = re.match(r'\s*(?:please\s+)?rename\b.*?\bto\s+(.+?)\s*$', left, re.I)
        if renamed:
            changes = [('name', renamed[1])]
        # “set status to disabled” is a change to a field, not the request to disable.
        action = 'update' if changes and action in ('enable', 'disable') else action
    if action == 'update' and not changes and re.search(r'\b(?:turn|switch)(?:ed)?\b', text, re.I):
        action = 'disable' if re.search(r'\boff\b', text, re.I) else 'enable' if re.search(r'\bon\b', text, re.I) else action

    # Words that belong to a new value or field are not names.
    spent = {w for field, value in changes for w in re.findall(r'\S+', f'{field} {value}')}
    if not ident:
        loose = [t.strip('"“”') for t in plain if (t.startswith(('"', '“')) or _looks_like_id(t)) and t.strip('"“”') not in spent and not t.startswith('http')]
        ident = loose[0] if loose else ''
    second = ''
    if action == 'copy' and ident:
        after = re.search(r'\b(?:as|named|called)\s+["“]?([\w.\-]+)', rest, re.I) or re.search(r'\bto\s+["“]?([A-Za-z0-9][\w.\-]*)', rest.replace('\0', ' '), re.I)
        second = after[1] if after and after[1] != ident and _usable(after[1]) else ''
    category = ''
    if nouns and nouns[0][1] == 'biller' and any(n == 'category' for _, n in nouns) and (action in (None, 'list', 'read') or not changes and action != 'create'):
        i = next(i for i, n in nouns if n == 'category')
        near = [w.strip('"“”') for w in plain[i + 1:i + 2] + plain[max(0, i - 1):i]]
        category = next((w for w in near if _usable(w)), '')
        ident, action = '', 'list'
    kind = nouns[0][1] if nouns else None
    if action in ('list', 'read', None) and kind == 'biller' and not ident and re.search(r'\bbillers\b', text, re.I):
        action = 'list'
    if re.match(r'\s*(?:is|are|does|do|has|have|which|what|when|who|how)\b', text, re.I) and not changes:
        action = 'list' if action == 'list' else 'read'
    route_id = ''
    if kind == 'passthrough' and owner != 'route':
        route_id = next((plain[i + 1].strip('"“”') for i, n in nouns if n == 'route' and i + 1 < len(plain) and _usable(plain[i + 1])), '')
    pronoun = re.search(r'\b(?:it|its|this|that)\b', text, re.I)
    if not ident and context.get('id') and (pronoun or action in ('update', 'enable', 'disable', 'copy', 'compare') or (kind and kind != context.get('kind') and action in (None, 'read', 'list'))):
        if kind in (None, context.get('kind')):
            kind, ident = context.get('kind'), context['id']
        elif context.get('kind') == 'biller' and kind in ('route', 'passthrough'):
            ident, owner = context['id'], 'biller'
        elif context.get('routeId') and kind == 'route':
            ident, owner = context['routeId'], 'route'
        elif context.get('kind') == 'route' and kind == 'passthrough':
            ident, owner = context['id'], 'route'
        if places[:1] == [] and context.get('opco'):
            opco = context['opco']
    if kind == 'category' and (changes or action in ('update', 'enable', 'disable')):
        kind, owner = 'biller', None  # “change the category of acme to WATER”: the category is what changes, and the biller has it.
    # “disable demo power”: the name as people say it. The search finds which record that is.
    said = [t.strip('"“”') for t in plain if t.strip('"“”') not in spent and not t.startswith('http')]
    name = ' '.join(t for i, t in enumerate(said) if _usable(t) and (i or _verb(t) is None)) if not ident and action != 'create' else ''
    if spoken_name and (action in (None, 'read', 'enable', 'disable') or ident == spoken_name):
        ident, name = '', spoken_name  # “template dune gas process” names one thing in three words.
    if action == 'create' and ident and owner == kind and not _looks_like_id(ident):
        ident, name = '', spoken_name or ident  # “create biller Kilima Power”: that is its name. The code is made from it.
    if not ident and changes and len(changes) == 1 and (split := re.match(r'(.+?)\s+(?:of|for|on)\s+(.+)$', changes[0][0], re.I)):
        changes, name = [(split[1], changes[0][1])], split[2]  # “set the name of demo water to …”
    if action is None and kind is None and not ident and not places and not name:
        return {'action': 'unknown'}
    intent = {'action': action or 'read', 'kind': kind or ('biller' if ident else None), 'id': ident, 'owner': owner, 'opcos': places or ([opco] if opco else []),
              'changes': [list(c) for c in changes], 'category': category, 'copyId': second, 'routeId': route_id or (context.get('routeId', '') if kind == 'passthrough' and owner != 'route' else ''),
              'tenantId': tenant[1].upper() if tenant else (context.get('tenantId', '') if kind == 'template' and ident == context.get('id') else '')}
    if name:
        intent['name'] = name
    if intent['action'] in ('copy', 'compare') and len(places) == 1 and (context.get('opco') or opco) and (context.get('opco') or opco) != places[0]:
        # “copy it to Uganda”: the other country is the one already open.
        intent['opcos'] = [context.get('opco') or opco, places[0]]
    own = _in_name(ident) if ident != context.get('id') else ''
    if own and not places:
        intent['opcos'] = [own]  # demo-power-ke says itself where it is, whatever country is chosen on the page.
    elif own and intent['action'] in ('copy', 'compare') and len(places) == 1 and own != places[0]:
        intent['opcos'] = [own, places[0]]
    if intent['action'] == 'copy' and kind == 'template':
        # “copy it to Uganda and Rwanda”, “to all countries”: a template can go to several at once.
        source = own or context.get('opco') or opco or (places[0] if places else '')
        everywhere = re.search(r'\b(?:all|every|each)\s+(?:the\s+)?(?:other\s+)?countr(?:y|ies)\b|\beverywhere\b', prompt, re.I)
        if source and (everywhere or len(places) > 1):
            intent['opcos'] = [source, *(c for c in (OPCOS if everywhere else places) if c != source)]
    return complete(intent)


def complete(intent):
    """Return the intent when it can run, otherwise a question."""
    action, kind = intent['action'], intent['kind']
    noun = {'biller': 'biller', 'route': 'route', 'passthrough': 'pass-through', 'template': 'template'}.get(kind, '')
    if kind is None:
        return question('What should I work on?', 'kind', intent, ['Biller', 'Route', 'Pass-through', 'Template'])
    if not intent['opcos']:
        return question('Which country?', 'opco', intent, [f'{name} ({code})' for code, (name, _, _) in OPCOS.items()])
    if kind == 'category' or action == 'list' and kind == 'biller' or action == 'search':
        return intent
    if action == 'compare' and len(set(intent['opcos'])) < 2:
        return question('Compare with which country?', 'opco2', intent, [f'{name} ({code})' for code, (name, _, _) in OPCOS.items() if code != intent['opcos'][0]])
    if action == 'copy' and kind != 'template' and len(intent['opcos']) > 2:
        return question('I copy to one country at a time, so you can check each one. Which first?', 'opco2', intent, [f'{OPCOS[c][0]} ({c})' for c in intent['opcos'][1:]])
    if kind == 'passthrough' and action != 'create' and not intent['id']:
        return question('Which route are the pass-throughs on?', 'owner:route', intent)
    if not intent['id'] and action != 'create':
        return question({'template': 'Which template? Give me its flow name.'}.get(kind, f'Which {noun}? Give me its {"code" if kind == "biller" else "ID"}.'), 'id', intent)
    return intent


def is_request(prompt):
    """A complete new request, even though a question is still open."""
    words = re.findall(r'[\w\-]+', prompt)
    return len(words) > 2 and words[0].lower() in VERBS and any(_noun(w.replace('-', '')) for w in words[1:])


def answer(prompt, pending):
    """Use the reply to fill in what was missing."""
    need, intent = pending['need'], dict(pending['intent'])
    text = prompt.strip().strip('"“”')
    if need in ('opco', 'opco2'):
        found = [code for words, code in spoken() if text.lower() == words or text.lower().startswith(words + ' (')] or _countries(text)[0]
        if not found:
            return {**pending, 'kind': 'question', 'reply': 'I do not know that country. Choose one from the list.', 'options': [f'{n} ({c})' for c, (n, _, _) in OPCOS.items()], 'pending': pending}
        intent['opcos'] = ([intent['opcos'][0], found[0]] if need == 'opco2' else [found[0]])
    elif need == 'kind':
        intent['kind'] = _noun(text.replace('-', '')) or 'biller'
    elif need == 'pick':
        # “demo-power-ke (biller, Kenya)”: one of the records that were offered.
        match = re.fullmatch(r'(\S+) \((biller|route|template), (.+)\)', text)
        intent['id'] = match[1] if match else text.split()[0]
        if match:
            intent['kind'] = match[2]
            code = next((c for words, c in spoken() if words == match[3].lower()), '')
            intent['opcos'] = [code or intent['opcos'][0], *intent['opcos'][1:]]
    elif need == 'owner:route':
        intent.update(id=text.split()[-1], owner='route')
    elif need.startswith('field:'):
        intent['changes'][int(need[6:])][0] = text
    elif need.startswith('value:'):
        intent['changes'][int(need[6:])][1] = text
    else:
        intent[need] = text.split()[-1] if need == 'id' else text
    return complete(intent)


def _keep_verb(match):
    """Drop the noun before a name, but not the verb: “update umeme set …”."""
    words = re.findall(r'\w+', match[0])
    return ' ' + ' '.join(w for w in words[:2] if _verb(w) and _noun(w) is None) + ' '


def _given(text, known):
    """“with category WATER and address https://…”: in a request for a new record nobody says “to”."""
    found = []
    for field, value in re.findall(r'(?i)\b(category|address|url|uri|route|currency|method)\s+(?:is\s+|=\s*|to\s+)?["“]?((?:https?://)?[\w.\-/:]*\w)', text):
        if value not in known and _noun(value) is None and value.lower() not in FILLER and value.lower() not in ('is', 'to'):
            found.append((field, value))
    address = re.search(r'https?://[^\s"“”,;]*[^\s"“”,;.]', text)
    if address and address[0] not in [*known, *(value for _, value in found)]:
        found.append(('address', address[0]))
    return found


def _changes(text):
    """[(field words, new value)] from “set X to Y and Z to 5 seconds”."""
    body = re.sub(r'\b(?:of|for|on|in)\s+(?:the\s+)?(?:biller|route|passthrough|template|flow)s?\s+["“]?[\w.\-]+["”]?', ' ', text, flags=re.I)
    body = re.sub(r'\b(?:of|for|on|in)\s+(?:its|this|that|the)\s+(?:biller|route|passthrough|template|flow)\b', ' ', body, flags=re.I)
    body = re.sub(r'\b(?:biller|route|passthrough|template|flow)\s+["“]?(?=[\w.]*[-_\d])[\w.\-]+["”]?(?:\'s)?', ' ', body, flags=re.I)
    body = re.sub(r'^\s*(?:(?:please|can|could|you|i|want|would|like|to|the)\s+)*', '', body, flags=re.I)
    found = []
    for part in re.split(r'\s*;\s*|\s*,\s+(?=[^,]*(?:\bto\b|=))|\s+and\s+(?=[^,]*?(?:\bto\b|=|\bas\b))', body):
        part = re.sub(r'^[\s:,\-]*(?:and|then|with|to)?\b', '', part, flags=re.I).strip(' :,')
        part = re.sub(r'^(?:update|change|set|edit|modify|make|increase|decrease|raise|lower|reduce|rename|create|add|new)\b\s*', '', part, flags=re.I)
        part = re.sub(r'^(?:and|its|the|a|set|change|with)\b\s*', '', part, flags=re.I)
        part = re.sub(r'^(?:its|the|set|change)\b\s*', '', part, flags=re.I)
        match = re.match(r'(.+?)\s*(?:\bfrom\b\s+\S+\s+)?(?:\bto\b|=|\bas\b)\s*(.+?)\s*[.!]?$', part, re.I)
        if match and len(match[1].split()) <= 6:
            value = re.sub(r'\s+(?:in|for|on)\s*$', '', match[2]).strip()
            if value:
                found.append((match[1].strip(' :,-'), value))
    return found
