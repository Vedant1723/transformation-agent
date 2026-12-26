"""From what a partner's document says about its fields to what fills them in a template.

field_sense tells what a field is and which values it takes. Here that becomes a decision, the way a person who knows both sides makes it: the phone
number of the player is our msisdn although the field is called accountId, “02 = Mobile money” is what an operator of mobile money sends, an amount
in cents is ours times 100, and a package is something that only the customer can choose. A decision stands without a question only when the document
says enough. The words that decided are quoted beside it.
"""
import re

from app.transformations import billing_terms, conversions, document_codes, document_formats, field_sense, matching, places, roles
from app.transformations.document_payloads import canonical
from app.transformations.field_reader import tokens
from app.transformations.languages import english
from app.transformations.meaning import kind_of, read_date, words
from app.transformations.structure import party
from app.transformations.workbench import leaves

READ, SURE = .75, .9  # How likely a reading has to be to count, and to need nobody to look at it.
# Two parts that one field of ours can fill.
ALIKE = {'receiver phone': 'phone', 'amount due': 'amount', 'total with fee': 'amount', 'first name': 'customer name', 'last name': 'customer name'}
# What only the customer or a person at the partner knows. Nothing that we send already can be it.
NOT_OURS = {'product', 'count', 'other date', 'earlier value', 'identity', 'email', 'place', 'session', 'seller', 'other amount', 'balance', 'fee', 'secret', 'link'}
# These differ from one payment to the next, so the value of an example is never the one to send.
CHANGES = {'phone', 'receiver phone', 'account', 'amount', 'amount due', 'total with fee', 'reference', 'date', 'currency', 'country', 'customer name', 'first name', 'last name', 'note'}
# A field called type that stands for one of these says which kind it is.
TYPED = {'phone', 'receiver phone', 'account', 'reference', 'identity', 'customer name', 'biller', 'caller'}
NO_CODE = 'The country code of the phone number is not known. Choose how it is written'
WHOLE_UNITS = 'and {} has no cents. Is the amount as it is meant?'


def path_of(name):
    return tuple(int(p) if p.isdigit() else p for p in re.sub(r'\{[^}]*\}', '', name).split('.'))


def read(fields, values, made=(), side='request', by=None):
    """{field: Sense} for the fields of one message: with the line that a table has for them, or by their name alone. fields: those lines; made: the fields whose sample value is nobody's;
    by: a reader that was taught more."""
    lines = {}
    for one in fields:
        if one.get('path') and (one['path'] not in lines or not lines[one['path']].get('description')):
            lines[one['path']] = one
    found = {}
    for name, value in values.items():
        line = lines.get(name) or {}
        shown = '' if name in made else value if value not in (None, '') else line.get('example') or ''
        found[name] = field_sense.of(path_of(name), line, shown, side, by)
    return found


# ------------------------------------------------------------------ our own request

def part_of_ours(name, value):
    """What a field of our own request is, in the words of the reader."""
    path = path_of(name)
    named, around = set(words(path[-1] if path else '')), set(words(path[-2])) if len(path) > 1 else set()
    leaf = str(path[-1] if path else '').lower()
    if 'country' in named or leaf in ('tenantid', 'opco') and str(value).upper() in places.COUNTRIES:
        return 'country'
    if named == {'channel'}:
        return 'channel'
    if 'type' in named:
        return 'kind of account' if 'account' in named | around and 'address' not in named else 'kind of transaction' if 'transaction' in named else ''
    part, sure = roles.role(path, value)
    if part == 'part of a name':
        return {'first': 'first name', 'last': 'last name'}.get(roles.part_of_name(path), '')
    if part == 'biller name' or part == 'biller code' or party(path) == 'is paid' and named <= {'code', 'name', 'id'}:
        return 'biller'
    return {'reference': 'reference', 'account': 'account', 'phone': 'phone', 'amount': 'amount', 'currency': 'currency', 'customer name': 'customer name', 'date': 'date', 'note': 'note', 'channel': 'channel'}.get(part, '') if sure or part in ('phone', 'account') else ''


def holders(ours):
    """{part: [our fields that hold it]}, the plainest one first."""
    found = {}
    for path, value in leaves(ours):
        if any(isinstance(p, int) for p in path) or isinstance(value, (dict, list, bool)):
            continue
        name = '.'.join(map(str, path))
        part = part_of_ours(name, value)
        if part:
            found.setdefault(part, []).append(((billing_terms.concept(path) or ('', 99))[1], len(path), name))
    return {part: [name for _, _, name in sorted(names)] for part, names in found.items()}


def same(one, two):
    return ALIKE.get(one, one) == ALIKE.get(two, two)


def contradicts(sense, source, mine):
    """Does the document say that a field is something else than our field that fills it? mine: {our field: part}."""
    if not sense or not sense.told or sense.chance < READ or not source or source[0] in '=@':
        return False
    part = mine.get(source, '')
    if same(sense.part, part) or sense.part in ('something else', 'switch', 'version') or sense.part == 'container' and not re.match(r'(?i)\W*(?:an? |the )?(?:json |xml )?(?:object|list|array|map|collection|set) ', sense.text):
        return False
    if not part:
        return sense.part in NOT_OURS and sense.chance >= SURE or sense.part in ('phone', 'amount', 'currency', 'country', 'date') and sense.chance >= SURE
    # A reference and the account of a customer are close in words. There the document has to be plain about it.
    return sense.chance >= (.85 if {sense.part, part} <= {'reference', 'account', 'biller', 'caller', 'partner reference'} else READ)


# ------------------------------------------------------------------ which of the values is ours

