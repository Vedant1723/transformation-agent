"""Addresses the way a person would copy them out of a document.

A long address is broken where its line or its cell ends. Often it is only the link behind the words "Click here". People type spaces into it, and Word
puts characters into it that nobody sees. All of that is put right here, before anything else reads the text, so that every reader sees whole addresses.
"""
import re
from urllib.parse import unquote

# Nobody sees these, and an address with one of them in it is another address.
HIDDEN = dict.fromkeys(map(ord, '\u200b\u200c\u200d\u2060\ufeff\u00ad\u2061\u2062\u2063'))
_LIGATURES = {'ﬀ': 'ff', 'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬃ': 'ffi', 'ﬄ': 'ffl', 'ﬅ': 'st', 'ﬆ': 'st'}
_DOMAIN = r'(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}|\d{1,3}(?:\.\d{1,3}){3}'
# What an address can have in it, also a holder such as {id}, <id> or [id].
_INSIDE = r'[^\s"\'<>|“”‘’«»]'
_START = re.compile(rf'(?i)(?:https?://|www\.|(?:{_DOMAIN})(?::\d{{2,5}})?/|(?:{_DOMAIN}):\d{{2,5}}\b|\{{\{{?[\w .-]{{1,40}}\}}?\}}/|<[\w .-]{{1,40}}>/|\[[\w .-]{{1,40}}\]/)')
_TAIL = re.compile(rf'(?i)(?:https?://{_INSIDE}*|www\.{_INSIDE}*|(?<![\w/.-])(?:{_DOMAIN})(?::\d{{1,5}})?(?:/{_INSIDE}*)?|(?:\{{\{{?[\w .-]{{1,40}}(?:\}}\}}?|\(cid:\d+\)|[^\s\w/])?|\[[\w .-]{{1,40}}\]|(?<![\w/.<])(?=/\w))/{_INSIDE}*)$')
_PARTS = r'[\w./?=&%{}~+@$#*,:;()\[\]-]'
# Which environment a document talks about: one to test with, or the real one. French and Portuguese too.
_TEST = r'(?:uat|tests?|testing|testes|teste|sandbox|sand box|staging|stage|dev(?:elopment)?|demo|pre-?prod(?:uction)?|qa|sit|integration|recette|homologa\w+|essais?|acceptance)'
_LIVE = r'(?:prod(?:uction)?|produ[cç][aã]o|live|exploitation|go-?live)'
TEST, LIVE = re.compile(rf'(?i)\b{_TEST}\b'), re.compile(rf'(?i)\b{_LIVE}\b')
# What an address says about itself: uat.partner.com, api-test.partner.com, uatgateway.partner.com, partner.com/sandbox/pay.
_HOST_SAYS = r'(?i)^(?:https?://)?(?:[^/?#]*[.-])?{}(?=[.:/-]|$)'
_TEST_HOST = re.compile(_HOST_SAYS.format(r'(?:uat\w*|\w*uat|test\w*|(?:api|web|ws|srv|server|app|gw|pay)test|sandbox\w*|staging|stage|stg|dev|demo|qa|sit|pre-?prod|recette|homolog\w*)') + r'|^(?:https?://)?[^/?#]+(?:/[\w.-]+)*?/(?:uat|test|sandbox|staging|stg|dev|demo|qa|sit)(?=[/?#]|$)', re.I)
_LIVE_HOST = re.compile(_HOST_SAYS.format(r'(?:prod|production|live)'))
_BEHIND = re.compile(rf'(?i)^[\s,;:]*[(\[–-]?\s*(?:(?:is |it is |used |only )?(?:for|as|in|on|is|at)\s+)?(?:(?:the|our|your|all)\s+)?({_TEST}|{_LIVE})\b')
# What stands before the address of something else: where the partner answers to, where people read, where a token comes from.
OTHERS = re.compile(r'(?i)call-?\s?back|web-?hook|notif|redirect|return url|your (?:server|system|url|end-?point)|logo|web-?site|e-?mail|contact|documentation|portal|download|backup|secondary|disaster|\bdr\b|fail-?over|oauth|log-?in|authenticat'
                    r'|(?:access|auth\w*|bearer|security|session|get|generate|request|refresh)[ -]?tokens?\b|\btoken (?:url|uri|end-?\s?point|service|address|generation|request)')
