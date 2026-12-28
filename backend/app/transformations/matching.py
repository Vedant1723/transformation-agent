"""Which input field fills an output field, from what both samples show besides equal names.

The words of a name in several languages, the kind of value, a value that both samples share, and for a reply what tells success from failure.
What stays open gets the likeliest fields to pick from, or a reason why it needs none.
"""
import re

from app.transformations import billing_terms, roles
from app.transformations.meaning import KNOWN, SUCCESS_CODES, SUCCESS_WORDS, comparable, fits, is_time, kind_of, same_value, words
from app.transformations.structure import choose, opposite, party

MODEL_REASON = 'Matched by the model from approved mappings and live templates'
SAME_VALUE = 'The same value is in both samples'
SAME_WORDS = 'The same words in the name'
ALIKE = 'The name is about the same thing'
FIXED = 'The same for every payment, so it is kept as in the sample'
NOTHING = 'No unambiguous field match'
SEVERAL = 'Several fields could be it. This one has the plainest name'
SECRET = 'A secret, which should not stand in a template'
SENT_AT = 'The time it is sent, because the input has no date'
OUTCOME = 'Depends on the result code of the partner'
ROLE = {'amount': 'It is the amount that is paid', 'currency': 'It is the currency of the payment', 'account': 'It says which customer is paid for', 'reference': 'It identifies the payment', 'date': 'It is the time of the payment', 'phone': 'It is the phone number of the customer', 'customer name': 'It is the name of the customer', 'biller name': 'It is the name of the biller'}
EMPTY = 'Empty in the sample of the partner too'
UNREAD = 'The partner writes this date in a way that is not known here. Choose how'
TEXT = 'The text of the partner about what happened'
TRACE = 'A number of six digits for every message, from the time of day'
NEW_ID = 'A new number for every request, because our request has no reference'
NOT_SENT = 'The partner sends nothing like it, so it stays empty'
NO_OUTCOME = 'Always this value, because the reply has no result code'

SECRETS = re.compile(r'(?i)pass(?:word|wd|code|phrase)|pwd|secret|api_?-?key|access_?-?key|private_?-?key|auth(?:orization)?_?-?(?:key|token)|access_?-?token|signature|^sign$|^hash$|checksum|hmac|^pin$')
# Fields that say how a message is built or who sends it, not what is paid.
STATIC = {'version', 'type', 'language', 'command', 'action', 'operation', 'method', 'function', 'username', 'user', 'login', 'vendor', 'agent', 'terminal', 'protocol', 'format', 'encoding', 'schema',
          'environment', 'mode', 'application', 'app', 'system', 'interface', 'module', 'country', 'service', 'partner', 'biller', 'merchant', 'branch', 'company', 'client', 'source', 'key', 'operator', 'network', 'telco', 'mno', 'gateway', 'aggregator', 'institution', 'bank', 'wallet', 'psp', 'destination', 'vendor', 'ip', 'callback', 'url', 'uri', 'webhook', 'notify', 'device', 'imei', 'teller', 'jsonrpc', 'reversal', 'offline'}
MOVES = {'date', 'time', 'amount', 'total', 'balance', 'reference', 'phone', 'number', 'name', 'account', 'due', 'fee', 'tax', 'price', 'quantity', 'receipt', 'message', 'description', 'reason', 'note', 'status', 'email', 'address'}
# Fields of an ISO 8583 message that say how it is built: message type, processing code, entry mode, terminal and currency number.
ISO_FIXED = {'0', '3', '18', '22', '24', '25', '32', '41', '42', '43', '49', '60', '61', '70'}


def leaf(path):
    return next((p for p in reversed(path) if not isinstance(p, int)), '')


def meaningful(path):
    """Does the name say anything? f1, field7 and x do not."""
    return any(w in KNOWN or len(w) > 3 for w in words(leaf(path)) if w not in ('field', 'param', 'parameter', 'value', 'data', 'attribute', 'attr', 'element', 'item'))