_PAID_WITH = ({'airtel'}, {'wallet', 'mobilemoney', 'mobilewallet', 'emoney', 'ewallet', 'momo', 'mm'}, {'phone', 'mno', 'telco', 'operator', 'ussd', 'gsm'}, {'electronic', 'digital', 'virtual'})
_PAYS = set('payment pay paying collection collect c2b deposit credit purchase sale bill topup vend cashin repayment premium contribution buy settle receive merchant'.split())
_ASKS = set('lookup validation validate inquiry enquiry query verify verification check info balance search'.split())
_OPENS = set('create open opening register registration new enrol enrolment onboard onboarding'.split())
_UNDOES = set('reversal reverse refund void cancel cancellation withdrawal withdraw payout b2c disbursement b2b chargeback adjustment test cashout'.split())
_PERSON = ({'individual', 'person', 'personal', 'natural', 'private', 'particulier', 'particular', 'individuel'}, {'customer', 'consumer', 'domestic', 'residential', 'retail', 'subscriber'})
_WORKED = ({'success', 'successful', 'succes', 'sucesso'}, {'complete', 'completed', 'paid', 'ok', 'settled', 'approved', 'done', 'posted', 'accepted', 'collected', 'confirmed', 'ts'})
_WANTED = {'ProcessTxn': _PAYS, 'LookupDetails': _ASKS, 'TxnStatus': {'status', 'query', 'enquiry', 'inquiry', 'check'}, 'CreateAccount': _OPENS, 'AccountStatus': {'status', 'account', 'enquiry', 'inquiry', 'check'}}


def _words_of(value, said=''):
    return set(tokens(re.sub(r'[_\-]', ' ', str(value)))) | {str(value).lower()} | set(tokens(said))


def _by_level(codes, levels):
    """(value, is it certain): the one that fits the most telling words."""
    each = {value: _words_of(value, said) for value, said in codes.items()}
    for level, wanted in enumerate(levels):
        fitting = [value for value, has in each.items() if has & wanted]
        if len(fitting) == 1:
            return fitting[0], level < 3
        if fitting:
            # “mobile money” and “mobile banking”: the shorter one says it plainer.
            plain = sorted(fitting, key=lambda value: len(each[value]))
            return plain[0], False
    return None


def ours_among(part, codes, preset, about=(), country=''):
    """(the value that fits us, is it certain) among the values that a field takes, or None. about: the words that say what the API does."""
    if len(codes) < 2:
        return None
    if part == 'payment method':
        return _by_level(codes, _PAID_WITH)
    if part == 'operator':
        return _by_level(codes, _PAID_WITH[:1])
    if part == 'status we send':
        return _by_level(codes, _WORKED)
    if part == 'kind of account':
        return _by_level(codes, _PERSON)
    if part == 'language':
        wanted = 'fr' if country in places.FRENCH else 'pt' if country in places.PORTUGUESE else 'en'
        names = {'fr': {'fr', 'french', 'francais', 'fra'}, 'pt': {'pt', 'portuguese', 'portugues', 'por'}, 'en': {'en', 'english', 'eng', 'anglais', 'ingles'}}[wanted]
        return _by_level(codes, (names,)) or _by_level(codes, ({'en', 'english', 'eng'},))
    if part == 'kind of transaction':
        wanted, topic, points = _WANTED.get(preset, _PAYS), set(about) - {'account', 'customer', 'transaction'}, {}
        for value, said in codes.items():
            has = _words_of(value, said)
            points[value] = 1.5 * len(has & topic) + bool(has & wanted) - 3 * bool(has & _UNDOES and not _UNDOES & topic)
        ranked = sorted(points, key=lambda value: -points[value])
        if points[ranked[0]] > 0 and points[ranked[0]] > points[ranked[1]]:
            return ranked[0], points[ranked[0]] - points[ranked[1]] >= 1
    return None


_CASH = {'cash', 'especes', 'espece', 'numerario', 'dinheiro', 'card', 'carte', 'cartao', 'bank', 'banque', 'banco', 'cheque', 'branch', 'guichet', 'balcao', 'agent', 'pos', 'atm', 'teller', 'counter', 'transfer', 'creditcard', 'eft', 'virement', 'transferencia'}


def _means_of_payment(codes):
    """The value for us in a list such as cash, bank and mobile money, or ''. It has to be the only one that is ours, beside at least one that is not."""
    if len(codes) < 2:
        return ''
    each = {value: _words_of(value, said) for value, said in codes.items()}
    others = [value for value, has in each.items() if has & _CASH and not has & (_PAID_WITH[0] | _PAID_WITH[1])]
    for wanted in _PAID_WITH[:3]:
        ours = [value for value, has in each.items() if has & wanted and value not in others]
        if ours:
            return ours[0] if len(ours) == 1 and others else ''
    return ''


def _topic_of(codes, about):
    """The one value that is what the API is about: WATER at the water company."""
    fitting = [value for value, said in codes.items() if _words_of(value, said) & (set(about) - {'account', 'customer', 'payment', 'service', 'pay'})]
    return fitting[0] if len(fitting) == 1 else ''


_RIVALS = {'mtn', 'safaricom', 'vodacom', 'orange', 'moov', 'tigo', 'vodafone', 'telkom', 'halotel', 'africell', 'zamtel', 'tnm', 'glo', '9mobile', 'etisalat', 'mpesa', 'tigopesa', 'togocom', 'wave', 'unitel', 'movitel', 'tmcel', 'econet', 'ecocash', 'netone', 'onemoney', 'telecel', 'lonestar', 'mixx', 'mixxbyyas', 'emola', 'mkesh', 'togo'}


def styled(value, like):
    """A word written like an example of the partner: SAFARICOM gives AIRTEL, and safaricom airtel."""
    like = str(like or '')
    return value.lower() if like and like == like.lower() else value.title() if like and like == like.title() and like != like.upper() else value.upper()


# ------------------------------------------------------------------ a request

def _translated(name, our_field, value, codes):
    """A condition that turns our own kind of account into the partner's: WALLET into W, and SAVINGS into S. None when none of the values is ours."""
    turn = {}
    for theirs, said in codes.items():
        has = _words_of(theirs, said)
        for own, wanted in (('WALLET', {'wallet', 'mobilemoney'}), ('SAVINGS', {'saving', 'savings', 'epargne', 'poupanca'}), ('CURRENT', {'current', 'checking', 'courant', 'corrente'}), ('LOAN', {'loan', 'credit'})):
            if has & wanted and own not in turn:
                turn[own] = theirs
    mine = turn.get(str(value).strip().upper())
    if not mine:
        return None
    rest = [{'field': our_field, 'operator': 'eq', 'value': own, 'then': theirs} for own, theirs in turn.items() if theirs != mine]
    return {'target': name, 'branches': [{'field': our_field, 'operator': 'eq', 'value': str(value), 'then': mine}, *rest], 'else': mine} if rest else {'target': name, 'constant': mine}


