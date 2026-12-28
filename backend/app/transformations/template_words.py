"""Changes to a template in plain words: “use payer.name for customer”, “set channel to USSD”, “send the date as 22/12/2026 and remove remarks”.

It follows rules the team can read and test. A field may be named loosely; when several fit, the person is asked which one.
"""
import difflib
import re

from app.transformations import conversions
from app.transformations.meaning import read_date, words
from app.transformations.matching import about, suggestions
from app.transformations.structure import opposite


class Question(Exception):
    """One thing is not clear. `options` are the answers to pick from; `ask` is the sentence with {} where the answer goes."""

    def __init__(self, text, options, sentence):
        super().__init__(text)
        self.text, self.options, self.sentence = text, options, sentence


class NotUnderstood(ValueError):
    pass


QUOTED = r'(?:"[^"]*"|“[^”]*”|\'[^\']*\')'
VERB = r'(?:set|send|map|use|take|put|fill|link|connect|remove|delete|drop|omit|skip|leave out|add|rename|call|make|write|format|show|require|change|swap|give|get|copy|always|check|stop|when|if)'
START = re.compile(rf'(?i)\s*(?:;|\n|\.\s+(?=[A-Z])|,?\s+(?:and|then|also)\s+(?={VERB}\b)|,\s+(?={VERB}\b))\s*')
FILLER = re.compile(r'(?i)^(?:please|can you|could you|i want(?: you)? to|we need to|now|also|then|and|just|the|let(?:\'s| us)?)\s+')
SMALL = re.compile(r'(?i)^(?:the|a|an|our|their|field|value|input|output|partner(?:\'s)?|its)\s+|\s+(?:field|value|parameter|input|output)$')


def _unquote(text):
    text = text.strip()
    return text[1:-1] if len(text) > 1 and text[0] in '"“\'' and text[-1] in '"”\'' else text


def _is_quoted(text):
    return re.fullmatch(QUOTED, text.strip()) is not None


def bare(name):
    return re.sub(r'\{[^}]*\}', '', str(name))


def find(phrase, names):
    """The fields a phrase can mean, the most likely kind of match only."""
    phrase = _unquote(phrase).strip()
    while SMALL.search(phrase) and phrase not in names:
        phrase = SMALL.sub('', phrase, count=1).strip()
    if not phrase:
        return []
    low, plain = phrase.lower(), re.sub(r'[^a-z0-9]', '', phrase.lower())
    leaf = lambda n: bare(n).split('.')[-1]
    said = frozenset(words(phrase.replace(' ', '_')))
    subject = about((phrase.replace(' ', '_'),))
    parties = tuple(words(phrase.replace(' ', '_')))
    names = [n for n in names if not opposite(parties, tuple(bare(n).split('.')))]  # The payer is never the payee.
    for test in (lambda n: bare(n).lower() == low or n == phrase, lambda n: leaf(n).lower() == low, lambda n: ('.' + bare(n).lower()).endswith('.' + low),
                 lambda n: re.sub(r'[^a-z0-9]', '', leaf(n).lower()) == plain, lambda n: re.sub(r'[^a-z0-9]', '', bare(n).lower()).endswith(plain) and len(plain) > 4,
                 lambda n: said and frozenset(words(leaf(n))) == said, lambda n: said and frozenset(w for p in bare(n).split('.')[-2:] for w in words(p)) == said,
                 lambda n: subject and about(tuple(p for p in bare(n).split('.') if not p.isdigit())) == subject):
        found = [n for n in names if test(n)]
        if found:
            return found
    close = difflib.get_close_matches(plain, [re.sub(r'[^a-z0-9]', '', leaf(n).lower()) for n in names], 3, .82) if len(plain) > 3 else []
    return [n for n in names if close and re.sub(r'[^a-z0-9]', '', leaf(n).lower()) == close[0]]


# ------------------------------------------------------------------ how a value is written

