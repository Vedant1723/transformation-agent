"""What a live FreeMarker template maps: which input field fills each output field.

The template is read, not run, so this needs no renderer and no sample values. Every ${...} is replaced by a marker, conditions
and lists are written out once, and the text that is left is read as the JSON, XML or ISO output. The marker in an output field
then says which input the template puts there.

Only names leave this module: no values, no fixed texts and no template text.
"""
import re

from lxml import etree

from app.transformations import http_status
from app.transformations.request_context import without
from app.transformations.template_corrections import correct_bare_references
from app.transformations.workbench import path_name

# Part of a template's fingerprint: raise it when reading improves, and templates that did not change are read again.
VERSION = 10
MAX_TEMPLATE = 300_000
MAX_WRITTEN = 1_000_000
MAX_VARIANTS = 4
MAX_DEPTH = 40

# Private-use characters: allowed in JSON and XML text, and never part of a real template.
OPEN, CLOSE = '\ue000', '\ue001'
MARKER = re.compile(OPEN + r'(\d+)' + CLOSE)
# With places=True: what follows stands at this position in the template.
AT, TA = '\ue002', '\ue003'
PLACE = re.compile(AT + r'(\d+)' + TA)


class Unreadable(ValueError):
    """The template uses something this reader does not follow. The message says what."""


class TooDeep(Unreadable):
    pass


class NoFields(Unreadable):
    """It was understood, and there is nothing in it to learn from. The message is the whole reason."""


PASSED_ON = 'Passes its input on as it is'
PLAIN_TEXT = 'Writes plain text, not fields'


# ------------------------------------------------------------------ splitting the text

NEXT = re.compile(r'<#--|<[#@]|</[#@]|[$#]\{')
TAG = re.compile(r'[\w.$-]+')


def _string_end(text, at):
    """The position after the text in quotes that starts here. In r"..." a backslash is an ordinary character."""
    raw = text[at - 1:at] == 'r' and not re.match(r'\w', text[at - 2:at - 1] or ' ')
    i = at + 1
    while i < len(text):
        if text[i] == '\\' and not raw:
            i += 2
        elif text[i] == text[at]:
            return i + 1
        else:
            i += 1
    raise Unreadable('a text in quotes is not closed')


def _code_end(text, at, closing):
    """Where the closing character is, outside quotes and brackets."""
    depth = 0
    while at < len(text):
        char = text[at]
        if char in '"\'':
            at = _string_end(text, at)
            continue
        if char in '([{':
            depth += 1
        elif depth and char in ')]}':
            depth -= 1
        elif not depth and char == closing:
            return at
        at += 1
    raise Unreadable('a tag or ${ is not closed')


def _pieces(text):
    """('text', it), ('out', expression), ('open', name, parameters) and ('close', name), in order, each with where it starts and ends. Macros are named @name."""
    found, at = [], 0
    while True:
        match = NEXT.search(text, at)
        if not match:
            break
        start = match.start()
        if start > at:
            found.append(('text', text[at:start], at, start))
        what = match[0]
        if what == '<#--':
            end = text.find('-->', start)
            at = len(text) if end < 0 else end + 3
        elif what in ('${', '#{'):
            end = _code_end(text, start + 2, '}')
            code = text[start + 2:end]
            # #{amount; m2M2} carries a number format.
            found.append(('out', code.split(';')[0] if what == '#{' else code, start, end + 1))
            at = end + 1
        else:
            name = TAG.match(text, match.end())
            if not name:
                found.append(('text', what, start, match.end()))
                at = match.end()
                continue
            label = ('@' if '@' in what else '') + name[0]
            if what.startswith('</'):
                end = text.find('>', name.end())
                at = len(text) if end < 0 else end + 1
                found.append(('close', label, start, at))
                continue
            end = _code_end(text, name.end(), '>')
            code = text[name.end():end].strip()
            at = end + 1
            if label == 'noparse':
                stop = text.find('</#noparse', at)
                stop = len(text) if stop < 0 else stop
                found.append(('text', text[at:stop], at, stop))
                after = text.find('>', stop)
                at = len(text) if after < 0 else after + 1
                continue
            alone = code.endswith('/')
            found.append(('open', label, code[:-1].strip() if alone else code, start, at))
            if alone and label.startswith('@'):
                found.append(('close', label, start, at))
    if at < len(text):
        found.append(('text', text[at:], at, len(text)))
    return found


# ------------------------------------------------------------------ structure

WRAPPERS = ('compress', 'escape', 'noescape', 'autoesc', 'noautoesc', 'outputformat')