def request(rows, senses, ours, values, preset, about='', country='', lengths=None, keep=()):
    """What the document says decides over what the names suggested. Changes rows in place and gives ({field: conversion}, [conditions], the fields that are settled, the ones that must be asked for).

    rows: {partner field: mapping row}; senses: read(); ours, values: {our field: value} and {partner field: value} of the samples; about: what the API does;
    country: the one that the document or the page names; lengths: {partner field: the most characters it takes}; keep: the fields that people filled before, which stay as they are."""
    mine, lengths = holders(ours), lengths or {}
    part_of = {name: part for part, names in mine.items() for name in names}
    flat = {'.'.join(map(str, path)): value for path, value in leaves(ours)}
    topic = tokens(about)
    formats, conditions, settled, asked = {}, [], set(), {}
    # Which currency it is about, by the document: our own sample says nothing about that.
    shown = {str(values[name]).upper() for name, sense in senses.items() if sense.part == 'currency' and str(values.get(name)).upper() in places.CURRENCY_NUMBERS}
    money = places.COUNTRIES[country][4] if country in places.COUNTRIES else shown.pop() if len(shown) == 1 else ''

    for name, row in rows.items():
        sense = senses.get(name)
        source = str(row.get('source_field') or '')
        if not sense or name in keep or row.get('rule') or re.search(r'\.\d+(\.|$)', source):
            continue
        part, leaf = sense.part, str(path_of(name)[-1])
        example = values.get(name) if values.get(name) not in ('', None) else ''
        if not (sense.told or sense.codes):
            # Without a word about it, only what the example shows counts: another operator's name, and how a country or a currency is written.
            rival = re.sub(r'[^a-z0-9]', '', str(example).lower())
            if rival and any(rival == one or rival in (one + 'money', one + 'momo', one + 'mobilemoney') for one in _RIVALS) and (sense.part == 'operator' or set(words(leaf)) & {'operator', 'network', 'provider', 'telco', 'mno', 'wallet', 'carrier', 'issuer', 'correspondent', 'psp'}):
                money = re.search(r'(?i)([ _-]?)(?:mobile[ _-]?)?(?:money|momo)$', str(example))
                row.update(source_field='=' + styled('airtel' + (money[1] + 'money' if money else ''), example), reason=f'{example} is another operator. Ours is Airtel', confidence=.95, check=False)
                for key in ('suggestions', 'fixed'):
                    row.pop(key, None)
                settled.add(name)
            elif source and part_of.get(source) in ('country', 'currency') and example != '':
                form = field_sense.country_form('', example, leaf) if part_of[source] == 'country' else field_sense.currency_form('', example)
                if form:
                    formats[name] = form
            continue
        sure, least = field_sense.certain(sense, example, path_of(name)), READ if source else .55
        flag = isinstance(example, bool)

        def give(what, check=False, why='', form=''):
            row.update(source_field=what, reason=why or sense.quote(), confidence=.8 if check else .95, check=check)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            settled.add(name)
            if form:
                formats[name] = form

        def stays():
            """What fills it is right. Where the document is plain about that, nobody has to look at it any more."""
            settled.add(name)
            if row.get('check') and sense.chance >= READ:
                row.update(reason=sense.quote(), confidence=.95 if sure else .8, check=not sure)
                if sure:
                    row.pop('suggestions', None)

        def ask(why=''):
            row.update(source_field='', reason=why or sense.quote(), check=True)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            asked[name] = part

        def ours_for(what):
            """Our field for a part: the one that fills it already, or the plainest."""
            return source if same(part_of.get(source, ''), what) and source else (mine.get(what) or [''])[0]

        def filled_by_ours(one):
            return bool(one) and one[0] not in '=@'

        means = _means_of_payment(sense.codes)
        if means:
            # Cash, bank or mobile money: whatever the field is called, it asks how the customer paid.
            give('=' + means)
            continue
        if 'type' in words(leaf) and len(sense.codes) > 1 and part not in ('payment method', 'kind of transaction', 'channel', 'product'):
            # Which kind of number stands beside it: ours is a phone number.
            numbers = [value for value, said in sense.codes.items() if _words_of(value, said) & {'phone', 'msisdn', 'mobile'}]
            if len(numbers) == 1 and part_of.get(source, '') in ('', 'phone'):
                give('=' + numbers[0])
                continue
        if 'type' in words(leaf) and example != '' and not flag and not (len(sense.codes) > 1 and str(example) not in sense.codes) and (part in TYPED and sense.chance >= .4 or part_of.get(source) in TYPED):
            # payer.idType: MSISDN says what kind of number stands beside it, and it is no number itself.
            give(f'={example}', str(example).lower() not in sense.text.lower())
            continue
        own_kind = (mine.get('kind of account') or [''])[0]
        if own_kind and str(flat.get(own_kind)).strip().casefold() in {value.casefold() for value in sense.codes} and len(sense.codes) > 1:
            give(own_kind)  # Both sides use the same words for it.
            continue
        changing = part in CHANGES and sense.chance >= READ or part_of.get(source) in CHANGES or roles.role(path_of(name), example)[0] in ('amount', 'account', 'phone', 'reference', 'date', 'currency')
        if example != '' and not flag and str(example) in sense.codes and part != 'kind of account' and not matching.SECRETS.search(leaf) and (not changing or 'type' in words(leaf)) and (
                len(sense.codes) == 1 or _topic_of(sense.codes, topic) == str(example)):
            give(f'={example}')  # “0200 for a vend request”, “U50000 to vend a token”
            continue
        if set(words(leaf)) & {'type', 'mode', 'kind', 'category', 'class'} and part in CHANGES and (sense.part not in TYPED):
            # The type of a voucher is no amount, however much its description speaks of amounts.
            if filled_by_ours(source):
                give(f'={example}', True) if example != '' else ask()
            continue
        if matching.SECRETS.search(leaf) and part == 'secret' or sense.chance < least and not sense.fixed:
            continue
        if sense.fixed and part not in ('secret', 'date', 'amount') and not flag:
            give('=' + sense.fixed)
            continue
        if sense.fixed and flag and sense.fixed.lower() in ('true', 'false'):
            give('=' + sense.fixed.lower())
            continue
        if sense.chance < least or flag and part not in ('switch',):
            continue
        filled = bool(source) and source[0] not in '=@'
        if part == 'something else' and filled and sense.told and sense.chance >= .85 and not row.get('check') and canonical(leaf) != canonical(source.split('.')[-1]):
            row.update(check=True, confidence=.8, reason=f'{sense.quote()}. Is that what {source} holds?')  # The name fits, and nothing in its description does.
            continue
        fits = filled and same(part_of.get(source, ''), part)
        wrong = filled and contradicts(sense, source, part_of)

        if part in ('phone', 'receiver phone'):
            field = ours_for('phone')
            if not field:
                continue
            form = field_sense.phone_form(sense.text, example, country)
            turned = field_sense.phone_conversion(form, flat.get(field), country) if form else ''
            if fits and not turned and turned is not None:
                stays()
                continue
            if turned is None:
                give(field, True, f'{sense.quote()}. {NO_CODE}')
            else:
                # Who gets a bundle can be somebody else than who pays for it.
                give(field, not sure or part == 'receiver phone', '', turned)
        elif part in ('amount', 'total with fee', 'amount due'):
            field = ours_for('amount')
            if not field:
                continue
            proposed = conversions.propose(example, flat.get(field), path_of(name), path_of(field)) if example != '' else None
            filled_up = re.fullmatch(r'0\d{5,}', str(example)) and document_formats.in_cents(sense.text)  # 000000150000: twelve digits, in cents.
            form = f'minor:{len(str(example))}' if filled_up else 'times:100' if document_formats.in_cents(sense.text) and not (proposed and proposed[0].startswith('minor')) else ''
            if not form and re.search(r'(?i)\b(?:two|2)\s+decimals?(?:\s+places?)?\b|\bdeux d[ée]cimales\b|\bduas casas decimais\b', sense.text) and not isinstance(example, (int, float)):
                form = 'decimals:2'
            if form == 'times:100' and money in places.WHOLE and not re.search(r'(?i)\bcents?\b|centime|\b100\b|\b\d+[.]\d\d\b', re.sub(r'(?i)\b(?:KES|USD|EUR|NGN|ZMW|TZS|GHS)\s*[\d.,]+|[\d.,]+\s*(?:KES|USD|EUR|NGN|ZMW|TZS|GHS)\b', '', sense.text)):
                form = ''  # The smallest unit of a currency without cents is the franc or the shilling itself.
                if not fits:
                    give(field, not sure)
                stays()
                continue
            if form == 'times:100' and re.fullmatch(r'\d+\.\d*[1-9]\d*', str(example)):
                give(field, True, f'{sense.quote()}. Its example, {example}, is not written that way', form)
            elif form and form != 'decimals:2' and (not money or money in places.WHOLE):
                give(field, True, f'{sense.quote()}, {WHOLE_UNITS.format(money)}' if money else sense.quote(), form)
            elif fits and not form:
                stays()
            else:
                give(field, not sure or part == 'total with fee' and not any(senses[other].part == 'fee' and senses[other].default is not None for other in senses), '', form)
        elif part == 'currency':
            field, form = ours_for('currency'), field_sense.currency_form(sense.text, example)
            if field and (form or not fits):
                give(field, not sure, '', form)
            elif field:
                stays()
        elif part == 'country' and re.search(r'(?i)originat|nationalit|citizen|birth|\bborn|residen|\bissu|naissance|nascimento', f'{name} {sense.text}'):
            if wrong or not source:
                ask()  # Of somebody or something else than the payment.
        elif part == 'country':
            field, form = ours_for('country'), field_sense.country_form(sense.text, example, leaf)
            other = bool(re.search(r'(?i)beneficiar|receiv|recipient|destina', f'{name} {sense.text}'))  # Who gets the money may be in another country.
            if field and (form or not fits):
                give(field, not sure or other, '', form)
            elif field:
                settled.add(name) if other else stays()
            elif country and form in ('', 'lower', *('country:' + one for one in places.FORMS)):
                give('=' + (places.table(form.partition(':')[2]).get(country) or places.COUNTRIES[country][places.FORMS[form.partition(':')[2]]] if form.startswith('country:') else country.lower() if form else country))
        elif part == 'account':
            field = ours_for('account')
            if field and (wrong or not source):
                give(field, not sure)
            elif fits:
                stays()
            elif not field and not source and sure:
                asked[name] = part  # The customer types it in. It is one more field of our request.
        elif part == 'reference':
            options = mine.get('reference') or []
            most = lengths.get(name)
            if not options or fits and not (most and len(str(flat.get(source) or '')) > most):
                if fits:
                    stays()
                continue
            fitting = [one for one in options if not most or len(str(flat.get(one) or '')) <= most]
            if fitting and (wrong or not filled or fits):
                give(fitting[0], not sure)
        elif part == 'date':
            field, pattern = ours_for('date'), document_formats.date_pattern(sense.text)
            if source.startswith('@now') and not (field and flat.get(field)):
                continue
            if field:
                if not fits:
                    give(field, not sure)
                # As the example shows it, whatever the field is called, or else as the text says.
                now = flat.get(field)
                shown = read_date(example, True) if example != '' else None
                if shown:
                    turned = conversions.propose(example, now, ('date',), path_of(field))
                    if turned:
                        formats[name] = turned[0]
                elif pattern and read_date(now, True):
                    before = conversions.pattern_of(now, path_of(field))
                    read_as = before.replace("'Z'", 'XXX') if pattern.startswith('epoch') or pattern.endswith(('XXX', "'Z'")) else read_date(now, True)[1]
                    if before != pattern:
                        formats[name] = f'date:{read_as}>{pattern}'
                stays() if fits and (name in formats or shown or example == '') else settled.add(name)
            elif wrong or not source:
                give('@now:' + (pattern or (conversions.pattern_of(example, path_of(name)) if example else "yyyy-MM-dd'T'HH:mm:ss")), not sure or not (pattern or example), matching.SENT_AT)
        elif part in ('customer name', 'first name', 'last name'):
            if wrong or not source:
                field = (mine.get(part) or [''])[0]
                if field:
                    give(field, not sure)
                elif part == 'customer name' and mine.get('first name') and mine.get('last name'):
                    give('@text:{' + mine['first name'][0] + '} {' + mine['last name'][0] + '}', not sure)
                elif wrong:
                    ask()
            elif fits:
                stays()
        elif part == 'note':
            field, most = ours_for('note'), lengths.get(name)
            if field and (not fits or most):
                give(field, not sure, '', f'max:{most}' if most and most < 100 else '')
        elif part == 'biller':
            field, called = ours_for('biller'), set(words(leaf)) | set(tokens(sense.text)[:2])
            better = [one for one in mine.get('biller', []) if set(words(path_of(one)[-1])) == ({'name'} if 'name' in called else {'code'})]
            field = better[0] if better and {'name', 'code'} & called else field
            if field and re.fullmatch(r'\d+', str(example)) and not re.fullmatch(r'\d+', str(flat.get(field))):
                give(f'={example}', True, f'{sense.quote()}. It is a number of the partner, and ours is a word. Enter the one for this biller')
            elif field and field != source and fits:
                give(field, bool(row.get('check')))
            elif field and (not fits or re.search(r'(?i)\b(?:as )?(?:registered|assigned|allocated|given|configured|issued|defined|listed)\b|\blist of\b|\bcatalogue\b', sense.text)):
                give(field, True, f'{sense.quote()}. Is it the code that we use for this biller?')
        elif part == 'caller':
            if wrong or not source:
                if example:
                    give(f'={example}', 'airtel' not in str(example).lower(), '' if 'airtel' in str(example).lower() else 'This says who calls the partner. It gives you the value once, and it is the same for every customer')
                else:
                    ask('This says who calls the partner. It gives you the value once, and it is the same for every customer')
        elif part in ('payment method', 'operator', 'kind of transaction', 'language', 'status we send', 'kind of account', 'channel'):
            own = (mine.get(part) or [''])[0]
            if part == 'kind of account' and own and sense.codes:
                turned = _translated(name, own, flat.get(own), sense.codes)
                if turned and 'constant' in turned:
                    give('=' + turned['constant'])
                    continue
                if turned:
                    conditions.append(turned)
                    settled.add(name)
                    row.update(reason=sense.quote(), check=False)
                    continue
            if part == 'channel' and own and not sense.codes:
                # Which words it knows, the document does not say. The channel itself is ours.
                if not fits:
                    give(own, True)
                settled.add(name)
                continue
            if part == 'channel' and own:
                here = str(flat.get(own) or '')
                alike = next((value for value in sense.codes if value.lower() == here.lower()), None)
                if alike:
                    give(own, False, '', 'upper' if alike == alike.upper() and here != alike else '')
                    continue
                by_word = {value: _words_of(value, said) for value, said in sense.codes.items()}
                money = [value for value, has in by_word.items() if has & (_PAID_WITH[0] | _PAID_WITH[1])]
                alike = money or [value for value, has in by_word.items() if has & {here.lower(), 'ussd'}] or [value for value, has in by_word.items() if has & {'phone', 'app'}]
                if alike:
                    give('=' + alike[0], len(money) != 1)
                    continue
            chosen = ours_among(part, sense.codes, preset, topic, country)
            if chosen:
                give('=' + chosen[0], not chosen[1])
            elif str(example) in sense.codes and len(sense.codes) == 1:
                give(f'={example}')
            elif part in ('operator', 'caller') and 'airtel' in str(example).lower():
                give(f'={example}')
            elif part == 'operator' and (not sense.codes or not example) and not re.search(r'(?i)\b(?:operator|network|mno|telco|wallet|psp|carrier|mobile|provider|op[ée]rat\w+|r[ée]seau|rede)\b', f'{" ".join(words(leaf))} {sense.text}'):
                if filled:
                    ask()
            elif part == 'operator' and (not sense.codes or not example):
                shown = document_formats.example(sense.text) or example
                name_us = 'airtel_money' if '_money' in str(shown).lower() else 'airtelmoney' if str(shown).lower().endswith('money') else 'airtel'
                give('=' + styled(name_us, shown), not (sure and shown))
            elif part in ('payment method', 'operator') and len(sense.codes) > 1 and example != '':
                give(f'={example}', True, f'{sense.quote()}. Which of these is ours, the document does not say')
            elif sense.default:
                give('=' + sense.default)
            elif part == 'language' and not example:
                give('=' + ('fr' if country in places.FRENCH else 'pt' if country in places.PORTUGUESE else 'en'), True)
            elif filled:
                # Our own word for it means nothing to the partner.
                give(f'={example}', True) if example else ask()
        elif sense.default is not None and part in ('count', 'fee', 'switch', 'other amount', 'product', 'seller', 'email', 'place', 'identity', 'session'):
            give('=' + sense.default)
        elif part == 'product' and len(sense.codes) > 1 and (chosen := _topic_of(sense.codes, topic)):
            give('=' + chosen)
        elif part in ('product', 'kind of account') and mine.get('kind of account') and sense.codes and (turned := _translated(name, mine['kind of account'][0], flat.get(mine['kind of account'][0]), sense.codes)):
            if 'constant' in turned:
                give('=' + turned['constant'])
            else:
                conditions.append(turned)
                settled.add(name)
                row.update(reason=sense.quote(), check=False)
        elif part in NOT_OURS and (wrong or not source or source.startswith('@now')):
            ask()
    return formats, conditions, settled, asked


