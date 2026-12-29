"""Contracts that explain their fields in sentences: "We need the member number (mem), and in t you put the time of the payment"."""
import re

from app.transformations.document_payloads import canonical

# Words before what a sentence is about: "we also need", "please send us".
_LEAD = re.compile(r"(?i)^(?:(?:and|or|then|also|please|we|you|it|they|i|the partner|must|should|need(?:s)?|expect(?:s)?|send(?:s)?|sending|give(?:s)?|provide(?:s)?|pass(?:es)?|put(?:s)?|return(?:s)?|answer(?:s)?|get(?:s)?|receive(?:s)?|"
                   r"contain(?:s)?|include(?:s)?|carr(?:y|ies)|with|us|to|write(?:s)?|add(?:s)?|set to \S+|of|consists of|message|request|answer|reply)\s+)+")
_ENDS = re.compile(r'(?<=[.;!?])\s+|(?<=:)\s+(?=[A-Z])')
_SAYS = r'(?:is|are|holds|carries|contains|means|stands for|gives(?: you| us)?|tells(?: you| us)?|says|shows|will be|must be|takes)'
_NO_SENSE = re.compile(r'(?i)^(?:it|this|that|them|these|those|mandatory|optional|required|empty|missing|wrong|not|sent|set|used|there|here|returned|the (?:request|response|body|message|url|path|header|same|following|answer|field|parameter)s?)\b(?:$| (?:below|above|as|when|if|by|in|to)\b.*)')


def _clean(text):
    text = _LEAD.sub('', re.sub(r'\s+', ' ', text).strip(' ,–-"\'“”`*')).strip()
    return '' if len(text) < 3 or not re.search(r'[^\W\d_]{3}', text) or _NO_SENSE.match(text) else text


def about(name, sentence):
    """(what a sentence says about a field, whether its form leaves no doubt), or None."""
    one = r'[`"\'“”*]{0,2}' + re.escape(name) + r'[`"\'“”*]{0,2}'
    found = re.search(rf'(?P<what>[^().,;:]{{3,90}})\(\s*{one}\s*(?:,\s*(?P<more>[^()]{{3,90}}))?\)(?P<which>,\s*(?:which|that) [^.;,()]{{3,80}})?', sentence)
    if found and (what := _clean(found['what'])):
        return ', '.join([what, *filter(None, (found['more'], (found['which'] or '').strip(' ,')))]), True
    found = re.search(rf'(?i:\b(?:in|into)) {one},? (?:(?:you|we|they|please|the partner) )?(?:must |should |can |always )?(?:put|send|give|write|place|expect|return|pass|find|receive|comes?|goes|stands|is|belongs)\s+(?P<what>[^.;]{{3,140}})', sentence)
    if found and (what := _clean(found['what'])):
        return what, True
    found = re.search(rf'(?<![\w.]){one} {_SAYS} (?P<what>[^\d\W][^.;:]{{2,140}})', sentence)
    if found and (what := _clean(found['what'])):
        return what, False
    found = re.search(rf'(?P<what>[^.,;:()]{{3,90}}?) (?:(?:goes|comes|stands|is|belongs) )?(?:in|into|as) {one}(?=[\s.,;:)]|$)', sentence)
    if found and (what := _clean(re.split(r'\band\b', found['what'])[-1])):
        return what, False
    return None


_POINT = re.compile(r'\s*[•▪‣◦●○■*–-]\s+(?P<name>[A-Za-z_][\w-]{0,40})\s*(?P<sign>[—–:]|\s-\s)?\s*(?P<said>\S.*)$')


def _points(lines, names):
    """{field: (what is said, the line)} of a list such as “• msisdn — the subscriber that pays” and “• amount must be a whole number”. A line that goes on below is one."""
    found, last = {}, None
    for line in (one for text in lines for one in str(text).splitlines()):
        point = _POINT.match(line)
        if point:
            last = point['name'] if point['name'] in names and point['name'] not in found and (point['sign'] or re.match(r'(?:must|should|has to|needs?|can|may|is|holds|contains)\b', point['said'])) else None
            if last:
                found[last] = (point['said'].strip(), line.strip())
        elif last and line.strip() and len(found[last][0]) < 280 and not re.match(r'\s*(?:\d+(?:\.\d+)*\.?\s|["{}\[<])', line) and not re.search(r'[.!?]\s*$', found[last][0]):
            found[last] = (f'{found[last][0]} {line.strip()}', found[last][1])
        else:
            last = None
    return found


