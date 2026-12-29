"""From what a partner's document says about its fields to what fills them in a template.

field_sense tells what a field is and which values it takes. Here that becomes a decision, the way a person who knows both sides makes it: the phone
number of the player is our msisdn although the field is called accountId, “02 = Mobile money” is what an operator of mobile money sends, an amount
in cents is ours times 100, and a package is something that only the customer can choose. A decision stands without a question only when the document
says enough. The words that decided are quoted beside it.
"""
import re
from collections import Counter
from dataclasses import replace

from app.transformations import billing_terms, conversions, document_codes, document_formats, field_reader, field_sense, matching, places, reply_outcome, roles
from app.transformations.document_payloads import canonical
from app.transformations.field_reader import tokens
from app.transformations.languages import english
from app.transformations.meaning import PLACEHOLDERS, kind_of, read_date, words
from app.transformations.request_gaps import WHO_CALLS
from app.transformations.structure import party
from app.transformations.workbench import leaves

READ, SURE = .75, .9  # How likely a reading has to be to count, and to need nobody to look at it.
# Two parts that one field of ours can fill.
ALIKE = {'receiver phone': 'phone', 'amount due': 'amount', 'total with fee': 'amount', 'first name': 'customer name', 'last name': 'customer name'}
# What only the customer or a person at the partner knows. Nothing that we send already can be it.
NOT_OURS = {'product', 'bank', 'count', 'other date', 'earlier value', 'identity', 'email', 'place', 'session', 'seller', 'other amount', 'balance', 'fee', 'secret', 'link'}
# These differ from one payment to the next, so the value of an example is never the one to send.
CHANGES = {'phone', 'receiver phone', 'account', 'amount', 'amount due', 'total with fee', 'reference', 'date', 'currency', 'country', 'customer name', 'first name', 'last name', 'note'}
# A field called type that stands for one of these says which kind it is.
TYPED = {'phone', 'receiver phone', 'account', 'reference', 'identity', 'customer name', 'biller', 'caller'}
NO_CODE = 'The country code of the phone number is not known. Choose how it is written'
WHOLE_UNITS = 'and {} has no cents. Is the amount as it is meant?'


def thing(text):
    """What a description is about, as a set of words: “Payment reference number” and “Payment reference (6-12 characters)” are about the same."""
    head = field_reader._phrases(text, field_reader.reader().known)[0]
    return frozenset(head) - {'number', 'id', 'identifier', 'unique', 'no', 'code', 'value', '?', 'BRAND'}


def path_of(name):
    return tuple(int(p) if p.isdigit() else p for p in re.sub(r'\{[^}]*\}', '', name).split('.'))


def read(fields, values, made=(), side='request', by=None):
    """{field: Sense} for the fields of one message: with the line that a table has for them, or by their name alone. fields: those lines; made: the fields whose sample value is nobody's;
    by: a reader that was taught more."""
    lines = {}
    for one in fields:
        if one.get('path') and (one['path'] not in lines or not lines[one['path']].get('description')):
            lines[one['path']] = one
    found, shown = {}, {}
    for name, value in values.items():
        line = lines.get(name) or {}
        shown[name] = '' if name in made else value if value not in (None, '') else line.get('example') or ''
        found[name] = field_sense.of(path_of(name), line, shown[name], side, by)
    said = Counter(sense.text.strip().lower() for sense in found.values() if sense.told)
    for name, sense in found.items():
        if sense.told and sense.part in _DIFFER:
            found[name] = _agreed(name, sense, shown[name], said[sense.text.strip().lower()] > 1, side, by)
    return found


# What a name can say so plainly that a description that says something else is a mistake in the document, or the other way round.
_PLAINLY = {'phone', 'account', 'amount', 'currency', 'date', 'customer name', 'first name', 'last name', 'country', 'email', 'operator'}
_DIFFER = _PLAINLY | {'reference', 'receiver phone', 'result text', 'result code', 'error text', 'payment state', 'account state'}
_IN_WORDS = {'operator', 'customer name', 'first name', 'last name', 'email', 'currency', 'result text', 'error text', 'channel', 'language'}


def _could_be(part, example):
    """Can this example be such a thing? 233201854694 is no operator and no name, and “Hottor” is no phone number."""
    text = str(example).strip()
    if part == 'reference' and re.fullmatch(r"[A-Z][a-z]{3,}(?: [A-Za-z][a-z'.]+)*", text) and text.lower() not in PLACEHOLDERS and not re.search(r'(?i)ref|unique|order|trans|your|test|demo|example|sample|payment|dummy', text):
        return False  # “Amazon” is no number of a transaction.
    return not (part in _IN_WORDS and re.fullmatch(r'[+\d][\d .,-]{3,}', text) or part in ('phone', 'receiver phone', 'amount', 'date') and text and not re.search(r'\d', text))


def _agreed(name, sense, example, copied, side, by):
    """The Sense of a field whose name and whose description do not agree. A sentence that stands twice was copied, and belongs to the field with the name for it."""
    alone = field_sense.of(path_of(name), {}, example, side, by)
    named = set(words(path_of(name)[-1]))
    if sense.part == 'date' and (named & {'expiry', 'expire', 'expires', 'expiration', 'due', 'valid', 'until', 'validity', 'birth', 'start', 'end', 'from', 'to'}
                                 or named & (roles.LATER | {'pickup', 'appointment', 'visit', 'checkin', 'checkout', 'schedule', 'scheduled', 'completion', 'estimated', 'maturity'}) - {'created', 'order', 'original', 'invoice', 'bill'} and not re.search(r'[a-z]{5}', sense.text)):
        return replace(sense, part='other date')  # “Unix timestamp” and “HH:MM” say how it is written. The name says of what.
    if same(alone.part, sense.part) or {alone.part, sense.part} == {'customer name', 'first name'} or {alone.part, sense.part} == {'customer name', 'last name'}:
        return sense
    plain = alone.part in _PLAINLY and alone.chance >= .85
    if copied and plain or not _could_be(sense.part, example) and _could_be(alone.part, example):
        return replace(alone, chance=max(alone.chance, .8), text=sense.text, codes=sense.codes, closed=sense.closed, told=True, against=sense.part)
    return replace(sense, against=alone.part) if plain else sense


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

_PAID_WITH = ({'airtel'}, {'mobilemoney', 'mobilewallet', 'momo', 'mm', 'wallet', 'emoney', 'ewallet'}, {'phone', 'mno', 'telco', 'operator', 'ussd', 'gsm'}, {'electronic', 'digital', 'virtual'})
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
        return _by_level(codes, _WORKED) if preset == 'ProcessTxn' else None  # In a search it is a filter.
    if part == 'kind of account':
        return _by_level(codes, _PERSON)
    if part == 'language':
        wanted = 'fr' if country in places.FRENCH else 'pt' if country in places.PORTUGUESE else 'en'
        names = {'fr': {'fr', 'french', 'francais', 'fra'}, 'pt': {'pt', 'portuguese', 'portugues', 'por'}, 'en': {'en', 'english', 'eng', 'anglais', 'ingles'}}[wanted]
        return _by_level(codes, (names,)) or _by_level(codes, ({'en', 'english', 'eng'},))
    if part == 'kind of transaction':
        wanted, topic, points = _WANTED.get(preset, _PAYS), set(about) - {'account', 'customer', 'transaction', 'service', 'use', 'using', 'provider', 'provided', 'beneficiary', 'request', 'response', 'api', 'data', 'information', 'detail', 'partner'}, {}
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
        if len(ours) > 1:
            ours = [value for value in ours if each[value] & {'momo', 'mobilemoney', 'mobilewallet', 'mm'}]  # Beside mobile money, the wallet is the one of the partner.
            if len(ours) != 1:
                return ''
        if ours:
            return ours[0] if others else ''
    return ''


def _topic_of(codes, about):
    """The one value that is what the API is about: WATER at the water company."""
    fitting = [value for value, said in codes.items() if _words_of(value, said) & (set(about) - {'account', 'customer', 'payment', 'service', 'pay'})]
    return fitting[0] if len(fitting) == 1 else ''


_RIVALS = {'mtn', 'safaricom', 'vodacom', 'orange', 'moov', 'tigo', 'vodafone', 'telkom', 'halotel', 'africell', 'zamtel', 'tnm', 'glo', '9mobile', 'etisalat', 'mpesa', 'tigopesa', 'togocom', 'wave', 'unitel', 'movitel', 'tmcel', 'econet', 'ecocash', 'netone', 'onemoney', 'telecel', 'lonestar', 'mixx', 'mixxbyyas', 'emola', 'mkesh', 'togo'}


# Whose account it is: one of these around it, or such words in the description, and it is no account of a customer.
_OURSELVES = {'funding', 'merchant', 'master', 'aggregator', 'partner', 'vendor', 'agent', 'source', 'originator', 'initiator', 'institution', 'acquirer', 'organisation', 'organization', 'company', 'corporate', 'shop', 'store', 'operator', 'debit', 'from', 'float'}
_OF_OURS = {'partner', 'vendor', 'aggregator', 'merchant', 'operator', 'mno', 'telco', 'agent', 'originator', 'initiator', 'institution', 'caller', 'partenaire', 'parceiro'}
_OWN_ACCOUNT = re.compile(r"(?i)\bsource (?:bank |wallet )?account\b|\b(?:send|sent|pay|paid|transfer\w*|taken|drawn) (?:the )?(?:funds?|money|amount)? ?from\b|\bfrom which\b.{0,30}\b(?:funds?|money|amount|payment)\b|\b(?:your|our) (?:own )?(?:\w+ )?account\b|\b(?:float|settlement|nostro|pool|trust|operating|collection|disbursement|merchant'?s?|partner'?s?|vendor'?s?|agent'?s?|aggregator'?s?) (?:float |bank |own )?(?:account|wallet|till)\b|\bcompte (?:source|[àa] d[ée]biter|du marchand|du partenaire)\b|\bconta (?:de origem|do parceiro|do comerciante)\b")
OTHER_WAY = 'Its example, {}, is another way to pay than ours'
NOT_US = 'None of these is Airtel'
OWN_ACCOUNT = 'This looks like an account of ours at the partner, and not like the one of the customer. Enter it: it is the same for every payment'
# What a customer types in, or what is his: any value can be in it, so it never fits a closed list of values.
_FREE = {'phone', 'receiver phone', 'account', 'amount', 'amount due', 'total with fee', 'reference', 'customer name', 'first name', 'last name', 'note', 'date', 'email', 'biller'}


