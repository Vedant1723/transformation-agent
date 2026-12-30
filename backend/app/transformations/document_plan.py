"""A mapping plan for a partner document, built to the rules of prompts/document_plan.md.

The same rules are applied here, by fixed code, so the plan is grounded by construction:
every operation, rule and result code carries an exact quote from the document, nothing is
guessed, secrets are replaced with "REDACTED", and the prompt's final check runs last. The
final check (`check`) also validates a plan written by a model from that prompt.
"""
import copy
import functools
import json
import re
from pathlib import Path
from types import SimpleNamespace

from lxml import etree

from app.transformations import billing_terms, document_codes, document_sections, document_shared, matching, purpose, reply_outcome
from app.transformations.document_parser import canonical
from app.transformations.field_reader import reader
from app.transformations.languages import english
from app.transformations.meaning import SUCCESS_WORDS, words
from app.transformations.structure import ALIASES, local_name, of_another, opposite
from app.transformations.workbench import leaves, normalize, path_name

PROMPT = Path(__file__).with_name('prompts') / 'document_plan.md'
CATEGORIES = ('LOOKUP', 'PROCESS_TRANSACTION', 'CREATE_ACCOUNT')

# The sentence is about the operation itself: "This API ...", "The service allows ...", "It is used to ...", "Used for ...".
CALL = r"(?:api|end-?point|(?:web ?)?service|method|operation|function|request|call|resource|interface|url|message)"
ABOUT_IT = re.compile(r"(?i)\b(?:this|following|above|below)\s+(?:[\w-]+\s+){0,2}?" + CALL + r"s?\b|"
                      r"^\W*(?:the |an? )?(?:[\w-]+\s+){0,3}?" + CALL + r"\s+(?:is|are|will|can|shall|should|must|may|to|for|that|which|used?|[a-z]+s)\b|"
                      r"^\W*(?:it\b|(?:is |to be )?used? (?:to|for|by|when)\b)")
# Labels. After "Request", "Fields" or "Response codes" come details; "Method", "URL" and "POST" only say how to call it.
EXPLAINS = re.compile(r'(?i)(?:(?:short|brief|general|api|service|method|operation|functional) )?(?:description|purpose|summary|overview|objective|function(?:ality)?|usage|definition|about|introduction)')
SECTION = (r'apis?|services?|end-?points?|operations?|methods?|functions?|calls?|requests?|responses?|parameters?|params?|samples?|examples?|payloads?|body|headers?|fields?|json|xml|'
           r'success(?:ful)?|errors?|failures?|failed')
HOW = SECTION + (r'|types?|descriptions?|details|inputs?|outputs?|codes?|formats?|tables?|lists?|mandatory|optional|required|https?|rest|soap|post|get|put|patch|delete|url|uri|path|verb|names?|'
                 r'values?|keys?|versions?|protocols?|ports?|environments?|content|results?|status|data|the|of|for|and|is|are|as|with|follows|following|below|query|string')
DETAILS = re.compile(r'(?i)\b(?:requests?(?! (?:method|url|uri|type|path))|responses?|inputs?|outputs?|param\w*|fields?|headers?|samples?|examples?|payloads?|body|errors?|failures?|codes?|results?|query)\b')
# Lines of a program say nothing about the API that they call.
CODE = re.compile(r'''=>|\(\)|;\s*$|^\s*(?:const|let|var|import|from|def|class|return|await|async|public|private|function|try|catch|echo|print\w*|\$\w+)\b.*[=({;]|^\s*\$?\w+(?:\.\w+)*\s*=\s|\w\(['"]?\s*$|::''')
SECRET = re.compile(r'(?i)^(?:pass(?:word|wd)?|pwd|secret|.*token|api[-_]?key|apikey|access[-_]?key|private[-_]?key|client[-_]?secret|'
                    r'signature|pin|mpin|otp|cvv2?|authorization|credentials?|x-api-key)$')
AUTH = re.compile(r'(?i)\b(?:bearer|basic auth\w*|oauth\w*|api[- ]key|x-api-key|authori[sz]ation|access token|client[- ]credentials|hmac|signature|signed)\b')
CRYPTO = re.compile(r'(?i)\b(?:encrypt\w*|decrypt\w*|aes|rsa|pgp|tls|ssl certificate|mutual tls|mtls|cipher\w*|sha-?\d+|md5|hash\w*)\b')
FIXED = re.compile(r'(?i)(?<![=\w-])(?P<word>(?:fixed|constant|static|hard-?coded|always)(?P<value_said> value)?|toujours|sempre|(?P<other>valeur (?:fixe|constante)|valor (?:fijo|fixo|constante)))\b'
                   r'(?P<link>(?:\s*(?:=|:|-|,)\s*|\s+(?:to|as|is|be|of|equals?|sends?|sent|set to|pass|use|envoyer|égal à|enviar)\b){0,3})\s*'
                   r'(?:(?P<quote>["“\'`‘])(?P<quoted>[^"”\'`’\n]{1,40})["”\'`’]|(?P<bare>[A-Za-z0-9_][A-Za-z0-9_.:/+-]{0,39}))')
UNITS = re.compile(r'(?i)[\s-]*(?:digits?|char(?:acter)?s?|letters?|bytes?|numbers?|numeric|alphanumeric|places|positions?|decimals?|days?|hours?|minutes?|seconds?|months?|years?|%|percent|chiffres?|caract[èe]res?|d[íi]gitos?|times|or|to|-)\b')
# "It is always set" says when a field comes, and not what is in it.
NO_VALUE = set("""set present required needed necessary available sent returned provided populated included given filled mandatory unique empty blank null optional used valid visible enabled positive
the a an in on at of for from by with and or not one per same new string number integer text value be is requis obligatoire présent obrigatório presente""".split())


# ---------------------------------------------------------------- text, quotes and secrets

def plain(text):
    return re.sub(r'\s+', ' ', str(text or '')).strip()


def redact_text(text):
    """Secrets written in prose or examples: tokens after Bearer/Basic, key=value pairs, long opaque strings."""
    # In a header or between quotes, whatever follows is one.
    text = re.sub(r'(?i)(["\']|\bauthorization\W{1,6}(?:value\W{1,6})?)(bearer|basic)\s+(?!(?:tokens?|auth\w*|scheme|credentials?)\b)[A-Za-z0-9._~+/=-]{3,}', r'\1\2 REDACTED', str(text or ''))
    # What follows Bearer or Basic is a credential, unless it is one of the words people write about them.
    text = re.sub(r'(?i)\b(bearer|basic)\s+(?!(?:tokens?|auth\w*|scheme|credentials?|header|access|http|over|in|with|and|or|the|a|an)\b)'
                  r'(?=(?-i:\S*(?:\d|[a-z][A-Z]|=|[A-Z]{2}[a-z]|\.\w))|[a-z]{16})[A-Za-z0-9._~+/=-]{3,}', r'\1 REDACTED', text)
    text = re.sub(r'(?i)\b(password|passwd|pwd|secret|token|api[-_ ]?key|apikey|client[-_ ]?secret|pin|mpin|otp)(["\']?\s*[:=]\s*["\']?)([^\s"\',;&}<]{3,})',
                  r'\1\2REDACTED', text)
    # Names of functions can be as long as a key, but only a key has digits in it.
    return re.sub(r'[A-Za-z0-9+/_-]{32,}={0,2}', lambda m: 'REDACTED' if re.search(r'\d', m[0]) else m[0], text)


