"""What a document says about how a value is written: an example in its description, the pattern of a date, cents, and the country code of a phone number."""
import re

_DATE = r'\d{2,4}[-/]\d{2}[-/]\d{2,4}(?:[ T]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?)?'
EXAMPLE = re.compile(r'(?i)(?:\be\.?\s?g\b\.?|\bfor example|\bexamples?\b|\bsample\b(?! rate)|\bpar exemple|\bexemples?\b|\bpor exemplo|\bexemplos?\b|\bmfano\b)\s*(?:is|value|=|:|,|-)?\s*[:=]?\s*'
                     rf'(?:["“\'`‘](?P<quoted>[^"”\'`’]{{1,80}})["”\'`’]|(?P<bare>{_DATE}|[^\s,;)"”]{{2,60}}))')
PATTERN = re.compile(r"(?<![A-Za-z])(?P<a>[Yy]{4}|[Yy]{2}|[Dd]{2}|[Mm]{2,3})(?P<s>[-/. ]?)(?P<b>[Mm]{2,3}|[Dd]{2})(?P=s)(?P<c>[Yy]{4}|[Yy]{2}|[Dd]{2})"
                     r"(?:(?P<gap> ?'?T'? ?| |)[Hh]{2}(?P<t>:?)[Mm]{2}(?P<sec>(?P=t)[Ss]{2})?(?P<ms>\.[Ss]{3})?)?(?P<zone>'?Z'?|XXX)?(?![A-Za-z])")
CENTS = re.compile(r'(?i)(?<!not )(?<!never )(?<!than )\b(?:in|as|of|to)\s+(?:the\s+)?(?:cents?|kobo|pesewas?|ngwee|thebe|tambala|lisente|butut|santim|piast(?:er|re)s?|paise|centimes?|centavos?|c[êe]ntimos?|minor\s+(?:currency\s+)?units?|(?:currency|money)[\'’]?s?\s+(?:minor|smallest|lowest)\s+units?|(?:smallest|lowest|lower|minor|smaller)\s+(?:currency\s+)?(?:units?|denominations?)(?:\s+of\s+the\s+currency)?)\b|'
                   r'\b(?:two|2)\s+implied\s+decimals?\b|\bmultipl\w+\s+by\s+100\b|\ben\s+centimes\b|\bem\s+c[êe]ntimos\b')
# “Cents.”, “integer cents” and “x100 integer”, which say it without a preposition.
CENTS_ALONE = re.compile(r'(?i)(?<![\w.])(?:x|×|\*)\s?100\b|^\W*(?:integer\s+|whole\s+)?(?:cents|kobo|pesewas?|minor units?|centimes|centavos|c[êe]ntimos)\b|\b(?:integer|whole|number of)\s+(?:cents|kobo|pesewas|centimes|centavos)\b|\b(?-i:[A-Z]{3})\s+(?:cents|kobo|pesewas|minor units?|centimes|centavos)\b')
INTERNATIONAL = re.compile(r'(?i)\binternational\s+format\b|\b(?:with|including|incl\.?|starting with|prefixed (?:with|by)|preceded by|avec|com)\s+(?:the\s+|l.|o\s+)?(?:country\s+code|indicatif|c[óo]digo do pa[íi]s)\b|\bE\.?\s?164\b|\bformat\s+international\b')


