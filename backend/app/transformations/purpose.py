"""What an API of a partner is for: one of our five, or none of them.

LookupDetails   reads any information from the partner's data: a customer, a bill, a balance, what can be bought
ProcessTxn      processes a transaction: a payment, a purchase, a top-up, a transfer, or the news that one was made
CreateAccount   creates the account of a customer at the partner
TxnStatus       asks about an earlier transaction
AccountStatus   asks whether an account is active, blocked, closed and so on

What the document says about an API decides, and the first thing that a sentence says is done counts. Only when the document says
nothing about it, its name, its address and its fields are read together, and that is only a proposal unless they agree.
French, Portuguese and Swahili are read through languages.english(), so there is one set of rules.
"""
import functools
import re
from collections import Counter

from lxml import etree

from app.transformations import document_curl
from app.transformations.languages import english
from app.transformations.workbench import leaves, normalize

LOOKUP, PAY, CREATE, TXN_STATUS, ACCOUNT_STATUS = STANDARD = ('LookupDetails', 'ProcessTxn', 'CreateAccount', 'TxnStatus', 'AccountStatus')
# Something else on purpose: undoing a transaction is about one, the rest is not. ASKED is a status of something that the words do not name.
UNDO, OTHER, ASKED = 'UNDO', 'OTHER', 'ASKED'
CATEGORY = {LOOKUP: 'LOOKUP', TXN_STATUS: 'LOOKUP', ACCOUNT_STATUS: 'LOOKUP', ASKED: 'LOOKUP', PAY: 'PROCESS_TRANSACTION', UNDO: 'PROCESS_TRANSACTION', CREATE: 'CREATE_ACCOUNT', OTHER: 'OTHER'}

# ---------------------------------------------------------------- words

TXN = set('''payment payments transaction transactions txn txns trx trxn trans purchase purchases transfer transfers remittance remittances collection collections topup topups recharge recharges vend vends vending
deposit deposits withdrawal withdrawals repayment repayments renewal renewals disbursement disbursements payout payouts contribution contributions donation donations sale sales settlement settlements debit debits
refund refunds reversal reversals cashin cashout checkout checkouts instalment installment ticket tickets booking bookings push advice prompt mandate mandates'''.split())
PARTY = set('''customer customers client clients consumer consumers subscriber subscribers member members user users student students pupil pupils farmer farmers beneficiary beneficiaries cardholder cardholders
taxpayer taxpayers patient patients player players borrower borrowers policyholder policyholders holder holders person people individual individuals tenant tenants donor donors payer payers passenger passengers
rider riders worker workers child children parent parents owner owners landlord landlords saver savers depositor depositors teacher teachers pensioner pensioners contributor contributors driver drivers viewer viewers household households applicant applicants insured employee employees guest guests citizen citizens resident residents'''.split())
ACCOUNT = set('''account accounts wallet wallets card cards policy policies meter meters kit kits line lines sim sims subscription subscriptions membership memberships contract contracts profile profiles connection
connections smartcard smartcards decoder decoders loan loans msisdn'''.split())
# People and things that use the API or belong to the partner: creating one of them creates no customer.
SYSTEM = set('''operator operators agent agents teller tellers cashier cashiers merchant merchants partner partners biller billers role roles webhook webhooks callback callbacks device devices terminal terminals branch
branches staff admin admins administrator application applications app apps key keys product products category categories url urls permission permissions store stores outlet shop till tills vendor vendors
session sessions file files report reports ticket template templates endpoint'''.split())
BILL = set('''bill bills invoice invoices order orders tariff tariffs package packages bundle bundles product products bank banks branch branches fee fees amount amounts price prices rate rates plan plans offer offers
catalogue catalog declaration declarations balance balances name names debt debts due dues arrears'''.split())
# What a status can be of. Without one of them, the fields have to say it.
STATUS = {'status', 'statuses', 'state', 'states', 'result', 'results', 'outcome', 'progress', 'standing'}
STATE = re.compile(r'\b(?:active|inactive|suspended|blocked|unblocked|dormant|closed|opened|open|enabled|disabled|lapsed|frozen|barred|expired|terminated|deactivated|activated|locked|unlocked|retired|excluded|blacklisted|good standing)\b')
# What a document talks about when it explains itself.
PAPER = set('''meaning field fields parameter parameters example examples sample samples section table tables format formats structure request requests response responses header headers body payload message messages
error errors code codes documentation document chapter answer answers reply value values column columns schema attribute attributes following below convention conventions'''.split())
# "Payment methods" and "account types" are no payments and no accounts: the last word says what is meant.
THINGS = set('''method methods option options operator operators provider providers channel channels type types category categories gateway gateways link links page pages plan plans mode modes limit limits fee fees charge charges rate rates
rule rules setting settings configuration config term terms reason reasons code codes point points network networks company companies vendor vendors merchant merchants agent agents service services product products bank banks
template templates template instruments instrument schedule schedules intent intents statement statements history histories trail log logs officer officers manager managers currency currencies country countries'''.split())
INFO = set('''detail details information info data record records list lists history number numbers id ids reference references receipt receipts copy summary overview set confirmation'''.split())
PAID = r'(?:paid|settled|received|credited|debited|charged|successful|completed|processed|posted|made)'

_ENDS = {'of', 'for', 'by', 'with', 'to', 'from', 'in', 'on', 'at', 'and', 'or', 'that', 'which', 'who', 'whose', 'where', 'using', 'via', 'through', 'when', 'if', 'whether', 'before', 'after', 'against', 'as', 'into', 'onto', 'per', 'based',
         'is', 'are', 'was', 'were', 'has', 'have', 'had', 'will', 'can', 'may', 'must', 'should', 'made', 'sent', 'already', 'between', 'given', 'then', 'so', 'since', 'about', 'under', 'within', 'registered', 'submitted', 'initiated',
         'corresponding', 'associated', 'related', 'belonging', 'linked', 'available', 'existing', 'requested', 'previously', 'performed', 'done', 'matching', 'shown', 'along', 'including', 'such', 'only', 'done', 'posted', 'processed'}
_SMALL = {'a', 'an', 'the', 'this', 'its', 'their', 'your', 'our', 'any', 'all', 'each', 'every', 'one', 'new', 'own', 'given', 'specific', 'single', 'valid', 's', 'his', 'her', 'some', 'more', 'other', 'another'}


def _phrases(text):
    """The things that a phrase names, one after the other: "the status of a transfer by the partner" gives [status], [transfer], [partner]."""
    found, current = [], []
    for token in re.findall(r"[a-z][a-z0-9-]*|[^\sa-z]", text):
        if token in ("'", '’', '"', '“', '”', '-', '/', '&') or token.isdigit():
            continue
        if not re.match(r'[a-z]', token):
            if token in ',;:.()':
                if current:
                    found.append((current, token))
                if token in ';.':
                    return found
                current = []
            continue
        if token in _ENDS:
            if current:
                found.append((current, token))
            current = []
            if len(found) >= 4:
                return found
        elif token not in _SMALL:
            current.append(token)
    if current:
        found.append((current, ''))
    return found


def _kind(noun):
    return 'txn' if noun in TXN else 'party' if noun in PARTY else 'account' if noun in ACCOUNT else 'bill' if noun in BILL else 'system' if noun in SYSTEM else None


