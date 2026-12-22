"""What in a template belongs to one country, and what it is in another: the currency, the dialling code, the country itself, its time.

Only texts are changed, never the names of fields, and only where it is clear what they mean. A word that merely looks like a country,
such as “ne” in a French sentence, stays. What cannot be decided here is said, so that a person looks at it.
"""
import re
from collections import Counter

from app.biller_ai import countries

# A text without spaces: between quotes, or between two tags. The name of a field, which a colon follows, is not one.
WORD = re.compile(r'''(?<=["'>])([^\s"'<>{}$]{1,300})(?=["'<$]|$)(?!["']\s*:)''')
# The pattern in ?matches("^2547\\d{8}$") and ?replace("^254", "", "r").
RULE = re.compile(r'''(\?(?:matches|replace|split)\(\s*(["']))((?:(?!\2)[^\\]|\\.)*)\2''')
CURRENCY = r'(?i:currency|ccy|curr|devise|monnaie)'
COUNTRY = r'(?i:country|pays|nation)'


def _like(new, old):
    """The new word in the capitals of the old one."""
    return new.upper() if old.isupper() else new.lower() if old.islower() else new


def _pieces(text, one, two, note):
    """ke, KE, KEN and Kenya as a part of their own in a text such as airtel-ke, /ke/pay or AIRTEL_KE."""
    names = {one: two, countries.FACTS[one][1]: countries.FACTS[two][1], countries.name(one): countries.name(two)}
    for old, new in names.items():
        def change(match):
            if len(old) == 2 and not (match[0].isupper() or match[0].islower()) or len(old) == 3 and not match[0].isupper():
                return match[0]
            note(match[0], _like(new, match[0]) if len(old) <= 3 or match[0].islower() or match[0].isupper() else new)
            return _like(new, match[0]) if len(old) <= 3 or match[0].islower() or match[0].isupper() else new
        text = re.sub(rf'(?i)(?<![a-z0-9]){re.escape(old)}(?![a-z0-9])', change, text)
    # AIRTELKE is written as one word.
    return re.sub(rf'(?i)(airtel)({one}|{countries.name(one)})(?![a-z0-9])', lambda m: (note(m[2], _like(two if len(m[2]) == 2 else countries.name(two), m[2])), m[1] + _like(two if len(m[2]) == 2 else countries.name(two), m[2]))[1], text)


def adapt(text, one, two, sample=False):
    """(the text for country two, {(before, after): how often}). sample: it holds data, so whole phone numbers and amounts of money are in it."""
    seen = Counter()
    if not text or one == two:
        return text, seen
    def note(before, after):
        if before != after:
            seen[(before, after)] += 1
    (dial, _, land, money, zone, hours), (dial2, _, land2, money2, zone2, hours2) = countries.FACTS[one], countries.FACTS[two]
    currency, currency2 = countries.OPCOS[one][1], countries.OPCOS[two][1]
    def swap(pattern, after, text, before=None):
        def change(match):
            note(before or match[0], after)
            return after
        return re.sub(pattern, change, text)
    # A currency is written in capitals, and never the last part of a path such as body.KES.
    text = swap(rf'(?<![\w.$-]){currency}(?![\w-])(?!["\']\s*:)', currency2, text)
    text = swap(re.escape(zone), zone2, text)
    if hours != hours2:
        text = re.sub(rf'\b(GMT|UTC)\+0?{hours}(:?00)?(?!\d)', lambda m: (note(m[0], after := f'{m[1]}+{hours2:02d}{m[2]}' if m[2] else f'{m[1]}+{hours2}'), after)[1], text)
        text = re.sub(rf'(?<=[\d}}])\+0{hours}(:?)00(?=["\'<])', lambda m: (note(m[0], after := f'+0{hours2}{m[1]}00'), after)[1], text)
    # +254, 00254, "254" and ^(\+?254|0) are the dialling code. 254 in the middle of a number is not.
    text = re.sub(rf'(?<!\d)(\+|00){dial}', lambda m: (note('+' + dial, '+' + dial2), m[1] + dial2)[1], text)
    def dialled(match):
        word = match[1]
        rule = re.search(r'[\^|]|\\\\?d|\[\d', word)
        new = re.sub(rf'(?<!\d){dial}' + ('' if rule else r'$'), dial2, word) if rule or word == dial else word
        if new != word:
            note('+' + dial, '+' + dial2)
        return new
    text = WORD.sub(dialled, text)
    text = RULE.sub(lambda m: m[1] + re.sub(rf'(?<!\d){dial}', lambda _: (note('+' + dial, '+' + dial2), dial2)[1], m[3]) + m[2], text)
    # ISO 8583 and some others write currencies and countries as numbers.
    for named, old, new in ((CURRENCY, money, money2), (COUNTRY, land, land2)):
        text = re.sub(rf'(["\']?[\w.-]*{named}[\w.-]*["\']?\s*[:=]\s*["\']?|<[\w:]*{named}[\w]*>){old}(?!\d)', lambda m: (note(old, new), m[1] + new)[1], text)
    text = re.sub(rf'(?m)(^\s*49=|["\']49["\']\s*:\s*["\']?){money}(?!\d)', lambda m: (note(money, money2), m[1] + money2)[1], text)
    if sample:
        text = re.sub(rf'(?<![\d.]){dial}(\d{{7,10}})(?![\d.])', lambda m: (note('+' + dial, '+' + dial2), dial2 + m[1])[1], text)
    return WORD.sub(lambda m: _pieces(m[1], one, two, note), text), seen


def address(url, one, two):
    """(the address for country two, was it changed). It is a guess that a person looks at."""
    if not url or one == two:
        return url, False
    changed = []
    new = _pieces(url, one, two, lambda before, after: changed.append(before))
    return new, bool(changed) and new != url


def doubts(text, two):
    """What a person should look at in a text that was adapted to country two, besides the texts that are left."""
    found = []
    dial = countries.FACTS[two][0]
    # Which digits follow the dialling code is different in every country.
    for rule in dict.fromkeys(m[3] for m in RULE.finditer(text or '') if re.search(rf'(?<!\d){dial}[\d\[(]', m[3])):
        found.append(f'It checks phone numbers with {rule.replace(chr(92) * 2, chr(92))}. Make sure that this fits {countries.name(two)}.')
    return found[:4]


SAID = r'''[^"'<>${}\n]*'''


def left(text, one, two):
    """Texts that still speak of the country, with what they may have to say: {'Kenya Power bill': 'Uganda Power bill'}. It can be the name of a company, so a person decides."""
    name = re.escape(countries.name(one))
    found = re.findall(rf'''(?i)(?<=["'>])({SAID}(?<![a-z]){name}(?![a-z]){SAID})(?=["'<$])''', text or '')
    return {said: re.sub(rf'(?i)(?<![a-z]){name}(?![a-z])', lambda m: _like(countries.name(two), m[0]) if m[0].isupper() or m[0].islower() else countries.name(two), said) for said in dict.fromkeys(f.strip() for f in found)}


def say(text, instead, note):
    """Texts written differently by a person. Only whole texts of the output are replaced: no names of fields and no code."""
    for before, after in instead.items():
        text, count = re.subn(rf'''(?<=["'>])(\s*){re.escape(before)}(\s*)(?=["'<$])(?!["']\s*:)''', lambda m: m[1] + after + m[2], text)
        if count and before != after:
            note(before, after, count)
    return text
