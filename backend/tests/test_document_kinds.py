"""Which type a partner's messages have, samples with "....", and cURL commands: in documents and pasted."""
import json
import re

import pytest

from app.services import paste
from app.services.presets import built_in
from app.services.template_work import _format
from app.transformations import document_curl, document_iso, document_plan
from app.transformations.document_parser import parse_document
from app.transformations.document_payloads import find_payloads
from app.transformations.workbench import leaves, normalize

REPLY = '{"status": "00", "message": "Paid", "receiptNo": "R1"}'
ISO = {'0': '0200', '3': '500000', '4': '000000050000', '7': '1224123000', '11': '000123', '32': '581200', '41': 'TERM0001', '49': '404', '102': '7781'}


def names(sample):
    found = set()
    for path, _ in leaves(normalize(sample['payload'], sample['format'])):
        path = [re.sub(r'\{[^}]*\}', '', str(part)) for part in path]
        found |= {'.'.join(path[at:]) for at in range(len(path))}
    return found


def api(request, response=REPLY, intro='', url='POST https://p.example/pay', own=''):
    text = f'# Kilima API\n\n{intro}\n\n## 1. Pay Bill\nPosts a payment. {own}\n\n{url}\n\nRequest:\n\n{request}\n\nResponse:\n\n{response}\n'
    return parse_document('kilima.md', text.encode())['operations'][0]


def fenced(text):
    return f'```\n{text}\n```'


@pytest.mark.parametrize('line,has', [
    ('"signature": "...."', 'signature'), ('"signature": ....', 'signature'), ('"signature": MIIB....', 'signature'), ('"signature": "MIIB"....', 'signature'), ('"signature": "MIIB....', 'signature'), ('"signature": …', 'signature'),
    ('"items": [ {"code": "A"}, .... ]', 'items.0.code'), ('"items": [ {"code": "A"} .... {"code": "B"} ]', 'items.0.code'), ('"items": [ {"code": "A"}, {....} ]', 'items.0.code'), ('"items": [ {"code": "A"} "...." ]', 'items.0.code'),
    ('"items": [ {"code": "A"}, . . . ]', 'items.0.code'), ('"items": [ {"code": "A"}, etc ]', 'items.0.code'), ('"items": [ {"code": "A"}, .. ]', 'items.0.code'), ('....', 'amount'), ('"items": [....]', 'amount')])
@pytest.mark.parametrize('last', [True, False])
def test_dots_in_json_stand_for_what_is_not_shown(line, has, last):
    rows = ['"meterNo": "1"', '"amount": 500', line] if last else ['"meterNo": "1"', line, '"amount": 500']
    item = api(fenced('{\n  ' + ',\n  '.join(rows) + '\n}'))
    assert item['request']['format'] == 'JSON' and {'meterNo', 'amount', has} <= names(item['request']) and item['response']
    assert '..' not in json.dumps(item['request']['payload']).replace('MIIB...', '') and len(item['request']['payload'].get('items') or []) < 3


@pytest.mark.parametrize('line,has', [
    ('<Signature>....</Signature>', 'Signature'), ('<ds:Signature>\n<ds:SignedInfo>....</ds:SignedInfo>\n....\n</ds:Signature>', 'SignedInfo'), ('<items><item><code>A</code></item>....</items>', 'items.item.code'), ('....', 'amount'), ('<....>', 'amount'),
    ('<items>\n<item>....\n</items>', 'amount'), ('<!-- .... -->', 'amount'), ('<MeterName>x</metername>', 'MeterName')])
def test_dots_in_xml_and_tags_that_are_not_closed(line, has):
    item = api(fenced(f'<PayRequest>\n<meterNo>1</meterNo>\n{line}\n<amount>500</amount>\n</PayRequest>'))
    assert item['request']['format'] == 'XML' and {'meterNo', 'amount', has} <= names(item['request']) and '..' not in item['request']['payload'].replace('<!-- .... -->', '')


def test_the_html_of_a_page_is_not_repaired_into_a_sample():
    assert not [one for one in find_payloads('<form>\n<label>Name</label>\n<input type="text" name="n">\n<label>City</label>\n</form>') if one[2]]


def lines(pattern, first='MTI', sign=' : '):
    return '\n'.join((first if name == '0' else pattern % int(name)) + sign + value for name, value in ISO.items())


def packed(message):
    bits = ''.join('1' if at == 1 or str(at) in message else '0' for at in range(1, 129))
    return message['0'] + f'{int(bits, 2):032X}' + ''.join((f'{len(value):02d}' if name in ('32', '102') else '') + value for name, value in message.items() if name != '0')


