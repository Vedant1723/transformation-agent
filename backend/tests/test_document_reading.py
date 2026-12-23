"""What the reader makes of a partner's document in the places where documents are careless: damaged samples, lists of fields, long files, and
text that is no API at all."""
import json

import pytest

from app.transformations import document_iso, document_reader, ocr
from app.transformations.document_parser import LONGEST_LIST, parse_document
from app.transformations.document_payloads import find_payloads
from partner_contracts import PARTNERS, Printer, excel, markdown, pdf, chapters, write


def read(text, name='contract.md'):
    return parse_document(name, text if isinstance(text, bytes) else text.encode())['operations']


def api(body, name='Bill Payment'):
    return read(f'# Tausi\n\n## {name}\n\nPOST https://x.example/pay\n\n{body}\n')[0]


# ---------------------------------------------------------------- samples

@pytest.mark.parametrize('sample, expected', [
    ('{"ref": "T1", "amount": 10.50,}', {'ref': 'T1', 'amount': 10.5}),
    ("{'ref': 'T1', 'paid': True, 'note': None}", {'ref': 'T1', 'paid': True, 'note': None}),
    ('{\n "ref": "T1", // our number\n "amount": 5 /* KES */\n}', {'ref': 'T1', 'amount': 5}),
    ('{“ref”: “T1”, “amount”: 5}', {'ref': 'T1', 'amount': 5}),
    ('{\n "ref": "T1"\n "amount": 5\n}', {'ref': 'T1', 'amount': 5}),
    ('{ref: "T1", amount: 5}', {'ref': 'T1', 'amount': 5}),
    ('{"ref": "T1", "items": [{"code": "A"}, ...]}', {'ref': 'T1', 'items': [{'code': 'A'}]}),
    ('{"account": 0077, "amount": 5}', {'account': '0077', 'amount': 5}),
])
def test_careless_samples_are_repaired(sample, expected):
    item = api(f'Request:\n\n```\n{sample}\n```')
    assert item['request']['payload'] == expected


def test_a_form_is_a_request_too():
    assert api('Request:\n\n```\nref=T1&account=7781&amount=100\n```')['request']['payload'] == {'ref': 'T1', 'account': '7781', 'amount': '100'}


def test_only_the_first_items_of_a_long_list_are_kept():
    """An export holds thousands of them, and they all have the same fields."""
    item = read(json.dumps({'items': [{'code': str(i)} for i in range(5000)]}), 'export.json')[0]
    assert len(item['request' if item['request'] else 'response']['payload']['items']) == LONGEST_LIST


