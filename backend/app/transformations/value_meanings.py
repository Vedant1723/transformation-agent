"""Finds what a document says about the values of a field, wherever it says it, and what that means for us.

A partner explains the values of a result in the description of the field, in a sentence below it, in a list or in a table at the end. He writes 2000 to 2999 for a
whole range and “codes that start with S” for a family. What the example shows is known, so it is known what a value of this field looks like: that is what is looked for.
What stands beside a value is read by outcome_reader.
"""
import re

from app.transformations import outcome_reader
from app.transformations.document_payloads import canonical

SURE, MAYBE = .85, .6
# Words in capitals that are no values.
_NO_VALUE = set('HTTP HTTPS API APIS SMS URL URI ID IDS JSON XML ISO SOAP REST UTC GMT PIN USSD OTP NB NOTE TODO UTF MSISDN GET POST PUT PATCH DELETE OR AND IF THE A AN IN IS TO OF UUID MNO KYC UAT CSV PDF ERP SQL DB TLS SSL VAT TAX NULL'.split())
_LEAD = re.compile(r"(?i)^[\s:=–—\-,;|→>()\[\]\"“”'`]*(?:(?:it |this |that |which )?(?:means?|is|are|stands? for|indicates?|says|signifies|tells|when|if|for|on|where|once|as|in case|meaning(?: that)?|quand|lorsque|si|signifie|veut dire|quando|se|significa|indica|is sent when|is returned when|is given when)(?:\s+that)?\b[\s:]*)*")
_TRAIL = re.compile(r"(?i)[\s:=–—\-,;|→(\[\"“”'`.]*(?:\b(?:and|or|et|ou|e|while|but|whereas|the value|values?|codes?|is|a|an)\b[\s:=–—\-,;|(\"“'`]*)*$")
_RANGE = re.compile(r'(?i)(?<![\w.])(?:from |between |de )?(?P<low>\d{1,6})\s*(?:to|-|–|—|until|till|through|thru|up to|and(?= \d+ ?(?:=|:|mean|is|are))|\.\.\.?|à|a|até)\s*(?P<high>\d{1,6})(?![\w.]*\d)')
_ABOVE = re.compile(r'(?i)(?<![\w.])(?:(?P<low>\d{2,6})\s*(?:and|or|et|ou|e)\s*(?:above|higher|over|more|up|greater|plus|mais|acima|au-dessus)|(?:from|above|over|>=|≥|à partir de|a partir de)\s*(?P<from>\d{2,6})(?:\s*(?:on|onwards?|upwards?|up))?)')
_CLASS = re.compile(r'(?<![\w.])(?P<head>\d)(?P<rest>[xX*]{1,5}|\*)(?![\w])')
_STARTS = re.compile(r'(?i)(?:(?:all |any |every )?(?:codes?|values?|results?|numbers?|those|ones|everything|anything|statuses|états?|codigos?|códigos?)\s+)?(?:that |which |qui |que )?(?:start(?:s|ing)?|begin(?:s|ning)?|commen[cç]\w*|começ\w*|prefix\w*)\s+(?:with|by|par|com|por)\s+(?:the letters? |an? |la lettre |a letra )?["“\'`]?(?P<head>[A-Za-z0-9]{1,5})["”\'`]?')
_FAMILY = re.compile(r'(?<![\w.])(?P<head>[A-Z]{1,3}|\d{1,3})(?P<rest>\*|[xXnN#]{2,5}|nnn?)(?!\w)')


def kind_of(value):
    """How a value of the field looks: that of its example."""
    if isinstance(value, bool):
        return 'flag'
    text = str(value if value is not None else '').strip()
    if not text:
        return ''
    if re.fullmatch(r'-?\d{1,6}', text):
        return 'number'
    if re.fullmatch(r'[A-Z]', text):
        return 'letter'
    if re.fullmatch(r'[A-Z]{1,5}[-_.]?\d{1,6}', text):
        return 'code'
    if re.fullmatch(r'[A-Z][A-Z0-9]*(?:[_ -][A-Z0-9]+)*', text):
        return 'capitals'
    if re.fullmatch(r"[A-Za-zÀ-ÿ][\w'À-ÿ-]*(?: [\w'À-ÿ-]+){0,3}", text) and len(text) <= 40:
        return 'word'
    return ''


