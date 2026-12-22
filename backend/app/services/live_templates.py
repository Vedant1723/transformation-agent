"""What the organisation's live templates teach: field names only, the same for everyone, and always behind what people approved.

Three kinds of rows in knowledge_items, which need no migration:
  LIVE_TEMPLATE  one per template: the names it maps, and a fingerprint that shows whether it changed
  LIVE_PATTERN   one per distinct mapping, found by the shape of its output
  LIVE_MODEL     one: the field-matching model trained on all of them
The last two are rebuilt from the first. No sample values, fixed texts, headers or template texts are stored.
"""
import hashlib
import json
import math
import re
import threading
from collections import Counter
from types import SimpleNamespace

from lxml import etree
from sqlalchemy import delete, insert, select

from app.core.observability import traced
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import template_check
from app.transformations import contracts, field_model
from app.transformations.payload_generator import generate_payload, referenced
from app.transformations.template_reader import read_template
from app.transformations.workbench import leaves, normalize, path_name

TEMPLATE, PATTERN, MODEL = 'LIVE_TEMPLATE', 'LIVE_PATTERN', 'LIVE_MODEL'
EVERYONE = {'scope': 'GLOBAL', 'user_id': None, 'confidence': 1.0}
MAX_SAMPLE = 1_000_000
MAX_FIELDS = 400
# Distinct mappings the model is trained on, the most used first, so that training stays short.
MAX_ROWS = 4000
_lock = threading.Lock()
_known = {'mark': None, 'model': None}


# ------------------------------------------------------------------ one side of one template

def _shape(path):
    return path_name(tuple('*' if isinstance(p, int) else p for p in path))


def _is_name(path):
    """A field name, not a value used as one, such as an object with a phone number for each key."""
    return all(isinstance(p, int) or p and not re.search(r'\d{6}|[\s@]', re.sub(r'^\{[^}]*\}', '', p)) for p in path)


def values_of(payload, fmt):
    """{name: (shape, value)} of a payload's fields. Of a list, only the first item."""
    if isinstance(payload, str):
        if not payload.strip() or len(payload) > MAX_SAMPLE:
            return {}
        fmt = 'XML' if payload.lstrip().startswith('<') else 'JSON' if payload.lstrip().startswith('{') and fmt == 'XML' else fmt
    try:
        found = {path_name(path): (_shape(path), value) for path, value in leaves(normalize(payload, fmt))
                 if path and _is_name(path) and not any(isinstance(p, int) and p for p in path)}
    except (ValueError, TypeError, KeyError, RecursionError, etree.XMLSyntaxError):
        return {}
    return dict(list(found.items())[:MAX_FIELDS])


def names_of(payload, fmt):
    return {name: shape for name, (shape, _) in values_of(payload, fmt).items()}


def _parts(name):
    """The parts of a.{http://x.y}b.c, whose namespace has dots of its own."""
    return re.findall(r'(?:\{[^}]*\})?[^.{}]+', name)


def _local(name):
    return [re.sub(r'^\{[^}]*\}', '', p) for p in _parts(name)]


def _in_sample(name, sample, fmt):
    """The sample's own name for a field that the template reads. None when it is a whole object instead of a field."""
    if name in sample:
        return name
    if fmt == 'XML':
        # A template starts below the document element, and writes prefixes instead of namespaces.
        wanted = _local(name)
        hits = [s for s in sample if _local(s)[-len(wanted):] == wanted]
        hits = [s for s in hits if len(_parts(s)) == len(wanted) + 1] or hits
        if len(hits) == 1:
            return hits[0]
    return None if any(s.startswith(name + '.') for s in sample) else name


def _input(direction, template, source_format, sample, headers, properties):
    """(format, {name: value} of the fields a template can choose from, is that from a saved sample)."""
    if re.search(r"<#assign\s+\w+\s*=\s*xml\s*\[", template):
        source_format = 'XML'
    given, more = values_of(sample, source_format), {'headers': headers, 'addProps': properties}
    saved = bool(given)
    if not given:
        # No sample is saved with this template, so one is made from the fields it reads.
        try:
            made = generate_payload(template, source_format, direction)['input_payload']
            if direction == 'REQUEST':
                more = {'headers': headers or made['inputHeaders'], 'addProps': properties or made['additionalProperties']}
                made = made['inputRequest']
            given = values_of(made, source_format)
        except (ValueError, KeyError, TypeError):
            names = [re.sub(r'\["([^"]*)"\]', r'.\1', re.sub(r'\[(\d+)\]', r'.\1', name[5:])) for name in referenced(template)]
            names = [re.sub(r'^request\.', '', name) if direction == 'REQUEST' else name for name in names]
            given = {name: (name, '') for name in names[:MAX_FIELDS] if source_format != 'XML' and _is_name(name.split('.'))}
    given |= values_of({k: v for k, v in more.items() if v}, 'JSON')
    return source_format, {name: value for name, (_, value) in given.items()}, saved


