"""Where an API is: the ways that documents of partners say it, and what goes into the url of a flow template."""
import json

import pytest

from app.transformations import document_address, document_links
from app.transformations.document_parser import parse_document
from partner_contracts import Printer, _zip

U = 'https://uat.clms.co.ug/api/v1'
ASK = '{"accountNumber": "0412776551", "amount": 500}'
ANSWER = '{"statusCode": "00", "receiptNumber": "RC-1"}'
NAMES = ('Account Validation', 'Post Payment', 'Payment Status')
PATHS = ('validate', 'pay', 'status')


def written(intro='', each='', after='', head='{name}', names=NAMES):
    """A contract in Markdown. each: what stands in the section of an API, with its {path}."""
    say = lambda text, name, path: text.replace('{name}', name).replace('{path}', path)
    body = ''.join(f'\n## {say(head, name, path)}\nWhat it does.\n\n{say(each, name, path)}\n\nRequest:\n\n```\n{ASK}\n```\nResponse:\n\n```\n{ANSWER}\n```\n' for name, path in zip(names, PATHS))
    return f'# CLMS Payment API\n\n{intro}\n{body}\n{after}\n'


def addresses(text, name='clms.md'):
    found = parse_document(name, text if isinstance(text, bytes) else text.encode())['operations']
    assert not {'environment', 'others', 'domain', 'inherited'} & {key for item in found for key in item}
    return [item['url'] for item in found]