def _tokens(text, kind, shown):
    """[(start, end, value)] of what can be a value of this kind in a text."""
    quoted = r'(?:"([^"\n]{1,40})"|“([^”\n]{1,40})”|`([^`\n]{1,40})`|\*\*([^*\n]{1,40})\*\*|(?<!\w)\'([^\'\n]{1,40})\'(?!\w)|‘([^’\n]{1,40})’)'
    # A word is a value where it is quoted like the one of the example, and in a list: yes / no / later.
    inside = [(m.start(), m.end(), next(filter(None, m.groups()))) for m in re.finditer(quoted, text)]
    if kind == 'word':
        same = [one for one in inside if kind_of(one[2]) in ('word', 'letter', 'capitals')]
        if any(one[2].lower() == str(shown).lower() for one in same) and len(same) > 1:
            return same
        some = [one.strip(' .') for one in re.split(r'\s*[/|,]\s*|\s+(?:or|and|ou|et|e)\s+', re.sub(r'\([^()]*\)', '', text))]
        some = [one for one in some if re.fullmatch(r"[A-Za-zÀ-ÿ][\w'-]*(?: [\w'-]+)?", one)]
        listed = {one for one in some if len(one) <= 30} if any(one.lower() == str(shown).lower() for one in some) and len(some) > 1 else set()
        # “taken - on the loan, parked - somebody looks at it”, one below the other as well.
        told = {m[1] for m in re.finditer(r"(?:^|[,;:|\n(•*-]\s*|\b(?:or|and|ou|et)\s+)([A-Za-z][\w-]*)\s*(?:=|:|–|—|\s-\s|\()", text)}
        listed |= told if {one.lower() for one in told} & {str(shown).lower()} and len(told) > 1 else set()
        return [(m.start(), m.end(), m[0]) for one in listed for m in [re.search(rf'(?<![\w]){re.escape(one)}(?![\w])', text)] if m]
    pattern = {'number': rf'(?<![\w.,/-])-?\d{{1,6}}(?![\w]|[.,/]\d|%)', 'letter': r'(?<![\w.])[A-Z](?![\w.\'’-])', 'code': r'(?<![\w.])[A-Z]{1,5}[-_.]?\d{1,6}(?![\w])',
               'capitals': r"(?<![\w.])[A-Z][A-Z0-9]+(?:[_-][A-Z0-9]+)*(?:(?<=[A-Z]) (?=[A-Z]{2})[A-Z]+)*(?![\w'’])", 'flag': r'(?i)(?<!\w)(?:true|false)(?!\w)'}.get(kind)
    if not pattern:
        return []
    free = [(m.start(), m.end(), m[0]) for m in re.finditer(pattern, text)]
    if kind == 'capitals':
        free = [one for one in free if one[2] not in _NO_VALUE or one[2] == str(shown)]
    if kind == 'flag':
        free = [(a, b, value.lower()) for a, b, value in free]
    if kind == 'number' and str(shown).startswith('0') and len(str(shown)) > 1:
        free = [one for one in free if len(one[2]) == len(str(shown))]
    taken = [(m.start(), m.end()) for pattern in (_RANGE, _ABOVE, _CLASS) for m in pattern.finditer(text)] if kind == 'number' else []
    return [one for one in free if not any(a <= one[0] < b for a, b in taken)]


def _families(text, kind):
    """[(start, end, {from, to} or {starts})] of the ranges and the prefixes."""
    found = []
    if kind == 'number':
        for m in _RANGE.finditer(text):
            if int(m['low']) < int(m['high']) and len(m['low']) <= len(m['high']) and int(m['high']) - int(m['low']) >= 2:
                found.append((m.start(), m.end(), {'from': int(m['low']), 'to': int(m['high'])}))
        for m in _ABOVE.finditer(text):
            if not any(a <= m.start() < b for a, b, _ in found):
                found.append((m.start(), m.end(), {'from': int(m['low'] or m['from'])}))
        for m in _CLASS.finditer(text):
            size = 10 ** len(m['rest']) if m['rest'] != '*' else 0
            found.append((m.start(), m.end(), {'from': int(m['head']) * size, 'to': int(m['head']) * size + size - 1} if size else {'starts': m['head']}))
    if kind in ('code', 'number', 'capitals'):
        for m in _STARTS.finditer(text):
            found.append((m.start(), m.end(), {'starts': m['head']}))
        if kind != 'number':
            found += [(m.start(), m.end(), {'starts': m['head']}) for m in _FAMILY.finditer(text)]
    return found


