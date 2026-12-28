"""What the values of a result mean, wherever a document says it, and what the live response templates teach about them. Documents and companies are invented."""
import base64
import json
import time

import pytest

from app.biller_ai import learning
from app.main import CONTEXT_PATH
from app.services import live_templates, own_format, template_outcomes
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.database.session import get_db
from app.main import app
from app.transformations import document_shared, iso20022, outcome_reader, value_meanings
from app.transformations.business_conditions import holds, render
from app.transformations.template_outline import condition
from test_business_outcomes import answered, build, rows, upload
from test_generation_acceptance import client  # noqa: F401 - the fixture
from test_generation_exam import written

PLAIN_ANSWERS = True  # See conftest.py.

API = CONTEXT_PATH + '/api/v2/transformations/'


# ---------------------------------------------------------------- the reader

@pytest.mark.parametrize('said, kind', [
    ('the draw is being checked, ask again later', 'waits'), ('ticket sold', 'done'), ('nothing was vended', 'refused'), ('taken in, the shop still has to confirm', 'waits'), ('the money was not booked', 'refused'), ('not yet posted', 'waits'),
    ('returned by beneficiary bank', 'refused'), ('we got it and are working on it', 'waits'), ('paiement en cours de vérification', 'waits'), ('contrato inexistente', 'refused'), ('malipo yamepokelewa', 'done'), ('already posted (treat as success)', 'done'),
    ('customer has not answered the prompt yet', 'waits'), ('the amount is on the ledger', 'done'), ('prepaid meter', 'other')])
def test_what_stands_beside_a_value(said, kind):
    assert outcome_reader.meaning(said)[0] == kind


@pytest.mark.parametrize('word, kind', [('IN_PROGRESS', 'waits'), ('MATCHING', 'waits'), ('PARTIALLY_PAID', 'waits'), ('NOT_FOUND', 'refused'), ('ACSCX', '')])
def test_a_value_that_is_a_word(word, kind):
    assert outcome_reader.meaning('', word)[0] == kind


def test_reading_values_is_quick():
    outcome_reader.meaning.cache_clear()
    begun = time.perf_counter()
    for i in range(1000):
        outcome_reader.meaning(f'the payment number {i} was posted on the account of the customer')
    assert time.perf_counter() - begun < 2


# ---------------------------------------------------------------- where a document explains values

@pytest.mark.parametrize('text, shown, expected', [
    ('1000 to 1999 the payment was posted, 2000 to 2999 it is being processed, 3000 and above it was refused', 1000, [('from', 1000, 'done'), ('from', 2000, 'waits'), ('from', 3000, 'refused')]),
    ('Codes that start with S are successful, codes that start with W wait for the head end, codes that start with E are errors', 'S000', [('starts', 'S', 'done'), ('starts', 'W', 'waits'), ('starts', 'E', 'refused')]),
    ('1xx = we are working on it, 2xx = the airtime is on the phone, 4xx = something is wrong with your request', 210, [('from', 100, 'waits'), ('from', 200, 'done'), ('from', 400, 'refused')]),
    ('Phases: 10 received, 20 screening, 40 paid out, 90 returned to sender', 40, [('value', '10', 'waits'), ('value', '20', 'waits'), ('value', '40', 'done'), ('value', '90', 'refused')]),
    ('The flag: posted = 1, sent to accounts for a check = 2, invoice unknown = 7', 1, [('value', '1', 'done'), ('value', '2', 'waits'), ('value', '7', 'refused')]),
    ('state is 3 when the payment is on the bill, 1 when it is queued for the night run and 9 when it was refused. hint is a text.', '3', [('value', '3', 'done'), ('value', '1', 'waits'), ('value', '9', 'refused')]),
    ('yes / no / later', 'yes', [('value', 'yes', 'done'), ('value', 'no', 'refused'), ('value', 'later', 'waits')]),
    ('SOLDEE (facture payée), EN_CONTROLE (paiement en cours de vérification), ECARTEE (paiement refusé)', 'SOLDEE', [('value', 'SOLDEE', 'done'), ('value', 'EN_CONTROLE', 'waits'), ('value', 'ECARTEE', 'refused')])])
