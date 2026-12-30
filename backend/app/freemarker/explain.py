"""A template in plain words: why a field has its value, where it comes from, what happens when an input is missing or different, when the template stops, and what is wrong with it.

Nothing here guesses. The template is run (app.freemarker.run), with the input as it is or changed, and what is said is what happened.
"""
import json
import re
from decimal import Decimal

from lxml import etree

from app.freemarker import language, parse
from app.freemarker.parse import Mistake, Node, walk
from app.freemarker.run import Runner, model_of
from app.freemarker.values import Failure
from app.transformations import http_status, template_reader as reader
from app.transformations.request_context import CONTEXT_MARKER, runtime_template
from app.transformations.template_outline import _lines, written_in
from app.transformations.template_reader import Unreadable
from app.transformations.workbench import leaves, normalize, path_name

MOST_TRIED = 150


def short(value, most=60):
    said = str(value).lower() if isinstance(value, bool) else str(value)
    said = ' '.join(said.split())
    return said if len(said) <= most else said[:most - 1] + '…'


def quoted(value, most=60):
    return f'“{short(value, most)}”' if str(value).strip() else 'empty'


def listing(parts, last='and'):
    parts = list(parts)
    return parts[0] if len(parts) == 1 else ', '.join(parts[:-1]) + f' {last} ' + parts[-1] if parts else ''


