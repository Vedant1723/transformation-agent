"""What a document writes about the values of a result code: a list such as 00 | Success, or "200 means success" beside the field."""
import re

from app.transformations.languages import english

GOOD = set('success successful successfully succeeded ok approved accepted completed paid processed valid posted settled done'.split())
BAD = re.compile(r'\b(?:not|un\w+|in(?:valid|sufficient|correct|active)|fail\w*|error\w*|den(?:y|ied)|declin\w+|reject\w+|no|never|cannot|partial\w*|pending|processing|duplicate|already|expired|missing|unknown|blocked|wrong|but|cancel\w+|revers\w+)\b')
VALUE = r'-?\d{1,5}|[A-Z]{1,5}[-_]?\d{1,5}|true|false|[A-Z][A-Z_]{1,30}|[YN]'
# 0 = success; 00: Successful; 1 (paid); 200 means success; 0 on success.
PAIR = re.compile(rf'(?<![\w.-])["“\'‘]?(?P<value>{VALUE})["”\'’]?\s*(?:=>|→|=|:|–|—|-|\(|\b(?:means?|is|are|for|on|if|when|stands? for|indicates?|signifie|significa)\b)\s*(?:the |a |an )?["“]?(?P<said>[A-Za-zÀ-ÿ][^,;|/\n()=]{{0,60}})')
# 1 success, 0 failure; S for success; 200 or 201 success. Without a sign between them, only a word for how it went is a meaning.
WENT = r'(?:succes\w*|approved|accepted|posted|paid|completed|ok|good|fail\w*|error\w*|reject\w*|declin\w*|denied|pending|processing|invalid|duplicate|timeout|échec|erreur|réussi\w*|sucesso|falha|erro)'
SHORT = re.compile(rf'(?:^|(?<=[,;/(|]\s)|(?<=[,;/(|])|(?<=\b(?:or|ou)\s)|(?<=\band\s)|(?<=\.\s))["“\'‘]?(?P<value>\d{{1,5}}|[A-Z]{{1,5}}[-_]?\d{{1,5}}|[A-Z](?=["”\'’]?\s*(?:=|:|→|–|-|(?:is|means|for|on|if|when)\b)))["”\'’]?(?:\s*(?:=>|→|=|:|–|-)\s*|\s+(?:(?:is|are|means?|for|on|if|when)\s+)?)(?:an? |the )?(?P<said>(?i:{WENT})(?=\s*(?:$|[,;.)/|]|\b(?:in|on|at|by|when|if|with|or|and|as)\b))[^,;|/\n()=]{{0,60}})')
# 00, 08: success; 200 or 201 = done. What is said about the last one goes for all of them.
MORE = re.compile(rf'(?<![\w.-])(?P<values>(?:["“\'‘]?(?:{VALUE}|[A-Z])["”\'’]?\s*(?:,|/|&|\bor\b|\band\b|\bou\b|\bet\b|\be\b)\s*)+)["“\'‘]?$')
# 08 = already posted (treat as success).
STILL_GOOD = re.compile(r'(?i)\b(?:treat(?:ed)?|count(?:s|ed)?|consider(?:ed)?|regard(?:ed)?|handled?) (?:it |this |them )?(?:also )?as (?:an? )?(?:success\w*|paid|posted|ok|good|completed?)\b|\balso (?:an? )?success')
# Success = 0, Failed = 1.
TURNED = re.compile(rf'(?P<said>[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ ]{{1,30}}?)\s*(?:=|:|\()\s*["“\'‘]?(?P<value>-?\d{{1,5}}|[A-Z]{{1,3}}\d{{1,5}})\b')
# 00 | Success; 00 - Success; and only with a code that looks like one 00 Success: "4 Successful payments" is a heading.
ROW = re.compile(rf'^\W*(?:(?P<value>{VALUE})\s*(?:\||:|=|–|—|-|\t)\s*|(?P<bare>0\d*|\d{{2,5}}|[A-Z]{{1,5}}[-_]?\d{{1,5}})\s+(?=[A-ZÀ-Þ]))(?P<said>[^|]{{2,120}})')
HTTP = {'200', '201', '202', '204', '302', '400', '401', '402', '403', '404', '405', '406', '408', '409', '410', '415', '422', '429', '500', '501', '502', '503', '504'}


def says_good(text):
    said = english(str(text or '')).lower()
    if STILL_GOOD.search(said) and not re.search(r'\b(?:not|never)\b', said):
        return True
    # “Success, but the member is in arrears”: it worked, and there is something to add.
    first, but, more = re.match(r'(.*?)[\s,;.]*(\b(?:but|although|with (?:a )?(?:warnings?|remarks?|notes?))\b)?((?(2).*))$', said, re.S).groups()
    said = first if but and re.match(r'success|ok\b|approved|accepted|posted|processed', first.strip()) and not re.search(r'\b(?:not|pending|fail\w*|never|reject\w*|declin\w*)\b', more) else said
    return bool(set(re.findall(r'[a-z]+', said)) & GOOD) and not BAD.search(said)