# ------------------------------------------------------------------ an answer

FOLLOWS_SWITCH = 'The partner says it with true and false'
FOLLOWS = 'The text of the partner, also when it fails'
_STATE_WORDS = (('ACTIVE', {'active', 'open', 'enabled', 'valid', 'normal', 'good', 'actif', 'activo', 'activa', 'ouvert', 'aberta', 'inforce'}), ('SUSPENDED', {'suspended', 'suspend', 'blocked', 'block', 'frozen', 'locked', 'lapsed', 'hold', 'stopped', 'disconnected', 'suspendu', 'suspensa', 'bloque', 'bloqueada', 'barred'}),
                ('CLOSED', {'closed', 'close', 'terminated', 'cancelled', 'canceled', 'deleted', 'ended', 'expired', 'ferme', 'encerrada', 'resilie', 'written'}), ('INACTIVE', {'inactive', 'dormant', 'disabled', 'inactif', 'inactiva', 'deactivated', 'unused'}), ('PENDING', {'pending', 'new', 'awaiting', 'waiting', 'attente', 'pendente', 'processing', 'draft'}))


def part_of_answer(name, value):
    """What a field of our own answer asks for, in the words of the reader."""
    path = path_of(name)
    named = set(words(path[-1]))
    if named & {'status', 'state'} and named & {'transaction', 'payment'}:
        return 'payment state'
    if named & {'status', 'state'} and named & {'account', 'customer', 'subscriber'}:
        return 'account state'
    concept = (billing_terms.concept(path) or ('',))[0]
    part = {'result text': 'result text', 'partner reference': 'partner reference', 'token': 'token', 'customer name': 'customer name', 'account': 'account', 'amount due': 'amount due', 'phone': 'phone', 'currency': 'currency', 'due date': 'other date'}.get(concept, '')
    return part or {'first': 'first name', 'last': 'last name'}.get(roles.part_of_name(path), '')