def redact(value):
    """A sample with every password, token, key and PIN replaced; the structure and names stay."""
    if isinstance(value, str) and value.lstrip().startswith('<'):
        try:
            root = etree.fromstring(value.strip().encode(), etree.XMLParser(resolve_entities=False, no_network=True))
        except etree.XMLSyntaxError:
            return redact_text(value)
        for node in root.iter():
            if isinstance(node.tag, str) and SECRET.match(etree.QName(node).localname) and len(node) == 0 and (node.text or '').strip():
                node.text = 'REDACTED'
            for key in list(node.attrib):
                if SECRET.match(etree.QName(key).localname):
                    node.attrib[key] = 'REDACTED'
        return etree.tostring(root, encoding='unicode')

    def walk(node, secret=False):
        if isinstance(node, dict):
            return {k: walk(v, secret or bool(SECRET.match(str(k)))) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, secret) for v in node]
        if secret and node not in (None, '', 0, False):
            return 'REDACTED'
        return redact_text(node) if isinstance(node, str) else node
    return walk(copy.deepcopy(value))


HEADING = 200  # Characters: nothing longer is a heading.


def bare(text, words=SECTION):
    """A heading without its number and without words that every section has: "4.3 Confirm Payment Request:" is "confirm payment"."""
    text = re.sub(r'(?i)^\s*(?:section |step )?\d+(?:\.\d+)*[.)]?\s+', '', str(text))
    return ' '.join(re.findall(r'\w+', re.sub(rf'(?i)\b(?:{words})\b', ' ', text).lower()))


# "Checks whether the account of a member is": prose that a narrow column breaks.
PROSE = re.compile(r"\W*[A-ZÀ-Ý]?[a-zà-ÿ'’]+(?: [a-zà-ÿ'’,-]+){2,}")


def sentences(lines, name):
    """Prose only: not the heading, not samples, not field-table rows."""
    title = bare(name)
    # A PDF gives each printed line on its own. A long line that does not end a sentence wraps onto the next one.
    # Only the last printed line is looked at, so the time grows with the text and not with its square.
    joined, length = [], 0
    for row in '\n'.join(str(l or '') for l in lines).splitlines():
        last = joined[-1][-1] if joined else ''
        wraps = (length >= 50 or length >= 20 and re.match(r'\s*[a-zà-ÿ]', row) and PROSE.match(joined[-1][0])) and ' | ' not in last and ' | ' not in row and not last.rstrip().endswith(('.', '!', '?', ':', '|', '}', ']')) \
            and re.match(r'\s*[A-Za-zÀ-ÿ(]', row) and not re.match(r'\s*[A-Z][\w ]{0,40}:', row) \
            and not (len(joined[-1]) == 1 and len(last) <= HEADING and (bare(last) == title or re.match(r'\s*(?:GET|POST|PUT|PATCH|DELETE)\s+\S', last)))
        if wraps:
            joined[-1].append(row.strip())
            length += len(row)
        else:
            joined.append([row])
            length = len(row)
    for rows in joined:
        for piece in re.split(r'(?<=[.!?])\s+', ' '.join(row.rstrip() for row in rows)):
            piece = piece.strip(' \t-•*–')
            # “To buy units, send a POST to https://…” says what it is for before it says where.
            aim = re.match(r'(?i)((?:in order )?to [a-z]{3,} [^,{}<>]{3,90}, .*?)\s*https?://|(pour [a-zà-ÿ]{3,} [^,{}<>]{3,90}, .*?)\s*https?://', piece)
            piece = (aim[1] or aim[2]) if aim else piece
            # The prompt forbids judging by name, URL or method, so lines that only give those are not read.
            if len(piece) < 8 or len(piece) <= HEADING and bare(piece) in ('', title) or ' | ' in piece or CODE.search(piece) or re.match(r'\s*[{}<\["]', piece) or re.search(r'[{}<>]', piece) \
                    or re.search(r'(?i)https?://|^\s*curl\b|^\s*(?:(?:api|service|operation|http) )?(?:url|uri|endpoint|method|path|name)\s*(?:[:|=-]|/|$|(?:get|post|put|patch|delete)\b(?! \w+ \w+))', piece) \
                    or re.search(r'\b(?:GET|POST|PUT|PATCH|DELETE)\s+/', piece) or re.match(r'\s*(?:HTTP/\d|(?:[A-Z][a-z]+(?:-[A-Z]\w*)+|Host|Accept|Date|Authorization|Cookie|SOAPAction|x-[\w-]+)\s*:)', piece):
                continue
            yield piece



def describes(lines, name):
    """Sentences that say what an operation does: labelled lines about security or headers say how to call it."""
    for piece in sentences(lines, name):
        if document_sections.DUTY.match(piece) or re.match(r'(?i)\W*[\w.-]{1,40}["”’`]?\s+(?:means?|stands for|signifies|indicates?|is (?:either|one of|yes|no|true|false))\b', piece):
            continue  # A duty of somebody, or what a value stands for.
        if re.match(r'(?i)\W*(?:(?:authentication|authori[sz]ation|security|encryption|signing|headers?|notes?|important|warning|tips?|nb)\s*[:-]|(?:requires?|expects?|expected|needs?)\b)', piece):
            continue
        if re.match(r'(?i)\W*(?:returns?|responds? with|answers? with|gives?|throws?|fails with)\s+(?:an? |the )?(?:http\s)?(?:status\s)?(?:code\s)?\W?[1-5]\d\d\b(?!\s*\d)', piece):
            continue  # "Returns 409 if the account has payments" is about an error.
        yield piece


def quote(text, limit=200):
    """A short quote that is still exact: a whole sentence, or its start up to a word boundary."""
    text = plain(text)
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(' ', 1)[0]
    return cut if len(cut) > 40 else text[:limit]


def in_document(evidence, document):
    return bool(evidence) and plain(evidence) in document


def exact(evidence, document):
    """The part of a quote that the document has in one piece: a summary and a description that were read as one sentence can stand apart in it."""
    if not evidence or in_document(evidence, document):
        return evidence
    said, low = plain(evidence).split(' '), 0
    high = len(said)
    while low < high:
        middle = (low + high + 1) // 2
        low, high = (middle, high) if ' '.join(said[:middle]) in document else (low, middle - 1)
    return ' '.join(said[:low]) if low >= 5 else evidence


# ---------------------------------------------------------------- what an operation does

def described(lines, name):
    """(text under a "Description" label, text before the request and response, text after them), as lists of lines.
    Samples, tables, field lists, codes, URLs and methods are in none of them: they show how to call it, not what it does."""
    labelled, lead, rest = [], [], []
    part, opened, column = lead, lead, False
    for line in '\n'.join(str(l or '') for l in lines).splitlines():
        text = line.strip(' \t-•*–')
        if not text or (name and bare(text) == bare(name) and bare(name)):
            continue
        split = re.match(r'([^:|]{1,40}?)\s*(?::|\||\s[-–—])\s+(.*)$', text)
        head, tail = (split[1].strip(), split[2].strip()) if split else (text.rstrip(' :'), '')
        written, head = head, english(head) if len(head) <= 60 else head
        if EXPLAINS.fullmatch(bare(head, 'the|of') if re.match(r'\d', head) else head) and not column:
            part = labelled
            if tail:
                labelled.append(tail)
            continue
        label = not bare(head, HOW) and not text.endswith('.')
        detail = label and bool(DETAILS.search(head))
        # "Parameter", "Type", "Description" on lines of their own are a table's column names.
        column = label and not tail and (detail or column or bool(re.fullmatch(r'(?i)types?|mandatory|optional|required|names?|values?|keys?', head)))
        field = bool(tail) and re.fullmatch(r'[A-Za-z_][\w.\[\]]*', written) and not (re.match(r'https?://|/', tail) and re.fullmatch(r'(?i)get|post|put|patch|delete|url|uri|endpoint|address|path', written)) and not re.fullmatch(r'(?i)notes?|important|authentication|authori[sz]ation|security|encryption|signing', head)
        if detail or field or re.match(r'[{}<\["]|(?i:curl)\b|\d{2,4}\s', text) or (' | ' in text and not label):
            part = opened = rest
        elif label or re.fullmatch(r'(?:GET|POST|PUT|PATCH|DELETE|HEAD)\s*:?\s+\S+', text):
            part = opened
        else:
            part.append(line)
    return labelled, lead, rest