def fields(lines, names, plain):
    """Rows as a table of fields has them, for the names that sentences explain. plain: says of a name whether it needs no explanation."""
    text = ' '.join(line for line in (str(one).replace('\n', ' ').strip() for one in lines) if line and line[0] not in '{[<')
    rows, sentences = [], [one for one in _ENDS.split(text[:20000]) if 8 < len(one) < 700]
    points = _points(lines, set(names))
    for name in dict.fromkeys(names):
        if not re.fullmatch(r'[A-Za-z_][\w-]{0,40}', name):
            continue
        if name in points:
            said, line = points[name]
            optional = re.match(r'(?i)optional\b[\s,;:.]*(?:but\s+)?', said)
            rows.append({'name': name, 'description': said[:300], 'evidence': line[:300], **({'required': False} if optional else {})})
            continue
        for sentence in sentences:
            if name not in sentence:
                continue
            found = about(name, sentence)
            if found and canonical(found[0]) != canonical(name) and (found[1] or not plain(name)):
                rows.append({'name': name, 'description': found[0][:300], 'evidence': sentence.strip()[:300]})
                break
    return rows


_ALL_NEEDED = re.compile(r'(?i)(?<!not )\b(?:all|both|each|every)\b (?:(?:of )?the |of these |these )?(?:(?:two|three|four|five|six|seven|eight|nine|ten|\d+|above|following|listed|body|input|request|json|xml)\s+)*(?:fields?|parameters?|attributes?|elements?|tags?)'
                         r'(?: (?:above|below|listed|(?:in|of) the (?:request|body|message|payload|table)(?: body)?))? (?:is|are) (?:all )?(?:required|mandatory|compulsory)\b(?P<but>[^.;\n]*)'
                         r'|\btous les champs (?:de la requête )?sont (?:obligatoires|requis)\b(?P<sauf>[^.;\n]*)|\btodos os campos (?:do pedido )?são obrigatórios\b(?P<exceto>[^.;\n]*)')
_NEEDED_LIST = re.compile(r'(?i)\s*(?:\d+(?:\.\d+)*\.?\s+)?(?:required|mandatory|compulsory) (?:(?:request|body|input|json|xml) )?(?:fields|parameters|attributes|elements)\s*:?\s*$')
_NEXT_PART = re.compile(r'\s*\d+(?:\.\d+)+\.?\s+\S')
_NOT_ALL = re.compile(r'(?i)\b(?:except|unless|other than|apart from|but|excluding|sauf|exceto)\b')


def needed(lines, names):
    """{field of the request: (is it required, the words that say so)}: “All four request fields are required”, and a list below “Required fields”."""
    found, listed = {}, False
    for line in (one for text in lines for one in str(text).splitlines()):
        if line.lstrip()[:1] in ('{', '[', '<'):
            continue
        said = _ALL_NEEDED.search(line)
        if said:
            but = next((one for one in said.groupdict().values() if one), '')
            spared = {name for name in names if _NOT_ALL.search(but) and re.search(rf'(?<![\w.]){re.escape(name)}(?![\w])', but)}
            if _NOT_ALL.search(but) and not spared:
                continue  # “unless stated otherwise”: the rows of the fields say which.
            for name in names:
                found.setdefault(name, (name not in spared, re.sub(r'\s+', ' ', said[0]).strip()))
        if _NEEDED_LIST.match(line):
            listed = True
        elif listed and (_NEXT_PART.match(line) or re.match(r'(?i)\s*(?:optional|response)\b[^.]{0,40}$', line)):
            listed = False
        elif listed and (point := _POINT.match(line)) and point['name'] in names:
            found.setdefault(point['name'], (True, line.strip()[:300]))
    return found


def with_need(fields, lines, names):
    """The rows of the fields of a request with what sentences say about all of them. What a row says itself stays."""
    said, there = needed(lines, names), {canonical(field['name'].split('.')[-1]) for field in fields}
    for field in fields:
        word = said.get(field['name'].split('.')[-1])
        if word and field.get('required') is None and not re.search(r'(?i)\boptional\b|\bonly (?:if|when|for)\b|\bif (?:any|available|present|known)\b', field.get('description') or ''):
            field.update(required=word[0], required_evidence=word[1][:300])
    return fields + [{'name': name, 'description': '', 'evidence': word[1][:300], 'required': word[0]} for name, word in said.items() if canonical(name) not in there]
