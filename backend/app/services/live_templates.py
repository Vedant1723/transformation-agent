"""What the organisation's live templates teach: field names only, the same for everyone, and always behind what people approved.

Three kinds of rows in knowledge_items, which need no migration:
  LIVE_TEMPLATE  one per template: the names it maps, and a fingerprint that shows whether it changed
  LIVE_PATTERN   one per distinct mapping, found by the shape of its output
  LIVE_MODEL_2   one: the field-matching model trained on all of them. The number is that of its features, so a version with others leaves it alone
The last two are rebuilt from the first. No sample values, fixed texts, headers or template texts are stored. Of the values that a response template compares the partner's
result with, only codes and single words are kept, such as 00 or IN_PROGRESS: template_outcomes.py.
"""
import hashlib
import json
import logging
import math
import re
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from lxml import etree
from sqlalchemy import and_, case, delete, insert, or_, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core import activity
from app.core.observability import place, traced
from app.freemarker.explain import Story
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import template_check, template_outcomes, template_review
from app.transformations import contracts, conversions, field_model
from app.transformations.payload_generator import generate_payload, referenced
from app.transformations.template_corrections import correct_bare_references
from app.transformations.template_outline import outline
from app.transformations.template_reader import read_template
from app.transformations.workbench import leaves, normalize, path_name

TEMPLATE, PATTERN, MODEL = 'LIVE_TEMPLATE', 'LIVE_PATTERN', f'LIVE_MODEL_{field_model.FEATURES}'
EARLIER = 'LIVE_MODEL'  # How the model of any version starts. One of an earlier version stays for a while, for going back to it.
KEEP_EARLIER = 14  # Days.
EVERYONE = {'scope': 'GLOBAL', 'user_id': None, 'confidence': 1.0}
MAX_SAMPLE = 1_000_000
MAX_FIELDS = 400
# Distinct mappings the model is trained on, the most used first, so that training stays short.
MAX_ROWS = 20_000
MAX_CHECKED = 250
TRIES, PAUSE = 4, 3  # Saving what was learned, and the seconds in between.
_lock = threading.Lock()
_known = {'mark': None, 'model': None}
_taught = {'mark': None, 'outcomes': None}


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


def by_following(direction, template, source_format, target_format, sample='', headers=None, properties=None):
    """The same as example(), for a template that cannot be read: our own FreeMarker runs it, and says for every value where it comes from. None when that shows nothing."""
    source_format, given, saved = _input(direction, template, source_format, sample, headers, properties)
    if not given:
        return None
    source, more = sample, (headers or {}, properties or {})
    if not saved:
        try:
            made = generate_payload(template, source_format, direction)['input_payload']
            source, more = (made['inputRequest'], (headers or made['inputHeaders'], properties or made['additionalProperties'])) if direction == 'REQUEST' else (made, more)
        except (ValueError, KeyError, TypeError):
            return None
    try:
        story = Story(correct_bare_references(template)[0], source if isinstance(source, str) else json.dumps(source), direction, source_format, target_format, *more)
        if story.mistake or not story.result.fine or not story.fields:
            return None
        fields = {}
        for target in list(story.fields)[:MAX_FIELDS]:
            known = {_in_sample(story.name(path), given, source_format) for piece, _ in story.writers(target) for path in piece.o}
            shape = re.sub(r'\.\d+(?=\.|$)', '.0', target)
            if len(known) == 1 and None not in known:
                fields.setdefault(shape, known.pop())
    except (ValueError, RecursionError, etree.XMLSyntaxError):
        return None
    if all(target == source for target, source in fields.items()) and len(fields) == len(story.fields) == len(given):
        return None  # Everything comes out as it went in.
    fmt = 'XML' if story.result.output.lstrip()[:1] == '<' else 'JSON' if story.result.output.lstrip()[:1] in ('{', '[') else target_format
    return {'direction': direction, 'source_format': source_format, 'target_format': fmt, 'fields': fields, 'sources': sorted(given)[:MAX_FIELDS],
            'shape': sorted(set(names_of(story.result.output, fmt).values()))[:MAX_FIELDS] if saved or source_format != 'XML' else [], 'how': {'traced': len(fields)}} if fields else None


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