def _about(phrases):
    """txn, party, account or None: the first thing with a meaning of its own, the last word of a phrase first."""
    for words, _ in phrases:
        if any(word in THINGS and _kind(words[at]) for at, word in enumerate(words[1:])):
            return 'bill'
        for word in reversed(words):
            kind = _kind(word)
            if kind in ('txn', 'party', 'account', 'bill'):
                return kind
    return None


_ACCESS = re.compile(r'\b(?:(?:access|bearer|auth\w*|security|session|jwt|api|oauth2?|refresh)[ -]){0,2}(?:tokens?|jwt|credentials)\b(?! (?:for|of) (?:the |a )?(?:\w+ )?(?:meter|purchase|payment|units|electricity))|\bsession (?:key|id)\b')


# The token that a prepaid meter takes is no access token.
_POWER = re.compile(r'\b(?:electricity|recharge|prepaid|meters?|purchased|units|kwh|vend\w*)\b')


# A payment that nobody has made yet: asking about it is no question about an earlier one.
_NOT_YET = re.compile(r'\b(?:potential|prospective|proposed|planned|intended|hypothetical|would-be) (?:[\w-]+ ){0,2}?(?:payment|transaction|transfer|purchase|collection|deposit)s?\b')


def read_what(rest):
    """What is read, from the words after a verb such as gets, checks or returns: a purpose, or None when it only talks about the document."""
    rest = rest.strip()
    if _NOT_YET.search(rest[:120]):
        return LOOKUP
    asks = re.match(r"(?:(?:to )?(?:know|see|tell|determine|find out|check|confirm|verify) )?(?:whether or not|whether|if|that)\b", rest)
    if asks:
        clause = re.split(r'[.;]', rest[asks.end():])[0]
        about = _about(_phrases(clause))
        if about == 'txn':
            return TXN_STATUS
        if about in ('party', 'account') and (STATE.search(clause) or re.search(r'\b(?:can|may|could|is able to|is allowed to) (?:still )?(?:be (?:used|credited|debited|paid into|charged)|receive|accept|transact|send)\b', clause)):
            return ACCOUNT_STATUS  # “Whether an account can be used”
        if about is None and re.search(r'\b(?:was|were|is|are|has been|have been|had been|got) (?:already |really |correctly )?(?:booked|paid|received|posted|credited|processed|settled|accepted|completed|successful|allocated|applied)\b', clause):
            return TXN_STATUS  # “Whether a premium was booked”
        return LOOKUP if about or re.search(r'\b(?:exists?|valid|correct|registered|known)\b', clause) else None
    if re.match(r'what (?:happened|has happened|became|has become)\b', rest):
        return TXN_STATUS if _about(_phrases(rest.split(' ', 2)[-1])) in ('txn', None) else LOOKUP
    if re.match(r'(?:which|what|how much|how many)\b', rest):
        return LOOKUP
    token = _ACCESS.search(rest)
    phrases = _phrases(rest)
    if not phrases:
        return None
    words = phrases[0][0]
    if set(words) & {'otp', 'password', 'passcode', 'pin', 'credentials'} and not set(words) & (TXN - {'request'}):
        return OTHER
    if token and token.start() < 40 and not _POWER.search(rest):
        return OTHER
    # "Status", "the payment status code" and "status and balance", but not "the status change history".
    ends = lambda one: one[-1] in STATUS or any(w in STATUS - {'result', 'results'} and all(after in INFO | {'code', 'codes', 'value', 'flag', 'check', 'enquiry', 'inquiry', 'query', 'message', 'updates', 'update', 'back'} for after in one[at + 1:]) for at, w in enumerate(one))
    asked = next((i for i, (one, _) in enumerate(phrases[:3]) if ends(one)), None)
    if asked is not None and (asked == 0 or all(one[-1] in INFO | {'type'} for one, _ in phrases[:asked])):
        named = phrases[asked][0]
        own = named[:next((at for at, w in enumerate(named) if w in STATUS), len(named))]
        about = _about([(own, '')]) or ('txn' if re.search(r'\brequests? (?:to pay|for payment)\b', rest) else _about(phrases[asked + 1:]))
        only_result = not set(phrases[asked][0]) & (STATUS - {'result', 'results', 'outcome'})
        if about == 'txn' or about == 'bill' and re.search(r'\border', ' '.join(phrases[asked][0] + [w for p in phrases[asked + 1:asked + 2] for w in p[0]])):
            return TXN_STATUS
        if about in ('party', 'account') and not only_result:
            return ACCOUNT_STATUS
        if set(own) & {'server', 'health', 'service', 'system', 'api', 'application', 'gateway'}:
            return OTHER  # Whether the partner's system is up.
        if about == 'bill':
            return LOOKUP
        return ASKED if not only_result or re.search(r'\brequests?\b', rest) else None
    head = words[-1]
    if head in PAPER and not set(words) & (PARTY | ACCOUNT | BILL | {'meter', 'payment', 'control', 'reference'}):
        return None
    if head in THINGS and len(words) > 1:
        return LOOKUP
    if head in TXN:
        return TXN_STATUS
    if head in INFO or head in {'one', 'ones'}:
        # "Payment details" and "details of a payment" are about a payment that was made.
        inside = _about([(words[:-1], '')])
        about = inside or (_about(phrases[1:2]) if phrases[0][1] in ('of', 'about', 'for', 'on', 'from') else None)
        return TXN_STATUS if about == 'txn' and head not in ('number', 'numbers', 'id', 'ids', 'reference', 'references') else LOOKUP
    return LOOKUP


# ---------------------------------------------------------------- what a sentence says is done

_FEW = r"(?:[\w'’-]+ ){0,4}?"
_PAYMENT = (r"(?:payments?|transactions?|txns?|purchases?|transfers?|collections?|orders?|sales?|deposits?|withdrawals?|repayments?|top-?ups?|recharges?|renewals?|contributions?|donations?|premiums?|instal?lments?|disbursements?|payouts?|"
            r"remittances?|settlements?|bookings?|checkout)\b(?! (?:status|history|methods?|options?|channels?|types?|plans?|terms|modes?|pages?|links?|details? of|systems?|platforms?|engines?|gateways?|providers?|settings?|instruments?|profiles?|networks?|infrastructure))")
_WHO = (r"(?:accounts?|wallets?|customers?|subscribers?|consumers?|clients?|members?|students?|pupils?|farmers?|beneficiar(?:y|ies)|cardholders?|taxpayers?|patients?|players?|borrowers?|policy ?holders?|users?|profiles?|tenants?|citizens?|"
        r"individuals?|persons?|employees?|households?|meters?|connections?|memberships?)\b(?! (?:payments?|transactions?|status|bills?|invoices?|deposits?))")
_READS = (r"validat\w*|verif\w*|look(?:s|ing)?[ -]?ups?|looks? for|enquir\w*|inquir\w*|retriev\w*|fetch\w*|check(?:s|ing)?|quer(?:y|ies|ying)(?! (?:param|string|field))|search(?:es|ing)?(?: for)?|finds?|finding|know(?:s|ing)?|tells?|telling|says?(?= (?:whether|if|who|what|how much))|determin\w*|identif(?:y|ies|ying)|"
          r"polls?|polling|tracks?|tracking|inspects?|follows(?= (?:up|(?:a|an|the|every|each) (?:\w+ )?(?:payment|transaction|transfer|order|request|status|progress|application|deposit|withdrawal|collection|remittance|purchase|top-?up|payout|settlement))\b)")