def test_values_in_a_text(text, shown, expected):
    found = value_meanings.together(value_meanings.values_in(text, shown), shown)
    assert [(key, one[key], kind) for one, kind, _ in found for key in ('value', 'from', 'starts') if key in one] == expected


@pytest.mark.parametrize('text, shown', [('Amount of the payment, at most 100000', 5000), ('MSISDN of the customer', '256700000001'), ('Date, yyyy-MM-dd', '2023-01-15'), ('Free text', 'Thank you very much for your payment')])
def test_no_values_where_there_are_none(text, shown):
    assert len(value_meanings.values_in(text, shown)) < 2


def test_a_sentence_that_a_page_broke():
    lines = ['light: GREEN means that the seat is yours; AMBER means that the harbour', 'office is still looking at it', 'Field | Meaning', '- one', '{"a": 1}']
    assert document_shared.paragraphs(lines)[0].endswith('harbour office is still looking at it') and document_shared.paragraphs(lines)[1:] == lines[2:]


NOTE = """# Pelican Ferries

## Pay fare

Pays the fare of a booked crossing.

POST https://uat.pelican.example/fare

| Field | Description |
|---|---|
| bookingCode | Booking code of the passenger |
| farePaid | How much the passenger paid |
| dedupe | Value that is different for every payment |

Request:

```
{"bookingCode": "AB12", "farePaid": 700, "dedupe": "x"}
```

Response:

```
{"light": "GREEN", "boardingPass": "BP1", "say": "Have a good trip"}
```

If the fare cannot be taken you get no pass but {"problem": "Booking has expired"} instead.

## Annex: lights

| light | Meaning |
|---|---|
| GREEN | The seat is yours |
| AMBER | The harbour office is still looking at the payment |
| RED | The seat was given to somebody else, the money goes back |
"""


def test_codes_in_an_annex_and_an_error_in_passing(client):  # noqa: F811
    one = upload(client, 'pelican.md', NOTE)['Pay fare']
    assert one['errorResponse']['payload'] == {'problem': 'Booking has expired'}
    made = build(client, one, 'ProcessTxn')
    said = [answered(made, {'light': light, 'boardingPass': 'BP9', 'say': 'Text'}) for light in ('GREEN', 'AMBER', 'RED')]
    assert [reply['status'] for reply in said] == ['SUCCESS', 'PENDING', 'FAILED'] and {reply['message'] for reply in said} == {'Text'}
    assert answered(made, {'problem': 'Gone'}) == {'status': 'FAILED', 'code': '400', 'message': 'Gone', 'partnerReference': '', 'token': ''}
    assert rows(made, 'request')['dedupe']['source_field'] == 'txn.ref' and rows(made, 'response')['partnerReference']['source_field'] == 'boardingPass'


def test_yes_and_no_fields_decide_together(client):  # noqa: F811
    text = NOTE.split('Response:')[0] + 'Response:\n\n```\n{"rejected": false, "stillChecking": false, "reasonForRejection": null, "entry": "E1"}\n```\n\nrejected is true when we did not take the money. stillChecking is true while our fraud team looks at it.\n'
    made = build(client, upload(client, 'flags.md', text)['Pay fare'], 'ProcessTxn')
    said = lambda no, open_: answered(made, {'rejected': no, 'stillChecking': open_, 'reasonForRejection': None, 'entry': 'E9'})['status']
    assert (said(False, False), said(False, True), said(True, False), said(True, True)) == ('SUCCESS', 'PENDING', 'FAILED', 'FAILED')


# ---------------------------------------------------------------- “starts with”

def test_starts_with_in_a_condition():
    test = {'field': 'code', 'operator': 'starts', 'value': 'S'}
    assert holds(test, 'S017') and not holds(test, 'E1') and not holds(test, None)
    rule = {'branches': [{**test, 'then': 'SUCCESS'}], 'else': 'FAILED'}
    code = render(rule, lambda path: 'body.' + '.'.join(path), lambda value: f'"{value}"', lambda value: f'"{value}"', 'JSON', {'code': ('code',)})
    assert '?starts_with("S")' in code and condition(code[len('<#if '):code.index('>"SUCCESS"')])[1:] == ('starts', 'S')


