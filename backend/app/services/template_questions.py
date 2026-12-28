"""Questions about a template, in plain words: “why is status FAILED?”, “what happens when email is missing?”, “where is msisdn used?”, “what does ?c do?”.

The answers come from running the template (app.freemarker), so they are about what it does and not about what it looks like.
"""
import re

from app.core.observability import exception_event, traced
from app.freemarker import language
from app.freemarker.explain import Story, listing, quoted
from app.services import address_work
from app.transformations import address_template, http_status
from app.transformations.address_template import PREFIX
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


FINE = {'title': 'Nothing is wrong with it', 'lines': [{'text': 'It runs with this input, its output can be read, and no number or special character spoils it.'}]}
UNSENT = 'The template reads it, and nothing of it is sent for this input.'
NOTHING = ('The template does not use it.', 'Nothing is wrong with it', 'It never stops', 'Nothing changes. The output stays the same.', UNSENT)


def is_question(text):
    text = text.strip()
    if NOT.match(text):
        return False
    return bool(ASKS.match(text)) or text.endswith('?') and not re.match(r'(?i)(?:set|send|use|remove|add|rename|make|fill)\b', text)


def story_of(part):
    return Story(correct_bare_references(part.template)[0], part.source, part.direction, part.source_format, part.target_format, part.headers, part.properties)


def _stories(part):
    """(what running the message shows, the same for the parts of the address, how much of the template stands in front of them). Either can be None."""
    there, bare = address_work.look(part), part.direction == 'REQUEST' and bool(part.url) and address_work.writes_nothing(part.template)
    if there is None:
        return story_of(part), None, ''
    asked = address_work.as_message(part, there)
    front = asked.template[:len(asked.template) - len(there.message[there.message.index('\n{'):])]
    return None if bare else story_of(part), story_of(asked), front if part.template.startswith(front) else ''


def _in_url(found, front):
    """The same words about a part of the address. It stands in a small message, and only what is in front of that, in the template, has a line and a fix there. front: that text."""
    lines, last = [], front.count('\n') + 1 if front else 0
    for line in found['lines']:
        if line['text'].endswith('the whole message is broken.') or re.search(r'the whole message is broken: ', line['text']):
            continue  # A URL has no quotes around its values.
        line = {**line, 'to': [PREFIX + name for name in line['to']]} if line.get('to') else dict(line)
        line['text'] = re.sub(r' \(line (\d+)\)', lambda m: m[0] if int(m[1]) <= last else '', line['text'])
        if line['text'].startswith('It fills '):
            line['text'] = line['text'][:-1] + ' in the URL.'
        if 'fixes' in line:
            line['fixes'] = [fix for fix in line['fixes'] if all(edit['end'] <= len(front) for edit in fix['edits'])]
        if (line.get('line') or 0) > last:
            line['line'] = None
        lines.append(line)
    return {**found, 'lines': lines} if lines or not found['lines'] else dict(FINE)


def _both(message, address):
    """One answer about the message and about the address. What one of them does not know at all is left out."""
    empty = lambda one: one is None or one['title'] in NOTHING or all(line['text'] in NOTHING for line in one['lines'])
    if empty(message) or empty(address):
        return address if empty(message) and address else message
    told = {line['text'] for line in message['lines']}
    here = [line for line in message['lines'] if line['text'] != UNSENT]
    where = lambda text: text if 'the URL' in text else f'In the URL: {text[:1].lower()}{text[1:]}'
    return {**message, 'lines': here + [{**line, 'text': where(line['text'])} for line in address['lines'] if line['text'] not in told]}


def _whole(part, message, address):
    """What a request does that has something in its address: what it calls, and what it sends."""
    there = address_work.look(part)
    filled = []
    for row in there.rows():
        name, source = row['target_field'].removeprefix(PREFIX), row['source_field']
        if row['kind'] == 'field':
            filled.append(f'{name} is our field of that name' if source == name else f'{name} is {source}')
        elif row['kind'] == 'fixed' and not row.get('check'):
            filled.append(f'{name} is always {quoted(source[1:])}')
    lines = [{'text': f'It calls {address_template.pattern(part.url, part.names)}'}] + ([{'text': f'In the URL, {listing(filled)}.'}] if filled else [])
    if message is None:
        lines.append({'text': 'It sends no message. Everything that it asks is in the URL.'})
    return {'title': 'What it does', 'lines': lines + (message['lines'] if message else address['lines'][1:])}


@traced('app.services.template_questions.answer', level=20)
def answer(part, question):
    """{'title', 'lines', 'cards', 'code'} or None when it is not clear what is asked. Raises Question when a name fits several fields."""
    text = question.strip().rstrip('?').strip().replace('’', "'")
    names = language.named(text)
    # “why is ?c used” is about the language too, and “why is status “00”” is not.
    if names and not re.match(r'(?i)\s*where\b', text):
        return _taught(language.find(text))
    story, address, front = _stories(part)
    mine = PREFIX in text  # “why is URL.accountNumber like this?”
    text = text.replace(PREFIX, '')
    for one in (story, address):
        if one and one.mistake:
            return _wrong(one) if one is story else _in_url(_wrong(one), front)
    found = (_changed(story, text) or _known(story, text)) if story and not (mine and address) else None
    if address:
        there = _changed(address, text) or _known(address, text)
        if there and WHOLE.match(text) and there['title'] == 'What it does':
            return _whole(part, found, there)
        found = _both(found, _in_url(there, front) if there else None)
    if found:
        return found
    taught = language.find(text)
    if taught:
        return _taught(taught)
    # Of a template that stops, or that gets no real input, there is only one thing to say.
    ends = next((one for one in (story, address) if one and (one.end() or one.broken())), None)
    if ends:
        return _wrong(ends) if ends is story else _in_url(_wrong(ends), front)
    # A name such as accountNumber or txn_id that is in none of it.
    name = re.search(r'\b[a-z]+(?:[A-Z][A-Za-z0-9]*|[_.][A-Za-z0-9_.]*\w)\b', text)
    return {'title': f'{name[0]} is not in it', 'lines': [{'text': f'Neither the template nor its input has a field called {name[0]}.'}]} if name else None


def told(part, rows, test):
    """What only running it shows: which input the rows are made of that the table could not read, and for a template that stops, why and what puts it right."""
    code = [row for row in rows if row['kind'] == 'code' and not row.get('source_field')]
    if not code and test['status'] != 'failed':
        return None
    try:
        message, address, front = _stories(part) if test['status'] == 'failed' else (story_of(part), None, '')
        if address and (message is None or test['error'].startswith('In the URL: ')):
            return None if address.result is None or address.result.fine else _in_url({'lines': address.problems()}, front)['lines'][0]
        story = message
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
        return {**FINE, 'lines': [*FINE['lines'], *_uncovered(story)]}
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
        lines.append({'text': UNSENT if read else 'The template does not use it.' if value else 'The input has no such field.'})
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
    return value if operator in ('gte', 'lte', 'starts') else 'something else'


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
