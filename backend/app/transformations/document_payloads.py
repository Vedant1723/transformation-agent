"""Samples in running text: find them, repair what copying broke, and tell a request from an answer."""
import json
import re
from urllib.parse import unquote_plus

from lxml import etree

from app.transformations import document_dots as dots, document_iso
from app.transformations.json_validation import finite_values, strict_json
from app.transformations.structure import local_name
from app.transformations.workbench import leaves, normalize, xml_root

STATUS_NAMES = ('responsecode', 'statuscode', 'resultcode', 'respcode', 'returncode', 'code', 'status', 'result', 'txnstatus',
                'transactionstatus', 'success', 'errorcode')
QUOTES = {0x201c: '"', 0x201d: '"', 0x201e: '"', 0x201f: '"', 0x2033: '"', 0x2036: '"', 0xff02: '"', 0x2018: "'", 0x2019: "'", 0xa0: ' ', 0x2007: ' ', 0x202f: ' ', 0x200b: None, 0x200e: None, 0x200f: None, 0x2060: None, 0xfeff: None, 0xad: None}
PREFIXES = {'soapenv': 'http://schemas.xmlsoap.org/soap/envelope/', 'soap': 'http://schemas.xmlsoap.org/soap/envelope/', 'soap-env': 'http://schemas.xmlsoap.org/soap/envelope/', 's': 'http://schemas.xmlsoap.org/soap/envelope/',
            'env': 'http://schemas.xmlsoap.org/soap/envelope/', 'soap12': 'http://www.w3.org/2003/05/soap-envelope', 'xsi': 'http://www.w3.org/2001/XMLSchema-instance', 'xsd': 'http://www.w3.org/2001/XMLSchema', 'xs': 'http://www.w3.org/2001/XMLSchema'}
MARKUP = {'html', 'body', 'br', 'p', 'b', 'div', 'span', 'table', 'tr', 'td', 'th', 'ul', 'ol', 'li', 'img', 'strong', 'em', 'h1', 'h2', 'h3', 'h4', 'pre', 'font', 'script', 'style', 'head', 'meta'}
UNREADABLE = 'A JSON sample could not be read. Check it for missing quotes or commas.'


def canonical(text):
    return re.sub(r'[^a-z0-9]', '', local_name(text).lower())


def balanced(text, start):
    """End of the JSON object opened at start, or None."""
    depth, quote = 0, False
    for found in _MARKS.finditer(text, start):
        char = found[0]
        if quote:
            if char == '"':
                quote = False
        elif char == '"':
            quote = True
        elif char in '{[':
            depth += 1
        elif char in '}]':
            depth -= 1
            if not depth:
                return found.end()
    return None


_MARKS = re.compile(r'\\.|["{}\[\]]', re.S)
_STRING = r'("(?:\\.|[^"\\])*")'


def loads(text):
    """(value, was a key written twice). The first of the two counts, as it is the one that people read."""
    try:
        return strict_json(text), False
    except ValueError as exc:
        if 'Duplicate JSON key' not in str(exc):
            raise
    def pairs(items):
        found = {}
        for key, value in items:
            found.setdefault(key, value)
        return found
    return finite_values(json.loads(text, object_pairs_hook=pairs)), True


def unwrapped(text):
    """A value that was broken over two lines. Words were broken at a space, a long number or key anywhere."""
    words = bool(re.search(r'\w[^\S\n]+\w', text))
    return re.sub(r'\s*\n\s*', lambda m: ' ' if words and re.search(r'[\w,.;:)]$', text[:m.start()]) and re.match(r'[\w(]', text[m.end():]) else '', text)


def parse_json(text):
    """Return (value, repairs). Repairs are limited to damage that documents commonly cause."""
    value, repairs = _parse_json(text)
    left = dots.tidy(value)
    if dots.LABEL in repairs or left != value:
        left = dots.without_blanks(left)
        repairs = list(dict.fromkeys(repairs + ([dots.LABEL] if left != value else [])))
    return left, repairs


