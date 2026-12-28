"""From the blocks of a document to the APIs in it: which text, sample and table belongs to which API, and to which side of it.

Documents have no common layout, so this looks at what each part is instead of where it stands: a heading or a line that names an
API, an address, a label such as "Sample response", a sample, a table of fields, a table with one row for each API, and so on.
Nothing is made up: what cannot be placed is left out.
"""
import re

from app.transformations import document_codes, document_curl, document_formats, document_iso, document_links
from app.transformations.document_dots import LABEL
from app.transformations.document_payloads import QUOTES, by_path, canonical, find_payloads, looks_failed, looks_like_response, names_of, new_operation, pairs_of, yes_and_no
from app.transformations.languages import english

# ---------------------------------------------------------------- words

# A heading made of these words names a part of any API, and never an API.
GENERIC = set('''sample samples example examples request requests response responses body header headers parameter parameters
params param field fields payload payloads json xml message messages format success successful failure failed error errors detail
details description specification specifications structure url uri endpoint method http https input output attributes attribute
data the a an of for and or to in api rest soap reply content type schema table positive negative callback query path possible
values codes code response-code status table-1 definition definitions raw page pages figure fig
is with from mandatory optional required list text curl sent received returned result results answer answers normal ok note notes remark remarks nok ko
unsuccessful acknowledgement acknowledgment name value valid invalid bad summary overview purpose usage end-point endpoints methods urls address by partner bank out variables
standard call calls command commands common generic general global base default full complete simple basic snippet snippets property properties model mime application media no none any above below example-value case scenario when our your we you get this
webservice service operation function interface'''.split())
# Parts that people add to an API, or once for all of them.
PART = re.compile(r'(?i)(?:business|processing|process|validation|functional|technical|general|other|additional|important)?\s*(?:rules?|flows?|logic|diagrams?|sequence(?: diagrams?)?|notes?|remarks?|assumptions?|pre-?conditions?|post-?conditions?|'
                  r'pre-?requisites?|constraints?|comments?|considerations?|rate limit\w*|request weight.*|weight.*|(?:python|java ?script|node(?:\.?js)?|php|java|c#|\.net|ruby|go(?:lang)?|typescript|react|axios|fetch|curl|swift|kotlin|dart|powershell|http)(?:\s*[/,&]\s*[\w.#]+)*(?: (?:example|sample|code|snippet|request|client|sdk))?s?|security|authentication|authori[sz]ation|limitations?|exceptions?|error handling|exception handling|information|steps|usage notes?)')
# Chapters of the document itself. They belong to no API.
ASIDE = re.compile(r'(?i)(?:introduction|background|scope|preface|foreword|(?:intended )?audience|about(?: this| the)?(?: document| guide| api)?|(?:document|version|revision|change) ?(?:history|control|log|information)?|glossary|abbreviations?|acronyms|terminology|'
                   r'definitions?(?: and (?:abbreviations|acronyms))?|(?:key )?contacts?(?: details| persons?| us| information)?|support(?: contacts?)?|escalation(?: matrix)?|table of contents|contents|index|references?|annex(?:es|ure|ures)?|appendix(?: [a-z\d])?|appendices|sign-?off|approvals?|'
                   r'connectivity|environments?|getting started|quick ?start|changelog|disclaimer|copyright|confidentiality|general information|(?:list of |our |available |the |all )?(?:apis?|web ?services|services|operations|methods|interfaces|end-?points)(?: list| details| overview| specifications?| descriptions?| reference| documentation)?)')
CODES = re.compile(r'\b(?:(?:response|result|return|status|error|reason|http|failure|message|api|transaction|state)s?(?: status| message)? (?:codes?|numbers)|codes?(?: (?:of|and|for|list|table|description|meaning)\b.*)?|(?:list|table) of (?:\w+ )?codes?|status(?:es)?(?: list| values)|possible (?:errors|statuses))\b')
VERB = r'(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)'
REQUEST = re.compile(r'\b(?:requests?|req|rq|inputs?|we send|you send|sent to|query(?= (?:param|string))|parameters? (?:in|sent)|to send|(?:the )?call(?=\s*$)|(?:send|post|pass)(?:s|ing)? (?:the |this |a )?(?:following|json|xml|body|payload|message))\b')
RESPONSE = re.compile(r'\b(?:responses?|resp|rsp|rs|outputs?|repl(?:y|ies)|returns?|returned|answers?|acknowledge?ments?|ack|callback|results?|(?:you|we) (?:get|receive)(?: back)?|receive[sd]?|feedback)\b')
FAILED = re.compile(r'\b(?:fail\w*|errors?|negative|invalid|unsuccessful|not success\w*|declined?|rejected|refused|exceptions?|faults?|nok|ko|bad request|otherwise|wrong|not found|unauthori[sz]ed|forbidden|duplicate[ds]?|(?:in case of|on|when|if) (?:an? )?(?:error|failure|timeout|problem)|(?:when|if) (?:it|this|that|everything) (?:is|was|does|did|has) not|(?:goes|went|something is) wrong)\b')
WORKED = re.compile(r'\b(?:success\w*|positive|ok|accepted|approved|normal|everything is fine|found)\b')
HEADERS = re.compile(r'\bheaders?\b')
STATUS_CODE = re.compile(r'(?:^|\bhttps?\b[^a-z0-9]{0,4}|\bstatus\b[^a-z0-9]{0,4}|\bcode\b[^a-z0-9]{0,4}|\(|\bresponses?\b[^a-z0-9]{0,4})([1-5]\d\d)\b(?!\s*(?:characters|bytes|kes|rwf|ugx|tzs|zmw))')
CLOSING = re.compile(r'[\s:;=>–—-]+$')

# "URL:", "Method", "API name" at the start of a line, in the first cell of a row or at the top of a column.
NAMED = [(kind, re.compile(pattern)) for kind, pattern in (
    ('method', r'(?:https?|request|rest|api|call|allowed)? ?(?:methods?|verbs?)(?: type| used| name)?(?: ?/ ?(?:verb|action|type))?|type of (?:request|call|method)|request type|https? (?:type|action)|action type'),
    ('url', r'(?:full |request |api |service |web ?service |test |uat |prod(?:uction)? |live |staging |sandbox |base |resource |relative |sample |demo |access |rest |soap |the |target |method )*(?:urls?|uris?|end-? ?points?|addresse?s?|link|path|resource|location|route|wsdl)'
            r'(?: ?(?:url|uri|address|path|link|endpoint|\(.{0,30}\)|for .{0,30}|test|uat|production|prod|live|sandbox|staging))*'),
    ('about', r'(?:(?:short |brief |general |api |service |method |operation |functional |function |detailed |the )*(?:descriptions?|purpose|summary|overview|objectives?|function(?:ality)?|usage|definition|about|introduction|goal|what it does|use)(?: of (?:the )?(?:api|service|method|operation|function))?)'),
    ('headers', r'(?:https?|request|api|mandatory|required|soap|sample|example of|the|custom| )*headers?(?: parameters?| fields?| details| of (?:the )?request)?'),
    ('error', r'(?:(?:sample|example|the|a|an|of|json|xml|response|responses|message|messages|body|payload|in|case|if|on|for|with|output|api|possible|\W)*\b(?:errors?|fail(?:ed|ure|ures|s)?|unsuccessful|negative|fault|exception|nok|ko)\b(?:sample|example|response|responses|message|messages|body|payload|json|xml|case|output|details|scenario|\W)*)'),
    ('request', r'(?:(?:sample|example|the|a|an|of|json|xml|soap|rest|api|message|full|raw|http|valid|typical|body|to send|\W)*\b(?:requests?|req|inputs?)\b(?:sample|example|message|messages|body|payload|json|xml|format|structure|parameters?|params|fields?|data|details|object|content|string|specification|definition|schema|format|\W)*)'),
    ('response', r'(?:(?:sample|example|the|a|an|of|json|xml|soap|rest|api|message|full|raw|http|success\w*|positive|expected|typical|body|\W)*\b(?:responses?|resp|outputs?|reply|answers?|returns?|results?)\b(?:sample|example|message|messages|body|payload|json|xml|format|structure|parameters?|params|fields?|data|details|'
                 r'object|content|success\w*|string|specification|definition|schema|ok|200|\W)*)'),
    ('name', r'(?:the )?(?:names? of (?:the )?)?(?:apis?|(?:web ?)?services?|operations?|functions?|interfaces?|methods?|transactions?|requests?|process(?:es)?|use cases?|features?|calls?|messages?)(?: ?/ ?\w+)?(?: ?(?:names?|titles?|ids?))|'
             r'names? of (?:the )?(?:api|(?:web ?)?service|operation|function|interface|method|transaction|process|call)|apis?|(?:web ?)?services?|operations?|functions?|interfaces?|function ?/ ?service|title|use cases?|features?'),
)]


def label_kind(text):
    """What a cell or the start of a line is the label of: name, about, url, method, headers, request, response, error or None."""
    text = re.sub(r'\s+', ' ', english(text)).strip().lower()
    text = CLOSING.sub('', re.sub(r'^[\W\d_]+(?=[a-z])', '', text))
    if not text or len(text) > 60:
        return None
    if CODES.fullmatch(text):
        return 'codes'
    return next((kind for kind, pattern in NAMED if pattern.fullmatch(text)), None)


def title(text, limit=90):
    """A heading without its number: "4.2 Bill Enquiry:" and "Step 2: Bill Enquiry" are "Bill Enquiry"."""
    text = re.sub(r'^\s*(?:(?:section|chapter)\s+)?[\dIVX]+(?:\.\d+)*[.):]?\s+', '', text.strip())
    text = re.sub(r'^\s*(?:(?i:annex(?:e|ure)?|appendix|schedule)\s+)?[A-Z]\.\d{1,3}(?:\.\d{1,3})*[.):]?\s+(?=\S)', '', text)  # “D.12 Vend Token” of an appendix.
    text = re.sub(r'(?i)^\s*(?:step|etape|étape|passo)\s*\d+\s*[:.)–-]+\s*(?=\S)', '', text)
    text = re.sub(r'^\s*(?:\d{1,2}(?:\.\d+)*[.)]|\(?[a-zA-Z][.)]|[•*–-])\s*(?=[A-Za-zÀ-ÿ])', '', text)
    return re.sub(r'\s+', ' ', text).strip(' :.-–—•*=>|')[:limit]


ROLES = r'\b(?:requests?|responses?|samples?|examples?|payloads?|errors?|body)\b'
NUMBERED_API = re.compile(r'(?i)(?:api|service|method|operation|function|interface|web ?service|call|transaction|endpoint|use case|message)s?\s*(?:no\.?|n[°º]|#|-)?\s*\d{1,3}')


# "Path parameters", "Query string", "URL variables": what stands below them is a part of the address, not of the message.
IN_ADDRESS = re.compile(r'(?:(?:the|list of|of|request|https?|url|uri|mandatory|required|optional|supported|available|api|input|in|and|&|/|or|get) )*(?:path|uri|url|route|query(?: ?string)?)(?: (?:and|&|/|or) (?:path|query(?: ?string)?))?(?: ?/ ?query)?'
                        r' ?(?:string )?(?:param(?:eter)?s?|variables?|arguments?|args|string|fields?)(?: (?:names?|descriptions?|details?|definitions?|table|list|fields?|are|for this request))*')


def in_address(text):
    """Is this the label of a table with parts of the address?"""
    said = re.sub(r'\s+', ' ', english(str(text or '')[:120])).strip().lower()
    return bool(IN_ADDRESS.fullmatch(CLOSING.sub('', re.sub(r'^[\W\d_]+(?=[a-z])', '', said)))) and len(said) <= 70


def is_generic(text):
    if in_address(text):
        return True
    if re.fullmatch(r'(?i)\W*(?:hi|hello|dear|good (?:morning|afternoon|day|evening)|greetings|hey|bonjour|cher|chère|ol[áa]|caro|habari)\b.{0,40}[,:!]\W*|\W*(?:best|kind|warm|many thanks|thanks|regards|cheers|sincerely|cordialement|cumprimentos)\b.{0,20}', text.strip()):
        return True  # The beginning and the end of a letter.
    outside = re.sub(r'\([^()]*\)', ' ', text)
    if outside != text and re.search(ROLES, english(outside).lower()):
        text = outside  # "Success response (200 OK, new payment)"
    words = re.findall(r'[a-z][a-z-]*', english(text).lower())
    return not NUMBERED_API.fullmatch(text.strip()) and (not words or all(word in GENERIC for word in words))


ROLE_WORDS = {'sample', 'samples', 'example', 'examples', 'request', 'requests', 'response', 'responses', 'success', 'successful', 'failure', 'failed', 'error', 'errors', 'json', 'xml', 'payload', 'body', 'message'}
JOINING = {'of', 'for', 'to', 'the', 'a', 'an', 'in', 'with', 'when', 'if', 'on'}


def without_role(name):
    """The API that "Bill Enquiry Request", "Sample response for Bill Enquiry" and "Consultation de facture requête" are about."""
    return split_role(name)[0]


def split_role(name):
    """(the API, the words about the side) of a heading: "Query Bill response" is ("Query Bill", "response")."""
    words = name.split()
    plain = [re.sub(r'\W', '', english(word)).lower() for word in words]
    if plain[:2] == ['request', 'to']:
        plain[0] = ''  # "Request to Pay" is what the API does.
    if not set(plain) & ROLE_WORDS:
        return name, ''
    keep = [i for i, word in enumerate(plain) if word not in ROLE_WORDS]
    while keep and plain[keep[0]] in JOINING:
        keep.pop(0)
    while keep and plain[keep[-1]] in JOINING:
        keep.pop()
    if keep and all(plain[i] in ('last', 'latest', 'previous', 'recent') for i in keep):
        # "Last Response" is an API that repeats an answer, and "Last Response Request" what it takes.
        whole = len(plain) > keep[-1] + 2 and plain[-1] in ROLE_WORDS
        return (' '.join(words[:-1]), plain[-1]) if whole else (name, '')
    return re.sub(r'\s*\(\s*\)', '', ' '.join(words[i] for i in keep)).strip(' -–:()/'), ' '.join(word for word in plain if word in ROLE_WORDS)


