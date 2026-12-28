"""What a partner's document says about one field, put together: what it is, the values it can have and what they mean, what is always sent, and how it is written.

field_reader knows what the field is. This module reads the rest from the same sentence: “01 = Cash, 02 = Mobile money” gives a list of values, “Send 1
when nothing was chosen” a default, “For Airtel it is 5521” a fixed value, and “with country code, without +” a way of writing. Nothing is guessed:
everything here stands in the document, and it is quoted beside the mapping.
"""
import functools
import re
import unicodedata
from dataclasses import dataclass, field

from app.transformations import document_codes, document_formats, field_reader, places, roles
from app.transformations.conversions import phone_style
from app.transformations.field_reader import reader, tokens
from app.transformations.meaning import CURRENCIES, kind_of, read_date, words

# ------------------------------------------------------------------ a list of values

_CODE = r'(?:-?\d{1,6}|[A-Z][A-Z0-9]*(?:[_-][A-Z0-9]+)*|[a-z][a-z0-9]*(?:_[a-z0-9]+)+|[A-Z]{1,4}\d{1,4}|true|false)'
_QUOTE = r'["“”\'‘’`*]?'
_IS = r'(?:=>|->|→|=|:|–|—|\s-\s|-(?=\s)|\(|\b(?:means?|stands? for|is for|is|for|to|if|when|on|signifie|pour|significa|para|si|quando)\b)'
# 01 = Cash, 02 = Mobile money. The words end where the next value begins.
_PAIR = re.compile(rf'(?<![\w.-]){_QUOTE}(?P<value>{_CODE}){_QUOTE}\s*{_IS}\s*(?:the |an? |une? |uma? )?{_QUOTE}(?P<said>[A-Za-zÀ-ÿ][^,;|/\n()=]*?(?:\s\([^()\n]{{2,40}}\))?)(?=\s*(?:[,;|/\n()]|$|\.(?:\s|$)|\s(?:and|or|et|ou|e)\s+{_QUOTE}{_CODE}{_QUOTE}\s*{_IS}|\s{_QUOTE}{_CODE}{_QUOTE}\s*(?:=>|->|→|=|:|–|—|\s-\s)))')
# Mobile money = 02; cash (1), mobile money (2).
_TURNED = re.compile(rf'(?P<said>[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ ]{{1,40}}?)\s*(?:=|:|\()\s*{_QUOTE}(?P<value>-?\d{{1,6}}|[A-Z][A-Z0-9_]{{0,11}}){_QUOTE}(?=\s*(?:[,;|/\n)]|$|\.(?:\s|$)|\s(?:and|or|et|ou|e)\s))')
# 1 bank, 2 mobile money, 3 card
_BESIDE = re.compile(rf'(?:^|[,;|/\n:(]|\b(?:and|or|et|ou)\b)\s*{_QUOTE}(?P<value>\d{{1,3}}|[A-Z]{{1,3}}\d{{0,2}}){_QUOTE}\s+(?P<said>(?:[a-zà-ÿ]|OK\b|[A-Z][a-z]+(?:ed|ful|ss|e)\b)[^,;|/\n()=]*?)(?=\s*(?:[,;|/\n()]|$|\.(?:\s|$)|\s(?:and|or|et|ou)\s))')
# cash, card or mobile money
_ITEM = r'(?:[A-Za-zÀ-ÿ][\w-]*(?: [A-Za-zÀ-ÿ][\w-]*){0,2}|\d{1,3})'
_WORDS = re.compile(rf'(?:^|:\s*|\(|\b(?:one of|either|values?(?: are| is)?|options?(?: are)?|such as|can be|may be|must be|is|are|e\.g\.?|for example|soit|pode ser|peut être|parmi)\s*:?\s*){_QUOTE}(?P<all>{_ITEM}{_QUOTE}(?:\s*[,/|]\s*{_QUOTE}{_ITEM}{_QUOTE})*\s*,?\s*(?:/|\||,|\bor\b|\band\b|\bou\b|\bet\b)\s*{_QUOTE}{_ITEM}){_QUOTE}(?=\s*(?:[.;:)]|$|\())')
_NOT_VALUES = set('the a an in on of to and or with from by for is as it if not no when yes text string number date phone name amount format mandatory optional required length max min characters digits letters country currency zone customer bank reference'.split())


# Words for what a number is: “bank account, mobile number or DuitNow ID”.
_KINDS = set('phone mobile number numbers no account bank card meter id identifier name reference ref msisdn iban email mail address wallet customer client national passport telephone telephonique compte numero numéro conta cartao carte'.split())
# With one of these in it, a piece of a sentence is no value.
_SPEAKS = set('for from of in by to with at on as if when that which who is are was were be been has have it its this the a an not than via per after before until de du des pour par sur dans avec do da dos das para por com em'.split())


# A field that asks for one of several things.
_CHOICE = re.compile(r'(?i)\b(?:types?|kinds?|sorts?|modes?|methods?|means|categor(?:y|ies)|class(?:es)?|channels?|status(?:es)?|states?|options?|one of|either|values?|allowed|permitted|possible|can be|may be|must be|how|which|whether|mode de|moyen|m[ée]thode|forma|meio|m[ée]todo|tipo)\b')