def _clean(text):
    text = re.sub(r'(?i)[\s,;.(]*\b(?:any|every|all|an?)?\s*(?:other|others|anything else|everything else|else|otherwise|autres?|outros?)\b(?: (?:codes?|values?|numbers?|one))?\s*(?:=|:|is\b|are\b|means?\b|[–—-]).*$', '', text)  # “any other = error” is about the ones that are not listed.
    return re.sub(r'\s+', ' ', _TRAIL.sub('', _LEAD.sub('', text))).strip(' .,;:/()[]"“”\'`|-–—')


def _sentence_end(text):
    """Where the explanation of the last value ends."""
    m = re.search(r'(?<!\be\.g)(?<!\bi\.e)(?<!\betc)(?<!\b[Nn]o)(?<!\bex)[.!?](?=\s+\S|\s*$)|;(?=\s)|\n\s*\n', text)
    return m.start() if m else len(text)


_WHILE = re.compile(r'(?i)\b(?:while|when|whenever|if|unless|until|once)\s+(?:the\s+)?[\w.]+\s+(?:is|are|equals|==?)\s*["“\'`]?$')


def values_in(text, shown=''):
    """[{value | from, to | starts, means}] for the values that a text explains or lists. shown: the value of the example."""
    text, kind = str(text or ''), kind_of(shown)
    if not kind or len(text) > 6000:
        return []
    marks = sorted([(a, b, {'value': value}) for a, b, value in _tokens(text, kind, shown)] + _families(text, kind), key=lambda one: one[:2])
    kept = []
    for one in marks:
        if not kept or one[0] >= kept[-1][1]:
            kept.append(one)
    if not kept:
        return []
    after, before = [], []
    for i, (start, end, what) in enumerate(kept):
        following = kept[i + 1][0] if i + 1 < len(kept) else len(text)
        said = text[end:following]
        said = said[:_sentence_end(said)] if i + 1 == len(kept) or not re.match(r'\s*[:=–—-]', said) else said
        after.append(_clean(re.split(r'\n\s*\n', said)[0]))
        ahead = text[kept[i - 1][1] if i else 0:start]
        # “completedAt is null while status is PENDING” is about completedAt.
        before.append('' if _WHILE.search(ahead) else _clean(re.split(r'[.!?\n](?=\s|$)', ahead)[-1]))
    # “Success = 0, failure = 1”: there the words stand before their value.
    # Before a value, and right before it a sign: “posted = 1, refused = 2”. That has to be so for most of them.
    signed = sum(bool(one) and bool(re.search(r'(?:=|:|\()\s*["“\'`]?$', text[:kept[i][0]])) for i, one in enumerate(before))
    turned = not any(after) and any(before) or len(kept) > 1 and not after[-1] and 2 * signed > len(kept) and sum(bool(one) for one in before) >= sum(bool(one) for one in after)
    # “08 or 09: posted before”: what is said about the last of several goes for all of them.
    said, found, place = before if turned else after, [], {}
    if turned and len(kept) > 1 and not any(before[1:]) and not re.search(r'=\s*["“\'`]?$', text[:kept[0][0]]):
        said = [''] * len(kept)  # “phase is POSTED, UNDER_CHECK or THROWN_BACK”: that only says what is listed.
    for i in range(len(kept) - 2, -1, -1):
        if not turned and not said[i] and re.fullmatch(r'[\s"“”\'`]*(?:,|/|&|\bor\b|\band\b|\bou\b|\bet\b|\be\b)[\s"“”\'`]*', text[kept[i][1]:kept[i + 1][0]]):
            listed = kind in ('number', 'code') and re.search(r'or|and|ou|et|\be\b|/|&', text[kept[i][1]:kept[i + 1][0]])  # “200 or 201 success”
            said[i] = said[i + 1] if said[i + 1] and (listed or re.match(r'["”\'`\s]*(?:=|:|–|—|-|means?\b|is\b|are\b|when\b|if\b)', text[kept[i + 1][1]:])) else ''
    if len(said) > 1 and not turned and said[-1] and all(re.match(r'[a-zà-ÿ]', one) for one in said if one):
        # “…, 90 = returned to sender The support desk answers within a day”: the next sentence of the page is not about the last value.
        said[-1] = re.split(r'(?<=[a-zà-ÿ)]) (?=[A-ZÀ-Þ][a-zà-ÿ]*(?: [\w-]+){4,})| (?=[-•▪*] [\w.]+ ?[(:=])', said[-1])[0]
    # “status is one of PENDING, SUCCESS or FAILED” names them, and says nothing about the first.
    said = ['' if re.fullmatch(r'(?i)(?:[\w.]+ )?(?:(?:is|are|was|be|must be|can be|either|always|exactly|only|one of|any of|among|parmi|soit)\s*)+', one) else one for one in said]
    for (_, _, what), words in zip(kept, said):
        key = str(sorted(what.items()))
        if key not in place:
            place[key] = len(found)
            found.append({**what, 'means': words[:160]})
        elif words and not found[place[key]]['means']:
            found[place[key]]['means'] = words[:160]
    return found