def number_of(text):
    """(4, 2) of "4.2 Bill Enquiry", or None."""
    found = re.match(r'\s*(\d{1,2}(?:\.\d{1,3}){0,5})[.)]?\s+\S', text)
    if found:
        return tuple(int(n) for n in found[1].split('.'))
    # An appendix has a letter: (904, 12) of “D.12 Vend Token”, so that it is in no chapter.
    found = re.match(r'\s*(?:(?i:annex(?:e|ure)?|appendix|schedule)\s+)?([A-Z])((?:\.\d{1,3})+)[.):]?\s+\S', text) or re.match(r'\s*(?i:annex(?:e|ure)?|appendix|schedule)\s+([A-Z])()\b', text)
    return (900 + ord(found[1]) - 64, *(int(n) for n in found[2].split('.') if n)) if found else None


# ---------------------------------------------------------------- addresses

# An address, a path, or either behind a placeholder: "https://host/pay", "/v2/pay", "{baseUrl}/v2/pay", "{{base_url}}/v2/pay", "<host>/v2/pay".
_BASE = r'(?:https?://|\$?\{\{?[\w .-]{1,40}\}?\}(?=[/:])|<[\w .-]{1,40}>(?=[/:])|\[[\w .-]{1,40}\](?=[/:])|\b(?:base|api|host|server|root)_?(?:url|uri)(?=/)|/(?=[\w{:]))'
_REST = r'(?:<(?:[\w-]{1,40}|[\w-]+ (?:ip|port|address|name|url|host|id|number))>|[^\s"\'<>|])*'
ENDPOINT = re.compile(rf'\b({VERB})\b[\s:|`*]+(' + _BASE + _REST + r'|\{{1,2}[\w.-]*(?:url|uri|endpoint|callback)[\w.-]*\}{1,2}(?=\s|$))')
SMALL_ENDPOINT = re.compile(rf'(?i)^\W*({VERB})\b[\s:|`*]+(' + _BASE + _REST + ')')
TURNED = re.compile(rf'(https?://[^\s"\'<>|]+|(?:\{{\{{?[\w .-]{{1,40}}\}}?\}}|<[\w .-]{{1,40}}>|\[[\w .-]{{1,40}}\]|(?<![\w.}}>\]]))/[\w{{][^\s"\'<>|]*)\s*[(\[|–:-]*\s*(?:method\s*[:=-]?\s*)?({VERB})\b')
URL = re.compile(r'(?i)https?://' + _REST[:-1] + '+')
# After "URL:" or "Endpoint:" the address may also be a bare path: "URL: v2/invoices/details", "Endpoint | api.example.com/pay".
LABELLED_URL = re.compile(rf'(?i)\b(?:url|uri|end-?\s?points?|path|resource|address|route|link|location|wsdl)\b[\w ()/]{{0,20}}?\s*(?:[:|=–-]|\bis\b)[-:>\s]*(?:({VERB})\b[\s:|]+)?'
                          r'(' + _BASE + _REST + r'|[\w.-]{2,}(?::\d+)?/[^\s"\'<>|]+)')
IN_PROSE = re.compile(rf'\b({VERB})\b[^.\n]{{0,60}}?\s(?:to|on|at|against)\s+(?:the (?:url|address|end-?point|path)\s+)?(https?://[^\s"\'<>|]+|/[\w{{][^\s"\'<>|]*)', re.I)
# "Endpoint: pay" and "API: /v1/pay": all that the line says is the path.
ONE_WORD = re.compile(r'(?i)\W*(?:api )?(?:end-?\s?point|path|resource|uri|api|api path|relative (?:url|path))\s*[:|=]\s*(/?[a-z][\w-]*(?:/[\w{}.-]+)*|/[\w{}./-]+)/?\W*')
# "POST: ~base~/v1/pay": whatever stands in front of the path means the server. A domain does not, it is part of the address.
BEHIND_ANYTHING = re.compile(rf'(?i)^\W*(?:HTTPS?\s+)?({VERB})\b[\s:|–-]+([^\s/:]{{1,40}}(?: [^\s/:]{{1,20}})?)(/[\w{{][^\s"\'<>|]*)\W*$')
PLACE_ONLY = re.compile(rf'(?i)\W*?((?:\$?\{{\{{?[\w .-]{{1,40}}\}}?\}}|<[\w .-]{{1,40}}>|\[[\w .-]{{1,40}}\])(?::\d+)?/[\w{{][^\s"\'<>|]*)\s*(?:[(\[]?({VERB})[)\]]?)?\W*')
METHOD_ONLY = re.compile(rf'(?i)\b(?:method|verb|request type)\b\W{{0,6}}(?:type\W{{0,4}}|used\W{{0,4}}|is\W{{0,3}}|https?\W{{0,3}})?({VERB})\b')
# "POST:" or "Staging POST:", with the address in the next line.
VERB_ALONE = re.compile(rf'(?:(?P<where>[A-Za-z]{{2,14}})\s+)?(?P<verb>{VERB})\s*(?::|-|–|=>)?')
IN_PATH = re.compile(r'(?i)(?:path|url|uri|route) (?:param(?:eter)?|variable)s?\s*[:–—-]\s*[`"{]?(?P<name>[A-Za-z_][\w-]*)[`"}]?\s*[—–:-]\s*(?P<said>\S.*)')
NOT_AN_API = re.compile(r'(?i)w3\.org|xmlsoap\.org|schemas\.|/xmlschema|example\.com/docs|github\.com|wikipedia|\.(?:png|jpe?g|gif|pdf|docx?|xsd|css|js)$')


def clean_address(link):
    link = link.rstrip('.,;:*`')
    while link.endswith((')', ']', '}')) and link.count(link[-1]) > link.count({')': '(', ']': '[', '}': '{'}[link[-1]]):
        link = link[:-1].rstrip('.,;:*`')
    return link


def place(link):
    """The address without its server, for an API that has no other name: "/api/login" of "https://host/api/login" and of "{baseurl}/api/login"."""
    return re.sub(r'^https?://[^/]+|^(?:\$?\{\{?[^{}/]*(?:ur[li]|host|server|domain|base)[^{}/]*\}?\}|<[^<>/]*(?:ur[li]|host|server|domain|base)[^<>/]*>)(?=/)', '', link, flags=re.I)


def route(url):
    """The address without host, query and names of path parameters, to tell whether two lines mean the same API."""
    path = re.sub(r'(?i)^(?:https?://[^/]+|\{\{?[^}]*\}?\}|<[^>]*>|\[[^\]]*\]|[\w.-]+\.[a-z]{2,}(?::\d+)?(?=/))', '', str(url or '').split('?')[0]).lower()
    return re.sub(r'\{[^}]*\}|<[^>]*>|:[a-z_]\w*|\[[^\]]*\]', '*', path).strip('/')


def place_query(url):
    """What stands behind the question mark: "?action=topup" and "?action=status" are two APIs at one address."""
    return re.sub(r'=[^&]*\d[^&]*', '=', str(url or '').partition('?')[2]).lower()


_CHOOSES = re.compile(r'(?i)[?&](action|method|op|operation|cmd|command|service|func|function|request|mode|type|api)=([A-Za-z][^&]*)')


def one_api(one, other):
    """Whether two commands call the same API: ?page=2 and ?sort=name are the same list, ?action=topup and ?action=status are two."""
    chosen = [{name.lower(): value.lower() for name, value in _CHOOSES.findall(url)} for url in (one, other)]
    return route(one) == route(other) and all(chosen[0].get(name) == chosen[1].get(name) for name in {*chosen[0], *chosen[1]})


def in_english(line):
    """A line with the words in front of its address in English: "Point d'accès : /paiement" is "endpoint : /paiement"."""
    found = re.search(r'(?i)https?://|(?<![\w<])/(?=\w)|\{\{?\w', line)
    return english(line[:found.start()]) + line[found.start():] if found and found.start() else line


def across(rows):
    """A table with a column for each API as one with a row for each, or None: "| Validation | Payment", "Method | POST | POST", "URL | https://... | https://..."."""
    wide = max(len(row) for row in rows)
    if wide < 3 or label_kind(rows[0][0]) in ('url', 'method', 'request', 'response'):
        return None
    names = [title(re.sub(r'\s+', ' ', cell)) for cell in rows[0][1:]]
    links = next((row[1:] for row in rows[1:] if label_kind(row[0]) == 'url'), [])
    if len({cell for cell in links if re.match(_BASE, cell.strip())}) < 2 or len(set(names)) < len(names) or any(not name or label_kind(name) or is_generic(name) or document_links.environment(name) for name in names):
        return None
    return [list(column) for column in zip(*(row + [''] * (wide - len(row)) for row in rows))]


_CONNECTION = re.compile(r'(?i)\W*(?:[\w/-]+ ){0,3}(?:ips?(?: address(?:es)?)?|ports?(?: number)?|protocol|scheme|host(?: ?name)?|servers?|domain|url|uri|base_?ur[li]|end-?\s?point|address|environment|time-?out|context(?: path| root)?|(?:base )?path|vpn|peer|encryption|phase ?\d|tls|ssl|format|content[ -]type|'
                         r'charset|encoding|authentication|method|firewall|gateway|tunnel|network)(?: (?:version|type|name|value|\(.{0,30}\)))?\W*')


def about_connection(rows):
    """Is this a list of what a connection needs, "Server IP", "Port", "Protocol", and not one of fields?"""
    named = [row[0] for row in rows if row and row[0].strip()]
    return max(len(row) for row in rows) <= 4 and len(named) >= 2 and 2 * sum(bool(_CONNECTION.fullmatch(name)) or label_kind(name) == 'url' for name in named) > len(named) - (label_kind(rows[0][0]) != 'url') \
        and any(re.search(r'https?://|\d{1,3}(?:\.\d{1,3}){3}|(?:[\w-]+\.){2,}[a-z]{2,}|^\W*\d{2,5}\W*$|^\W*https?\W*$', cell, re.I) for row in rows for cell in row[1:])


def same_address(one, other):
    a, b = route(one), route(other)
    return a == b or bool(a and b) and (a.endswith('/' + b) or b.endswith('/' + a))


# ---------------------------------------------------------------- a sample's side

# const result = await client.charge({
_CODE_LINE = re.compile(r'\s*(?:(?:const|let|var|await|return|import|from|def|function|try|catch|if|else|for|while|public|private|final)\b.*[({;=]|[\w.$]+\s*=\s*(?:await|new)\b|[\w.]+\([^)]*\)\s*[;{]\s*$|//|#!)')


# “The acquirer reviews every month the list of authorised users”: what a party has to do, and nothing that an API does.
DUTY = re.compile(r"(?i)^\W*(?:(?:the|each|every|all|both|any|our|your|le|la|les|o|a)\s+)?(?:[\w-]+\s+){0,2}?(?:part(?:y|ies|ners?)|operators?|teams?|acquirers?|issuers?|banks?|desks?|billers?|officers?|departments?|vendors?|merchants?|providers?|managers?|committees?|mnos?|switch|companies|company|clients?|staff|personnel|auditors?|administrators?)\s+"
                   r"(?:(?:shall|must|will|should|may|agrees? to|undertakes? to|has to|have to|needs? to)\s+(?:not\s+|also\s+|always\s+|then\s+)?(?:maintain|inform|keep|review|monitor|agree|ensure|be responsible|report|escalate|notify|provide|appoint|sign|comply|protect|store|retain|submit|nominate|bear|indemnif)\w*"
                   r"|(?:is|are) (?:responsible|liable|obliged|required to (?:maintain|keep|inform|ensure))|(?:maintains?|reviews?|keeps?|monitors?|agrees?|ensures?|appoints?|nominates?|confirms? (?:by|in writing)|bears?|retains?)\b)")


def role_of(text):
    """(request, response or None, is it a failed one, is this a label) of a line such as "Sample response (400):", or None."""
    said = re.sub(r'\s+', ' ', english(text[:400])).strip().lower()
    said = re.sub(r'^(?:\d+(?:\.\d+)+\.?|\d{1,2}[.)]|[a-z][.)])\s+', '', said).strip(' •*–-')
    if not said or _CODE_LINE.match(text) or DUTY.match(text):
        return None
    # “the response times of this manual”, “a change request”: these are about the project, and no message.
    said = re.sub(r'\bresponses? (?:times?|rates?|teams?|plans?)\b|\b(?:change|support|service|access|purchase|leave|user|customer) requests?\b(?! (?:body|payload|message|sample|example|format|parameters?))|\brequests? (?:for (?:change|access|support|information|proposal)|management)\b', 'x', said)
    ends = bool(re.search(r'[:=>]\s*-?\s*$|:\s*-+$|:-$', text.strip()))
    count = len(re.findall(r'[a-z]+', said))
    code = STATUS_CODE.search(said)
    label = (count <= 9 and not re.search(r'[.!?]$', said)) or (ends and count <= 30)
    if label and CODES.search(said) and not code and not re.search(r'\bcodes?\b\W*$', said[:0]):
        return None
    asked, answered, failed, worked = REQUEST.search(said), RESPONSE.search(said), FAILED.search(said), WORKED.search(said)
    if asked and re.match(r'request(?:ed)? (?:url|uri|method|type|address|path|header|id|to pay)', said[asked.start():]):
        asked = None
    if asked and answered:
        # “Response to a payment request” is about the response, and "request and response" about neither.
        if re.search(r'\brequests?\W{1,3}(?:and |& |/ ?)?(?:the )?(?:sample |example )?responses?\b', said) and not code:
            return None if label else None
        role = 'request' if asked.start() < answered.start() or answered[0] == 'callback' else 'response'
    elif asked or answered:
        role = 'request' if asked else 'response'
    elif code or label and (failed or worked):
        role = 'response'
        if not code and not label:
            return None
    else:
        return None
    bad = role == 'response' and (int(code[1]) >= 400 if code else bool(failed) and not (worked and worked.start() < failed.start()))
    return role, bad, label


