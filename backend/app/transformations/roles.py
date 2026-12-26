"""What part a field plays in a payment: the amount, whose account it is for, our reference, the date, and so on.

Partners name their fields in endless ways, but a payment always has the same few parts. meterSerial, pupil_reg_no and
smartcard are all the account that is paid; uniqueNo, PspReceiptNumber and ref are all our reference. So a field can be
recognised from the thing it is about, and what is left can be worked out: when nothing else is the amount, the one
number that remains is.
"""
import functools
import re

from app.transformations import billing_terms
from app.transformations.languages import english
from app.transformations.meaning import is_time, kind_of, words
from app.transformations.structure import PAYS, local_name, party

IDS = {'number', 'id', 'reference', 'code', 'serial', 'key', 'value', 'data', 'field'}
# Things a customer is known by, the surest first: a control number stands for one payment to one customer, a bill number only sometimes.
THINGS = [{'control'}, {'meter', 'smartcard', 'decoder', 'policy', 'student', 'contract', 'loan', 'plate', 'registration', 'admission', 'property', 'house', 'plot', 'member', 'membership', 'taxpayer', 'tin', 'connection', 'installation', 'vehicle', 'licence', 'license', 'iuc', 'passport', 'booking', 'reservation', 'ticket'},
          {'account'}, {'subscriber', 'customer', 'consumer', 'tenant', 'user', 'patient', 'passenger', 'beneficiary', 'utility'}, {'card'}, {'bill', 'invoice', 'order'}]
THING = set().union(*THINGS)
# What a message or a payment is known by.
EVENT = {'transaction', 'request', 'message', 'trace', 'correlation', 'session', 'receipt', 'stan', 'unique', 'payment', 'confirmation', 'conversation', 'batch', 'rrn', 'uuid', 'guid', 'nonce', 'idempotency', 'operation', 'endtoend'}
# What moves money: the reference of a transfer or a payout is the one of the transaction.
MOVEMENT = {'transfer', 'payout', 'disbursement', 'collection', 'deposit', 'withdrawal', 'topup', 'recharge', 'sale', 'purchase', 'vend', 'remittance', 'contribution', 'donation'}
# What we are for the partner: the reference of a gateway or a wallet is ours.
SYSTEMS = {'gateway', 'aggregator', 'wallet', 'airtel', 'vendor', 'telco', 'mno', 'bank', 'switch', 'issuer', 'acquirer', 'sender', 'originator', 'initiator', 'source', 'channel', 'network', 'operator', 'institution'}
AROUND_EVENT = {'external', 'our', 'original', 'client', 'system', 'thirdparty', 'third', 'party', 'merchant', 'partner', 'operator', 'biller', 'psp'}
OTHER_AMOUNT = {'fee', 'tax', 'due', 'outstanding', 'balance', 'discount', 'minimum', 'maximum', 'min', 'max', 'before', 'after', 'previous', 'new', 'old', 'limit', 'penalty', 'opening', 'closing', 'available', 'credit', 'debit', 'commission', 'bonus', 'refund',
                'subsidy', 'arrear', 'unit', 'count', 'rate', 'month', 'word'}
# Never what is paid, not even as the only amount of a request.
NEVER_PAID = {'discount', 'fee', 'tax', 'vat', 'tip', 'commission', 'levy', 'penalty', 'surcharge', 'change', 'limit', 'maximum', 'minimum', 'rate', 'unit'}
SOFT_AMOUNT = {'premium', 'deposit', 'repayment', 'installment', 'instalment', 'principal', 'price', 'cost', 'total', 'fee', 'rent', 'contribution', 'topup', 'recharge', 'subscription', 'stake', 'fare', 'load', 'cash', 'tendered', 'tithe', 'offering', 'donation', 'pledge', 'levy', 'duty'}
# Dates that are about something else than this payment.
LATER = {'due', 'expiry', 'birth', 'start', 'end', 'begin', 'valid', 'last', 'next', 'previous', 'original', 'order', 'created', 'updated', 'issue', 'issued', 'statement', 'delivery', 'travel', 'departure', 'arrival', 'reading', 'installation', 'registration', 'contract', 'policy',
         'period', 'from', 'to', 'until', 'month', 'year', 'invoice', 'bill'}