_GIVES = (r"gets?|getting|returns?|returning|reads?|reading|shows?|showing|displays?|displaying|lists?|listing|views?|viewing|gives? (?:back )?|giving|provid\w*|obtain\w*|(?<=to )see|pulls?|responds? with|answers? with|"
          r"requests (?=(?:the|a|an|all|any|information|details|data|its|their)\b)")
# (weight, what it is, pattern). READ is decided by what is read.
ACTIONS = [(weight, kind, re.compile(pattern)) for weight, kind, pattern in (
    (3, UNDO, r'\b(?:revers(?:e|es|ed|ing|al|als)|refund\w*|void(?:s|ing)?|cancel\w* ' + _FEW + r'(?:payment|transaction|ticket|order|transfer|purchase|booking|remittance|deposit|withdrawal|collection|top-?up|recharge|payout|disbursement|sale|voucher|cash-?out|vend|contribution|donation|instal?lment|mandate|checkout|debit|credit|(?:auto[ -]?)?renew\w*?|subscription)s?|charge-?backs?|rolls? back|money back|pay(?:s|ing)? back(?! (?:a|the|his|her|their) loan))\b'),
    (4, OTHER, r"\b(?:sends?|posts?|calls?|notif\w*|delivers?|forwards?) [^.;]{0,80}\b(?:to|on|at) (?:the |your |our |a )?(?:[\w']+ ){0,3}?(?:callback|webhook|notification)(?: url| address| end-?point)?\b"),
    (3, PAY, r'\b(?:notif\w*|inform(?:s|ing)?|advis(?:e|es|ing)|report(?:s|ing)?)\b[^.;]{0,60}?\b(?:paid|settled|' + _PAYMENT + r'|(?:payment|transaction) status)'),
    # "Tells the insurer that a customer paid" brings the news of a payment; "tells whether it was paid" asks for it.
    (3, PAY, r"\btell(?:s|ing)? (?!(?:you|us|me|the (?:caller|client|partner|user|operator))\b|whether|if|what|which|how|when|where|that)(?:[\w'’-]+ ){1,4}?that\b[^.;]{0,60}?\b(?:paid|settled|" + _PAYMENT + r")"),
    (3, PAY, r'\b(?:mark(?:s|ing)?|updat\w*|set(?:s|ting)?|chang\w*)\b[^.;]{0,60}?\b(?:paid|settled|(?:payment|transaction) status)'),
    (2, PAY, r"\b(?:pays?(?: out| for)?|paying|buys?|buying|purchas\w*|debits?|debiting|credit(?:s|ing)? (?:the|a|an|\w+['’]s?)|top(?:s|ping)?[ -]?ups?|recharg\w*|vend(?:s|ing)?|transfers?|transferring|"
             r"settl\w*|disburs\w*|funds (?:the|a|an|his|her)|funding (?:the|a|an)|loads? (?:the|a|an) (?:\w+ )?(?:account|card|wallet|purse)|withdraws?|withdrawing|withdrawals?|deposit\w*|remit(?:s|ting|tances?)?|redeem\w*|renew\w*|donat(?:es?|ing|ions?)|contribut(?:es?|ing|ions?)|repay\w*|loads? (?:money|funds|cash|airtime|value|credit|a prepaid)|loading (?:money|funds|cash|airtime|value|credit)|"
             r"charg(?:es|ing) (?:the|a|an)|activat\w* (?:a |an |the )?(?:\w+ )?(?:bundle|package|offer|pack)s?|book(?:s|ing)? (?:a|the|and pay)|sends? money|collects? (?:money|cash|funds))\b"),
    (2, PAY, r'\b(?:post|process|confirm|record|initiat|start|complet|submit|submitt|mak|execut|perform|send|push|receiv|captur|register|sav|acknowledg|stor|insert|creat|trigger|request|appl|plac|handl|'
             r'forward|accept|finali[sz]|authori[sz]|approv|log|book|enter|provid|offer|support|facilitat|collect)(?:s|es|e|ed|ing|ies|y)? ' + _FEW + _PAYMENT),
    (3, PAY, r'\b(?:post|process|record|register|sav|receiv|submit|captur|stor|report)(?:s|es|e|ing)? ' + _FEW + r'(?:fees?|bills?|invoices?|amounts?|money|funds|dues|premiums?|contributions?|tax(?:es)?|orders?) (?:paid|received|collected|settled)\b'),
    (2, PAY, r'\b(?:payment|transaction|purchase|transfer|collection)s? (?:is|are|will be|gets?) (?:then )?(?:post|process|confirm|record|submitt|made|sent|sav|complet|execut|initiat)\w*'),
    (3, CREATE, r"\b(?:creat(?:e|es|ing|ion of)|open(?:s|ing)?(?: of)?|regist(?:er|ers|ering|ration of)|onboard(?:s|ing)?|add(?:s|ing)?|enrol(?:l|ls|s|ling|lment of|ment of)?|sign(?:s|ing)?[ -]?up|sets? up|setting up|provision(?:s|ing)?)"
                r" (?:of )?(?:a |an |the |new |any )*(?:(?!payments?\b|transactions?\b|orders?\b|by\b|for\b|with\b|to\b|in\b|from\b|and\b|when\b|if\b|that\b|which\b)[\w'’-]+ ){0,3}?" + _WHO),
    (3, CREATE, r"\b(?:customer|subscriber|member|person|user|farmer|saver|worker|employee|client)s? (?:joins?|signs? up|becomes? (?:a |an )?(?:member|saver|customer|contributor))\b"),
    (4, CREATE, r"\b(?:creat|open|regist|add|start|set up|sets up)(?:s|es|e|ers|er|ing)? (?:a |an |the |new )*(?:file|record|entry|folder|dossier|profile) (?:for|of|on|about) (?:a |an |the |new |every |each )*(?:\w+ )?(?:" + '|'.join(sorted(PARTY)) + r")\b"),
    (3, CREATE, r"\b(?:" + '|'.join(sorted(PARTY | ACCOUNT)) + r")(?:[ -]account)? (?:registration|creation|opening|on-?boarding|enrol(?:l)?ment|sign-?up)\b"),
    (3, OTHER, r"\b(?:creat|open|regist|onboard|add|enrol|set up|sets up|provision)(?:s|es|e|ers|er|ing|l|ls)? (?:a |an |the |new )*(?:[\w'’-]+ ){0,5}?(?:urls?|webhooks?|callbacks?)\b|\b(?:creat|open|regist|onboard|add|enrol|set up|sets up|provision)(?:s|es|e|ers|er|ing|l|ls)? (?:a |an |the |new )*(?:[\w'’-]+ ){0,2}?(?:operator|agent|teller|cashier|merchant|partner|biller|role|webhook|callback|device|terminal|branch|staff|admin|administrator|"
               r"api (?:user|key|client)|application|url|urls|till|store|outlet|session|template|file)s?\b"),
    (3, OTHER, r'\b(?:log(?:s|ging)? ?in|sign(?:s|ing)? ?in|logs? ?out|authenticat\w*|health ?check|heartbeat|exchang\w* keys?|key exchange)\b'),
    (3, OTHER, r'\b(?:generat|get|obtain|refresh|request|issu|renew|retriev|return|creat|receiv)(?:s|es|e|ing)? (?:an? |the |your |new |valid |expired ){0,2}'
               r'(?:(?:access|bearer|auth\w*|security|session|jwt|api|oauth2?|refresh) ){0,2}(?:tokens?|jwt|credentials)\b(?! (?:for|of) (?:the |a )?(?:\w+ )?(?:meter|purchase|payment|units|electricity))'),
    (3, OTHER, r"\b(?:updat|delet|remov|chang|modif|edit|reset|toggl|activat|deactivat|reactivat|suspend|unblock|block|lock|unlock|terminat|disabl|enabl|unlink|link|clos)\w* (?:[\w'’-]+ ){0,3}?(?:customer|profile|account|user|subscriber|subscription|agent|member|card|wallet|details?|password|pin|"
               r"limit|address|information|sim|line)s?\b"),
    (5, OTHER, r"\b(?:check|test|verif|confirm|monitor|show|return|get|tell|know|see)\w* [^.;]{0,30}?\b(?:connection|connectivity|link|line|network|server|host|system|service|gateway|switch|api|session)s? [^.;]{0,40}?\b(?:alive|up|available|reachable|running|down|online|healthy|working|responding)\b|\bnetwork management\b|\bkeep[- ]?alive\b|\b(?:echo|sign[- ]?on|sign[- ]?off) (?:test|message|request)s?\b"),
    (4, 'READ', r"\bconfirm(?:s|ing)? (?=(?:that|whether|if)\b)"),
    (2, 'READ', r"\bconfirm(?:s|ing)? (?=(?:(?:the |a )?(?:\w+ )?(?:details?|names?|identity|existence|validity|account|customer))\b)"),
    (2, 'READ', r'\b(?:' + _READS + r')\b'),
    (1, 'READ', r'\b(?:' + _GIVES + r')\b'),
    (4, TXN_STATUS, r'\b(?:repeat|re-?send|re-?print|re-?issu|replay)(?:s|es|ing)? [^.;]{0,40}?\b(?:answers?|responses?|receipts?|tokens?|results?|vouchers?|slips?)\b'),
    (3, LOOKUP, r'\b(?:calculat(?:es?|ing)|estimat(?:es?|ing)|previews?|simulat(?:es?|ing)|comput(?:es?|ing)|quotes?(?= (?:the|a|an)\b))\b'),
    (2, LOOKUP, r'\b(?:changes nothing|read[- ]only|does not change)\b'),
)]
# "Performs account validation" and "carries out a balance enquiry": what is done stands in the noun.
_DOES = re.compile(r"\b(?:perform|execut|do|run|conduct|mak|undertak)(?:s|es|e|ing)? ((?:an? |the |any )?(?:[\w'’-]+ ){1,4}?)(validation|verification|enquiry|inquiry|lookup|look-up|search|query)\b(?! (?:of|on|for)\b)")
# "Provides a way to pay" and "gives partners the possibility to register" say nothing themselves: what follows does.
_NEUTRAL = re.compile(r"\b(?:provid\w*|gives?|giving|offers?|contains?) (?:[\w'’-]+ ){0,4}?(?:ways?|means|possibility|ability|facilit(?:y|ies)|functionalit(?:y|ies)|services?|interfaces?|methods?|mechanism|options?|end-?points?|apis?|operations?|support|access)\b(?: (?:to|for|of|that|which))?")
# When it is called, or which thing is meant; not what it does: "before paying", "so that the customer can pay", "bills to be paid".
_ASKING = {'know', 'knows', 'check', 'checks', 'checking', 'confirm', 'confirms', 'verify', 'verifies', 'tell', 'tells', 'determine', 'determines', 'see', 'sees', 'ask', 'asks', 'query', 'enquire', 'validate', 'validates', 'out', 'whether', 'or', 'returns', 'return',
           'shows', 'show', 'ensure', 'ensures', 'indicates', 'says', 'finds', 'detect', 'detects', 'inform', 'informs'}
