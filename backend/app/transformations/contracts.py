"""Which organisation contract a payload is: a lookup or a process transaction.

The match is by meaning, not exact names: every field name is reduced to a billing
concept (msisdn, mobileNumber and phone are all "phone"), and each contract type is
known by its anchor fields and the concepts it usually carries. Nothing here calls a
third-party model or service.
"""
import copy
import json
import re

from lxml import etree

from app.transformations.billing_terms import concept
from app.transformations.structure import local_name
from app.transformations.workbench import normalize

# What each contract type is known by. Anchors are field names that belong to one type only;
# concepts are billing meanings that are common in it. Weights reflect how telling each one is.
KINDS = {
    'lookup': {
        'label': 'Lookup',
        'bag': 'customerParameters',
        'anchors': {'customerparameters': 4, 'customerreferenceno': 3, 'customerreferencenumber': 3, 'lookup': 2,
                    'billerreference': 1, 'tenantid': 1, 'customerdetails': 2, 'amountdue': 2, 'outstandingbalance': 2,
                    'validation': 1, 'enquiry': 1, 'inquiry': 1},
        'concepts': {'phone': 1, 'account': 1.5, 'customer name': 1, 'amount due': 2, 'channel': .5},
    },
    'payment': {
        'label': 'Process transaction',
        'bag': 'orderDetails',
        'anchors': {'orderdetails': 4, 'payer': 2.5, 'payee': 2.5, 'txn': 1.5, 'txnamount': 2.5, 'txntype': 2,
                    'credentials': 1.5, 'payaddress': 2, 'payaddrtype': 2, 'payment': 1.5, 'items': .5, 'merchant': 1},
        'concepts': {'amount': 2, 'currency': 1, 'our reference': 1, 'partner reference': 1.5, 'token': 1.5,
                     'payment status': .5},
    },
}
OTHER = {'kind': 'other', 'label': 'Other'}
BAGS = {spec['bag'].lower(): kind for kind, spec in KINDS.items()}


def _plain(name):
    return re.sub(r'[^a-z0-9]', '', local_name(str(name)).lower())


def _walk(value, path=()):
    """Every key with its path, containers included, so anchors such as payer are seen."""
    if isinstance(value, dict):
        for key, child in value.items():
            yield path + (key,), child
            yield from _walk(child, path + (key,))
    elif isinstance(value, list):
        for child in value[:3]:
            yield from _walk(child, path)


def _read(payload, fmt):
    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            return None
        fmt = fmt or ('XML' if text.startswith('<') else 'JSON')
    try:
        value = normalize(payload, (fmt or 'JSON').upper())
    except (ValueError, TypeError, RecursionError, etree.XMLSyntaxError):
        return None
    # The gateway envelope carries the request under inputRequest.
    if isinstance(value, dict) and isinstance(value.get('inputRequest'), dict):
        value = value['inputRequest']
    return value if isinstance(value, (dict, list)) else None


def find_bag(value, bag):
    """Path to the bag (customerParameters, orderDetails) wherever it sits, any spelling of the name."""
    want = _plain(bag)
    for path, child in _walk(value):
        if _plain(path[-1]) == want:
            return path, child
    return None, None


def classify(payload, fmt=None):
    """{kind, label, confidence, signals, bag} for one payload. kind is lookup, payment or other."""
    value = _read(payload, fmt)
    if value is None:
        return {**OTHER, 'confidence': 0, 'signals': [], 'bag': None}
    scores = {kind: 0.0 for kind in KINDS}
    signals = {kind: [] for kind in KINDS}
    seen = {kind: set() for kind in KINDS}
    for path, _ in _walk(value):
        name = _plain(path[-1])
        meaning = concept(tuple(p for p in path if not isinstance(p, int)))
        for kind, spec in KINDS.items():
            if name in spec['anchors'] and name not in seen[kind]:
                seen[kind].add(name)
                scores[kind] += spec['anchors'][name]
                signals[kind].append(local_name(str(path[-1])))
            if meaning and meaning[0] in spec['concepts'] and meaning[0] not in seen[kind]:
                seen[kind].add(meaning[0])
                scores[kind] += spec['concepts'][meaning[0]]
                label = local_name(str(path[-1]))
                if label not in signals[kind]:
                    signals[kind].append(f'{label} ({meaning[0]})')
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    (best, top), (_, second) = ranked[0], ranked[1]
    if top < 2.5 or top - second < 1.5:
        return {**OTHER, 'confidence': 0, 'signals': [], 'bag': None, 'scores': {k: round(v, 1) for k, v in scores.items()}}
    spec = KINDS[best]
    path, found = find_bag(value, spec['bag'])
    bag = {'name': spec['bag'], 'present': path is not None,
           'path': '.'.join(str(p) for p in path) if path else spec['bag'],
           'fields': sorted(found) if isinstance(found, dict) else []}
    return {'kind': best, 'label': spec['label'], 'confidence': round(top / (top + second), 2),
            'signals': signals[best][:8], 'bag': bag, 'scores': {k: round(v, 1) for k, v in scores.items()}}


# Presets ---------------------------------------------------------------------------------

