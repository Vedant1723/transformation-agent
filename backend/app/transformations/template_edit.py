"""Changing one thing in a template and nothing else, whoever wrote it.

A change is small and says what is wanted, not how:
  {'target': 'payment.phone', 'source': 'payer.msisdn'}        another input field; =MOBILE a fixed value; @text:Bill {account}; @now:yyyy-MM-dd
  {'target': 'payment.date', 'format': 'date:...>yyyyMMdd'}     how the value is written; none for as it is
  {'target': 'status', 'rule': {'branches': [...], 'else': …}}  a value that depends on a condition
  {'target': 'remarks', 'remove': True}, {'target': 'ref', 'rename': 'reference'}, {'add': 'payment.channel', 'source': '=USSD'}
  {'add': 'customer.address.city'}, {'add': 'items[].code'}     what is not there yet around it, objects and lists, is made too
  {'target': 'items', 'each': 'lines'}                          one item for every item of a list of the input
  {'check': {'field': 'payer.msisdn', 'type': 'required'}}, {'drop_check': 0}
  {'check': {'field': 'card', 'type': 'required', 'when': {'field': 'mode', 'operator': 'eq', 'value': 'CARD'}}}   only checked under a condition
  {'check': {'when': {'field': 'phone', 'operator': 'not_exists', 'also': [{'field': 'email', 'operator': 'not_exists'}]}}}   stops when that is so
  {'recheck': 0, 'when': {…} or None, 'message': '…'}                  another condition or message for a check that is there
After every change the template is read again. When anything else moved with it, the change is refused and says so.
"""
import json
import re

from app.transformations import billing_terms, conversions, template_reader as reader
from app.transformations import http_status
from app.transformations.business_conditions import OPERATORS, RULE, TEST, asked_in_words, check, fields, render as render_condition, same_tests, tests, whether
from app.transformations.meaning import words
from app.transformations.template_outline import MARKER, Row, _apart, _bare, absent, condition, conditions, default_of, outline, scope, when_there
from app.transformations.template_reader import Unreadable
from app.transformations.workbench import expression, literal, path_name, validation_blocks


class Cannot(ValueError):
    """The change could not be made without touching something else. The message says why."""


def parts_of(name):
    """items.0.{urn:x}code as its parts."""
    return tuple(int(p) if re.fullmatch(r'0|[1-9][0-9]*', p) else p for p in re.findall(r'(?:\{[^}]*\})?[^.{}]+', name))


class Named(dict):
    """{name: value} of a sample. ways: {name: its parts}, for names that have dots or are digits."""
    def __init__(self, *args, **more):
        super().__init__(*args, **more)
        self.ways = {}

    def add(self, found):
        for path, value in found:
            if path:
                name = path_name(path)
                self[name], self.ways[name] = value, path


def steps(name):
    """The way to a new field. items[].code, items[0].code and items.0.code are the same place."""
    return parts_of(re.sub(r'\[\s*(\d*)\s*\]', lambda found: f'.{found[1] or 0}', str(name).strip()).strip('.'))


def _asked(rule):
    field = rule['branches'][0]['field']
    return 'the HTTP status' if field == http_status.name() else spoken(field)


def spoken(name):
    """The name as people read it: items[].code for the code of each item."""
    return re.sub(r'(?<=.)\.0(?=\.|$)', '[]', name)


def _plain(path):
    """A path as people write it: without namespaces, and in any case."""
    return tuple(part if isinstance(part, int) else re.sub(r'^\{[^}]*\}', '', part).lower() for part in path)


SAYS = {'required': '{} is required', 'length': '{} must have exactly {} characters', 'min_length': '{} must have at least {} characters', 'max_length': '{} must have at most {} characters',
        'min': '{} must be at least {}', 'max': '{} must be at most {}', 'enum': '{} must be one of {}', 'type': '{} must be a {}', 'email': '{} must be an email address', 'regex': '{} does not look as it should'}


def _filtered(code):
    """(the list, the variable, the test) of xs?filter(x -> x.type == "A"). Without a test: (the list, '', ''). When it is written in another way: (None, '', the code)."""
    code = _bare(code)
    found = re.fullmatch(r'(.*?\S)\s*\?\s*filter\s*\(\s*(\w+)\s*->\s*(.*)\)', code, re.S)
    if not found:
        return (code, '', '') if '?filter' not in code else (None, '', code)
    if _bare(f'({found[3]})') != _bare(found[3]) or found[3].count('(') != found[3].count(')') or '?filter' in found[3]:
        return None, '', code
    return found[1], found[2], found[3].strip()


def _key(row):
    """What must stay the same about every other value."""
    return row.how, row.source, MARKER.sub('\0', row.text), json.dumps(row.rule, default=str), row.format, tuple(row.sources)