class _Tree:
    """The pieces as nested nodes. Only what can write output or set a variable is kept."""

    def __init__(self, pieces):
        self.pieces, self.at = pieces, 0

    def inside(self, *ends):
        """Everything up to one of these pieces. That piece is left for the caller."""
        found = []
        while self.at < len(self.pieces):
            piece = self.pieces[self.at]
            if piece[0] in ('text', 'out'):
                found.append(piece)
                self.at += 1
                continue
            if piece[:2] in ends:
                return found
            self.at += 1
            if piece[0] == 'open':
                node = self.block(piece[1], piece[2], piece[3])
                if node:
                    found.append(node)
        if ends:
            raise Unreadable(f'<#{ends[-1][1].lstrip("@")}> is not closed')
        return found

    def body(self, name):
        found = self.inside(('close', name))
        self.at += 1
        return found

    def block(self, name, code, start=0):
        if name == 'if':
            branches = []
            while True:
                branches.append((code, self.inside(('open', 'elseif'), ('open', 'else'), ('close', 'if'))))
                piece = self.pieces[self.at]
                self.at += 1
                if piece[0] == 'close':
                    return 'if', branches
                code = piece[2] if piece[1] == 'elseif' else None
        if name in ('list', 'foreach'):
            if name == 'foreach':
                each = re.match(r'(\w+)\s+in\s+(.*)$', code, re.S)
                code = f'{each[2]} as {each[1]}' if each else code
            body = []
            while True:
                body += self.inside(('open', 'sep'), ('open', 'else'), ('close', name))
                piece = self.pieces[self.at]
                self.at += 1
                if piece[0] == 'close':
                    return 'list', code, body
                # What goes between items, or is written for an empty list, is not a field.
                self.inside(('close', 'sep'), ('open', 'else'), ('close', name))
                if self.pieces[self.at][:2] == ('close', 'sep'):
                    self.at += 1
        if name == 'items':
            return 'items', code, self.body(name)
        if name == 'switch':
            self.inside(('open', 'case'), ('open', 'default'), ('close', name))
            cases = []
            while True:
                piece = self.pieces[self.at]
                self.at += 1
                if piece[0] == 'close':
                    return 'if', cases or [(None, [])]
                cases.append((code, self.inside(('open', 'case'), ('open', 'default'), ('close', name))))
        if name in ('assign', 'global', 'local'):
            return ('assign', code) if _assignments(code) else ('capture', code.split(' ')[0], self.body(name))
        if name in ('macro', 'function'):
            return name, code, self.body(name)
        if name == 'attempt':
            tried = self.inside(('open', 'recover'), ('close', name))
            self.inside(('close', name))
            self.at += 1
            return 'group', tried
        if name in WRAPPERS:
            return 'group', self.body(name)
        if name.startswith('@'):
            return 'call', name[1:], code, self.body(name), start, self.pieces[self.at - 1][3]
        if name == 'nested':
            return 'nested',
        if name in ('include', 'import'):
            return 'elsewhere',
        if name == 'return':
            return 'return', code
        return None  # setting, ftl, stop, t, break and the like write nothing.


# ------------------------------------------------------------------ expressions

TOKEN = re.compile(r'''\s+|r"[^"]*"|r'[^']*'|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\d+(?:\.\d+)?'''
                   r'''|(?:[^\W\d]|[@$]|\\[-.:#])(?:[\w@$]|\\[-.:#])*|\?\?|\.\.[<!*]?|&&|\|\||[=!<>]=|->|.''', re.S)
NAME = re.compile(r'(?:[^\W\d]|[@$]|\\[-.:#])')
# Only change how a value is written.
FORMATS = set('string json_string js_string j_string c cn number boolean trim xml xhtml html rtf url url_path esc no_esc upper_case lower_case cap_first uncap_first capitalize '
              'round floor ceiling abs long int double float short byte eval date time datetime datetime_if_unknown iso_utc iso_local has_api api size length'.split())
# Ask something about a value instead of giving it.
TESTS = set('has_content exists is_string is_number is_boolean is_hash is_hash_ex is_sequence is_enumerable is_date is_method is_node contains starts_with ends_with seq_contains matches_any '
            'index_of last_index_of seq_index_of is_first is_last has_next is_even_item is_odd_item index counter'.split())
# Take something else out of a value: the amount in a message is not the message.
TAKES = set('matches groups split word_list keep_after keep_after_last keep_before keep_before_last keys values chunk join min max'.split())
SELECTS = ('filter', 'take_while', 'drop_while', 'map', 'sort_by')
WORDS = {'true': False, 'false': False, 'null': False, 'as': False, 'in': False, 'using': False, 'gt': True, 'gte': True, 'lt': True, 'lte': True}
NO_PATH = {'child::node()', '*', '/*', '.', '/'}
# JsonUtils.toJson(...), getJsonString(...) and the like write a whole object. getJsonAsMap(...) reads one.
WRITES_OBJECT = re.compile(r'(?i)(?:to|as|write|get)?_?(?:json|xml)_?(?:string|str|text)?|stringify|serialize|(?:map|object|list|bean)_?to_?(?:json|xml)(?:_?string)?')


class Value:
    """What an expression gives: the input fields it reads and how it uses them.

    how: direct, changed (one field, altered), taken (cut out of a field), combined, conditional, passed (a whole object), fixed or unknown.
    """
    __slots__ = ('paths', 'how', 'text')

    def __init__(self, paths=(), how='fixed', text=None):
        self.paths, self.how, self.text = list(paths), how, text


INPUT = Value([()], 'direct')
UNKNOWN = Value((), 'unknown')
INDEX = Value((), 'fixed')  # i in <#list 0..5 as i>


def _tokens(code):
    return [t for t in TOKEN.findall(code) if not t.isspace()]


def _quoted(token):
    return token[0] in '"\'' or token[:2] in ('r"', "r'")


def _unquoted(token):
    if token[0] == 'r':
        return token[2:-1]
    return re.sub(r'\\(.)', lambda m: {'n': '\n', 't': '\t', 'r': '\r', 'l': '<', 'g': '>', 'a': '&'}.get(m[1], m[1]), token[1:-1])


