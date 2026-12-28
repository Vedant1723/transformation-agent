"""The address of a flow template on the page: its parts are rows of the request, called URL.accountNumber, and are changed the way the fields of the message are.

The text of the address is the only state, as the template is for the message. See app/transformations/address_template.py for how it is taken apart.
"""
import json
import re

from app.transformations import address_template
from app.transformations.address_template import PREFIX, NotThere
from app.transformations.template_edit import Cannot, Editor
from app.transformations.template_outline import describe, outline
from app.transformations.template_reader import Unreadable

OPEN = 'Nothing fills this part of the URL yet'


def is_part(name):
    return str(name or '').startswith(PREFIX)


class Look:
    """An address with something in it to look at. editor: its parts as a small message, ready to be changed."""

    def __init__(self, url, given, source_format='JSON', names=()):
        self.url, self.address = url, address_template.read(url, names)
        self.message = address_template.message(self.address)
        self.editor = Editor(self.message, 'REQUEST', source_format, 'JSON', given, {})

    def rows(self):
        found = describe(self.editor.now, self.editor.own_name)
        parts = {part.key: part for part in self.address.parts}
        for row in found:
            part = parts.get(row['target_field'])
            row.update(target_field=PREFIX + row['target_field'], line=None, where=part.where if part else 'query')
            if part and part.open:
                row.update(kind='fixed', source_field='=', check=True, reason=OPEN, confidence=0)
        return found

    def changed(self):
        """(the address after the changes that were made with the editor, what the parts of its path are called)."""
        after = address_template.with_message(self.address, self.editor.template)
        return (address_template.write(after) if self.editor.template != self.message else self.url), after.names


def look(part, given=None):
    """The address of a part, or None when nothing in it changes and it has no parameters."""
    url = part.url if part.direction == 'REQUEST' else ''
    if not url or not re.search(r'[?{<$:\[%]', url.partition('://')[2] or url):
        return None
    try:
        there = Look(url, given or {}, part.source_format, part.names)
    except Unreadable:
        return None
    return there if there.address.parts else None


def retyped(part, typed, given):
    """The part with another address, as a person wrote it: with {accountNumber} for what is filled at run time, or with {orderDetails.accountNumber} for one of our fields."""
    typed = typed.strip()
    try:
        url, names = address_template.retyped(part.url, typed, part.names) if part.url and '<#' not in typed and '${' not in typed else (typed, [])
    except Unreadable as exc:
        raise Cannot(str(exc)[:1].upper() + str(exc)[1:] + '.') from exc
    whole = filled(url, given)
    return part.model_copy(update={'url': whole, 'names': names if whole == url else []})


def broken(part):
    """Why an address cannot be read, ''. It is a template of its own, so it can have a mistake of its own."""
    try:
        address_template.read(part.url)
    except Unreadable as exc:
        return str(exc)[:1].upper() + str(exc)[1:] + '.'
    return ''


def writes_nothing(template):
    """A request without a message: its template only sets things up, or checks what comes in."""
    try:
        now = outline(template, 'REQUEST', 'JSON')
    except Unreadable:
        return not re.sub(r'<#--[\s\S]*?-->|<[/]?#(?:[^>"\']|"[^"]*"|\'[^\']*\')*>|\s', '', template or '')
    return not now.rows and not now.holders and not re.sub(r'<#--[\s\S]*?-->', '', template[now.begin:]).strip()


def whole(template, message):
    """The checks of a request that has no message, together with the parts of its address as one: what is run to see whether both work."""
    start = message.index('\n{')
    return template.rstrip() + message[start:] if re.search(r'<#assign\s+body\b', template or '') else message


def alone(part, there):
    """Only the parts of an address, as a request of their own. back() puts them into the address again."""
    return part.model_copy(update={'template': there.message, 'target_format': 'JSON', 'target': '', 'url': '', 'names': [], 'notes': {}})


def back(part, there, message):
    """The part with its address as this message has the parts of it."""
    try:
        after = address_template.with_message(there.address, message)
    except NotThere as exc:
        raise Cannot(str(exc)) from exc
    return part.model_copy(update={'url': address_template.write(after) if message != there.message else part.url, 'names': after.names})