# Words that stand behind an address, and are no part of it.
_WORDS = set('''using use used with via and or by to for from in on at as is are was be the a an this that these those it its of if when where which while who whose then than after before
method methods post get put patch delete http https header headers body content type description request response requests responses sample example parameters parameter note notes port protocol
shall must will can may should has have had not only also please see following followed below above json xml format security authentication username password
et ou avec par pour dans sur le la les un une des du de est sont en au aux ce cette qui que selon via méthode methode corps entête
e ou com por para em no na os as um uma do da é são este esta que método metodo corpo'''.split())
_KINDS = set('string str integer int number numeric decimal double float boolean bool date datetime object array list text varchar char mandatory optional required true false yes none null'.split())
_POINTER = re.compile(r'(?i)[\W_]*(?:(?:please |kindly )?(?:click|press|tap|see|open|visit|follow|go to|cliquez|clique|voir|ver)\s*)?(?:on |the |this |to |le |ce |aqui |ici )*(?:here|ici|aqui|links?|url|uri|end-?points?|address|adresse|endereço|open|view|access|lien|'
                      r'(?:uat|test|sandbox|staging|prod(?:uction)?|live|base|api|service|web ?service|wsdl|demo|qa|dev)(?: (?:url|uri|link|end-?point|address|environment|server|api|service|wsdl|base))*)?[\W_]*')
_LABEL = re.compile(r'(?i)(?:\b(?:url|uri|end-?\s?points?|address|link|location|resource|path|wsdl|web ?service|service|server|host|domain|adresse|lien|point d.acc[èe]s|endereço|ponto de acesso)\b[\w /()-]{0,24}[:=|–-]?\s*)$')
# Links to pages that people read, and to files.
_PAGES = re.compile(r'(?i)w3\.org|xmlsoap|swagger\.io|github|gitlab|wikipedia|postman\.co|google\.|youtube|linkedin|facebook|twitter|//x\.com|instagram|whatsapp|wa\.me|microsoft\.com|office\.com|sharepoint|dropbox|onedrive|drive\.|ietf|jwt\.io|json\.org|jsonlint'
                    r'|\.(?:png|jpe?g|gif|svg|pdf|docx?|xlsx?|pptx?|xsd|css|js|html?|md|txt|zip|ya?ml)(?:$|[?#])|#')


def environment(before, url='', behind=''):
    """'UAT' for an address to test with, 'Production' for the real one, '' when nothing says which it is.

    before and behind: the words around it. The address itself knows best, then what stands closest to it."""
    if _TEST_HOST.search(url or ''):
        # “Live: https://pay.demo.example”: demo can be the name of a company, and the document says what the address is for.
        named = LIVE.search(before or '') and not TEST.search(before or '') and not _TEST_HOST.search(re.sub(r'(?i)(?<=[./-])demo(?=[.-])', 'x', url))
        return 'Production' if named else 'UAT'
    after = _BEHIND.match(behind or '')
    if after:
        return 'UAT' if TEST.fullmatch(after[1]) else 'Production'
    test, live = ([m.end() for m in pattern.finditer(before or '')] for pattern in (TEST, LIVE))
    if test or live:
        return 'UAT' if max(test, default=-1) >= max(live, default=-1) else 'Production'  # "Pre-production" has both.
    return 'Production' if _LIVE_HOST.search(url or '') else ''


_RANK = {'UAT': 0, '': 1, 'Production': 2}  # A template is tried out before it is used.


def better(kind, other):
    """Is an address of this environment the one to take before one of the other?"""
    return _RANK[kind] < _RANK[other]