def _clean(text):
    return ' '.join(text.strip(' .”"\'’`*').split())


def _known_code(value):
    return bool(re.search(r'\d|_', value)) or value.isupper() and value not in ('A', 'I', 'ISO', 'API', 'URL', 'ID', 'JSON', 'XML', 'SMS', 'PIN', 'HTTP', 'UTC', 'GMT', 'E', 'O')


_PATTERN_ONLY = re.compile(r"(?:[YyMmDdHhSsAaTtZz]{1,4}|or|and|/|[\s:.,\-T'])+")


def codes(text, enum=()):
    """{value: what it means} for the values that a description lists, in its order; the meaning is '' where it only names them.

    enum: the values that a table or a schema allows."""
    text = str(text or '')
    if _PATTERN_ONLY.fullmatch(text):
        return {}  # “HH:MM or HH:MM:SS”
    found = {}
    for pattern in (_PAIR, _BESIDE):
        pairs = {m['value']: _clean(m['said']) for m in pattern.finditer(text) if m['said'].strip() and _known_code(m['value']) or m['value'] in ('Y', 'N', 'O', 'S', 'A', 'E', 'I')}
        if len(pairs) > max(len(found), 1):
            found = pairs
    if len(found) < 2 and re.search(r'(?i)\bairtel\b', text):
        # “01 Airtel, 02 MTN, 03 Cash office”: names that stand behind their numbers.
        named = {m[1]: _clean(m[2]) for m in re.finditer(r'(?:^|[,;|/:(]|\bor\b|\band\b)\s*(\d{1,4}|[A-Z]{1,3}\d{0,3})\s+([A-Z][\w .&-]*?)(?=\s*(?:[,;|/)]|$|\.(?:\s|$)|\s(?:or|and)\s))', text)}
        found = named if len(named) > 1 else found
    turned = {m['value']: _clean(m['said']) for m in _TURNED.finditer(text) if _known_code(m['value'])}
    if len(turned) > max(len(found), 1):
        found = turned
    if len(found) < 2:
        # “200 = posted” alone: one value with its meaning is still worth knowing.
        one = document_codes.meanings(text)
        found = {value: _clean(said) for value, said in one.items()} if len(one) >= len(found) else found
    if not found:
        found = {m['value']: _clean(m['said']) for pattern in (_PAIR, _BESIDE) for m in pattern.finditer(text) if re.fullmatch(r'\d+', m['value']) and document_codes.says_good(m['said'])}
    listed = [str(one) for one in enum or ()] or (document_codes.listed(text) or _listed(text) if len(found) < 2 else [])
    if len(listed) > 1:
        found = {value: found.get(value, '') for value in listed}
    return {value: said for value, said in found.items() if value}


def _listed(text):
    """The values of “cash, card or mobile money” and of “MTN, AIRTEL or VODAFONE”: at least two, and none of them a word of the sentence."""
    for match in _WORDS.finditer(text):
        some = [_clean(one) for one in re.split(r'\s*(?:,|/|\||\bor\b|\band\b|\bou\b|\bet\b)\s*', match['all']) if one.strip()]
        some = [re.sub(r'^(?:either|one of)\s+', '', one) for one in some]
        if any(' ' in one and one != one.upper() for one in some) and not _CHOICE.search(text) and not any(re.match(r'(?i)airtel\b', one) for one in some):
            continue  # “Bank name or mobile money provider” and “after a cancellation or an expiry” say what it is about. Values have a field that asks which.
        if 1 < len(some) <= 30 and not any(one.lower() in _NOT_VALUES or re.fullmatch(r'(?i)[ymdhs]{2,4}', one) or set(one.lower().split()) & _SPEAKS for one in some):
            return some
    return []


# ------------------------------------------------------------------ one value for us

