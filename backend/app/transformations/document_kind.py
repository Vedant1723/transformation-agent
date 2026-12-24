"""Which type the messages of a partner have: JSON, XML or ISO 8583.

A sample shows it. An API that is only described by its field tables does not, so then it is taken from what the document says: first about
this API, then about all of them. The sample that is built from a table is written in that type.
"""
import re
from xml.sax.saxutils import escape

from lxml import etree

from app.transformations import document_dots as dots, document_iso
from app.transformations.document_payloads import canonical, parse_xml
from app.transformations.document_specs import SOAP_HEAD

_XML = re.compile(r'\b(?:XML|SOAP(?:Action|UI)?|WSDL|asmx)\b|\b(?:text|application)/(?:[\w.+-]+\+)?xml\b', re.I)
_JSON = re.compile(r'\bJSON\b|\bapplication/(?:[\w.+-]+\+)?json\b', re.I)
# XML that is no message: "XML signature", "JSON or XML Schema types".
_ASIDE = re.compile(r'(?i)\bXML[\s-]*(?:schema|signatures?|dsig|encryption|key|RPC library)\b|\bJSON[\s-]*(?:web|schema)\b')
_ADDRESS = re.compile(r'(?i)\.asmx\b|\.svc\b|[?&]wsdl\b|/soap(?:/|$|\?)|/\w*ws/\w+service\b')
_SOAP = re.compile(r'(?i)\bsoap|\.asmx\b|\.svc\b|[?&]wsdl\b')


def said(text):
    """XML or JSON when a text speaks of one of them, None when of neither or of both."""
    text = _ASIDE.sub(' ', text or '')
    xml, json_ = bool(_XML.search(text)), bool(_JSON.search(text))
    return ('XML' if xml else 'JSON') if xml != json_ else None


def _about(text, side):
    """The same from the sentences that are about this side: "The response is in XML"."""
    words = r'(?:request|body|input|payload)' if side == 'request' else r'(?:response|reply|output|returns?|answer)'
    parts = [part for part in re.split(r'[\n;]|\.\s', text) if re.search(rf'(?i)\b{words}', part) and (_XML.search(part) or _JSON.search(part))]
    return said('\n'.join(parts)) if parts else None


def _headers(item, side):
    wanted = {'request': ('content-type',), 'response': ('accept', 'content-type')}[side]
    for name in wanted:
        for header in item.get('headers') or []:
            if str(header.get('name') or '').lower() == name:
                found = said(' '.join(str(header.get(k) or '') for k in ('example', 'description', 'evidence')))
                if found:
                    return found
    return None


def _shown(item, side):
    record = item.get(side)
    return record['format'] if record and not record.get('built') and record['format'] in ('JSON', 'XML') else None


class Kinds:
    """Asked for every API of a document. operations: all of them, before anything is built."""

    def __init__(self, operations, blocks):
        self.text = '\n'.join(str(getattr(block, 'text', '') or '') + '\n'.join(' '.join(cell or '' for cell in row) for row in getattr(block, 'rows', None) or []) for block in blocks)
        # Of JSON that only wraps a query string or a form nothing can be learned, but samples are what they are.
        self.shown = {kind for item in operations for side in ('request', 'response', 'errorResponse') for kind in [_shown(item, side)] if kind}
        self.iso = document_iso.named(self.text)

    def of(self, item, side):
        """(JSON or XML, is it certain) for a side without a sample."""
        if side == 'request' and item.get('method') == 'GET':
            return 'JSON', True  # What it sends stands in its address.
        own = '\n'.join(str(text) for text in item.get('text') or [])
        other = 'response' if side == 'request' else 'request'
        for found in (item.get('unread', {}).get(side), _headers(item, side), _about(own, side), said(own), 'XML' if _ADDRESS.search(item.get('url') or '') else None,
                      _shown(item, other) or _shown(item, 'errorResponse'), item.get('unread', {}).get(other), _headers(item, other)):
            if found:
                return found, True
        if len(self.shown) == 1:
            return next(iter(self.shown)), True
        found = _about(self.text, side) or said(self.text)
        return found or 'JSON', bool(found)

    def soap(self, item):
        return bool(_SOAP.search(item.get('url') or '') or _SOAP.search('\n'.join(str(text) for text in item.get('text') or [])) or _SOAP.search(self.text))

    def numbered(self, item, payload):
        """The ISO payload of JSON that is keyed by field numbers. A partner that takes such JSON over HTTP takes JSON."""
        found = document_iso.spoken(payload)
        if not found:
            return None
        own = '\n'.join(str(text) for text in item.get('text') or [])
        web = bool(re.match(r'(?i)https?:|/', item.get('url') or '')) or bool(_headers(item, 'request'))
        json_ = _headers(item, 'request') == 'JSON' or said(own) == 'JSON'
        return found if not json_ and (self.iso or not web) else None


# ---------------------------------------------------------------- samples from tables

def _tag(name):
    name = re.sub(r'[^\w.:-]', '_', str(name).strip())
    return name if re.match(r'[A-Za-z_]', name) else '_' + name


def _lines(name, value, depth):
    pad, tag = '  ' * depth, _tag(name)
    if isinstance(value, list):
        return [line for one in (value or [''])[:1] for line in _lines(name, one, depth)]
    if isinstance(value, dict):
        inner = [line for key, child in value.items() for line in _lines(key, child, depth + 1)]
        return [f'{pad}<{tag}>', *inner, f'{pad}</{tag}>'] if inner else [f'{pad}<{tag}></{tag}>']
    text = '' if value is None else str(value).lower() if isinstance(value, bool) else str(value)
    return [f'{pad}<{tag}>{escape(text)}</{tag}>']