class Story:
    """One run of a template, and what can be said about it."""

    def __init__(self, template, source='', direction='REQUEST', source_format='JSON', target_format='JSON', headers=None, properties=None, tree=None):
        self.template, self.source, self.direction, self.source_format, self.target_format = template, source, direction, source_format, target_format
        self.headers, self.properties = headers or {}, properties or {}
        self.mistake, self.result, self.runner = None, None, None
        self._fields = self._spans = self._given = None
        whole = runtime_template(template, direction)
        self.added = _added(template, whole)
        try:
            self.tree = tree or parse.read(whole)
        except Mistake as mistake:
            starts = [0, *(found.end() for found in re.finditer('\n', whole))]
            mistake.message, mistake.hint = (re.sub(r'\bin line (\d+)\b', lambda m: f'in line {self.line(starts[min(int(m[1]), len(starts)) - 1])}', text or '') for text in (mistake.message, mistake.hint))
            mistake.at = self.place(mistake.at)
            self.mistake, self.tree = mistake, None
            return
        text = source.strip()
        if source_format != 'XML' and text[:1] not in ('{', '['):
            try:
                text = json.dumps(normalize(source, source_format), ensure_ascii=False) if text else '{}'
            except (ValueError, TypeError, KeyError):
                text = source
        try:
            model = model_of(text or '{}', source_format, direction, self.headers if direction == 'REQUEST' else None, self.properties)
        except etree.XMLSyntaxError as exc:
            self.mistake = Mistake(f'The input is no valid XML: {short(exc.msg, 100)}.', -1)
            return
        self.runner = Runner(self.tree, model)
        self.result = self.runner.run()
        # Names for a fixed value or a list of them: <#assign ok = ["00", "000"]>.
        given = [(name, code) for one in walk(self.tree.root) if one.kind == 'assign' for name, _, code in one.items]
        self.constants = {name: code for name, code in given if code is not None and (code.kind == 'value' or code.kind == 'list' and all(one.kind == 'value' for one in code.items)) and sum(other == name for other, _ in given) == 1}

    # ---------------------------------------------------------- places and names

    def place(self, at):
        """Where something stands in the template as the person sees it."""
        for start, length in self.added:
            if at >= start + length:
                at -= length
            elif at > start:
                return start
        return at

    def ours(self, node):
        """Is this in the template itself, and not in the lines that are put in front for a request?"""
        return not any(start < node.at < start + length for start, length in self._raw())

    def _raw(self):
        found, before = [], 0
        for start, length in self.added:
            found.append((start + before, length))
            before += length
        return found

    def line(self, at):
        return self.template.count('\n', 0, self.place(at)) + 1

    def name(self, path):
        """The name that the page uses for an input field."""
        path = tuple(str(p) if not isinstance(p, int) else p for p in path)
        found = reader._source(path, self.direction)
        return found if found else path_name(path[1:] if self.direction == 'REQUEST' and path[:1] in (('request',), ('inputRequest',)) and len(path) > 1 else path)

    def called(self, node):
        """The field behind an expression, as a person would call it. None when it is no field."""
        while node.kind == 'brackets':
            node = node.a
        path = self.runner.paths.get(node)
        if path is None and node.kind in ('dot', 'key', 'name'):
            path = self._by_code(node)
        if path is None and node.kind in ('dot', 'key'):
            inner = self.called(node.a)
            own = node.name if node.kind == 'dot' else str(node.key.value) if node.key.kind == 'value' else None
            return f'{inner}.{own}' if inner and own and inner != 'the input' else own
        return None if path is None else self.name(path) if path else 'the input'

    def _by_code(self, node):
        """The same expression was read somewhere else, where it is known what it is."""
        if not hasattr(self, '_codes'):
            self._codes = {self.code(one): path for one, path in self.runner.paths.items()}
        return self._codes.get(self.code(node))

    def leaf(self, name):
        """The last part of a name, when that says enough."""
        parts = reader._bare(name).split('.') if '{' not in name else [reader._bare(p) for p in re.findall(r'(?:\{[^}]*\})?[^.{}]+', name)]
        words = [p for p in parts if not p.isdigit()]
        if name == http_status.name():
            return 'the HTTP status'
        return '.'.join(words[-1:]) or name

    def code(self, node):
        return ' '.join(self.tree.text[node.at:node.end].split())

    def value_of(self, node):
        """What the field had in this input, as a text, or None when it was missing or is not known."""
        while node.kind == 'brackets':
            node = node.a
        path = self.runner.paths.get(node)
        return self.shown(self.runner.seen.get(path)) if path else None

    def shown(self, value):
        if value is None or value.k in ('list', 'object', 'function', 'macro', 'xml') and not (value.k == 'xml' and len(value.v) == 1):
            return None
        try:
            return self.runner.text(value, Node('value', 0, 0, value='')) if value.k != 'number' else format(value.v, 'f') if value.k == 'number' else ''
        except Failure:
            return {True: 'true', False: 'false'}.get(value.v if value.k == 'switch' else None)

    # ---------------------------------------------------------- the output

    @property
    def fields(self):
        """{name: text} of the output."""
        if self.result is None:
            return {}
        if self._fields is None:
            try:
                self._fields = written_in(_readable(self.result.output), self.target_format) if self.result.output.strip() else {}
                for name, (first, last) in self.spans().items() if ',' in self.result.output else ():
                    comma = re.compile(r'\s*(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?)(?=\s*[,}\]\n])').match(self.result.output, first)
                    if comma and self.result.output.lstrip()[:1] in '{[':
                        self._fields[name] = comma[1]
            except (Unreadable, RecursionError, etree.XMLSyntaxError, ValueError):
                self._fields = {}
        return self._fields

    def spans(self):
        """{name: (start, end)} of the values in the output."""
        if self._spans is None:
            from app.transformations.template_outline import name_of
            text, found = _readable(self.result.output), {}
            start = text.lstrip()[:1]
            if start in ('{', '['):
                spans = []
                names, _ = reader._json_leaves(text, spans)
                for (path, _), (_, (first, last)) in zip(names, spans):
                    found[name_of(path)] = first[0] if isinstance(first, tuple) else first, last[1] if isinstance(last, tuple) else last
            elif start == '<':
                found = _xml_spans(text)
            else:
                found = {name_of(path): (first, last) for path, first, last, _ in _lines(text)}
            self._spans = found
        return self._spans

    def writers(self, name):
        """The pieces of the output that a field is made of."""
        if name not in self.spans():
            return []
        first, last = self.spans()[name]
        found, at = [], 0
        for piece in self.result.pieces:
            end = at + len(piece.text)
            if at < last and end > first:
                part = piece.text[max(first - at, 0):last - at]
                if part.strip().strip('"') or piece.node.kind not in ('text', 'value'):
                    found.append((piece, part))
            at = end
            if at >= last:
                break
        return found

    # ---------------------------------------------------------- an expression in words

    def say(self, node, top=True):
        """A condition in words: responseCode is “00” and amount is more than 0."""
        kind = node.kind
        if kind == 'brackets':
            return self.say(node.a, top)
        if kind == 'pair':
            if node.op in ('&&', '||'):
                # x?? && x == "1": that it is there goes without saying.
                parts = self.asked_of(node)
                said = list(dict.fromkeys(self.say(one, False) for one in parts))  # Being there and having more than spaces in it is one thing.
                words = (' and ' if node.op == '&&' else ' or ').join(said)
                return words if top or len(said) == 1 else f'({words})'
            if node.op in ('==', '!=') or node.op in ('<', '<=', '>', '>='):
                sign = {'==': 'is', '!=': 'is not', '<': 'is less than', '<=': 'is at most', '>': 'is more than', '>=': 'is at least'}[node.op]
                a, b = (node.a, node.b) if node.a.kind != 'value' else (node.b, node.a)
                if node.a.kind == 'value' and node.op not in ('==', '!='):
                    sign = {'<': 'is more than', '<=': 'is at least', '>': 'is less than', '>=': 'is at most'}[node.op]
                if b.kind == 'value' and b.value == '' and node.op in ('==', '!='):
                    return f'{self.say(a, False)} is {"" if node.op == "==" else "not "}empty'
                return f'{self.say(a, False)} {sign} {self.say(b, False)}'
            return self.code(node)
        if kind == 'not':
            inner = node.a
            while inner.kind == 'brackets':
                inner = inner.a
            if _there(inner) is not None:
                return f'{self.say(_there(inner), False)} is missing' + ('' if inner.kind == 'there' else ' or empty')
            if inner.kind == 'call' and inner.a.kind == 'builtin' and inner.a.name == 'seq_contains':
                return self.say(inner, False).replace(' is one of ', ' is none of ')
            if inner.kind == 'builtin' and inner.name in KINDS_OF:
                return f'{self.say(inner.a, False)} is not {KINDS_OF[inner.name]}'
            if inner.kind in ('dot', 'key', 'name'):
                return f'{self.say(inner, False)} is false'
            return f'not ({self.say(inner)})'
        if kind == 'there':
            return f'{self.say(node.a, False)} is there'
        if kind == 'or':
            if node.b is None or node.b.kind == 'value' and node.b.value == '':
                return self.say(node.a, False)
            return f'{self.say(node.a, False)} (or {self.say(node.b, False)} when it is missing)'
        if kind == 'value':
            return ('true' if node.value else 'false') if isinstance(node.value, bool) else quoted(node.value) if isinstance(node.value, str) else format(node.value, 'f')
        if kind == 'builtin':
            if node.name == 'has_content':
                return f'{self.say(node.a, False)} is there and not empty'
            if node.name in ('string', 'c', 'number', 'trim', 'upper_case', 'lower_case', 'boolean', 'c_upper_case', 'c_lower_case', 'json_string', 'xml', 'cn'):
                return self.say(node.a, False)
            if node.name in KINDS_OF:
                return f'{self.say(node.a, False)} is {KINDS_OF[node.name]}'
            if node.name in ('size', 'length'):
                return f'the {"number of" if node.name == "size" else "length of"} {self.say(node.a, False)}'
            if node.name in ('has_next', 'is_first', 'is_last'):
                return {'has_next': 'another entry follows', 'is_first': 'it is the first entry', 'is_last': 'it is the last entry'}[node.name]
        if kind == 'call' and node.a.kind == 'builtin' and node.args:
            inner, name, first = node.a.a, node.a.name, node.args[0]
            if name == 'seq_contains':
                return f'{self.say(first, False)} is one of {self.say(inner, False)}'
            if name in ('contains', 'starts_with', 'ends_with', 'matches'):
                return f'{self.say(inner, False)} {dict(contains="has", starts_with="begins with", ends_with="ends with", matches="fits the pattern")[name]} {self.say(first, False)}' + (' in it' if name == 'contains' else '')
            if name in ('string', 'number', 'replace'):
                return self.say(inner, False)
            if name == 'default':
                return f'{self.say(inner, False)} (or {self.say(first, False)} when it is missing)'
        if kind in ('dot', 'key', 'name'):
            name = self.called(node)
            if name:
                return self.leaf(name)
            if kind == 'name':
                fixed = self.constants.get(node.name)
                return self.say(fixed, False) if fixed is not None else node.name
        if kind == 'list' and node.items:
            return listing([self.say(one, False) for one in node.items], 'or')
        return self.code(node)

    def asked_of(self, node):
        """What a && b asks for. With x?? && x == "1" that it is there goes without saying."""
        parts = _apart(node, node.op)
        if node.op == '&&':
            asked = {self.called(_subject(one)) for one in parts if one.kind == 'pair' and _subject(one) is not None}
            parts = [one for one in parts if not (one.kind in ('there', 'builtin') and _there(one) is not None and self.called(_there(one)) in asked)] or parts
        return parts

    def because(self, node, branch, top=True):
        """Why the template went this way: ['responseCode is “05”', 'and not “00”']."""
        if node.kind == 'if':
            code = node.branches[branch][0] if branch is not None else None
            if code is not None:
                return self.say(code)
            return ' and '.join(self.deny(one) for one, _ in node.branches if one is not None)
        if node.kind == 'switch':
            kind, codes, _ = node.cases[branch]
            if codes is None:
                known = [self.say(one, False) for _, values, _ in node.cases if values for one in values]
                return f'{self.say(node.a, False)} is none of {listing(known, "or")}'
            return f'{self.say(node.a, False)} is {listing([self.say(one, False) for one in codes], "or")}'
        if node.kind == 'attempt':
            return 'what is in <#attempt> failed'
        return ''

    def deny(self, node):
        """The opposite of a condition: responseCode is not “00”."""
        while node.kind == 'brackets':
            node = node.a
        if node.kind == 'not':
            return self.say(node.a, False)
        if node.kind == 'pair' and node.op in ('&&', '||'):
            return (' or ' if node.op == '&&' else ' and ').join(dict.fromkeys(self.deny(one) for one in self.asked_of(node)))
        if node.kind == 'pair' and node.op in ('==', '!=', '<', '<=', '>', '>='):
            other = {'==': '!=', '!=': '==', '<': '>=', '<=': '>', '>': '<=', '>=': '<'}[node.op]
            return self.say(Node('pair', node.at, node.end, op=other, a=node.a, b=node.b))
        if _there(node) is not None or node.kind in ('dot', 'key', 'name') or node.kind == 'builtin' and node.name in KINDS_OF or node.kind == 'call' and node.a.kind == 'builtin' and node.a.name == 'seq_contains':
            return self.say(Node('not', node.at, node.end, a=node))
        return f'it is not so that {self.say(node)}'

    def seen_in(self, code):
        """What the fields of a condition have in this input: “responseCode is “05” in this input.”"""
        found = {}
        for one in walk(code):
            if one.kind in ('dot', 'key', 'name') and one in self.runner.paths:
                value = self.runner.seen.get(self.runner.paths[one])
                if value is None or value.k in ('text', 'number', 'switch', 'xml'):
                    found[self.name(self.runner.paths[one])] = self.shown(value)
        # body and body.payer are on the way to body.payer.name.
        return {name: value for name, value in found.items() if not any(other.startswith(name + '.') for other in found)}

    # ---------------------------------------------------------- why

    def why(self, name):
        """What fills a field of the output, and why it is this and not something else."""
        written = self.fields.get(name)
        lines, more = [], []
        parts = self.writers(name)
        about = {}
        for piece, part in parts:
            if piece.node.kind not in ('text', 'value'):
                lines += self.told(piece.node.a if piece.node.kind == 'write' else piece.node, part)
            elif part.strip().strip('"'):
                lines.append({'text': f'{quoted(part.strip().strip(chr(34)))} stands in the template itself.', 'line': self.line(piece.node.at)})
            for node, branch in piece.why:
                if self.ours(node):
                    about[node] = branch
        if len(parts) > 1 and len([1 for piece, _ in parts if piece.node.kind not in ('text', 'value')]) > 1:
            lines.insert(0, {'text': f'It is put together from {len(parts)} parts.'})
        if about and lines and len(parts) == 1 and parts[0][0].node.kind in ('text', 'value'):
            lines = []  # Why it is this text says enough.
        for node, branch in about.items():
            lines.append(self.chosen(node, branch))
            more += self.others(node, branch)
        return {'title': f'{self.leaf(name)} is {quoted(written)}', 'field': name, 'lines': _once(lines + more)}

    def chosen(self, node, branch):
        code = [one for one, _ in node.branches if one is not None] if node.kind == 'if' else [node.a] if node.kind == 'switch' else []
        here = {}
        for one in code[:(branch + 1 if branch is not None else None)]:
            here.update(self.seen_in(one))
        said = [f'{self.leaf(name)} is {quoted(value) if value is not None else "missing"}' for name, value in here.items()]
        because = self.because(node, branch)
        # “status is “00”” is the condition and the value at once.
        extra = f' In this input {listing(said)}.' if said and because not in said else ''
        return {'text': f'It is written because {because}.' + extra, 'line': self.line(node.at), 'fields': [name for name in here]}

    def others(self, node, branch):
        """What it would be if the choice went another way, when that is one short text."""
        found = []
        ways = [(at, code, body) for at, (code, body) in enumerate(node.branches)] if node.kind == 'if' else [(at, codes, body) for at, (_, codes, body) in enumerate(node.cases)] if node.kind == 'switch' else []
        for at, _, body in ways[:8]:
            if at == branch:
                continue
            said = _writes(body)
            if said:
                found.append({'text': f'{quoted(said)} when {self.because(node, at)}.'})
        return found

    def told(self, node, part='', deep=0):
        """Where the value of an expression comes from, step by step."""
        while node.kind == 'brackets':
            node = node.a
        steps = []
        if deep > 12:
            return []
        if node.kind == 'or' or node.kind == 'call' and node.a.kind == 'builtin' and node.a.name == 'default':
            inner, other = (node.a, node.b) if node.kind == 'or' else (node.a.a, node.args[0])
            there = self.runner.chose.get(node, self.value_of(inner) is not None)
            if there:
                return self.told(inner, part, deep + 1) + [{'text': f'If it were missing, {"nothing would be written" if other is None or other.kind == "value" and other.value == "" else f"{self.say(other)} would be written"}.'}]
            name = self.called(_core(inner)) or self.code(inner)
            return [{'text': f'{self.leaf(name)} is missing in this input, so {"nothing is written" if other is None or other.kind == "value" and other.value == "" else f"{self.say(other)} is used"}.', 'fields': [name]}] + (self.told(other, part, deep + 1) if other is not None and other.kind != 'value' else [])
        if node.kind == 'call' and node.a.kind == 'builtin' and node.a.name in ('then', 'switch'):
            return self.picked(node, part, deep)
        if node.kind in ('builtin', 'call') and (node if node.kind == 'builtin' else node.a).kind == 'builtin':
            built = node if node.kind == 'builtin' else node.a
            steps = self.told(built.a, part, deep + 1)
            said = _step(built.name, getattr(node, 'args', ()), self)
            return steps + ([{'text': said, 'code': f'?{built.name}' + (self.tree.text[built.end:node.end] if node.kind == 'call' else '')}] if said else [])
        if node.kind == 'call':
            inner = [step for one in node.args for step in self.told(one, '', deep + 1)]
            return [{'text': f'It is worked out by the function {self.code(node.a)}.', 'line': self.line(node.at)}, *inner]
        if node.kind == 'name' and node in self.runner.reads:
            why, code, setter = self.runner.reads[node]
            lines = [] if code is not None and code.kind == 'value' and why else self.told(code, part, deep + 1) if code is not None else [{'text': f'{node.name} holds what is written between <#assign {node.name}> and its end.', 'line': self.line(setter.at)}]
            for one, branch in why:
                if self.ours(one):
                    lines += [self.chosen(one, branch), *[]]
                    lines += self.set_elsewhere(one, branch, node.name)
            return lines
        if node.kind == 'key' and node.key.kind == 'range':
            return self.told(node.a, part, deep + 1) + [{'text': f'Only a part of it is used: {self.code(node)[len(self.code(node.a)):]}.'}]
        name = self.called(node)
        if name and node in self.runner.paths:
            value = self.shown(self.runner.seen.get(self.runner.paths[node]))
            return [{'text': f'It comes from {self.leaf(name)}' + (f', which is {quoted(value)} in this input.' if value is not None else '.'), 'fields': [name], 'line': self.line(node.at)}]
        if node.kind == 'special' and node.name == 'now':
            return [{'text': 'It is the moment at which the template runs.', 'line': self.line(node.at)}]
        if node.kind == 'value':
            return [{'text': f'{self.say(node)} stands in the template itself.', 'line': self.line(node.at)}]
        if node.kind in ('pair', 'sign'):
            inner = [step for one in ((node.a, node.b) if node.kind == 'pair' else (node.a,)) if one.kind != 'value' for step in self.told(one, '', deep + 1)]
            texts = node.kind == 'pair' and node.op == '+' and any(one.kind in ('value', 'joined') and isinstance(getattr(one, 'value', ''), str) for one in (node.a, node.b))
            return [{'text': f'It is {"put together" if texts else "calculated"}: {self.code(node)}.', 'line': self.line(node.at)}, *inner]
        if node.kind == 'joined':
            return [step for one in node.parts if not isinstance(one, str) for step in self.told(one.a, '', deep + 1)]
        return [{'text': f'It comes from {self.code(node)}.', 'line': self.line(node.at)}]

    def set_elsewhere(self, node, branch, name):
        """The other values that a variable gets in the other ways of the same choice."""
        found = []
        ways = [(at, body) for at, (_, body) in enumerate(node.branches)] if node.kind == 'if' else [(at, body) for at, (_, _, body) in enumerate(node.cases)] if node.kind == 'switch' else []
        for at, body in ways:
            if at == branch:
                continue
            for one in body:
                if one.kind == 'assign':
                    for own, sign, code in one.items:
                        if own == name and sign == '=' and code is not None and code.kind == 'value':
                            found.append({'text': f'{self.say(code)} when {self.because(node, at)}.'})
        return found

    def picked(self, node, part, deep):
        """x?then(a, b) and x?switch(…)."""
        built, args = node.a, node.args
        chose = self.runner.chose.get(built)
        here = [f'{self.leaf(name)} is {quoted(value) if value is not None else "missing"}' for name, value in self.seen_in(built.a).items()]
        if built.name == 'then':
            asked = self.say(built.a)
            said = f'It is {self.say(args[0])} when {asked}, and otherwise {self.say(args[1])}.'
            chosen = args[0] if chose else args[1]
        else:
            pairs = [f'{self.say(args[at + 1])} for {self.say(args[at])}' for at in range(0, len(args) - 1, 2)]
            said = f'It depends on {self.say(built.a)}: {", ".join(pairs)}' + (f', and {self.say(args[-1])} for anything else.' if len(args) % 2 else '.')
            chosen = args[-1] if chose is None or chose == len(args) - 1 else args[chose + 1]
        lines = [{'text': said + (f' In this input {listing(here)}.' if here else ''), 'line': self.line(node.at), 'fields': list(self.seen_in(built.a))}]
        return lines + (self.told(chosen, part, deep + 1) if chosen.kind != 'value' else [])

    # ---------------------------------------------------------- where an input goes

    def used(self, name):
        """The output fields that an input field fills, and those it decides about."""
        fills, decides = [], []
        for target in self.fields:
            for piece, _ in self.writers(target):
                if any(self.name(path) == name or self.name(path).startswith(name + '.') for path in piece.o):
                    fills.append(target)
                    break
            else:
                asked = {field for piece, _ in self.writers(target) for node, branch in piece.why if self.ours(node) for code in ([c for c, _ in node.branches if c is not None] if node.kind == 'if' else [node.a] if node.kind == 'switch' else []) for field in self.seen_in(code)}
                asked |= {field for piece, _ in self.writers(target) if piece.node.kind == 'write' for one in walk(piece.node.a) if one in self.runner.reads for node, _ in self.runner.reads[one][0] if self.ours(node) and node.kind in ('if', 'switch') for code in ([c for c, _ in node.branches if c is not None] if node.kind == 'if' else [node.a]) for field in self.seen_in(code)}
                if name in asked:
                    decides.append(target)
        return fills, decides

    # ---------------------------------------------------------- what if

    def again(self, source=None, headers=None, properties=None):
        return Story(self.template, self.source if source is None else source, self.direction, self.source_format, self.target_format, self.headers if headers is None else headers, self.properties if properties is None else properties, self.tree)

    def given(self):
        """{name: (where: body, headers or addProps, its path)} of everything in the input."""
        if self._given is not None:
            return self._given
        found = self._given = {}
        try:
            for path, _ in leaves(normalize(self.source, 'XML' if self.source.lstrip()[:1] == '<' else self.source_format)) if self.source.strip() else []:
                if path:
                    found[path_name(path)] = 'body', path
        except (ValueError, TypeError, KeyError, etree.XMLSyntaxError):
            pass
        if self.direction == 'REQUEST':
            found.update({f'headers.{key}': ('headers', (key,)) for key in self.headers})
            found.update({f'addProps.{key}': ('addProps', (key,)) for key in self.properties})
        else:
            found[http_status.name()] = 'addProps', (http_status.key(),)
        # What the template looks for and this input does not have.
        for path, there in self.result.asked.items() if self.result else ():
            name = self.name(path)
            if not there and name not in found and self.source_format != 'XML' and not any(isinstance(p, int) for p in path):
                found[name] = ('addProps' if path[0] == 'addProps' else 'headers', path[1:]) if path[0] in ('addProps', 'headers', 'header') and self.direction == 'REQUEST' and len(path) == 2 else ('body', path[1:] if self.direction == 'REQUEST' and path[0] in ('request', 'inputRequest') else path)
        return found

    def with_(self, name, value):
        """The run with another value for a field. None: without the field. Without such a field, None comes back."""
        return self.with_all({name: value})

    def with_all(self, changes):
        """The same for several fields at once."""
        given, body, new = self.given(), [], {'headers': dict(self.headers), 'addProps': dict(self.properties)}
        for name, value in changes.items():
            where, path = given.get(name, (None, ()))
            if where is None:
                return None
            if where == 'body':
                body.append((path, value))
                continue
            before = new[where].pop(path[0], None)
            if value is not None:
                new[where][path[0]] = int(value) if isinstance(before, int) and re.fullmatch(r'-?\d+', str(value)) or path[0] == http_status.key() and str(value).isdigit() else value
        source = _changed(self.source, self.source_format, body) if body else self.source
        return self.again(source=source, headers=new['headers'], properties=new['addProps']) if source is not None else None

    def compare(self, other):
        """What is different in the other run: [{'text', 'field'}], or why it stopped."""
        if not other.result.fine:
            return [{'text': other.end(), 'stops': True}]
        mine, theirs, lines = self.fields, other.fields, []
        for name in [*mine, *(n for n in theirs if n not in mine)]:
            a, b = mine.get(name), theirs.get(name)
            if a == b or _moment(a) and _moment(b):
                continue
            leaf = self.leaf(name)
            lines.append({'text': f'{leaf} is no longer sent.' if b is None else f'{leaf} is added: {quoted(b)}.' if a is None else f'{leaf} is {quoted(b)} instead of {quoted(a)}.', 'field': name})
        broken = other.broken()
        if broken and not self.broken():
            return [{'text': broken, 'stops': True}, *(lines if theirs else [])]
        return [{'text': broken, 'stops': True}] if broken and not theirs else lines

    def broken(self):
        """Why the output cannot be read, or ''."""
        text = self.result.output.strip()
        if self.target_format == 'JSON' and text[:1] in ('{', '['):
            try:
                json.loads(text)
            except ValueError as exc:
                return f'The output is no valid JSON: something is wrong in line {exc.lineno} of it, before {quoted(text[exc.pos:exc.pos + 20])}.'
        if text[:1] == '<':
            try:
                etree.fromstring(text.encode(), etree.XMLParser(resolve_entities=False, no_network=True))
            except etree.XMLSyntaxError as exc:
                return f'The output is no valid XML: {short(exc.msg, 100)}.'
        return ''

    def end(self):
        """How the run ended, in a sentence."""
        if self.mistake:
            return self.mistake.message if self.mistake.at < 0 else f'FreeMarker cannot read the template: {self.mistake.message}'
        if self.result.stopped:
            return f'The template stops with the message {quoted(self.result.stopped.message, 160)}.'
        if self.result.failure:
            failure = self.result.failure
            return f'The template stops: {self.failure()}' + (f' (line {self.line(failure.node.at)})' if failure.node is not None else '')
        return ''

    def failure(self):
        """The mistake in the words of the page: names of fields, and not of variables."""
        failure = self.result.failure
        if failure.sort == 'missing' and failure.node is not None:
            odd = re.search(r'\[\s*["\']([\w.-]+):([\w.-]+)["\']\s*\]', self.tree.text[failure.node.at:failure.node.end]) if self.source_format == 'XML' else None
            if odd and odd[1] not in self.runner.prefixes:
                return f'It looks for {odd[1]}:{odd[2]}, and nothing says what the prefix {odd[1]} stands for, so it finds nothing. ["*[local-name()=\'{odd[2]}\']"] works with every prefix.'
            name = self.called(self.chain(failure.node))
            if name and name != 'the input':
                return f'{name} is missing in the input.'
        return failure.message

    def chain(self, node):
        """body.a.b.c, when it stops at body.a."""
        core = _core(node)
        while (longer := next((one for one in walk(self.tree.root) if one.kind in ('dot', 'key') and one.a is core), None)) is not None:
            core = longer
        return core

    def needed(self, most=MOST_TRIED):
        """The input fields without which it stops by accident: it reads them, and says nothing about a missing one."""
        found, given, open_ = [], self.given(), self._open()
        asked = [name for name in dict.fromkeys(self.name(path) for path, there in self.result.asked.items() if there and path in open_) if name in given]
        for name in asked[:most]:
            other = self.with_(name, None)
            if other is not None and other.result.failure:
                found.append(name)
        return found

    def _open(self):
        """The paths that are read in some place where a missing value is not covered. Only these are worth a try."""
        covered, risky = set(), set()
        for one in walk(self.tree.root):
            if one.kind in ('or', 'there') or one.kind == 'builtin' and one.name in ('has_content', 'exists', 'if_exists', 'default', 'cn'):
                covered.update(walk(one.a) if one.a.kind == 'brackets' else (one.a,))
            elif one.kind == 'builtin' and one.name in ('number', 'date', 'datetime', 'time', 'boolean', 'eval_json', 'eval', 'switch', 'substring'):
                risky.update(walk(one.a))  # x!"" is there, and no number all the same.
        return {path for node, path in self.runner.paths.items() if node not in covered or node in risky}

    # ---------------------------------------------------------- what is wrong

    def problems(self):
        """[{'text', 'line', 'fixes': [{'edits': [{'start', 'end', 'before', 'after'}], 'text'}]}]: what stops it now, and what would stop or spoil it with another input."""
        if self.mistake:
            return [{'text': self.mistake.message + (' ' + self.mistake.hint if self.mistake.hint else ''), 'line': self.template.count('\n', 0, self.mistake.at) + 1 if self.mistake.at >= 0 else None, 'serious': True}]
        found = []
        if self.result.failure:
            failure = self.result.failure
            found.append({'text': self.end(), 'line': self.line(failure.node.at) if failure.node is not None else None, 'serious': True, 'fixes': [one for one in (self.fix(failure), self.moved(failure)) if one]})
            return found
        if self.result.stopped:
            return [{'text': self.end(), 'line': self.line(self.result.stopped.node.at), 'serious': False}]
        found += self.commas()
        found += self.unsafe()
        if self.broken() and not any(one['serious'] for one in found):
            found.insert(0, {'text': self.broken(), 'serious': True})
        return found

    def _together(self, found, one, several, text):
        """Several of the same are one thing to look at, with one fix for all."""
        if len(found) < 3:
            return [{'text': one.format(name), 'line': line, 'serious': serious, 'fixes': [fix] if fix else []} for name, line, serious, fix in found]
        names = [name for name, *_ in found]
        edits = sorted((edit for *_, fix in found if fix for edit in fix['edits']), key=lambda edit: edit['start'])
        shown = ', '.join(names[:6]) + (f' and {len(names) - 6} more' if len(names) > 6 else '')
        return [{'text': several.format(shown), 'line': found[0][1], 'serious': any(serious for _, _, serious, _ in found), 'fixes': [{'edits': edits, 'text': text}] if edits else []}]

    def commas(self):
        """Numbers that are written as 1,500."""
        found, done = [], set()
        for piece in self.result.pieces:
            node = piece.node
            if node.kind != 'write' or node in done or node.sign != '$' or not re.fullmatch(r'-?\d+(\.\d+)?|-?\d{1,3}(,\d{3})+(\.\d+)?', piece.text):
                continue
            done.add(node)
            path = self.runner.paths.get(_core(node.a))
            value = self.runner.seen.get(path) if path else None
            plain = _core(node.a) is node.a or node.a.kind in ('or', 'brackets')
            if value is None or value.k != 'number' or not plain or self.name(path) == http_status.name() or self.runner.settings.get('number_format', 'number') not in ('number', ''):
                continue
            found.append((self.leaf(self.name(path)), self.line(node.at), ',' in piece.text, self._put(node, '?c', 'Write it as a plain number')))
        return self._together([one for one in found if one[2]], '{} is a number, and it is written with a comma, as 1,500.', 'These numbers are written with a comma, as 1,500: {}.', 'Write them as plain numbers') + \
            self._together([one for one in found if not one[2]], '{} is a number. From 1000 on it would be written with a comma, as 1,000.', 'From 1000 on these numbers would be written with a comma, as 1,000: {}.', 'Write them as plain numbers')

    def unsafe(self):
        """Texts that would break the output if they had a quote or an & in them."""
        odd = 'O"N\\' if self.target_format == 'JSON' else 'A&B<'
        if self.target_format not in ('JSON', 'XML') or self.broken():
            return []
        way = 'json_string' if self.target_format == 'JSON' else 'xml'
        sign = 'a quote or a line break' if way == 'json_string' else '& or <'
        found, places, done = [], [], set()
        for piece in self.result.pieces:
            node = piece.node
            if node.kind != 'write' or node in done:
                continue
            done.add(node)
            core = _core(node.a)
            path = self.runner.paths.get(core)
            value = self.runner.seen.get(path) if path else None
            if value is None or value.k not in ('text', 'xml') or not self.ours(node):
                continue
            places.append((node, path))
        # All at once first: the marks that come out as they went in are not made safe. Where that stops the template, one by one.
        whole = self.with_all({self.name(path): odd for _, path in places}) if places else None
        loose = {piece.node for piece in whole.result.pieces if odd in piece.text} if whole is not None and whole.result.fine else None
        for node, path in places[:None if loose is not None else 60]:
            if loose is not None and node not in loose:
                continue
            if loose is None or len(loose) <= 40:
                other = self.with_(self.name(path), odd)
                if other is None or not other.result.fine or not other.broken():
                    continue
            found.append((self.leaf(self.name(path)), self.line(node.at), False, self._put(node, '?' + way, f'Add ?{way}')))
        return self._together(found, 'If {} ever has %s in it, the whole message is broken.' % sign, 'If one of these ever has %s in it, the whole message is broken: {}.' % sign, f'Add ?{way} to all')

    def _put(self, node, end, text):
        """${x} becomes ${x?c}, and ${x!""} becomes ${(x!"")?c}."""
        code = node.a
        inner = self.tree.text[code.at:code.end]
        if code.kind in ('or', 'pair', 'not', 'sign', 'range'):
            inner = f'({inner})'
        return self._swap(code, inner + end, text)

    def _swap(self, code, after, text):
        start, end = self.place(code.at), self.place(code.end)
        before = self.template[start:end]
        if before != self.tree.text[code.at:code.end]:
            return None  # It stands in the lines that are put in front.
        return {'edits': [{'start': start, 'end': end, 'before': before, 'after': after}], 'text': text}

    def moved(self, failure):
        """The input has the field in another place, as it is after a change of the contract."""
        node = failure.node
        if failure.sort != 'missing' or node is None or self.source_format == 'XML' or not re.search(r'<#assign\s+body\s*=\s*JsonUtils\.getJsonAsMap\(input\)', self.template):
            return None
        core = self.chain(node)
        own = core.name if core.kind == 'dot' else core.key.value if core.kind == 'key' and core.key.kind == 'value' else None
        there = [name for name, (where, path) in self.given().items() if where == 'body' and path and path[-1] == own and self.with_(name, None) is not None and not any(isinstance(p, int) for p in path)]
        if len(there) != 1 or not re.fullmatch(r'[A-Za-z_]\w*(\.[A-Za-z_]\w*)*', there[0]):
            return None
        return self._swap(core, f'body.{"request." if self.direction == "REQUEST" else ""}{there[0]}', f'Use {there[0]}')

    def fix(self, failure):
        """What would put it right, when there is one sensible way."""
        node = failure.node
        if node is None:
            return None
        text = self.tree.text
        if failure.sort == 'missing' and node.kind in ('dot', 'key', 'name', 'brackets', 'or', 'builtin', 'call'):
            core = self.chain(node)
            whole = next((one for one in walk(self.tree.root) if one.kind == 'or' and one.at <= node.at and node.end <= one.end and one.a.kind != 'brackets'), None)
            if whole is not None:
                # a.b!"" does not cover a missing a.
                return self._swap(whole, f'({text[whole.a.at:whole.a.end]})' + text[whole.a.end:whole.end], 'Cover every step with brackets')
            setter = next(((name, code) for one in walk(self.tree.root) if one.kind == 'assign' for name, _, code in one.items if code is not None and code.at <= core.at and core.end <= code.end), None)
            if setter and any(one.kind == 'dot' and one.a.kind == 'name' and one.a.name == setter[0] for one in walk(self.tree.root)):
                return self._swap(core, f'({text[core.at:core.end]})!{{}}', 'Go on without it when it is missing')
            return self._swap(core, f'({text[core.at:core.end]})!""', 'Write nothing when it is missing')
        if failure.sort == 'kind' and failure.more.get('both') and node.kind == 'pair':
            kinds = failure.more.get('wanted'), failure.more.get('got')
            if set(kinds) == {'text', 'number'}:
                literal = next((one for one in (node.a, node.b) if one.kind == 'value'), None)
                if literal is not None:
                    return self._swap(literal, literal.value if isinstance(literal.value, str) and re.fullmatch(r'-?\d+(\.\d+)?', literal.value) and not re.match(r'0\d', literal.value) else f'"{text[literal.at:literal.end].strip(chr(34))}"', 'Compare it with a value of the same kind')
        if failure.sort == 'kind' and failure.more.get('wanted') == 'number' and failure.more.get('got') == 'text' and node.kind in ('dot', 'key', 'name', 'brackets', 'or'):
            return self._swap(node, (f'({text[node.at:node.end]})' if node.kind == 'or' else text[node.at:node.end]) + '?number', 'Read it as a number')
        if failure.sort == 'kind' and failure.more.get('wanted') == 'text' and failure.more.get('got') == 'switch':
            return self._swap(node, (f'({text[node.at:node.end]})' if node.kind in ('pair', 'or', 'not') else text[node.at:node.end]) + '?c', 'Write true or false')
        return None

    # ---------------------------------------------------------- the whole

    def summary(self):
        """The template in a few lines: what it sends, what decides, and what has to be there."""
        nodes = [one for one in walk(self.tree.root) if one.kind in ('if', 'switch', 'loop', 'stop', 'use', 'macro', 'call') and self.ours(one)]
        fields = self.fields
        lines = [{'text': f'It writes {len(fields)} {"field" if len(fields) == 1 else "fields"} as {self.target_format} from {self.source_format}.'}]
        checks = [one for one in nodes if one.kind == 'stop']
        choices = [one for one in nodes if one.kind in ('if', 'switch') and not any(inner.kind == 'stop' for inner in walk(one))]
        for one in choices[:12]:
            said = self.choice(one)
            if said:
                lines.append({'text': said, 'line': self.line(one.at)})
        for one in [n for n in nodes if n.kind == 'loop'][:4]:
            lines.append({'text': f'It repeats a part for every entry of {self.say(one.source)}.', 'line': self.line(one.at)})
        for one in checks[:8]:
            when = self.stops_when(one)
            lines.append({'text': f'It stops when {when}.' if when else 'It stops here.', 'line': self.line(one.at)})
        return _once(lines)

    def choice(self, node):
        ways = [(at, body) for at, (_, body) in enumerate(node.branches)] if node.kind == 'if' else [(at, body) for at, (_, _, body) in enumerate(node.cases)]
        said = []
        for at, body in ways[:6]:
            made = _writes(body) or next((f'{own} = {self.say(code)}' for one in body if one.kind == 'assign' for own, _, code in one.items if code is not None), None)
            if made is None:
                return f'A part of it is only written when {self.because(node, 0)}.' if len(ways) == 1 else None
            last = node.kind == 'if' and node.branches[at][0] is None or node.kind == 'switch' and node.cases[at][1] is None
            said.append(f'{made if " = " in made else quoted(made)} ' + ('otherwise' if last else f'when {self.because(node, at)}'))
        return ('It writes ' + ', '.join(said) + '.') if said else None

    def stops_when(self, stop):
        """The conditions around a <#stop>."""
        found = []
        for one in walk(self.tree.root):
            if one.kind == 'if':
                for at, (code, body) in enumerate(one.branches):
                    if any(inner is stop for inner in walk(body)):
                        found.append(self.because(one, at))
        return ' and '.join(found)

    def stops(self):
        """Every way in which it stops: its own checks, and the fields it cannot do without."""
        lines = []
        for one in walk(self.tree.root):
            if one.kind == 'stop' and self.ours(one):
                when = self.stops_when(one)
                lines.append({'text': f'When {when}' if when else 'Always', 'line': self.line(one.at), 'message': self.say(one.a) if one.a is not None else ''})
                lines[-1]['text'] += f': {lines[-1].pop("message")}.' if one.a is not None else '.'
        need = self.needed()
        stated = ' '.join(line['text'] for line in lines)
        rest = [name for name in need if self.leaf(name) not in stated]
        if rest:
            shown = ', '.join(self.leaf(name) for name in rest[:12]) + (f' and {len(rest) - 12} more' if len(rest) > 12 else '')
            lines.append({'text': f'When {"one of these is" if len(rest) > 1 else "this is"} missing: {shown}. The template has no check for {"them" if len(rest) > 1 else "it"}, and nothing to write instead.', 'fields': rest})
        return lines