NO_ID = {'type', 'plan', 'package', 'product', 'zone', 'area', 'region', 'city', 'district', 'status', 'email', 'address', 'description', 'note', 'language', 'service', 'category', 'version', 'mode', 'method', 'channel', 'country', 'currency', 'message', 'reason', 'name', 'term', 'year', 'month', 'class',
         'grade', 'level', 'period', 'station', 'outlet', 'store', 'shop', 'till', 'kiosk', 'counter', 'depot', 'site', 'location', 'route', 'seat', 'pump', 'room', 'block', 'floor', 'section', 'ward', 'county', 'province', 'state', 'village', 'agent', 'operator', 'terminal', 'branch', 'item', 'quantity', 'count', 'unit', 'seq', 'sequence', 'position', 'index', 'action', 'command', 'source', 'destination', 'partner', 'biller', 'merchant', 'company', 'network',
         'offer', 'trip', 'campaign', 'event', 'quote', 'token', 'session', 'otp', 'bouquet', 'bundle', 'national', 'passport', 'document', 'piece', 'gender', 'sex', 'relationship'}
# A number with one of these in its name counts or measures something, and it is no money.
COUNTS = set('''window timeout ttl page pages size offset count index sequence duration interval delay retry retries width height length weight latitude longitude lat lng lon percent percentage
days day months month years year hours minutes seconds quantity qty units per position priority step level version round decimals precision'''.split())
# Who calls the partner: us, with what it gave us for that.
LOGIN = {'auth', 'authentication', 'authorization', 'credential', 'login', 'security', 'access'}
CALLER = {'user', 'username', 'client', 'merchant', 'partner', 'application', 'app', 'agent', 'login', 'vendor', 'institution', 'company', 'service', 'name', 'id', 'key', 'code'}
OTHER_PHONE = {'agent', 'branch', 'support', 'office', 'emergency', 'kin', 'alternative', 'alternate', 'secondary', 'other', 'home', 'work', 'fax', 'company', 'operator'}
OWN = {'debit', 'settlement', 'float', 'our', 'collection', 'suspense', 'nostro'}
PARTS = {'our reference': 'reference', 'account': 'account', 'phone': 'phone', 'amount': 'amount', 'currency': 'currency', 'customer name': 'customer name', 'payment time': 'date', 'note': 'note', 'channel': 'channel', 'biller code': 'biller code'}


def _leaf(path):
    parts = [p for p in path if not isinstance(p, int)]
    return (set(words(local_name(str(parts[-1])))) if parts else set()), (set(words(local_name(str(parts[-2])))) if len(parts) > 1 else set())


