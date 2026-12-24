"""Questions about a template, in plain words: “why is status FAILED?”, “what happens when email is missing?”, “where is msisdn used?”, “what does ?c do?”.

The answers come from running the template (app.freemarker), so they are about what it does and not about what it looks like.
"""
import re

from app.core.observability import exception_event, traced
from app.freemarker import language
from app.freemarker.explain import Story, quoted
from app.transformations import http_status
from app.transformations.template_corrections import correct_bare_references
from app.transformations.template_words import Question, Reader, find

ASKS = re.compile(r"(?i)^\s*(?:why|what(?:'s|s)?|where|which|how|who|does|do|is|are|will|would|explain|describe|tell me|show me (?:why|where|how|what)|when (?:does|do|will|is it|would)|any (?:mistakes?|problems?|errors?)|(?:check|review) (?:this|the|it|my|for)\b)")
NOT = re.compile(r'(?i)^\s*(?:can|could|would) you\b|^\s*please\b')
EXAMPLES = ('why is status FAILED?', 'what happens when email is missing?', 'where is msisdn used?', 'when does it stop?', 'is anything wrong with it?', 'what does ?c do?')
WRONG = re.compile(r"(?i)\b(?:wrong|mistakes?|problems?|issues?|errors?|bugs?|broken|valid|correct|safe|risks?|improve)\b|\b(?:not|n't|doesn't|isn't)\s+(?:it\s+)?(?:work|run)|^\s*(?:check|review)\b")
STOPS = re.compile(r'(?i)\b(?:when|why|what|how|which|where)\b.*\b(?:stops?|fails?|refuses?|rejects?|crash(?:es)?)\b|\b(?:required|mandatory|obligatory|must be (?:there|sent|given)|needed)\b')
IF = re.compile(r"(?i)^\s*(?:and\s+)?(?:what (?:happens|does it (?:do|send|write)|is sent|will (?:happen|it (?:do|send|write)))|what|how about|what about|what would (?:happen|it (?:do|send|write)))\s+(?:to it\s+)?(?:when|if|with(?:out)?)\s+(.+?)\s*$")
USED = re.compile(r"(?i)^\s*(?:where|what|which(?: output)?(?: fields?)?|does)\b.*?\b(?:(?:is|are|do(?:es)?|anything|we)\s+)?(?:(?P<a>.+?)\s+(?:used|go(?:es)?(?: to)?|sent to|end up)|(?:uses?|depends? on|reads?|needs?)\s+(?P<b>.+?))\s*$")
WHOLE = re.compile(r'(?i)^\s*(?:explain|describe|summari[sz]e|what (?:does|is|do)|how does|tell me about|show me how|tell me what)\s*(?:me\s+)?(?:how\s+)?(?:this|the|it|my|that)?\s*(?:whole\s+)?(?:template|transformation|one|side|request|response|code)?\s*(?:do(?:es)?|work(?:s)?|is|about|for|mean)?\s*$')
SMALL = {'why', 'what', 'where', 'which', 'how', 'who', 'does', 'do', 'did', 'is', 'are', 'was', 'the', 'a', 'an', 'it', 'this', 'that', 'of', 'to', 'in', 'on', 'for', 'from', 'with', 'by', 'and', 'or', 'not', 'come', 'comes', 'coming', 'made', 'filled', 'fills', 'fill', 'get', 'gets', 'its', 'value', 'field', 'output', 'input', 'show', 'shows', 'say', 'says',
         'explain', 'describe', 'tell', 'me', 'calculated', 'computed', 'decided', 'set', 'written', 'sent', 'have', 'has', 'always', 'empty', 'missing', 'there', 'when', 'if', 'used', 'about', 'template', 'be', 'you', 'we', 'i', 'can', 'worked', 'out', 'write', 'writes', 'instead', 'now', 'here'}


def is_question(text):
    text = text.strip()
    if NOT.match(text):
        return False
    return bool(ASKS.match(text)) or text.endswith('?') and not re.match(r'(?i)(?:set|send|use|remove|add|rename|make|fill)\b', text)


def story_of(part):
    return Story(correct_bare_references(part.template)[0], part.source, part.direction, part.source_format, part.target_format, part.headers, part.properties)