EVERY = [f'{U}/{path}' for path in PATHS]
SAME = [U] * 3
WAYS = {
    'a list before the APIs': (written('## API endpoints\n\n' + '\n'.join(f'- {n}: {U}/{p}' for n, p in zip(NAMES, PATHS))), EVERY),
    'a table at the end': (written(after='## Appendix A: Service addresses\n\n| Service | Address |\n|---|---|\n' + '\n'.join(f'| {n} | {U}/{p} |' for n, p in zip(NAMES, PATHS))), EVERY),
    'other names in the list': (written(after='## Annex\n\n| Function | Link |\n|---|---|\n' + '\n'.join(f'| {n} | {U}/{p} |' for n, p in zip(('Validate account', 'Pay', 'Status of a payment'), PATHS))), EVERY),
    'a list without names': (written('## Endpoints\n\n' + '\n'.join(f'- {U}/{p}' for p in ('postPayment', 'paymentStatus', 'accountValidation'))), [f'{U}/{p}' for p in ('accountValidation', 'postPayment', 'paymentStatus')]),
    'links behind the names': (written('## APIs\n\n' + '\n'.join(f'- [{n}]({U}/{p})' for n, p in zip(NAMES, PATHS))), EVERY),
    'a link that says click here': (written(each='URL: [Click here](' + U + '/{path})'), EVERY),
    'a column for each API': (written('| | ' + ' | '.join(NAMES) + ' |\n|---|---|---|---|\n| Method | POST | POST | POST |\n| URL | ' + ' | '.join(EVERY) + ' |'), EVERY),
    'in the heading': (written(head='{name} (' + U + '/{path})'), EVERY),
    'one for all': (written(f'All requests are sent to one address: {U}'), SAME),
    'one for all, below its label': (written(f'There is one address for all operations:\n{U}'), SAME),
    'a column for each environment': (written(f'| | Production | UAT |\n|---|---|---|\n| Base URL | https://api.clms.co.ug/api/v1 | {U} |', 'Path: /{path}'), EVERY),
    'a row for each environment, in parts': (written('| Environment | IP | Port | Context |\n|---|---|---|---|\n| Production | 41.0.0.80 | 443 | /clms |\n| UAT | 41.0.0.12 | 7070 | /clms |', 'POST /{path}'), [f'http://41.0.0.12:7070/clms/{p}' for p in PATHS]),
    'server and port in lines': (written('Test server IP: 41.0.0.12\n\nPort: 8080', 'Path: /clms/{path}'), [f'http://41.0.0.12:8080/clms/{p}' for p in PATHS]),
    'server and port in a sentence': (written('The service listens on port 9443 of the host gateway.clms.co.ug and accepts HTTPS only.', 'POST /v1/{path}'), [f'https://gateway.clms.co.ug:9443/v1/{p}' for p in PATHS]),
    'servers of a tunnel are none': (written('| Item | Detail |\n|---|---|\n| VPN peer IP | 41.0.0.1 |\n| Airtel source IP | 41.223.58.10 |\n| Destination IP | 10.88.4.21 |\n| Destination port | 8181 |', 'POST /{path}'), [f'http://10.88.4.21:8181/{p}' for p in PATHS]),
    'a server of its own for each API': (written(each='| Property | Value |\n|---|---|\n| Address | {path}.clms.co.ug |\n| Port | 18352 |\n| Path | /v1/{path} |'), [f'https://{p}.clms.co.ug:18352/v1/{p}' for p in PATHS]),
    'holders for server and port': (written('| Parameter | Value |\n|---|---|\n| Server IP | 41.0.0.12 |\n| Port | 8080 |', 'URL: http://<server_ip>:<port>/clms/{path}'), [f'http://41.0.0.12:8080/clms/{p}' for p in PATHS]),
    'a holder with two values': (written(f'[BASE_URL] is {U} for testing and https://clms.co.ug for production.', 'URL: [BASE_URL]/{path}'), EVERY),
    'a holder to be replaced': (written(f'Replace ${{host}} with {U}.', 'POST ${host}/{path}'), EVERY),
    'the environment is a part of the host': (written('All addresses have {environment} in them. Its value is uat for tests and api for production.', 'URL: https://{environment}.clms.co.ug/api/v1/{path}'), EVERY),
    'the version is a holder': (written('The current {version} is v1.', 'URL: https://uat.clms.co.ug/api/{version}/{path}'), EVERY),
    'production first, then testing': (written(each='Production: https://api.clms.co.ug/api/v1/{path}\n\nTesting: ' + U + '/{path}'), EVERY),
    'both in one cell': (written(each='| Method | POST |\n|---|---|\n| URL | PROD: https://api.clms.co.ug/api/v1/{path}<br>TEST: ' + U + '/{path} |'), EVERY),
    'pre-production is no production': (written(each='Production URL: https://api.clms.co.ug/{path}\n\nPre-production URL: https://gateway.clms.co.ug:9443/{path}'), [f'https://gateway.clms.co.ug:9443/{p}' for p in PATHS]),
    'written with production, and UAT is said elsewhere': (written(f'| Environment | URL |\n|---|---|\n| UAT | {U} |\n| Production | https://api.clms.co.ug/api/v1 |', 'URL: https://api.clms.co.ug/api/v1/{path}'), EVERY),
    'the callback is ours': (written('Callback URL of Airtel: https://openapi.airtel.africa/callback/clms', 'Callback: https://openapi.airtel.africa/callback/{path}\n\nURL: ' + U + '/{path}'), EVERY),
    'the token comes from elsewhere': (written('Token URL: https://uat.clms.co.ug/oauth/token', 'URL: ' + U + '/{path}'), EVERY),
    'a host that sounds like a page': (written('Base URL: https://developers.clms.co.ug/sandbox/v1', 'Endpoint: POST /{path}'), [f'https://developers.clms.co.ug/sandbox/v1/{p}' for p in PATHS]),
    'the WSDL': (written('WSDL: https://uat.clms.co.ug/services/PaymentService.asmx?WSDL'), ['https://uat.clms.co.ug/services/PaymentService.asmx'] * 3),
    'typed with spaces': (written(each='URL : https:// uat.clms.co.ug /api/v1/{path}'), EVERY),
    'with signs that nobody sees': (written(each='URL: ' + U.replace('/', '/\u200b').replace('.', '\u00ad.') + '/{path}'), EVERY),
    'in French': (written('Adresse de base : https://recette.clms.cd/v1', "Point d'accès : /{path}"), [f'https://recette.clms.cd/v1/{p}' for p in PATHS]),
    'in Portuguese': (written('Endereço base: https://testes.clms.co.mz/v1', 'Ponto de acesso: /{path}'), [f'https://testes.clms.co.mz/v1/{p}' for p in PATHS]),
    'a printed Swagger page': (written('Servers\n\nhttps://uat.clms.co.ug/api/v1', 'POST /{path}'), EVERY),
    'settings below each other': (written(f'PAY_URL={U}\nRETURN_URL=https://airtel.example/back', 'URL: ' + U + '/{path}'), EVERY),
}


@pytest.mark.parametrize('text, right', WAYS.values(), ids=WAYS)
def test_the_ways_that_documents_write_an_address(text, right):
    assert addresses(text) == right


@pytest.mark.parametrize('intro', ['The URL will be shared later.', 'Website: https://www.clms.co.ug. E-mail: support@clms.co.ug', 'Callback URL of Airtel: https://openapi.airtel.africa/callback/v1', 'Documentation: https://docs.clms.co.ug/api', '| VPN peer IP | 41.0.0.1 |\n|---|---|\n| Phase 1 | AES |'])
def test_what_only_looks_like_the_address_is_not_taken(intro):
    found = parse_document('clms.md', written(intro).encode())['operations']
    assert len(found) == 3 and all(item['dummyUrl'] and 'dummy' in item['addressNote'] for item in found)