@functools.lru_cache(maxsize=16384)
def by_name(path):
    """(part, is it certain) from the name alone. ('', False) when it says nothing."""
    mine, around = _leaf(path)
    if not mine:
        return '', False
    if around & LOGIN and mine & CALLER and not mine & {'customer', 'subscriber'} or mine & {'client', 'application', 'app', 'login', 'vendor'} and mine <= CALLER and mine != {'client', 'name'}:
        return 'caller', True
    if 'phone' in mine:
        return 'phone', party(path) != 'is paid' and not (mine | around) & OTHER_PHONE
    if 'contact' in mine and not mine & {'name', 'person', 'email', 'address', 'type', 'reference', 'id'} or 'contact' in around and mine == {'number'}:
        return 'phone', False
    if mine & {'wallet', 'airtel'} and mine & {'number', 'account', 'id'} and not mine & (EVENT | {'reference'}):
        # A wallet is known by the phone number of its owner, and airtel_money_id is what Airtel calls the payment.
        return ('reference', True) if {'airtel', 'id'} <= mine else ('phone', 'id' not in mine)
    if is_time(path) or 'birth' in mine:
        return ('date', not mine & {'created'}) if not mine & (LATER - {'created'}) else ('other date', True)
    if 'currency' in mine:
        return 'currency', True
    ids, thing, event = mine & IDS, mine & THING, mine & EVENT
    if mine & SYSTEMS and 'reference' in mine and not mine & {'account', 'type', 'name'}:
        return 'reference', True
    if mine & {'account', 'number'} and mine & OWN and not mine & EVENT:
        return 'own account', True
    if mine == {'message'}:
        return '', False  # A text for somebody to read. What a message is known by is its number.
    if event and (ids or mine <= EVENT | AROUND_EVENT | SYSTEMS) and not mine & {'account', 'amount', 'type'} and not (event <= {'payment', 'operation'} and ids <= {'code'}):
        return 'reference', True  # A payment code is a product, or a number that the customer was given.
    if 'reference' in mine and mine & MOVEMENT and not mine & {'customer', 'original', 'type', 'name'}:
        return 'reference', True
    if 'amount' in mine or mine <= {'total', 'value', 'sum'} and around & {'amount', 'payment', 'transaction', 'price'}:
        return ('amount', not (mine | around) & OTHER_AMOUNT or not mine & OTHER_AMOUNT and not around & {'fee', 'tax', 'discount', 'balance'})
    if mine & {'customer', 'subscriber'} and mine & {'login', 'username'}:
        return 'account', True
    if {'user', 'name'} <= mine:
        return ('account', True) if party(path) == 'pays' else ('user name', True)
    if mine & {'first', 'last', 'middle', 'surname'} and mine <= {'first', 'last', 'middle', 'surname', 'name', 'customer', 'client', 'subscriber', 'payer', 'account', 'holder', 'student'}:
        return 'part of a name', True
    if 'name' in mine and party(path) == 'is paid' and 'holder' not in mine and not mine & {'account', 'user', 'branch', 'product', 'service'}:
        return 'biller name', bool((mine | around) & {'biller', 'merchant', 'payee'})  # Who receives money may be a person, whom only the customer can name.
    if 'holder' in mine and ids and not mine & {'name', 'type'}:
        return 'account', True
    if mine & {'name', 'holder'}:
        return ('customer name', True) if party(path) == 'pays' or 'holder' in mine or mine & {'full', 'account'} else ('customer name', False) if mine == {'name'} and not party(path) and not around - {'data', 'detail', 'request', 'payment', 'body', 'param', 'transaction', 'info', 'payload'} else ('', False)
    if {'index', 'number'} <= mine:
        return 'account', False  # What an exam board calls a candidate.
    if 'slip' in mine and ids - {'code'}:
        return 'reference', False  # The slip of a deposit is ours, but an e-slip is a bill.
    if {'taxpayer', 'pin'} <= mine:
        return 'account', True
    if 'code' in mine and mine & {'bank', 'branch', 'routing', 'sort', 'swift', 'bic', 'issuer', 'institution'} and not mine & {'number', 'customer', 'subscriber'}:
        return '', False  # accountBankCode says at which bank.
    if mine & {'merchant', 'partner', 'biller'} and mine <= {'merchant', 'partner', 'biller', 'service', 'id', 'key', 'code'}:
        return 'biller code', False
    if thing and (ids - {'value'} or 'account' in mine or mine <= THING) and not mine & (NO_ID | {'balance', 'limit', 'total'}) and not {'utility', 'code'} <= mine:
        return 'account', True
    if mine <= IDS:
        # reference, id or number alone: what is around it says whose.
        if around & THING or party(path) == 'pays' and 'client' not in around:
            return 'account', True
        if around & EVENT:
            return 'reference', True
        return ('reference', False) if 'reference' in mine else ('', False)
    if mine & AROUND_EVENT and ids and not mine & NO_ID:
        return 'reference', bool(mine & {'external', 'our', 'reference'})
    if mine & SOFT_AMOUNT and not mine & (IDS - {'value'} | {'type', 'name', 'comment', 'note', 'reason', 'text', 'description', 'skip', 'override', 'flag', 'date', 'list', 'currency'}):
        return 'amount', False
    return '', False


def role(path, value=''):
    """(part, is it certain) of a field, from its name and from what its sample holds."""
    part, sure = by_name(tuple(path))
    if isinstance(value, bool):
        return '', False  # debtorAccountRelease: true is a switch, and no account.
    if part == 'account' and isinstance(value, int) and 0 <= value < 100 and re.search(r'[^s]s$', local_name(str(path[-1]))):
        return '', False  # "passengers": 2 is how many there are.
    if not sure and party(tuple(path)) == 'pays' and _leaf(tuple(path))[0] <= {'party', 'id', 'number', 'value', 'address'} and kind_of(value) == 'phone':
        return 'phone', True  # The one who pays is known by a phone number: payer.partyId.
    if part:
        return part, sure
    known = billing_terms.concept(path)
    if known and known[0] in PARTS:
        return PARTS[known[0]], True
    kind = kind_of(value, path)
    mine, _ = _leaf(path)
    if mine and mine <= {'value', 'paid', 'total', 'sum'} and kind in ('number', 'digits'):
        return 'amount', False
    if kind == 'date' and not mine & (LATER | {'birth'}):
        return 'date', bool(mine & {'paid', 'payment', 'sent', 'posted', 'processed', 'transaction', 'on', 'at', 'when', 'moment'})
    if kind == 'phone':
        return 'phone', False
    return '', False


