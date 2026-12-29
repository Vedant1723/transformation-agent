"""What a document says about the things that go wrong in every integration: units, formats, time-outs, duplicates, reversals.

The document is cut into passages that keep their heading and their page. For each API and each topic the passages are searched by what
they mean, first in the API's own section, then in what applies to all of them, and never in the section of another API. A passage is only
an answer when it also holds the thing itself: a sentence about amounts says nothing about their unit unless it names one. What is
not in the document is NOT_FOUND. Nothing is filled in from what is usual elsewhere.

When two passages say different things, both are given with their pages, and none of them is chosen.
"""
import math
import re
from collections import Counter
from dataclasses import dataclass, field

from app.transformations import roles
from app.transformations.document_plan import SECRET, plain, quote, redact_text
from app.transformations.document_sections import DUTY
from app.transformations.meaning import CURRENCIES, kind_of
from app.transformations.semantic import _in_text

STATED, NOT_FOUND = 'STATED', 'NOT_FOUND'
MOST_PASSAGES, LONGEST = 30_000, 700


# ---------------------------------------------------------------- passages

@dataclass
class Passage:
    text: str
    heading: str = ''
    page: int | None = None
    field: str = ''    # The first cell of a row, when it names a field.
    lines: tuple = ()  # Where it comes from: the beginnings of the lines that it was printed in.
    of: frozenset = frozenset()  # The APIs in whose sections it stands. None: it applies to all of them.


_SAMPLE = re.compile(r'\s*(?:[{}<\[\]]|"[^"]*"\s*[:,\]}]|\'|curl\b|-[HdX]\s|//|https?://\S+\s*$|[\w-]+:\s*\S+$(?<!\.))')
_PIECE = re.compile(r'</\w|/>|="[^"]*"\s*/?>|"\s*:\s*["{\[\d]')  # Of a sample that was printed over several lines.
_SENTENCE = re.compile(r'(?<=[.!?;])(?<!\b[eE]\.g\.)(?<!\b[iI]\.e\.)(?<!\b[nN]o\.)(?<!\b[eE]x\.)(?<!\b[cC]f\.)(?<!\b[vV]s\.)(?<!\bincl\.)(?<!\bapprox\.)(?<!\bmax\.)(?<!\bmin\.)\s+(?=[A-ZÀ-Þ0-9“"])')
_ELSEWHERE = re.compile(r'(?i)\b(?:settlement|reconciliation|sftp|ftp|file (?:transfer|layout|format)|change (?:management|log|control|request)|revision|document (?:control|history)|version history|glossary|abbreviations?|table of contents|contents|sommaire|glossaire)\b')
_LESS = re.compile(r'(?i)\b(?:contacts?|support|escalation|service levels?|sla|go-?live|certification)\b')  # Hours of a help desk stand here too.


def passages(blocks):
    """The sentences and the rows of a document that people read, each with its heading and its page."""
    from app.transformations.document_shared import paragraphs
    found, heading, lines = [], '', []

    def close():
        # A sentence that the page broke is one again. It is found where it begins.
        texts, at = [text for text, _ in lines], 0
        for whole in paragraphs(texts):
            page, length, start = lines[at][1], 0, at
            while at < len(lines) and length < len(whole):
                length += len(lines[at][0]) + 1
                at += 1
            for piece in _SENTENCE.split(whole):
                if 8 < len(piece) and not _SAMPLE.match(piece) and not _PIECE.search(piece):
                    found.append(Passage(piece[:LONGEST], heading, page, lines=tuple(_key(line) for line, _ in lines[start:at])))
        lines.clear()
    for block in blocks:
        if len(found) > MOST_PASSAGES:
            break
        if block.kind == 'heading':
            close()
            heading = plain(block.text)[:120]
        elif block.kind == 'table':
            close()
            for row in block.rows:
                cells = [plain(cell) for cell in row if cell and cell.strip()]
                if len(cells) > 1 and not _SAMPLE.match(cells[-1]):
                    found.append(Passage(' | '.join(cells)[:LONGEST], heading, block.page, cells[0] if re.fullmatch(r'[\w.\[\]@$:-]{1,80}', cells[0]) else ''))
        elif block.kind in ('text', 'code'):
            for line in block.text.splitlines():
                if line.strip():
                    if lines and lines[-1][1] != block.page and not re.match(r'\s*[a-zà-ÿ(]', line):
                        close()
                    lines.append((line.strip(), block.page))
    close()
    return found


