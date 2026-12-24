"""The text of a FreeMarker template as a tree."""
import re
from bisect import bisect_right
from decimal import Decimal
from difflib import get_close_matches

from app.freemarker import builtins


class Mistake(ValueError):
    """The template is not valid FreeMarker. at: where it stands. hint: what would put it right."""
    def __init__(self, message, at=0, hint=''):
        super().__init__(message)
        self.message, self.at, self.hint = message, at, hint


class Node:
    """kind: what it is. at, end: where it stands in the template. Everything else depends on the kind."""
    __slots__ = ('kind', 'at', 'end', '__dict__')

    def __init__(self, kind, at, end, **more):
        self.kind, self.at, self.end = kind, at, end
        self.__dict__.update(more)

    def __repr__(self):
        return f'{self.kind}({", ".join(f"{k}={v!r}" for k, v in self.__dict__.items())})'


DIRECTIVES = {'assign', 'attempt', 'autoesc', 'break', 'call', 'case', 'comment', 'compress', 'continue', 'default', 'else', 'elseif', 'escape', 'fallback', 'flush', 'foreach', 'ftl', 'function', 'global', 'if', 'import',
              'include', 'items', 'list', 'local', 'lt', 'macro', 'nested', 'noautoesc', 'noescape', 'noparse', 'nt', 'outputformat', 'recover', 'recurse', 'return', 'rt', 'sep', 'setting', 'stop', 'switch', 't', 'transform', 'visit'}
# What some people write, as FreeMarker calls it.
OTHER_NAMES = {'elseIf': 'elseif', 'noParse': 'noparse', 'noEscape': 'noescape', 'autoEsc': 'autoesc', 'noAutoEsc': 'noautoesc', 'outputFormat': 'outputformat', 'forEach': 'foreach'}
WORDS = {'true', 'false', 'gt', 'gte', 'lt', 'lte', 'as', 'in', 'using'}


# ------------------------------------------------------------------ expressions

TOKEN = re.compile(r'''
    (?P<space>\s+|<\#--.*?-->|<!--.*?-->|\[\#--.*?--\])
  | (?P<number>\d+(?:\.\d+)?)
  | (?P<raw>r"[^"]*"|r'[^']*')
  | (?P<text>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
  | (?P<name>(?:[A-Za-z_@$\u0080-\uffff]|\\[-.:\#])(?:[\w@$\u0080-\uffff]|\\[-.:\#])*)
  | (?P<op>\*\*(?=\.)|\.\.<|\.\.!|\.\.\*|\.\.|\?\?|->|==|!=|<=|>=|&lt;=|&gt;=|&lt;|&gt;|&amp;&amp;|&&|\|\||\+\+|--|\+=|-=|\*=|/=|%=|[-+*/%<>=!?.,:;()\[\]{}&|])
''', re.X | re.S)
SAME = {'&lt;=': '<=', '&gt;=': '>=', '&lt;': '<', '&gt;': '>', '&amp;&amp;': '&&', '&': '&&', '|': '||', 'gt': '>', 'gte': '>=', 'lt': '<', 'lte': '<=', '=': '=='}
CAMEL = re.compile(r'[a-z][A-Z]')
ESCAPES = {'"': '"', "'": "'", '{': '{', '=': '=', '\\': '\\', 'n': '\n', 'r': '\r', 't': '\t', 'f': '\f', 'b': '\b', 'g': '>', 'l': '<', 'a': '&'}


def unescape(text, at):
    out, i = [], 0
    while i < len(text):
        if text[i] != '\\':
            out.append(text[i])
            i += 1
            continue
        mark = text[i + 1:i + 2]
        if mark == 'x':
            digits = re.match(r'[0-9A-Fa-f]{1,4}', text[i + 2:])
            if not digits:
                raise Mistake('After \\x there have to be up to four hexadecimal digits.', at + i)
            out.append(chr(int(digits[0], 16)))
            i += 2 + len(digits[0])
        elif mark in ESCAPES and mark:
            out.append(ESCAPES[mark])
            i += 2
        else:
            raise Mistake(f'\\{mark} is no escape sequence of FreeMarker.', at + i, 'Write \\\\ for a backslash.')
    return ''.join(out)


def tokens(code, base):
    found, at = [], 0
    while at < len(code):
        match = TOKEN.match(code, at)
        if not match:
            if code[at] in '"\'':
                raise Mistake('A text in quotes is not closed.', base + at)
            raise Mistake(f'“{code[at]}” means nothing here.', base + at)
        if match.lastgroup != 'space':
            found.append((match.lastgroup, match[0], base + at, base + match.end()))
        at = match.end()
    return found


