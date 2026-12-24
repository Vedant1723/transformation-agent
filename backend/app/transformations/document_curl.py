"""cURL commands, the way documents, Postman and browsers write them: over many lines, for Windows, with pretty quotes, or with quotes lost.

find() gives every command of a text and where it stands. A command says for sure what a partner receives: method, address, headers and body.
"""
import re
from dataclasses import dataclass, field
from urllib.parse import unquote_plus

START = re.compile(r'(?<![\w./-])curl(?:\.exe)?[ \t]+(?=[-–—\'"“‘^$\\`{h/<]|[\w.-]+(?:\.\w+|:\d+)/|\n)', re.I)
_OPTION = re.compile(r'\s*(?:>[ \t]*)?(?:[-–—]{1,2}[A-Za-z]|[\'"]?https?://|[\'"]?\{\{|<<)')
_VALUED = set('XHdFubomAexTwcCDEKYyzrtPQU')
_LONG = {'request', 'url', 'header', 'data', 'data-raw', 'data-binary', 'data-ascii', 'data-urlencode', 'json', 'form', 'form-string', 'user', 'cookie', 'cookie-jar', 'output', 'max-time', 'connect-timeout', 'user-agent', 'cert', 'key',
         'cacert', 'capath', 'cert-type', 'key-type', 'pass', 'proxy', 'proxy-user', 'retry', 'retry-delay', 'retry-max-time', 'resolve', 'referer', 'write-out', 'upload-file', 'max-redirs', 'interface', 'limit-rate', 'ciphers', 'oauth2-bearer', 'aws-sigv4', 'variable', 'config', 'dump-header', 'range', 'tls-max'}
_DATA = {'d', 'data', 'data-raw', 'data-binary', 'data-ascii', 'data-urlencode', 'json'}
_FORM = {'F', 'form', 'form-string'}
_PAIR = {"'": "'", '"': '"', '‘': '’', '“': '”'}
_ADDRESS = re.compile(r'(?i)(?:https?://|\{\{?[\w .-]+\}\}?|\$\{?\w+\}?|<[\w .-]+>/|localhost\b|/\w|[\w-]+(?:\.[\w-]+)+(?:[:/?]|$))')
LONGEST = 1_000_000


@dataclass
class Command:
    start: int
    end: int
    method: str = ''
    url: str = ''
    headers: list = field(default_factory=list)  # [(name, value)]
    body: str = ''
    fields: dict | None = None  # A form: what stands in it, by name.