def _distinctive(value):
    """Would two samples hardly share this by chance? MOBILE, PUSH and KES are codes that many fields can hold."""
    if re.fullmatch(r'[^\W\d]+(?:[_\-][^\W\d]+)*', str(value).strip()):
        return False
    text = re.sub(r'\D', '', str(value)) if re.fullmatch(r'[\d.,+\-\s]+', str(value)) else str(value)
    return len(text.rstrip('0')) >= 3 or len(text) >= 6


class Samples:
    """What the input sample holds, looked up once: the kind of each value, and which fields share a value with an output."""

    def __init__(self, sources):
        self.kinds, self.holding = {}, {}
        for name, (path, value) in sources.items():
            self.kinds[name] = kind_of(value, path)
            for key in comparable(value):
                self.holding.setdefault(key, []).append(name)

    def same(self, path, value, pool):
        """(fields of the pool that hold this output's value, is that telling)."""
        near = dict.fromkeys(name for key in comparable(value) for name in self.holding.get(key, ()) if name in pool)
        found = [name for name in near if same_value(value, pool[name][1], path, pool[name][0])]
        return found, bool(found) and _distinctive(value)

    def fitting(self, path, value, pool):
        """The pool without fields that hold another kind of value, such as a name for a date."""
        wanted = kind_of(value, path)
        return {name: pair for name, pair in pool.items() if fits(wanted, self.kinds.get(name, ''))} if wanted else pool


def _bag(path, parents=0):
    parts = [p for p in path if not isinstance(p, int)]
    return frozenset(w for p in parts[-1 - parents:] for w in words(p))


# Words that do not change which field is meant.
LOOSE = {'number', 'id', 'reference', 'value', 'data', 'info', 'detail', 'details', 'field', 'text', 'code'}


def by_words(path, pool):
    """The one field whose name has the same words, in any language and order, or None."""
    wanted = {_bag(path), _bag(path, 1)}
    if not next(iter(wanted)) or _bag(path) <= LOOSE and len([p for p in path if not isinstance(p, int)]) > 1:
        wanted.discard(_bag(path))
    for level in (lambda source: _bag(source) in wanted, lambda source: _bag(source, 1) in wanted):
        found = [name for name, (source, _) in pool.items() if level(source)]
        if len(found) == 1 or found and len({str(pool[name][1]) for name in found}) == 1 and pool[found[0]][1] not in ('', None):
            return found[0]  # The country of the payer and of the payment hold the same: either will do.
        if found:
            return None
    return None


# Words that say whose or which one it is only loosely. What is left after them is what a field is about.
AROUND = {'transaction', 'payment', 'request', 'operation', 'customer', 'client', 'payer', 'subscriber', 'number', 'id', 'value', 'data', 'info', 'detail', 'field', 'text', 'paid', 'external', 'current', 'original', 'body', 'header', 'payload', 'message'}
# With one of these, it is another thing: a fee is not the amount, and a due date is not the date of the payment.
APART = {'fee', 'tax', 'due', 'outstanding', 'balance', 'expiry', 'first', 'last', 'birth', 'start', 'end', 'partner', 'biller', 'merchant', 'beneficiary', 'receiver', 'discount', 'minimum', 'maximum', 'min', 'max', 'before', 'after',
         'previous', 'next', 'old', 'new', 'error', 'code', 'type', 'status', 'token', 'agent', 'operator', 'branch', 'unit', 'price', 'quantity', 'name', 'address', 'email', 'country', 'created', 'updated', 'item', 'line', 'card', 'policy',
         'reference', 'description', 'reason', 'note', 'limit', 'count', 'rate', 'ip', 'usd', 'local', 'bill', 'penalty', 'deposit', 'opening', 'closing', 'available', 'credit', 'debit'}


# These alone do not say what a field is about: a user name is no customer name.
WEAK = {'name', 'code', 'type', 'status', 'reference', 'description', 'date', 'address', 'mode', 'result', 'response', 'error'}