def _closing(tokens, at):
    """The index of the bracket that closes the one here."""
    depth = 0
    for i in range(at, len(tokens)):
        if tokens[i] in ('(', '[', '{'):
            depth += 1
        elif tokens[i] in (')', ']', '}'):
            depth -= 1
            if not depth:
                return i
    raise Unreadable('a bracket is not closed')


STEP = re.compile(r'\s*([\w@$]+|"[^"]*")\s*(?:(\+\+|--)|([-+*/%])=(?!=)(.+))$', re.S)


def _assignments(code):
    """[(name, expression)] of <#assign a = 1 b = 2>; nothing when it captures a block."""
    step = STEP.match(code.rstrip())
    if step:  # n++ and total += x
        name = step[1].strip('"')
        return [(name, f'{name} {step[3] or step[2][0]} ({step[4] or 1})')]
    tokens, depth, starts = _tokens(code), 0, []
    positions = [(match.start(), match.end()) for match in TOKEN.finditer(code) if not match[0].isspace()]
    for i, token in enumerate(tokens):
        if token in ('(', '[', '{'):
            depth += 1
        elif token in (')', ']', '}'):
            depth -= 1
        elif token == '=' and not depth and i and (NAME.match(tokens[i - 1]) or _quoted(tokens[i - 1])) and (i == 1 or tokens[i - 2] not in ('?', '.', '+', '-', '*', '/', '!', '&&', '||', '==')):
            starts.append(i)
    found = []
    for n, i in enumerate(starts):
        end = positions[starts[n + 1] - 1][0] if n + 1 < len(starts) else len(code)
        name = tokens[i - 1]
        found.append((_unquoted(name) if _quoted(name) else name, code[positions[i][1]:end].strip().rstrip(',')))
    return found


def _is_index(tokens, env):
    """i, i + 1, item_index or item?index: some position in a list."""
    if len(tokens) > 2 and tokens[-2:] == ['?', 'index']:
        return True
    return bool(tokens) and all(t.isdigit() or t in ('+', '-') or t.endswith('_index') or env.get(t) is INDEX for t in tokens)


def _reference(tokens, at, env):
    """(parts, next position, is it a call) of body.a["b"][0].c. A part that is worked out at run time is None."""
    parts, i = [], at + 1
    while i < len(tokens):
        if tokens[i] == '.' and i + 1 < len(tokens) and (NAME.match(tokens[i + 1]) or tokens[i + 1] in ('*', '**')):
            parts.append(re.sub(r'\\(.)', r'\1', tokens[i + 1]) if tokens[i + 1][0] != '*' else None)
            i += 2
        elif tokens[i] == '[':
            end = _closing(tokens, i)
            inner = tokens[i + 1:end]
            if len(inner) == 1 and _quoted(inner[0]):
                key = _unquoted(inner[0])
                if key not in NO_PATH:
                    parts.append(key)
            else:
                parts.append(int(inner[0]) if len(inner) == 1 and inner[0].isdigit() else 0 if _is_index(inner, env) else None)
            i = end + 1
        else:
            break
    return parts, i, i < len(tokens) and tokens[i] == '('


