"""Made-up partners, and the ways in which partners write their contracts down. Beside each API stands which of ours it is, or None.

A new way of writing that is read wrongly belongs here first: every form is read for every partner, see test_partner_contracts.py."""
import csv
import io
import json
import re
import zipfile
from email.message import EmailMessage
from html import escape

import yaml
from lxml import etree

LOOKUP, PAY, CREATE, TXN, ACCOUNT = 'LookupDetails', 'ProcessTxn', 'CreateAccount', 'TxnStatus', 'AccountStatus'


class Api:
    def __init__(self, ours, name, about, method, path, request, response, error=None):
        self.ours, self.name, self.about, self.method, self.path = ours, name, about, method, path
        self.request, self.response, self.error = request, response, error


class Partner:
    def __init__(self, name, base, *apis, words=None):
        self.name, self.base, self.apis = name, base, apis
        self.words = {'request': 'Request', 'response': 'Response', 'error': 'Error response', 'about': 'Description', 'fields': ['Field', 'Type', 'Mandatory', 'Description'], 'yes': 'Yes', **(words or {})}


PARTNERS = {
    # Everything as JSON, one API that is read by its address, and one that none of ours does.
    'energy': Partner(
        'Tausi Energy', 'https://api.tausi-energy.example/v1',
        Api(LOOKUP, 'Meter Enquiry', 'Returns the name of the customer and the debt of a prepaid meter.', 'POST', '/meters/enquiry',
            {'requestId': 'TE-1001', 'meterNumber': '04127765512'}, {'responseCode': '00', 'customerName': 'Asha Rao', 'debt': 120.5}, {'responseCode': '14', 'responseMessage': 'Unknown meter'}),
        Api(PAY, 'Token Purchase', 'Buys electricity units for a meter.', 'POST', '/tokens',
            {'requestId': 'TE-1002', 'meterNumber': '04127765512', 'amount': 500, 'currency': 'KES', 'payer': {'msisdn': '254700000111'}},
            {'responseCode': '00', 'token': '1234-5678-9012-3456-7890', 'units': 24.6, 'receiptNumber': 'TR-881'}, {'responseCode': '51', 'responseMessage': 'Vending is not possible'}),
        Api(TXN, 'Purchase Status', 'Gives the final result of a purchase, for example after a timeout.', 'GET', '/tokens/{requestId}',
            None, {'responseCode': '00', 'purchaseStatus': 'COMPLETED', 'receiptNumber': 'TR-881'}),
        Api(None, 'Purchase Reversal', 'Reverses a purchase that was made by mistake.', 'POST', '/tokens/reverse', {'requestId': 'TE-1002', 'reason': 'Wrong meter'}, {'responseCode': '00', 'reversalId': 'RV-5'})),
    # Nested answers, and an account that is opened and asked about.
    'savings': Partner(
        'Kijani Savings', 'https://partners.kijani.example/api',
        Api(None, 'Login', 'Authenticates the partner and returns an access token.', 'POST', '/auth/login', {'username': 'demo', 'password': 'change-me'}, {'access_token': 'demo-token', 'expires_in': 3600}),
        Api(CREATE, 'Member Registration', 'Opens an account for a new member.', 'POST', '/members',
            {'firstName': 'Grace', 'lastName': 'Akello', 'dateOfBirth': '1994-02-11', 'phone': '256770000111', 'nationalId': 'CM94001'}, {'status': 'success', 'data': {'memberNumber': 'KS-0012', 'openedOn': '2026-12-01'}},
            {'status': 'error', 'message': 'This member has an account already'}),
        Api(ACCOUNT, 'Member Status', 'Checks whether the account of a member is active or suspended.', 'POST', '/members/status', {'memberNumber': 'KS-0012'}, {'status': 'success', 'data': {'memberNumber': 'KS-0012', 'accountStatus': 'ACTIVE'}}),
        Api(PAY, 'Loan Repayment', 'Posts the repayment of a loan.', 'POST', '/loans/repayments',
            {'reference': 'R-77', 'loanNumber': 'LN-501', 'amount': 25000, 'currency': 'UGX'}, {'status': 'success', 'data': {'receipt': 'RC-9', 'loanBalance': 75000}}, {'status': 'error', 'message': 'Unknown loan'})),
    # French, and XML.
    'water': Partner(
        'Eau du Fleuve', 'https://ws.eaudufleuve.example/partenaires',
        Api(LOOKUP, 'Recherche Facture', 'Retourne le nom du client et le montant de sa facture.', 'POST', '/facture', '<FactureRequest><NumeroClient>7781</NumeroClient></FactureRequest>',
            '<FactureResponse><Code>0</Code><NomClient>Jean Kabila</NomClient><MontantDu>15400</MontantDu></FactureResponse>', '<FactureResponse><Code>12</Code><Message>Client inconnu</Message></FactureResponse>'),
        Api(PAY, 'Paiement Facture', 'Enregistre le paiement d’une facture.', 'POST', '/paiement',
            '<PaiementRequest><ReferencePaiement>AM-9</ReferencePaiement><NumeroClient>7781</NumeroClient><Montant>15400</Montant><Devise>CDF</Devise></PaiementRequest>', '<PaiementResponse><Code>0</Code><NumeroRecu>F-552</NumeroRecu></PaiementResponse>'),
        Api(TXN, 'Statut Paiement', 'Permet de vérifier le statut d’un paiement.', 'POST', '/statut', '<StatutRequest><ReferencePaiement>AM-9</ReferencePaiement></StatutRequest>', '<StatutResponse><Code>0</Code><Statut>PAYE</Statut></StatutResponse>'),
        words={'request': 'Requête', 'response': 'Réponse', 'error': 'Réponse en erreur', 'fields': ['Champ', 'Type', 'Obligatoire', 'Description'], 'yes': 'Oui'}),
}


