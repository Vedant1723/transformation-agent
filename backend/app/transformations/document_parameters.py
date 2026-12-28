"""What an API takes in its address: the parts of the path that change, and what stands behind the question mark.

A GET has no message, so everything that it asks is in its address. The page and the builder get these parts as `parameters`, in the order of the address:
[{'name': 'accountNumber', 'in': 'path', 'example': '0411', 'description': 'Number of the customer', 'required': True, …}]
"""
import re

from app.transformations import address_template, document_curl
from app.transformations.document_address import _CHOOSER as CHOOSER, _SECRET as SECRET
from app.transformations.document_payloads import canonical, looks_failed
from app.transformations.template_reader import Unreadable

ASKS = ('GET', 'DELETE', 'HEAD')  # They send no message.
ONLY_ADDRESS = 'This API has no request message. What it asks goes into its URL.'
_EMPTY = re.compile(r'(?i)\s*(?:string|text|value|number|integer|x+|\.{2,}|…|\?|-|null|none|n/?a)?\s*')


def held(url):
    """The names of the parts of the path that change: {accountNumber} of /customers/{accountNumber}/bills."""
    try:
        return [part.key for part in address_template.read(re.sub(r'(?i)^(?:https?://[^/?#]+|\{\{?[^}]*\}\}?|<[^>]*>|\[[^\]]*\]|\$\{?\w+\}?)(?=[/:?])', '', str(url or '').replace('${', '{'))).bits if not isinstance(part, str)]
    except Unreadable:
        return []


def flat(record):
    """The fields of a message that has nothing inside of anything, else None."""
    payload = record['payload'] if record and record['format'] == 'JSON' else None
    return payload if isinstance(payload, dict) and not any(isinstance(value, (dict, list)) for value in payload.values()) else None


def of_call(method, url, request=None, body=False, command=False):
    """(the address with a holder for what changes, its parameters, the fields that it carries) of one call. request: its message or the fields of its address as an object.
    body: it is sent as a message, also with a GET. command: it was a command, so it has real values."""
    item = {'method': (method or ('POST' if request and body else 'GET')).upper(), 'url': url or '', 'carried': [], 'warnings': [], 'called': command, 'bodied': body,
            'request': {'format': 'JSON', 'payload': request, 'fields': []} if isinstance(request, dict) and request else None if not request else {'format': 'XML', 'payload': request, 'fields': []}}
    settle(item)
    sent = item['request']['payload'] if item['request'] and item['request'].get('inAddress') else None
    return item.get('templateUrl') or item['url'], item['parameters'], sent


def belong(item, tables, known):
    """The fields of an operation's tables that are parts of its address go to those: item['carried']. known: the names in the samples of both sides."""
    path, asks, taken = {canonical(name) for name in held(item['url'])}, item['method'] in ASKS, {canonical(f['name']) for f in item['carried']}
    behind = {canonical(part.key) for part in _parts(item['url']) if part.where == 'query'}
    for side in ('response', 'request'):
        fields = tables[side]
        named = [f for f in fields if canonical(f['name']) in path | behind and canonical(f['name']) not in known[side]]
        # "Returns the bills of a customer." and then a table: when nothing of it is in the answer, a GET takes it.
        if side == 'response' and asks and not tables['request'] and known['response'] and fields and not any(canonical(f['name'].split('.')[-1]) in known['response'] for f in fields):
            named = fields
        if named:
            item['carried'] += [f for f in named if canonical(f['name']) not in taken]
            taken |= {canonical(f['name']) for f in named}
            left = [f for f in fields if f not in named]
            # An answer that says the number again: without a sample, its list of fields is all there is, and it stays whole.
            tables[side] = fields if side == 'response' and left and not known['response'] else left
    if asks and item['carried'] and not (item['request'] and flat(item['request']) is None):
        # What a GET asks is shown as a message, as long as nothing else says what it looks like.
        have = {canonical(f['name']) for f in tables['request']}
        tables['request'] = [dict(f) for f in item['carried'] if canonical(f['name']) not in have] + tables['request']


def _parts(url):
    try:
        return address_template.read(str(url or '').replace('${', '{')).parts
    except Unreadable:
        return []


def _text(value):
    return '' if value is None else str(value).lower() if isinstance(value, bool) else str(value)


def answered(item):
    """{"success": false, "message": "Unauthorized"} under a DELETE is what comes back, also where it stood in place of a request."""
    sent = flat(item['request'])
    if item['method'] not in ASKS or not sent or item.get('called') or '?' in str(item['url']):
        return
    names = {canonical(name) for name in sent}
    says = isinstance(next((value for name, value in sent.items() if canonical(name) in ('success', 'error')), None), (bool, str)) and names <= {'success', 'error', 'message', 'code', 'status', 'statuscode', 'timestamp', 'path'} and len(names) > 1
    if says or not item['request'].get('sure') and sum(name.endswith('balance') for name in names) > 1:
        place = 'errorResponse' if says and looks_failed(sent, 'JSON') else 'response'
        if item.get(place) is None:
            item[place] = item['request']
        item['request'] = None


