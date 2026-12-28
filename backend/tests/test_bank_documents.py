"""Documents as banks print them: a font that lost its closing brace, CONFIDENTIAL across the page, and the type of a field below its name."""
import math

import pytest

from app.services.onboarding import attach_plan
from app.services.presets import built_in
from app.transformations import document_braces, document_plan
from app.transformations.document_parser import parse_document
from app.transformations.document_sections import field_sides
from partner_contracts import Printer

TEST, LIVE = 'https://w2b-uat.savings.example.co.ug', 'https://live.savings.example.co.ug'
APIS = [('AUTHORIZATION', '/api/MasterUsers/login', 'This API is used to get the bearer token.', [('email', 'string', 'mandatory', 'The email is a public identifier for apps.')], '{\n"email": "a@b.example"\n}', '{\n"access_token": "demo",\n"expires_in": 3600\n}'),
        ('ACCOUNT VALIDATION', '/api/Mno/ValidateAccount', 'This API is used to validate a bank account and get the name of the account holder.',
         [('AccountNumber', 'string', 'mandatory', 'The bank account number of the customer.'), ('PhoneNumber', 'string', 'optional', 'The mobile number of the subscriber.')],
         '<ValidateRequest>\n<AccountNumber>1100001234</AccountNumber>\n<PhoneNumber>256700000001</PhoneNumber>\n</ValidateRequest>', '<ValidateResponse>\n<ResponseCode>00</ResponseCode>\n<AccountName>JANE DOE</AccountName>\n</ValidateResponse>'),
        ('WALLET TO BANK TRANSFER', '/api/Mno/PostTransaction', 'This API is used to credit the bank account of the customer after the wallet has been debited.',
         [('AccountNumber', 'string', 'mandatory', 'The bank account number to be credited.'), ('Amount', 'decimal', 'mandatory', 'Amount of the transaction.'), ('TransactionId', 'string', 'mandatory', 'Unique transaction reference of the MNO.')],
         '<PostRequest>\n<AccountNumber>1100001234</AccountNumber>\n<Amount>50000</Amount>\n<TransactionId>MP1</TransactionId>\n</PostRequest>', '<PostResponse>\n<ResponseCode>00</ResponseCode>\n<BankReference>HB1</BankReference>\n</PostResponse>')]


def read(name, data):
    result = parse_document(name, data)
    attach_plan(result, document_plan.build(result, built_in()))
    return result['operations']


def as_text(holder, closing='}', base=None, line='POST:  {holder}{path}'):
    lines = ['1. INTRODUCTION', '', 'The integrator is a REST API, accepting XML requests.', ''] + (base or [f'Base URL ({holder}):', f'Staging: {TEST}', '', f'Production: {LIVE}'])
    for number, (name, path, about, fields, request, response) in enumerate(APIS, 2):
        lines += ['', f'{number}. {name}', '', *line.format(holder=holder, path=path).split('\n'), '', about, '', 'Request Body', 'ATTRIBUTE DESCRIPTION', *(' '.join(field) for field in fields),
                  '', 'Sample Request', request.replace('}', closing), '', 'Sample Response', response.replace('}', closing)]
    return '\n'.join(lines).encode()


def urls(operations):
    return [one.get('templateUrl') or one['url'] for one in operations]


WHOLE = [TEST + path for _, path, *_ in APIS]


@pytest.mark.parametrize('holder, closing', [('{baseurlK', 'K'), ('{baseurl', ''), ('{baseurl)', ')'), ('{baseurl(cid:125)', '(cid:125)'), ('(cid:123)baseurl(cid:125)', '}'), ('{baseurl\uf07d', '\uf07d'), ('{BASE_URLK', 'K'), ('{base urlK', 'K'), ('{baseurl1', '}'), ('baseurl}', '}'),
                                             ('JbaseurlK', '}'), ('(baseurl)', '}'), ('%baseurl%', '}'), ('$baseurl', '}'), ('Base URL', '}'), ('~bank~', '}'), ('{baseurl}', '}'), ('{{baseurl}}', '}'), ('[baseurl]', '}'), ('{hostK', 'K'), ('{bankUrlK', 'K')])
def test_the_place_for_the_server_is_seen_also_without_its_brace(holder, closing):
    operations = read('bank.txt', as_text(holder, closing))
    assert urls(operations) == WHOLE
    # The samples were printed in the same font.
    assert operations[0]['request']['payload'] == {'email': 'a@b.example'} and operations[0]['response']['payload']['expires_in'] == 3600