@traced('app.services.template_questions.answer', level=20)
def answer(part, question):
    """{'title', 'lines', 'cards', 'code'} or None when it is not clear what is asked. Raises Question when a name fits several fields."""
    text = question.strip().rstrip('?').strip().replace('’', "'")
    names = language.named(text)
    # “why is ?c used” is about the language too, and “why is status “00”” is not.
    if names and not re.match(r'(?i)\s*where\b', text):
        return _taught(language.find(text))
    story = story_of(part)
    if story.mistake:
        return _wrong(story)
    found = _changed(story, text) or _known(story, text)
    if found:
        return found
    taught = language.find(text)
    # Of a template that stops, or that gets no real input, there is only one thing to say.
    return _taught(taught) if taught else _wrong(story) if story.end() or story.broken() else None


def told(part, rows, test):
    """What only running it shows: which input the rows are made of that the table could not read, and for a template that stops, why and what puts it right."""
    code = [row for row in rows if row['kind'] == 'code' and not row.get('source_field')]
    if not code and test['status'] != 'failed':
        return None
    try:
        story = story_of(part)
        if story.mistake or not story.result.fine:
            return (story.problems() or [None])[0] if test['status'] == 'failed' else None
        for row in code[:200]:
            reads = [story.name(path) for piece, _ in story.writers(row['target_field']) for path in piece.o]
            asked = [name for line in (story.why(row['target_field'])['lines'] if not reads else ()) for name in line.get('fields') or []]
            row['reads'] = list(dict.fromkeys([*reads, *asked, *(row.get('reads') or [])]))[:8]
        return None
    except Exception as exc:  # The table is there without it.
        exception_event('app.services.template_questions.told', exc, handled=True)
        return None


def about_freemarker(question):
    """An answer to a question about the language, without a template. None when it is about something else."""
    if not is_question(question):
        return None
    if language.named(question) or re.search(r'(?i)\b(?:freemarker|ftl)\b|^\s*how (?:do|can|to|does)\b', question):
        found = language.find(question)
        return _taught(found) if found else None
    return None


def _taught(found):
    cards = found['cards']
    return {'title': cards[0]['name'] if len(cards) == 1 else 'This is how it is written' if found['code'] else 'In FreeMarker', 'lines': [], 'cards': cards, 'code': found['code']}


def _wrong(story):
    found = story.problems()
    if not found:
        return {'title': 'Nothing is wrong with it', 'lines': [{'text': 'It runs with this input, its output can be read, and no number or special character spoils it.'}, *_uncovered(story)]}
    return {'title': 'This stops it' if story.end() else f'{len(found)} {"thing is" if len(found) == 1 else "things are"} worth a look', 'lines': found}


def _uncovered(story):
    return [line for line in story.stops() if line.get('fields')]


def _known(story, text):
    given, targets = story.given(), story.fields
    if WHOLE.match(text) and not (text.split()[-1] in targets and len(text.split()) == 2):
        return {'title': 'What it does', 'lines': story.summary()}
    name = _named(text, targets, given)
    if STOPS.search(text) and not (name and re.match(r'(?i)\s*(?:why|where|how)\b', text) and not re.search(r'(?i)\b(?:it|template)\s+(?:stop|fail)', text)):
        if name and name in given and re.search(r'(?i)required|mandatory|needed|obligatory', text):
            return _if(story, {name: None}, given)
        if story.end():
            return _wrong(story)
        lines = story.stops()
        return {'title': 'With this input it works' if lines and re.match(r'(?i)\s*why', text) else 'When it stops' if lines else 'It never stops', 'lines': lines or [{'text': 'Every field that it reads can be missing, and it has no check of its own.'}]}
    if WRONG.search(text) and not name:
        return _wrong(story)
    used = USED.match(text)
    if used:
        source = _pick(used['a'] or used['b'], given, text)
        if source:
            return _uses(story, source)
    if not name:
        return None
    if name in targets and not (name in given and re.search(r'(?i)\binput\b', text)):
        said = story.why(name)
        return {**said, 'lines': said['lines'] or [{'text': 'It stands in the template as it is.'}]}
    return _uses(story, name)


def _uses(story, name):
    fills, decides = story.used(name)
    value = story.given().get(name)
    lines = []
    if fills:
        lines.append({'text': f'It fills {", ".join(story.leaf(one) for one in fills)}.', 'to': fills})
    if decides:
        lines.append({'text': f'It decides about {", ".join(story.leaf(one) for one in decides)}.', 'to': decides})
    if not lines:
        read = any(story.name(path) == name for path in story.result.asked)
        lines.append({'text': 'The template reads it, and nothing of it is sent for this input.' if read else 'The template does not use it.' if value else 'The input has no such field.'})
    without = story.with_(name, None)
    if without is not None and (fills or decides):
        lines += [{'text': 'Without it: ' + one['text'][:1].lower() + one['text'][1:], **{k: v for k, v in one.items() if k != 'text'}} for one in story.compare(without)[:3]]
    return {'title': f'Where {story.leaf(name)} is used', 'lines': lines}