# ------------------------------------------------------------------ small things

def _readable(text):
    """1,500 in JSON breaks it. To name the fields it is read as 1500, at the same place."""
    return re.sub(r'(?<=[:\[,\s])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?=\s*[,}\]\n])', lambda m: m[0].replace(',', '').ljust(len(m[0])), text) if text.lstrip()[:1] in ('{', '[') else text


def _added(template, whole):
    """[(place in the template, length)] of the lines that a request gets in front."""
    if whole == template:
        return []
    found, at, seen = [], 0, 0
    while True:
        start = whole.find('\n' + CONTEXT_MARKER, at)
        if start < 0:
            return found
        place = start - seen
        length = next((n for n in range(len(CONTEXT_MARKER), 2000) if whole[start + n:start + n + 200] == template[place:place + 200]), 0)
        if not length:
            return found
        found.append((place, length))
        seen += length
        at = start + length


def _apart(node, sign):
    while node.kind == 'brackets':
        node = node.a
    return [*_apart(node.a, sign), *_apart(node.b, sign)] if node.kind == 'pair' and node.op == sign else [node]


def _there(node):
    """What x?? and x?has_content ask about."""
    if node.kind == 'there' or node.kind == 'builtin' and node.name in ('has_content', 'exists'):
        return _core(node.a)
    return None