_WHEN = re.compile(r'\b(?:after|once|when|whenever|while|if|in case)\b[^,.;]*')
NOT_ITS_JOB = re.compile(
    r"(?i)\b(?:before|prior to|ahead of|until|so that|so the)\b[^,.;]*|"
    # "Notifies the utility that a bill has been paid" is about that payment, so this one stays.
    # In "checks that the customer is registered" the clause is what it checks, so it stays as well.
    r"(?<!check )(?<!checks )(?<!verify )(?<!verifies )(?<!confirm )(?<!confirms )(?<!ensure )(?<!ensures )(?<!validate )(?<!validates )"
    r"\b(?:that|which|who) (?![\w ]{0,30}(?<!not )(?<!never )\bbeen (?:paid|settled|received|credited)\b)(?:(?:the |an? )?\w+ )?(?:was|were|has|have|had|is|are|will be|can|may|must|should|needs?|wants?|timed|failed)\b(?! (?:used|called|meant|for))[^,.;]*|"
    r"\bto be (?:paid|settled|collected)\b|\b(?:has|have|wants?|needs?|amounts?) to pay\b[^,.;]*")
STATEMENT = 2000  # Characters of a sentence that are read to find what an operation does.


_ASKED_WHOM = re.compile(r"\b(poll(?:s|ing)?|ask(?:s|ing)?|quer(?:y|ies|ying)) ((?:[\w'-]+ ){1,4}?)for (?=(?:the |a |an |its )?[a-z])")


def _without_when(text):
    """Without "when the customer pays" and "after a timeout", but with "checks if the customer paid"."""
    def keep(match):
        before = re.findall(r'[a-z]+', text[max(0, match.start() - 30):match.start()])
        return match[0] if match[0].startswith('if') and before and before[-1] in _ASKING else ' '
    return _WHEN.sub(keep, text)


