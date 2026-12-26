"""What only the description of a field says: an example, how a date is written, cents, and who has to give the value."""
import pytest

from app.transformations import document_formats as formats
from test_generation_acceptance import client  # noqa: F401
from test_onboarding import post


@pytest.mark.parametrize('text, value', [
    ('Phone number, e.g. 254712345678', '254712345678'), ('Example: 2026-12-01 10:00:00', '2026-12-01 10:00:00'), ('(eg INV-001)', 'INV-001'), ('For example "Mobile Money"', 'Mobile Money'), ('Exemple : 24206812345', '24206812345'),
    ('Example value: KES', 'KES'), ('Example 7701, the number on the meter', '7701'), ('e.g. for a bank', ''), ('e.g. customer name', ''), ('Sample rate', ''), ('Number of the customer', '')])
def test_an_example_in_a_description(text, value):
    assert formats.example(text) == value


@pytest.mark.parametrize('text, pattern', [
    ('Date format: yyyyMMddHHmmss', 'yyyyMMddHHmmss'), ('Format YYYY-MM-DD HH:MM:SS', 'yyyy-MM-dd HH:mm:ss'), ('dd/MM/yyyy', 'dd/MM/yyyy'), ('mm/dd/yyyy', 'MM/dd/yyyy'), ('DD-MMM-YYYY', 'dd-MMM-yyyy'),
    ('YYYY-MM-DDTHH:mm:ssZ', "yyyy-MM-dd'T'HH:mm:ss'Z'"), ('Unix timestamp in milliseconds', 'epoch milliseconds'), ('epoch time', 'epoch seconds'), ('YYYYMM', ''), ('Date of payment', ''), ('ISO 8601', '')])
def test_how_a_date_is_written(text, pattern):
    assert formats.date_pattern(text) == pattern


@pytest.mark.parametrize('text, cents', [('Amount in cents', True), ('Amount in the smallest currency unit', True), ('with 2 implied decimals', True), ('Montant en centimes', True), ('Amount in KES', False), ('Amount in KES, not in cents', False)])
def test_cents(text, cents):
    assert formats.in_cents(text) == cents


def request(client, preset='ProcessTxn', **fields):  # noqa: F811
    """fields: {name: (description, extra)} of a field table without any sample."""
    side = {'format': 'JSON', 'built': True, 'payload': {name: 0 if extra.get('type') == 'number' else '' for name, (_, extra) in fields.items()},
            'fields': [{'name': name, 'path': name, 'description': said, 'required': True, **extra} for name, (said, extra) in fields.items()]}
    data = post(client, 'onboard', {'preset': preset, 'run_tests': False, 'request': side})
    return {row['target_field']: row for row in data['request']['result']['mappings']}, data


def test_a_date_in_the_way_of_the_partner(client):  # noqa: F811
    rows, _ = request(client, meterNo=('Meter number of the customer', {}), amount=('Amount paid', {'type': 'number'}), paidAt=('Time of the payment, yyyyMMddHHmmss', {}))
    assert rows['paidAt']['source_field'] == 'txn.ts' and rows['paidAt']['format'].endswith('>yyyyMMddHHmmss') and not rows['paidAt']['check']


def test_an_amount_in_cents_is_looked_at(client):  # noqa: F811
    """A wrong factor would take a hundred times too much, and UGX has no cents."""
    rows, _ = request(client, meterNo=('Meter number', {}), amount=('Amount in cents', {'type': 'number'}))
    assert rows['amount']['format'] == 'times:100' and rows['amount']['check'] and rows['amount']['reason'] == 'The document says: “Amount in cents”'


def test_who_calls_is_no_question_for_the_customer(client):  # noqa: F811
    rows, data = request(client, meterNo=('Meter number', {}), amount=('Amount', {'type': 'number'}), token=('Token', {}), partnerId=('Partner id', {}), action=('Action', {}),
                         packageCode=('Package that is bought', {}), paymentMethod=('Payment method', {'enum': ['CASH', 'CARD', 'MOBILE_MONEY']}))
    assert [rows[name]['source_field'] for name in ('token', 'partnerId', 'action')] == ['', '', ''] and {'token', 'partnerId', 'action'} <= set(data['open'])
    assert rows['paymentMethod']['source_field'] == '=MOBILE_MONEY' and rows['packageCode']['source_field'] == 'orderDetails.packageCode'
    assert all(rows[name]['check'] for name in ('token', 'partnerId', 'action', 'packageCode'))
    assert not rows['paymentMethod']['check']  # Of cash, card and mobile money only the last one can be ours.


def test_the_time_of_a_message(client):  # noqa: F811
    rows, _ = request(client, 'LookupDetails', meterNo=('Meter number', {}), timestamp=('Timestamp', {}))
    assert rows['timestamp']['source_field'].startswith('@now:') and rows['timestamp']['check']
    rows, _ = request(client, 'LookupDetails', meterNo=('Meter number', {}), timestamp=('Timestamp', {'type': 'number'}))
    assert rows['timestamp']['source_field'] == '@now:epoch milliseconds'
    rows, _ = request(client, 'LookupDetails', meterNo=('Meter number', {}), timestamp=('Timestamp, dd/MM/yyyy HH:mm', {}))
    assert rows['timestamp']['source_field'] == '@now:dd/MM/yyyy HH:mm' and not rows['timestamp']['check']


def test_a_login_alone_is_the_one_of_the_customer(client):  # noqa: F811
    rows, _ = request(client, username=('Username', {}), packageId=('Package id', {}), amount=('Amount', {'type': 'number'}))
    assert (rows['username']['source_field'], rows['packageId']['source_field']) == ('orderDetails.accountNumber', 'orderDetails.packageId')


def test_how_many_travel_is_nobody(client):  # noqa: F811
    rows, _ = request(client, 'LookupDetails', **{'from': ('From', {}), 'to': ('To', {}), 'date': ('Date', {}), 'passengers': ('Passengers', {'type': 'number'})})
    assert rows['passengers']['source_field'] == 'customerParameters.passengers' and rows['date']['source_field'] == 'customerParameters.date'


@pytest.mark.parametrize('name', ['transferReference', 'payoutRef', 'saleRef'])
def test_the_reference_of_what_moves_money_is_ours(client, name):  # noqa: F811
    rows, _ = request(client, accountNo=('Account', {}), amount=('Amount', {'type': 'number'}), **{name: ('Reference', {})})
    assert rows[name]['source_field'] == 'txn.ref'


def test_who_receives_the_money_is_not_the_biller(client):  # noqa: F811
    rows, _ = request(client, receiverName=('Name of the receiver', {}), amount=('Amount', {'type': 'number'}))
    assert rows['receiverName']['source_field'] == 'orderDetails.receiverName'