class Expressions:
    """Reads one expression, or several, out of a piece of code."""
    STARTS = ('number', 'raw', 'text', 'name')

    def __init__(self, code, base=0):
        self.code, self.base, self.all, self.i = code, base, tokens(code, base), 0
        self.end = base + len(code)

    def peek(self, ahead=0):
        return self.all[self.i + ahead] if self.i + ahead < len(self.all) else ('end', '', self.end, self.end)

    def next(self):
        found = self.peek()
        self.i += 1
        return found

    def is_(self, *signs):
        kind, text, *_ = self.peek()
        return kind == 'op' and text in signs or kind == 'name' and text in signs

    def take(self, sign):
        if not self.is_(sign):
            kind, text, at, _ = self.peek()
            raise Mistake(f'“{sign}” is missing' + (f' before “{text}”.' if text else '.'), at)
        return self.next()

    def done(self):
        return self.i >= len(self.all)

    def whole(self):
        """One expression, and nothing behind it."""
        if self.done():
            raise Mistake('An expression is missing here.', self.base)
        found = self.expression()
        if not self.done():
            _, text, at, _ = self.peek()
            raise Mistake(f'“{text}” is not expected here.', at, 'Is an operator such as && or + missing before it?' if self.peek()[0] in self.STARTS else '')
        return found

    # from the loosest to the tightest
    def expression(self):
        return self.either()

    def pairs(self, inner, signs):
        left = inner()
        while (self.peek()[0] == 'op' or self.peek()[1] in WORDS) and self.peek()[1] in signs:
            sign = self.next()[1]
            right = inner()
            left = self.fitting(Node('pair', left.at, right.end, op=SAME.get(sign, sign), a=left, b=right))
        return left

    def once(self, inner, signs):
        """a == b == c is no FreeMarker."""
        left = inner()
        if (self.peek()[0] == 'op' or self.peek()[1] in WORDS) and self.peek()[1] in signs:
            sign = self.next()[1]
            right = inner()
            left = self.fitting(Node('pair', left.at, right.end, op=SAME.get(sign, sign), a=left, b=right))
        return left

    def fitting(self, node):
        """What is written out in the template itself, such as "x" && b, is already refused when it is read."""
        wanted = {'&&': ('switch',), '||': ('switch',), '==': ('text', 'number', 'switch'), '!=': ('text', 'number', 'switch')}.get(node.op, ('number',))
        for one in (node.a, node.b) if node.op != '+' else ():
            self.literal(one, wanted)
        return node

    def literal(self, node, wanted):
        value = node.value if node.kind == 'value' else None
        kind = {'joined': 'text', 'list': 'list', 'object': 'object'}.get(node.kind) or (None if node.kind != 'value' else 'switch' if isinstance(value, bool) else 'text' if isinstance(value, str) else 'number')
        if kind and kind not in wanted:
            names = {'text': 'a text', 'number': 'a number', 'switch': 'true or false', 'list': 'a list', 'object': 'an object'}
            raise Mistake(f'This is {names[kind]}, and {names[wanted[0]]} is needed here.', node.at, 'A number is written without quotes.' if kind == 'text' and wanted[0] == 'number' and re.fullmatch(r'[\d.]+', str(value)) else '')

    def either(self):
        return self.pairs(self.both, ('||', '|'))

    def both(self):
        return self.pairs(self.equal, ('&&', '&amp;&amp;', '&'))

    def equal(self):
        return self.once(self.compared, ('==', '!=', '='))

    def compared(self):
        return self.once(self.range, ('<', '<=', '>', '>=', '&lt;', '&lt;=', '&gt;', '&gt;=', 'lt', 'lte', 'gt', 'gte'))

    def range(self):
        left = self.sum()
        if self.is_('..', '..<', '..!', '..*'):
            _, sign, _, end = self.next()
            right = self.sum() if self.starts() else None
            if right is None and sign != '..':
                raise Mistake(f'After {sign} there has to be a number.', end)
            return Node('range', left.at, right.end if right else end, op={'..!': '..<'}.get(sign, sign), a=left, b=right)
        return left

    def sum(self):
        return self.pairs(self.product, ('+', '-'))

    def product(self):
        return self.pairs(self.signed, ('*', '/', '%'))

    def signed(self):
        if self.is_('!'):
            _, _, at, _ = self.next()
            inner = self.signed()
            self.literal(inner, ('switch',))
            return Node('not', at, inner.end, a=inner)
        if self.is_('-', '+'):
            _, sign, at, _ = self.next()
            inner = self.primary()
            self.literal(inner, ('number',))
            return Node('sign', at, inner.end, op=sign, a=inner)
        return self.primary()

    def starts(self):
        kind, text, *_ = self.peek()
        return kind in ('number', 'raw', 'text') or kind == 'name' and text not in ('as', 'in', 'using', 'gt', 'gte', 'lt', 'lte') or kind == 'op' and text in ('(', '[', '{', '!', '-', '+', '.')

    def primary(self):
        kind, text, at, end = self.next()
        if kind == 'number':
            left = Node('value', at, end, value=Decimal(text))
        elif kind == 'raw':
            left = Node('value', at, end, value=text[2:-1])
        elif kind == 'text':
            left = self.quoted(text, at, end)
        elif kind == 'name' and text in ('true', 'false'):
            left = Node('value', at, end, value=text == 'true')
        elif kind == 'name' and text not in ('as', 'in', 'using', 'gt', 'gte', 'lt', 'lte'):
            left = Node('name', at, end, name=re.sub(r'\\([-.:#])', r'\1', text))
        elif text == '.':
            _, name, _, end = self.next()
            left = Node('special', at, end, name=name)
        elif text == '(':
            inner = self.expression()
            left = Node('brackets', at, self.take(')')[3], a=inner)
        elif text == '[':
            left = Node('list', at, 0, items=self.several(']'))
            left.end = self.all[self.i - 1][3]
        elif text == '{':
            items = []
            while not self.is_('}'):
                key = self.expression()
                self.next() if self.is_(':', ',') else self.take(':')
                items.append((key, self.expression()))
                if not self.is_('}'):
                    self.take(',')
            left = Node('object', at, self.next()[3], items=items)
        else:
            raise Mistake(f'An expression is missing before “{text}”.' if text else 'An expression is missing here.', at)
        return self.behind(left)

    def several(self, closing):
        found = []
        while not self.is_(closing):
            found.append(self.argument())
            if self.is_(','):
                self.next()
            elif not self.is_(closing) and not self.starts():
                self.take(closing)
            elif not self.is_(closing):
                self.take(',')
        self.next()
        return found

    def argument(self):
        """An expression, or x -> … for ?filter and ?map."""
        if self.peek()[0] == 'name' and self.peek(1)[1] == '->':
            _, name, at, _ = self.next()
            self.next()
            body = self.expression()
            return Node('arrow', at, body.end, names=[name], a=body)
        if self.is_('(') and self.peek(1)[0] == 'name' and self.peek(2)[1] == ')' and self.peek(3)[1] == '->':
            _, _, at, _ = self.next()
            name = self.next()[1]
            self.next(), self.next()
            body = self.expression()
            return Node('arrow', at, body.end, names=[name], a=body)
        return self.expression()

    def behind(self, left):
        """.name [key] (arguments) ?builtin ! and ?? after a value."""
        while True:
            kind, text, at, end = self.peek()
            if kind != 'op':
                return left
            if text == '.':
                self.next()
                what, name, _, end = self.next()
                if what == 'op' and name in ('*', '**'):
                    left = Node('dot', left.at, end, a=left, name=name)
                elif what == 'name':
                    left = Node('dot', left.at, end, a=left, name=re.sub(r'\\([-.:#])', r'\1', name))
                else:
                    raise Mistake('After a dot there has to be the name of a field.', at, 'Write body["1st"] for a name that begins with a digit.' if what == 'number' else '')
            elif text == '[':
                self.next()
                self.literal(left, ('list', 'object', 'text'))
                key = self.expression()
                left = Node('key', left.at, self.take(']')[3], a=left, key=key)
            elif text == '(':
                self.next()
                left = Node('call', left.at, 0, a=left, args=self.several(')'))
                odd = next((one for one in left.args if one.kind == 'arrow'), None)
                if odd and not (left.a.kind == 'builtin' and left.a.name in builtins.FUNCTIONS):
                    raise Mistake('x -> … can only stand in ?filter, ?map, ?take_while and ?drop_while.', odd.at)
                left.end = self.all[self.i - 1][3]
            elif text == '?':
                self.next()
                what, name, _, end = self.next()
                if what != 'name':
                    raise Mistake('After ? there has to be the name of a built-in, such as ?string.', at)
                left = Node('builtin', left.at, end, a=left, name=re.sub(r'(?<=[a-z0-9])([A-Z])', lambda m: '_' + m[1].lower(), name) if CAMEL.search(name) else name, said=name)
                if left.name not in builtins.NAMES:
                    near = get_close_matches(left.name, sorted(builtins.NAMES), 1, .7)
                    raise Mistake(f'?{name} is no built-in of FreeMarker.', at, f'Did you mean ?{near[0]}?' if near else '')
                if left.name in builtins.FUNCTIONS and not self.is_('('):
                    raise Mistake(f'?{name} needs a function in brackets.', at, f'Such as ?{name}(x -> x.name).')
            elif text == '??':
                self.next()
                left = Node('there', left.at, end, a=left)
            elif text == '!':
                self.next()
                other = None
                # Everything behind it is the default: x!1 + 2 is x!(1 + 2). In <@m a=x! b=2> the b is the next parameter.
                if self.starts() and not (self.is_('!') and (self.peek(1)[0] == 'end' or self.peek(1)[1] in (')', ']', '}', ',', '!', '?', '??'))) and not (self.peek()[0] == 'name' and self.peek(1)[1] == '=' and self.peek(1)[0] == 'op'):
                    other = self.expression()
                left = Node('or', left.at, other.end if other else end, a=left, b=other)
            else:
                return left

    def quoted(self, text, at, end):
        """A text in quotes, which can have ${…} of its own in it."""
        inside, base, parts, start = text[1:-1], at + 1, [], 0
        for match in re.finditer(r'(?<!\\)((?:\\\\)*)([$#])\{', inside):
            opened = match.end(2)
            if opened < start:
                continue
            close = code_end(inside, opened + 1, '}')
            parts.append(unescape(inside[start:match.start(2)], base + start))
            parts.append(Node('write', base + match.start(2), base + close + 1, a=Expressions(inside[opened + 1:close], base + opened + 1).whole(), sign=match[2]))
            start = close + 1
        if not parts:
            return Node('value', at, end, value=unescape(inside, base))
        parts.append(unescape(inside[start:], base + start))
        return Node('joined', at, end, parts=[p for p in parts if p != ''])