def of_contract(operations):
    """The same for a file that programs read: it has no pages, and each API has its own words."""
    return [Passage(plain(line)[:LONGEST], item['name']) for item in operations for text in item.get('text') or [] for line in str(text).splitlines() if len(plain(line)) > 8 and not _SAMPLE.match(line)]


_FOR_ALL = re.compile(r'(?i)^\W*(?:\d{1,2}(?:\.\d{1,2})?\.?\s+)?(?:general|common|global|errors?|response codes?|result codes?|status codes?|security|authentication|authorization|connectivity|conventions?|(?:date |data )?formats?|dates?|time-?outs?|environments?|access|technical|rules|overview|introduction|principles|g[ée]n[ée]ral|erreurs?|s[ée]curit[ée]|codes? (?:de )?retour)\b')


def placed(found, operations):
    """Says of each passage in whose section it stands."""
    where, names = {}, {_key(item['name']): item['name'] for item in operations}
    for item in operations:
        for text in item.get('text') or []:
            for line in str(text).splitlines():
                if len(plain(line)) > 2:
                    where.setdefault(_key(line), set()).add(item['name'])
    for one in found:
        under = names.get(_key(re.sub(r'^\W*(?:[A-Z]\.)?[\d.]+\s+', '', one.heading)))
        if _FOR_ALL.match(one.heading) and not under:
            continue  # “5 Errors” behind the last API is about all of them.
        at = [where[key] for key in one.lines or (_key(one.text),) if key in where]
        both = set.intersection(*at) if at else set()
        # Many sections say the same words. The heading says in which of them this one stands.
        found_in = both or (set.union(*at) if at else set())
        one.of = frozenset({under} if under else found_in)
    return found


def _key(text):
    return re.sub(r'[\W_]+', '', str(text)).lower()[:90]


# ---------------------------------------------------------------- topics

@dataclass
class Topic:
    name: str
    about: str           # What passages about it speak of, in both languages: the vector that they are compared with.
    holds: object        # sentence -> what it says, as something that can be compared, or None when it does not say it.
    question: str
    clash: object = None  # (one, other) -> do these two contradict each other?
    same_field: bool = False  # Two fields may differ, one field may not.
    vector: dict = field(default_factory=dict)


_UNIT_OF = {'minor': r'cents?|minor (?:currency )?units?|smallest (?:currency )?unit|centimes?|kobo|pesewas?|ngwee|thebe|tambala|multipli\w+ by 100|x ?100\b',
            'decimals': r'(?:two|2) (?:decimals?|decimal places|digits after)|major units?|deux d[ée]cimales|2 d[ée]cimales|\b0\.00\b|\d\.00\b',
            'whole': r'(?:no|without|zero) (?:decimals?|cents|decimal places|fractions?)|whole (?:shillings?|units?|francs?|numbers?|amounts?|kwacha|kobo)|plain number|sans d[ée]cimales?|nombre entier'}
# “In minor-unit-free form”, “2000 is MWK 2,000, not 2,000 tambala”: these name cents to say that there are none.
_NO_CENTS = re.compile(r'(?i)\b(?:minor|sub)[- ]?units?[- ]free\b|\bfree of (?:minor|sub)[- ]?units?\b')
_NOT_CENTS = re.compile(r'(?i)\b(?:not|never|and not|rather than|instead of) (?:in |as |an? )?(?:[A-Z]{3} )?(?:[\d., ]+)?(?:cents?|minor units?|centimes?|kobo|pesewas?|ngwee|thebe|tambala)\b')
_AMOUNT = re.compile(r'(?i)\b(?:amounts?|montants?|sums?|prices?|values?|fees?|totals?|money|balance|solde|\w*(?:amount|amt|montant)\w*)\b')