def test_both_places_are_there_to_choose_from_when_every_api_has_both():
    result = parse_document('clms.md', written(each='Production URL: https://www.clms.co.ug/v1/{path}\n\nUAT URL: https://uat.clms.co.ug/v1/{path}').encode())
    assert result['domains'] == [{'label': 'UAT', 'url': 'https://uat.clms.co.ug'}, {'label': 'Production', 'url': 'https://www.clms.co.ug'}]
    assert result['operations'][1]['addresses'] == [{'label': 'UAT', 'url': 'https://uat.clms.co.ug/v1/pay'}, {'label': 'Production', 'url': 'https://www.clms.co.ug/v1/pay'}]


def test_it_says_what_was_done_to_an_address():
    note = lambda text, at=0: parse_document('clms.md', text.encode())['operations'][at]['addressNote']
    assert 'no path for this API' in note(written(f'Base URL: {U}'))
    assert 'calls it “Customer lookup”' in note(written(after=f'## Annex\n\n| Function | Link |\n|---|---|\n| Customer lookup | {U}/validate |\n| Pay | {U}/pay |')) and 'without a name' in note(WAYS['a list without names'][0])
    assert 'without ?wsdl' in note(WAYS['the WSDL'][0]) and 'version is v1' in note(WAYS['the version is a holder'][0])
    assert 'address of production' in note(WAYS['written with production, and UAT is said elsewhere'][0])
    assert 'does not say what {version} is' in note(written(each='URL: https://uat.clms.co.ug/api/{version}/{path}'))


# ---------------------------------------------------------------- a printed page

LONG = 'https://uat-integration-gateway.clms-payments.co.ug/clms-enterprise-service/integration/partners/airtel/api/v2/payments/post-customer-payment-advice'


def printed(draw):
    """A PDF with one API. draw writes what stands below its name."""
    page = Printer()
    page.new_page()
    page.write(60, 'CLMS Payment API', 20)
    page.write(60, 'Post Payment', 15, 'bold')
    page.write(60, 'Posts a payment that a customer made at a shop, and gives back the number of the receipt.', 10)
    draw(page)
    page.write(60, 'Request', 12, 'bold')
    page.write(60, json.dumps(json.loads(ASK), indent=2), 9, 'code')
    page.write(60, 'Response', 12, 'bold')
    page.write(60, json.dumps(json.loads(ANSWER), indent=2), 9, 'code')
    return page.bytes()


def cell(page, lines, wide=170):
    """A table with the address in a narrow cell, line by line."""
    top = page.at['left'] + 12
    high = 14 * len(lines) + 6
    for x, width, text in ((60, 90, 'URL'), (150, wide, '\n'.join(lines))):
        page.box(x, top - high, width, high)
        page.at['left'] = top - 12
        page.write(x + 4, text, 9, 'code')
    page.at['left'] = top - high - 20


def test_an_address_that_the_edge_of_the_page_breaks():
    wide = 86
    assert addresses(printed(lambda page: page.write(60, f'URL: {LONG}'[:wide] + '\n' + f'URL: {LONG}'[wide:], 9, 'code')), 'a.pdf') == [LONG]


def test_an_address_that_its_cell_breaks_in_the_middle_of_a_word():
    pieces = [LONG[at:at + 30] for at in range(0, len(LONG), 30)]
    assert addresses(printed(lambda page: cell(page, pieces)), 'a.pdf') == [LONG]


def test_two_addresses_in_one_cell_stay_two():
    short = 'https://uat.clms.co.ug/pay'
    assert addresses(printed(lambda page: cell(page, ['TEST:', short, 'LIVE:', 'https://api.clms.co.ug/pay'], 200)), 'a.pdf') == [short]


@pytest.mark.parametrize('words', ['Click here', 'Post Payment endpoint', 'https://uat.clms.co.ug/...'])
def test_the_link_behind_the_words(words):
    def draw(page):
        page.write(60, f'URL: {words}', 10)
        page.link(82, page.at['left'] + 19, 200, 'https://uat.clms.co.ug/api/v1/pay')
    assert addresses(printed(draw), 'a.pdf') == ['https://uat.clms.co.ug/api/v1/pay']