def _parse_json(text):
    repairs = []
    def change(label, value):
        nonlocal text
        if value != text:
            text = value
            repairs.append(label)
    def code(pattern, replacement, value):
        return ''.join(piece if i % 2 else re.sub(pattern, replacement, piece) for i, piece in enumerate(re.split(_STRING, value)))
    def attempt():
        value, twice = loads(text)
        return value, repairs + (['kept the first of two fields with the same name'] if twice else [])
    try:
        return attempt()
    except ValueError:
        pass
    if re.match(r'\s*[{\[]\s*\\"', text):
        change('removed the backslashes of a string', text.replace('\\"', '"').replace('\\n', '\n').replace('\\\\', '\\'))
    elif '"' not in text and "'" in text:
        change('replaced single quotes', re.sub(r"'((?:\\.|[^'\\])*)'", lambda m: json.dumps(m[1], ensure_ascii=False), text))
    # A sample that wraps over two lines leaves a line break inside a string.
    change('joined text that wrapped onto a new line', re.sub(r'"(?:\\.|[^"\\])*"', lambda m: unwrapped(m[0]) if '\n' in m[0] else m[0].replace('\t', ' '), text))
    # A narrow page breaks a comment, and the rest of it stands on the next line.
    change('removed comments', code(r'//[^\n]*(?:\n(?=[ \t]*[A-Za-z(])(?![ \t]*(?:true|false|null)\b|[ \t]*[\w-]+[ \t]*:)[^\n]*)*|/\*[\s\S]*?\*/|(?m:^\s*#[^\n]*)', '', text))
    change(dots.LABEL, dots.json_text(text))
    change('quoted field names', code(r'([{,]\s*)([A-Za-z_$][\w$.-]*)(\s*:)', r'\1"\2"\3', text))
    change('wrote true, false and null in lower case', code(r'(:\s*|[\[,]\s*)(True|False|None|TRUE|FALSE|NULL)\b', lambda m: m[1] + {'t': 'true', 'f': 'false', 'n': 'null'}[m[2][0].lower()], text))
    change('quoted values that were not valid JSON', code(r'(:\s*)(?!true\b|false\b|null\b|-?\d+(?:\.\d+)?\s*(?:[,}\]]|$))([A-Za-z<][^,{}\[\]\n"]*?)(\s*(?=[,}\n]|$))', r'\1"\2"\3', text))
    change('kept leading zeros by quoting the number', code(r'(:\s*)([0+]\d+)(?=\s*[,}\]\n])', r'\1"\2"', text))
    change('quoted values that were not valid JSON', code(r'(:\s*)(\d+(?:[-/:.]\d+){2,}(?:[T ][\d:.+Z-]+)?)(?=\s*[,}\]\n])', r'\1"\2"', text))
    change('put null where a value was missing', code(r'(:\s*)(?=[,}])', r'\1null', text))
    change('added a missing comma', re.sub(r'((?:"|\d|true|false|null|\}|\])\s*)\n(\s*(?:"(?:\\.|[^"\\])*"\s*:|\{))', lambda m: m[1].rstrip() + ',\n' + m[2], text))
    change('removed an extra comma', code(r',(\s*)$', r',\1', re.sub(r',(?:\s*,)*(\s*[}\]])', r'\1', text)))
    value, twice = loads(text)
    return value, list(dict.fromkeys(repairs + (['kept the first of two fields with the same name'] if twice else [])))


def cut_off(text, start):
    """A JSON sample whose last braces are missing: (text with the braces, where the sample ends), or None.

    It ends with the last line that still looks like JSON."""
    end, depth, quote, seen = start, [], False, 0
    for line in text[start:start + 20_000].splitlines(keepends=True):
        bare = line.strip()
        if seen and bare and not re.match(r'["{}\[\],]|[\w.-]+"?\s*:|(?:true|false|null|-?\d[\d.]*)\s*,?$', bare):
            break
        seen += 1
        end += len(line)
    chunk = text[start:end].rstrip()
    for mark in _MARKS.findall(chunk):
        if quote:
            quote = mark != '"'
        elif mark == '"':
            quote = True
        elif mark in '{[':
            depth.append('}' if mark == '{' else ']')
        elif mark in '}]' and depth:
            depth.pop()
    if quote or not depth or len(depth) > 4 or seen < 2:
        return None
    return chunk.rstrip(', \n') + '\n' + ''.join(reversed(depth)), start + len(chunk)