_SIGNS = r'(?:(?:alpha\s?-?numeric|numeric|alphabetic|decimal|random|unique|ascii|latin)\s+)?(?:char(?:acter)?s?|digits?|letters?|symbols?|signs?|caract[èe]res?|chiffres?|lettres|caracteres|d[íi]gitos?|letras)\b'
_BETWEEN = re.compile(rf'(?i)(?<![\d.,/-])(\d{{1,4}})\s*(?:-|–|to|and|[àa]|et|até)\s*(\d{{1,4}})[\s-]+{_SIGNS}')
_AT_MOST = re.compile(rf"(?i)\b(?:max(?:imum|imo)?|up to|at most|(?:no|not) (?:more|longer) than|jusqu'[àa]|at[ée]|limited to)(?:\s+(?:length|size|longueur|tamanho))?(?:\s+(?:of|is|de))?\s*[:=]?\s*(\d{{1,4}})\b(?!\s*(?:decimals?|digits? after|places|%|percent|days?|hours?|hrs?|min(?:ute)?s?|sec(?:ond)?s?|months?|years?|items?|records?|entries|rows|times|[KMG]B|attempts|retries|transactions?|requests?))(?!\s?[.,]\d)")
_OR_LESS = re.compile(rf'(?i)(?<![\d.,/-])(\d{{1,4}})[\s-]+{_SIGNS}\s*(?:or (?:less|fewer)|at most|max(?:imum)?\b|in length max)')
_EXACTLY = re.compile(rf'(?i)(?:\bexactly\s+|\bmust (?:be|have|contain)\s+(?:exactly\s+)?|\bfixed\s+|\bunique\s+|\bwith\s+|\ba\s+|\ban\s+|\()(\d{{1,3}})[\s-]+{_SIGNS}(?!\s*(?:or|max|min|after|prefix|code|before))')


def limits(text):
    """How long a value may be, by its description: {'length': 22} for “(22 digits)”, {'min_length': 6, 'max_length': 12} for “6-12 characters”, {'max_length': 20} for “max 20”."""
    text = str(text or '')
    found = _BETWEEN.search(text)
    if found and int(found[1]) < int(found[2]):
        return {'min_length': int(found[1]), 'max_length': int(found[2])}
    found = _AT_MOST.search(text) or _OR_LESS.search(text)
    if found:
        return {'max_length': int(found[1])}
    found = _EXACTLY.search(text)
    return {'length': int(found[1])} if found and int(found[1]) > 2 else {}


def example(text, kind=''):
    """The value that a description shows: e.g. 254712345678. '' when what follows is only words."""
    for found in EXAMPLE.finditer(str(text or '')):
        value = (found['quoted'] or found['bare'].rstrip('.,:')).strip()
        if kind == 'number' and not re.fullmatch(r'-?\d+(?:\.\d+)?', value) or kind == 'boolean' and value.lower() not in ('true', 'false'):
            continue
        if found['quoted'] or re.search(r'\d|_|@', value) or len(value) > 1 and value.isupper():
            return value
    return ''


def date_pattern(text):
    """How a description says that a date is written: yyyyMMddHHmmss, dd/MM/yyyy, epoch milliseconds. '' when it does not say."""
    text = str(text or '')
    if re.search(r'(?i)\bepoch\b|\bunix\b|\bmilliseconds since\b', text) or re.search(r'(?i)^\W*(?:in )?millis(?:econds?)?\b|\btimestamp\b.{0,20}\b(?:ms|millis\w*)\b|\b(?:ms|millis\w*)\s+timestamp\b', text):
        return 'epoch milliseconds' if re.search(r'(?i)milli|\bms\b', text) else 'epoch seconds'
    for found in PATTERN.finditer(text):
        parts = [found[k] for k in 'abc']
        if {p[0].lower() for p in parts} != {'y', 'm', 'd'}:
            continue
        written = found['s'].join('M' * len(p) if p[0].lower() == 'm' else p.lower() for p in parts)
        if found['gap'] is not None and found['t'] is not None:
            written += ("'T'" if 'T' in found['gap'] else ' ' if ' ' in found['gap'] else '') + f"HH{found['t']}mm" + (f"{found['t']}ss" if found['sec'] else '') + ('.SSS' if found['ms'] else '')
        return written + ("'Z'" if found['zone'] and 'Z' in found['zone'] else 'XXX' if found['zone'] else '')
    clock = re.search(r"(?<![A-Za-z])[Hh]{2}(:?)[Mm]{2}((?:\1)[Ss]{2})?(?![A-Za-z])", text)  # Only the time of day.
    return f"HH{clock[1]}mm" + (f'{clock[1]}ss' if clock[2] else '') if clock else ''


