"""The whole address of every API of a document.

Documents say where an API is in many ways, and they are read here the way a person would read them:

- The API has its address in its own section. document_sections.py has found it by then.
- A list somewhere else has the names of the APIs with their addresses, or links behind the names: `directory`.
- One address is said for all, "Base URL: https://api.partner.com/v1", and each API has only its path: `bases`.
- A server, a port and a path stand in lines of their own: `connections`.
- The address has a holder in it, {{baseUrl}} or <server_ip>:<port>, and another line says what to put there: `defined`.

An address for testing comes before the one for production. An API whose domain the document does not say gets the dummy address of the
configuration. Every address that is more than a copy of what is written says so in addressNote.
"""
import os
import re
from collections import Counter
from urllib.parse import urlsplit

from app.transformations.document_links import _LIVE, _TEST, OTHERS, better, environment, usable
from app.transformations.document_sections import clean_address, is_generic, label_kind, route, title
from app.transformations.languages import english
from app.transformations.purpose import by_name, name_words

DUMMY = 'PARTNER_DUMMY_URL'
VERB = r'(?:GET|POST|PUT|PATCH|DELETE)'
_IP = r'\d{1,3}(?:\.\d{1,3}){3}'
_HOST = rf'(?:(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{{2,}}|{_IP}|localhost)'
_LINK = re.compile(rf'(?i)https?://(?:{_HOST}|[a-z][\w-]*(?=:\d))(?::\d{{2,5}})?(?:/[^\s"\'<>|,;)?#]*)?(?![\w-])')
# Without https:// only what ends like a domain is one: process.env, app.jar and pm.response are code.
_BARE = re.compile(r'(?i)(?<![\w@/.-])(?:(?:[a-z0-9-]+\.)+(?:com|net|org|io|africa|money|tech|cloud|app|online|systems|finance|bank|digital|mobi|biz|info|gov|edu|local|internal|example|co\.[a-z]{2}|(?<=\.[a-z]{2}\.)[a-z]{2}|(?<=\.[a-z]{3}\.)[a-z]{2})|\d{1,3}(?:\.\d{1,3}){3})(?::\d{2,5})?(?:/[\w./~-]*)?(?![\w@.(])')
_HERE = re.compile(r'(?i)^https?://(?:localhost|127\.|0\.0\.0\.0|\[?::1|host\.docker)')
# What stands before an address that is about all APIs.
_LABEL = re.compile(r'(?i)\b(?:base|root|domain|host(?: ?name)?|servers?|gateway|service|environments?|uat|test(?:ing)?|sandbox|staging|dev(?:elopment)?|demo|pre-?prod(?:uction)?|prod(?:uction)?|live|qa|sit|api|wsdl|recette|exploitation|homologacao|producao)\b'
                    r'(?:[ _-]*(?:base|root|api|service|server|gateway|environment|env|test|web|rest|soap|primary|main))*[ _-]*(?:url|uri|address|end-?\s?points?|host|domain|link|path|server|ip|environment|wsdl|location)?s?\b[^:=|\w]{0,4}(?:\([^)]{0,40}\))?\s*(?:[:=|–-]|\bis\b|$)')
_SAID = re.compile(r'(?i)\b(?:(?:one|same|single|following) (?:address|url|end-?point)|(?:address|url|end-?point) (?:for|of) (?:all|every|each)|all (?:requests|operations|services|apis|calls|methods|transactions)|sent|send|submitted|posted|made|available|hosted|exposed|accessible|reachable|reached|accessed|located|found|served|listens?|runs?|call(?:s|ed)?|requests?|end-?points?|base|root|prefix(?:ed)?|relative)\b')
_NONE = re.compile(r'(?i)w3\.org|xmlsoap|schemas\.|openapis|swagger\.io|github|gitlab|wikipedia|postman\.com|postman\.co|google|microsoft|oracle\.com|ietf|iso\.org|jwt\.io|\bdocs?\.|/docs?\b|support|callback|webhook|notify|\.(?:png|jpe?g|gif|svg|pdf|docx?|xsd|css|js|html?|md|json|xml|ya?ml|txt|zip|py|java)$')
_FOR_READERS = re.compile(r'(?i)\bdeveloper')  # A page for developers, unless the document says that the APIs are there.
_HOLDER = re.compile(r'(?i)^(?:(?:\{\{?[\w .-]*\}?\}|<[\w .-]*>|\[[\w .-]*\]|\$\{[\w .-]*\})|(?:\w*(?:base|api|host|server|root)_?-?(?:url|uri|name)?|\w*_?ur[li]|localhost|127\.0\.0\.1)(?=[:/]))(?::(?:\d+|\{\{?\w+\}?\}|<[\w .-]*>|\[[\w .-]*\]|\$\{\w+\}))?')
# One page that answers for every API. No path goes behind it.
_SCRIPT = re.compile(r'(?i)/[\w-]+\.(?:asmx|svc|jws|ashx|aspx?|php\d?|jspx?|do|cgi|pl|cfc|cfm|wsdl)$')
_WSDL = re.compile(r'(?i)\?(?:single)?wsdl(?:=\w+)?$')
_SAMPLE_LINE = re.compile(r'[{}\[\]<](?![\w .{-]{1,42}[}\]>]{1,2}\s*(?:[:=|]|is\b))|"[^"]*"\s*:|curl\b|-H\b|--')


# ---------------------------------------------------------------- lines

# A SOAP action and a name space look like addresses, and nobody can call them.
_NO_PLACE = re.compile(r'(?i)soap ?action|name ?space|xmlns|schema')