def one_of(text):
    """(the text with one address, its environment, [(environment, address)] of the others).

    "PROD: https://api.partner.com/pay TEST: https://test.partner.com/pay" says two, and the one for testing is kept."""
    found = list(re.finditer(r'(?i)https?://[^\s"\'<>|]+', text))
    if not found:
        return text, environment(text), []
    ends = [0] + [m.end() for m in found]
    said = [(environment(text[ends[i]:m.start()][-90:], m[0], text[m.end():found[i + 1].start() if i + 1 < len(found) else None]), m[0].rstrip('.,;')) for i, m in enumerate(found)]
    best = min(range(len(found)), key=lambda i: _RANK[said[i][0]])
    if len({kind for kind, _ in said}) == 1:
        return text, said[0][0], []
    before = re.sub(rf'(?i)\b(?:{_TEST}|{_LIVE})\b[\s:=|(–-]*$', '', text[:found[0].start()])
    return before + found[best][0] + text[found[-1].end():], said[best][0], [one for i, one in enumerate(said) if i != best]


def plain(text):
    """The text without what nobody sees in it, and with addresses that were typed with spaces or backslashes closed up."""
    if not text:
        return text
    if any(ord(c) in HIDDEN for c in text) or any(c in _LIGATURES for c in text):
        text = text.translate(HIDDEN)
        for one, two in _LIGATURES.items():
            text = text.replace(one, two)
    if not re.search(r'(?i)h?t?tps?\s*[:;]?\s*[/\\]', text):
        return text
    # https:// uat.partner.co.ug, https ://, http:\\10.1.2.3\api, http;//, https//uat.
    text = re.sub(r'(?i)\b(https?)[^\S\n]*[:;][^\S\n]*[/\\][^\S\n]*[/\\][^\S\n]*(?=[\w{<\[$])', r'\1://', text)
    text = re.sub(r'(?i)(?<![\w/:.])(https?)(?:[:;]?///?|:/)(?=(?:[a-z0-9-]+\.)+[a-z0-9]|localhost)', r'\1://', text)
    text = re.sub(r'(?i)https?://[^\s"\'<>|]*\\[^\s"\'<>|]*', lambda m: m[0] if re.search(r'\\["\'/nrtu]', m[0]) and '\\\\' not in m[0] and re.search(r'\\[nrtu"\']', m[0]) else m[0].replace('\\', '/'), text)
    # A space in front of the path, or beside a dot of the domain. Only one, and only where an address goes on for sure.
    text = re.sub(rf'(?i)(https?://(?:{_DOMAIN}|localhost)(?::\d{{2,5}})?)[^\S\n]{{1,2}}(?=/[\w{{])', r'\1', text)
    text = re.sub(r'(?i)(https?://[\w-]+(?:\.[\w-]+)*)(?:[^\S\n](\.)|(\.)[^\S\n])(?=[a-z0-9-]+(?:\.[a-z]{2,}|[/:]))', lambda m: m[1] + '.', text)
    text = re.sub(rf'(?i)(https?://(?:{_DOMAIN}))[^\S\n]?:[^\S\n]?(?=\d{{2,5}}\b)', r'\1:', text)
    text = re.sub(rf'(?i)(https?://(?:{_DOMAIN})(?::\d{{2,5}})?(?:/[\w.-]*)*/)[^\S\n](?=[\w-]+/[\w-])', r'\1', text)
    # https://{base url}/pay: the holder is one word for whoever looks for an address.
    text = re.sub(r'(?i)(https?://\{\{?)([\w.-]+(?:[^\S\n][\w.-]+){1,3})(?=\S{0,3}/)', lambda m: m[1] + re.sub(r'\s', '_', m[2]), text)
    # Word makes long dashes of short ones.
    return re.sub(r'(?i)https?://[^\s"\'<>|]+', lambda m: re.sub(r'(?<=\w)[\u2010-\u2015\u2212](?=\w)', '-', m[0]), text)


def tail(text):
    """The address that a line ends with, '' when there is none. A path has to have two steps, because and/or is none."""
    found = _TAIL.search(text.rstrip())
    if not found:
        return ''
    link = found[0]
    if not re.match(r'(?i)https?://|www\.|[{<\[]', link) and link.startswith('/') and link.count('/') < 2:
        return ''
    if re.fullmatch(rf'(?i)(?:{_DOMAIN})', link) and not re.search(r'(?i)\.(?:com|net|org|io|africa|co\.\w\w|[a-z]{{2}})$|\d$', link):
        return ''
    return link


