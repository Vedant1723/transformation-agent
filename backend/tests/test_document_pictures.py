"""Documents with pictures, tables and text: only what the plan needs is kept; samples in pictures are read or reported."""
import json
import shutil
from pathlib import Path

import pytest

from app.services.presets import built_in
from app.transformations import document_names, document_plan
from app.transformations.document_parser import ocr_repair, parse_document

DOCS = Path(__file__).resolve().parents[2] / 'sample-data' / 'partner-documents'
NOISE = ('jane@kilima', 'J. Mwangi', 'Table of Contents', 'Glossary', 'liability', 'Figure 1', 'Sign-off', 'KILIMA POWER', 'YWlydGVsOnMzY3JldC1wYXNz', 'sells prepaid')
OCR = pytest.mark.skipif(shutil.which('tesseract') is None, reason='needs Tesseract')


def read(name, monkeypatch, ocr):
    monkeypatch.setenv('DOCUMENT_OCR', 'auto' if ocr else 'off')
    return parse_document(name, (DOCS / name).read_bytes())


@pytest.mark.parametrize('name', ['kilima-power.pdf', 'kilima-power.docx'])
def test_only_the_api_content_is_kept(name, monkeypatch):
    document = read(name, monkeypatch, False)
    text = document['text']
    assert not [n for n in NOISE if n in text]
    for wanted in ('Validates the meter number', 'meterNo | String | M | Customer meter number, max 11', '09 | Pending, try again',
                   'Basic authentication: Basic REDACTED', '91 | System unavailable'):
        assert wanted in ' '.join(text.split()), wanted
    assert {'Document Control', 'Table of Contents', 'Contacts', 'Glossary', 'Disclaimer', 'Sign-off'} <= set(document['leftOut'])
    assert 'Authentication' not in document['leftOut'] and 'Appendix A: Error Codes' not in document['leftOut']  # Used for every API.
    assert [o['name'] for o in document['operations']] == ['Bill Enquiry', 'Bill Payment']


@pytest.mark.parametrize('name', ['kilima-power.pdf', 'kilima-power.docx'])
def test_without_ocr_pictures_are_reported_never_guessed(name, monkeypatch):
    document = read(name, monkeypatch, False)
    enquiry, payment = document['operations']
    assert enquiry['response'] is None and any('picture that cannot be read on this server' in w for w in enquiry['warnings'])
    assert payment['request'].get('built') and any('request sample is a picture' in w for w in payment['warnings'])
    plan = document_plan.build(document, built_in())
    pictures = [r for r in plan['review'] if 'picture' in r['question']]
    assert len(pictures) == 2 and all(r['blocking'] for r in pictures)


@OCR
@pytest.mark.parametrize('name', ['kilima-power.pdf', 'kilima-power.docx'])
def test_with_ocr_samples_are_read_and_names_checked(name, monkeypatch):
    document = read(name, monkeypatch, True)
    enquiry, payment = document['operations']
    assert set(enquiry['response']['payload']) == {'respCode', 'respDesc', 'custName', 'balance'}
    assert payment['request']['payload'] == {'txnId': 'AM-1001', 'meterNo': '04123456789', 'amount': 1000, 'phone': '255700000111'}
    assert all(not w.startswith('No request sample') for w in payment['warnings'])
    plan = document_plan.build(document, built_in())
    notes = {r['operation']: r for r in plan['review'] if 'read from a picture' in r['question']}
    # No table documents the enquiry response, so its names need checking; the payment request's names are confirmed by its table.
    assert notes['Bill Enquiry']['blocking'] and not notes['Bill Payment']['blocking']
    assert plan['operations'][0]['response_plan']['conditions'][0]['evidence'] == '00 | Success'
    # The logo and the diagram held no sample, so nothing of them is used.
    assert 'Airtel Money' not in json.dumps(document) and 'KILIMA POWER' not in json.dumps(document)


def confirm_names(payload, documented, written=()):
    record = {'format': 'XML' if isinstance(payload, str) else 'JSON', 'payload': payload}
    return document_names.confirm(record, documented, document_names.Names(set(written), document_names._keys(record)))


def test_ocr_quote_damage_is_repaired_and_names_confirmed():
    assert ocr_repair('{\n“a": 1,\n""b": 2,\nramount": 3,\n"c: 4\n}') == '{\n"a": 1,\n"b": 2,\n"ramount": 3,\n"c": 4\n}'
    payload, corrected, unconfirmed = confirm_names({'ramount': 1, 'meterNo': '1', 'extra': 2}, ['amount', 'meterNo'])
    assert payload == {'amount': 1, 'meterNo': '1', 'extra': 2} and corrected == [('ramount', 'amount')] and unconfirmed == ['extra']
    # Two documented names one letter away: unclear, so nothing is changed.
    assert confirm_names({'cade': 1}, ['code', 'cafe'])[1] == []


def test_reading_pictures_stops_before_a_proxy_gives_up(monkeypatch):
    from app.transformations import ocr
    now = [100.0]
    monkeypatch.setattr(ocr.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(ocr, 'available', lambda: True)
    pictures = ocr.Allowance()
    assert pictures.another()
    now[0] += ocr.BUDGET - 1
    assert pictures.another()
    now[0] += 2
    assert not pictures.another()
    # One picture may still be under way when the time is up, so both together stay under the usual 60 seconds.
    assert ocr.BUDGET + ocr.TIMEOUT < 60
    pictures = ocr.Allowance()
    assert [pictures.another() for _ in range(ocr.MAX_PICTURES + 1)] == [True] * ocr.MAX_PICTURES + [False]
