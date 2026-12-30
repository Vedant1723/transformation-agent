"""What the names of a partner's request leave open, settled with what its document says about the fields.

First the description of a field: "Number printed on the meter" is the account, whatever the field is called. Then what every request of its kind
has: one that asks about a customer says which one. What only the customer can know, such as the package that is bought, is added to our
request, where it keeps such things: a constant from the document's example would be wrong for everybody else.
"""
import copy
import re

from app.transformations import billing_terms, contracts, document_formats, iso20022, matching, roles
from app.transformations.document_payloads import canonical
from app.transformations.workbench import leaves

# What a request of ours cannot do without.
KEY = {'LookupDetails': 'account', 'AccountStatus': 'account', 'ProcessTxn': 'account', 'TxnStatus': 'reference'}
IDENTIFIES = 'Nothing else in the request says which one it is about'
# What belongs to the account and not to the person, where our request has an object for each.
OF_ACCOUNT = {'product', 'branch', 'currency', 'type', 'package', 'plan', 'tariff', 'scheme', 'class', 'category', 'deposit', 'limit'}


# Alone they do not say of what.
VAGUE = {'line', 'city', 'code', 'number', 'name', 'value', 'id', 'type', 'date', 'country', 'street', 'state', 'zip', 'status', 'reference', '1', '2'}
EXAMPLE = 'This is the value of the example. Enter the one that the partner gave you'


# With one of these in its name a field says who calls or how, the same in every call. The customer cannot know it.
CALLS = {'token', 'key', 'password', 'secret', 'signature', 'hash', 'partner', 'vendor', 'institution', 'agent', 'client', 'terminal', 'source', 'callback', 'url', 'webhook', 'gateway', 'aggregator', 'application', 'app', 'system', 'originator', 'initiator', 'reseller'}
LOGIN = {'auth', 'authentication', 'authorization', 'credential', 'credentials', 'security', 'login', 'access'}
ALWAYS = {'action', 'command', 'operation', 'function', 'method', 'version', 'language', 'format', 'encoding', 'mode', 'channel', 'network', 'operator', 'provider', 'telco', 'mno'}
WHO_CALLS = 'This says who calls the partner. It gives you the value once, and it is the same for every customer'
SAME = 'The same in every call, but the document does not say what it is'
WALLET = re.compile(r'(?i)airtel|mobile|momo|wallet')


def open_one(row):
    return not row.get('source_field') and not row.get('fixed') and not row.get('rule')


def in_list(name):
    return any(part.isdigit() for part in name.split('.'))


def _holders(ours):
    """{part: our field that holds it}: the one that is known best for it."""
    found = {}
    for path, value in leaves(ours):
        part, sure = roles.role(path, value)
        if part and sure and not any(isinstance(p, int) for p in path):
            order = (billing_terms.concept(path) or ('', 99))[1]
            if part not in found or order < found[part][0]:
                found[part] = (order, '.'.join(map(str, path)))
    return {part: name for part, (_, name) in found.items()}


def _name(leaf):
    """The partner's name for a field, written the way our own fields are: PackageCode and package_code are packageCode."""
    words = re.findall(r'[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+', re.sub(r'\{[^}]*\}', '', str(leaf)))
    return (words[0].lower() + ''.join(w[:1].upper() + w[1:].lower() if w.isupper() else w[:1].upper() + w[1:] for w in words[1:])) if words and not words[0].isdigit() else str(leaf)


def _example(name, rule=None, number=False):
    """A value to try the template with, when the document shows none: one that its field table allows."""
    allowed = getattr(rule, 'enum', None)
    if allowed:
        return allowed[0]
    if number:
        return 1
    return contracts.example(name) or 'DEMO'


def _filled(node, name=''):
    """A list of the partner with something in every field, only items that are built like the first, and no object or list that shows no field."""
    if isinstance(node, dict):
        return {key: value for key, inner in node.items() if (value := _filled(inner, key)) not in ({}, [])}
    if isinstance(node, list):
        shape = lambda one: {key: type(value) for key, value in one.items()} if isinstance(one, dict) else type(one)
        return [value for one in node[:2] if shape(one) == shape(node[0]) and (value := _filled(one, name)) not in ({}, [])]
    return _example(name) if node in ('', None) else node


