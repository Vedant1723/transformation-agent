"""How a value has to be written for the other side: the date pattern, the country code of a phone number, decimals, cents and capitals.

Both samples are compared. What differs in form becomes a conversion in the template, and a line of plain words for the person.
A conversion is a short text such as date:yyyy-MM-dd>dd/MM/yyyy, so it can be sent, saved and changed like a mapping.
"""
import json
import re
from urllib.parse import quote

from app.transformations import places
from app.transformations.meaning import CLOCK, DATES, PLAIN_DATES, is_time, kind_of, read_date, when, words

AS_IS = 'none'
# Country calling codes, for telling 250788123456 from 0788123456.
CALLING = ('211', '212', '213', '216', '218', '220', '221', '222', '223', '224', '225', '226', '227', '228', '229', '230', '231', '232', '233', '234', '235', '236', '237', '238', '239',
           '240', '241', '242', '243', '244', '245', '246', '248', '249', '250', '251', '252', '253', '254', '255', '256', '257', '258', '260', '261', '262', '263', '264', '265', '266', '267', '268', '269',
           '27', '20', '91', '971', '966', '44', '33', '351', '1')
PATTERNS = {pattern for _, _, pattern in DATES + PLAIN_DATES + CLOCK} | {'MM/dd/yyyy', 'MM/dd/yyyy HH:mm:ss', 'MM/dd/yyyy HH:mm', 'MM-dd-yyyy', 'epoch seconds', 'epoch milliseconds'}
CENTS = {'cent', 'cents', 'minor', 'subunit', 'kobo', 'ngwee', 'centime', 'centimes'}
EXAMPLE = {'yyyy': '2026', 'yy': '26', 'MMM': 'Dec', 'MM': '12', 'dd': '22', 'HH': '14', 'mm': '30', 'SSS': '000', 'ss': '00', "'T'": 'T', "'Z'": 'Z', 'XXX': '+03:00', 'Z': '+0300'}
PARTS = {'yyyy': '%Y', 'yy': '%y', 'MMM': '%b', 'MM': '%m', 'dd': '%d', 'HH': '%H', 'mm': '%M', 'ss': '%S'}


def _quote(text):
    return json.dumps(text, ensure_ascii=False)


def _ending(text):
    """What follows the seconds in a sample, as a pattern: milliseconds, a Z or an offset."""
    match = re.search(r'\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d|[+-]\d{4})?$', text)
    if not match:
        return ''
    return ('.SSS' if match[1] else '') + ("'Z'" if match[2] == 'Z' else 'XXX' if match[2] and ':' in match[2] else 'Z' if match[2] else '')


# ------------------------------------------------------------------ phone numbers

def phone_style(text):
    """(how it starts, country code): '+' and 250, '' and 250, '0' or 'national' without one. None when it is no phone number."""
    text = re.sub(r'[\s-]', '', str(text))
    match = re.fullmatch(r'(\+|00)?(\d{7,15})', text)
    if not match:
        return None
    digits = match[2]
    code = next((c for c in sorted(CALLING, key=len, reverse=True) if digits.startswith(c) and 7 <= len(digits) - len(c) <= 10), '')
    if match[1]:
        return ('+' if match[1] == '+' else '00'), code
    if digits.startswith('0'):
        return '0', ''
    # Without a plus, only the length tells a country code from the start of a national number.
    return ('', code) if code and len(digits) >= 11 else ('national', '')


# Numbers that are given to a thing. They are no phone numbers, however much they look like one.
_OF_THINGS = {'meter', 'policy', 'smartcard', 'decoder', 'iuc', 'bill', 'student', 'ticket', 'plot'}
_OF_CUSTOMERS = {'account', 'customer', 'subscriber', 'id', 'reference', 'card'}


