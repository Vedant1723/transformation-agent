"""Find partner operations, sample payloads and field rules in a document.

Deterministic reading, not AI interpretation: everything returned was written in
the document, and every repair or guess is reported so a person can check it.
"""
import copy
import json
import re
from urllib.parse import parse_qsl

from lxml import etree

from app.core.observability import traced
from app.transformations import document_standard, document_address, document_braces, document_codes, document_country, document_curl, document_iso, document_kind, document_links, document_names, document_parameters, document_partner, document_prose, document_shared, document_specs as specs
from app.transformations.document_payloads import (STATUS_NAMES, balanced, canonical, find_payloads, looks_failed, looks_like_response,  # noqa: F401 - the module's public names
                                                   new_operation, ocr_repair, parse_json)
from app.transformations.document_reader import read
from app.transformations.field_reader import reader
from app.transformations.document_sections import Sections, columns, is_generic, key, place_query, read_fields, render, route, title  # noqa: F401
from app.transformations.document_text import read_text
from app.transformations.workbench import leaves, normalize, path_name

MAX_BLOCKS = 100_000  # Lines, headings and tables of one document, about 2,500 pages.
MAX_OPERATIONS = 400  # Read from one upload; the page shows fewer, the ones that fit first.


# ---------------------------------------------------------------- which text matters

CAPTION = re.compile(r'(?i)^\s*(?:figure|fig\.|diagram|image|screenshot|picture|illustration)\s*\d*\s*[:.-]')
EMAIL = re.compile(r'(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}\.[\w.-]+')
GENERAL = re.compile(r'(?i)\b(?:auth\w*|bearer|basic|oauth\w*|api[- ]?key|token|signature|hmac|encrypt\w*|aes|rsa|tls|certificate|'
                     r'base url|host ?name|endpoint|environment|sandbox|uat|production|result codes?|response codes?|status codes?|error codes?|timeout|retry)\b')
CODE_TABLE = re.compile(r'(?i)^(?:[\w ]*\b(?:code|status|result|error|response)\b[\w ]*) \| [\w ]*\b(?:desc\w*|meaning|message|text|reason|explanation)\b')


def useful(block):
    """An API section without captions and contact lines: what classification and evidence read."""
    for line in str(block).splitlines():
        if not CAPTION.match(line) and not (EMAIL.search(line) and not GENERAL.search(line)):
            yield line


def relevant(block):
    """From outside the API sections, only what applies to every call: security, addresses and result codes.

    Revision history, contents, contacts, glossaries, disclaimers and sign-offs are left out.
    """
    lines = str(block).splitlines()
    if len(lines) > 1 and ' | ' in lines[0]:
        return lines if CODE_TABLE.search(lines[0]) else document_codes.code_list(lines)
    return [line for line in lines if GENERAL.search(line) and not EMAIL.search(line) and not CAPTION.match(line)
            and not re.search(r'\.{4,}\s*\d+\s*$', line)]



# ---------------------------------------------------------------- fields

def sample_from_fields(fields):
    """Build a target example when the document only has a field table."""
    result = {}
    lists = {item['name'] for item in fields if item.get('type') == 'array'}
    for item in fields:
        parts = item['name'].split('.')
        if parts[0].startswith('@'):
            continue
        node = result
        for place, part in enumerate(parts[:-1]):
            if part == '0':
                continue
            following = parts[place + 1]
            held = node.get(part)
            many = following == '0' or '.'.join(parts[:place + 1]) in lists
            if many and not (isinstance(held, list) and held and isinstance(held[0], dict)):
                node[part] = held = [{}]
            elif not many and not isinstance(held, dict) and not (isinstance(held, list) and held and isinstance(held[0], dict)):
                node[part] = held = {}  # A field with fields below it is an object, whatever was written for it before.
            node = held[0] if isinstance(held, list) else held
        example = item.get('example', '')
        if item.get('type') in ('array', 'object'):
            if parts[-1] in node or parts[-1] == '0':
                continue
            written = None
            if example[:1] in '[{':
                try:
                    written, _ = parse_json(example)
                except (ValueError, RecursionError):
                    written = None
            node[parts[-1]] = written if isinstance(written, (list, dict)) and written else [] if item['type'] == 'array' else {}
            continue
        if item.get('type') == 'number':
            example = float(example) if re.fullmatch(r'-?\d+\.\d+', example) else int(example) if re.fullmatch(r'-?[1-9]\d{0,14}|0', example) else 0
        elif item.get('type') == 'boolean':
            example = example.lower() == 'true'
        if isinstance(node.get(parts[-1]), (dict, list)) and node[parts[-1]]:
            continue
        node[parts[-1]] = example
    return result