_VALUE = r'(?:"[^"\n]{1,60}"|“[^”\n]{1,60}”|\'[^\'\n]{1,60}\'|‘[^’\n]{1,60}’|`[^`\n]{1,60}`|\*\*[^*\n]{1,60}\*\*|[A-Za-z0-9][\w.:/+-]{0,59})'
_OURS = re.compile(rf'(?i)\b(?:for|with|of|pour|para)\s+(?:us\b|airtel(?:\s+(?:money|africa|\w+))?)[^.;\n]{{0,25}}?\s*(?:it\s+is|this\s+is|is|use|send|enter|put|=|:|c[’\']est|é|utiliser)\s*(?:always\s+)?(?P<value>{_VALUE})')
# AIRTELMONEY for Airtel Money; POWERTEL for all vendors.
_FOR_US = re.compile(rf'(?<![\w-])(?P<value>"[^"\n]{{1,60}}"|\'[^\'\n]{{1,60}}\'|{_CODE})\s+(?:is\s+)?(?:for|if you are)\s+(?:airtel(?:\s+(?:money|\w+))?|(?i:all|every|each|any)\s+(?:\w+\s+)?(?:vendors?|partners?|clients?|operators?|requests?|messages?|calls?|transactions?|payments?))\b', re.I)
_TOLD = re.compile(rf'(?i)(?<!not )(?<!never )\b(?:(?:must|should|shall|has to|needs? to|will|is to|doit|deve)\s+(?:always\s+)?(?:be|contain|have|equal|carry|être|ser)(?:\s+(?:set\s+to|equal\s+to|the\s+(?:fixed\s+|constant\s+)?value))?|(?:use|send|pass|put|enter|(?:only\s+|always\s+)?set(?:\s+(?:it|this))?(?:\s+to)?|hard-?code[d]?(?:\s+to)?|fix\s+to|fixed(?:\s+(?:to|as|at|value|code))?|constant(?:\s+value)?|value(?:\s+is)?|equals?(?:\s+to)?|only|toujours|sempre|always)(?:\s+(?:the\s+)?(?:value|code|text|constant))?)\s*[:=]?\s*(?P<value>{_VALUE})(?P<behind>[^.;\n]{{0,40}})')
_ANNOUNCED = re.compile(rf'(?i)\b(?:fixed|constant|static|same)(?:\s+\w+){{1,6}}?\s*[:=]\s*(?P<value>{_VALUE})(?=\s*(?:$|[.;,)]))')
_PLAIN = set('''a an the this that it one your our you we they he she its his her their any all each every same own only null empty blank none nil unique valid correct exact exactly numeric number string text value values digits characters letters positive
greater less more least most between up at in on to of or and if when as is are not no sent set provided used present given filled entered given returned received confirmed taken from by with without for mandatory optional required passed specified supplied unknown available applicable
date time today current now format phone msisdn amount currency reference account name uppercase lowercase upper lower case capital capitals json xml base64 encoded encrypted hashed signed md5 sha256 utf-8 iso local international https http whole integer decimal decimals either different new per
length max maximum min minimum until before after within once twice always never also then there here what which who whom whose where how why customer customer's subscriber partner operator client user bank meter bill'''.split())


def _bare(value):
    return value.strip().strip('"“”\'‘’`*').rstrip('.,;:') if value else ''


def _is_value(value, quoted):
    """Does this look like something to send, and not like the next word of the sentence?"""
    return bool(value) and (quoted and value.lower() not in ('', 'the') or bool(re.search(r'\d|_', value)) and not re.fullmatch(r'(?i)[ymdhs]+', value) or len(value) > 1 and value.isupper() and value.lower() not in _PLAIN or value.lower() in ('true', 'false'))


_MEASURE = re.compile(r'(?i)^\s*(?:-|to\b|or\b|and\b)?\s*(?:(?:numeric|alphanumeric|alphabetic|decimal|random|hex(?:adecimal)?|upper ?case|lower ?case)\s+)?(?:digits?|char\w*|letters?|bytes?|places|positions?|decimals?|days?|hours?|minutes?|seconds?|months?|years?|times|%|percent|chiffres?|caract\w+|d[íi]gitos?|numbers?)\b')


def fixed(text, row=None):
    """The one value that the document gives this field for us: “For Airtel it is 5521”, “Must be 'ONLINE'”, or nothing but the value itself. '' without one."""
    from app.transformations.document_plan import fixed_in
    text, row = str(text or '').strip(), row or {}
    holds = lambda value: not (row.get('type') == 'number' and not re.fullmatch(r'-?\d+(\.\d+)?', value) or row.get('type') == 'boolean' and value.lower() not in ('true', 'false')
                               or row.get('enum') and value not in map(str, row['enum']) or row.get('max_length') and len(value) > row['max_length'])
    for found in _OURS.finditer(text):
        value = _bare(found['value'])
        if _is_value(value, found['value'][:1] in '"“\'‘`*') and holds(value):
            return value
    for found in _FOR_US.finditer(text):
        value = _bare(found['value'])
        if _is_value(value, found['value'][:1] in '"\'') and value == value.upper() and holds(value):
            return value
    said = fixed_in(text, row)
    if said:
        return said
    for found in _ANNOUNCED.finditer(text):
        value = _bare(found['value'])
        if _is_value(value, found['value'][:1] in '"“\'‘`*') and holds(value):
            return value
    for found in _TOLD.finditer(text):
        value, quoted, behind = _bare(found['value']), found['value'][:1] in '"“\'‘`*', found['behind'] or ''
        if re.search(r'(?i)\b(?:when|if|once|unless|where|whether|while|only when)\b[^.;,]{0,40}$', text[:found.start()]):
            continue  # “Returns more when set to true” says what the value does.
        # “Use 1 for cash, 2 for …” and “Send 1 when nothing was chosen” are lists and defaults, and “max 20 characters” is a length.
        if _is_value(value, quoted) and holds(value) and (re.match(r'(?i)\s*(?:for|with)\s+(?:us|airtel)\b', behind) or not re.match(r'(?i)\s*(?:,|/|\||\(|=|:|-|–)?\s*(?:or|ou|for|if|when|where|unless|in case|by default|to|and|pour|si|para|se|quando|lorsque)\b|\s*[/|,]\s*\S', behind)) and not _MEASURE.match(behind) and not re.fullmatch(r'\d+-[a-z]+', value):
            return value
    whole = _bare(re.sub(r'(?i)^(?:string|constant|fixed|value)\s*[:=,-]\s*', '', text))
    if re.fullmatch(r'[A-Z][A-Z0-9]*(?:[_-][A-Z0-9]+)*|[a-z]+(?:_[a-z0-9]+)+|\d{1,6}', whole) and _is_value(whole, False) and whole not in CURRENCIES and not re.fullmatch(r'(?i)[ymdhs]+|ISO.*|MSISDN|UUID|GUID|PIN|OTP|HMAC|N/?A|TBD|STRING|INTEGER|NUMERIC|MANDATORY|OPTIONAL|YES|NO|REQUIRED', whole) and holds(whole):
        return whole
    return ''