def _subject(node):
    """The field that a comparison is about."""
    a = node.a if node.a.kind != 'value' else node.b
    return _core(a)


def _core(node):
    """The field in the middle of ((body.x)!"")?trim."""
    while True:
        if node.kind in ('brackets', 'or', 'builtin', 'there') or node.kind == 'call' and node.a.kind == 'builtin':
            node = node.a
        else:
            return node


def _writes(body):
    """The text that a branch writes, when it is one short text and nothing else."""
    said = ''
    for node in body:
        if node.kind == 'text':
            said += node.text
        elif node.kind == 'write' and node.a.kind == 'value':
            said += str(node.a.value)
        else:
            return None
    said = said.strip().strip(',').strip().strip('"')
    return said if said and len(said) <= 60 and not re.search(r'[{}<>]|":', said) else None


KINDS_OF = {'is_number': 'a number', 'is_string': 'a text', 'is_boolean': 'true or false', 'is_sequence': 'a list', 'is_enumerable': 'a list', 'is_hash': 'an object', 'is_hash_ex': 'an object'}
STEPS = {'c': 'It is written as a plain number.', 'trim': 'Spaces around it are taken away.', 'upper_case': 'It is written in capitals.', 'lower_case': 'It is written in small letters.', 'number': 'It is read as a number.', 'json_string': '', 'xml': '', 'html': '', 'long': 'It becomes the milliseconds since 1970.', 'boolean': 'It is read as true or false.',
         'cap_first': 'Its first letter becomes a capital.', 'first': 'The first entry is taken.', 'last': 'The last entry is taken.', 'size': 'They are counted.', 'round': 'It is rounded to a whole number.', 'number_to_datetime': 'It is read as milliseconds since 1970.'}


