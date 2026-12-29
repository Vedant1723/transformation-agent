"""Preview-oriented mapping and validation for the authenticated workbench."""
from app.core.observability import traced as _log_traced, exception_event as _log_exception
import json
import math
import re
from decimal import Decimal
from collections import Counter

from lxml import etree

from app.transformations.structure import collections, plan_loops
from app.transformations.request_context import setup
from app.transformations.json_validation import strict_json, finite_values
from app.transformations.matching import MODEL_REASON
from app.transformations.meaning import kind_of

PREAMBLE = '<#setting number_format="computer">\n<#setting boolean_format="c">\n<#assign body = JsonUtils.getJsonAsMap(input)>\n'

CONFIRMED_REASON = 'Confirmed mapping from feedback'
SIMILAR_REASON = 'Mapping from a similar approved scenario'
LEARNED_REASONS = (CONFIRMED_REASON, SIMILAR_REASON)
LIVE_REASON = 'Used in a live template'


@_log_traced('app.transformations.workbench.literal', level=10)
def literal(value):
    # FreeMarker does not accept a backslash before $. Split interpolation
    # markers across string literals so partner text remains literal data.
    parts=re.split(r'(?<=[$#])(?=\{)',str(value))
    encoded=[json.dumps(part,ensure_ascii=False) for part in parts]
    return encoded[0] if len(encoded)==1 else '('+' + '.join(encoded)+')'


@_log_traced('app.transformations.workbench.xml_root', level=10)
def xml_root(payload):
    if not isinstance(payload, str) or '<!DOCTYPE' in payload.upper():
        raise ValueError('XML must be text without a DOCTYPE.')
    return etree.fromstring(payload.encode(), etree.XMLParser(resolve_entities=False, no_network=True,
                                                           remove_comments=True, remove_pis=True))


class Text(str):
    """The text of an XML element that has attributes too: <amount currency="UGX">500</amount>. `about` holds them, {'@currency': 'UGX'}."""
    about: dict

    def __new__(cls, value, about):
        text = super().__new__(cls, value)
        text.about = about
        return text

    def __reduce__(self):
        return Text, (str(self), self.about)


# What only says which field an element is: <param name="msisdn">2567…</param>. It is the same in every message, and nothing is ever filled into it.
_NAMES_IT = {'name', 'key', 'field', 'label', 'param', 'tag'}


def attributes(node):
    """{'@name': value} of the attributes of an XML element that hold data. What belongs to XML and SOAP themselves is none: xsi:type, encodingStyle."""
    said = {name: value for name, value in node.attrib.items() if not name.startswith('{') and name.lower() not in ('encodingstyle', 'schemalocation', 'mustunderstand')}
    if len(node) == 0 and (node.text and node.text.strip() or {'value', 'val'} & {name.lower() for name in said}):
        said = {name: value for name, value in said.items() if name.lower() not in _NAMES_IT}
    parent = node.getparent()
    if parent is not None and any(name.lower() == 'id' for name in said) and sum(one.tag == node.tag for one in parent) > 1:
        said = {name: value for name, value in said.items() if name.lower() != 'id'}  # <field id="4">: which one it is.
    return {'@' + name: value for name, value in said.items()}


def placed_in(root, path, value):
    """Writes a value into the element or the attribute at this path, the document element first. What is not there yet is made."""
    node = root
    steps = list(path[1:])
    while steps:
        tag = steps.pop(0)
        at = int(steps.pop(0)) if steps and str(steps[0]).isdigit() else 0
        if str(tag).startswith('@'):
            node.set(tag[1:], str(value))
            return
        found = [child for child in node if child.tag == tag]
        node = found[at] if at < len(found) else etree.SubElement(node, tag)
    node.text = str(value)


@_log_traced('app.transformations.workbench.normalize', level=10)
def normalize(payload, fmt):
    fmt = fmt.upper()
    if fmt == 'XML':
        root = xml_root(payload)
        def convert(node):
            about = attributes(node) if node.attrib else {}
            if not len(node):
                return Text(node.text or '', about) if about else node.text or ''
            result = about
            counts = Counter(child.tag for child in node)
            for child in node:
                value = convert(child)
                if counts[child.tag] > 1:
                    result.setdefault(child.tag, []).append(value)
                else:
                    result[child.tag] = value
            return result
        return {root.tag: convert(root)}
    if fmt not in ('JSON', 'ISO'):
        raise ValueError('Supported formats: JSON, XML, ISO.')
    if isinstance(payload, str):
        if fmt == 'ISO' and not payload.lstrip().startswith('{'):
            fields = {}
            for line in payload.splitlines():
                if not line.strip():
                    continue
                key, separator, value = line.partition('=')
                key = key.strip()
                if not separator or key in fields:
                    raise ValueError('ISO input requires unique field=value lines, for example 0=0200 and 4=1250.')
                fields[key] = value
            payload = fields
        else:
            payload = strict_json(payload)
    if not isinstance(payload, dict):
        if isinstance(payload, list):
            raise ValueError('This sample is a list, [ … ], at its top. Leave one of its entries, { … }, and paste that.')
        raise ValueError(f'{fmt} requires an object. ISO uses a JSON object keyed by field number.')
    if fmt == 'ISO' and any(not str(k).isdigit() or not 0 <= int(k) <= 128 for k in payload):
        raise ValueError('ISO field numbers must be between 0 and 128.')
    if fmt == 'ISO' and any(isinstance(value, (dict, list)) for value in payload.values()):
        raise ValueError('ISO field=value messages require scalar fields. Repeating groups need your partner subfield/packing specification; use JSON or XML for generic collections.')
    return finite_values(payload)


