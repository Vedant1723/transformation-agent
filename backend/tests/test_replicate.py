"""A live template for other countries: what is changed for each of them, where the address and the keys come from, and saving it."""
import pytest

from app.biller_ai import countries
from app.services import live_index
from app.services.country_words import adapt, address, doubts, left
from app.services.replicate import renamed
from app.transformations.runtime_client import FreeMarkerRuntimeClient
from tests.test_biller_ai import org  # noqa: F401
from tests.test_template_learning import java, learn  # noqa: F401

REAL = FreeMarkerRuntimeClient.execute
FLOW = {'opco': 'KE', 'params': {'id': 'moringa-energy-ke-ProcessTxn', 'tenantId': 'KE'}}


# ------------------------------------------------------------------ what belongs to a country

@pytest.mark.parametrize('text,expected', [
    ('{"currency": "KES"}', '{"currency": "RWF"}'), ('{"a": "KES ${body.x}"}', '{"a": "RWF ${body.x}"}'), ('<Ccy>KES</Ccy>', '<Ccy>RWF</Ccy>'),
    ('{"country": "KE"}', '{"country": "RW"}'), ('{"country": "ke"}', '{"country": "rw"}'), ('{"c": "KEN", "n": "Kenya", "m": "KENYA"}', '{"c": "RWA", "n": "Rwanda", "m": "RWANDA"}'),
    ('{"s": "AIRTEL_KE", "v": "airtel-ke", "w": "AIRTELKE"}', '{"s": "AIRTEL_RW", "v": "airtel-rw", "w": "AIRTELRW"}'), ('<#if body.request.country == "KE">1</#if>', '<#if body.request.country == "RW">1</#if>'),
    ('{"p": "+254${body.x}"}', '{"p": "+250${body.x}"}'), ('{"p": "254${body.x}"}', '{"p": "250${body.x}"}'), ('${x?starts_with("254")}', '${x?starts_with("250")}'),
    ('${x?replace("^(\\\\+?254|00254|0)", "", "r")}', '${x?replace("^(\\\\+?250|00250|0)", "", "r")}'), ('${x?matches("^2547\\\\d{8}$")}', '${x?matches("^2507\\\\d{8}$")}'),
    ('<#setting time_zone="Africa/Nairobi">', '<#setting time_zone="Africa/Kigali">'), ('<#setting locale="en_KE">', '<#setting locale="en_RW">'),
    ('{"t": "${.now?string("HH:mm")}+03:00", "z": "GMT+3"}', '{"t": "${.now?string("HH:mm")}+02:00", "z": "GMT+2"}'),
    ('{"currencyCode": "404", "countryCode": 404}', '{"currencyCode": "646", "countryCode": 646}'), ('4=000000000100\n49=404', '4=000000000100\n49=646'), ('{"49": "404"}', '{"49": "646"}'),
])
def test_what_belongs_to_the_country_is_changed(text, expected):
    changed, seen = adapt(text, 'KE', 'RW')
    assert changed == expected and seen


@pytest.mark.parametrize('text', [
    '{"KES": "x", "KE": "y"}', '${body.request.KES}', '${body.KE.x}', '{"status": "404"}', '{"ref": "1254000", "n": "12549"}', '{"a": "keep", "b": "KEY", "c": "monkey"}', '{"a": "Paid to Kenya Power"}', '{"amountKES": "1"}', '4=000000254000',
])
def test_what_only_looks_like_it_stays(text):
    assert adapt(text, 'KE', 'RW') == (text, {})


def test_french_words_are_no_country():
    text = '{"a": "Le compte ne peut pas", "b": "${x?replace(",", ".")}"}'
    assert adapt(text, 'NE', 'TD')[0] == text


def test_the_same_currency_or_country_changes_nothing_else():
    assert adapt('{"c": "XAF", "o": "TD"}', 'TD', 'GA')[0] == '{"c": "XAF", "o": "GA"}' and adapt('{"c": "KES"}', 'KE', 'KE') == ('{"c": "KES"}', {})


def test_samples_get_phone_numbers_of_the_country():
    assert adapt('{"msisdn": "254712345678", "b": "+254712345678", "ref": "9254712345678"}', 'KE', 'UG', sample=True)[0] == '{"msisdn": "256712345678", "b": "+256712345678", "ref": "9254712345678"}'