def attach(fields, payload, fmt):
    """Give each documented field its path in the sample; drop nothing silently."""
    try:
        paths = [path_name(path) for path, _ in leaves(normalize(payload, fmt)) if not any(isinstance(p, int) and p > 0 for p in path)]
    except (ValueError, TypeError, etree.XMLSyntaxError):
        return fields, []
    clean = {path: [canonical(p) for p in re.sub(r'\{[^}]*\}', '', path).split('.') if not p.isdigit()] or [path] for path in paths}
    missing, ending, taken = [], {}, set()
    for path, parts in clean.items():
        ending.setdefault(parts[-1], []).append(path)
    # A row for an object, such as "Subscriber", has the rows of its fields below it: then "account" is the one of the subscriber.
    objects, around = {part for parts in clean.values() for part in parts[:-1]}, ''
    parent = lambda path, wanted: clean[path][-len(wanted) - 1] if len(clean[path]) > len(wanted) else ''
    for item in fields:
        wanted = [canonical(p) for p in item['name'].split('.') if not p.isdigit()] or [item['name']]
        matches = [path for path in ending.get(wanted[-1], ()) if clean[path][-len(wanted):] == wanted]
        if not matches and wanted[-1] in objects:
            around = wanted[-1]
        inside = [path for path in matches if path not in taken and parent(path, wanted) == around] if around and len(matches) > 1 else []
        if len(inside) == 1:
            matches = inside
        elif len(matches) > 1:
            # "status" beside data.status: the one with exactly this name, and for the next row of that name the one that is left.
            free = [path for path in matches if path not in taken]
            exact = [path for path in free if clean[path] == wanted]
            matches = exact if len(exact) == 1 else free if len(free) == 1 else matches
        if len(matches) == 1:
            item['path'] = matches[0]
            taken.add(matches[0])
            around = parent(matches[0], wanted)
        elif not matches and item.get('type') not in ('array', 'object') and item.get('required'):
            missing.append(item['name'])
    return fields, missing


# ---------------------------------------------------------------- operations

BASES = re.compile(r'(?i)^(?:https?://[^/]+|\{\{?[^}]*\}?\}|<[^>]*>|\[[^\]]*\]|\$\{?\w+\}?)')


def carried_by(url):
    """The fields that an address carries: {id}, :id or <id> in its path, and what stands behind the question mark."""
    path, _, query = BASES.sub('', url or '').partition('?')
    found = {next(filter(None, names)): '' for names in re.findall(r'\{\{?\s*([\w.-]+)\s*\}?\}|<([\w-]+)>|(?<=/):([A-Za-z_]\w*)|\[([A-Za-z_][\w-]*)\]', path)}
    for name, value in parse_qsl(query.replace('&amp;', '&'), keep_blank_values=True):
        if re.fullmatch(r'[\w.\[\]-]{1,80}', name):
            found[name] = '' if re.search(r'[{}<>\[\]]', value) else value
    return found


def called(item):
    """A name for an API that the document gives none: from its XML message or its address."""
    for side in ('request', 'response'):
        if item.get(side) and item[side]['format'] == 'XML':
            return specs.message_name(item[side]['payload'])[:90] or specs.name_from_address(item['url']) or None
    return specs.name_from_address(item['url']) or None


LONGEST_LIST = 10


def shortened(node):
    """A sample with the first items of its lists. The others have the same fields, and an export can hold thousands of them."""
    if isinstance(node, dict):
        return {key: shortened(value) for key, value in node.items()}
    return [shortened(value) for value in node[:LONGEST_LIST]] if isinstance(node, list) else node


_EXAMPLE_OF = re.compile(r'(?i)(?:an? |the |here is |this is )?(?:full |complete |sample |typical )?(?:example|sample|exemple|exemplo)s?\b|what (?:we|you) (?:expect|send|get)\b')


def plain_name(name):
    """Whether a name says by itself what it is, as phoneNumber does and mem does not."""
    part, chance = reader().read((name,), '', '', '', 'request')[0]
    return chance >= .6 and part != 'something else'


