"""Runs a template without Java. Every piece of the output knows which part of the template wrote it, from which input, and what had to be true for that."""
import json
import re
from decimal import ROUND_HALF_UP, Decimal, localcontext

from lxml import etree

from app.freemarker import builtins, parse
from app.freemarker import values as V
from app.freemarker.parse import Node
from app.freemarker.values import Failure, Val, field_of, from_, items_of, listed, number, pairs_of, said_by, switch, text, wrap

MOST_STEPS, MOST_OUTPUT, MOST_DEPTH = 2_000_000, 4_000_000, 120


class Leave(Exception):
    pass


class Break(Leave):
    pass


class Continue(Leave):
    pass


class Return(Leave):
    def __init__(self, value):
        super().__init__()
        self.value = value


class Stop(Exception):
    """<#stop "…">: the template refuses this input itself."""
    def __init__(self, message, node, why):
        super().__init__(message)
        self.message, self.node, self.why = message, node, why


class Piece:
    """A part of the output. node: what wrote it. o: the input it comes from. why: the conditions around it, (node, branch)."""
    __slots__ = ('text', 'node', 'o', 'why')

    def __init__(self, said, node, o, why):
        self.text, self.node, self.o, self.why = said, node, o, why


class Loop:
    __slots__ = ('names', 'at', 'size', 'items', 'value', 'done')

    def __init__(self, names, size):
        self.names, self.size, self.at, self.items, self.value, self.done = names, size, 0, None, None, False


class Result:
    """output, pieces; stopped: the message of a <#stop>; failure: what went wrong; asked: every input field that was looked at, and whether it was there."""
    def __init__(self):
        self.output, self.pieces, self.stopped, self.failure, self.asked, self.decided = '', [], None, None, {}, []

    @property
    def fine(self):
        return self.stopped is None and self.failure is None