def in_text(name, lines):
    return any(bare(line) == bare(name) for text in lines or [] for line in str(text or '').splitlines())


_SENT_BY_US = re.compile(r'(?i)\brequest\s*\([^()\n]{2,40}?(?:->|→|=>|\bto\b)\s*[^()\n]{0,30}\b(?:api|biller|partner|bank|merchant)\b[^()\n]{0,20}\)')


def understand(item, learned=None):
    """What an operation is for: {purpose, category, evidence, reason, basis, suggestion}.

    The description decides, and then the basis is "description". Only when it says nothing, the name, the fields and the address are
    read together, and the operation is used when they agree; otherwise they are only a suggestion.
    learned: what people said about operations like this one, as purpose.without_words() takes it.
    """
    result = lambda found, evidence, reason='', basis=('description',), suggestion=None: {
        'purpose': found, 'category': purpose.CATEGORY.get(found, 'UNCERTAIN'), 'evidence': evidence, 'reason': reason, 'basis': list(basis), 'suggestion': suggestion}
    # A second API with the same name was numbered here; the document writes the name without it.
    item = {**item, 'name': re.sub(r'\s\(\d{1,3}\)$', '', str(item.get('name') or ''))}
    # A callback is called by the partner, whatever happens in it.
    if purpose.is_callback(item['name']):
        sent = _SENT_BY_US.search(' '.join(str(line) for line in item.get('text') or []))
        if sent and purpose.by_fields(item.get('request'), item.get('response'))[0] == purpose.PAY:
            # “Request (Wallet -> Biller API)”: the partner calls it a callback, and it is us who tell him about the payment.
            return result(purpose.PAY, quote(sent[0]), '')
        return result(purpose.OTHER, None, 'The partner calls this one, we do not.', ('name',))
    labelled, lead, rest = described(item.get('text') or [], item['name'])
    if len(item['name'].split()) >= 4 and len(item['name']) < 90:
        # A specification names an API by a sentence that says what it does: “Opens a wallet account for the customer”.
        kinds, certain, opens = purpose.says(item['name'])
        if len(kinds) == 1 and certain and opens and re.match(r"[A-Z][a-z]+(?:s|es)\b", item['name']) and in_text(item['name'], item.get('text')):
            found = purpose.allowed(purpose.settle(next(iter(kinds)), item), item)
            return result(found, quote(item['name']), 'It does something else than our standard APIs.' if found == purpose.OTHER else '')
    for lines, about in ((labelled, False), (lead, False), (rest, True)):
        said = [(sentence, *purpose.says(sentence), bool(ABOUT_IT.search(english(sentence[:purpose.STATEMENT])))) for sentence in describes(lines, item['name'])]
        # Among the details, only a sentence about the operation itself can say what it does.
        said = [one for one in said if one[1] and (one[4] and one[2] or not about)]
        # The first sentence about the operation, before one about the bank or the customer, and a plain statement before a hint.
        said.sort(key=lambda one: (not one[2], not (one[3] or one[4])))
        if said:
            sentence, kinds, certain, opens, direct = said[0]
            sorts = {purpose.CATEGORY[kind] for kind in kinds}
            if not (opens or direct) and not labelled:
                # "Uses the ID from Create Transfer" mentions another operation. A clear name says more than such a sentence.
                named, points = purpose.by_name(purpose.name_words(item['name']))
                if points >= 2 and named not in kinds and (purpose.CATEGORY[named] not in sorts or named == purpose.UNDO) and named != purpose.ASKED:
                    continue
                if points >= 2 and named == purpose.TXN_STATUS and set(kinds) == {purpose.LOOKUP} and set(purpose.name_words(item['name'])) & (purpose.STATUS | {'poll', 'polling'}):
                    # “Get Payment Status”: the sentence says that something is read, and the name says what.
                    return result(purpose.allowed(named, item), quote(sentence))
            if not direct and not labelled:
                # A remark such as "Check the audit table for duplicates" does not outweigh a name and fields that agree on something else.
                named, points = purpose.by_name(purpose.name_words(item['name']))
                if points >= 2 and named not in kinds and purpose.CATEGORY[named] not in sorts and purpose.by_fields(item.get('request'), item.get('response'))[:2] == (named, 2):
                    continue
            if len(sorts) > 1 or sorts == {'LOOKUP'} and any(purpose.PAY in other[1] and other[2] and other[4] for other in said):
                return result(None, None, 'The document describes this operation in ways that fit more than one of our APIs.', suggestion=purpose.without_words(item, learned)[0])
            found = purpose.allowed(purpose.settle(next(iter(kinds)) if len(kinds) == 1 else purpose.ASKED, item), item)
            return result(found, quote(sentence), 'It does something else than our standard APIs.' if found == purpose.OTHER else '')
        if not about:
            # "Bill payment." or "Balance of the agent" names no action, but says enough. A clear name of the API says more.
            named, clear = purpose.by_name(purpose.name_words(item['name']))
            for sentence in describes(lines, item['name']):
                found, points = purpose.by_name(purpose.name_words(sentence)) if len(sentence.split()) <= 6 and not re.search(r'(?i)\w_\w|\b[1-5]\d\d\b|\b(?:please|contact|see|refer|below|above)\b', sentence) else (None, 0)
                if found and points and (clear < 2 or purpose.CATEGORY[found] == purpose.CATEGORY[named]):
                    return result(purpose.allowed(purpose.settle(found, item), item), quote(sentence), 'It does something else than our standard APIs.' if found == purpose.OTHER else '')
    found, sure, why, telling = purpose.without_words(item, learned)
    if found and sure:
        return result(found, None, 'It does something else than our standard APIs.' if found == purpose.OTHER else '', why)
    return result(None, None, 'The document does not say what this operation does.', why, found)


def classify(item):
    """(category, evidence, reason) of what the document says an operation does."""
    found = understand(item)
    return ('UNCERTAIN', None, 'The document does not say what this operation does.') if found['basis'] != ['description'] else (found['category'], found['evidence'], found['reason'])


def preset_purpose(preset):
    """What a standard API is for: ours by their name, the ones that people added by their name, keywords and request."""
    if preset['id'] in purpose.STANDARD:
        return preset['id']
    for text in [preset.get('name', '')] + (preset.get('keywords') or '').split('|'):
        found, points = purpose.by_name(purpose.name_words(text))
        if found and points:
            return purpose.settle(found, {'name': text, 'request': None, 'response': None})
    from app.transformations import contracts
    return {'lookup': purpose.LOOKUP, 'payment': purpose.PAY}.get(contracts.classify(preset.get('request'))['kind'])


def choose_preset(item, found, presets, purposes=None):
    """The standard API with the same purpose. One that people added for it comes before ours; None when nothing fits."""
    from app.services.presets import suggest
    if not found['purpose']:
        return None
    purposes = purposes or {key: preset_purpose(p) for key, p in presets.items()}
    category = purpose.CATEGORY[found['purpose']]
    ours = found['purpose'] if found['purpose'] in presets else None
    added = {key: p for key, p in presets.items() if key not in purpose.STANDARD
             and (purposes[key] == found['purpose'] if found['purpose'] in (purpose.UNDO, purpose.OTHER) else purpose.CATEGORY.get(purposes[key]) == category and purposes[key] != purpose.UNDO)}
    if added:
        # When it is called says little: "tariffs that can be bought" is about tariffs.
        job = purpose.NOT_ITS_JOB.sub(' ', english(found['evidence'] or '').lower())
        fitting = {**added, **({ours: presets[ours]} if ours else {})}
        chosen = suggest(job, fitting) or suggest(item['name'], fitting)
        if chosen in added:
            return chosen
    return ours