# ------------------------------------------------------------------ what if

def _changed(story, text):
    """“what happens when email is missing” and “what if amount is 0 and channel is USSD”."""
    found = IF.match(text)
    if not found:
        return None
    given = story.given()
    values = {name: '' for name in given}
    said = re.sub(r"(?i)\s+(?:isn't|is not|aren't|are not)\s+(?:there|given|sent|present|in it)\b", ' is missing', found[1])
    if re.search(r'(?i)\bwithout\s+' + re.escape(found[1][:20]), text):
        said = f'{found[1]} is missing'
    both = re.fullmatch(r'(?i)(\S+)\s+and\s+(\S+)\s+are\s+(?:both\s+)?(missing|empty)', said)
    said = f'{both[1]} is {both[3]} and {both[2]} is {both[3]}' if both else said
    reader = Reader(story.fields, values, [])
    try:
        asked = reader.asking(said, text)
    except Question:
        raise
    if not asked and (bare := re.fullmatch(r'(?i)(.+?)\s+(?:is|are|=|==)\s+(.+)', said)) and (name := _pick(bare[1], story.fields, text)):
        return story.why(name)  # “what if status is FAILED” asks when that happens.
    if not asked:
        return None
    changes = {}
    for one in [asked, *asked.get('also', [])]:
        changes[one['field']] = _such(one)
        if re.search(rf'(?i)\bis empty\b', said) and one['operator'] == 'not_exists':
            changes[one['field']] = ''
    return _if(story, changes, given)


def _such(test):
    """A value for which a comparison is true. None: no value at all."""
    operator, value = test['operator'], test.get('value')
    if operator in ('not_exists', 'exists'):
        return None if operator == 'not_exists' else 'X'
    if operator in ('in', 'eq'):
        return value[0] if isinstance(value, list) else value
    if operator in ('gt', 'lt'):
        return value + (1 if operator == 'gt' else -1)
    return value if operator in ('gte', 'lte') else 'something else'


def _if(story, changes, given):
    other = story.with_all(changes)
    if other is None:
        return None
    asked = ' and '.join(f'{story.leaf(name)} is ' + ('missing' if value is None else 'empty' if value == '' else quoted(value)) for name, value in changes.items())
    if story.end():
        return {'title': f'If {asked}', 'lines': [{'text': 'It already stops with the input as it is: ' + story.end()}] if other.end() else [{'text': 'Then it works. With the input as it is, it stops.'}]}
    lines = story.compare(other)
    if not other.end():
        same = len([1 for name in story.fields if name in other.fields and other.fields[name] == story.fields[name]])
        if not lines:
            lines = [{'text': 'Nothing changes. The output stays the same.'}]
        elif same and not lines[0].get('stops'):
            lines.append({'text': f'The other {same} fields stay as they are.' if same > 1 else 'The other field stays as it is.'})
    return {'title': f'If {asked}', 'lines': lines[:40]}


# ------------------------------------------------------------------ names

def _pick(phrase, names, sentence):
    found = find(phrase, names) if phrase else []
    if len(found) > 1:
        raise Question(f'Which “{phrase.strip()}” do you mean?', found[:6], sentence.replace(phrase.strip(), '{}', 1) + '?')
    return found[0] if found else None


def _named(text, targets, given):
    """The field that a question is about: an output field first, then one of the input."""
    words = re.findall(r'[\w.@$\-]*\w', text)
    for names in (targets, given):
        for size in (3, 2, 1):
            for at in range(len(words) - size + 1):
                some = words[at:at + size]
                if any(word.lower() in SMALL for word in (some[0], some[-1])):
                    continue
                found = [name for name in find(' '.join(some), names)]
                if len(found) == 1 or len(found) > 1 and size == 1 and words[at].lower() in {name.lower() for name in names}:
                    return found[0]
                if len(found) > 1 and (len(words) < 12):
                    raise Question(f'Which “{" ".join(some)}” do you mean?', found[:6], text.replace(' '.join(some), '{}', 1) + '?')
    if re.search(r'(?i)\bhttp status\b', text) and http_status.name() in given:
        return http_status.name()
    return None