_OTHERS = re.compile(r"(?i)\b(?:(?:any|every|all|an?)\s+(?:other|others)|anything else|everything else|any (?:code|value|number|status) other than|other (?:codes?|values?|numbers?|statuses)|otherwise|toute? autres?|(?:les |une? )?autres?(?= (?:valeurs?|codes?))|les autres|qualquer outro|outros?|others)\b(?P<said>[^.;\n]{0,120})")


def others_refused(text):
    """Does this text say that every value it does not name is a failure? “code 0 means success. Any other code is an error”."""
    for m in _OTHERS.finditer(str(text or '')):
        said = re.sub(r'(?i)^\W*(?:codes?|values?|valeurs?|valor(?:es)?|numbers?|ones?|statuse?s?|results?|than [\w"“”]+)?\W*(?:=|:|is\b|are\b|means?\b|indicates?\b|see (?:the )?(?:table|list) (?:of|for)\b|en cas d\W?\s?|est\b|signifie\w*|é\b|significa\b)?\s*', '', m['said']).strip()
        if not said:
            continue
        kind, sure = outcome_reader.meaning(said)
        if kind == 'refused' and sure >= MAYBE or re.match(r'(?i)(?:an?\s+)?(?:error|failure|failed|erreur|échec|erro|falha)\w*\b', said):
            return True
    return False


def holds(one, value):
    """Is this value one of those?"""
    text = str(value).lower() if isinstance(value, bool) else str(value if value is not None else '')
    if 'value' in one:
        return text == str(one['value'])
    if 'starts' in one:
        return bool(text) and text.startswith(one['starts'])
    return bool(re.fullmatch(r'\d+', text)) and one['from'] <= int(text) <= one.get('to', 10 ** 9)


def judged(values):
    """[(one of values, 'done', 'waits', 'refused', 'other' or '', how sure)]"""
    found = []
    for one in values:
        name = str(one.get('value') or '')
        kind, sure = outcome_reader.meaning(one['means'], name)
        if one['means'] and name and not re.fullmatch(r'[A-Z]{0,3}[-_]?\d*|true|false', name):
            # What is said about a value and the value itself can differ: ACCEPTED (still has to be approved). What is said counts.
            alone, how = outcome_reader.meaning(one['means'])
            kind, sure = (alone, how) if how >= SURE else (kind, sure)
        found.append((one, kind, sure))
    return found


def together(values, shown):
    """[(one of values, kind, how sure)], read as one list. That it is a list of results says something about each of them: hardly any is about something else, and the one
    of the example is nearly always one that worked. So a value that says little by itself is read by what stands around it."""
    alone = judged(values)
    sure = {kind for _, kind, how in alone if how >= SURE - .1}
    if 'done' not in sure and not any(holds(one, shown) for one in values) or not sure & {'done', 'waits', 'refused'}:
        # A schema shows no value. Where all but one say plainly that it did not work, or not yet, that one is the success.
        open_ = [i for i, (_, kind, how) in enumerate(alone) if how < MAYBE]
        if len(open_) == 1 and len(alone) > 2 and 'done' not in {kind for _, kind, how in alone if how >= MAYBE} and all(kind in ('waits', 'refused') for i, (_, kind, _) in enumerate(alone) if i not in open_) and alone[open_[0]][1] in ('done', ''):
            alone[open_[0]] = (alone[open_[0]][0], 'done', MAYBE)
        return alone
    found = []
    for one, kind, how in alone:
        if how >= SURE and kind != 'other' or how >= MAYBE and kind in ('waits', 'refused') and holds(one, shown):
            found.append((one, kind, how))
            continue
        name = str(one.get('value') or '')
        name = '' if re.fullmatch(r'[A-Z]{0,3}[-_]?\d*|true|false', name) else name
        chance = outcome_reader.chances(one['means'], name) if one['means'] or name else {}
        mine = shown not in ('', None) and holds(one, shown)
        if not chance and not mine:
            found.append((one, kind, how))
            continue
        chance = dict(chance) or dict.fromkeys(outcome_reader.KINDS, .25)
        chance['other'] *= .15
        chance['done'] *= 5 if mine else .7
        whole = sum(chance.values())
        best = max(chance, key=chance.get)
        found.append((one, best, chance[best] / whole))
    return found