# ---------------------------------------------------------------- mapping

def fields(payload, fmt):
    """{name: path} of leaf fields, the first list item only."""
    try:
        return {path_name(path): path for path, _ in leaves(normalize(payload, fmt)) if path and not any(isinstance(p, int) and p > 0 for p in path)}
    except (ValueError, TypeError, RecursionError, etree.XMLSyntaxError):
        return {}


def in_list(path):
    return any(isinstance(p, int) for p in path)


# What the field reader finds in a description, by the names of billing_terms.
_READ_AS = {'phone': 'phone', 'account': 'account', 'amount': 'amount', 'amount due': 'amount due', 'currency': 'currency', 'reference': 'our reference', 'partner reference': 'partner reference', 'customer name': 'customer name', 'token': 'token',
            'result code': 'result code', 'result text': 'result text', 'note': 'note', 'date': 'payment time'}


@functools.lru_cache(maxsize=4096)
def described_concept(path, text, side='request'):
    """The billing concept that a field description names beyond doubt, such as "your unique transaction reference"."""
    if not text:
        return None
    part, chance = reader().read(path, text, '', '', side)[0]
    return _READ_AS.get(part) if chance >= .9 else None


@functools.lru_cache(maxsize=16384)
def _concept(path):
    found = billing_terms.concept(tuple(p for p in path if not isinstance(p, int)))
    return found[0] if found else None


@functools.lru_cache(maxsize=16384)
def _leaf(path):
    return canonical(local_name(str(path[-1])))


def concept_of(path, description=None, side='request'):
    return _concept(tuple(path)) or described_concept(tuple(path), description, side)


def match(target, targets_described, pool, pool_described, flag=False):
    """The one source that is clearly the same field, or None. Never a guess. flag: the target is true or false, so its meaning says nothing: "transfer all" is no amount."""
    leaf, listed = _leaf(tuple(target)), in_list(target)
    result = not listed and matching.is_result_code(tuple(target))  # Our "code" says how it went, and a product code does not.
    allowed = {n: p for n, p in pool.items() if in_list(p) == listed and not opposite(target, p) and (not result or matching.speaks_of_outcome(tuple(p))) and not matching.of_the_payment(tuple(p), list(map(tuple, pool.values())))}
    # The maximum amount is not the amount, and “name” or “code” alone is not the one of the biller.
    around = {w for p in target if not isinstance(p, int) for w in words(local_name(str(p)))}
    if around & {'maximum', 'minimum', 'max', 'min', 'limit'}:
        allowed = {n: p for n, p in allowed.items() if _concept(tuple(p)) != 'amount'}
    allowed = {n: p for n, p in allowed.items() if not of_another(target, p)}
    same = [n for n, p in allowed.items() if _leaf(tuple(p)) == leaf]
    if len(same) == 1:
        return same[0]
    if len(same) > 1:
        return None
    alias = [n for n, p in allowed.items() if _leaf(tuple(p)) in ALIASES.get(leaf, ())]
    if len(alias) == 1 and not (_concept(tuple(target)) == 'our reference' and billing_terms.from_before(targets_described.get(path_name(target)))):
        return alias[0]
    if flag:
        return None
    wanted = concept_of(target, targets_described.get(path_name(target)))
    if not wanted or wanted == 'our reference' and billing_terms.from_before(targets_described.get(path_name(target))):
        return None
    hits = [n for n, p in allowed.items() if concept_of(p, pool_described.get(n), 'response') == wanted]
    if not hits and wanted == 'amount due':
        # "amount: Amount to be paid" is what is due, because the document says so. An amount without such a description stays a question.
        hits = [n for n, p in allowed.items() if concept_of(p) == 'amount' and billing_terms.DUE.search(str(pool_described.get(n) or ''))]
    # Two fields with the same meaning is unclear, so neither is chosen.
    return hits[0] if len(hits) == 1 else None


def candidates(target, pool, description=None):
    """Fields that could fill an unmapped target, named in its review question so people can pick quickly."""
    wanted = concept_of(target, description)
    return [n for n, p in pool.items() if wanted and concept_of(p) == wanted and in_list(p) == in_list(target) and not opposite(target, p)][:4]


def fixed_in(description, row=None):
    """The one value that a description gives a field: Always "02", Fixed value: AIRTEL. '' when it speaks of something else, or when the field cannot hold it."""
    row = row or {}
    for found in FIXED.finditer(description or ''):
        word, bare = found['word'].lower(), (found['bare'] or '').rstrip('.:-/')
        value = (found['quoted'] or '').strip() or bare
        if not found['quoted']:
            code = bool(re.search(r'\d|_', value)) or len(value) > 1 and value.isupper() or value.lower() in ('true', 'false')
            ends = re.match(r'\s*(?:$|[.,;)\n])', description[found.end('bare') - len(found['bare']) + len(value):])
            # "11 = Static QR" and "a fixed office" name a kind of thing. A value is announced: fixed value X, static: X.
            announced = found['value_said'] or found['other'] or found['link'].strip() or word not in ('fixed', 'static', 'constant')
            if not value or not announced or not code and (not ends or value.lower() in NO_VALUE):
                continue
            if re.fullmatch(r'\d+-[a-z]+', value) or value.isdigit() and UNITS.match(description[found.end('bare'):]):
                continue  # Always 10 digits.
        if row.get('type') == 'number' and not re.fullmatch(r'-?\d+(\.\d+)?', value) or row.get('type') == 'boolean' and value.lower() not in ('true', 'false'):
            continue
        if row.get('enum') and value not in map(str, row['enum']) or row.get('max_length') and len(value) > row['max_length']:
            continue
        return value
    return ''


def plan_side(target_payload, target_fmt, source_payload, source_fmt, target_rows=(), source_rows=()):
    """mappings and unmapped for one side; target_rows and source_rows are the partner's field tables."""
    targets, sources = fields(target_payload, target_fmt), fields(source_payload, source_fmt)
    described = lambda rows: {r['path']: r.get('description', '') for r in rows if r.get('path')}
    target_text, source_text = described(target_rows), described(source_rows)
    mappings, unmapped, constants, rows = {}, [], {}, {}
    flags = {path_name(path) for path, value in leaves(normalize(target_payload, target_fmt)) if isinstance(value, bool)} if target_fmt == 'JSON' and targets else set()
    for row in target_rows:
        rows.setdefault(row.get('path'), row)
    for name, path in targets.items():
        row = rows.get(name)
        fixed = fixed_in(row.get('description'), row) if row else ''
        if fixed:
            mappings[name], constants[name] = '=' + fixed, row
            continue
        if target_fmt == 'ISO' and name in ('0', '3', '70') and re.fullmatch(r'\d{3,6}', str(target_payload.get(name) or '')):
            # The message type and the processing code are what makes it this message, so they are always the ones in the document.
            mappings[name] = f'={target_payload[name]}'
            continue
        if target_fmt == 'ISO' and name == '11':
            unmapped.append(name)  # Six digits that the sender counts up. Our references are longer, so they never fit.
            continue
        found = match(path, target_text, sources, source_text, name in flags)
        if found:
            mappings[name] = found
        else:
            unmapped.append(name)
    return mappings, unmapped, constants