def details(direction, template, target_format, side):
    """How the values are written, and which field a condition asks: {'formats': {output: conversion}, 'rules': {output: input field}}. No texts of the template."""
    try:
        rows = outline(template, direction, target_format).rows
    except Exception:
        return {'formats': {}, 'rules': {}}  # This is only more about a template that was read already.
    own = lambda name: name if name in side['sources'] else next((s for s in side['sources'] if s.endswith('.' + name)), name)
    formats = {row.target: row.format for row in rows if row.format and row.target in side['fields'] and conversions.valid(row.format) and not conversions.misplaced(row.format, row.target, row.source)}
    rules = {row.target: own(row.rule['branches'][0]['field']) for row in rows if row.rule}
    return {'formats': dict(list(formats.items())[:MAX_FIELDS]), 'rules': dict(list(rules.items())[:MAX_FIELDS])}


# ------------------------------------------------------------------ all of them together

def _shape_key(direction, source_format, target_format, shape):
    return hashlib.sha256(json.dumps([direction, source_format, target_format, sorted(shape)]).encode()).hexdigest()


def _read_from(source):
    """The input fields of a mapping; @fullname:first|last has two."""
    return source.partition(':')[2].split('|') if source.startswith('@') else [source]


def _groups(db, left_out=()):
    """(every distinct mapping, with how often and where it is used; how many templates; the fields of ours that each one uses; what their results mean)."""
    groups, templates, partners, named, outcomes = {}, 0, Counter(), [], []
    rows = db.execute(select(Item.key, Item.value, Item.metadata_json).where(Item.knowledge_type == TEMPLATE).order_by(Item.key).execution_options(yield_per=500))
    for key, value, meta in rows:
        if meta.get('country') in left_out:
            continue
        # A response that only turns their code into our status maps no field, and says all the same what the code means.
        outcomes += [(meta.get('partner') or meta.get('family', ''), side['outcomes']) for side in value.get('sides') or [] if side.get('outcomes')]
        sides = [side for side in value.get('sides') or [] if side['fields']]
        if not sides:
            continue
        templates += 1
        partners[meta.get('partner', '')] += 1
        named.append((key, template_review.used(sides), meta.get('partner') or meta.get('family', '')))
        for side in sides:
            key = (side['direction'], side['source_format'], side['target_format'], tuple(sorted(side['fields'].items())), tuple(side['shape']))
            group = groups.setdefault(key, {'uses': 0, 'countries': set(), 'sources': set(), 'formats': {}, 'rules': {}, 'flow': meta.get('flow', ''), 'country': meta.get('country', ''), 'family': meta.get('family', ''), 'partner': meta.get('partner', '')})
            group['uses'] += 1
            group['countries'].add(meta.get('country', ''))
            for what in ('formats', 'rules'):
                for target, said in (side.get(what) or {}).items():
                    group[what].setdefault(target, Counter())[said] += 1
            if len(group['sources']) < MAX_FIELDS:
                group['sources'].update(side['sources'])
    for group in groups.values():
        # Templates are held out by partner. An address that many share, such as a proxy, does not say who the partner is.
        if group['partner'] and partners[group['partner']] <= max(templates / 10, 3):
            group['family'] = group['partner']
    return groups, templates, named, outcomes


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


def _usual(counts):
    """{output: what most templates with this mapping do}."""
    return {target: said.most_common(1)[0][0] for target, said in counts.items()}


def _glossary(groups):
    """Every field of ours with the names partners use for it, the most used first. Names only."""
    found = {}
    for (direction, *_, fields, _shape_), group in groups.items():
        for target, source in fields:
            if source[0] == '@':
                continue
            # In a request the input is ours; in a reply the output is.
            ours, theirs = (source, target) if direction == 'REQUEST' else (target, source)
            entry = found.setdefault((direction, _shape(field_model.path_of(ours)).replace('.*', '')), {'uses': 0, 'names': {}})
            entry['uses'] += group['uses']
            name = _local(theirs)[-1]
            seen = entry['names'].setdefault(name.lower(), [Counter(), set()])
            seen[0][name] += group['uses']
            seen[1].add(group['family'])
    listed = [{'field': field, 'side': direction.lower(), 'uses': entry['uses'], 'names': [{'name': names.most_common(1)[0][0], 'uses': sum(names.values()), 'partners': len(partners)}
                                                                                          for names, partners in sorted(entry['names'].values(), key=lambda n: (-sum(n[0].values()), n[0].most_common(1)[0][0]))[:40]]}
              for (direction, field), entry in found.items()]
    return sorted(listed, key=lambda entry: (-entry['uses'], entry['field']))[:120]