def about(path):
    """What a field is about: TXNREFNO and txn.ref are a reference, PayerPhoneNumber is a phone."""
    found = _bag(path)
    found = found if found - AROUND else _bag(path, 1)
    core = {'date' if w == 'time' else w for w in found - AROUND}
    core -= {'code', 'type'} if core & {'currency', 'country', 'language', 'channel'} else set()  # currencyCode is the currency.
    return frozenset(core or ({'reference'} if found & {'id', 'number'} and found & {'transaction', 'payment', 'request', 'external', 'message'} else ()))


def whose(source):
    """How likely a field of a reply is the partner's own reference: 0 most likely, None never."""
    found = set(words(leaf(source)))
    if 'checkout' in found and found & roles.IDS:
        return 3  # What a push to a phone is asked about later.
    if found & {'request', 'external', 'client', 'original', 'our', 'session', 'message', 'correlation', 'customer', 'account', 'vendor', 'merchant', 'wallet', 'airtel', 'gateway', 'aggregator'} or roles.by_name(tuple(source))[0] not in ('reference', ''):
        return None
    if found & {'receipt', 'confirmation', 'partner', 'biller'} and found & (roles.IDS | {'receipt', 'confirmation'}):
        return 0
    if 'reference' in found and not found & {'type', 'date'}:
        return 1
    if roles.by_name(tuple(source)) == ('reference', True):
        return 2
    return 4 if found == {'id'} and len(source) <= 3 and not _bag(source, 1) & {'customer', 'account', 'user', 'bill', 'invoice', 'product', 'item', 'order', 'plan', 'merchant', 'organization', 'metadata', 'action'} else None


def _says(source):
    """How likely a field of a reply is the text that tells what happened: 0 most likely, None never."""
    found, around = set(words(leaf(source))), _bag(source, 1)
    if not found & {'message', 'description', 'reason', 'text', 'detail', 'note'} or found & {'code', 'type', 'name', 'date', 'id', 'number', 'reference', 'bill', 'product', 'item', 'service', 'package', 'plan', 'account', 'customer', 'amount'} or around & {'item', 'line', 'product', 'package'}:
        return None
    return 3 if 'error' in found else 0 if found & {'status', 'result', 'response', 'return'} and not found & {'reason'} else 1 if found & {'message', 'description', 'text'} else 2


def of_the_payment(source, others):
    """"description" beside an amount says what the payment is for. Beside a result code it says what happened. others: the paths of all fields."""
    if set(words(leaf(source))) != {'description'}:
        return False
    beside = [set(words(leaf(path))) for path in others if path[:-1] == tuple(source)[:-1] and path != tuple(source)]
    return any(found & {'amount', 'price', 'total'} for found in beside) and not any('code' in found and found & {'response', 'result', 'status', 'return', 'error'} or found == {'code'} for found in beside)


def by_subject(path, value, pool):
    """(field, is it certain) that is about the same, although the names have different words around it. None when there are several."""
    mine = about(path)
    if not mine or mine <= {'code', 'type', 'mode', 'status', 'result', 'response', 'error'}:
        return None  # A code alone does not say a code of what.
    subjects = {name: about(source) for name, (source, _) in pool.items()}
    # The account of the biller is hardly the one of the customer.
    sure = lambda name: party(tuple(path)) in ('', 'pays', party(tuple(pool[name][0])))
    same = [name for name, theirs in subjects.items() if theirs == mine]
    if len(same) == 1:
        return same[0], sure(same[0])
    if same:
        # txn.ref and txn.externalId are both a reference. The one that is called more alike is meant, when it stands out.
        ranked = sorted(((likeness(path, value, *pool[name]), name) for name in same), reverse=True)
        alike = len({str(pool[name][1]) for name in same}) == 1 and pool[same[0]][1] not in ('', None)
        return (ranked[0][1], sure(ranked[0][1])) if alike or ranked[0][0] - ranked[1][0] >= .1 else None
    near = [name for name, theirs in subjects.items() if theirs and (theirs < mine or mine < theirs) and not (theirs ^ mine) & APART and not (theirs & mine) <= WEAK
            or theirs == {'due'} and mine == {'amount', 'due'} or mine == {'due'} and theirs == {'amount', 'due'}]
    # The one token of a reply is the token, whatever stands before it, unless it is one for signing in.
    token = len(near) == 1 and 'token' in mine & subjects[near[0]] and not (mine | subjects[near[0]]) & {'access', 'auth', 'session', 'security', 'refresh', 'bearer', 'api'} and sum('token' in words(leaf(source)) for source, _ in pool.values()) == 1
    return (near[0], token) if len(near) == 1 else None