def _is_environment(cell):
    return len(cell) < 40 and bool(re.fullmatch(rf"(?i)\W*(?:the )?(?:(?:environnement|ambiente|serveur|servidor) (?:de |d')?)?(?:{_TEST}|{_LIVE})(?:[ -](?:environment|env|system|server|platform|instance|site|setup|details?|values?|settings?))?(?: ?\([^)]*\))?\W*", cell))


def _by_environment(rows):
    """A table with a column or a row for each environment as lines that say both: "UAT port: 8443". None for any other table."""
    wide, best = max(map(len, rows)), None
    rows = [row + [''] * (wide - len(row)) for row in rows]
    for table in (rows, [list(column) for column in zip(*rows)]):
        for head in table[:3] if len(table) > 1 else ():
            kinds = [index for index, cell in enumerate(head) if _is_environment(cell)]
            others = [index for index in range(wide if table is rows else len(rows)) if index not in kinds]
            # Next to the names of the environments stand other names, and no values.
            if kinds and not any(re.search(r'://|\d', head[index]) for index in others) and (len(kinds) > 1 or sum(bool(head[index]) for index in others) < 2) and (best is None or len(kinds) > len(best[2])):
                best = table, head, kinds, others
    if best is None:
        return None
    table, head, kinds, others = best
    # What a row is about stands in the first column with words in it, not in the one that counts.
    label = next((index for index in others if any(re.search(r'[A-Za-z]{2}', row[index]) for row in table if row is not head)), None)
    lines = []
    for index in kinds:
        kind = environment(head[index])
        lines += [f'{kind} {row[label] if label is not None else ""}'.strip(' :') + f': {row[index]}' for row in table if row is not head and row[index]] + ['']
    return lines


def links_of(blocks):
    """The links that hide behind words, as lines: "Account Validation: https://..."."""
    return [f'{words}: {uri}' for block in blocks for words, uri in getattr(block, 'links', None) or []]


def lines_of(block):
    """The lines of a block, and the rows of a table with one line each."""
    rows = getattr(block, 'rows', None)
    if rows:
        cells = [[re.sub(r'\s+', ' ', str(cell or '')).strip() for cell in row] for row in rows]
        names = [index for index, cell in enumerate(cells[0]) if _NO_PLACE.search(cell)]
        if names:
            cells = [[cell for index, cell in enumerate(row) if index not in names] for row in cells]
        return _by_environment(cells) or [' | '.join(row) for row in cells] + ['']
    return str(getattr(block, 'text', '') or '').split('\n')


def sentences(lines):
    """The lines, with a sentence that the edge of the page breaks in one piece."""
    found = []
    for line in lines:
        text, above = str(line).strip(), found[-1] if found else ''
        begins = re.match(r'[a-zà-ÿ]|[(<\[]?https?://', text) and not re.match(r'[\w /-]{2,30}:\s', text) and not (re.match(r'[(<\[]?https?:', text) and re.search(r'https?://\S*$', above))
        if begins and 40 < len(above) < 500 and not re.search(r'[.:;|]$', above) and ' | ' not in above + text and not _SAMPLE_LINE.match(text) and not _SAMPLE_LINE.match(above):
            found[-1] = f'{above} {text}'
        else:
            found.append(text)
    return found


def _clean(link):
    return re.sub(r'[.,;:)\]*`]+$', '', link).rstrip('/')


def _with_scheme(url):
    """https, unless the port or a bare IP says that it is not."""
    if url.lower().startswith('http'):
        return url
    port = re.match(r'[^/]*:(\d+)', url)
    return ('http://' if (port[1] in ('80', '8000') or port[1].startswith('808') if port else False) or re.match(_IP, url) and not (port and port[1].endswith('443')) else 'https://') + url


# ---------------------------------------------------------------- a server, a port and a path in lines of their own

_VALUE_IS = r'\s*(?:[:=|–]|\s-\s|\bis\b)[\s:|]*'
_SERVER = re.compile(rf'(?i)^\W*(?P<label>[\w /().-]{{0,50}}?\b(?:ip|host|server|domain|address|url)\b[\w /().-]{{0,24}}?){_VALUE_IS}(?P<value>(?:https?://)?{_HOST}(?::\d{{2,5}})?(?:/[\w./~-]*)?)(?=[\s,;)|]|$)')
_PORT = re.compile(rf'(?i)^\W*(?P<label>[\w /().-]{{0,40}}?)\bport\b(?: (?:number|no\.?))?(?:{_VALUE_IS}|\s+)(?P<value>\d{{2,5}})\b')
_SCHEME = re.compile(rf'(?i)^\W*(?:[\w-]+ ){{0,3}}(?:protocol|scheme|transport)\b[\w ()-]{{0,16}}{_VALUE_IS}(?P<value>https?)\b(?!\s*(?:/|or|and)\s*https?)')
_CONTEXT = re.compile(rf'(?i)^\W*(?:[\w-]+ ){{0,3}}(?:context|base path|root path|application path|api path|prefix)(?: ?(?:path|root|name))?{_VALUE_IS}(?P<value>/?[\w.-]+(?:/[\w.-]+)*)/?\s*$')
# The servers of other people: of a tunnel, of ours, or for something else than the API.
_ELSEWHERE = re.compile(r'(?i)\b(?:vpn|peer|source|src|client|caller|airtel|your|white-?list\w*|nat|dns|subnet|mask|sftp|smtp|ftp|ssh|data ?base|db|telnet|mail|proxy|encryption|phase|ike|tunnel|backup|secondary|dr|fail-?over|callback|website|public key|ntp|syslog)\b')