def parse_xml(chunk):
    """(xml text, repairs) of a sample; ValueError or XMLSyntaxError when it stays unreadable."""
    # "Jean\nBosco" in a narrow table cell is one value.
    chunk = re.sub(r'(>[^<>\n]*\S[^\S\n]*)\n\s*(?=\S[^<>\n]*</)', lambda m: m[1].rstrip() + ' ' if re.search(r'[\w,.;]\s*$', m[1]) else m[1].rstrip(), chunk)
    # A narrow page breaks a line in the middle of a tag.
    chunk = re.sub(r'<\s*\n\s*(?=/?[A-Za-z_])', '<', chunk)
    chunk = re.sub(r'(</?[A-Za-z_][\w:.-]*)\n\s*([\w:.-]+\s*>)', r'\1\2', chunk)
    said, chunk = chunk, dots.xml_text(chunk)
    dotted = said != chunk
    try:
        xml_root(chunk)
        whole = not dotted
    except (etree.XMLSyntaxError, ValueError):
        whole = False
    if whole:
        return chunk, []
    repairs = [dots.LABEL] if dotted else []
    joined = re.sub(r'>[^<>]*\n[^<>]*(?=<)', lambda m: '>' + unwrapped(m[0][1:].strip()) if m[0][1:].strip() else m[0], chunk)
    if joined != chunk:
        chunk = joined
        repairs.append('joined text that wrapped onto a new line')
    fixed = re.sub(r'&(?!(?:\w{1,10}|#\d+|#x[0-9a-fA-F]+);)', '&amp;', re.sub(r'<\?xml[^>]*\?>', '', chunk))
    if fixed != chunk:
        chunk = fixed
        repairs.append('wrote & as &amp;')
    declared = set(re.findall(r'\bxmlns:([\w.-]+)\s*=', chunk))
    missing = [p for p in dict.fromkeys(re.findall(r'</?([A-Za-z_][\w.-]*):[A-Za-z_]', chunk) + re.findall(r'\s([A-Za-z_][\w.-]*):[A-Za-z_][\w.-]*\s*=\s*"', chunk)) if p not in declared and p not in ('xmlns', 'xml')]
    if missing:
        added = ''.join(f' xmlns:{p}="{PREFIXES.get(p.lower(), "urn:" + p)}"' for p in missing)
        chunk = re.sub(r'^(\s*<[A-Za-z_][\w.:-]*)', lambda m: m[1] + added, chunk, count=1)
        unknown = [p for p in missing if p.lower() not in PREFIXES]
        repairs.append('declared the prefix ' + ', '.join(missing) + (', whose namespace the document does not give' if unknown else ''))
    try:
        xml_root(chunk)
    except etree.XMLSyntaxError:
        mended = dots.close_tags(chunk)
        if not mended or not mended[1]:
            raise
        xml_root(mended[0])
        return mended[0], repairs + ['put the closing tag right of ' + ', '.join(mended[1])]
    return chunk, repairs


# "status=0&message=OK" on a line of its own or behind a label. A narrow cell can break it before an ampersand.
FORM = re.compile(r'(?m)(?:^[ \t]*|(?<=[:>] ))(?:[A-Za-z_][\w.\[\]-]{0,60}=[^&\s=]*)(?:(?:\n[ \t]*)?&[A-Za-z_][\w.\[\]-]{0,60}=[^&\n]*)+[ \t]*$')


def pairs_of(line):
    """The fields of status=0&message=OK."""
    found = {}
    for piece in re.sub(r'\s*\n\s*(?=&)', '', line.strip()).split('&'):
        key, _, value = piece.partition('=')
        found.setdefault(unquote_plus(key), unquote_plus(value))
    return found


_START = re.compile(r'\{|\[(?=\s*\{)|<(?:\?xml|[A-Za-z_])')
_ROOT = re.compile(r'<([A-Za-z_][\w.:-]*)(?:\s(?:[^<>"\']|"[^"]*"|\'[^\']*\')*)?>')


# An element of a page, a schema or a configuration, and no message.
_SETTINGS = {'input', 'link', 'meta', 'img', 'endpoint', 'add', 'bean', 'property', 'include', 'import', 'element', 'attribute', 'param', 'dependency', 'plugin', 'setting', 'key', 'binding', 'connection', 'xs:element', 'xsd:element', 'xs:attribute', 'xsd:attribute', 'xs:import', 'xsd:import', 'soap:binding', 'soap:body', 'soap:address', 'wsdl:part', 'part', 'restriction', 'enumeration', 'sequence'}
_MESSAGE = re.compile(r'(?i)(?:req|request|res|resp|response|reply|message|msg|command|transaction|payment|pay)$')