def _in_list(name):
    return bool(re.search(r'\.\d+(\.|$)', name))


def _best(senses, part, names, least=.5, also=()):
    """The field that is this part, or '' when there is none, or when two are it as much. The plainer place wins: a total before the amount of one bill."""
    found = []
    for name in names:
        sense = senses.get(name)
        if not sense:
            continue
        chance = dict((one, much) for one, much in sense.ranked).get(part, 0) if sense.part != part else sense.chance
        chance = max(chance, *(.9 * dict(sense.ranked).get(other, 0) for other in also)) if also else chance
        # A name alone has to say more than “name” or “number”: that can be the one of anything.
        if chance >= (least if sense.told else max(least, .7)) and (sense.told or not set(words(path_of(name)[-1])) <= {'name', 'number', 'id', 'code', 'value'}):
            found.append((_in_list(name), -round(chance * (1 if sense.text else .9), 1), name.count('.'), name))
    found.sort()
    return found[0][3] if found and (len(found) == 1 or found[0][:3] < found[1][:3]) else ''


_SWITCHES = {'blocked': 'BLOCKED', 'block': 'BLOCKED', 'barred': 'BLOCKED', 'locked': 'BLOCKED', 'suspended': 'SUSPENDED', 'disconnected': 'SUSPENDED', 'frozen': 'SUSPENDED', 'closed': 'CLOSED', 'terminated': 'CLOSED', 'deleted': 'CLOSED', 'inactive': 'INACTIVE', 'dormant': 'INACTIVE', 'disabled': 'INACTIVE', 'expired': 'INACTIVE', 'lapsed': 'INACTIVE'}