def _read(code, env, free=False):
    """The Value of an expression. `free`: names that are not variables are fields of the input."""
    tokens = _tokens(code)
    if len(tokens) == 1 and (_quoted(tokens[0]) and '${' not in tokens[0] or re.fullmatch(r'[\d.]+', tokens[0])):
        return Value((), 'fixed', _unquoted(tokens[0]) if _quoted(tokens[0]) else tokens[0])
    if len(tokens) == 1 and tokens[0] in env:
        return env[tokens[0]]
    own = {t for t, after in zip(tokens, tokens[1:]) if after == '->'}  # x in ?filter(x -> x.active)
    found, asked, chosen, passed = [], [], False, False
    plain, taken, tested, unknown, evaluated = True, False, False, False, False
    default, i = False, 0
    while i < len(tokens):
        token, before = tokens[i], tokens[i - 1] if i else ''
        as_default, default = default, default and token == '('
        i += 1
        if _quoted(token):
            for inner in re.findall(r'\$\{([^{}]*)\}', token) if token[0] != 'r' else ():
                value = _read(inner, env, free)
                found += value.paths
                plain = False
        elif NAME.match(token):
            if before == '?':
                if token in ('then', 'switch'):
                    # What comes before only decides; the values are in the brackets.
                    found, asked, chosen, plain, taken, tested, unknown = [], asked + found, True, True, False, False, False
                elif token in SELECTS and i < len(tokens) and tokens[i] == '(':
                    # Which items to keep, in ?filter(x -> x.active), says nothing about where they go.
                    plain, taken, i = False, taken or token == 'map', _closing(tokens, i) + 1
                elif token in TESTS:
                    tested = True
                elif token in ('first', 'last'):
                    if len(found) == 1 and not taken:
                        found[0] = found[0] + (0,)  # Which item it is does not change what the field means.
                    else:
                        taken = True
                elif token in TAKES:
                    taken = True
                elif token not in FORMATS:
                    plain = False
                evaluated = evaluated or token in ('eval', 'interpret')
                continue
            if before == '.' and i > 2:
                # (body.request!{}).msisdn goes on from the brackets.
                if len(found) == 1 and tokens[i - 3] in (')', ']', '!', 'first', 'last'):
                    parts, i, _ = _reference(tokens, i - 1, env)
                    found[0] = found[0] + (token, *parts)
                    unknown = unknown or None in parts
                continue
            if before == '.':
                # .now and the like are made at run time; .vars and .data_model hold what the reader cannot see.
                unknown = unknown or token in ('data_model', 'vars', 'globals', 'locals', 'main')
                continue
            if token in WORDS:
                tested = tested or WORDS[token]
                continue
            parts, i, call = _reference(tokens, i - 1, env)
            if token in own:
                continue
            value = env.get(token)
            if call and parts and parts[-1] == 'get' and i + 2 < len(tokens) and _quoted(tokens[i + 1]) and tokens[i + 2] == ')':
                parts, i, call = parts[:-1] + [_unquoted(tokens[i + 1])], i + 3, False
            if value is None:
                if call:
                    plain = False  # A helper such as DateUtils.format(...): what it is given is read next.
                    passed = passed or WRITES_OBJECT.fullmatch(str(parts[-1] if parts else token)) is not None or token in env.get('#printers', ())
                    # A function of the template that is given a name, as in pick(body.txn, "ref"), can take any field out of what it gets.
                    unknown = unknown or token in env.get('#functions', ()) and any(_quoted(t) and re.fullmatch(r'[A-Za-z_][\w.]*', _unquoted(t)) for t in tokens[i:_closing(tokens, i)])
                elif free:
                    found.append((token, *parts))
                else:
                    unknown = True
                continue
            if call:
                parts, plain = parts[:-1], False
            if value.how == 'fixed' or value.text is not None:
                plain = plain and value.how == 'fixed'
                continue
            if value.how == 'conditional':
                tested = True
            if value.how == 'unknown':
                unknown = True
            if value.how == 'changed':
                plain = False
            if value.how == 'taken':
                taken = True
            passed = passed or value.how == 'passed'
            if parts and len(value.paths) != 1:
                unknown = True
                continue
            paths = [path + tuple(parts) for path in value.paths]
            if any(None in path for path in paths):
                unknown = True
                continue
            if not as_default:  # In a!b, b only stands in when a is missing.
                found += paths
        elif token == '[' and before == ')' and len(found) == 1 and not taken:
            # (body.items![])[0] and body.items?filter(...)[0] go on from the brackets.
            end = _closing(tokens, i - 1)
            inner = tokens[i:end]
            if len(inner) == 1 and _quoted(inner[0]):
                found[0] = found[0] + (_unquoted(inner[0]),)
            elif _is_index(inner, env):
                found[0] = found[0] + (0,)
            else:
                unknown = True
            i = end + 1
        elif token == '!':
            if before and (before in (')', ']') or NAME.match(before) or _quoted(before)) and before not in WORDS:
                default = True
            elif i < len(tokens) and tokens[i] != '=':
                tested = True
        elif token in ('==', '!=', '<=', '>=', '<', '>', '&&', '||', '??', '='):
            tested = True
        elif token in ('+', '-', '*', '/', '%'):
            plain = False
        elif token.startswith('..'):
            taken = True
    found = list(dict.fromkeys(found))
    if len(found) > 1 and chosen and found[0] in asked:
        found = found[:1]  # a?has_content?then(a, b): b only stands in for a.
    if tested or chosen and len(found) != 1:
        return Value(found, 'conditional')
    if len(found) > 1:
        return Value(found, 'combined')
    if unknown:
        return Value(found, 'unknown')
    if not found:
        return Value((), 'unknown' if evaluated else 'fixed')
    return Value(found, 'passed' if passed else 'taken' if taken else 'direct' if plain else 'changed')


# ------------------------------------------------------------------ writing the output once

def _placed(text, start):
    """The text with its position in front, and behind every > too, because the content of an XML element starts there."""
    return f'{AT}{start}{TA}' + re.sub('>', lambda m: f'>{AT}{start + m.end()}{TA}', text)


