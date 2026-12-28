"""What people teach by how they fill the fields of a document.

When an API of a document is built, the words that describe its fields are kept for a while. When the template is saved or approved, it shows what each of
those fields really was: somebody gave "stand reference" our account number, so that is what these words mean. Where the reader had read something else, or
was not sure, this is a lesson, and from the next document on it reads them right, also in other sentences with the same words. The live templates teach it
as well: the names that partners have for our fields. And the very same message is filled as this person filled it the last time.

Kept are the words of a description, in one language and without names, numbers, examples or values. One row in knowledge_items each, no migration.
"""
import hashlib
import json
import re
import threading
from collections import Counter

from sqlalchemy import delete, func, select

from app.core import activity
from app.core.observability import traced
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import live_templates
from app.transformations import business_conditions, contracts, conversions, field_reader, understanding
from app.transformations.workbench import leaves, normalize, path_name

SEEN, LESSON, PATTERN = 'DOCUMENT_FIELDS', 'FIELD_LESSON', 'TRANSFORMATION_PATTERN'
KEPT, TAUGHT = 120, 500  # Sides of documents for each person, and lessons that are learned from.
BEFORE = 'As in the template that you saved for this message'
MOVED = 'The template that you saved changes the start of this number as if it were a phone number. Here it is sent as it is. Put the saved one right as well'
_lock, _readers = threading.Lock(), {}


def _star(name):
    return re.sub(r'(?<=\.)\d+(?=\.|$)', '*', name)


def _names_of(payload, fmt):
    return {path_name(path) for path, _ in leaves(normalize(payload, fmt)) if path}


def _reads(source):
    """The input fields that a mapping needs."""
    if source[:1] == '=' or source.startswith('@now'):
        return []
    return re.findall(r'\{([^{}]+)\}', source) if source.startswith('@text:') else source.partition(':')[2].split('|') if source[:1] == '@' else [source]


# ------------------------------------------------------------------ the same message again

@traced('app.services.field_lessons.filled_before', level=10)
def filled_before(direction, ours, fmt, partner, user, db):
    """How this person filled this very message when its template was saved or approved: {'mappings', 'conditions', 'formats', 'lacking', 'checks', 'known', 'moved'}, or None.

    The partner's message has the same fields and it goes through the same request or response of ours. lacking: {input field that it reads and that the sample does not have yet: an example}."""
    sent = direction == 'REQUEST'
    theirs_named, mine = _names_of(partner.payload, partner.format), _names_of(ours, fmt)
    theirs = {_star(name) for name in theirs_named}
    formats = (fmt, partner.format) if sent else (partner.format, fmt)
    alike = lambda one, two: len(one & two) / (len(one | two) or 1)
    best = None
    for key, value, meta, made in db.execute(select(Item.id, Item.value, Item.metadata_json, Item.created_at).where(Item.user_id == user.id, Item.source == 'user-feedback', Item.knowledge_type == PATTERN)):
        if meta.get('status') == 'rejected' or (meta.get('direction'), meta.get('source_format'), meta.get('target_format')) != (direction, *formats):
            continue
        read, written = set(meta.get('source_paths') or ()), set(meta.get('target_paths') or ())
        own, other = (read, written) if sent else (written, read)
        # An answer that failed can have lent its fields to the sample.
        same = alike(theirs, other) if sent else len(theirs & other) / (len(theirs) or 1) if len(theirs) >= .6 * len(other) else 0
        if same < .9 or len({_star(name) for name in mine} & own) < .7 * len(mine):
            continue
        rank = (round(same, 1), meta.get('feedback_at') or made.isoformat(), key)
        if best is None or rank > best[0]:
            best = (rank, value, meta)
    if best is None:
        return None
    _, value, meta = best
    given, lacking = mine if sent else theirs_named, {}
    wanted = theirs_named if sent else mine
    shown = {path_name(path): value for path, value in leaves(normalize(partner.payload, partner.format)) if path} if sent else {}

    def there(name, target=''):
        """Can it be read? A field that was added to our request the last time is added again."""
        if name in given:
            return True
        if not sent and partner.format == 'JSON' and isinstance(partner.payload, dict) and name in (meta.get('source_paths') or ()):
            lacking[name] = ''  # Only an answer that failed has it. The last time, it was added to the sample.
            return True
        *around, leaf = name.split('.')
        node = ours if sent and fmt == 'JSON' and not name.startswith(('headers.', 'addProps.')) else None
        for part in around:
            node = node.get(part) if isinstance(node, dict) else None
        if node is None and len(around) == 1 and around[0].lower() in contracts.BAGS and isinstance(ours, dict) and around[0] not in ours:
            node = {}  # The whole bag of extra fields was added.
        if not isinstance(node, dict) or isinstance(node.get(leaf), (dict, list)):
            return False
        lacking[name] = shown.get(target) if shown.get(target) not in (None, '') else contracts.example(leaf) or 'DEMO'
        return True

    mappings = {}
    for target, source in (value.get('mappings') or {}).items():
        if target not in wanted or not source and sent or not all(there(name, target) for name in _reads(source)):
            continue
        # What was in the sample is in the sample of the next message as well, and can be another value there: the code of another service.
        if source[:1] == '=' and target in (meta.get('shown') or ()) and shown.get(target) not in (None, ''):
            continue
        mappings[target] = source or '='
    conditions = [rule for rule in value.get('conditions') or [] if rule['target'] in wanted and all(there(name) for name in business_conditions.fields(rule))]
    if not mappings and not conditions:
        return None
    if not sent:
        # A template says true and 200 as texts. In our answer they are a yes and a number.
        kinds = {path_name(path): value for path, value in leaves(normalize(ours, fmt)) if path}
        typed = lambda target, value: value.lower() == 'true' if isinstance(kinds.get(target), bool) and str(value).lower() in ('true', 'false') and isinstance(value, str) else \
            (float(value) if '.' in value else int(value)) if type(kinds.get(target)) in (int, float) and isinstance(value, str) and re.fullmatch(r'-?\d+(?:\.\d+)?', value) else value
        conditions = [{**rule, 'branches': [{**branch, **({'then': typed(rule['target'], branch['then'])} if 'then' in branch else {})} for branch in rule['branches']], 'else': typed(rule['target'], rule.get('else'))} for rule in conditions]
    kept = value.get('formats') or {}
    moved = {name for name, source in mappings.items() if conversions.misplaced(kept.get(name), name, source)}
    return {'mappings': mappings, 'conditions': conditions, 'formats': {name: name not in moved and kept.get(name) or conversions.AS_IS for name, source in mappings.items() if source[0] not in '=@'}, 'lacking': lacking,
            'checks': value.get('checks'), 'known': meta.get('source_paths') or [], 'moved': moved}