def test_what_a_person_should_look_at_is_said():
    text = adapt('{"a": "Paid to Kenya Power", "ok": "${x?matches("^2547\\\\d{8}$")}"}', 'KE', 'RW')[0]
    assert left(text, 'KE', 'RW') == {'Paid to Kenya Power': 'Paid to Rwanda Power'} and doubts(text, 'RW') == ['It checks phone numbers with ^2507\\d{8}$. Make sure that this fits Rwanda.']


def test_addresses_and_names():
    assert address('https://api.okra.co.ke/v1/pay', 'KE', 'UG') == ('https://api.okra.co.ug/v1/pay', True) and address('https://api.okra.example/pay', 'KE', 'UG') == ('https://api.okra.example/pay', False)
    assert [renamed(name, 'KE', 'UG') for name in ('okra-water-ke-ProcessTxn', 'OkraWaterKEPay', 'OKRA_KE_PAY', 'okra-kenya-Pay', 'kenya-power-Pay', 'ProcessTxn')] == ['okra-water-ug-ProcessTxn', 'OkraWaterUGPay', 'OKRA_UG_PAY', 'okra-uganda-Pay', 'kenya-power-Pay', 'ProcessTxn']


def test_every_country_has_its_facts():
    assert set(countries.FACTS) == set(countries.OPCOS)
    for at in range(3):
        assert len({facts[at] for facts in countries.FACTS.values()}) == len(countries.FACTS)  # A dialling code or a country number belongs to one country.
    assert all(len(f[0]) == len(f[1]) == len(f[2]) == len(f[3]) == 3 for f in countries.FACTS.values())


# ------------------------------------------------------------------ whose a template is

@pytest.mark.parametrize('flow,opco,partner,api', [
    ('okra-water-ke-ProcessTxn', 'KE', 'okra-water', 'ProcessTxn'), ('OkraWaterProcessTxnKE', 'KE', 'okra-water', 'ProcessTxn'), ('DSTV_UG_LOOKUP_v2', 'UG', 'dstv', 'LookupDetails'), ('umeme-validate-customer', 'UG', 'umeme', 'LookupDetails'),
    ('kenya-power-ProcessTxn', 'KE', 'kenya-power', 'ProcessTxn'), ('ProcessTxn', 'KE', '', 'ProcessTxn'), ('lookupDetails_zuku', 'KE', 'zuku', 'LookupDetails'),
])
def test_a_name_says_whose_it_is_and_what_it_does(flow, opco, partner, api):
    from app.services.presets import built_in
    live = live_index._live({'flow': flow, 'country': opco}, built_in(), {})
    assert (live.partner, live.api) == (partner, api) and live_index.of(flow, opco) == partner


# ------------------------------------------------------------------ in other countries

@pytest.fixture
def api(learn, monkeypatch):  # noqa: F811
    learn(opcos=['KE', 'UG'])
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda self, *a, **k: {'success': True, 'output': '{}'})
    def post(path, status=200, **body):
        answer = learn.org.client.post(f'/transformation-agent/api/v2/{path}', json=body)
        assert answer.status_code == status, answer.text
        return answer.json()['data']
    post.org, post.learn = learn.org, learn
    return post


def save(api, place, status=200, **changes):
    draft = place['draft']
    return api('biller-ai/apply', status, **{k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'fingerprint')}, body={**draft['body'], **changes}, source=draft.get('source'), keys=draft.get('keys'), confirmed=True)


def test_where_the_partner_is_live_is_known_without_a_call(api):
    calls = []
    api.org.server.trouble = lambda *call: calls.append(call)
    assert api('workbench/replicate', **FLOW) == {'there': [], 'near': ['UG'], 'places': [], 'what': 'Process transaction', 'along': [{'flow': 'moringa-energy-ke-LookupDetails', 'tenant': 'KE', 'name': 'Customer details'}]}
    # Two templates for the same API are told apart by their names.
    several = api('workbench/replicate', opco='KE', params={'id': 'dune-gas-ke-ProcessTxn'})
    assert several['what'] and len({one['name'] for one in several['along']}) == len(several['along']) and all(one['flow'] != 'dune-gas-ke-ProcessTxn' for one in several['along'])
    assert api('workbench/replicate', opco='KE', params={'id': 'okra-water-ke-ProcessTxn'})['there'] == ['UG'] and not calls