# ---------------------------------------------------------------- tables

COLUMNS = {
    'name': r'field( ?name)?s?|param(eter)?s?( ?name)?|attributes?( ?name)?|elements?( ?name)?|tags?( ?name)?|key|name|property( ?name)?|header( ?name)?|data ?elements?|variables?( ?name)?|json ?(field|key|tag)|xml ?tag|node|(request|response) (param(eter)?|field|attribute|element|tag)s?|'
            r'(field|element|tag|attribute|param(eter)?) ?/ ?(xml|json|x|full)? ?(path|name|tag|key|element|field)s?|(xml|json|field|element|full|data) ?paths?|x-?paths?( ?expression)?|path ?/ ?(field|element|tag)( ?name)?|field ?/ ?param(eter)?|columns?( ?name)?|items?|name of (the )?(field|parameter)|argument',
    'type': r'(data ?|field ?|value ?)?types?|format|data ?format|type of data|type ?/ ?format',
    'required': r'mandatory.*|required\??|m ?/ ?o( ?/ ?c)?|o ?/ ?m|presence|optional.*|is ?(mandatory|required)|cardinality|usage|m/o/c|occurr?ences?|req\.?|mand\.?|status \(m/o\)|require?ment|compulsory|obligation|nullable|r/o|m|occurs',
    'length': r'(max(imum)?\.? ?|field ?|data ?)?(length|size|len)( ?\(.*\))?|max|max\.? characters',
    'description': r'(field |parameter )?descriptions?|remarks?|comments?|notes?|details?|meaning|explanation|definition|description ?/ ?.*|desc\.?|purpose|label|observations?|narration|information|rules?|contents?',
    'example': r'(sample|example)s?( ?values?| ?data| ?input)?|values?|default( value)?|test (value|data)|possible values?|e\.?g\.?|data|allowed values?',
}


def in_one_box(rows):
    """A sample in a box that something was printed over, such as another name, comes in several columns. It is one text."""
    filled = [[cell for cell in row if cell.strip()] for row in rows]
    if max(len(row) for row in rows) < 2 or 5 * sum(len(row) == 1 for row in filled) < 3 * len(filled) or any(row[0].strip() == '' and any(c.strip() for c in row[1:]) for row in rows):
        return rows
    lines = [''.join(row) for row in filled]
    opens = sum(bool(re.fullmatch(r'\s*[{\[]\s*|\s*<[A-Za-z_][\w:.-]*>.*', line)) for line in lines)
    told = sum(bool(re.match(r'\s*(?:"[^"]+"\s*:|[}\]],?\s*$|</?[A-Za-z_])', line)) for line in lines)
    return [[line] for line in lines] if opens and 2 * told >= len(lines) else rows


def columns(row):
    """Which column of a field table holds what, from its header row in any of the languages."""
    found = {}
    for index, cell in enumerate(row):
        text = re.sub(r'\s+', ' ', english(str(cell)[:80])).strip(' :*').lower()
        text = re.sub(r'\bof (?:the )?(?=field|parameter)', 'of ', text)
        for kind, pattern in COLUMNS.items():
            if kind not in found and text and re.fullmatch(pattern, text):
                found[kind] = index
                break
    return found


def is_required(text, heading):
    value = text.strip().lower()
    asked = re.sub(r'[^a-z]', '', english(heading).lower())
    foreign = bool(re.search(r'(?i)oblig|requis|exig', heading))
    if not value:
        return None
    if re.match(r'(conditional|conditionnel|condicional|c\b)', value):
        return None
    if value in ('✓', '✔', '√', 'x', '*', '●', '•', '☑', '✅'):
        return not asked.startswith('optional')
    if value in ('✗', '✘', '-', '–', '❌', '☐'):
        return bool(asked.startswith('optional'))
    yes = bool(re.match(r'(m\b|mand|y\b|yes|true|requi|1|always|obrig|oblig|oui|sim\b|s\b|r\b|compulsory|must)', value)) and not re.match(r'(1?\s*\.\.|0)', value)
    no = bool(re.match(r'(o\b|opt|n\b|no\b|false|not |0|non\b|nao\b|não\b|facult|f\b)', value))
    if foreign and value == 'o':
        yes, no = True, False
    if asked.startswith(('optional', 'nullable')) and value[0] in 'yntfos':
        yes, no = no, yes
    return True if yes else False if no else None


def cell_at(row, index):
    return (row[index] or '').strip() if index is not None and index < len(row) else ''


def row_text(row):
    """A table row as one line of text, the same way document_text() writes it."""
    return ' | '.join(re.sub(r'\s+', ' ', cell).strip() for cell in row if cell and cell.strip())


def render(block):
    """A block as text: what evidence quotes are checked against."""
    return '\n'.join(row_text(row) for row in block.rows) if block.kind == 'table' else block.text


def read_fields(rows):
    """The fields of one table; tables with a part for each side go through field_sides()."""
    return [field for _, fields in field_sides(rows) for field in fields]


WAYS = {'request': r'req(?:uest)?s?|in(?:put)?|i|inbound|sent', 'response': r'res(?:p(?:onse)?)?s?|rsp|out(?:put)?|o|outbound|returned|reply|answer', 'both': r'both|i ?/ ?o|in ?/ ?out|req\w* ?(?:/|&|and|,) ?res\w*|input ?/ ?output'}


def way_of(text):
    said = re.sub(r'\s+', ' ', english(str(text or ''))).strip(' .').lower()
    return next((side for side, pattern in WAYS.items() if re.fullmatch(pattern, said)), None)


def direction_column(rows, header):
    """The column that says for each field whether it is sent or returned."""
    wide = max((len(r) for r in rows), default=0)
    for index in range(wide):
        if index in (header.get('name'), header.get('required'), header.get('type'), header.get('length')):
            continue
        values = [row[index] for row in rows if index < len(row) and row[index].strip()]
        ways = [way_of(v) for v in values]
        if 'response' in ways:
            # header, body, response: the place of what is sent, and one word for all that comes back.
            ways = [way or ('request' if place_of(v) else None) for way, v in zip(ways, values)]
        if values and sum(w is not None for w in ways) >= .8 * len(values) and (len(set(ways)) > 1 or len(values) > 2 and len(values[0]) > 1):
            return index
    return None


PLACES = {'path': r'(?:in )?(?:the )?(?:path|route|uri|url path)(?: ?(?:param(?:eter)?|variable|segment)s?)?', 'query': r'(?:in )?(?:the )?(?:query|url|query ?string)(?: ?(?:string|param(?:eter)?|variable)s?)?', 'header': r'(?:in )?(?:the )?(?:https? |request )?headers?',
          'body': r'(?:in )?(?:the )?(?:(?:request |json )?(?:body|payload)|form ?data|form|json|formdata)(?: ?(?:param(?:eter)?|field)s?)?', 'cookie': r'cookies?'}
PLACE_COLUMN = re.compile(r'(?:in|where|place|part|location|located(?: in)?|position|source|kind|type|(?:param(?:eter)?|field|request|variable) ?(?:type|kind|location|place|position|in|part)|(?:passed|sent|send|goes) ?(?:in|as|via|through|to)|transport|level)')
# What a printed Swagger page has in the first column: "accountNumber * required string (path)".
PRINTED = re.compile(r'(?P<name>[A-Za-z_$][\w.$\[\]-]*)\s*(?P<star>\*)?\s*(?P<required>required)?\s*(?P<type>string|integer|number|boolean|object|file|array(?:\[\w*\])?)?\s*(?:\(\$?[\w-]+\))?\s*\((?P<place>path|query|header|body|formData|cookie)\)', re.I)


def place_of(text):
    """path, query, header, body or cookie, as a table says where a field goes. None when this says nothing of the kind."""
    said = re.sub(r'\s+', ' ', english(str(text or '')[:60])).strip(' .()').lower()
    return next((place for place, pattern in PLACES.items() if re.fullmatch(pattern, said)), None)


def place_column(rows, header):
    """The column that says for each field where it goes: into the path, behind the question mark, into a header or the body."""
    for index, title_ in enumerate(rows[0]):
        if index in (header.get('name'), header.get('required')) or not PLACE_COLUMN.fullmatch(re.sub(r'\s+', ' ', english(str(title_)[:60])).strip(' :*?').lower()):
            continue
        values = [row[index] for row in rows[1:] if index < len(row) and (row[index] or '').strip()]
        if values and sum(place_of(value) is not None for value in values) >= .8 * len(values):
            return index
    return None


def printed(rows):
    """The rows of a printed Swagger page with a column for everything that its first column says at once."""
    found = [PRINTED.fullmatch(re.sub(r'\s+', ' ', row[0] or '').strip()) for row in rows[1:]]
    if len(rows) < 2 or not rows[0] or not found or not all(found) or 'name' not in columns(rows[0]):
        return rows
    rest = [[cell for cell in row[1:]] for row in rows]
    return [[rows[0][0], 'Type', 'Required', 'In', *rest[0]]] + [[one['name'], one['type'] or '', 'Yes' if one['star'] or one['required'] or one['place'].lower() == 'path' else 'No', one['place'], *more] for one, more in zip(found, rest[1:], strict=True)]


def stacked(rows):
    """The rows of a table that has the type and the need of a field below its name, "email / string / mandatory", with a column for each, and as they stand there."""
    header = columns(rows[0]) if rows and rows[0] else {}
    if 'name' not in header or len(rows) < 2 or {'type', 'required'} <= header.keys():
        return rows, rows
    at, found, whole, shown = header['name'], [], [], rows[:1]
    kinds_in = lambda parts: all(len(part.strip()) > 2 and (TYPE_WORD.fullmatch(part.strip()) or NEED_WORD.fullmatch(part.strip())) for part in parts)
    # "string mandatory" below a name is no field either, and "date mandatory" can be one.
    kind_only = lambda cell: bool(cell.strip()) and (kinds_in(cell.strip().split('\n')) or bool(re.match(r'(?i)(?:string|varchar|int(?:eger)?|decimal|alphanumeric|numeric|bool(?:ean)?)\s', cell.strip())) and kinds_in(cell.split()))
    # A field can be called "date" or "number", but hardly "string" or "mandatory".
    if not any(re.fullmatch(r'(?i)string|str|varchar\d?|int(?:eger)?|decimal|alphanumeric|numeric|bool(?:ean)?|mandatory|optional|required|conditional', part.strip(' ,;:()[]')) for row in rows[1:] if at < len(row) for part in re.split(r'\s+', row[at] or '')):
        return rows, rows
    for row in rows[1:]:
        # Without lines, or over the end of a page, the type stands in a row of its own, beside the next lines of the description.
        if whole and at < len(row) and kind_only(row[at] or '') and at < len(whole[-1]) and not kind_only(whole[-1][at] or ''):
            whole[-1] = [f'{one}\n{two}' if index == at else f'{one} {two}'.strip() for index, (one, two) in enumerate(zip([cell or '' for cell in whole[-1]], [cell or '' for cell in row]))]
        else:
            whole.append(row)
            shown.append(row)
    for row in whole:
        parts = [part.strip(' ,;:()[]') for part in re.split(r'\n', row[at] if at < len(row) and row[at] else '') if part.strip(' ,;:()[]')]
        if len(parts) == 1:
            parts = parts[0].split()  # "email string mandatory" in one line.
        else:
            parts = [one for part in parts for one in (part.split() if part is not parts[0] and kinds_in(part.split()) else [part])]  # "string mandatory" in the second line.
        kinds = []
        while len(parts) > 1 and len(kinds) < 4 and (TYPE_WORD.fullmatch(parts[-1]) or NEED_WORD.fullmatch(parts[-1]) or re.search(r'\d', parts[-1]) and SIZE_WORD.fullmatch(parts[-1])):
            kinds.append(parts.pop())
        need = next((kind for kind in kinds if NEED_WORD.fullmatch(kind)), '')
        found.append((''.join(parts), next((kind for kind in kinds if kind != need and TYPE_WORD.fullmatch(kind)), ''), need, next((kind for kind in kinds if kind != need and not TYPE_WORD.fullmatch(kind)), '')))
    named = [one for one in found if one[0]]
    if not named or sum(bool(one[1] or one[2]) for one in named) < .6 * len(named) or not any(one[1] for one in named) and any(len(one[0]) < 3 for one in named):
        return rows, rows
    more = [(title_, index) for title_, index, kind in (('Type', 1, 'type'), ('Mandatory', 2, 'required'), ('Length', 3, 'length')) if kind not in header and any(one[index] for one in found)]
    return [[*rows[0], *(title_ for title_, _ in more)]] + [[*row[:at], one[0] or (row[at] if at < len(row) else ''), *row[at + 1:], *[''] * (len(rows[0]) - len(row)), *(one[index] for _, index in more)] for row, one in zip(whole, found)], shown