def finish(operations, blocks=()):
    """Joins samples and field tables, and drops what is no API. blocks: the document, when some samples were read from pictures."""
    kinds = document_kind.Kinds(operations, blocks)
    refused = []  # What only shows an error: the one of an API that has a section of its own, or the one of them all.
    ready, pictured = [], [item[side] for item in operations for side in ('request', 'response', 'errorResponse') if (item[side] or {}).get('picture')]
    names = None
    if pictured:
        scanned = document_names.words_of(blocks, True)
        names = document_names.Names(document_names.words_of(blocks), [key for record in pictured for key in document_names._keys(record)] + scanned, bool(scanned))
    for before, item in zip(operations, operations[1:]):
        # "Paying for water" explains a call, and "Example of what we expect:" below it shows the same one.
        if before['url'] and item['url'] in ('', before['url']) and (item['request'] or item['response']) and not any(before[side] for side in ('request', 'response', 'errorResponse')) and _EXAMPLE_OF.match(item['name']):
            item['name'], item['text'] = before['name'], before['text'] + item['text']
            item['method'], item['url'] = item['method'] or before['method'], before['url']
    for item in operations:
        unnamed = item.pop('unnamed', False)
        opened = item.pop('open_tables', [])
        if names and names.scanned and '{' in item['url']:
            item['url'] = document_names.confirm_address(item['url'], names)
        # "Error format" on its own, between two APIs, is no API.
        shared = item.get('part') and not item['url'] and not (item['request'] and item['response'])
        for extra in ('base', 'level', 'number', 'part_of', 'rank', 'given', 'listed', 'part', 'took'):
            item.pop(extra, None)
        tables = item.pop('tables')
        known = {side: {canonical(path_name(path).split('.')[-1]) for path, _ in safe_leaves(item[side])} for side in ('request', 'response')}
        fits = lambda fields, side: sum(canonical(f['name'].split('.')[-1]) in known[side] for f in fields)
        carried = {canonical(name) for name in carried_by(item['url']) or {}} if item['method'] == 'GET' else set()
        for fields in opened:
            # A table without a label belongs to the side whose sample has its fields, else to the first side that has none.
            ask, answer = fits(fields, 'request'), fits(fields, 'response')
            # A GET sends no more than its address. When the table does not say what is mandatory either, it is about the answer.
            read = item['method'] == 'GET' and not any('required' in f or canonical(f['name']) in carried for f in fields)
            tables['request' if ask > answer or ask == answer and not tables['request'] and not read else 'response'] += fields
        for side, other in (('request', 'response'), ('response', 'request')):
            if tables[side] and not tables[other] and known[other] and not fits(tables[side], side) and fits(tables[side], other) * 2 > len(tables[side]):
                tables[side], tables[other] = [], tables[side]
            elif tables[side] and not tables[other] and known[other] and all('.' in f['name'] for f in tables[side]):
                # Whole paths leave no doubt, wherever the table is printed: PmtStsReq/GrpHdr/MsgId is in the request.
                whole = {one: ['.' + '.'.join(canonical(str(part)) for part in path if not isinstance(part, int)) for path, _ in safe_leaves(item[one])] for one in (side, other)}
                placed = lambda one: sum(any(path.endswith('.' + '.'.join(map(canonical, f['name'].split('.')))) for path in whole[one]) for f in tables[side])
                if not placed(side) and placed(other) * 2 > len(tables[side]):
                    tables[side], tables[other] = [], tables[side]
        for side in ('request', 'response', 'errorResponse'):
            if item[side] and item[side]['format'] == 'JSON':
                message = kinds.numbered(item, item[side]['payload'])
                item[side].update({'format': 'ISO', 'payload': message} if message else {'payload': shortened(item[side]['payload'])})
        document_parameters.belong(item, tables, known)
        choices = {side: kinds.of(item, side) for side in ('request', 'response') if item[side] is None and tables[side]}
        failed = item['errorResponse']
        if failed:
            failed.pop('dotted', None)
            failed.pop('sure', None)
        if failed and failed.get('picture'):
            failed['payload'], *_ = document_names.confirm(failed, [f['name'] for f in tables['response']], names)
        for side in ('request', 'response'):
            fields = tables[side]
            record = item[side]
            if record and record.get('picture'):
                notes = next((p for p in item['pictures'] if p['side'] == side and p['read']), {})
                record['payload'], notes['corrected'], notes['unconfirmed'] = document_names.confirm(record, [f['name'] for f in fields], names)
            if item[side] is None and fields:
                payload = sample_from_fields(fields)
                if payload:
                    item[side], note = built(payload, item, side, *choices[side], kinds)
                    item['warnings'].append(f'No {side} sample was found, so one was built from its field table{note}. Check the structure.')
            if item[side] is None:
                continue
            item[side].pop('sure', None)
            if fields and not item[side].get('built'):
                added = document_kind.complete(item[side], sample_from_fields(fields))
                if added:
                    item['warnings'].append(f'The {side} sample leaves fields out. Added from its field table: {", ".join(added[:12])}.')
            item[side].pop('dotted', None)
            said = {canonical(f['name'].split('.')[-1]) for f in fields}
            fields = fields + document_prose.fields(item.get('text') or [], [path_name(path).split('.')[-1] for path, _ in safe_leaves(item[side]) if canonical(path_name(path).split('.')[-1]) not in said], plain_name)
            if side == 'request':
                fields = document_prose.with_need(fields, item.get('text') or [], list(dict.fromkeys(path_name(path).split('.')[-1] for path, value in safe_leaves(item[side]) if not isinstance(value, (dict, list)))))
            fields, missing = attach(fields, item[side]['payload'], item[side]['format'])
            item[side]['fields'] = fields
            if missing:
                item['warnings'].append(f'Mandatory in the {side} table but not in its sample: {", ".join(missing[:8])}.')
        if item['request'] is None:
            carried = carried_by(item['url']) or (document_curl.written_id(item['url']) if item.get('called') and item['method'] == 'GET' else {})
            if carried and (item['response'] or item['errorResponse'] or item['method'] == 'GET'):
                item['request'] = {'format': 'JSON', 'payload': carried, 'page': item['page'], 'fields': []}
                item['warnings'].append(specs.URL_FIELDS)
        item.pop('unread', None)
        for seen in item['pictures']:
            page = f'Page {seen["page"]}: t' if seen['page'] else 'T'
            side = {'errorResponse': 'failure'}.get(seen['side'], seen['side'])
            if not seen['read']:
                if item.get(seen['side']) is None or item[seen['side']].get('built'):
                    from app.transformations import ocr
                    why = 'could not be read' if ocr.available() else 'cannot be read on this server, which has no OCR'
                    item['warnings'].append(f'{page}he {side} sample is a picture that {why}. Paste it into the document as text.')
                continue
            fixed = ', '.join(f'{a} → {b}' for a, b in seen['corrected'])
            item['warnings'].append(f'{page}he {side} sample was read from a picture.' + (f' Field names corrected from the rest of the document: {fixed}.' if fixed else '')
                                    + (f' Nothing else in the document confirms these names, so check them: {", ".join(seen["unconfirmed"][:8])}.' if seen['unconfirmed'] else '')
                                    + ' Check its values.')
        if item['response'] is None and item['errorResponse'] and not item['request']:
            item['response'], item['errorResponse'] = item['errorResponse'], None
            refused.append((item, shared))
        if (item['request'] or item['response']) and not shared:
            if unnamed:
                item['name'] = called(item) or item['name']
            ready.append(item)
    return with_refusals(ready, refused)