# “This is null until the payout is processed”: nobody sends it.
_FILLED_LATER = re.compile(r'(?i)\b(?:omit|leave out|do not (?:send|include|set|provide|fill)|must not be (?:sent|set|included)|never send)\b[^.;]{0,30}\b(?:when|for|while|if)\b[^.;]{0,20}\b(?:post\w*|creat\w*|new|mak\w*|submit\w*|initiat\w*)\b|\b(?:null|empty|blank|absent|unset|not (?:set|present|available))\s+(?:until|before)\b|\bread[- ]only\b|\b(?:set|filled|populated)\s+by\s+(?:the\s+)?(?:server|system|platform)\b|\bonly\s+(?:present\s+|returned\s+)?in\s+(?:the\s+)?(?:responses?|answers?)\b')
# “Required if payment_method is virtual_card”: it belongs to another way of paying than ours.
_ONLY_IF = re.compile(r'(?i)^\W*(?:required|mandatory|needed|necessary|only|conditional|used)\b[^.]{0,20}\b(?:if|when|for|with)\b')
# “Code on the bill”: the number of something, and no wallet.
_OF_A_THING = re.compile(r'(?i)\b(?:card|digits on|bill|invoice|meter|policy|loan|student|pupil|member|smart ?card|decoder|contract|notice|statement|property|plot|vehicle|licen[cs]e|subscription|facture|compteur|contador|factura|printed|written)\b')
_ACCOUNT_WORDS = re.compile(r'(?i)\b(?:account|customer|subscriber|meter|number of|identifier of|client|member|policy|student|loan|bill|contract)\b')


def own_account(path, text, beside=()):
    """Is this an account of ours at the partner? beside: the other fields of the message; where one of them is the receiving account, the paying one is ours."""
    around = set(words(path[-2])) if len(path) > 1 else set()
    named = set(words(path[-1]))
    if around & _OURSELVES and not around & {'customer', 'subscriber', 'payer'} or _OWN_ACCOUNT.search(str(text or '')):
        return True
    head, join, whose, *_ = field_reader._phrases(text)
    if join in ('of', 'de', 'du', 'do', 'da') and 'account' in head and set(whose[:2]) & _OF_OURS and not set(head) & {'customer', 'subscriber', 'payer'}:
        return True  # “Account number of the partner”
    return bool(named & {'source', 'from', 'debit', 'sender'}) and any(set(words(other[-1])) & {'destination', 'to', 'credit', 'receiver', 'beneficiary', 'recipient', 'target'} for other in map(path_of, beside))


_LOOKED_UP = re.compile(r'(?i)(?:sch|srch|search|query|qry|lookup|filter)_?(?:crit\w*|by|key|value|term)?|(?:^|[._])(?:crit(?:eria)?|eq)(?=[._]|$)')
PARTNER_PHONE = 'This is the number of the merchant or the partner, and not the one of the customer. Enter it: it is the same for every payment'
_BUSINESS, _PERSON = {'merchant', 'partner', 'biller', 'institution', 'company', 'business', 'till', 'aggregator', 'vendor', 'organisation', 'organization', 'shop', 'marchand', 'partenaire'}, {'customer', 'subscriber', 'payer', 'client', 'user', 'sender', 'caller', 'consumer', 'debit', 'member'}


def _phone_of_partner(path, text):
    """“Partner MSISDN” and merchantMsisdn are no numbers of the customer."""
    # MERCHANTMSISDN is one word for whoever takes it apart by its capitals.
    leaf = str(path[-1]).lower()
    named = {word for word in _BUSINESS | _PERSON if word in leaf} | set(words(path[-1]))
    said = tokens(str(text or '').split('.')[0])[:6]
    # “Phone of the customer, registered with the partner” is about the customer.
    first = next((word for word in said if word in _BUSINESS | _PERSON), '')
    return bool(named & _BUSINESS or first in _BUSINESS) and not named & _PERSON and first not in _PERSON


ANOTHER_NUMBER = 'Its example, {}, is not the one of {}, so it can be another number'


_TOLD_HOW = re.compile(r'(?i)\b(?:success\w*|completed|paid|approved)\b.{0,40}\b(?:or|and|,|/|\|)\s*["“”\']?(?:fail\w*|declined|rejected|error|unsuccessful)\b|\b(?:fail\w*|declined|rejected)\b.{0,40}\b(?:or|and|,|/|\|)\s*["“”\']?(?:success\w*|completed|paid|approved)\b')


def _exists_there(leaf, text):
    """“must reference an existing project” about projectId: the partner has it already, so it is no number that we make."""
    noun = [word for word in words(leaf) if word not in ('id', 'code', 'number', 'no', 'ref', 'reference', 'uuid', 'key')]
    said = str(text or '').lower()
    return bool(noun) and any(re.search(rf'\b(?:existing|registered|active|known|valid) (?:\w+ ){{0,2}}?{re.escape(word)}\b|\b{re.escape(word)} (?:must|has to|needs to|should) (?:already )?exist', said) for word in noun if len(word) > 2) and not set(noun) & {
        'transaction', 'txn', 'trans', 'payment', 'request', 'message', 'order', 'external', 'client', 'trace'}


def _of_another(rows, senses, values, part_of, keep=()):
    """{field: the other one}: fields that get the same account of ours, while the sample has two different numbers. The plainest of them is left out."""
    found, same_number = {}, {}
    for name, row in rows.items():
        source, shown = str(row.get('source_field') or ''), re.sub(r'\W', '', str(values.get(name) or '')).lower()
        if name in senses and part_of.get(source) == 'account' and shown and shown not in PLACEHOLDERS and not isinstance(values[name], bool):
            sense = senses[name]
            same_number.setdefault(source, []).append(((name not in keep, sense.part != 'account', roles.rank(path_of(name)), -sense.chance), name, shown))
    for some in same_number.values():
        first = min(some, key=lambda one: one[0])
        found.update({name: first[1] for _, name, shown in some if shown != first[2] and name not in keep and not rows[name].get('check')})
    return found


# “Supply this or `beneficiary_id`”
_EITHER = re.compile(r'(?i)\b(?:this|it)\s+or\s+(?:the\s+)?[`"“\'‘]?([a-z_][\w.]{3,})|\binstead\s+of\s+(?:the\s+)?[`"“\'‘]?([a-z_][\w.]{3,})')


def _instead_of(rows, senses):
    """{field: the one whose description says that only one of the two is needed}"""
    leaves_of = {canonical(str(path_of(name)[-1])): name for name in rows}
    found = {}
    for name, sense in senses.items():
        for one in (_EITHER.finditer(sense.text) if sense.told and name in rows else ()):
            other = leaves_of.get(canonical((one[1] or one[2]).rstrip('.').split('.')[-1]))
            if other and other != name:
                found[other] = name
    return found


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