def connections(lines):
    """Addresses that a document gives in parts, put together as lines like "Test server URL: http://41.0.0.1:8080/api"."""
    found, now, silent, heading = [], {}, 0, ''

    def close():
        nonlocal now
        host = now.get('host', '')
        if host and not _HERE.match('http://' + host.rpartition('://')[2]) and (now.keys() & {'port', 'scheme', 'context'} or re.match(_IP, host)):
            scheme, _, place = host.rpartition('://')
            place, _, path = place.partition('/')
            port = now.get('port', '')
            if port and ':' not in place:
                place += ':' + port
            scheme = scheme or now.get('scheme', '').lower() or _with_scheme(place).split(':')[0]
            place = re.sub(r':443$', '', place) if scheme.lower() == 'https' else re.sub(r':80$', '', place)
            path = '/'.join(part.strip('/') for part in (path, now.get('context', '')) if part.strip('/'))
            found.append(f"{now['label'] or 'Server'} URL: {scheme}://{place}{'/' + path if path else ''}")
        now = {}
    for line in lines:
        text = str(line).strip()
        if not text or len(text) > 600 or _SAMPLE_LINE.match(text):
            close() if not text and now.get('host') else None
            continue
        parts = {name: pattern.match(text) for name, pattern in (('host', _SERVER), ('port', _PORT), ('scheme', _SCHEME), ('context', _CONTEXT))}
        host, port = parts['host'], parts['port']
        if host and _ELSEWHERE.search(host['label']) or port and _ELSEWHERE.search(port['label']):
            continue
        inside = re.search(r'(?i)\bport(?: number| no\.?)?\s*(?:is |:|=)?\s*(\d{2,5})\b', text)
        if inside and (not host or host.end() > inside.start() or port) and len(text) > 30:
            # "The service listens on port 9443 of the host gateway.partner.com and accepts HTTPS only."
            place = next((m for m in [*_LINK.finditer(text), *_BARE.finditer(text)] if not _ELSEWHERE.search(text[:m.start()][-40:])), None)
            if place:
                close()
                said = re.search(r'(?i)\bhttps?\b(?!:)', text)
                now = {'label': environment(text[:place.start()], place[0]) + ' server', 'host': _clean(place[0]), 'port': inside[1], **({'scheme': said[0]} if said and '://' not in place[0] else {})}
                close()
                continue
        if not any(parts.values()):
            if len(text) < 60 and _is_environment(text.rstrip(':')):
                close()
                heading = text.rstrip(':')
            silent += 1
            if silent > 3:
                close()
            continue
        silent = 0
        for name, part in parts.items():
            if not part:
                continue
            kind = environment(part.groupdict().get('label') or '') or environment(heading)
            if now.get(name) and now[name] != part['value'] or name == 'host' and now.get('kind', kind) != kind:
                close()  # The next server.
            now.setdefault('kind', kind)
            now[name] = part['value'].strip()
            if name == 'host' or 'label' not in now:
                now['label'] = f'{kind} server'.strip()
            break
    close()
    return list(dict.fromkeys(found))


# ---------------------------------------------------------------- one address for all of them

def bases(lines, besides=()):
    """[{'label', 'url'}]: the addresses that a document gives for all of its APIs, those for testing first.

    besides: addresses that are known to be the one of a single API."""
    found, waits, put_together, written = {}, '', connections(lines), set()
    for at, line in enumerate([*put_together, *lines]):
        text = re.sub(r'^\[\s*(?=\w[\w ]*:)|(?<=\w)\s*\]$', '', str(line).strip())  # [ Base URL: api.partner.com/v2 ]
        if not text:
            continue
        # A line of a sample says what a field holds, and an API has its own address on its own line.
        label = waits or text
        waits = ''
        if len(text) > 600 or _SAMPLE_LINE.match(text) and not re.search(r'(?i)<(?:\w+:)?address\s+location\s*=', text):
            continue
        links = list(_LINK.finditer(text))
        before = text[:links[0].start()] if links else text
        named = _LABEL.search(_words_of_label(before if links else label))
        if not links and named:
            links = [m for m in _BARE.finditer(text) if not re.search(r'(?i)\.(?:json|xml|pdf|docx?|html?|md|yaml)$', m[0])] if text != label or named.end() < len(_words_of_label(text)) else []
            if not links and len(text) < 60:
                waits = text  # "Base URL" stands above its address.
        if not links and not waits and len(text) < 120 and text.endswith(':') and _SAID.search(text):
            waits = text
        if label != text and re.search(r'[^\W\d_]{3}', re.sub(rf'(?i)\b(?:{_TEST}|{_LIVE})\b', '', before if links else '')):
            label = text  # A line with a name of its own needs no label from the line above.
        for number, link in enumerate(links):
            url, start = _with_scheme(_clean(link[0])), links[number - 1].end() if number else 0
            if '://' not in link[0] and re.fullmatch(r'https?://[\w.-]+', url):
                # “UAT | 10.20.30.40 | 8443 | HTTPS”: a row of a table with the port and the protocol beside the address.
                port = re.match(r'\s*\|\s*(\d{2,5})\s*(?:\||$)', text[link.end():])
                scheme = 'https' if re.search(r'(?i)\|\s*https\b(?!:)', text[link.end():]) or port and port[1] == '443' else 'http' if re.search(r'(?i)\|\s*http\b(?!:)', text[link.end():]) else url.split(':')[0]
                url = f"{scheme}://{url.partition('://')[2]}" + (f':{port[1]}' if port and port[1] not in ('80', '443') else '')
            around = (label + ' ' if label != text else '') + text[max(start, link.start() - 160):link.start()]
            behind = text[link.end():links[number + 1].start() if number + 1 < len(links) else None]
            if url in besides or _NONE.search(url) or _HERE.search(url) or OTHERS.search(text[:link.start()][-80:]) or re.search(rf'(?i)\b{VERB}\b[\s:|`]*$', text[:link.start()]):
                continue
            before = _words_of_label((label + ' ' if label != text else '') + text[max(0, link.start() - 160):link.start()])
            score = 3 if _LABEL.search(before + ' ') or 'location' in before.lower() else 2 if _SAID.search(before) else 1 if re.fullmatch(r'\W*', text.replace(link[0], '')) and label != text else 0
            if _FOR_READERS.search(url) and score < 3 or re.search(r'\.\w{2,5}$', urlsplit(url).path) and not _SCRIPT.search(urlsplit(url).path):
                score = min(score, 1)  # One page or script, and no place for all of them.
            if not score:
                continue
            kind = environment(around[-60:], url, behind)
            if url not in found or found[url][0] < score:
                found[url] = (score, kind)
                if score == 3 and '://' in link[0] and at >= len(put_together):  # It comes before a server and a port that were put together.
                    written.add(url)
    best = max((score for score, _ in found.values()), default=0)
    ranked = [(url, kind) for url, (score, kind) in sorted(found.items(), key=lambda one: -one[1][0] - (one[0] in written) if one[1][0] > 2 else 0) if score == best or kind]
    # The same server with its port says more than without it.
    whole = {urlsplit(url).hostname for url, _ in ranked if urlsplit(url).port}
    ranked = [(url, kind) for url, kind in ranked if urlsplit(url).port or urlsplit(url).hostname not in whole] or ranked
    return [{'label': kind, 'url': url} for wanted in ('UAT', '', 'Production') for url, kind in [one for one in ranked if one[1] == wanted][:3]]