def rules_of(mappings, rows):
    """The partner's documented rules for mandatory fields, on the SOURCE fields that fill them."""
    rules, optional = [], []
    for row in rows:
        source = mappings.get(row.get('path'))
        if not source or source.startswith('='):
            continue
        if row.get('required') is False:
            optional.append(source)
            continue
        if not row.get('required'):
            continue
        def add(kind, value=None):
            # No quote, no rule: a field taken from a schema is quoted by its definition, its required list for "required".
            evidence = (row.get('required_evidence') if kind == 'required' else None) or row.get('evidence')
            if evidence:
                rules.append({'field': source, 'type': kind, 'value': value, 'evidence': evidence})
        add('required')
        for kind in ('length', 'min_length', 'max_length', 'min', 'max'):
            if row.get(kind) is not None:
                add(kind, row[kind])
        if row.get('enum'):
            add('enum', ','.join(row['enum']))
    return rules, list(dict.fromkeys(optional))


def result_code(item, success, failure, preset, document_lines, codes=()):
    """Our status from the partner's result code, with the line of the document that says so."""
    from app.services.onboarding import alone, fields_of, result_fields, status_condition
    own = [plain(line) for text in item.get('text') or [] for line in str(text).splitlines() if plain(line)]
    status = preset.get('status') or {}
    if not status.get('field') or not success:
        return None
    wrap = lambda sample: SimpleNamespace(payload=sample['payload'], format=sample['format']) if sample else None
    described = {row['path']: row for row in success.get('fields') or [] if row.get('path')}
    made = document_codes.made_up(fields_of(success['payload'], success['format']), described.values(), success.get('built'))
    condition, _ = status_condition(wrap(success), wrap(failure), preset, set(), made)
    if not condition:
        # The sample has no value for it, but the document explains the codes.
        for name in result_fields(alone(success['payload'], success['format'])):
            told = document_codes.success(described.get(name) or {}, codes)
            if told and not (preset['id'] in reply_outcome.ABOUT_THINGS and not re.search(r'(?i)succ|réuss|suces|\bok\b|valid|approv|accept', told[1])):
                values, line = told
                branch = {'field': name, 'operator': 'in' if len(values) > 1 else 'eq', 'value': values if len(values) > 1 else values[0], 'then': status['success']}
                return {'target': status['field'], 'branches': [branch], 'else': status['failure'], 'evidence': quote(plain(line))}
        return None
    branch = condition['branches'][0]
    name, value = local_name(branch['field'].split('.')[-1]), re.escape(str(branch['value']))
    says = lambda line, named: re.search(rf'(?<![\w.]){value}(?![\w.])', line) and not re.search(r'[{}<>]', line) \
        and (re.search(rf'(?<![\w]){re.escape(name)}(?![\w])', line, re.I) or (not named and re.search(r'(?i)\b(success\w*|approved|ok|completed?)\b', line)))
    # Its own text may describe success in words; another operation's text counts only where it names the same field.
    sample = lambda line: bool(re.search(r'"\s*:|^\s*["”“]', line))
    # Words beat a line of a sample: the operation's own, then the document's where they name the same field.
    mine = [l for l in own if says(l, False)]
    # Most lines have neither the name nor the value, and that is quick to see.
    held, called = str(branch['value']), name.lower()
    others = [l for l in document_lines if held in l and called in l.lower() and says(l, True)]
    tiers = ([l for l in mine if not sample(l)], [l for l in others if not sample(l)], mine, others)
    said = next((tier for tier in tiers if tier), None)
    every = document_codes.success(described.get(branch['field']) or {}, codes)
    if every and len(every[0]) > 1 and str(branch['value']) in every[0] and all(document_codes.fits(value, described.get(branch['field']) or {}) for value in every[0]):
        # The document has more than one code for success: “010 Success, but the member is in arrears”.
        condition = {**condition, 'branches': [{**branch, 'operator': 'in', 'value': every[0]}]}
        said = said or [every[1]]
    if not said:
        # <ResponseCode>00</ResponseCode> beside <ResponseMessage>Success</ResponseMessage>: the sample explains its own code.
        told = [(local_name(path.split('.')[-1]), str(text)) for path, text in fields_of(success['payload'], success['format']).items() if path != branch['field'] and str(text).strip().strip('.!').lower() in SUCCESS_WORDS - {'ts'}
                 and set(words(path.split('.')[-1])) & {'message', 'description', 'text', 'status', 'result', 'note', 'reason', 'state'}]
        said = [line for line in own for called, text in told if called.lower() in line.lower() and text in line][:1]
    if not said:
        return None
    best = sorted(said, key=lambda line: (not re.search(re.escape(name), line, re.I), len(line)))[0]
    # “050 Pending, ask again later” in the list of codes: neither a success nor a failure.
    good = {str(one) for one in (condition['branches'][0]['value'] if isinstance(condition['branches'][0]['value'], list) else [condition['branches'][0]['value']])}
    waits = [value for value, text, _ in codes if value not in good and document_codes.fits(value, described.get(branch['field']) or {}) and len(value) == len(held) and reply_outcome.PENDING.search(text)]
    return {**condition, 'evidence': quote(best), **({'waits': list(dict.fromkeys(waits))[:6]} if waits else {})}


# “cust is the customer number that is printed on the card”, “rd says why”: a field that is described in a sentence and in no table.
_TOLD_OF = (r'(?:is|are|holds?|contains?|must\s+be|should\s+be|will\s+be|can\s+be|may\s+be|means?|says?|tells?|gives?|carries|identifies|represents|shows?|indicates|has|have|comes?|est|sont|contient|indique|é|são|cont[ée]m|indica|=|:|-|–|—)')


# {"value": 5000,  // amount to load}: the sample explains itself.
_REMARK = re.compile(r'(?P<sign>//|/\*|<!--|<--|←|#)\s*(?P<said>.+?)\s*(?:\*/|-->)?\s*$')


def from_remarks(item):
    """Gives the fields the descriptions that stand as comments in the sample."""
    for text in item.get('text') or []:
        text = str(text)
        if text.lstrip()[:1] not in '{[<' or not re.search(r'//|/\*|<!--|<--|←|#', text):
            continue
        told, above, last = {}, '', ''
        for line in text.splitlines():
            if last and re.match(r'\s*[A-Za-z(]', line) and not re.match(r'\s*(?:(?:true|false|null)\b|[\w-]+\s*:)', line):
                told[last] += f' {line.strip()}'  # A narrow page broke the comment.
                continue
            bare = re.sub(r'"(?:\\.|[^"\\])*"|>[^<>]*</', lambda m: '_' * len(m[0]), line)  # An address in a value has // as well.
            mark = _REMARK.search(bare)
            said = _REMARK.search(line[mark.start():])['said'].strip() if mark else ''
            named = re.match(r'\s*[{\[,]*\s*["\']?([A-Za-z_][\w.@$-]*)["\']?\s*:|\s*<([A-Za-z_][\w.:-]*)', line[:mark.start()] if mark else line)
            if named and (said or above):
                last = local_name(named[1] or named[2])
                told.setdefault(last, said or above)
            last = last if named and said else ''
            above = said if said and not named else ''
        if not told:
            continue
        keys = {local_name(a or b) for a, b in re.findall(r'["\']([A-Za-z_][\w.@$-]*)["\']\s*:|<([A-Za-z_][\w.:-]*)', text)} | set(told)
        for side in ('request', 'response', 'errorResponse'):
            record = item.get(side)
            if not record or record.get('payload') is None or isinstance(record['payload'], list):
                continue
            named = {}
            for name, path in fields(record['payload'], record['format']).items():
                named.setdefault(local_name(str(next((p for p in reversed(path) if not isinstance(p, int)), ''))), []).append(name)
            if not named or len(set(named) & keys) < .8 * len(named):
                continue
            rows = record['fields'] = record.get('fields') or []
            for leaf, said in told.items():
                if len(named.get(leaf) or []) != 1:
                    continue
                row = next((one for one in rows if one.get('path') == named[leaf][0]), None)
                if row is None:
                    row = {'name': named[leaf][0], 'path': named[leaf][0]}
                    rows.append(row)
                if not row.get('description'):
                    row.update(description=said[:300], evidence=said[:300])
            break