_FOR_ALL = re.compile(r'(?i)\b(?:every|all|any|each)\b[^.]{0,60}\b(?:errors?|failures?)\b|\b(?:errors?|failures?)\b[^.]{0,60}\b(?:the same|common|every|all)\b')


def with_refusals(ready, refused):
    """Gives the samples of an error to the APIs that they are about, and takes them out of the list of APIs."""
    for item, unplaced in refused:
        where = lambda one: (one['method'], route(one['url']))
        own = next((one for one in ready if one is not item and item['url'] and where(one) == where(item) and one['response']), None)
        for_all = bool(_FOR_ALL.search(' '.join(str(line) for line in item.get('text') or [])))
        if own is None and not (unplaced and for_all):
            continue
        ready = [one for one in ready if one is not item]
        for one in ready if for_all else [own]:
            if one['errorResponse'] is None and one['response'] and (one is not own or not for_all):
                one['errorResponse'] = copy.deepcopy(item['response'])
    return ready


def built(payload, item, side, kind, certain, kinds):
    """(a sample from a field table in the type that the partner uses, what to say about it)"""
    if document_iso.is_message(payload):
        return {'format': 'ISO', 'payload': {k: str(v) for k, v in payload.items()}, 'page': item['page'], 'built': True}, ''
    if kind == 'XML':
        try:
            text, named = document_kind.xml_of(payload, side, kinds.soap(item))
            return {'format': 'XML', 'payload': text, 'page': item['page'], 'built': True}, ' as XML' + ('' if named else f'. The table does not name the element around these fields, so it is called <{side}>')
        except (etree.XMLSyntaxError, ValueError):
            pass  # Its names cannot be tags.
    return {'format': 'JSON', 'payload': payload, 'page': item['page'], 'built': True}, '' if certain else ' as JSON, because the document does not say which type it is'


def safe_leaves(record):
    if not record:
        return []
    try:
        return [(path, value) for path, value in leaves(normalize(record['payload'], record['format'])) if path]
    except (ValueError, TypeError, RecursionError, etree.XMLSyntaxError):
        return []


MOST_TEXT = 2_000_000  # Characters of a contract file that its quotes are taken from.