def goes_on(before, after, full=None, room=None):
    """Does the address that `before` ends with go on in the next line, `after`?

    full: the line reaches the edge, so that it can be broken anywhere. None when nobody knows.
    room: how many characters would still have had a place behind `before`. A line that had room for more was ended on purpose."""
    link, words = tail(before), after.split()
    if not link or not words:
        return False
    first = words[0]
    if re.match(r'(?i)https?:|www\.|[•*“"\'<|]|[{}\[\]]+$|\(', first) or re.match(r'\s*["\'{}\[\]<]', after) and not re.match(r'\{\w+\}|<\w+>', first):
        return False
    if re.fullmatch(r'-[A-Za-z]|--[A-Za-z][\w-]*', first) and len(words) > 1:
        return False  # The next option of a command.
    if re.fullmatch(r'\(?\d{1,2}[.)]', first) and len(words) > 1:
        return False  # The next number of a list.
    if re.fullmatch(r'(?:GET|POST|PUT|PATCH|DELETE|HTTP(?:/[\d.]+)?|HTTPS|JSON|XML|SOAP|REST|API|URL|UAT)\W*', first) or re.fullmatch(r'[A-Za-zÀ-ÿ-]+:', first) and not link.endswith('/') or first.lower().strip('.,;:') in _WORDS and (len(words) > 1 or full is not True):
        return False
    piece = re.match(rf'{_PARTS}+', first)
    if not piece or '://' in first or first.count('[') != first.count(']') or re.match(r'[\w.-]+=', first) and '?' not in link and link[-1] not in '?&':
        return False  # "MOMO_RETURN_URL=https://..." is the next setting.
    if link[-1] == '/' and len(words) == 1 and re.fullmatch(r'[a-z][\w-]{2,}|[A-Za-z]*[a-z][A-Z]\w*', first) and first.lower() not in _KINDS:
        return True  # ".../api/Mno/" and "validateAccount": nobody writes a lone word like that below an address.
    # Where a line may be broken: behind / and -, and in front of ? and &. What stands before the next such place would have had to fit.
    step = re.match(r'[^/?&-]*[/-]?', first)[0] or first
    if room is not None and not full and room < 14 and len(words) == 1 and re.match(r'[a-z\d]\S*/', first) and not re.match(r'v\d', first):
        return True  # Nobody writes "ration/partners/pay" into a line of its own.
    if room is not None and not full and room >= len(step) + 1 and link[-1] not in '-_=&?%':
        return False
    if '://' in after and not re.match(r'\S*[/=&?]', first) or re.match(r'[^/=&?.]{2,45}:(?:\s|$)', after.strip()):
        return False  # The next line of a list, with an address or a label of its own.
    if link[-1] in '/-_=&?%~+':
        if link[-1] == '/' and full is None and not (re.match(r'[a-z\d{<]', first) and (len(words) == 1 or re.search(r'[/?=&_.-]\w', first)) or len(words) == 1 and re.search(r'[a-z][A-Z]', first)):
            return False  # ".../token/" can also be all of it, and "Our server answers" a sentence of its own.
        return bool(re.match(r'[\w{<\[$%?&=/.:-]', first))
    if link[-1] in '.:':
        return bool(re.match(r'[a-z0-9]', first)) and (bool(re.search(r'[/.:\d-]', first)) or full is True)
    if first[0] in '/?&=%_#' or first[0] in '.-:' and re.match(r'[.:-]\w', first):
        if first[0] != '/' or full is True:
            return True
        # A list of paths, one below the other, is no address in pieces. Neither is a path below the address of a server, when there was room for it.
        step = re.match(r'/[^/]*', first)[0]
        return bool(re.match(r'(?i)https?://', link)) and step not in link and (room is None or not re.fullmatch(r'(?i)https?://[^/]+', link))
    if full is not None:
        return full is True
    if re.fullmatch(r'(?i)(?:https?://)?\d{1,3}(?:\.\d{1,3}){3}', link) and first[0].isdigit():
        return False  # The port below an IP, without the colon that belongs between them.
    # Two letters meet, and nobody knows how wide the line was: only what looks like the rest of an address is one, or a lone word below a long line.
    return len(words) == 1 and (bool(re.search(r'[/=&?_]|\w[.-]\w', piece[0])) or len(before.strip()) >= 60 and piece[0] == first and first[0].islower())