def find(path, value, pool, samples, model=None, direction='RESPONSE'):
    """(source, confidence, reason) for an output nobody decided yet, from the strongest evidence to the weakest."""
    pool = {name: pair for name, pair in pool.items() if not opposite(path, pair[0]) and not roles.clash(path, pair[0])}
    if direction == 'RESPONSE' and (billing_terms.concept(path) or ('',))[0] == 'partner reference':
        pool = {name: pair for name, pair in pool.items() if not speaks_of_outcome(pair[0])}  # TrxStsCode is about the transaction too, but it does not name it.
    if direction == 'RESPONSE' and (billing_terms.concept(path) or ('',))[0] == 'result text':
        every = [source for source, _ in pool.values()]
        pool = {name: pair for name, pair in pool.items() if not of_the_payment(pair[0], every)}
    if direction == 'RESPONSE' and is_result_code(path):
        pool = {name: pair for name, pair in pool.items() if 'code' not in words(leaf(pair[0])) or speaks_of_outcome(pair[0])}
    if SECRETS.search(str(leaf(path))):
        # A secret is never guessed. It can only come from a field with its own name, or from the settings.
        pool = {name: pair for name, pair in pool.items() if name.startswith(('headers.', 'addProps.')) or str(leaf(pair[0])).lower() == str(leaf(path)).lower()}
    if direction == 'REQUEST' and roles.by_name(tuple(path)) == ('customer name', False):
        pool = {name: pair for name, pair in pool.items() if party(tuple(pair[0])) != 'is paid'}  # A name alone: partners ask who pays. Their own name they know.
    if direction == 'REQUEST' and roles.by_name(tuple(path)) == ('caller', True):
        # Who calls is the same every time, unless live templates fill exactly this name from a field.
        guess = model.best(path, {name: source for name, (source, _) in pool.items()}) if model and pool else None
        if guess and model.seen(path, pool[guess[0]][0]):
            return guess[0], min(round(guess[1], 2), .93), MODEL_REASON
        pool = {name: pair for name, pair in pool.items() if str(leaf(pair[0])).lower() == str(leaf(path)).lower()}
    if path == ('49',) and re.fullmatch(r'\d{3}', str(value)):
        return '', 0, NOTHING  # 646 is a currency, but not one that a code such as RWF turns into.
    chosen, confidence, reason = choose(path, pool)
    if confidence == 1 or not pool:
        return chosen, confidence, reason
    fitting = samples.fitting(path, value, pool)
    shared, telling = samples.same(path, value, fitting)
    if len(shared) > 1:
        fitting = {name: fitting[name] for name in shared}  # They hold the same value, so the names decide.
    names = {name: source for name, (source, _) in fitting.items()}
    # Identical names stand; everything weaker defers to equal values and then to what people approved.
    guess = model.best(path, names) if model and names else None
    if set(words(leaf(path))) & {'type', 'mode', 'method', 'category', 'class'} and value not in ('', None):
        # Every system has its own codes for these. Ours would mean nothing to the partner, unless both samples show the same.
        names = {name: source for name, source in names.items() if str(pool[name][1]).strip().casefold() in ('', 'none', str(value).strip().casefold())}
        fitting = {name: fitting[name] for name in names}
    agree = by_words(path, fitting)
    supported = (agree, guess and guess[0])
    if len(shared) == 1 and (telling or shared[0] in supported):
        return shared[0], .97 if shared[0] in supported else .93, SAME_VALUE
    part, sure = roles.role(path, value)
    if guess:
        # What was learned and what the name is about agree: nobody has to look at it.
        agreed = sure and roles.role(names[guess[0]], fitting[guess[0]][1])[0] == part
        return guess[0], max(min(round(guess[1], 2), .93), .9 if agreed else 0), MODEL_REASON
    if agree:
        return agree, .93, SAME_WORDS
    chosen, confidence, reason = choose(path, fitting)
    if chosen and confidence >= .94:
        return chosen, confidence, reason
    term = billing_terms.suggest(path, names, direction)
    if term:
        return term, .85, billing_terms.REASON
    if sure and (direction == 'REQUEST' and part in ROLE or direction == 'RESPONSE' and part in ('customer name', 'account')):
        same = sorted((roles.rank(source) if direction == 'RESPONSE' and part == 'account' else 0, (billing_terms.concept(source) or ('', 99))[1], name) for name, source in names.items() if roles.role(source, fitting[name][1]) == (part, True))
        if same and (direction == 'REQUEST' or len(same) == 1 or same[0][0] < same[1][0]):
            return same[0][2], .86, ROLE[part]
    if direction == 'RESPONSE' and (billing_terms.concept(path) or ('',))[0] == 'partner reference':
        # A reply often repeats our own reference. What is called receipt or reference is more likely the partner's than a transaction ID.
        levels = {}
        for name, source in names.items():
            if (level := whose(source)) is not None:
                levels.setdefault(level, []).append(name)
        best = levels.get(min(levels), []) if levels else []
        if len(best) > 1:
            # transactionId beside processorTransactionId: the plainer name, and the one that is nearer to the top.
            plain = lambda name: (len(words(leaf(names[name]))), len(names[name]))
            first, second = sorted(best, key=plain)[:2]
            if plain(first) < plain(second):
                return first, .75, SEVERAL
        if len(best) == 1:
            # Another number that says nothing about itself could be it as well.
            open_ones = [name for name, source in names.items() if name != best[0] and (found := set(words(leaf(source)))) & {'id', 'reference'} and (found & {'wallet', 'airtel', 'gateway'} or roles.by_name(tuple(source))[0] == '')]
            return best[0], .85 if len(levels) == 1 and not open_ones and min(levels) < 3 else .8, ALIKE
    if direction == 'RESPONSE' and (billing_terms.concept(path) or ('',))[0] == 'result text':
        levels = {}
        for name, source in names.items():
            if (level := _says(source)) is not None:
                levels.setdefault(level, []).append(name)
        best = levels.get(min(levels), []) if levels else []
        if len(best) == 1:
            return best[0], .75 if min(levels) == 3 else .86, TEXT
    alike = by_subject(path, value, fitting)
    if alike:
        return alike[0], .85 if alike[1] else .75, ALIKE
    if chosen and not (_bag(path) ^ _bag(names[chosen])) & APART:
        return chosen, confidence, reason  # Spelled nearly the same: customerNumbr, but not customerName.
    if len(shared) == 1 and not meaningful(path):
        return shared[0], .75, SAME_VALUE
    return '', 0, NOTHING