# ---------------------------------------------------------------- live response templates

HEAD = '<#assign body = JsonUtils.getJsonAsMap(input)>\n'


@pytest.mark.parametrize('template, fmt, sample, expected', [
    (HEAD + '{"status": "<#if body.tx.st == "TS">SUCCESS<#elseif body.tx.st == "TIP">PENDING<#else>FAILED</#if>"}', 'JSON', '{"tx": {"st": "TS"}}', ('tx.st', {'TS': 'done', 'TIP': 'waits'}, 'refused')),
    (HEAD + '<#assign ok = ["00","08"]>{"status": <#if ok?seq_contains((body.rc!"")?string)>"SUCCESS"<#else>"FAILED"</#if>}', 'JSON', '{"rc": "00"}', ('rc', {'00': 'done', '08': 'done'}, 'refused')),
    (HEAD + '{"status": "<#switch body.state><#case "C">SUCCESS<#break><#case "W">PENDING<#break><#default>FAILED</#switch>"}', 'JSON', '', ('state', {'C': 'done', 'W': 'waits'}, 'refused')),
    (HEAD + '<#assign s = "FAILED"><#if (body.r.code)?? && body.r.code?trim?upper_case == "OK"><#assign s = "SUCCESS"></#if>{"status":"${s}"}', 'JSON', '{"r": {"code": "OK"}}', ('r.code', {'OK': 'done'}, 'refused')),
    (HEAD + '{"status": "<#if (body.r.posted)!false>SUCCESS<#else>FAILED</#if>"}', 'JSON', '{"r": {"posted": true}}', ('r.posted', {'true': 'done', 'false': 'refused'}, '')),
    ('<#assign body = xml>\n{"status": "<#if body["*[local-name()=\'R\']/*[local-name()=\'Code\']"] == "0">SUCCESS<#else>FAILED</#if>"}', 'XML', '<R><Code>0</Code></R>', ('R.Code', {'0': 'done'}, 'refused'))])
def test_how_a_live_template_decides(template, fmt, sample, expected):
    found = template_outcomes.read(template, fmt, 'JSON', sample)['status']
    assert (found['field'], found['values'], found['other']) == expected


@pytest.mark.parametrize('template', [HEAD + '{"status": "SUCCESS", "type": "<#if body.kind == "PRE">PREPAID<#else>POSTPAID</#if>"}', HEAD + '{"name": "${body.name!}"}', 'no template'])
def test_what_decides_nothing_teaches_nothing(template):
    assert template_outcomes.read(template, 'JSON', 'JSON', '{"kind": "PRE", "name": "x"}') == {}


def test_only_codes_and_words_are_kept():
    template = HEAD + '{"status": "<#if body.account == "0411998877001">SUCCESS<#else>FAILED</#if>"}'
    assert template_outcomes.read(template, 'JSON', 'JSON', '{"account": "0411998877001"}') == {}