def field_sides(rows, way=None):
    """[(request, response or None, fields)] of a field table. A row with nothing but "Response" starts the other side.

    way: the column that says for each field on which side it is, when it is known."""
    message = document_iso.numbered(rows)
    if message:
        return document_iso.sides(rows, *message, row_text)
    shown, rows = rows, printed(rows)
    if rows is shown:
        rows, shown = stacked(rows)
    said_as = {id(new): old for new, old in zip(rows, shown, strict=True)} if rows is not shown else {}
    head = next((i for i, row in enumerate(rows[:3]) if len(columns(row)) >= 2 and 'name' in columns(row)), None)
    if head is None:
        return []
    header = columns(rows[head])
    lead = role_of(' '.join(c for c in rows[head - 1] if c)) if head else None
    way = direction_column(rows[head + 1:], header) if way is None else way
    where, spot = place_column(rows[head:], header), None
    if where is not None and header.get('type') == where:
        del header['type']  # "Type: query" is where it goes, and not what it is.
    said = role_of(rows[head][header['name']])
    sides, side = {}, lead[0] if lead else said[0] if said else None
    cell = lambda row, kind: (row[header[kind]] or '').strip() if kind in header and header[kind] < len(row) else ''
    message = document_iso.marked(rows, head)  # A column for each side with a mark for the fields that it has.
    marks = 'required' in header and any(cell(row, 'required') in ('✓', '✔', '√', 'x', 'X', '☑', '✅', '●') for row in rows[head + 1:])
    last = None  # Merged cells give their text only once.
    for row in rows[head + 1:]:
        filled = [c for c in dict.fromkeys(c.strip() for c in row if c and c.strip())]
        if len(filled) == 1 and len(row) > 1:
            spot = 'query' if in_address(filled[0]) else place_of(filled[0]) if place_of(filled[0]) in ('body', 'header') else spot
            if in_address(filled[0]) or place_of(filled[0]) in ('body', 'header'):
                continue
            turned = role_of(filled[0])
            if turned and turned[2]:
                side, spot = turned[0], None
                continue
        if columns(row) == header:
            continue  # The header again, on the next page.
        written = cell(row, 'name')
        name = re.sub(r'\s+', '', written).strip('"\'`*:').replace('[]', '.0').replace('->', '.').replace('/', '.').replace('>', '.').strip('.')
        name = re.sub(r'^(?:\.|→|└|├|─|-|–|\|)+', '', name)
        name = re.sub(r'\[(\d+)\]', r'.\1', re.sub(r'\[(?:\*|n|i)?\]', '.0', name))
        noted = re.search(r'\((?:mandatory|required|optional|m|o|r)\)$|\*$', written.strip(), re.I)
        name = re.sub(r'(?i)\((?:mandatory|required|optional|m|o|r)\)$', '', name)
        if not re.fullmatch(r'[A-Za-z_@$][\w.:@$-]{0,120}', name) and not re.fullmatch(r'(?:DE|F|Field|Bit)?\d{1,3}', name):
            continue
        if len(re.findall(r'[A-Za-z]+', written)) > 5 and ' ' in written.strip():
            continue  # A sentence in the first column.
        # The row as it reads in the document: evidence for every rule taken from it.
        item = {'name': name, 'evidence': row_text(said_as.get(id(row), row))}
        place = place_of(cell_at(row, where)) if where is not None else spot
        if place:
            item['place'] = place
        kind = english(cell(row, 'type')).lower()
        if re.search(r'bool', kind):
            item['type'] = 'boolean'
        elif re.search(r'\b(int|integer|number|numeric|decimal|double|float|long|amount|n|bigdecimal|numerique|numerico|entier|inteiro|money|currency)\b', kind) and not re.search(r'string|char|alpha|\ban\b', kind):
            item['type'] = 'number'
        elif re.search(r'array|list|\[\]|tableau|lista', kind):
            item['type'] = 'array'
        elif re.search(r'object|complex|objet|objeto|struct', kind):
            item['type'] = 'object'
        elif kind:
            item['type'] = 'string'
        required = is_required(cell(row, 'required'), rows[head][header['required']]) if 'required' in header else None
        if required is None and marks:
            required = False
        if required is None and noted:
            required = noted[0].strip('()').lower()[0] in 'mr*'
        if required is not None:
            item['required'] = required
        length = cell(row, 'length') or ' '.join(re.findall(r'\((?:max\s*)?(\d+)\)', cell(row, 'type')))
        host = re.fullmatch(r'(?i)\s*(?:a|an|ans|as|ns|x|varchar|char|alphanum(?:eric)?)\s?\.{0,3}\s?(\d{1,4})\s*', cell(row, 'type')) if not length else None  # an12 and ans..40
        length = length or (host[1] if host else '')
        bounds = [int(n) for n in re.findall(r'\d+', length)]
        if bounds and max(bounds) <= 5000 and item.get('type') not in ('array', 'object'):
            if len(bounds) > 1 and re.search(r'\d\s*(-|–|to|\.\.)\s*\d', length):
                item['min_length'], item['max_length'] = min(bounds), max(bounds)
            elif re.search(r'(?i)fixed|exact', length):
                item['length'] = bounds[0]
            else:
                item['max_length'] = bounds[0]
        description = re.sub(r'\s+', ' ', cell(row, 'description'))
        if description:
            item['description'] = description[:300]
            # “max 13”, “6-12 characters”, “(22 digits)” written in the description.
            if not any(k in item for k in ('length', 'max_length')) and item.get('type') not in ('array', 'object', 'number'):
                item.update(document_formats.limits(description))
            values = document_codes.listed(description)
            if values:
                item['enum'] = values
        example = cell(row, 'example')
        if example and len(example) <= 200:
            # A narrow column breaks a long number anywhere, and words at a space.
            item['example'] = example.strip('"') if '\n' not in example or example[:1] in '[{' else re.sub(r'\s*\n\s*', '' if re.search(r'\d', example) and ' ' not in example else ' ', example).strip('"')
        if 'example' not in item and item.get('type') not in ('array', 'object') and (shown := document_formats.example(description, item.get('type'))):
            item['example'] = shown
        if message:
            for index, one in message.items():
                there, needed = document_iso.present(row[index] if index < len(row) else '')
                if there:
                    sides.setdefault(one, []).append({**item, **({'required': needed} if needed is not None else {})})
            continue
        if way is not None and way < len(row) and row[way].strip():
            stands = place_of(row[way]) if where is None else None
            last = way_of(row[way]) or ('request' if stands else last)
            if stands:
                place = item['place'] = stands
        for one in ('request',) if place else {'both': ('request', 'response')}.get(last, (last,)) if way is not None and last else (side,):
            sides.setdefault(one, []).append(dict(item))
    return [(one, fields) for one, fields in sides.items() if fields]


# ---------------------------------------------------------------- fields that are written as a list

TYPE_WORD = re.compile(r'(?i)(?:string|str|varchar|char|text|alphanumeric|alphabetic|alpha|an|int(?:eger)?|long|short|number|numeric|decimal|double|float|bigdecimal|money|bool(?:ean)?|date(?:-?time)?|timestamp|time|object|json|array|list|enum|uuid|guid|map|any)'
                       r'(?:\s*[(\[<]\s*[\w .,:-]*\s*[)\]>]|\[\])?(?:\s+(?:of|array of)\s+\w+)?')
# "- givenName (string, mandatory):" is a field that nothing is said about, and no title.
_FIELD_WITH_TYPE = re.compile(r'(?i)\W*[A-Za-z_@$][\w.@$\[\]-]*\s*[(\[|–-]+\s*(?:string|str|varchar|char|text|alphanumeric|int(?:eger)?|long|number|numeric|decimal|double|float|bool(?:ean)?|date(?:-?time)?|timestamp|array|list|object|enum)\b')
NEED_WORD = re.compile(r'(?i)(?:m|o|c|mandatory|required|optional|conditional|compulsory|always|not required|not mandatory|obligatoire|facultatif|obrigat[oó]rio|opcional|oui|non|yes|no)')
SIZE_WORD = re.compile(r'(?i)(?:(?:max(?:imum)?|min(?:imum)?|length|len|size)\W*)*\d{1,4}(?:\s*(?:-|–|to|\.\.)\s*\d{1,4})?(?:\s*(?:chars?|characters|digits))?')
FIELD_LINE = re.compile(r"""\s*(?P<bullet>(?:[•*·▪‣◦●○■o–-]|\d{1,2}[.)]|[a-z][.)])\s+)?(?P<quote>[`*_"']{0,3})(?P<name>[A-Za-z_@$][\w.@$-]{0,60}(?:\[\w*\][\w.]*)?)[`*_"']{0,3}(?P<star>\s?\*)?(?P<rest>(?:\s*[(\[:|=,–—-]|\s+(?=[A-Za-z])).*)?""")
SAID_EXAMPLE = re.compile(r'(?i)[\s.;,(]*\b(?:examples?|e\.\s?g\.?|ex\.?|sample(?: value)?|exemple|exemplo|ex:|for example|par exemple|por exemplo)\s*[:=–-]?\s*(.+?)\)?\s*$')
NO_FIELD = set('get post put patch delete note notes and or the an a if in this url method header headers body return const let var public private static final new import from def class function void else case type interface struct export async await select insert update where'.split())


def looks_like_a_name(word):
    """Whether a word is written the way fields are: customerId, customer_id, amount, Customer.Name."""
    return bool(re.search(r'[a-z][A-Z]|[a-zA-Z][_.@\[][a-zA-Z@\]]|^[a-z]+\d*$', word))


_NUMBERED_FIELD = re.compile(r'\s*\d+[.)]\s*["\'`“]?[A-Za-z_][\w.\[\]]*["\'`”]?\s*(?:\s[–—-]\s|:\s|=\s|\()\s*\S')


_BULLET = re.compile(r'\s*(?:[•*·▪‣◦●○■–-]|\d{1,2}[.)])\s+')


def goes_on(last, line, found):
    """Does this line belong to the field in the line above, whose description was too long for one line? found: field_line(line)."""
    last, line = last.rstrip(), line.strip()
    if not last or re.match(r'[{}<>\[\]"]|https?:|(?:GET|POST|PUT|PATCH|DELETE)\b|[\w.]+\s+(?:is|=)\s+(?:either |one of )?["“\'‘]?[A-Z0-9]{2}', line) or _BULLET.match(line) or line.endswith(':') or len(line) > 300:
        return False
    if found:
        return bool(_BULLET.match(last)) and last[-1] in ',;(=' and not found[1]
    return last[-1] in ',;(=/' or bool(re.match(r'[a-zà-ÿ(]', line)) and len(last) >= 45 and last[-1] not in '.!?:;'


def field_line(text):
    """(row [name, type, need, length, description, example], is it surely a field) of one line, or None."""
    found = FIELD_LINE.fullmatch(text.strip()) if len(text) < 600 and '{' not in text[:200] and not re.search(r';\s*$|=\s*[\w.]+\(', text) and not re.match(r'\W*\S+\s*[:=–-]?\s*[(\[]?\S*://', text) else None
    if not found or re.search(r'-\d', found['name']):
        return None
    name, rest = found['name'], (found['rest'] or '').strip()
    kind, need, size, sure = '', 'M' if found['star'] else '', '', False
    apart = bool(re.match(r'\s*[(\[:|=,–—-]|\t|\s{2,}', found['rest'] or ''))  # "Issue date: June 2023" is no field "Issue".
    # "(string, mandatory)", "[M]", ": string, required:", "- String - Mandatory -": the first parts that say what kind it is.
    while rest:
        bracket = re.match(r'[\s:|=,–—-]*[(\[]([^()\[\]]{1,80}(?:\([^()]{0,20}\))?)[)\]]\s*', rest)
        if bracket and not (kind and need):
            parts, known, telling = [part.strip(' .') for part in re.split(r'[,;/|]| - ', bracket[1]) if part.strip(' .')], 0, False
            for part in parts:
                if not kind and TYPE_WORD.fullmatch(part):
                    kind, known, telling = part, known + 1, True
                elif not need and NEED_WORD.fullmatch(part):
                    need, known, telling = part, known + 1, True
                elif not size and SIZE_WORD.fullmatch(part):
                    size, known = part, known + 1
                elif not kind and len(part.split()) <= 3 and all(TYPE_WORD.fullmatch(w) or NEED_WORD.fullmatch(w) for w in part.split()):
                    kind, need, known, telling = part.split()[0], need or part.split()[-1], known + 1, True
            if not known:
                break
            sure, rest = sure or telling, rest[bracket.end():]
            continue
        part = re.match(r'[\s:|=,–—-]*([^:|,;–—-]{1,40}?)\s*(?:[:|,;–—]|\s-\s|-\s|\.\s|\s{2,}|\t|\.?$)', rest)
        word = part[1].strip() if part else ''
        if word and not kind and TYPE_WORD.fullmatch(word) and word.lower() != 'an':
            kind, sure = word, True
        elif word and not need and NEED_WORD.fullmatch(word) and (len(word) > 1 or kind):
            need, sure = word, True
        elif word and not size and (kind or need) and SIZE_WORD.fullmatch(word):
            size = word
        else:
            break
        rest = rest[part.end():]
    if not apart and not (sure and looks_like_a_name(name) and (kind and need or not re.sub(r'[\s.]+', '', rest))):
        return None  # A sentence, such as "with time, and also". "userId String required" and "userId String" are fields.
    about = re.sub(r'^[\s:|=,.–—-]+', '', rest)
    example = SAID_EXAMPLE.search(about)
    if example and example.start() < len(about):
        about, example = about[:example.start()], example[1].strip(' `"\'')
    if not sure:
        # "amount: The amount to pay (mandatory)"
        ends = re.search(r'[(\[]\s*(' + NEED_WORD.pattern[4:] + r')\s*[)\]]\W*$', about, re.I)
        if ends:
            need, sure, about = ends[1], True, about[:ends.start()]
    if sure and not looks_like_a_name(name) and not (kind and (need or found['rest'].lstrip()[:1] in '([')):
        return None  # '"Why, no," said the psychist'
    if not sure and not re.match(r'\s*(?:[:=|–—]|-\s)', found['rest'] or ''):
        return None
    if name.lower() in NO_FIELD and not (kind and (need or found['rest'].lstrip()[:1] in '([')):
        return None  # "Note: ..." and "return amount;", but "note (string, optional)" is a field.
    return [name, kind, need, size, about.strip(' .;'), example if isinstance(example, str) else ''], sure


LIST_HEAD = ['Field', 'Type', 'Mandatory', 'Length', 'Description', 'Example']