def unfilled(part):
    """The parts of an address that nothing fills yet."""
    there = look(part)
    return [one.holder or one.raw for one in there.address.parts if one.open] if there else []


def as_message(part, there):
    """The parts of an address as a request of their own, behind the settings and the checks of the template. Its sample has the fixed values, which are those of this partner."""
    template = part.template
    try:
        front = template if writes_nothing(template) else checks_of(template)
        text = whole(front, there.message)
        outline(text, 'REQUEST', 'JSON')
    except Unreadable:
        text = there.message
    fixed = {one.key: address_template.plain(one.code) for one in there.address.parts if one.code and not address_template.is_code(one.code)}
    return part.model_copy(update={'template': text, 'target_format': 'JSON', 'target': json.dumps(fixed, ensure_ascii=False) if fixed else '', 'url': '', 'names': [], 'notes': {}})


def apply(there, items):
    """Make these changes: (the address, the names of the parts of its path). Raises Cannot with the reason when one does not fit an address."""
    fixed = {part.key for part in there.address.parts if part.where != 'query'}
    for item in items:
        plain = {key: value[len(PREFIX):] if key in ('target', 'add') and is_part(value) else value for key, value in item.items()}
        if 'each' in plain or '[' in str(plain.get('add') or '') and re.search(r'\[\d*\]\.', plain['add']):
            raise Cannot('A URL has no lists.')
        in_path = plain.get('target') in fixed
        if in_path and plain.get('rename'):
            raise Cannot('A part of the path has no name of its own that is sent. Change the URL instead.')
        there.editor.apply(plain)
        if in_path and 'source' in plain and 'absent' not in plain and (row := next((one for one in describe(there.editor.now, there.editor.own_name) if one['target_field'] == plain['target']), None)) and row.get('absent') == '':
            # Without a value the path would lead somewhere else, so nothing is called then.
            there.editor.apply({'target': plain['target'], 'absent': None})
            there.editor.said.pop()
    # A parameter without a value is not sent at all, with its name.
    there.editor.said[:] = [re.sub(r' is empty when (.+ is missing)$', r' is left out when \1', said) for said in there.editor.said]
    try:
        return there.changed()
    except NotThere as exc:
        raise Cannot(str(exc)) from exc


def built(url, template):
    """(an address with its parts filled as in the message that was generated for them, what the parts of its path are called)."""
    made = address_template.with_message(address_template.read(url), template)
    return address_template.write(made), made.names


def joined(asked, body, url):
    """One request for the parts of an address and a message, each generated on its own. asked: the part for the address, as a message. body: the part for the message, None without one."""
    address, names = built(url, asked.template)
    notes = {PREFIX + name: note for name, note in asked.notes.items()}
    if body is None:
        return asked.model_copy(update={'template': checks_of(asked.template), 'target': '', 'url': address, 'names': names, 'notes': notes})
    return body.model_copy(update={'source': asked.source, 'url': address, 'names': names, 'notes': {**notes, **body.notes}})


def checks_of(template):
    """What stands in front of a generated message: its settings and its checks, without the message."""
    return template[:outline(template, 'REQUEST', 'JSON').begin].rstrip() + '\n'


def called(part):
    """(the whole address for the sample of this part, why there is none)."""
    return address_template.called(part.url, part.source, part.source_format, part.headers, part.properties)


def filled(url, given):
    """What a person typed, with FreeMarker for every {field} that is one of ours: …/customers/{orderDetails.accountNumber}."""
    try:
        address = address_template.read(url)
        parts = {part.key: part.holder.strip('{}<>[]:$ ') for part in address.parts if part.open and part.holder}
        known = {key: name for key, name in parts.items() if name in given}
        if not known:
            return url
        there = Look(url, given)
        return apply(there, [{'target': key, 'source': name} for key, name in known.items()])[0]
    except (Unreadable, Cannot, ValueError):
        return url