def conversion(phrase, target_value, source_value, target='', source='', format_now=''):
    """'date:…>…' for “22/12/2026”, 'phone:+250' for “+250” or “country code”. None when it is no way of writing."""
    text = _unquote(phrase).strip()
    low = re.sub(r'\b(?:the|a|an|format|pattern|style|like)\b', ' ', text.lower())
    low = ' '.join(low.split())
    if low in ('as it is', 'raw', 'unchanged', 'plain', 'original', 'it is', 'is'):
        return conversions.AS_IS
    if re.search(r'\b(?:upper ?case|capitals?|caps|uppercase)\b', low):
        return 'upper'
    if re.search(r'\b(?:lower ?case|small letters|lowercase)\b', low):
        return 'lower'
    if re.search(r'\b(?:cents?|minor units?|subunits?)\b', low):
        return 'times:0.01' if re.search(r'\bfrom\b', low) else 'times:100'
    match = re.search(r'\b(\d|no|without|two|three)\s+(?:decimals?|decimal places?)\b', low)
    if match:
        return 'decimals:' + {'no': '0', 'without': '0', 'two': '2', 'three': '3'}.get(match[1], match[1])
    match = re.search(r'\b(?:first|max(?:imum)?|at most|up to)\s+(\d{1,4})\s+(?:characters?|chars?|letters|digits)\b', low)
    if match:
        return f'max:{match[1]}'
    if re.search(r'\b(?:trim(?:med)?|without spaces)\b', low):
        return 'trim'
    if low in ('first word', 'first name'):
        return 'first'
    if low in ('last word', 'last name', 'rest'):
        return 'rest'
    # Phone numbers.
    codes = [c for _, c in filter(None, (conversions.phone_style(v) for v in (source_value, target_value) if v not in (None, ''))) if c]
    known = re.search(r'phone:[+0]*(\d{3,4})', format_now)
    code = known[1] if known else codes[0] if codes else ''
    match = re.search(r'(\+|00)?\b(\d{1,4})$', low)
    if re.search(r'\bwithout\b.*\b(?:country ?code|prefix|\+\s?\d+)', low) or low in ('local', 'national', 'national number'):
        return f'phone:/{code}' if code else 'phone:'
    if re.search(r'\bwithout\b.*\b(?:leading |first )?(?:zero|0)\b', low):
        return 'phone:'
    if re.search(r'\b(?:leading|starting with|with) (?:a )?(?:zero|0)\b', low):
        return f'phone:0/{code}' if code else 'phone:0'
    if re.search(r'\b(?:country ?code|international|prefix)\b', low) or re.fullmatch(r'(?:starting with |with )?\+\d{1,4}', low):
        given = match and (match[1] or '') + match[2]
        plus = '' if re.search(r'\bwithout (?:the |a )?plus|no plus', low) else '+' if not (match and match[2]) or match[1] == '+' else match[1] or ''
        return f'phone:{given if given else plus + code}' if given or code else None
    # Dates.
    if re.search(r'\bepoch\b|\bunix\b|\bmillis', low):
        after = 'epoch seconds' if 'second' in low and 'milli' not in low else 'epoch milliseconds'
    elif low in ('iso', 'iso date', 'iso 8601'):
        after = "yyyy-MM-dd'T'HH:mm:ss"
    elif re.fullmatch(r"[yYdDmMhHsS'TZ:/.\- ]{6,30}", text) and re.search(r'(?i)y{2,4}', text):
        after = _pattern(text)
    else:
        found = read_date(text, True)
        after = found[1] if found else ''
    if after:
        before = format_now[5:].partition('>')[0] if format_now.startswith('date:') else (read_date(source_value, True) or ('', ''))[1] if source_value not in (None, '') else ''
        return f'date:{before or "yyyy-MM-dd" + chr(39) + "T" + chr(39) + "HH:mm:ss"}>{after}'
    return None