def _step(name, args, story):
    """What one built-in does to the value, in a sentence. '' for what only makes it safe to write."""
    values = [story.say(one) for one in args]
    if name in ('string', 'date', 'datetime', 'time') and args:
        return f'It is {"written as" if name == "string" else "read as a date of the form"} {values[0]}.'
    if name == 'string':
        return ''
    if name == 'replace' and len(args) >= 2:
        plain = args[0].value if args[0].kind == 'value' else None
        if plain in ('^0', '^0+') and args[1].kind == 'value':
            return f'The 0 in front is replaced by {values[1]}.' if args[1].value else 'The 0 in front is taken away.'
        return f'{values[0]} in it is replaced by {values[1]}.' if args[1].kind != 'value' or args[1].value else f'{values[0]} is taken out of it.'
    if name in ('left_pad', 'right_pad') and args:
        return f'It is filled up to {values[0]} characters' + (f' with {values[1]}.' if len(args) > 1 else '.')
    if name in STEPS:
        return STEPS[name]
    about = language.BUILT_INS.get(name)
    return f'{about[0].split(". ")[0].rstrip(".")}.' if about else ''


def _once(lines):
    seen, found = set(), []
    for line in lines:
        if line['text'] not in seen:
            seen.add(line['text'])
            found.append(line)
    return found