def test_a_template_that_was_deleted_does_not_hide_the_address_that_another_one_has(api):
    from app.biller_ai import learning
    gone = {'flowName': 'moringa-energy-ug-Aaa', 'tenantId': 'UG', 'url': 'https://old.example/x', 'requestTemplate': '{"a": 1}', 'requestTransformationType': 'JSONTOJSON'}
    learning.learn_saved(api.learn.db, 'UG', gone)
    # It is known and comes first, and Sculpt does not have it any more.
    uganda = api('workbench/replicate', **FLOW, to=[{'opco': 'UG'}])['places'][0]
    assert uganda['url'] == 'https://uganda.moringa-energy.example/v1/payments' and uganda['comes']['flow'] == 'moringa-energy-ug-LookupDetails'
    # Someone who opens it is told, and it is not found again.
    find = lambda: [i['id'] for i in api('biller-ai/find', query='moringa aaa', kind='template')['items']]
    assert find() == ['moringa-energy-ug-Aaa']
    server = api.org.server
    server.countries['UG'].templates[gone['flowName']] = gone
    server.trouble = lambda code, path, query: 404 if path == '/templates' else None
    assert 'deleted' not in api('workbench/live', 404, opco='UG', flow='moringa-energy-ug-Aaa')['detail'] and find() == ['moringa-energy-ug-Aaa']  # The list still has it.
    server.trouble = None
    del server.countries['UG'].templates[gone['flowName']]
    assert 'was deleted since' in api('workbench/live', 404, opco='UG', flow='moringa-energy-ug-Aaa')['detail'] and find() == []
    assert 'deleted' not in api('workbench/live', 404, opco='UG', flow='moringa-energy-ug-Aaa')['detail']


def test_a_draft_for_each_country(api):
    uganda, rwanda = api('workbench/replicate', **FLOW, to=[{'opco': 'UG'}, {'opco': 'RW'}])['places']
    assert (uganda['state'], uganda['flow'], uganda['tenant']) == ('new', 'moringa-energy-ug-ProcessTxn', 'UG') and (rwanda['state'], rwanda['flow']) == ('new', 'moringa-energy-rw-ProcessTxn')
    # Another template of the partner in Uganda says where the partner is there, and with which key.
    assert uganda['url'] == 'https://uganda.moringa-energy.example/v1/payments' and uganda['comes'] == {'url': 'sibling', 'headers': ['Authorization'], 'flow': 'moringa-energy-ug-LookupDetails'}
    assert rwanda['url'] == 'https://api.moringa-energy.example/v1/payments' and rwanda['comes'] == {'url': 'same', 'headers': [], 'flow': ''}
    assert {(c['before'], c['after']) for c in rwanda['changed']} == {('KES', 'RWF'), ('+254', '+250'), ('KE', 'RW')} and not rwanda['doubts'] and rwanda['says'] == [{'text': 'Kenya Power bill', 'instead': 'Rwanda Power bill'}]
    assert rwanda['headers'] == {'Authorization': '••••••', 'X-Country': 'RW', 'Accept': 'application/json'}
    assert [line['text'].split('"')[1] for line in rwanda['lines']['request'] if line['kind'] == '+'] == ['currency', 'countryCode', 'phoneNumber', 'source'] and 'response' not in rwanda['lines']
    assert uganda['draft']['action'] == 'create' and not uganda['draft']['missing'] and 'demo-' not in str(uganda) + str(rwanda)


def test_saving_puts_the_hidden_keys_in(api):
    uganda, rwanda = api('workbench/replicate', **FLOW, to=[{'opco': 'UG'}, {'opco': 'RW'}])['places']
    assert save(api, uganda)['reply'].startswith('Created template “moringa-energy-ug-ProcessTxn” in Uganda.')
    save(api, rwanda, url='https://rw.moringa-energy.example/pay')
    stored = {place: api.org.server.countries[place].templates[f'moringa-energy-{place.lower()}-ProcessTxn'] for place in ('UG', 'RW')}
    assert stored['UG']['headers'] == {'Authorization': 'Basic demo-ug', 'X-Country': 'UG', 'Accept': 'application/json'} and '"currency": "UGX"' in stored['UG']['requestTemplate']
    assert stored['RW']['headers']['Authorization'] == 'Basic demo-ke' and stored['RW']['url'] == 'https://rw.moringa-energy.example/pay' and stored['RW']['tenantId'] == 'RW'
    # A key that someone typed is used as it is.
    again = api('workbench/replicate', **FLOW, to=[{'opco': 'TZ'}])['places'][0]
    save(api, again, headers={**again['headers'], 'Authorization': 'Basic typed'})
    assert api.org.server.countries['TZ'].templates['moringa-energy-tz-ProcessTxn']['headers']['Authorization'] == 'Basic typed'
    # It is known at once, so the next copy finds it.
    assert api('workbench/replicate', **FLOW)['there'] == ['RW', 'TZ', 'UG'] and api('workbench/replicate', **FLOW, to=[{'opco': 'UG'}])['places'][0]['state'] == 'same'