def _amount_unit(text):
    if not _AMOUNT.search(text):
        return None
    free = bool(_NO_CENTS.search(text))
    text = _NOT_CENTS.sub(' ', _NO_CENTS.sub(' ', text))
    found = {name for name, pattern in _UNIT_OF.items() if re.search(rf'(?i)(?:\b|(?<=\W))(?:{pattern})', text)} | ({'whole'} if free else set())
    return frozenset({'whole'} if {'whole', 'minor'} <= found and re.search(r'(?i)(?:no|without) cents', text) else found) or None


_MONEY_NAMES = {'kenyan? shillings?': 'KES', 'ugandan? shillings?': 'UGX', 'tanzanian? shillings?': 'TZS', 'rwandan? francs?|francs? rwandais': 'RWF', 'congolese francs?|francs? congolais': 'CDF', 'zambian? kwacha': 'ZMW',
                'malawian? kwacha': 'MWK', '(?:nigerian? )?naira': 'NGN', 'us dollars?|united states dollars?|dollars? am[ée]ricains?': 'USD', 'malagasy ariary|ariary': 'MGA', 'cfa francs?|francs? cfa|fcfa': 'XAF/XOF', 'seychell\\w+ rupees?': 'SCR'}


def _currency(text):
    if re.search(r'(?i)\b(?:e\.?g\.?|for example|such as|par exemple|ex\s*:)', text) or not re.search(r'(?i)currenc|devise|monnaie|amount|montant|\bccy\b|\bpaid in\b|\bprices?\b', text):
        return None  # An example is no statement.
    return frozenset({code for code in re.findall(r'\b[A-Z]{3}\b', text) if code in CURRENCIES} | {code for name, code in _MONEY_NAMES.items() if re.search(rf'(?i)\b(?:{name})\b', text)}) or None


_PATTERN = re.compile(r"(?<![\w/])(?:[yYa]{2,4}|[dDj]{1,2}|[M]{2,3})(?:[-/. ]?'?(?:[yYa]{2,4}|[dDj]{1,2}|[M]{2,3}))+(?:[T' _-]*[Hh]{2}[:h.]?[mM]{2}(?:[:.]?[sS]{2}(?:[.,]?[sS]{3})?)?)?(?:'?[zZX]{1,3}'?)?(?!\w)")


def _date_format(text):
    found = {re.sub(r"[T' ]+", ' ', one).strip().lower().replace('j', 'd').replace('a', 'y') for one in _PATTERN.findall(text) if len(set(one.lower()) & set('ydmja')) >= 3 and len(re.sub(r'\W', '', one)) >= 6}
    found |= {'iso 8601'} if re.search(r'(?i)\biso[- ]?8601\b|\brfc[- ]?3339\b', text) else set()
    found |= {'epoch'} if re.search(r'(?i)\b(?:unix|epoch)\b(?: time\w*)?|milliseconds since|seconds since', text) else set()
    return frozenset(found) or None


def _timezone(text):
    if not re.search(r'(?i)\btimes?\b|time ?zone|\bdates?\b|heures?|fuseau|timestamp|horodatage|\bstamps?\b', text):
        return None
    found = set(re.findall(r'\b(?:UTC|GMT|EAT|CAT|WAT|SAST)\b(?:\s?[+-]\s?\d{1,2}(?::?\d\d)?)?', text))
    found |= {'local time'} if re.search(r'(?i)\blocal time\b|heure locale', text) else set()
    return frozenset(re.sub(r'\s', '', one) for one in found) or None


_PHONE = re.compile(r'(?i)\b(?:msisdns?|phones?|mobiles?|telephones?|t[ée]l[ée]phones?|\w*(?:msisdn|phone|mobile)\w*|num[ée]ro mobile)\b')


