"""Made-up sample values that look like a payment in that country, for templates that are live without a sample of their own.

generate_payload finds the fields a template reads and calls their values DEMO_msisdn and DEMO_ref. That tells fields apart, which is what tests
need. Someone who looks at a template sees more in a phone number, the currency of the country and the time of today, so here every field gets
what it would hold. Values that the template compares with, such as a result code of 00, stay as they were found.
"""
import json
import re
from datetime import datetime, timedelta, timezone

from lxml import etree

from app.biller_ai import countries, records
from app.transformations import roles
from app.transformations.meaning import words
from app.transformations.payload_generator import generate_payload

# A phone number of the country as people write it there. The zeros say that it is nobody's.
PHONES = {'CD': '0990000000', 'CG': '055000000', 'GA': '074000000', 'KE': '0733000000', 'MG': '0330000000', 'MW': '0990000000', 'NE': '96000000', 'NG': '08020000000', 'RW': '0730000000', 'SC': '2700000', 'TD': '66000000', 'TZ': '0780000000', 'UG': '0750000000', 'ZM': '0970000000'}
# What a field is when it plays no part in the payment itself: the words of its name, and what it holds. The first that fits counts.
OTHERS = [
    ({'message', 'description', 'text', 'reason', 'narration', 'detail', 'remark'}, 'Successful', 'Bill payment'), ({'token', 'voucher'}, '4412-8890-1123-5567-0912', 'demo-token'), ({'unit'}, '42.5', '1'), ({'balance', 'due', 'outstanding'}, '250.00', '250.00'),
    ({'email'}, 'jane.doe@example.com', 'jane.doe@example.com'), ({'language', 'locale'}, 'en', 'en'), ({'version'}, '1.0', '1.0'), ({'quantity', 'count'}, '1', '1'), ({'city', 'town', 'district', 'region'}, 'Central', 'Central'), ({'address', 'street'}, '12 Market Street', '12 Market Street'),
    ({'status', 'outcome', 'success'}, 'SUCCESS', 'ACTIVE'), ({'terminal'}, 'TERM-01', 'TERM-01'), ({'branch', 'outlet', 'store', 'shop'}, 'BRANCH-01', 'BRANCH-01'), ({'type', 'category', 'service', 'product', 'package', 'plan', 'bundle', 'method', 'mode'}, 'STANDARD', 'STANDARD'),
    ({'result', 'code', 'error'}, '00', 'CODE-01'), ({'id', 'number', 'reference', 'serial'}, '100200300', '100200300'), ({'name'}, 'Jane Doe', 'Jane Doe'),
]

# Textual ISO 8583: what the numbered fields hold that every bill payment has.
ISO = {'2': '5550001112', '3': '000000', '4': '000000150000', '11': '000123', '32': '100200', '39': '00', '41': 'TERM0001', '42': 'BILLER000000001', '43': 'Airtime and bills'}