# “… and error has the reason”: said of a field that is an ordinary word.
_SAYS_WHY = re.compile(r'(?i)\b(?:reason|why|what (?:was|went|is) wrong|message|explains?|explanation|raison|motif|motivo|raz[aã]o)\b')


def from_sentences(item):
    """Gives the fields of an operation the descriptions that stand in the sentences of the document, where no table has one."""
    lines = [plain(line) for text in item.get('text') or [] for line in str(text).splitlines() if plain(line)]
    if not lines:
        return
    for side in ('request', 'response', 'errorResponse'):
        record = item.get(side)
        if not record or record.get('payload') is None or isinstance(record['payload'], list):
            continue
        rows = record.setdefault('fields', []) or []
        record['fields'] = rows
        known = {row.get('path') for row in rows if row.get('description')}
        named = {}
        for name, path in fields(record['payload'], record['format']).items():
            named.setdefault(local_name(str(next((p for p in reversed(path) if not isinstance(p, int)), ''))), []).append(name)
        for leaf, names in named.items():
            if len(names) != 1 or names[0] in known or len(leaf) < 2 or not re.fullmatch(r'[\w-]+', leaf):
                continue
            quoted = r'["\'“”‘’`*]{0,2}'
            # A word such as amount is only a field where the line begins with it.
            begins = re.compile(rf'^\W*(?:(?:the\s+)?(?:field|parameter|element|value|tag)\s+)?{quoted}{re.escape(leaf)}{quoted}\s*(?:\([^)]{{0,30}}\)\s*)?(?P<how>{_TOLD_OF})\s+(?P<said>.+)$')
            inside = re.compile(rf'(?:,|;|\.|\band|\bet|\be)\s+{quoted}{re.escape(leaf)}{quoted}\s+(?P<how>{_TOLD_OF})\s+(?P<said>[^.;]+)')
            unusual = bool(re.search(r'[a-z][A-Z]|_|\d', leaf)) or leaf.lower() not in _ENGLISH
            for at, line in enumerate(lines):
                match = begins.match(line) or inside.search(line)
                if match and not unusual and not begins.match(line) and not _SAYS_WHY.search(f"{match['how']} {match['said']}"):
                    match = None
                if not match or line.lstrip()[:1] in '{<"[' or ' | ' in line or re.match(r'^\W*[\w-]+\s*[:=]\s*["\d{\[]', line):
                    continue
                how, said = match['how'].lower(), match['said'].strip()
                said = f'{how} {said}' if how in ('says', 'say', 'tells', 'tell', 'must be', 'should be') or re.match(r'must|should', how) else said
                row = next((one for one in rows if one.get('path') == names[0]), None)
                if row is None:
                    row = {'name': names[0], 'path': names[0]}
                    rows.append(row)
                row.update(description=said[:300], evidence=line)
                break


# “In that case there is also a field cause with the reason”: a field that no sample has.
_ALSO_THERE = re.compile(r'(?i)\b(?:fields?|elements?|attributes?|properties|property|parameters?|tags?|keys?|champs?|balises?|campos?)\s+(?:called |named |nommée? |chamad[oa] )?["\'“”‘’`]?(?P<name>[A-Za-z_][\w-]{1,40})["\'“”‘’`]?\s+(?:with|which|that|where|says|gives|tells|holds|contains|has|carries|explains|avec|qui|contient|com|que|contém)\s+(?P<said>[^.;\n]{3,160})')


def not_shown(item):
    """Adds the fields of the answer that only a sentence mentions. They have no path, because no sample shows where they stand."""
    record = item.get('response')
    if not record or not isinstance(record.get('payload'), dict):
        return
    there = {canonical(local_name(name.split('.')[-1])) for side in ('request', 'response', 'errorResponse') if item.get(side) and not isinstance(item[side]['payload'], list) for name in fields(item[side]['payload'], item[side]['format'])}
    rows = record.setdefault('fields', [])
    there |= {canonical(str(row.get('name') or '').split('.')[-1]) for row in rows}
    for line in item.get('text') or []:
        for match in _ALSO_THERE.finditer(str(line)):
            name = match['name']
            if canonical(name) not in there and name.lower() not in ('name', 'names', 'value', 'values', 'type', 'that', 'which', 'with', 'is', 'are', 'must', 'below', 'above', 'and', 'of', 'in', 'list'):
                there.add(canonical(name))
                rows.append({'name': name, 'description': match['said'].strip()[:300], 'evidence': plain(str(line))[:300]})


_ENGLISH = set('amount account number name date time status state message code reference phone currency type value total description reason result response request customer id token channel country note text balance user password signature email address service product price quantity unit month year data body header error success data items list order payment transaction receipt fee tax'.split())


# ---------------------------------------------------------------- the plan

def shown(item, basis, text):
    """The quote for an operation without a description: its name, or the fields that tell what it is for, as the document writes them."""
    document = plain(text)
    fields_said = purpose.by_fields(item.get('request'), item.get('response'))[2]
    name = re.sub(r'\s\(\d{1,3}\)$', '', item['name'])
    for one in ([name] if 'name' in basis else []) + fields_said + [name, purpose.as_written(item) or '']:
        if one and in_document(redact_text(one), document):
            return plain(redact_text(one))
    # Words that were made from the address: the address itself is in the document.
    path = re.sub(r'^\w+://[^/]+', '', purpose.as_written(item) or '').split('?')[0]
    return path if len(path) > 1 and in_document(path, document) else None


