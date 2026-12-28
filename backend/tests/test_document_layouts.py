"""How partners lay out a contract: labels that are larger than the name of the API, samples over two pages, and what an answer is when nothing in it says success."""
import io

import pytest

from app.transformations import document_codes, purpose
from app.transformations.document_parser import parse_document
from app.transformations.document_reader import gutter
from app.transformations.document_sections import read_fields

canvas = pytest.importorskip('reportlab.pdfgen.canvas')
REPLY = {'ACCOUNT_NUMBER': '1100000854', 'CLIENT_NAME': 'DOE JANE ATIM'}


def lookup(size=11, split=True, url='https://{base url}/api/CustomerInfo/customerInfobyPhone', post='Staging POST:'):
    """A customer lookup as a bank prints it: tables without lines, the type below the name, a comma too many, and a page that ends inside a sample."""
    out = io.BytesIO()
    page = canvas.Canvas(out, pagesize=(595, 842))
    number, y = [9], 760

    def frame():
        number[0] += 1
        page.setFont('Helvetica', 10)
        page.drawString(75, 800, 'Lakeshore Savings Bank')
        page.drawRightString(520, 800, 'MNO API Documentation')
        page.drawCentredString(290, 40, str(number[0]))
    frame()
    big, bold, plain = ('Helvetica-Bold', 11), ('Helvetica-Bold', 10), ('Helvetica', 10)
    lines = [(big, '1. INTRODUCTION'), (plain, 'Base URL ({base url}):'), (plain, 'Staging: https://w2b-uat.lakeshore.example.co.ug'), (plain, 'Production: https://w2b.lakeshore.example.co.ug'), None,
             (big, '5. Customer KYC'), None, (bold, 'Customer Details by Phone Number'), (plain, 'This provides information about Account holder; you are required to pass the msisdn and the Operator.'), None,
             (plain, post), (plain, url), None, (bold, 'Request Body'), (bold, 'ATTRIBUTE', 'DESCRIPTION'), (plain, 'phoneNumber string mandatory', 'The Phone Number Required for'), (plain, '', 'verification'), None,
             (('Helvetica-Bold', size), 'Response Body'), None, (bold, 'ATTRIBUTE', 'DESCRIPTION'), (plain, 'ACCOUNT_NUMBER', 'This is the account number of the client'), (plain, 'string mandatory', ''),
             (plain, 'CLIENT_NAME', 'This is the Full names of the customer'), (plain, 'string mandatory', 'attached to the account'), None, (bold, 'Sample Request'), (plain, '{'), 'page' if split else None,
             (plain, '"phoneNumber": "705000003"'), (plain, '}'), None, (bold, 'Sample Response'), None, (plain, '{'), (plain, '"ACCOUNT_NUMBER": "1100000854",'), (plain, '"CLIENT_NAME": "DOE JANE ATIM",'), (plain, '}')]
    for line in lines:
        if line == 'page':
            page.showPage()
            frame()
            y = 760
        elif line:
            page.setFont(*line[0])
            for x, text in zip((75, 300), line[1:]):
                page.drawString(x, y, text)
        y -= 14
    page.save()
    return out.getvalue()


@pytest.mark.parametrize('size', [10, 11, 14])
@pytest.mark.parametrize('split', [True, False])
def test_a_label_that_is_larger_than_the_name_of_the_api_is_no_other_api(size, split):
    found = parse_document('mno.pdf', lookup(size, split))
    assert [(o['name'], o['method'], o['url']) for o in found['operations']] == [('Customer Details by Phone Number', 'POST', 'https://w2b-uat.lakeshore.example.co.ug/api/CustomerInfo/customerInfobyPhone')]
    item = found['operations'][0]
    assert (item['request']['payload'], item['response']['payload']) == ({'phoneNumber': '705000003'}, REPLY)
    # The type below a name belongs to it, and so does the rest of what is said about it.
    assert [(f['path'], f.get('type'), f['description']) for f in item['response']['fields']] == [('ACCOUNT_NUMBER', 'string', 'This is the account number of the client'), ('CLIENT_NAME', 'string', 'This is the Full names of the customer attached to the account')]
    if split:
        assert found['partner'] == 'Lakeshore Savings Bank'  # It stands at the top of every page.


@pytest.mark.parametrize('post,url', [('POST:', '{base url}/api/CustomerInfo/customerInfobyPhone'), ('UAT POST', 'https://{base_url}/api/CustomerInfo/customerInfobyPhone'), ('POST', 'https://w2b-uat.lakeshore.example.co.ug/api/CustomerInfo/customerInfobyPhone')])
def test_a_method_above_its_address(post, url):
    item = parse_document('mno.pdf', lookup(url=url, post=post))['operations'][0]
    assert (item['method'], item['url']) == ('POST', 'https://w2b-uat.lakeshore.example.co.ug/api/CustomerInfo/customerInfobyPhone')


def test_a_larger_heading_still_ends_an_api_that_is_complete():
    text = '# Bank\n\n## Pay\n\nPays a bill.\n\nPOST https://a.example/pay\n\nRequest\n```\n{"a": "1"}\n```\nResponse\n```\n{"ok": true}\n```\n\n# Error Response\n\n```\n{"ok": false, "why": "x"}\n```\n'
    pay = parse_document('a.md', text.encode())['operations'][0]
    assert (pay['request']['payload'], pay['response']['payload']) == ({'a': '1'}, {'ok': True})


def test_the_type_below_a_name_in_one_line():
    fields = read_fields([['ATTRIBUTE', 'DESCRIPTION'], ['NAME', 'Who'], ['string mandatory', 'it is'], ['date mandatory', 'When']])
    assert [(f['name'], f.get('type'), f['description']) for f in fields] == [('NAME', 'string', 'Who it is'), ('date', None, 'When')]


def test_a_table_without_lines_is_no_page_with_two_columns():
    row = lambda *cells: [(text, x, x + 100) for text, x in cells]
    rows = [row(('ATTRIBUTE', 70), ('DESCRIPTION', 300))] + [row((f'field{i}', 70), ('It says', 300)) if i % 3 == 0 else row(('more words', 300)) for i in range(15)] + [row(('text', 70)) for _ in range(6)]
    assert gutter(rows, 595) is None
    assert gutter(rows[1:], 595) is not None  # Without the header nobody can tell.


@pytest.mark.parametrize('said,good', [
    ('00 = posted, 08 = already posted (treat as success), any other = error', ['00', '08']), ('200 or 201 success, 4xx error in the request', ['200', '201']), ('1 success, 0 failure', ['1']), ('0 success, 1 pending, 2 failed', ['0']),
    ('00 and 10 are successful, 14 is an error', ['00', '10']), ('S for success, F for failure', ['S']), ('000 = approved, 026 = duplicate, counts as success', ['000', '026']), ('0 = OK, 1 or 2 = failed', ['0']),
    ('4 Successful payments and 12 failed ones', None), ('08 = already posted', None), ('A pending payment', None)])
def test_every_value_that_means_success(said, good):
    found = document_codes.success({'description': said}, [])
    assert (found and found[0]) == good


def test_what_an_api_is_called_when_it_says_what_is_done():
    assert purpose.name_words('Buying units') == ['buy', 'units'] and purpose.name_words('Checking a balance')[0] == 'check' and purpose.name_words('Billing report')[0] == 'billing'