def find_payloads(text, ends=False):
    """Yield (position, format, payload, repairs, problem) for each sample in running text, and where it ends when ends is set."""
    text = dots.closed_quotes(text.translate(QUOTES))
    size = len(text)
    out = (lambda *found: found) if ends else (lambda *found: found[:5])
    forms = [(m.start(), 'JSON', pairs_of(m[0]), ['read key=value pairs as fields'], '', m.end()) for m in FORM.finditer(text)]
    # One field of a numbered message on each line.
    forms += [(m.start(), 'ISO', payload, [], '', m.end()) for m in document_iso.DUMP.finditer(text) for payload in [document_iso.dump(m[0])] if payload]
    forms += [(start, 'ISO', payload, [note] if note else [], '', end) for start, end, payload, note in document_iso.others(text)]
    forms.sort(key=lambda form: form[0])
    def form_until(limit):
        while forms and forms[0][0] < limit:
            found = forms.pop(0)
            if found[0] >= i:
                yield out(*found)
    i = 0
    # Signs that may be looked at in all. Thousands of brackets that nothing closes would each be followed to the end of the text.
    left = 12 * size + 2_000_000
    root = _ROOT.search(text)
    while i < size and left > 0:
        start = _START.search(text, i)
        if not start:
            break
        yield from form_until(start.start())
        i = start.start()
        if forms and forms[0][0] == i and forms[0][1] == 'ISO':
            found = forms.pop(0)
            yield out(*found)
            i = found[5]
            continue
        if text[i] in '{[':
            end = balanced(text, i)
            left -= (end or size) - i
            chunk = text[i:end] if end else ''
            plain = bool(re.search(r'"[^"]*"\s*:', chunk)) or bool(re.match(r'[{\[]\s*\{?\s*(?:\\"|\')[^"\'\\]+(?:\\"|\')\s*:', chunk))
            loose = not plain and bool(re.match(r'[{\[]\s*(?:\{\s*)?(?://[^\n]*\s*)?[A-Za-z_][\w-]*\s*:\s*(?!//)\S', chunk)) and ';' not in chunk
            if not end and re.match(r'[{\[]\s*(?:\{\s*)?"[^"]+"\s*:', text[i:i + 400]):
                repaired = cut_off(text, i)
                if repaired:
                    try:
                        value, repairs = parse_json(repaired[0])
                        yield out(i, 'JSON', value, ['added the missing closing braces'] + repairs, '', repaired[1])
                        i = repaired[1]
                        continue
                    except (ValueError, RecursionError):
                        pass
                yield out(i, 'JSON', None, [], 'A JSON sample is cut off or its braces do not match.', i + 1)
                i += 1
                following = re.compile(r'\n[ \t]*(?=[{<])').search(text, i)
                if not following:
                    return
                i = following.start()
                continue
            if not end or not (plain or loose) or end - i > 2_000_000:
                i += 1
                continue
            try:
                value, repairs = parse_json(chunk)
                if isinstance(value, dict) and value or isinstance(value, list) and value and isinstance(value[0], dict):
                    yield out(i, 'JSON', value, repairs, '', end)
            except (ValueError, RecursionError):
                if plain and re.match(r'[{\[]\s*\{?\s*"', chunk):
                    yield out(i, 'JSON', None, [], UNREADABLE, end)
                elif not loose:
                    i += 1
                    continue
            i = end
            continue
        if root is not None and root.start() < i:
            root = _ROOT.search(text, i)
        if root is None:
            # No element from here on, so only JSON is left to look for.
            i = min((at for at in (text.find('{', i + 1), text.find('[', i + 1)) if at > 0), default=size)
            continue
        if root.start() - i > 20_000 or re.search(r'\S', re.sub(r'<\?xml[^>]*\?>|<!--[\s\S]*?-->', '', text[i:root.start()])):
            i += 1
            continue
        name, end = re.escape(root[1]), None
        if root[0].endswith('/>'):
            # <PayRequest meterNo="7781" amount="500"/> holds all it says in its attributes.
            said = [name for name in re.findall(r'\s([A-Za-z_][\w.:-]*)\s*=', re.sub(r'"[^"]*"|\'[^\']*\'', '""', root[0])) if not name.startswith('xmlns')]
            line = text[text.rfind('\n', 0, root.start()) + 1:text.find('\n', root.end()) if text.find('\n', root.end()) >= 0 else size].strip()
            if len(said) > 1 and (_MESSAGE.search(root[1]) or line == root[0].strip() and root[1].lower() not in MARKUP | _SETTINGS):
                try:
                    yield out(root.start(), 'XML', *parse_xml(root[0]), '', root.end())
                except (etree.XMLSyntaxError, ValueError):
                    pass
            i = root.end()
            continue
        # A root may hold elements with its own name, so its end is where all of them are closed.
        depth = 1
        for mark in re.compile(rf'<(/?){name}(?=[\s>/])(?:[^<>"\']|"[^"]*"|\'[^\']*\')*?(/?)>').finditer(text, root.end()):
            depth += -1 if mark[1] else 0 if mark[2] else 1
            if not depth:
                end = mark.end()
                break
        left -= (end or size) - i
        if end is None and root[1].lower() not in MARKUP:
            end = dots.cut_off(text, root.start(), root.end())
        if end is None:
            i = root.end()
            continue
        chunk = text[root.start():end]
        plain_name = root[1].split(':')[-1].lower()
        i = end
        if root[1].lower() in MARKUP or plain_name in ('definitions', 'schema', 'soapui-project') or '<' not in chunk[len(root[0]):chunk.rindex('<')]:
            if root[1].lower() in MARKUP:
                i = root.end()
                continue
            # <result code="A" ref="B1">Accepted</result>: an answer that is one element, alone on its line. Without attributes it is a field that someone writes about.
            line = text[text.rfind('\n', 0, root.start()) + 1:text.find('\n', end) if text.find('\n', end) >= 0 else size].strip()
            if plain_name in ('definitions', 'schema', 'soapui-project') or line != chunk.strip() or not re.search(r'\s(?!xmlns)[A-Za-z_][\w.:-]*\s*=\s*["\']', root[0]):
                continue
        try:
            payload, repairs = parse_xml(chunk)
            message = document_iso.from_xml(payload)
            if message:
                yield out(root.start(), 'ISO', message, repairs, '', end)
                continue
            yield out(root.start(), 'XML', payload, repairs, '', end)
        except (etree.XMLSyntaxError, ValueError):
            yield out(root.start(), 'XML', None, [], 'An XML sample could not be read. Check it for mismatched tags or undeclared prefixes.', end)
    yield from form_until(size + 1)