def printed(sample):
    if isinstance(sample, str):
        return etree.tostring(etree.fromstring(sample), pretty_print=True, encoding='unicode').strip()
    return json.dumps(sample, indent=2, ensure_ascii=False)


def leaf_names(sample):
    """[(name, value)] of a sample, with the objects around a field in its name."""
    if isinstance(sample, str):
        return [(node.tag, node.text) for node in etree.fromstring(sample).iter() if not len(node)]
    walk = lambda node, before: [one for key, value in node.items() for one in (walk(value, f'{before}{key}.') if isinstance(value, dict) else [(before + key, value)])]
    return walk(sample or {}, '')


def table(partner, sample):
    """The fields of a sample as a table, the way a contract lists them."""
    kind = lambda value: 'Number' if isinstance(value, (int, float)) else 'String'
    return [partner.words['fields']] + [[name, kind(value), partner.words['yes'], re.sub(r'([a-z])([A-Z])', r'\1 \2', name.split('.')[-1])] for name, value in leaf_names(sample)]


def samples(partner, api):
    return [(label, sample) for label, sample in ((partner.words['request'], api.request), (partner.words['response'], api.response), (partner.words['error'], api.error)) if sample is not None]


def chapters(partner, fields=True):
    """A classic contract: a heading for each API, then its description, address, field tables and samples."""
    yield 'title', f'{partner.name} API Specification'
    for number, api in enumerate(partner.apis, 1):
        yield 'heading', f'{number}. {api.name}'
        yield 'text', api.about
        yield 'text', f'{api.method} {partner.base}{api.path}'
        for label, sample in samples(partner, api):
            yield 'label', label
            if fields and sample is not api.error:
                yield 'table', table(partner, sample)
            yield 'code', printed(sample)


def cards(partner):
    """A table for each API, with a label in its first column."""
    yield 'title', f'{partner.name} API Specification'
    for api in partner.apis:
        yield 'table', [['API', api.name], [partner.words['about'], api.about], ['URL', partner.base + api.path], ['Method', api.method]] + [[label, printed(sample)] for label, sample in samples(partner, api)]
        yield 'text', ''


# ---------------------------------------------------------------- how it is written

def markdown(parts):
    row = lambda cells: '| ' + ' | '.join(c.replace('\n', '<br>').replace('  ', '&nbsp;&nbsp;') for c in cells) + ' |'
    give = {'title': '# {}', 'heading': '## {}', 'label': '**{}**', 'text': '{}', 'code': '```\n{}\n```'}
    return '\n\n'.join('\n'.join([row(one[0]), '|' + '---|' * len(one[0])] + [row(r) for r in one[1:]]) if kind == 'table' else give[kind].replace('{}', one) for kind, one in parts)


def html(parts):
    cell = lambda text: escape(text).replace('\n', '<br>').replace('  ', '&nbsp;&nbsp;')
    give = {'title': 'h1', 'heading': 'h2', 'label': 'h3', 'text': 'p', 'code': 'pre'}
    body = ''.join('<table>' + ''.join('<tr>' + ''.join(f'<td>{cell(c)}</td>' for c in row) + '</tr>' for row in one) + '</table>' if kind == 'table' else f'<{give[kind]}>{escape(one)}</{give[kind]}>' for kind, one in parts)
    return f'<html><head><title>x</title></head><body>{body}</body></html>'


