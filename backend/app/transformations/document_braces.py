"""Braces that a document lost.

The font of a PDF often has no { or }, and then something else is printed and copied: "{baseurlK/api/login" or "baseurl(cid:125)/api/login". People forget
one too: "{baseurl/api/login". Everything after this reads {name} as the place for a value, so the braces are put back here, first in the addresses, and
then, with the sign that was found there, in the samples of the same document. What cannot be told for sure stays as it is.
"""
import re
from collections import Counter

# What a place for the server is called, however it is written: baseUrl, BASE_URL, base url, apiHost, {url}.
_SERVER = (r'(?:(?:[a-z0-9]{1,12}[ _.-]?){0,2}(?:(?:base|root|api|service|server|gateway|host|end[ _-]?point|partner|env(?:ironment)?|uat|test|prod|live)[ _.-]?(?:url|uri|path|address|name|host|domain|ip|link)|base[ _.-]?(?:api|server)|url|uri|host|domain|server)\d{0,2})')
_ODD = r'(?:\(cid:\d+\)|[^\s\w/:.?&=<>"\'$%({\[-]|[A-Za-z](?![A-Za-z]))'  # One sign, or a letter with no other behind it.
_OPEN = r'(?:\{\{?|\$\{)'
# "{baseurlK/", "{baseurl/", "{baseurl)/", "{baseurl /": opened, and not closed before the path begins. Also in brackets where it is explained: "({baseurlK):".
_UNCLOSED = re.compile(rf'(?i)(?P<open>{_OPEN})\s?(?P<name>{_SERVER})(?P<odd>{_ODD})?(?P<more>\)?)(?=\s?/[\w{{]|\)?\s*[:=–|-]|\)|\s+(?:is|are|means|stands)\b|\s*$)')
# "baseurl}/", "JbaseurlK/", "(cid:123)baseurl(cid:125)/": something stands where the opening one belongs.
_UNOPENED = re.compile(rf'(?i)(?<![\w/.{{$])(?P<odd1>\(cid:\d+\)|[^\s\w/:.?&=<>"\'$%({{\[-]|[A-Za-z](?=[Bb]ase|BASE))?(?P<name>{_SERVER})(?P<odd>\}}\}}?|{_ODD})(?=/[\w{{])')
# Other ways to write the same: (baseurl)/, %BASE_URL%/, «baseurl»/, $baseUrl/, :host/ and BASE_URL + "/pay".
_OTHERWISE = re.compile(rf'(?i)(?<![\w/.:{{<\[$])(?:\((?P<a>{_SERVER})\)|(?P<sign>[%#@*|«‹~]|__)(?P<b>{_SERVER})(?:(?P=sign)|[»›])|[$:@%](?P<c>{_SERVER}))(?=/[\w{{])')
_ADDED = re.compile(rf'(?i)(?<![\w/.:])(?:\{{\{{?\s?)?(?P<name>{_SERVER})(?:\s?\}}\}}?)?\s*\+\s*["\'“”‘’`]?(?=/[\w{{])')
# "POST: Base URL/api/login": behind the method there is nothing else than an address.
_SPOKEN = re.compile(r'(?i)(?P<verb>^\W*(?:HTTPS?\s+)?(?:GET|POST|PUT|PATCH|DELETE)\b[\s:|–-]*)(?P<name>base[ _.-](?:url|uri|address|path))(?=\s?/[\w{])')
# "{baseurl} /api/login" and "{baseurl}api/login": the server and the path, not quite together.
_BESIDE = re.compile(rf'(?i)(?P<all>\{{\{{?{_SERVER}\}}\}}?|<{_SERVER}>|\[{_SERVER}\])(?:\s{{1,2}}(?=/[\w{{])|(?=[a-z][\w-]*/[\w{{]))')
# "{accountNumberK/", "{idK?": the same sign behind any other name in an address.
_ANY = r'(?P<open>\{{\{{?)(?P<name>[A-Za-z][\w.-]{{0,39}}?){odd}(?=[/?&\s]|$)'
_VERB = re.compile(r'\b(?:GET|POST|PUT|PATCH|DELETE)\b|(?i:\b(?:url|uri|end-?\s?point|path|address)\b)')


def _closed(found, odd):
    signs, name = found['open'], found['name']
    sign = found['odd'] or ''
    if sign == '}':
        return found[0]  # Nothing is lost.
    if sign.isalpha() and re.search(r'(?i)[a-z]$', name) and _is_word(name + sign):
        name, sign = name + sign, ''
    if sign:
        odd[sign] += 1
    return f"{signs}{name}{'}}' if signs == '{{' else '}'}{found['more']}"


def _is_word(name):
    """hosts and urls are words, urlK is none."""
    return bool(re.search(r'(?i)(?:hosts|urls|uris|domains|servers|names|paths)$', name)) and not re.search(r'[a-z]S$', name)