def _msisdn(text):
    if not _PHONE.search(text):
        return None
    found = set()
    if re.search(r"(?i)\bwith(?: the)? (?:country|dial\w*) code|\bcountry code (?:first|included|\d{3})|international|including (?:the )?country|starts? with (?:\+?2\d\d)|\b2\d{2}[Xx*#]{4,}|format 2\d\d|avec (?:l')?indicatif|e\.?164|\b2\d{2,4}[Xx]{4,}", text):
        found.add('with the country code')
    if re.search(r'(?i)without (?:the )?(?:country|dial\w*) code|local format|national format|leading (?:0|zero)|starts? with (?:a )?(?:0|zero)|\b0[17][Xx*#]{6,}|\b07[Xx]+|sans (?:l\')?indicatif|format local', text):
        found.add('local')
    if re.search(r'(?i)\+2\d\d[Xx*#\d]|with (?:a |the )?(?:\+|plus)', text) and not re.search(r'(?i)without (?:a |the )?(?:\+|plus)|no (?:\+|plus)', text):
        found.add('with a plus')
    if not found and (digits := re.search(r'(?i)\b(\d{1,2}) digits\b', text)):
        found.add(f'{digits[1]} digits')
    return frozenset(found) or None


_WAYS = {'OAuth 2.0': r'oauth\s?2?|client[_ ]credentials|access token', 'bearer token': r'bearer|jeton d.acc[èe]s', 'basic authentication': r'basic auth\w*|\bbasic\b(?=.{0,20}(?:base64|header|encoded))', 'API key': r'api[-_ ]?key|x-api-key|cl[ée] api|subscription[- ]key',
         'signature': r'hmac|sha-?(?:256|512)|\bsign(?:ed|ature|ing)\b|signature|signé', 'client certificate': r'mutual tls|mtls|client certificates?|two[- ]way (?:ssl|tls)|certificat client',
         'user name and password': r'user ?name and (?:a )?password|login and password|nom d.utilisateur et mot de passe|identifiants'}


def _authentication(text):
    if not re.search(r"(?i)auth|header|token|\bsign|\bkeys?\b|password|certificat|credential|secur|jeton|cl[ée]\b|mot de passe|hmac", text):
        return None
    return frozenset(name for name, pattern in _WAYS.items() if re.search(rf'(?i)\b(?:{pattern})', text)) or None


_DUPLICATE = re.compile(r"(?i)\bduplicat\w+|\bidempoten\w+|\balready (?:been )?(?:processed|paid|posted|exists?|used|received|treated|sent|recorded|settled)|\b(?:same|identical) (?:\w+ ){0,3}(?:reference|id|key|number|request|transaction|message)\b[^.]{0,60}\b(?:again|twice|second|repeat\w*|reject\w*|refus\w*|returns?|only once|return\w*)"
                       r"|\b(?:sent|processed|posted|paid) (?:twice|only once|again)\b|\bdoublons?\b|d[ée]j[àa] (?:trait|pay|enregistr|utilis|re[cç]u)\w*|m[êe]me r[ée]f[ée]rence|\bdeux fois\b")
_REVERSAL = re.compile(r'(?i)\brevers(?:e[ds]?|als?|ing|ible)\b|\brefund\w*|\brolled? ?back\b|\brollback\b|\bcharge-?backs?\b|\bcancel\w*\b(?=[^.]{0,40}\b(?:payment|transaction|request|deposit|credit|order)\b)|\b(?:payment|transaction)s?\b[^.]{0,30}\bcancel\w*|\bvoid(?:ed|ing)?\b(?=[^.]{0,30}\b(?:payment|transaction)\b)|\bannul\w+|\brembours\w+|\bextourn\w+|\bestorn\w+')
_PENDING = re.compile(r"(?i)\bpending\b|\bin progress\b|\bin[- ]process\b|\bqueued?\b|\bnot (?:yet )?(?:final|known|settled|finished|decided)\b|\bstill (?:being |under |in )?(?:\w+ )?(?:process\w*|check\w*|open|work\w*|look\w*|wait\w*|running)|\bbeing (?:processed|checked|looked)|\bawaiting\b|\bwaiting (?:for|to)\b|\bwaits? for\b|\ben (?:cours|attente)\b|\bpas encore\b|\bpendente\b|\bem (?:curso|processamento|análise)\b|\binasubiri\b|\bunder (?:review|investigation)\b")
_OUTCOME = re.compile(r"(?i)status|state|statut|[ée]tat|result|code|outcome|payment|paiement|transaction|=|:|\|")


def _has(pattern, beside=None):
    return lambda text: frozenset({'said'}) if pattern.search(text) and (beside is None or beside.search(text)) else None


