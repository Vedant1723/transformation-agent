"""Changing one thing in a template and nothing else, whoever wrote it.

A change is small and says what is wanted, not how:
  {'target': 'payment.phone', 'source': 'payer.msisdn'}        another input field; =MOBILE a fixed value; @text:Bill {account}; @now:yyyy-MM-dd
  {'target': 'payment.date', 'format': 'date:...>yyyyMMdd'}     how the value is written; none for as it is
  {'target': 'status', 'rule': {'branches': [...], 'else': …}}  a value that depends on a condition
  {'target': 'remarks', 'remove': True}, {'target': 'ref', 'rename': 'reference'}, {'add': 'payment.channel', 'source': '=USSD'}
  {'check': {'field': 'payer.msisdn', 'type': 'required'}}, {'drop_check': 0}
After every change the template is read again. When anything else moved with it, the change is refused and says so.
"""
import json
import re

from app.transformations import billing_terms, conversions, template_reader as reader
from app.transformations.business_conditions import OPERATORS, render as render_condition
from app.transformations.template_outline import MARKER, _bare, outline
from app.transformations.template_reader import Unreadable
from app.transformations.workbench import expression, literal, validation_blocks


class Cannot(ValueError):
    """The change could not be made without touching something else. The message says why."""


def parts_of(name):
    """items.0.{urn:x}code as its parts."""
    return tuple(int(p) if p.isdigit() else p for p in re.findall(r'(?:\{[^}]*\})?[^.{}]+', name))


def _key(row):
    """What must stay the same about every other value."""
    return row.how, row.source, MARKER.sub('\0', row.text), json.dumps(row.rule, default=str), row.format, tuple(row.sources)