def misplaced(conversion, *names):
    """Is the number of something else written like a phone number? The meter 14128837465 becomes 04128837465, which is the one of somebody else."""
    kind, _, rest = str(conversion or '').partition(':')
    if kind != 'phone':
        return False
    named = {word for name in names for word in words(re.sub(r'^\{[^}]*\}', '', next((part for part in reversed(str(name).split('.')) if not part.isdigit()), '')))}
    if named & {'phone', 'contact', 'wallet'}:
        return False
    code = rest.partition('/')[2] or rest.lstrip('+0')
    # The account of a customer can be his phone number, but not one of a country that is nowhere near.
    return bool(named & _OF_THINGS) or bool(named & _OF_CUSTOMERS) and code[:1] not in ('', '2')


def _phone(target, source):
    wanted, given = phone_style(target), phone_style(source)
    if not wanted or not given or wanted == given:
        return None
    code = wanted[1] or given[1]
    start = {'+': '+' + code, '00': '00' + code, '': code, '0': '0', 'national': ''}[wanted[0]]
    if wanted[0] in ('+', '00', '') and not code:
        return None
    return f'phone:{start}' + (f'/{code}' if code and not start.endswith(code) else '')


# ------------------------------------------------------------------ choosing a conversion

GROUPED = re.compile(r'-?\d{1,3}(?:,\d{3})+(?:\.\d+)?')


def propose(target, source, target_path=(), source_path=()):
    """(conversion, is it certain) that turns the source sample's form into the target sample's, or None when it can go as it is."""
    if target is None or source is None or isinstance(target, bool) or isinstance(source, bool):
        return None
    wanted, given = kind_of(target, target_path), kind_of(source, source_path)
    a, b = str(target).strip(), str(source).strip()
    if GROUPED.fullmatch(b) and re.fullmatch(r'-?\d+(\.\d+)?', a):
        return 'plain', True  # 37,600.00 is no number for the other side.
    if wanted == 'date' and given in ('date', 'digits', 'number'):
        one, two = read_date(a, when(target_path) or True), read_date(b, when(source_path) or given == 'date')
        if not one or not two:
            return None
        end, given_end = _ending(a), _ending(b)
        zoned = lambda ending: ending.endswith(("'Z'", 'XXX', 'Z'))
        if one[1] == two[1] and end != given_end and {end, given_end} == {"'Z'", ".SSS'Z'"}:
            return f"date:{two[1]}{given_end}>{one[1]}{end}", True  # Many read a time letter by letter, and stop at milliseconds that they do not know, or miss.
        if one[1] == two[1] and (end == given_end or zoned(end) and zoned(given_end)):
            return None  # 14:30Z and 14:30+03:00 both say which time they mean.
        # The time stays as it is written. Only an offset is worked out, and then the source's own has to be read too. A number counts from one moment.
        read = two[1] + (given_end.replace("'Z'", 'XXX') if end.endswith(('XXX', 'SZ')) or end == 'Z' or one[1].startswith('epoch') else '')
        return f'date:{read if zoned(read) else two[1]}>{one[1]}{end}', True
    if given == 'date' and wanted == 'number' and not isinstance(target, str) and is_time(target_path):
        # "timestamp": 0 asks for a number and does not say of what. Most count milliseconds.
        two = read_date(b, when(source_path) or True)
        read = two[1] + _ending(b).replace("'Z'", 'XXX') if two else ''
        return (f'date:{read if read.endswith(("XXX", "Z")) else two[1]}>epoch milliseconds', False) if two and not two[1].startswith('epoch') else None
    if wanted == 'phone' or 'phone' in words(target_path[-1] if target_path else '') and wanted in ('digits', 'number'):
        found = _phone(a, b) if given in ('phone', 'digits', 'number') else None
        return (found, True) if found else None
    if given in ('number', 'digits') and wanted in ('number', 'digits') and not re.match(r'0\d', b):
        named = set(words(target_path[-1] if target_path else '')) | set(words(source_path[-1] if source_path else ''))
        money = bool(named & {'amount', 'total', 'balance', 'price', 'fee', 'tax', 'due', 'outstanding'})
        try:
            x, y = float(a), float(b)
        except ValueError:
            return None
        if target_path and str(target_path[-1]) == '4' and re.fullmatch(r'\d{12}', a) and not re.fullmatch(r'\d{12}', b):
            return 'minor:12', True  # The amount of an ISO message: 12 digits, in cents.
        cents = {w.lower() for w in re.findall(r'[A-Za-z][a-z]*', str(target_path[-1]) if target_path else '')} & CENTS
        telling = lambda text: len(re.sub(r'\D', '', text).strip('0')) >= 2  # 10 and 1000 are a hundred times apart by chance; 15.75 and 1575 are not.
        if y and '.' not in a and (cents or money and telling(a) and abs(x - y * 100) < .001):
            return 'times:100', bool(cents)
        if y and x and money and '.' not in b and telling(b) and abs(x * 100 - y) < .001:
            return 'times:0.01', False
        # A number in JSON has no fixed number of decimals; a text such as 1500.00 has.
        match = re.fullmatch(r'-?\d+\.(\d{1,4})', a) if isinstance(target, str) else None
        if match and (isinstance(source, (int, float)) or not re.fullmatch(r'-?\d+\.\d{%d}' % len(match[1]), b)):
            return f'decimals:{len(match[1])}', True
        return None
    if a != b and a.casefold() == b.casefold() and re.search(r'[A-Za-z]', a):
        if {w.lower() for w in re.findall(r'[A-Za-z][a-z]*', str(target_path[-1]) if target_path else '')} & {'message', 'description', 'desc', 'text', 'reason', 'narration', 'note', 'remark', 'remarks'}:
            return None  # A sentence for people. “ok” beside “OK” in two samples is no rule for the next one.
        return ('upper', True) if a == a.upper() else ('lower', True) if a == a.lower() else None
    return None