def says(sentence):
    """({purpose: weight}, is it certain, does it open the sentence): what a sentence says is done. {} when it names no action."""
    # What is written like_this is the name of a field or a code, and says nothing about the API.
    text = re.sub(r'\b\w+_\w*\b|\b[a-z]+[A-Z]\w*\b', ' it ', english(sentence[:STATEMENT])).lower().replace('’', "'")
    text = re.sub(r'\bcarr(?:y|ies|ying) out\b', 'performs', re.sub(r"\bused of\b", 'used to', text))
    # “Poll the bank for the final state of the transaction”: who is asked says nothing about what is asked for.
    text = _ASKED_WHOM.sub(lambda m: m[0] if set(re.findall(r'[a-z]+', m[2])) & (TXN | ACCOUNT | PARTY | BILL | STATUS) - {'bank', 'banks'} else m[1] + ' ', text)
    # A payment is validated before it is made, and enquired about later.
    text = _DOES.sub(lambda m: f"validates {'potential ' * (m[2] == 'validation' and m[1].split()[-1] in TXN)}{m[1]}", text)
    # “The transaction enquiry API is used to check …”, “used by the provider to post …”: what follows is what it does.
    used = re.match(r"[^.;:]{0,90}?\b(?:is |are |can be |may be |will be |should be |must be )?used (?:by (?:the |a |an |our |your )?(?:[\w'-]+ ){1,5}?)?to (?=[a-z])", text)
    # “Returns the detail of one cause, used to show it”: what stands first is what it does.
    if used and not re.search(r'\b(?:when|if|before|after|once|not)\b', used[0]) and not re.match(r'\s*(?:returns?|gives?|provides?|lists?|gets?|retrieves?|fetch(?:es)?|validates?|checks?|verifies|creates?|posts?|submits?)\b[^,;]*,', used[0]):
        text = text[used.end():]
    its_job = NOT_ITS_JOB.sub(' ', text)
    # "Called when the customer pays" names no action of its own, so when it is called is a hint. "Called before ..." is none.
    for one, certain in ((_without_when(its_job), True), (its_job, False)):
        one = _NEUTRAL.sub(lambda m: ' ' * len(m[0]), one)
        hits = []
        for weight, kind, pattern in ACTIONS:
            for match in pattern.finditer(one):
                if kind == OTHER and 'token' in match[0] and _POWER.search(one):
                    continue
                found = kind if kind != 'READ' else read_what(one[match.end():match.end() + 220])
                if found:
                    word = re.match(r"[\w'-]+", match[0])
                    hits.append((match.start(), -weight, found, match.start() + len(word[0]) if word else match.end(), ' ' in match[0].strip()))
        if not hits:
            continue
        start = min(hits)[0]
        # "Validates the account and posts the payment" does both, so it is not a lookup.
        # Nouns in a list, as in "returns the balance, contributions and payments", are no second action.
        both = [hit for hit in hits if hit[2] == PAY and hit[0] > start and re.search(r'(?:,|\b(?:and|then|also|or))\s*$', one[:hit[0]])
                and (hit[4] or re.match(r"\s*(?:the|a|an|it|its|them|his|her|their|your|for|money|funds|cash|this|that|to|\w+(?:ing|s|e|t)? (?:the|a|an|it|its|them))\b", one[hit[3]:hit[3] + 40]))]
        first = min((hit for hit in hits if hit[0] == start), key=lambda hit: hit[1])
        if both and certain and CATEGORY[first[2]] == 'LOOKUP':
            return {PAY: -both[0][1]}, True, not one[:start].strip()
        # The earliest action counts. When one phrase fits two purposes, the more telling rule does.
        kinds = {hit[2]: -hit[1] for hit in hits if hit[0] == start and hit[1] == first[1]}
        return kinds, certain, not re.sub(r'^\W*(?:to|for|and|then|also|it|\w+ly)?\W*$', '', one[:start])
    return {}, False, False


# ---------------------------------------------------------------- what a name says

_NAME = {
    'auth': set('login logon signin authenticate authentication auth oauth oauth2 logout handshake health heartbeat echo ping jwt session'.split()),
    'undo': set('reverse reversal reversals refund refunds void cancel cancellation rollback chargeback undo'.split()),
    'callback': set('callback callbacks webhook webhooks ipn hook listener listeners'.split()),
    'change': set('approve reject decline deny modify tag upload archive publish import export configure waive toggle unregister deregister unsubscribe desubscribe unenrol unenroll del freeze unfreeze reactivate restore replace update delete remove change modify edit reset activate deactivate suspend block unblock lock unlock close disable enable terminate link unlink assign'.split()),
    'read': set('''enquiry inquiry enquire inquire query verify verification check validate validation lookup detail details info information get fetch retrieve list search find statement balance balances history show view read
                   preview quote quotation calculate eligibility report validator verifier checker select getall inquiries enquiries track tracking trace poll'''.split()),
    'create': set('join create creation open opening register registration onboard onboarding add new enrol enroll enrolment enrollment signup provision'.split()),
    'pay': set('''pay buy vend vending topup recharge transfer deposit withdraw withdrawal debit credit disburse disbursement payout repay settle settlement contribute donate charge renew renewal remit advise advice notify notification
                  stk push b2c c2b paybill cashin cashout load purchase redeem checkout sell'''.split()),
}
# Alone they do not say what about: a push or a notification can hold any news, and a ticket any trouble.
_VAGUE = {'notify', 'notification', 'push', 'prompt', 'advise', 'advice', 'ticket', 'tickets', 'booking', 'bookings'}
_UNDONE = {'delete', 'remove', 'del', 'reject', 'decline', 'deny', 'assign', 'archive', 'edit', 'modify', 'tag', 'freeze', 'lock', 'waive'}


def _plain_verb(word):
    """“Buying units” and “Checking a balance” are to buy and to check. Opening, billing and other words that are known stay."""
    verbs = _NAME['pay'] | _NAME['read'] | _NAME['create'] | _NAME['change']
    if not word.endswith('ing') or len(word) < 6 or word in verbs | TXN | BILL | ACCOUNT:
        return word
    stem = word[:-3]
    return next((one for one in (stem, stem + 'e', stem[:-1] if stem[-1:] == stem[-2:-1] else stem) if one in verbs), word)


@functools.lru_cache(maxsize=4096)
def _apart(word):
    """The words that are written as one: "querysubscriberstate" is query subscriber state. Other words come back as they are."""
    known = _vocabulary()
    if len(word) < 7 or len(word) > 40 or word in known or word in ('payload', 'payloads', 'dataset', 'datasets', 'newline'):
        return [word]
    best = {0: []}  # The fewest words that reach each letter.
    for end in range(2, len(word) + 1):
        for begin in range(max(0, end - 14), end - 1):
            if begin in best and word[begin:end] in known and (end not in best or len(best[begin]) + 1 < len(best[end])):
                best[end] = best[begin] + [word[begin:end]]
    found = best.get(len(word), [word])
    return found if len(found) <= 5 else [word]


@functools.lru_cache(maxsize=1)
def _vocabulary():
    return frozenset(w for group in (TXN, PARTY, ACCOUNT, BILL, STATUS, INFO, SYSTEM, *_NAME.values()) for w in group if len(w) > 3) | {
        'to', 'by', 'of', 'for', 'and', 'get', 'pay', 'buy', 'add', 'new', 'all', 'sim', 'kit', 'bill', 'basic', 'full', 'request', 'post', 'make', 'process', 'submit', 'initiate', 'confirm', 'mobile', 'money', 'phone', 'number', 'control', 'date', 'type'}


def name_words(name):
    """The words of a name in English: getAccountStatus, rechercherAbonne and "Statut du compte"."""
    name = re.sub(r'\b(un|de|dis)-?(?=[Rr]egister|[Ss]ubscri|[Ll]ink|[Aa]ctivat|[Bb]lock|[Ee]nrol|[Aa]ble)', lambda m: m[1].lower() + '~', str(name or ''))
    name = re.sub(r'~(\w)', lambda m: m[1].lower(), name)
    text = re.sub(r'([a-z0-9])([A-Z])|([A-Z]+)(?=[A-Z][a-z])', lambda m: (m[1] or m[3]) + ' ' + (m[2] or ''), str(name or ''))
    text = re.sub(r'[a-z]{7,40}', lambda m: ' '.join(_apart(m[0])), re.sub(r'[_\-./:]+', ' ', text).lower())
    text = english(text).lower()
    text = re.sub(r'\btop up\b', 'topup', re.sub(r'\blook up\b', 'lookup', re.sub(r'\blog in\b', 'login', re.sub(r'\bsign up\b', 'signup', text))))
    words = re.findall(r'[a-z]+[0-9]?[a-z]*', text)
    if len(words) > 1:
        words[0] = _plain_verb(words[0])
    return [w for at, w in enumerate(words) if w not in _SMALL and (w not in ('of', 'for', 'to', 'and', 'by', 'in', 'on', 'from', 'with', 'api', 'apis', 'service', 'services', 'endpoint', 'method', 'operation', 'web', 'rest', 'http', 'v')
                                                                  or w == 'method' and at and words[at - 1] in TXN)]