def _words_of_label(text):
    """BASE_URL and baseUrl as words, and French or Portuguese in English."""
    return english(re.sub(r'(?<=[a-z])(?=[A-Z])|_', ' ', text)) if '://' not in text else re.sub(r'(?<=[a-z])(?=[A-Z])|_', ' ', text)


# ---------------------------------------------------------------- holders

_PLACE = re.compile(r'\{\{?\s*(?P<a>[\w .-]{1,40}?)\s*\}?\}|<(?P<b>[\w .-]{1,40})>|\[(?P<c>[\w .-]{1,40})\]|\$\{(?P<d>[\w .-]{1,40})\}')
_NAME_FIRST = re.compile(r'(?i)^(?P<a>\w*(?:base|api|host|server|root)_?-?(?:url|uri|name)|\w*_?ur[li])(?=[:/])')
_MEANS = re.compile(r'''[\s}\])>"'`*]*(?:(?:[:=|]|→|->|=>|–|\s-\s)|\b(?:is|are|means|stands for|has the value|should be|must be|will be|equals)\b)\s*''', re.I)
_LATER = re.compile(r'(?i)\b(?:values?(?: is| are)|replaced? (?:it |this )?(?:with|by)|set (?:it )?to|use)\s+')
_VALUE_FIRST = re.compile(rf'''(?i)(?P<value>[\w./:-]*\w)["'`]*(?:\s*\(\s*|\s+(?:[–=:-]\s*)?(?:for |in |on |as |is )?(?:the |our )?)(?P<kind>{_TEST}|{_LIVE})\b''')
_KIND_FIRST = re.compile(rf'''(?i)\b(?P<kind>{_TEST}|{_LIVE})\b(?: environment)?\s*(?:[:=(]|–|\s-\s|\bis\b|\buses?\b)\s*["'`]*(?P<value>[\w./:-]*\w)''')
# Holders that stand for the same thing in every call. All others are what the request sends.
_CONSTANT = re.compile(r'(?i)version|\bv\b|env|environment|stage|country|tenant|partner|client|channel|operator|opco|region|context|prefix|instance')
_TYPE = re.compile(r'(?i)(?:string|str|int\w*|number|numeric|alpha\w*|varchar|text|date\w*|bool\w*|decimal|m|o|c|y|n|yes|no|mandatory|optional|required|the|an?|your|our|this|that|given|provided|shared|to|of|as|in|for|not|same|name|value|field|parameter|description|type|see|e\.g\.?|i\.e\.?)')


def _suits(name, value):
    """Can this value be what a holder of this name stands for?"""
    said = re.sub(r'[\W_]', '', name).lower()
    if 'port' in said:
        return bool(re.fullmatch(r'\d{2,5}', value))
    if re.search(r'ur[li]|endpoint|domain|host|server|^base$|^ip|ip$|ipaddress|address', said):
        return bool(re.match(rf'(?i)(?:https?://)?{_HOST}(?::\d+)?(?:/|$)', value))
    if 'version' in said or said == 'v':
        return bool(re.fullmatch(r'(?i)v?\d[\w.]*', value))
    return bool(_CONSTANT.search(name) and re.fullmatch(r'[\w.-]{1,40}', value) and not _TYPE.fullmatch(value))