def _moment(value):
    """Is this the time of the run? It is different every time."""
    return bool(value) and bool(re.fullmatch(r'20\d\d-\d\d-\d\d.{0,20}|20\d{12}\d*|1[6-9]\d{8}(\d{3})?|\d\d/\d\d/20\d\d.{0,10}', str(value)))


def _changed(source, fmt, changes):
    """The input with other values at some places, or without them: [(path, value)]. None when there is no such place."""
    if fmt == 'XML' or source.lstrip()[:1] == '<':
        from app.freemarker.values import way
        root = etree.fromstring(source.strip().encode(), etree.XMLParser(resolve_entities=False, no_network=True))
        places = {tuple(map(str, way(node))): node for node in root.iter() if isinstance(node.tag, str)}
        for path, value in changes:
            if str(path[-1]).startswith('@'):
                node = places.get(tuple(map(str, path[:-1])))
                if node is None:
                    return None
                node.attrib.pop(path[-1][1:], None) if value is None else node.set(path[-1][1:], str(value))
                continue
            node = places.get(tuple(map(str, path)))
            if node is None or value is None and node.getparent() is None:
                return None
            if value is None:
                node.getparent().remove(node)
                continue
            for child in list(node):
                node.remove(child)
            node.text = str(value)
        return etree.tostring(root, encoding='unicode')
    try:
        data = json.loads(source, parse_float=Decimal) if source.lstrip()[:1] in ('{', '[') else normalize(source, fmt)
        for path, value in changes:
            node = data
            for part in path[:-1]:
                node = node.setdefault(part, {}) if isinstance(node, dict) and value is not None else node[part]
            if value is None:
                del node[path[-1]]
                continue
            before = node.get(path[-1]) if isinstance(node, dict) else node[path[-1]]
            if isinstance(before, bool) and str(value).lower() in ('true', 'false'):
                value = str(value).lower() == 'true'
            elif isinstance(before, (int, Decimal)) and not isinstance(before, bool) and re.fullmatch(r'-?\d+(\.\d+)?', str(value)):
                value = Decimal(str(value)) if '.' in str(value) else int(value)
            node[path[-1]] = value
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return json.dumps(data, ensure_ascii=False, default=lambda one: int(one) if one == one.to_integral_value() else float(one))