# ---------------------------------------------------------------- what a sample is

ANSWERS = {'responsecode', 'statuscode', 'resultcode', 'respcode', 'returncode', 'responsemessage', 'statusmessage', 'responsedescription', 'resultdescription', 'resultdesc', 'responsedesc', 'errorcode', 'errormessage', 'errordescription',
           'success', 'statusdescription', 'errors', 'faultcode', 'faultstring', 'codereponse', 'codigoresposta', 'coderetour'}


def names_of(payload, fmt):
    try:
        return {canonical(str(part)) for path, _ in leaves(normalize(payload, fmt)) for part in path if isinstance(part, str)}
    except (ValueError, TypeError, RecursionError, etree.XMLSyntaxError):
        return set()


def looks_like_response(payload, fmt):
    if isinstance(payload, list):
        return True
    if fmt == 'ISO':
        return document_iso.answers(payload)
    names = names_of(payload, fmt)
    if fmt == 'XML' and any(n.endswith(('response', 'result', 'reply')) and len(n) > 8 for n in names):
        return True
    return bool(names & ANSWERS) or {'status', 'message'} <= names or {'code', 'message'} <= names or {'status', 'data'} <= names


_YES = {'ok', 'yes', 'y', 'true', 'success', 'successful', 'succeeded', 'accepted', 'approved', 'found', 'ack', 'done', 'completed', 'posted', 'oui', 'sim', 'pass', 'passed', 'accp', 'acsc'}
_NO = {'no', 'n', 'nok', 'ko', 'false', 'fail', 'failed', 'failure', 'error', 'rejected', 'declined', 'denied', 'missing', 'not_found', 'notfound', 'nack', 'unknown', 'invalid', 'non', 'nao', 'não', 'refused', 'rjct'}