def field_list(lines, announced, address):
    """The rows of a list of fields, or None.

    lines: [(text, field_line(text))]; announced: a label such as "Request parameters:" stands above; address: the API has one."""
    said = [found for _, found in lines]
    sure, written = sum(found[1] for found in said), sum(looks_like_a_name(found[0][0]) for found in said)
    if any(label_kind(found[0][0]) and not found[1] for found in said):
        return None
    if announced and (sure and 2 * sure >= len(said) or address and len(said) >= 2 and written >= .8 * len(said)) or address and sure >= 2 and 2 * sure >= len(said) and written:
        return [LIST_HEAD] + [found[0] for found in said]
    return None


# ---------------------------------------------------------------- the document from top to bottom

MOST_LINES = 6000  # Of one API, or of what stands before the first one. More than that is a log or a dump, and says nothing new.
SAMPLE = re.compile(r'\{\s*["“”\']|\[\s*\{|<[A-Za-z_][\w:.-]*(?:\s[^<>]*)?>')
_HEADER_NAME = re.compile(r'(?i)content-type|content-encoding|accept(?:-[a-z]+)?|authorization|host|user-agent|cache-control|cookie|origin|x-[\w-]+|[a-z]+(?:-[a-z]+)*-(?:key|id|token|signature|timestamp|nonce|secret|version|channel|country|currency)|api_?key')


def only_headers(payload):
    """Is this object what is sent around a message, such as {"Authorization": "…", "Content-Type": "application/json"}?"""
    return isinstance(payload, dict) and bool(payload) and all(_HEADER_NAME.fullmatch(str(name)) and not isinstance(value, (dict, list)) for name, value in payload.items()) \
        and any(str(name).lower() in ('content-type', 'authorization', 'accept') for name in payload)


CARD = {'name', 'about', 'url', 'method', 'headers', 'request', 'response', 'error'}
TITLE = re.compile(r"(?:(?:step|etape|étape|passo)\s*\d+\s*[:.)–-]\s*|\d{1,2}(?:\.\d{1,2}){0,4}[.)]?\s+|\(?[a-zA-Z][.)]\s+|[•*-]\s+)?[A-ZÀ-Þa-z\"'(][\w /&()'’,+.–-]{2,80}\s*(?::-?|-|=>)?", re.I)
NUMBERED = re.compile(r"\s*(?:\d+(?:\.\d+)*[.)]?|(?:step|etape|étape|passo)\s*\d+\s*[:.)–-])\s+[A-ZÀ-Þ][\w /&()'’–-]{2,70}\s*(?::-?|-)?\s*", re.I)
CONTENTS = re.compile(r'(?:\.\s?){4,}\s*\d+\s*$|…+\s*\d+\s*$|\t\d{1,3}\s*$')


# Sections with samples that are no APIs of their own: "Successful payment", "Test case 2".
SCENARIO = re.compile(r'(?i)\b(?:success\w*|fail\w*|errors?|samples?|examples?|scenarios?|cases?|special|tests?|valid|invalid|positive|negative|option|variant|with|without|details?|overview|description)\b')


def key(name):
    """What two spellings of the same API have in common: "Bill Enquiry API" and "bill enquiry"."""
    words = re.sub(r'(?i)\b(?:apis?|services?|operations?|methods?|functions?|calls?|end-?points?|web ?services?|the)\b', ' ', name)
    return canonical(words) or canonical(name)