def defined(name, lines):
    """What the document says a holder stands for, '' when it does not say. "UAT" and "production" can have values of their own."""
    words = r'[\W_]*'.join(map(re.escape, re.findall(r'[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+', name)))
    if not words:
        return ''
    pattern, found = re.compile(rf'(?i)(?<![A-Za-z]){words}(?![A-Za-z])'), []
    for line in lines:
        text = str(line)
        said = pattern.search(text) if len(text) <= 600 else None
        if not said or re.search(r'https?://\S*$', text[:said.start()]):
            continue
        means = _MEANS.match(text, said.end()) or _LATER.search(text, said.end())
        if re.search(r'(?i)\b(?:replace|substitute|change)\b[^.]{0,30}$', text[:said.start()]):
            means = re.compile(r'''[\s}\])>"'`*]*(?:with|by|to)\s+''', re.I).match(text, said.end()) or means  # "Replace [HOST] with ..."
        if not means:
            continue
        rest = text[means.end():]
        pairs = [(one['kind'], one['value']) for one in _VALUE_FIRST.finditer(rest)] or [(one['kind'], one['value']) for one in _KIND_FIRST.finditer(rest)]
        first = re.match(r'''["'`<({\[\s]*([^\s"'`<>|,;)}\]]+)''', rest)
        values = [(environment(kind), value) for kind, value in pairs] if pairs else [(environment(text[:said.start()]), first[1].rstrip('.:'))] if first else []
        found += [(kind, value) for kind, value in values if _suits(name, value)]
    best = None
    for kind, value in found:
        if best is None or better(kind, best[0]):
            best = (kind, value)
    return best[1] if best else ''


def filled(url, lines, sent=()):
    """(the address with what the document says for its holders, what it says for which, holders of which it does not say it).

    sent: names of the fields of the request. A holder with such a name is filled by every call, not by the document."""
    told, open_ = {}, []
    for found in [*_PLACE.finditer(url), *_NAME_FIRST.finditer(url)]:
        name = next(filter(None, found.groupdict().values()))
        if re.sub(r'[\W_]', '', name).lower() in sent or OTHERS.search(name):
            continue
        value = defined(name, lines)
        if value and not (found.start() and value.lower().startswith('http') and not re.fullmatch(r'(?i)https?://', url[:found.start()])):
            told[name] = value
            url = url.replace(found[0], value.rstrip('/'), 1)
        elif _CONSTANT.search(name):
            open_.append(name)
    if told:
        url = re.sub(r'(?i)^https?://(?=https?://)', '', url)
        url = re.sub(r'(?<!:)/{2,}', '/', url)
    return url, told, open_


# ---------------------------------------------------------------- names with their addresses

_ADDRESS = rf'(?:https?://[^\s|]+|{_HOST}(?::\d{{2,5}})?/[^\s|]*|/[\w{{][^\s|]*)'
_NAMED_LINE = re.compile(rf'''^\W*(?:\d{{1,2}}(?:\.\d+)*[.)]?\s+)?(?P<name>[^\W\d_][^|:=]{{2,80}}?)\s*(?:[:=–—]|->|=>|→|\s-\s|\(|\s(?=https?://))[\s:]*(?:(?P<method>{VERB})\b[\s:|]*)?(?P<link>{_ADDRESS})[)\s.,;]*(?:\(?{VERB}\)?)?\W*$''', re.I)
_ALONE = re.compile(rf'^\W*(?:\d{{1,2}}[.)]\s+)?(?:(?P<method>{VERB})\b[\s:|]*)?(?P<link>https?://[^\s|]+)\W*$', re.I)
_FILLER = set('''api apis service services web webservice webservices endpoint endpoints end point url urls uri request requests operation method function call calls the of for a an to and by in rest soap http https json xml link address
v1 v2 v3 uat test testing sandbox staging production prod live environment new get post put'''.split())
_VERBS = re.compile(rf'(?i)\W*{VERB}\W*')


def _is_name(text):
    said = re.sub(r'\s+', ' ', text).strip(' :*•-–')
    return 3 <= len(said) <= 90 and len(said.split()) <= 9 and bool(re.search(r'[^\W\d_]{3}', said)) and '://' not in said and not label_kind(said) and not _is_environment(said) and not _VERBS.fullmatch(said) \
        and not _ELSEWHERE.search(said) and not OTHERS.search(said) and not is_generic(title(said)) and not re.search(r'[{}<>"=]', said)


def _apart(name):
    """(the name without the environment, the environment): "UAT Bill Enquiry" is the Bill Enquiry of UAT."""
    kind = environment(name)
    return (title(re.sub(rf'(?i)[\s(–-]*\b(?:{_TEST}|{_LIVE})\b[\s)–:-]*', ' ', name).strip()), kind) if kind else (title(name), '')