def first_and_last(path, pool, beside=()):
    """The two fields that make up the name of the customer, when the other side has it in parts: (first, last), or None."""
    found, sure = by_name(tuple(path))
    if found != 'customer name' or not sure and (_leaf(tuple(path))[0] != {'name'} or any(part_of_name(one, beside) for one in beside)):
        return None
    parts = {name: _leaf(source)[0] for name, (source, _) in pool.items() if by_name(tuple(source))[0] == 'part of a name' and party(tuple(source)) != 'is paid'}
    first, last = [n for n, w in parts.items() if 'first' in w], [n for n, w in parts.items() if w & {'last', 'surname'}]
    if len(first) == 1 and not last:
        # In French the last name is just the name: nom beside prenom.
        last = [n for n, (source, _) in pool.items() if tuple(source[:-1]) == tuple(pool[first[0]][0][:-1]) and (_leaf(source)[0] == {'name'} or _leaf(source)[0] | {'first'} == parts[first[0]] | {'name'})]
    return (first[0], last[0]) if len(first) == len(last) == 1 and pool[first[0]][0][:-1] == pool[last[0]][0][:-1] else None


def part_of_name(path, beside=()):
    """first, last or '' for a field that holds a part of a person's name: surname, otherNames, prenom, and nom beside prenom.

    beside: the paths of the other fields of the same message."""
    def plain(one):
        mine = _leaf(tuple(one))[0]
        return 'last' if mine and mine <= {'last', 'family', 'name'} and mine & {'last', 'family'} else 'first' if mine and mine <= {'first', 'given', 'name'} and mine & {'first', 'given'} else ''
    found, mine = plain(path), _leaf(tuple(path))[0]
    if found or party(tuple(path)) == 'is paid':
        return found if party(tuple(path)) != 'is paid' else ''
    around = {plain(one) for one in beside if tuple(one[:-1]) == tuple(path[:-1])}
    if mine in ({'other', 'name'}, {'middle', 'name'}) and 'first' not in around and 'last' in around:
        return 'first'
    return 'last' if mine == {'name'} and 'first' in around and 'last' not in around else ''


def by_description(text):
    """(part, is it certain) from what a document says about a field: "Number printed on the meter" is the account, whatever the field is called."""
    text = re.sub(r'(?i)^\W*(?:the|a|an|your|our|this is|unique) +(?=\w+ )', lambda m: 'unique ' if 'unique' in m[0].lower() else '', english(str(text or '')).strip().lower())
    text = re.split(r'[.,;:(]| (?:that|which|who|whose|where|when|if|used|as|e\.g|for example)\b', text)[0].strip()
    if not text or re.match(r'(?:total )?number of \w+s\b|(?:type|kind|name of the (?:bank|partner|biller|product|package)|status|list|count|reason|description|version|format)\b', text):
        return '', False
    clause = re.match(r"([\w'-]+(?: [\w'-]+){0,4}?)(?=$| (?:of|for|on|in|at|to|from|by|with)\b)(?: (of|for|on|in|at|to|from|by|with) (?:(?:the|a|an|your|our|each|every) )?((?:[\w'-]+ ?){1,2}))?", text)
    if not clause:
        return '', False
    head, join, whose = clause[1].strip(), clause[2], (clause[3] or '').strip()
    if join and set(head.split()) <= {'unique', 'identifier', 'id', 'number', 'code', 'identification', 'key'} and (join == 'of' or join == 'for' and set(words(whose)) & (AROUND_EVENT | SYSTEMS | THING)):
        head = head.replace('unique', '').strip()  # A unique ID of the merchant is no reference of the payment: whose it is says what it is.
    for words_of_it in (f"{head} {join or ''} {whose}".strip(), head):
        part, sure = by_name((re.sub(r'\W+', '_', words_of_it),))
        if part and sure:
            return part, sure
    return '', False


def rank(path):
    """How surely a field that identifies the customer is the one that is paid for. Lower is surer."""
    mine, around = _leaf(tuple(path))
    return next((i for i, things in enumerate(THINGS) if (mine if mine - IDS else around) & things), len(THINGS))


SECRET_WORDS = {'password', 'pwd', 'passwd', 'pass', 'secret', 'pin', 'key', 'passcode', 'token'}


def calls(path, beside):
    """Is this who calls, because a password or a key stands beside it? beside: the names of those secrets."""
    mine, _ = _leaf(tuple(path))
    if not beside:
        return False
    # spPassword goes with spId, and payerPwd with payerID: the login of us at the partner.
    pairs = [found - SECRET_WORDS for secret in beside if (found := _leaf((secret,))[0]) & SECRET_WORDS]
    if any(whose and whose <= mine and mine - whose <= {'id', 'code', 'name', 'user', 'number'} and mine - whose and not whose & (PAYS - {'payer'}) for whose in pairs):
        return True
    return bool(mine & (CALLER - {'name', 'id', 'key', 'code'})) and mine <= CALLER