def _pattern(text):
    """dd/mm/yyyy hh:mm as Java writes it: MM is the month, mm the minute."""
    day, _, clock = text.partition(' ') if ' ' in text else (text, '', '')
    parts = re.split(r"(?=[hH])", day, maxsplit=1)
    day, more = parts[0], parts[1] if len(parts) > 1 else ''
    fix = lambda t: t.replace('Y', 'y').replace('D', 'd').replace('m', 'M')
    time = lambda t: re.sub('[hH]', 'H', t).replace('M', 'm').replace('S', 's')
    day = re.sub(r"(?<!')T(?!')", "'T'", day)
    return fix(day) + time(more) + (' ' + time(clock) if clock else '')


# ------------------------------------------------------------------ sentences

class Reader:
    def __init__(self, targets, sources, rows=()):
        """targets and sources: {name: sample value}. rows: the table, for what a field is now."""
        self.targets, self.sources = targets, sources
        self.rows = {row['target_field']: row for row in rows}

    def pick(self, phrase, names, sentence, what):
        found = find(phrase, names)
        if not found:
            return None
        if len(found) > 1:
            raise Question(f'Which “{_unquote(phrase)}” do you mean?', found[:6], sentence.replace(phrase, '{}', 1))
        return found[0]

    def target(self, phrase, sentence):
        return self.pick(phrase, self.targets, sentence, 'output')

    def source(self, phrase, sentence):
        return self.pick(phrase, self.sources, sentence, 'input')

    def value(self, phrase, sentence, sure=False, must=False):
        """A source for the editor: an input field, a fixed text, or the time. must: only a field makes sense, as in “use X for Y”."""
        phrase = phrase.strip().rstrip('.!') if not _is_quoted(phrase) else phrase
        if _is_quoted(phrase) and not ('{' in phrase and all(find(p, self.sources) for p in re.findall(r'\{([^{}]+)\}', phrase))):
            return '=' + _unquote(phrase)
        phrase = _unquote(phrase)
        low = phrase.lower()
        if re.fullmatch(r'(?:the )?(?:current |sending |actual )?(?:time|date|date and time|timestamp)(?: now| of sending| it is sent)?|now|today|\.now', low) and not (low in ('time', 'date', 'timestamp') and find(phrase, self.sources)):
            return '@now'
        if re.fullmatch(r'(?i)(?:empty|blank|nothing|an empty (?:text|string|value))', phrase):
            return '='
        if '{' in phrase and all(find(p, self.sources) for p in re.findall(r'\{([^{}]+)\}', phrase)):
            return '@text:' + re.sub(r'\{([^{}]+)\}', lambda m: '{' + self.source(m[1], sentence) + '}', phrase)
        found = None if sure else self.source(phrase, sentence)
        if not found and must and not sure:
            close = suggestions(words(phrase.replace(' ', '_')), None, {n: (tuple(bare(n).split('.')), v) for n, v in self.sources.items()}, 6) or list(self.sources)[:6]
            raise Question(f'The input has no field “{phrase}”. Which one should it be?', close, sentence.replace(phrase, '{}', 1))
        return found or '=' + phrase

    def sentence(self, text):
        text = text.strip().rstrip('.!')
        while FILLER.match(text):
            text = FILLER.sub('', text, count=1)
        for form in (self.defaulted, self.guarded, self.rule, self.gone, self.renamed, self.added, self.swapped, self.checked, self.formatted, self.mapped):
            found = form(text)
            if found:
                return found if isinstance(found, list) else [found]
        raise NotUnderstood(text)

    def defaulted(self, text):
        """“send KES when currency is missing”: what is written when the input does not have it."""
        gone = r'(?:is|are)\s+(?:missing|empty|blank|absent|not (?:there|given|sent|present|set|filled))'
        found = re.fullmatch(r'(?i)(?:send|use|write|put|set it to)\s+(?P<a>' + QUOTED + r'|.+?)\s+(?:when|if)\s+(?:the\s+)?(?P<t>.+?)\s+' + gone, text) or re.fullmatch(r'(?i)(?:when|if)\s+(?:the\s+)?(?P<t>.+?)\s+' + gone + r'\s*,?\s*(?:then\s+)?(?:send|use|write|put|set it to)\s+(?P<a>.+)', text)
        if not found or not _is_quoted(found['a']) and re.search(r'(?i)\s(?:is|to|=|as|for|in|from)\s', f" {found['a']} "):
            return None
        source = next(iter(find(found['t'], self.sources)), None)
        filled = [name for name, row in self.rows.items() if row.get('kind') == 'field' and row.get('source_field') == source]
        target = self.target(found['t'], text) or (filled[0] if len(filled) == 1 else None)
        said = _unquote(found['a'])
        return {'target': target, 'absent': '' if re.fullmatch(r'(?i)(?:it )?(?:empty|blank|nothing|an empty (?:text|string|value))', said) and not _is_quoted(found['a']) else said} if target else None

    def rule(self, text):
        first = re.fullmatch(r'(?i)(?:(?:set|make|send|write)\s+)?(?P<t>.+?)\s+(?:is|to|=|as|should be|must be|becomes)\s+(?P<a>' + QUOTED + r'|\S+)\s+(?:when|if|where)\s+(?P<s>.+?)\s*(?P<op>is not|isn\'t|!=|is one of|in|is|=|==|equals|are)\s+(?P<v>.+?)(?:\s*,?\s*(?:else|otherwise|or else)\s*(?:it is|is|send|use|set|write)?\s*(?P<b>' + QUOTED + r'|\S+))?', text)
        second = None if first else re.fullmatch(r'(?i)(?:when|if)\s+(?P<s>.+?)\s*(?P<op>is not|isn\'t|!=|is one of|in|is|=|==|equals)\s+(?P<v>' + QUOTED + r'|[^\s,]+(?:\s*(?:,|\bor\b)\s*(?!then\b)[^\s,]+)*)\s*,?\s*(?:then\s+)?(?:set|make|send|write)?\s*(?P<t>.+?)\s+(?:is|to|=|as|should be|must be)\s+(?P<a>' + QUOTED + r'|\S+)(?:\s*,?\s*(?:else|otherwise)\s*(?:it is|is|send|use|set|write)?\s*(?P<b>' + QUOTED + r'|\S+))?', text)
        found = first or second
        if not found:
            return None
        target, source = self.target(found['t'], text), self.source(found['s'], text)
        if not target or not source:
            return None
        values = [_unquote(v) for v in re.split(r'\s*(?:,|\bor\b)\s*', found['v']) if v.strip()]
        negative = found['op'].lower() in ('is not', "isn't", '!=')
        operator = ('not_in' if negative else 'in') if len(values) > 1 else 'ne' if negative else 'eq'
        other = _unquote(found['b'].rstrip(',')) if found['b'] else ''
        there = not _is_quoted(found['v']) and re.fullmatch(r'(?i)(missing|empty|blank|absent|not there|not given)|(there|given|present|filled)', found['v'].strip())
        if there:
            # “is missing” asks whether there is a value, and is no value itself.
            return {'target': target, 'rule': {'branches': [{'field': source, 'operator': 'not_exists' if bool(there[1]) != negative else 'exists', 'then': _unquote(found['a'].rstrip(','))}], 'else': other}}
        return {'target': target, 'rule': {'branches': [{'field': source, 'operator': operator, 'value': values if len(values) > 1 else values[0], 'then': _unquote(found['a'].rstrip(','))}], 'else': other}}

    def gone(self, text):
        found = re.fullmatch(r"(?i)(?:remove|delete|drop|omit|skip|leave out|take out|do(?: not|n't) send)\s+(.+)", text)
        if not found:
            return None
        names = [p for p in re.split(r'\s*,\s*|\s+and\s+', found[1]) if p.strip()]
        targets = [self.target(name, text) for name in names]
        return [{'target': t, 'remove': True} for t in targets] if all(targets) else None

    def renamed(self, text):
        found = re.fullmatch(r'(?i)(?:rename\s+(.+?)\s+(?:to|as|into)|call\s+(.+?))\s+(\S+)', text)
        target = found and self.target(found[1] or found[2], text)
        return {'target': target, 'rename': _unquote(found[3])} if target else None

    def added(self, text):
        found = re.fullmatch(r'(?i)add\s+(?:a |an |the )?(?:new )?(?:field )?(?:called |named )?(' + QUOTED + r'|[\w.\-:$@]+)(?:\s*(?:from|with(?: the)?(?: value)?|=|as|:|to be|that is)\s*(.+))?', text)
        if not found:
            return None
        name = _unquote(found[1])
        source = self.value(found[2], text) if found[2] else self.source(name.split('.')[-1], text) or '='
        return {'add': name, 'source': source}

    def swapped(self, text):
        found = re.fullmatch(r'(?i)(?:swap|exchange|switch)\s+(.+?)\s+(?:and|with)\s+(.+)', text)
        if not found:
            return None
        a, b = self.target(found[1], text), self.target(found[2], text)
        one, two = (self.rows.get(t, {}).get('source_field') for t in (a, b))
        return [{'target': a, 'source': two}, {'target': b, 'source': one}] if a and b and one and two else None

    def asking(self, phrase, text):
        """The condition of “phone is missing and email is missing” as {'field', 'operator', 'value', 'also', 'any'}, or None."""
        both, either = re.split(r'(?i)\s+and\s+(?!\d)', phrase), re.split(r'(?i)\s+or\s+(?=.*\s(?:is|=|==|!=|are)\s)', phrase)
        if len(both) > 1 and len(either) > 1:
            return None
        asked = []
        for part in either if len(either) > 1 else both:
            found = re.fullmatch(r"(?i)(?P<s>.+?)\s*(?P<op>is not one of|is not|isn't|!=|is one of|is more than|is over|is above|is at least|is less than|is below|is under|is at most|starts with|begins with|is|are|==|=|>=|<=|>|<)\s*(?P<v>.+)", part.strip())
            source = found and self.source(found['s'], text)
            if not source:
                return None
            sign, value = found['op'].lower(), found['v'].strip().rstrip('.')
            values = [_unquote(v) for v in re.split(r'\s*(?:,|\bor\b)\s*', value) if v.strip()]
            size = {'is more than': 'gt', 'is over': 'gt', 'is above': 'gt', '>': 'gt', 'is at least': 'gte', '>=': 'gte', 'is less than': 'lt', 'is below': 'lt', 'is under': 'lt', '<': 'lt', 'is at most': 'lte', '<=': 'lte'}.get(sign)
            there = not _is_quoted(value) and re.fullmatch(r'(?i)(missing|empty|blank|absent|not there|not given)|(there|given|present|filled)', value)
            negative = sign in ('is not one of', 'is not', "isn't", '!=')
            if size:
                if not re.fullmatch(r'-?\d{1,15}(?:\.\d+)?', value):
                    return None
                asked.append({'field': source, 'operator': size, 'value': float(value) if '.' in value else int(value)})
            elif there:
                asked.append({'field': source, 'operator': 'not_exists' if bool(there[1]) != negative else 'exists'})
            elif sign in ('starts with', 'begins with'):
                asked.append({'field': source, 'operator': 'starts', 'value': _unquote(value)})
            elif len(values) > 1:
                asked.append({'field': source, 'operator': 'not_in' if negative else 'in', 'value': values})
            else:
                asked.append({'field': source, 'operator': 'ne' if negative else 'eq', 'value': values[0]})
        return {**asked[0], **({'also': asked[1:]} if asked[1:] else {}), **({'any': True} if len(either) > 1 else {})}

    def guarded(self, text):
        """A check that only counts under a condition, “card is required when mode is CARD”, or one that is nothing else: “stop when phone and email are missing”."""
        found = re.fullmatch(r'(?i)(?:stop|refuse(?: it)?|reject(?: it)?|fail)\s+(?:when|if|where)\s+(.+)', text)
        if found:
            both = re.fullmatch(r'(?i)(\S+)\s+(and|or)\s+(\S+)\s+(?:are\s+(?:both\s+)?)?(is\s+)?(missing|empty|blank|there|given)', found[1])
            phrase = f'{both[1]} is {both[5]} {both[2]} {both[3]} is {both[5]}' if both else found[1]
            when = self.asking(phrase, text)
            # One field that is missing is the plain check, which says it is required.
            return {'check': {'when': when}} if when and (when.get('also') or when['operator'] != 'not_exists') else None
        found = re.fullmatch(r'(?i)(.+?)\s+(?:only\s+)?(?:when|if|where)\s+(.+)', text)
        check = found and self.checked(found[1])
        when = check and self.asking(found[2], text)
        if not when:
            return None
        return [{'check': {**one['check'], 'when': when}} for one in (check if isinstance(check, list) else [check])]

    def checked(self, text):
        found = re.fullmatch(r"(?i)(?:require|make sure|check that|check|stop (?:if|when|without))\s+(.+?)(?:\s+(?:is|are|has|have)(?: always)?\s*(?:there|required|present|filled|given|set|missing|empty|a value)?)?", text) if re.match(r'(?i)require|make sure|check|stop', text) else None
        found = found or re.fullmatch(r'(?i)(.+?)\s+(?:is|are|must be|should be)\s+(?:required|mandatory|obligatory|compulsory)', text) or re.fullmatch(r'(?i)(.+?)\s+(?:must|should|cannot|can\'t|may not)\s+(?:be (?:given|filled|present|there|empty|missing|blank)|not be (?:empty|missing|blank))', text)
        if found:
            source = self.input_of(found[1], text)
            return {'check': {'field': source, 'type': 'required'}} if source else None
        for form, kind in ((r'(.+?)\s+(?:must|should)\s+(?:be|have)\s+(?:exactly\s+)?(\d+)\s+(?:digits|characters|chars|letters)(?:\s+long)?', 'length'),
                           (r'(.+?)\s+(?:must|should|can)\s+(?:be|have)\s+at least\s+(\d+)\s+(?:digits|characters|chars|letters)(?:\s+long)?', 'min_length'), (r'(.+?)\s+(?:must|should|can)\s+(?:be|have)\s+(?:at most|max(?:imum)?|no more than|up to)\s+(\d+)\s+(?:digits|characters|chars|letters)(?:\s+long)?', 'max_length'),
                           (r'(.+?)\s+(?:must|should)\s+be\s+(?:at least|minimum|min|more than|from)\s+(\d+(?:\.\d+)?)', 'min'), (r'(.+?)\s+(?:must|should|can)\s+be\s+(?:at most|maximum|max|less than|no more than|up to)\s+(\d+(?:\.\d+)?)', 'max'),
                           (r'(.+?)\s+(?:must|should|can(?: only)?)\s+be\s+(?:one of|either)\s+(.+)', 'enum'), (r'(.+?)\s+(?:must|should)\s+be\s+(?:a |an )?(number|email)', 'type')):
            found = re.fullmatch('(?i)' + form, text)
            source = found and self.input_of(found[1], text)
            if source:
                value = ','.join(_unquote(v) for v in re.split(r'\s*,\s*|\s+or\s+', found[2]) if v) if kind == 'enum' else found[2].lower() if kind == 'type' else found[2]
                return {'check': {'field': source, 'type': 'email'} if value == 'email' else {'field': source, 'type': kind, 'value': value}}
        found = re.fullmatch(r'(?i)(.+?)\s+(?:must|should)\s+be\s+between\s+(\d+(?:\.\d+)?)\s+and\s+(\d+(?:\.\d+)?)', text)
        source = found and self.input_of(found[1], text)
        return [{'check': {'field': source, 'type': 'min', 'value': found[2]}}, {'check': {'field': source, 'type': 'max', 'value': found[3]}}] if source else None

    def input_of(self, phrase, sentence):
        """The input field behind a name, which may be the output field it fills."""
        for target in find(phrase, self.targets)[:1]:
            source = self.rows.get(target, {}).get('source_field') or ''
            if source in self.sources and not any(bare(n).lower() == phrase.lower() for n in self.sources):
                return source
        return self.source(phrase, sentence)

    def formatted(self, text):
        text = re.sub(r'(?i)\s+(?:should be|must be|has to be|needs to be|is)\s+(?=(?:written|sent|shown|in|with|without|upper|lower|starting)\b)(?:written |sent |shown )?', ' ', text)
        text = re.sub(r'(?i)\s+(?=(?:upper ?case|lower ?case|capitals?|trimmed)$)', ' in ', re.sub(r'(?i)\s+(?:in|to|as)\s+(?=(?:upper ?case|lower ?case|capitals?|trimmed)$)', ' ', text))
        found = re.fullmatch(r'(?i)(?:(?:write|send|format|make|put|show|give|convert|change|set)\s+)?(.+?)\s+(as|in|to|with|without|like|using|starting with)\s+(.+)', text)
        if not found:
            return None
        phrase = found[3] if found[2].lower() in ('as', 'in', 'to', 'like', 'using') else f'{found[2]} {found[3]}'
        targets = find(found[1], self.targets)
        if not targets or not _is_quoted(found[3]) and find(found[3], self.sources) and found[2].lower() in ('as', 'to', 'with', 'using'):
            return None
        row = self.rows.get(targets[0], {})
        source = row.get('source_field') or ''
        how = conversion(phrase, self.targets.get(targets[0]), self.sources.get(source), targets[0], source, row.get('format') or '')
        if not how:
            return None
        target = self.target(found[1], text)
        if source.startswith('@now') and how.startswith('date:'):
            return {'target': target, 'source': '@now:' + how.partition('>')[2]}
        return {'target': target, 'format': how}

    def mapped(self, text):
        always = re.search(r'(?i)\balways\b|\bfixed\b|\bconstant\b', text)
        text = ' '.join(re.sub(r'(?i)\balways\b|\b(?:a )?(?:fixed|constant)(?: value| text)?\b', ' ', text).split())
        # “use A for B” says where A goes; “fill B from A” and “B = A” say where B comes from.
        for form, source_first in ((r'(?:use|take|map|copy|connect|link|put|send|give)\s+(?P<a>' + QUOTED + r'|.+?)\s+(?:for|into|in|to|as|onto|under)\s+(?P<b>.+)', True),
                                   (r'(?:fill|set|change|get|make|map|take|give|send)\s+(?P<a>.+?)\s+(?:from|with|to|using|by|=|as|be|the value)\s+(?P<b>.+)', False),
                                   (r'(?P<a>.+?)\s*(?:<-|←|=|:|\bcomes from\b|\bcome from\b|\bis filled (?:from|by|with)\b|\bshould be\b|\bmust be\b|\bfrom\b|\bis\b|\bto\b)\s*(?P<b>.+)', False),
                                   (r'(?P<a>.+?)\s*(?:->|→)\s*(?P<b>.+)', True)):
            found = re.fullmatch('(?i)' + form, text)
            if not found:
                continue
            a, b = found['a'].strip(), found['b'].strip()
            left, right = ([] if _is_quoted(p) else find(p, self.targets) for p in (a, b))
            if source_first and right and (_is_quoted(a) or always or find(a, self.sources) or not left or not find(b, self.sources)):
                return {'target': self.target(b, text), 'source': self.value(a, text, bool(always), must=bool(re.match(r'(?i)(?:use|take|map|copy|connect|link)\b', text)) and ' ' in a)}
            if left and (not source_first or find(b, self.sources) or not right):
                return {'target': self.target(a, text), 'source': self.value(b, text, bool(always), must=bool(re.search(r'(?i)\bfrom\b', text)))}
        return None


def understand(text, targets, sources, rows=()):
    """The changes a text asks for, for template_edit.Editor. Raises Question or NotUnderstood."""
    reader, found = Reader(targets, sources, rows), []
    text = text.replace('’', "'").strip()
    for sentence in [s for s in START.split(text) if s and s.strip()]:
        found += reader.sentence(sentence)
    if not found:
        raise NotUnderstood(text)
    return found


EXAMPLES = ('use txn.ref for requestId', 'set channel to USSD', 'send the date as 22/12/2026', 'phone with country code', 'status is SUCCESS when responseCode is 00, otherwise FAILED', 'remove remarks', 'add branch = "HQ"', 'accountNumber is required')