def code_end(text, at, closing):
    """Where this code ends, outside of quotes and brackets. closing: } or >"""
    depth, i = 0, at
    while i < len(text):
        char = text[i]
        if char in '"\'':
            raw = i > at and text[i - 1] == 'r' and not re.match(r'\w', text[i - 2:i - 1] or ' ')
            i += 1
            while i < len(text) and text[i] != char:
                i += 2 if text[i] == '\\' and not raw else 1
            if i >= len(text):
                raise Mistake('} is missing: a ${ is not closed, or a text in quotes inside it.' if closing == '}' else 'A text in quotes is not closed.', at)
        elif text.startswith('<#--', i) and closing in '>]':
            i = text.find('-->', i)
            if i < 0:
                raise Mistake('A comment is not closed.', at)
            i += 2
        elif not depth and char == closing and not (closing == '>' and text[i - 1:i] == '-' and i - 1 > at):
            return i
        elif char in '([{':
            depth += 1
        elif char in ')]}':
            depth -= 1
            if depth < 0:
                raise Mistake(f'“{char}” closes nothing.', i)
        i += 1
    raise Mistake('} is missing: a ${ is not closed.' if closing == '}' else f'{closing} is missing: a tag is not closed.', at)


# ------------------------------------------------------------------ the template

NEXT = re.compile(r'<#--|</?[#@]|[$#]\{')
SQUARE = re.compile(r'\[#--|\[/?[#@]|[$#]\{')
NAME = re.compile(r'[A-Za-z_][\w.$-]*')
# These have nothing between two tags.
SINGLE = {'assign?', 'break', 'continue', 'else', 'elseif', 'case', 'default', 'on', 'flush', 'ftl', 'import', 'include', 'lt', 'nested', 'nt', 'return', 'rt', 'setting', 'stop', 't', 'fallback', 'recurse', 'visit', 'recover', 'call'}