def for_source(conversion, source):
    """A date conversion that was decided for another sample, for how this source writes its dates."""
    if not conversion.startswith('date:') or source in (None, ''):
        return conversion
    before, _, after = conversion[5:].partition('>')
    now = read_date(source, True)
    if not now or before.startswith(now[1]):
        return conversion
    return '' if now[1] == after else f'date:{now[1]}>{after}'


def back(value, like, path=(), like_path=()):
    """A partner's sample value in the form our own sample has: +250788123456 as 0788123456 when ours is 0788000000. None when it does not fit."""
    if value in (None, '') or isinstance(value, bool) != isinstance(like, bool) or isinstance(like, bool):
        return None
    text, ours = str(value).strip(), str(like if like is not None else '').strip()
    kind, own = kind_of(value, path), kind_of(like, like_path)
    if not kind:
        return None
    if own == 'date' or kind == 'date' and own != 'digits':
        moment, form = read_date(text, True), read_date(ours, True)
        if not moment or not form or form[1].startswith('epoch'):
            return None
        python = next((p for _, p, pattern in DATES + PLAIN_DATES if pattern == form[1]), None)
        end = re.search(r'(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?$', ours)[0] if "'T'" in form[1] else ''
        return moment[0].strftime(python) + re.sub(r'\d', lambda m: '0', end) if python else None
    if own == 'phone' or 'phone' in words(like_path[-1] if like_path else '') and phone_style(ours):
        style, given = phone_style(ours), phone_style(text)
        if not given:
            return None
        digits = re.sub(r'\D', '', text)
        national = digits.removeprefix('00' if given[0] == '00' else '')
        national = national.removeprefix(given[1]) if given[1] else national.lstrip('0') if given[0] == '0' else national
        code = style[1] or given[1]
        return {'+': f'+{code}{national}', '00': f'00{code}{national}', '': f'{code}{national}', '0': '0' + national, 'national': national}[style[0]]
    if own in ('number', 'digits') and isinstance(like, (int, float)) or own in ('number', 'digits') and kind in ('number',):
        try:
            number = float(text)
        except ValueError:
            return None
        number = int(number) if number == int(number) and not (isinstance(like, str) and '.' in ours) else number
        return number if isinstance(like, (int, float)) else f'{number:.{len(ours.partition(".")[2])}f}' if '.' in ours else str(number)
    if isinstance(like, (int, float)):
        return None
    return text