def _flags(name, value, good, senses, decides):
    """Our state of an account from switches such as "blocked": true, or None. decides: the field that says whether the call worked."""
    found = [(one, set(re.findall(r'[a-z]+', ' '.join(words(path_of(one)[-1]))))) for one, shown in good.items() if isinstance(shown, bool) and not _in_list(one) and one != decides]
    kind = str.upper if str(value).isupper() else str.title
    off = [(one, next(_SWITCHES[w] for w in sorted(named) if w in _SWITCHES)) for one, named in found if named & set(_SWITCHES)]
    on = [one for one, named in found if named & {'active', 'enabled', 'usable', 'open'} and not named & set(_SWITCHES)]
    if not off and len(on) != 1:
        return None
    branches = [{'field': one, 'operator': 'eq', 'value': 'true', 'then': kind(state)} for one, state in off] + [{'field': one, 'operator': 'eq', 'value': 'false', 'then': kind('INACTIVE')} for one in on[:1]]
    first = branches[0]['field']
    return {'target': name, 'branches': branches[:10], 'else': value if str(value).upper() == 'ACTIVE' else kind('ACTIVE')}, senses[first].quote() if first in senses and senses[first].text else FOLLOWS_SWITCH, True


def _own_reference(senses, fresh, good, preset):
    """(the field by which the partner knows a payment, is there no doubt). fresh: the fields that do not repeat our request."""
    ranked, left = [], []
    for name in fresh:
        sense, value = senses.get(name), good.get(name)
        if not sense or isinstance(value, (bool, dict, list)):
            continue
        each, named = dict(sense.ranked), set(words(path_of(name)[-1]))
        # “Your reference” is ours, sent back. Where only the name speaks, a transaction ID that we did not send is the partner's.
        if sense.told and sense.part == 'reference':
            continue
        much = each.get('partner reference', 0) + .8 * each.get('reference', 0)
        if much >= .3:
            ranked.append((_in_list(name), -round(much, 1), name.count('.'), name, much))
        elif named & {'id', 'number', 'code', 'reference', 'permit', 'ticket', 'licence', 'license', 'certificate', 'document', 'journal', 'folio', 'entry'} | (set(tokens(sense.text)[:3]) & {'id', 'number', 'reference'}) and sense.part not in ('result code', 'error code', 'account', 'amount', 'amount due', 'phone', 'date', 'other date', 'token', 'balance', 'count', 'fee', 'payment state', 'currency', 'country', 'biller', 'caller', 'identity') \
                and not re.search(r'\s', str(value or '').strip()):
            left.append(name)
    ranked.sort()
    if ranked:
        told = senses[ranked[0][3]].told
        alone = len(ranked) == 1 or ranked[0][:3] < ranked[1][:3] and (told or ranked[0][4] - ranked[1][4] >= .3 or ranked[0][0] < ranked[1][0])
        return (ranked[0][3], ranked[0][4] >= READ or len(ranked) == 1 and ranked[0][4] >= .5 or told and ranked[0][4] >= .6) if alone else ('', False)
    if preset['id'] != 'ProcessTxn':
        return '', False
    # Nothing is called a reference, and one number is left: the number of the permit, the ticket or the document that was made.
    if len(left) == 1:
        return left[0], senses[left[0]].told and bool(set(tokens(senses[left[0]].text)) & {'id', 'number', 'reference', 'code'})
    # A word that nobody knows, with a value such as DK-551 that no other field has.
    left = left or [name for name in fresh if name in senses and (senses[name].chance < .5 or senses[name].part in ('something else', 'container')) and re.fullmatch(r'(?=.*\d)(?=.*[A-Za-z])[\w/.-]{4,40}', str(good.get(name) or ''))]
    return (left[0] if len(left) == 1 else ''), False