def quote_schema_fields(operations, raw):
    """A contract's fields come from schemas, not table rows: their quote is the property's own definition."""
    raw, defined, needed = raw[:MOST_TEXT], {}, {}

    def plain(text):
        return re.sub(r'\s+', ' ', text).strip()[:200]
    # Once through the file for all names. In YAML, what belongs to a name is looked at without passing it, since it has names of its own.
    for found in re.finditer(r'"([^"\\\n]{1,80})"\s*:\s*\{[^{}]{0,400}\}', raw):
        defined.setdefault(found[1], (found.start(), found.end()))
    for found in re.finditer(r'(?m)^([ \t]*)([\w$.-]{1,80}):[ \t]*\n(?=((?:\1[ \t]+\S.*\n?){1,8}))', raw):
        defined.setdefault(found[2], (found.start(), found.end() + len(found[3])))
    for found in re.finditer(r'"required"\s*:\s*\[([^\]]{0,2000})\]', raw):
        for name in re.findall(r'"([^"\\\n]{1,80})"', found[1]):
            needed.setdefault(name, (found.start(), found.end()))
    for found in re.finditer(r'(?m)^[ \t]*required:[ \t]*\n((?:[ \t]*-[ \t]*\S+[ \t]*(?:\n|$)){1,60})', raw):
        for name in re.finditer(r'-[ \t]*(\S+)', found[1]):
            needed.setdefault(name[1].strip('"\''), (found.start(), found.start(1) + name.end()))
    quoted = lambda places, name: plain(raw[places[name][0]:places[name][1]]) if name in places else None
    for item in operations:
        for side in ('request', 'response'):
            for row in (item.get(side) or {}).get('fields') or []:
                if not row.get('evidence'):
                    leaf = row['name'].split('.')[-1]
                    if leaf and leaf != '0':
                        row['evidence'], row['required_evidence'] = quoted(defined, leaf), quoted(needed, leaf)


_FILE = re.compile(r'(?i)\b(?:settlement|reconciliation|recon|batch|clearing|daily|nightly|end[- ]of[- ]day|eod|export|report|statement|detail|header|trailer)\w* (?:files?|records?|layouts?)\b|\bfile (?:layout|format|structure|name)\b|\bs?ftp\b|\.(?:csv|txt|dat)\b')


def _is_file(item):
    """The layout of a file that is exchanged at night is a table of fields as well, and no API."""
    samples = [item[side] for side in ('request', 'response') if item[side]]
    return not item['url'] and not item['method'] and len(samples) < 2 and all(one.get('built') for one in samples) and bool(_FILE.search(' '.join(str(line) for line in item.get('text') or [])[:4000]))


def without_fragments(operations):
    """Where nearly every API has its address, half a message without one is an example or a list of values, unless its text says what it does."""
    from app.transformations.document_plan import understand
    from app.transformations.purpose import OTHER
    operations = [item for item in operations if not _is_file(item)]
    if len(operations) < 3 or sum(bool(item['url']) for item in operations) < .6 * len(operations):
        return operations
    return [item for item in operations if item['url'] or item['request'] and item['response'] or understand(item)['purpose'] not in (None, OTHER)]


def unique(operations):
    """Every API gets a name of its own: the page and the plan find it by its name."""
    seen = {}
    for item in operations:
        name = item['name'].strip() or 'Operation'
        count = seen[name] = seen.get(name, 0) + 1
        while count > 1 and f'{name} ({count})' in seen:
            count += 1
        if count > 1:
            name = f'{name} ({count})'
            seen[name] = 1
        item['name'] = name
    return operations


# ---------------------------------------------------------------- one file

# Above most APIs such a word only says how to call them. Right above an address it is the name of the API that gives the token.
_LOGIN_HEADING = re.compile(r'(?i)\W*(?:\d{1,2}(?:\.\d{1,2})*[.)]?\s+)?(?P<name>(?:authori[sz]ation|authentication|login|log ?in|sign ?in|(?:get |generate |access |bearer |auth\w* )?tokens?(?: (?:generation|request|api))?|authenti\w+(?: api)?))\W*')


def named_after_heading(operations, blocks):
    """“2. AUTHORIZATION” right above “POST: {baseurl}/api/login” is a better name than the address."""
    for item in operations:
        found = re.fullmatch(r'(?:GET|POST|PUT) (/\S+)', item['name'])
        at = next((i for i, block in enumerate(blocks) if found and found[1] in (block.text or '')), None)
        above = [block.text for block in blocks[max(0, at - 2):at] if block.text] if at is not None else []
        said = next((m for text in reversed(above) if (m := _LOGIN_HEADING.fullmatch(text.split('\n')[-1]))), None)
        if said and not any(other['name'].lower() == said['name'].lower() for other in operations):
            item['name'] = said['name'][:1].upper() + (said['name'][1:].lower() if said['name'].isupper() else said['name'][1:])