def build(document, presets, learned=None):
    """The plan for a parsed document: {operations, skipped, review}. learned(item) gives what people said about it: {preset, purpose, sure} or None."""
    text = redact_text(document.get('text') or '')
    lines = list(dict.fromkeys(line for line in map(plain, text.splitlines()) if line))
    codes = document_codes.rows_of(lines)
    plan = {'operations': [], 'skipped': [], 'review': []}
    review = lambda name, field, question, blocking=True: plan['review'].append({'operation': name, 'field': field, 'question': question, 'blocking': blocking})
    inside = {plain(line) for item in document['operations'] for t in item.get('text') or [] for line in redact_text(t).splitlines()}
    general = [s for s in sentences([line for line in text.splitlines() if plain(line) not in inside], '')]
    every_call = functools.cache(lambda pattern: next((quote(s) for s in general if pattern.search(s)), None))
    purposes = {key: preset_purpose(p) for key, p in presets.items()}
    for item in document['operations']:
        from_remarks(item)
        from_sentences(item)
        not_shown(item)
    document_shared.explain(document['operations'])
    document_shared.meanings(document['operations'], [line for line in text.splitlines() if plain(line) and plain(line) not in inside])
    for item in document['operations']:
        own = {**item, 'text': [redact_text(t) for t in dict.fromkeys(item.get('text') or [])]}
        said = learned(item) if learned else None
        found = understand(own, None if not said or said['sure'] else (said['purpose'], 1 if said['purpose'] == purpose.OTHER else 2))
        preset_id = choose_preset(item, found, presets, purposes)
        if said and said['sure']:
            # Somebody decided this one already.
            none = said['preset'] == ''
            found = {**found, 'purpose': said['purpose'], 'category': 'OTHER' if none else purpose.CATEGORY.get(said['purpose'], 'OTHER'), 'basis': ['learned'], 'suggestion': None,
                     'reason': 'It was marked before as none of our standard APIs.' if none else ''}
            preset_id = None if none else said['preset'] if said['preset'] in presets else choose_preset(item, found, presets, purposes)
        if found['category'] not in CATEGORIES and not preset_id:
            suggestion = found['suggestion'] if found['suggestion'] in presets else None
            plan['skipped'].append({'name': item['name'], 'category': found['category'], 'reason': found['reason'], 'evidence': found['evidence'], 'suggestion': suggestion})
            continue
        category, evidence = found['category'], found['evidence'] or shown(own, found['basis'], text)
        request, response, error = item.get('request'), item.get('response'), item.get('errorResponse')
        shown_as = {'request': request, 'response': response, 'error': error}
        listed = [side for side, record in shown_as.items() if record and isinstance(record['payload'], list)]
        request, response, error = (None if side in listed else record for side, record in shown_as.items())
        fmt = (request or response or {}).get('format', 'JSON')
        samples = {'format': fmt, **{side: redact(record['payload']) if record else None for side, record in shown_as.items()}}
        entry = {'name': item['name'], 'category': category, 'evidence': evidence,
                 'method': item.get('method') or None, 'url': redact_text(item.get('url')) or None,
                 'headers': [h['name'] for h in item.get('headers') or [] if h.get('name')],
                 'authentication': next((quote(s) for s in sentences(own['text'], item['name']) if AUTH.search(s)), None) or every_call(AUTH),
                 'encryption': next((quote(s) for s in sentences(own['text'], item['name']) if CRYPTO.search(s)), None) or every_call(CRYPTO),
                 'preset': preset_id, 'basis': found['basis'], 'samples': samples, 'request_plan': None, 'response_plan': None}
        for seen in item.get('pictures') or []:
            where = f' on page {seen["page"]}' if seen.get('page') else ''
            side = {'errorResponse': 'failure'}.get(seen['side'], seen['side'])
            if not seen['read']:
                review(item['name'], None, f'The {side} sample{where} is a picture that could not be read. Paste it into the document as text, then upload it again.')
            else:
                fixed = ', '.join(f'{a} → {b}' for a, b in seen['corrected'])
                unsure = ', '.join(seen['unconfirmed'][:8])
                review(item['name'], None, f'The {side} sample{where} was read from a picture. Check that its field names and values are right.'
                       + (f' Corrected from the rest of the document: {fixed}.' if fixed else '') + (f' Nothing else in the document confirms: {unsure}.' if unsure else ''),
                       bool(seen['unconfirmed']))
        for side, sample in (('request', request), ('response', response)):
            if side in listed:
                review(item['name'], None, f'The {side} is a list without an object around it. A template reads named fields, so this side has to be written by hand, or the partner puts the list into an object.')
            elif not sample and side == 'request' and item.get('method') == 'GET':
                continue  # Its address says all of it, and there is nothing to map.
            elif not sample and not any(p['side'] == side and not p['read'] for p in item.get('pictures') or []):
                review(item['name'], None, f'The document has no {side} sample for this operation. Add one so the {side} can be mapped.')
        if preset_id is None:
            review(item['name'], None, f'No standard API has the same purpose as this operation: “{(evidence or item["name"]).rstrip(".")}”. Add one under Standard APIs, or say which one to use.')
            plan['operations'].append(entry)
            continue
        preset = presets[preset_id]
        ours = lambda side: (preset[side], 'XML' if isinstance(preset[side], str) else 'JSON')
        for warning in item.get('warnings') or []:
            if warning.startswith('Mandatory in the'):
                review(item['name'], None, f'The field table and the sample disagree, so the sample was used. {warning}', False)
        if request:
            rows = request.get('fields') or []
            mappings, unmapped, _ = plan_side(request['payload'], request['format'], *ours('request'), target_rows=rows)
            rules, optional = rules_of(mappings, rows)
            entry['request_plan'] = {'mappings': mappings, 'unmapped': unmapped, 'optional': optional, 'rules': rules}
            # A row the sample lacks has no path; it is already reported as a conflict.
            known_optional = {r.get('path') for r in rows if r.get('required') is False and r.get('path')}
            pool = fields(*ours('request'))
            for name in unmapped:
                options = candidates(fields(request['payload'], request['format'])[name], pool, next((r.get('description') for r in rows if r.get('path') == name), None))
                hint = f' It could be {" or ".join(options)}; the document does not say which.' if options else ' The document does not say which of our fields fills it.'
                review(item['name'], name, f'What should {name} contain?{hint}', name not in known_optional)
        if response:
            rows = response.get('fields') or []
            mappings, unmapped, _ = plan_side(*ours('response'), response['payload'], response['format'], source_rows=rows)
            conditions = []
            condition = result_code(item, response, error, preset, lines, codes)
            status = (preset.get('status') or {}).get('field')
            if condition:
                conditions.append(condition)
                mappings.pop(condition['target'], None)
                unmapped = [u for u in unmapped if u != condition['target']]
            elif status:
                mappings.pop(status, None)
                if status not in unmapped:
                    unmapped.append(status)
            entry['response_plan'] = {'mappings': mappings, 'unmapped': unmapped, 'conditions': conditions}
            for name in unmapped:
                question = (f'Which result codes mean success, so that {name} can be set? The document does not say.' if name == status
                            else f'Where does {name} come from? The partner response has no field that clearly matches it.')
                review(item['name'], name, question, name == status)
        plan['operations'].append(entry)
    return with_things_of_the_partner(check(plan, text, presets)[0], document['operations'])


# What the number of a payment, a message or a customer is called. Any other “…Id” that an enquiry gives is a thing of the partner.
_NUMBERS = {'id', 'code', 'number', 'no', 'ref', 'reference', 'uuid', 'key', 'num', 'nr'}
_OF_A_CALL = {'request', 'transaction', 'txn', 'trans', 'trx', 'transfer', 'payment', 'pay', 'message', 'msg', 'external', 'client', 'trace', 'correlation', 'session', 'operation', 'partner', 'merchant', 'order',
              'customer', 'account', 'subscriber', 'member', 'user', 'meter', 'bill', 'invoice', 'service', 'channel', 'original', 'unique', 'receipt', 'conversation'}


def _a_thing(name):
    mine = set(words(str(name)))
    return bool(mine & _NUMBERS) and bool(rest := mine - _NUMBERS) and not rest & _OF_A_CALL


_EARLIER = re.compile(r'^(?:original|orig|previous|prev|initial)_?(?=[A-Z_a-z])')


def with_things_of_the_partner(plan, operations):
    """“projectId” of a payment is the one that the list of projects gives. It is no number that we make, whatever else is left for it."""
    names = lambda item, sides: {str(path[-1]) for side in sides for path, _ in _leaves_of(item.get(side)) if path}
    asks = {one['name'] for one in plan['operations'] if one['preset'] in ('LookupDetails', None) and one['category'] != 'AUTHORIZATION'}
    things = {canonical(name) for item in operations if item['name'] in asks | {one['name'] for one in plan['skipped']} for name in names(item, ('request', 'response')) if _a_thing(name)}
    for entry in plan['operations']:
        if entry['preset'] in ('ProcessTxn', 'CreateAccount'):
            item = next((one for one in operations if one['name'] == entry['name']), {})
            if mine := sorted(name for name in names(item, ('request',)) if canonical(name) in things):
                entry['looked_up'] = mine
    # “referenceCode” that the payment was answered with is the partner's own number: later calls send it back, sometimes as originalReferenceCode.
    paid = [item for item in operations if any(one['name'] == item['name'] and one['preset'] == 'ProcessTxn' for one in plan['operations'])]
    theirs = {canonical(name) for item in paid for name in names(item, ('response',)) if set(words(name)) & _NUMBERS and not set(words(name)) & {'response', 'result', 'status', 'error', 'return'}} - {canonical(name) for item in paid for name in names(item, ('request',))}
    for entry in plan['operations']:
        item = next((one for one in operations if one['name'] == entry['name']), {})
        if entry['preset'] != 'ProcessTxn' and (mine := sorted(name for name in names(item, ('request',)) if canonical(_EARLIER.sub('', name)) in theirs)):
            entry['given'] = mine
    return plan