def test_where_it_is_live_only_the_texts_are_replaced(api):
    save(api, api('workbench/replicate', **FLOW, to=[{'opco': 'UG'}])['places'][0])
    there = api.org.server.countries['UG'].templates['moringa-energy-ug-ProcessTxn']
    there.update(url='https://own.example/pay', requestTemplate=there['requestTemplate'].replace('"source": "AIRTEL_UG",\n  ', ''))
    place = api('workbench/replicate', **FLOW, to=[{'opco': 'UG'}])['places'][0]
    assert (place['state'], place['url'], place['draft']['action']) == ('there', 'https://own.example/pay', 'update') and [c['path'] for c in place['draft']['changes']] == ['requestTemplate']
    assert [line['text'].strip() for line in place['lines']['request'] if line['kind'] == '+'] == ['"source": "AIRTEL_UG",']
    save(api, place)
    there = api.org.server.countries['UG'].templates['moringa-energy-ug-ProcessTxn']
    assert '"source": "AIRTEL_UG"' in there['requestTemplate'] and there['url'] == 'https://own.example/pay' and there['headers']['Authorization'] == 'Basic demo-ug'


def test_what_somebody_else_changed_meanwhile_is_kept_or_said(api):
    opened = api('workbench/live', opco='KE', flow='moringa-energy-ke-ProcessTxn', tenant='KE')['sides']
    live = api.org.server.countries['KE'].templates['moringa-energy-ke-ProcessTxn']
    fields = ('direction', 'source_format', 'target_format', 'template', 'source', 'headers', 'properties', 'target')
    parts = {side: {key: view[key] for key in fields} for side, view in opened.items()}
    was = {side: part['template'] for side, part in parts.items()}
    mine = {**parts['request'], 'template': parts['request']['template'].replace('"source"', '"channel"')}
    draft = lambda *some: api('workbench/draft', opco='KE', params=FLOW['params'], parts=list(some), was=was)
    assert mine['template'] != was['request'] and not [w for w in draft(mine, parts['response'])['warnings'] if 'somebody else' in w]
    # The other side was changed by somebody else: it stays the way it is live now.
    live['responseTemplate'] += '\n<#-- by somebody else -->'
    found = draft(mine, parts['response'])
    assert [one['path'] for one in found['changes']] == ['requestTemplate'] and not [w for w in found['warnings'] if 'somebody else' in w]
    # The same side: only a person can say which of them is right.
    live['requestTemplate'] += '\n<#-- by somebody else -->'
    assert 'The request template was changed in Sculpt by somebody else' in draft(mine, parts['response'])['warnings'][0]


def test_the_name_can_be_changed_and_a_taken_one_is_said(api):
    place = api('workbench/replicate', **FLOW, to=[{'opco': 'UG', 'name': 'moringa-UG-Pay', 'tenant': 'UGB'}])['places'][0]
    assert (place['state'], place['flow'], place['tenant'], place['draft']['body']['flowName'], place['draft']['body']['tenantId']) == ('new', 'moringa-UG-Pay', 'UGB', 'moringa-UG-Pay', 'UGB')
    here, copy = api('workbench/replicate', **FLOW, to=[{'opco': 'KE'}])['places'][0], api('workbench/replicate', **FLOW, to=[{'opco': 'KE', 'name': 'moringa-ke-Pay2'}])['places'][0]
    assert here['state'] == 'taken' and here['draft'] is None and copy['state'] == 'new' and not copy['changed'] and copy['draft']['body']['requestTemplate'] == api.org.server.countries['KE'].templates[FLOW['params']['id']]['requestTemplate']