def by_running(direction, template, source_format, target_format, sample='', headers=None, properties=None):
    """The same as example(), for a template that cannot be read: it is run, and what comes out is compared with what went in. None when that shows nothing."""
    source_format, given, saved = _input(direction, template, source_format, sample, headers, properties)
    found = template_check.trace(template, direction, source_format, target_format, given) if given else None
    return found and {'direction': direction, 'source_format': source_format, 'target_format': found['format'], 'fields': dict(list(found['fields'].items())[:MAX_FIELDS]),
                      'sources': sorted(given)[:MAX_FIELDS], 'shape': found['shape'][:MAX_FIELDS] if saved or source_format != 'XML' else [], 'how': {'traced': len(found['fields'])}}


def example(direction, template, source_format, target_format, sample='', expected='', headers=None, properties=None):
    """The names one side of a template maps. Raises Unreadable, with the reason, when it cannot be followed."""
    read = read_template(template, direction, target_format)
    source_format, given, saved = _input(direction, template, source_format, sample, headers, properties)
    fields, how = {}, Counter(read['how'])
    for target, source in read['fields'].items():
        if source.startswith('@'):
            kind, _, parts = source.partition(':')
            found = [_in_sample(part, given, source_format) for part in parts.split('|')]
            source = None if None in found else f'{kind}:' + '|'.join(found)
        else:
            source = _in_sample(source, given, source_format)
        if source:
            fields[target] = source
        else:
            how['unknown'] += 1  # The sample has a whole object there, so something in it is used, and reading does not say what.
    shape = sorted(set(names_of(expected, read['format']).values())) or (read['shape'] if read['whole'] else [])
    sources = set(given) | {s for s in fields.values() if s[0] != '@'}
    objects = {name[:dot.start()] for name in sources for dot in re.finditer(r'\.', name)}
    return {'direction': direction, 'source_format': source_format, 'target_format': read['format'],
            'fields': dict(list(fields.items())[:MAX_FIELDS]), 'sources': sorted(sources - objects)[:MAX_FIELDS],
            # Only with these can the same output be recognised later. An XML reply needs its sample for the name of the document element.
            'shape': shape[:MAX_FIELDS] if saved or source_format != 'XML' else [], 'how': dict(how)}


# ------------------------------------------------------------------ all of them together

def _shape_key(direction, source_format, target_format, shape):
    return hashlib.sha256(json.dumps([direction, source_format, target_format, sorted(shape)]).encode()).hexdigest()


def _read_from(source):
    """The input fields of a mapping; @fullname:first|last has two."""
    return source.partition(':')[2].split('|') if source.startswith('@') else [source]


def _groups(db, left_out=()):
    """Every distinct mapping, with how often and where it is used."""
    groups, templates, partners = {}, 0, Counter()
    rows = db.execute(select(Item.value, Item.metadata_json).where(Item.knowledge_type == TEMPLATE).order_by(Item.key).execution_options(yield_per=500))
    for value, meta in rows:
        sides = [side for side in value.get('sides') or [] if side['fields']]
        if not sides or meta.get('country') in left_out:
            continue
        templates += 1
        partners[meta.get('partner', '')] += 1
        for side in sides:
            key = (side['direction'], side['source_format'], side['target_format'], tuple(sorted(side['fields'].items())), tuple(side['shape']))
            group = groups.setdefault(key, {'uses': 0, 'countries': set(), 'sources': set(), 'flow': meta.get('flow', ''), 'country': meta.get('country', ''), 'family': meta.get('family', ''), 'partner': meta.get('partner', '')})
            group['uses'] += 1
            group['countries'].add(meta.get('country', ''))
            if len(group['sources']) < MAX_FIELDS:
                group['sources'].update(side['sources'])
    for group in groups.values():
        # Templates are held out by partner. An address that many share, such as a proxy, does not say who the partner is.
        if group['partner'] and partners[group['partner']] <= max(templates / 10, 3):
            group['family'] = group['partner']
    return groups, templates


def _training(groups):
    """[(family, (mappings, input fields, weight))], the most used mappings first."""
    rows = {}
    for (*_, fields, _shape_), group in groups.items():
        pairs = tuple((t, s) for t, s in fields if s[0] != '@')
        if pairs:
            family, sources, uses = rows.get(pairs, (group['family'], set(), 0))
            rows[pairs] = (family, sources | group['sources'], uses + group['uses'])
    ranked = sorted(rows.items(), key=lambda item: (-item[1][2], item[0]))[:MAX_ROWS]
    return [(family, (list(pairs), sorted(sources), 1 + math.log2(uses) / 2)) for pairs, (family, sources, uses) in ranked]