def directory(lines):
    """[(name, environment, address, method)]: where the name of an API stands next to its address, or right above it. The name is '' for an address in a list without names."""
    found, above = [], ''
    for line in lines:
        text = str(line).strip()
        if not text or len(text) > 600 or re.match(r'(?i)curl\b|wget\b|--?\w|.{0,20}(?:soap ?action|name ?space|xmlns)', text):
            above = above if not text else ''
            continue
        cells = [cell.strip() for cell in text.split(' | ')]
        if len(cells) > 1:
            links = [cell for cell in cells if re.fullmatch(rf'(?i)(?:{VERB}\s+)?{_ADDRESS}', cell)]
            name = next((cell for cell in cells if cell not in links and _is_name(cell)), '')
            if links and name:
                verb = next((_VERBS.fullmatch(cell)[0].strip().upper() for cell in cells if _VERBS.fullmatch(cell)), '')
                plain, kind = _apart(name)
                found += [(plain, environment(name, link) or kind, re.sub(rf'(?i)^{VERB}\s+', '', link), verb) for link in links]
            above = ''
            continue
        said, alone = _NAMED_LINE.match(text), _ALONE.match(text)
        if alone:
            plain, kind = _apart(above)
            found.append((plain, environment(above, alone['link']), alone['link'], (alone['method'] or '').upper()))
            above = ''
        elif said and _is_name(said['name']):
            plain, kind = _apart(said['name'])
            found.append((plain, environment(said['name'], said['link']), said['link'], (said['method'] or '').upper()))
            above = ''
        else:
            above = text.rstrip(':') if _is_name(text.rstrip(':')) and len(text) <= 80 else ''
    return [(name, kind, clean_address(link), method) for name, kind, link, method in found if not (_NONE.search(link) or _HERE.search(link) or link.startswith('http') and not usable(link))]


def _words(name):
    return [re.sub(r'^inqui', 'enqui', word) for word in name_words(name) if word not in _FILLER]


def _alike(one, two):
    """pay and payment, reverse and reversal, enquire and enquiry."""
    same = len(os.path.commonprefix((one, two)))
    return one == two or 'pay' in (one, two) and same == 3 or same >= max(4, min(len(one), len(two)) - 2) and same >= .4 * max(len(one), len(two))


def likeness(one, two):
    """How much two names have in common, from 0 to 1. The order of the words does not count: "Pay bill" is "Bill Payment"."""
    a, b = _words(one), _words(two)
    if not a or not b:
        return 0
    return (sum(any(_alike(x, y) for y in b) for x in a) + sum(any(_alike(x, y) for y in a) for x in b)) / (len(a) + len(b))


def matched(operations, entries):
    """{number of the operation: [(environment, address, method, name)]}: the entries of the directory that are surely about it."""
    groups = {}
    for name, kind, link, method in entries:
        # Without a name, the end of the address is one: .../billing/v2/billEnquiry.
        said = name or ' '.join(re.sub(r'(?i)^https?://[^/]+|[?#].*$', '', link).split('/')[-2:])
        groups.setdefault((said, bool(name)), []).append((kind, link, method, name))
    names = [item.get('name') or '' for item in operations]
    scores = [[likeness(said, name) for name in names] for said, _ in groups]
    # "Customer lookup" in the list and "Account Validation" in the document: what they are for is the same, and there is only one of each.
    about, for_what = [by_name(name_words(name)) for name in names], [by_name(name_words(said)) for said, _ in groups]
    for (said, _), row, (purpose, points) in zip(groups, scores, for_what):
        if purpose and points >= 2 and len(said.split()) <= 5 and max(row, default=0) < .6 and [one[0] for one in for_what].count(purpose) == 1 and [one[0] for one in about].count(purpose) == 1:
            at = next(number for number, one in enumerate(about) if one[0] == purpose)
            if about[at][1] >= 2:
                row[at] = .6
    found = {}
    for number, (group, row) in enumerate(zip(groups.values(), scores)):
        best = max(row, default=0)
        at = row.index(best) if best >= .6 else None
        if at is None or sorted(row)[-2:-1] and sorted(row)[-2] > best - .12:
            continue
        rivals = [scores[other][at] for other in range(len(scores)) if other != number and {route(one[1]) for one in list(groups.values())[other]} != {route(one[1]) for one in group}]
        if best > max(rivals, default=0) + .05:
            found.setdefault(at, []).extend(group)
    return found


# ---------------------------------------------------------------- the whole address

def join(base, path):
    """https://api.partner.com/v1 and /v1/pay are https://api.partner.com/v1/pay: what both say is written once."""
    path = '/' + path.lstrip('/') if path else ''
    split = urlsplit(base)
    own, more = [p for p in split.path.split('/') if p], [p for p in path.split('?')[0].split('/') if p]
    if more and own and _SCRIPT.search('/' + own[-1]):
        own.pop()
    for size in range(min(len(own), len(more)), 0, -1):
        if [p.lower() for p in own[-size:]] == [p.lower() for p in more[:size]]:
            own = own[:-size]
            break
    query = path.partition('?')[1] + path.partition('?')[2]
    return f'{split.scheme}://{split.netloc}' + ''.join('/' + part for part in [*own, *more]) + ('/' if more and path.split('?')[0].endswith('/') else '') + query


_CHOOSER = re.compile(r'(?i)(?:action|method|op|operation|cmd|command|service|func|function|request|mode|type|api)')
_SECRET = re.compile(r'(?i)api_?-?key|secret|token|passw|pwd|credential|signature|\bkey\b|authori[sz]ation')


def for_template(url, sent=()):
    """The address as a flow template keeps it: what is the same in every call stays, and the values of one example go.

    "?action=validate" chooses the API and "&channel=airtel" never changes. "&msisdn=2567..." is a field of the request, and is named in `sent`. A key is not
    taken out of a document, only its name."""
    place, mark, query = url.partition('#')[0].partition('?')
    kept = []
    for pair in query.split('&') if mark else ():
        name, _, value = pair.partition('=')
        if not name or not _CHOOSER.fullmatch(name) and re.sub(r'[\W_]', '', name).lower() in sent or not value:
            continue
        kept.append(f'{name}=' if _SECRET.search(name) else f'{name}={{{name}}}' if re.search(r'[{}<>\[\]$]', value) else pair)
    return place + ('?' + '&'.join(kept) if kept else '')