# ---------------------------------------------------------------- where a document says it

def _names(path):
    """What a document can call a field: its own name, the plural, and for id, code or value the object around it."""
    parts = [part.lstrip('@') for part in re.sub(r'\{[^}]*\}', '', str(path)).split('.') if not part.isdigit()]
    found = parts[-1:]
    if len(parts) > 1 and canonical(parts[-1]) in ('id', 'code', 'value', 'key', 'number', 'no', 'status', 'state', 'name', 'label', 'text', 'type'):
        found.append(parts[-2])
    return found


def _mentions(line, names):
    low = line.lower()
    for name in names:
        if name.lower()[:4] not in low:
            continue
        if re.search(rf'(?<![\w.]){re.escape(name)}(?:e?s)?(?![\w])', line, 0 if re.search(r'[A-Z_]', name[1:]) else re.I):
            return True
        spoken = ' '.join(re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+', name)).lower()
        if ' ' in spoken and re.search(rf'\b{re.escape(spoken)}s?\b', line.lower()):
            return True
        # “Códigos de retorno” about retorno, and “Verdict codes” about verdict.
        if len(name) > 3 and re.search(rf'(?i)\b(?:codes?|codigos?|códigos?|values?|valeurs?|valores?|list|meanings?)\s+(?:of |de |du |da |do )?(?:the )?{re.escape(name)}|\b{re.escape(name)}\s+(?:codes?|values?|list)\b', line):
            return True
    return False


_ROW = re.compile(r'^\W{0,3}(?P<value>[^|\t]{1,40}?)\s*(?:\||\t|=|:|\s[–—-]\s)\s*(?P<said>[^|]{2,160})')


def _tables(lines, kind, shown):
    """[(the line above, [{value, means}])] of the lists where every line begins with a value of this kind."""
    found, run, at, head = [], [], [], ''
    fits = lambda text: any(a == 0 and b == len(text) for a, b, _ in _tokens(text, kind, shown)) if kind != 'word' else kind_of(text) == 'word'
    for line in [*lines, '']:
        m = _ROW.match(line)
        value = m['value'].strip(' "“”`*') if m else ''
        said = m['said'].strip() if m else ''
        if not m and kind in ('number', 'code'):
            bare = re.match(r'^\W{0,3}(?P<value>\d{1,6}|[A-Z]{1,5}[-_]?\d{1,6})\s+(?=[A-ZÀ-Þa-z])(?P<said>.{2,160})$', line)
            value, said = (bare['value'], bare['said']) if bare else ('', '')
        family = _families(value, kind) if value else []
        what = family[0][2] if family and family[0][1] - family[0][0] >= len(value) - 1 else {'value': value} if value and fits(value) else None
        if what and not re.search(r'[{\[]\s*$|^[{\[]', said):  # A line of a sample or a schema.
            run.append({**what, 'means': _clean(said)[:160]})
            at.append(line)
            continue
        if len(run) > 1:
            # “GREEN: … ROTTEN: …” in one line: a value can stand in the middle of a line as well.
            whole = values_in('\n'.join(at), shown) if sum(len(one) for one in at) < 6000 and not any('|' in one for one in at) else []
            found.append((head, whole if len(whole) > len(run) and all(one['means'] for one in whole) else run))
        run, at, head = [], [], (f'{head} {line}' if run == [] and re.search(r'\|', line) else line) if line.strip() else head
    return found


def list_of_results(lines):
    """The lines of a list in which every value has a meaning, some of them good and others not: “Q | Taken in, the shop still has to confirm”. With the line above, which says what it is a list of."""
    kept, run, head = [], [], ''

    def close():
        kinds = [outcome_reader.meaning(said)[0 if outcome_reader.meaning(said)[1] >= MAYBE else 1] for _, said in run]
        if len(run) > 1 and 'done' in kinds and {'waits', 'refused'} & set(kinds) and sum(kind in ('done', 'waits', 'refused') for kind in kinds) * 3 >= 2 * len(run):
            kept.extend([head] * bool(head) + [line for line, _ in run])
    for line in [*lines, '']:
        m = _ROW.match(line) if line.count('|') < 3 else None
        value = m['value'].strip(' "“”`*') if m else ''
        if value and kind_of(value) and (len(value.split()) == 1) and (not run or kind_of(value) == kind_of(run[0][0].split('|')[0].strip(' "“”`*')) or '|' not in line):
            run.append((line, m['said']))
            continue
        close()
        run, head = [], line or head
    return list(dict.fromkeys(kept))


def _around(line, names):
    """A very long paragraph as the parts of it that begin with a name of the field."""
    if len(line) < 1200:
        return [line]
    starts = sorted({m.start() for name in names for m in re.finditer(rf'(?<![\w.]){re.escape(name)}(?![\w])', line)})[:6]
    return [line[max(at - 80, 0) if line[max(at - 80, 0):at].count('. ') == 0 else at:at + 900] for at in starts]


def of_field(path, shown, description, own, general):
    """[{value.., means}] of a field: from its description, the sentences about it, or a list of values. own, general: the lines of the API and those outside all APIs."""
    kind, names, best = kind_of(shown), _names(path), []
    if not kind or not names or not names[0] or kind == 'flag' and not description:
        return []

    def better(some):
        nonlocal best
        if kind != 'flag' and not any(holds(one, shown) for one in some):
            return
        told = lambda all_: sum(bool(one['means']) for one in all_)
        if len(some) > 1 and (told(some), len(some)) > (told(best), len(best)):
            best = some
    better(values_in(description, shown))
    # The table or the page can have cut the description where the sentence in the text goes on.
    more = str(description or '').strip()[-60:]
    if best and all(one['means'] for one in best) and not re.search(r'[,;:=(/|]$', more) and not (len(more) > 20 and any(more in line and not line.rstrip().endswith(more) for line in own)):
        return best
    for lines, near in ((own, True), (general, False)):
        for head, rows in _tables(lines, kind, shown):
            if _mentions(head, names) or near and re.search(r'(?i)\b(?:codes?|results?|status|state|outcome|response|return|meaning|statut|resultado|retour|retorno)\b', head) and re.search(r'(?i)code|result|status|state|return|outcome|retour|retorno|statut|estado', names[0]):
                better(rows)
            elif kind in ('code', 'capitals', 'word') and len(str(shown)) > 2 and any(one.get('value') == str(shown) and one['means'] for one in rows):
                better(rows)  # Its value is in the list, and no other field has such a one.
        # Prose that follows without an end belongs to the sentence only by the look of it. What is said about a field stands right behind its name.
        lines = [piece for line in lines for piece in _around(line, names)]
        said = re.compile(rf'["“”\'‘’`*]{re.escape(str(shown))}["“”\'‘’`*]') if kind in ('word', 'capitals') else None
        for i, line in enumerate(lines):
            if len(line) < 1500 and (_mentions(line, names) or said and near and said.search(line)) and not re.match(r'\s*(?:[{<\[]|"[^"]*"\s*:)', line) and line.count('|') < 2:
                # A sentence can go on in the next lines.
                whole = line
                for one in lines[i + 1:i + 3]:
                    if re.search(r'[.!?]\s*$', whole) or re.match(r'\s*(?:[{<\[#|]|[-•▪*]\s)', one) or not re.search(r'[,;:=(–-]\s*$', whole) and re.match(r'[A-ZÀ-Þ][a-zà-ÿ]*(?: [\w-]+){5}', one):
                        break  # The next sentence, or something else.
                    whole = f'{whole} {one}'
                for text in dict.fromkeys((line, whole)):
                    better(values_in(re.sub(r'\([^()]*\bexample\b[^()]*\)', '', text), shown))
        if near and not best and re.search(r'(?i)code|result|status|state|outcome|retour|retorno|statut|estado|^(?:rc|rs|r|s|st|sts|ret|res|resp|response|answer|reply|phase|stage|step|flag)$', names[0]):
            # “0 = registered, 5 = waits for our approval, 9 = refused” alone below the answer. It names no field, and speaks of results.
            for line in lines:
                if re.match(r'\W*[\w.-]{1,40}["”’`]?\s*(?:=|:|–|—|\s-\s|\bmeans\b|\bis\b)\s*\S', line) and line.count('|') < 2 and len(line) < 1500:
                    some = values_in(line, shown)
                    kinds = {what for one, what, how in together(some, shown) if how >= MAYBE} if len(some) > 1 and all(one['means'] for one in some) else set()
                    if 'done' in kinds and kinds & {'waits', 'refused'}:
                        better(some)
        if best and any(one['means'] for one in best):
            break
    return best