def test_a_yes_or_no_that_live_partners_explain(client):  # noqa: F811
    db = app.state.integration_api.dependency_overrides[get_db]()
    text = '# Omega\n\n## Pay bill\n\nPays a bill.\n\nPOST https://omega.example/pay\n\nRequest:\n\n```\n{"bill": "1", "amount": 10, "ref": "r"}\n```\n\nResponse:\n\n```\n{"flg": false, "omegaRef": "O1"}\n```\n'
    for partner in ('alpha', 'beta', 'gamma'):
        record = {'flowName': f'{partner}-ug-ProcessTxn', 'tenantId': 'UG', 'url': f'https://api.{partner}.example/pay', 'status': 'ENABLED', 'requestTransformationType': 'JSONTOJSON', 'responseTransformationType': 'JSONTOJSON',
                  'requestTemplate': HEAD + '{"ref":"${body.request.txn.ref}"}', 'responseTemplate': HEAD + '{"status":"<#if body.flg>FAILED<#else>SUCCESS</#if>"}', 'requestInput': '{}', 'responsePayload': '' if partner == 'beta' else '{"flg":false}'}
        sides, _ = learning.read_record(record)
        db.add(Item(**live_templates.EVERYONE, knowledge_type=live_templates.TEMPLATE, key=f'UG/UG/{partner}', source='sculpt', value={'sides': sides}, metadata_json={'family': partner, 'partner': partner, 'country': 'UG', 'flow': record['flowName']}))
    db.commit()
    live_templates.rebuild(db)
    made = build(client, upload(client, 'omega.md', text)['Pay bill'])
    assert '3 partners in Sculpt' in rows(made, 'response')['status']['reason']
    assert [answered(made, {'flg': flag, 'omegaRef': 'O'})['status'] for flag in (False, True)] == ['SUCCESS', 'FAILED']


def test_live_partners_explain_what_a_document_does_not(client):  # noqa: F811
    db = app.state.integration_api.dependency_overrides[get_db]()
    template = HEAD + '{"status":"<#if body.pay.phase == "PDX">SUCCESS<#elseif ["ORX","IPX"]?seq_contains(body.pay.phase)>PENDING<#else>FAILED</#if>","partnerReference":"${body.pay.no}"}'
    text = '# Omega\n\n## Pay bill\n\nPays a bill.\n\nPOST https://omega.example/pay\n\nRequest:\n\n```\n{"bill": "1", "amount": 10, "ref": "r"}\n```\n\nResponse:\n\n```\n{"phase": "PDX", "omegaRef": "O1"}\n```\n'
    row = rows(build(client, upload(client, 'omega.md', text)['Pay bill']), 'response')['status']
    assert 'in Sculpt' not in row['reason']
    for partner in ('alpha', 'beta', 'gamma'):
        record = {'flowName': f'{partner}-ug-ProcessTxn', 'tenantId': 'UG', 'url': f'https://api.{partner}.example/pay', 'status': 'ENABLED', 'requestTransformationType': 'JSONTOJSON', 'responseTransformationType': 'JSONTOJSON',
                  'requestTemplate': HEAD + '{"ref":"${body.request.txn.ref}"}', 'responseTemplate': template, 'requestInput': '{}', 'responsePayload': '{"pay":{"phase":"PDX","no":"1"}}'}
        sides, why = learning.read_record(record)
        assert not why
        db.add(Item(**live_templates.EVERYONE, knowledge_type=live_templates.TEMPLATE, key=f'UG/UG/{partner}', source='sculpt', value={'sides': sides}, metadata_json={'family': partner, 'partner': partner, 'country': 'UG', 'flow': record['flowName']}))
    db.commit()
    live_templates.rebuild(db)
    made = build(client, upload(client, 'omega.md', text)['Pay bill'])
    row = rows(made, 'response')['status']
    assert '3 partners in Sculpt' in row['reason'] and not row['check']
    assert [answered(made, {'phase': phase, 'omegaRef': 'O'})['status'] for phase in ('PDX', 'ORX', 'IPX', 'NOX')] == ['SUCCESS', 'PENDING', 'PENDING', 'FAILED']


# ---------------------------------------------------------------- an API that none of ours fits