def join(before, after):
    """(the first line with the rest of its address, what is left of the second)."""
    first = re.match(r'\s*(\S+)(.*)', after, re.S)
    return before.rstrip() + first[1], first[2].lstrip()


def over_pages(blocks):
    """Puts addresses together that go on in the next block: over the end of a page, or in a text with a line for each block."""
    at = 0
    while at + 1 < len(blocks):
        one, two = blocks[at], blocks[at + 1]
        # Inside a printed page the print has already said what belongs together.
        if one.kind == two.kind == 'text' and one.text and two.text and (one.page is None or one.page != two.page or one.scanned):
            above, below = one.text.split('\n'), two.text.split('\n')
            if goes_on(above[-1], below[0]):
                above[-1], rest = join(above[-1], below[0])
                one.text = '\n'.join(above)
                two.text = '\n'.join([rest] * bool(rest) + below[1:])
                if not two.text.strip():
                    del blocks[at + 1]
                    continue
        at += 1
    return blocks


def closed(text):
    """A text of several lines, such as a cell, with its addresses in one piece. Without its print there is only what the lines look like."""
    if '\n' not in text:
        return text
    if not re.search(r'[^\S\n]', text) and re.search(r'[.-]\n|\n[.-]', text) and re.fullmatch(rf'(?i)(?:{_DOMAIN})(?::\d+)?(?:/\S*)?', text.replace('\n', '')):
        return text.replace('\n', '')  # The name of a server in a narrow cell.
    if not _START.search(text) and not re.search(r'(?m)/[\w{}-]+/[\w{}/-]*$', text):
        return text
    lines, at = text.split('\n'), 0
    while at + 1 < len(lines):
        if lines[at + 1].strip() and goes_on(lines[at], lines[at + 1]):
            lines[at], rest = join(lines[at], lines[at + 1])
            lines[at + 1:at + 2] = [rest] if rest else []
            if rest:
                at += 1
        else:
            at += 1
    return '\n'.join(lines)


def _letters(char):
    return ''.join(_LIGATURES.get(c, c) for c in char['text'].strip())


def glyphs(chars):
    """What is printed, once each: a glyph that stands for several letters, ti or ft, is given once for each of them. Without what nobody sees."""
    return [char for at, char in enumerate(chars) if (not at or char is not chars[at - 1]) and char['text'].translate(HIDDEN)]


def unseen(chars):
    """The spaces of a page that nobody sees, by their id: a browser prints a zero width space as a space with the next letter on top of it."""
    return {id(one) for one, two in zip(chars, chars[1:]) if one['text'] == ' ' and abs(two['top'] - one['top']) < 1 and -.5 < two['x0'] - one['x0'] < .3 * (one['x1'] - one['x0'])}


def _alike(one, two):
    """Are both printed in the same letters? A heading below an address is no part of it."""
    return abs(one['size'] - two['size']) <= .06 * one['size'] and one.get('fontname') == two.get('fontname')


def _unit(chars):
    return max((chars[-1]['x1'] - chars[0]['x0']) / max(len(chars), 1), 1)


def _shifted(chars, onto):
    """These characters as if they were printed right behind `onto`."""
    by = onto['x1'] - chars[0]['x0']
    return [{**char, 'x0': char['x0'] + by, 'x1': char['x1'] + by, 'top': onto['top'], 'bottom': onto['bottom']} for char in chars]


def _at(char, links):
    x, y = (char['x0'] + char['x1']) / 2, (char['top'] + char['bottom']) / 2
    return next((link['uri'] for link in links if link['x0'] - 1 <= x <= link['x1'] + 1 and link['top'] - 1 <= y <= link['bottom'] + 1), None)