def _held_out(family):
    """A fifth of the partners, the same ones each time, with all their flows in every country."""
    return int(hashlib.sha256(family.encode()).hexdigest()[:8], 16) % 5 == 0


@traced('app.services.live_templates.rebuild', level=20)
def rebuild(db, left_out=()):
    """Turn everything that was read into patterns and a model. Until this is saved, the previous ones stay in use."""
    groups, templates = _groups(db, left_out)
    rows = _training(groups)
    known, unseen = [row for family, row in rows if not _held_out(family)], [row for family, row in rows if _held_out(family)]
    result = field_model.check(field_model.train(known, most_wrong=6), unseen) if len(known) >= 20 and len(unseen) >= 5 else None
    model = field_model.train([row for _, row in rows], most_wrong=6)
    pairs = {pair for _, (mapped, *_) in rows for pair in mapped}
    seen = [SimpleNamespace(metadata_json={'source_paths': [_shape(field_model.path_of(s)) for s in group['sources']], 'target_paths': list(shape)}, source='live', uses=group['uses'])
            for (*_, shape), group in groups.items()]
    value = {'weights': {k: round(v, 4) for k, v in model.weights.items() if abs(v) >= .01}, 'version': field_model.version_of(rows) if rows else '',
             'templates': templates, 'patterns': len(groups), 'fields': len(pairs), 'check': result, 'bags': [{**p, 'live': True} for p in contracts.learned(seen)]}
    patterns = [{**EVERYONE, 'knowledge_type': PATTERN, 'key': _shape_key(direction, source, target, shape), 'source': 'sculpt',
                 'value': {'fields': dict(fields), 'sources': sorted(group['sources'])},
                 'metadata_json': {'uses': group['uses'], 'countries': sorted(group['countries']), 'flow': group['flow'], 'country': group['country']}}
                for (direction, source, target, fields, shape), group in groups.items() if shape]
    db.execute(delete(Item).where(Item.knowledge_type.in_((PATTERN, MODEL))), execution_options={'synchronize_session': False})
    for start in range(0, len(patterns), 500):
        db.execute(insert(Item), patterns[start:start + 500])
    db.add(Item(**EVERYONE, knowledge_type=MODEL, key='base', source='sculpt', value=value, metadata_json={}))
    db.commit()
    return {k: value[k] for k in ('templates', 'patterns', 'fields', 'check')}


# ------------------------------------------------------------------ using it

def _model_row(db):
    return select(Item).where(Item.knowledge_type == MODEL).order_by(Item.id.desc()).limit(1)


def base_model(db):
    """The model that live templates taught, or None. Read again only after a rebuild."""
    mark = db.execute(select(Item.id, Item.updated_at).where(Item.knowledge_type == MODEL).order_by(Item.id.desc()).limit(1)).first()
    if mark is None:
        return None
    mark = tuple(mark)
    with _lock:
        if _known['mark'] == mark:
            return _known['model']
    value = db.scalar(_model_row(db)).value
    model = field_model.FieldModel(value['weights'], value['patterns'], value['fields'], value['version']) if value['weights'] else None
    with _lock:
        _known.update(mark=mark, model=model)
    return model


def summary(db):
    """What was learned, for the status page. None when no template was read yet."""
    row = db.scalar(_model_row(db))
    return {**{k: row.value[k] for k in ('templates', 'patterns', 'fields', 'check')}, 'updated_at': row.updated_at.isoformat() + 'Z'} if row else None


def presets(db, kind=None):
    """customerParameters and orderDetails fields that live templates use together."""
    row = db.scalar(_model_row(db))
    return [p for p in row.value.get('bags') or [] if not kind or p['kind'] == kind] if row else []


def select_for(request, db):
    """The live template with the same output fields that reads only fields this payload has too: {fields, flow, country, uses}, or None."""
    target = [_shape(path) for path, _ in leaves(normalize(request.target.payload, request.target.format))]
    available = {path_name(path) for path, _ in [*leaves(normalize(request.source.payload, request.source.format)),
                                                 *leaves({'headers': request.headers, 'addProps': request.additionalProperties})]}
    key = _shape_key(request.direction.upper(), request.source.format.upper(), request.target.format.upper(), set(target))
    best = None
    for row in db.scalars(select(Item).where(Item.knowledge_type == PATTERN, Item.key == key).order_by(Item.id).limit(300)):
        fields, sources = row.value['fields'], set(row.value['sources'])
        if not fields or not all(name in available for source in fields.values() for name in _read_from(source)):
            continue
        rank = (len(available & sources) / len(available | sources), row.metadata_json['uses'])
        if best is None or rank > best[0]:
            best = (rank, {'fields': fields, **{k: row.metadata_json[k] for k in ('flow', 'country', 'uses')}})
    return best[1] if best else None