def request(rows, senses, ours, values, preset, about='', country='', lengths=None, keep=(), here=''):
    """What the document says decides over what the names suggested. Changes rows in place and gives ({field: conversion}, [conditions], the fields that are settled, the ones that must be asked for).

    rows: {partner field: mapping row}; senses: read(); ours, values: {our field: value} and {partner field: value} of the samples; about: what the API does;
    country: the one that the page or the document names; here: the one of the page; lengths: {partner field: (the fewest, the most characters it takes)}; keep: the fields that people filled before, which stay as they are."""
    mine, lengths = holders(ours), lengths or {}
    part_of = {name: part for part, names in mine.items() for name in names}
    flat = {'.'.join(map(str, path)): value for path, value in leaves(ours)}
    topic = tokens(about)
    formats, conditions, settled, asked = {}, [], set(), {}
    # Which currency it is about, by the document: our own sample says nothing about that.
    shown = {str(values[name]).upper() for name, sense in senses.items() if sense.part == 'currency' and str(values.get(name)).upper() in places.CURRENCY_NUMBERS}
    money = places.COUNTRIES[country][4] if country in places.COUNTRIES else shown.pop() if len(shown) == 1 else ''
    # With one phone number, who pays is who gets it. With two, the other one belongs to somebody else.
    payers = [name for name, sense in senses.items() if sense.part == 'phone' and sense.chance >= READ and name in rows]
    # A number at a mobile network is a phone number, also where it is called an account.
    network = lambda value: 'airtel' in value.lower() or bool({re.sub(r'[^a-z0-9]', '', value.lower()), *re.findall(r'[a-z0-9]+', value.lower())} & _RIVALS)
    listed = lambda sense: len(sense.codes) > 1 and sum(map(network, sense.codes)) * 2 > len(sense.codes)
    networks = [name for name, sense in senses.items() if name in rows and (listed(sense) or sense.part == 'operator' and sense.chance >= .5 and not re.search(r'(?i)\bbank', sense.text))]
    accounts = [name for name, sense in senses.items() if name in rows and name not in networks and sense.part == 'account' and sense.chance >= .45]
    of_wallet = accounts[0] if len(accounts) == 1 and networks and not any(sense.part in ('phone', 'receiver phone') and sense.chance >= .5 for name, sense in senses.items() if name in rows) else ''
    named = [name for name, sense in senses.items() if sense.part == 'customer name' and sense.chance >= READ and name in rows and not field_sense.receives(path_of(name), sense.text)]

    for name, row in rows.items():
        sense = senses.get(name)
        source = str(row.get('source_field') or '')
        if not sense or name in keep or row.get('rule') or re.search(r'\.\d+(\.|$)', source):
            continue
        part, leaf = sense.part, str(path_of(name)[-1])
        if source.split('.')[-1] == 'keyId' and not re.search(r'(?i)pin|encr|cipher|crypt|public|secret|\bkey ?id\b', f'{leaf} {sense.text}') and part != 'secret':
            # Ours is the number of the key that a PIN was encrypted with. “key: unique for each payment” is something else.
            row.update(source_field='', check=True)
            row.pop('suggestions', None)
            source = ''
        example = values.get(name) if values.get(name) not in ('', None) else ''
        if (sizes := _counted(name, sense, values)) is not None:
            # One payment is one entry: how many there are, and which one it is, is the same in every message.
            row.update(source_field=f'={sizes}', reason=f'{sense.quote()}. We send one' if sense.told else 'We send one', confidence=.95, check=False)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            settled.add(name)
            continue
        ours_there = (sense.part == 'account' or part_of.get(source) == 'account') and sense.part in ('account', 'caller', 'seller', 'something else', 'reference') and own_account(path_of(name), sense.text, [other for other in rows if other != name])
        if ours_there and preset in ('LookupDetails', 'AccountStatus') and sense.part in ('account', 'seller') and mine.get('account') and _LOOKED_UP.search('.'.join(map(str, path_of(name)))) and not [other for other in senses if other != name and other in rows and senses[other].part == 'account']:
            # “Merchant till code” among what is searched for: it is the one that the customer asks about, and not an account that we have there.
            row.update(source_field=mine['account'][0], reason=f'{sense.quote()}. It is what is looked up' if sense.told else 'It is what is looked up', confidence=.8, check=True)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            settled.add(name)
            continue
        if ours_there:
            row.update(source_field=f'={example}' if example != '' else '', reason=f'{sense.quote()}. {OWN_ACCOUNT}' if sense.told else OWN_ACCOUNT, confidence=.8, check=True)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            settled.add(name)
            continue
        if part_of.get(source) == 'reference' and row.get('check') and _exists_there(leaf, sense.text):
            # “projectId must reference an existing project”: it says what is paid for, and we make a new reference for every payment.
            row.update(source_field='', check=True)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            continue
        if sense.part in ('phone', 'receiver phone') and _phone_of_partner(path_of(name), sense.text):
            row.update(source_field=f'={example}' if example != '' else '', reason=f'{sense.quote()}. {PARTNER_PHONE}' if sense.told else PARTNER_PHONE, confidence=.8, check=True)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            settled.add(name)
            continue
        if source and source[0] not in '=@' and isinstance(example, (int, float)) and not isinstance(example, bool) and not re.fullmatch(r'[+-]?\d+(?:\.\d+)?', str(flat.get(source) if flat.get(source) is not None else '').strip()) and flat.get(source) not in ('', None) and part_of.get(source) != 'date':
            if part_of.get(source) == 'reference' and set(words(leaf)) <= {'id', 'request', 'message', 'sequence', 'number', 'call'}:
                # The number of a call, as "id": 1 of JSON-RPC. It only has to be another one every time.
                row.update(source_field='@now:epoch milliseconds', reason=f'It takes a number, and {source} is no number. So every request gets a new one', confidence=.8, check=True)
                row.pop('suggestions', None)
                settled.add(name)
                continue
            # A word of ours in a field for a number would stop the template.
            row.update(source_field='', reason=f"{sense.quote() if sense.told else 'It takes a number'}, and {source} is no number", check=True)
            row.pop('suggestions', None)
            asked[name] = part
            continue
        if sense.closed and source and source[0] not in '=@' and part_of.get(source) in _FREE and str(flat.get(source)) not in sense.codes:
            # Any value can be in our field, and this one only takes some: “mtn, vodafone, airteltigo” is no account.
            row.update(source_field='', check=True)
            source = ''
        ours_in = [value for value in sense.codes if 'airtel' in value.lower()] if len(sense.codes) > 1 else []
        meant = [value for value, said in sense.codes.items() if re.search(r'(?i)\bairtel\b', said)] if len(sense.codes) > 1 and not ours_in else []
        if len(ours_in or meant) == 1 and (meant or any(re.sub(r'[^a-z0-9]', '', value.lower()) in _RIVALS for value in sense.codes)):
            row.update(source_field='=' + (ours_in or meant)[0], reason=sense.quote() if sense.text else 'Ours among the operators that it takes', confidence=.95, check=False)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            settled.add(name)
            continue
        if not ours_in and listed(sense) and (part_of.get(source) in ('channel', 'biller', 'kind of transaction') or sense.part in ('operator', 'channel', 'payment method')):
            row.update(source_field='', reason=f'{sense.quote() if sense.told else "It lists networks"}. {NOT_US}', confidence=0, check=True)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            settled.add(name)
            continue
        if name == of_wallet and mine.get('phone') and not re.search(r'(?i)\bbank\b', sense.text) and not _OF_A_THING.search(sense.text):
            form = field_sense.phone_form(sense.text, example, country) if example != '' else None
            turned = field_sense.phone_conversion(form, flat.get(mine['phone'][0]), country) if form else ''
            row.update(source_field=mine['phone'][0], confidence=.8, check=True, reason=f"{sense.quote() if sense.told else 'It is an account at a mobile network'}. No other field is a phone number, so it is the number of the wallet")
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            settled.add(name)
            if turned:
                formats[name] = turned
            continue
        if sense.told and _FILLED_LATER.search(sense.text) and not sense.fixed:
            row.update(source_field='=', reason=f'{sense.quote()}. So the partner fills it', confidence=.9, check=False)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            settled.add(name)
            continue
        if part_of.get(source) == 'reference' and not _could_be('reference', example):
            row.update(source_field=f'={example}', confidence=.8, check=True, reason=f"{sense.quote() + '. ' if sense.told else ''}Its example, {example}, is no number of a payment")
            row.pop('suggestions', None)
            settled.add(name)
            continue
        if not (sense.told or sense.codes):
            # Without a word about it, only what the example shows counts: another operator's name, and how a country or a currency is written.
            rival = re.sub(r'[^a-z0-9]', '', str(example).lower())
            if rival and any(rival == one or rival in (one + 'money', one + 'momo', one + 'mobilemoney') for one in _RIVALS) and (sense.part == 'operator' or set(words(leaf)) & {'operator', 'network', 'provider', 'telco', 'mno', 'wallet', 'carrier', 'issuer', 'correspondent', 'psp'}):
                money = re.search(r'(?i)([ _-]?)(?:mobile[ _-]?)?(?:money|momo)$', str(example))
                row.update(source_field='=' + styled('airtel' + (money[1] + 'money' if money else ''), example), reason=f'{example} is another operator. Ours is Airtel', confidence=.95, check=False)
                for key in ('suggestions', 'fixed'):
                    row.pop(key, None)
                settled.add(name)
            elif part_of.get(source) == 'reference' and sense.part == 'session' and sense.chance >= .6:
                row.update(check=True, confidence=.8, reason='A session is not the payment. It can be one that an earlier call opened')
                settled.add(name)
            elif sense.part == 'payment method' and sense.chance >= .6 and _words_of(example) & _CASH and not _words_of(example) & (_PAID_WITH[0] | _PAID_WITH[1]):
                row.update(source_field=f'={example}', check=True, confidence=.8, reason=OTHER_WAY.format(example))
                row.pop('fixed', None)
                settled.add(name)
            elif part_of.get(source) == 'kind of transaction' and isinstance(example, str) and example and example.lower() != str(flat.get(source)).lower():
                row.update(source_field=f'={example}', check=True, confidence=.8, reason=f'{example} is a word of the partner. Ours says {flat.get(source)}')
                settled.add(name)
            elif part_of.get(source) == 'channel' and isinstance(example, str) and example and example.lower() != str(flat.get(source)).lower():
                if 'airtel' in example.lower():
                    row.update(source_field=f'={example}', confidence=.95, check=False, reason='That is us, the same in every request')
                else:
                    row.update(check=True, confidence=.8, reason=f'Its example is {example}, and ours says {flat.get(source)}. Does the partner know that word?')
                settled.add(name)
            elif part_of.get(source) == 'phone' and name not in formats and here in places.COUNTRIES and (style := conversions.phone_style(str(example)) or ('', ''))[1] not in ('', places.COUNTRIES[here][2]):
                # The partner is in another country than the page, or has an example from one. The template is for this one.
                turned = field_sense.phone_conversion((style[0], places.COUNTRIES[here][2]), flat.get(source), country)
                row.update(check=True, confidence=.8, reason=f'The example is a number of another country, and ours are from {places.COUNTRIES[here][3]}')
                settled.add(name)
                if turned:
                    formats[name] = turned
            elif part_of.get(source) == 'phone' and name not in formats and (style := conversions.phone_style(str(example)) or ('', ''))[1] and conversions.phone_style(str(flat.get(source) or '')) in (None, style):
                # Our own example has the country code already. A real number of ours often starts with 0.
                formats[name] = f"phone:{ {'+': '+', '00': '00', '': ''}.get(style[0], '')}{style[1]}"
            elif source and part_of.get(source) in ('country', 'currency') and example != '':
                form = field_sense.country_form('', example, leaf) if part_of[source] == 'country' else field_sense.currency_form('', example)
                if form:
                    formats[name] = form
            continue
        sure, least = field_sense.certain(sense, example, path_of(name)), READ if source else .55
        flag = isinstance(example, bool)

        def give(what, check=False, why='', form=''):
            if sense.unclear:
                check, why = True, why or f'{sense.quote()}. {sense.unclear}'
            row.update(source_field=what, reason=why or sense.quote(), confidence=.8 if check else .95, check=check)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            settled.add(name)
            if form:
                formats[name] = form

        def stays():
            """What fills it is right. Where the document is plain about that, nobody has to look at it any more."""
            settled.add(name)
            if sense.unclear:
                row.update(reason=f'{sense.quote()}. {sense.unclear}', confidence=.8, check=True)
            elif row.get('check') and sense.chance >= READ:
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

        means = _means_of_payment(sense.codes) if not ('type' in words(leaf) and any(_words_of(value, '') & {'number', 'account', 'id', 'phone', 'msisdn'} for value in sense.codes)) else ''
        if means:
            # Cash, bank or mobile money: whatever the field is called, it asks how the customer paid.
            give('=' + means)
            continue
        if 'type' in words(leaf) and len(sense.codes) > 1 and part not in ('payment method', 'kind of transaction', 'channel', 'product'):
            # Which kind of number stands beside it: ours is a phone number.
            numbers = [value for value, said in sense.codes.items() if _words_of(value, said) & {'phone', 'msisdn', 'mobile'}]
            if len(numbers) == 1 and part_of.get(source, '') in ('', 'phone'):
                give('=' + numbers[0], bool(accounts) and not of_wallet)  # Beside an account it can be the kind of that one.
                continue
        if 'type' in words(leaf) and example != '' and not flag and not (len(sense.codes) > 1 and str(example) not in sense.codes) and (part in TYPED and sense.chance >= .4 or part_of.get(source) in TYPED):
            # payer.idType: MSISDN says what kind of number stands beside it, and it is no number itself.
            give(f'={example}', str(example).lower() not in sense.text.lower())
            continue
        own_kind = (mine.get('kind of account') or [''])[0]
        if own_kind and str(flat.get(own_kind)).strip().casefold() in {value.casefold() for value in sense.codes} and len(sense.codes) > 1:
            give(own_kind)  # Both sides use the same words for it.
            continue
        if preset == 'ProcessTxn' and example != '' and _TOLD_HOW.search(sense.text) and not filled_by_ours(source) and matching._good(example, path_of(name)):
            # “must be exactly SUCCESS or FAILED”: we tell the partner how the payment went, and we only send it for one that worked.
            give(f'={example}', True, f'{sense.quote()}. It tells the partner how the payment went. {example} is right when this is only sent for payments that worked')
            continue
        changing = part in CHANGES and sense.chance >= READ or part_of.get(source) in CHANGES or roles.role(path_of(name), example)[0] in ('amount', 'account', 'phone', 'reference', 'date', 'currency')
        if part_of.get(source) == 'reference' and preset != 'TxnStatus' and sense.told and billing_terms.from_before(sense.text):
            row.update(source_field='', check=True)  # “The value you got back from section 5.3” is the partner's own number, and never ours.
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
            continue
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
            held = part_of.get(source)
            if sense.told and held and not row.get('check') and dict(sense.ranked).get(held, 0) < .3 and canonical(leaf) != canonical(source.split('.')[-1]) and not same(held, part):
                # The name fits, and the description speaks of something else, whatever that is.
                row.update(check=True, confidence=.8, reason=f'{sense.quote()}. Is that what {source} holds?')
                settled.add(name)
            elif held == 'channel' and not sense.codes and isinstance(example, str) and example and example.lower() != str(flat.get(source)).lower():
                row.update(check=True, confidence=.8, reason=f'Its example is {example}, and ours says {flat.get(source)}. Does the partner know that word?')
                settled.add(name)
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
        if part == 'account' and filled and sense.told and not row.get('check') and _ONLY_IF.search(sense.text) and len(sense.text) < 160 and not _ACCOUNT_WORDS.search(sense.text):
            row.update(check=True, confidence=.8, reason=f'{sense.quote()}. So it may have to stay empty')
            settled.add(name)
            continue
        if part == 'something else' and filled and sense.told and sense.chance >= .85 and not row.get('check') and canonical(leaf) != canonical(source.split('.')[-1]):
            row.update(check=True, confidence=.8, reason=f'{sense.quote()}. Is that what {source} holds?')  # The name fits, and nothing in its description does.
            settled.add(name)
            continue
        fits = filled and same(part_of.get(source, ''), part)
        wrong = filled and contradicts(sense, source, part_of)
        held = part_of.get(source) if filled else None
        if held and sense.told and not fits and not wrong and not row.get('check') and dict(sense.ranked).get(held, 0) < .3 and canonical(leaf) != canonical(source.split('.')[-1]):
            row.update(check=True, confidence=.8, reason=f'{sense.quote()}. Is that what {source} holds?')
            settled.add(name)
            continue

        if part == 'receiver phone' and any(other != name and values.get(other) != values.get(name) for other in payers):
            ask()  # Of somebody else: the payer has his own field.
        elif part in ('phone', 'receiver phone'):
            field = ours_for('phone')
            if not field:
                continue
            form, abroad = field_sense.phone_form(sense.text, example, country), False
            if here in places.COUNTRIES and form and form[0] != '0' and form[1] and form[1] != places.COUNTRIES[here][2]:
                # The examples of a partner that works in several countries are from one of them. The template is for another.
                form, abroad = (form[0], places.COUNTRIES[here][2]), True
            if form is None and isinstance(example, (int, float)) and country in places.COUNTRIES:
                form = ('', places.COUNTRIES[country][2])  # A number cannot begin with 0.
            turned = field_sense.phone_conversion(form, flat.get(field), country) if form else ''
            if fits and not turned and turned is not None:
                stays()
                continue
            if turned is None:
                give(field, True, f'{sense.quote()}. {NO_CODE}')
            elif abroad:
                give(field, True, f'{sense.quote()}. The example is a number of another country, and ours are from {places.COUNTRIES[here][3]}', turned)
            else:
                # Who gets a bundle can be somebody else than who pays for it.
                give(field, not sure or part == 'receiver phone', '', turned)
        elif part in ('amount', 'total with fee', 'amount due'):
            field = ours_for('amount')
            if not field:
                continue
            proposed = conversions.propose(example, flat.get(field), path_of(name), path_of(field)) if example != '' else None
            cents = document_formats.in_cents(sense.text, leaf)
            both = re.fullmatch(r'(?P<a>[A-Z]{3})(?P<ab>[\s+:/_-]{0,3})\d[\d.,]*|\d[\d.,]*(?P<cd>[\s+:/_-]{0,3})(?P<d>[A-Z]{3})', str(example).strip()) if isinstance(example, str) else None
            if both and (both['a'] or both['d']) in places.CURRENCY_NUMBERS and mine.get('currency'):
                # EUR+24.56: the currency and the amount in one text.
                parts = ('{' + mine['currency'][0] + '}', '{' + field + '}')
                give('@text:' + (parts[0] + both['ab'] + parts[1] if both['a'] else parts[1] + both['cd'] + parts[0]), not sure, 'Written as in the example: the currency and the amount together')
                continue
            if example != '' and not re.fullmatch(r'[+-]?[\d.,\s]*\d[\d.,\s]*', str(example)):
                give(field, True, f'{sense.quote()}. Its example, {example}, is no plain number')
                continue
            filled_up = re.fullmatch(r'0\d{5,}', str(example)) and cents  # 000000150000: twelve digits, in cents.
            form = f'minor:{len(str(example))}' if filled_up else 'times:100' if cents and not (proposed and proposed[0].startswith('minor')) else ''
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
        elif part == 'reference' and not _could_be('reference', example):
            give(f'={example}', True, f'{sense.quote()}. Its example, {example}, is no number of a payment')
        elif part == 'reference':
            options = mine.get('reference') or []
            fewest, most = lengths.get(name) or (0, 0)
            holds = lambda one: not most or fewest <= len(str(flat.get(one) or '')) <= most
            if not options or fits and holds(source):
                if fits:
                    stays()
                elif not options and wrong and sure:
                    ask()  # A lookup of ours has no number of its own. The one of the customer is something else.
                continue
            fitting = [one for one in options if holds(one)]
            if fitting and (wrong or not filled or fits):
                give(fitting[0], not sure)
            elif not fitting and most and most >= 12 and fewest < most and (wrong or not filled or fits):
                # The longest of ours is unique also when it is cut.
                longest = max(options, key=lambda one: len(str(flat.get(one) or '')))
                give(longest, True, f'{sense.quote()}. The first {most} characters of ours fit', f'max:{most}')
            elif not fitting and (wrong or not filled or fits):
                ask(f"{sense.quote()}. None of our references has {fewest if fewest == most else f'{fewest} to {most}' if fewest else f'at most {most}'} characters")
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
        elif part == 'customer name' and field_sense.receives(path_of(name), sense.text) and any(other != name for other in named):
            ask()  # Two people have a name in it, and ours can only be one of them.
        elif part == 'customer name' and len(path_of(name)) > 1 and set(words(path_of(name)[-2])) & _OURSELVES and not set(words(path_of(name)[-2])) & {'debtor', 'customer', 'payer'} and any(set(words(path_of(other)[-2])) & {'sender', 'customer', 'payer', 'destination', 'receiver', 'recipient', 'beneficiary', 'subscriber'} for other in rows if len(path_of(other)) > 1):
            give(f'={example}', True, f'{sense.quote()}. That is us or the one who is paid, and not the customer') if example != '' else ask()
        elif part in ('customer name', 'first name', 'last name'):
            if wrong or not source or part_of.get(source) == 'biller' and sense.told:
                field = (mine.get(part) or [''])[0]
                if field:
                    give(field, not sure)
                elif part == 'customer name' and mine.get('first name') and mine.get('last name'):
                    give('@text:{' + mine['first name'][0] + '} {' + mine['last name'][0] + '}', not sure)
                else:
                    ask()  # The name in the sample is nobody's.
            elif fits:
                stays()
        elif part == 'note':
            field, most = ours_for('note'), (lengths.get(name) or (0, 0))[1]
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
                    give(f'={example}', 'airtel' not in str(example).lower(), '' if 'airtel' in str(example).lower() else WHO_CALLS)
                else:
                    ask(WHO_CALLS)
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
            if part == 'channel' and re.search(r'(?i)airtel', str(example)):
                give(f'={example}')  # AIRTELUG: the name that the partner gave us.
                continue
            if part == 'channel' and own and not sense.codes:
                # Which words it knows, the document does not say. The channel itself is ours, and MOBILE in its example is another word than ussd.
                if not fits or isinstance(example, str) and example and example.lower() != str(flat.get(own)).lower():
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
                known = re.sub(r'(?i)[^a-z0-9]|mobile|money|momo$', '', str(shown)).lower()
                if known and 'airtel' not in known and known not in _RIVALS and not set(words(leaf)) & {'operator', 'network', 'telco', 'mno', 'carrier'}:
                    give(f'={example or shown}', True, f'{sense.quote()}. Its example, {shown}, is no mobile network that we know')
                    continue
                name_us = 'airtel_money' if '_money' in str(shown).lower() else 'airtelmoney' if str(shown).lower().endswith('money') else 'airtel'
                give('=' + styled(name_us, shown), not (sure and shown))
            elif part in ('payment method', 'operator') and len(sense.codes) > 1 and example != '':
                give(f'={example}', True, f'{sense.quote()}. Which of these is ours, the document does not say')
            elif sense.default:
                give('=' + sense.default)
            elif part == 'payment method' and example != '' and _words_of(example) & _CASH and not _words_of(example) & (_PAID_WITH[0] | _PAID_WITH[1]):
                give(f'={example}', True, f'{sense.quote()}. {OTHER_WAY.format(example)}')
            elif part == 'language' and not example:
                give('=' + ('fr' if country in places.FRENCH else 'pt' if country in places.PORTUGUESE else 'en'), True)
            elif filled:
                # Our own word for it means nothing to the partner.
                give(f'={example}', True) if example else ask()
        elif sense.default is not None and part in ('count', 'fee', 'switch', 'other amount', 'product', 'bank', 'seller', 'email', 'place', 'identity', 'session'):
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
    for name, (made, sure) in _put_together(rows, senses, values, keep, formats).items():
        rows[name].update(source_field=made, check=not sure, confidence=.95 if sure else .8, reason=f'Its example, {values[name]}, is made of other fields of the same message')
        for key in ('suggestions', 'fixed'):
            rows[name].pop(key, None)
        settled.add(name)
        asked.pop(name, None)
        formats.pop(name, None)
    for name, other in _instead_of(rows, senses).items():
        if name not in keep and not rows[name].get('check') and (rows[name].get('source_field') or '=')[0] != '=':
            rows[name].update(check=True, confidence=.8, reason=f'{senses[other].quote()}. So only one of the two is sent')
            settled.add(name)
    for name, other in _of_another(rows, senses, values, part_of, keep).items():
        told = f'{senses[name].quote()}. ' if name in senses and senses[name].told else ''
        rows[name].update(check=True, confidence=.8, reason=told + ANOTHER_NUMBER.format(values[name], other))
        settled.discard(name)
    number_of_ours = (mine.get('reference') or [''])[0]
    if preset in ('ProcessTxn', 'CreateAccount') and number_of_ours and not any(part_of.get(str(row.get('source_field') or '')) == 'reference' for row in rows.values()):
        # “Value that is different for every payment”: nothing else in the request can be the number of the payment.
        likely = sorted(((dict(sense.ranked).get('reference', 0) + (.4 if _ONCE.search(sense.text) else 0), name) for name, sense in senses.items() if name in rows and name not in keep and name not in settled and name not in lengths and not re.search(r'(?i)\b\d+[- ]?(?:digits?|characters?|chars?|chiffres|d[íi]gitos)\b', sense.text) and isinstance(values.get(name), str) and (rows[name].get('check') or not rows[name].get('source_field')) and not re.search(r'\.\d+(?:\.|$)', name)), reverse=True)
        likely = [(much, name) for much, name in likely if not _exists_there(str(path_of(name)[-1]), senses[name].text) and (_ONCE.search(senses[name].text) or senses[name].told and senses[name].part == 'reference')]
        if likely and likely[0][0] >= .4 and (len(likely) == 1 or likely[0][0] >= likely[1][0] + .15):
            name = likely[0][1]
            rows[name].update(source_field=number_of_ours, confidence=.8, check=True, reason=(f'{senses[name].quote()}. ' if senses[name].told else '') + 'Nothing else in the request can be our reference')
            for key in ('suggestions', 'fixed'):
                rows[name].pop(key, None)
            settled.add(name)
            asked.pop(name, None)
    money_of_ours = (mine.get('amount') or [''])[0]
    if preset == 'ProcessTxn' and money_of_ours and not any(money_of_ours in str(row.get('source_field') or '') for row in rows.values()):
        # “Fee paid” of a TV company, and no other amount: it is what the customer paid.
        paid = [name for name, sense in senses.items() if name in rows and name not in keep and sense.part in ('fee', 'amount due', 'balance', 'total with fee', 'price') and re.fullmatch(r'\d+(?:[.,]\d+)*', str(values.get(name) if values.get(name) is not None else '')) and not re.search(r'\.\d+(?:\.|$)', name)]
        if len(paid) == 1:
            name = paid[0]
            proposed = conversions.propose(values[name], flat.get(money_of_ours), path_of(name), path_of(money_of_ours))
            rows[name].update(source_field=money_of_ours, confidence=.8, check=not re.search(r'(?i)\bpaid\b|\bpay', senses[name].text), reason=f'{senses[name].quote()}. No other field is an amount, so it is what the customer pays' if senses[name].told else 'No other field is an amount, so it is what the customer pays')
            for key in ('suggestions', 'fixed'):
                rows[name].pop(key, None)
            if proposed:
                formats[name] = proposed[0]
            settled.add(name)
            asked.pop(name, None)
    return formats, conditions, settled, asked