_DEFAULTS = [re.compile(one) for one in (
    rf'(?i)\b(?:by\s+default|defaults?\b(?:\s+(?:value|is|to|of))*|par\s+d[ée]faut|por\s+(?:defeito|omiss[ãa]o)|valor\s+padr[ãa]o)\s*(?:is|to|=|:|,|c[’\']est|é)?\s*(?P<value>{_VALUE})',
    rf'(?i)(?P<value>{_VALUE})\s+(?:by\s+default|is\s+the\s+default|as\s+(?:the\s+)?default|par\s+d[ée]faut|por\s+(?:defeito|omiss[ãa]o))\b',
    rf'(?i)\b(?:send|use|enter|put|pass|set(?:\s+to)?|leave|mettre|envoyer|usar|enviar)\s+(?P<value>{_VALUE})\s*,?\s*(?:when|if|where|in\s+case|for\s+unknown|otherwise|unless|si|se|quando)\b[^.;\n]{{0,40}}\b(?:no|not|nothing|none|unknown|empty|missing|without|absent|aucun|pas|n[ãa]o|nenhum)\b',
    rf'(?i)(?P<value>{_VALUE})\s*,?\s*(?:when|if|where|in\s+case)\s+(?:there\s+(?:is|are)\s+(?:none|no\b|nothing)|(?:it\s+is\s+)?(?:not\s+(?:known|given|applicable|available|used|chosen)|unknown|none|empty)|nothing\b[^.;\n]{{0,25}}|no\s+\w+)',
    rf'(?i)\b(?:when|if)\s+(?:there\s+is\s+none|(?:it\s+is\s+)?(?:not\s+(?:known|given|applicable|available|used|chosen)|unknown|none|empty))\s*,?\s*(?:send|use|enter|put|pass|set(?:\s+to)?|leave)?\s*(?P<value>{_VALUE})',
    rf'(?i)\botherwise\s+(?:send|use|enter|put|pass|set(?:\s+to)?|leave|it\s+is)?\s*(?P<value>{_VALUE})')]


def default(text):
    """The value that the document wants where there is nothing to send: “1 by default”, “0 when there is none”. None without one, '' for leaving it empty."""
    text = str(text or '')
    for pattern in _DEFAULTS:
        for found in pattern.finditer(text):
            value, quoted = _bare(found['value']), found['value'][:1] in '"“\'‘`*'
            if _MEASURE.match(text[found.end('value'):]):
                continue  # “Default: 90 days from today” is a span of time.
            if value.lower() in ('empty', 'blank', 'null', 'vide', 'vazio') or value.lower() == 'it' and re.search(r'(?i)leave it (?:empty|blank|out)', text):
                return ''
            if value and value.lower() not in _PLAIN - {'none'} and (quoted or _is_value(value, False) or re.fullmatch(r'[a-z]{2}', value) or re.fullmatch(r'-?\d+(?:\.\d+)?', value) or value.lower() in ('true', 'false', 'y', 'n')):
                return value
    return None


# ------------------------------------------------------------------ how it is written