@pytest.mark.parametrize('said', [
    lines('%d', '0', '='), lines('DE%d'), lines('Field %03d', sign=': '), lines('[%03d]', '[000]', ' '), lines('[%03d]', '[000]', ' = [').replace('\n', ']\n') + ']', lines('DE %d', sign=' ').replace('MTI ', 'MTI: '),
    lines('%d', '0', '=').replace('\n41=', '\n....\n41='), '\n'.join(reversed(lines('DE%d').splitlines())), packed(ISO), '0171' + packed(ISO), 'ISO016000050' + packed(ISO),
    '<isomsg>\n' + '\n'.join(f'<field id="{name}" value="{value}"/>' for name, value in ISO.items()) + '\n....\n</isomsg>', '\n'.join(f'<field id="{name}" value="{value}"/>' for name, value in ISO.items()),
    json.dumps({'MTI' if name == '0' else f'DE{name}': value for name, value in ISO.items()}, indent=1), json.dumps({'mti': '0200', 'fields': {name: value for name, value in ISO.items() if name != '0'}}, indent=1)])
def test_every_way_of_writing_an_iso_message(said):
    item = api(fenced(said), fenced(lines('%d', '0', '=').replace('0200', '0210') + '\n39=00'), 'The interface follows ISO 8583.', '')
    assert item['request']['format'] == 'ISO' and {name: value for name, value in item['request']['payload'].items()} == ISO
    assert _format(paste.readable(said)) == 'ISO'


def test_json_with_numbered_fields_over_http_stays_json():
    said = json.dumps({'MTI' if name == '0' else f'DE{name}': value for name, value in ISO.items()})
    assert api(fenced(said), own='Send JSON.')['request']['format'] == 'JSON'
    assert document_iso.spoken({'1': 'a', '2': 'b', '3': 'c'}) is None


TABLE = '| Field | Type | Mandatory | Description |\n|---|---|---|---|\n| meterNo | String | M | Meter |\n| items | Array | M | Items |\n| items.code | String | M | Code |\n| amount | Decimal | M | Amount |\n| signature | String | M | Signature |'


@pytest.mark.parametrize('intro,url,own,want', [
    ('', 'POST https://p.example/pay', '', ('JSON', 'JSON')), ('All messages are XML over HTTPS.', 'POST https://p.example/pay', '', ('XML', 'XML')), ('A SOAP 1.1 service.', 'POST https://p.example/pay', '', ('XML', 'XML')),
    ('', 'POST https://p.example/Pay.asmx', '', ('XML', 'XML')), ('We used XML before.', 'POST https://p.example/pay', 'Content-Type: application/json', ('JSON', 'JSON')), ('Dates follow the XML Schema types.', 'POST https://p.example/pay', '', ('JSON', 'JSON')),
    ('', 'POST https://p.example/pay', 'The request is sent as XML. The response is returned as JSON.', ('XML', 'JSON'))])
def test_the_type_of_an_api_that_only_has_field_tables(intro, url, own, want):
    item = api(TABLE, TABLE.replace('meterNo', 'status'), intro, url, own)
    assert (item['request']['format'], item['response']['format']) == want
    assert {'meterNo', 'amount'} <= names(item['request']) and all(row.get('path') for row in item['request']['fields'] if row['name'] in ('meterNo', 'amount'))


def test_what_a_sample_left_out_comes_from_its_field_table():
    item = api(fenced('{"meterNo": "1", ...., "signature": "...."}') + '\n\n' + TABLE)
    assert item['request']['payload'] == {'meterNo': '1', 'signature': '', 'items': [{'code': ''}], 'amount': 0}
    item = api(fenced('<Pay><meterNo>1</meterNo><items>....</items><signature>....</signature><amount>1</amount></Pay>') + '\n\n' + TABLE)
    assert {'items.code', 'signature'} <= names(item['request'])


# ---------------------------------------------------------------- cURL

BODY = '{"accountNo": "7781", "amount": 500, "reference": "T1"}'
URL = 'https://p.example/api/v1/bills/pay'
COMMANDS = {
    'postman': f"curl --location '{URL}' \\\n--header 'Content-Type: application/json' \\\n--data '{BODY}'", 'glued': f"curl -XPOST {URL} -H\"Content-Type: application/json\" -d'{BODY}'", 'equals': f"curl --request=POST --url={URL} --data='{BODY}'",
    'windows': f'curl -X POST "{URL}" ^\n -d "{BODY.replace(chr(34), chr(92) + chr(34))}"', 'browser on windows': f'curl ^"{URL}^" ^\n --data-raw ^"{BODY.replace("{", "^{").replace("}", "^}").replace(chr(34), "^" + chr(92) + "^" + chr(34))}^"',
    'dollar': f"curl '{URL}' --data-raw $'{BODY}' --compressed", 'powershell': f"curl.exe -X POST {URL} `\n -d '{BODY}'", 'pretty quotes': f'curl -X POST “{URL}” -d ‘{BODY}’', 'long dashes': f"curl –request POST '{URL}' \\\n–data-raw '{BODY}'",
    'no backslashes': f"curl -X POST {URL}\n -H 'Accept: */*'\n -d '{BODY}'", 'heredoc': f'curl -X POST {URL} -d @- <<EOF\n{BODY}\nEOF', 'form': f"curl {URL} -d accountNo=7781 \\\n -d 'amount=500&reference=T1'", 'multipart': f"curl {URL} -F 'accountNo=\"7781\"' -F amount=500 -F reference=T1",
    'json': f"curl --json '{BODY}' {URL}", 'terminal': f"$ curl -X POST {URL} \\\n> -d '" + BODY.replace(', ', ',\n> ') + "'", 'quotes lost': f'curl -X POST {URL} -d {BODY}', 'breaks lost': f"curl --request POST \\--url '{URL}' \\--data '{BODY}'"}