def _path(url):
    """The path of an address without a domain, None when it has one."""
    if re.match(rf'(?i)https?://(?:{_HOST}|[a-z][\w-]*)(?=[:/?]|$)', url) and not _HERE.match(url):
        return None
    if _HERE.match(url):
        return re.sub(r'(?i)^https?://[^/?#]*', '', url)  # On the computer of the writer.
    if re.match(r'(?i)https?://[\w.-]*[{<\[$][\w .-]+[}>\]]{1,2}\.[\w.-]+\.[a-z]{2,}(?=[:/?]|$)', url):
        return None  # https://{environment}.partner.com/pay: only a part of the domain is open.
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


def _domain(url):
    """partner.co.ke of https://uat-api.partner.co.ke/v1: what the addresses of one company have in common."""
    host = (urlsplit(url).hostname or '').split('.')
    return '.'.join(host if re.fullmatch(_IP, '.'.join(host)) else host[-3:] if len(host) > 2 and len(host[-2]) <= 3 else host[-2:])


def _for_testing(url, known):
    """An address of production at the place for testing, when the document gives both places."""
    test = next((one['url'] for one in known if one['label'] == 'UAT'), None)
    if not test or environment('', url) == 'UAT' or url.lower().startswith(test.lower()):
        return None
    for live in (one['url'] for one in known if one['label'] != 'UAT'):
        if re.match(re.escape(live) + r'(?=[/?]|$)', url, re.I):
            return test + url[len(live):]
    shared = urlsplit(test).path.rstrip('/')
    if shared and _domain(url) == _domain(test) and re.match(re.escape(shared) + r'(?=/|$)', urlsplit(url).path, re.I) and _SCRIPT.search(shared) is None:
        return test + urlsplit(url).path[len(shared):] + ('?' + urlsplit(url).query if urlsplit(url).query else '')
    return None


_TWICE = re.compile(r'(?i)https?://(?=\{\{?[^{}/]*(?:ur[li]|base|endpoint)[^{}/]*\}\}?/)')


def complete(operations, lines, links=()):
    """Gives every API its whole address. Returns the domains that the document has, for the choice between them.

    links: the lines of links_of. An API gets 'path', the address as it stands in the document, and 'addressNote', what was done to make it whole."""
    lines = sentences(lines)
    # https://{base url}/pay: the base URL has its own https://.
    lines = [_TWICE.sub('', line) if '{' in line else line for line in lines]
    for item in operations:
        item['url'] = _TWICE.sub('', item.get('url') or '')
    listed = matched(operations, directory([*lines, '', *links])) if operations else {}
    # An address that stands above a list is the one of all APIs, but not when the list has one for each.
    single = {_with_scheme(_clean(link)) for group in listed.values() for _, link, *_ in group}
    for number, item in enumerate(operations):
        if not item.pop('inherited', False):
            single |= {_clean(link) for _, link in [('', item.get('url') or ''), *(item.get('others') or [])] if re.match(r'(?i)https?://[^/]+/\w', link)}
        elif number in listed:
            item['url'] = ''
    known, given = bases([*lines, *(line for line in links if _LABEL.search(line.partition('://')[0]) and not _FOR_READERS.search(line))], single), True
    whole = [item['url'] for item in operations if item.get('url') and _path(item['url']) is None]
    if not known:
        # "{baseurl} – Staging: https://...": the place has a name, and the document says what it is, without calling it a base address.
        holders = {name for item in operations for found in [_HOLDER.match(item.get('url') or '')] if found for name in re.findall(r'[A-Za-z][\w .-]*', found[0])[:1]}
        said = {defined(name, lines) for name in holders} - {''}
        if len(said) == 1:
            known = [{'label': environment('', url), 'url': url} for url in [_with_scheme(said.pop()).rstrip('/')]]
    if not known:
        # One API is written out, and the others are not: they are at the same place.
        hosts = {f'{split.scheme}://{split.netloc}' for split in map(urlsplit, whole) if split.netloc and not _NONE.search(split.netloc)}
        known, given = [{'label': '', 'url': hosts.pop()}] if len(hosts) == 1 else [], False
    # One address in the whole document, and it stands at one of several APIs: the others are there too.
    lone = _clean(whole[0]) if whole and len(set(map(_clean, whole))) == 1 and len(whole) < len(operations) and not given else ''
    written_out = [(environment(line[:found.start()][-60:], found[0]), _clean(found[0])) for line in lines if len(line) <= 600 for found in _LINK.finditer(line) if not (re.match(r'(?i)https?://[^/]*[{<\[]', found[0]) or _NONE.search(found[0]) or _HERE.search(found[0]) or OTHERS.search(line[:found.start()][-80:]))] if operations else []
    for number, item in enumerate(operations):
        kind, domain, others = item.pop('environment', ''), item.pop('domain', ''), item.pop('others', [])
        written = re.sub(r'\s+(?=/)', '', (item.get('url') or '').strip().strip('"\'')).rstrip(':')
        sent = {re.sub(r'[\W_]', '', field).lower() for field in _fields(item.get('request'))}
        url, told, left = filled(written, lines, sent)
        notes = [f'{name} is {value}, as the document says.' for name, value in told.items() if not value.startswith('http')]
        entry = None
        for one in listed.get(number, []):
            if entry is None or better(one[0], entry[0]):
                entry = one
        path = _path(url)
        if entry and not entry[1].startswith('http') and _path(entry[1]) is not None:
            url, path, entry = url or entry[1], path or entry[1], None  # The list has only the path.
        elsewhere = None
        if path and re.search(r'[a-z]{3}', route(path)):
            for one in written_out:
                if re.search(rf'(?:^|/){re.escape(route(path))}$', route(one[1])) and (elsewhere is None or better(one[0], elsewhere[0])):
                    elsewhere = one
        # The section of an API can have a server of its own, and then that is where it is.
        own = bases(sentences([line for text in item.get('text') or [] for line in str(text).split('\n')])) if path is not None and len(operations) > 1 and not domain else []
        if own and not any(urlsplit(one['url']).netloc == urlsplit(own[0]['url']).netloc for one in known[:1]) and not _path(own[0]['url']):
            domain = own[0]['url']
        if path is None and (not entry or not better(entry[0], kind) or route(entry[1]).split('/')[-1] != route(url).split('/')[-1]):
            tested = _for_testing(_with_scheme(url), known) if kind != 'UAT' else None
            if tested:
                notes.append(f'The document writes this API with the address of production, {_with_scheme(url)}. This is the one for testing.')
                others.append(('Production', _with_scheme(url)))
            elif not re.match(r'(?i)http', url):
                notes.append(f"The document does not say http or https, so {_with_scheme(url).split(':')[0]} is a guess.")
            url = tested or _with_scheme(url)
        elif domain and path and own:
            url = join(domain, path)
        elif entry and (path is None or not path or re.search(rf'(?:^|/){re.escape(route(path))}$', route(entry[1]))):
            if path is None:
                others.append((kind, url))
            if not entry[3]:
                notes.append('The document lists this address without a name. Its words fit this API.')
            elif likeness(entry[3], item.get('name') or '') < 1:
                notes.append(f'The document calls it “{entry[3]}” in its list of addresses.')
            url, item['method'] = _with_scheme(entry[1]), item.get('method') or entry[2]
        elif elsewhere and (not known or not given or better(elsewhere[0], known[0]['label']) or urlsplit(elsewhere[1]).netloc == urlsplit(known[0]['url']).netloc):
            url = elsewhere[1]
        elif domain and not any(urlsplit(one['url']).netloc == urlsplit(domain).netloc for one in known):
            url = join(domain, path)
        elif known and (given or not _HOLDER.match(url)):
            # {{base_url}} beside the address of somebody else is not that address.
            if not url:
                notes.append('The document gives no path for this API, so this is the address of all of them.')
            url = lone if lone and not url else join(known[0]['url'], path)
        else:
            url = dummy(item.get('name') or '', path)
            notes = ['The document does not say the domain, so this is a dummy one.' if path else 'The document has no address for this API, so this is a dummy one.']
            item['dummyUrl'] = True
        if _WSDL.search(url):
            url = _WSDL.sub('', url)
            notes.append('The document gives the address of the WSDL. The messages go to the same address without ?wsdl.')
        if left and '{' + left[0] in url:
            notes.append(f'The document does not say what {{{left[0]}}} is. Put it into the address before you save.')
        item['url'], item['path'], item['addressNote'] = url, written, ' '.join(dict.fromkeys(notes))
        if '?' in url or '#' in url:
            item['templateUrl'] = for_template(url, sent)
        # Where else this API is, for the choice between testing and production.
        more = list(dict.fromkeys((label, _with_scheme(link)) for label, link in others if _with_scheme(link) != url))
        if more:
            item['addresses'] = [{'label': kind or environment('', url), 'url': url}] + [{'label': label, 'url': link} for label, link in more][:4]
    return _used(known, operations) if given and known else _both(operations) or known