def _arguments(text, at):
    """(the arguments of a command, where it ends), or None when its quotes never close."""
    # A browser on Windows writes ^" for a quote and ^\^" for one inside.
    size, windows = min(len(text), at + LONGEST), '^"' in text[at:at + 600]
    prompt = bool(re.match(r'[^\n]*\n[ \t]*>[ \t]', text[at:at + 2000]))  # A terminal writes > before every line that goes on.
    out, now, quote, dollar, end = [], None, '', False, at
    i = at

    def value_waits():
        return bool(out) and now is None and bool(re.fullmatch(r'-(?:[A-Za-z]*[XHdFu])|--(?:request|url|header|data[\w-]*|json|form)', out[-1]))
    while i < size:
        char = text[i]
        if windows and char == '^' and not re.match(r'\^[ \t]*(?:\n|$)', text[i:i + 40]):
            i += 1
            if i >= size:
                break
            char = text[i]
        if quote:
            if prompt and char == '\n':
                now += '\n'
                i += 1 + len(re.match(r'[ \t]*(?:> ?)?', text[i + 1:i + 40])[0])
                continue
            if windows and char == '^' and text[i + 1:i + 2] == '\n':
                i += 1
                continue
            if char == '\\' and (quote == '"' or dollar):
                i += 1
                if windows and text[i:i + 1] == '^':
                    i += 1
                after = text[i:i + 1]
                if dollar:
                    code = re.match(r'u([0-9a-fA-F]{4})', text[i:i + 5])
                    now += chr(int(code[1], 16)) if code else {'n': '\n', 't': '\t', 'r': ''}.get(after, after if after in '\'"\\!' else '\\' + after)
                    i += 5 if code else 1
                else:
                    now += after if after in '"\\$`' else '' if after == '\n' else '\\' + after
                    i += 1
                continue
            if char == quote:
                follows = text[i + 1:i + 5]
                # An apostrophe in a name does not end the body: {"name": "O'Brien"}.
                if quote in "'’" and now[:1] in ('{', '[', '<') and not re.match(r"""\s|$|\\|[)|;^`,]|"'"'""", follows):
                    now += char
                else:
                    quote, dollar = '', False
                i += 1
                continue
            now += char
            i += 1
            continue
        if re.match(r'[\\^`](?:[ \t]*(?:\n|$)|(?=--[a-z]))', text[i:i + 40]):  # \--header: the line break was lost on the way.
            if now is not None:
                out.append(now)
                now = None
            i += len(re.match(r'[\\^`][ \t]*\n?', text[i:i + 40])[0])
            i += len(re.match(r'[ \t]*>[ \t]', text[i:i + 40])[0]) if re.match(r'[ \t]*>[ \t]', text[i:i + 40]) else 0
            end = i
            blank = re.match(r'[ \t]*\n(?=\s*(?:[-–—]{1,2}[A-Za-z]))', text[i:i + 80])  # A line that a document left empty between two of the command.
            i += len(blank[0]) if blank else 0
            continue
        if char == '\n':
            waits = value_waits()
            if now is not None:
                out.append(now)
                now, waits = None, False
                waits = value_waits()
            end = i
            if not waits and not _OPTION.match(text[i + 1:i + 80]):
                break
            i += 1 + (len(re.match(r'[ \t]*(?:>[ \t])?', text[i + 1:i + 40])[0]))
            continue
        if char in ' \t\r\xa0':
            if now is not None:
                out.append(now)
                now, end = None, i
            i += 1
            continue
        if now is None and (char in '|;' or char in '{[' and text[i:i + 2] != '{{' and out and not value_waits() or char == '\t' and not _OPTION.match(text[i + 1:i + 80]) or text.startswith(('&&', '2>', '> ', '&\n'), i)):
            end = i
            break
        here = re.match(r"<<-?\s*['\"]?(\w+)['\"]?[ \t]*\n", text[i:i + 60]) if char == '<' else None
        if here:
            close = re.compile(rf'(?m)^[ \t]*{re.escape(here[1])}[ \t]*$').search(text, i + here.end())
            if not close:
                return None
            out += ['--data', text[i + here.end():close.start()].strip()]
            i = end = close.end()
            continue
        if char == '$' and text[i + 1:i + 2] == "'":
            quote, dollar, now, i = "'", True, now or '', i + 2
            continue
        if char in _PAIR:
            quote, now, i = _PAIR[char], now or '', i + 1
            continue
        if char in '{[<' and now is None and value_waits():
            # A body whose quotes were lost: up to its last bracket, or its last tag.
            from app.transformations.document_payloads import balanced
            close = balanced(text, i) if char != '<' else next((m.end() for name in [re.match(r'<([\w:.-]+)', text[i:i + 200])] if name for m in [re.compile(rf'</{re.escape(name[1])}\s*>').search(text, i)] if m), None)
            if close:
                now, i = text[i:close], close
                continue
        if char == '\\' and i + 1 < size:
            i += 1
            char = text[i]
        now = (now or '') + char
        i += 1
    if quote:
        return None
    if now is not None:
        out.append(now)
        end = i
    elif i >= size:
        end = i
    return out, end


def _options(said):
    """[(option without its dashes, value)]. An address has the name ''."""
    found, i = [], 0
    while i < len(said):
        part = re.sub(r'^[–—]+(?=[A-Za-z])', lambda m: '--' if len(re.match(r'[A-Za-z-]*', said[i][m.end():])[0]) > 1 else '-', said[i])
        following = lambda: said[i + 1] if i + 1 < len(said) else ''
        if part.startswith('--') and len(part) > 2:
            name, sign, value = part[2:].partition('=')
            if sign or name not in _LONG:
                found.append((name, value))
            else:
                found.append((name, following()))
                i += 1
        elif part.startswith('-') and len(part) > 1:
            for place, letter in enumerate(part[1:], 2):
                if letter in _VALUED:
                    rest = part[place:]
                    found.append((letter, rest.removeprefix('=') if rest else following()))
                    i += 0 if rest else 1
                    break
                found.append((letter, ''))
        else:
            found.append(('', part))
        i += 1
    return found


def _pairs(text):
    found = {}
    for piece in re.sub(r'\s*\n\s*(?=&)', '', text.strip()).split('&'):
        key, sign, value = piece.partition('=')
        if key.strip():
            found.setdefault(unquote_plus(key.strip()), unquote_plus(value))
    return found