def printed(lines, links=(), edges=None, named=False):
    """Printed lines [{'text', 'chars', 'top'}] with whole addresses, and [(words, address)] of the links that stay behind their words.

    links: [{'uri', 'x0', 'x1', 'top', 'bottom'}] of the page. edges: (from, to) of the cell that the lines stand in, None on the open page."""
    lines = [{**line, 'text': line['text'].translate(HIDDEN), 'chars': glyphs(line['chars'])} for line in lines]
    lines = [line for line in lines if line['chars'] and line['text'].strip()]
    if not lines:
        return [], []
    ends = [line['chars'][-1]['x1'] for line in lines]
    starts = [line['chars'][0]['x0'] for line in lines]
    most, margin = max(ends), min(starts)
    if edges:
        pad = min(max(min(start - edges[0] for start in starts), 1), 14)
        wide = edges[1] - edges[0] - 2 * pad
    at, kept = 0, []
    while at < len(lines):
        line = lines[at]
        if at + 1 < len(lines) and tail(line['text']):
            # What was put behind it already stands in a line of its own on the page.
            after, chars, own = lines[at + 1], line['chars'], line.get('own') or line['chars']
            unit, size = _unit(own[-30:]), own[-1]['bottom'] - own[-1]['top']
            if edges:
                gap = wide - (own[-1]['x1'] - own[0]['x0'])
                full, room = gap < 1.6 * unit + 2, gap / unit
            else:
                gap = most - own[-1]['x1']
                full, room = False if gap > 1.6 * unit + 1 else True if line.get('width') and own[-1]['x1'] > line['width'] - margin - 4 * unit - 16 else None, gap / unit if gap > 1.6 * unit + 1 else None
            beside = links and _at(own[-1], links) is not None and _at(own[-1], links) == _at(after['chars'][0], links) and not re.match(r'(?i)https?:|www\.', after['text'].strip())
            if _alike(own[-1], after['chars'][0]) and after['chars'][0]['top'] - own[-1]['top'] < 2.6 * size and (beside or goes_on(line['text'], after['text'], full, room)):
                # As many of its glyphs as the first word has letters.
                left, count = len(re.match(r'\s*(\S+)', after['text'])[1]), 0
                while count < len(after['chars']) and left > 0:
                    left -= len(_letters(after['chars'][count]))
                    count += 1
                text, rest = join(line['text'], after['text'])
                lines[at] = {**line, 'text': text, 'chars': chars + _shifted(after['chars'][:count], chars[-1]), 'own': after['chars'][:count]}
                left = after['chars'][count:]
                while left and not left[0]['text'].strip():
                    left = left[1:]
                lines[at + 1:at + 2] = [{**after, 'text': rest, 'chars': left}] if rest and left else []
                if rest:
                    at += 1
                continue
        at += 1
    for line in lines if links else ():
        begin, chars = 0, line['chars']
        while begin < len(chars):
            uri = _at(chars[begin], links)
            end = begin + 1
            while end < len(chars) and _at(chars[end], links) == uri:
                end += 1
            words = ''.join(char['text'] for char in chars[begin:end]).strip()
            if uri and words:
                where = re.search(r'\s*'.join(map(re.escape, re.sub(r'\s+', '', words))), line['text'])
                read = instead(where[0] if where else words, uri, line['text'][:where.start()] if where else '', named)
                if where and read != where[0]:
                    line['text'] = line['text'][:where.start()] + read + line['text'][where.end():]
                    line['chars'] = chars = [*chars[:begin], {**chars[begin], 'text': read, 'x1': chars[end - 1]['x1']}, *chars[end:]]
                    end = begin + 1
                elif usable(uri) and not re.match(r'(?i)https?://|www\.', words):
                    kept.append((re.sub(r'\s+', ' ', where[0] if where else words), uri))
            begin = end
    return lines, kept


def same(one, two):
    bare = lambda link: re.sub(r'(?i)^https?://|/+$|\s+', '', unquote(link or '').translate(HIDDEN)).lower()
    return bare(one) == bare(two)


def usable(uri):
    """Can this link be the address of an API? Mail, places in the same document and pages to read are none."""
    return bool(re.match(r'(?i)https?://[^/\s]+\.?[^/\s]', uri or '')) and not _PAGES.search(uri)