BUILT_IN = [
    {'id': 'lookup-user-id', 'kind': 'lookup', 'name': 'User ID', 'fields': {'user_id': '0788000000'}},
    {'id': 'lookup-account', 'kind': 'lookup', 'name': 'Account number', 'fields': {'accountNumber': '1234567890'}},
    {'id': 'lookup-meter', 'kind': 'lookup', 'name': 'Meter number', 'fields': {'meterNumber': '04123456789'}},
    {'id': 'lookup-smartcard', 'kind': 'lookup', 'name': 'Smartcard number', 'fields': {'smartcardNumber': '7012345678'}},
    {'id': 'payment-product', 'kind': 'payment', 'name': 'Product', 'fields': {'productCode': 'PRODUCT-1', 'quantity': 1, 'unitPrice': 100}},
    {'id': 'payment-bundle', 'kind': 'payment', 'name': 'Bundle', 'fields': {'bundleId': 'BUNDLE-1', 'validity': '30D'}},
    {'id': 'payment-meter', 'kind': 'payment', 'name': 'Meter and units', 'fields': {'meterNumber': '04123456789', 'units': 10}},
]


def example(name):
    """A made-up value that fits the field's meaning; never a value from a real payload."""
    meaning = (concept((name,)) or ('',))[0]
    by_meaning = {'phone': '0788000000', 'account': '1234567890', 'amount': 100, 'amount due': 100, 'currency': 'RWF',
                  'customer name': 'Demo Customer', 'our reference': 'REF-0001', 'partner reference': 'REF-0001',
                  'channel': 'USSD', 'token': '', 'payment status': 'SUCCESS'}
    if meaning in by_meaning:
        return by_meaning[meaning]
    low = _plain(name)
    if re.search(r'(qty|quantity|count|units|number of)$', low):
        return 1
    if re.search(r'(price|total|fee|charge)$', low):
        return 100
    if re.search(r'(date|time|ts)$', low):
        return '2026-01-01T00:00:00Z'
    if low.startswith(('is', 'has')):
        return True
    if re.search(r'(id|code|number|no|ref)$', low):
        return name.upper()[:12] + '-1' if len(name) < 12 else 'ID-0001'
    return ''


def learned(rows, kind=None):
    """Bag fields seen together in this owner's transformations, most used first. Field names only."""
    found = {}
    for row in rows:
        meta = row.metadata_json or {}
        if meta.get('status') == 'rejected':
            continue
        weight = 2 if row.source == 'user-feedback' else getattr(row, 'uses', 1)
        for side in ('source_paths', 'target_paths'):
            groups = {}
            for path in meta.get(side) or []:
                parts = path.split('.')
                for index, part in enumerate(parts[:-1]):
                    owner = BAGS.get(_plain(part))
                    if owner and parts[index + 1] != '*':
                        groups.setdefault(owner, set()).add(parts[index + 1])
                        break
            for owner, names in groups.items():
                key = (owner, tuple(sorted(names)))
                found[key] = found.get(key, 0) + weight
    out = []
    for (owner, names), score in sorted(found.items(), key=lambda item: (-item[1], item[0])):
        if kind and owner != kind:
            continue
        out.append({'id': 'learned-' + owner + '-' + '-'.join(names)[:80], 'kind': owner, 'learned': True,
                    'name': ', '.join(names), 'uses': score, 'fields': {n: example(n) for n in names}})
    return out[:8]


def append(payload, fmt, fields, bag, root_hint=None):
    """Add fields into the bag, creating the bag when missing. Existing fields keep their values.

    Returns (new payload text, added names, kept names, bag path). JSON keeps its key order and
    every digit of long numbers; XML keeps its declaration-free layout.
    """
    fmt = (fmt or 'JSON').upper()
    if not isinstance(fields, dict) or not fields:
        raise ValueError('The preset has no fields.')
    if fmt == 'JSON':
        try:
            value = json.loads(payload) if isinstance(payload, str) else copy.deepcopy(payload)
        except json.JSONDecodeError as exc:
            raise ValueError('Fix the JSON first: it could not be read.') from exc
        if not isinstance(value, dict):
            raise ValueError('The payload must be a JSON object.')
        holder = value['inputRequest'] if isinstance(value.get('inputRequest'), dict) else value
        path, found = find_bag(holder, bag)
        if path is None:
            holder[bag] = {}
            path, found = (bag,), holder[bag]
        if not isinstance(found, dict):
            raise ValueError(f'{".".join(map(str, path))} is not an object, so fields cannot be added to it.')
        added = [k for k in fields if k not in found]
        kept = [k for k in fields if k in found]
        for key in added:
            found[key] = copy.deepcopy(fields[key])
        return json.dumps(value, indent=2, ensure_ascii=False), added, kept, '.'.join(map(str, path))
    if fmt == 'XML':
        try:
            root = etree.fromstring(payload.strip().encode(), etree.XMLParser(resolve_entities=False, no_network=True))
        except etree.XMLSyntaxError as exc:
            raise ValueError('Fix the XML first: it could not be read.') from exc
        want = _plain(bag)
        node = next((el for el in root.iter() if isinstance(el.tag, str) and _plain(el.tag) == want), None)
        if node is None:
            node = etree.SubElement(root, bag)
        names = {etree.QName(child).localname for child in node if isinstance(child.tag, str)}
        added = [k for k in fields if k not in names]
        kept = [k for k in fields if k in names]
        for key in added:
            if not re.fullmatch(r'[A-Za-z_][\w.-]*', key):
                raise ValueError(f'{key} is not a valid XML element name.')
            child = etree.SubElement(node, key)
            value = fields[key]
            child.text = '' if value is None else str(value).lower() if isinstance(value, bool) else str(value)
        etree.indent(root, space='  ')
        path = [etree.QName(el).localname for el in reversed(list(node.iterancestors()))] + [etree.QName(node).localname]
        return etree.tostring(root, encoding='unicode'), added, kept, '.'.join(path)
    raise ValueError('Presets can be added to JSON and XML payloads.')