def plain(parts):
    """What is left of a document that was copied into a text file: no headings, and tables as columns of text."""
    lines = []
    for kind, one in parts:
        if kind == 'table':
            wide = [max(len(row[i]) for row in one) + 3 for i in range(len(one[0]))]
            lines += [''.join(cell.ljust(w) for cell, w in zip(row, wide)).rstrip() for row in one]
        else:
            lines.append(one + ':' if kind == 'label' else one)
        lines.append('')
    return '\n'.join(lines)


def _zip(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w', zipfile.ZIP_DEFLATED) as package:
        for name, content in files.items():
            package.writestr(name, content)
    return data.getvalue()


def word(parts):
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    text = lambda one: '<w:r>' + '<w:br/>'.join(f'<w:t xml:space="preserve">{escape(line)}</w:t>' for line in one.split('\n')) + '</w:r>'
    style = {'title': '<w:pPr><w:pStyle w:val="Title"/></w:pPr>', 'heading': '<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'}
    paragraph = lambda kind, one: f'<w:p>{style.get(kind, "")}{text(one)}</w:p>'
    body = ''.join('<w:tbl>' + ''.join('<w:tr>' + ''.join(f'<w:tc>{paragraph("text", c)}</w:tc>' for c in row) + '</w:tr>' for row in one) + '</w:tbl>' if kind == 'table' else paragraph(kind, one) for kind, one in parts)
    return _zip({'[Content_Types].xml': '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>', 'word/document.xml': f'<w:document {w}><w:body>{body}</w:body></w:document>',
                 'word/styles.xml': f'<w:styles {w}><w:style w:styleId="Heading1"><w:name w:val="heading 1"/></w:style><w:style w:styleId="Title"><w:name w:val="Title"/></w:style></w:styles>'})


def excel(sheets):
    """sheets: {name: rows}"""
    cell = lambda value: f'<c t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>'
    files = {f'xl/worksheets/sheet{i}.xml': '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + ''.join('<row>' + ''.join(map(cell, row)) + '</row>' for row in rows) + '</sheetData></worksheet>'
             for i, rows in enumerate(sheets.values(), 1)}
    r = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    files['xl/workbook.xml'] = f'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="{r}"><sheets>' + ''.join(f'<sheet name="{escape(n)}" sheetId="{i}" r:id="r{i}"/>' for i, n in enumerate(sheets, 1)) + '</sheets></workbook>'
    files['xl/_rels/workbook.xml.rels'] = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + ''.join(f'<Relationship Id="r{i}" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1)) + '</Relationships>'
    return _zip(files)


class Printer:
    """A PDF with nothing in it but text at its place, so tables have no lines around them. That is how many tools print them."""
    FONTS = {'text': 'Helvetica', 'bold': 'Helvetica-Bold', 'code': 'Courier'}

    def __init__(self):
        self.pages, self.at, self.links = [], {}, []

    def new_page(self):
        self.pages.append([])
        self.at = {'left': 772, 'right': 772}

    def box(self, x, y, wide, high):
        """A cell with lines around it. y is its lower edge."""
        self.pages[-1].append(b'0.5 w %d %d %d %d re S' % (x, y, wide, high))

    def link(self, x, y, wide, uri):
        """What was written at this place leads to an address."""
        self.links.append((len(self.pages) - 1, f'<< /Type /Annot /Subtype /Link /Rect [{x} {y - 3} {x + wide} {y + 10}] /Border [0 0 0] /A << /S /URI /URI ({uri}) >> >>'))

    def write(self, x, text, size=10, font='text', side='left'):
        for line in text.split('\n'):
            if not self.pages or self.at[side] < 60:
                self.new_page()
            shown = line.replace('’', "'").encode('cp1252').replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)')
            self.pages[-1].append(b'BT /%s %d Tf %d %d Td (%s) Tj ET' % (font.encode(), size, x, self.at[side], shown))
            self.at[side] -= round(size * 1.4)
        self.at[side] -= 5

    def bytes(self):
        count = len(self.pages)
        pages = ' '.join(f'{6 + 2 * i} 0 R' for i in range(count))
        things = [b'<< /Type /Catalog /Pages 2 0 R >>', f'<< /Type /Pages /Kids [{pages}] /Count {count} >>'.encode()]
        things += [f'<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>'.encode() for name in self.FONTS.values()]
        for i, page in enumerate(self.pages):
            annotations = ' '.join(one for at, one in self.links if at == i)
            things.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Annots [{annotations}] /Contents {7 + 2 * i} 0 R /Resources << /Font << /text 3 0 R /bold 4 0 R /code 5 0 R >> >> >>'.encode())
            stream = b'\n'.join(page)
            things.append(b'<< /Length %d >>\nstream\n%s\nendstream' % (len(stream), stream))
        out, places = b'%PDF-1.4\n', []
        for number, thing in enumerate(things, 1):
            places.append(len(out))
            out += b'%d 0 obj\n%s\nendobj\n' % (number, thing)
        table = b''.join(b'%010d 00000 n \n' % place for place in places)
        return out + b'xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF' % (len(things) + 1, table, len(things) + 1, len(out))


def pdf(parts, columns=False):
    """columns: the samples stand to the right of the text."""
    page = Printer()
    for kind, one in parts:
        if kind == 'heading' and (columns or not page.pages or page.at['left'] < 300):
            page.new_page()  # An API does not begin at the foot of a page.
        if kind == 'table':
            for row in one:
                if page.at['left'] < 60:
                    page.new_page()
                top = page.at['left']
                for x, value in zip((60, 200, 270, 340), row):
                    page.at['left'] = top
                    page.write(x, value, 9)
            page.at['left'] -= 8
        elif columns and kind in ('label', 'code'):
            page.write(355, one, *((7, 'code') if kind == 'code' else (10, 'bold')), side='right')
        else:
            page.write(60, re.sub(r'(.{30,44}) ', r'\1\n', one) if columns and kind == 'text' else one, {'title': 20, 'heading': 15, 'code': 8}.get(kind, 10), {'code': 'code', 'label': 'bold', 'heading': 'bold'}.get(kind, 'text'))
    return page.bytes()


# ---------------------------------------------------------------- files that programs read

def postman(partner):
    raw = lambda sample: None if sample is None else {'mode': 'raw', 'raw': printed(sample)}
    items = [{'name': api.name, 'request': {'method': api.method, 'description': api.about, 'url': {'raw': '{{base}}' + api.path.replace('{', '{{').replace('}', '}}')}, 'body': raw(api.request)},
              'response': [{'name': name, 'code': code, 'body': printed(sample)} for name, code, sample in (('OK', 200, api.response), ('Failed', 400, api.error)) if sample is not None]} for api in partner.apis]
    return json.dumps({'info': {'name': partner.name, 'schema': 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json'}, 'variable': [{'key': 'base', 'value': partner.base}], 'item': items})


def openapi(partner):
    kind = lambda value: 'number' if isinstance(value, (int, float)) else 'string'
    schema = lambda sample: {'type': 'object', 'properties': {key: schema(value) if isinstance(value, dict) else {'type': kind(value), 'example': value} for key, value in sample.items()}}
    content = lambda sample: {'content': {'application/json': {'schema': schema(sample)}}}
    paths = {}
    for api in partner.apis:
        answers = {'200': {'description': 'OK', **content(api.response)}, **({'400': {'description': 'Failed', **content(api.error)}} if api.error else {})}
        paths.setdefault(api.path, {})[api.method.lower()] = {
            'summary': api.name, 'description': api.about, 'responses': answers, **({'requestBody': content(api.request)} if api.request else {}),
            'parameters': [{'name': name, 'in': 'path', 'required': True, 'schema': {'type': 'string'}} for name in re.findall(r'{(\w+)}', api.path)]}
    return {'openapi': '3.0.3', 'info': {'title': partner.name, 'version': '1'}, 'servers': [{'url': partner.base}], 'paths': paths}


def wsdl(partner):
    elements, messages, operations = [], [], []
    for api in partner.apis:
        name = etree.fromstring(api.request).tag.removesuffix('Request')
        for sample in (api.request, api.response):
            root = etree.fromstring(sample)
            elements.append(f'<xs:element name="{root.tag}"><xs:complexType><xs:sequence>' + ''.join(f'<xs:element name="{node.tag}" type="xs:string"/>' for node in root) + '</xs:sequence></xs:complexType></xs:element>')
            messages.append(f'<message name="{root.tag}Message"><part name="body" element="t:{root.tag}"/></message>')
        operations.append(f'<operation name="{name}"><documentation>{escape(api.about)}</documentation><input message="t:{name}RequestMessage"/><output message="t:{name}ResponseMessage"/></operation>')
    return (f'<definitions name="{escape(partner.name)}" xmlns="http://schemas.xmlsoap.org/wsdl/" xmlns:t="urn:x" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:soap="http://schemas.xmlsoap.org/wsdl/soap/" targetNamespace="urn:x">'
            f'<types><xs:schema targetNamespace="urn:x">{"".join(elements)}</xs:schema></types>{"".join(messages)}<portType name="P">{"".join(operations)}</portType>'
            f'<service name="S"><port name="P"><soap:address location="{partner.base}"/></port></service></definitions>')


def har(partner):
    entry = lambda api: {'comment': api.name, 'request': {'method': api.method, 'url': partner.base + api.path.replace('{requestId}', 'TE-1002'), **({'postData': {'text': printed(api.request)}} if api.request else {})},
                         'response': {'status': 200, 'content': {'text': printed(api.response), 'mimeType': 'application/json'}}}
    return json.dumps({'log': {'version': '1.2', 'entries': [entry(api) for api in partner.apis]}})


def calls(partner):
    """A file of the kind that editors send: ### name, then the call."""
    return '\n\n'.join(f'### {api.name}\n# {api.about}\n{api.method} {partner.base}{api.path}\nContent-Type: application/json\n' + (f'\n{printed(api.request)}\n' if api.request else '') + f'\nHTTP/1.1 200 OK\n\n{printed(api.response)}' for api in partner.apis)


def curl(partner):
    lines = [f'# {partner.name}']
    for api in partner.apis:
        data = f" \\\n  -H 'Content-Type: application/json' \\\n  -d '{json.dumps(api.request)}'" if api.request else ''
        lines += [f'## {api.name}', api.about, f"```\ncurl -X {api.method} '{partner.base}{api.path}'{data}\n```", 'Response:', f'```\n{printed(api.response)}\n```']
    return '\n\n'.join(lines)


def matrix(partner):
    """The fields of all APIs in one table."""
    rows = [['API', 'Direction', 'Field', 'Type', 'Mandatory', 'Description']]
    for api in partner.apis:
        for way, sample in (('Request', api.request), ('Response', api.response)):
            rows += [[api.name, way, name, kind, need, about] for name, kind, need, about in (table(partner, sample)[1:] if sample else [])]
    return rows


def listed(partner):
    """No sample anywhere: the fields are points of a list."""
    lines = [f'# {partner.name}']
    for api in partner.apis:
        lines += [f'## {api.name}', api.about, f'`{api.method} {partner.base}{api.path}`']
        for label, sample in samples(partner, api)[:2]:
            lines += [f'{label}:', '\n'.join(f'- `{name}` ({kind.lower()}, mandatory): {about}' for name, kind, _, about in table(partner, sample)[1:])]
    return '\n\n'.join(lines)


def mail(partner):
    message = EmailMessage()
    message['From'], message['To'], message['Subject'] = 'it@partner.example', 'billers@example.com', f'{partner.name} integration'
    message.set_content('Hello team,\n\nplease find our interface below.\n\n' + plain(chapters(partner, fields=False)) + '\nKind regards\nThe IT team')
    return bytes(message)


def comma(rows):
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue()


JSON_ONLY = {'openapi.yaml', 'openapi.json', 'curl.md', 'har', 'http', 'postman.json'}
FORMS = {
    'md': lambda p: markdown(chapters(p)), 'card.md': lambda p: markdown(cards(p)), 'txt': lambda p: plain(chapters(p)), 'list.md': listed, 'curl.md': curl,
    'html': lambda p: html(chapters(p)), 'card.html': lambda p: html(cards(p)), 'docx': lambda p: word(chapters(p)), 'card.docx': lambda p: word(cards(p)),
    'pdf': lambda p: pdf(chapters(p)), 'columns.pdf': lambda p: pdf(chapters(p, fields=False), columns=True), 'csv': lambda p: comma(matrix(p)), 'xlsx': lambda p: excel({'Fields': matrix(p)}),
    'sheets.xlsx': lambda p: excel({api.name: [['URL', p.base + api.path], ['Method', api.method], [p.words['about'], api.about]] + [[label, printed(sample)] for label, sample in samples(p, api)] for api in p.apis}),
    'eml': mail, 'zip': lambda p: _zip({'readme.txt': 'The contract is in the other file.', 'docs/contract.docx': word(chapters(p)), 'docs/logo.bin': b'\x00\x01'}),
    'postman.json': postman, 'openapi.json': lambda p: json.dumps(openapi(p)), 'openapi.yaml': lambda p: yaml.safe_dump(openapi(p), sort_keys=False), 'har': har, 'http': calls, 'wsdl': wsdl,
}


def write(form, partner):
    content = FORMS[form](partner)
    return content.encode() if isinstance(content, str) else content