def test_what_is_changed_on_the_page_is_copied_too(api):
    side = api('workbench/live', opco='KE', flow=FLOW['params']['id'])['sides']['request']
    part = {k: side[k] for k in ('direction', 'source_format', 'target_format', 'template', 'source', 'headers', 'properties', 'target')}
    part['template'] = part['template'].replace('"remarks": "Kenya Power bill"', '"remarks": "Bill"')
    place = api('workbench/replicate', **FLOW, parts=[part], to=[{'opco': 'UG'}])['places'][0]
    assert '"remarks": "Bill"' in place['draft']['body']['requestTemplate'] and '"currency": "UGX"' in place['draft']['body']['requestTemplate'] and not place['doubts'] and place['draft']['body']['responseTemplate']


def test_a_country_that_does_not_answer_does_not_stop_the_others(api):
    api.org.server.trouble = lambda code, path, query: 503 if code == 'RW' else None
    uganda, rwanda = api('workbench/replicate', **FLOW, to=[{'opco': 'UG'}, {'opco': 'RW'}])['places']
    assert uganda['state'] == 'new' and rwanda['state'] == 'failed' and 'Rwanda' in rwanda['why'] and rwanda['draft'] is None


def test_what_would_not_work_there_is_not_offered(api, monkeypatch):
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda self, template, *a, **k: {'success': 'UGX' not in template, 'output': '{}', 'error': 'no such currency'})
    place = api('workbench/replicate', **FLOW, to=[{'opco': 'UG'}])['places'][0]
    assert place['state'] == 'failed' and 'no such currency' in place['why']


def test_requests_are_checked(api):
    api('workbench/replicate', 422, opco='KE', params={'id': ''}, to=[])
    api('workbench/replicate', 422, opco='XX', params={'id': 'a'})
    api('workbench/replicate', 422, **FLOW, to=[{'opco': 'UG', 'name': 'a/b'}])
    api('workbench/replicate', 404, opco='KE', params={'id': 'no-such'}, to=[{'opco': 'UG'}])


@java
def test_a_copy_works_in_freemarker(api, monkeypatch):
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', REAL)
    place = api('workbench/replicate', **FLOW, to=[{'opco': 'UG'}])['places'][0]
    save(api, place)
    side = api('workbench/live', opco='UG', flow='moringa-energy-ug-ProcessTxn')['sides']['request']
    rows = {row['target_field']: row['value'] for row in side['rows']}
    assert side['test']['status'] == 'passed' and rows['phoneNumber'] == '+256788000000' and rows['currency'] == 'UGX'


# ------------------------------------------------------------------ in words

@pytest.mark.parametrize('prompt,opco,context,opcos', [
    ('copy template acme-ke-Pay to Uganda and Tanzania', '', None, ['KE', 'UG', 'TZ']), ('copy template acme-Pay from Kenya to Uganda and Rwanda', '', None, ['KE', 'UG', 'RW']), ('copy template acme-Pay to Uganda and Rwanda', 'KE', None, ['KE', 'UG', 'RW']),
    ('replicate it to Uganda', '', {'kind': 'template', 'id': 'acme-ke-Pay', 'opco': 'KE'}, ['KE', 'UG']), ('replicate template acme-ke-Pay to all countries', '', None, ['KE', *(c for c in countries.OPCOS if c != 'KE')]),
])
def test_countries_of_a_copy_in_words(prompt, opco, context, opcos):
    from app.biller_ai import prompts
    found = prompts.parse(prompt, opco, context or {})
    assert (found['action'], found['kind'], found['opcos']) == ('copy', 'template', opcos)


def test_a_copy_in_words_is_prepared_for_every_country(api):
    one = api('biller-ai/ask', prompt='copy template moringa-energy-ke-ProcessTxn to Uganda')
    assert one['kind'] == 'draft' and one['replicate'] == {'opco': 'KE', 'params': {'id': 'moringa-energy-ke-ProcessTxn', 'routeId': ''}, 'to': ['UG'], 'name': ''}
    more = api('biller-ai/ask', prompt='copy template moringa-energy-ke-ProcessTxn to Uganda and Rwanda')
    assert more['kind'] == 'note' and more['replicate']['to'] == ['UG', 'RW'] and 'Uganda, Rwanda' in more['reply']


# ------------------------------------------------------------------ one partner in every country