def valid(conversion):
    """Is this a conversion that render() understands?"""
    if conversion in ('', AS_IS, 'upper', 'lower', 'first', 'rest', 'trim', 'plain'):
        return True
    kind, _, rest = conversion.partition(':')
    if kind == 'date':
        before, arrow, after = rest.partition('>')
        return bool(arrow) and all(p in PATTERNS or re.fullmatch(r"(?:[yMdHhmsSaZXE]+|'[^'\"]{0,12}'|[-/.:, ])+", p) for p in (before, after))
    if kind == 'phone':
        return re.fullmatch(r'(?:\+|00)?\d{0,4}(?:/\d{1,4})?', rest) is not None
    if kind == 'decimals':
        return re.fullmatch(r'[0-6]', rest) is not None
    if kind == 'times':
        return re.fullmatch(r'\d{1,7}(?:\.\d{1,7})?', rest) is not None and float(rest) > 0
    if kind == 'max':
        return re.fullmatch(r'[1-9]\d{0,3}', rest) is not None
    if kind == 'minor':
        return re.fullmatch(r'[1-9]|1\d', rest) is not None
    if kind in ('currency', 'country'):
        return rest == 'number' or kind == 'country' and rest in places.FORMS
    return False


# ------------------------------------------------------------------ writing it

def write(conversion, expr, number=False):
    """The FreeMarker expression that converts the value. It always gives text.

    number: the input holds a number, and the template has no setting for how numbers become text. Then 1500 would turn into 1,500."""
    kind, _, rest = conversion.partition(':')
    amount, said = (expr, f'{expr}?c') if number else (f'{expr}?number', expr)
    if kind == 'date':
        before, _, after = rest.partition('>')
        if before == 'epoch milliseconds':
            moment = f'{amount}?number_to_datetime'
        elif before == 'epoch seconds':
            moment = f'({amount} * 1000)?number_to_datetime'
        else:
            moment = f'{said}?{"datetime" if re.search("[Hhms]", before) else "date"}({_quote(before)})'
        if after == 'epoch milliseconds':
            return f'{moment}?long?c'
        if after == 'epoch seconds':
            return f'({moment}?long / 1000)?floor?c'
        return f'{moment}?string({_quote(after)})'
    if kind == 'phone':
        start, _, code = rest.partition('/')
        code = code or start.lstrip('+').removeprefix('00' if start.startswith('00') else '')
        code = '' if start == '0' and not rest.partition('/')[2] else code
        national = f'{said}?replace({_quote("^(" + chr(92) + "+?" + code + "|00" + code + "|0)" if code else "^0")}, "", "r")'
        return f'{_quote(start)} + {national}' if start else national
    if kind == 'decimals':
        return f'{amount}?string({_quote("0." + "0" * int(rest) if int(rest) else "0")})'
    if kind == 'times':
        return f'({amount} {"* " + rest if float(rest) >= 1 else "/ " + format(1 / float(rest), "g")})?c'
    if kind == 'minor':
        return f'({amount} * 100)?string({_quote("0" * int(rest))})'
    if kind == 'max':
        return f'{said}[0..*{rest}]'
    if kind in ('currency', 'country'):
        # {"UGX": "800", …}[body.currency]: what the partner has for each of ours. What is not in the list goes as it is, and never as nothing.
        pairs = places.table('currency' if kind == 'currency' else rest)
        return '({' + ', '.join(f'{_quote(ours)}: {_quote(theirs)}' for ours, theirs in pairs.items()) + '}[' + said + '?upper_case]!' + said + ')'
    return {'upper': f'{said}?upper_case', 'lower': f'{said}?lower_case', 'trim': f'{said}?trim', 'plain': f'{said}?replace(",", "")',
            'first': f'{said}?trim?keep_before(" ")', 'rest': f'{said}?trim?keep_after(" ")'}[kind]


def of_table(pairs):
    """The conversion that such a list belongs to: {"UGX": "800", …} is currency:number. '' for a list that somebody changed."""
    for conversion in ('currency:number', *('country:' + form for form in places.FORMS)):
        table = places.table('currency' if conversion.startswith('currency') else conversion.partition(':')[2])
        if len(pairs) > 1 and all(table.get(ours) == theirs for ours, theirs in pairs.items()):
            return conversion
    return ''