def test_reading_grows_with_the_text_and_not_with_its_square():
    """Thousands of brackets that nobody closes: each one could begin a sample."""
    import time
    started = time.time()
    for piece in ('{', '[', '<a ', '{"a": {', '"a":', '**', '| a '):
        list(find_payloads(piece * (60_000 // len(piece))))
    assert time.time() - started < 10


# ---------------------------------------------------------------- lists and tables of fields

def test_fields_that_are_written_as_a_list():
    item = api('Request parameters:\n\n- **ref** (string, mandatory): our number\n- amount - decimal - required\n- note: string, optional\n\nResponse:\n\n- code (int): 0 when it worked\n- receipt (string)')
    assert set(item['request']['payload']) == {'ref', 'amount', 'note'} and set(item['response']['payload']) == {'code', 'receipt'}
    assert {f['name']: f.get('required') for f in item['request']['fields']} == {'ref': True, 'amount': True, 'note': False}


@pytest.mark.parametrize('text', [
    'Chapter 1: It was a dark night.\nMr. Darcy: a proud man, and rich.\nElizabeth: "Never," she said.\nLetter: string of words, mostly.',
    'Parties: the Bank and the Merchant.\nTerm: two years, renewable.\nFees: as agreed.\nNotice: thirty days, in writing.',
    'Name: Asha Rao\nPhone: 0700 000 111\nPosition: Integration lead\nCompany: Tausi',
])
def test_prose_with_colons_is_no_list_of_fields(text):
    with pytest.raises(ValueError, match='No request or response samples'):
        read(text, 'letter.txt')


def test_one_table_for_both_directions():
    rows = [['Field', 'Type', 'Request', 'Response'], ['ref', 'String', 'M', 'M'], ['amount', 'Decimal', 'M', ''], ['receipt', 'String', '', 'M']]
    item = api(markdown([('table', rows)]))
    assert set(item['request']['payload']) == {'ref', 'amount'} and set(item['response']['payload']) == {'ref', 'receipt'}


def test_a_table_without_a_label_below_a_get_is_its_answer():
    text = markdown([('table', [['Field', 'Description'], ['total', 'Sum of all deposits'], ['count', 'Number of deposits']])])
    item = read(f'# Tausi\n\n## Daily Summary\n\nGET https://x.example/summary\n\n{text}\n')[0]
    assert item['request'] is None and set(item['response']['payload']) == {'total', 'count'}


def test_several_tables_in_one_sheet():
    rows = [['Bill Enquiry'], ['Request'], ['Field', 'Type', 'M/O'], ['account', 'String', 'M'], [], ['Response'], ['Field', 'Type', 'M/O'], ['name', 'String', 'M'], ['due', 'Decimal', 'O'],
            [], ['Bill Payment'], ['Request'], ['Field', 'Type', 'M/O'], ['ref', 'String', 'M'], ['amount', 'Decimal', 'M']]
    enquiry, payment = read(excel({'APIs': rows}), 'fields.xlsx')
    assert (enquiry['name'], set(enquiry['request']['payload']), set(enquiry['response']['payload'])) == ('Bill Enquiry', {'account'}, {'name', 'due'})
    assert (payment['name'], set(payment['request']['payload'])) == ('Bill Payment', {'ref', 'amount'})


def test_a_table_goes_on_over_the_page():
    """The header is printed once, and the pages have a running header and a number."""
    page, names = Printer(), [f'field{i:02}' for i in range(50)]
    for number, some in enumerate((names[:30], names[30:]), 1):
        page.new_page()
        page.at['left'] = 800
        page.write(60, 'Tausi Energy - Confidential', 8)
        page.at['left'] = 740
        rows = ([] if number > 1 else [('Bill Payment', 16, 'bold'), ('POST https://x.example/pay', 10, 'text'), ('Request parameters', 10, 'bold')])
        for text, size, font in rows:
            page.write(60, text, size, font)
        for row in ([['Field', 'Type', 'Mandatory', 'Description']] if number == 1 else []) + [[name, 'String', 'Yes', f'Meaning of {name}'] for name in some]:
            top = page.at['left']
            for x, value in zip((60, 200, 270, 340), row):
                page.at['left'] = top
                page.write(x, value, 9)
        page.at['left'] = 70
        page.write(280, str(number), 8)
    [item] = read(page.bytes(), 'contract.pdf')
    assert list(item['request']['payload']) == names


# ---------------------------------------------------------------- what is no API

def test_chapters_about_other_things_are_left_out():
    text = '# Tausi\n\n## Revision history\n\n| Version | Date |\n|---|---|\n| 1.0 | 2026-01-01 |\n\n## Bill Payment\n\nPOST https://x.example/pay\n\nRequest:\n\n{"ref": "T1", "amount": 5}\n\n' \
           '## Contacts\n\n| Name | Phone |\n|---|---|\n| Asha Rao | 0700000111 |\n\n## Glossary\n\nAPI: a way for programs to talk.\n'
    result = parse_document('contract.md', text.encode())
    assert [item['name'] for item in result['operations']] == ['Bill Payment']
    assert {'Revision history', 'Contacts', 'Glossary'} <= set(result['leftOut'])


# ---------------------------------------------------------------- ISO 8583

def test_messages_of_numbered_fields():
    text = markdown([('title', 'Kaskazi Bank'), ('heading', 'Payment'), ('text', 'Posts a payment. Message type 0200, answer 0210.'),
                     ('table', [['Field', 'Name', 'Format', '0200', '0210'], ['3', 'Processing code', 'n 6', 'M', 'M'], ['4', 'Amount', 'n 12', 'M', 'M'], ['11', 'STAN', 'n 6', 'M', 'M'],
                                ['37', 'Retrieval reference', 'an 12', 'M', 'M'], ['39', 'Response code', 'an 2', '', 'M'], ['102', 'Account', 'ans 28', 'M', '']])])
    [item] = read(text)
    assert item['request']['format'] == item['response']['format'] == 'ISO'
    assert {'0', '3', '4', '11', '37', '102'} <= set(item['request']['payload']) and '39' not in item['request']['payload'] and '39' in item['response']['payload']
    assert document_iso.is_message(item['request']['payload']) and not document_iso.is_message({'a': 1})


# ---------------------------------------------------------------- large files

def test_a_long_pdf_is_read_as_far_as_there_is_time(monkeypatch):
    data = pdf([part for _ in range(3) for part in chapters(PARTNERS['energy'])])
    monkeypatch.setattr(document_reader, 'MAX_PAGES', 2)
    result = parse_document('long.pdf', data)
    assert result['operations'] and any('Only the first 2 of' in warning for warning in result['warnings'])


def test_a_document_without_end_is_read_from_its_beginning(monkeypatch):
    from app.transformations import document_parser
    monkeypatch.setattr(document_parser, 'MAX_BLOCKS', 40)
    result = parse_document('long.md', write('md', PARTNERS['energy']) + b'\n\nmore' * 5000)
    assert result['operations'][0]['name'] == 'Meter Enquiry' and any('very long' in warning for warning in result['warnings'])


def test_a_sheet_of_data_ends_early(monkeypatch):
    monkeypatch.setattr(document_reader, 'MAX_ROWS', 5)
    [block] = [b for b in document_reader.read_xlsx(excel({'Log': [['Field', 'Type']] + [[f'f{i}', 'String'] for i in range(50)]})) if b.kind == 'table']
    assert len(block.rows) == 5


# ---------------------------------------------------------------- scans

@pytest.mark.skipif(not ocr.available(), reason='Tesseract is not installed.')
def test_a_scanned_contract(monkeypatch):
    import io
    import pdfplumber
    monkeypatch.setenv('DOCUMENT_OCR', 'on')
    with pdfplumber.open(io.BytesIO(pdf(chapters(PARTNERS['energy'], fields=False)))) as book:
        pages = [page.to_image(resolution=200).original.convert('L') for page in book.pages[:1]]
    scan = io.BytesIO()
    pages[0].save(scan, 'PDF', save_all=True, append_images=pages[1:], resolution=200)
    first = parse_document('scan.pdf', scan.getvalue())['operations'][0]
    assert (first['name'], first['url']) == ('Meter Enquiry', 'https://api.tausi-energy.example/v1/meters/enquiry')
    assert (set(first['request']['payload']), set(first['response']['payload'])) == ({'requestId', 'meterNumber'}, {'responseCode', 'customerName', 'debt'})