class Runner:
    def __init__(self, template, model, settings=None):
        self.template, self.model = template, model
        self.settings = {'number_format': 'number', 'boolean_format': 'true,false', **(settings or {})}
        self.here, self.globals, self.locals, self.loops, self.nested = {}, {}, [], [], []
        self.pieces, self.why, self.steps, self.size, self.escapes, self.depth = [], [], 0, 0, [], 0
        self.prefixes = {}
        # For the explanation: the input field behind an expression, its value, which way a choice went, and where a variable got its value.
        self.paths, self.seen, self.chose, self.sets, self.reads, self.failed_at = {}, {}, {}, {}, {}, ()
        self.output, self.auto, self.asked, self.decided, self.error = 'undefined', False, {}, [], None

    # -------------------------------------------------------------- the whole

    def run(self):
        result = Result()
        try:
            for name, node in self.template.settings.items():
                value = self.value(node)
                if name == 'output_format':
                    self.output = value.v
                    self.auto = value.v in ('HTML', 'XML', 'XHTML', 'RTF')
                elif name == 'ns_prefixes':
                    self.prefixes = {key: self.text(one, node) for key, one in pairs_of(value)}
                elif name == 'auto_esc':
                    self.auto = value.v
            for name, macro in self.template.macros.items():
                self.here[name] = Val('macro', macro)
            self.block(self.template.root)
        except Stop as stop:
            result.stopped = stop
        except Failure as failure:
            result.failure, self.failed_at = failure, tuple(self.why)
        except (Break, Continue, Return):
            pass
        except RecursionError:
            result.failure = Failure('other', 'The template calls itself without an end.')
        result.output, result.pieces, result.asked, result.decided = ''.join(p.text for p in self.pieces), self.pieces, self.asked, self.decided
        return result

    def write(self, said, node, o=V.NOTHING):
        if said:
            self.size += len(said)
            if self.size > MOST_OUTPUT:
                raise Failure('other', 'It writes too much.', node)
            self.pieces.append(Piece(said, node, o, tuple(self.why)))

    def block(self, nodes):
        for node in nodes or ():
            self.steps += 1
            if self.steps > MOST_STEPS:
                raise Failure('other', 'It takes too many steps.', node)
            getattr(self, 'do_' + node.kind)(node)

    def zone(self):
        return V.zone(self.settings.get('time_zone', ''))

    # -------------------------------------------------------------- directives

    def do_text(self, node):
        self.write(node.text, node)

    def do_write(self, node):
        value = self.escaped_value(node)
        if value is None:
            self.lost(node.a)
        if value.k == 'markup':
            return self.write(value.v, node, value.o)
        if value.made and value.k == 'text' and not self.auto and node.sign == '$':
            # A text that was put together before: every part of it still knows where it comes from.
            for piece in value.made:
                self.size += len(piece.text)
                self.pieces.append(Piece(piece.text, piece.node, piece.o, (*piece.why, *(one for one in self.why if one not in piece.why))))
            if self.size > MOST_OUTPUT:
                raise Failure('other', 'It writes too much.', node)
            return
        said = self.numbered(value, node) if node.sign == '#' else self.text(value, node.a)
        self.write(self.escaped(said) if self.auto else said, node, value.o)

    def numbered(self, value, node):
        amount = builtins.num(self, value, node.a)
        least, most = (re.search(r'm(\d+)', node.form), re.search(r'M(\d+)', node.form)) if node.form else (None, None)
        few = int(least[1]) if least else 0
        many = int(most[1]) if most else max(few, 50 if not least else few)
        return V.by_pattern(amount, '0.' + '0' * few + '#' * (many - few))

    def escaped_value(self, node):
        """<#escape x as x?xml> puts every ${…} below it through this expression."""
        if not self.escapes or self.escapes[-1] is None:
            return self.value(node.a)
        chain = []
        for one in reversed(self.escapes):
            if one is None:
                break
            chain.append(one)
        made = node.a
        for name, code in chain:
            made = exchange(code, name, made)
        return self.value(made)

    def escaped(self, said):
        if self.output == 'XML':
            return re.sub(r'[&<>"\']', lambda m: '&apos;' if m[0] == "'" else builtins.HTML[m[0]], said)
        if self.output in ('HTML', 'XHTML'):
            return re.sub(r'[&<>"\']', lambda m: builtins.HTML[m[0]], said)
        return said

    def do_group(self, node):
        self.block(node.body)

    def do_if(self, node):
        tried = []
        for at, (code, body) in enumerate(node.branches):
            if code is None or self.true(code):
                self.decided.append((node, at))
                self.why.append((node, at))
                try:
                    return self.block(body)
                finally:
                    self.why.pop()
            tried.append(at)
        self.decided.append((node, None))

    def do_switch(self, node):
        value, on = self.needed(node.a), None
        for at, (kind, codes, _) in enumerate(node.cases):
            if codes is not None and any(self.compare(value, '==', self.needed(code), code) for code in codes):
                on = at
                break
        if on is None:
            on = next((at for at, (kind, _, _) in enumerate(node.cases) if kind == 'default'), None)
        self.decided.append((node, on))
        if on is None:
            return
        self.why.append((node, on))
        try:
            for kind, _, body in node.cases[on:]:
                self.block(body)
                if kind == 'on':
                    break
        except Break:
            pass
        finally:
            self.why.pop()

    def do_loop(self, node):
        value = self.needed(node.source)
        if value.k == 'object' or value.k == 'empty' and len(node.names) == 2:
            if len(node.names) == 1:
                raise Failure('kind', 'An object is gone through with two names: <#list it as name, value>.', node.source, wanted='list', got='object')
            found = [(text(name), one) for name, one in pairs_of(value)]
        elif value.k in ('list', 'empty', 'xml', 'matches'):
            if len(node.names) == 2:
                raise Failure('kind', 'Two names are for an object, and this is a list.', node.source, wanted='object', got='list')
            found = [(one,) for one in items_of(value)]
        else:
            raise Failure('kind', f'<#list> needs a list, and this is {V.KINDS[value.k]}.', node.source, wanted='list', got=value.k)
        if not found:
            return self.block(node.other)
        loop = Loop(node.names, len(found))
        if not node.names:
            loop.items, loop.value = found, node
            self.loops.append(loop)
            try:
                return self.block(node.body)
            except Break:
                return None
            finally:
                self.loops.pop()
        self.go(loop, found, node.body)

    def go(self, loop, found, body):
        self.loops.append(loop)
        try:
            for loop.at, loop.value in enumerate(found):
                try:
                    self.block(body)
                except Continue:
                    continue
        except Break:
            pass
        finally:
            self.loops.pop()

    def do_items(self, node):
        outer = next((loop for loop in reversed(self.loops) if loop.items is not None), None)
        if outer is None or outer.done:
            raise Failure('other', '<#items> belongs once in a <#list …> without “as”.', node)
        outer.done = True
        self.go(Loop(node.names, len(outer.items)), outer.items, node.body)

    def do_sep(self, node):
        loop = next((one for one in reversed(self.loops) if one.items is None), None)
        if loop is None:
            raise Failure('other', '<#sep> belongs in a <#list>.', node)
        if loop.at + 1 < loop.size:
            self.block(node.body)

    def do_break(self, node):
        raise Break

    def do_continue(self, node):
        raise Continue

    def scope(self, which, space=None):
        if which == 'global':
            return self.globals
        if which == 'local':
            if not self.locals:
                raise Failure('other', '<#local> only stands in a macro or a function.')
            return self.locals[-1]
        return self.here

    def do_assign(self, node):
        for name, sign, code in node.items:
            scope = self.scope(node.scope)
            value = self.value(code) if code is not None else None
            if sign == '=':
                if value is None:
                    self.lost(code)
            else:
                before = scope.get(name)
                if before is None:
                    raise Failure('missing', f'{name} has no value yet.', node, name=name)
                if sign in ('++', '--'):
                    value = number(builtins.num(self, before, node) + (1 if sign == '++' else -1), before)
                else:
                    if value is None:
                        self.lost(code)
                    value = self.plus(before, value, code) if sign == '+=' else self.calculate(before, sign[0], value, code)
            scope[name] = value
            if code is not None:
                self.sets[name] = tuple(self.why), code, node

    def do_capture(self, node):
        before, self.pieces = self.pieces, []
        try:
            self.block(node.body)
            made = self.pieces
        finally:
            self.pieces = before
        value = Val('markup' if self.output in ('HTML', 'XML', 'XHTML') else 'text', ''.join(p.text for p in made), frozenset().union(*(p.o for p in made)) if made else V.NOTHING, None, made)
        self.scope(node.scope)[node.name] = value
        self.sets[node.name] = tuple(self.why), None, node

    def do_macro(self, node):
        self.here[node.name] = Val('macro', node)

    def do_return(self, node):
        value = self.value(node.a) if node.a is not None else None
        if node.a is not None and value is None:
            self.lost(node.a)
        raise Return(value)

    def do_nested(self, node):
        if not self.nested:
            raise Failure('other', '<#nested> only stands in a macro.', node)
        args = [self.value(one) for one in node.args]
        call, scope, nested = self.nested[-1]
        if call.body is None:
            return
        kept, depth, self.locals, before = self.nested, len(self.loops), self.locals[:-1] if self.locals else [], self.locals
        self.nested = nested
        loop = Loop(call.names, 1)
        loop.value = args
        self.loops.append(loop)
        try:
            self.block(call.body)
        finally:
            del self.loops[depth:]
            self.nested, self.locals = kept, before

    def do_use(self, node):
        target = self.needed(node.a)
        if target.k == 'macro' and isinstance(target.v, tuple):
            inner = target.v[1]
            for name, macro in inner.macros.items():
                self.here[name] = Val('macro', macro)
            return self.block(inner.root)
        if target.k != 'macro' or target.v.function:
            raise Failure('kind', '<@…> needs a macro.' + (' This is a function: write ${name(…)}.' if target.k == 'macro' else ''), node.a, wanted='macro', got='function' if target.k == 'macro' else target.k)
        named = {name: self.value(code) for name, code in node.named}
        self.enter(target.v, [self.value(one) for one in node.args], named, node, node)

    def enter(self, macro, args, named, node, call=None):
        """Runs a macro or a function with these values."""
        self.depth += 1
        if self.depth > MOST_DEPTH:
            raise Failure('other', f'{macro.name} calls itself without an end.', node)
        known, scope = [name for name, _ in macro.params], {}
        for name, value in named.items():
            if name not in known and not macro.rest:
                raise Failure('unknown', f'{macro.name} has no parameter {name}. It has ' + (', '.join(known) or 'none') + '.', node, name=name)
        if len(args) > len(known) and not macro.rest:
            raise Failure('unknown', f'{macro.name} takes {len(known)} {"value" if len(known) == 1 else "values"}, and gets {len(args)}.', node)
        for name, value in zip(known, args):
            if value is not None:
                scope[name] = value
        scope.update({name: value for name, value in named.items() if name in known and value is not None})
        if macro.rest:
            scope[macro.rest] = Val('object', {name: value for name, value in named.items() if name not in known}) if named or not args[len(known):] and not macro.function else listed(args[len(known):])
        before, loops, why, sets = self.locals, self.loops, len(self.why), self.sets
        given = [*zip(known, getattr(node, 'args', None) or ()), *(getattr(node, 'named', None) or ())] if node.kind in ('use', 'call') else []
        self.sets = {**sets, **{name: (tuple(self.why), code, node) for name, code in given}}
        self.locals, self.loops = [*before, scope], []
        self.nested = [*self.nested, (call, scope, self.nested)] if call is not None else self.nested
        try:
            for name, code in macro.params:
                if name not in scope:
                    if code is None:
                        raise Failure('missing', f'{macro.name} needs a value for {name}.', node, name=name)
                    value = self.value(code)
                    if value is None:
                        self.lost(code)
                    scope[name] = value
            self.block(macro.body)
        except Return as back:
            return back.value
        finally:
            self.locals, self.loops, self.depth = before, loops, self.depth - 1
            self.sets = {**self.sets, **{name: sets[name] for name, _ in given if name in sets}} if any(name in sets for name, _ in given) else {name: one for name, one in self.sets.items() if name not in dict(given)}
            del self.why[why:]
            if call is not None:
                self.nested = self.nested[-1][2]
        return None

    def do_attempt(self, node):
        before = len(self.pieces)
        depth = len(self.loops), len(self.why), self.locals, self.nested, self.depth
        try:
            self.block(node.body)
        except Failure as failure:
            del self.pieces[before:], self.loops[depth[0]:], self.why[depth[1]:]
            self.locals, self.nested, self.depth = depth[2:]
            kept, self.error = self.error, failure
            self.why.append((node, 1))
            try:
                self.block(node.other)
            finally:
                self.why.pop()
                self.error = kept

    def do_setting(self, node):
        value = self.needed(node.a)
        self.settings[node.name] = self.text(value, node.a) if value.k != 'switch' else 'true' if value.v else 'false'
        if node.name == 'boolean_format' and self.settings[node.name] != 'c' and ',' not in self.settings[node.name]:
            raise Failure('convert', 'boolean_format has two texts with a comma between them, such as "yes,no".', node.a)

    def do_stop(self, node):
        raise Stop(self.text(self.needed(node.a), node.a) if node.a is not None else '', node, tuple(self.why))

    def do_compress(self, node):
        before, self.pieces = self.pieces, []
        try:
            self.block(node.body)
            made = self.pieces
        finally:
            self.pieces = before
        said = re.sub(r'\s+', lambda m: next(iter(re.findall(r'\r\n|\n|\r', m[0])), ' '), ''.join(p.text for p in made)).strip()
        self.write(said, node, frozenset().union(*(p.o for p in made)) if made else V.NOTHING)

    def do_escape(self, node):
        self.escapes.append((node.name, node.a))
        try:
            self.block(node.body)
        finally:
            self.escapes.pop()

    def do_noescape(self, node):
        self.escapes.append(None)
        try:
            self.block(node.body)
        finally:
            self.escapes.pop()

    def do_outputformat(self, node):
        before = self.output, self.auto
        self.output = self.needed(node.a).v
        self.auto = self.output in ('HTML', 'XML', 'XHTML', 'RTF')
        try:
            self.block(node.body)
        finally:
            self.output, self.auto = before

    def do_autoesc(self, node):
        before, self.auto = self.auto, node.on
        try:
            self.block(node.body)
        finally:
            self.auto = before

    def do_include(self, node):
        raise Failure('unknown', 'Another template is taken in here, and only the server has it.', node)

    def do_visit(self, node):
        raise Failure('other', '<#visit> and <#recurse> are not followed here.', node)

    do_recurse = do_fallback = do_visit

    # -------------------------------------------------------------- expressions

    def value(self, node):
        """The value of an expression, or None when it is missing."""
        self.steps += 1
        if self.steps > MOST_STEPS:
            raise Failure('other', 'It takes too many steps.', node)
        return getattr(self, 'ex_' + node.kind)(node)

    def needed(self, node):
        value = self.value(node)
        if value is None:
            self.lost(node)
        return value

    def lost(self, node):
        raise Failure('missing', f'{self.code(node)} is missing.', node, path=self.path(node))

    def code(self, node):
        return ' '.join(self.template.text[node.at:node.end].split())[:120] if 0 <= node.at < node.end <= len(self.template.text) else 'It'

    def path(self, node):
        """The input field that an expression reads, as far as that can be said without its value."""
        while node.kind in ('brackets', 'builtin', 'or', 'there', 'call'):
            node = node.a
        if node.kind == 'dot' or node.kind == 'key' and node.key.kind == 'value':
            try:
                parent = self.value(node.a)
            except Failure:
                parent = None
            name = node.name if node.kind == 'dot' else node.key.value
            if parent is not None and parent.path is not None:
                return (*parent.path, int(name) if isinstance(name, Decimal) else name)
            above = self.path(node.a)
            return (*above, int(name) if isinstance(name, Decimal) else name) if above else None
        if node.kind == 'name':
            value = self.lookup(node.name)
            return value.path if value is not None else None
        return None

    def ex_value(self, node):
        value = node.value
        return Val('switch', value) if isinstance(value, bool) else Val('text', value) if isinstance(value, str) else Val('number', value)

    def ex_joined(self, node):
        made, origins = [], []
        for part in node.parts:
            if isinstance(part, str):
                made.append(Piece(part, Node('value', node.at, node.end, value=part), V.NOTHING, tuple(self.why)))
                continue
            value = self.needed(part.a)
            made += self.parts(value, part.a)
            origins.append(value)
        value = text(''.join(piece.text for piece in made), *origins)
        value.made = made
        return value

    def ex_write(self, node):
        return self.needed(node.a)

    def lookup(self, name):
        for loop in reversed(self.loops):
            if loop.items is None and loop.names:
                for at, one in enumerate(loop.names):
                    if name == one:
                        return loop.value[at] if at < len(loop.value) else None
                    if name == one + '_index':
                        return number(loop.at)
                    if name == one + '_has_next':
                        return switch(loop.at + 1 < loop.size)
        for scope in ([self.locals[-1]] if self.locals else []) + [self.here, self.globals]:
            if name in scope:
                return scope[name]
        return self.model.get(name)

    def ex_name(self, node):
        value = self.lookup(node.name)
        if node.name in self.sets:
            self.reads[node] = self.sets[node.name]
        if value is not None and value.path:
            self.paths[node] = value.path
        return value

    def ex_special(self, node):
        name = node.name
        if name == 'now':
            from datetime import datetime
            return Val('date', (datetime.now(self.zone()), 'datetime'))
        if name in ('error',):
            if self.error is None:
                raise Failure('other', '.error is only known in <#recover>.', node)
            return text(self.error.message)
        if name in ('main', 'namespace'):
            return Val('object', self.here)
        if name == 'globals':
            return Val('object', {**{k: v for k, v in self.model.items() if v is not None}, **self.globals})
        if name == 'locals':
            return Val('object', dict(self.locals[-1])) if self.locals else None
        if name in ('data_model', 'dataModel'):
            return Val('object', {k: v for k, v in self.model.items() if v is not None})
        if name == 'vars':
            return Val('object', {**{k: v for k, v in self.model.items() if v is not None}, **self.globals, **self.here, **(self.locals[-1] if self.locals else {})})
        known = {'version': '2.3.32', 'locale': 'en_US', 'lang': 'en', 'template_name': 'template', 'current_template_name': 'template', 'main_template_name': 'template', 'output_format': self.output}
        if name in known:
            return text(known[name])
        if name == 'auto_esc':
            return switch(self.auto)
        if name in ('output_encoding', 'url_escaping_charset'):
            return None
        raise Failure('unknown', f'.{name} is no special variable of FreeMarker.', node, name=name)

    def ex_brackets(self, node):
        return self.value(node.a)

    def ex_list(self, node):
        found = []
        for one in node.items:
            value = self.value(one)
            if value is None:
                self.lost(one)
            found.append(value)
        return listed(found, *found)

    def ex_object(self, node):
        made = {}
        for key, code in node.items:
            made[self.text(self.needed(key), key)] = self.needed(code)
        return Val('object', made, from_(*made.values()))

    def ex_range(self, node):
        first = int(builtins.num(self, self.needed(node.a), node.a))
        if node.b is None:
            return Val('list', _Endless(first))
        last = int(builtins.num(self, self.needed(node.b), node.b))
        if node.op == '..*':
            steps = range(first, first + last) if last >= 0 else range(first, first + last, -1)
        else:
            step = 1 if last >= first else -1
            steps = range(first, last + (step if node.op == '..' else 0), step)
        if len(steps) > 200_000:
            raise Failure('other', 'This range is too long.', node)
        return listed([number(n) for n in steps])

    def ex_not(self, node):
        value = self.needed(node.a)
        return switch(not self.is_true(value, node.a), value)

    def ex_sign(self, node):
        value = self.needed(node.a)
        amount = builtins.num(self, value, node.a)
        return number(-amount if node.op == '-' else amount, value)

    def ex_pair(self, node):
        if node.op in ('&&', '||'):
            left = self.needed(node.a)
            yes = self.is_true(left, node.a)
            if yes == (node.op == '||'):
                return switch(yes, left)
            right = self.needed(node.b)
            return switch(self.is_true(right, node.b), left, right)
        left, right = self.value(node.a), None
        if left is None:
            self.lost(node.a)
        right = self.needed(node.b)
        if node.op in ('==', '!=', '<', '<=', '>', '>='):
            return switch(self.compare(left, node.op, right, node), left, right)
        if node.op == '+':
            return self.plus(left, right, node)
        return self.calculate(left, node.op, right, node)

    def plus(self, left, right, node):
        if left.k == right.k == 'number':
            return number(left.v + right.v, left, right)
        if 'empty' in (left.k, right.k) and {left.k, right.k} & {'list', 'object'}:
            return right if left.k == 'empty' else left
        lists = ('list', 'matches')
        if left.k in lists and right.k in lists:
            return listed([*items_of(left), *items_of(right)], left, right)
        if left.k == 'object' and right.k == 'object':
            return Val('object', {**dict(pairs_of(left)), **dict(pairs_of(right))}, from_(left, right))
        if 'markup' in (left.k, right.k):
            return Val('markup', ''.join(one.v if one.k == 'markup' else self.escaped(self.text(one, node)) for one in (left, right)), from_(left, right))
        a, b = getattr(node, 'a', node), getattr(node, 'b', node)
        value = text(self.text(left, a) + self.text(right, b), left, right)
        value.made = self.parts(left, a) + self.parts(right, b)
        if len(value.made) > 3000:
            value.made = None
        return value

    def parts(self, value, node):
        return value.made or [Piece(self.text(value, node), node, value.o, tuple(self.why))]

    def calculate(self, left, sign, right, node):
        a, b = builtins.num(self, left, getattr(node, 'a', node)), builtins.num(self, right, getattr(node, 'b', node))
        with localcontext() as context:
            context.prec = 200
            if sign == '-':
                made = a - b
            elif sign == '*':
                made = a * b
                if -made.as_tuple().exponent > 12:
                    made = made.quantize(Decimal(1).scaleb(-12), ROUND_HALF_UP)
            else:
                if not b or sign == '%' and not int(b):
                    raise Failure('other', 'Nothing can be divided by 0.', node)
                if sign == '/':
                    places = max(12, -a.as_tuple().exponent, -b.as_tuple().exponent)
                    made = (a / b).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
                else:
                    x, y = int(a), int(b)
                    made = Decimal(abs(x) % abs(y) * (-1 if x < 0 else 1))
        return number(made, left, right)

    def compare(self, left, sign, right, node):
        def kind(value):
            return 'text' if value.k in ('text', 'empty', 'xml') or value.k == 'matches' and value.v['text'] is not None else value.k
        a, b = kind(left), kind(right)
        if a != b or a not in ('text', 'number', 'switch', 'date'):
            raise Failure('kind', f'{V.KINDS[left.k].capitalize()} is compared with {V.KINDS[right.k]}. FreeMarker only compares two of the same kind.', node, wanted=a, got=b, both=True)
        if a == 'date':
            x, y = left.v[0], right.v[0]
            if left.v[1] != right.v[1]:
                raise Failure('kind', 'A date is compared with a time.', node)
        elif a == 'text':
            x, y = self.text(left, getattr(node, 'a', node)), self.text(right, getattr(node, 'b', node))
            if sign not in ('==', '!='):
                raise Failure('kind', 'Texts can only be compared with == and !=. For more and less, both have to be numbers.', node, wanted='number', got='text')
        else:
            x, y = left.v, right.v
            if a == 'switch' and sign not in ('==', '!='):
                raise Failure('kind', 'true and false can only be compared with == and !=.', node, wanted='number', got='switch')
        return {'==': x == y, '!=': x != y, '<': None if sign != '<' else x < y, '<=': None if sign != '<=' else x <= y, '>': None if sign != '>' else x > y, '>=': None if sign != '>=' else x >= y}[sign]

    def true(self, node):
        return self.is_true(self.needed(node), node)

    def is_true(self, value, node):
        if value.k == 'switch':
            return value.v
        if value.k == 'matches':
            return value.v['whole'] if value.v['whole'] is not None else True
        raise Failure('kind', f'A condition has to be true or false, and this is {V.KINDS[value.k]}.', node, wanted='switch', got=value.k)

    def text(self, value, node):
        """The value as it is written, the way ${…} does it."""
        k = value.k
        if k == 'text':
            return value.v
        if k == 'empty':
            return ''
        if k == 'number':
            return V.formatted(value.v, self.settings['number_format'])
        if k == 'switch':
            form = self.settings['boolean_format']
            if form == 'true,false':
                raise Failure('kind', 'true and false are not written by themselves.', node, wanted='text', got='switch')
            yes, _, no = ('true,false' if form == 'c' else form).partition(',')
            return yes if value.v else no
        if k == 'date':
            return self.date_text(value, None, node)
        if k == 'xml':
            if len(value.v) == 1 and value.v[0] is not None:
                said = said_by(value.v[0])
                if said is None:
                    raise Failure('kind', f'{self.code(node)} has other elements in it, so it is no text.', node, wanted='text', got='xml')
                return said
            raise Failure('missing' if not value.v else 'kind', f'{self.code(node)} is missing in the XML.' if not value.v else f'There are {len(value.v)} of {self.code(node)}, and only one can be written.', node, path=self.path(node), wanted='text', got='list')
        if k == 'matches' and value.v['text'] is not None:
            return value.v['text']
        if k == 'markup':
            return value.v
        if k == 'function' and isinstance(value.v, tuple) and value.v[0] == 'open':
            least = builtins.ARGS[value.v[1].name][0]
            raise Failure('other', f'?{value.v[1].name} needs {"a value" if least == 1 else str(least) + " values"} in brackets behind it.', node)
        raise Failure('kind', f'{V.KINDS[k].capitalize()} cannot be written as a text.', node, wanted='text', got=k)

    def date_text(self, value, form, node):
        when, sort = value.v
        when = when.astimezone(self.zone())
        form = form if form is not None else self.settings.get(sort + '_format', '')
        names = {'': 'medium', 'short': 'short', 'medium': 'medium', 'long': 'long', 'full': 'full'}
        if form == 'computer' or form.startswith(('iso', 'xs')):
            clock = when.strftime('%H:%M:%S') + (f'.{when.microsecond // 1000:03d}'.rstrip('0') if when.microsecond // 1000 else '')
            shift = 'Z' if not when.utcoffset() else V.offset(when, True)
            return when.strftime('%Y-%m-%d') if sort == 'date' else clock + (shift if form.startswith('xs') else '') if sort == 'time' else when.strftime('%Y-%m-%dT') + clock + shift
        if form in names:
            size = names[form]
            day = {'short': 'M/d/yy', 'medium': 'MMM d, yyyy', 'long': 'MMMM d, yyyy', 'full': 'EEEE, MMMM d, yyyy'}[size]
            clock = {'short': 'h:mm a', 'medium': 'h:mm:ss a', 'long': 'h:mm:ss a z', 'full': 'h:mm:ss a z'}[size]
            form = day if sort == 'date' else clock if sort == 'time' else f'{day}, {clock}'
        elif re.fullmatch(r'(short|medium|long|full)_(short|medium|long|full)', form):
            return self.date_text(Val('date', (when, 'date')), form.split('_')[0], node) + ', ' + self.date_text(Val('date', (when, 'time')), form.split('_')[1], node)
        return V.date_text(when, form)

    # -------------------------------------------------------------- reading the input

    def ask(self, value, name, found, node=None):
        """Remembers that this field was looked at."""
        path = None
        if value.path is not None and value.k == 'object':
            path = (*value.path, name)
            self.asked.setdefault(path, found is not None)
        elif value.k == 'xml' and value.v:
            path = found.v and V.way(found.v[0]) if found is not None and found.k == 'xml' else None
            self.asked.setdefault(path or (*V.way(value.v[0]), name), bool(path))
            path = path or (*V.way(value.v[0]), name)
        if path is not None and node is not None:
            self.paths[node], self.seen[path] = path, found
        return found

    def ex_dot(self, node):
        if node.a.kind == 'builtin' and node.a.name in ('string', 'date', 'time', 'datetime'):
            # ?string.currency and ?datetime.iso are ?string("currency") and ?datetime("iso").
            return self.ex_builtin(node.a, [parse.Node('value', node.end, node.end, value=node.name.replace('_', ' '))])
        value = self.needed(node.a)
        return self.field(value, node.name, node)

    def field(self, value, name, node):
        if value.k == 'function' and isinstance(value.v, dict):
            return value.v.get(name)
        if value.k not in ('object', 'xml', 'empty'):
            raise Failure('kind', f'{self.code(node.a)} is {V.KINDS[value.k]}, so it has no .{name}.', node.a, wanted='object', got=value.k, name=name)
        return self.ask(value, name, field_of(value, name, self.prefixes), node)

    def ex_key(self, node):
        value = self.needed(node.a)
        if value.k in ('number', 'switch', 'date', 'markup') or node.key.kind == 'range' and value.k not in ('text', 'list', 'xml', 'matches', 'empty'):
            # 1500[0] reads the text of it.
            value = text(self.text(value, node.a), value)
        if value.k in ('text', 'list', 'xml', 'matches', 'empty'):
            key = self.needed(node.key)
            if key.k == 'list':
                return self.slice(value, key, node)
            if key.k == 'number':
                at = int(key.v)
                if value.k == 'text':
                    if not 0 <= at < len(value.v):
                        raise Failure('place', f'This text has only {len(value.v)} characters.', node)
                    return text(value.v[at], value)
                found = items_of(value)
                one = found[at] if 0 <= at < len(found) else None
                path = one.path if one is not None else (*value.path, at) if value.path is not None else None
                if path:
                    self.paths[node], self.seen[path] = path, one
                return one
            if value.k in ('xml', 'empty') and key.k == 'text':
                return self.ask(value, key.v, field_of(value, key.v, self.prefixes), node)
            raise Failure('kind', f'{self.code(node.a)} is {V.KINDS[value.k]}: in [ ] there has to be a number.', node.key, wanted='number', got=key.k)
        key = self.needed(node.key)
        if key.k == 'number' and value.k == 'object':
            raise Failure('kind', f'{self.code(node.a)} is an object: in [ ] there has to be the name of a field, in quotes.', node.key, wanted='text', got='number')
        return self.field(value, self.text(key, node.key), node)

    def slice(self, value, key, node):
        whole = value.v if value.k == 'text' else items_of(value)
        size = len(whole)
        if isinstance(key.v, _Endless):
            if key.v.first > size:
                raise Failure('place', f'It has only {size} ' + ('characters.' if value.k == 'text' else 'entries.'), node)
            spots = range(key.v.first, size)
        else:
            spots = [int(one.v) for one in key.v]
            if value.k == 'text' and len(spots) > 1 and spots[0] > spots[-1]:
                raise Failure('place', 'A text cannot be read backwards.', node)
            soft = node.key.kind == 'range' and node.key.op == '..*'
            if soft:
                spots = [at for at in spots if at < size]
        if any(not 0 <= at < size for at in spots):
            raise Failure('place', f'It has only {size} ' + ('characters.' if value.k == 'text' else 'entries.'), node)
        if value.k == 'text':
            return text(''.join(whole[at] for at in spots), value)
        return listed([whole[at] for at in spots], value)

    def ex_there(self, node):
        value = self.calm(node.a)
        return switch(value is not None, value)

    def ex_or(self, node):
        value = self.calm(node.a)
        self.chose[node] = value is not None
        if value is not None:
            return value
        if node.b is None:
            return Val('empty', '', self.about(node.a))
        other = self.value(node.b)
        return Val(other.k, other.v, other.o | self.about(node.a), other.path) if other is not None else None

    def about(self, node):
        path = self.path(node)
        return frozenset((path,)) if path else V.NOTHING

    def calm(self, node):
        """(a.b.c)! minds nothing in the brackets that is missing; a.b.c! only c."""
        if node.kind != 'brackets':
            return self.value(node)
        try:
            return self.value(node.a)
        except Failure as failure:
            if failure.sort != 'missing':
                raise
            return None

    def ex_arrow(self, node):
        return Val('function', node)

    def ex_builtin(self, node, args=None):
        name = node.name
        few = {'then': 2, 'switch': 2, 'with_args': 1, 'with_args_last': 1, 'item_cycle': 1}.get(name)
        if few and len(args or ()) < few or name in ('then', 'with_args', 'with_args_last') and len(args) > few:
            raise Failure('other', f'?{name} needs {"a value" if few == 1 else "two values" if name == "then" else "values"} in brackets behind it.', node)
        if name in builtins.LOOP or name == 'item_cycle':
            loop = next((one for one in reversed(self.loops) if one.items is None and node.a.kind == 'name' and node.a.name in one.names), None)
            if loop is None:
                raise Failure('kind', f'?{name} is about the variable of a <#list>, and {self.code(node.a)} is none.', node.a)
            return self.needed(args[loop.at % len(args)]) if name == 'item_cycle' else builtins.LOOP[name](loop)
        if name in ('with_args', 'with_args_last'):
            target = self.needed(node.a)
            if target.k not in ('function', 'macro'):
                raise Failure('kind', f'?{name} needs a macro or a function, and this is {V.KINDS[target.k]}.', node.a, wanted='function', got=target.k)
            return Val('function', ('with', target, self.needed(args[0]), name == 'with_args_last'))
        if name in builtins.OUTSIDE:
            raise Failure('other', f'?{name} needs the server.', node)
        if name == 'then':
            value = self.needed(node.a)
            if value.k not in ('switch', 'matches'):
                raise Failure('kind', f'?then needs true or false, and this is {V.KINDS[value.k]}.', node.a, wanted='switch', got=value.k)
            self.chose[node] = self.is_true(value, node.a)
            chosen = self.needed(args[0] if self.chose[node] else args[1])
            return Val(chosen.k, chosen.v, chosen.o | value.o, chosen.path)
        if name == 'switch':
            value = self.needed(node.a)
            for at in range(0, len(args) - 1, 2):
                if self.compare(value, '==', self.needed(args[at]), node):
                    self.chose[node] = at
                    chosen = self.needed(args[at + 1])
                    return Val(chosen.k, chosen.v, chosen.o | value.o, chosen.path)
            if len(args) % 2:
                self.chose[node] = len(args) - 1
                return self.needed(args[-1])
            raise Failure('missing', '?switch has no value for this, and no other one at its end.', node)
        least, most, optional = builtins.ARGS[name]
        if args is None and least and not optional:
            return builtins.half_done(self, node, self.calm(node.a) if name in builtins.CALM else self.needed(node.a))
        if args is not None and not most:
            raise Failure('kind', f'?{name} takes nothing in brackets.', node)
        if args is not None and not least <= len(args) <= most and not (name == 'default' and not args):
            raise Failure('other', f'?{name} takes {least if least == most else f"{least} to {most}"} values in brackets, and gets {len(args)}.', node)
        value = self.calm(node.a) if name in builtins.CALM else self.needed(node.a)
        given = None if args is None else [self.value(one) if name == 'default' else self.needed(one) for one in args]
        return builtins.DO[name](self, node, value, given)

    def ex_call(self, node):
        if node.a.kind == 'builtin':
            name = node.a.name
            if name in builtins.DO and builtins.ARGS[name][1] or name in ('item_cycle', 'with_args', 'with_args_last', 'then', 'switch'):
                return self.ex_builtin(node.a, node.args)
        target = self.needed(node.a)
        args = [self.value(one) for one in node.args]
        return self.call_with(target, args, node)

    def call_with(self, target, args, node):
        if target.k == 'function' and isinstance(target.v, parse.Node):
            loop = Loop(target.v.names, 1)
            loop.value = args
            self.loops.append(loop)
            try:
                return self.value(target.v.a)
            finally:
                self.loops.pop()
        if target.k == 'function' and isinstance(target.v, tuple) and target.v[0] == 'open':
            return builtins.DO[target.v[1].name](self, target.v[1], target.v[2], args)
        if target.k == 'function' and isinstance(target.v, tuple):
            _, inner, given, last = target.v
            if given.k == 'object':
                return self.enter(inner.v, args, dict(pairs_of(given)), node)
            return self.call_with(inner, [*args, *items_of(given)] if last else [*items_of(given), *args], node)
        if target.k == 'function' and callable(target.v):
            return target.v(self, args, node)
        if target.k == 'macro' and not isinstance(target.v, tuple) and target.v.function:
            return self.enter(target.v, args, {}, node)
        raise Failure('kind', f'{self.code(node.a)} is {V.KINDS[target.k]}, and cannot be called with brackets.' + (' Call a macro with <@name …>.' if target.k == 'macro' else ''), node.a, wanted='function', got=target.k)


class _Endless:
    """3.. : from the third on."""
    def __init__(self, first):
        self.first = first

    def __bool__(self):
        return True


def exchange(code, name, other):
    """The expression with every use of this name replaced by another expression."""
    if isinstance(code, parse.Node):
        if code.kind == 'name' and code.name == name:
            return other
        made = parse.Node(code.kind, code.at, code.end)
        made.__dict__.update({key: exchange(value, name, other) for key, value in code.__dict__.items()})
        return made
    if isinstance(code, list):
        return [exchange(one, name, other) for one in code]
    if isinstance(code, tuple):
        return tuple(exchange(one, name, other) for one in code)
    return code


# ------------------------------------------------------------------ the input of a transformation

def model_of(source, source_format='JSON', direction='REQUEST', headers=None, properties=None):
    """What a template finds in Sculpt: input, xml, JsonUtils, additionalProperties and headers."""
    def as_map(runner, args, node):
        said = runner.text(args[0], node) if args and args[0] is not None else ''
        try:
            found = json.loads(said, parse_float=Decimal)
        except ValueError as exc:
            raise Failure('convert', 'The input is no JSON.', node, to='json') from exc
        if not isinstance(found, dict):
            raise Failure('convert', 'The input is no object, { … }.', node, to='json')
        return Val('object', found, V.NOTHING, ())
    model = {'input': text(source), 'JsonUtils': Val('function', {'getJsonAsMap': Val('function', as_map)})}
    if source.lstrip()[:1] == '<':
        root = etree.fromstring(source.strip().encode(), etree.XMLParser(resolve_entities=False, no_network=True, remove_comments=True, remove_pis=True))
        model['xml'] = Val('xml', [V.Paper(root)], V.NOTHING)
    if properties is not None:
        model['additionalProperties'] = Val('object', properties, V.NOTHING, ('addProps',))
    if headers is not None:
        model['headers'] = Val('object', headers, V.NOTHING, ('headers',))
    return model


def run(template, source='', source_format='JSON', direction='REQUEST', headers=None, properties=None):
    """What a template writes for an input. template: its text, or the tree of it."""
    tree = template if isinstance(template, parse.Template) else parse.read(template)
    return Runner(tree, model_of(source, source_format, direction, headers, properties)).run()