def pattern_of(value, path=()):
    """How a date sample is written, with what follows the seconds."""
    found = read_date(value, when(path) or True)
    return found[1] + _ending(str(value).strip()) if found else 'yyyy-MM-dd HH:mm:ss'


def write_now(pattern):
    """The time the message is sent."""
    if pattern == 'epoch milliseconds':
        return '.now?long?c'
    if pattern == 'epoch seconds':
        return '(.now?long / 1000)?floor?c'
    return f'.now?string({_quote(pattern or "yyyy-MM-dd HH:mm:ss")})'


def prefix(conversion):
    """The part that is the same for every value, such as +250. It reads better outside the ${...}."""
    kind, _, rest = conversion.partition(':')
    return rest.partition('/')[0] if kind == 'phone' else ''


def write_without_prefix(conversion, expr, number=False):
    start = prefix(conversion)
    written = write(conversion, expr, number)
    return written[len(_quote(start) + ' + '):] if start else written


def needs_locale(conversion):
    """Decimals and month names are written in the server's language unless the template says otherwise."""
    return conversion.startswith(('decimals', 'minor')) or 'MMM' in conversion


_WORLD_TIME = re.compile(r'\.now(?:\?datetime)?\?string\s*\(?\s*"[^"\n]*\'Z\'"')
UTC = '<#setting time_zone="UTC">\n'


def in_world_time(template):
    """The template with the setting that a fresh time ending in Z needs: Z says UTC, and .now is written with the clock of the server."""
    return UTC + template if _WORLD_TIME.search(template) and not re.search(r'<#setting\s+time_zone', template) else template


def example(pattern, value=None):
    """22/12/2026 for dd/MM/yyyy. value: a date to show it with, so that it does not look like another day than the one beside it."""
    if pattern.startswith('epoch'):
        return 'a number of ' + pattern[6:]
    moment = (read_date(value, True) or (None,))[0] if value not in (None, '') else None
    parts = EXAMPLE if moment is None else {**EXAMPLE, **{part: moment.strftime(code) for part, code in PARTS.items()}}
    return re.sub(r"yyyy|yy|MMM|MM|dd|HH|mm|SSS|ss|XXX|'T'|'Z'|Z", lambda m: parts[m[0]], pattern)


def label(conversion, value=None):
    """What it does, in a few words. value: what the sample has for it."""
    kind, _, rest = conversion.partition(':')
    if kind == 'date':
        return 'written as ' + example(rest.partition('>')[2], value)
    if kind == 'phone':
        start = rest.partition('/')[0]
        return f'starting with {start}' if start else 'without country code' if '/' in rest else 'without the first 0'
    if kind == 'decimals':
        return f'with {rest} decimals' if rest != '0' else 'without decimals'
    if kind == 'times':
        return 'in cents (× 100)' if rest == '100' else 'from cents (÷ 100)' if rest == '0.01' else f'multiplied by {rest}'
    if kind == 'minor':
        return f'in cents, {rest} digits'
    if kind == 'max':
        return f'the first {rest} characters'
    if kind in ('currency', 'country'):
        shown = places.table('currency' if kind == 'currency' else rest).get(str(value or '').strip().upper(), '')
        return {'number': 'as its ISO number', 'alpha3': 'in three letters', 'dial': 'as its dialling code', 'name': 'by its name'}[rest] + (f', {shown}' if shown else '')
    return {'upper': 'in capitals', 'lower': 'in small letters', 'first': 'the first word', 'rest': 'without the first word', 'trim': 'without spaces around it', 'plain': 'without the commas between thousands'}.get(kind, '')