def _slips(named):
    """{'common': the fields of ours that many templates use, 'typos': templates that use one that is a letter away from it}."""
    known = template_review.common(template_review.tally(named))
    # Thousands of templates use the same names, so every name is looked at once.
    slip = {(direction, name) for _, used, _ in named for direction, name in used}
    slip = {(direction, name) for direction, name in slip if template_review.typos(direction, [name], known)}
    typos = [{'key': key, 'side': direction.lower(), **found} for key, used, _ in named if not slip.isdisjoint(used) for direction in ('REQUEST', 'RESPONSE')
             for found in template_review.typos(direction, [name for way, name in used if way == direction], known)]
    return {'common': known, 'typos': typos[:500]}


def _held_out(family):
    """A fifth of the partners, the same ones each time, with all their flows in every country."""
    return int(hashlib.sha256(family.encode()).hexdigest()[:8], 16) % 5 == 0


def _corrected(groups, slips):
    """The same mappings with every field that has a slip in its name called what it was meant to be. A mistake in one template must not be learned from."""
    meant = {(slip['side'].upper(), slip['field']): slip['like'] for slip in slips}
    if not meant:
        return groups
    found = {}
    for (direction, source, target, fields, shape), group in groups.items():
        right = lambda name, ours: meant.get((direction, name), name) if ours else name
        request = direction == 'REQUEST'
        key = (direction, source, target, tuple(sorted((right(t, not request), right(s, request)) for t, s in fields)), tuple(sorted({right(name, not request) for name in shape})))
        group = {**group, 'sources': {right(name, request) for name in group['sources']}, 'formats': {right(t, not request): said for t, said in group['formats'].items()}, 'rules': {right(t, not request): said for t, said in group['rules'].items()}}
        same = found.get(key)
        if same is None:
            found[key] = group
            continue
        same.update(uses=same['uses'] + group['uses'], countries=same['countries'] | group['countries'], sources=same['sources'] | group['sources'])
        for what in ('formats', 'rules'):
            for name, said in group[what].items():
                same[what][name] = same[what].get(name, Counter()) + said
    return found


@traced('app.services.live_templates.rebuild', level=20)
def rebuild(db, left_out=()):
    """Turn everything that was read into patterns and a model. Until this is saved, the previous ones stay in use."""
    groups, templates, named, outcomes = _groups(db, left_out)
    # Working it out takes a while with thousands of templates. A connection that stands still meanwhile is cut by many proxies and databases, so none is kept.
    db.commit()
    slips = _slips(named)
    groups = _corrected(groups, slips['typos'])
    rows = _training(groups)
    known, unseen = [row for family, row in rows if not _held_out(family)], [row for family, row in rows if _held_out(family)]
    result = field_model.check(field_model.train(known), unseen[:MAX_CHECKED]) if len(known) >= 20 and len(unseen) >= 5 else None
    # A model that does worse than the names alone, on partners it did not see, would only mislead. It is not used until it is better.
    held_back = bool(result) and result['correct'] < result['correct_by_name_only']
    model = field_model.FieldModel() if held_back else field_model.train([row for _, row in rows])
    pairs = {pair for _, (mapped, *_) in rows for pair in mapped}
    seen = [SimpleNamespace(metadata_json={'source_paths': [_shape(field_model.path_of(s)) for s in group['sources']], 'target_paths': list(shape)}, source='live', uses=group['uses'])
            for (*_, shape), group in groups.items()]
    asked = Counter(_local(field)[-1].lower() for (direction, *_), group in groups.items() if direction == 'RESPONSE' for field in _usual(group['rules']).values() for _ in range(group['uses']))
    value = {'weights': {k: round(v, 4) for k, v in model.weights.items() if abs(v) >= .01}, 'features': field_model.FEATURES, 'glossary': _glossary(groups), 'indicators': [name for name, _ in asked.most_common(30)], 'version': field_model.version_of(rows) if rows else '',
             **slips, 'outcomes': template_outcomes.together(outcomes), 'templates': templates, 'patterns': len(groups), 'fields': len(pairs), 'check': result, 'held_back': held_back, 'bags': [{**p, 'live': True} for p in contracts.learned(seen)]}
    patterns = [{**EVERYONE, 'knowledge_type': PATTERN, 'key': _shape_key(direction, source, target, shape), 'source': 'sculpt',
                 'value': {'fields': dict(fields), 'sources': sorted(group['sources']), 'formats': _usual(group['formats'])},
                 'metadata_json': {'uses': group['uses'], 'countries': sorted(group['countries']), 'flow': group['flow'], 'country': group['country']}}
                for (direction, source, target, fields, shape), group in groups.items() if shape]
    _replace(db, patterns, value)
    return {k: value[k] for k in ('templates', 'patterns', 'fields', 'check')}