def _read(said, start, end):
    command, bodies, form, queried = Command(start, end), [], {}, False
    given = _options(said)
    for name, value in given:
        if name in ('X', 'request'):
            command.method = re.sub(r'[^A-Z]', '', value.upper())
        elif name in ('H', 'header'):
            key, _, held = value.partition(':')
            if re.fullmatch(r'[\w-]+', key.strip()):
                command.headers.append((key.strip(), re.sub(r'\s*\n\s*', ' ', held).strip()))
        elif name == 'url':
            command.url = command.url or value
        elif name in _FORM:
            key, _, held = value.partition('=')
            if key.strip():
                form[key.strip()] = '' if held[:1] in '@<' and held else re.sub(r';\s*(?:type|filename)=.*$', '', held).strip('"')
        elif name in _DATA:
            if name == 'json' and not any(k.lower() == 'content-type' for k, _ in command.headers):
                command.headers.append(('Content-Type', 'application/json'))
            if value.startswith('@'):
                continue
            if name == 'data-urlencode' and re.match(r'[\w.\[\]-]+=', value):
                form[value.partition('=')[0]] = value.partition('=')[2]
            elif value:
                bodies.append(value)
        elif name in ('G', 'get'):
            queried = True
        elif name == '' and (not command.url or not _ADDRESS.match(command.url)) and _ADDRESS.match(value):
            command.url = value
    command.url = re.split(r'\s+(?:\\|--?[A-Za-z])', re.sub(r'\s*\n\s*', '', command.url))[0].strip(' \'"')
    body = bodies[0] if len(bodies) == 1 else '&'.join(bodies)
    if body and not re.match(r'\s*[{\[<]', body) and re.match(r'\s*[\w.\[\]%-]+=', body) and not re.match(r'\s*\d{1,3}=[^&\n]*\n', body):
        form, body = {**_pairs(body), **form}, ''
    if len(form) == 1 and re.match(r'\s*\{\s*"', next(iter(form.values()))):
        form, body = {}, next(iter(form.values()))  # data={"title": …}: a form around the message.
    asked = any(name in _DATA | _FORM for name, _ in given)
    if queried and form:
        command.url += ('&' if '?' in command.url else '?') + '&'.join(f'{key}={value}' for key, value in form.items())
        form = {}
    command.body, command.fields = body, form or None
    command.method = command.method or ('GET' if queried or not asked else 'POST')
    return command


def find(text):
    """Every command of a text, in its order."""
    found, at = [], 0
    if 'curl' not in text and 'CURL' not in text and 'cURL' not in text and 'Curl' not in text:
        return found
    left = 3 * len(text) + 200_000  # Signs that may be looked at. Thousands of quotes that nothing closes would each be followed to the end.
    while left > 0:
        begin = START.search(text, at)
        if not begin:
            break
        read = _arguments(text, begin.end())
        at = begin.end()
        left -= read[1] - begin.end() if read else min(len(text) - begin.end(), LONGEST)
        if not read or not read[0]:
            continue
        command = _read(read[0], begin.start(), read[1])
        if command.url and _ADDRESS.match(command.url) or command.body and command.headers:
            line = re.compile(r'(?:^|(?<=\n))[ \t]*[$#>%][ \t]*$').search(text, max(begin.start() - 20, 0), begin.start())
            command.start = line.start() if line else command.start
            found.append(command)
            at = max(read[1], at)
        else:
            line = text.find('\n', at)
            at = line if line > 0 else len(text)
    return found


def is_id(part):
    """Whether a part of an address is a value, T1 or 254700000001, and no word of it."""
    return bool(re.fullmatch(r'(?=[\w.+-]*\d)[\w.+-]{2,80}', part)) and not re.fullmatch(r'(?i)v\d+(?:[._]\d+)*|[a-z]+[.-]?v\d|[a-z0-9]*[a-z]{3,}\d?', part)


def written_id(url):
    """{'id': 'TX-1001'} of /payments/TX-1001/status: a command has a real value where the address of the API has a place for one."""
    path = re.sub(r'^(?:https?://[^/]+|\{\{?[^}]*\}\}?|\$\{?\w+\}?|<[^>]*>)', '', (url or '').partition('?')[0])
    parts = [part for part in path.split('/')[2:] if is_id(part)]
    return {'id': parts[-1]} if parts else {}