def _xml_spans(text):
    """{name: (start, end)} of the texts and attributes of XML output."""
    stack, found, root = [], {}, None
    for match in re.finditer(r'<!--.*?-->|<\?.*?\?>|<!\[CDATA\[.*?\]\]>|<(/?)([\w.:-]+)((?:[^<>"\']|"[^"]*"|\'[^\']*\')*?)(/?)>', text, re.S):
        if match[2] is None:
            continue
        if match[1]:
            if stack:
                node = stack.pop()
                node['end'] = match.start()
            continue
        attributes = [(one[1], match.start(3) + one.start(2) + 1, match.start(3) + one.end(2) - 1) for one in re.finditer(r'([\w.:-]+)\s*=\s*("[^"]*"|\'[^\']*\')', match[3])]
        node = {'name': match[2], 'start': match.end(), 'end': match.end(), 'children': [], 'attributes': attributes}
        (stack[-1]['children'] if stack else []).append(node)
        root = root or node
        if not match[4]:
            stack.append(node)
    if root is None:
        return {}
    spaces = {}

    def tag(name, here):
        prefix, _, own = name.rpartition(':')
        space = here.get(prefix)
        return f'{{{space}}}{own}' if space else own

    def go(node, path, here):
        here = {**here, **{(name.partition(':')[2] if ':' in name else ''): text[a:b] for name, a, b in node['attributes'] if name == 'xmlns' or name.startswith('xmlns:')}}
        path = path + (tag(node['name'], here),) if not path or path[-1] is not None else path[:-1]
        for name, a, b in node['attributes']:
            if not name.startswith('xmlns'):
                found[path_name(path + ('@' + name.split(':')[-1],))] = a, b
        names = [tag(child['name'], {**here, **{(n.partition(':')[2] if ':' in n else ''): text[a:b] for n, a, b in child['attributes'] if n.startswith('xmlns')}}) for child in node['children']]
        if not names:
            found[path_name(path)] = node['start'], node['end']
        seen = {}
        for child, name in zip(node['children'], names):
            step = path + (name,)
            if names.count(name) > 1:
                step += (seen.get(name, 0),)
                seen[name] = seen.get(name, 0) + 1
            go(child, (*step, None), here)
    go(root, (), spaces)
    return found