def _opened(found, odd):
    sign, before = found['odd'], found.string[:found.start()]
    if re.search(r'[{<\[][\w .-]*$', before) and not (found['odd1'] or '').startswith('(cid'):
        return found[0]  # "{base url}/" and "[baseurl]/" are whole, and only their end was seen.
    if not found['odd1'] and sign not in ('}', '}}') and not sign.startswith('(cid') and sign.isalpha():
        return found[0]  # "baseurls/": only a word.
    if sign not in ('}', '}}'):
        odd[sign] += 1
    return ('{{' if sign == '}}' else '{') + found['name'] + ('}}' if sign == '}}' else '}')


def address(text, odd):
    """The text with whole places for a server in its addresses. odd: counts what stood where a closing brace belongs."""
    if '{' in text:
        text = _UNCLOSED.sub(lambda found: _closed(found, odd), text)
    if '/' in text and _BESIDE.search(text):
        text = _BESIDE.sub(lambda found: found['all'] + ('' if text[found.end():found.end() + 1] == '/' else '/'), text)
    if '/' in text and re.search(r'(?i)ur[li]|host|domain|server|base', text):
        text = _UNOPENED.sub(lambda found: _opened(found, odd), text)
        text = _OTHERWISE.sub(lambda found: '{' + (found['a'] or found['b'] or found['c']) + '}', text)
        text = _SPOKEN.sub(lambda found: f"{found['verb']}{{{found['name']}}}", _ADDED.sub(lambda found: f"{{{found['name']}}}", text))
    return text


def names(text, sign):
    """The other places in addresses, with the sign that this document has for a closing brace."""
    if '{' not in text or '/' not in text:
        return text
    pattern = re.compile(_ANY.format(odd=re.escape(sign)))
    return re.sub(r'\S*/\S*', lambda link: pattern.sub(lambda found: f"{found['open']}{found['name']}{'}' * len(found['open'])}", link[0]), text)


def sample(text, sign, open_=0):
    """(the text with the closing braces of its JSON put back, how many objects are still open)."""
    lines, sure = [], re.escape(sign)
    for line in text.split('\n'):
        bare = re.sub(r'"(?:\\.|[^"\\])*"', lambda one: '"' + 'x' * (len(one[0]) - 2) + '"', line)
        if open_ > 0 and sign in bare:
            # Alone in its line, or behind a value at the end of one: "expires_in": 3600 K
            tail = re.search(rf'(?:^|(?<=["\d\]}}{{])|(?<=true|null)|(?<=false))\s*(?:{sure}[\s,\]]*)+$', bare)
            if tail:
                line = line[:tail.start()] + line[tail.start():].replace(sign, '}')
                bare = bare[:tail.start()] + bare[tail.start():].replace(sign, '}')
            # "a": {"b": 1K, "c": 2K
            fixed = re.sub(rf'(?<=["\d\]}}]){sure}(?=\s*(?:,|\]|\}}|$))', '\0', bare)
            if '\0' in fixed and len(sign) == 1:
                line = ''.join('}' if new == '\0' else old for old, new in zip(line, fixed))
                bare = fixed.replace('\0', '}')
        open_ = max(0, open_ + bare.count('{') - bare.count('}'))
        lines.append(line)
    return '\n'.join(lines), open_


def mended(blocks):
    """The blocks of a document with the braces that got lost."""
    odd = Counter()
    for block in blocks:
        if block.text:
            block.text = address(block.text, odd)
        if block.rows:
            block.rows = [[address(cell, odd) if cell else cell for cell in row] for row in block.rows]
    sign = next((one for one, _ in odd.most_common(1) if one), '')
    if not sign:
        return blocks
    # "{baseurlKapi/login": now that the sign is known, it need not stand in front of a slash.
    before = re.compile(rf'(?i)(\{{\{{?)({_SERVER}){re.escape(sign)}(?=[\w/])')
    if sign.isupper() or not sign.isalnum():
        for block in blocks:
            block.text = before.sub(lambda found: f"{found[1]}{found[2]}{'}' * len(found[1])}/", block.text) if block.text and '{' in block.text else block.text
    every = [part for block in blocks for part in ([block.text] if block.text else [cell for row in block.rows for cell in row if cell])]
    # The samples can have been printed in another font, with braces that are fine.
    broken = sum(text.count('{') - text.count('}') for text in every) > 0
    open_ = 0
    for block in blocks:
        if block.kind == 'heading':
            open_ = 0
        if block.text:
            block.text = names(block.text, sign)
            if broken:
                block.text, open_ = sample(block.text, sign, open_)
        if block.rows:
            block.rows = [[names(cell, sign) if cell else cell for cell in row] for row in block.rows]
            if broken:
                block.rows = [[sample(cell, sign)[0] if cell else cell for cell in row] for row in block.rows]
    return blocks