# GHS 1.00 is sent as 100; 10.50 becomes 1050; 1 pula = 100 thebe.
_AS = re.compile(r'(?i)(?<![\w.,])(?:[A-Z]{3}\s*)?(\d+(?:\.\d{1,2})?)(?:\s*[A-Z]{3})?\s*(?:=|->|→|is|are|as|becomes?|must be|should be|(?:is\s+|are\s+)?(?:sent|written|given|passed|represented|expressed|entered)\s+(?:as|like)|means)\s*["“\']?(\d+)(?![\w.]*\d)')


# 1000 for NGN 10.00; 1050 means 10.50.
_FOR = re.compile(r'(?i)(?<![\w.,])(\d{3,})\s*(?:for|means|stands for|represents|=|is|equals?(?: to)?)\s*(?:[A-Z]{3}\s*(?=\d))?(\d+(?:\.\d{2})?)(?:\s*[A-Z]{3})?(?![\w.]*\d)')


def in_cents(text, name=''):
    """Is this amount a hundred times the one in the currency: in cents, in thebe, or shown by an example such as 10.50 = 1050? name: amount_cents says it as well."""
    text = str(text or '')
    if re.search(r'(?<=[a-z\d])(?:In)?(?:Cents|Kobo|Minor(?:Units?)?)$|_(?:in_)?(?:cents|kobo|minor(?:_units?)?)$|_(?:IN_)?(?:CENTS|KOBO|MINOR(?:_UNITS?)?)$|^cents$', name or ''):
        return True
    return bool(CENTS.search(text)) or bool(CENTS_ALONE.search(text)) or any(float(one) and abs(float(other) - 100 * float(one)) < .001 for one, other in _AS.findall(text)) or any(
        float(one) and abs(float(other) - 100 * float(one)) < .001 for other, one in _FOR.findall(text))


def with_country_code(text):
    return bool(INTERNATIONAL.search(str(text or '')))


def conversions_for(rows, described, unknown, ours):
    """({partner field: conversion}, {partner field: why}, [the ones to look at]) for a request, where only the description says how a value is written.

    rows: {partner field: mapping row}; described: {partner field: description}; unknown: the fields whose sample shows no value; ours: {our field: value}."""
    from app.transformations import billing_terms, conversions, roles
    from app.transformations.meaning import kind_of, read_date
    formats, reasons, look = {}, {}, []
    for name, row in rows.items():
        text, source = described.get(name), str(row.get('source_field') or '')
        if not text or name not in unknown or not source or source[0] == '=':
            continue
        why = f'The document says: “{text.strip().rstrip(".")[:120]}”'
        pattern, value = date_pattern(text), ours.get(source)
        path = tuple(source.split('.'))
        if pattern and source.startswith('@now'):
            row['source_field'], reasons[name] = f'@now:{pattern}', why
        elif pattern and kind_of(value, path) == 'date':
            before = conversions.pattern_of(value, path)
            read = re.sub(r"'Z'$", 'XXX', before) if pattern.startswith('epoch') or pattern.endswith(('XXX', "'Z'")) else (read_date(value, True) or ('', before))[1]
            if before != pattern:
                formats[name], reasons[name] = f'date:{read}>{pattern}', why
        elif in_cents(text) and 'amount' in ((billing_terms.concept(path) or ('',))[0], roles.role(path, value)[0]):
            formats[name], reasons[name] = 'times:100', why
            look.append(name)  # UGX and RWF have no cents, and there the partner may mean the amount as it is.
        elif with_country_code(text) and (conversions.phone_style(value or '') or ('',))[0] in ('0', 'national'):
            reasons[name] = why + ', and ours starts with 0'
            look.append(name)
    return formats, reasons, look