def test_a_format_is_proposed_for_any_api(client):  # noqa: F811
    text = '# Omega\n\n## Reverse payment\n\nReverses a payment that was made before.\n\nPOST https://omega.example/reverse\n\nRequest:\n\n```\n{"omegaRef": "O1", "why": "wrong bill"}\n```\n\nResponse:\n\n```\n{"answer": {"result": "DONE", "text": "Reversed"}, "data": {"reversalNo": "RV1", "feeBack": 10}, "steps": [{"name": "check", "ok": true}]}\n```\n\nresult is DONE, LATER or REFUSED.\n'
    one = upload(client, 'omega.md', text)['Reverse payment']
    assert not one['preset']
    made = client.post(API + 'onboard', json={'preset': own_format.ID, 'plan': {'about': {'name': one['name']}}, 'country': 'UG', 'request': one['request'], 'response': one['response']}).json()['data']
    assert made['preset']['id'] == own_format.ID and made['response']['result']['warnings'][0] == own_format.NOTE
    assert list(made['response']['target']) == ['status', 'code', 'message', 'reversalNo', 'feeBack', 'steps']
    reply = answered(made, {'answer': {'result': 'LATER', 'text': 'Soon'}, 'data': {'reversalNo': 'RV9', 'feeBack': 5}, 'steps': [{'name': 'a', 'ok': True}]})
    assert (reply['status'], reply['message'], reply['reversalNo'], reply['feeBack']) == ('PENDING', 'Soon', 'RV9', 5)
    sent = written(made['request']['result']['template'], json.dumps(made['request']['source']) and made['request']['source'], 'REQUEST', 'JSON')
    assert set(sent) == {'omegaRef', 'why'} and all(sent.values())


@pytest.mark.parametrize('path, name', [(('Document', 'AcctOpngReq', 'Refs', 'AttchdDocNm'), 'attachedDocumentName'), (('Document', 'AcctOpngReq', 'Refs', 'PrcId', 'Id'), 'processId'), (('Document', 'AcctOpngReq', 'Org', 'CtryOfOpr'), 'countryOfOperation')])
def test_short_names_of_iso_20022_in_words(path, name):
    assert iso20022.called(path) == name


def test_a_refused_report_has_its_reason(client):  # noqa: F811
    from test_business_outcomes import REPORT, SWITCH
    made = build(client, upload(client, 'switch.md', SWITCH)['Credit Transfer'])
    refused = (REPORT % 'RJCT').replace('</TxSts>', '</TxSts><StsRsnInf><Rsn><Cd>AC01</Cd></Rsn><AddtlInf>No such account</AddtlInf></StsRsnInf>')
    reply = answered(made, refused)
    assert (reply['status'], reply['code'], reply['message']) == ('FAILED', 'AC01', 'No such account')
    assert base64 and any('ISO 20022' in warning for warning in made['response']['result']['warnings'])


# ---------------------------------------------------------------- documents that were written in a hurry

def made_of(client, text, name, preset='ProcessTxn'):  # noqa: F811
    return build(client, upload(client, 'hurried.md', text)[name], preset)


PAY = '# Bandicoot\n\n## Pay bill\n\nPays a bill of a customer.\n\nPOST https://uat.bandicoot.example/pay\n\nRequest:\n\n```\n{"bill": "1", "amount": 10, "ref": "r"}\n```\n\nResponse:\n\n```\n%s\n```\n\n%s\n'


@pytest.mark.parametrize('answer, words, replies', [
    ({'rc': 0, 'no': 'B1'}, '0 = registered, 5 = waits for our approval, 9 = refused', {0: 'SUCCESS', 5: 'PENDING', 9: 'FAILED'}),
    ({'rc': 0, 'no': 'B1'}, '0 paid\n1 we have it and will post it in the evening\n2 no such bill', {0: 'SUCCESS', 1: 'PENDING', 2: 'FAILED'}),
    ({'phase': 'POSTED', 'no': 'B1'}, 'phase is POSTED, UNDER_CHECK or REFUSED.', {'POSTED': 'SUCCESS', 'UNDER_CHECK': 'PENDING', 'REFUSED': 'FAILED'}),
    ({'phase': 'RIPE', 'no': 'B1'}, 'RIPE: the receiver was credited. GREEN: we accepted the payment and will clear it today.\nROTTEN: the payment was refused.', {'RIPE': 'SUCCESS', 'GREEN': 'PENDING', 'ROTTEN': 'FAILED'})])
def test_a_list_of_results_in_any_form(client, answer, words, replies):  # noqa: F811
    made = made_of(client, PAY % (json.dumps(answer), words), 'Pay bill')
    field = next(iter(answer))
    assert {value: answered(made, {**answer, field: value})['status'] for value in replies} == replies