def _leaves_of(record):
    try:
        return [(tuple(part for part in path if not isinstance(part, int)), value) for path, value in leaves(normalize(record['payload'], record['format']))] if record else []
    except (KeyError, ValueError, TypeError, etree.XMLSyntaxError):
        return []


# ---------------------------------------------------------------- the final check

SHAPE = {
    'operation': ('name', 'category', 'evidence', 'method', 'url', 'headers', 'authentication', 'encryption', 'preset', 'basis', 'samples', 'request_plan', 'response_plan'),
    'samples': ('format', 'request', 'response', 'error'),
    'request_plan': ('mappings', 'unmapped', 'optional', 'rules'),
    'response_plan': ('mappings', 'unmapped', 'conditions'),
    'rule': ('field', 'type', 'value', 'evidence'),
    'condition': ('target', 'branches', 'else', 'evidence', 'waits'),
    'branch': ('field', 'operator', 'value', 'then'),
    'skipped': ('name', 'category', 'reason', 'evidence', 'suggestion'),
    'review': ('operation', 'field', 'question', 'blocking'),
}
RULE_TYPES = {'required', 'length', 'min_length', 'max_length', 'min', 'max', 'regex', 'enum'}
OPERATORS = {'eq', 'ne', 'in', 'not_in', 'exists', 'not_exists'}


def only(value, keys):
    return {k: value.get(k) for k in keys} if isinstance(value, dict) else None


def check(plan, document_text, presets):
    """The prompt's final check, for any plan: (clean plan, notes on what was removed).

    Removes paths that are not in their sample or preset and entries whose quote is not in the
    document, keeps only the documented keys, and makes every target field appear exactly once.
    """
    document, notes = plain(redact_text(document_text)), []
    plan = plan if isinstance(plan, dict) else {}
    clean = {'operations': [], 'skipped': [], 'review': []}
    for raw in plan.get('operations') or []:
        op = only(raw, SHAPE['operation'])
        if not op or not op.get('name'):
            continue
        known = op.get('category') in CATEGORIES or op.get('category') == 'OTHER' and op.get('preset') in presets
        op['evidence'] = exact(op.get('evidence'), document)
        if not known or not in_document(op.get('evidence'), document):
            notes.append(f'{op["name"]}: removed, because its evidence is not a quote from the document.')
            clean['skipped'].append({'name': op['name'], 'category': 'UNCERTAIN', 'reason': 'No quote from the document shows what it does.'})
            continue
        op['evidence'], op['basis'] = plain(op['evidence']), [str(b) for b in op.get('basis') or ['description']]
        op['headers'] = [str(h) for h in op.get('headers') or []]
        for key in ('authentication', 'encryption'):
            if op.get(key) and not in_document(op[key], document):
                notes.append(f'{op["name"]}: {key} removed, because it is not a quote from the document.')
                op[key] = None
        if op.get('preset') not in presets:
            if op.get('preset'):
                notes.append(f'{op["name"]}: the standard API {op["preset"]} does not exist.')
            op['preset'], op['request_plan'], op['response_plan'] = None, None, None
        samples = only(op.get('samples'), SHAPE['samples']) or {k: None for k in SHAPE['samples']}
        samples['format'] = samples.get('format') if samples.get('format') in ('JSON', 'XML', 'ISO') else 'JSON'
        samples = {**samples, **{k: redact(samples[k]) for k in ('request', 'response', 'error') if samples.get(k) is not None}}
        op['samples'] = samples
        preset = presets.get(op['preset']) if op['preset'] else None
        fmt = lambda value: 'XML' if isinstance(value, str) and value.lstrip().startswith('<') else samples['format'] if isinstance(value, str) else 'JSON'
        for side, target, source in (('request_plan', 'request', None), ('response_plan', None, 'response')):
            part = only(op.get(side), SHAPE[side])
            if not part or not preset:
                op[side] = None
                continue
            ours = preset['request' if side == 'request_plan' else 'response']
            theirs = samples['request' if side == 'request_plan' else 'response']
            if theirs is None:
                op[side] = None
                continue
            targets = fields(theirs, fmt(theirs)) if side == 'request_plan' else fields(ours, fmt(ours))
            sources = fields(ours, fmt(ours)) if side == 'request_plan' else fields(theirs, fmt(theirs))
            mappings = {}
            for t, s in (part.get('mappings') or {}).items():
                if t in targets and isinstance(s, str) and (s in sources or s.startswith('=')):
                    mappings[t] = s
                else:
                    notes.append(f'{op["name"]}: mapping {t} ← {s} removed, because a path is not in its sample or standard API.')
            part['mappings'] = mappings
            if side == 'request_plan':
                rules = []
                for rule in part.get('rules') or []:
                    rule = only(rule, SHAPE['rule'])
                    if rule and rule['field'] in sources and rule['type'] in RULE_TYPES and in_document(rule.get('evidence'), document):
                        rules.append({**rule, 'evidence': plain(rule['evidence'])})
                    elif rule:
                        notes.append(f'{op["name"]}: rule {rule.get("type")} on {rule.get("field")} removed, because its field or quote does not check out.')
                part['rules'] = rules
                part['optional'] = [p for p in dict.fromkeys(part.get('optional') or []) if p in sources]
                controlled = set()
            else:
                conditions = []
                for condition in part.get('conditions') or []:
                    condition = only(condition, SHAPE['condition'])
                    branches = [only(b, SHAPE['branch']) for b in (condition or {}).get('branches') or []]
                    good = condition and condition['target'] in targets and branches and in_document(condition.get('evidence'), document) \
                        and all(b and b['field'] in sources and b['operator'] in OPERATORS for b in branches)
                    if good:
                        waits = condition.pop('waits')
                        conditions.append({**condition, 'branches': branches, 'evidence': plain(condition['evidence']), **({'waits': [str(one) for one in waits][:6]} if isinstance(waits, list) and waits else {})})
                    elif condition:
                        notes.append(f'{op["name"]}: condition on {condition.get("target")} removed, because its fields or quote do not check out.')
                part['conditions'] = conditions
                controlled = {c['target'] for c in conditions}
                for target in controlled:
                    part['mappings'].pop(target, None)
            # Every target field appears exactly once: in mappings, in conditions, or in unmapped.
            placed = set(part['mappings']) | controlled
            part['unmapped'] = [t for t in targets if t not in placed]
            op[side] = part
        clean['operations'].append(op)
    for raw in plan.get('skipped') or []:
        item = only(raw, SHAPE['skipped'])
        if item and item.get('name') and item.get('category') in ('OTHER', 'UNCERTAIN'):
            clean['skipped'].append(item)
    for raw in plan.get('review') or []:
        item = only(raw, SHAPE['review'])
        if item and item.get('question'):
            clean['review'].append({**item, 'blocking': bool(item.get('blocking'))})
    return clean, notes


def prompt(presets, document_text):
    """The planning prompt, filled in, for a model that writes the plan instead of this code."""
    listed = [{k: p.get(k) for k in ('id', 'name', 'keywords', 'request', 'response', 'status')} for p in presets.values()]
    return (PROMPT.read_text(encoding='utf-8').replace('{{PRESETS_JSON}}', json.dumps(listed, ensure_ascii=False))
            .replace('{{PARTNER_DOCUMENT}}', redact_text(document_text)))