def test_a_link_of_word_and_the_header_of_its_pages():
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    say = lambda text, style='': f'<w:p>{f"<w:pPr><w:pStyle w:val=\"{style}\"/></w:pPr>" if style else ""}<w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'
    samples = say('Request') + say(ASK) + say('Response') + say(ANSWER)
    def word(address, header=''):
        body = say('CLMS Payment API', 'Title') + say('Post Payment', 'Heading1') + address + samples
        return _zip({'[Content_Types].xml': '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>', 'word/document.xml': f'<w:document {w}><w:body>{body}</w:body></w:document>',
                     'word/styles.xml': f'<w:styles {w}><w:style w:styleId="Heading1"><w:name w:val="heading 1"/></w:style><w:style w:styleId="Title"><w:name w:val="Title"/></w:style></w:styles>', 'word/header1.xml': f'<w:hdr {w}>{say(header)}</w:hdr>',
                     'word/_rels/document.xml.rels': f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r7" TargetMode="External" Target="{U}/pay"/></Relationships>'})
    link = '<w:p><w:r><w:t xml:space="preserve">Endpoint: </w:t></w:r><w:hyperlink r:id="r7"><w:r><w:t>here</w:t></w:r></w:hyperlink></w:p>'
    field = f'<w:p><w:r><w:t xml:space="preserve">Endpoint: </w:t></w:r><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> HYPERLINK "{U}/pay" </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>the service</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    assert addresses(word(link), 'a.docx') == addresses(word(field), 'a.docx') == [f'{U}/pay']
    assert addresses(word('', f'API endpoint: {U}'), 'a.docx') == [U]
    assert parse_document('a.docx', word('', 'CLMS Ltd | www.clms.co.ug'))['operations'][0]['dummyUrl']


# ---------------------------------------------------------------- contracts that programs read

def test_the_server_to_test_with_comes_first_and_the_own_computer_never():
    contract = {'openapi': '3.0.3', 'info': {'title': 'CLMS'}, 'paths': {'/pay': {'post': {'summary': 'Post Payment', 'requestBody': {'content': {'application/json': {'example': json.loads(ASK)}}}, 'responses': {'200': {'content': {'application/json': {'example': json.loads(ANSWER)}}}}}}}}
    url = lambda *servers: addresses(json.dumps({**contract, 'servers': [*servers]}), 'clms.json')
    here, live, test = {'url': 'http://localhost:3000/v1'}, {'url': 'https://api.clms.co.ug/v1', 'description': 'Production'}, {'url': 'https://sandbox.clms.co.ug/v1'}
    assert url(here, live, test) == ['https://sandbox.clms.co.ug/v1/pay'] and url(here, live) == ['https://api.clms.co.ug/v1/pay']
    assert url({'url': 'https://{env}.clms.co.ug/v1', 'variables': {'env': {'default': 'api', 'enum': ['api', 'uat']}}}) == ['https://uat.clms.co.ug/v1/pay']
    result = parse_document('clms.json', json.dumps({**contract, 'servers': [live, test]}).encode())
    assert result['domains'] == [{'label': 'UAT', 'url': 'https://sandbox.clms.co.ug/v1'}, {'label': 'Production', 'url': 'https://api.clms.co.ug/v1'}]


# ---------------------------------------------------------------- the flow template

@pytest.mark.parametrize('url, sent, kept', [
    ('https://p.example/api?action=validate&channel=airtel', (), 'https://p.example/api?action=validate&channel=airtel'),
    ('https://p.example/api?action=topup&msisdn=256752000111&amount=500', ('action', 'msisdn', 'amount'), 'https://p.example/api?action=topup'),
    ('https://p.example/pay?apiKey=demo-key-not-real&channel=airtel', (), 'https://p.example/pay?apiKey=&channel=airtel'),
    ('https://p.example/pay?id={id}#top', (), 'https://p.example/pay?id={id}'),
])
def test_the_address_as_a_template_keeps_it(url, sent, kept):
    assert document_address.for_template(url, set(sent)) == kept


def test_one_page_for_all_apis_keeps_what_chooses_between_them():
    found = parse_document('clms.md', written(each='URL: https://uat.clms.co.ug/gateway?partner=airtel&action={path}').encode())['operations']
    assert [item['templateUrl'] for item in found] == [f'https://uat.clms.co.ug/gateway?partner=airtel&action={path}' for path in PATHS]


@pytest.mark.parametrize('before, after, joined', [
    ('URL: https://p.example/api/customer-', 'validation', True), ('URL: https://p.example/api/v1/', 'pay', True), ('see https://p.example/token/', 'Our server answers at once', False),
    ('https://p.example/pay', '3. Refund', False), ('https://p.example/pay', "-H 'Accept: */*'", False), ('https://p.example/pay', 'Test URL: https://t.example/pay', False), ('A_URL=https://p.example/pay', 'B_URL=https://p.example/back', False),
])
def test_when_an_address_goes_on_in_the_next_line(before, after, joined):
    assert document_links.goes_on(before, after) is joined