# ------------------------------------------------------------------ what the words of a description mean

def plain_words(text):
    """The words of a description that say what a field is: no names, numbers, codes or examples."""
    known = field_reader.reader().known
    said = []
    for sentence in re.split(r'[.;:(]\s*', re.sub(r'(?i)\b(?:e\.g\.?|for example|such as|example|ex\.|par exemple|por exemplo)\b.*', '', str(text or '')))[:3]:
        words = [w for w in field_reader.tokens(sentence, known) if w not in ('BRAND', '#') and not w.isdigit()]
        if words:
            said.append(' '.join(words))
    return '. '.join(said)[:240]


def _key(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:40]


@traced('app.services.field_lessons.seen', level=10)
def seen(direction, senses, user, db):
    """Keeps the words for the fields of a side that was just built, until its template is saved."""
    words = {name: said for name, sense in senses.items() if sense.told and (said := plain_words(sense.text))}
    if not words:
        return
    key, value = _key(direction, sorted(senses)), {'side': direction.lower(), 'fields': sorted(senses)[:400], 'words': words}
    row = db.scalar(select(Item).where(Item.knowledge_type == SEEN, Item.user_id == user.id, Item.key == key).limit(1))
    if row:
        if row.value == value:
            return
        row.value = value
    else:
        db.add(Item(knowledge_type=SEEN, key=key, value=value, scope='USER', user_id=user.id, confidence=1.0, source='document'))
    db.flush()
    old = db.scalars(select(Item.id).where(Item.knowledge_type == SEEN, Item.user_id == user.id).order_by(Item.id.desc()).offset(KEPT)).all()
    if old:
        db.execute(delete(Item).where(Item.id.in_(old)), execution_options={'synchronize_session': False})
    db.commit()


def _part(side, ours):
    """What our own field is, in the words of the reader, or ''."""
    if side == 'response':
        return understanding.part_of_answer(ours, '')
    part = understanding.part_of_ours(ours, '')
    if part or not ours.startswith(('orderDetails.', 'customerParameters.')):
        return part
    # One more field of our request, which has the name that the person gave it.
    (named, chance), *_ = field_reader.reader().read(understanding.path_of(ours))
    return named if chance >= .8 and named not in ('something else', 'container') else ''