def choices(value, path=(), conversion=''):
    """Conversions a person may want for this value, to pick from: [{'value', 'label'}]."""
    kind, found = kind_of(value, path), []
    if kind == 'date' or conversion.startswith('date:'):
        before = conversion[5:].partition('>')[0] if conversion.startswith('date:') else (read_date(value, True) or ('', ''))[1]
        found = [f'date:{before}>{p}' for p in ('yyyy-MM-dd', 'dd/MM/yyyy', 'dd-MM-yyyy', 'yyyyMMdd', "yyyy-MM-dd'T'HH:mm:ss", 'yyyy-MM-dd HH:mm:ss', 'dd/MM/yyyy HH:mm:ss', 'yyyyMMddHHmmss', 'epoch milliseconds') if p != before] if before else []
    elif kind == 'phone' or conversion.startswith('phone:'):
        rest = conversion[6:] if conversion.startswith('phone:') else ''
        code = rest.partition('/')[2] or rest.lstrip('+0') or (phone_style(value) or ('', ''))[1]
        found = ([f'phone:+{code}', f'phone:{code}', f'phone:0/{code}', f'phone:/{code}'] if code else ['phone:'])
    elif kind in ('number', 'digits'):
        found = ['decimals:2', 'decimals:0', 'times:100', 'times:0.01']
    elif GROUPED.fullmatch(str(value or '').strip()):
        found = ['plain']
    elif kind == 'currency':
        found = ['currency:number', 'lower']
    elif str(value or '').strip().upper() in places.COUNTRIES and {'country', 'tenant', 'opco'} & {*words(path[-1] if path else ''), str(path[-1] if path else '').lower().removesuffix('id')}:
        found = ['country:alpha3', 'country:number', 'country:dial', 'country:name', 'lower']
    elif kind in ('text', 'id', 'currency', ''):
        found = ['upper', 'lower', 'trim'] + (['first', 'rest'] if re.search(r'\S\s+\S', str(value or '')) else [])
    found = ([conversion] if conversion and conversion != AS_IS and conversion not in found else []) + found
    return [{'value': c, 'label': label(c, value)} for c in found]


# ------------------------------------------------------------------ a value in the output

TAILS = {'text': '?json_string', 'number': '?number?c', 'boolean': '?string?boolean?c', 'xml': '?xml', 'iso': '', 'form': "?url('UTF-8')"}
READ_BY_FREEMARKER = re.compile(r'[$#]\{|\[=|<[#@/]|\[[#@/]')


def place(expr, kind, conversion='', strict=False, missing_as='', computed=False, escaped=False, number=False):
    """The value in the output: "${(body.a?json_string)!}" for text in JSON, ${body.b?number?c} for a number.

    kind: text, number or boolean in JSON, xml, iso or form. strict: a missing value is an error, instead of a blank or null.
    missing_as: what makes a missing XML element count as missing. escaped: the template escapes its values by itself. number: see write()."""
    tail = '?c' if number and kind != 'boolean' else '' if escaped and kind in ('text', 'xml') else TAILS[kind]
    expr += '' if strict or computed else missing_as
    start, end = '', tail
    if conversion and conversion != AS_IS:
        # Outside the braces the +250 is easier to read, but then it would also stand in front of a missing number.
        start = prefix(conversion) if strict and kind != 'number' else ''
        expr = write_without_prefix(conversion, expr, number) if start else write(conversion, expr, number)
        end = tail = TAILS[kind] if not (escaped and kind in ('text', 'xml')) else ''
        end = '' if conversion.split(':')[0] in ('date', 'decimals', 'times', 'minor') else tail
        expr = f'({expr})' if end and not start and prefix(conversion) else expr
    elif computed and tail and ' + ' in expr and kind != 'number':
        expr = f'({expr})'
    written = expr + end
    mark = '"' if kind == 'text' else ''
    empty = '"null"' if kind in ('number', 'boolean') else ''
    return mark + start + '${' + (written if strict or computed else f'({written})!{empty}') + '}' + mark


def fixed(text, kind):
    """A fixed text as it stands in the output, safe for FreeMarker and for the format."""
    if kind in ('text', 'number', 'boolean'):
        said = json.dumps(text, ensure_ascii=False)
    elif kind == 'xml':
        said = re.sub(r'[&<>"]', lambda m: {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[m[0]], str(text))  # A quote would end an attribute.
    elif kind == 'form':
        said = quote(str(text), safe='')
    else:
        said = str(text)
    if not READ_BY_FREEMARKER.search(said):
        return said
    from app.transformations.workbench import literal
    return '${' + literal(said if kind != 'xml' else text) + ('?xml}' if kind == 'xml' else '}')
