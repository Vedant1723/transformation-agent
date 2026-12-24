"""The whole address of every API of a document.

Documents say the domain once, "Base URL: https://api.partner.com/v1" or a table with one address for UAT and one for production, and then only the
path of each API. Here both are put together. An API whose domain the document does not say gets the dummy address of the configuration, and says so.
"""
import os
import re
from urllib.parse import urlsplit

DUMMY = 'PARTNER_DUMMY_URL'
_HOST = r'(?:(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}|\d{1,3}(?:\.\d{1,3}){3}|localhost)'
_LINK = re.compile(rf'(?i)https?://(?:{_HOST}|[a-z][\w-]*(?=:\d))(?::\d{{2,5}})?(?:/[^\s"\'<>|,;)?#]*)?(?![\w-])')
# Without https:// only what ends like a domain is one: process.env, app.jar and pm.response are code.
_BARE = re.compile(r'(?i)(?<![\w@/.-])(?:(?:[a-z0-9-]+\.)+(?:com|net|org|io|africa|money|tech|cloud|app|online|systems|finance|bank|digital|mobi|biz|info|gov|edu|local|internal|example|co\.[a-z]{2}|(?<=\.[a-z]{2}\.)[a-z]{2}|(?<=\.[a-z]{3}\.)[a-z]{2})|\d{1,3}(?:\.\d{1,3}){3})(?::\d{2,5})?(?:/[\w./~-]*)?(?![\w@.(])')
_HERE = re.compile(r'(?i)^https?://(?:localhost|127\.|0\.0\.0\.0|\[?::1|host\.docker)')
TEST = re.compile(r'(?i)\b(?:uat|test(?:ing)?|sandbox|sand box|staging|stage|dev(?:elopment)?|demo|pre-?prod(?:uction)?|qa|sit|integration)\b|[/.-](?:uat|test|sandbox|staging|stg|dev|demo|qa|sit)\b|\b(?:uat|test|sandbox|staging|dev|demo|qa)[.-]')
LIVE = re.compile(r'(?i)\b(?:prod(?:uction)?|live)\b')
# What stands before an address that is about all APIs.
_LABEL = re.compile(r'(?i)\b(?:base|root|domain|host(?: ?name)?|server|gateway|service|environment|uat|test(?:ing)?|sandbox|staging|dev(?:elopment)?|demo|pre-?prod(?:uction)?|prod(?:uction)?|live|qa|sit|api)\b'
                    r'(?:[ _-]*(?:base|root|api|service|server|gateway|environment|env|test|web|rest|soap))*[ _-]*(?:url|uri|address|end-?points?|host|domain|link|path|server|ip|environment)?s?\b[^:=|\w]{0,4}(?:\([^)]{0,40}\))?\s*(?:[:=|–-]|\bis\b|$)')
_SAID = re.compile(r'(?i)\b(?:sent|send|submitted|posted|made|available|hosted|exposed|accessible|reachable|reached|accessed|located|found|served|listens?|runs?|call(?:s|ed)?|requests?|end-?points?|base|prefix(?:ed)?|relative)\b')
_NONE = re.compile(r'(?i)w3\.org|xmlsoap|schemas\.|openapis|swagger\.io|github|gitlab|wikipedia|postman\.com|postman\.co|google|microsoft|oracle\.com|ietf|iso\.org|jwt\.io|\bdocs?\.|\bdeveloper|/docs?\b|support|callback|webhook|notify|\.(?:png|jpe?g|gif|svg|pdf|docx?|xsd|css|js|html?|md|json|xml|ya?ml|txt|zip|py|java|php)$')
_CALLED = re.compile(r'(?i)callback|webhook|notif|redirect|return url|your (?:server|system|url|end-?point)|logo|website|e-?mail|contact|documentation|portal|download')
_HOLDER = re.compile(r'(?i)^(?:(?:\{\{?[\w .-]*\}?\}|<[\w .-]*>|\[[\w .-]*\]|\$\{[\w .-]*\})|(?:\w*(?:base|api|host|server|root)_?-?(?:url|uri|name)?|\w*_?ur[li]|localhost|127\.0\.0\.1)(?=[:/]))(?::(?:\d+|\{\{?\w+\}?\}))?')


def lines_of(block):
    """The lines of a block, and the rows of a table with one line each."""
    rows = getattr(block, 'rows', None)
    return [' | '.join(re.sub(r'\s+', ' ', str(cell or '')) for cell in row) for row in rows] if rows else str(getattr(block, 'text', '') or '').split('\n')


def _clean(link):
    return re.sub(r'[.,;:)\]*`]+$', '', link).rstrip('/')