_SHAPE = re.compile(r'(?<![\w])(?P<plus>\+|00)?(?P<lead>\d{0,4}|CC|cc|C{2,3})(?P<rest>[Xx]{5,}|[Nn]{6,}|#{6,}|7[Xx]{5,}|(?:[XxNn#]{2,4}[ -]?){2,4})(?![\w])')
_WITHOUT_PLUS = re.compile(r'(?i)\b(?:without|no|not?|excluding|omit(?:ting)?|sans|sem)\s+(?:the\s+|a\s+|le\s+(?:signe\s+)?|o\s+(?:sinal\s+)?)?(?:leading\s+)?(?:\+|["\'“”]\+["\'“”]|plus)|\bdigits only\b')
_WITH_PLUS = re.compile(r'(?i)(?:\b(?:with|starting with|including|preceded by|prefixed (?:with|by)|avec|com)\s+(?:the\s+|a\s+|le\s+(?:signe\s+)?|o\s+(?:sinal\s+)?)?(?:leading\s+)?(?:\+|["\'“”]\+["\'“”]|plus\b))|\bE\.?\s?164\b')
_WITHOUT_CODE = re.compile(r'(?i)\b(?:without|no|excluding|omit(?:ting)?|not including|sans|sem)\s+(?:the\s+|a\s+|any\s+|l[’\']|o\s+)?(?:(?:leading\s+zero|0)\s+(?:and|or|nor)\s+(?:without\s+)?(?:the\s+)?)?(?:country|dial(?:ling|ing)?|international|area)?\s*(?:code|prefix|indicatif|indicativo|c[óo]digo do pa[íi]s)\b')
_WITH_CODE = re.compile(r'(?i)\binternational\s+(?:format|number|form|notation)\b|\b(?:with|including|incl\.?|includes|starting with|starts with|begins with|beginning with|prefixed (?:with|by)|preceded by|plus|and|after|avec|com|y compris)\s+(?:the\s+|its\s+|l[’\']|o\s+)?(?:country|dial(?:ling|ing)?|international|\d{3})\s*(?:code|prefix|dial(?:ling|ing) code)?\b|\bcountry\s+code\s+(?:first|included|and\s+number)|\bformat\s+international|\bformato\s+internacional|\b(?:avec|com)\s+(?:l[’\']|o\s+)?(?:indicatif|indicativo)|\b12[- ]digits?\b|\btwelve digits?\b|\b12 chiffres')
_NO_ZERO = re.compile(r'(?i)\b(?:without|no|excluding|omit(?:ting)?|drop|remove|sans|sem)\s+(?:the\s+|a\s+|le\s+|o\s+)?(?:(?:country|dial(?:ling|ing)?)\s+code\s+(?:and|or|nor)\s+(?:without\s+)?(?:the\s+)?)?(?:leading\s+|first\s+|initial\s+|premier\s+)?(?:zero|0|z[ée]ro)\b|\b(?:9|nine)[- ]digits?\b|\b9 chiffres|\bneuf chiffres')
_LOCAL = re.compile(r'(?i)\b(?:national|local|domestic)\s+(?:format|number|form|notation)\b|\bformat\s+(?:national|local)|\bformato\s+(?:nacional|local)|\b(?:with|including|starting with|starts with|begins with|avec|com)\s+(?:the\s+|a\s+|le\s+|o\s+)?(?:leading\s+)?(?:zero|0\d{0,2}|z[ée]ro)\b|\bstart\w*\s+with\s+0\d{0,2}\b|\b(?:10|ten)[- ]digits?\b|\b10 chiffres|\bdix chiffres')


def phone_form(text, value='', country=''):
    """(how a phone number starts, its country code): '+', '', '0' or 'national' as in conversions.phone_style. None when neither the text nor an example says so."""
    dial = places.COUNTRIES[country][2] if country in places.COUNTRIES else ''
    said = str(text or '')
    for found in [value] if value not in ('', None) else re.findall(r'(?<![\w.])(?:\+|00)?\d{9,14}(?![\w])', said):
        # 255682XXXXXX and 255682***678: a part of an example is often hidden.
        style = phone_style(re.sub(r'(?i)[x*#]', '0', found) if isinstance(found, str) and re.fullmatch(r'(?i)\+?\d{3,}[\dx*#]*', found) else found)
        if style and style[0] == 'national' and len(re.sub(r'\D', '', str(found))) > 10:
            return '', dial  # Longer than any number without its country code, which is one that Airtel does not work in.
        if style:
            return style[0], style[1] or dial
    shape = _SHAPE.search(said)
    if shape and not re.search(r'(?i)[ymdhs]{4}', shape[0]):
        lead, long = shape['lead'], len(re.sub(r'[^XxNn#7]', '', shape['rest']))
        if lead.startswith('0') and not shape['plus']:
            return '0', dial
        if lead.isdigit() and lead and next((code for code in places.BY_DIAL if lead.startswith(code)), ''):
            return ('+' if shape['plus'] == '+' else ''), next(code for code in places.BY_DIAL if lead.startswith(code))
        if shape['plus'] or lead.upper().startswith('C'):
            return ('+' if shape['plus'] == '+' else ''), dial
        if long == 9 or lead == '7':
            return 'national', dial
    starts = re.search(r'(?i)\b(?:start\w*|begin\w*|commen[cç]\w*|come[cç]\w*)\s+(?:with|by|par|com|por)\s+["\'“]?(\+)?([1-9]\d{1,2})\b', said)
    if starts and starts[2] in places.BY_DIAL:
        return starts[1] or '', starts[2]
    if _NO_ZERO.search(said) and not (_WITH_CODE.search(said) and not _WITHOUT_CODE.search(said)):
        return 'national', dial
    if _WITHOUT_CODE.search(said):
        return ('national' if _NO_ZERO.search(said) else '0'), dial
    if _WITHOUT_PLUS.search(said):
        return '', dial
    if _WITH_PLUS.search(said):
        return '+', dial
    if _LOCAL.search(said) and not _WITH_CODE.search(said):
        return '0', dial
    if _WITH_CODE.search(said):
        return '', dial
    return None