def by_name(words):
    """(purpose or None, points). Two points when the words leave no doubt."""
    have = set(words)
    if not have:
        return None, 0
    if words[0] == 'mark' and not have & {'paid', 'settled', 'complete', 'completed'}:
        return OTHER, 2  # "Mark notification read"
    if words[0] == 'report' and len(words) > 1 and have & {'lost', 'stolen', 'damaged', 'problem', 'issue', 'fault', 'incident'}:
        return OTHER, 2
    is_a = lambda kind: bool(have & _NAME[kind])
    # The first verb is what is done: "update profile info" changes something, "get update details" does not.
    verb = next((kind for word in words for kind in ('undo', 'change', 'create', 'read', 'pay') if word in _NAME[kind]), None)
    # "Payment method" and "transaction fee" are no transactions.
    txn = {word for at, word in enumerate(words) if word in TXN and not (at + 1 < len(words) and words[at + 1] in THINGS)}
    party, account = have & PARTY, have & ACCOUNT
    if words[0] in ('delete', 'remove', 'del', 'unregister', 'deregister', 'unsubscribe') or len(words) > 1 and words[-1] in ('delete', 'remove', 'del', 'edit'):
        return OTHER, 2
    if is_a('callback'):
        return OTHER, 2
    if have & {'preview', 'quote', 'quotes', 'quotation', 'calculate', 'calculation', 'calculator', 'simulate', 'simulation', 'estimate', 'eligibility'}:
        return LOOKUP, 2
    if 'url' in have or 'urls' in have or have & {'otp', 'password', 'passcode', '2fa', 'mfa'}:
        return OTHER, 2 if have & {'otp', 'password', 'passcode', '2fa', 'mfa'} else 1
    if ('token' in have or 'tokens' in have) and not have & {'buy', 'vend', 'vending', 'purchase', 'electricity', 'meter', 'prepaid', 'units', 'reprint', 'resend', 'power'} and not txn or is_a('auth'):
        return OTHER, 1 if len(have) == 1 else 2
    if have & {'status', 'state', 'states', 'statuses', 'standing'}:
        if is_a('change') or 'set' in have:
            return (PAY, 1) if txn else (OTHER, 2)
        if have & {'server', 'health', 'service', 'system'}:
            return OTHER, 1
        if txn or have & _NAME['pay'] or have & _NAME['undo'] or have & {'order', 'orders', 'request'}:
            return TXN_STATUS, 2
        return (ACCOUNT_STATUS, 2) if party or account else (ASKED, 1)
    if words[-1] in ('active', 'blocked', 'suspended') and (party or account):
        return ACCOUNT_STATUS, 2  # .../customers/{id}/active
    if 'requery' in have:
        return TXN_STATUS, 2
    if have & {'reprint', 'resend', 'repeat', 'replay', 'reissue'} and (txn or have & {'token', 'receipt', 'response', 'answer', 'voucher'}):
        return TXN_STATUS, 2
    if is_a('undo'):
        return UNDO, 2
    creating = is_a('create') and (party or account) and not (txn - {'ticket', 'tickets'})
    if creating and not have & SYSTEM - {'app'}:
        # "Create loan" and "add card" can also be a request for money or a way to pay, so the fields have to agree.
        return CREATE, 2 if party or account - {'loan', 'loans', 'contract', 'contracts', 'card', 'cards', 'policy', 'policies', 'subscription', 'subscriptions'} else 1
    if is_a('create') and have & SYSTEM and not txn:
        return OTHER, 2
    if verb == 'change' and (party or account or have & {'pin', 'password', 'limit', 'address'}) and not txn:
        return OTHER, 2
    if is_a('read') and not have & {'initiate', 'submit', 'make', 'post', 'process'}:
        if txn or have & {'payments', 'txn'}:
            if words[-1] in BILL | THINGS | {'items'} or have & {'methods', 'options', 'channels'}:
                return LOOKUP, 1
            # "Bill payment validation" is asked before a payment, and "payment verification" after it.
            return (TXN_STATUS, 2) if not have & (BILL | PARTY | ACCOUNT) - {'order', 'orders', 'details'} else (TXN_STATUS, 1)
        return LOOKUP, 1 if have & {'order', 'orders'} else 3 if have & (BILL | PARTY) else 2
    if is_a('change') and (party or account or have & {'pin', 'password', 'limit', 'address'}):
        return OTHER, 2
    if (txn or is_a('pay')) and verb == 'change' and have & _UNDONE:
        return OTHER, 2
    if txn | have & _NAME['pay'] and txn | have & _NAME['pay'] <= _VAGUE and not have & {'buy', 'book', 'reserve', 'issue', 'stk', 'bill', 'bills', 'invoice', 'invoices', 'order', 'orders', 'money', 'ussd', 'mobile'} - ({'mobile'} if 'notification' in have else set()):
        return (PAY, 1) if have & {'booking', 'bookings'} else (None, 0)
    if txn or is_a('pay') or have & {'order', 'orders'} and is_a('create'):
        return PAY, 2
    if is_a('change') or is_a('create'):
        # "Create invoice" and "upload image" make something that is none of ours.
        return (PAY, 1) if have & {'bundle', 'package', 'offer', 'bundles'} else (OTHER, 2 if len(words) > 1 and words[0] in _NAME['create'] | _NAME['change'] else 1)
    if have & (PARTY | ACCOUNT | BILL):
        # "Loan schedule" and "customer record" are information; with any other word it may be something that is done.
        return LOOKUP, 2 if len(words) > 1 and words[-1] in THINGS | INFO and all(w in PARTY | ACCOUNT | BILL | THINGS | INFO for w in words) else 0
    return None, 0


def is_callback(name):
    return bool(set(name_words(name)) & _NAME['callback'])


def by_address(method, url):
    """(purpose or None, points) from the last words of an address and its method. An address alone never decides."""
    path = re.sub(r'(?i)^(?:(?:https?://|\{\{?[^}]*\}?\}|<[^>]*>|\[[^\]]*\])[^/]*|[\w-]+(?:\.[\w-]+)+(?::\d+)?(?=/|$))', '', str(url or '').split('?')[0])
    parts = [p for p in path.split('/') if p and not re.fullmatch(r'(?i)v\d+(?:[._]\d+)*|(?:open[-_]?)?api|rest|ws|services?|page|paged|paginated|all', p)]
    parts = [p if at == 0 or not document_curl.is_id(p) else '{id}' for at, p in enumerate(parts)]  # An example has a value there.
    if not parts:
        return None, 0
    named = [p for p in parts if not re.match(r'[{:<\[]', p)]
    words = name_words(' '.join(named[-2:]))
    found, points = by_name(words)
    method, last = str(method or '').upper(), set(name_words(named[-1])) if named else set()
    if points < 2 or found == PAY:
        by_id = bool(re.match(r'[{:<\[]', parts[-1])) or bool(re.fullmatch(r'(?i)[\d-]{3,}|[0-9a-f-]{16,}|[a-z]{0,6}[-_]?\d{3,}\w*', parts[-1]))
        if method == 'GET':
            if last & TXN and (by_id or not last & {'payment'}):
                return TXN_STATUS, 1
            # What is only read is information, unless it is about a payment.
            return (LOOKUP, 1 if last & (TXN | {'order', 'orders'}) or found == PAY and not last & (BILL | PARTY) else 2) if found != OTHER else (OTHER, 1)
        if method == 'POST' and not by_id and last & PARTY and not last & (TXN | SYSTEM):
            return CREATE, 1
    if method in ('PUT', 'PATCH', 'DELETE') and CATEGORY.get(found) == 'LOOKUP':
        return None, 0  # PATCH /notifications/{id}/read marks it.
    return (found, 1) if found and points else (None, 0)


