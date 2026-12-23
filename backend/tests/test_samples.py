"""Made-up samples look like a payment in the country of the template, and never stand in the way of a template that needs something else."""
import json
from datetime import datetime, timezone

import pytest

from app.biller_ai import countries
from app.services import samples, template_work
from app.services.samples import made
from app.transformations.runtime_client import FreeMarkerRuntimeClient
from tests.test_biller_ai import org  # noqa: F401
from tests.test_template_learning import java  # noqa: F401

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
START = '<#assign body = JsonUtils.getJsonAsMap(input)>\n'
REAL = FreeMarkerRuntimeClient.execute


def body(template, direction='REQUEST', fmt='JSON', opco='KE'):
    text, headers, properties = made(START + template, direction, fmt, opco, NOW)
    return json.loads(text) if fmt == 'JSON' else text, headers, properties


def test_a_request_holds_what_a_payment_holds():
    got, headers, properties = body('{"a": "${body.request.payer.account.details.msisdn}", "b": "${body.request.payer.txnAmount.total?number}", "c": "${body.request.payer.txnAmount.currency}", "d": "${body.request.txn.ref}", "e": "${body.request.orderDetails.accountNumber}", '
                                    '"f": "${body.request.txn.ts}", "g": "${body.request.customer.lastName}", "h": "${body.addProps.apiKey}", "i": "${body.headers.country}", "j": "${body.request.bill.dueDate}", "k": "${body.request.txn.externalId}"}')
    assert got['payer'] == {'account': {'details': {'msisdn': '0733000000'}}, 'txnAmount': {'currency': 'KES', 'total': 500}} and got['orderDetails'] == {'accountNumber': '5550001112'}
    assert got['txn']['ts'] == '2026-12-23T10:15:00Z' and got['customer'] == {'lastName': 'Doe'} and got['bill'] == {'dueDate': '2027-01-02'} and (headers, properties) == ({'country': 'KE'}, {'apiKey': 'demo-key'})
    # Two references are told apart.
    assert {got['txn']['ref'], got['txn']['externalId']} == {'TXN261223001', 'TXN261223002'}


@pytest.mark.parametrize('text,expected', [('+254${body.request.msisdn}', '733000000'), ('${"254" + body.request.msisdn}', '733000000'), ('+254${body.request.msisdn?substring(1)}', '0733000000'), ('${body.request.msisdn}', '0733000000')])
def test_a_phone_number_is_written_as_the_template_needs_it(text, expected):
    assert body(json.dumps({'a': '@'}).replace('@', text))[0] == {'msisdn': expected}


def test_a_reply_says_that_it_worked_and_what_is_compared_stays():
    got, *_ = body('{"s": "<#if body.result_code == "0000">SUCCESS<#else>FAILED</#if>", "m": "${body.description}", "t": "${body.electricity_token}", "r": "${body.receiptNumber}", "u": "${body.units}"}', 'RESPONSE')
    assert got == {'result_code': '0000', 'description': 'Successful', 'electricity_token': '4412-8890-1123-5567-0912', 'receiptNumber': 'RCP261223001', 'units': '42.5'}


def test_xml_and_iso():
    assert '<currency>UGX</currency>' in body('{"a": "${body.currency}", "b": "${body.mobileNumber}"}', 'RESPONSE', 'XML', 'UG')[0]
    assert set(body('4=${body["4"]}\n11=${body["11"]}\n37=${body["37"]}\n49=${body["49"]}', 'RESPONSE', 'ISO', 'RW')[0].splitlines()) == {'4=000000150000', '11=000123', '37=263570000001', '49=646'}


def test_every_country_has_a_phone_number():
    assert set(samples.PHONES) == set(countries.OPCOS) and all(number.isdigit() and number.endswith('00000') for number in samples.PHONES.values())
    assert body('{"a": "${body.request.currency}", "b": "${body.request.phone}"}', opco='')[0] == {'currency': 'USD', 'phone': '0700000000'}