class Template:
    """root: the tree. text: as it was given. settings: of <#ftl …>. macros: by name."""
    def __init__(self, text):
        self.text, self.settings, self.macros, self.within = text, {}, {}, False
        self.square = bool(re.match(r'\s*\[#ftl\b', text)) or bool(re.search(r'\[#\w|\[/#|\[@', text)) and not re.search(r'<#\w|</#|<@', text)
        self.pieces = self.split()
        self.i, self.trimmed = 0, True
        self.lines = [0, *(m.end() for m in re.finditer('\n', text))]
        self.root = self.block((), None)
        Spaces(self).clean()

    def line(self, at):
        return bisect_right(self.lines, at)

    # -------------------------------------------------------------- tags, texts and ${…}

    def split(self):
        text, at, found, look, close = self.text, 0, [], SQUARE if self.square else NEXT, ']' if self.square else '>'
        opened = '[' if self.square else '<'

        def plain(start, end):
            if end > start:
                found.append({'kind': 'text', 'at': start, 'end': end, 'text': text[start:end]})
        while True:
            match = look.search(text, at)
            if not match:
                plain(at, len(text))
                return found
            sign, start = match[0], match.start()
            if sign == opened + '#--':
                end = text.find('--' + close, match.end())
                if end < 0:
                    raise Mistake('A comment is not closed.', start, 'It ends with --' + close)
                plain(at, start)
                found.append({'kind': 'comment', 'at': start, 'end': end + 3, 'text': text[match.end():end]})
                at = end + 3
                continue
            if sign in ('${', '#{'):
                plain(at, start)
                end = code_end(text, match.end(), '}')
                found.append({'kind': 'write', 'at': start, 'end': end + 1, 'code': text[match.end():end], 'base': match.end(), 'sign': sign[0]})
                at = end + 1
                continue
            closing = sign[1:2] == '/'
            name = NAME.match(text, match.end())
            if sign[-1] == '#':
                word = OTHER_NAMES.get(name[0], name[0]) if name else ''
                if word not in DIRECTIVES and word != 'on':
                    if not word:
                        at = self.beyond(plain, at, match)
                        continue
                    near = get_close_matches(word, sorted(DIRECTIVES), 1)
                    raise Mistake(f'<#{word}> is no directive of FreeMarker.', start, f'Did you mean <#{near[0]}>?' if near else '')
                plain(at, start)
                end = code_end(text, name.end(), close)
                code = text[name.end():end]
                empty = code.rstrip().endswith('/') and not closing
                found.append({'kind': 'close' if closing else 'open', 'name': word, 'at': start, 'end': end + 1, 'code': code.rstrip()[:-1] if empty else code, 'base': name.end(), 'empty': empty})
                at = end + 1
                if word in ('noparse', 'comment') and not closing:
                    stop = re.compile(re.escape(opened) + '/#' + word + r'\s*' + re.escape(close)).search(text, at)
                    if not stop:
                        raise Mistake(f'<#{word}> is not closed.', start, f'Add </#{word}>.')
                    if stop.start() > at:
                        found.append({'kind': 'text' if word == 'noparse' else 'comment', 'at': at, 'end': stop.start(), 'text': text[at:stop.start()]})
                    found.append({'kind': 'close', 'name': word, 'at': stop.start(), 'end': stop.end(), 'code': '', 'base': stop.end(), 'empty': False})
                    at = stop.end()
                continue
            plain(at, start)
            end = code_end(text, match.end(), close)
            code = text[match.end():end]
            empty = code.rstrip().endswith('/') and not closing
            found.append({'kind': 'close' if closing else 'open', 'name': '@', 'at': start, 'end': end + 1, 'code': code.rstrip()[:-1] if empty else code, 'base': match.end(), 'empty': empty})
            at = end + 1

    def beyond(self, plain, at, match):
        plain(at, match.end())
        return match.end()

    # -------------------------------------------------------------- the tree

    def block(self, ends, opened):
        """Everything up to one of these: ('close', 'if'), ('open', 'else')."""
        nodes = []
        while self.i < len(self.pieces):
            piece = self.pieces[self.i]
            here = (piece['kind'], piece.get('name'))
            if here in ends:
                return nodes
            if piece['kind'] == 'close':
                name = piece['name']
                raise Mistake(f'</{"@" if name == "@" else "#" + name}> closes nothing here.', piece['at'], f'<#{opened["name"]}> in line {self.line(opened["at"])} is still open.' if opened and opened['name'] != '@' else '')
            self.i += 1
            node = self.node(piece)
            if piece.get('name') == 'ftl':
                nodes = []
            if node:
                nodes.append(node)
        if opened:
            name = opened['name']
            raise Mistake(f'<{"@" + opened["code"].split()[0] if name == "@" else "#" + name}> in line {self.line(opened["at"])} is not closed.', opened['at'], 'Add </@>.' if name == '@' else f'Add </#{name}>.')
        return nodes

    def until(self, opened, *ends):
        nodes = self.block(ends, opened)
        piece = self.pieces[self.i]
        self.i += 1
        return nodes, piece

    def read(self, piece):
        return Expressions(piece['code'], piece['base'])

    def node(self, piece):
        kind = piece['kind']
        if kind == 'text':
            return Node('text', piece['at'], piece['end'], text=piece['text'])
        if kind == 'comment':
            return Node('comment', piece['at'], piece['end'], text=piece['text'])
        if kind == 'write':
            code = piece['code']
            form = re.search(r';\s*([mM]\d+(?:[mM]?\d+)*)\s*$', code) if piece['sign'] == '#' else None
            return Node('write', piece['at'], piece['end'], a=Expressions(code[:form.start()] if form else code, piece['base']).whole(), sign=piece['sign'], form=form[1] if form else '')
        name = piece['name']
        make = getattr(self, 'do_' + {'@': 'user', 'foreach': 'foreach', 'global': 'assign', 'local': 'assign', 'lt': 'trim', 'rt': 'trim', 't': 'trim', 'nt': 'trim', 'flush': 'nothing', 'function': 'macro', 'comment': 'noparse'}.get(name, name), None)
        if make is None:
            raise Mistake(f'<#{name}> has no place here.', piece['at'], {'else': 'It belongs between <#if …> and </#if>, or in <#list …>.', 'elseif': 'It belongs between <#if …> and </#if>.', 'case': 'It belongs in <#switch …>.', 'default': 'It belongs in <#switch …>.', 'sep': 'It belongs in <#list …>.', 'items': 'It belongs in <#list …> without “as”.'}.get(name, ''))
        node = make(piece)
        if node:
            node.end = self.pieces[self.i - 1]['end']
            node.tag = (piece['at'], piece['end'])
        return node

    def do_nothing(self, piece):
        return Node('nothing', piece['at'], 0)

    def do_trim(self, piece):
        name = piece['name']
        return Node('trim', piece['at'], 0, left=name in ('t', 'lt'), right=name in ('t', 'rt'))

    def do_ftl(self, piece):
        if self.text[:piece['at']].strip():
            raise Mistake('<#ftl …> has to be the first thing in a template.', piece['at'])
        reader = self.read(piece)
        while not reader.done():
            _, name, at, _ = reader.next()
            reader.take('=')
            self.settings[re.sub(r'(?<=[a-z])([A-Z])', lambda m: '_' + m[1].lower(), name)] = reader.expression()
        self.trimmed = getattr(self.settings.get('strip_whitespace'), 'value', True) is not False
        # Its own line goes with it, and so does what is before it.
        after = self.pieces[self.i] if self.i < len(self.pieces) else None
        if after and after['kind'] == 'text':
            line = re.match(r'[ \t]*\r?\n', after['text'])
            if line:
                after['text'], after['at'] = after['text'][line.end():], after['at'] + line.end()
        return None

    def do_noparse(self, piece):
        nodes, _ = self.until(piece, ('close', piece['name']))
        said = ''.join(one.text for one in nodes)
        return Node('text' if piece['name'] == 'noparse' else 'comment', piece['at'], 0, text=said)

    def do_if(self, piece):
        branches, code = [], self.read(piece).whole()
        while True:
            nodes, end = self.until(piece, ('close', 'if'), ('open', 'else'), ('open', 'elseif'))
            branches.append((code, nodes))
            if end['kind'] == 'close':
                return Node('if', piece['at'], 0, branches=branches)
            if code is None:
                raise Mistake('Nothing can follow <#else> but </#if>.', end['at'])
            code = self.read(end).whole() if end['name'] == 'elseif' else None

    def do_list(self, piece):
        reader = self.read(piece)
        source, names = reader.expression(), []
        if reader.is_('as'):
            reader.next()
            names.append(self.word(reader))
            if reader.is_(','):
                reader.next()
                names.append(self.word(reader))
        if not reader.done():
            raise Mistake(f'“{reader.peek()[1]}” is not expected here.', reader.peek()[2])
        nodes, end = self.until(piece, ('close', 'list'), ('open', 'else'))
        other = self.until(piece, ('close', 'list'))[0] if end['kind'] == 'open' else None
        if not names and not any(one.kind == 'items' for one in walk(nodes)):
            raise Mistake('This <#list> gives its entries no name.', piece['at'], 'Write <#list items as item>.')
        return Node('loop', piece['at'], 0, source=source, names=names, body=nodes, other=other)

    def word(self, reader):
        kind, name, at, _ = reader.next()
        if kind != 'name':
            raise Mistake('After “as” there has to be a name.', at, 'Such as <#list items as item>.')
        return name

    def do_foreach(self, piece):
        reader = self.read(piece)
        name = reader.next()[1]
        reader.take('in')
        source = reader.expression()
        nodes, _ = self.until(piece, ('close', 'foreach'))
        return Node('loop', piece['at'], 0, source=source, names=[name], body=nodes, other=None)

    def do_items(self, piece):
        reader = self.read(piece)
        reader.take('as')
        names = [reader.next()[1]]
        if reader.is_(','):
            reader.next()
            names.append(reader.next()[1])
        nodes, _ = self.until(piece, ('close', 'items'))
        return Node('items', piece['at'], 0, names=names, body=nodes)

    def do_sep(self, piece):
        # It ends by itself where the list ends.
        nodes = self.block((('close', 'sep'), ('close', 'list'), ('close', 'items'), ('close', 'foreach'), ('open', 'else')), piece)
        if self.pieces[self.i]['name'] == 'sep':
            self.i += 1
        return Node('sep', piece['at'], 0, body=nodes)

    def do_break(self, piece):
        return Node('break', piece['at'], 0)

    def do_continue(self, piece):
        return Node('continue', piece['at'], 0)

    def do_switch(self, piece):
        code, cases = self.read(piece).whole(), []
        ends = (('close', 'switch'), ('open', 'case'), ('open', 'default'), ('open', 'on'))
        nodes, end = self.until(piece, *ends)
        odd = next((one for one in nodes if one.kind != 'comment' and (one.kind != 'text' or one.text.strip())), None)
        if odd:
            raise Mistake('In <#switch …> only <#case …> and <#default> can come first.', odd.at)
        while end['kind'] == 'open':
            values = None if end['name'] == 'default' else self.values(end)
            nodes, after = self.until(piece, *ends)
            cases.append((end['name'], values, nodes))
            end = after
        return Node('switch', piece['at'], 0, a=code, cases=cases)

    def values(self, piece):
        reader, found = self.read(piece), []
        while not reader.done():
            found.append(reader.expression())
            if reader.is_(','):
                reader.next()
        if not found:
            raise Mistake(f'<#{piece["name"]}> needs a value.', piece['at'])
        return found

    def do_assign(self, piece):
        scope, reader, items = {'assign': 'here', 'global': 'global', 'local': 'local'}[piece['name']], self.read(piece), []
        if reader.done():
            raise Mistake(f'<#{piece["name"]}> needs a name.', piece['at'])
        while not reader.done() and not reader.is_('in'):
            kind, name, at, _ = reader.next()
            if kind not in ('name', 'text', 'raw'):
                raise Mistake(f'“{name}” is no name for a variable.', at)
            name = unescape(name[1:-1], at) if kind == 'text' else re.sub(r'\\([-.:#])', r'\1', name)
            if reader.done() or reader.is_('in'):
                space = self.space(reader)
                nodes, _ = self.until(piece, ('close', piece['name']))
                return Node('capture', piece['at'], 0, scope=scope, name=name, body=nodes, space=space)
            _, sign, where, _ = reader.next()
            if sign in ('++', '--'):
                items.append((name, sign, None))
            elif sign in ('=', '+=', '-=', '*=', '/=', '%='):
                items.append((name, sign, reader.expression()))
            else:
                raise Mistake(f'= is missing after {name}.', where)
            if reader.is_(','):
                reader.next()
        return Node('assign', piece['at'], 0, scope=scope, items=items, space=self.space(reader))

    def space(self, reader):
        if reader.is_('in'):
            reader.next()
            return reader.expression()
        return None

    def do_macro(self, piece):
        reader, params, rest = self.read(piece), [], None
        kind, name, at, _ = reader.next()
        if kind not in ('name', 'text'):
            raise Mistake('It needs a name.', piece['at'])
        name = name[1:-1] if kind == 'text' else name
        bracket = reader.is_('(') and reader.next()
        while not reader.done() and not reader.is_(')'):
            if reader.is_(','):
                reader.next()
                continue
            _, param, where, _ = reader.next()
            if reader.is_('...', '..'):
                while reader.is_('.', '..', '...'):
                    reader.next()
                rest = param
            elif reader.is_('='):
                reader.next()
                params.append((param, reader.expression()))
            else:
                params.append((param, None))
        if bracket:
            reader.take(')')
        if self.within:
            raise Mistake('A macro or a function cannot be written inside another one.', piece['at'])
        self.within = True
        nodes, _ = self.until(piece, ('close', piece['name']))
        self.within = False
        node = Node('macro', piece['at'], 0, name=name, params=params, rest=rest, body=nodes, function=piece['name'] == 'function')
        self.macros[name] = node
        return node

    def do_return(self, piece):
        reader = self.read(piece)
        return Node('return', piece['at'], 0, a=None if reader.done() else reader.whole())

    def do_nested(self, piece):
        return Node('nested', piece['at'], 0, args=self.values(piece) if piece['code'].strip() else [])

    def do_user(self, piece):
        reader = self.read(piece)
        target, named, args, names = reader.primary(), [], [], []
        while not reader.done() and not reader.is_(';'):
            if reader.is_(','):
                reader.next()
            elif reader.peek()[0] == 'name' and reader.peek(1)[1] == '=':
                _, name, _, _ = reader.next()
                reader.next()
                named.append((name, reader.expression()))
            else:
                args.append(reader.expression())
        if reader.is_(';'):
            reader.next()
            while not reader.done():
                if reader.is_(','):
                    reader.next()
                else:
                    names.append(reader.next()[1])
        body = None
        if not piece['empty']:
            body, _ = self.until(piece, ('close', '@'))
        return Node('use', piece['at'], 0, a=target, named=named, args=args, names=names, body=body)

    def do_attempt(self, piece):
        nodes, _ = self.until(piece, ('open', 'recover'))
        other, _ = self.until(piece, ('close', 'attempt'), ('close', 'recover'))
        return Node('attempt', piece['at'], 0, body=nodes, other=other)

    def do_setting(self, piece):
        reader = self.read(piece)
        name = reader.next()[1]
        reader.take('=')
        return Node('setting', piece['at'], 0, name=re.sub(r'(?<=[a-z])([A-Z])', lambda m: '_' + m[1].lower(), name), a=reader.whole())

    def do_stop(self, piece):
        return Node('stop', piece['at'], 0, a=self.read(piece).whole() if piece['code'].strip() else None)

    def do_compress(self, piece):
        nodes, _ = self.until(piece, ('close', 'compress'))
        return Node('compress', piece['at'], 0, body=nodes)

    def do_escape(self, piece):
        reader = self.read(piece)
        name = reader.next()[1]
        reader.take('as')
        code = reader.whole()
        nodes, _ = self.until(piece, ('close', 'escape'))
        return Node('escape', piece['at'], 0, name=name, a=code, body=nodes)

    def do_noescape(self, piece):
        nodes, _ = self.until(piece, ('close', 'noescape'))
        return Node('noescape', piece['at'], 0, body=nodes)

    def do_outputformat(self, piece):
        code = self.read(piece).whole()
        nodes, _ = self.until(piece, ('close', 'outputformat'))
        return Node('outputformat', piece['at'], 0, a=code, body=nodes)

    def do_autoesc(self, piece):
        nodes, _ = self.until(piece, ('close', 'autoesc'))
        return Node('autoesc', piece['at'], 0, on=True, body=nodes)

    def do_noautoesc(self, piece):
        nodes, _ = self.until(piece, ('close', 'noautoesc'))
        return Node('autoesc', piece['at'], 0, on=False, body=nodes)

    def do_include(self, piece):
        return Node('include', piece['at'], 0, a=self.read(piece).expression())

    def do_import(self, piece):
        return Node('include', piece['at'], 0, a=self.read(piece).expression())

    def do_visit(self, piece):
        reader = self.read(piece)
        return Node(piece['name'], piece['at'], 0, a=None if reader.done() else reader.expression(), space=(reader.next(), reader.expression())[1] if reader.is_('using') else None)

    do_recurse = do_visit

    def do_fallback(self, piece):
        return Node('fallback', piece['at'], 0)