def settle(item):
    """The parameters of a whole operation, and its address with a place for each of them: item['parameters'] and item['templateUrl']."""
    answered(item)
    carried, called, bodied = item.pop('carried', None) or [], item.pop('called', False), item.pop('bodied', False)
    item['parameters'] = []
    asks = item['method'] in ASKS
    url = str(item['url'] if asks else item.get('templateUrl') or item['url'] or '').replace('${', '{')
    try:
        address = address_template.read(url)
    except Unreadable:
        return
    sent, listed = flat(item['request']), {canonical(field['name']) for field in carried}
    # Nothing but the address: a GET, and a POST whose fields are all parameters of its address.
    only = not bodied and (asks or bool(listed)) and (item['request'] is None or sent is not None and (asks or {canonical(name) for name in sent} <= listed))
    told = {}
    for field in [*carried, *((item['request'] or {}).get('fields') or [] if only else [])]:
        told.setdefault(canonical(field['name']), field)
    if called and only and not any(part.where == 'path' for part in address.parts) and (written := document_curl.written_id(url)):
        # A command has a real value where the address of the API has a place for one.
        name, value = next(iter(written.items()))
        head, mark, rest = url.partition('?')
        place, slash, tail = head.rpartition('/' + value)
        if slash and tail[:1] in ('', '/'):
            url = f'{place}/{{{name}}}{tail}{mark}{rest}'
            address = address_template.read(url)
            told.setdefault(canonical(name), {'name': name, 'example': value})
    found, seen = [], set()

    def add(name, where, example=''):
        field = told.get(canonical(name)) or {}
        value = (sent or {}).get(name) if only else None
        shown = example or ('' if item['request'] and item['request'].get('built') and value in (0, False) else _text(value))  # 0 and false of a table are nobody's values.
        shown = '' if SECRET.search(name) else shown or _text(field.get('example'))  # A key is not taken out of a document.
        seen.add(canonical(name))
        found.append({'name': name, 'in': where, 'example': '' if _EMPTY.fullmatch(shown) else shown, **{key: field[key] for key in ('description', 'type', 'required', 'length', 'min_length', 'max_length', 'min', 'max', 'enum', 'evidence') if field.get(key) is not None}})
        if where == 'path':
            found[-1]['required'] = True
    behind = []
    for part in address.parts:
        if part.where == 'site':
            continue  # The host is the same in every call. What it is has to be asked, and is said elsewhere.
        add(part.key, part.where, '' if part.open else address_template.plain(part.code))
        if part.where == 'query':
            behind.append(part)
    more = [field['name'] for field in carried if canonical(field['name']) not in seen] + ([name for name in sent if canonical(name) not in seen] if only and sent else [])
    for name in dict.fromkeys(more):
        if re.fullmatch(r'[\w.\[\]@$:-]{1,80}', name) and canonical(name) not in seen:
            add(name, 'query')
            address.query.append(address_template.Part(name, 'query', raw=name, holder='{' + name + '}'))
    if not found:
        return
    item['parameters'] = found
    for part in behind:
        # "?action=validate" and "&channel=airtel" are the same in every call. The number of one example is not.
        if part.open or SECRET.search(part.key) or re.search(r'\d', part.code) and not CHOOSER.fullmatch(part.key):
            part.code, part.holder = '', '{' + part.key + '}'
    whole = address_template.write(address)
    if whole != item.get('url') or item.get('templateUrl'):
        item['templateUrl'] = whole
    if only:
        names = {canonical(one['name']) for one in found}
        if item['request'] is None:
            item['request'] = {'format': 'JSON', 'payload': {one['name']: one['example'] for one in found}, 'page': item.get('page'), 'fields': [], 'built': True}
        else:
            missing = {one['name']: one['example'] for one in found if canonical(one['name']) not in {canonical(name) for name in sent}}
            item['request']['payload'] = {**missing, **sent}
            item['request']['fields'] = [{**{key: value for key, value in one.items() if key not in ('in', 'example') or key == 'example' and value}, 'path': one['name']} for one in found if one['name'] in missing and one.get('description')] + list(item['request'].get('fields') or [])
        item['request']['inAddress'] = names >= {canonical(name) for name in item['request']['payload']}
        item['warnings'] = [one for one in item['warnings'] if not one.startswith('No request sample was found') and one != ONLY_ADDRESS] + [ONLY_ADDRESS]