class _Writer:
    """The output with a marker for every value. `choice` says which branch of each condition is written."""

    def __init__(self, env, macros, free, places=False):
        self.env, self.macros, self.free = env, macros, free
        self.values, self.size, self.partly, self.running = [], 0, False, ()
        # For every value: where its ${...} stands, what is in it, and which variables exist there.
        self.places, self.origins, self.calls = places, [], {}

    def read(self, code):
        return _read(code, self.env, self.free)

    def mark(self, value, origin=None):
        self.values.append(value)
        if self.places:
            self.origins.append(origin and (*origin, dict(self.env), False))
        return f'{OPEN}{len(self.values) - 1}{CLOSE}'

    def write(self, nodes, choice, depth=0, nested=None):
        if depth > MAX_DEPTH:
            raise TooDeep('its conditions or macros are nested too deeply')
        out = []
        for node in nodes:
            kind = node[0]
            if kind == 'text':
                out.append(_placed(node[1], node[2]) if self.places else node[1])
            elif kind == 'out':
                value = self.read(node[1])
                out.append(self.mark(value, (node[2], node[3], node[1])) if value.text is None else value.text)
            elif kind == 'if':
                branch = node[1][min(choice, len(node[1]) - 1)]
                out.append(self.write(branch[1], choice, depth + 1, nested))
            elif kind == 'group':
                out.append(self.write(node[1], choice, depth + 1, nested))
            elif kind == 'list':
                out.append(self.list(node[1], node[2], choice, depth, nested))
            elif kind == 'items':
                found = re.match(r'as\s+(\w+)', node[1])
                out.append(self.each(found[1] if found else '', self.env.get('#items', UNKNOWN), node[2], choice, depth, nested))
            elif kind == 'assign':
                for name, code in _assignments(node[1]):
                    self.env[name] = self.assigned(code)
            elif kind == 'capture':
                self.env[node[1]] = Value((), 'fixed', self.write(node[2], choice, depth + 1, nested))
            elif kind == 'macro':
                self.macros[_macro(node[1])[0]] = (_macro(node[1])[1], node[2])
                if _prints_any(node):
                    self.env['#printers'] = self.env.get('#printers', frozenset()) | {_macro(node[1])[0]}
            elif kind == 'call':
                out.append(self.call(node, choice, depth, nested))
            elif kind == 'nested' and nested:
                # What stands between <@m> and </@m> belongs to where it was written, not to the macro.
                inner, around, running = nested
                here, self.running = self.running, running
                out.append(self.write(inner, choice, depth + 1, around))
                self.running = here
            elif kind == 'elsewhere':
                self.partly = True
        text = ''.join(out)
        self.size += len(text)
        if self.size > MAX_WRITTEN:
            raise Unreadable('it writes too much')
        return text

    def assigned(self, code):
        value = self.read(code)
        tokens = _tokens(code)
        # JsonUtils.getJsonAsMap(input), xml['child::node()'] and body + {"request": body} are all the input itself.
        if value.paths and value.paths[0] == () and (len(value.paths) == 1 or '+' in tokens):
            return INPUT
        # A list that is only filtered or sorted still holds the same items.
        if value.how == 'changed' and len(value.paths) == 1 and re.search(r'\?(?:filter|sort|sort_by|reverse|drop_while|take_while)\b', code):
            return Value(value.paths, 'direct')
        return value

    def at_call(self, text, first, last, arguments):
        """What <@text value=body.a/> writes stands where it is called, when that is one value. Its field is changed there, not in the macro."""
        plain = PLACE.sub('', text)
        if not re.fullmatch(r'\s*(?:"(?:\\.|[^"\\])*"|[^\s{}\[\]:,"<>]+|[^<>{}"]*)\s*', plain):
            return text
        for n in map(int, MARKER.findall(plain)):
            code = arguments.get(id(self.values[n]))
            self.origins[n] = self.origins[n] and (first, last, code or self.origins[n][2], self.env, code is not None)
        self.calls[first] = last
        return f'{AT}{first}{TA}{plain}{AT}{last}{TA}'

    def list(self, code, body, choice, depth, nested):
        found = re.match(r'(.*\S)\s+as\s+(\w+)(?:\s*,\s*(\w+))?$', code, re.S)
        value = self.assigned(found[1] if found else code)
        if found and found[3]:
            # <#list map as name, value>: the names are only known at run time.
            before = self.env.get(found[2])
            self.env[found[2]] = UNKNOWN
            text = self.each(found[3], UNKNOWN, body, choice, depth, nested)
            self.restore(found[2], before)
            return text
        if not found:
            before = self.env.get('#items')
            self.env['#items'] = value
            text = self.write(body, choice, depth + 1, nested)
            self.restore('#items', before)
            return text
        return self.each(found[2], value, body, choice, depth, nested, '..' in found[1])

    def each(self, name, value, body, choice, depth, nested, counted=False):
        if value.how == 'direct' and len(value.paths) == 1:
            value = Value([value.paths[0] + (0,)], 'direct')
        elif counted:
            value = INDEX  # <#list 0..<body.items?size as i>
        elif value.how not in ('taken', 'fixed'):
            value = UNKNOWN
        elif value.how == 'fixed':
            value = INDEX if counted else Value((), 'fixed')
        before = self.env.get(name)
        self.env[name] = value
        text = self.write(body, choice, depth + 1, nested)
        self.restore(name, before)
        return text

    def restore(self, name, before):
        if before is None:
            self.env.pop(name, None)
        else:
            self.env[name] = before

    def call(self, node, choice, depth, around):
        _, name, code, inner, first, last = node
        if name not in self.macros:
            self.partly = True
            return ''
        if name in self.running:
            # It calls itself to print a whole object, whose names are only known when it runs.
            self.partly = True
            return self.mark(UNKNOWN)
        names, body = self.macros[name]
        given = {n: self.read(c) for n, c in _assignments(code)}
        if not given and code:
            given = {names[0]: self.read(code)} if len(names) == 1 else {}
            self.partly = self.partly or not given
        before = {n: self.env.get(n) for n in names}
        self.env.update({n: given.get(n, UNKNOWN if n not in given and not given else Value((), 'fixed', '')) for n in names})
        outside, self.running = self.running, (*self.running, name)
        if name in self.env.get('#printers', ()):
            self.partly = True
            whole = [v for v in given.values() if v.paths and v.how in ('direct', 'changed', 'passed')]
            text = self.mark(Value(whole[0].paths, 'passed') if whole else UNKNOWN)
        else:
            text = self.write(body, choice, depth + 1, (inner, around, outside))
            if self.places and not outside:
                text = self.at_call(text, first, last, {id(given[n]): c for n, c in _assignments(code) if n in given} or {id(v): code for v in given.values()})
        self.running = outside
        for n, value in before.items():
            self.restore(n, value)
        return text