class Part:
    """An element of the template, as FreeMarker has it when it takes the empty lines out."""
    __slots__ = ('node', 'kind', 'at', 'end', 'body', 'above', 'place', 'text', 'first', 'last', 'fresh', 'top')

    def __init__(self, kind, at, end, node=None, body=None, spaces=None):
        self.kind, self.at, self.end, self.node, self.above, self.place, self.top = kind, at, end, node, None, 0, False
        self.text = node.text if kind == 'text' else None
        self.first, self.last = spaces.line(at), spaces.line(max(end - 1, at))
        # Whether it begins in the first column.
        self.fresh = spaces.lines[self.first - 1] == at
        self.body = body or []
        self.number()

    def number(self):
        for place, one in enumerate(self.body):
            one.above, one.place = self, place

    def beside(self, step):
        place = self.place + step
        return self.above.body[place] if self.above and 0 <= place < len(self.above.body) else None

    def leaf(self, step):
        """The next element with nothing in it, before (-1) or after (1) this one."""
        one = self
        while one is not None and one.beside(step) is None:
            one = one.above
        one = one.beside(step) if one is not None else None
        while one is not None and one.body and one.kind not in ('macro', 'capture'):
            one = one.body[0 if step > 0 else -1]
        return one


QUIET = ('macro', 'assign', 'setting', 'include', 'comment')
LINE = re.compile(r'\r\n|\n|\r')