_SECONDS = re.compile(r'(?i)(\d{1,4})\s*(?:-\s*)?(seconds?|secs?|s\b|secondes?|minutes?|mins?\b|ms\b|milliseconds?)')


_NO_USE = re.compile(r'(?i)\b(?:not|never|cannot|won.t|no)\b[^.]{0,30}\b(?:on|by|with|after) (?:a )?retry\w*')  # “This will not resolve on retry” is about one error.
_SCREEN = re.compile(r'“[^”]*”|"[^"]*"')  # What a customer reads: “Please try again shortly.”


def _timeout(text):
    text = _SCREEN.sub(' ', _NO_USE.sub(' ', text))
    waits, again = re.search(r"(?i)\btime[- ]?outs?\b|\btimes? out\b|\btimed out\b|\bno (?:answer|response|reply)\b|\bwait\w* (?:up to |at least |for |no longer than )?\d+|\b(?:answer|respon|repl|request|call)\w*\b[^.]{0,40}\bwithin \d+ ?(?:s|sec\w*|min\w*)\b|d[ée]lai (?:d.attente|maximum|d.expiration)|expire apr[èe]s|sans r[ée]ponse", text), \
        re.search(r"(?i)\bretr(?:y|ies|ied|ying)\b|\btry again\b|\bsend (?:it |the (?:same )?(?:request|message) )?again\b|\bresen[dt]\w*|\brepeat (?:the )?(?:request|call|message)|r[ée]essa\w+|nouvelle tentative|renvoy\w+|\bquery (?:the )?(?:\w+ )?(?:after|every)", text)
    if not waits and not again:
        return None
    found = {'retry'} if again else set()
    if waits:
        found |= {f'{int(number) * (60 if unit.lower().startswith("min") else 1) / (1000 if unit.lower().startswith(("ms", "milli")) else 1):g} s' for number, unit in _SECONDS.findall(text)} or {'time-out'}
    return frozenset(found)


def _apart(one, other):
    return not one & other


def _other_unit(one, other):
    return len(one) == len(other) == 1 and one != other


def _other_time(one, other):
    seconds = [{part for part in side if part.endswith(' s')} for side in (one, other)]
    return all(seconds) and not seconds[0] & seconds[1]


def _other_phone(one, other):
    return ('local' in one) != ('local' in other) and bool(one | other >= {'local', 'with the country code'}) and not (one >= {'local', 'with the country code'} or other >= {'local', 'with the country code'})


TOPICS = [
    Topic('amount_unit', 'amount unit decimals cents minor units whole shillings decimal places francs montant décimales centimes unité', _amount_unit, 'Is the amount sent in whole units, with two decimals, or in cents?', _other_unit),
    Topic('currency', 'currency of the amounts iso code shillings francs all amounts are in devise monnaie des montants', _currency, 'Which currency are the amounts in, and can a request use another one?', _apart),
    Topic('date_format', 'date format pattern time stamp iso year month day hour minute format de la date heure', _date_format, 'How are dates written, for example yyyy-MM-dd?', _apart, True),
    Topic('timezone', 'time zone utc gmt local time offset hour fuseau horaire heure locale', _timezone, 'In which time zone are dates and times?', _apart),
    Topic('msisdn_format', 'phone number msisdn mobile format country code international local digits prefix plus numéro de téléphone indicatif', _msisdn, 'How is the phone number written: with the country code (2567…), with a plus, or in the local form (07…)?', _other_phone),
    Topic('authentication', 'authentication authorization header token api key signature password certificate oauth basic bearer security authentification jeton clé', _authentication, 'How does a request prove who sends it: a token, a key, a signature or a certificate?'),
    Topic('duplicate_handling', 'duplicate request same reference twice again already processed idempotent rejected unique doublon même référence déjà traité', _has(_DUPLICATE), 'What happens when the same reference is sent twice: is it refused, or is the first answer given again?'),
    Topic('timeout_retry', 'timeout seconds wait no response retry again resend delay délai attente réessayer', _timeout, 'After how many seconds may we stop waiting, and may the same request then be sent again?', _other_time),
    Topic('pending_status', 'pending in progress processing not final yet status state waiting queued check later en cours en attente statut', _has(_PENDING, _OUTCOME), 'Can a payment stay pending? Which value says so, and how do we learn how it ended?'),
    Topic('reversal', 'reversal reverse refund cancel payment transaction money back rollback annulation remboursement', _has(_REVERSAL), 'Can a payment be reversed, and how is that asked for?'),
]