def bases(lines):
    """[{'label', 'url'}]: the addresses that a document gives for all of its APIs, those for testing first."""
    found, waits = {}, ''
    for line in lines:
        text = re.sub(r'^\[\s*(?=\w[\w ]*:)|(?<=\w)\s*\]$', '', str(line).strip())  # [ Base URL: api.partner.com/v2 ]
        if not text:
            continue
        # A line of a sample says what a field holds, and an API has its own address on its own line.
        sample = re.match(r'[{}\[\]<]|"[^"]*"\s*:|curl\b|-H\b|--', text)
        label = waits or text
        waits = ''
        if sample or len(text) > 600:
            continue
        links = [m for m in _LINK.finditer(text)]
        before = text[:links[0].start()] if links else text
        named = _LABEL.search(before if links else label)
        if not links and named:
            links = [m for m in _BARE.finditer(text) if not re.search(r'(?i)\.(?:json|xml|pdf|docx?|html?|md|yaml)$', m[0])] if text != label or named.end() < len(text) else []
            if not links and len(text) < 60:
                waits = text  # "Base URL" stands above its address.
        for link in links:
            url = _clean(link[0])
            around = (label + ' ' if label != text else '') + text[max(0, link.start() - 160):link.start()]
            url = _with_scheme(url)
            if _NONE.search(url) or _HERE.search(url) or _CALLED.search(around[-80:]) or re.search(r'(?i)\b(?:GET|POST|PUT|PATCH|DELETE)\b[\s:|`]*$', text[:link.start()]):
                continue
            score = 3 if _LABEL.search(around + ' ') or waits else 2 if _SAID.search(around) else 1 if re.fullmatch(r'\W*', text.replace(link[0], '')) and label != text else 0
            if re.search(r'\.\w{2,5}$', urlsplit(url).path):
                score = min(score, 1)  # One page or script, and no place for all of them.
            if not score:
                continue
            kind = _kind(around[-60:], url)
            if url not in found or found[url][0] < score:
                found[url] = (score, kind)
    best = max((score for score, _ in found.values()), default=0)
    ranked = [(url, kind) for url, (score, kind) in found.items() if score == best or kind]
    order = {'UAT': 0, '': 1, 'Production': 2}
    return [{'label': kind, 'url': url} for url, kind in sorted(ranked, key=lambda one: order[one[1]])][:6]


def _kind(around, url):
    """For testing or for production: what the address itself says, else the word that stands closest to it."""
    if TEST.search(url):
        return 'UAT'
    test, live = ([m.end() for m in pattern.finditer(around)] for pattern in (TEST, LIVE))
    return '' if not test and not live else 'UAT' if max(test, default=-1) > max(live, default=-1) else 'Production'


def join(base, path):
    """https://api.partner.com/v1 and /v1/pay are https://api.partner.com/v1/pay: what both say is written once."""
    path = '/' + path.lstrip('/') if path else ''
    split = urlsplit(base)
    own, more = [p for p in split.path.split('/') if p], [p for p in path.split('?')[0].split('/') if p]
    for size in range(min(len(own), len(more)), 0, -1):
        if [p.lower() for p in own[-size:]] == [p.lower() for p in more[:size]]:
            own = own[:-size]
            break
    query = path.partition('?')[1] + path.partition('?')[2]
    return f'{split.scheme}://{split.netloc}' + ''.join('/' + part for part in [*own, *more]) + ('/' if more and path.split('?')[0].endswith('/') else '') + query


def _path(url):
    """The path of an address without a domain, None when it has one."""
    if re.match(rf'(?i)https?://(?:{_HOST}|[a-z][\w-]*)(?=[:/?]|$)', url) and not _HERE.match(url):
        return None
    url = re.sub(r'(?i)^https?://(?=[{<\[$]|localhost|127\.0\.0\.1)', '', url)
    rest = _HOLDER.sub('', url)
    host = re.match(rf'(?i){_HOST}(?::\d+)?(?=/|$)', rest)
    return None if host and '.' in host[0] and rest == url and not rest.startswith('/') else rest


def dummy(name='', path=''):
    """The address that stands in for one that nobody gave, so that a template can be saved and is easy to find again."""
    base = (os.getenv(DUMMY, '').strip() or 'https://dummy.partner.example').rstrip('/')
    return join(base, path or '/' + (re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:60] or 'api'))


def is_dummy(url):
    return bool(url) and url.startswith((os.getenv(DUMMY, '').strip() or 'https://dummy.partner.example').rstrip('/'))


def _with_scheme(url):
    """https, unless the port says that it is not."""
    if url.lower().startswith('http'):
        return url
    return ('http://' if re.match(r'[^/]*:(?:80|8000|808\d)(?:/|$)', url) else 'https://') + url


def complete(operations, lines):
    """Gives every API its whole address. Returns the domains that the document has, for the choice between them.

    An API gets 'path', the address as it stands in the document, and 'addressNote', what was done to make it whole."""
    known, given = bases(lines), True
    whole = [item['url'] for item in operations if item.get('url') and _path(item['url']) is None]
    if not known:
        # One API is written out, and the others are not: they are at the same place.
        hosts = {f'{split.scheme}://{split.netloc}' for split in map(urlsplit, whole) if split.netloc and not _NONE.search(split.netloc)}
        known, given = [{'label': '', 'url': hosts.pop()}] if len(hosts) == 1 else [], False
    for item in operations:
        url = re.sub(r'\s+(?=/)', '', (item.get('url') or '').strip().strip('"\'')).rstrip(':')
        path = _path(url)
        item['path'], item['addressNote'] = url, ''
        if path is None:
            item['url'] = _with_scheme(url)
            if item['url'] != url:
                item['addressNote'] = f"The document does not say http or https, so {item['url'].split(':')[0]} is a guess."
            continue
        # {{base_url}} beside the address of somebody else is not that address.
        if known and (given or not _HOLDER.match(url)):
            item['url'] = join(known[0]['url'], path)
            if not url:
                item['addressNote'] = 'The document gives no path for this API, so this is the address of all of them.'
        else:
            item['url'] = dummy(item.get('name') or '', path)
            item['addressNote'] = 'The document does not say the domain, so this is a dummy one.' if path else 'The document has no address for this API, so this is a dummy one.'
            item['dummyUrl'] = True
    return known