def phone_conversion(form, ours, country=''):
    """The conversion that turns our phone numbers into this form, '' when they are that already, None when the country code is not known."""
    start, code = form
    style = phone_style(ours) or ('0', '')
    code = code or style[1] or (places.COUNTRIES[country][2] if country in places.COUNTRIES else '')
    if start in ('+', '', '00') and not code:
        return None
    if start == style[0] and start in ('0', 'national'):
        return ''
    # Our own requests come with and without the country code, so what is written takes both.
    lead = {'+': '+' + code, '00': '00' + code, '': code, '0': '0', 'national': ''}[start]
    return f'phone:{lead}' + (f'/{code}' if code and not lead.endswith(code) else '')


_NUMERIC = re.compile(r'(?i)\bnum[ée]ri(?:c|que|co)\b|\b(?:3|three)[- ]digits?\b|\bISO\s*4217\s*(?:number|num)|\bcode num')
_THREE = re.compile(r'(?i)\balpha-?\s?3\b|\b(?:3|three|trois|tr[êe]s)[- ](?:letters?|char\w*|lettres|letras)\b|\bISO[- ]?3\b')
_DIALS = re.compile(r'(?i)\bdial\w*\b|\bcalling code\b|\bphone (?:code|prefix)\b|\bindicatif\b|\bindicativo\b|\bprefix\b')
_NAMED = re.compile(r'(?i)\b(?:full )?name of (?:the )?country\b|\bcountry name\b|\bnom du pays\b|\bnome do pa[íi]s\b')


def currency_form(text, value=''):
    """'currency:number' when the partner wants 404 and not KES."""
    shown = str(value or '').strip()
    if re.fullmatch(r'\d{3}', shown):
        return 'currency:number'
    return 'currency:number' if not shown and _NUMERIC.search(str(text or '')) or not shown and re.search(r'(?<!\d)(?:' + '|'.join(places.CURRENCY_NUMBERS.values()) + r')(?!\d)', str(text or '')) and not _MONEY.search(str(text or '')) else 'lower' if shown and shown.islower() else ''


_MONEY = re.compile(r'\b(?:' + '|'.join(CURRENCIES) + r')\b')


def country_form(text, value='', leaf=''):
    """The conversion that turns UG into what the partner takes: KEN, 404, 254 or Kenya. '' for two letters."""
    shown, said = str(value or '').strip(), str(text or '')
    example = shown or document_formats.example(said)
    if _DIALS.search(said) or re.search(r'(?i)dial|calling|prefix', leaf):
        return 'country:dial'
    if re.fullmatch(r'[A-Z]{3}', example) or re.fullmatch(r'[a-z]{3}', example) and example.upper() in {found[0] for found in places.COUNTRIES.values()} or not example and _THREE.search(said):
        return 'country:alpha3'
    if re.fullmatch(r'\d{3}', example):
        return 'country:dial' if example in places.BY_DIAL and example not in {found[1] for found in places.COUNTRIES.values()} else 'country:number'
    if not example and _NUMERIC.search(said):
        return 'country:number'
    if example in {found[3] for found in places.COUNTRIES.values()} or not example and _NAMED.search(said):
        return 'country:name'
    return 'lower' if re.fullmatch(r'[a-z]{2}', example) else ''


# ------------------------------------------------------------------ all of it

@dataclass
class Sense:
    """What a document says about a field."""
    part: str = ''                 # What it is, as field_reader names it.
    chance: float = 0.0
    text: str = ''
    codes: dict = field(default_factory=dict)
    fixed: str = ''
    default: str | None = None
    ranked: tuple = ()
    told: bool = False             # Does the description say more than the name? “Meter number” for meterNumber does not.
    against: str = ''              # What the name says it is, or the description, where the two do not agree. Then somebody has to look.
    closed: bool = False           # Does it only take the values that are listed?
    other: bool = False            # Is it the ID or the name of a thing that is no part of a payment?

    @property
    def unclear(self):
        """Why somebody has to look at what fills it. '' without a reason."""
        return 'That does not fit its name' if self.against else 'That can be the one of something else' if self.other else ''

    def quote(self):
        return f'The document says: “{" ".join(self.text.split()).rstrip(".")[:120]}”'


# Words for the one who gets it, and for the one who pays.
_GETS = {'receiver', 'recipient', 'beneficiary', 'destination', 'payee', 'creditor', 'friend', 'credited', 'topped', 'recharged', 'recharge', 'topup', 'destinataire', 'beneficiaire', 'beneficiario', 'destinatario', 'recarregar', 'recharger'}
_GIVES = {'payer', 'sender', 'debtor', 'debit', 'debited', 'source', 'charged', 'pay', 'paying', 'paid', 'originator', 'depositor', 'buyer', 'expediteur', 'payeur', 'remetente', 'pagador'}