def as_text(name, blocks, sheet=False):
    """The APIs in a document that people read, and the text that the plan may quote."""
    longer, running = len(blocks) > MAX_BLOCKS, list(getattr(blocks, 'running', ()))
    blocks = blocks[:MAX_BLOCKS]
    for block in blocks:
        # Whole addresses, before anything looks for one.
        block.text = document_links.plain(document_links.closed(block.text))
        block.rows = [[document_links.plain(document_links.closed(cell)) if cell else cell for cell in row] for row in block.rows]
    blocks = document_links.over_pages(document_braces.mended(blocks))
    standard = document_standard.read(blocks) if document_standard.fits(blocks) else None
    if standard and standard['operations']:
        operations, heading, preamble = standard['operations'], '', []
        problems = [f"“{name}” is in the list of APIs, but nothing else is written about it." for name in standard['missing']]
    else:
        standard, (operations, problems, heading, preamble) = None, Sections(blocks).read()
    from app.transformations import document_facts  # It needs the plan, which needs this module.
    said_where = document_facts.passages(blocks)
    if longer:
        problems.append('This document is very long, so only its beginning was read. Upload the pages that describe the APIs.')
    sections = list(operations)
    operations = finish(operations, blocks)
    if sheet:
        heading = ''  # The first sheet names an operation, not the partner.
    elif any(item['name'] == heading for item in operations):
        heading = ''  # No document title: the first heading is already an API.
    operations = without_fragments(operations)
    named_after_heading(operations, blocks)
    # Only what the plan needs: each API's own section, and from the rest only what applies to every call.
    kept = {id(item) for item in operations}
    others = [section for section in sections if id(section) not in kept]
    # Codes may also be written one below the other, 00 - Success, so that a section is looked at as a whole.
    def said(blocks):
        found = [line for block in blocks for line in relevant(block)]
        return found + [line for line in document_codes.code_list([line for block in blocks for line in str(block).splitlines()]) if line not in found]
    used = [said(section.get('text') or []) for section in others]
    # Sections that gave nothing; one that only holds, say, the authentication line was used.
    left_out = [section['name'] for section, lines in zip(others, used) if section.get('text') and not lines]
    general = said(preamble) + [line for lines in used for line in lines]
    return {'operations': operations, 'problems': problems, 'title': heading, 'left_out': left_out, 'running': running, 'settings': (standard or {}).get('settings') or {}, 'passages': said_where, 'lines': [line for block in blocks for line in document_address.lines_of(block)], 'links': document_address.links_of(blocks),
            'text': general + [line for item in operations for block in item.get('text') or [] for line in useful(block)]}


def as_contract(name, kind, text):
    """The APIs in a file that programs read. A file that is none after all is read as text."""
    data, stem = None, re.sub(r'\.\w+$', '', name)
    if kind in ('json', 'yaml', 'raml'):
        try:
            if kind == 'json':
                data = json.loads(text)
            else:
                import yaml

                class Loader(getattr(yaml, 'CSafeLoader', yaml.SafeLoader)):
                    """Files that a contract includes are not here, so a tag gives its text."""
                Loader.add_multi_constructor('!', lambda loader, suffix, node: loader.construct_scalar(node) if isinstance(node, yaml.ScalarNode) else '')
                data = yaml.load(text, Loader)
        except (ValueError, RecursionError, yaml_error()) as exc:
            found = as_text(name, read_text(text, marked=False))
            if found['operations']:
                return found
            raise ValueError('This file is not valid ' + ('JSON.' if kind == 'json' else 'YAML.')) from exc
    # Twice as many as are read, because some turn out to be none.
    result = lambda operations, heading='': {'operations': finish(operations[:2 * MAX_OPERATIONS]), 'problems': [], 'title': str(heading or ''), 'left_out': [], 'text': [text[:MOST_TEXT]]}
    if kind == 'wsdl':
        return result(specs.from_wsdl(text), stem)
    if kind == 'soapui':
        return result(specs.from_soapui(text), next(iter(re.findall(r'<(?:\w+:)?soapui-project\b[^>]*?\bname="([^"]+)"', text[:4000])), stem))
    if kind == 'apib':
        return result(specs.from_blueprint(text), next(iter(re.findall(r'(?m)^#\s+(?!Group)([^\[\n]+)$', text)), stem))
    if kind == 'raml':
        return result(specs.from_raml(data if isinstance(data, dict) else {}), (data or {}).get('title') if isinstance(data, dict) else '')
    if isinstance(data, dict):
        if isinstance(data.get('collection'), dict) and isinstance(data['collection'].get('item'), list):
            data = data['collection']  # What the Postman API returns.
        info = data.get('info') if isinstance(data.get('info'), dict) else {}
        if isinstance(data.get('item'), list) or isinstance(data.get('requests'), list) and data.get('name'):
            return result(specs.from_postman(data), info.get('name') or data.get('name'))
        if isinstance(data.get('paths'), dict):
            return {**result(specs.from_openapi(data), info.get('title')), 'lines': [f'{kind} server URL: {url}'.strip() for kind, url in specs.places_of(data)]}
        if data.get('_type') == 'export' or str(data.get('type') or '').startswith('collection.insomnia'):
            called_ = next((r.get('name') for r in data.get('resources') or [] if isinstance(r, dict) and r.get('_type') == 'workspace'), None)
            return result(specs.from_insomnia(data), data.get('name') or called_)
        if isinstance(data.get('log'), dict) and 'entries' in data['log']:
            return result(specs.from_har(data))
        if data.get('_postman_variable_scope'):
            raise ValueError('This is a Postman environment, which holds no API. Export the collection and upload that.')
    if isinstance(data, (dict, list)):
        listed = specs.from_json(data, stem)
        if listed:
            return result(listed, stem)
    if isinstance(data, dict) and data or isinstance(data, list) and data and isinstance(data[0], dict):
        # One sample: the name of the file may say which API and which side it is.
        words = specs.spoken(stem)
        side = 'response' if re.search(r'(?i)\brespon|\bres(?:p)?\b|\boutput|\breply', words) else 'request' if re.search(r'(?i)\breq|\binput', words) else 'response' if looks_like_response(data, 'JSON') else 'request'
        if side == 'response' and re.search(r'(?i)\b(?:error|fail\w*)\b', words):
            side = 'errorResponse'
        from app.transformations.document_sections import without_role
        plain = title(without_role(words))
        item = new_operation(plain if plain and not is_generic(plain) else 'Operation 1')
        item[side] = {'format': 'JSON', 'payload': data, 'page': None}
        item['text'] = []
        found = result([item])
        return found
    raise ValueError('Upload a Postman collection, an OpenAPI file, or a JSON sample that starts with {.')