HOLDS_OF = {topic.name: topic.holds for topic in TOPICS}
_known = [Counter(_in_text(topic.about)) for topic in TOPICS]
_rare = {word: math.log((1 + len(TOPICS)) / (1 + sum(word in one for one in _known))) + .3 for one in _known for word in one}


def _vector(words):
    found = {word: _rare[word] for word in words if word in _rare}
    size = math.sqrt(sum(value * value for value in found.values()))
    return {word: value / size for word, value in found.items()} if size else {}


for _topic, _words in zip(TOPICS, _known):
    _topic.vector = _vector(_words)


def _near(topic, vector):
    return sum(value * topic.vector.get(word, 0) for word, value in vector.items())


# ---------------------------------------------------------------- answers

_PEOPLE = [(re.compile(r'(?<![\w+])\+?2\d{11}(?!\d)|(?<!\w)0[17]\d{8}(?!\d)'), 'REDACTED'), (re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+'), 'REDACTED'),
           (re.compile(r'(?<![\w.-])(?!20[0-4]\d(?:0[1-9]|1[0-2])[0-3]\d)\d{9,19}(?![\w-])'), 'REDACTED')]
_SECRET_ROW = re.compile(r'(?i)^([\w.\[\]-]+)( \|.*)$')


def safe(text):
    """A quote without passwords, tokens, keys and PINs, and without the numbers and addresses of customers. The rest is word for word what stands there."""
    text = redact_text(text)
    text = re.sub(r'(?i)\b(password|passwd|pwd|passcode|secret|pin|mpin|otp|api[-_ ]?key|token|mot de passe|code secret)(\s+(?:is|=|est|:)\s+)(?!(?:sent|required|needed|valid|a|an|the|not|in|of|your|encrypted|optional|mandatory|used|given|always|generated|issued|obtained|envoy\w+|obligatoire)\b)["“\']?[^\s"”\',;]{3,}', r'\1\2REDACTED', text)
    row = _SECRET_ROW.match(text)
    if row and SECRET.match(row[1].split('.')[-1]):
        # The example of a field that holds a secret.
        text = ' | '.join(cell if index == 0 or ' ' in cell or not re.search(r'\d|[a-z][A-Z]|\W', cell) else 'REDACTED' for index, cell in enumerate(text.split(' | ')))
    for pattern, instead in _PEOPLE:
        text = pattern.sub(instead, text)
    return text


_CALLBACK = re.compile(r'(?i)\b(?:call-?backs?|web-?hooks?|notifications?|ipn)\b')
# What makes one statement about waiting and sending again worth more than another.
_HOW = re.compile(r'(?i)\bback-?off\b|\bsafe to retry\b|\bdo not (?:retry|resend)|\bmust not (?:retry|resend)|\b(?:up to|at most|maximum of|max\.?) \w+ (?:times|retries|attempts)|\b\d+ ?(?:s|sec\w*|min\w*)\b')
_ONE_ERROR = re.compile(r'(?i)\b40[0-9]\b|\b42[0-9]\b|\btokens?\b|\bcredentials?\b')


@dataclass
class _Found:
    passage: Passage
    says: frozenset
    sure: float


def search(topic, name, found, vectors):
    """[the passages that answer a topic for an API, the likeliest first]."""
    out = []
    for at, one in enumerate(found):
        if one.of and name not in one.of or not one.of and _ELSEWHERE.search(one.heading) or DUTY.match(one.text):
            continue
        near = _near(topic, vectors[at])
        if near < .12:
            continue
        says = topic.holds(one.text)
        if says:
            # A value in a list, “POSTED, PENDING or REVERSED”, says that there is such a thing, and little else.
            only_named = topic.name == 'reversal' and not re.search(r'(?-i:[a-z])', _REVERSAL.search(one.text)[0])
            how = (.1 if _HOW.search(one.text) else 0) - (.15 if _ONE_ERROR.search(one.text) else 0) if topic.name == 'timeout_retry' else 0
            out.append(_Found(one, says, min(.95, how + .6 + .3 * min(near / .6, 1) + (.05 if one.of else 0) - (.2 if only_named else 0) - (.15 if _LESS.search(one.heading) and not one.of else 0))))
    # What stands at the API itself comes before what is said for all of them.
    return sorted(out, key=lambda hit: (not hit.passage.of, -round(hit.sure, 2), hit.passage.page or 0))


def answer(topic, hits):
    """The entry of one topic: STATED with its quote, NOT_FOUND, or all statements that contradict each other."""
    if not hits:
        return {'topic': topic.name, 'status': NOT_FOUND, 'page': None, 'quote': None, 'confidence': 0.0}
    said = lambda hit: {'page': hit.passage.page, 'quote': safe(quote(hit.passage.text)), 'heading': hit.passage.heading or None}
    best = hits[0]
    if topic.clash:
        about = lambda hit: hit.passage.field.lower()
        against = [hit for hit in hits[1:] if topic.clash(best.says, hit.says) and (about(hit) == about(best) if topic.same_field or about(hit) and about(best) else True)]
        if against:
            shown, seen = [], set()
            for hit in [best, *against]:
                if hit.says not in seen:
                    seen.add(hit.says)
                    shown.append(said(hit))
            return {'topic': topic.name, 'status': STATED, 'page': None, 'quote': None, 'confidence': round(min(.5, best.sure), 2), 'conflicts': shown[:4]}
    return {'topic': topic.name, 'status': STATED, **said(best), 'confidence': round(best.sure, 2)}


def _needs(item, preset=None):
    """Which topics matter for an API, so that it is worth asking the partner about them."""
    record = item.get('request') or {}
    from app.transformations.workbench import leaves, normalize
    try:
        fields = [(tuple(p for p in path if not isinstance(p, int)), value) for path, value in leaves(normalize(record['payload'], record['format']))] if record else []
    except (KeyError, ValueError, TypeError):
        fields = []
    part = {roles.role(path, value)[0] for path, value in fields if path}
    dates = [value for path, value in fields if path and (kind_of(value, path) == 'date' or roles.role(path, value)[0] == 'date')]
    pays = 'ProcessTxn' in (preset, item.get('preset'))
    wanted = {'authentication'}
    if 'amount' in part:
        whole = [str(value) for path, value in fields if roles.role(path, value)[0] == 'amount']
        wanted |= {'amount_unit'} if not any(re.fullmatch(r'\d+\.\d\d', value) for value in whole) else set()  # 1500.00 shows it.
        wanted |= {'currency'} if 'currency' not in part else set()
    # 256772000000 and +256… show the country code. A shorter one leaves open whether the partner takes the long form as well.
    shown = [str(value) for path, value in fields if path and roles.role(path, value)[0] == 'phone']
    wanted |= {'msisdn_format'} if 'phone' in part and not all(re.fullmatch(r'\+?[1-9]\d{10,13}', value) for value in shown) else set()
    wanted |= {'date_format'} if dates and all(value in ('', None) for value in dates) else set()
    wanted |= {'duplicate_handling', 'pending_status', 'timeout_retry', 'reversal'} if pays else set()
    if _CALLBACK.search(item.get('name') or ''):
        wanted -= {'pending_status', 'reversal'}  # It says how a payment ended.
    return wanted


_PROVES = re.compile(r'(?i)(?:pass(?:word|wd|code)?|pwd|api_?key|secret(?:_?key)?|signature|hash|checksum|token|motdepasse)$')
_OF_THE_CUSTOMER = re.compile(r'(?i)\bcustomer|\bsubscriber|\bclient(?!_| id| secret)|\bpayer|\bnew\b|\breturn|\bresponse\b|\bone[- ]time\b')


def _signs_in(found):
    """The row of the password or the signature that every request carries: “PASSWORD | request | Required | Integration password”."""
    row = next((one for one in found if one.field and _PROVES.search(one.field.split('.')[-1]) and ' | ' in one.text and not _OF_THE_CUSTOMER.search(one.text)), None)
    return _Found(row, frozenset({'in the request'}), .75) if row else None


def _in_its_fields(item, found):
    """“status is one of PENDING, SUCCESS or FAILED” can stand at another API, and explain the answer of this one as well."""
    record = item.get('response') or {}
    for row in record.get('fields') or []:
        said = row.get('evidence') or ''
        if said and _PENDING.search(said) and roles.words(row['name']) and set(roles.words(row['name'])) & {'status', 'state', 'result', 'statut', 'etat', 'estado', 'phase', 'stage'}:
            key = _key(said)[:60]
            there = next((one for one in found if key and key in ''.join(one.lines) or key and _key(one.text).startswith(key)), None)
            return _Found(Passage(quote(said), there.heading if there else '', there.page if there else record.get('page') or item.get('page')), frozenset({'said'}), .8)
    return None


def read(result, planned=None):
    """Puts 'facts' into each API of a document, and returns the questions that are left for the partner: [{topic, question, operations}].

    planned: {name of an API: the standard API that it is}. Only for those is something asked."""
    found = list(getattr(result, 'passages', ()))
    operations = result['operations']
    if not found:
        found = of_contract(operations)
    placed(found, operations)
    # What is said about the callback is not said about the calls that we make.
    calls_back = frozenset(item['name'] for item in operations if _CALLBACK.search(item['name']))
    for one in found:
        if calls_back and not one.of and not _ELSEWHERE.search(one.heading) and _CALLBACK.search(one.text) and not _CALLBACK.search(' '.join(item['name'] for item in operations if item['name'] not in calls_back)):
            one.of = calls_back
    vectors = [_vector(set(_in_text(one.text))) for one in found]
    general = [at for at, one in enumerate(found) if not one.of]
    own = {}
    for at, one in enumerate(found):
        for name in one.of:
            own.setdefault(name, []).append(at)
    questions, for_all = {}, {topic.name: search(topic, '', [found[at] for at in general], [vectors[at] for at in general]) for topic in TOPICS}
    for item in operations:
        mine = own.get(item['name'], [])
        here, item['facts'] = ([found[at] for at in mine], [vectors[at] for at in mine]), []
        wanted = _needs(item, (planned or {}).get(item['name'])) if not planned or item['name'] in planned else set()
        for topic in TOPICS:
            # What only reads cannot be done twice.
            hits = [*search(topic, item['name'], *here), *(for_all[topic.name] if topic.name != 'duplicate_handling' or item.get('method') != 'GET' else [])]
            if not hits and topic.name == 'pending_status' and (one := _in_its_fields(item, found)):
                hits = [one]
            if not hits and topic.name == 'authentication' and not item.get('headers') and (one := _signs_in(here[0])):
                hits = [one]
            entry = answer(topic, hits)
            if entry['status'] == NOT_FOUND and topic.name == 'authentication' and item.get('headers') and any(re.search(r'(?i)auth|token|key|sign', h['name']) for h in item['headers']):
                entry = {**entry, 'status': STATED, 'page': item.get('page'), 'quote': safe(', '.join(h['name'] for h in item['headers'] if re.search(r'(?i)auth|token|key|sign', h['name']))), 'confidence': .7}  # Its table of headers says so.
            item['facts'].append(entry)
            if topic.name in wanted and (entry['status'] == NOT_FOUND or entry.get('conflicts')):
                asks = questions.setdefault(topic.name, {'topic': topic.name, 'question': topic.question, 'operations': []})
                asks['operations'].append(item['name'])
    for topic in TOPICS:
        if topic.name in questions:
            clash = next((entry for item in operations for entry in item['facts'] if entry['topic'] == topic.name and entry.get('conflicts')), None)
            if clash:
                pages = [str(one['page']) for one in clash['conflicts'] if one['page']]
                questions[topic.name]['question'] = f"The document says different things{' on pages ' + ' and '.join(pages[:2]) if len(set(pages)) > 1 else ''}. {topic.question}"
    return [questions[topic.name] for topic in TOPICS if topic.name in questions]