_HOW_MANY = re.compile(r'(?i)\b(?:number|count|total number|nombre|n[úu]mero|quantidade)\s+(?:of|de|des|d’|d\')\s*(?:the\s+|all\s+)?(?:entries|entry|records?|lines?|items?|payments?|transactions?|transfers?|instructions?|rows?|[ée]critures|paiements|registos|pagamentos)\b')
_WHICH_ONE = {'seq', 'sequence', 'position', 'line', 'index', 'row', 'no', 'number', 'order'}


def _counted(name, sense, values):
    """The number of entries in the list of a message, or the place of its one entry. None for anything else. We send one payment at a time."""
    value, path = values.get(name), path_of(name)
    if not re.fullmatch(r'[01]', str(value)) or isinstance(value, bool) or sense.part not in ('count', 'reference', 'something else', 'account'):
        return None
    lists = {tuple(path_of(other)[:i]) for other in values for i, part in enumerate(path_of(other)) if isinstance(part, int)}
    one = not any(isinstance(part, int) and part > 0 for other in values for part in path_of(other))
    if lists and one and str(value) == '1' and not _in_list(name) and (_HOW_MANY.search(sense.text) or sense.part == 'count' and set(words(path[-1])) & {'count', 'entry', 'record', 'item', 'line', 'payment', 'transaction'} and not sense.told):
        return value
    if _in_list(name) and sense.part == 'count' and set(words(path[-1])) & _WHICH_ONE and (not sense.told or re.search(r'(?i)\bposition|\bwhich\b|\brunning|\bline|\bfrom [01]\b|\bplace\b|\bindex|\bsequence|\border', sense.text)):
        return value
    return None