class Editor:
    def __init__(self, template, direction='REQUEST', source_format='JSON', target_format='JSON', given=None, wanted=None):
        """given: {name: value} of the input sample. wanted: {name: value} of an output with the same fields, for how values are written."""
        self.direction, self.source_format, self.target_format = direction, source_format, target_format
        self.given, self.wanted = given or {}, wanted or {}
        self.now = outline(template, direction, target_format)
        self.said, self.added = [], ''

    @property
    def template(self):
        return self.now.template

    # -------------------------------------------------------------- finding things

    def row(self, target):
        found = [r for r in self.now.rows if r.target == target] or [r for r in self.now.rows if re.sub(r'\.0(?=\.|$)', '', r.target) == re.sub(r'\.0(?=\.|$)', '', target)]
        if not found:
            raise Cannot(f'The template has no field {spoken(target)}.')
        return found[0]

    def scope(self, at):
        return scope(self.now, at)

    def way(self, name):
        """The parts of an input field, with a number only where there is a list. Field 39 of an ISO message, and {"1": …}, have names that are digits."""
        known = getattr(self.given, 'ways', {}).get(name)
        if known:
            return known
        parts, before = [], ''
        for part in parts_of(name):
            if isinstance(part, int) and (self.source_format == 'ISO' or not parts or self.given and not any(n == f'{before}.0' or n.startswith(f'{before}.0.') for n in self.given)):
                part = str(part)
            parts.append(part)
            before = f'{before}.{part}' if before else str(part)
        return tuple(parts)

    def reference(self, name, at):
        """How the template at this place reads an input field: the shortest way through its own variables."""
        path = self.way(name)
        if self.direction != 'REQUEST' and name == http_status.name():
            return http_status.expression()
        if self.given and name not in self.given and not any(n.startswith(name + '.') for n in self.given):
            raise Cannot(f'The input has no field {spoken(name)}.')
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
        if sample is None and isinstance(value, str) and value.strip() and not re.fullmatch(r'-?(0|[1-9]\d*)(\.\d+)?|true|false', value):
            return 'text'  # A name, or 0712, although a number stood here. No sample says that it has to be one.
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
            pieces, kind = re.findall(r'\{(?:[^{}]|\{[^{}]*\})+\}|[^{}]+|[{}]', source[6:]), self.kind(row)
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
        path, target = self.way(source), parts_of(row.target)
        key = self.direction == 'REQUEST' and any((billing_terms.concept(p) or ('',))[0] in ('phone', 'account', 'amount', 'our reference') for p in (target, path))
        if kind == 'iso' and isinstance(value, str) and re.search(r'[\r\n]', value) and conversion in ('', 'none'):
            # One line for each field: a line break in a value would begin another one.
            return conversions.place(f'{self.reference(source, at)}?string?replace("[\\\\r\\\\n]+", " ", "r")', kind, '', key, self.absent(source)), source
        return conversions.place(self.reference(source, at), kind, conversion, key, self.absent(source), escaped=escaped, number=self.numeric(source)), source

    def numeric(self, source):
        """Does the input have a number here, while the template leaves open how numbers become text? Then 1500 must not turn into 1,500."""
        value = self.given.get(source)
        if isinstance(value, bool):
            return not re.search(r'boolean_format\s*=', self.template)  # Without that, true cannot be written at all.
        return isinstance(value, (int, float)) and not re.search(r'<#setting\s+[^>]*number_format|number_format\s*=', self.template)

    def absent(self, name):
        return '[0]' if self.source_format == 'XML' and not name.startswith(('headers.', 'addProps.')) else ''

    def conversion(self, row, source):
        """How the value has to be written: from both samples, or else as the template wrote it until now."""
        sample, value = self.wanted.get(row.target), self.given.get(source)
        found = conversions.propose(sample, value, parts_of(row.target), self.way(source)) if sample not in (None, '') and value not in (None, '') else None
        if found:
            return found[0]
        kept = row.format or ''
        if kept.startswith('date:') and value not in (None, ''):
            from app.transformations.meaning import read_date
            before = read_date(value, True)
            after = kept.partition('>')[2]
            return '' if not before or before[1] == after else f'date:{before[1]}>{after}'
        if kept.startswith(('decimals:', 'times:', 'minor:')) and isinstance(value, str) and not re.fullmatch(r'\s*[+-]?\d+(\.\d+)?\s*', value):
            return ''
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
        for name, action in (('check', self.add_check), ('recheck', self.set_check), ('drop_check', self.drop_check), ('add', self.add)):
            if name in change:
                return action(change)
        if change.get('rule') or (change.get('source') or '=')[0] != '=':
            self.load_input()
        if change.get('each'):
            return self.each(change['target'], change['each'])
        if 'only' in change:
            return self.only(change['target'], change['only'])
        if change.get('remove') and any(h.target == change['target'] and h.count for h in self.now.holders):
            return self.remove_holder(change['target'])
        row = self.row(change['target'])
        if row.start is None:
            raise Cannot(f'{spoken(row.target)} ' + ('is an attribute, and is changed in the code.' if str(row.path[-1])[:1] == '@' else 'is written by something that only shows when the template runs. Change it in the code.'))
        if change.get('remove'):
            return self.remove(row)
        if change.get('rename'):
            return self.rename(row, change['rename'])
        if change.get('rule'):
            return self.set_rule(row, change['rule'])
        if 'absent' in change and 'source' not in change:
            return self.set_absent(row, change['absent'])
        source, conversion = change.get('source'), change.get('format')
        if conversion is not None and not conversions.valid(conversion):
            raise Cannot(f'The format {conversion} is not known.')
        if source is None:
            source = row.source
            if not source or source.startswith('@') or conversion is None:
                raise Cannot(f'{spoken(row.target)} has no input field whose value can be converted.')
            source = self.own_name(source)
        self.set_source(row, source, conversion)

    def own_name(self, name):
        """The sample's own name for a field that the template reads: with the document element and namespaces of an XML sample."""
        if name in self.given or not self.given:
            return name
        bare = lambda n: [re.sub(r'^\{[^}]*\}', '', str(p)) for p in parts_of(n)]
        wanted = bare(name)
        if wanted[0] == reader.ROOT:
            return next((n for n in self.given if len(parts_of(n)) == 2 and parts_of(n)[-1] == wanted[-1]), name)
        found = next((n for n in self.given if bare(n)[-len(wanted):] == wanted), None)
        if found is None and self.source_format == 'XML' and '0' in wanted:
            # In XML, the first of an element is the element itself: receipt[0] is receipt.
            first = [part for part in wanted if part != '0']
            found = next((n for n in self.given if first and [part for part in bare(n) if part != '0'][-len(first):] == first), None)
        return found or name

    def set_source(self, row, source, conversion=None):
        row, lists = self.spread(row, source) if source[:1] not in '=@' else (row, [])
        template = kept = None
        simple = row.how in ('direct', 'changed') and row.source and not row.source.startswith('@') and len(row.marks) == 1 and row.marks[0][1]
        if simple and conversion is None and source[:1] not in '=@' and row.format in ('', None) and (not self.numeric(source) or '?c' in row.marks[0][1][2]):
            fresh = '' if row.format is None else self.conversion(row, source)
            if not fresh:
                # Only the name of the field changes; everything else in the expression stays.
                template = self.swap_all(row, source) if self.asks(row) else self.swap(row, source)
        if template is None:
            text, _ = self.written(row, source, '' if conversion == conversions.AS_IS else conversion)
            kept = self.absent_of(row) if source[:1] not in '=@' else None
            template = self.put(row.start, row.end, text)
            if conversions.needs_locale(conversion or '') or "string(\"0." in text or 'MMM' in text:
                template = template if 'locale' in template else '<#setting locale="en_US">\n' + template
            if source.startswith('@now'):
                template = conversions.in_world_time(template)
        self.settle(template, moved=(row.target,))
        after = next((r for r in self.now.rows if r.target == row.target), None)
        if after is None:
            raise Cannot(f'This change would remove {spoken(row.target)}. Change it in the code.')
        if kept and self.absent_of(after) not in (None, kept):
            # What someone decided for a missing value stays, however the value is written.
            self.set_absent(after, kept)
            self.said.pop()
        self.said.append(f'{spoken(row.target)} now ' + ('is always ' + (source[1:] or 'empty') if source[0:1] == '=' else 'is the time it is sent' if source.startswith('@now') else 'is the text ' + source[6:] if source.startswith('@text:') else
                         f'comes from {spoken(source)}' + (f', {conversions.label(after.format, self.given.get(self.own_name(source)))}' if after.format else '')) + (f', for each of {spoken(lists[-1])}' if lists else ''))

    def alike(self, row, source, code):
        """Can this expression write the other field as well? What formats a number breaks on a name, and a name needs quotes where a number had none."""
        def sort(value):
            return 'switch' if isinstance(value, bool) else 'number' if isinstance(value, (int, float)) else '' if value in (None, '') else 'digits' if re.fullmatch(r'[+-]?\d+(\.\d+)?', str(value)) else 'text'
        new = sort(self.given.get(source))
        if not new or new == sort(self.given.get(self.own_name(row.source or ''))):
            return True
        if re.search(r'\?(?:size|join|first|last|map|filter|sort)\b', code) or row.fmt == 'JSON' and not row.quoted and not row.marks[0][1][4] and new in ('text', 'digits') and '?number' not in code:
            return False
        calls = set(re.findall(r'\?(\w+)', code))
        if new == 'switch':
            return not calls - {'c', 'string', 'has_content'} and 'c' in calls
        typed = calls & {'c', 'round', 'floor', 'ceiling', 'int', 'long', 'abs', 'then'} or re.search(r'\?string\s*(?:\(\s*["\'][^"\']*[0#]|\(\s*["\'][^"\']*["\']\s*,|\.)', code)
        return new == 'number' and 'then' not in calls or not typed or 'number' in calls and new == 'digits'

    def asks(self, row):
        """Does a condition decide what this value is?"""
        return row.start is not None and bool(re.search(r'<#(?:if|elseif|switch)\b', self.template[row.start:row.end]))

    def swap(self, row, source):
        """The template with only the field name replaced in this expression, or None when it is not written plainly."""
        _, (start, end, code, env, called) = row.marks[0]
        if not self.alike(row, source, code):
            return None
        before, code = code, self.renamed(code, env, row.marks[0][0].paths[0], self.reference(source, row.start))
        if not code:
            return None
        inside = self.template[start:end]
        if called:
            return self.put(start, end, inside.replace(before, code, 1)) if before in inside else None
        return self.put(start, end, inside[:2] + code + '}') if inside.startswith('${') else None

    def swap_all(self, row, source):
        """The template with the field replaced everywhere in this value. What is only sent when a field is there has to ask for the new one."""
        old, new, env = row.marks[0][0].paths[0], self.reference(source, row.start), self.scope(row.start)
        said, out, at = self.template[row.start:row.end], '', 0
        whatever = re.search(r'\?is_(?:number|string)\b', said)  # It writes a number and a text each in its own way.
        for piece in reader._pieces(said):
            if piece[0] != 'out' and not (piece[0] == 'open' and piece[1] in ('if', 'elseif', 'switch')):
                continue
            code = piece[-3]
            if piece[0] == 'out' and not whatever and old in [path for path in reader._read(code, env, self.now.free).paths] and not self.alike(row, source, code):
                return None
            start, fresh = said.index(code, piece[-2]), self.renamed(code, env, old, new)
            out, at = out + said[at:start] + (fresh or code), start + len(code)
        return self.put(row.start, row.end, out + said[at:])

    def renamed(self, code, env, old, new):
        """An expression with another input field in the place of this one. None when it is not in it, or not written plainly."""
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
        return code

    def absent_of(self, row):
        """What is written when the input does not have this field: a text, or None when the template stops there or decides it in its own way."""
        if row.how not in ('direct', 'changed') or row.start is None:
            return None
        said = self.template[row.start:row.end]
        if self.asks(row):
            if when_there(said):
                return absent(row, said)['absent']
            # <#if x?has_content>"${x}"<#else>""</#if>, and "<#if x??>${x}</#if>"
            return '' if re.search(r'<#else>\s*(?:""|\'\'|null)?\s*</#if>|^(?:(?!<#else).)*$', said, re.S) else None
        return absent(row, said).get('absent')

    def set_absent(self, row, value):
        """What is written when the input does not have this field. None: the template stops, so nothing is sent."""
        if row.how in ('direct', 'changed') and row.start is not None and (parts := when_there(self.template[row.start:row.end])):
            return self.set_otherwise(row, parts, value)
        found = default_of(row.marks[0][1][2]) if row.how in ('direct', 'changed') and len(row.marks) == 1 and row.marks[0][1] and not row.marks[0][1][4] else None
        start, end = row.marks[0][1][:2] if found else (0, 0)
        if found is None or not self.template[start:end].startswith('${') or '<#if' in self.template[row.start:row.end]:
            raise Cannot(f'{spoken(row.target)} is written in its own way when something is missing. Change it in the code.')
        before, after, given = found
        kind = self.kind(row)
        if value is not None:
            value = str(value).lower() if isinstance(value, bool) else str(value)
            if kind in ('number', 'boolean') or row.fmt == 'JSON' and not row.quoted:
                value = value.strip() or 'null'
                if not re.fullmatch(r'null|true|false' if kind == 'boolean' else r'null|-?\d{1,18}(\.\d+)?', value.lower()):
                    raise Cannot(f'{spoken(row.target)} is ' + ('true or false' if kind == 'boolean' else 'a number') + f', so it cannot be {value}.')
        if value is None:
            code = before + after
        else:
            if given is None:
                code = before.strip()
                if self.source_format == 'XML' and re.fullmatch(r'\(?[\w.@$]+\)?', code):
                    code = f'{_bare(code)}[0]'  # A missing element is an empty list of them, and that is no missing value.
                before, after = (code if _bare(code) != code else f'({code})'), ''
            # Behind the default it is escaped together with the value. Without that, it is escaped here.
            text = value if re.search(r'\?(?:json_string|xml|html|xhtml)\b', after) or kind not in ('text', 'xml') else json.dumps(value, ensure_ascii=False)[1:-1] if kind == 'text' else re.sub(r'[&<>]', lambda m: {'&': '&amp;', '<': '&lt;', '>': '&gt;'}[m[0]], value) if not re.search(r'<#escape\b|output_format', self.template) else value
            code = f'{before}!{literal(text)}{after}'
        self.settle(self.put(start, end, '${' + code + '}'), moved=(row.target,))
        self.said.append(f'Nothing is sent when {spoken(row.source)} is missing' if value is None else f'{spoken(row.target)} is ' + (value if value not in ('', 'null') else 'empty') + f' when {spoken(row.source)} is missing')

    def set_otherwise(self, row, parts, value):
        """The same for <#if x?has_content>"${x}"<#else>""</#if>, which is how a field is left empty that the partner does not require."""
        quote, asked, there, other = parts
        if value is None:
            text = quote + there + quote
        else:
            value = str(value).lower() if isinstance(value, bool) else str(value)
            bare = row.fmt == 'JSON' and not quote and not there.strip().startswith('"')
            if bare:
                value = value.strip() or 'null'
                if not re.fullmatch(r'null|true|false|-?\d{1,18}(\.\d+)?', value.lower()):
                    raise Cannot(f'{spoken(row.target)} has no quotes around it, so it cannot be {value}.')
            said = value if bare else conversions.fixed(value, 'text' if row.fmt == 'JSON' else 'xml' if row.fmt == 'XML' else 'iso')
            text = f'<#if {asked}>{quote}{there}{quote}<#else>{said}</#if>'
        self.settle(self.put(row.start, row.end, text), moved=(row.target,))
        self.said.append(f'Nothing is sent when {spoken(row.source)} is missing' if value is None else f'{spoken(row.target)} is ' + (value if value not in ('', 'null') else 'empty') + f' when {spoken(row.source)} is missing')

    def set_rule(self, row, rule):
        before, target, path = row.rule, row.target, row.path
        self.write_rule(row, rule)
        plain = lambda one: not one.get('else_from') and not any(b.get('from') for b in one['branches'])
        with_it = self.follow(target, before, rule) if before and plain(before) and plain(rule) and set(words(path[-1])) & {'status', 'success'} else []
        self.said.append(f'{spoken(target)} now depends on {_asked(rule)}' + (f', and {" and ".join(map(spoken, with_it))} with it' if with_it else ''))

    def follow(self, target, before, rule):
        """Our code and message depend on the same conditions as our status. When those change, they go along: 200 stays where it says SUCCESS."""
        says = lambda one: [str(b['then']) for b in one['branches']] + [str(one.get('else', ''))]
        moved = []
        for name in [r.target for r in self.now.rows if r.rule and r.target != target and set(words(r.path[-1])) & {'code', 'message', 'description', 'text'} and same_tests(r.rule, before) and not r.rule.get('else_from') and not any(b.get('from') for b in r.rule['branches'])]:
            other = self.row(name)
            means = dict(zip(says(before), says(other.rule)))
            if not set(says(rule)) <= set(means):
                continue
            try:
                self.write_rule(other, {'branches': [{**b, 'then': means[str(b['then'])]} for b in rule['branches']], 'else': means[str(rule.get('else', ''))]})
                moved.append(name)
            except Cannot:
                continue  # It stays as it is, and what was asked for is done.
        return moved

    def write_rule(self, row, rule):
        branches, other = rule.get('branches') or [], rule.get('else', '')
        rule = {**{k: v for k, v in rule.items() if k in RULE}, 'branches': branches, 'else': other}
        try:
            check(rule)
        except ValueError as exc:
            raise Cannot(str(exc)) from exc
        kind = self.kind(row)

        def constant(value):
            if kind == 'boolean' and str(value).lower() in ('true', 'false') or kind == 'number' and re.fullmatch(r'-?\d+(\.\d+)?', str(value)):
                return str(value).lower()
            if kind in ('text', 'number', 'boolean'):
                return 'null' if value is None else conversions.fixed(str(value), 'text')
            return conversions.fixed('' if value is None else str(value), kind)
        for name in fields(rule):
            self.wants(name)
        paths = {t['field']: self.way(t['field']) for b in branches for t in tests(b)}
        references = {path: self.reference(field, row.start) for field, path in paths.items()}
        text = render_condition(rule, references.__getitem__, constant, literal, self.source_format, paths, lambda name, conversion: self.written(row, name, conversion or None)[0], self.is_number)
        if 'MMM' in text and 'locale' not in self.template:
            raise Cannot('A date with the name of the month cannot be written in a condition. Choose another format.')
        self.settle(self.put(row.start, row.end, text), moved=(row.target,))

    def wants(self, name):
        """A field that the sample does not have yet can be asked for all the same: a condition is often about one that is not always there."""
        if name not in self.given and not any(n.startswith(name + '.') for n in self.given) and re.fullmatch(r'[\w-]+(?:\.[\w-]+)*', name):
            self.given[name] = None

    def is_number(self, name):
        """Does the input have a number here? A text of digits is none."""
        value = self.given.get(name)
        return isinstance(value, (int, float)) and not isinstance(value, bool) or self.direction != 'REQUEST' and name == http_status.name()

    # -------------------------------------------------------------- fields that come, go or get another name

    def remove(self, row, gone=()):
        text, start, end, kept = self.template, row.start, row.end, ''
        if row.fmt == 'JSON':
            if not row.key or row.key[0] is None:
                raise Cannot(f'{spoken(row.target)} is an item of a list. Remove it in the code.')
            start = row.key[0]
            own_line = re.search(r'(?:^|\n)[ \t]*$', text[:start])
            after = re.match(r'\s*,[ \t]*\n?' if own_line else r'\s*,[ \t]*', text[end:])
            before = re.search(r',(?=(?:\s|<#--(?:(?!-->)[\s\S])*-->)*$)', text[:start])
            if after:
                end += after.end()
                start -= len(re.search(r'[ \t]*$', text[:start])[0]) if own_line and after[0].endswith('\n') else 0
            elif before:
                kept = text[before.end():start].rstrip() if '<#--' in text[before.end():start] else ''  # What somebody wrote beside the field before it stays.
                start = before.start()
        elif row.fmt == 'XML' and str(row.path[-1])[:1] == '@':
            opened = re.search(r'\s+[\w.:-]+\s*=\s*(["\'])$', text[:start])
            if not opened or text[end:end + 1] != opened[1]:
                raise Cannot(f'{spoken(row.target)} cannot be removed on its own. Remove it in the code.')
            start, end = opened.start(), end + 1
        elif row.fmt == 'XML':
            opened, closed = re.search(r'<[^<>/!?][^<>]*>$', text[:start]), re.match(r'</[^<>]*>[ \t]*\n?', text[end:])
            if not opened or not closed:
                raise Cannot(f'{spoken(row.target)} cannot be removed on its own. Remove it in the code.')
            start, end = opened.start(), end + closed.end()
            start -= len(re.search(r'[ \t]*$', text[:start])[0]) if closed[0].endswith('\n') else 0
        else:
            start = row.key[0]
            end += 1 if text[end:end + 1] in ('\n', '&') else 0
        template = self.put(start, end, kept)
        # The object it was in can be empty now, and then it is a row of its own.
        empty = [name for name, r in self.fresh(template).items() if r.how == 'empty']
        self.settle(template, gone=(row.target, *gone), new=tuple(empty))
        self.said.append(f'{spoken(row.target)} is no longer sent')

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
                raise Cannot(f'{spoken(row.target)} cannot be renamed on its own. Rename it in the code.')
            template = text[:opened.start()] + f'<{opened[1]}{name}{opened[2] or ""}>' + text[row.start:row.end] + f'</{closed[1]}{name}>' + text[row.end + closed.end():]
        elif row.fmt in ('ISO', 'FORM'):
            self.numbered(row.fmt, name)
            template = text[:row.key[0]] + name + text[text.index('=', row.key[0]):]
        else:
            raise Cannot(f'{spoken(row.target)} cannot be renamed. Rename it in the code.')
        parent = row.target[:-len(str(row.path[-1]))]
        new = next((parent + n for n in (name, name.split(':')[-1])), name)
        fresh = outline(template, self.direction, self.target_format)
        added = [r.target for r in fresh.rows if r.target not in {o.target for o in self.now.rows}]
        self.settle(template, gone=(row.target,), new=added[:1] or (new,))
        self.said.append(f'{spoken(row.target)} is now called {name}')

    def numbered(self, fmt, name):
        if fmt == 'ISO' and not (re.fullmatch(r'\d{1,3}', name) and int(name) <= 128):
            raise Cannot('A field of an ISO message is a number from 0 to 128.')

    def add(self, change):
        path, source = steps(change['add']), change.get('source') or '='
        if not path:
            raise Cannot('Give the new field a name.')
        if source[0] != '=':
            self.load_input()
        if not self.now.rows and not self.now.holders:
            return self.begin(path, source, change)
        name = '.'.join(map(str, path))
        self.numbered(self.now.format, name)
        parent, _, leaf = name.rpartition('.')
        parents = [r for r in self.now.rows if r.start is not None]
        if self.now.format == 'JSON' and self.now.holders and (change.get('exact') or not self.beside(parent, parents) or isinstance(path[-1], int)):
            return self.nest(path, source, change)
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
        beside = self.beside(parent, parents)
        if not beside and parents[0].fmt == 'XML' and parent:
            return self.nest_xml(path, source, change)
        if not beside:
            raise Cannot(f'Fields of this message have no fields of their own, so {spoken(name)} cannot be added. Give it a name without dots.')
        if not re.fullmatch(r'[\w\-:$@]{1,120}', leaf):
            raise Cannot('A field name can have letters, digits, dashes and underscores.')
        depth = lambda r: sum(start < r.start and end > r.end for n, _, start, end in self.now.blocks)
        least = min(map(depth, beside))
        row = [r for r in beside if depth(r) == least][-1]
        target = (row.target.rpartition('.')[0] + '.' if '.' in row.target else '') + leaf
        if any(r.target == target or r.target.startswith(target + '.') for r in self.now.rows):
            raise Cannot(f'{spoken(target)} is there already.')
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
        self.accept(template)

    def beside(self, parent, rows):
        """The fields that stand in this object already. The end of its name is enough: address for customer.address."""
        plain = lambda text: re.sub(r'\{[^}]*\}', '', text).lower()
        found = [r for r in rows if plain(r.target.rpartition('.')[0]) == plain(parent)]
        ends = [] if found or not parent else [r for r in rows if plain(r.target.rpartition('.')[0]).endswith('.' + parent.lower())]
        return found or [r for r in ends if r.target.rpartition('.')[0] == ends[0].target.rpartition('.')[0]]

    # -------------------------------------------------------------- objects and lists

    def holders(self, path):
        """Every place that writes this object or list. The answer for a refusal can have one of its own."""
        return [holder for holder in self.now.holders if _plain(holder.path) == _plain(path)]

    def begin(self, path, source, change):
        """The first field of a template that writes nothing yet."""
        if self.now.format == 'JSON':
            self.settle(self.template.rstrip() + '\n{\n}')
            return self.nest(path, source, change)
        path = [part for part in path if not isinstance(part, int)]
        if self.now.format != 'XML':
            raise Cannot('Add the first field in the code.')
        if len(path) < 2 or not all(re.fullmatch(r'[A-Za-z_][\w\-]{0,119}', part) for part in path):
            raise Cannot('Around everything in XML is one element. Name it too: Payment.reference.')
        lead, text = self.template.rstrip(), ''
        for depth in range(len(path) - 1, -1, -1):
            inner = f'\n{text}\n{"  " * depth}' if text else ''
            text = f'{"  " * depth}<{path[depth]}>{inner}</{path[depth]}>'
        self.accept(f'{lead}\n{text}'.lstrip())
        self.fill(source, change)

    def fill(self, source, change):
        """What was just added gets its value. That is one thing to say, not two."""
        if source == '=':
            return
        said = self.said[-1]
        self.set_source(self.row(self.added), source, change.get('format'))
        lists = re.search(r', for each of .*$', self.said.pop())
        self.said[-1] = said + (lists[0] if lists else '')

    def nest(self, path, source, change):
        """A new field in JSON, with the objects and lists around it that are not there yet."""
        top = (0,) if any(h.path == () and h.kind == '[' for h in self.now.holders) and self.holders((0,)) else ()
        path = [*top, *path]
        if len(path) == len(top) + 1 and not change.get('exact') and self.now.rows and all(len(r.path) > len(top) + 1 for r in self.now.rows):
            # Everything stands in objects, so a name alone belongs to the last of them.
            path = [*next((h.path for row in reversed(self.now.rows) for h in self.holders(row.path[:-1]) if h.kind == '{'), top), path[-1]]
        path, at = self.reach(path, len(top))
        if at == len(top) and len(path) > at + 1:
            # The end of a name is enough: address.city for customer.address.city.
            inside = _plain(path[at:-1])
            ends = next((h for h in self.now.holders if len(h.path) > len(inside) and _plain(h.path)[-len(inside):] == inside), None)
            if ends:
                path, at = self.reach([*ends.path, path[-1]], len(ends.path))
        target = path_name(path[len(top):])
        if any(_plain(row.path) == _plain(path) for row in self.now.rows) or self.holders(path):
            raise Cannot(f'{spoken(target)} is there already.')
        for part in path[at:]:
            if isinstance(part, str) and not re.fullmatch(r'[\w\-:$@](?:[\w\-:$@ ]{0,118}[\w\-:$@])?', part):
                raise Cannot('A field name can have letters, digits, dashes and underscores. A dot makes a group: customer.name.')
        # "customer": null or "customer": {} makes room for the first thing in it.
        value = next((row for row in self.now.rows if len(path) > at + 1 and _plain(row.path) == _plain(path[:at + 1])), None)
        if value:
            if value.start is None or value.how != 'fixed' or value.text.strip().strip('"\'') not in ('', 'null'):
                raise Cannot(f'{spoken(value.target)} has a value of its own, so nothing can be added inside it. Remove it first, or choose another name.')
            places = [(value.start, value.end, value.path)]
        else:
            places = [(h.start, h.end, h) for h in self.holders(path[:at])]
        template, given = self.template, self.given.get(source)
        # In a list it is added first and filled then, because the list may have to be filled with it.
        listed = source[:1] not in '=@' and any(isinstance(part, int) for part in path) and any(isinstance(part, int) for part in self.way(source))
        typed = listed and isinstance(given, (int, float)) and isinstance(self.wanted.get(target), (int, float))
        first, how = ('=null' if typed else '=', {**change, 'typed': typed}) if listed else (source, change)
        for start, end, holder in sorted(places, key=lambda place: -place[0]):
            if value:
                template = template[:start] + self.around(path[at:], first, how, start, target, inside=True) + template[end:]
            else:
                template = self.into(template, holder, path[at:], first, how, target)
        gone = [row.target for row in self.now.rows if row.how == 'empty' and _plain(row.path) == _plain(path[:len(row.path)])] + ([value.target] if value else [])
        self.accept(template, gone)
        if listed:
            self.fill(source, change)

    def accept(self, template, gone=()):
        """The text with one field more."""
        fresh = list(self.fresh(template))
        self.settle(template, gone=tuple(gone), new=tuple(fresh))
        if len(fresh) != 1:
            raise Cannot('Add this field in the code.')
        self.added = fresh[0]
        self.said.append(f'{spoken(self.added)} is added')

    def fresh(self, template):
        """{name: row} of what is only there with this text. Nothing when it cannot be read; settle() says why."""
        known = {row.target for row in self.now.rows}
        try:
            return {row.target: row for row in outline(template, self.direction, self.target_format).rows if row.target not in known}
        except Unreadable:
            return {}

    def reach(self, path, at):
        """(the path with the position in every list, how much of it is there already)."""
        path = list(path)
        while True:
            here = self.holders(path[:at])
            if not here:
                raise Cannot('Add this field in the code.')
            if here[0].kind == '[' and isinstance(path[at], str):
                path.insert(at, 0)  # items.code is the code of each item.
            elif here[0].kind == '{' and isinstance(path[at], int):
                path[at] = str(path[at])
            if at >= len(path) - 1 or not self.holders(path[:at + 1]):
                return path, at
            at += 1

    def into(self, template, holder, rest, source, change, target):
        """The template with something new at the end of this object or list."""
        inner = [(name, start, end) for name, _, start, end in self.now.blocks if start > holder.start and end < holder.end]
        if holder.kind == '[':
            if any(name in ('list', 'foreach') for name, *_ in inner):
                raise Cannot(f'{spoken(holder.target) or "The list"} is filled with every item of the input, so a single item cannot be added. Add a field to its items instead.')
            if not isinstance(rest[0], int) or rest[0] != holder.count:
                raise Cannot(f'{spoken(holder.target) or "The list"} has {holder.count} {"item" if holder.count == 1 else "items"}, so the next one is {spoken(holder.target)}[{holder.count}].')
        # What stands directly in it. When all of that depends on a condition, nobody knows whether a comma is needed.
        members = [row.start for row in self.now.rows if row.start is not None and row.path[:-1] == holder.path] + [h.start for h in self.now.holders if h.path[:-1] == holder.path and h.path]
        members = [at for at in members if holder.start < at < holder.end]
        if holder.count and members and all(any(start < at < end for _, start, end in inner) for at in members):
            raise Cannot(f'Everything in {spoken(holder.target) or "the output"} depends on a condition. Add this field in the code.')
        close = holder.end - 1
        before = template[:close].rstrip()
        text = self.around(rest, source, change, close, target, holder)
        own_line, indent = self.shape(holder)
        if not own_line:
            comma = '' if not holder.count or before.endswith(',') else ', '
            return before + comma + text + template[close:]
        comma = '' if not holder.count or before.endswith(',') else ','
        return before + f'{comma}\n{indent}{text}\n{re.search(r"[ \t]*$", template[:close])[0] if self.closes_alone(template, close) else self.indent_at(holder.start)}' + template[close:]

    def indent_at(self, at):
        """How far the line is moved in on which this place is."""
        return re.search(r'(?:^|\n)([ \t]*)[^\n]*$', self.template[:at])[1]

    @staticmethod
    def closes_alone(template, close):
        return re.search(r'\n[ \t]*$', template[:close]) is not None

    def shape(self, holder):
        """(does everything in it stand on a line of its own, how far is that moved in)."""
        inner, outside = self.template[holder.start + 1:holder.end - 1], self.indent_at(holder.start)
        first = re.match(r'\s*\n([ \t]*)\S', inner)
        if first:
            return True, first[1]
        unit = next((found[1] for found in re.finditer(r'\n([ \t]+)\S', self.template[self.now.begin:])), '  ')
        # An empty one takes the way in which everything around it is written.
        return not inner.strip() and '\n' in self.template[self.now.begin:].strip(), outside + (unit if len(unit) <= 4 else '  ')

    def around(self, rest, source, change, at, target, holder=None, inside=False):
        """"customer": {"name": ...}: the new value with the objects and lists around it, as it stands at this place. inside: without the first name."""
        lined, indent = self.shape(holder) if holder else ('\n' in self.template[self.now.begin:].strip(), self.indent_at(at))
        unit = '  '
        fake = type(self.now.rows[0] if self.now.rows else Row())(path=tuple(rest), target=target, start=at, end=at, fmt='JSON', format='', marks=[], how='fixed')
        value = self.given.get(source)
        typed = isinstance(value, (int, float)) and isinstance(self.wanted.get(target), (int, float)) or source[0:1] == '=' and change.get('typed') and re.fullmatch(r'=(?:-?\d{1,15}(\.\d+)?|true|false|null)', source)
        fake.quoted = not typed

        def write(parts, depth):
            if not parts:
                return self.written(fake, source, change.get('format'))[0]
            value = write(parts[1:], depth + 1)
            text = value if isinstance(parts[0], int) or inside and not depth else f'{json.dumps(parts[0], ensure_ascii=False)}: {value}'
            if not depth:
                return text
            brackets = '[]' if isinstance(parts[0], int) else '{}'
            near, far = indent + unit * depth, indent + unit * (depth - 1)
            return f'{brackets[0]}\n{near}{text}\n{far}{brackets[1]}' if lined else brackets[0] + text + brackets[1]
        return write(list(rest), 0)

    def nest_xml(self, path, source, change):
        """A new element in XML, with the elements around it that are not there yet."""
        rows = [r for r in self.now.rows if r.start is not None and str(r.path[-1])[:1] != '@']
        bare = lambda row: tuple(part for part in _plain(row.path) if not isinstance(part, int))
        path = [part for part in path if not isinstance(part, int)]
        root = bare(rows[0])[0]
        for start in range(min(map(len, map(bare, rows)))):
            # Envelopes around everything need not be said.
            for at in range(len(path) - 1, 0, -1):
                inside = [r for r in rows if len(bare(r)) > start + at and bare(r)[start:start + at] == _plain(path[:at])]
                if inside:
                    return self.put_xml(inside, start + at, path[at:], source, change)
        counts = {}
        for r in rows:
            counts[bare(r)[:-1]] = counts.get(bare(r)[:-1], 0) + 1
        parent = max(counts, key=counts.get) or (root,)
        return self.put_xml([r for r in rows if bare(r)[:len(parent)] == parent], len(parent), path, source, change)

    def put_xml(self, inside, level, rest, source, change):
        """Behind the last element at this level: the new one."""
        depth = lambda r: sum(start < r.start and end > r.end for _, _, start, end in self.now.blocks)
        row = [r for r in inside if depth(r) == min(map(depth, inside))][-1]
        at, prefix = row.end, ''
        for _ in range(len([part for part in row.path if not isinstance(part, int)]) - level):
            closed = re.compile(r'(?:\s|</#[^>]*>|<#--.*?-->)*</((?:[\w.\-]+:)?)[^<>\s/]+\s*>', re.S).match(self.template, at)
            if not closed:
                raise Cannot('Add this field in the code.')
            at, prefix = closed.end(), closed[1]
        for part in rest:
            if not re.fullmatch(r'[A-Za-z_][\w\-]{0,119}', part):
                raise Cannot('Attributes are added in the code.' if part[:1] == '@' else 'The name of an element starts with a letter and has letters, digits, dashes and underscores.')
        fake = type(row)(path=(*row.path[:-1], *rest), target='.'.join(rest), start=at, end=at, fmt='XML', format='', marks=[], how='fixed', quoted=False)
        indent, text = self.indent_at(at), self.written(fake, source, change.get('format'))[0]
        lined = '\n' in self.template[self.now.begin:].strip()
        for n in range(len(rest) - 1, -1, -1):
            tag, near, far = prefix + rest[n], indent + '  ' * (n + 1), indent + '  ' * n
            text = f'<{tag}>{text}</{tag}>' if n == len(rest) - 1 or not lined else f'<{tag}>\n{near}{text}\n{far}</{tag}>'
        self.accept(self.put(at, at, (f'\n{indent}' if lined else '') + text))

    def loops(self, holder):
        """The <#list> blocks that fill this list, without those of the lists inside it."""
        inner = [h for h in self.now.holders if h.kind == '[' and holder.start < h.start and h.end < holder.end]
        return [block for block in self.now.blocks if block[0] in ('list', 'foreach') and holder.start < block[2] and block[3] < holder.end and not any(h.start < block[2] and block[3] < h.end for h in inner)]

    def lists(self):
        """[{'target': a list of the output, 'each': the list of the input that fills it, 'one': can it be repeated}]."""
        found, seen = [], set()
        for holder in self.now.holders:
            if holder.kind != '[' or not holder.path or holder.target in seen:
                continue
            seen.add(holder.target)
            each, loops = '', self.loops(holder)
            each = self.gone_through(loops[0]) if loops else ''
            found.append({'target': holder.target, 'each': each, 'one': not loops and holder.count == 1, **(self.chosen(loops[0], each) if each else {})})
        return found

    def gone_through(self, loop):
        """The list of the input that a <#list> goes through."""
        code = re.match(r'(.*\S)\s+as\s+\w+', loop[1], re.S)
        value = code and reader._read(code[1], self.scope(loop[2]), self.now.free)
        return self.own_list(reader._source(value.paths[0], self.direction) or '') if value and len(value.paths) == 1 else ''

    def own_list(self, name):
        """The sample's own name for a list that the template goes through."""
        bare, wanted = lambda parts: [re.sub(r'^\{[^}]*\}', '', str(p)) for p in parts], [str(part) for part in parts_of(name)]
        if not name or any(n.startswith((f'{name}.0.', f'{name}.')) or n == f'{name}.0' for n in self.given):
            return name
        for given in self.given:
            parts = parts_of(given)
            for end in range(len(wanted), len(parts) + 1):
                if bare(parts[:end])[-len(wanted):] == wanted:
                    return path_name(parts[:end])
        return name

    def chosen(self, loop, each):
        """{'only': {'field', 'operator', 'value'}} when only some of the items are taken, {'only': {'code'}} when that is decided in its own way."""
        _, word, test = _filtered(re.match(r'(.*\S)\s+as\s+\w+', loop[1], re.S)[1])
        if not test:
            return {}
        simple = condition(test) if word else None
        value = simple and reader._read(simple[0], {**self.scope(loop[2]), word: reader.Value([(*self.path_of(loop), 0)], 'direct')}, self.now.free)
        name = self.own_name(reader._source(value.paths[0], self.direction) or '') if value and len(value.paths) == 1 else ''
        return {'only': {'field': name, 'operator': simple[1], **({'value': simple[2]} if simple[2] is not None else {})} if name.startswith(each) else {'code': test[:200]}}

    def path_of(self, loop):
        return reader._read(re.match(r'(.*\S)\s+as\s+\w+', loop[1], re.S)[1], self.scope(loop[2]), self.now.free).paths[0]

    def only(self, target, rule):
        """Which items of the input this list of the output has: those with a value, or all of them (None)."""
        holder = next((h for h in self.now.holders if h.kind == '[' and h.path and h.target == target), None)
        loop = next(iter(self.loops(holder)), None) if holder else None
        each = self.gone_through(loop) if loop else ''
        if not each:
            raise Cannot(f'{spoken(target)} is not filled from a list of the input.')
        code, word = re.match(r'(.*\S)\s+as\s+(\w+)', loop[1], re.S).groups()
        base = _filtered(code)[0]
        if base is None:
            raise Cannot(f'{spoken(target)} chooses its items in its own way. Change it in the code.')
        if rule:
            path, inside = parts_of(rule.get('field') or ''), parts_of(each)
            inside = (*inside, 0) if path[len(inside):len(inside) + 1] == (0,) else inside  # A list of one in XML has no number.
            if rule.get('operator') not in OPERATORS or path[:len(inside)] != inside or self.source_format != 'XML' and inside[-1] != 0:
                raise Cannot(f'Choose a field that each of {spoken(each)} has, and a comparison.')
            own = word + (expression(('x', *path[len(inside):]), self.source_format, 'RESPONSE')[len(expression(('x',), self.source_format, 'RESPONSE')):] if path[len(inside):] else '')
            branch = {'field': rule['field'], 'operator': rule['operator'], 'value': rule.get('value', ''), 'then': ''}
            test = render_condition({'branches': [branch], 'else': ''}, lambda _: own, lambda _: '', literal, self.source_format, {rule['field']: path})[len('<#if '):-len('><#else></#if>')]
            base = f'({_bare(base) if "!" in base else f"({_bare(base)})![]"})?filter({word} -> {_bare(test)})'
        else:
            base = _bare(base)
        at = self.template.index(code, loop[2])
        self.settle(self.put(at, at + len(code), base))
        name = lambda: spoken('.'.join(map(str, path[len(inside):])) or each)
        words = {'eq': 'is', 'ne': 'is not', 'in': 'is one of', 'not_in': 'is none of', 'gt': 'is more than', 'gte': 'is at least', 'lt': 'is less than', 'lte': 'is at most', 'exists': 'is there', 'not_exists': 'is missing', 'starts': 'starts with'}
        wanted = rule and rule.get('value')
        self.said.append(f'{spoken(target)} has only those of {spoken(each)} where {name()} {words[rule["operator"]]}' + ('' if 'exists' in rule['operator'] else ' ' + (', '.join(map(str, wanted)) if isinstance(wanted, list) else str(wanted))) if rule else f'{spoken(target)} has all of {spoken(each)}')

    def spread(self, row, source):
        """(the row, the lists of the input that are gone through for it). A list that someone just began gets one item for every item of the list that its first field comes from."""
        if row.fmt != 'JSON' or self.now.free:
            return row, []
        lists, inside = [], self.way(source)
        mine, theirs = ([n for n, part in enumerate(path) if isinstance(part, int)] for path in (row.path, inside))
        for m, n in reversed(list(zip(reversed(mine), reversed(theirs)))):
            holder = next((h for h in self.holders(row.path[:m]) if h.kind == '[' and h.count == 1), None)
            others = [r for r in self.now.rows if r.path[:m + 1] == row.path[:m + 1] and r.target != row.target]
            if holder and not self.loops(holder) and all(r.how in ('fixed', 'empty') and r.text.strip().strip('"') in ('', 'null', '{}', '[]') for r in others):
                lists.append(path_name(inside[:n]))
                self.repeat(holder, lists[-1])
                row = self.row(row.target)
        return row, lists

    def each(self, target, name):
        """This list of the output gets one item for every item of this list of the input."""
        holder = next((h for h in self.now.holders if h.kind == '[' and h.path and h.target == target), None)
        if holder is None:
            raise Cannot(f'{spoken(target)} is no list of the output.')
        if self.loops(holder):
            raise Cannot(f'{spoken(target)} is filled from a list already. Change that in the code.')
        if holder.count != 1:
            raise Cannot(f'{spoken(target)} has {holder.count} items of its own. Leave one of them, and it can be repeated.')
        if self.given and not any(n.startswith(name + '.0') for n in self.given):
            raise Cannot(f'The input has no list {spoken(name)}.')
        start = parts_of(name) + (0,)
        first = [r.target for r in self.now.rows if r.path[:len(holder.path) + 1] == (*holder.path, 0) and len(r.marks) == 1 and any(parts_of(self.own_name(s))[:len(start)] == start for s in [r.source or ''] if s[:1] not in ('', '@'))]
        self.repeat(holder, name)
        for field in first:
            # What read the first one of them reads each of them now.
            row = self.row(field)
            template = self.swap(row, self.own_name(row.source))
            if template is None:
                raise Cannot(f'{spoken(field)} reads only the first of {spoken(name)}. Change it in the code.')
            self.settle(template, moved=(field,))
        self.said.append(f'{spoken(target)} has one item for each of {spoken(name)}')

    def repeat(self, holder, name):
        """The only item of this list stands in <#list> from now on."""
        item = next((h for h in self.now.holders if h.path == (*holder.path, 0) and holder.start < h.start and h.end < holder.end), None) or next((r for r in self.now.rows if r.path == (*holder.path, 0)), None)
        if item is None or item.start is None:
            raise Cannot(f'{spoken(holder.target)} cannot be repeated on its own. Change it in the code.')
        text, start, end, word, n = self.template, item.start, item.end, 'item', 1
        while re.search(rf'\b{word}\b', re.sub(r'"(?:\\.|[^"\\$])*"', '', text)):
            n += 1
            word = f'item{n}'
        loop = f'<#list ({self.reference(name, start)})![] as {word}>'
        lined = re.search(r'\n([ \t]*)$', text[:start]) if re.match(r'[ \t]*\n', text[end:]) else None
        if lined:
            loop, close = f'{loop}\n{lined[1]}', f'<#sep>,</#sep>\n{lined[1]}</#list>'
        else:
            close = '<#sep>,</#sep></#list>'
        self.settle(text[:start] + loop + text[start:end] + close + text[end:])

    def remove_holder(self, target):
        """A whole object or list goes, with everything in it."""
        here = [h for h in self.now.holders if h.target == target and h.path]
        if len(here) != 1 or not here[0].key or here[0].key[0] is None:
            raise Cannot(f'{spoken(target)} cannot be removed on its own. Remove it in the code.')
        holder = here[0]
        gone = [r.target for r in self.now.rows if r.path[:len(holder.path)] == holder.path]
        self.remove(Row(path=holder.path, target=target, fmt='JSON', key=holder.key, start=holder.start, end=holder.end), gone)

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

    def asked(self, code):
        """What a condition of the template asks for, as a branch without a value: {'field', 'operator', 'value', 'also', 'any'}. None when it is written in another way."""
        found = conditions(code)
        if not found:
            return None
        asked = []
        for reference, operator, value in found[0]:
            read = reader._read(reference, self.now.env, self.now.free)
            name = reader._source(read.paths[0], self.direction) if len(read.paths) == 1 else None
            if not name:
                return None
            one = {'field': self.own_name(name), 'operator': operator, **({'value': value} if value is not None else {})}
            if one not in asked:
                asked.append(one)
        return {**asked[0], **({'also': asked[1:]} if asked[1:] else {}), **({'any': True} if found[1] and asked[1:] else {})}

    def parts_of_check(self, code):
        """(when, the check itself) of a condition that stops. when is None for a check that always counts, and the check is '' when stopping depends on nothing but `when`."""
        whole = self.asked(code)
        if whole:
            names = {test['field'] for test in tests(whole)}
            # “It is missing, or none of these” is a check of one field, and no condition around one.
            if not (len(names) == 1 and (whole.get('any') or whole['operator'] == 'not_exists')):
                return whole, ''
            return None, code
        if len(_apart(code, '||')) == 1:
            sides = _apart(code, '&&')
            when = self.asked(sides[0]) if len(sides) == 2 and all(_bare(side) != side for side in sides) else None
            if when:
                return when, sides[1]
        return None, code

    def when(self, branch, at):
        """A condition as FreeMarker for this place."""
        if not isinstance(branch, dict) or set(branch) - TEST - {'also', 'any'}:
            raise Cannot('This condition is not complete.')
        try:
            check({'branches': [{**branch, 'then': ''}], 'else': ''})
        except ValueError as exc:
            raise Cannot(str(exc)) from exc
        asked = tests(branch)
        for test in asked:
            self.wants(test['field'])
        paths = {test['field']: self.way(test['field']) for test in asked}
        references = {path: self.reference(field, at) for field, path in paths.items()}
        return whether(branch, references.__getitem__, literal, self.source_format, paths, self.is_number)

    def before_all(self):
        """Where the first check goes: before anything is written, and outside of what stands around it."""
        self.load_input()
        at = self.now.begin
        return min([start for _, _, start, end in self.now.blocks if start < at < end], default=at)

    def add_check(self, change):
        rule = {'on_failure': 'stop', **change['check']}
        field, when, kind, value = rule.get('field'), rule.pop('when', None), rule.get('type'), str(rule.get('value', '')).strip()
        message = str(rule.get('message') or '').strip()[:300]
        if not kind and when:
            at = self.before_all()
            condition_ = self.when(when, at)
            rule['message'] = message or asked_in_words(when)[:300]
            self.settle(self.put(at, at, f'<#if {condition_}><#stop {literal(rule["message"])}></#if>\n'))
            self.said.append(f'It stops when {asked_in_words(when)}')
            return
        if self.given and field not in self.given and not (self.direction != 'REQUEST' and field == http_status.name()):
            raise Cannot(f'The input has no field {spoken(field)}.')
        at = self.before_all()
        reference = self.reference(field, at)
        if kind in ('min', 'max', 'length', 'min_length', 'max_length') and not re.fullmatch(r'\d{1,15}' if 'length' in kind else r'-?\d{1,15}(\.\d+)?', value):
            raise Cannot('Enter how many characters, as a whole number.' if 'length' in kind else 'Enter a number to compare with.')
        # What the partner's side, or a person in the log, reads when it stops here.
        called = 'HTTP status' if field == http_status.name() else spoken(field)
        rule['message'] = message or (SAYS.get(kind, '{} is not valid').format(called, value) + (f' when {asked_in_words(when)}' if when else ''))[:300]
        found = []
        try:
            validation_blocks([rule], {field: self.way(field)}, self.source_format, found, direction=self.direction, expression_fn=lambda path: reference)
        except re.error:
            raise Cannot('This pattern cannot be read. An example of one: [0-9]{6,15}') from None
        except ValueError as exc:
            raise Cannot(str(exc)) from None
        guard = found[0][1]
        if self.is_number(field) and not re.search(r'number_format\s*=', self.template):
            # 1500 is written as 1,500 where the template does not say otherwise, and that is neither a number nor 4 characters.
            plain = f'{reference}?string?replace(",", "")'
            guard = guard.replace(f'{reference}?string', plain).replace(f'{reference}?number', plain + '?number')
        if when:
            guard = f'({self.when(when, at)}) && ({guard})'
        self.settle(self.put(at, at, f'<#if {guard}><#stop {literal(rule["message"])}></#if>\n'))
        self.said.append(f'{called} is checked ' + (f'when {asked_in_words(when)}' if when else 'before anything is sent' if self.direction == 'REQUEST' else 'first'))

    def a_check(self, at):
        found = self.checks()
        if not isinstance(at, int) or not 0 <= at < len(found):
            raise Cannot('This check is no longer in the template.')
        return found[at]

    def set_check(self, change):
        """Another condition for a check that is there, or another message. Without `when` in the change, the condition stays."""
        start, end, code, message = self.a_check(change['recheck'])
        when, own = self.parts_of_check(code)
        said, told = str(change.get('message') or '').strip()[:300], change.get('message') is not None
        if 'when' in change:
            before, when = when, change['when']
            if not when and not own:
                raise Cannot('This check is nothing but its condition. Remove it instead.')
            code = (f'({self.when(when, start)}) && ({_bare(own)})' if own else self.when(when, start)) if when else _bare(own)
            if (not told or said == message) and before:
                # A message that was made from the condition goes along with it.
                was, now = asked_in_words(before), asked_in_words(when) if when else ''
                said = now if message == was else message.replace(f' when {was}', f' when {now}' if now else '') if message.endswith(f' when {was}') else message
        self.settle(self.put(start, end, f'<#if {code}><#stop {literal(said or message)}></#if>'))
        self.said.append(f'The check “{said or message}” is changed')

    def pass_on(self, old, new, target):
        """Nothing takes this input field any more. A check that only asks for it is about the one that took its place, or goes with the output that it was for. new: that field, '' for none."""
        leaf, own, fresh = (spoken(str(parts_of(name)[-1])) if name else '' for name in (target, old, new))
        for start, end, code, message in reversed(self.checks()):
            env = self.scope(start)
            paths = {path for path in reader._read(code, env, self.now.free).paths if path}
            if {self.own_name(reader._source(path, self.direction) or '') for path in paths} != {old}:
                continue
            of_the_output = re.match(rf'{re.escape(leaf)}\b', message) is not None
            required = not re.sub(r'(?:!|\(|\)|\s|\|\||\?\?|\?(?:has_content|string|trim)\b)', '', re.sub(r'[\w.\[\]"@-]+(?=\)|\?)', '', code))
            if new and (required or of_the_output):
                after = code
                for path in sorted(paths, key=len, reverse=True):
                    after = self.renamed(after, env, path, self.reference(new, start)) or after
                if after == code:
                    continue
                plain = lambda text: re.sub(r'\s+', '', _bare(text))
                there = any(plain(one) == plain(after) for at, _, one, _ in self.checks() if at != start)
                said = re.sub(rf'(?<![\w.]){re.escape(own)}(?![\w.])', lambda _: fresh, message)
                line = '' if there else f'<#if {after}><#stop {literal(said)}></#if>'
                self.settle(self.put(start, end + (there and self.template[end:end + 1] == '\n'), line))
                self.said.append(f'The check of {own} is gone, because {fresh} has one' if there else f'The check of {own} is for {fresh} now')
            elif not new and (of_the_output or re.match(rf'{re.escape(own)} is required by the partner', message)):
                self.settle(self.put(start, end + (self.template[end:end + 1] == '\n'), ''))
                self.said.append(f'Its check “{message}” is gone too')

    def drop_check(self, change):
        start, end, _, message = self.a_check(change['drop_check'])
        end += 1 if self.template[end:end + 1] == '\n' else 0
        self.settle(self.put(start, end, ''))
        self.said.append(f'The check “{message}” is gone')


def shown_checks(editor):
    """The checks for a person. when: the condition under which it counts, and whole: there is nothing but the condition."""
    found = []
    for start, _, code, message in editor.checks():
        when, own = editor.parts_of_check(code)
        found.append({'message': message, 'condition': _bare(code)[:300], 'line': editor.template.count('\n', 0, start) + 1, **({'when': when, 'when_text': asked_in_words(when), 'whole': not own} if when else {})})
    return found