def _used(known, operations):
    """The domains with the one first that the APIs are at. A manual also names the servers of a file transfer, a VPN and a test tool, and calls them its hosts."""
    origins = Counter('://'.join(urlsplit(item['url'])[:2]) for item in operations if item.get('url') and not item.get('dummyUrl'))
    under = lambda url: sum(item['url'] == url or item['url'].startswith(url.rstrip('/') + '/') for item in operations if item.get('url'))
    if not origins:
        return known
    most, count = origins.most_common(1)[0]
    if count * 2 <= len(operations) or under(known[0]['url']) * 4 > count:
        return known
    first = next((one for one in known if under(one['url']) * 2 > len(operations)), None) or {'label': environment('', most), 'url': most}
    # What no API is at, and is only a number, is no choice for them.
    return [first, *(one for one in known if one is not first and not one['url'].startswith(first['url'] + '/') and (under(one['url']) or not re.fullmatch(r'[\d.]+(?::\d+)?', urlsplit(one['url']).netloc)))]


def _both(operations):
    """The place for testing and the one for production, when the APIs have both written out and there is only one of each."""
    pairs = set()
    for item in operations:
        said = {one['label']: one['url'].split('?')[0] for one in reversed(item.get('addresses') or [])}
        if {'UAT', 'Production'} <= said.keys():
            test, live = said['UAT'], said['Production']
            while test.count('/') > 2 and live.count('/') > 2 and test.rpartition('/')[2] == live.rpartition('/')[2]:
                test, live = test.rpartition('/')[0], live.rpartition('/')[0]
            pairs.add((test, live))
    if len(pairs) != 1:
        return []
    test, live = pairs.pop()
    return [{'label': 'UAT', 'url': test}, {'label': 'Production', 'url': live}] if all(item['url'].startswith(test) for item in operations if not item.get('dummyUrl')) else []


def _fields(record):
    """The names of all fields of a message."""
    if not record:
        return []
    from app.transformations.document_payloads import names_of
    return names_of(record['payload'], record['format'])