@pytest.mark.parametrize('line', ['POST: {holder} {path}', 'POST\n{holder}{path}', 'URL: {holder}{path}\nMethod: POST', '{holder}{path} (POST)', 'HTTP Request: POST {holder}{path} HTTP/1.1', '• Endpoint: POST {holder}{path}', 'Request URL: {holder}{path}'])
@pytest.mark.parametrize('holder', ['{baseurlK', '{baseurl}'])
def test_wherever_the_address_of_an_api_stands(line, holder):
    assert urls(read('bank.txt', as_text(holder, 'K' if 'K' in holder else '}', line=line))) == WHOLE


@pytest.mark.parametrize('base', [['Where {0} is {1} for staging and {2} for production.'], ['{0} – Staging: {1}, Production: {2}'], ['{0} = {1} (staging)', '{0} = {2} (production)'], ['Base URL ({0}):', '', 'Staging', '{1}', '', 'Production', '{2}'], ['Base URL ({0}):', 'Production: {2}', 'Staging: {1}']])
@pytest.mark.parametrize('holder', ['{baseurlK', '{baseurl}'])
def test_however_the_server_is_told(base, holder):
    lines = [line.replace('{0}', holder).replace('{1}', TEST).replace('{2}', LIVE) for line in base]
    assert urls(read('bank.txt', as_text(holder, 'K' if 'K' in holder else '}', lines))) == WHOLE


@pytest.mark.parametrize('text', ['{"a": {"url": "x"}, "K": 1}', 'https://a.example/{id}/K', 'See {baseurl}/pay and {id}', 'the hosts/servers', '<url>/x</url>', '"server": "10.0.0.1/24"', 'The database URL/URI'])
def test_what_is_whole_stays(text):
    from collections import Counter
    assert document_braces.address(text, Counter()) == text


def printed(across=True):
    page = Printer()
    page.new_page()

    def mark():
        if across:
            # CONFIDENTIAL from corner to corner, letter by letter through the lines.
            c, s = math.cos(math.radians(50)), math.sin(math.radians(50))
            page.pages[-1].append(b'BT /text 90 Tf %.4f %.4f %.4f %.4f 150 200 Tm (CONFIDENTIAL) Tj ET' % (c, s, -s, c))
    mark()
    for line in ('1. INTRODUCTION', 'The integrator is a REST API, accepting XML requests.', 'Base URL ({baseurlK):', f'Staging: {TEST}', f'Production: {LIVE}'):
        page.write(60, line)
    for number, (name, path, about, fields, request, response) in enumerate(APIS, 2):
        page.new_page()
        mark()
        for line in (f'{number}. {name}', f'POST:  {{baseurlK{path}', about, 'Request Body'):
            page.write(60, line)
        for row in [('ATTRIBUTE', 'DESCRIPTION'), *(('\n'.join(field[:3]), field[3]) for field in fields)]:
            top = page.at['left']
            page.write(60, row[0])
            below, page.at['left'] = page.at['left'], top
            page.write(200, row[1])
            page.at['left'] = min(below, page.at['left'])
        page.write(60, 'Sample Request')
        page.write(60, request.replace('}', 'K'), 9, 'code')
        page.write(60, 'Sample Response')
        page.write(60, response.replace('}', 'K'), 9, 'code')
    return page.bytes()


def test_what_is_printed_across_the_page_is_no_text():
    operations = read('bank.pdf', printed())
    assert urls(operations) == WHOLE and [one['name'] for one in operations[1:]] == [name for name, *_ in APIS[1:]]
    assert 'CONFIDENTIAL' not in str(operations) and [one['preset'] for one in operations[1:]] == ['LookupDetails', 'ProcessTxn']


def test_the_type_below_a_name_is_no_part_of_it():
    fields = read('bank.pdf', printed())[2]['request']['fields']
    assert [(one['path'].split('.')[-1], one['required'], one['description']) for one in fields] == [(name, True, about) for name, _, _, about in APIS[2][3]]


@pytest.mark.parametrize('rows', [[['email\nstring\nmandatory', 'The email'], ['note\nstring\noptional', 'A note']], [['email string mandatory', 'The email'], ['note string optional', 'A note']], [['email', 'The'], ['string\nmandatory', 'email'], ['note\nstring\noptional', 'A note']]])
def test_a_cell_with_a_name_its_type_and_its_need(rows):
    (_, fields), = field_sides([['ATTRIBUTE', 'DESCRIPTION'], *rows])
    assert [(one['name'], one['type'], one['required'], one['description']) for one in fields] == [('email', 'string', True, 'The email'), ('note', 'string', False, 'A note')]