def _place(ours, parts, preset='', known=None):
    """The object of our request that takes a field nobody planned for: orderDetails, customerParameters, or whom it is about. () is the top.
    known: remembers which contract our request is. That stays the same, however many fields are added to it."""
    known = {} if known is None else known
    contract = known['contract'] = known.get('contract') or contracts.classify(ours, 'JSON')
    if contract['bag']:
        path, _ = contracts.find_bag(ours, contract['bag']['name'])
        if path:
            return tuple(path)
    if KEY.get(preset) == 'reference':
        return ()
    same = next((part for part in map(str, parts[:-1]) if isinstance(ours.get(part), dict)), None)
    order = (same,) if same else ('account', 'customer') if set(roles.words(parts[-1])) & OF_ACCOUNT else ('customer', 'account')
    return next(((name,) for name in order if isinstance(ours.get(name), dict)), ())


def _called(parts):
    """Names for a field in our request, the best one first. "line1" alone says nothing, so it is addressLine1."""
    meant = iso20022.called(parts)
    if meant:
        return (meant, _name(parts[-1]))
    alone, inside = _name(parts[-1]), _name('_'.join(str(p) for p in parts[-2:]))
    around = set(roles.words(parts[-2])) if len(parts) > 1 else set()
    vague = set(roles.words(parts[-1])) <= VAGUE and around and not around & {'customer', 'account', 'request', 'body', 'header', 'data', 'payload', 'payment', 'transaction'}
    return (inside, alone) if vague else (alone, inside)


PLACE_IN_LIST = {'seq', 'sequence', 'position', 'line', 'index', 'row', 'order'}  # Which entry it is, and not how many of something.


def _is_payment(name, senses):
    """Is each item of this list a payment? A partner that takes several at once gets ours as the only one. Its lines of an order are another thing."""
    parts = {sense.part for field, sense in senses.items() if sense.chance >= .6 and field.startswith(f'{name}.0.') and not (sense.part == 'count' and set(roles.words(_leaf(field))) & PLACE_IN_LIST) and not re.search(r'\.\d+\.', field[len(name) + 3:])}
    who = parts & {'account', 'reference', 'phone', 'receiver phone'} or any(sense.part == 'customer name' and sense.told and sense.chance >= .6 for field, sense in senses.items() if field.startswith(f'{name}.0.'))
    return 'amount' in parts and bool(who) and 'count' not in parts and not (
        {sense.part for field, sense in senses.items() if sense.chance >= .6 and '.0.' not in field} >= {'amount', 'account'})


def with_lists(ours, partner, fmt, senses=None):
    """(our request, the paths that were added): lists that the partner needs, such as the products of an order, where ours has none."""
    if fmt != 'JSON' or not isinstance(partner, dict):
        return ours, []
    ours, added = copy.deepcopy(ours), []
    inside = {canonical(str(path[-1])) for path, _ in leaves(ours) if any(isinstance(p, int) for p in path)}
    for name, value in partner.items():
        if isinstance(value, list) and value and all(isinstance(one, dict) for one in value) and not _is_payment(name, senses or {}) and not inside & {canonical(str(key)) for key in value[0]}:
            shown = _filled(value)
            where = shown and _add(ours, _place(ours, (name,)), _name(name), shown)
            if where:
                added.append(where)
    return ours, added


def _add(ours, place, name, value):
    """Our request with one more field in it, and the path of the field."""
    node = ours
    for part in place:
        node = node.setdefault(part, {})
    if name in node and node[name] != value:
        return None
    node[name] = value
    return '.'.join((*place, name))


def add(ours, name, value):
    """Puts a field that a template of this kind reads into our request, by its whole name."""
    *place, leaf = name.split('.')
    return _add(ours, place, leaf, value)


def _leaf(name):
    return re.sub(r'\{[^}]*\}', '', name).split('.')[-1]


def _of_every_call(name, row, rule, text, number=False):
    """Is this no question for the customer: the time of the message, who calls, or how it is paid? Then the row says so. Only for a field without an example."""
    words = set(roles.words(_leaf(name)))
    if words <= {'time', 'date', 'request', 'message', 'transaction', 'sent', 'created', 'at'} and words & {'time', 'date', 'sent'}:
        pattern = document_formats.date_pattern(text)
        row.update(source_field='@now:' + (pattern or ('epoch milliseconds' if number else "yyyy-MM-dd'T'HH:mm:ss")), reason=matching.SENT_AT, confidence=.8, check=not pattern)
    elif words & ALWAYS or 'payment' in words and 'type' in words:
        ours = [one for one in getattr(rule, 'enum', None) or [] if WALLET.search(one)]
        row.update(reason='Paid with mobile money: the document has this value for it' if ours else SAME, check=True, **({'source_field': f'={ours[0]}'} if ours else {}))
    elif words & CALLS and not words & {'customer', 'account', 'subscriber', 'payer'}:
        row.update(reason=WHO_CALLS, check=True)
    else:
        return False
    row.pop('suggestions', None)
    return True