@traced('app.services.field_lessons.learn', level=10)
def learn(direction, mappings, user, db):
    """A template that somebody saved or approved: {output field: input field}. Gives how many lessons were new."""
    side = direction.lower()
    pairs = [(target, source) if side == 'request' else (source, target) for target, source in mappings.items() if source and source[0] not in '=@']
    pairs += [(target, '') for target, source in mappings.items() if side == 'request' and source.startswith('@now')]
    if not pairs:
        return 0
    theirs = {name for name, _ in pairs}
    best = None
    for value in db.scalars(select(Item.value).where(Item.knowledge_type == SEEN, Item.user_id == user.id).order_by(Item.id.desc()).limit(KEPT)):
        if value['side'] != side:
            continue
        share = len(theirs & set(value['fields'])) / len(theirs)
        if share >= .6 and (best is None or share > best[0]):
            best = (share, value)
    if best is None:
        return 0
    reader, new = field_reader.reader(), 0
    for name, ours in pairs:
        said = best[1]['words'].get(name)
        part = _part(side, ours) if ours else 'date'
        if not said or not part:
            continue
        path = understanding.path_of(name)
        (read, chance), *_ = reader.read(path, said, '', '', side)
        if understanding.same(read, part) and chance >= .85:
            continue
        called = ' '.join(field_reader.words(str(path[-1])))
        key, value = _key(side, called, said), {'side': side, 'name': str(path[-1])[:80], 'words': said, 'part': part}
        row = db.scalar(select(Item).where(Item.knowledge_type == LESSON, Item.user_id == user.id, Item.key == key).limit(1))
        if row and row.value == value:
            continue
        if row:
            row.value = value
        else:
            db.add(Item(knowledge_type=LESSON, key=key, value=value, scope='USER', user_id=user.id, confidence=1.0, source='document'))
        new += 1
    if new:
        db.commit()
        activity.step('document.lesson', f'Learned what {new} description{"" if new == 1 else "s"} of a document mean{"s" if new == 1 else ""}, from how the fields were filled')
    return new


def _names(db):
    """{(side, words of a name): what it is} for the names that live templates have for our fields, where most of them agree."""
    votes = {}
    for entry in live_templates.glossary(db):
        part = _part(entry['side'], entry['field'])
        if part:
            for name in entry['names']:
                votes.setdefault((entry['side'], '_'.join(field_reader.words(name['name']))), Counter())[part] += name['uses']
    return {key: parts.most_common(1)[0][0] for key, parts in votes.items() if key[1] and parts.most_common(1)[0][1] >= .8 * sum(parts.values())}


@traced('app.services.field_lessons.reader_for', level=10)
def reader_for(user, db):
    """The field reader with everything that was taught: a person's own lessons first, then what most people taught. Made again only when there is something new."""
    lessons = db.execute(select(func.count(Item.id), func.max(Item.id), func.max(Item.updated_at)).where(Item.knowledge_type == LESSON)).one()
    base = live_templates.base_model(db)
    mark = (*lessons, base.version if base else '')
    with _lock:
        known = _readers.get(user.id)
    if known and known[0] == mark:
        return known[1]
    found = {}
    if lessons[0]:
        for key, who, value in db.execute(select(Item.key, Item.user_id, Item.value).where(Item.knowledge_type == LESSON).order_by(Item.id.desc()).limit(TAUGHT)):
            found.setdefault(key, []).append((who, value))
    chosen = []
    for rows in found.values():
        mine = next((value for who, value in rows if who == user.id), None)
        parts = Counter(value['part'] for _, value in rows).most_common(2)
        if mine or len(parts) == 1 or parts[0][1] > parts[1][1]:
            chosen.append(mine or next(value for _, value in rows if value['part'] == parts[0][0]))
    reader = field_reader.reader().taught(list(reversed(chosen)), _names(db) if base else {})
    with _lock:
        if len(_readers) > 200:
            _readers.clear()
        _readers[user.id] = (mark, reader)
    return reader


def summary(db):
    """How many descriptions people explained by how they filled the fields."""
    return db.scalar(select(func.count(Item.id)).where(Item.knowledge_type == LESSON)) or 0