def _put_together(rows, senses, values, keep, formats):
    """{field: (a text with our fields in it, is there no doubt)} for the values of a sample that are other values of it, one behind the other: “7001/MP2300001” beside 7001 and MP2300001."""
    parts = {}
    for name, row in rows.items():
        source, value = str(row.get('source_field') or ''), values.get(name)
        if source and source[0] not in '=@' and name not in formats and not row.get('rule') and isinstance(value, (str, int)) and not isinstance(value, bool) and len(str(value)) >= 3 and str(value) != 'REDACTED':
            parts.setdefault(str(value), (source, name))
    found = {}
    for name, row in rows.items():
        whole = values.get(name)
        if name in keep or row.get('rule') or not isinstance(whole, str) or len(whole) < 6 or whole in ('REDACTED',) or re.match(r'(?i)https?:', whole) or senses.get(name) and senses[name].part in ('secret', 'date', 'phone'):
            continue
        used, left = [], whole
        for value, (source, other) in sorted(parts.items(), key=lambda one: -len(one[0])):
            if other != name and value != whole and re.search(rf'(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])', left):
                left = re.sub(rf'(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])', f'\0{len(used)}\0', left, count=1)
                used.append(source)
        rest = re.sub(r'\0\d+\0', '', left)
        if not used or '{' in rest or '}' in rest or len(used) == 1 and (len(rest) > 25 or not re.search(r'[A-Za-z]{2}\s|\s[A-Za-z]{2}', rest)) or len(rest) > 40:
            continue
        found[name] = '@text:' + re.sub(r'\0(\d+)\0', lambda m: '{' + used[int(m[1])] + '}', left), len(used) > 1 and not re.search(r'[A-Za-z0-9]', rest)
    return found