@pytest.mark.parametrize('command', COMMANDS.values(), ids=COMMANDS)
def test_every_way_of_writing_a_curl_command(command):
    found, = document_curl.find(command)
    assert (found.method, found.url) == ('POST', URL)
    item = api(fenced(command), url='')
    assert (item['name'], item['method'], item['url']) == ('Pay Bill', 'POST', URL) and {'accountNo', 'amount', 'reference'} <= names(item['request']) and item['response']
    known = paste.recognise(f'# Pay a bill\n{command}\n\n{REPLY}')
    assert known['kind'] == 'curl' and known['title'] == 'Pay a bill' and set(json.loads(known['request'])) == {'accountNo', 'amount', 'reference'} and json.loads(known['response'])['receiptNo'] == 'R1'


def test_what_a_get_sends_stands_in_its_address():
    assert json.loads(paste.recognise("curl -G https://p.example/bills -d account=1 --data-urlencode 'cur=K S'")['request']) == {'account': '1', 'cur': 'K S'}
    assert json.loads(paste.recognise('curl https://p.example/v1/payments/TX-1001/status')['request']) == {'id': 'TX-1001'}


def called(method, path, body=None):
    return f"curl --location --request {method} 'https://p.example/api/v1/{path}'" + (f" \\\n--header 'Content-Type: application/json' \\\n--data-raw '{json.dumps(body, indent=2)}'" if body else '')


FIVE = [('LookupDetails', called('POST', 'customer/validate', {'accountNo': '1', 'billerCode': 'X'}), {'status': '00', 'customerName': 'Jane', 'balance': 5}),
        ('ProcessTxn', called('POST', 'bill/payment', {'accountNo': '1', 'amount': 5, 'transactionId': 'T'}), {'status': '00', 'receiptNo': 'R'}),
        ('TxnStatus', called('GET', 'payment/status/T1'), {'transactionId': 'T1', 'transactionStatus': 'SUCCESS'}),
        ('CreateAccount', called('POST', 'customer/register', {'firstName': 'J', 'lastName': 'D', 'phoneNumber': '1', 'dateOfBirth': '1990-01-01'}), {'status': '00', 'accountNo': '9'}),
        ('AccountStatus', called('GET', 'account/status?accountNo=1'), {'accountNo': '1', 'accountStatus': 'ACTIVE'})]


@pytest.mark.parametrize('replies', [True, False])
@pytest.mark.parametrize('name', ['curls.md', 'curls.txt'])
def test_a_document_of_curl_commands_and_which_of_ours_each_is(name, replies):
    text = '\n\n'.join(command + ('\n\n' + json.dumps(reply) if replies else '') for _, command, reply in FIVE)
    document = parse_document(name, text.encode())
    plan = document_plan.build(document, built_in())
    assert sorted(op['preset'] for op in plan['operations']) == sorted(ours for ours, *_ in FIVE)
    assert all(item['request'] and bool(item['response']) == replies for item in document['operations'])
    assert paste.recognise(text)['kind'] == 'document' and parse_document('curl.txt', text.replace('p.example', 'api.kilima.co.ke').encode())['partner'] == 'Kilima'


def test_two_examples_of_one_api_are_one_and_two_actions_at_one_address_are_two():
    text = 'curl "https://p.example/list?page=1"\n\ncurl "https://p.example/list?page=2&sort=name"\n\ncurl "https://p.example/api?action=topup&amount=5"\n\ncurl "https://p.example/api?action=status&id=5"\n'
    assert len(parse_document('a.txt', text.encode())['operations']) == 3


def test_a_login_is_no_payment():
    text = called('POST', 'collection/token/', {'grant_type': 'client_credentials'}) + '\n\n{"access_token": "x", "expires_in": 3600}'
    assert not document_plan.build(parse_document('a.txt', text.encode()), built_in())['operations']


@pytest.mark.parametrize('text', ['curl -d ' * 15_000, "curl -d '" * 12_000, "curl -X POST https://p.example/a -d '{" + '"a":1,' * 20_000, '"a": "' + '.' * 60_000, '<Pay>' + '<a>1</a><b>' * 9_000, 'curl <<EOF\n' * 10_000])
def test_hostile_text_is_read_quickly(text):
    import time
    began = time.perf_counter()
    list(find_payloads(text))
    paste.recognise(text)
    assert time.perf_counter() - began < 12