def likeness(path, value, source, other):
    """0 to 1: how well a field would do, for putting the likeliest first when a person has to choose."""
    if opposite(path, source) or not fits(kind_of(value, path), kind_of(other, source)):
        return 0
    mine, theirs, around, about = _bag(path), _bag(source), _bag(path, 1), _bag(source, 1)
    # A shared code or number says little: a bouquet code is not the country code.
    much = lambda found: sum(.25 if word in LOOSE or word in WEAK else 1 for word in found)
    score = .6 * much(mine & theirs) / max(much(mine | theirs), 1) + .25 * much(around & about) / max(much(around | about), 1)
    one, two = billing_terms.concept(path), billing_terms.concept(source)
    if one and two and one[0] == two[0]:
        score += .5
    if same_value(value, other, path, source):
        score += .6
    kind = kind_of(value, path)
    if kind in ('date', 'phone', 'currency', 'email') and kind == kind_of(other, source):
        score += .35
    return min(score, 1)


def suggestions(path, value, pool, most=3):
    """The likeliest fields for an output that stays open, best first."""
    ranked = sorted(((likeness(path, value, source, other), name) for name, (source, other) in pool.items()), key=lambda item: (-item[0], item[1]))
    likely = []
    if (billing_terms.concept(path) or ('',))[0] == 'partner reference':
        levels = {name: whose(source) for name, (source, _) in pool.items()}
        likely = sorted((name for name, level in levels.items() if level is not None), key=lambda name: (levels[name], name))
    return list(dict.fromkeys(likely + [name for score, name in ranked[:most] if score >= .2]))[:most]