# A value that belongs to one thing only: a long number, a UUID, a hash, or an ID such as pm_card_202779025452569600.
_ONE_THING = re.compile(r'(?i)(?<!\d)\d{9,}(?!\d)|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-|^(?=.*\d)(?=.*[a-f])[0-9a-f]{16,}$|^[a-z]{2,8}_(?=\w*\d)[a-z0-9_]{10,}$')
OF_ONE = 'Its example, {}, belongs to one customer or one payment, so it cannot be the same for all'
WHICH = 'Which of these is ours, the document does not say'


def constants(rows, senses, values, ruled=()):
    """Looks at the values of the sample that would be sent with every payment, and asks about those that cannot be: changes rows in place."""
    for name, row in rows.items():
        value = values.get(name)
        if not row.get('fixed') or row.get('check') or name in ruled or value in ('', None) or isinstance(value, (bool, dict, list)):
            continue
        sense = senses.get(name)
        around = next((str(part) for part in reversed(path_of(name)) if not isinstance(part, int)), '')
        if (_ONE_THING.search(str(value)) or _in_list(name) and set(words(around)) & {'id', 'ids', 'code', 'codes', 'sku', 'skus'}) and not (sense and str(value) in sense.codes):
            row.update(check=True, reason=OF_ONE.format(str(value)[:40]))
        elif sense and len(sense.codes) > 1 and str(value) in sense.codes and sense.part not in ('switch', 'language', 'version', 'kind of account') and not re.search(r'(?i)\bdefault', sense.text):
            row.update(check=True, reason=f'{sense.quote()}. {WHICH}' if sense.told else WHICH)


# ------------------------------------------------------------------ an answer