def yes_and_no(good, bad):
    """The field that says yes in one answer and no in the other, such as "answer": "OK" and "answer": "NO". '' without one. Both are {name: value}."""
    word = lambda value: str(value).strip().lower().replace(' ', '_') if isinstance(value, (str, bool)) else ''
    return next((name for name, value in good.items() if word(value) in _YES and name in bad and word(bad[name]) in _NO), '')


def by_path(payload, fmt):
    """{'data.status': 'OK'} of a sample, and nothing of one that has no fields by name, such as a list at the top."""
    try:
        return {'.'.join(map(str, path)): value for path, value in leaves(normalize(payload, fmt))}
    except (ValueError, TypeError, RecursionError, etree.XMLSyntaxError):
        return {}


def looks_failed(payload, fmt):
    if fmt == 'ISO':
        return document_iso.failed(payload)
    try:
        found = [(canonical(str(p[-1])), str(v).lower()) for p, v in leaves(normalize(payload, fmt)) if p]
    except (ValueError, TypeError, RecursionError, etree.XMLSyntaxError):
        return False
    if any(name in ('success', 'issuccess', 'successful', 'issuccessful', 'ok') and v in ('0', 'false', 'no', 'n') for name, v in found):
        return True
    values = [v for name, v in found if name in STATUS_NAMES or 'message' in name or name in ('error', 'reason', 'faultstring')]
    return any(re.search(r'\b(fail\w*|error|invalid|declined|rejected|false|not found|unknown|denied|echec|erreur|erro|falha|inexistant|introuvable)\b', v) for v in values) or any(name in ('faultcode', 'faultstring') for name, _ in found)


def xml_ocr_repair(text):
    """OCR puts spaces into tags, and reads the two tags of an element differently: <pay :docId>…</pay: docld>."""
    if not re.search(r'</\s*[A-Za-z]', text):
        return text
    from app.transformations.document_names import alike
    text = re.sub(r'<\s*([A-Za-z_][\w.-]*)\s*:\s*([A-Za-z_][\w.-]*)(?=[\s>/])', r'<\1:\2', text)
    # A closing tag, and one without attributes, has no space at all.
    text = re.sub(r'<\s*/([^<>"=]{1,120})>', lambda m: '</' + re.sub(r'\s+', '', m[1]) + '>', text)
    text = re.sub(r'<\s*([A-Za-z_][^<>"=]{0,120}?)(/?)>', lambda m: '<' + re.sub(r'\s+', '', m[1]) + m[2] + '>', text)
    text = re.sub(r'\bxm[lLI1|]ns\b', 'xmlns', text)
    text = re.sub(r'(?i)schemas\.\s?xm[l1|]soap\.org/soap/enve[l1|]ope', 'schemas.xmlsoap.org/soap/envelope', text)
    text = re.sub(r'(?i)(</?[\w-]+:)enve[l1|]ope\b', r'\1Envelope', text)
    text = re.sub(r'(\bxmlns[:\w.-]*\s*=\s*)"([^"<>]*)"', lambda m: m[1] + '"' + re.sub(r'\s+', '', m[2]) + '"', text)
    out, open_, at = [], [], 0
    for tag in re.finditer(r'<(/?)([A-Za-z_][\w.:-]*)((?:\s[^<>]*)?)>', text):
        out.append(text[at:tag.start()])
        at = tag.end()
        if tag[1]:
            place = next((i for i in range(len(open_) - 1, max(len(open_) - 4, -1), -1) if alike(open_[i]) == alike(tag[2])), None)
            if place is None:
                out.append(tag[0])
                continue
            out.append(f'</{open_[place]}>')
            del open_[place:]
        else:
            out.append(tag[0])
            if not tag[3].rstrip().endswith('/'):
                open_.append(tag[2])
    return ''.join(out) + text[at:]


_KEY = re.compile(r'\s*"[\w.-]+"\s*:')
_ENDS = re.compile(r'\s*"[\w.-]+"\s*:\s*(?:"[^"]*"|[-\d.]+|true|false|null)\s*$')  # A field that no comma follows: the last one of its object.