def xml_of(payload, name, soap):
    """(XML with the fields of a table, did the table name its outer element). name: the one it gets otherwise."""
    names = [key for key in payload if canonical(key) not in ('envelope', 'header')]
    outer = next((key for key in payload if canonical(key) == 'envelope' and isinstance(payload[key], dict)), None)
    if outer:
        body = next((value for key, value in payload[outer].items() if canonical(key) == 'body' and isinstance(value, dict)), None)
        payload, soap = body if body else payload[outer], True
        names = list(payload)
    elif len(names) == 1 and canonical(names[0]) == 'body' and isinstance(payload[names[0]], dict):
        payload, soap = payload[names[0]], True
        names = list(payload)
    known = len(names) == 1 and isinstance(payload[names[0]], dict) and bool(payload[names[0]])
    root, inside = (names[0], payload[names[0]]) if known else (name, payload)
    lines = _lines(root, inside, 2 if soap else 0)
    if soap:
        lines = [f'<soapenv:Envelope xmlns:soapenv="{SOAP_HEAD}">', '  <soapenv:Header/>', '  <soapenv:Body>', *lines, '  </soapenv:Body>', '</soapenv:Envelope>']
    return parse_xml('\n'.join(lines))[0], known


# ---------------------------------------------------------------- what a sample left out

def _match(name, keys):
    return next((key for key in keys if canonical(str(key)) == canonical(str(name))), None)


def _names(node, found):
    if isinstance(node, dict):
        for key, value in node.items():
            found.add(canonical(str(key)))
            _names(value, found)
    elif isinstance(node, list):
        for value in node:
            _names(value, found)
    return found


def complete(record, model):
    """Puts into a sample what its field table has and it only showed as "....". model: the sample that the table alone gives.

    Returns the names of what was added. A list or an object that the sample leaves empty is filled from the table in any case."""
    added, dotted = [], bool(record.get('dotted'))
    empty = lambda value: isinstance(value, (dict, list)) and not any(value)
    real = lambda value: isinstance(value, (dict, list)) and bool(value) and not all(str(name).isdigit() for one in (value if isinstance(value, list) else [value]) if isinstance(one, dict) for name in one)
    if record['format'] == 'JSON':
        payload = record['payload']
        known = _names(payload, set())

        def walk(node, wanted):
            if isinstance(node, list) or isinstance(wanted, list):
                node, wanted = (one[0] if isinstance(one, list) and one else one for one in (node, wanted))
            if not isinstance(node, dict) or not isinstance(wanted, dict):
                return
            shared = [(name, _match(name, node)) for name in wanted]
            for name, own in shared:
                if own is not None and empty(node[own]) and real(wanted[name]):
                    item = wanted[name][0] if isinstance(wanted[name], list) else wanted[name]
                    node[own] = [item] if isinstance(node[own], list) else item
                    added.append(str(own))
                elif own is not None:
                    walk(node[own], wanted[name])
            if dotted and any(own is not None for _, own in shared):
                for name, own in shared:
                    if own is None and canonical(str(name)) not in known:
                        node[name] = wanted[name]
                        added.append(str(name))
        walk(payload, model)
    elif record['format'] == 'XML' and dotted:
        root = etree.fromstring(record['payload'].encode(), etree.XMLParser(resolve_entities=False, no_network=True))
        nodes = [node for node in root.iter() if isinstance(node.tag, str)]
        known = {canonical(etree.QName(node).localname) for node in nodes}

        def grow(node, name, value, like):
            for one in value[:1] if isinstance(value, list) else [value]:
                child = etree.SubElement(node, f'{{{like}}}{_tag(name).split(":")[-1]}' if like else _tag(name).split(':')[-1])
                if isinstance(one, dict):
                    for key, inner in one.items():
                        grow(child, key, inner, like)
                else:
                    child.text = '' if one is None else str(one).lower() if isinstance(one, bool) else str(one)

        def level(wanted):
            """Where the fields of this level stand: the element that holds most of them."""
            names = {canonical(str(name).split(':')[-1]) for name in wanted}
            best = max(nodes, key=lambda node: sum(canonical(etree.QName(child).localname) in names for child in node if isinstance(child.tag, str)), default=None)
            return best if best is not None and any(canonical(etree.QName(child).localname) in names for child in best if isinstance(child.tag, str)) else None

        def deepen(wanted):
            wanted = wanted[0] if isinstance(wanted, list) and wanted else wanted
            if not isinstance(wanted, dict):
                return
            holder = level(wanted)
            for name, value in wanted.items():
                short = canonical(str(name).split(':')[-1])
                if short not in known and holder is not None and short:
                    like = next((etree.QName(child).namespace for child in holder if isinstance(child.tag, str)), None)
                    grow(holder, name, value, like)
                    added.append(str(name))
                elif short in known and isinstance(value, (dict, list)) and value:
                    own = next((node for node in nodes if canonical(etree.QName(node).localname) == short), None)
                    inner = value[0] if isinstance(value, list) else value
                    if own is not None and not len(own) and not (own.text or '').strip() and isinstance(inner, dict):
                        for key, child in inner.items():
                            grow(own, key, child, etree.QName(own).namespace)
                        added.append(str(name))
                    else:
                        deepen(value)
        deepen(model)
        if added:
            etree.indent(root, '  ')
            record['payload'] = etree.tostring(root, encoding='unicode')
    return added


def is_dotted(repairs):
    return dots.LABEL in repairs