def test_comments_in_a_sample_are_descriptions(client):  # noqa: F811
    answer = '{\n  "outcome": "LOADED",   // LOADED, PARKED (we load it when the card is next used) or\nBLOCKED (card is blocked)\n  "url": "https://x.example/a",\n  "loadId": "L1",   /* our id of the load */\n  "say": "Loaded"   // text for the customer\n}'
    one = upload(client, 'hurried.md', PAY % (answer, ''))['Pay bill']
    said = {row['path']: row.get('description') for row in one['response']['fields']}
    assert said == {'outcome': 'LOADED, PARKED (we load it when the card is next used) or BLOCKED (card is blocked)', 'loadId': 'our id of the load', 'say': 'text for the customer'}
    made = build(client, one, 'ProcessTxn')
    assert [answered(made, {'outcome': state, 'loadId': 'L9', 'say': 'Text'})['status'] for state in ('LOADED', 'PARKED', 'BLOCKED')] == ['SUCCESS', 'PENDING', 'FAILED']


def test_an_answer_that_is_one_element(client):  # noqa: F811
    text = PAY.replace('{"bill": "1", "amount": 10, "ref": "r"}', '<pay id="r"><bill>1</bill><amount>10</amount></pay>') % ('<payResult code="A" bankRef="B1">Accepted and posted</payResult>', 'code A: accepted and posted. code H: held until the school confirms. code N: not accepted.')
    made = made_of(client, text, 'Pay bill')
    reply = answered(made, '<payResult code="H" bankRef="B9">Held</payResult>')
    assert (reply['status'], reply['message'], reply['partnerReference']) == ('PENDING', 'Held', 'B9')
    # An element that a sentence mentions is no answer.
    assert 'response' not in {k for k, v in upload(client, 'hurried.md', PAY.split('Response:')[0] + 'Put the text into <note lang="en">text</note> if you like.')['Pay bill'].items() if v}


def test_the_only_item_of_a_list_of_results(client):  # noqa: F811
    answer = {'batch': 'B', 'results': [{'bill': '1', 'outcome': 'OK', 'theirRef': 'T1', 'explanation': ''}]}
    made = made_of(client, PAY % (json.dumps(answer), 'outcome of each bill: OK (paid), LATE (will be paid with the next run), KO (not paid, see explanation)'), 'Pay bill')
    reply = lambda state: answered(made, {'batch': 'B', 'results': [{'bill': '1', 'outcome': state, 'theirRef': 'T9', 'explanation': 'Why'}]})
    assert [(reply(state)['status'], reply(state)['message']) for state in ('LATE', 'KO')] == [('PENDING', 'Why'), ('FAILED', 'Why')] and reply('OK')['partnerReference'] == 'T9'
    assert any('the first result counts' in warning for warning in made['response']['result']['warnings'])


def test_numbered_fields_are_no_headings(client):  # noqa: F811
    text = PAY.replace('Request:', '1. bill - number of the bill\n2. amount - what the customer paid\n3. ref - unique number of the request\n\nRequest:') % ('{"answer": 2000, "no": "B1"}', '2000 Paid\n2001 Will be paid tonight\n4001 Unknown bill')
    found = upload(client, 'hurried.md', text)
    assert list(found) == ['Pay bill'] and {row['name']: row['description'] for row in found['Pay bill']['request']['fields']}['ref'] == 'unique number of the request'


def test_success_by_elimination():
    """A schema shows no value. All others say that it did not work, or not yet."""
    values = value_meanings.values_in('FILLED: the customer has his gas. WAITING_FOR_TRUCK: the refill is on its way. NOT_POSSIBLE: we cannot refill this cylinder', 'FILLED')
    assert [kind for _, kind, _ in value_meanings.together(values, '')] == ['done', 'waits', 'refused']


def test_the_text_of_a_long_document_is_joined_quickly():
    lines = ['The parties agree on support settlement and reconciliation of every payment as set out here'] * 20000
    begun = time.perf_counter()
    assert ' '.join(document_shared.paragraphs(lines)) == ' '.join(lines) and time.perf_counter() - begun < 2