def fill(rows, ours, fields, values, preset, said=(), made=(), asked=None, reads=None, meaning=None, looked_up=(), given=()):
    """(our request, the paths that were added to it). rows are changed in place.

    rows: {partner field: mapping row} of the first matching; fields: the partner's field table; values: its sample; said: what the plan is sure of;
    made: the fields whose value in the sample is nobody's, such as 0 for "a number"; asked: {partner field: what it is} for what nothing of ours can be, by its description;
    reads: {partner field: what it is} where the description leaves no doubt; meaning: fills rows that are still open by what they mean, before anything is added to our request.
    looked_up: names that another API of the document gives, such as projectId: what stands there is nothing of ours.
    given: names of numbers that the partner gave this payment when it was made, such as referenceCode. Our own number is never one of them."""
    looked_up = {*looked_up, *given}
    asked, reads = asked or {}, reads or {}
    ours, added = copy.deepcopy(ours), []
    described, rules = {f.path: f.description or '' for f in fields if f.path}, {f.path: f for f in fields if f.path}
    number = {name for name, value in values.items() if isinstance(value, (int, float)) and not isinstance(value, bool)} | {name for name, rule in rules.items() if rule.type == 'number'}
    values = {name: '' if name in made and not isinstance(value, bool) else value for name, value in values.items()}
    shown = lambda name, called: _example(called, rules.get(name), name in number) if values.get(name) in ('', None) else values[name]
    path_of = lambda name: tuple(int(p) if p.isdigit() else p for p in re.sub(r'\{[^}]*\}', '', name).split('.'))
    part_of = lambda name: roles.role(path_of(name), values.get(name))
    holders, before = _holders(ours), set()
    taken = lambda source: any(row.get('source_field') == source and not row.get('check') for row in rows.values())

    def give(name, source, reason, check=False):
        rows[name].update(source_field=source, reason=reason, confidence=.75 if check else .9, check=check)
        for key in ('suggestions', 'fixed'):
            rows[name].pop(key, None)

    if KEY.get(preset) != 'reference':
        for name, row in rows.items():
            if name not in said and (part_of(row['source_field'])[0] if row.get('source_field') else part_of(name)[0]) == 'reference' and billing_terms.from_before(described.get(name)):
                row.update(source_field='', check=True)  # The partner gave us this one in an earlier answer.
                row.pop('fixed', None)
                before.add(name)
    for name, row in rows.items():
        if _leaf(name) in looked_up and name not in said and (not row.get('source_field') or _leaf(name) in given or row.get('check') and part_of(row['source_field'])[0] in ('reference', 'account', 'biller code', '')):
            row.update(source_field='', check=True)
            row.pop('fixed', None)
            before.add(name)
    telling = lambda name: canonical(described.get(name) or '') not in ('', canonical(_leaf(name)))  # "Meter number" for meterNumber says nothing more.
    for name, row in rows.items():
        if name in said or name in before or name in asked or not telling(name) or isinstance(values.get(name), bool) or in_list(name) or row.get('rule') or not (open_one(row) or row.get('fixed') or row.get('check')) or matching.SECRETS.search(name.split('.')[-1]):
            continue
        part, sure = roles.by_description(described[name]) if not set(roles.words(_leaf(name))) & {'type', 'mode', 'kind'} else ('', False)
        quoted = f'The document says: “{described[name].strip().rstrip(".")[:120]}”'
        if not sure or reads.get(name) and reads[name] != part:
            continue
        if row.get('source_field') in holders.values() and holders.get(part) == row['source_field']:
            give(name, row['source_field'], quoted)
        elif part in holders and not taken(holders[part]):
            give(name, holders[part], quoted)
    # One of its kind is missing: it is the field that nothing else explains.
    key = KEY.get(preset)
    if key and holders.get(key) not in {row.get('source_field') for row in rows.values()} and not any(part_of(name)[0] == 'phone' and rows[name].get('source_field') for name in rows):
        named = lambda name: set(roles.words(path_of(name)[-1]))
        secret = any(matching.SECRETS.search(name.split('.')[-1]) or named(name) & roles.SECRET_WORDS for name in rows)
        # Who calls has something to prove it. A login without that is the one of the customer.
        logins = [name for name, row in rows.items() if name not in said and not secret and (row.get('fixed') or open_one(row)) and named(name) & {'login', 'user', 'username'}]
        left = logins if len(logins) == 1 else [
            name for name, row in rows.items() if name not in said and name not in asked and not (iso20022.called(path_of(name)) in iso20022.PARTIES) and not in_list(name) and not isinstance(values.get(name), bool) and open_one(row) and part_of(name)[0] in ('', key) and not (isinstance(values.get(name), (int, float)) and values[name] < 1000) and ' ' not in str(values.get(name) or '').strip()
            and not named(name) & (roles.NO_ID | roles.SECRET_WORDS | CALLS | {'date', 'from', 'to'}) and not matching.SECRETS.search(name.split('.')[-1]) and not (name in number and re.search(r'[^s]s$', _leaf(name)))]
        if len(left) == 1:
            if key not in holders and key == 'account':
                where = _add(ours, _place(ours, ('accountNumber',), preset), 'accountNumber', shown(left[0], 'accountNumber'))
                if where:
                    holders[key] = where
                    added.append(where)
            if key in holders:
                give(left[0], holders[key], IDENTIFIES, len(rows) > 1)
    if meaning:
        meaning({name: row for name, row in rows.items() if open_one(row) and name not in said and name not in before and not matching.SECRETS.search(name.split('.')[-1])})
    # What nobody but the customer knows.
    contract = {}
    for name, row in rows.items():
        twice = row.get('check') and part_of(row.get('source_field') or '')[0] == 'account' and taken(row['source_field'])  # A bill beside its customer.
        if name in said or not (open_one(row) or twice) or in_list(name) or matching.SECRETS.search(name.split('.')[-1]) or isinstance(values.get(name), (dict, list)):
            continue
        parts = path_of(name)
        if len(parts) > 1 and set(roles.words(parts[-1])) <= roles.SECRET_WORDS and set(roles.words(parts[-2])) & LOGIN or roles.by_name(parts)[0] == 'own account':
            continue  # auth.pass, and the account of ours that is debited: the customer cannot know either.
        if name in number and not described.get(name) and open_one(row) and set(roles.words(parts[-1])) == {'id'} and any(part_of(row_.get('source_field') or '')[0] == 'reference' for row_ in rows.values()):
            give(name, '@now:epoch milliseconds', 'It takes a number, and our reference is sent already. So every request gets a new one', True)  # "id": 1 of JSON-RPC
            continue
        searched = preset == 'LookupDetails' and set(roles.words(parts[-1])) == {'date'}  # The date of a journey, and not of the message.
        if name not in asked and not values.get(name) and not twice and not searched and _of_every_call(name, row, rules.get(name), described.get(name), name in number):
            continue
        own = ('accountNumber',) if asked.get(name) == 'account' and [one for one in asked if asked[one] == 'account'] == [name] else ()
        names = _called(parts)
        if len(parts) > 1 and any(other != name and canonical(_leaf(other)) == canonical(_leaf(name)) for other in rows):
            names = names if canonical(names[0]) != canonical(_leaf(name)) else names[::-1]  # The document of the sender, and the one of the receiver.
        for called in (*own, *names):
            where = _add(ours, _place(ours, parts, preset, contract), called, shown(name, called))
            if where and called in own:
                added.append(where)
                give(name, where, f'The document says: “{described[name].strip().rstrip(".")[:120]}”', False)
                break
            if where:
                added.append(where)
                give(name, where, f'Another API of this document gives {_leaf(name)}, and nothing that we send is it. So {where} was added to our request' if _leaf(name) in looked_up else
                     f'The document says: “{described[name].strip().rstrip(".")[:120]}”. So {where} was added to our request' if name in before or billing_terms.from_before(described.get(name)) else
                     f'{where} was added to our request: the partner needs it, and nothing that we send is like it', True)
                break
    for name, row in rows.items():
        named, value = set(roles.words(path_of(name)[-1])), str(values.get(name) or '')
        if name not in said and row.get('fixed') and not row.get('check') and value and 'airtel' not in value.lower() and (
                re.match(r'https?://', value) or named & {'code', 'id', 'vendor', 'partner', 'institution', 'agent', 'client', 'merchant', 'login', 'user', 'username'} and not named & {'type', 'mode', 'currency', 'country', 'channel'}):
            row.update(check=True, reason=EXAMPLE)
        elif preset == 'LookupDetails' and str(row.get('source_field')).startswith('@now') and named == {'date'}:
            row.update(check=True)  # In a search, the date may be the one that is looked for.
    return ours, added