STRICT = {'account', 'reference', 'customer name', 'amount', 'currency', 'date', 'phone'}


def clash(target, source):
    """The number of a customer is never the number of a payment, and a name is no number. Only a phone number can stand for a customer."""
    (one, sure), (two, certain) = by_name(tuple(target)), by_name(tuple(source))
    if one == 'own account' and two == 'account':
        return True
    return sure and certain and one != two and {one, two} <= STRICT and {one, two} != {'account', 'phone'}


def could_be(part, path, value):
    """Could a field that says nothing about itself be this part, going by its sample?"""
    mine, _ = _leaf(path)
    kind = kind_of(value, path)
    if mine & NO_ID:
        return False
    if part == 'amount':
        if mine & COUNTS:
            return False
        return kind == 'number' and not isinstance(value, bool) or kind == 'digits' and 2 <= len(str(value).strip()) <= 8 and not mine & IDS
    if part == 'account':
        return kind in ('digits', 'id') or kind == 'text' and ' ' not in str(value).strip()
    if part == 'reference':
        # An "ID number" is the one of a person, and a serial number the one of a thing.
        return kind in ('digits', 'id') and bool(mine & (IDS - {'code', 'serial'})) and mine != {'id', 'number'}
    return False


NOBODY = 'Nothing in the request says which customer is paid for. Is it this one?'
ONLY = {'amount': 'Nothing else in the request can be the amount', 'account': 'Nothing else in the request can be the account', 'reference': 'Nothing else in the request can be our reference', 'date': 'The only date of the request', 'phone': 'The only phone number of the request'}


def _unsure(guesses, sources):
    """A payment that names no customer: what was taken for the code of the biller may be the customer instead."""
    return {name: NOBODY for name, guess in guesses.items() if guess[0] in sources and role(*sources[guess[0]])[0] == 'biller code'}


def complete(guesses, targets, sources, closed=()):
    """A payment has an amount, an account and a reference. When ours is still unused and one field of the partner can be it, it is that one.

    guesses: {target: (source, confidence, reason)} of the fields that were matched, changed in place. closed: targets that need no field of ours.
    Returns the targets that a person should look at although they were matched, with a reason."""
    ours = {}
    for name, (path, value) in sources.items():
        part, sure = role(path, value)
        if part in ONLY and sure:
            order = (billing_terms.concept(path) or ('', 99))[1]
            if part not in ours or order < ours[part][0]:
                ours[part] = (order, name)
    doubt = {}
    for part, (_, source) in ours.items():
        same = {name for name, (path, value) in sources.items() if role(path, value)[0] == part}
        holding = [name for name, guess in guesses.items() if guess[0] in same]
        if part == 'account' and len(holding) > 1:
            # Several things can stand for the customer. The surest one is the account, and the others may be something else.
            best = min(rank(targets[name][0]) for name in holding)
            doubt.update({name: 'Another field is the account already' for name in holding if rank(targets[name][0]) > best})
        if holding:
            continue
        levels = {}
        for name, guess in guesses.items():
            path, value = targets[name]
            if guess[0] or name in closed or part == 'amount' and _leaf(tuple(path))[0] & NEVER_PAID:
                continue
            found, sure = role(path, value)
            if found == part:
                levels.setdefault(0 if sure else 1, []).append(name)
            elif not found and could_be(part, path, value):
                levels.setdefault(2, []).append(name)
        if not levels:
            continue
        level = min(levels)
        names = levels[level]
        if len(names) > 1 and part == 'account':
            # A number is likelier than a code, and a code that has digits likelier than a word.
            order = lambda name: (rank(targets[name][0]), not _leaf(targets[name][0])[0] & {'number', 'id', 'reference', 'serial'}, not any(c.isdigit() for c in str(targets[name][1])))
            best = min(map(order, names))
            names = [name for name in names if order(name) == best]
        if len(names) == 1:
            if part == 'account' and level == 2:
                doubt.update(_unsure(guesses, sources))
            guesses[names[0]] = (source, .86 if level == 0 or level == 1 and part == 'amount' else .8, ONLY[part])
    if any(role(*targets[name])[0] == 'amount' for name in guesses) and not any(guess[0] in sources and role(*sources[guess[0]])[0] == 'account' for guess in guesses.values()):
        doubt.update(_unsure(guesses, sources))
    return doubt