_WORKED = {'yes', 'y', 'oui', 'sim', 'accepted', 'found', 'accp', 'ok', 'success', 'successful', 'succeeded', 'succes', 'sucesso', 'ack', 'true'}
_NOT_WORKED = {'no', 'n', 'non', 'nao', 'rejected', 'declined', 'missing', 'not_found', 'rjct', 'error', 'fail', 'failed', 'failure', 'nok', 'ko', 'nack', 'echec', 'erro', 'falha', 'false', 'unsuccessful'}


def receives(path, text):
    """Does this belong to the one who gets the money or the goods, and not to the one who pays? The description says it, or what is around the field."""
    for said in (set(tokens(text)), {word for part in path if not isinstance(part, int) for word in words(str(part))}):
        if bool(said & _GETS) != bool(said & _GIVES):
            return bool(said & _GETS)
    return False


FAMILIES = {'request': (('phone', ('receiver phone',)), ('amount', ('total with fee', 'amount due')), ('customer name', ())), 'response': (('phone', ('receiver phone',)),)}


def certain(sense, value, path=()):
    """Is a reading beyond doubt: likely by itself, or likely and the example is of that kind too?"""
    if sense.chance >= .9:
        return True
    kind = kind_of(value, path) if value not in (None, '') else ''
    return sense.chance >= .7 and {'phone': 'phone', 'receiver phone': 'phone', 'date': 'date', 'currency': 'currency', 'amount': 'number', 'email': 'email'}.get(sense.part) == kind != ''


# What our own fields can be about. “Unique identifier of a program” has the words of a reference, and is one of something else.
_ABOUT_US = {'reference': (roles.EVENT | roles.MOVEMENT | roles.SYSTEMS | roles.AROUND_EVENT) - {'party'} | {'order', 'call', 'vend', 'debit', 'credit', 'refund', 'retry', 'client', 'caller', 'posting', 'entry', 'us', 'settlement', 'repayment', 'transaccao', 'operacao', 'trace', 'audit', 'retrieval', 'money', 'phone', 'note', 'voucher', 'integrator', 'third', 'BRAND'},
             'account': roles.THING | {'employer', 'candidate', 'declaration', 'factura', 'exam', 'index', 'payment', 'policyholder', 'demand', 'phone', 'BRAND', 'member', 'client', 'payer', 'person', 'owner', 'holder', 'resident', 'guest', 'employee', 'farmer', 'pupil', 'learner', 'who', 'iuc', 'sim', 'line', 'kit', 'device', 'card', 'stand', 'fund', 'saving', 'savings', 'wallet', 'company', 'school', 'merchant', 'party', 'household', 'applicant', 'citizen', 'insured', 'borrower', 'player', 'donor', 'depositor'},
             'customer name': {'customer', 'subscriber', 'consumer', 'client', 'payer', 'sender', 'user', 'person', 'holder', 'owner', 'account', 'member', 'student', 'pupil', 'learner', 'patient', 'tenant', 'taxpayer', 'policy', 'borrower', 'insured', 'farmer', 'passenger', 'player', 'donor', 'resident', 'employee', 'citizen', 'applicant', 'household', 'guest', 'beneficiary', 'receiver', 'recipient', 'depositor', 'buyer', 'meter', 'card', 'individual', 'payee', 'debtor', 'creditor', 'who', 'full', 'name', 'contact', 'driver', 'parent', 'child', 'contributor', 'shopper', 'cardholder', 'initiator', 'wallet', 'counterparty', 'bill', 'invoice', 'order', 'payor', 'paying', 'party', 'policyholder', 'employer', 'personne', 'estudante', 'titulaire', 'titular', 'family', 'first', 'last', 'middle', 'given'}}
_ID_WORDS = {'id', 'identifier', 'identification', 'number', 'name', 'reference', 'code', 'key'}
_PLAIN = {'unique', 'serial', 'valid', 'full', 'registered', 'internal', 'external', 'own', 'new', 'main', 'primary', 'local', 'global', 'official', 'assigned', 'generated', 'specific', 'same', 'correct', 'only', 'long', 'short', 'sequence', 'sequential', 'numeric', 'alphanumeric', 'random', 'actual', 'given', 'BRAND', 'your', 'its', 'globally', 'distinct', 'thi', 'following', 'votre', 'sua', 'vossa', 'unica', 'digit', 'character', 'letter'}
_ABOUT_US['partner reference'] = _ABOUT_US['reference'] | {'biller', 'provider', 'receipt', 'host', 'ledger', 'book', 'booking', 'ticket', 'permit', 'token', 'record', 'certificate', 'renewal', 'payout', 'document', 'cover', 'journal', 'folio', 'approval', 'authorisation', 'authorization', 'insurer', 'company', 'reservation', 'utility'}