def test_everything_of_one_partner(api):
    found = api('biller-ai/partner', id='moringa-energy')
    assert (found['name'], found['templates'], found['countries']) == ('Moringa Energy', 3, ['KE', 'UG'])
    assert [(a['api'], [(t['opco'], t['flow']) for t in a['live']]) for a in found['apis']] == [('LookupDetails', [('KE', 'moringa-energy-ke-LookupDetails'), ('UG', 'moringa-energy-ug-LookupDetails')]), ('ProcessTxn', [('KE', 'moringa-energy-ke-ProcessTxn')])]
    api('biller-ai/partner', 404, id='nobody')


def test_a_template_says_where_else_it_is_live(api):
    live = api('workbench/live', opco='KE', flow='okra-water-ke-ProcessTxn')
    assert live['also'] == [{'opco': 'UG', 'flow': 'okra-water-ug-ProcessTxn', 'tenant': 'UG'}] and live['partner'] == {'id': 'okra-water', 'name': 'Okra Water', 'templates': 2}


def test_a_text_can_be_written_differently_for_one_country(api):
    mine = {'Kenya Power bill': 'Uganda Power bill'}
    uganda, rwanda = api('workbench/replicate', **FLOW, to=[{'opco': 'UG', 'texts': mine}, {'opco': 'RW', 'texts': {'Kenya Power bill': 'Paid with Kenya Power'}}])['places']
    assert '"remarks": "Uganda Power bill"' in uganda['draft']['body']['requestTemplate'] and {'before': 'Kenya Power bill', 'after': 'Uganda Power bill', 'count': 1} in uganda['changed'] and not uganda['says']
    # What a person wrote is meant like that.
    assert '"remarks": "Paid with Kenya Power"' in rwanda['draft']['body']['requestTemplate'] and not rwanda['says']
    # Only whole texts of the output: no names of fields, no parts of others, no code.
    odd = api('workbench/replicate', **FLOW, to=[{'opco': 'UG', 'texts': {'remarks': 'x', 'Kenya': 'y', 'body.request.txn.ref': 'z'}}])['places'][0]
    assert odd['draft']['body']['requestTemplate'].count('remarks') == 1 and odd['says'] and '${body.request.txn.ref}' in odd['draft']['body']['requestTemplate']
    for text in ('a "quote"', '${body.x}', '<b>', 'a\nb'):
        api('workbench/replicate', 422, **FLOW, to=[{'opco': 'UG', 'texts': {'Kenya Power bill': text}}])


# ------------------------------------------------------------------ what someone just entered

HID = '••••••'


def test_changes_that_are_not_saved_yet_go_along(api):
    """Also those in other fields. A key that the page only shows as hidden is the one that is live."""
    values = {'httpMethod': 'PUT', 'connectTimeout': 9000, 'headers': {'Authorization': HID, 'X-Country': 'KE', 'x-till': 'KE-7'}}
    rwanda, uganda = api('workbench/replicate', **FLOW, values=values, to=[{'opco': 'RW'}, {'opco': 'UG'}])['places']
    body = rwanda['draft']['body']
    assert (body['httpMethod'], body['connectTimeout'], body['headers']) == ('PUT', 9000, {'Authorization': HID, 'X-Country': 'RW', 'x-till': 'RW-7'})
    save(api, rwanda)
    save(api, uganda)
    stored = {opco: api.org.server.countries[opco].templates[f'moringa-energy-{opco.lower()}-ProcessTxn']['headers']['Authorization'] for opco in ('RW', 'UG')}
    assert stored == {'RW': 'Basic demo-ke', 'UG': 'Basic demo-ug'}
    assert 'could not be found' in api('workbench/replicate', 422, **FLOW, values={'headers': {'x-unknown-token': HID}}, to=[{'opco': 'RW'}])['detail']