class Spaces:
    """FreeMarker writes nothing for a line that has only tags in it. This follows its own steps, so that the spaces come out the same."""
    def __init__(self, template):
        self.template = template
        self.root = Part('root', 0, len(template.text), body=self.parts(template.root), spaces=template)

    def parts(self, nodes):
        return [self.part(node) for node in nodes or ()]

    def part(self, node):
        make, end = lambda kind, body, at=None, till=None: Part(kind, node.at if at is None else at, node.end if till is None else till, None, body, self.template), node.end
        kind = node.kind
        if kind == 'if':
            return make('if', [make('branch', self.parts(body)) for _, body in node.branches])
        if kind == 'switch':
            return make('switch', [make('case', self.parts(body)) for _, _, body in node.cases])
        if kind == 'loop' and node.other is not None:
            return make('loop', [make('loop', self.parts(node.body)), make('else', self.parts(node.other))])
        if kind == 'attempt':
            return make('attempt', [make('mixed', self.parts(node.body)), make('recover', self.parts(node.other))])
        body = self.parts(node.body) if isinstance(node.__dict__.get('body'), list) else []
        return Part(kind, node.at, end, node, body, self.template)

    def clean(self):
        gone = self.gone = set()
        if len(self.root.body) > 1 or self.root.body and self.root.body[0].kind != 'text':
            self.tidy(self.root)

        def left(part):
            for one in part.body:
                left(one)
            if part.kind == 'text':
                part.node.text = part.text
                if not part.text:
                    gone.add(part.node)
        left(self.root)

        def prune(nodes):
            nodes[:] = [node for node in nodes if node not in gone and node.kind not in ('comment', 'nothing', 'trim')]
            for node in nodes:
                for body in ([body for _, body in node.branches] if node.kind == 'if' else [body for _, _, body in node.cases] if node.kind == 'switch' else [node.__dict__.get('body'), node.__dict__.get('other')]):
                    if isinstance(body, list):
                        prune(body)
        prune(self.template.root)

    def tidy(self, part):
        if part.kind == 'text':
            return self.trim(part)
        for one in part.body:
            self.tidy(one)
        at = 0
        while at < len(part.body):
            one = part.body[at]
            if one.kind == 'trim' or one.kind == 'text' and self.idle(one):
                self.gone.add(one.node)
                del part.body[at]
                part.number()
            else:
                at += 1

    def idle(self, part):
        if not part.text:
            return True
        if not self.template.trimmed or part.text.strip():
            return False
        before, after, top = part.beside(-1), part.beside(1), part.above.kind == 'root'
        return (before is None and top or before is not None and before.kind in QUIET) and (after is None and top or after is not None and after.kind in QUIET)

    def heeds(self, part, step):
        """Whether this element keeps the spaces of the line after it (-1: it stands before them) or before it."""
        if part.kind == 'write':
            return True
        if part.kind != 'text' or self.idle(part):
            return False
        lines = LINE.split(part.text)
        return bool(len(lines) == 1 or (lines[0] if step > 0 else lines[-1]).strip())

    def trim(self, part):
        if not part.text:
            return
        left, right = self.wanted_left(part), self.wanted_right(part)
        if not self.template.trimmed or not part.text or part.above.kind == 'root' and part.place == 0:
            return
        ending = 0 if left else self.ending(part)
        opening = 0 if right else self.opening(part)
        if ending or opening:
            part.text = part.text[opening:max(len(part.text) - ending, opening)]

    def opening(self, part):
        line = LINE.search(part.text)
        if not line and not part.fresh:
            return 0
        end = line.end() if line else 0
        if part.text[:end].strip():
            return 0
        one = part.leaf(-1)
        while one is not None and one.last == part.first:
            if self.heeds(one, -1):
                return 0
            one = one.leaf(-1)
        return end

    def ending(self, part):
        lines = list(LINE.finditer(part.text))
        if not lines and not part.fresh:
            return 0
        start = lines[-1].end() if lines else 0
        if part.text[start:].strip():
            return 0
        one = part.leaf(1)
        while one is not None and one.first == part.last:
            if self.heeds(one, 1):
                return 0
            one = one.leaf(1)
        return len(part.text) - start

    def wanted_left(self, part):
        """<#t> and <#lt> after it in its last line."""
        asked, one = False, part.leaf(1)
        while one is not None and one.first == part.last:
            if one.kind == 'trim':
                asked = asked or one.node.left or not one.node.right
                if one.node.left:
                    lines = list(LINE.finditer(part.text))
                    if lines or part.fresh:
                        start = lines[-1].end() if lines else 0
                        part.text = part.text[:start] + part.text[start:].lstrip()
            one = one.leaf(1)
        return asked

    def wanted_right(self, part):
        """<#t> and <#rt> before it in its first line."""
        asked, one = False, part.leaf(-1)
        while one is not None and one.last == part.first:
            if one.kind == 'trim':
                asked = asked or one.node.right or not one.node.left
                if one.node.right:
                    line = LINE.search(part.text)
                    if not line:
                        return False
                    first, rest = part.text[:line.end()], part.text[line.end():]
                    if not first.strip():
                        part.text = rest
                        part.first, part.fresh = part.first + 1, True
                    else:
                        if not rest.strip():
                            drop, after = True, part.leaf(1)
                            while after is not None and after.first == part.last:
                                if self.heeds(after, -1):
                                    drop = False
                                if after.kind == 'trim' and after.node.left:
                                    drop = True
                                    break
                                after = after.leaf(1)
                            rest = '' if drop else rest
                        part.text = first.rstrip() + rest
                    return True
            one = one.leaf(-1)
        return asked


def read(text):
    return Template(text)


def walk(node):
    """Every node below this one, itself included."""
    if isinstance(node, Node):
        yield node
        for value in node.__dict__.values():
            yield from walk(value)
    elif isinstance(node, (list, tuple)):
        for value in node:
            yield from walk(value)