def _of_something_else(part, text, known, leaf=''):
    """Is it the ID or the name of a thing that is no part of a payment, such as “ID of the billing profile”?"""
    if part not in _ABOUT_US:
        return False
    if not text and part == 'customer name':
        around = set(words(leaf)) - {'name', 'names', 'full', 'nom', 'nome'}
        return bool(around) and around <= known and not around & _ABOUT_US[part]  # paramName, groupName
    head, join, whose, *_ = field_reader._phrases(text, known)
    if not set(head) & _ID_WORDS:
        return False
    if join in ('of', 'du', 'de', 'des', 'da', 'do') and whose:
        return not (set(whose) | set(head) - _ID_WORDS - _PLAIN) & _ABOUT_US[part]
    # “Billing profile id”: what stands right before the word is what it is the ID of.
    head = head[:max(i for i, word in enumerate(head) if word in _ID_WORDS)]
    while head and (head[-1] in _ID_WORDS | _PLAIN or head[-1].isdigit()):
        head.pop()
    return bool(head) and head[-1] in known and head[-1] not in _ABOUT_US[part] and head[-2:] != ['third', 'party']


# Which part of a list is wanted.
_PAGES = {'skip', 'limit', 'offset', 'page', 'pagesize', 'perpage', 'pageno', 'pagenumber', 'pageindex', 'maxresults', 'firstresult', 'firstposition', 'resultsperpage', 'itemsperpage'}
# In a document of the partner, your system is ours.
_FROM_US = re.compile(r'(?i)\b(?:from|in|of|by) your (?:own )?(?:system|application|app|platform|side|database|books?|records?)\b')


def of(path, row, value='', side='request', by=None):
    """The Sense of a field. row: its line of the field table: name, description, type, enum; by: a reader that was taught more."""
    text = str(row.get('description') or '')
    if not re.search(r'[^\W_]', re.sub(r'(?i)\b(?:optional|mandatory|required|not|string|integer|number|boolean|object|nullable|defaults? to|null)\b', '', text)):
        text = ''  # “_[optional]_” says nothing about what it is.
    value = '' if value == 'REDACTED' else value  # What the plan has hidden is no example.
    ranked = tuple((by or reader()).read(path, text, value, row.get('type') or '', side))
    if ranked[0][1] < .9 and document_formats.date_pattern(text) and len(re.sub(r"(?i)[ymdhs:./\-\s'tz]|format|time|date", '', text)) <= 6:
        ranked = (('date', .95), *(pair for pair in ranked if pair[0] != 'date'))  # “MMDDYYHHMMSS” and nothing else.
    enum, leaf = row.get('enum') or (), str(next((p for p in reversed(tuple(path)) if not isinstance(p, int)), ''))
    listed = codes(text, enum)
    if listed and not enum and sum(set(value.lower().split()) <= _KINDS for value in listed) * 2 > len(listed) and not re.search(r'(?i)\b(?:type|kind|sort|mode|method|category)\b', f'{leaf} {text}'):
        listed = {}  # “Phone number or bank account” says what can be in it. It is no list of values.
    for whole, alike in FAMILIES[side]:
        # Whose phone it is changes little about what fills it.
        if ranked[0][0] in (whole, *alike):
            ranked = ((ranked[0][0], sum(chance for part, chance in ranked if part in (whole, *alike))), *ranked[1:])
    outcomes = {value.lower() for value in listed} if side == 'response' else set()
    if outcomes & _WORKED and outcomes & _NOT_WORKED and ranked[0][0] not in ('result code', 'payment state'):
        ranked = (('result code', .95), *(pair for pair in ranked if pair[0] != 'result code'))  # “Status of the account validation (OK, ERROR)” says how the call went.
    if ranked[0][0] == 'account' and re.search(r'(?i)\bmsisdn\b', text) and not re.search(r'(?i)\b(?:or|and|/)\s+(?:the\s+)?msisdn\b|\bmsisdn\s*(?:or|and|/|,)|\b(?:not|no|without)\b[^.]{0,20}\bmsisdn', text):
        ranked = (('phone', max(ranked[0][1], .9)), *ranked)  # “Account number (msisdn) of the payer”
    if leaf.lower().replace('_', '') in _PAGES:
        ranked = (('count', .95), *(pair for pair in ranked if pair[0] != 'count'))
    if side == 'request' and ranked[0][0] in ('account', 'earlier value', 'something else') and _FROM_US.search(text) and re.search(r'(?i)\bunique|\bnever (?:used|repeated)|\bduplicate', text) and not re.search(r'(?i)\b(?:customer|user|subscriber|member|payer|client|student)s?\b', text):
        ranked = (('reference', max(ranked[0][1], .9)), *(pair for pair in ranked if pair[0] != 'reference'))  # “The invoice reference from your system. It must be unique”
    if ranked[0][0] in ('phone', 'receiver phone'):
        ranked = (('receiver phone' if receives(path, text) else ranked[0][0], ranked[0][1]), *ranked[1:])
    bare = lambda said: re.sub(r'[\W_]', '', unicodedata.normalize('NFKD', said)).lower()
    return Sense(ranked[0][0], ranked[0][1], text, listed, fixed(text, row) if side == 'request' else '', default(text) if side == 'request' else None, ranked[:3], bool(text) and bare(text) != bare(leaf), closed=len(enum) > 1,
                 other=_of_something_else(ranked[0][0], text, (by or reader()).known, leaf))