def yaml_error():
    import yaml
    return yaml.YAMLError


def joined(found):
    """The documents of one archive or mail as one: the same API in two of them counts once, and one gives what the other lacks."""
    operations, names, source = [], {}, {}
    def place_of(item):
        # SOAP messages all go to one address, so the message counts too.
        soap = next((specs.message_name(item[s]['payload']) for s in ('request', 'response') if item[s] and item[s]['format'] == 'XML'), '')
        return (item['method'], route(item['url']), place_query(item['url']), soap) if route(item['url']) else None
    for number, part in enumerate(found):
        for item in part['operations']:
            place = place_of(item)
            same = names.get(key(item['name'])) or names.get(place)
            if same is not None and source[id(same)] == number:
                same = None  # Two of one document are two.
            if same is None:
                source[id(item)] = number
                operations.append(item)
                if not re.fullmatch(r'Operation \d+', item['name']):
                    names[key(item['name'])] = item
                if place:
                    names.setdefault(place, item)
                continue
            for side in ('request', 'response', 'errorResponse'):
                if same[side] is None or same[side].get('built') and item[side] and not item[side].get('built'):
                    same[side] = item[side]
                elif item[side] and not same[side].get('fields') and item[side].get('fields'):
                    same[side]['fields'], _ = attach(item[side]['fields'], same[side]['payload'], same[side]['format'])
            same['url'], same['method'] = same['url'] or item['url'], same['method'] or item['method']
            same['headers'] = same['headers'] or item['headers']
            same['carried'] = (same.get('carried') or []) + [f for f in item.get('carried') or [] if canonical(f['name']) not in {canonical(g['name']) for g in same.get('carried') or []}]
            same['text'] = (same.get('text') or []) + (item.get('text') or [])
            gone = ('No request' if same['request'] else '\0', 'No response' if same['response'] else '\0', 'This request has no saved' if same['response'] else '\0')
            same['warnings'] = [w for w in same['warnings'] if not w.startswith(gone)]
    return operations


def host_name(url):
    """Kilima for https://api.kilima.co.ke/v1: what a paste without a title is called."""
    host = re.match(r'(?i)https?://([a-z][a-z0-9.-]*\.[a-z]{2,})(?=[:/?]|$)', url or '')
    parts = [part for part in host[1].split('.')[:-1] if len(part) > 3 and not re.fullmatch(r'(?i)api\w*|sandbox|test\w*|staging|gateway|prod\w*|secure|services?|partners?', part)] if host else []
    return parts[-1].replace('-', ' ').capitalize() if parts else ''