def _replace(db, patterns, value):
    """The new patterns and the new model take the place of the old ones, all at once. When the database goes away in between, it is tried again with another connection."""
    old = and_(Item.knowledge_type.startswith(EARLIER), Item.updated_at < datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=KEEP_EARLIER))
    for left in reversed(range(TRIES)):
        try:
            db.execute(delete(Item).where(or_(Item.knowledge_type.in_((PATTERN, MODEL)), old)), execution_options={'synchronize_session': False})
            for start in range(0, len(patterns), 500):
                db.execute(insert(Item), patterns[start:start + 500])
            db.add(Item(**EVERYONE, knowledge_type=MODEL, key='base', source='sculpt', value=value, metadata_json={}))
            db.commit()
            return
        except DBAPIError as exc:
            db.rollback()
            if not left or isinstance(exc, IntegrityError):
                raise
            activity.step('learning.save_again', f'What was learned could not be saved yet ({place(exc)}). It is tried again.', logging.WARNING)
            time.sleep(PAUSE)


# ------------------------------------------------------------------ using it

def _model_row(db):
    """What was learned: by this version, and until it has done that, by the one before."""
    return select(Item).where(Item.knowledge_type.startswith(EARLIER)).order_by(case((Item.knowledge_type == MODEL, 0), else_=1), Item.id.desc()).limit(1)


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
    model = field_model.FieldModel(value['weights'], value['patterns'], value['fields'], value['version'], value.get('indicators')) if value['weights'] else None
    with _lock:
        _known.update(mark=mark, model=model)
    return model


def outcomes(db):
    """What the response templates know about the values of results, as template_outcomes.Taught."""
    mark = db.execute(select(Item.id, Item.updated_at).where(Item.knowledge_type == MODEL).order_by(Item.id.desc()).limit(1)).first()
    if mark is None:
        return template_outcomes.Taught()
    mark = tuple(mark)
    with _lock:
        if _taught['mark'] == mark:
            return _taught['outcomes']
    found = template_outcomes.Taught(db.scalar(_model_row(db)).value.get('outcomes'))
    with _lock:
        _taught.update(mark=mark, outcomes=found)
    return found


def outdated(db):
    """Is there only a model of another version? It was trained with other features, so this one cannot use it. The templates it came from are still known."""
    row = db.scalar(_model_row(db))
    return row is not None and row.knowledge_type != MODEL and row.value.get('templates', 0) > 0


def glossary(db):
    row = db.scalar(_model_row(db))
    return (row.value.get('glossary') or []) if row else []


def forget(db, opco, tenant, flow):
    """A template that is not there any more. Says whether it was known until now."""
    gone = db.execute(delete(Item).where(Item.knowledge_type == TEMPLATE, Item.key == f'{opco}/{tenant}/{flow}'[:500]), execution_options={'synchronize_session': False}).rowcount
    db.commit()
    return bool(gone)


def common(db):
    """{direction: {field of ours: how many live templates use it}}, of those that many use."""
    row = db.scalar(_model_row(db))
    return (row.value.get('common') or {}) if row else {}


def summary(db):
    """What was learned, for the status page. None when no template was read yet."""
    row = db.scalar(_model_row(db))
    return {**{k: row.value[k] for k in ('templates', 'patterns', 'fields', 'check')}, 'results': sum(map(len, ((row.value.get('outcomes') or {}).get('codes') or {}).values())), 'held_back': row.value.get('held_back', False), 'updated_at': row.updated_at.isoformat() + 'Z'} if row else None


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
            best = (rank, {'fields': fields, 'formats': row.value.get('formats') or {}, **{k: row.metadata_json[k] for k in ('flow', 'country', 'uses')}})
    return best[1] if best else None