def _prints_any(node):
    """Does this macro or function print whatever object it is given: it asks what kind of value it has, and calls itself for what is inside?"""
    name, asks, itself = _macro(node[1])[0], False, False
    todo = list(node[2])
    while todo:
        kind, *rest = todo.pop()
        codes = [code or '' for code, _ in rest[0]] if kind == 'if' else [part for part in rest if isinstance(part, str)]
        asks = asks or any(re.search(r'\?is_(?:hash|hash_ex|sequence|enumerable|collection)\b', code) for code in codes)
        itself = itself or kind == 'call' and rest[0] == name or any(re.search(rf'\b{re.escape(name)}\s*\(', code) for code in codes)
        for part in rest:
            if isinstance(part, list):
                todo += [n for _, body in part for n in body] if kind == 'if' else part
    return asks and itself


def _macro(code):
    """(name, parameter names) of <#macro field name value="">."""
    tokens = _tokens(code)
    names, i = [], 1
    while i < len(tokens):
        if tokens[i] == '=':
            i += 2
        else:
            if NAME.match(tokens[i]):
                names.append(tokens[i])
            i += 1
    return (tokens[0] if tokens else ''), names


# ------------------------------------------------------------------ reading what was written

JSON = re.compile(r'''\s+|\ue002\d+\ue003|//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[{}\[\]:,]|[^\s{}\[\]:,"]+''', re.S)


def _json_leaves(text, spans=None, holders=None):
    """([(path, text)], is it complete) of JSON output. `spans` gets, for each of them, where the key and the value start and end. Missing and extra commas are fine: conditions leave those behind. So are comments and single quotes.

    `holders` gets every object and list: (path, its bracket, where its key is, where its brackets are, how many things are in it)."""
    tokens, where, at = [], [], 0
    while at < len(text):
        match = JSON.match(text, at)
        if not match:
            raise Unreadable('its output is not JSON')
        if not match[0].isspace() and match[0][:2] not in ('//', '/*') and match[0][0] != AT:
            tokens.append(match[0])
            where.append(match.span())
        at = match.end()
    found, at, whole = [], 0, True

    def peek(ahead=0):
        return tokens[at + ahead] if at + ahead < len(tokens) else ''

    def plain(token):
        return bool(token) and token not in '{}[]:,'

    def value(path, key_at=None):
        nonlocal at, whole
        if len(path) > 40:
            raise Unreadable('its output is nested too deeply')
        token = peek()
        at += 1
        if token in ('{', '['):
            index, closing, opened = 0, '}' if token == '{' else ']', at - 1
            while True:
                while peek() == ',':
                    at += 1
                if not peek():
                    # What closes it is written by a condition that goes the other way.
                    if not found:
                        raise Unreadable('its output is not complete JSON')
                    whole = False
                    return
                if peek() == closing:
                    at += 1
                    if holders is not None:
                        holders.append((path, token, where[key_at] if key_at is not None else None, where[opened], where[at - 1], index))
                    return
                if token == '{':
                    key = peek()
                    if not plain(key) or peek(1) != ':':
                        raise Unreadable('its output is not JSON')
                    at += 2
                    key = PLACE.sub('', key) if spans is not None else key
                    value(path + (key[1:-1] if key[0] in '"\'' else key,), at - 2)
                    index += 1
                else:
                    value(path + (index,))
                    index += 1
        elif plain(token):
            texts, first = [token], at - 1
            # Two conditions can each write the same value: "a": <#if x>1</#if><#if !x>null</#if>.
            while plain(peek()) and peek(1) != ':':
                texts.append(peek())
                at += 1
            found.append((path, next((t for t in texts if OPEN in t), token)))
            if spans is not None:
                spans.append((where[key_at] if key_at is not None else None, (where[first][0], where[at - 1][1])))
        else:
            raise Unreadable('its output is not JSON')

    if tokens:
        value(())
    return found, whole and at >= len(tokens)


def _xml_leaves(text):
    """([(path, text)], is it well-formed) of XML output, with the names that a sample of the same document has."""
    # The declaration can name another encoding than the one this text now has.
    text = re.sub(r'^\s*<\?xml[^>]*\?>', '', text).strip()
    if '<!DOCTYPE' in text[:2000].upper():
        raise Unreadable('its output has a DOCTYPE')
    options = dict(resolve_entities=False, no_network=True, remove_comments=True, remove_pis=True)
    whole = True
    try:
        root = etree.fromstring(text.encode(), etree.XMLParser(**options))
    except etree.XMLSyntaxError:
        whole = False
        try:
            root = etree.fromstring(text.encode(), etree.XMLParser(recover=True, **options))
        except etree.XMLSyntaxError:
            root = None
    if root is None:
        raise Unreadable('its output is not XML')
    found = []

    def walk(node, path):
        children = [child for child in node if isinstance(child.tag, str)]
        if not children:
            found.append((path, node.text or ''))
            return
        names = [_element(child.tag) for child in children]
        seen = {}
        for child, name in zip(children, names):
            step = (name,)
            if names.count(name) > 1:
                step += (seen.get(name, 0),)
                seen[name] = seen.get(name, 0) + 1
            walk(child, path + step)

    walk(root, (_element(root.tag),))
    return found, whole


def _element(tag):
    """A prefix without its namespace is dropped; {namespace}name stays, as in a parsed sample."""
    return tag if tag.startswith('{') else tag.split(':')[-1]


def _iso_leaves(text):
    found = []
    for line in text.splitlines():
        if line.strip():
            key, equals, value = line.partition('=')
            if not equals or not key.strip().isdigit():
                raise Unreadable('its output is not field=value lines')
            found.append(((key.strip(),), value))
    return found