def test_fields_that_are_called_like_a_type_stay_fields():
    (_, fields), = field_sides([['Field', 'Description'], ['name', 'a'], ['date', 'b'], ['number', 'c'], ['text', 'd']])
    assert [one['name'] for one in fields] == ['name', 'date', 'number', 'text']


def test_a_bullet_with_a_type_begins_no_api():
    text = '# Fund\n\n## Enrol Saver\nEnrols a customer of mobile money as a saver.\n\nPOST https://uat.fund.example/enrol\n\nRequest parameters:\n\n- givenName (string, mandatory): \n- mobile (string, mandatory): E.164\n\nRequest:\n\n```\n{"givenName": "Jane", "mobile": "+256700000001"}\n```\n\nResponse:\n\n```\n{"enrolled": true, "saverNo": "S1"}\n```\n'
    operation, = read('fund.md', text.encode())
    assert operation['name'] == 'Enrol Saver' and operation['url'] == 'https://uat.fund.example/enrol' and operation['preset'] == 'CreateAccount'


def test_an_answer_that_says_no_is_the_failed_one():
    text = '# Fund\n\n## Receive contribution\nReceives the contribution of a teacher.\n\nPOST https://uat.fund.example/pay\n\nRequest:\n```\n{"tsc": "1", "amount": 5}\n```\nResponse when everything is fine:\n```\n{"answer": "OK", "entry": "E-1"}\n```\nThe other answer:\n```\n{"answer": "NO", "because": "Teacher not known"}\n```\n'
    operation, = read('fund.md', text.encode())
    assert operation['response']['payload']['answer'] == 'OK' and operation['errorResponse']['payload']['because'] == 'Teacher not known'


def test_the_api_that_gives_the_token_is_called_like_its_heading():
    names = [one['name'] for one in read('Bank.txt', as_text('{baseurlK', 'K'))]
    assert names[1:] == ['ACCOUNT VALIDATION', 'WALLET TO BANK TRANSFER'] and names[0].lower() == 'authorization'


def test_a_sample_that_explains_its_own_code_needs_no_question():
    said = as_text('{baseurl}').replace(b'<ResponseCode>00</ResponseCode>', b'<ResponseCode>00</ResponseCode>\n<ResponseMessage>Success</ResponseMessage>')
    def asked(document):
        result = parse_document('Bank.txt', document)
        attach_plan(result, document_plan.build(result, built_in()))
        return 'Which result codes mean success' in str(result['plan'])
    # Without the word nobody has said what 00 means.
    assert not asked(said) and asked(as_text('{baseurl}'))


def test_a_sample_that_is_a_list_does_not_stop_the_document():
    said = b'# Orders API\n\n## List orders\n\nGET https://api.shop.example/v1/orders\n\nResponse:\n\n```json\n{"status": "ok"}\n```\n\n```json\n[{"id": 1}, {"id": 2}]\n```\n'
    assert urls(read('Shop.md', said)) == ['https://api.shop.example/v1/orders']


def test_what_comes_back_is_no_parameter_of_the_address():
    said = b'# Shop API\n\n## Remove an order\n\n`DELETE https://api.shop.example/v1/orders/{orderId}`\n\nRequest:\n\n```json\n{"success": false, "message": "Unauthorized"}\n```\n\nResponse:\n\n```json\n{"success": true, "message": "Deleted"}\n```\n'
    one, = read('Shop.md', said)
    assert urls([one]) == ['https://api.shop.example/v1/orders/{orderId}'] and [p['name'] for p in one['parameters']] == ['orderId'] and one['errorResponse']


def test_a_number_that_the_answer_says_again_stays_in_the_answer():
    said = b'# Sacco API\n\n## Transfer Status\n\n`GET https://api.sacco.example/transfers/{transferReference}`\n\nResponse parameters\n\n| Field | Type | Description |\n|---|---|---|\n| transferReference | String | Our reference |\n| status | String | Status of the transfer |\n| bankReference | String | Reference of the bank |\n'
    one, = read('Sacco.md', said)
    assert list(one['response']['payload']) == ['transferReference', 'status', 'bankReference'] and [p['name'] for p in one['parameters']] == ['transferReference']