def instead(words, uri, before='', named=False):
    """What to read where a document has a link: the words themselves, or the address behind them.

    before: what stands in front of the link in its line. named: its cell or column is about an address."""
    said, uri = (words or '').strip(), (uri or '').strip()
    if not usable(uri):
        return words
    if re.match(r'(?i)https?://|www\.', said) or re.match(rf'(?i)(?:{_DOMAIN})(?::\d+)?(?:/|$)', said):
        # The words are an address of their own. People change them and forget the link, so they count, unless they are cut short.
        short = re.sub(r'(?:…|\.{3,})$', '', said)
        whole = re.sub(r'(?i)^https?://', '', uri).lower().startswith(re.sub(r'(?i)^https?://', '', short).lower())
        return uri if short != said and whole else words
    if named or _LABEL.search(before) or _POINTER.fullmatch(said):
        return uri
    return words


# While a document is read, words with a link behind them are written between these signs, which no document uses, and the third says which link it is.
_OPEN, _SHUT, _FIRST = '\ue000', '\ue001', 0xE100
_MARKED = re.compile(f'{_OPEN}([^{_OPEN}{_SHUT}]*){_SHUT}(.)', re.S)


def mark(words, uri, uris):
    """Words with a link behind them. `resolved` decides, once the whole line or table is known, whether to read the words or the address."""
    if not words.strip() or _SHUT in words or not usable(uri) or len(uris) >= 6000:
        return words
    uris.append(uri.strip())
    return f'{_OPEN}{words}{_SHUT}{chr(_FIRST + len(uris) - 1)}'


def resolved(blocks, uris):
    """Blocks with an address where it belongs, instead of the words that hide it. The other links stay with their block."""
    if not uris:
        return blocks
    for block in blocks:
        def read(text, named=False, block=block):
            if _SHUT not in text:
                return text.replace(_OPEN, '')
            def turn(found):
                uri = uris[ord(found[2]) - _FIRST]
                before = _MARKED.sub(r'\1', text[:found.start()]).rsplit('\n', 1)[-1]
                said = instead(found[1], uri, before[-80:], named)
                if said == found[1] and not re.match(r'(?i)https?://|www\.', said.strip()):
                    block.links.append((re.sub(r'\s+', ' ', said).strip(), uri))
                return said
            return re.sub(f'{_OPEN}|{_SHUT}.', '', _MARKED.sub(turn, text))
        block.text = read(block.text)
        named = [about_address(_MARKED.sub(r'\1', cell)) for cell in block.rows[0]] if block.rows else []
        block.rows = [[read(cell, bool(y and x < len(named) and named[x] or x and about_address(_MARKED.sub(r'\1', row[x - 1])))) if cell else cell for x, cell in enumerate(row)] for y, row in enumerate(block.rows)]
    return blocks


def without(text):
    """The text without the addresses in it: "2. Account Validation (POST https://...)" is "2. Account Validation"."""
    left = re.sub(r'\s*[(\[<]*\s*(?:\b(?:GET|POST|PUT|PATCH|DELETE)\b[\s:|]*)?https?://\S+', ' ', text)
    return re.sub(r'\s{2,}', ' ', re.sub(r'\(\s*\)|\[\s*\]|<\s*>', ' ', left)).strip().rstrip(':–—=>|( -')


def says_address(text):
    """Does a line that is printed on every page say where the APIs are? The website of a company does not."""
    found = re.search(r'(?i)https?://\S+', text)
    return bool(found) and usable(found[0]) and bool(re.search(r'(?i)\b(?:apis?|end-?points?|base|services?|servers?|gateway|host|url|uri|wsdl|uat|test|sandbox|staging)\b[^|]{0,40}$', text[:found.start()])) \
        and not re.search(r'(?i)\b(?:website|visit|documentation|docs|portal|download|contact)\b[^|]{0,30}$', text[:found.start()])


def about_address(text):
    """Is this the label of an address, "Endpoint URL"?"""
    return bool(re.fullmatch(r'(?i)\W*(?:[\w/]+[ _-]){0,3}(?:url|uri|end-?\s?points?|address|link|location|wsdl|adresse|lien|endereço)s?(?:[ _-][\w()]+){0,2}\W*', text or ''))