def reopen(lines):
    """[(line, its number)]: the braces that OCR lost or misread in samples. They are lines of one or two signs, so nothing else says what they were."""
    out, depth = [], 0
    for number, line in enumerate(lines):
        bare = re.sub(r'"(?:[^"\\]|\\.)*"', '', line)
        after = next((later for later in lines[number + 1:number + 4] if later.strip()), '')
        ended = bool(depth > 0 and out and _ENDS.match(out[-1][0]))
        if ended and 0 < len(line.strip()) <= 4 and not re.search(r'["{}\[\]]', line) and (_KEY.match(after) or re.match(r'\s*[{}\]]', after)):
            line = bare = '},' if _KEY.match(after) or after.lstrip()[0] == '{' else '}'
        elif ended and line.strip() == '{':
            out.append(('},', number))  # The next one of a list.
            depth -= 1
        elif depth <= 0 and _KEY.match(line):
            if out and re.fullmatch(r'\W{0,2}\w?\W{0,2}', out[-1][0].strip()) and out[-1][0].strip():
                out[-1] = ('{', out[-1][1])
            else:
                out.append(('{', number))
            depth = 1
        elif re.match(r'\s*[A-Za-z\d][\w.]*(?: \S+)+', line) and '"' not in line:
            depth = 0  # Prose: the sample before it has ended, whatever became of its last brace.
        out.append((line, number))
        depth = max(depth + bare.count('{') + bare.count('[') - bare.count('}') - bare.count(']'), 0)
    return out


def ocr_repair(text, alone=True):
    """Quote damage OCR leaves in a JSON sample: doubled, curly or missing opening quotes around a key.

    A stray letter before a key is kept (ramount → "ramount"); document_names then checks it against the field table.
    alone: the text is one sample, not a page with other things on it.
    """
    text = re.sub(r'\bh[itlI1fr]{2,4}p(s?)\s?[:;.]\s?/\s?/(?=[\w{])', r'http\1://', xml_ocr_repair(text))
    text = text.translate({0x201c: '"', 0x201d: '"', 0x201e: '"', 0x2018: "'", 0x2019: "'", 0x60: "'", 0xab: '"', 0xbb: '"'})
    lines = []
    for line in text.splitlines():
        line = re.sub(r'^(\s*)(?:"\s*){2,}', r'\1"', line)
        # A quote is read as a star, a colon as a question mark, and a brace gets a speck of dust behind it.
        line = re.sub(r'^(\s*)["*]([A-Za-z_][\w.-]*)["*](\s*)[:?;](?=\s*(?:["{\[*\d-]|true|false|null))', r'\1"\2"\3:', line)
        line = re.sub(r'^(\s*[}\]])\s?[a-z.\'’‘`°*-]$', r'\1', line)
        line = re.sub(r'^(\s*"[\w.-]+"\s*:\s*)[Oo](?=\s*,?\s*$)', r'\g<1>0', line)
        line = re.sub(r'^(\s*)[\'|!](?=[A-Za-z_][\w.-]*"\s*:)', r'\1"', line)
        line = re.sub(r'^(\s*)(?=[A-Za-z_][\w.-]*"\s*:)', r'\1"', line)
        line = re.sub(r'^(\s*"[\w.-]+")\s*;', r'\1:', line)
        line = re.sub(r'^(\s*"[A-Za-z_][\w.-]*)\s*:', r'\1":', line) if not re.match(r'^\s*"[A-Za-z_][\w.-]*"\s*:', line) else line
        # The line below the letters is read as a space: "due date" is due_date.
        line = re.sub(r'^(\s*")([A-Za-z_][\w.-]*(?: [\w.-]+){1,5})(?="\s*:)', lambda m: m[1] + m[2].replace(' ', '_'), line)
        lines.append(line)
    # A closing brace that stands alone is easily read as a 3.
    for at, line in enumerate(lines[1:], 1):
        if re.fullmatch(r'\s*[3)J]\s*,?\s*', line) and re.search(r'"\s*:.*[^,{\[\s]\s*$|^\s*[}\]]\s*$', next((l for l in reversed(lines[:at]) if l.strip()), '')):
            lines[at] = re.sub(r'[3)J]', '}', line)
    return '\n'.join(line for line, _ in reopen(lines)) if alone else '\n'.join(lines)


def new_operation(name, page=None):
    return {'name': name, 'page': page, 'method': '', 'url': '', 'request': None, 'response': None, 'errorResponse': None,
            'headers': [], 'tables': {'request': [], 'response': []}, 'carried': [], 'warnings': [], 'pictures': []}