def _state(name, sense, value):
    """Each state that the document explains, in our words: A = active is ACTIVE. None when the partner's values are plain words already."""
    turn = {}
    for theirs, said in sense.codes.items():
        has = _words_of(theirs, said)
        ours = next((own for own, wanted in _STATE_WORDS if has & wanted), '')
        if 'not' in has and ours == 'ACTIVE':
            ours = 'INACTIVE'
        if ours:
            turn[theirs] = ours
    plain = all(re.fullmatch(r'[A-Za-z][A-Za-z_ ]{2,}', theirs) for theirs in sense.codes)
    return None if plain or len(turn) < 2 else turn


def answer(rows, good, bad, senses, ours, preset, known, status_rule, ruled=(), keep=()):
    """What the document says about the fields of an answer, over what their names suggested. Changes rows in place.

    rows: {our field: mapping row}; good, bad: {partner field: value} of the two samples; senses: read() of both; ours: {our field: value}; known: a reply_outcome.Known;
    status_rule: the condition that sets our status; ruled: our fields that a condition sets; keep: the ones that people filled before. Gives ({our field: conversion}, {our field: (condition, why, is it certain)})."""
    formats, rules = {}, {}
    status = (preset.get('status') or {}).get('field')
    part_of = {name: sense.part for name, sense in senses.items()}
    fresh = [name for name in good if name not in known.echoed]

    def give(name, source, check=False, form='', why=''):
        rows[name].update(source_field=source, reason=why or (senses[source].quote() if source in senses and senses[source].text else matching.ALIKE), confidence=.8 if check else .95, check=check)
        for key in ('suggestions', 'fixed', 'rule'):
            rows[name].pop(key, None)
        if form:
            formats[name] = form

    for name, value in ours.items():
        row, part = rows.get(name), part_of_answer(name, value)
        if row is None or name == status or name in keep or not part or _in_list(name):
            continue
        source = str(row.get('source_field') or '')
        filled = bool(source) and source[0] not in '=@' and name not in ruled
        sense = senses.get(source) if filled else None
        strong = bool(sense and sense.text and sense.chance >= READ)
        if part == 'result text':
            _message(name, value, row, filled, source, good, bad, senses, status_rule, preset, rules, give)
            continue
        if part == 'account state':
            told = _flags(name, value, good, senses, (status_rule or {}).get('branches', [{}])[0].get('field'))
            if told:
                rules[name] = told
                continue
            chosen = _best(senses, part, good) or (source if strong and sense.part == part else '')
            turn = chosen and senses[chosen].codes and _state(chosen, senses[chosen], good.get(chosen))
            if turn:
                kind = isinstance(value, str) and (str.upper if value.isupper() else str.title)
                branches = [{'field': chosen, 'operator': 'eq', 'value': theirs, 'then': kind(own) if kind else own} for theirs, own in turn.items()]
                rules[name] = ({'target': name, 'branches': branches[:10], 'else': '', 'else_from': chosen}, senses[chosen].quote(), True)
            elif chosen and chosen != source and not isinstance(good.get(chosen), bool) and chosen != (status_rule or {}).get('branches', [{}])[0].get('field'):
                give(name, chosen, senses[chosen].chance < READ)
            continue
        if name in ruled:
            continue
        if part == 'customer name':
            first, last = _best(senses, 'first name', good, READ), _best(senses, 'last name', good, READ)
            whole = _best(senses, part, good, READ)
            if first and last and not (filled and strong and sense.part == part) and (not whole or whole in (first, last)):
                give(name, '@text:{' + first + '} {' + last + '}', False, '', 'First and last name together')
            elif whole and whole != source and (not filled or not (sense and sense.part == part)):
                give(name, whole, senses[whole].chance < SURE)
            continue
        if part == 'partner reference':
            chosen, plain = _own_reference(senses, fresh, good, preset)
            if chosen and chosen != source and not (filled and sense and sense.part == part and (strong or senses[chosen].part != part)):
                give(name, chosen, not plain)
            elif chosen and chosen == source and plain:
                row['check'] = False
            continue
        # A token, what is due: the one that the document or, failing that, its name says it is.
        chosen = _best(senses, part, good, .5 if part != 'amount due' else .4)
        agrees = filled and sense and (sense.part == part or not strong)
        if chosen and chosen != source and not agrees:
            give(name, chosen, senses[chosen].chance < READ)
            source, filled = chosen, True
        if filled and part == 'amount due':
            text = senses[source].text if source in senses else ''
            if document_formats.in_cents(text):
                formats[name] = 'times:0.01'
                row['reason'] = senses[source].quote()
            elif re.search(r'(?i)\bthousands?[- ]separat|\bseparat\w+ (?:of|for) thousands|\bwith commas\b|\bs[ée]parateurs? de milliers', text) or conversions.GROUPED.fullmatch(str(good.get(source) or '')):
                formats[name] = 'plain'
    return formats, rules


_GOOD = set('success successful successfully succeeded ok approved accepted completed complete paid processed posted settled done sold delivered confirmed valid found exist exists created registered opened received credited captured ack acknowledged granted authorised authorized booked issued recorded loaded vended renewed committed worked passed succes reussi effectue paye sucesso pago processado concluido sim oui yes y'.split())
_BAD = set('not no nack nok fail failed failure fails error refused refuse rejected reject declined decline denied invalid unknown missing expired pending processing progress processed? waiting wait duplicate blocked closed cancelled canceled reversed insufficient timeout partial partially already aborted reserved never without unable echec echoue erreur erro falha falhado rejeite recusado pendente attente cours n'.split())