def without_source(path, value, direction):
    """(what to write, reason, is it certain) for an output that no input fills. (None, '', False) when a person has to decide."""
    name, found = str(leaf(path)), set(words(leaf(path)))
    if value in ('', None) and found and found <= {'header', 'body', 'security', 'envelope'}:
        return '=', FIXED, True  # An empty part of the envelope.
    if len(path) == 1 and name in ISO_FIXED:
        return '=', FIXED, True
    if SECRETS.search(name):
        return None, SECRET, False
    if direction == 'REQUEST' and path == ('11',) and re.fullmatch(r'\d{6}', str(value)):
        return '@new', TRACE, False
    part, sure = roles.role(path, value)
    if direction == 'REQUEST' and part == 'date' and kind_of(value, path) == 'date' and (sure or is_time(path)):
        return '@now', SENT_AT, sure
    if direction == 'REQUEST' and part == 'reference' and sure:
        return '@new', NEW_ID, False
    if direction == 'RESPONSE' and value in ('', None):
        return '=', NOT_SENT, True
    if value in ('', None) or not kind_of(value, path) and not isinstance(value, (int, float, bool)):
        return None, '', False
    if direction == 'REQUEST' and (part == 'caller' or 'airtel' in str(value).casefold() or speaks_of_outcome(path) and str(value).strip().casefold() in SUCCESS_WORDS):
        return '=', FIXED, True  # Who calls, and that the payment worked: only then it is sent.
    if direction == 'REQUEST' and (part in ('account', 'amount', 'phone', 'customer name', 'own account') or party(tuple(path)) == 'pays' and not {'party', 'id', 'type'} <= found):
        return None, '', False
    if direction == 'REQUEST' and (kind_of(value, path) == 'boolean' or 'ip' in found or {'party', 'id', 'type'} <= found):
        return '=', FIXED, True  # A switch of the partner, such as isReversal.
    if found & STATIC and not found & (MOVES - {'number', 'name'}) or found <= {'code', 'id', 'name'} and _bag(path, 1) & STATIC:
        return '=', FIXED, True
    return None, '', False


# ------------------------------------------------------------------ what tells success from failure

FAILURES = {'success': 'failed', 'successful': 'failed', 'succeeded': 'failed', 'ok': 'failed', 'approved': 'declined', 'completed': 'failed', 'complete': 'failed', 'paid': 'failed', 'accepted': 'rejected',
            'processed': 'failed', 'done': 'failed', 'succes': 'echec', 'sucesso': 'falha', 'ts': 'tf', 'true': 'false', 'y': 'n', 'yes': 'no', 's': 'f', '200': '400', '201': '400', '0': '1', '1': '0'}
INDICATORS = ('responsecode', 'resultcode', 'statuscode', 'respcode', 'returncode', 'transactionstatus', 'txnstatus', 'paymentstatus', 'status', 'success', 'result', 'code', 'errorcode', 'state', 'responsestatus')


def _good(value, path=()):
    """Does this value say that it worked? 1 does only in a field called success."""
    text = str(value).strip().casefold()
    return text in SUCCESS_CODES or text in ('1', 'y', 'yes') and 'success' in words(leaf(path))


def is_result_code(path):
    """Is this the code that says how it went, and not the code of a product, a biller or a country?"""
    return set(words(leaf(path))) == {'code'} and not _bag(path, 1) - {'code', 'response', 'result', 'status', 'header', 'body', 'data', 'return', 'error', 'transaction', 'payment'}