def test_a_key_that_was_just_entered_is_the_one_that_is_saved(api):
    """In a copy of a template with unsaved changes, except where the partner has a key of its own, and in anything new."""
    typed = {'headers': {'Authorization': 'Basic just-entered', 'X-Country': 'KE'}}
    rwanda, uganda = api('workbench/replicate', **FLOW, values=typed, to=[{'opco': 'RW'}, {'opco': 'UG'}])['places']
    assert rwanda['draft']['body']['headers']['Authorization'] == 'Basic just-entered' and uganda['draft']['body']['headers']['Authorization'] == HID
    save(api, rwanda)
    save(api, uganda)
    live = lambda opco, flow: api.org.server.countries[opco].templates[flow]['headers']
    assert live('RW', 'moringa-energy-rw-ProcessTxn')['Authorization'] == 'Basic just-entered' and live('UG', 'moringa-energy-ug-ProcessTxn')['Authorization'] == 'Basic demo-ug'
    # A new template, and a new route: a key has to be kept until it is saved, or it is saved as dots or not at all.
    part = {'direction': 'REQUEST', 'source_format': 'JSON', 'target_format': 'JSON', 'template': '<#assign body = JsonUtils.getJsonAsMap(input)>\n{"a": "${body.request.txn.ref}"}', 'source': '{}', 'target': ''}
    draft = api('workbench/draft', opco='KE', parts=[part], name='fresh-ke-Pay', values={'url': 'https://x.example', 'headers': {'x-api-key': 'demo-key-not-real', 'x-b': '1'}})
    save(api, {'draft': draft})
    assert live('KE', 'fresh-ke-Pay') == {'x-api-key': 'demo-key-not-real', 'x-b': '1'}
    route = api('biller-ai/new', kind='route', opco='KE', values={'routeId': 'fresh', 'uri': 'https://x.example', 'filters': [{'name': 'BasicAuth', 'args': {'username': 'demo', 'password': 'demo-password'}}]})
    assert route['body']['filters'][0]['args'] == {'username': 'demo', 'password': 'demo-password'}
    # What was not entered just now stays hidden.
    assert api('biller-ai/draft', action='create', kind='route', opco='KE', body={**route['body'], 'filters': [{'name': 'BasicAuth', 'args': {'password': HID}}]})['body']['filters'][0]['args'] == {'password': HID}


# ------------------------------------------------------------------ what a template is for

@pytest.mark.parametrize('flow,partner,api', [('dstv-ke-prod', 'dstv', ''), ('dstv-ke-uat-template', 'dstv', ''), ('DSTV_KE_PROD_LOOKUP', 'dstv', 'LookupDetails'), ('zuku', 'zuku', ''), ('demo-power-ke-ProcessTxn', 'demo-power', 'ProcessTxn')])
def test_where_a_template_runs_is_no_api(flow, partner, api):
    from app.services.presets import built_in
    live = live_index._live({'flow': flow, 'country': 'KE'}, built_in(), {})
    assert (live.partner, live.api) == (partner, api)


def test_what_a_name_does_not_say_is_seen_in_its_fields(api):
    from app.biller_ai import learning
    record = lambda flow, template: {'flowName': flow, 'tenantId': flow.split('-')[1].upper(), 'url': 'https://x.example', 'requestTemplate': '<#assign body = JsonUtils.getJsonAsMap(input)>\n' + template, 'requestTransformationType': 'JSONTOJSON'}
    pays = '{"ref": "${body.request.txn.ref}", "amount": "${body.request.payer.txnAmount.total}", "phone": "${body.request.payer.account.details.msisdn}"}'
    odd = '{"a": "${body.request.somethingElse}", "b": "${body.request.other}"}'
    for flow, template in (('zebra-ke-prod', pays), ('zebra-ug-prod', pays), ('zebra-ke-extra', odd), ('zebra-ug-extra', odd), ('zebra-ke-more', odd)):
        learning.learn_saved(api.learn.db, flow.split('-')[1].upper(), record(flow, template))
    found = api('biller-ai/partner', id='zebra')
    assert [(a['name'], a['known'], [t['flow'] for t in a['live']]) for a in found['apis']] == [('Process transaction', True, ['zebra-ke-prod', 'zebra-ug-prod'])]
    names = lambda ident: [(a['name'], a['known'], [t['flow'] for t in a['live']]) for a in api('biller-ai/partner', id=ident)['apis']]
    # Two that say nothing are two lines, and not one API that is called Other.
    assert names('zebra-extra') == [('zebra-extra', False, ['zebra-ke-extra', 'zebra-ug-extra'])]
    assert api('workbench/replicate', opco='KE', params={'id': 'zebra-ke-extra'})['there'] == ['UG'] and api('workbench/replicate', opco='KE', params={'id': 'zebra-ke-prod'})['there'] == ['UG']


def test_as_many_templates_are_listed_as_someone_wants(api):
    few, many = (api('biller-ai/find', query='process', kind='template', most=most) for most in (3, 60))
    assert len(few['items']) == 3 and few['total'] == many['total'] == len(many['items']) > 3
    api('biller-ai/find', 422, query='x', kind='template', most=1000)