def _is_good(value, said):
    """Does this value of a result field say that it worked, by what the document says about it?"""
    text = english(f'{re.sub("[_-]", " ", str(value))} {said}').lower()
    if re.search(r'\bno errors?\b|\bwithout errors?\b|\bwarning \((?:posted|accepted|processed)', text):
        return True
    has = set(re.findall(r'[a-z]+', text)) | set(tokens(text))
    return bool(has & _GOOD) and not has & _BAD or document_codes.says_good(said or str(value))


def outcome(senses, good, bad, preset):
    """(the rule for our status, what the document says) where the document or its two answers leave no doubt about what tells success from failure. None otherwise.

    A field of the answer that says how it went, by its description: the values that it explains as good ones, or the value of the good answer where the
    failed one has another. Of two such fields the one that differs between the answers decides: “errorCode 0” in both says nothing about the payment."""
    status = preset.get('status') or {}
    if not status.get('field'):
        return None
    pays, ranked = preset['id'] in ('ProcessTxn',), []
    for name, value in good.items():
        sense = senses.get(name)
        if not sense or _in_list(name) or isinstance(value, (dict, list)):
            continue
        each = dict(sense.ranked)
        much = each.get('result code', 0) + (each.get('payment state', 0) if pays else 0) + (.5 * each.get('error code', 0) if sense.text else 0)
        flag = isinstance(value, bool)
        if flag and not set(words(path_of(name)[-1])) & {'blocked', 'active', 'test', 'partial', 'reversal'}:
            much = max(much, .5 * each.get('switch', 0))
        if much < .5 or flag and not value and not set(words(path_of(name)[-1])) & {'error', 'fault', 'failed'}:
            continue
        shown = str(value).lower() if flag else '' if value is None else str(value)
        other = None if name not in bad else str(bad[name]).lower() if isinstance(bad[name], bool) else '' if bad[name] is None else str(bad[name])
        wins = [one for one, said in sense.codes.items() if _is_good(one, said)] if sense.text else []
        differs = other is not None and other != shown
        if wins and other in wins or bad and other is not None and not differs:
            continue  # The failed answer has it as well, so it does not tell them apart.
        if wins and (shown in wins or not shown):
            ranked.append((differs, bool(sense.text), much, name, wins, sense))
        elif differs and shown and (flag or sense.text or much >= .8) and not (sense.codes and shown in sense.codes and not _is_good(shown, sense.codes[shown]) and sense.codes[shown]):
            ranked.append((True, bool(sense.text), much, name, [shown], sense))
    if not ranked:
        return None
    differs, told, much, name, wins, sense = max(ranked, key=lambda one: one[:3])
    if not differs and not (sense.text and sense.codes):
        return None
    branch = {'field': name, 'operator': 'in' if len(wins) > 1 else 'eq', 'value': wins[:20] if len(wins) > 1 else wins[0], 'then': status['success']}
    why = sense.quote() if sense.text else f'The good answer of the document has {wins[0]} here, and the failed one has {bad.get(name)}'
    return {'target': status['field'], 'branches': [branch], 'else': status['failure']}, why


def _says_why(senses, good, bad):
    """The field that says in words why it failed: of the failed answer, or one that a good answer leaves empty."""
    ranked = []
    for name in {**bad, **good}:
        sense, shown = senses.get(name), bad.get(name) if name in bad else ''
        if not sense or isinstance(shown, (bool, int, float)) or name not in bad and good.get(name) not in ('', None):
            continue
        each = dict(sense.ranked)
        much = each.get('error text', 0) + each.get('result text', 0) * (1 if name in bad else 0)
        words_in_it = len(str(shown or '').split())
        if much >= .4 or much >= .2 and words_in_it > 1:
            ranked.append((round(much - (.3 if _in_list(name) else 0) + (.4 if words_in_it > 1 else 0) - (.3 if words_in_it == 1 and re.fullmatch(r'[A-Z0-9_.-]+', str(shown)) else 0), 2), -name.count('.'), name))
    return max(ranked)[2] if ranked else ''


def explained(rows):
    """{field: {value: what it means, in English}} for the values that descriptions list: as document_codes has them, and as field_sense reads them."""
    found = document_codes.explained(rows)
    for row in rows:
        if row.get('path') and len(found.get(row['path'], ())) < 2:
            more = field_sense.codes(row.get('description'), row.get('enum') or ())
            if len(more) > 1:
                found[row['path']] = {value: english(said) or value for value, said in more.items()}
    return found


def _message(name, value, row, filled, source, good, bad, senses, status_rule, preset, rules, give):
    """Our message: the partner's text about what happened. Many partners send one only when it failed, or in another field then."""
    text = _best(senses, 'result text', good, .5)
    # “Reason when it is N” stands in a good answer as well, only empty.
    wrong = _says_why(senses, good, bad)
    if text and not filled:
        source, filled = text, True
        give(name, text, senses[text].chance < READ)
    if filled and senses.get(source) and senses[source].part == 'error text' and good.get(source) in ('', None):
        wrong, filled = source, False
    if not wrong or wrong == source and filled or filled and bad.get(source) not in ('', None):
        return
    says = {'field': wrong, 'operator': 'exists', 'from': wrong}
    why = (senses[wrong].quote() + f'. {FOLLOWS}') if senses[wrong].text else FOLLOWS
    if filled and source in good:
        if bad:
            rules[name] = ({'target': name, 'branches': [says], 'else': '', 'else_from': source}, why, True)
        return
    if not status_rule:
        rules[name] = ({'target': name, 'branches': [says], 'else': value}, why, False)
        return
    failure = matching.failure_of(value)
    worked = status_rule['branches'][0].get('then') == preset['status']['success']
    turn = lambda then: value if then == preset['status']['success'] else failure
    rules[name] = ({'target': name, 'branches': [says, *({**{k: b[k] for k in ('field', 'operator', 'value', 'also', 'any') if k in b}, 'then': turn(b.get('then'))} for b in status_rule['branches'])][:10], 'else': turn(status_rule['else']) if worked else value}, why, True)