@java
def test_a_live_template_without_a_sample_is_shown_with_real_values(org, monkeypatch):  # noqa: F811
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', REAL)
    seen = org.client.post('/transformation-agent/api/v2/workbench/live', json={'opco': 'KE', 'flow': 'dune-gas-ke-ProcessTxn'}).json()['data']['sides']
    assert 'DEMO_' not in json.dumps(seen) and seen['request']['test']['made'] and seen['request']['test']['status'] == 'passed' and '"currency": "KES"' in seen['request']['test']['output'] and '"status": "SUCCESS"' in seen['response']['test']['output']


@java
def test_a_value_that_does_not_fit_falls_back(monkeypatch):
    from app.schemas.workbench import Part
    # A sample that looks right can still be wrong for a template that cuts it apart. Then the plain one is used, as before.
    template = START + '{"a": "${body.request.txn.ref?substring(13)}"}'
    part = Part(direction='REQUEST', source_format='JSON', target_format='JSON', template=template, source='', headers={}, properties={}, target='', notes={})
    part, test = template_work.run(part, 'KE')
    assert test['made'] and part.source


@java
@pytest.mark.parametrize('empty', ['', '{}', 'null', None, '{"inputRequest": {}, "inputHeaders": {}, "additionalProperties": {}}'])
def test_what_was_made_up_is_not_saved_and_what_a_person_wrote_is(org, monkeypatch, empty):  # noqa: F811
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', REAL)
    post = lambda path, **body: org.client.post(f'/transformation-agent/api/v2/workbench/{path}', json=body).json()['data']
    name = {'opco': 'KE', 'flow': 'dune-gas-ke-ProcessTxn'}
    post('live', **name)
    org.server.countries['KE'].templates[name['flow']].update(requestInput=empty, responsePayload='{}' if empty else empty)
    sides = post('live', **name)['sides']
    # A change does not turn a made-up sample into a real one.
    changed = post('change', part=sides['request'], changes=[{'target': 'payload.body.currency', 'source': '=XYZ'}])
    assert sides['request']['made'] and changed['made'] and changed['test']['made'] and sides['response']['made']
    draft = lambda *parts: {c['path'] for c in post('draft', opco='KE', parts=list(parts), params={'id': name['flow'], 'tenantId': 'KE'})['changes']}
    assert draft(changed, sides['response']) == {'requestTemplate'}
    # An older page does not say it.
    assert draft({k: v for k, v in changed.items() if k != 'made'}, {k: v for k, v in sides['response'].items() if k != 'made'}) == {'requestTemplate'}
    # What someone pasted is a sample.
    own = post('open', **{**sides['request'], 'source': changed['source'].replace('KES', 'USD'), 'made': False})
    assert not own['test']['made'] and draft(own) == {'requestInput'}


def test_a_way_of_writing_a_date_is_shown_with_the_date_beside_it():
    from app.transformations import conversions
    date = "date:yyyy-MM-dd'T'HH:mm:ss>dd/MM/yyyy"
    assert conversions.label(date) == 'written as 22/12/2026' and conversions.label(date, '2027-01-05T10:15:00Z') == 'written as 05/01/2027'
    assert conversions.label(date + ' HH:mm:ss', '2027-01-05T10:15:00Z') == 'written as 05/01/2027 10:15:00' and conversions.label(date, 'no date') == 'written as 22/12/2026'
    assert [c['label'] for c in conversions.choices('2027-01-05T10:15:00Z', ('txn', 'ts'))][:3] == ['written as 2027-01-05', 'written as 05/01/2027', 'written as 05-01-2027']


@java
def test_the_table_and_what_is_said_have_the_same_date(org, monkeypatch):  # noqa: F811
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', REAL)
    post = lambda path, **body: org.client.post(f'/transformation-agent/api/v2/workbench/{path}', json=body).json()['data']
    side = post('open', direction='REQUEST', template=START + '{"date": "${body.request.txn.ts}"}', source='{"txn": {"ts": "2027-01-05T10:15:00Z"}}')
    side = post('change', part=side, text='send the date as 31/12/2026')
    row, = side['rows']
    assert (row['value'], row['format_label'], side['said']) == ('05/01/2027', 'written as 05/01/2027', ['date now comes from txn.ts, written as 05/01/2027'])