class _Maker:
    def __init__(self, opco, direction, template, now=None):
        self.opco, self.direction, self.template = opco if opco in countries.OPCOS else '', direction, template
        self.now, self.references = now or datetime.now(timezone.utc), {}

    def phone(self, leaf):
        number = PHONES.get(self.opco, '0700000000')
        code = countries.FACTS[self.opco][0] if self.opco else '\0'
        # +254${msisdn} puts the country before it, so it is written without the zero.
        return number.lstrip('0') if re.search(rf'{code}\s*"?\s*\+?\s*\$?\{{?[\w.]*\b{re.escape(leaf)}\s*[}})!"+]', self.template) else number

    def moment(self, leaf, mine, later):
        if re.fullmatch(r'\d+', leaf):  # ISO 8583
            return self.now.strftime({'7': '%m%d101500', '12': '101500', '13': '%m%d'}.get(leaf, '%m%d'))
        if 'birth' in mine:
            return '1990-05-14'
        return (self.now + timedelta(days=10)).strftime('%Y-%m-%d') if later else self.now.strftime('%Y-%m-%dT10:15:00Z')

    def value(self, path, value):
        """What this field would hold, or the value it has when that says more."""
        leaf = str(next((p for p in reversed(path) if not isinstance(p, int)), ''))
        name = leaf.lstrip('@')
        part, mine = roles.role(path, '')[0], set(words(name))
        if value == 10 and not isinstance(value, bool) or value == '10':
            return type(value)(500) if part == 'amount' else value  # From a thousand on, FreeMarker writes a number as 1,500.
        if not isinstance(value, str) or value != 'DEMO_' + leaf:
            return value
        if name in ISO:
            return ISO[name]
        if records.secret(name) and self.direction == 'REQUEST':
            return 'demo-key'
        country = self.opco and countries.OPCOS[self.opco]
        if part == 'phone':
            return self.phone(name)
        if part == 'currency':
            return (countries.FACTS[self.opco][3] if name.isdigit() or mine & {'number', 'numeric'} else country[1]) if country else 'USD'
        if part in ('date', 'other date'):
            return self.moment(name, mine, part == 'other date')
        if part == 'reference' or not part and 'reference' in mine:
            at = self.references.setdefault(tuple(path), len(self.references) + 1)
            return f"{self.now:%y%j}{at:07d}" if name.isdigit() else f"{'TXN' if self.direction == 'REQUEST' else 'RCP'}{self.now:%y%m%d}{at:03d}"
        if part == 'part of a name':
            return 'Doe' if mine & {'last', 'surname'} else 'Jane'
        if mine & {'country'} and country:
            return self.opco
        fixed = {'amount': '1500', 'account': '5550001112', 'own account': '9990001112', 'customer name': 'Jane Doe', 'note': 'Bill payment', 'channel': 'MOBILE', 'biller code': 'BILLER-01', 'biller name': 'Demo biller', 'caller': 'demo-client', 'user name': 'demo-user'}.get(part)
        if fixed and not (part == 'note' and self.direction == 'RESPONSE'):
            return fixed
        return next((theirs if self.direction == 'RESPONSE' else ours for known, theirs, ours in OTHERS if mine & known), 'Sample')

    def filled(self, data, path=()):
        if isinstance(data, dict):
            return {k: self.filled(v, (*path, k)) for k, v in data.items()}
        if isinstance(data, list):
            return [self.filled(v, (*path, i)) for i, v in enumerate(data)]
        return self.value(path, data)

    def text(self, body, fmt):
        if fmt == 'ISO':
            return '\n'.join(f'{k}={self.value((k,), v)}' for k, v in (line.split('=', 1) for line in body.splitlines() if '=' in line))
        root = etree.fromstring(body.encode())
        def walk(node, path):
            for key, value in node.attrib.items():
                node.set(key, str(self.value((*path, '@' + key), value)))
            if len(node):
                for child in node:
                    walk(child, (*path, etree.QName(child).localname))
            elif node.text:
                node.text = str(self.value(path, node.text))
        walk(root, (etree.QName(root).localname,))
        return etree.tostring(root, encoding='unicode', pretty_print=True)


def made(template, direction, source_format, opco='', now=None):
    """(body, headers, additional properties) of a sample for this template. Raises ValueError when none can be made."""
    try:
        payload = generate_payload(template, source_format, direction)['input_payload']
    except (KeyError, TypeError) as exc:
        raise ValueError(str(exc)) from exc
    maker = _Maker(opco, direction, template, now)
    body, headers, properties = (payload['inputRequest'], payload['inputHeaders'], payload['additionalProperties']) if direction == 'REQUEST' else (payload, {}, {})
    body = maker.text(body, source_format) if isinstance(body, str) else json.dumps(maker.filled(body), ensure_ascii=False, indent=2)
    return body, maker.filled(headers, ('headers',)), maker.filled(properties, ('addProps',))