def leaves(value, path=()):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from leaves(child, path + (key,))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from leaves(child, path + (index,))
    elif isinstance(value, Text):
        # <result code="0" text="Accepted"/> says everything in its attributes.
        if value.strip() or len(value.about) < 2 and len(path) > 1:
            yield path, str(value)
        for name, said in value.about.items():
            yield path + (name,), said
    else:
        yield path, value


@_log_traced('app.transformations.workbench.path_name', level=10)
def path_name(path):
    return '.'.join(map(str, path))


def fixed_value(text, sample, fmt, name):
    """A mapping written as =VALUE always sends VALUE, typed like the target sample."""
    if fmt != 'JSON':
        if fmt == 'ISO' and ('\n' in text or '\r' in text):
            raise ValueError(f'The fixed value for {name} must not contain line breaks.')
        return text
    # A template that was saved sends null where the partner has nothing.
    if text in ('', 'null') and not isinstance(sample, str):
        return None
    if isinstance(sample, bool):
        if text.lower() not in ('true', 'false'):
            raise ValueError(f'The fixed value for {name} must be true or false.')
        return text.lower() == 'true'
    if isinstance(sample, (int, float)):
        if not re.fullmatch(r'-?\d{1,15}(\.\d{1,10})?', text):
            raise ValueError(f'The fixed value for {name} must be a number.')
        return float(text) if '.' in text else int(text)
    return text


def accessor(part):
    """FreeMarker access for one path part; lxml names namespaced XML elements {uri}name."""
    if isinstance(part, int):
        return f'[{part}]'
    if re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', part):
        return '.' + part
    return f'[{literal(part)}]'


def xml_accessor(part):
    # XPath needs no <#ftl ns_prefixes> header and works whatever prefix the sender uses.
    match = re.fullmatch(r"\{([^}']*)\}([^']+)", part) if isinstance(part, str) else None
    if not match:
        return accessor(part)
    return f'[{literal(f"*[local-name()=\'{match[2]}\' and namespace-uri()=\'{match[1]}\']")}]'


@_log_traced('app.transformations.workbench.expression', level=10)
def expression(path, source_format='JSON', direction='RESPONSE'):
    metadata = direction.upper() == 'REQUEST' and path and path[0] in ('addProps','header','headers')
    if metadata and path[0]=='header':path=('headers',)+tuple(path[1:])
    if source_format.upper() == 'XML' and not metadata:
        # body is already the document element, not a JSON map containing the root name.
        path = path[1:]
    if direction.upper() == 'REQUEST' and not metadata and (not path or path[0] != 'request' or len(path) == 1):
        path = ('request',) + path
    access = xml_accessor if source_format.upper() == 'XML' and not metadata else accessor
    return 'body' + ''.join(access(part) for part in path)


@_log_traced('app.transformations.workbench.validation_blocks', level=10)
def validation_blocks(rules, paths, source_format='JSON', conditions=None, direction='RESPONSE', expression_fn=None):
    blocks = []
    for rule in rules:
        field, kind, value = rule.get('field'), rule.get('type'), rule.get('value', '')
        if field not in paths:
            raise ValueError(f'Validation field {field!r} is not present in the source sample.')
        expr = expression_fn(paths[field]) if expression_fn else expression(paths[field], source_format, direction)
        text = f'{expr}?string'
        if kind == 'required':
            condition = f'!({expr})?has_content || !({expr}?string?trim)?has_content'
        elif kind in ('min', 'max', 'min_length', 'max_length', 'length'):
            number = float(value)
            if not math.isfinite(number):
                raise ValueError('Validation bounds must be finite numbers.')
            if 'length' in kind and (number < 0 or not number.is_integer()):
                raise ValueError('Length must be a nonnegative integer.')
            left = text + '?length' if 'length' in kind else expr + '?number'
            op = '!=' if kind == 'length' else 'lt' if kind.startswith('min') else 'gt'
            condition = f'({left} {op} {format(Decimal(str(number)), "f")})'
            if 'length' not in kind:
                condition = f'!({text}?matches("[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?")) || ({condition})'
        elif kind in ('regex', 'email'):
            pattern = str(value) if kind == 'regex' else r'[^\s@]+@[^\s@]+\.[^\s@]+'
            re.compile(pattern)
            condition = f'!({text}?matches({literal(pattern)}))'
        elif kind == 'enum':
            choices = [x.strip() for x in str(value).split(',') if x.strip()]
            if not choices:
                raise ValueError('Allowed values must not be empty.')
            condition = f'!([{", ".join(literal(x) for x in choices)}]?seq_contains({text}))'
        elif kind == 'type':
            predicates = {'string': 'is_string', 'number': 'is_number', 'boolean': 'is_boolean'}
            if value not in predicates:
                raise ValueError('Type must be string, number, or boolean.')
            condition = f'!({expr}?{predicates[value]})'
            if source_format.upper() in ('XML', 'ISO') and value == 'number':
                condition = f'!({text}?matches("[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?"))'
            elif source_format.upper() in ('XML', 'ISO') and value == 'boolean':
                condition = f'!(["true", "false"]?seq_contains({text}))'
        else:
            raise ValueError(f'Unsupported validation: {kind}')
        if source_format.upper() == 'XML' and paths[field][0] not in ('addProps','header','headers') and not str(paths[field][0]).startswith('@'):
            # Missing XML children are empty node sequences: ?? alone is not an existence check.
            condition = f'!({expr})?has_content || ({expr})?size != 1 || ({condition})'
        elif kind != 'required':
            condition = f'!({expr})?? || ({condition})'
        action = rule.get('on_failure', 'stop')
        if action not in ('stop', 'fallback'):
            raise ValueError('Validation failure action must be stop or fallback.')
        if conditions is not None:
            conditions.append((rule, condition))
        message = rule.get('message') or f'{field}: {kind} validation failed' + (f' ({value})' if value != '' and kind not in ('required', 'email') else '')
        if action == 'stop':
            blocks.append(f'<#if {condition}><#stop {literal(message)}></#if>')
    return '\n'.join(blocks)