# ---------------------------------------------------------------- what the fields say

STATE_VALUE = re.compile(r'(?i)(?:in)?active|actif|inactif|ativ[oa]|suspend(?:ed|u)|(?:un)?blocked|bloque|dormant|closed|open(?:ed)?|(?:en|dis)abled|lapsed|frozen|barred|expired|terminated|(?:un)?locked')
DONE_VALUE = re.compile(r'(?i)(?:complet|succe|success|paid|settl|pending|fail|revers|refund|process|approv|declin|reject|deliver|valid)\w*(?:[ _]\w+)?')
_NEUTRAL_PARTS = {'date', 'other date', 'caller', 'channel', 'currency', 'biller code', 'biller name', 'note', 'user name'}


def _leaves(sample):
    if not sample or sample.get('payload') is None:
        return []
    try:
        found = [(path, value) for path, value in leaves(normalize(sample['payload'], sample.get('format') or 'JSON')) if path][:200]
    except (ValueError, TypeError, RecursionError, etree.XMLSyntaxError):
        return []
    return found


def by_fields(request, response):
    """(purpose or None, points, the fields that say so): an amount is paid, a customer alone is looked up, and a payment alone is asked about."""
    from app.transformations.meaning import words
    from app.transformations.roles import role
    from app.transformations.structure import local_name
    asked, answered = _leaves(request), _leaves(response)
    parts, person, unknown = {}, {}, []
    for path, value in asked:
        name = local_name(str(next((p for p in reversed(path) if not isinstance(p, int)), '')))
        mine = set(words(name))
        part, sure = role(path, value)
        about = {'first', 'last', 'surname', 'birth', 'gender', 'sex', 'email', 'address', 'nationality', 'marital', 'kin', 'occupation', 'village', 'middle'} & mine
        if about or {'national'} & mine or {'document', 'passport'} & mine:
            person[next(iter(about), 'document')] = name
        if part:
            parts.setdefault(part, []).append((name, sure))
        else:
            unknown.append((name, mine, value))
    has = lambda part: any(sure for _, sure in parts.get(part, []))
    named = lambda *which: [name for part in which for name, _ in parts.get(part, [])][:4]
    out, states, customer, receipt, token = set(), [], [], [], []
    for path, value in answered:
        name = local_name(str(next((p for p in reversed(path) if not isinstance(p, int)), '')))
        mine = set(words(name))
        out |= mine
        part, sure = role(path, value)
        if 'status' in mine and (mine & {'account', 'customer', 'subscriber', 'member', 'membership', 'policy', 'card', 'kit', 'user', 'line', 'state'} or STATE_VALUE.fullmatch(str(value).strip())) or mine == {'active'} or name.lower() in ('isactive', 'is_active'):
            states.append(name)
        if part == 'customer name' or mine & {'due', 'outstanding', 'balance', 'arrear'}:
            customer.append(name)
        if mine & {'receipt'} or mine & {'token', 'voucher'} and not mine & {'access', 'refresh', 'type'}:
            receipt.append(name)
        if mine & {'token'} and (mine & {'access', 'refresh', 'type', 'bearer', 'session'} or mine == {'token'}) or {'expiry', 'in'} <= mine:
            token.append(name)
    login = [name for name, mine, _ in unknown if mine & {'grant', 'scope'}] + named('caller')
    secrets = [name for path, _ in asked for name in [local_name(str(path[-1]))] if set(words(name)) & {'password', 'secret'}]
    if asked and secrets and token and not (set(parts) - _NEUTRAL_PARTS):
        return OTHER, 2, secrets[:2] + token[:2]
    if token and not customer and not receipt and not (set(parts) - _NEUTRAL_PARTS) and {'access'} & out:
        return OTHER, 2, token[:3]
    if not asked:
        # Nothing is known of what is sent, so only a telling answer counts.
        money = [name for path, value in answered for name in [local_name(str(next((p for p in reversed(path) if not isinstance(p, int)), '')))] if role(path, value)[0] == 'amount']
        done = [name for path, value in answered if DONE_VALUE.fullmatch(str(value).strip()) for name in [local_name(str(next((p for p in reversed(path) if not isinstance(p, int)), '')))] if set(words(name)) & {'status', 'state', 'result'}]
        if states and not money:
            return ACCOUNT_STATUS, 1, states[:3]
        if done and (receipt or money):
            return TXN_STATUS, 1, (done + receipt + money)[:4]
        return (LOOKUP, 1, customer[:3]) if customer else (None, 0, [])
    if parts.get('amount'):
        sure = has('amount') and (has('reference') or has('account') or has('phone') or has('currency'))
        return PAY, 2 if sure else 1, named('amount', 'currency', 'reference', 'account')
    if len(person) >= 2 or person and parts.get('part of a name') and len(parts['part of a name']) > 1:
        return CREATE, 2, list(person.values())[:4]
    known = {part for part in parts if part not in _NEUTRAL_PARTS}
    if person and parts.get('customer name') and not has('reference'):
        return CREATE, 2 if not has('account') else 1, named('customer name') + list(person.values())[:3]
    if known and known <= {'reference'}:
        return TXN_STATUS, 2 if not unknown else 1, named('reference')
    if known & {'account', 'phone', 'customer name'} and 'reference' in known and has('reference') and has('account'):
        # A message has a number of its own, so a reference beside an account says little.
        return (ACCOUNT_STATUS, 1, states[:2]) if states and not customer else (LOOKUP, 1, named('account', 'phone'))
    if known & {'account', 'phone'}:
        if states and not customer and not receipt:
            return ACCOUNT_STATUS, 2, named('account', 'phone')[:1] + states[:2]
        return LOOKUP, 2 if customer else 1, named('account', 'phone')[:2] + customer[:2]
    if customer:
        return LOOKUP, 1, customer[:3]
    return None, 0, []


# ---------------------------------------------------------------- together

@functools.lru_cache(maxsize=4096)
def _say(sentence):
    kinds, certain, opens = says(sentence)
    return tuple(kinds.items()), certain, opens


def settle(purpose, item):
    """A status that the words do not name the owner of: the name and the fields say whether it is a transaction's or an account's."""
    if purpose != ASKED:
        return purpose
    # "Site status" is information about something else; "check status" alone is asked after a payment.
    named = [w for w in name_words(item.get('name')) if w not in STATUS and w not in _NAME['read'] and w not in INFO]
    votes = Counter()
    for found, points in (by_name(name_words(item.get('name'))), by_fields(item.get('request'), item.get('response'))[:2], by_address(item.get('method'), as_written(item))):
        if found != LOOKUP or set(named) & (PARTY | ACCOUNT):
            votes[{LOOKUP: ACCOUNT_STATUS}.get(found, found)] += points
    if votes[ACCOUNT_STATUS] > votes[TXN_STATUS]:
        return ACCOUNT_STATUS
    return TXN_STATUS if votes[TXN_STATUS] or not any(re.fullmatch(r'[a-z]{3,}', w) for w in named) else LOOKUP