def together(problems):
    """The same said about three pages and more is said once: “Pages 49, 56 and 60: ...”."""
    pages = {}
    for problem in problems:
        found = re.match(r'Page (\d+): (.+)', problem, re.S)
        pages.setdefault(found[2] if found else problem, []).append(found[1] if found else '')
    said = []
    for text, where in pages.items():
        where = [page for page in where if page]
        if len(where) < 3:
            said += [f'Page {page}: {text}' for page in where] or [text]
        else:
            said.append(f'Pages {", ".join(where[:11])}{" and more" if len(where) > 12 else " and " + where[-1] if len(where) == 12 else ""}: {text}' if len(where) > 11 else f'Pages {", ".join(where[:-1])} and {where[-1]}: {text}')
    return said


class Document(dict):
    """What was read. passages: the sentences of the whole document with their headings and pages, for searching it. They are not sent to anybody."""
    passages = ()


@traced('app.transformations.document_parser.parse_document', level=20)
def parse_document(filename, data):
    from app.transformations.document_plan import redact_text  # Quotes are checked against the text with its secrets removed.
    sources = read(filename, data)
    found, problems = [], [f'{name}: {content}' for name, kind, content in sources if kind == 'problem']
    documents = [source for source in sources if source[1] != 'problem']
    for name, kind, content in documents:
        try:
            part = as_text(name, content, kind == 'xlsx') if isinstance(content, list) else as_contract(name, kind, content)
        except ValueError as exc:
            if len(documents) == 1:
                raise
            problems.append(f'{name}: {exc}')
            continue
        if kind in ('json', 'yaml') and part['operations']:
            quote_schema_fields(part['operations'], redact_text(content[:MOST_TEXT]))
        if part['operations']:
            found.append(part)
        else:
            problems += part['problems']
            if len(documents) > 1:
                part['left_out'] = [name]
                found.append(part)
    operations = joined(found) if len(found) > 1 else found[0]['operations'] if found else []
    problems += [p for part in found if part['operations'] for p in part['problems']]
    if not operations:
        raise ValueError((' '.join(problems[:3]) + ' ' if problems else '') + 'No request or response samples or field tables were found in this document. '
                         'It needs at least one JSON, XML or ISO 8583 sample, or a table of field names.')
    if len(operations) > MAX_OPERATIONS:
        operations = operations[:MAX_OPERATIONS]
        problems.append(f'Only the first {MAX_OPERATIONS} operations are read.')
    for index, item in enumerate(unique(operations), 1):
        item['id'] = f'op{index}'
        if not item['response']:
            item['warnings'].append('No response was found for this operation.')
        if not item['request'] and item['method'] != 'GET':
            item['warnings'].append('No request was found for this operation.')
        item['warnings'] = list(dict.fromkeys(item['warnings']))
    name = next((part['title'] for part in found if part['title'] and part['operations']), '') if len(documents) == 1 or len(found) == 1 else ''
    partner = document_partner.name_of(name if name and not is_generic(name) else '', filename, [line for part in found[:3] for line in (part.get('lines') or part.get('text') or [])[:40]], [item['url'] for item in operations],
                                       [line for part in found[:3] for line in part.get('running') or []])
    if re.fullmatch(r'(?i)(?:curls?|pasted)\.txt', filename):
        partner = next(filter(None, (host_name(item['url']) for item in operations)), partner)
    text = '\n'.join(line for part in found if part['operations'] or len(documents) > 1 for line in part['text'])
    domains = document_address.complete(operations, *([line for part in found for line in part.get(kind) or []] for kind in ('lines', 'links')))
    for item in operations:
        document_parameters.settle(item)
    document_shared.access(operations, text)
    document = Document({'partner': partner or re.sub(r'[_\s]+', ' ', re.split(r'[\\/]', filename)[-1].rsplit('.', 1)[0]).strip()[:60] or filename[:60],
            'filename': filename, 'kind': documents[0][1] if len(documents) == 1 else 'archive', 'operations': copy.deepcopy(operations), 'warnings': together(dict.fromkeys(problems)), 'text': redact_text(text[:MOST_TEXT]),
            'domains': domains, 'leftOut': [name for part in found for name in part['left_out']][:40]})
    settings = next((part['settings'] for part in found if part.get('settings')), None)
    if settings:
        document['settings'] = settings
        document['partner'] = next((settings[name] for name in ('Partner name', 'Biller Name') if isinstance(settings.get(name), str)), document['partner'])
    document['country'] = document_country.read([line for part in found for line in part.get('lines') or part.get('text') or []] + [content for _, _, content in documents if isinstance(content, str)], settings,
                                               [item[side] for item in operations for side in ('request', 'response')])
    document.passages = [one for part in found for one in part.get('passages') or []]
    return document