def meanings(text):
    """{value: what it means} where a description says it: 0 = pending, 1 = paid, 2 = failed. Empty when it lists nothing."""
    text = str(text or '')
    # A word says something itself: SUCCESSFUL - money was taken.
    told = lambda value, said: f'{value.replace("_", " ")} {said}' if re.fullmatch(r'[A-Z_]{4,}', value) else said
    found = {}
    for m in sorted([*PAIR.finditer(text), *SHORT.finditer(text)], key=lambda m: m.start('value')):
        said, after = m['said'].strip(' .”"'), re.match(r'\s*(?:\(([^()]{3,60})\)|,\s*(counts? as [^,;.]{2,30}|treat(?:ed)? (?:it )?as [^,;.]{2,30}))', text[m.end():])
        said = f'{said}, {after[1] or after[2]}' if after and STILL_GOOD.search(after[0]) else said
        kind = lambda one: 'number' if one.isdigit() else 'word' if one.isalpha() else 'code'
        before = MORE.search(text[:m.start('value')])
        same = [one for one in re.findall(rf'{VALUE}|[A-Z]', before['values']) if kind(one) == kind(m['value'])] if before else []
        for one in [*same, m['value']]:
            if one == m['value'] or one not in found:
                found.setdefault(one, told(one, said))
    turned = {m['value']: m['said'].strip() for m in TURNED.finditer(text)}
    return turned if len(turned) > len(found) or turned and not any(map(says_good, found.values())) and any(map(says_good, turned.values())) else found


def fits(value, row):
    """Can the field hold this value? 200 is no code of two digits."""
    if row.get('type') == 'number' and not re.fullmatch(r'-?\d+', value) or row.get('type') == 'boolean' and value not in ('true', 'false'):
        return False
    size = row.get('length') or row.get('max_length')
    return not (size and len(value) > size) and not (row.get('length') and len(value) != row['length'])


# Allowed values: A, B or C. "sure" announces a list; after "can be" a list is one only when its words look like codes.
LISTED = re.compile(r'(?i)(?:(?P<sure>\b(?:possible|allowed|accepted|valid|expected|permitted|supported)\s+(?:values?|status(?:es)?|states?|options?|codes?)(?:\s+(?:are|is|include))?|\bone of\b|\benum\b|'
                    r'\bvaleurs?\s+(?:possibles?|autoris[ée]es?|admises?|accept[ée]es?)|\bvalores?\s+(?:poss[íi]ve(?:is|l)|permitidos?|aceit[eo]s?|v[áa]lidos?)|\b(?:values?|valeurs?|valores?|options?)(?=\s*(?:are\b|:|=)))|'
                    r'\b(?:status(?:es)?|states?|statuts?|estados?|either|can be|could be|may be|will be|is|peut être|pode ser))(?=\s*(?:are\b|is\b)?\s*[:=(-]?\s*(?P<values>.+))')


def listed(text):
    """The values that a description allows: PENDING, PAID or FAILED. [] when it names none."""
    def values(piece):
        found = [one.strip(' "\'`“”‘’.') for one in re.split(r',|/|\||\bor\b|\band\b|\bou\b|\bet\b|\be\b', re.split(r'\.\s|[;)]', piece)[0]) if one.strip(' "\'`“”‘’.')]
        return found if 1 < len(found) <= 30 and all(re.fullmatch(r'[\w.-]{1,40}', one) for one in found) else []
    codes = lambda found: found if all(re.fullmatch(r'[A-Z][A-Z0-9_.-]*|\d{1,5}', one) for one in found) else []
    text = str(text or '').strip()
    for match in LISTED.finditer(text):
        found = values(match['values'])
        if found and (match['sure'] or codes(found)):
            return found
    found = values(text)
    return found if len(found) > 1 and codes(found) and not all(one.isdigit() for one in found) else []


def rows_of(lines):
    """[(code, what it means, the line)] of the lines that explain a code."""
    return [(m['value'] or m['bare'], m['said'], line) for line in lines if (m := ROW.match(line))]


def code_list(lines):
    """The lines of a list of result codes: at least two, with one for success. Empty when these are no such list."""
    from app.transformations import value_meanings
    found = rows_of(lines)
    if not (len({value for value, _, _ in found}) > 1 and any(says_good(said) for _, said, _ in found)):
        return value_meanings.list_of_results(lines)
    return [line for _, _, line in found] if len({value for value, _, _ in found}) > 1 and any(says_good(said) for _, said, _ in found) else []


def success(row, listed):
    """(the values of this field that mean success, the words of the document that say so), or None. row: the field in its table; listed: rows_of(the document)."""
    said = {value: text for value, text in meanings(row.get('description')).items() if fits(value, row)}
    good = [value for value, text in said.items() if says_good(text)]
    if good:
        return good, row.get('evidence') or row['description']
    lists = {'http': [one for one in listed if one[0] in HTTP], 'own': [one for one in listed if one[0] not in HTTP]}
    own = any(says_good(text) for _, text, _ in lists['own'])
    for kind in ('own', 'http'):
        # 200 and 404 are the ones of HTTP, unless the partner's own list has them, or its field is one for them.
        rows = listed if kind == 'own' and own else lists[kind]
        good = [(value, line) for value, text, line in rows if says_good(text) and fits(value, row)]
        if len(rows) > 1 and good and (kind == 'own' or row.get('type') == 'number'):
            best = [one for one in good if re.search(r'(?i)succ|réuss|suces', one[1])] or good
            values = list(dict.fromkeys(value for value, _ in best))
            return (values, best[0][1]) if len(values) <= 3 else None
    return None


def made_up(values, rows, built):
    """The fields of a sample whose value is nobody's: a sample that was built from a field table has 0, false and nothing where the table shows no example."""
    shown = {row.get('path') for row in rows if row.get('example') not in (None, '')}
    return {name for name in values if name not in shown} if built else set()


def explained(rows):
    """{field: {value: what it means, in English}} for the fields whose values a field table lists or explains."""
    found = {}
    for row in rows:
        if not row.get('path'):
            continue
        told = {value: english(said) for value, said in meanings(row.get('description')).items()}
        found[row['path']] = told if len(told) > 1 or any(map(says_good, told.values())) else {str(value): str(value) for value in row.get('enum') or []}
    return {name: told for name, told in found.items() if told}