PAIR = re.compile(r'\s*([A-Za-z_][\w.-]*(?:\[\w*\])*)\s*=(.*)', re.S)


def _form_leaves(text):
    """[(path, text)] of a=1&b=2, also with a pair on each line or behind an address. Nothing when it is something else."""
    text = re.sub(r'^\s*(?:(?:https?:/)?/[^\s?]*)?\?', '', text.replace('&amp;', '&'))
    holds = re.fullmatch(r'\s*([A-Za-z_][\w.-]*)\s*=\s*([{\[].*)', text, re.S)
    if holds:  # data={"a": 1}
        return [((holds[1], *path), value) for path, value in _json_leaves(holds[2])[0]]
    pairs = [PAIR.fullmatch(pair) for pair in re.split(r'[&\n]', text) if pair.strip()]
    return [((pair[1],), pair[2].strip()) for pair in pairs] if all(pairs) else []


def _leaves(text, fmt):
    """(format, leaves, is it whole). The text itself says more about the format than the template's type does."""
    start = text.lstrip()[:1]
    if start == '<':
        return ('XML', *_xml_leaves(text))
    if start in ('{', '['):
        found, whole = _json_leaves(text)
        return 'JSON', found, whole and start == '{'
    if not start:
        return fmt, [], True
    if fmt == 'ISO' or all(line.partition('=')[0].strip().isdigit() for line in text.splitlines() if line.strip()):
        return 'ISO', _iso_leaves(text), True
    pairs = _form_leaves(text)
    if pairs:
        return 'FORM', pairs, True
    if fmt == 'XML' and '<' in text:
        return ('XML', *_xml_leaves(text[text.index('<'):]))
    if '{' in text or '<' in text:
        raise Unreadable(f'its output is not {fmt}')
    raise NoFields(PLAIN_TEXT)


def fields_in(text, fmt):
    """(format, {field name: (shape, text)}) of real output, with the names that read_template uses. Raises Unreadable."""
    fmt, found, _ = _leaves(text, fmt)
    return fmt, {_target(path): (path_name(tuple('*' if isinstance(p, int) else p for p in path)), value.strip('"')) for path, value in found if _target(path)}


# ------------------------------------------------------------------ the result

HEADERS = ('headers', 'header', 'inputHeaders')
PROPERTIES = ('addProps', 'additionalProperties')
WHOLE = ((), ('request',), ('inputRequest',))


# “response message” and “resp.code” are names too, although there is a space or a dot in them.
SPACED = re.compile(r'[A-Za-z][\w-]*(?:[ .][\w-]+){1,5}')


ROOT = '_root'


def _source(path, direction):
    """The name the workbench uses for an input field, or None when it cannot be mapped."""
    parts = [_local(p) if isinstance(p, str) else p for p in path]
    if direction != 'REQUEST' and len(parts) == 2 and parts[0] in PROPERTIES and parts[1] == http_status.key():
        return http_status.name()
    if parts and parts[0] in HEADERS + PROPERTIES and not (direction != 'REQUEST' and parts[0] == 'header' and len(parts) > 1):  # Many partners put the result code in a header object of the reply.
        if direction != 'REQUEST' or len(parts) == 1:
            return None
        parts[0] = 'headers' if parts[0] in HEADERS else 'addProps'
    elif direction == 'REQUEST' and parts and parts[0] in ('request', 'inputRequest'):
        # The gateway's envelope.
        parts = parts[1:]
    if parts and isinstance(parts[-1], str) and re.fullmatch(r'@[A-Za-z_][\w.-]*', parts[-1]):
        # An attribute of an XML element. One of the document itself has no element in front of it, and its name is not known here.
        held = _source(path[:-1], 'RESPONSE') if len(parts) > 1 else ROOT
        return held and f'{held}.{parts[-1]}'
    if not parts or isinstance(parts[0], int) or any(isinstance(p, str) and (not p or p[0] == '@' or re.search(r'\d{6}|[.*\s' + OPEN + ']', _bare(p)) and not SPACED.fullmatch(p)) for p in parts):
        return None
    return path_name(parts)


def _bare(part):
    return re.sub(r'^\{[^}]*\}', '', part)


def _local(part):
    """soapenv:Body is Body; the reader's own *[local-name()='Body' and namespace-uri()='urn:x'] is {urn:x}Body."""
    found = re.search(r"local-name\(\)\s*=\s*'([^']+)'(?:.*namespace-uri\(\)\s*=\s*'([^']*)')?", part)
    if found:
        return f'{{{found[2]}}}{found[1]}' if found[2] else found[1]
    return part if part.startswith('{') or '://' in part else part.split(':')[-1]


def _target(path):
    path = path[1:] if path and isinstance(path[0], int) else path  # A list at the top holds the same fields.
    if not path or isinstance(path[0], int) or any(isinstance(p, str) and (not p or re.search(r'\d{6}|[.*\s' + OPEN + ']', _bare(p))) for p in path):
        return None
    return path_name(path)