class Editor:
    def __init__(self, template, direction='REQUEST', source_format='JSON', target_format='JSON', given=None, wanted=None):
        """given: {name: value} of the input sample. wanted: {name: value} of an output with the same fields, for how values are written."""
        self.direction, self.source_format, self.target_format = direction, source_format, target_format
        self.given, self.wanted = given or {}, wanted or {}
        self.now = outline(template, direction, target_format)
        self.said = []

    @property
    def template(self):
        return self.now.template

    # -------------------------------------------------------------- finding things

    def row(self, target):
        found = [r for r in self.now.rows if r.target == target] or [r for r in self.now.rows if re.sub(r'\.0(?=\.|$)', '', r.target) == re.sub(r'\.0(?=\.|$)', '', target)]
        if not found:
            raise Cannot(f'The template has no field {target}.')
        return found[0]

    def scope(self, at):
        """The variables at a place in the template: those it sets, and those of the lists around it."""
        env = dict(self.now.env)
        for name, code, start, end in self.now.blocks:
            if name in ('list', 'foreach') and start < at < end:
                found = re.match(r'(.*\S)\s+as\s+(\w+)(?:\s*,.*)?$', code, re.S)
                value = reader._read(found[1], env, self.now.free) if found else None
                if value and len(value.paths) == 1:
                    env[found[2]] = reader.Value([value.paths[0] + (0,)], 'direct')
        return env

    def reference(self, name, at):
        """How the template at this place reads an input field: the shortest way through its own variables."""
        path = parts_of(name)
        if self.given and name not in self.given and not any(n.startswith(name + '.') for n in self.given):
            raise Cannot(f'The input has no field {name}.')
        env, metadata = self.scope(at), self.direction == 'REQUEST' and path[0] in ('headers', 'addProps')
        xml = self.source_format == 'XML' and not metadata
        wrapped = self.direction == 'REQUEST' and not metadata and (bool(re.search(r'\bbody\s*(?:\.request\b|\["request"\])', self.template)) or not re.search(r'\bbody\s*[.\[]', self.template))
        inside = path[1:] if xml else path  # The document element is the input itself.
        full = (('request',) if wrapped else ()) + inside
        best = None
        for variable, value in env.items():
            if variable[0] == '#' or value.how != 'direct' or len(value.paths) != 1 or value.text is not None or not re.fullmatch(r'\w+', variable):
                continue
            start = value.paths[0]
            start = start[1:] if start and start[0] in ('request', 'inputRequest') and not wrapped else start
            # A list variable reaches the item it stands for; other variables only help when they are the input, or a part that was given a name.
            if full[:len(start)] == start and len(start) < len(full) or start and full == start:
                used = len(re.findall(rf'(?<![\w.]){re.escape(variable)}\s*[.\[]', self.template))
                rank = (len(start) if 0 in start else 0, len(start) if used > 1 else 0, variable == 'body', used)
                if variable in ('input', 'xml', 'headers', 'header', 'inputHeaders', 'addProps', 'additionalProperties') and not used:
                    continue
                if best is None or rank > best[0]:
                    best = (rank, variable, full[len(start):])
        if best is None:
            if self.now.free:
                return '.'.join(map(str, path))
            best = ((), 'body', full)
        _, variable, rest = best
        # expression() knows how every name is written, XML with namespaces included.
        return variable + expression(('x', *rest) if xml else rest or ('x',), 'XML' if xml else 'JSON', 'RESPONSE')[4:] if rest else variable

    # -------------------------------------------------------------- writing values

    def kind(self, row, value=None):
        if row.fmt != 'JSON':
            return {'XML': 'xml', 'ISO': 'iso'}.get(row.fmt, 'form')
        if row.quoted:
            return 'text'
        sample = self.wanted.get(row.target)
        said = self.template[row.start:row.end]
        if isinstance(sample, bool) or re.fullmatch(r'\s*(true|false)\s*', said) or '?boolean' in said:
            return 'boolean'
        if isinstance(sample, (int, float)) or re.fullmatch(r'\s*-?\d+(\.\d+)?\s*', said) or '?c}' in said or '?number' in said:
            return 'number'
        if sample is None and isinstance(value, bool):
            return 'boolean'
        return 'number' if sample is None and isinstance(value, (int, float)) else 'text'

    def written(self, row, source, conversion=None):
        """(text for the output, what it says) of a new source."""
        at, escaped = row.start, bool(re.search(r'<#escape\b|output_format\s*=\s*["\']?(?:XML|HTML|XHTML)', self.template))
        if source.startswith('='):
            text, kind = source[1:], self.kind(row)
            if kind == 'boolean' and text.lower() in ('true', 'false') or kind == 'number' and re.fullmatch(r'-?\d{1,18}(\.\d+)?', text):
                return conversions.fixed(json.loads(text.lower()), kind), text
            if kind in ('boolean', 'number', 'text') and text == 'null' and not row.quoted:
                return 'null', 'null'
            if row.fmt == 'ISO' and re.search(r'[\r\n]', text):
                raise Cannot('A value of an ISO message cannot have line breaks.')
            return conversions.fixed(text, 'text' if kind in ('boolean', 'number') else kind), text
        if source.startswith('@now'):
            pattern = source[5:] or 'yyyy-MM-dd HH:mm:ss'
            if not conversions.valid(f'date:yyyy>{pattern}'):
                raise Cannot(f'{pattern} is not a date pattern.')
            kind = self.kind(row)
            return conversions.place(conversions.write_now(pattern), 'iso' if kind != 'text' else 'text', strict=True).replace('?json_string', ''), 'the time it is sent'
        if source.startswith('@text:'):
            pieces, kind = re.findall(r'\{[^{}]+\}|[^{}]+|[{}]', source[6:]), self.kind(row)
            kind = 'text' if kind in ('number', 'boolean') else kind
            said = ''
            for piece in pieces:
                if piece[0] == '{' and len(piece) > 2:
                    said += conversions.place(self.reference(piece[1:-1], at), kind, missing_as=self.absent(piece[1:-1]), escaped=escaped, number=self.numeric(piece[1:-1])).strip('"' if kind == 'text' else '')
                else:
                    plain = conversions.fixed(piece, kind)
                    said += plain[1:-1] if kind == 'text' and plain[:1] == '"' else plain
            return (f'"{said}"' if kind == 'text' else said), source[6:]
        value = self.given.get(source)
        kind = self.kind(row, value)
        if conversion is None:
            conversion = self.conversion(row, source)
        path, target = parts_of(source), parts_of(row.target)
        key = self.direction == 'REQUEST' and any((billing_terms.concept(p) or ('',))[0] in ('phone', 'account', 'amount', 'our reference') for p in (target, path))
        return conversions.place(self.reference(source, at), kind, conversion, key, self.absent(source), escaped=escaped, number=self.numeric(source)), source

    def numeric(self, source):
        """Does the input have a number here, while the template leaves open how numbers become text? Then 1500 must not turn into 1,500."""
        value = self.given.get(source)
        return isinstance(value, (int, float)) and not isinstance(value, bool) and not re.search(r'<#setting\s+[^>]*number_format|number_format\s*=', self.template)

    def absent(self, name):
        return '[0]' if self.source_format == 'XML' and not name.startswith(('headers.', 'addProps.')) else ''

    def conversion(self, row, source):
        """How the value has to be written: from both samples, or else as the template wrote it until now."""
        sample, value = self.wanted.get(row.target), self.given.get(source)
        found = conversions.propose(sample, value, parts_of(row.target), parts_of(source)) if sample not in (None, '') and value not in (None, '') else None
        if found:
            return found[0]
        kept = row.format or ''
        if kept.startswith('date:') and value not in (None, ''):
            from app.transformations.meaning import read_date
            before = read_date(value, True)
            after = kept.partition('>')[2]
            return '' if not before or before[1] == after else f'date:{before[1]}>{after}'
        return kept if sample in (None, '') else ''

    # -------------------------------------------------------------- one change

    def load_input(self):
        """A template of fixed values does not read its input yet."""
        if not self.now.free and not re.search(r'<#(?:assign|global)\s+\w+\s*=\s*(?:JsonUtils\.|xml\s*\[|input\b)|\bbody\b(?!\s*=)|\binput\b', self.template) or self.now.free and not any(r.marks for r in self.now.rows):
            load = "xml['child::node()']" if self.source_format == 'XML' else 'JsonUtils.getJsonAsMap(input)'
            self.now = outline(f'<#assign body = {load}>\n' + self.template, self.direction, self.target_format)

    def put(self, start, end, text):
        """The template with this part replaced."""
        return self.template[:start] + text + self.template[end:]

    def settle(self, template, moved=(), gone=(), new=()):
        """Accept the new text when only what was meant to change did."""
        try:
            after = outline(template, self.direction, self.target_format)
        except Unreadable as exc:
            raise Cannot(f'This change would break the template: {exc}.') from exc
        before = {r.target: _key(r) for r in self.now.rows if r.target not in (*moved, *gone)}
        now = {r.target: _key(r) for r in after.rows if r.target not in (*moved, *new)}
        if before != now:
            other = next(iter({t for t in {*before, *now} if before.get(t) != now.get(t)}))
            raise Cannot(f'This would change {other} too, because the template writes them together. Change it in the code.')
        self.now = after

    def apply(self, change):
        for name, action in (('check', self.add_check), ('drop_check', self.drop_check), ('add', self.add)):
            if name in change:
                return action(change)
        if change.get('rule') or (change.get('source') or '=')[0] != '=':
            self.load_input()
        row = self.row(change['target'])
        if row.start is None:
            raise Cannot(f'{row.target} is written by something that only shows when the template runs. Change it in the code.')
        if change.get('remove'):
            return self.remove(row)
        if change.get('rename'):
            return self.rename(row, change['rename'])
        if change.get('rule'):
            return self.set_rule(row, change['rule'])
        source, conversion = change.get('source'), change.get('format')
        if conversion is not None and not conversions.valid(conversion):
            raise Cannot(f'The format {conversion} is not known.')
        if source is None:
            source = row.source
            if not source or source.startswith('@') or conversion is None:
                raise Cannot(f'{row.target} has no input field whose value can be converted.')
            source = self.own_name(source)
        self.set_source(row, source, conversion)

    def own_name(self, name):
        """The sample's own name for a field that the template reads: with the document element and namespaces of an XML sample."""
        if name in self.given or not self.given:
            return name
        bare = lambda n: [re.sub(r'^\{[^}]*\}', '', str(p)) for p in parts_of(n)]
        wanted = bare(name)
        return next((n for n in self.given if bare(n)[-len(wanted):] == wanted), name)

    def set_source(self, row, source, conversion=None):
        template = None
        simple = row.how in ('direct', 'changed') and row.source and not row.source.startswith('@') and len(row.marks) == 1 and row.marks[0][1]
        if simple and conversion is None and source[:1] not in '=@' and row.format in ('', None) and (not self.numeric(source) or '?c' in row.marks[0][1][2]):
            fresh = '' if row.format is None else self.conversion(row, source)
            if not fresh:
                # Only the name of the field changes; everything else in the expression stays.
                template = self.swap(row, source)
        if template is None:
            text, _ = self.written(row, source, '' if conversion == conversions.AS_IS else conversion)
            template = self.put(row.start, row.end, text)
            if conversions.needs_locale(conversion or '') or "string(\"0." in text or 'MMM' in text:
                template = template if 'locale' in template else '<#setting locale="en_US">\n' + template
        self.settle(template, moved=(row.target,))
        after = next((r for r in self.now.rows if r.target == row.target), None)
        if after is None:
            raise Cannot(f'This change would remove {row.target}. Change it in the code.')
        self.said.append(f'{row.target} now ' + ('is always ' + (source[1:] or 'empty') if source[0:1] == '=' else 'is the time it is sent' if source.startswith('@now') else 'is the text ' + source[6:] if source.startswith('@text:') else
                         f'comes from {source}' + (f', {conversions.label(after.format, self.given.get(self.own_name(source)))}' if after.format else '')))

    def swap(self, row, source):
        """The template with only the field name replaced in this expression, or None when it is not written plainly."""
        _, (start, end, code, env, called) = row.marks[0]
        before = code
        old, new = row.marks[0][0].paths[0], self.reference(source, row.start)
        tokens = [m for m in reader.TOKEN.finditer(code) if not m[0].isspace()]
        words, found, i = [m[0] for m in tokens], [], 0
        while i < len(words):
            word = words[i]
            if reader._quoted(word) and '${' in word:
                return None
            if reader.NAME.match(word) and word not in reader.WORDS and (not i or words[i - 1] not in ('.', '?')):
                parts, after, call = reader._reference(words, i, env)
                value = env.get(word)
                paths = [p + tuple(parts) for p in value.paths] if value is not None else [(word, *parts)] if self.now.free else []
                if not call and paths == [old]:
                    found.append((tokens[i].start(), tokens[after - 1].end()))
                i = max(after, i + 1)
                continue
            i += 1
        if not found:
            return None
        for first, last in reversed(found):
            code = code[:first] + new + code[last:]
        inside = self.template[start:end]
        if called:
            return self.put(start, end, inside.replace(before, code, 1)) if before in inside else None
        return self.put(start, end, inside[:2] + code + '}') if inside.startswith('${') else None

    def set_rule(self, row, rule):
        branches, other = rule.get('branches') or [], rule.get('else', '')
        if not 1 <= len(branches) <= 10 or any(b.get('operator') not in OPERATORS or not b.get('field') for b in branches):
            raise Cannot('A rule needs one to ten conditions, each with a field and a comparison.')
        kind = self.kind(row)

        def constant(value):
            if kind == 'boolean' and str(value).lower() in ('true', 'false') or kind == 'number' and re.fullmatch(r'-?\d+(\.\d+)?', str(value)):
                return str(value).lower()
            if kind in ('text', 'number', 'boolean'):
                return 'null' if value is None else conversions.fixed(str(value), 'text')
            return conversions.fixed('' if value is None else str(value), kind)
        paths = {b['field']: parts_of(b['field']) for b in branches}
        references = {path: self.reference(field, row.start) for field, path in paths.items()}
        text = render_condition({'branches': branches, 'else': other}, references.__getitem__, constant, literal, self.source_format, paths)
        self.settle(self.put(row.start, row.end, text), moved=(row.target,))
        self.said.append(f'{row.target} now depends on {branches[0]["field"]}')

    # -------------------------------------------------------------- fields that come, go or get another name

    def remove(self, row):
        text, start, end = self.template, row.start, row.end
        if row.fmt == 'JSON':
            if not row.key or row.key[0] is None:
                raise Cannot(f'{row.target} is an item of a list. Remove it in the code.')
            start = row.key[0]
            own_line = re.search(r'(?:^|\n)[ \t]*$', text[:start])
            after = re.match(r'\s*,[ \t]*\n?' if own_line else r'\s*,[ \t]*', text[end:])
            before = re.search(r',\s*$', text[:start])
            if after:
                end += after.end()
                start -= len(re.search(r'[ \t]*$', text[:start])[0]) if own_line and after[0].endswith('\n') else 0
            elif before:
                start = before.start()
        elif row.fmt == 'XML':
            opened, closed = re.search(r'<[^<>/!?][^<>]*>$', text[:start]), re.match(r'</[^<>]*>[ \t]*\n?', text[end:])
            if not opened or not closed:
                raise Cannot(f'{row.target} cannot be removed on its own. Remove it in the code.')
            start, end = opened.start(), end + closed.end()
            start -= len(re.search(r'[ \t]*$', text[:start])[0]) if closed[0].endswith('\n') else 0
        else:
            start = row.key[0]
            end += 1 if text[end:end + 1] in ('\n', '&') else 0
        self.settle(self.put(start, end, ''), gone=(row.target,))
        self.said.append(f'{row.target} is no longer sent')

    def rename(self, row, name):
        name, last = name.strip(), re.sub(r'^\{[^}]*\}', '', str(row.path[-1]))
        if not re.fullmatch(r'[\w.\-:$@]{1,120}', name):
            raise Cannot('A field name can have letters, digits, dots, dashes and underscores.')
        text = self.template
        if row.fmt == 'JSON' and row.key and row.key[0] is not None:
            template = self.put(row.key[0], row.key[1], json.dumps(name, ensure_ascii=False))
        elif row.fmt == 'XML':
            opened, closed = re.search(r'<((?:[\w.\-]+:)?)' + re.escape(last) + r'(\s[^<>]*)?>$', text[:row.start]), re.match(r'</((?:[\w.\-]+:)?)' + re.escape(last) + r'\s*>', text[row.end:])
            if not opened or not closed:
                raise Cannot(f'{row.target} cannot be renamed on its own. Rename it in the code.')
            template = text[:opened.start()] + f'<{opened[1]}{name}{opened[2] or ""}>' + text[row.start:row.end] + f'</{closed[1]}{name}>' + text[row.end + closed.end():]
        elif row.fmt in ('ISO', 'FORM'):
            template = text[:row.key[0]] + name + text[text.index('=', row.key[0]):]
        else:
            raise Cannot(f'{row.target} cannot be renamed. Rename it in the code.')
        parent = row.target[:-len(str(row.path[-1]))]
        new = next((parent + n for n in (name, name.split(':')[-1])), name)
        fresh = outline(template, self.direction, self.target_format)
        added = [r.target for r in fresh.rows if r.target not in {o.target for o in self.now.rows}]
        self.settle(template, gone=(row.target,), new=added[:1] or (new,))
        self.said.append(f'{row.target} is now called {name}')

    def add(self, change):
        name, source = change['add'].strip().strip('.'), change.get('source') or '='
        if source[0] != '=':
            self.load_input()
        parent, _, leaf = name.rpartition('.')
        parents = [r for r in self.now.rows if r.start is not None]
        if not parents:
            raise Cannot('Add the first field in the code.')
        if not parent and parents[0].fmt == 'XML':
            # Without a parent, it goes where the other fields are.
            counts = {}
            for r in parents:
                counts[r.target.rpartition('.')[0]] = counts.get(r.target.rpartition('.')[0], 0) + 1
            parent = max(counts, key=counts.get)
        elif not parent and not any('.' not in r.target for r in parents):
            parent = parents[-1].target.rpartition('.')[0]
        same = lambda t: re.sub(r'\{[^}]*\}', '', t.rpartition('.')[0]).lower() == re.sub(r'\{[^}]*\}', '', parent).lower()
        beside = [r for r in parents if same(r.target)]
        if not beside:
            ends = [r for r in parents if re.sub(r'\{[^}]*\}', '', r.target.rpartition('.')[0]).lower().endswith('.' + parent.lower())]
            beside = [r for r in ends if r.target.rpartition('.')[0] == ends[0].target.rpartition('.')[0]] if ends else []
        if not beside:
            raise Cannot(f'There is no place called {parent or "at the top"} in the output yet. Add it in the code.')
        if not re.fullmatch(r'[\w\-:$@]{1,120}', leaf):
            raise Cannot('A field name can have letters, digits, dashes and underscores.')
        depth = lambda r: sum(start < r.start and end > r.end for n, _, start, end in self.now.blocks)
        least = min(map(depth, beside))
        row = [r for r in beside if depth(r) == least][-1]
        target = (row.target.rpartition('.')[0] + '.' if '.' in row.target else '') + leaf
        if any(r.target == target for r in self.now.rows):
            raise Cannot(f'{target} is there already.')
        text, fake = self.template, type(row)(path=(*row.path[:-1], leaf), target=target, start=row.start, end=row.start, fmt=row.fmt, quoted=None, format='', marks=[], how='fixed')
        value = self.given.get(source)
        fake.quoted = row.fmt == 'JSON' and not (isinstance(value, (int, float)) and isinstance(self.wanted.get(target), (int, float))) and not (source[0:1] == '=' and re.fullmatch(r'=(?:-?\d{1,15}(\.\d+)?|true|false|null)', source) and change.get('typed'))
        written = self.written(fake, source, change.get('format'))[0]
        indent = re.search(r'(?:^|\n)([ \t]*)[^\n]*$', text[:row.key[0] if row.key and row.key[0] is not None else row.start])[1]
        if row.fmt == 'JSON':
            template = self.put(row.end, row.end, f',\n{indent}{json.dumps(leaf, ensure_ascii=False)}: {written}')
        elif row.fmt == 'XML':
            closed = re.match(r'</((?:[\w.\-]+:)?)[^<>]*>', text[row.end:])
            if not closed:
                raise Cannot('Add this field in the code.')
            at = row.end + closed.end()
            template = self.put(at, at, f'\n{indent}<{closed[1]}{leaf}>{written}</{closed[1]}{leaf}>')
        else:
            template = self.put(row.end, row.end, ('\n' if row.fmt == 'ISO' else '&') + f'{leaf}={written}')
        fresh = {r.target for r in outline(template, self.direction, self.target_format).rows} - {r.target for r in self.now.rows}
        self.settle(template, new=tuple(fresh))
        if len(fresh) != 1:
            raise Cannot('Add this field in the code.')
        self.said.append(f'{fresh.pop()} is added')

    # -------------------------------------------------------------- checks of the input

    def checks(self):
        """[(start, end, condition, message)] of the lines that stop a wrong input."""
        found = []
        for name, code, start, end in self.now.blocks:
            match = re.fullmatch(r'<#if\b[\s\S]*?>\s*<#stop\s+([\s\S]*?)\s*/?>\s*</#if>', self.template[start:end]) if name == 'if' else None
            if match and self.template.count('<#if', start, end) == 1:
                try:
                    message = ''.join(json.loads(part) for part in re.findall(r'"(?:\\.|[^"\\])*"', match[1])) or match[1]
                except ValueError:
                    message = match[1]
                found.append((start, end, code, message))
        return found

    def add_check(self, change):
        rule = {'on_failure': 'stop', **change['check']}
        field = rule.get('field')
        if self.given and field not in self.given:
            raise Cannot(f'The input has no field {field}.')
        self.load_input()
        at = self.now.begin
        around = [start for _, _, start, end in self.now.blocks if start < at < end]
        at = min(around, default=at)
        reference = self.reference(field, at)
        guard = validation_blocks([rule], {field: parts_of(field)}, self.source_format, direction=self.direction, expression_fn=lambda path: reference)
        if not guard:
            raise Cannot('This check could not be written.')
        self.settle(self.put(at, at, guard + '\n'))
        self.said.append(f'{field} is checked before anything is sent')

    def drop_check(self, change):
        found = self.checks()
        if not 0 <= change['drop_check'] < len(found):
            raise Cannot('This check is no longer in the template.')
        start, end, _, message = found[change['drop_check']]
        end += 1 if self.template[end:end + 1] == '\n' else 0
        self.settle(self.put(start, end, ''))
        self.said.append(f'The check “{message}” is gone')


def shown_checks(editor):
    """The checks for a person."""
    return [{'message': message, 'condition': _bare(code)[:300], 'line': editor.template.count('\n', 0, start) + 1} for start, _, code, message in editor.checks()]