@_log_traced('app.transformations.workbench.parse_instructions', level=10)
def parse_instructions(message, fields):
    """Small explicit command language. Never silently ignore unknown instructions."""
    rules = []
    for command in re.split(r'[;\n]+', message.strip()):
        if not command.strip():
            continue
        command = command.strip()
        match = re.fullmatch(r'(?:require|required)\s+(.+)', command, re.I)
        if match:
            rules.append({'field': match[1].strip(), 'type': 'required'})
            continue
        match = re.fullmatch(r'(\S+)\s+(required|email|min|max|min_length|max_length|length|regex|enum|type)(?:\s+(.+))?', command, re.I)
        if not match:
            raise ValueError('Instruction not understood. Use “require msisdn” or “amount min 1”; separate commands with semicolons. You can also use the validation builder.')
        rules.append({'field': match[1], 'type': match[2].lower(), 'value': match[3] or ''})
    for rule in rules:
        if rule['field'] not in fields:
            raise ValueError(f"Unknown source field in instruction: {rule['field']}")
    return rules


@_log_traced('app.transformations.workbench.generate', level=10)
def generate(request, learned=None, similar=(), model=None, live=(), learned_formats=None):
    from app.transformations import conversions, matching
    from app.transformations.collection_filters import validate_filter
    source = normalize(request.source.payload, request.source.format)
    if request.direction == 'REQUEST':
        if request.additionalProperties:
            if 'addProps' in source:
                raise ValueError('Source already contains addProps. Move metadata into additionalProperties to avoid collisions.')
            source = {**source, 'addProps': request.additionalProperties}
        if request.headers:
            if 'header' in source or 'headers' in source:
                raise ValueError('Source already contains header. Move metadata into headers to avoid collisions.')
            source = {**source, 'headers': request.headers, 'header': request.headers}
    target = normalize(request.target.payload, request.target.format)
    def indexed_fields(payload,side):
        indexed={}
        for path,value in leaves(payload):
            name=path_name(path)
            if name in indexed:
                raise ValueError(f'{side} has an ambiguous dotted field path: {name}. Rename conflicting keys before generating.')
            indexed[name]=(path,value)
        return indexed
    sources = indexed_fields(source,'Source')
    targets = indexed_fields(target,'Target')
    source_lists = collections(source, request.source.format.upper() == 'XML')
    loops, loop_warnings = plan_loops(target, source_lists, request.target.format.upper() == 'XML', source)
    for plan in loops.values():
        if not any(p[:len(plan['prototype'])] == plan['prototype'] for p,v in sources.values()):
            raise ValueError(f"Collection {path_name(plan['source'])} has no sample fields. Add one representative item for generation; the generated loop accepts empty lists at runtime.")
    targets = {name:pair for name,pair in targets.items() if not any(
        isinstance(key[-1],int) and pair[0][:len(key)-1] == key[:-1] and
        len(pair[0]) >= len(key) and isinstance(pair[0][len(key)-1],int) and pair[0][len(key)-1] > 0
        for key in loops)}
    def owner(path):
        if path and path[0] in computed:
            parts = computed[path[0]][1]
            return owner(parts[0]) if parts else None
        matches = [key for key in source_lists if path[:len(key)] == key]
        return max(matches, key=len) if matches else None
    def target_owner(path):
        matches = [key for key in loops if path[:len(key)] == key]
        return loops[max(matches,key=len)]['source'] if matches else None
    if not sources or not targets:
        raise ValueError('Source and target must each contain at least one scalar field.')
    from app.transformations.generation_instructions import apply_instructions
    request = apply_instructions(request, sources, targets)
    overrides = request.mappings or {}
    # A list field may be named without its index (items.code); it means the first item (items.0.code).
    def first_item(names):
        found = {}
        for name, (path, _) in names.items():
            if all(not isinstance(p, int) or p == 0 for p in path) and any(isinstance(p, int) for p in path):
                found.setdefault('.'.join(str(p) for p in path if not isinstance(p, int)), name)
        return found
    short_sources, short_targets = first_item(sources), first_item(targets)
    overrides = {(key if key in targets else short_targets.get(key, key)):
                 (value if not isinstance(value, str) or value in sources or value.startswith(('@', '=')) else short_sources.get(value, value))
                 for key, value in overrides.items()}
    if set(overrides) - set(targets):
        raise ValueError('A mapping refers to a target field that no longer exists. Regenerate mappings.')
    formats = {(key if key in targets else short_targets.get(key, key)): value for key, value in (getattr(request, 'formats', None) or {}).items()}
    for name, conversion in formats.items():
        if name in targets and not conversions.valid(conversion):
            raise ValueError(f'The format {conversion!r} for {name} is not known. Use for example date:yyyy-MM-dd>dd/MM/yyyy, phone:+250, decimals:2, times:100, upper, lower or none.')
    mapped, rows, warnings, computed, constants, converted = {}, [], list(loop_warnings), {}, {}, {}
    from app.transformations import billing_terms, roles, semantic
    from app.transformations.business_conditions import prepare as prepare_conditions, render as render_conditions
    conditions = [*(getattr(request, 'conditions', []) or [])]
    business_rules = prepare_conditions(conditions, sources, targets, request.target.format.upper())
    for target_path, rule in business_rules.items():
        for branch in rule['branches']:
            source_owner=owner(sources[branch['field']][0])
            # Outside of a list, the first item says it: a partner that answers with [{"code": "00"}].
            if source_owner is not None and target_owner(target_path) is not None and source_owner!=target_owner(target_path):
                raise ValueError('Collection conditions must reference the corresponding target collection.')
    samples = matching.Samples(sources)
    # A reply tells whether the payment worked. Our own status then follows it, instead of always saying what the sample says.
    tells = matching.indicator(sources, model.indicators if model else ()) if request.direction.upper() == 'RESPONSE' else None

    def pool_for(path):
        return {n: pair for n, pair in sources.items() if owner(pair[0]) == target_owner(path) and not n.startswith('@') and not any(isinstance(p, int) and p > 0 for p in pair[0])
                # header is a legacy alias of headers; offering both makes every header match ambiguous.
                and not (request.direction == 'REQUEST' and request.headers and pair[0][0] == 'header')}

    def said(value):
        return '' if value is None or isinstance(value, (bool, dict, list)) else str(value).strip().casefold()

    def match(name, path, value):
        """(source, confidence, reason) for an output nobody decided yet, from the strongest evidence to the weakest."""
        pool = pool_for(path)
        chosen, confidence, reason = matching.find(path, value, pool, samples, model, request.direction.upper())
        whole = [other for other, _ in targets.values()]
        which = roles.part_of_name(path, whole) if not chosen else ''
        if which:
            same = [n for n, (source, _) in pool.items() if roles.part_of_name(source) == which]
            if len(same) == 1:
                return same[0], .9, matching.SAME_WORDS
        both = roles.first_and_last(path, pool, whole) if not which else None
        if both and (not chosen or chosen in both):
            return '@text:{' + both[0] + '} {' + both[1] + '}', .86, 'First and last name together'
        if not chosen and request.direction.upper() == 'RESPONSE' and source_lists and target_owner(path) is None:
            # The partner answers with a list of bills or customers, and we have room for one: the first is the one that was asked for.
            inside = {n: pair for n, pair in sources.items() if owner(pair[0]) is not None and not any(isinstance(p, int) and p > 0 for p in pair[0])}
            found, sure, _ = matching.find(path, value, inside, samples, model, 'RESPONSE')
            if found:
                chosen, confidence, reason = found, min(sure, .8), f'From the first entry of {path_name(owner(sources[found][0]))}'
        if not chosen and target_owner(path) is not None and said(value) not in ('', '0', '1') and not matching.SECRETS.search(str(matching.leaf(path))):
            # One item of a list has few fields, so that the same value stands in both says something, however short it is.
            shared = [n for n, (source, other) in pool.items() if said(other) == said(value) and not matching.opposite(path, source) and not roles.clash(path, source)]
            if len(shared) == 1:
                chosen, confidence, reason = shared[0], .8, matching.SAME_VALUE
        scalar = [n for n, pair in pool.items() if pair[0] == source_lists.get(target_owner(path))]
        if len(scalar) == 1:
            chosen, confidence, reason = scalar[0], 1.0, 'Scalar collection item'
        # Known derived fields are explicit, reviewable suggestions, never inferred from values alone.
        kind = str(path[-1]).lower()
        required = ('firstname','lastname') if kind == 'fullname' else ('quantity','unitprice') if kind in ('totalprice','linetotal') else ()
        parts = [[pair[0] for n,pair in pool.items() if str(pair[0][-1]).lower() == field] for field in required]
        if not chosen and parts and all(len(part)==1 for part in parts) and parts[0][0][:-1] == parts[1][0][:-1]:
            chosen = '@' + kind + ':' + '|'.join(path_name(part[0]) for part in parts)
            confidence, reason = .9, 'Suggested full-name join' if kind == 'fullname' else 'Suggested quantity × unitPrice'
            warnings.append(f'{name}: {reason}; verify this business rule before use.')
        return chosen, confidence, reason

    def compute(chosen):
        """Register a value that is worked out: @fullname:a|b, @now:pattern or @text:Bill {account}."""
        kind, _, rest = chosen[1:].partition(':')
        if kind == 'now' and conversions.valid(f'date:yyyy>{rest or "yyyy"}'):
            parts = []
        elif kind == 'text':
            parts = re.findall(r'\{([^{}]+)\}', rest)
            wrong = [p for p in parts if p not in sources]
            if wrong:
                raise ValueError(f'The text uses {wrong[0]}, which is not in the source sample.')
        else:
            parts = rest.split('|')
            if kind not in ('fullname','totalprice','linetotal') or len(parts)!=2 or any(p not in sources for p in parts):
                raise ValueError('The suggested calculation no longer matches the source sample. Clear the mapping and regenerate.')
        computed[chosen] = (kind, [sources[p][0] for p in parts])
        sources[chosen] = ((chosen,), '')

    def decided(name, path):
        """What a person, an approval or a live template says about a field, or None when it has to be matched."""
        chosen = overrides.get(name)
        if chosen is not None:
            return chosen, 1.0, 'Explicit mapping'
        chosen = (learned or {}).get(name)
        if (name in similar or name in live) and chosen in sources and owner(sources[chosen][0]) != target_owner(path):
            return None  # The list structure differs here; match this field afresh.
        if chosen == '' or chosen in sources or isinstance(chosen, str) and chosen.startswith(('@', '=')):
            # Reuse from a different payload shape is a suggestion, not a confirmation.
            return chosen, *((.95, LIVE_REASON) if name in live else (.9, SIMILAR_REASON) if name in similar else (1.0, CONFIRMED_REASON))
        return None

    space, partner_side = semantic.space_of(model), 'target' if request.direction.upper() == 'REQUEST' else 'source'
    told_about, told_type = getattr(request, 'descriptions', None) or {}, getattr(request, 'field_types', None) or {}

    def as_field(name, path, value, side):
        theirs = side == partner_side
        return semantic.Field(tuple(path), told_about.get(name, '') if theirs else '', told_type.get(name, '') if theirs else '', value)

    def by_meaning(name, path, value):
        """What the embeddings say about an output that nothing else fills: a semantic.Match, or None."""
        return space.best(as_field(name, path, value, 'target'), {n: as_field(n, source, other, 'source') for n, (source, other) in pool_for(path).items()})

    # All fields are matched before any is written: what one of them is follows from what the others are.
    guesses, closed, doubt = {}, {}, {}
    secrets, asking = {}, request.direction.upper() == 'REQUEST'
    for path, _ in targets.values():
        if asking and matching.SECRETS.search(str(matching.leaf(path))):
            secrets.setdefault(path[:-1], []).append(matching.leaf(path))
    # A partner that filled in its sample left out what is optional.
    filled = [name for name, (_, value) in targets.items() if value not in ('', None)]
    optional = asking and len(filled) >= 3 and len(filled) >= .5 * len(targets)
    for name, (path, value) in targets.items():
        if path not in business_rules and decided(name, path) is None:
            if value not in ('', None) and roles.calls(path, secrets.get(path[:-1])):
                guesses[name], closed[name] = ('', 0, ''), ('=', matching.FIXED, True)
                continue
            guesses[name] = match(name, path, value)
            if not guesses[name][0]:
                closed[name] = matching.without_source(path, value, request.direction.upper())
                if optional and value in ('', None) and not closed[name][0] and closed[name][1] != matching.SECRET and roles.role(path, value)[0] not in roles.ONLY:
                    closed[name] = ('=', matching.EMPTY, True)
    if request.direction.upper() == 'REQUEST':
        taken = {name: (found[0], 1, '') for name in targets if (found := decided(name, targets[name][0])) and found[0] in sources}
        offered = {n: pair for n, pair in sources.items() if owner(pair[0]) is None and not n.startswith('@')}
        together = {**taken, **guesses}
        doubt = roles.complete(together, targets, offered, {name for name, (fixed, why, certain) in closed.items() if certain and fixed == '=' or why == matching.SECRET})
        guesses = {name: together[name] for name in guesses}
        doubt = {name: why for name, why in doubt.items() if name in guesses}
        if 'id' in guesses and not guesses['id'][0] and any(len(path) > 1 for path, _ in targets.values()):
            # The number of the message itself, beside what it carries, as in JSON-RPC.
            ours = [name for name, (path, value) in offered.items() if roles.role(path, value) == ('reference', True)]
            if ours:
                guesses['id'] = (min(ours, key=lambda name: (billing_terms.concept(offered[name][0]) or ('', 99))[1]), .8, 'The number of the message itself')

    if getattr(request, 'use_meaning', True) and told_about:
        # Taken because nothing else was left, or because the names are alike. What the document says about the field can speak against it.
        for name, (chosen, confidence, _) in list(guesses.items()):
            if chosen in sources and confidence <= .86 and semantic.unsafe(as_field(name, *targets[name], 'target'), as_field(chosen, *sources[chosen], 'source')):
                guesses[name] = ('', 0, matching.NOTHING)
                doubt.pop(name, None)
    for name, (path, value) in targets.items():
        if path in business_rules:
            rows.append({'target_field':name,'source_field':'','confidence':1.0,'reason':'Explicit business conditions', 'rule': matching.in_words(business_rules[path])})
            continue
        extra, found = {}, decided(name, path)
        if found is not None:
            chosen, confidence, reason = found
        else:
            chosen, confidence, reason = guesses[name]
            told = tells
            if not told and request.direction.upper() == 'RESPONSE' and chosen in sources and matching.speaks_of_outcome(sources[chosen][0]) and sources[chosen][1] not in ('', None):
                told = (chosen, sources[chosen][1])  # An unusual word for success, such as delivered. The sample shows a reply that worked.
            if told and matching.says_outcome(path, value) and (not chosen or chosen in sources and str(sources[chosen][1]).strip().casefold() != str(value).strip().casefold()
                                                               and (chosen == told[0] or matching.speaks_of_outcome(sources[chosen][0]))):
                tells = told
                rule = matching.outcome(name, value, tells)
                business_rules.update(prepare_conditions([rule], sources, targets, request.target.format.upper()))
                conditions.append(rule)
                rows.append({'target_field': name, 'source_field': '', 'confidence': .9 if matching.certain(value, tells) else .8, 'reason': matching.OUTCOME, 'rule': matching.in_words(rule), 'check': not matching.certain(value, tells),
                             **({} if matching.certain(value, tells) else {'suggestions': [tells[0]]})})
                continue
            if not chosen:
                fixed, why, certain = closed.get(name) or matching.without_source(path, value, request.direction.upper())
                if request.direction.upper() == 'RESPONSE' and matching.says_outcome(path, value):
                    fixed, why, certain = None, matching.NO_OUTCOME, False
                if fixed == '=' and why == matching.NOT_SENT and matching.suggestions(path, value, pool_for(path)):
                    fixed, why, certain = None, '', False  # Something in the reply may be it after all.
                if fixed == '@now':
                    chosen, confidence, reason = '@now:' + conversions.pattern_of(value, path), .9 if certain else .8, why
                elif fixed == '@new':
                    chosen, confidence, reason = '@now:' + ('HHmmss' if path == ('11',) else 'epoch milliseconds'), .8, why
                elif fixed == '=':
                    reason, extra = why, {'fixed': True}
                elif why:
                    reason = why
                if not fixed:
                    extra = {'suggestions': matching.suggestions(path, value, pool_for(path))}
                if getattr(request, 'use_meaning', True) and not fixed and not chosen and why not in (matching.SECRET, matching.NO_OUTCOME):
                    meant = by_meaning(name, path, value)
                    if meant and meant.accepted:
                        chosen, confidence, reason = meant.name, min(round(meant.score, 2), semantic.MOST_SURE), meant.reason
                        extra = {'check': True, 'semantic': {'score': meant.score, 'margin': meant.margin, 'words': list(meant.words)}}
                    elif meant and meant.others:
                        extra['candidates'] = meant.others
        if isinstance(chosen, str) and chosen.startswith('=') and chosen not in sources:
            constants[path] = fixed_value(chosen[1:], value, request.target.format.upper(), name)
            rows.append({'target_field':name,'source_field':chosen,'confidence':1.0,'reason':'Fixed value'})
            continue
        if chosen and chosen.startswith('@') and chosen not in sources:
            compute(chosen)
        if chosen and chosen not in sources:
            raise ValueError(f'Mapping source {chosen} was not found.')
        if chosen:
            mapped[path] = sources[chosen][0]
            found = conversions.propose(value, sources[chosen][1], path, sources[chosen][0]) if chosen not in computed else None
            conversion = formats.get(name) or (found[0] if found else '')
            # The partner writes a date in a way nobody has seen. Ours would go out in our own way.
            unread = reason not in ('Explicit mapping', CONFIRMED_REASON) and not found and chosen not in computed and value not in ('', None) and kind_of(sources[chosen][1], sources[chosen][0]) == 'date' and kind_of(value, path) not in ('', 'date') and bool(re.search(r'\d', str(value)))
            if not conversion and chosen not in computed and (value in ('', None) or not kind_of(value, path) or unread):
                conversion = (learned_formats or {}).get(name, '')  # The partner's sample does not say, but a live template with the same output does.
            if conversions.misplaced(conversion, name, chosen):
                conversion = ''  # Kept from a time when the number of a meter that starts with 0 was taken for a phone number.
            if unread and not conversion:
                extra['check'], reason, confidence = True, matching.UNREAD, min(confidence, .8)
            conversion = conversions.for_source(conversion, sources[chosen][1])
            if conversion and conversion != conversions.AS_IS and chosen not in computed:
                converted[path] = conversion
                extra.update(format=conversion, format_label=conversions.label(conversion, sources[chosen][1]), **({'check': True} if found and not found[1] and not formats.get(name) else {}))
        elif not extra.get('fixed'):
            warnings.append(f'{name}: no source mapping; sample value retained. Review before use.')
        # What a person should look at: nothing found, or found on weak evidence. Everything else needs no click.
        if name in doubt and chosen:
            confidence, reason = min(confidence, .8), doubt[name]
        check = extra.pop('check', False) or (not chosen and not extra.get('fixed') and reason not in ('Explicit mapping', CONFIRMED_REASON)) or chosen and confidence < .85
        rows.append({'target_field': name, 'source_field': chosen or '', 'confidence': confidence, 'reason': reason, **extra, 'check': bool(check)})
    rules = request.validations + parse_instructions(request.message, sources)
    active = []
    def source_expression(path):
        if path and path[0] in computed:
            kind, parts = computed[path[0]]
            if kind == 'now':
                return conversions.write_now(path[0][5:])
            if kind == 'text':
                return ' + '.join(('(' + source_expression(sources[piece[1:-1]][0]) + present('') + ')!') if piece[0] == '{' else literal(piece)
                                  for piece in re.findall(r'\{(?:[^{}]|\{[^{}]*\})+\}|[^{}]+', path[0][6:]))
            a,b = [source_expression(part) for part in parts]
            if kind == 'fullname':
                return f'((({a})?has_content)?then({a}?string, "") + " " + (({b})?has_content)?then({b}?string, ""))?trim'
            return f'({a}?number * {b}?number)'
        for plan in reversed(active):
            prefix = plan['prototype']
            if path[:len(prefix)] == prefix:
                access = xml_accessor if request.source.format.upper() == 'XML' else accessor
                return plan['variable'] + ''.join(access(part) for part in path[len(prefix):])
        return expression(path, request.source.format, request.direction)
    paths = {name:pair[0] for name,pair in sources.items()}
    for rule in request.filters:
        validate_filter(rule)
        if rule['field'] not in paths or owner(paths[rule['field']]) is None:
            raise ValueError('Filter field must be an exact scalar collection source field: '+rule['field'])
        if owner(paths[rule['field']]) not in [plan['source'] for plan in loops.values()]:
            raise ValueError('Filter collection is not mapped to a target list.')
    def blocks(selected, conditions=None):
        return validation_blocks(selected, paths, request.source.format, conditions, request.direction, source_expression)
    # Validate all rules now, but execute collection rules inside their corresponding loop.
    blocks(rules)
    guards = blocks([r for r in rules if owner(paths[r['field']]) is None])
    def start_loop(plan):
        iterable = source_expression(plan['source'])
        active.append(plan)
        predicates=[]
        for rule in request.filters:
            if owner(paths[rule['field']]) != plan['source']:continue
            expr=source_expression(paths[rule['field']])
            operator=rule.get('operator','in')
            valid=f'({expr})?has_content'
            if operator=='in':
                values='['+','.join(literal(value) for value in rule['values'])+']'
                contains=f'{values}?seq_contains({expr}?string)'
            else:
                from decimal import Decimal
                number=format(Decimal(str(rule['values'][0])),'f')
                compare={'gt':'gt','gte':'gte','lt':'lt','lte':'lte','eq':'==','ne':'!='}[operator]
                valid+=f' && {expr}?string?matches("[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?")'
                contains=f'({expr}?number {compare} {number})'
            predicates.append(f'({valid} && '+('!' if rule['mode']=='exclude' else '')+contains+')')
        if predicates:
            iterable=f'(({iterable})![])?filter({plan["variable"]} -> '+ ' && '.join(predicates)+')'
        inner_guards = blocks([r for r in rules if owner(paths[r['field']]) == plan['source']])
        return f'<#list ({iterable})![] as {plan["variable"]}>\n' + inner_guards

    def conditional(path, encode, constant, sample):
        """Render a scalar with inline IF/ELSEIF/default, preserving JSON/XML syntax."""
        if path in business_rules:
            def branch_constant(value):
                if request.target.format.upper()=='JSON':
                    return constant(value)
                return constant('' if value is None else str(value).lower() if isinstance(value,bool) else value)
            def branch_field(field, conversion):
                origin = paths[field]
                return conversions.place(source_expression(origin), encode.kind, conversion or '', False, present('', origin), origin[0] in computed)
            return render_conditions(business_rules[path],source_expression,branch_constant,literal,request.source.format.upper(),paths,branch_field)
        rules_here = [r for r in rules if r.get('on_failure', 'stop') == 'fallback' and sources[r['field']][0] == mapped[path]]
        # Asked for when it is missing, a value needs no other protection against that.
        original = encode(source_expression(mapped[path]), path, not rules_here)
        conditions = []
        blocks(rules, conditions)
        for rule, invalid in reversed(conditions):
            if rule.get('on_failure', 'stop') != 'fallback' or sources[rule['field']][0] != mapped[path]:
                continue
            fallback = rule.get('fallback_value', '')
            if request.target.format.upper() == 'JSON':
                if isinstance(sample, bool):
                    if fallback == '':
                        fallback = None
                    elif str(fallback).lower() not in ('true', 'false'):
                        raise ValueError('Boolean target fallback must be true, false, or blank (null).')
                    else:
                        fallback = str(fallback).lower() == 'true'
                elif isinstance(sample, (int, float)):
                    fallback = None if fallback == '' else float(fallback)
                    if fallback is not None and not math.isfinite(fallback):
                        raise ValueError('Numeric fallback must be finite.')
                    if fallback is not None and fallback.is_integer():
                        fallback = int(fallback)
            branches = ''
            alternatives = rule.get('fallback_fields', [])
            if not isinstance(alternatives, list):
                raise ValueError('Fallback fields must be an ordered list of source paths.')
            for field in alternatives:
                if field not in sources:
                    raise ValueError(f'Fallback field {field!r} is not present in the source sample.')
                expr = source_expression(sources[field][0])
                valid = f'({expr})?has_content'
                if request.source.format.upper() == 'XML' and sources[field][0][0] not in computed and sources[field][0][0] not in ('addProps','header','headers'):
                    valid += f' && ({expr})?size == 1'
                valid += f' && ({expr}?string?trim)?has_content'
                # Apply the selected validation to alternatives too (including length and ranges).
                alternative_conditions = []
                blocks([{**rule, 'field': field}], alternative_conditions)
                valid += f' && !({alternative_conditions[0][1]})'
                if request.target.format.upper() == 'JSON' and isinstance(sample, bool):
                    valid += f' && ["true", "false"]?seq_contains({expr}?string)'
                elif request.target.format.upper() == 'JSON' and isinstance(sample, (int, float)):
                    valid += f' && {expr}?string?matches("[+-]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?")'
                branches += ('<#if ' if not branches else '<#elseif ') + valid + '>' + encode(expr, path, False)
            tail = constant(fallback)
            if branches:
                tail = branches + '<#else>' + tail + '</#if>'
            valid_original = '!(' + invalid + ')'
            if rule['type'] == 'required':
                expr = source_expression(mapped[path])
                valid_original = f'({expr})?has_content'
                if request.source.format.upper() == 'XML' and mapped[path][0] not in computed and mapped[path][0] not in ('addProps','header','headers'):
                    valid_original += f' && ({expr})?size == 1'
                valid_original += f' && ({expr}?string?trim)?has_content'
            original = '<#if ' + valid_original + '>' + original + '<#else>' + tail + '</#if>'
        return original

    source_xml = request.source.format.upper() == 'XML'

    def present(expr, path=()):
        """What makes a missing XML element count as missing: without it, it is an empty list of elements."""
        return '[0]' if source_xml and not (path and path[0] in computed) and not (path and path[0] in ('addProps', 'header', 'headers')) else ''

    def key_field(path):
        """The fields that a payment cannot do without. A request that misses one should stop here, not reach the partner."""
        return request.direction.upper() == 'REQUEST' and (billing_terms.concept(path) or ('',))[0] in ('phone', 'account', 'amount', 'our reference')

    def placed(kind):
        """How a value is written into the output: text and number for JSON, xml, or iso."""
        def write(expr, path, protect=True):
            origin = mapped.get(path) or ()
            work = bool(origin and origin[0] in computed)
            if work and computed[origin[0]][0] == 'text':
                return spelled(origin[0], 'text' if kind in ('number', 'boolean') else kind)
            return conversions.place(expr, kind, converted.get(path, ''), not protect or not work and (key_field(path) or key_field(origin)), present(expr, origin), work)
        write.kind = kind
        return write

    def spelled(chosen, kind):
        """A text with fields in it: "Bill ${...}", one piece after the other."""
        said = ''
        for piece in re.findall(r'\{[^{}]+\}|[^{}]+', chosen[6:]):
            if piece[0] == '{':
                field = sources[piece[1:-1]][0]
                said += conversions.place(source_expression(field), kind, missing_as=present('', field)).strip('"' if kind == 'text' else '')
            else:
                written = conversions.fixed(piece, kind)
                said += written[1:-1] if kind == 'text' and written[:1] == '"' else written
        return f'"{said}"' if kind == 'text' else said

    def plain(text):
        """Fixed text as it is, unless FreeMarker would read something into it."""
        return '${' + literal(text) + '}' if conversions.READ_BY_FREEMARKER.search(text) else text

    def render_json(value, path=(), depth=0):
        inner, outer = '  ' * (depth + 1), '  ' * depth
        if isinstance(value, dict):
            if not value:
                return '{}'
            return '{\n' + ',\n'.join(inner + plain(json.dumps(k, ensure_ascii=False)) + ': ' + render_json(v, path + (k,), depth + 1) for k, v in value.items()) + '\n' + outer + '}'
        if isinstance(value, list):
            if path + (0,) in loops:
                begin = start_loop(loops[path+(0,)])
                content = render_json(value[0], path+(0,), depth + 1)
                active.pop()
                return '[' + begin + inner + content + '<#sep>,</#sep></#list>\n' + outer + ']'
            return '[' + ', '.join(render_json(v, path + (i,), depth) for i, v in enumerate(value)) + ']'
        if path not in mapped and path not in business_rules:
            return plain(json.dumps(constants.get(path, value), ensure_ascii=False))
        kind = 'boolean' if isinstance(value, bool) else 'number' if isinstance(value, (int, float)) else 'text'
        return conditional(path, placed(kind), lambda v: plain(json.dumps(v, ensure_ascii=False)), value)

    if request.target.format.upper() == 'XML':
        root = xml_root(request.target.payload)
        marker = 'WORKBENCH'
        while marker in request.target.payload:
            marker += '_X'
        placeholders = {}
        constant = lambda value: '' if value == '' else conversions.fixed(value, 'xml')
        def token_for(path, value):
            token = f'{marker}_VALUE_{len(placeholders)}'
            placeholders[token] = conditional(path, placed('xml'), constant, value) if path in mapped or path in business_rules else constant(constants.get(path, value))
            return token

        def visit(node, path):
            plan = loops.get(path)
            if plan:
                token = f'{marker}_LOOP_{len(placeholders)}'
                placeholders[token+'_START'] = start_loop(plan)
                placeholders[token+'_END'] = '</#list>'
                node.addprevious(etree.Comment(token+'_START'))
                node.addnext(etree.Comment(token+'_END'))
            if len(node):
                counts, seen = Counter(child.tag for child in node), Counter()
                for child in list(node):
                    if not isinstance(child.tag, str):
                        continue
                    child_path = path + (child.tag,)
                    if counts[child.tag] > 1:
                        child_path += (seen[child.tag],)
                        if seen[child.tag] > 0 and path+(child.tag,0) in loops:
                            node.remove(child)
                            continue
                    seen[child.tag] += 1
                    visit(child, child_path)
            else:
                node.text = token_for(path, node.text or '')
            for name, value in attributes(node).items():
                if path + (name,) in mapped or path + (name,) in business_rules or path + (name,) in constants:
                    node.set(name[1:], token_for(path + (name,), value))
            if plan:
                active.pop()
        visit(root, (root.tag,))
        template = etree.tostring(root, encoding='unicode', pretty_print=True)
        # An attribute that nothing fills stays as it is, and may not hold an expression of its own.
        if '${' in template or '#{' in template:
            raise ValueError('Template expressions are not allowed in XML sample attributes.')
        # Single-pass replacement avoids VALUE_1 corrupting VALUE_10 into "...0".
        template = re.sub(rf'<!--({marker}_LOOP_\d+_(?:START|END))-->|({marker}_VALUE_\d+)',
                          lambda m: placeholders[m[1] or m[2]], template)
    elif request.target.format.upper() == 'ISO':
        constant = lambda value: plain(str(value))
        template = '\n'.join(str(key) + '=' + (conditional((key,), placed('iso'), constant, value) if (key,) in mapped or (key,) in business_rules else constant(constants.get((key,), value))) for key, value in target.items())
        warnings.append('ISO output is a field-number=value demo representation, not packed ISO 8583 wire bytes.')
    else:
        template = render_json(target)
    preamble = PREAMBLE
    if any(conversions.needs_locale(c) for c in converted.values()):
        preamble = '<#setting locale="en_US">\n' + preamble
    if source_xml:
        preamble = preamble.replace('JsonUtils.getJsonAsMap(input)', "xml['child::node()']")
        if request.direction.upper() == 'REQUEST':
            # The document itself has no place for headers and properties, so the request is wrapped.
            preamble += setup(True)
    return {'template': conversions.in_world_time(preamble + (guards + '\n' if guards else '') + template), 'mappings': rows,
            'validations': rules, 'conditions': conditions, 'filters': request.filters, 'formats': {row['target_field']: row['format'] for row in rows if row.get('format')}, 'source_fields': [n for n,pair in sources.items() if not any(isinstance(p,int) and p>0 for p in pair[0])], 'target_fields': list(targets),
            'source_format': request.source.format, 'target_format': request.target.format,
            'direction': request.direction, 'warnings': warnings,
            'collections': [{'target':path_name(path), 'source':path_name(plan['source']), 'variable':plan['variable']} for path,plan in loops.items()],
            'confidence': round(sum(x['confidence'] for x in rows) / len(rows), 2),
            'runtime_input': source}