def _content(text, values, direction):
    """(how, input field) for the text in one output field."""
    text = text[1:-1] if len(text) > 1 and text[0] in '"\'' and text[0] == text[-1] else text
    marks = [values[int(n)] for n in MARKER.findall(text)]
    if not marks:
        return 'fixed', None
    names = [_source(m.paths[0], direction) if len(m.paths) == 1 else None for m in marks]
    if any(m.how == 'passed' for m in marks):
        return 'passed', None
    if len(marks) == 1:
        how, name = marks[0].how, names[0]
        if how in ('direct', 'changed') and name is None:
            return 'passed' if how == 'direct' and marks[0].paths[0] in WHOLE else 'unknown', None
        return ('changed' if how == 'direct' and MARKER.sub('', text).strip() else how), name
    if any(m.how == 'conditional' for m in marks):
        return 'conditional', None
    given = {n for m, n in zip(marks, names) if m.how != 'fixed'}
    if len(given) == 1 and None not in given and all(m.how in ('direct', 'changed', 'fixed') for m in marks):
        return 'changed', given.pop()
    if len(marks) == 2 and all(m.how == 'direct' for m in marks) and None not in names and MARKER.sub('#', text).strip() == '# #' and \
            [re.sub(r'[^a-z]', '', n.split('.')[-1].lower()) for n in names] == ['firstname', 'lastname']:
        return 'direct', '@fullname:' + '|'.join(names)
    return 'combined', None


def _widest(nodes):
    """The largest number of branches any condition has."""
    most = 1
    for node in nodes:
        if node[0] == 'if':
            most = max([most, len(node[1])] + [_widest(body) for _, body in node[1]])
        else:
            for part in node[1:]:
                if isinstance(part, list):
                    most = max(most, _widest(part))
    return most


def read_template(template, direction='REQUEST', target_format='JSON'):
    """What the template maps:

    fields     {output field: input field} for every output that comes from one input
    shape      every output field it writes, with * for the position in a list
    how        how many outputs are direct, changed, taken, combined, conditional, passed (a whole object), fixed or unknown
    format     the format of its output
    whole      nothing was left out, so `shape` is the complete output

    Raises Unreadable when it cannot be followed at all, and NoFields when it writes none.
    """
    if len(template) > MAX_TEMPLATE:
        raise Unreadable('it is too long')
    template, _ = correct_bare_references(template)
    tree = _Tree(_pieces(without(template)))
    nodes = tree.inside()
    macros = {_macro(n[1])[0]: (_macro(n[1])[1], n[2]) for n in nodes if n[0] == 'macro'}
    printers = frozenset(_macro(n[1])[0] for n in nodes if n[0] in ('macro', 'function') and _prints_any(n))
    functions = frozenset(_macro(n[1])[0] for n in nodes if n[0] == 'function')
    env = {'#printers': printers, '#functions': functions, 'body': INPUT, 'input': INPUT, 'xml': INPUT, **{n: Value([('headers',)], 'direct') for n in HEADERS}, **{n: Value([('addProps',)], 'direct') for n in PROPERTIES}}
    # Without a variable that holds the input, plain names such as ${msisdn} are its fields.
    free = not re.search(r'\bbody\b|\binput\b|\bxml\s*\[', template)
    seen, texts, shape, whole, problem, fmt, unnamed = {}, {}, {}, True, None, target_format, 0
    for choice in range(min(_widest(nodes), MAX_VARIANTS)):
        writer = _Writer(dict(env), dict(macros), free)
        try:
            # A helper that is called before the output, such as ${map.put("a", b)}, is not part of it.
            written = re.sub(rf'^(?:\s*{OPEN}\d+{CLOSE})+(?=\s*[{{\[<])', '', writer.write(nodes, choice))
            text = written.strip()
            first = MARKER.match(text)
            value = writer.values[int(first[1])] if first else INPUT
            if value.how not in ('direct', 'passed', 'fixed'):
                raise Unreadable('its output is put together while it runs')
            if text in ('$input', '$body') or first and first.end() == len(text):
                raise NoFields(PASSED_ON)
            fmt, leaves, complete = _leaves(written, target_format)
        except TooDeep:
            raise  # What the deeper branches write is not known, so the others prove nothing.
        except Unreadable as exc:
            problem, whole = problem or exc, False
            continue
        whole = whole and complete and not writer.partly
        for path, text in leaves:
            whole = whole and not (path and isinstance(path[0], int))
            name = _target(path)
            if name is None:
                whole = False
                unnamed += 1
                continue
            shape[name] = path_name(tuple('*' if isinstance(p, int) else p for p in path))
            seen.setdefault(name, []).append(_content(text, writer.values, direction))
            texts.setdefault(name, set()).add(MARKER.sub('', text))
    if problem and not seen:
        raise problem
    fields, how = {}, {'unknown': unnamed} if unnamed else {}
    for name in seen:
        usable = [(kind, source) for kind, source in seen[name] if kind in ('direct', 'changed') and source]
        kinds = {kind for kind, _ in seen[name]}
        if len({source for _, source in usable}) == 1:
            kind = 'direct' if any(k == 'direct' for k, _ in usable) else 'changed'
            fields[name] = usable[0][1]
        elif usable:
            kind = 'conditional'  # Another branch fills it from another field.
        else:
            kind = next(k for k in ('taken', 'combined', 'conditional', 'unknown', 'passed', 'fixed') if k in kinds)
            if kind == 'fixed' and len(texts[name]) > 1:
                kind = 'conditional'  # Each branch writes a text of its own.
        how[kind] = how.get(kind, 0) + 1
    return {'fields': fields, 'shape': sorted(set(shape.values())), 'how': how, 'format': fmt, 'whole': whole}