class Sections:
    """Reads blocks in order and keeps where it is: the API, and whether requests or answers are shown."""

    def __init__(self, blocks):
        self.blocks = [b for b in blocks if b.kind != 'note' and not (b.kind == 'text' and len(b.text) < 400 and CONTENTS.search(b.text))]
        self.operations, self.problems, self.preamble = [], [b.text for b in blocks if b.kind == 'note'], []
        self.scanned = {b.page for b in blocks if b.scanned}
        self.current, self.document, self.titled, self.names = None, '', True, {}
        self.run, self.pending, self.expect, self.wire, self.form, self.called = [], '', None, None, {}, ''
        self.ahead = ('', '')  # The method and the place, UAT or production, that a line gives for the address in the next one.
        self.forget()

    def forget(self):
        self.role, self.failed, self.label, self.used, self.in_headers, self.in_address = None, False, False, True, False, False

    # ------------------------------------------------ APIs

    def start(self, name, page=None, level=None, number=None, base=None, **more):
        item = new_operation(name or f'Operation {len(self.operations) + 1}', page)
        item.update(base=base or name or '', level=level, number=number, part_of=None, text=[], open_tables=[], rank=0, unnamed=not name, environment='', others=[], **more)
        self.operations.append(item)
        self.current = item
        self.forget()
        self.pending = ''
        if name:
            self.names.setdefault(key(base or name), item)
        return item

    def open(self, page):
        return self.current if self.current is not None else self.start(self.pending or None, page)

    def keep(self, text):
        told = self.current['text'] if self.current is not None else self.preamble
        if len(told) < MOST_LINES:
            told.append(text)

    def named(self, value, page):
        """The name that a line or a row gives: it starts an API, unless the heading above already did."""
        name = title(re.sub(r'\s+', ' ', value))
        if not name or is_generic(name) or len(name) > 90 or SAMPLE.search(value):
            return
        item = self.current
        begun = item is None or item.get('part') or item['url'] or item['request'] or item['response'] or any(item['tables'].values()) or item['carried'] or item.get('given') or item['base'] == self.document and len(self.operations) == 1
        known = self.names.get(key(name))
        if known is not None and known is not item:
            self.current = known
            self.forget()
        elif begun:
            self.start(name, page, level=item['level'] if item is not None and item is not self.operations[0] else None)
        else:
            self.names.setdefault(key(name), item)
        self.current['given'] = True

    # ------------------------------------------------ labels, addresses and samples

    def side(self, found, page=None):
        """Remember what a label said the next sample or table is."""
        role, failed, label = found
        if not label and self.label and not self.used:
            return  # A sentence between a label and its sample changes nothing.
        self.role, self.failed, self.label, self.used, self.in_headers, self.in_address = role, failed, label, False, False, False

    def address(self, method, link, page, rank, environment=''):
        """rank: 3 a method with its address, 2 a labelled address, 1 one that a sentence mentions. environment: 'UAT', 'Production' or ''."""
        link = clean_address(link or '')
        if link and NOT_AN_API.search(link):
            return
        item, whole = self.current, re.compile(r'(?i)https?://')
        if item is not None and re.match(r'/\w', link) and re.fullmatch(r'(?i)https?://[^/?#]+/?', item['url'] or '') and not (item['request'] or item['response']):
            item['domain'], item['url'] = item['url'], ''  # Only the domain was said until now. It is put in front of the path when all is read.
        if item is not None and whole.match(link) and whole.match(item['url']) and environment != item['environment'] and link != item['url'] and (same_address(item['url'], link) or route(item['url']).split('/')[-1] == route(link).split('/')[-1]):
            # The same API at two places, one for testing and one for production.
            if document_links.better(environment, item['environment']):
                item['url'], link = link, item['url']
                item['environment'], environment = environment, item['environment']
            item['others'].append((environment, link))
            item['method'], item['rank'] = item['method'] or method.upper(), max(rank, item['rank'])
            return
        if item is not None and link and item['url'] and not same_address(item['url'], link):
            if rank == 3 and item['rank'] == 3 and (item['request'] or item['response']):
                # A second address after a sample is another API in the same section.
                item = self.start(self.pending or f'{method} {place(link)}'.strip()[:90], page, level=item['level'], number=item['number'])
            elif rank <= item['rank']:
                return
            else:
                item['url'] = ''
        if item is not None and item.get('part') and link and rank >= 2:
            # "Error responses" and other shared parts have no address: the next API begins here.
            item = self.start(self.pending or f'{method} {place(link)}'.strip()[:90], page, level=item['level'])
        item = item or self.open(page)
        if link and (not item['url'] or link.startswith('http') and not item['url'].startswith('http') and not re.match(r'[{<\[]', item['url']) and rank >= item['rank']):
            if item['url'] and re.fullmatch(r'(?i)https?://[^/?#]+/?', link):
                item['domain'] = link  # The path came first, and now the domain.
                return
            item['url'], item['rank'], item['environment'] = link, max(rank, item['rank']), environment
            if item.get('first') and place(link).strip('/') and place(link) != link or item.get('first') and link.startswith('/'):
                item['name'], item['level'], item['number'] = item.pop('first')
        if method and not item['method']:
            item['method'] = method.upper()

    def find_address(self, text, page):
        """The address in a line. A bare address counts only when the line says that it is one."""
        text, environment, others = document_links.one_of(in_english(text))
        found = self.find_one(text, page, environment)
        if others and self.current is not None and self.current['url'] and any(same_address(self.current['url'], link) for _, link in others):
            self.current['others'] += [one for one in others if one not in self.current['others']]
        return found

    def find_one(self, text, page, environment):
        word = ONE_WORD.fullmatch(text) if len(text) < 90 else None
        if word and self.current is not None and (not self.current['url'] or re.fullmatch(r'(?i)https?://[^/?#]+/?', self.current['url'])):
            self.address('', '/' + word[1].lstrip('/'), page, 2)
            return True
        if '/' not in text and not METHOD_ONLY.search(text):
            return False
        said = re.search(r'https?://', text)
        if said and document_links.OTHERS.search(text[:said.start()]) and not (self.current is not None and document_links.OTHERS.search(self.current['name'])):
            return False  # "Callback URL of Airtel: https://...": the address of something else.
        found = ENDPOINT.search(text) or SMALL_ENDPOINT.search(text)
        if found:
            self.address(found[1], found[2], page, 3, environment)
            return True
        labelled = LABELLED_URL.search(text)
        if labelled and not re.match(r'(?i)\s*(?:\w+ )?base\b', text):
            turned = re.search(rf'[(\[\s]({VERB})\b\W*$', text)
            self.address(labelled[1] or (turned[1] if turned else ''), labelled[2], page, 3 if labelled[1] else 2, environment)
            return True
        turned = TURNED.search(text)
        if turned:
            self.address(turned[2], turned[1], page, 3, environment)
            return True
        prose = IN_PROSE.search(text)
        if prose:
            self.address(prose[1], prose[2], page, 2, environment)
            return True
        alone = PLACE_ONLY.fullmatch(text)
        if alone:
            self.address(alone[2] or '', alone[1], page, 2, environment)  # The address in a line of its own, below "POST".
            return True
        behind = BEHIND_ANYTHING.match(text)
        if behind and not document_links.tail(behind[2].strip()):
            self.address(behind[1], behind[3], page, 3, environment)
            return True
        alone = METHOD_ONLY.search(text)
        if alone:
            self.address(alone[1], '', page, 2)
            return True
        bare = URL.search(text)
        # In the introduction it is the address of all APIs, and document_address.py reads it there.
        if bare and self.current is not None and not (self.titled and self.current['base'] == self.document) and not re.match(r'(?i)\s*(?:\w+ )?base\b', text):
            said = key(title(document_links.without(text[:bare.start()] + bare[0])))
            if self.names.get(said, self.current) is self.current:  # Else it stands in a list, behind the name of another API.
                self.address('', bare[0], page, 1, environment)
        return False

    def sample(self, fmt, payload, repairs, page):
        if fmt == 'JSON' and isinstance(payload, dict) and sum(isinstance(value, str) and bool(re.match(r'process\.env\b|import\.meta\.env\b|os\.(?:environ|getenv)\b|env\(', value)) for value in payload.values()) > 1:
            return 'headers', {'format': fmt, 'payload': payload, 'page': page}  # The settings of a program that calls it.
        if fmt == 'JSON' and only_headers(payload):
            # "Request headers" shown as JSON: they say how to call it, and are no message.
            self.open(page)
            for name, value in payload.items():
                self.header(str(name), str(value))
            self.in_headers = False
            return 'headers', {'format': fmt, 'payload': payload, 'page': page}
        item = self.open(page)
        answer = looks_like_response(payload, fmt)
        certain = bool(self.role) and self.label and not self.used
        role, failed = self.role, self.failed
        if role == 'request' and certain and item['request'] and (item['response'] or item['errorResponse']) and not answer:
            old, new = names_of(item['request']['payload'], item['request']['format']), names_of(payload, fmt)
            if len(old & new) < .6 * len(old | new):
                # A whole pair is there and another request follows that is not a second example: the next API, without a heading.
                label = (self.role, self.failed, self.label)
                item = self.start(self.pending or None, page, level=item['level'], number=item['number'])
                self.side(label)
        if certain and role == 'request' and item['request'] and not answer:
            self.used, self.pending = True, ''
            return 'request', {'format': fmt, 'payload': payload, 'page': page}  # Another example of the same request.
        if role is None or not certain and not (role == 'request' and item['request'] is None and not answer) or role == 'request' and item['request'] is not None:
            by_order = answer or item['request'] is not None or item['method'] == 'GET'
            if role != 'response':
                role, failed = ('response', False) if by_order else ('request', False)
        record = {'format': fmt, 'payload': payload, 'page': page}
        if LABEL in repairs:
            record['dotted'] = True
        side = role
        first = item['response']
        if certain and role == 'response' and not failed and first and not first.get('sure') and item['request'] is None and item['method'] != 'GET' and not looks_like_response(first['payload'], first['format']) and names_of(first['payload'], first['format']) != names_of(payload, fmt):
            # “Returns the member.”, a sample, and then “Response:” with another one: the first was the request.
            item['request'], item['response'] = first, None
        if role == 'response':
            looks_bad = looks_failed(payload, fmt)
            if item['response'] is not None and not failed and not item['errorResponse'] and item['response']['format'] == fmt:
                said = [by_path(one, fmt) for one in (item['response']['payload'], payload)]
                looks_bad = looks_bad or bool(yes_and_no(*said))
            if failed or looks_bad and item['response'] is not None:
                side = 'errorResponse'
                item['errorResponse'] = item['errorResponse'] or record
            elif item['response'] is None:
                item['response'] = record
            elif certain and not looks_bad and not item['response'].get('sure') and item['response']['format'] == fmt and not names_of(payload, fmt) & names_of(first['payload'], fmt):
                # “You get no receipt but {"problem": "…"}” in the text, and below “Response:” the one that is meant.
                item['errorResponse'] = item['errorResponse'] or item['response']
                item['response'] = record
            elif not looks_bad and not item['response'].get('sure') and looks_failed(item['response']['payload'], item['response']['format']):
                # The failed example was shown first.
                item['errorResponse'] = item['errorResponse'] or item['response']
                item['response'] = record
        elif item['request'] is None:
            item['request'] = record
        if certain:
            record['sure'] = True
        if repairs and record in (item['request'], item['response'], item['errorResponse']):
            name = 'failure' if side == 'errorResponse' else side
            item['warnings'].append(f'Page {page}: ' * bool(page) + f'Repaired the {name} sample: {", ".join(repairs)}.')
        self.used, self.pending = True, ''
        return side, record

    # ------------------------------------------------ lines

    def on_the_wire(self, text, page):
        """Lines of an HTTP message or a curl command: they say for sure what the next sample is."""
        bare = text.strip()
        ask = re.match(rf'({VERB})\s+(\S+)\s+HTTP/[\d.]+', bare)
        if ask:
            self.address(ask[1], ask[2], page, 3)
            self.wire, (self.role, self.failed, self.label, self.used) = 'request', ('request', False, True, False)
            return True
        if self.wire is None and self.called and (told := re.match(r'([A-Za-z][\w-]*)\s*:\s*\S', bare)) and _HEADER_NAME.fullmatch(told[1]) and self.current is not None:
            # “POST /auth/token” and its headers below it: a call as it goes over the wire, without the version.
            self.wire = 'request'
            if self.called != 'GET':
                self.role, self.failed, self.label, self.used = 'request', False, True, False
        if bare:
            call = re.fullmatch(rf'({VERB})\s+(?:https?:/)?/[^\s]*', bare)
            self.called = call[1].upper() if call else ''
        answer = re.match(r'HTTP/[\d.]+\s+(\d{3})\b', bare)
        if answer:
            self.wire, (self.role, self.failed, self.label, self.used) = 'response', ('response', int(answer[1]) >= 400, True, False)
            return True
        header = re.match(r'([A-Za-z][\w-]*)\s*:\s*(\S.*)$', bare)
        if self.wire in ('request', 'response'):
            if header:
                item = self.current
                if self.wire == 'request' and item is not None:
                    if header[1].lower() == 'host' and item['url'].startswith('/'):
                        # The message does not say whether it is http or https, so the scheme is given only when the document does.
                        host = header[2].strip()
                        item['url'] = next((f'{scheme}://' for scheme in ('https', 'http') if any(re.search(rf'(?<!["\'=]){scheme}://{re.escape(host)}', b.text) for b in self.blocks)), '') + host + item['url']
                    elif header[1].lower() != 'host':
                        self.header(header[1], header[2])
                return True
            form = self.wire == 'request' and self.current is not None and any('urlencoded' in str(h.get('example')) for h in self.current['headers'])
            if form and not bare:
                return True  # The empty line before the body of the form.
            if form and re.fullmatch(r'[\w.\[\]-]+=[^\s&]*(?:&[\w.\[\]-]+=[^\s&]*)*', bare):
                # grant_type=client_credentials: the body of a form.
                self.form.update(pairs_of(bare))
                self.wire = 'curl'
                self.end_wire(page)
                return True
            self.wire = None
        curl = re.search(r'\bcurl(?:\.exe)?\s+(?=[-\'"h{$\\])', text)
        if curl or self.wire == 'curl' and re.match(r'''\s*(?:-{1,2}[A-Za-z]|['"]|https?:|\}|\\)''', text):
            if curl:
                self.end_wire(page)
            self.wire, (self.role, self.failed, self.label, self.used) = 'curl', ('request', False, True, False)
            link = re.search(r'''(?:--url\s+|\s|^)['"]?((?:https?://|\{\{?[\w .-]+\}\}?/|\$\{?\w+\}?/)[^\s'"\\]+)''', text)
            method = re.search(rf'''(?:-X|--request)\s*['"]?({VERB})''', text)
            data = re.search(r'''(?:^|\s)(?:-d|--data(?:-raw|-binary|-urlencode|-ascii)?|-F|--form(?:-string)?|--json)\b''', text)
            if link or method:
                self.address(method[1] if method else '', link[1] if link else '', page, 3)
            if data and self.current is not None and not self.current['method'] and not re.search(r'\s(?:-G|--get)\b', text):
                self.current['method'] = 'POST'  # curl sends a POST when the command carries a body.
            for name, value in re.findall(r'''(?:-H|--header)\s+['"]([\w-]+)\s*:\s*([^'"]*)''', text):
                self.header(name, value)
            for _, pairs in re.findall(r'''(?:-d|--data(?:-raw|-binary|-urlencode|-ascii)?|-F|--form(?:-string)?)\s+(['"]?)([\w.\[\]-]+=.*?)\1(?=\s|\\|$)''', text):
                self.form.update({k: v.strip('"') for k, v in pairs_of(pairs).items()})
            return True
        if self.wire == 'curl':
            self.end_wire(page)
        return False

    def command(self, command, page):
        """A cURL command: the address, the headers and the body of a request."""
        from app.transformations.document_specs import name_from_address
        self.end_wire(page)
        link, item = clean_address(command.url), self.current
        if item is not None and link and item['url'] and (item.get('called') or item['rank'] == 3 and (item['request'] or item['response'])) \
                and (not (one_api(item['url'], link) or same_address(item['url'], link) and '?' not in item['url'] + link) or item['method'] != command.method and item.get('called')):
            # Another address, or another method for it, is another API, although no heading says so.
            known = next((one for one in self.operations if one['url'] and one['method'] == command.method and one_api(one['url'], link)), None)
            if known:
                self.current = known
                self.forget()
            else:
                if item['base'] == self.document and item.get('called'):
                    item['name'] = name_from_address(item['url']) or item['name']  # The title of the document is about all of them.
                self.start(re.sub(r'^[#\s]+', '', self.pending) or name_from_address(link) or f'{command.method} {link}'[:90], page, level=item['level'], number=item['number'])
        self.address(command.method, command.url, page, 3)
        item = self.open(page)
        item['called'] = True
        if command.method and item['url'] and same_address(item['url'], clean_address(command.url)) and not (item['request'] or item['response']):
            item['method'] = command.method  # A command cannot be wrong about it.
        for name, value in command.headers:
            self.header(name, value)
        self.role, self.failed, self.label, self.used = 'request', False, True, False
        found = next((one for one in find_payloads(command.body) if one[2] is not None), None) if command.body else None
        if found:
            item['bodied'] = True
            self.sample(found[1], found[2], found[3], page)
        elif command.fields:
            self.sample('JSON', dict(command.fields), ['read key=value pairs as fields'], page)
        elif command.body and re.match(r'\s*[{\[<]', command.body):
            self.problems.append((f'Page {page}: ' if page else '') + 'The body of a cURL command could not be read. Check it for missing quotes, commas or tags.')
        # What stands below a command is what the partner answers.
        self.role, self.failed, self.label, self.used = 'response', False, False, False

    def end_wire(self, page=None):
        if self.wire == 'curl':
            if self.form:
                self.sample('JSON', dict(self.form), ['read key=value pairs as fields'], page)
            elif self.current is not None and not self.current['method'] and self.current['url']:
                self.current['method'] = 'GET'
            self.used = True
        self.form, self.wire = {}, None

    def header(self, name, value):
        item = self.current
        if item is not None and name.lower() not in {h['name'].lower() for h in item['headers']} and name.lower() not in ('content-length', 'date', 'connection', 'user-agent', 'host'):
            item['headers'].append({'name': name, 'example': f"{'Basic' if re.match(r'(?i)basic', value.strip()) else 'Bearer'} …" if 'auth' in name.lower() else value.strip()[:200]})

    def line(self, text, page):
        """One line of text outside the samples."""
        if self.on_the_wire(text, page) or len(text) > 1000:
            return
        bare = text.strip()
        carried = IN_PATH.match(bare)
        if carried and self.current is not None and '{' + carried['name'] + '}' in self.current['url']:
            # "Path parameter: projectId — the one of the list (e.g. PRJ-77)."
            shown = SAID_EXAMPLE.search(carried['said'])
            self.current['carried'].append({'name': carried['name'], 'place': 'path', 'required': True, 'evidence': bare[:300], 'description': carried['said'][:300], **({'example': shown[1].strip(' .)')} if shown else {})})
            self.keep(text)
            return
        if in_address(bare):
            self.side(('request', False, True))
            self.in_address = True
            return
        alone = VERB_ALONE.fullmatch(bare)
        if alone and not self.expect and (not alone['where'] or document_links.environment(alone['where'])):
            # "Staging POST:", and the address in the next line.
            self.pending = ''
            self.expect, self.ahead = 'url', (alone['verb'], document_links.environment(alone['where'] or '') or '')
            return
        if self.expect:
            wanted, self.expect = self.expect, None
            (verb, where), self.ahead = self.ahead, ('', '')
            if wanted == 'method' and re.fullmatch(rf'(?i){VERB}\W*', bare):
                self.address(re.match(r'\w+', bare)[0], '', page, 2)
                return
            if wanted == 'url' and re.match(_BASE + r'|[\w.-]+(?::\d+)?/', bare) and ' ' not in re.sub(r'\{[^{}]{1,40}\}', '', bare):
                self.address(verb, re.sub(rf':(?:{VERB})\W*$', '', bare) if verb else bare, page, 3 if verb else 2, where)
                return
            if verb and self.current is not None and not self.current['method']:
                self.current['method'] = verb
        split = re.match(r'\s*(?:[•*–-]\s*)?([^:=|\n]{1,60}?)\s*(?::-?|=>?|\s[-–—]|\|)\s+(.*)$|\s*([^:\n]{1,60}?)\s*(?::-?|=>)?\s*-?$', text)
        head, value = ((split[1], split[2]) if split[1] is not None else (split[3], '')) if split else ('', '')
        kind = label_kind(head) if head else None
        if kind in ('method', 'url') and not value.strip():
            self.expect = kind
            return
        if kind == 'method' and re.match(rf'(?i)\W*({VERB})\b', value):
            verb = re.match(rf'(?i)\W*({VERB})\b[\s:|]*(\S*)', value)
            self.address(verb[1], verb[2] if re.match(_BASE, verb[2]) else '', page, 2)
            return
        if kind == 'headers':
            self.in_headers = True
            if value and re.match(r'[\w-]+\s*:', value):
                self.header(*value.split(':', 1))
            return
        if kind == 'name' and value.strip() and not re.match(r'/\w', value.strip()):
            self.named(value, page)
            return
        if kind in ('request', 'response', 'error'):
            self.side(role_of(head) or ('request' if kind == 'request' else 'response', kind == 'error', True))
            if value:
                self.find_address(value, page)
            return
        address = self.find_address(text, page)
        if kind in ('about', 'codes', 'url'):
            return
        found = role_of(text)
        if found and not (address and not found[2]):
            self.side(found)
        elif not found and len(bare) <= 90 and not re.search(r'[.!?,;]$', bare) and not address and re.search(r'[A-Za-z]{3}', bare) and not re.search(r'[{}<>=|]', bare):
            self.pending = title(bare)

    def flush(self):
        """The lines that were collected: samples can run over many of them."""
        if not self.run:
            return
        lines = [(line, page) for text, page in self.run for line in text.translate(QUOTES).split('\n')]
        self.run = []
        pieces, starts, total, tag = [], [], 0, False
        for line, page in lines:
            if pieces:
                # A tag that a printed page breaks over two lines is one tag again.
                before = pieces[-1].rstrip()
                glue = '\n' if not tag else ' ' if re.search(r'''["'?]$|<[\w:.-]+$''', before) and re.match(r'\s*[\w:.-]+\s*=|\s*\??/?>', line) else ''
                if tag:
                    pieces[-1], line = before, line.lstrip()
                    total = sum(map(len, pieces)) if len(pieces) < 50 else total
                pieces.append(glue)
                total += len(glue)
            starts.append((total, page))
            pieces.append(line)
            total += len(line)
            last = line.rfind('<')
            tag = last > line.rfind('>') and line[max(last - 1, 0):last] != '<' and bool(re.match(r'<[/?A-Za-z]', line[last:last + 2])) and len(line) - last < 400 or tag and '>' not in line and len(line) < 400
        text = ''.join(pieces)
        at = 0
        def page_of(position):
            nonlocal at
            while at + 1 < len(starts) and starts[at + 1][0] <= position:
                at += 1
            return starts[at][1]
        def between(begin, end):
            position, group = begin, []
            def listed():
                """Lines that name one field each are read like a table; other lines one by one."""
                item = self.current
                rows = field_list([(line, found) for line, found, _ in group], self.role is not None and self.label and not self.used or self.in_headers, item is not None and bool(item['method'] or item['rank'] >= 2)) if group else None
                if rows:
                    sides = field_sides(rows)
                    if sides:
                        self.fields(rows, sides, group[0][2])
                        for _, fields in sides:
                            for field in fields:
                                # What the document says, word for word.
                                field['evidence'] = next((line.strip() for line, found, _ in group if found[0][0] == field['name'] or re.sub(r'\[\w*\]', '.0', found[0][0]) == field['name']), field['evidence'])
                else:
                    for line, _, page in group:
                        self.line(line, page)
                group.clear()
            before_it = False  # Whether a line stands right above this one.
            for line in text[begin:end].splitlines(keepends=True):
                if line.strip():
                    bare = line.rstrip('\n')
                    if not re.match(r'\s*[{}\[\]"]+[,;\s]*$|\s*</?[A-Za-z][^>]*>\s*$', line):
                        # "Request:" above a list of fields is its label, not the first of them.
                        label = bare.rstrip().endswith((':', '**', '：')) and (role_of(bare) or label_kind(bare))
                        found = field_line(bare) if self.wire is None and not label else None
                        if group and not label and before_it and goes_on(group[-1][0], bare, found) and (whole := field_line(f'{group[-1][0].rstrip()} {bare.strip()}')):
                            group[-1] = (f'{group[-1][0].rstrip()} {bare.strip()}', whole, group[-1][2])
                        elif found:
                            group.append((bare, found, page_of(position)))
                        else:
                            listed()
                            self.line(bare, page_of(position))
                    self.keep(bare)
                before_it = bool(line.strip())
                position += len(line)
            listed()
        def commands():
            """The samples of the text. A cURL command is one thing: it says what its body is for."""
            begin = 0
            for command in document_curl.find(text):
                for position, *rest, end in find_payloads(text[begin:command.start], ends=True):
                    yield begin + position, *rest, begin + end
                yield command.start, 'cURL', command, [], '', command.end
                begin = command.end
            for position, *rest, end in find_payloads(text[begin:], ends=True):
                yield begin + position, *rest, begin + end
        before = 0
        for position, fmt, payload, repairs, problem, end in commands():
            between(before, position)
            page = page_of(position)
            if fmt == 'cURL':
                self.command(payload, page)
                self.keep(text[position:end])
                before = end
                continue
            if problem:
                self.problems.append((f'Page {page}: ' if page else '') + problem)
                if self.current is not None:
                    # It cannot be read, but it shows which type it is.
                    self.current.setdefault('unread', {}).setdefault(self.role or ('response' if self.current['request'] else 'request'), fmt)
            else:
                side, record = self.sample(fmt, payload, repairs, page)
                self.form = {}
                if page in self.scanned and record is self.current.get(side):
                    record['picture'] = True
                    self.current['pictures'].append({'side': side, 'page': page, 'read': True, 'corrected': [], 'unconfirmed': []})
            self.keep(text[position:end])
            before = end
        between(before, len(text))
        self.end_wire()

    # ------------------------------------------------ headings

    def deeper(self, level, number, item):
        if number and item['number']:
            return len(number) > len(item['number']) and number[:len(item['number'])] == item['number']
        if level is not None and item['level'] is not None:
            return level > item['level']
        return False

    def above(self, level, number, item):
        """A heading of a higher rank ends the API before it."""
        if number and item['number']:
            return len(number) < len(item['number'])
        return level is not None and item['level'] is not None and level < item['level']

    def heading(self, text, page, level=None):
        self.flush()
        text = re.sub(r'\s+', ' ', text.translate(QUOTES)).strip()
        number, name, item = number_of(text), title(text, 300), self.current
        found = ENDPOINT.search(name) or SMALL_ENDPOINT.search(name)
        method, link = (found[1].upper(), clean_address(found[2])) if found else ('', '')
        if found:
            # "POST /pay  Bill Payment", "Bill Payment [POST /pay]"
            around = (name[:found.start()] + ' ' + name[found.end():]).strip()
            rest = title(re.sub(r'^[\s:|()\[\]–-]+|[\s:|()\[\]–-]+$', '', around))
            if rest and not is_generic(rest) and not re.fullmatch(r'\(.*\)|\W*(?:authenticated|public|private|internal|deprecated|new|beta|optional|no auth\w*)\W*', around, re.I):
                name = rest
            elif item is not None and not item['url'] and not (item['request'] or item['response']) and (self.deeper(level, number, item) or level is None) and item['base'] != self.document:
                item['took'] = f'{method} {place(link)}'[:90]
                self.address(method, link, page, 3)
                self.keep(text)
                return
            else:
                name = f'{method} {place(link)}'[:90]
        beside = URL.search(name) if not found else None
        if beside:
            # "Account Validation (https://...)": a name, and where the API is.
            name = title(document_links.without(name), 300) or name
        name = name[:90]
        if not found and label_kind(name) in ('url', 'method') and item is not None:
            self.line(text if beside else name, page)
            self.keep(text)
            return
        generic, part = is_generic(name) and not NUMBERED_API.fullmatch(without_role(name)), bool(PART.fullmatch(english(name).strip()))
        if not found and not generic and ASIDE.fullmatch(english(name).strip()) and (item is None or not self.deeper(level, number, item) or not (item['url'] or item['request'] or item['response'])):
            self.start(name, page, level, number, part=True)
            self.keep(text)
            return
        if not found and (generic or part):
            codes = CODES.search(english(name).lower())
            ends = False
            if item is not None:
                begun, ranked = bool(item['url'] or item['request'] or item['response']), bool(number and item['number'] or level is not None and item['level'] is not None)
                said = role_of(name)
                # “Response Body” in larger letters than the name of the API still belongs to it.
                its_own = said and said[2] and not number and begun and item[said[0]] is None and not (said[0] == 'request' and item['response'])
                ends = self.above(level, number, item) and not its_own or not self.deeper(level, number, item) and bool(codes and begun or part and not generic and (ranked or not begun))
            if ends:
                self.start(name, page, level, number, part=True)
            else:
                if part and not generic and item is not None and item['name'] == self.document and not begun:
                    item['first'] = title(name), level, number  # "1. Authorization" below the title of the document: an API when an address follows.
                self.line(text if beside else name, page)
            self.keep(text)
            return
        if not self.document:
            # A title stands above everything, and there is only one of it. Else this is the first API of a document without a title of its own.
            above = [b.level for b in self.blocks if b.kind == 'heading' and b.level is not None]
            self.document, self.titled = name, level is None or above.count(level) == 1 and level == min(above)
        bare, about = split_role(name)
        bare = bare or name
        only = found and name == f'{method} {place(link)}'[:90]
        known = next((o for o in self.operations if o['url'] and o['method'] in ('', method) and route(o['url']) == route(link) and place_query(o['url']) == place_query(link)), None) if only else self.names.get(key(bare))
        parent = item
        while parent is not None and not self.deeper(level, number, parent):
            parent = parent['part_of']
        if known is not None and bare == name and known['part_of'] is not None and known['part_of'] is not parent and parent is not None and not re.match(r'(?i)(?:appendi|annex)', parent['name']):
            known = None  # "Limits" below every API is a part of each of them. In an appendix it is the API itself.
        if parent is not None and parent.get('took') and found and name == f'{method} {place(link)}'[:90]:
            # The heading above names a group of addresses, not only the first one.
            parent['name'], parent['took'] = parent['took'], None
        if known is not None and (known is not item or bare != name or found):
            # “Payment request” and “Payment response” are two halves of one API, also when the samples come in an appendix.
            self.current = known
            known['level'], known['number'] = level, number
            if known.get('listed') and bare == name:
                known['name'] = bare  # A narrow column breaks "Balance Enquir y". The heading does not.
            self.forget()
            self.pending = ''
            if bare != name and known['name'] != bare and without_role(known['name']) == bare:
                known['name'] = bare
        else:
            self.start(name, page, level, number, base=bare)
            self.current['part_of'] = parent
        if bare != name:
            said = role_of(about)
            if said:
                self.side(said)
        if found:
            self.address(method, link, page, 3)
        elif beside:
            _, environment, _ = document_links.one_of(text)
            self.address('', beside[0], page, 2, environment)
        elif re.search(r'\s/\w', text):
            self.find_address(text, page)
        self.keep(text)

    def titles(self):
        """Lines that name an API although they are no headings: numbered ones, and short ones before an address, a label or a sample."""
        marks, blocks = set(), self.blocks
        numbers = [number_of(b.text) if b.kind == 'text' and len(b.text) < 120 and '\n' not in b.text.strip() else None for b in blocks]
        def shape(at):
            block = blocks[at]
            text = block.text.strip()
            return block.kind == 'text' and '\n' not in text and len(text) <= 100 and bool(TITLE.fullmatch(text)) and len(text.split()) <= 11 and not label_kind(text) and not is_generic(title(text)) \
                and not re.search(r'[A-Za-z0-9)]\.(?: |$)|\b(?:is|are|will|must|should|please|the following)\b', text) and not PART.fullmatch(title(text)) and not ASIDE.fullmatch(title(text)) and not ENDPOINT.search(text) and not (role_of(text) or (0, 0, 0))[2] and not re.fullmatch(rf'\W*(?:{VERB}|HTTPS?)\W*', text) and not _FIELD_WITH_TYPE.match(text)
        def ahead(at):
            for j in range(at + 1, min(at + 9, len(blocks))):
                block = blocks[j]
                if block.kind == 'heading':
                    return False
                if block.kind != 'text':
                    return block.kind == 'code' or block.kind == 'table' and (bool(field_sides(block.rows)) or sum(label_kind(r[0]) in CARD for r in block.rows if r) >= 2)
                text = block.text.strip()
                if re.match(r'[{<\[]\s*["A-Za-z{\n]', text) or ENDPOINT.search(text) or LABELLED_URL.search(text) or METHOD_ONLY.search(text) or re.match(r'curl\b', text):
                    return True
                said = role_of(text)
                if said and said[2]:
                    return said[0] == 'request'
                if shape(j) and (block.strong or block.gap or numbers[j]):
                    return False
            return False
        def explains(at):
            """A line right below the name of an API says what it does: "Permet de connaître le statut d'un paiement"."""
            above = blocks[at - 1] if at else None
            named = above is not None and (above.kind == 'heading' or at - 1 in marks) and not is_generic(title(above.text)) and not PART.fullmatch(title(above.text)) and not ASIDE.fullmatch(title(above.text))
            return named and not blocks[at].strong and len(blocks[at].text.split()) >= 5
        for at, block in enumerate(blocks):
            if block.kind != 'text' or len(block.text) > 120:
                continue
            number = numbers[at]
            if number or re.match(r'(?i)\s*(?:step|etape|étape|passo)\s*\d+\s*[:.)–-]', block.text):
                siblings = number and (at + 1 < len(blocks) and numbers[at + 1] and numbers[at + 1] == number[:-1] + (number[-1] + 1,) or at and numbers[at - 1] and numbers[at - 1] == number[:-1] + (number[-1] - 1,))
                # “3. charged - what the customer paid”, “4. requestNo - unique number”: a list of fields.
                fields_ = siblings and _NUMBERED_FIELD.match(block.text) and any(0 <= j < len(blocks) and numbers[j] and _NUMBERED_FIELD.match(blocks[j].text) for j in (at - 1, at + 1))
                if NUMBERED.fullmatch(block.text) and not fields_ and (not siblings or ahead(at)):
                    marks.add(at)
            elif shape(at) and (block.strong or block.gap) and ahead(at) and not explains(at):
                marks.add(at)
        return marks

    # ------------------------------------------------ tables

    def table(self, block):
        rows = [[(cell or '').translate(QUOTES) for cell in row] for row in block.rows if any((c or '').strip() for c in row)]
        if not rows:
            return
        rows = in_one_box(rows)
        page, wide = block.page, max(len(r) for r in rows)
        if all(sum(bool(c.strip()) for c in row) == 1 for row in rows) and (wide == 1 or any(SAMPLE.search(c) or c.strip() in '{[' for row in rows for c in row if c.strip())):
            # A box around text. A page break can cut it into rows.
            first, second = next(c for c in rows[0] if c.strip()).strip(), next((c for c in rows[1] if c.strip()), '').strip() if len(rows) > 1 else ''
            if re.fullmatch(rf'(?:{VERB})\s+/?[^\s]+', first) and (told := re.match(r'([A-Za-z][\w-]*)\s*:\s*\S', second)) and _HEADER_NAME.fullmatch(told[1]):
                rows = [[first + ' HTTP/1.1'], *rows[1:]]  # The call as it goes over the wire, only without the version.
            self.run += [(next(c for c in row if c.strip()), page) for row in rows]
            return
        self.flush()
        while wide > 1 and len(rows) > 1 and sum(bool(c.strip()) for c in rows[0]) == 1 and rows[0][0].strip() and not label_kind(rows[0][0]) and not SAMPLE.search(rows[0][0]) and not role_of(rows[0][0]):
            # A title that runs over the whole table.
            self.run.append((rows[0][0], page))
            self.flush()
            rows = rows[1:]
        samples = any(SAMPLE.search(cell) for row in rows for cell in row)
        top, first = [label_kind(c) for c in rows[0]], [label_kind(r[0]) for r in rows]
        header = columns(rows[0])
        turned = across(rows) if not samples else None
        if turned:
            self.overview(turned, ['name'] + [label_kind(cell) for cell in turned[0][1:]], page)
            return
        held = {k for k in top if k in CARD}
        if len(rows) >= 2 and len(held) >= 2 and not ('codes' in top and 'name' not in top) and not ({'type', 'required', 'length'} & set(header) and not {'method', 'url'} <= held) and (held & {'url', 'request', 'response'} or {'method', 'name'} <= held) and wide >= 2:
            if held <= {'request', 'response', 'error', 'headers'}:
                self.beside(rows, top, page)
            elif len(rows) == 2 and not held & {'name', 'about'} and self.current is not None and not self.current['url']:
                # One row without a name is about the API that the section describes.
                self.card([list(pair) for pair, kind in zip(zip(*rows), top) if kind], page)
            else:
                self.overview(rows, top, page)
            return
        if wide >= 2 and len({k for k in first if k in CARD}) >= 2 and sum(k in CARD for k in first) * 3 >= len(rows):
            self.card(rows, page)
            return
        if not samples and about_connection(rows):
            for row in rows:
                self.line(': '.join(cell.strip() for cell in row if cell.strip()), page)
            self.keep('\n'.join(row_text(row) for row in rows))
            return
        service = next((i for i, k in enumerate(top) if k == 'name' and i != header.get('name')), None)
        if service is not None and 'name' in header and len(header) >= 2 and len(rows) > 2:
            self.matrix(rows, service, header, page)
            return
        sides = field_sides(rows)
        if sides and (not samples or {'type', 'required', 'length'} & set(header)):
            self.fields(rows, sides, page)
            self.keep('\n'.join(row_text(row) for row in rows))
            return
        code = next((i for i, c in enumerate(rows[0]) if re.fullmatch(r'(?i)\s*(?:http )?(?:status ?)?code\s*|status', english(c))), None)
        if samples:
            for number, row in enumerate(rows):
                for index, cell in enumerate(row):
                    if not cell.strip():
                        continue
                    if SAMPLE.search(cell):
                        said = role_of(rows[0][index]) if number and index < len(rows[0]) and len(rows[0][index]) < 60 else None
                        said = said or (role_of(row[0]) if index and len(row[0]) < 60 else None)
                        if said and said[2]:
                            self.side(said)
                        elif code is not None and number and re.match(r'\s*[1-5]\d\d\b', row[code]):
                            self.side(('response', int(re.match(r'\s*(\d)', row[code])[1]) >= 4, True))
                    self.run.append((cell, page))
                self.flush()
            return
        answers = [row[code].strip() for row in rows[1:] if code is not None and code < len(row) and re.fullmatch(r'\s*[1-5]\d\d\s*', row[code])]
        if answers and (len(rows) == 2 or sum(row[code].strip().lower() == rows[0][code].strip().lower() for row in rows if code < len(row)) == len(answers)):
            # What a printed Swagger page writes above each answer. An answer without a sample is followed by the next one at once.
            self.side(('response', answers[-1][0] in '45', True))
        elif wide < 3 and not (header.get('name') is not None) and not CODES.search(english(' '.join(rows[0])).lower()) and code is None:
            for row in rows:
                if not any(len(c) > 200 for c in row):
                    self.line(': '.join(c for c in row if c.strip()), page)
        self.keep('\n'.join(row_text(row) for row in rows))

    def fields(self, rows, sides, page):
        item = self.open(page)
        header = columns(rows[0])
        if self.in_headers or 'name' in header and re.fullmatch(r'(?i)\s*(?:http |request )?headers?(?: name)?\s*', english(rows[0][header['name']])):
            item['headers'] += [f for _, fields in sides for f in fields if f['name'].lower() not in {h['name'].lower() for h in item['headers']}]
            self.in_headers = False
            return
        placed = self.in_address or any(f.get('place') for _, fields in sides for f in fields)
        for side, fields in sides:
            side = side or self.role
            item['headers'] += [f for f in fields if f.get('place') in ('header', 'cookie') and f['name'].lower() not in {h['name'].lower() for h in item['headers']}]
            there = [f for f in fields if f.get('place') in ('path', 'query') or self.in_address and not f.get('place')]
            item['carried'] += there
            fields = [f for f in fields if f not in there and f.get('place') not in ('header', 'cookie')]
            if not fields:
                continue
            if side:
                item['tables'][side] += fields
            else:
                item['open_tables'].append(fields)
        if placed and (self.in_address or item['method'] == 'GET'):
            self.forget()  # What comes next is no part of the address, and a GET has nothing else to send.

    def matrix(self, rows, service, header, page):
        """One table with the fields of all APIs, and the name of the API in a column of its own."""
        groups, name, way = [], None, direction_column(rows[1:], header)
        for row in rows[1:]:
            said = title(re.sub(r'\s+', ' ', row[service])) if service < len(row) else ''
            if said and said != name:
                name = said
                groups.append((name, [rows[0]]))
            if groups:
                groups[-1][1].append(row)
        for name, part in groups:
            bare, about = split_role(name)
            known = self.names.get(key(bare or name))
            if known is None:
                self.start(bare or name, page, base=bare or name)
            else:
                self.current = known
                self.forget()
            if about and role_of(about):
                self.side(role_of(about))
            self.fields(part, field_sides(part, way), page)
            self.keep('\n'.join(row_text(row) for row in part))

    def card(self, rows, page):
        """A table about one API: a label in the first cell, and what it says in the others."""
        at = 0
        while at < len(rows):
            row = rows[at]
            header = columns(row)
            if 'name' in header and len(header) >= 2 and len([c for c in row if c.strip()]) >= 3:
                # Fields in the middle of the card, up to the next label.
                end = at + 1
                while end < len(rows) and not (label_kind(rows[end][0]) in CARD and len({c for c in rows[end] if c.strip()}) <= 2):
                    end += 1
                part = rows[at:end]
                sides = field_sides(part)
                if sides:
                    self.fields(part, sides, page)
                self.keep('\n'.join(row_text(r) for r in part))
                at = end
                continue
            at += 1
            kind = label_kind(row[0])
            value = '\n'.join(dict.fromkeys(c.strip() for c in row[1:] if c.strip()))
            if re.fullmatch(r'(?i)\s*(?:name|nom|nome|title)\s*:?\s*', row[0]) and value:
                kind = 'name'
            if kind == 'name' and value:
                self.named(value, page)
                self.keep(row_text(row))
                continue
            if kind in ('request', 'response', 'error', 'headers') and (SAMPLE.search(value) or '\n' in value or '=' in value):
                if kind == 'headers':
                    for line in value.splitlines():
                        if re.match(r'\s*[\w-]+\s*:', line):
                            self.open(page)
                            self.header(*line.strip().split(':', 1))
                    self.keep(row_text(row))
                    continue
                self.side(role_of(row[0]) or ('request' if kind == 'request' else 'response', kind == 'error', True))
                self.keep(row[0].strip())
                self.run.append((value, page))
                self.flush()
                continue
            if kind == 'url' and len(re.findall(r'(?i)https?://', value)) > 1:
                # One for testing and one for production: with the environment in the cell or above the column.
                for index, cell in enumerate(row[1:], 1):
                    above = rows[0][index] if index < len(rows[0]) and rows[0] is not row and document_links.environment(rows[0][index]) else ''
                    for line in filter(str.strip, cell.split('\n')):
                        self.line(f'{above} {row[0].strip()}: {line}'.strip(), page)
                self.expect = None
                self.keep(row_text(row))
                continue
            if kind == 'url' and '\n' in value and re.match(_BASE + '|www', value) and not re.search(r'[^\S\n]', value):
                value = value.replace('\n', '')  # A long address that the cell breaks.
            if kind == 'url' and value and not re.match(_BASE, value) and re.match(r'[\w.-]+(?::\d+)?/|[\w-]+$', value) and ' ' not in value.strip():
                self.address('', value, page, 2)
            else:
                self.line(': '.join([row[0].strip(), re.sub(r'\s*\n\s*', ' ', value)]) if value else row[0], page)
            self.expect = None
            self.keep(row_text(row))

    def overview(self, rows, top, page):
        """A table with one row for each API. What a row does not hold may follow in a section of its own."""
        outer = self.current, self.role, self.failed, self.label, self.used
        place = {kind: index for index, kind in reversed(list(enumerate(top))) if kind}
        for row in rows[1:]:
            cell = lambda kind: row[place[kind]].strip() if kind in place and place[kind] < len(row) else ''
            verb = re.match(rf'(?i)\W*({VERB})\b', cell('method') or cell('url'))
            link = re.sub(rf'(?i)^\W*{VERB}\b[\s:|]*', '', cell('url')).split('\n')[0].strip()
            name = title(re.sub(r'\s+', ' ', cell('name'))) or (title(cell('about')) if len(cell('about').split()) <= 8 else '') or f'{verb[1].upper() if verb else ""} {link}'.strip()[:90]
            if not name or not (cell('name') or link) or is_generic(name) and not link:
                continue
            known = self.names.get(key(name))
            if known is not None:
                self.current = known
                self.forget()
            else:
                self.start(name, page, listed=True)
            self.keep(name)
            if cell('about'):
                self.keep(cell('about'))
            if link and re.match(_BASE + r'|[\w.-]+(?::\d+)?/|[\w-]+$', link) or verb:
                self.address(verb[1] if verb else '', link.split()[0] if link and re.match(_BASE + r'|[\w.-]+(?::\d+)?/|[\w-]+$', link) else '', page, 3)
            for kind in ('request', 'response', 'error'):
                if cell(kind):
                    self.side(('request' if kind == 'request' else 'response', kind == 'error', True))
                    self.run.append((cell(kind), page))
                    self.flush()
        self.current, self.role, self.failed, self.label, self.used = outer

    def beside(self, rows, top, page):
        """Request and answer next to each other, with their labels above."""
        for index, kind in enumerate(top):
            if kind in ('request', 'response', 'error'):
                self.side(role_of(rows[0][index]) or ('request' if kind == 'request' else 'response', kind == 'error', True))
                self.keep(rows[0][index].strip())
                self.run.append(('\n'.join(row[index] for row in rows[1:] if index < len(row) and row[index].strip()), page))
                self.flush()

    # ------------------------------------------------ pictures

    def picture(self, block):
        """A picture counts only when it holds a sample. Logos, diagrams and photos are left out."""
        from app.transformations.document_payloads import ocr_repair
        self.flush()
        found = next(((fmt, payload, repairs) for _, fmt, payload, repairs, problem in find_payloads(ocr_repair(block.text)) if not problem), None) if block.text else None
        if found and self.current is not None:
            side, record = self.sample(found[0], found[1], found[2], block.page)
            if record is self.current.get(side):
                record['picture'] = True
                self.current['pictures'].append({'side': side, 'page': block.page, 'read': True, 'corrected': [], 'unconfirmed': []})
        elif self.current is not None and self.role and not self.used:
            side = 'errorResponse' if self.failed and self.role == 'response' else self.role
            if self.current.get(side) is None:
                # A sample label was followed by a picture nobody can read here.
                self.current['pictures'].append({'side': side, 'page': block.page, 'read': False, 'corrected': [], 'unconfirmed': []})

    # ------------------------------------------------ all of it

    def read(self):
        marks = self.titles()
        for index, block in enumerate(self.blocks):
            if block.kind == 'image':
                self.picture(block)
            elif block.kind == 'heading' or index in marks:
                self.heading(block.text, block.page, block.level)
            elif block.kind == 'table':
                self.table(block)
            elif block.kind == 'code':
                self.flush()
                self.run.append((block.text, block.page))
                self.flush()
            else:
                self.run.append((block.text, block.page))
        self.flush()
        self.join_parts()
        return self.operations, self.problems, self.document, self.preamble

    def join_parts(self):
        """Headings below an API that are no APIs themselves, such as "Special cases", give it what they hold."""
        filled = lambda o: bool(o['request'] or o['response'] or o['errorResponse'])

        def alike(one, two):
            """Two requests with the same fields are two examples of one API."""
            a, b = (names_of(o['request']['payload'], o['request']['format']) for o in (one, two))
            return len(a & b) >= .75 * len(a | b)
        whole = lambda o: bool(o['request'] and o['response'])
        children = {}
        for item in self.operations:
            if item['part_of'] is not None:
                children.setdefault(id(item['part_of']), []).append(item)
        gone = set()

        def give(item, part):
            for side in ('request', 'response', 'errorResponse'):
                item[side] = item[side] or part[side]
            for side in ('request', 'response'):
                item['tables'][side] += part['tables'][side]
            item['open_tables'] += part['open_tables']
            item['carried'] += part['carried']
            item['headers'] += [h for h in part['headers'] if h['name'].lower() not in {g['name'].lower() for g in item['headers']}]
            item['url'], item['method'] = item['url'] or part['url'], item['method'] or part['method']
            item['text'] += part['text']
            item['warnings'] += part['warnings']
            item['pictures'] += part['pictures']
            gone.add(id(part))
        for item in reversed(self.operations):
            parts = [c for c in children.get(id(item), []) if id(c) not in gone]
            if not parts:
                continue
            homeless = [c for c in parts if c['request'] and not c['url']]
            title_of_all = self.titled and item is self.operations[0] and item['base'] == self.document and not any(SCENARIO.search(c['name']) for c in homeless)
            if item['url'] and not filled(item) and (len(homeless) >= 2 and not all(alike(homeless[0], c) for c in homeless[1:]) or len(homeless) == 1 and title_of_all and homeless[0]['response']):
                # One address above several APIs is where all of them are.
                for part in homeless:
                    part['url'], part['method'], part['environment'], part['others'], part['inherited'] = item['url'], part['method'] or item['method'], item['environment'], list(item['others']), True
                continue
            asks = [c for c in parts if c['request'] and not c['response'] and not c['url']]
            answers = [c for c in parts if (c['response'] or c['errorResponse']) and not c['request'] and not c['url']]
            own = bool(item['url'] or filled(item))
            halves = not own and len(asks) == 1 and len(answers) >= 1 and not any(whole(c) or c['url'] for c in parts)
            if not own and not halves:
                continue
            for part in parts:
                if part['url'] and not (item['url'] and same_address(item['url'], part['url'])):
                    continue
                if whole(part) and whole(item):
                    continue
                give(item, part)
        # An address below a title such as "Partner API", which names no API, is where all of them are.
        first, rest = self.operations[0] if self.operations else None, [o for o in self.operations[1:] if filled(o) and id(o) not in gone]
        if first and first['url'] and first['level'] is None and not first.get('listed') and not (filled(first) or any(first['tables'].values()) or first['open_tables'] or first['carried']) and rest and not any(o['url'] for o in rest):
            for item in rest:
                item['url'], item['environment'], item['others'], item['inherited'] = first['url'], first['environment'], list(first['others']), True
        # A table that lists the APIs describes the ones that have a section of their own.
        listed = [o for o in self.operations if o.get('listed') and not filled(o) and o['url']]
        for item in self.operations:
            if filled(item) and item['url']:
                for row in listed:
                    if id(row) not in gone and row is not item and row['method'] in ('', item['method']) and route(row['url']) == route(item['url']) != '':
                        item['text'] = row['text'][1:] + item['text'] if len(row['text']) > 1 else item['text']
                        gone.add(id(row))
        self.operations = [o for o in self.operations if id(o) not in gone]