def speaks_of_outcome(path):
    if tuple(path) == ('39',):
        return True  # The response code of an ISO 8583 message.
    found = set(words(leaf(path)))
    if found & {'more', 'next', 'previous', 'size', 'count', 'total', 'page', 'set', 'per', 'limit'}:
        return False  # moreResults and resultSetSize are about a list.
    return bool(found & {'status', 'success', 'result'}) or 'code' in found and (len(found) == 1 or bool(found & {'response', 'return', 'error', 'result'}))


def failure_of(value):
    """The value for a failed payment that goes with this one for success."""
    if isinstance(value, bool):
        return not value
    text = str(value).strip()
    if re.fullmatch('0+', text) and len(text) > 1:
        other = '9' * len(text)
    else:
        other = FAILURES.get(text.casefold(), 'failed')
    other = other.upper() if text.isupper() else other.capitalize() if text[:1].isupper() else other
    return int(other) if isinstance(value, int) and other.isdigit() else other


def pending_of(value):
    """The value for a payment that is still going on, beside this one for success. Where nobody can say what it is, the one for a failed payment."""
    text = str(value).strip()
    if isinstance(value, bool) or text != '200' and text.casefold() not in SUCCESS_WORDS or not re.search('[A-Za-z]', text) and text != '200':
        return failure_of(value)
    other = '202' if text == '200' else 'pending'
    other = other.upper() if text.isupper() else other.capitalize() if text[:1].isupper() else other
    return int(other) if isinstance(value, int) else other


def indicator(sources, known=()):
    """The field of a reply that tells whether it worked: (name, value), or None. `known`: names that live templates ask for it."""
    found = []
    # A partner that answers with [{"code": "00"}] or {"result": [{…}]}: everything stands in one item, so it is not one of several.
    every = [path for name, (path, _) in sources.items() if not name.startswith('@') and path]
    wrapper = max((path[:at + 1] for path in every[:1] for at, part in enumerate(path) if part == 0 and isinstance(part, int) and all(other[:at + 1] == path[:at + 1] for other in every)), key=len, default=())
    listed = lambda path: any(isinstance(p, int) for p in path[len(wrapper):])
    codes = [(name, value) for name, (path, value) in sources.items() if value not in ('', None) and not listed(path) and 'code' in words(leaf(path)) and speaks_of_outcome(path)]
    texts = [value for path, value in sources.values() if set(words(leaf(path))) & {'message', 'description', 'text', 'reason'} and str(value).strip().casefold() in SUCCESS_WORDS]
    if len(codes) == 1 and texts and not _good(codes[0][1]):
        return codes[0]  # “7101, Success”: the partner's own code for success. The words beside it are for people.
    for name, (path, value) in sources.items():
        taught = str(leaf(path)).lower() in known
        if listed(path) or value in ('', None) or not (taught or speaks_of_outcome(path)) or not _good(value, path):
            continue
        plain = re.sub(r'[^a-z]', '', str(leaf(path)).lower())
        found.append((INDICATORS.index(plain) if plain in INDICATORS else len(INDICATORS), len(path), name, value))
    return min(found, key=lambda item: item[:3])[2:] if found else None


def says_outcome(path, value):
    """Does this output tell our side whether the payment worked, going by its sample?"""
    text = str(value).strip().casefold()
    return speaks_of_outcome(path) and value not in ('', None) and (text in SUCCESS_WORDS or isinstance(value, bool) and value or text in ('200', '201', 'true') or bool(re.fullmatch('0+', text)))


def certain(value, tells):
    """Needs nobody to look at it: 00 and SUCCESS mean success everywhere, and FAILED is what our side says then. Another number for a failure would be a guess."""
    return str(tells[1]).strip().casefold() in ('0', '00', '000', '0000', 'true', 'success', 'successful', 'ok', 'approved') and not re.search(r'\d', str(value))


def outcome(name, value, tells):
    """The rule that writes success only when the partner reported it."""
    field, good = tells
    good = str(good).lower() if isinstance(good, bool) else str(good)
    return {'target': name, 'branches': [{'field': field, 'operator': 'eq', 'value': good, 'then': value}], 'else': failure_of(value)}


def in_words(rule):
    """SUCCESS when responseCode is 00, otherwise FAILED."""
    from app.transformations.business_conditions import in_words as said
    return said(rule)