def allowed(found, item):
    """What the method and a clear name leave of a purpose: a DELETE takes something away, a refund is no payment of ours, a login is no
    lookup, and what is only read pays nothing unless it sends an amount."""
    method, words = str(item.get('method') or '').upper(), name_words(item.get('name'))
    if method == 'DELETE' and found in STANDARD:
        return UNDO if set(words) & TXN else OTHER
    named = by_name(words)
    if found == PAY and named == (UNDO, 2):
        return UNDO
    if found == OTHER and set(words[:1]) & {'reactivate', 'activate', 'renew', 'extend', 'unlock', 'restore', 'upgrade', 'reconnect', 'load', 'refill', 'top'} and by_fields(item.get('request'), None)[0] == PAY:
        return PAY  # “Reactivates a decoder after it was paid”, with the amount and the account: that is how the payment is told.
    if found == ACCOUNT_STATUS and named[0] != ACCOUNT_STATUS and _tells_what_is_due(item.get('response')):
        return LOOKUP  # “The state of a loan” is a name and what is owed, and not whether it is active.
    if found == LOOKUP and named[0] == OTHER and set(words) & (_NAME['auth'] | {'otp', 'password', 'token', 'tokens'}) and words[0] not in _NAME['read']:
        return OTHER  # A login checks who somebody is, and may give back their details.
    if method == 'GET' and found in (PAY, CREATE) and by_fields(item.get('request'), None)[0] != found and not set(words[:1]) & (_NAME['pay'] - _VAGUE | _NAME['create']):
        return TXN_STATUS if found == PAY and set(words) & TXN and words[-1] not in BILL else LOOKUP
    return found


def _tells_what_is_due(response):
    """Does an answer hold what a customer owes, and no state of his account?"""
    from app.transformations.meaning import words
    found = [(set(words(str(next((p for p in reversed(path) if not isinstance(p, int)), '')))), value) for path, value in _leaves(response)]
    return any(mine & {'due', 'outstanding', 'arrear', 'payable'} and not mine & {'date'} for mine, _ in found) and not any(
        mine & {'status', 'state'} and mine & (PARTY | ACCOUNT) or STATE_VALUE.fullmatch(str(value).strip()) for mine, value in found)


def as_written(item):
    """The address as it stands in the document, without the domain that was put in front of it, or the dummy one: neither says what the API does."""
    return item['path'] if item.get('path') is not None else item.get('url')


# An address where a caller signs in. The token of a prepaid meter is none.
_LOGIN = re.compile(r'(?i)^(?!.*(?:meter|vend|electric|prepaid|purchase|card)).*/(?:(?:access|auth|generate|get|create)?[-_]?token|login|log-in|sign-?in|oauth2?|auth(?:enticate|entication|orize)?)/?$')


def without_words(item, learned=None):
    """When the document says nothing about an API: (purpose or None, is it sure, why, the telling words) from its name, fields and address.

    learned: (purpose, points) of what people said about APIs like this one."""
    name, fields, address = by_name(name_words(item.get('name'))), by_fields(item.get('request'), item.get('response')), by_address(item.get('method'), as_written(item))
    if (item.get('request') or {}).get('format') == 'XML':
        address = (None, 0)  # All SOAP messages go to one address, so it says nothing about any of them.
    if len(re.findall(r'[A-Za-z]+', str(item.get('name') or ''))) >= 4:
        # "Get all delegations of an account" is a sentence.
        kinds, certain, opens = says(item['name'])
        if len(kinds) == 1 and certain and opens:
            name = next(iter(kinds)), 3
    votes, said = Counter(), {}
    if _LOGIN.search(str(as_written(item) or '').split('?')[0]) and by_fields(item.get('request'), None)[0] != PAY:
        return OTHER, True, ['address'], []  # It only opens the door, whatever the address calls the house.
    if str(item.get('method') or '').upper() == 'GET' and fields[0] == PAY and by_fields(item.get('request'), None)[0] != PAY:
        fields = (TXN_STATUS, 1, fields[2])  # The amount is in the answer only, so it tells about a payment that was made.
    if str(item.get('method') or '').upper() == 'GET' and name[0] in (PAY, CREATE) and fields[0] != PAY:
        # What is only read is not paid: GET /payments/{id} asks about a payment.
        words = name_words(item.get('name'))
        name = (TXN_STATUS, 2) if name[0] == PAY and set(words) & TXN and words[-1] not in BILL else (None, 0)
    if fields[0] in (PAY, TXN_STATUS) and fields[1] >= 2 and set(name_words(item.get('name'))) & {'token', 'tokens'}:
        # The token of a prepaid meter: a login sends no payment and no reference.
        name, address = (one if one[0] != OTHER else (None, 0) for one in (name, address))
    if name[0] in (LOOKUP, ACCOUNT_STATUS) and name[1] >= 2 and set(name_words(item.get('name'))) & {'validation', 'validate', 'validating', 'enquiry', 'inquiry', 'enquire', 'inquire', 'lookup', 'verify', 'verification', 'check', 'confirmation'}:
        # A validation opens no account, whatever it asks about the person.
        fields, address = (one if one[0] != CREATE else (None, 0, []) for one in (fields, address))
    if name[0] == UNDO or name == (OTHER, 2) and set(name_words(item.get('name'))) & (_UNDONE | _NAME['change']):
        fields = (None, 0, [])  # A reversal, and a change of a payment, send its reference and its amount too.
    elif name[0] in (CREATE, PAY) and name[1] >= 2 and fields[0] in (LOOKUP, TXN_STATUS) or name == (CREATE, 2) and fields[:2] == (PAY, 1):
        fields = (None, 0, [])  # Who the customer is belongs to these requests as well, and so can a first deposit.
    elif name[0] == LOOKUP and fields[0] == PAY and set(name_words(item.get('name'))) & {'preview', 'quote', 'quotes', 'quotation', 'calculate', 'calculation', 'calculator', 'simulate', 'simulation', 'estimate', 'eligibility'}:
        fields = (None, 0, [])  # What a payment would cost needs its amount.
    elif name == (LOOKUP, 1) and fields[0] == TXN_STATUS:
        name = (None, 0)  # An order is a bill as well as a transaction, so the fields decide.
    for source, (found, points) in (('name', name), ('fields', fields[:2]), ('address', address[:2]), ('learned', learned or (None, 0))):
        if found and points:
            found = settle(found, item)
            votes[found] += points
            said.setdefault(found, []).append(source)
    if not votes:
        return None, False, [], []
    if set(votes) == {LOOKUP, ACCOUNT_STATUS} and fields[0] == ACCOUNT_STATUS and fields[1] >= 2 and not re.search(r'(?i)info|details|kyc|profile|who', str(item.get('name'))):
        # “Account check” is asked about an account either way. The answer has its state, and nothing that is owed.
        votes, said = Counter({ACCOUNT_STATUS: sum(votes.values())}), {ACCOUNT_STATUS: [*said[ACCOUNT_STATUS], *said[LOOKUP]]}
    (best, points), *rest = votes.most_common()
    against = rest[0][1] if rest else 0
    # Two that agree, or one that leaves no doubt. Less than that is a proposal, and as many against it is none.
    if points <= against:
        return None, False, [], []
    return allowed(best, item), points - against >= 2, said[best], fields[2] if 'fields' in said[best] else []