FOLLOWS_SWITCH = 'The partner says it with true and false'
FOLLOWS = 'The text of the partner, also when it fails'
_STATE_WORDS = (('ACTIVE', {'live', 'alive', 'running', 'usable', 'regular', 'current', 'ok', 'hai', 'active', 'open', 'enabled', 'valid', 'normal', 'good', 'actif', 'activo', 'activa', 'ouvert', 'aberta', 'inforce'}), ('SUSPENDED', {'suspended', 'suspend', 'blocked', 'block', 'frozen', 'locked', 'lapsed', 'hold', 'stopped', 'disconnected', 'suspendu', 'suspensa', 'bloque', 'bloqueada', 'barred'}),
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


_CALLED = {'first name': {'first', 'given'}, 'last name': {'last', 'family', 'surname'}, 'customer name': {'customer', 'subscriber', 'account', 'holder', 'full'}, 'account': {'account', 'customer'}, 'amount due': {'due', 'outstanding', 'payable'}}
# The one who pays can be a business.
_FIRM = re.compile(r'(?i)(?:registered |trading |full )?name of (?:the |a )?(?:business|company|trader|shop|firm|organi[sz]ation|institution|enterprise|establishment|proprietor|occupant|occupier|resident|landlord|household)\b')
# A name in an answer that is none of the customer.
_NO_PERSON = {'biller', 'bank', 'product', 'place', 'seller', 'something else', 'country', 'operator', 'note'}


def _best(senses, part, names, least=.5, also=()):
    """The field that is this part, or '' when there is none, or when two are it as much. The plainer place wins: a total before the amount of one bill."""
    found = []
    for name in names:
        sense = senses.get(name)
        if not sense or part in ('customer name', 'first name', 'last name') and set(words(path_of(name)[-1])) & {'match', 'matched', 'matches', 'valid', 'verified', 'score', 'status'}:
            continue
        chance = dict((one, much) for one, much in sense.ranked).get(part, 0) if sense.part != part else sense.chance
        chance = max(chance, *(.9 * dict(sense.ranked).get(other, 0) for other in also)) if also else chance
        # A name alone has to say more than “name” or “number”: that can be the one of anything.
        if chance >= (least if sense.told else max(least, .7)) and (sense.told or not set(words(path_of(name)[-1])) <= {'name', 'number', 'id', 'code', 'value'}):
            found.append((_in_list(name), -round(chance * (1 if sense.text else .9), 1), name.count('.'), name))
    found.sort()
    if len(found) > 1 and found[0][:3] == found[1][:3]:
        # firstName beside middleName: the one that is called so.
        plain = [one for one in found if one[:3] == found[0][:3] and set(words(path_of(one[3])[-1])) & _CALLED.get(part, set())]
        return plain[0][3] if len(plain) == 1 else ''
    return found[0][3] if found else ''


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


# A reference that is ours, sent back: “the reference of your request”, “as sent by the merchant”.
_SENT_BACK = re.compile(r"(?i)\b(?:your|same|echo\w*|original|submitted|supplied|sent|passed|provided|received|given)\b|\b(?:from|in|of|as in) (?:the|your) request\b|\b(?:merchant|client|caller|partner|vendor|customer|biller|bank|third[- ]party|external|bill|invoice|order)(?:'s)?\b|\bvotre\b|\benvoy[ée]e?\b|\benviad[ao]\b")
_THEIRS = re.compile(r'(?i)\binternal\b|\b(?:generated|created|assigned|issued) by (?:the system|the server|us|our)\b|\bour (?:own )?(?:unique )?(?:id|reference|number)\b')


def _own_reference(senses, fresh, good, preset, brand=''):
    """(the field by which the partner knows a payment, is there no doubt). fresh: the fields that do not repeat our request."""
    ranked, left = [], []
    brand = {word for word in words(brand) if len(word) > 3} - {'bank', 'water', 'power', 'energy', 'insurance', 'school', 'payment', 'payments', 'service', 'services', 'national', 'mobile', 'money', 'switch', 'limited', 'company', 'finance'}
    for name in fresh:
        sense, value = senses.get(name), good.get(name)
        if not sense or isinstance(value, (bool, dict, list)):
            continue
        each, named = dict(sense.ranked), set(words(path_of(name)[-1]))
        # “Your reference” is ours, sent back. A transaction ID that we did not send is the partner's.
        if sense.told and sense.part == 'reference' and each.get('partner reference', 0) < .3 and _SENT_BACK.search(sense.text) and not _THEIRS.search(sense.text):
            continue
        much = each.get('partner reference', 0) + .8 * each.get('reference', 0)
        if (named & {'external', 'client', 'merchant', 'partner', 'vendor', 'order', 'customer', 'bill', 'invoice'} or named <= {'request', 'id', 'trace', 'correlation', 'x', 'number'} and named & {'request', 'trace', 'correlation'} or named & {'auth', 'authentication', 'verification', 'otp', 'redirect'} and not re.search(r'(?i)approv', sense.text)) and not (sense.told and sense.part == 'partner reference' and sense.chance >= READ):
            much *= .5  # Ours, or the one of the bill, sent back.
        elif sense.told and _THEIRS.search(sense.text):
            much = max(much, .8)
        elif much and named & {'transaction', 'receipt', 'confirmation', 'approval', 'journal'}:
            much += .1  # Of a payment reference and a transaction ID, the second is the one that the partner made.
        if named & brand and named & {'id', 'number', 'no', 'reference', 'ref', 'code', 'key', 'transaction'} | named & brand and named != brand:
            much = max(much, .85)  # juniperNo, of Juniper Remit: his own number.
        if much >= .3:
            ranked.append((_in_list(name), -round(much, 1), name.count('.') + (not sense.told), name, much))
        elif named & {'slip', 'pass', 'voucher', 'receipt', 'coupon', 'booking', 'confirmation'} and not re.search(r'\s', str(value or '').strip()) and re.search(r'\d', str(value or '')):
            left.append(name)
        elif named & {'id', 'number', 'code', 'reference', 'permit', 'ticket', 'licence', 'license', 'certificate', 'document', 'journal', 'folio', 'entry'} | (set(tokens(sense.text)[:3]) & {'id', 'number', 'reference'}) and sense.part not in ('result code', 'error code', 'account', 'amount', 'amount due', 'phone', 'date', 'other date', 'token', 'balance', 'count', 'fee', 'payment state', 'currency', 'country', 'biller', 'caller', 'identity') \
                and not re.search(r'\s', str(value or '').strip()):
            left.append(name)
    ranked.sort()
    if ranked:
        told = senses[ranked[0][3]].told
        alone = len(ranked) == 1 or ranked[0][:3] < ranked[1][:3] and (told or ranked[0][4] - ranked[1][4] >= .3 or ranked[0][0] < ranked[1][0])
        close = len(ranked) > 1 and not told and not senses[ranked[1][3]].told and ranked[0][0] == ranked[1][0] and ranked[0][4] - ranked[1][4] < .3  # reference and transid: one of them can be ours, sent back.
        return (ranked[0][3], ranked[0][4] >= READ and not close or len(ranked) == 1 and ranked[0][4] >= .5 or told and ranked[0][4] >= .6) if alone else ('', False)
    if good.get('38') and '39' in good:
        return '38', False  # The approval code of an ISO 8583 answer.
    if preset['id'] != 'ProcessTxn':
        return '', False
    # Nothing is called a reference, and one number is left: the number of the permit, the ticket or the document that was made.
    if len(left) == 1:
        return left[0], senses[left[0]].told and bool(set(tokens(senses[left[0]].text)) & {'id', 'number', 'reference', 'code'})
    # A word that nobody knows, with a value such as DK-551 that no other field has.
    left = left or [name for name in fresh if name in senses and (senses[name].chance < .5 or senses[name].part in ('something else', 'container')) and re.fullmatch(r'(?=.*\d)(?=.*[A-Za-z])[\w/.-]{2,40}', str(good.get(name) or ''))]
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
    unread = [theirs for theirs in sense.codes if theirs not in turn]
    if turn and 'ACTIVE' not in turn.values() and len(unread) == 1 and str(value) == unread[0]:
        turn[unread[0]] = 'ACTIVE'  # The one of the example, and all others are closed or blocked.
    plain = all(re.fullmatch(r'[A-Za-z][A-Za-z_ ]{2,}', theirs) for theirs in sense.codes)
    return None if plain or len(turn) < 2 else turn


_ONCE = re.compile(r'(?i)\bunique\b|\b(?:different|new|fresh|another|other) (?:value |number |text )?(?:for|with|in) (?:every|each)\b|\b(?:same|this) (?:value |number )?(?:never |not )?(?:twice|again)\b|\bfind (?:doubles|duplicates)\b|\b(?:different|new|another|other) (?:one )?(?:for|with|in) (?:every|each)\b|\bnever (?:repeated|the same|twice)\b|\bidempoten|\b(?:double|duplicate|twice)\b|\bnot (?:be )?re-?used\b|\bpar (?:paiement|transaction)\b.*\bunique')
_WHO = {'customer', 'client', 'subscriber', 'member', 'tenant', 'student', 'pupil', 'learner', 'holder', 'owner', 'account', 'payer', 'consumer', 'patient', 'farmer', 'saver', 'player', 'person', 'user', 'insured', 'borrower', 'taxpayer', 'beneficiary', 'who', 'full', 'abonne', 'eleve', 'aluno', 'cliente', 'titular', 'titulaire', 'locataire', 'assure', 'mteja'}
_OPEN = {'open', 'due', 'unpaid', 'owed', 'owing', 'outstanding', 'arrears', 'arrear', 'remaining', 'payable', 'impaye', 'impayes', 'divida'}


def answer(rows, good, bad, senses, ours, preset, known, status_rule, ruled=(), keep=(), brand=''):
    """What the document says about the fields of an answer, over what their names suggested. Changes rows in place.

    rows: {our field: mapping row}; good, bad: {partner field: value} of the two samples; senses: read() of both; ours: {our field: value}; known: a reply_outcome.Known;
    status_rule: the condition that sets our status; ruled: our fields that a condition sets; keep: the ones that people filled before.
    Gives ({our field: conversion}, {our field: (condition, why, is it certain)}, the fields that the partner's own text fills, whatever condition they had)."""
    formats, rules, spoken = {}, {}, set()
    status = (preset.get('status') or {}).get('field')
    part_of = {name: sense.part for name, sense in senses.items()}
    fresh = [name for name in good if name not in known.echoed]

    def give(name, source, check=False, form='', why=''):
        if source in senses and senses[source].other:
            check, why = True, why or f'{senses[source].quote()}. {senses[source].unclear}'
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
            _message(name, value, row, filled, source, good, bad, senses, status_rule, preset, rules, give, spoken)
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
            first, last = _best(senses, 'first name', good, .7), _best(senses, 'last name', good, .7)
            whole = _best(senses, part, good, READ)
            if first and last and not (filled and strong and sense.part == part) and (not whole or whole in (first, last)):
                give(name, '@text:{' + first + '} {' + last + '}', False, '', 'First and last name together')
            elif whole and whole != source and (not filled or not (sense and sense.part == part)):
                give(name, whole, senses[whole].chance < SURE)
            elif not filled and not whole and len(called := [one for one, shown in good.items() if set(words(path_of(one)[-1])) <= _WHO and words(path_of(one)[-1]) and isinstance(shown, str) and re.fullmatch(r"[A-ZÀ-Þ][\w'’.-]*(?: [A-ZÀ-Þ][\w'’.-]*)+", shown.strip()) and not _in_list(one)]) == 1:
                # "tenant": "Jane Doe": who it is, by his name.
                give(name, called[0], False, '', f'{path_of(called[0])[-1]} has the name of a person in the example')
            elif not filled and preset['id'] == 'LookupDetails' and len(firms := [one for one, said in senses.items() if one in good and said.told and _FIRM.match(said.text or '')]) == 1:
                # A demand note or a licence belongs to a business, and its name is the one that the person who pays wants to see.
                give(name, firms[0], True, '', f'{senses[firms[0]].quote()}. Is that who the bill is for?')
            elif filled and strong and sense.part in _NO_PERSON:
                row.update(source_field='', suggestions=[source], reason=f'{sense.quote()}. That is not the customer', confidence=0, check=True)
            continue
        if part == 'partner reference':
            filled = filled and source not in known.sensed  # The number of a phase is no reference.
            chosen, plain = _own_reference(senses, [one for one in fresh if one not in known.sensed], good, preset, brand)
            if chosen and chosen != source and not (filled and sense and sense.part == part and (strong or senses[chosen].part != part)):
                give(name, chosen, not plain)
            elif chosen and chosen == source and plain:
                row['check'] = False
            continue
        if part == 'amount due' and not filled and preset['id'] == 'LookupDetails':
            # feesOpen, unpaidPremium: what is owed, in two words.
            owed = [one for one, shown in good.items() if (parts_ := set(re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+', str(path_of(one)[-1])))) and {word.lower() for word in parts_} & _OPEN and len(parts_) > 1 and re.fullmatch(r'\d+(?:[.,]\d+)*', str(shown)) and not _in_list(one)
                    and not {word.lower() for word in parts_} & {'date', 'day', 'days', 'count', 'number', 'time', 'year', 'month'}]
            if len(owed) == 1:
                give(name, owed[0], not (senses.get(owed[0]) and senses[owed[0]].told), '', '' if senses.get(owed[0]) and senses[owed[0]].told else 'Its name says that it is still open')
                continue
        # A token, what is due: the one that the document or, failing that, its name says it is.
        chosen = _best(senses, part, good, .5 if part != 'amount due' else .4)
        if not chosen and not filled and part == 'token':
            # rechargeCode, activationPin: what the customer types into his meter or his decoder.
            typed = [one for one, shown in good.items() if isinstance(shown, str) and re.search(r'\d', shown) and re.search(r'(?i)(?:recharge|activation|vend|scratch|unlock|voucher|credit|units?|meter)_?(?:code|pin|token|key)', str(path_of(one)[-1])) and not _in_list(one)]
            if len(typed) == 1:
                give(name, typed[0], True, '', 'By its name it is what the customer types in')
                continue
        if not chosen and part == 'amount due' and preset['id'] == 'LookupDetails':
            # Of all amounts in the answer to a question about a customer, the only one is what he has to pay.
            amounts = [one for one, said in senses.items() if one in good and said.part in ('amount', 'total with fee') and said.chance >= .5 and not _in_list(one) and set(words(path_of(one)[-1])) & {'amount', 'due', 'bill', 'premium', 'payable', 'owed', 'outstanding', 'fees', 'fee', 'renewal', 'balance', 'debt', 'contribution', 'instalment', 'installment', 'subscription', 'arrears', 'dues', 'rent'}]
            chosen = amounts[0] if len(amounts) == 1 else ''
            if not amounts and not filled:
                amounts = [one for one, shown in good.items() if isinstance(shown, (int, float)) and not isinstance(shown, bool) and not _in_list(one) and not (one in senses and senses[one].told)
                           and set(words(path_of(one)[-1])) & {'fee', 'fees', 'contribution', 'premium', 'instalment', 'installment', 'subscription', 'arrears', 'dues', 'rent', 'due', 'payable', 'owed', 'amount'}]
                if len(amounts) == 1:
                    give(name, amounts[0], True, '', 'It is the only amount in the answer. Is it what the customer has to pay?')
                    source, filled, chosen = amounts[0], True, ''
            if not amounts and not filled:
                left = [one for one, said in senses.items() if one in good and said.part == 'balance' and said.chance >= .5 and not said.told and isinstance(good[one], (int, float, str)) and not isinstance(good[one], bool)]
                if len(left) == 1:
                    give(name, left[0], True, '', 'It is the only amount in the answer. Is it what the customer has to pay?')
                    source, filled, chosen = left[0], True, ''
        agrees = filled and sense and (sense.part == part or not strong)
        if chosen and chosen != source and not agrees:
            give(name, chosen, senses[chosen].chance < READ)
            source, filled = chosen, True
        if filled and part == 'amount due':
            text = senses[source].text if source in senses else ''
            if document_formats.in_cents(text, str(path_of(source)[-1])):
                formats[name] = 'times:0.01'
                row['reason'] = senses[source].quote() if text else 'It is in cents'
            elif re.search(r'(?i)\bthousands?[- ]separat|\bseparat\w+ (?:of|for) thousands|\bwith commas\b|\bs[ée]parateurs? de milliers', text) or conversions.GROUPED.fullmatch(str(good.get(source) or '')):
                formats[name] = 'plain'
    return formats, rules, spoken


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
    why = sense.quote() if sense.text else f'The good answer has {wins[0]} here, and the failed one has {bad.get(name)}'
    return {'target': status['field'], 'branches': [branch], 'else': status['failure']}, why


_IN_WORDS_ITS_NAME = {'addtlinf', 'message', 'description', 'reason', 'detail', 'details', 'msg', 'desc', 'errormessage', 'errordescription', 'statusmessage', 'responsemessage', 'statusdescription', 'narration', 'remark', 'explanation'}


def _says_why(senses, good, bad, decides=''):
    """The fields that say in words why it failed, the best first: those of the failed answer, and those that a good answer leaves empty."""
    leaf = lambda name: canonical(str(path_of(name)[-1]))
    spoken = any(leaf(name) in _IN_WORDS_ITS_NAME and len(str(shown).split()) > 1 for name, shown in bad.items())
    ranked = []
    for name in {**bad, **good}:
        sense, shown = senses.get(name), bad.get(name) if name in bad else ''
        if not sense or isinstance(shown, (bool, int, float)) or name not in bad and good.get(name) not in ('', None) or set(words(path_of(name)[-1])) & {'code', 'id', 'number', 'type'}:
            continue
        each = dict(sense.ranked)
        much = each.get('error text', 0) + each.get('result text', 0) * (1 if name in bad else 0)
        if name in bad and leaf(name) in _IN_WORDS_ITS_NAME and sense.part in ('error text', 'result text', 'note'):
            much = max(much, .9)
        elif name not in bad and set(words(path_of(name)[-1])) & {'explanation', 'reason', 'cause', 'why', 'problem'} and not sense.told:
            much = max(much, .6)  # Empty in a good answer, and that by its name.
        elif name in bad and leaf(name) == 'error' and isinstance(shown, str) and not re.fullmatch(r'[\d._-]+', shown or 'x'):
            much = max(much, .6)
        words_in_it = len(str(shown or '').split())
        if much < .4 and not (much >= .2 and words_in_it > 1):
            continue
        if spoken and leaf(name) in ('error', 'code', 'status', 'title', 'type'):
            much -= .4  # “Validation failed” is the kind of an error, and the message beside it says what is wrong.
        much += .4 if words_in_it > 1 else -.3 if words_in_it == 1 and re.fullmatch(r'[A-Z0-9_.-]+', str(shown)) else 0
        ranked.append((round(much - (.3 if _in_list(name) and name.rpartition('.')[0] != decides.rpartition('.')[0] else 0) - .1 * min(name.count('.'), 3), 2), name))
    ranked.sort(key=lambda one: (-one[0], one[1].count('.'), one[1]))
    first = [name for much, name in ranked if much >= .5 or name == ranked[0][1]][:2]
    theirs = next((name for much, name in ranked if name in bad and much >= .3), '')
    return first if not theirs or set(first) & set(bad) else [theirs, *first]  # A call that is refused has its own form.


def explained(rows):
    """{field: {value: what it means, in English}} for the values that descriptions list: as document_codes has them, and as field_sense reads them."""
    found = document_codes.explained(rows)
    for row in rows:
        if row.get('path') and len(found.get(row['path'], ())) < 2:
            more = field_sense.codes(row.get('description'), row.get('enum') or ())
            if len(more) > 1:
                found[row['path']] = {value: english(said) or value for value, said in more.items()}
    return found


def _with_status(name, value, first, status_rule, preset):
    """The rule of a field of ours that takes one of theirs where it is there, and otherwise goes with our status."""
    failure, going = matching.failure_of(value), reply_outcome.pending_word(preset['status'])
    worked = status_rule['branches'][0].get('then') == preset['status']['success']
    turn = lambda then: value if then == preset['status']['success'] else matching.pending_of(value) if going and then == going else failure
    return {'target': name, 'branches': [*first, *({**{k: b[k] for k in ('field', 'operator', 'value', 'also', 'any') if k in b}, 'then': turn(b.get('then'))} for b in status_rule['branches'])][:10], 'else': turn(status_rule['else']) if worked else value}


def error_code(good, bad, senses):
    """The code that only a failed answer has: {"error_code": "KIT_UNKNOWN"} says more than our 400. '' without one."""
    names = lambda one: canonical(''.join(str(part) for part in path_of(one)[-2:]))
    return next((one for one, shown in bad.items() if good.get(one) in ('', None) and shown not in ('', None) and not isinstance(shown, (bool, dict, list)) and not _in_list(one)
            and (names(one).endswith(('errorcode', 'errcode', 'faultcode', 'rsncd', 'rsnprtry')) or one in senses and senses[one].part == 'error code' and senses[one].chance >= READ)), '')


def _reason_or_done(status_rule, good, bad, senses):
    """The field that holds a word for success, and otherwise what went wrong. '' when there is none."""
    if status_rule['branches'][0].get('operator') not in ('eq', 'in') or status_rule['branches'][0].get('also') or status_rule['branches'][0].get('any'):
        return ''
    one = status_rule['branches'][0]['field']
    said, shown = str(senses[one].text or '') if one in senses else '', bad.get(one)
    told = re.search(r'(?i)\b(?:otherwise|else|or)\b[^.;]{0,30}\b(?:reason|cause|error|message|description|explanation|why|what went wrong)\b', said)
    return one if isinstance(good.get(one), str) and re.search('[A-Za-z]{2}', good[one]) and (told or isinstance(shown, str) and len(shown.split()) > 2 and len(good[one].split()) < 3) else ''


def _message(name, value, row, filled, source, good, bad, senses, status_rule, preset, rules, give, spoken):
    """Our message: the partner's text about what happened. Many partners send one only when it failed, or in another field then."""
    if filled and set(words(path_of(source)[-1])) & {'id', 'number', 'code', 'reference', 'date', 'time', 'type'} and not (source in senses and senses[source].part in ('result text', 'error text')):
        row.update(source_field='', confidence=0, check=True, reason='The partner sends no text about what happened')  # messageId is no message.
        source, filled = '', False
    beside = lambda one: {word for other in good if other != one and path_of(other)[:-1] == path_of(one)[:-1] for word in words(path_of(other)[-1])}
    about_it = [one for one, sense in senses.items() if not sense.told and set(words(path_of(one)[-1])) <= {'description', 'narration', 'detail', 'details', 'note', 'notes', 'remark', 'remarks', 'comment', 'comments'} and beside(one) & {'amount', 'currency', 'price'}]
    # “Acknowledged request type” is no text about what happened.
    about_it += [one for one, sense in senses.items() if sense.told and re.match(r'(?i)[^.,;(]*\b(?:type|date|time|id|identifier|number|version|kind)\s*(?:[.,;(]|$)', sense.text)]
    text = _best({one: sense for one, sense in senses.items() if one not in about_it}, 'result text', good, .5)
    decides = str(status_rule['branches'][0].get('field') or '') if status_rule else ''
    if not text and '.@' in decides and re.search(r'[A-Za-z]{2}', str(good.get(decides.rpartition('.@')[0]) or '')):
        text = decides.rpartition('.@')[0]  # <result code="A">Accepted and posted</result>
    # “Reason when it is N” stands in a good answer as well, only empty.
    reasons = _says_why(senses, good, bad, decides)
    if not text and not filled:
        # rspTx: “Extended”. Nothing else in the answer is a text about what happened.
        maybe = [one for one, sense in senses.items() if one in good and one not in about_it and sense.part == 'result text' and sense.chance >= .35 and isinstance(good[one], str) and re.search(r'[^\W\d]{3}', good[one]) and not _in_list(one)
                 and not (status_rule and any(b.get('field') == one for b in status_rule['branches']))]
        if not maybe and status_rule and status_rule['branches'][0].get('operator') not in ('ne', 'exists'):
            # {"code": 100, "explanation": "Thank you"}: words beside the field that decides, which is in no other way a field of its own.
            field = status_rule['branches'][0]['field']
            beside_it = [one for one, shown in good.items() if one != field and one.rpartition('.')[0] == field.rpartition('.')[0] and isinstance(shown, str) and re.search(r'[^\W\d]{3}', shown) and not re.search(r'\d', shown) and not _in_list(one) and one in senses
                         and one not in about_it and senses[one].part in ('something else', 'result text', 'error text', 'note', 'kind of transaction', 'container', 'account state', 'payment state', 'result code')
                         and not set(words(path_of(one)[-1])) & {'name', 'type', 'currency', 'country', 'id', 'channel', 'product', 'status', 'state'}]
            maybe = beside_it if len(beside_it) == 1 else []
        text = maybe[0] if len(maybe) == 1 else ''
    if text and not filled:
        source, filled = text, True
        give(name, text, senses[text].chance < READ)
        spoken.add(name)
    if filled and senses.get(source) and senses[source].part == 'error text' and good.get(source) in ('', None):
        reasons, filled = [source, *(one for one in reasons if one != source)][:2], False
    if not reasons and not filled:
        # "rm": "OK", and "rm": "Unknown customer" when it failed: whatever it is called, it says how it went.
        tells = [one for one, shown in good.items() if isinstance(shown, str) and shown.strip().casefold() in matching.SUCCESS_WORDS and isinstance(bad.get(one), str) and re.search(r'[a-zà-ÿ]{3}', bad[one]) and not _in_list(one)
                 and not (status_rule and any(b.get('field') == one for b in status_rule['branches'])) and not set(words(path_of(one)[-1])) & {'status', 'state', 'result', 'code'}]
        if len(tells) == 1:
            give(name, tells[0], False)
            spoken.add(name)
            return
    if not reasons and not filled and status_rule and (one := _reason_or_done(status_rule, good, bad, senses)):
        # “RECEIVED when it was booked, otherwise the reason”: what decides says why as well.
        rules[name] = (_with_status(name, value, [], status_rule, preset), FOLLOWS, True)
        rules[name][0]['branches'].append({'field': one, 'operator': 'exists', 'from': one})
        return
    if not reasons or filled and (reasons[0] == source or bad.get(source) not in ('', None)):
        return
    reasons = [one for one in reasons if not filled or one != source]
    # The partner says why in one place when the call was wrong, and in another when the payment failed.
    says = [{'field': one, 'operator': 'exists', 'from': one} for one in reasons]
    why = (senses[reasons[0]].quote() + f'. {FOLLOWS}') if senses[reasons[0]].text else FOLLOWS
    if filled and source in good:
        if bad:
            rules[name] = ({'target': name, 'branches': says, 'else': '', 'else_from': source}, why, True)
        return
    if not status_rule:
        rules[name] = ({'target': name, 'branches': says, 'else': value}, why, False)
        return
    rules[name] = (_with_status(name, value, says, status_rule, preset), why, True)
