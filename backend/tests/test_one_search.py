"""The page's one search, what it knows about names, and opening and saving live templates in one step."""
import json
import time
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.biller_ai import finder
from app.database.session import get_db
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.main import service
from app.services import live_templates, template_work
from tests.test_biller_ai import org  # noqa: F401
from tests.test_template_learning import java

PLAIN_ANSWERS = True  # See conftest.py.

WORK = '/transformation-agent/api/v2/workbench/'


@pytest.fixture
def api(org):  # noqa: F811
    def post(path, body, status=200):
        answer = org.client.post(path if path.startswith('/') else WORK + path, json=body)
        assert answer.status_code == status, answer.text
        return answer.json()['data']
    post.org = org
    return post


@pytest.fixture
def db(api):
    session = service.state.integration_api.dependency_overrides[get_db]()
    yield next(session)
    session.close()


def names(found):
    return [(item['kind'], item['id'], item['opco']) for item in found['items']]


def test_one_search_finds_billers_routes_and_templates(api):
    found = api.org('find', {'query': 'demo water', 'opco': 'KE'})
    assert names(found)[0] == ('biller', 'demo-water-ke', 'KE') and ('route', 'demo-water-ke', 'KE') in names(found) and not found['loading']
    # The country can be one of the words, in full or as in a flow name.
    assert names(api.org('find', {'query': 'demo power in uganda', 'opco': 'KE'}))[0] == ('biller', 'demo-power-ug', 'UG') == names(api.org('find', {'query': 'demo-power-ug'}))[0]
    # A category finds its billers, and a word that nothing has finds nothing.
    assert names(api.org('find', {'query': 'electricity', 'opco': 'KE'})) == [('biller', 'demo-power-ke', 'KE')] and api.org('find', {'query': 'demo nothing', 'opco': 'KE'})['items'] == []
    # Before templates were read, one that is asked for by name is looked up in Sculpt.
    assert ('template', 'demo-cards-ke-CreateAccount', 'KE') in names(api.org('find', {'query': 'demo-cards-ke-CreateAccount'}))


def test_a_country_that_does_not_answer_says_so(api, monkeypatch):
    api.org.server.trouble = lambda code, path, query: 503 if code == 'UG' else None
    found = api.org('find', {'query': 'demo', 'opco': 'UG', 'kind': 'biller'})
    assert not found['items'] and 'Uganda' in found['problem'] and not found['loading']
    api.org.server.trouble = None
    # It is not asked again with every letter.
    assert api.org('find', {'query': 'demo p', 'opco': 'UG', 'kind': 'biller'})['problem'] == found['problem']
    monkeypatch.setattr(finder, 'AGAIN', timedelta(0))
    assert api.org('find', {'query': 'demo', 'opco': 'UG', 'kind': 'biller'})['items']


@pytest.fixture
def calls(api):
    """What the organisation is asked for: [(country, path)]."""
    seen = []
    api.org.server.trouble = lambda code, path, query: seen.append((code, path))
    return seen


def test_only_what_is_looked_for_is_called(api, calls):
    look = lambda query, kind, opco='', **more: api.org('find', {'query': query, 'opco': opco, 'kind': kind, **more})
    # The list of billers is read once per country. After that nobody is asked, whoever searches.
    assert names(look('demo power', 'biller', 'KE')) == [('biller', 'demo-power-ke', 'KE')] and {code for code, _ in calls} == {'KE'} and {path for _, path in calls} == {'/biller-categories', '/billers'}
    listed = len(calls)
    for query in ('demo', 'demo w', 'water', 'savings'):
        assert look(query, 'biller', 'KE')['items'] and not look(query, 'biller', 'KE')['loading']
    # Routes and pass-throughs are known by the billers that use them.
    assert names(look('demo power', 'route', 'KE')) == [('route', 'demo-power-ke', 'KE')] and look('water', 'route', 'KE')['items'][0]['detail'] == 'Route of Demo Water'
    assert [(i['kind'], i['routeId'], i['detail']) for i in look('demo water', 'passthrough', 'KE')['items']] == [('passthrough', 'demo-water-ke', 'Pass-throughs of Demo Water')]
    assert len(calls) == listed
    # Without a country, the ones that were listed are searched, and it is said which were not.
    everywhere = look('demo power', 'biller')
    assert names(everywhere) == [('biller', 'demo-power-ke', 'KE')] and len(everywhere['unread']) == 13 and 'KE' not in everywhere['unread'] and len(calls) == listed
    # Templates that are not known are looked up in Sculpt with one call, but not while someone types.
    assert look('demo-cards-ke-CreateAccount', 'template', deep=False)['items'] == [] and len(calls) == listed
    assert names(look('demo-cards-ke-CreateAccount', 'template')) == [('template', 'demo-cards-ke-CreateAccount', 'KE')] and calls[listed:] == [('KE', '/templates/search')]


def test_what_was_learned_is_searched_without_a_call(api, calls, db):
    for flow, country in (('okra-water-ke-ProcessTxn', 'KE'), ('okra-water-ug-ProcessTxn', 'UG'), ('okra-water-ke-LookupDetails', 'KE'), ('dune-gas-ke-ProcessTxn', 'KE')):
        db.add(Item(**live_templates.EVERYONE, knowledge_type=live_templates.TEMPLATE, key=f'{country}/{country}/{flow}', source='sculpt', value={'sides': []}, metadata_json={'country': country, 'tenant': country, 'flow': flow, 'why': ''}))
    db.commit()
    look = lambda query, kind, opco='': api.org('find', {'query': query, 'opco': opco, 'kind': kind})
    assert names(look('okra process', 'template')) == [('template', 'okra-water-ke-ProcessTxn', 'KE'), ('template', 'okra-water-ug-ProcessTxn', 'UG')]
    assert [(i['id'], i['name'], i['detail']) for i in look('okra', 'partner')['items']] == [('okra-water', 'Okra Water', '3 templates in Kenya and Uganda')] and look('okra', 'partner', 'RW')['items'] == []
    assert look('orka water', 'partner')['meant'] == 'okra water' and look('okra', 'route')['items'] == [] and not calls


def test_what_is_saved_is_in_the_list_at_once_for_every_instance(api, calls):
    look = lambda query: api.org('find', {'query': query, 'opco': 'KE', 'kind': 'biller'})['items']
    assert look('demo power')[0]['off'] is False
    other = {engine: dict(kept) for engine, kept in finder._memory.items()}
    draft = api.org('ask', {'prompt': 'disable biller demo-power-ke in Kenya', 'opco': ''})['draft']
    save = lambda draft: api.org('apply', {**{k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True})
    save(draft)
    fresh = api.org('new', {'kind': 'biller', 'opco': 'KE', 'values': {'code': 'kilima-ke', 'name': 'Kilima Power', 'routeId': 'kilima-route'}})
    save(fresh)
    listed = sum(path == '/biller-categories' for _, path in calls)
    # Another instance still has the list from before in memory.
    for engine, kept in other.items():
        finder._memory[engine] = kept
    assert look('demo power')[0]['off'] is True and look('kilima')[0]['id'] == 'kilima-ke' and api.org('find', {'query': 'kilima', 'opco': 'KE', 'kind': 'route'})['items'][0]['id'] == 'kilima-route'
    assert sum(path == '/biller-categories' for _, path in calls) == listed == 1


def test_an_old_list_is_read_again_in_the_background(api, calls, monkeypatch):
    assert api.org('find', {'query': 'demo', 'opco': 'KE', 'kind': 'biller'})['items']
    listed = len(calls)
    monkeypatch.setattr(finder, 'FRESH', timedelta(0))
    assert api.org('find', {'query': 'demo', 'opco': 'KE', 'kind': 'biller'})['items']  # From the old one, at once.
    for _ in range(100):
        if len(calls) >= 2 * listed:
            break
        time.sleep(.02)
    monkeypatch.setattr(finder, 'FRESH', timedelta(hours=12))
    assert len(calls) == 2 * listed
    # And whenever someone wants that.
    again = api.org('billers', {'opco': 'KE'})
    assert again['count'] == 3 and not again['problem'] and len(calls) == 3 * listed


def test_a_slow_list_does_not_hold_up_the_answer(api, db, monkeypatch):
    monkeypatch.setattr(finder.service, 'listing', lambda kind, opco, params: (time.sleep(.3), [{'code': 'A', 'name': 'Acme'}])[1])
    monkeypatch.setattr(finder, 'WAIT', .05)
    first = finder.billers(db, 'KE', wait=.05)
    assert first[0] == [] and first[2] is True
    time.sleep(1)
    assert finder.billers(db, 'KE')[0][0]['code'] == 'A'


def test_a_live_template_opens_ready_to_work_on(api):
    opened = api('live', {'opco': 'ke', 'flow': 'demo-cards-ke-CreateAccount'})
    assert opened['params'] == {'id': 'demo-cards-ke-CreateAccount', 'tenantId': 'KE'} and list(opened['sides']) == ['request']
    row = opened['sides']['request']['rows'][0]
    assert (row['target_field'], row['source_field'], row['kind'], row['value']) == ('phone', 'msisdn', 'field', '255712345678')
    api('live', {'opco': 'KE', 'flow': 'no-such-flow'}, 404)


def part_of(side):
    return {name: side[name] for name in ('direction', 'source_format', 'target_format', 'template', 'source', 'headers', 'properties', 'target', 'notes')}


def test_changing_and_saving_a_live_template_teaches_at_once(api):
    opened = api('live', {'opco': 'KE', 'flow': 'demo-cards-ke-CreateAccount'})
    changed = api('change', {'part': part_of(opened['sides']['request']), 'text': 'add channel = "USSD"'})
    assert changed['said'] == ['channel is added'] and [row['target_field'] for row in changed['rows']] == ['phone', 'channel']
    draft = api('draft', {'opco': 'KE', 'parts': [part_of(changed)], 'params': opened['params']})
    # Only the template differs: samples that did not change stay as they are.
    assert [change['path'] for change in draft['changes']] == ['requestTemplate'] and any(line['kind'] == '+' and 'USSD' in line['text'] for line in draft['lines']['request'])
    saved = api.org('apply', {**{k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True})
    assert 'everything was saved' in saved['reply']
    known = api.org.client.get('/transformation-agent/api/v2/biller-ai/knowledge').json()['data']
    assert known['approved'] == 1
    assert names(api.org('find', {'query': 'demo cards createaccount', 'opco': 'KE'}))[0][0] in ('template', 'biller')
    # The same record again: someone else changed it in between.
    api.org('apply', {**{k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True}, 409)


def test_a_new_template_is_saved_with_its_samples(api):
    part = {'direction': 'REQUEST', 'template': '<#assign body = JsonUtils.getJsonAsMap(input)>{"p": "${body.request.txn.ref}"}', 'source': '{"txn": {"ref": "1"}}', 'target': '{"p": "x"}'}
    draft = api('draft', {'opco': 'RW', 'parts': [part], 'name': 'acme-rw-Pay', 'values': {'url': 'https://acme.example/pay'}})
    assert not draft['missing'] and json.loads(draft['body']['requestInput']) == {'inputRequest': {'txn': {'ref': '1'}}, 'inputHeaders': {}, 'additionalProperties': {}} and draft['body']['requestTransformationType'] == 'JSONTOJSON'
    assert 'Add flowName.' in api('draft', {'opco': 'RW', 'parts': [part]})['missing']


def test_a_failing_memory_never_fails_a_save(api, monkeypatch):
    monkeypatch.setattr(template_work, 'remember_record', lambda *a: 1 / 0)
    part = {'direction': 'REQUEST', 'template': '{"p": "x"}', 'source': '{}'}
    draft = api('draft', {'opco': 'RW', 'parts': [part], 'name': 'acme-rw-Pay2', 'values': {'url': 'https://acme.example/pay'}})
    assert 'Created' in api.org('apply', {**{k: draft[k] for k in ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')}, 'confirmed': True})['reply']


def test_the_changed_lines_of_a_text():
    seen = lambda before, after: ' '.join(line['kind'].strip() + line['text'] for line in template_work.lines('\n'.join(before), '\n'.join(after)))
    assert seen('abcdefghij', 'abcdeXghij') == '… d e -f +X g h …' and seen('abcdefghij', 'Xbcdefghij') == '-a +X b c …' and seen('abcdefghij', 'abcdefghiX') == '… h i -j +X'
    assert seen('abcdefghijklm', 'aXcdefghijkYm') == 'a -b +X c d … j k -l +Y m' and seen('abcde', 'aXcYe') == 'a -b +X c -d +Y e' and seen('abc', 'aXc') == 'a -b +X c'


def test_bare_references_are_completed(monkeypatch):
    from app.schemas.workbench import Part
    from app.transformations.runtime_client import FreeMarkerRuntimeClient
    ran = []
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda self, template, *a, **k: ran.append(template) or {'success': True, 'output': '{"a": "1"}'})
    shown = template_work.view(Part(template='<#assign body = JsonUtils.getJsonAsMap(input)>\n{"a": "$body.request.x"}', source='{"x": "1"}'))
    assert shown['completed'] == 1 and '"${body.request.x}"' in shown['template'] and '${body.request.x}' in ran[0]


# ------------------------------------------------------------------ what it knows

def test_what_it_knows_can_be_looked_up_and_tried(api):
    look = lambda name, side='request': api.org('knowledge/try', {'name': name, 'side': side})
    # Without any live template, the words of a name still say a lot.
    assert look('customerMsisdn')['field'] == 'payer.account.details.msisdn' and look('montant')['field'] == 'payer.txnAmount.total' and look('receiptNo', 'response')['field'] == 'partnerReference'
    assert look('feeAmount')['field'] == '' and 'secret' in look('apiKey')['reason'].lower()
    assert api.org.client.get('/transformation-agent/api/v2/biller-ai/knowledge').json()['data']['glossary'] == []


@java
def test_the_glossary_has_names_only():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.biller_ai import learning
    from app.database.base import Base
    import org_templates
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        for country, record, _ in org_templates.templates():
            sides, why = learning.read_record(record, live_templates.by_running)
            db.add(Item(**live_templates.EVERYONE, knowledge_type=live_templates.TEMPLATE, key=f"{country}/{record['flowName']}", source='sculpt', value={'sides': sides},
                        metadata_json={'country': country, 'flow': record['flowName'], 'family': learning.family_of(record['flowName'], country), 'partner': '', 'why': why}))
        db.commit()
        live_templates.rebuild(db)
        listed = {(entry['side'], entry['field']): entry for entry in live_templates.glossary(db)}
        phone = listed[('request', 'payer.account.details.msisdn')]
        assert phone['uses'] >= sum(name['uses'] for name in phone['names'][:3]) > 10 and phone['names'][0]['partners'] >= 1
        kept = json.dumps(live_templates.glossary(db))
        assert not any(value in kept for value in ('0788000000', 'SUCCESS', 'demo-key', 'https://', '1500'))
        # A model of an older version is not used, but what it says about itself is shown until there is a new one. It stays, for going back.
        row = db.scalar(live_templates._model_row(db))
        assert not live_templates.outdated(db) and live_templates.base_model(db)
        row.knowledge_type = 'LIVE_MODEL'
        db.commit()
        live_templates._known.update(mark=None)
        assert live_templates.outdated(db) and live_templates.base_model(db) is None and live_templates.summary(db)['templates'] > 100
        live_templates.rebuild(db)
        assert live_templates.base_model(db) and live_templates.base_model(db).indicators[0] and not live_templates.outdated(db)
        kinds = lambda: sorted(kind for kind in db.scalars(select(Item.knowledge_type).where(Item.knowledge_type.startswith('LIVE_MODEL'))))
        assert kinds() == ['LIVE_MODEL', live_templates.MODEL] and db.scalar(live_templates._model_row(db)).knowledge_type == live_templates.MODEL
        db.execute(update(Item).where(Item.knowledge_type == 'LIVE_MODEL').values(updated_at=datetime(2026, 1, 1)))
        live_templates.rebuild(db)
        assert kinds() == [live_templates.MODEL]


# ------------------------------------------------------------------ requests in words, with names as people say them

@pytest.fixture
def says(api, db):
    # The billers of these countries are listed first, as the page does when someone chooses a country.
    for country in ('KE', 'UG', 'TZ'):
        finder.billers(db, country, wait=10)
    return lambda prompt, opco='KE', **more: api.org('ask', {'prompt': prompt, 'opco': opco, **more})


@pytest.mark.parametrize('prompt,opco,ident,change', [
    ('disable demo power', 'KE', 'demo-power-ke', ('status', 'ENABLED', 'DISABLED')), ('disable demo power in uganda', 'KE', 'demo-power-ug', ('status', 'ENABLED', 'DISABLED')),
    ('change category of demo-power-ke to WATER', 'KE', 'demo-power-ke', ('categoryCode', 'ELECTRICITY', 'WATER')), ('set the category of demo water in kenya to POWER', 'UG', 'demo-water-ke', ('categoryCode', 'WATER', 'POWER')),
    ('set name of demo water to Water Co', 'KE', 'demo-water-ke', ('name', 'Demo Water', 'Water Co')), ('turn off demo-powr', 'KE', 'demo-power-ke', ('status', 'ENABLED', 'DISABLED'))])
def test_a_change_finds_the_record_by_the_name_people_use(says, prompt, opco, ident, change):
    answer = says(prompt, opco)
    assert answer['kind'] == 'draft' and answer['draft']['params']['id'] == ident and [(c['path'], c['before'], c['after']) for c in answer['draft']['changes']] == [change]


def test_a_name_that_fits_several_is_asked_and_the_answer_is_enough(says):
    asked = says('open biller demo')
    assert asked['kind'] == 'question' and asked['options'] == ['demo-cards-ke (biller, Kenya)', 'demo-power-ke (biller, Kenya)', 'demo-water-ke (biller, Kenya)']
    assert says('demo-water-ke (biller, Kenya)', pending=asked['pending'])['params']['id'] == 'demo-water-ke'
    assert says('enable xyz bank')['reply'] == 'I found nothing called “xyz bank” in Kenya. Check the spelling, or name the country.'
    read = says('fetch biller demo-power')
    assert read['kind'] == 'trace' and read['reply'].startswith('There is no biller “demo-power” in Kenya. I took Demo Power instead.')


def test_the_same_biller_in_two_countries_has_two_codes(says):
    for prompt, opco in (('compare demo-power-tz with Kenya', 'TZ'), ('compare demo-power-tz with Kenya', ''), ('compare demo-power-tz with Kenya', 'UG'), ('compare biller demo-power in tanzania and kenya', '')):
        answer = says(prompt, opco)
        assert answer['kind'] == 'compare' and answer['opcos'] == ['TZ', 'KE'] and '“demo-power-tz” and “demo-power-ke”' in answer['reply']


def test_all_billers_of_a_country_are_listed_at_once(says):
    answer = says('list billers')
    assert answer['kind'] == 'list' and [item['code'] for item in answer['items']] == ['demo-cards-ke', 'demo-power-ke', 'demo-water-ke'] and answer['reply'] == '3 billers in Kenya.'


def test_typing_errors_are_corrected_only_when_nothing_else_is_found(says, api):
    found = api.org('find', {'query': 'dmeo wtaer', 'opco': 'KE'})
    assert found['meant'] == 'demo water' and names(found)[0] == ('biller', 'demo-water-ke', 'KE')
    assert 'meant' not in api.org('find', {'query': 'demo water', 'opco': 'KE'}) and api.org('find', {'query': 'qqqq', 'opco': 'KE'})['items'] == []


def test_what_a_browser_does_to_numbers_is_no_change():
    from app.biller_ai import records
    live = {'multiplier': 2.0, 'id': 12345678901234567890, 'retries': 5, 'on': True}
    back = records.restore({'multiplier': 2, 'id': 12345678901234567000, 'retries': 6, 'on': True}, live)
    assert back == {**live, 'retries': 6} and type(back['multiplier']) is float and [c['path'] for c in records.diff(live, back)] == ['retries']


@pytest.mark.parametrize('prompt,opco,countries', [
    ('show biller demo-power-ke', '', ['KE']), ('disable demo-power-ke', 'UG', ['KE']), ('disable demo-power-ke in Uganda', 'KE', ['UG']), ('show biller demo-power', 'UG', ['UG']), ('copy route demo-power-ke to Uganda', '', ['KE', 'UG']),
    # Two codes in one name, and one at its start, say nothing.
    ('show route link-tz-ke', 'UG', ['UG']), ('show route ke-bank', 'UG', ['UG'])])
def test_a_name_can_say_its_country(prompt, opco, countries):
    from app.biller_ai import prompts
    intent = prompts.parse(prompt, opco)
    assert intent.get('opcos', intent.get('pending', {}).get('intent', {}).get('opcos')) == countries


# ------------------------------------------------------------------ what a form for a new record offers

@pytest.mark.parametrize('codes,opco,name', [
    (['demo-power-ke', 'demo-water-ke', 'demo-cards-ke'], 'KE', 'kilima-power-ke'), (['UMEME', 'YAKA', 'NWSC', 'DSTV', 'GOTV'], 'UG', 'KILIMA-POWER'), (['umeme_ug', 'nwsc_ug', 'dstv_ug', 'ura_tax_ug', 'x_ug'], 'UG', 'kilima_power_ug'),
    (['KE.ZUKU', 'KE.KPLC', 'KE.GOTV', 'KE.DSTV', 'KE.NAIROBI_WATER'], 'KE', 'KE.KILIMA_POWER'), (['KplcPrepaid', 'ZukuTv', 'NairobiWater', 'StarTimes', 'DstvPay'], 'KE', 'KilimaPower'),
])
def test_a_new_code_is_written_like_the_others(codes, opco, name):
    from app.services import naming
    assert naming.compose('Kilima Power', opco, '', naming.habit_of(codes, opco)) == name


def test_what_a_form_offers(api, calls):
    found = api.org('choices', {'opco': 'KE'})
    everyone = ['demo-cards-ke', 'demo-power-ke', 'demo-water-ke']
    assert (found['categories'], sorted(found['codes']), found['routes']) == (['ELECTRICITY', 'SAVINGS', 'WATER'], everyone, everyone)
    assert found['habit']['pattern'] == '{partner}-{cc}' and not found['problem'] and not found['loading']
    asked = len(calls)
    assert api.org('choices', {'opco': 'KE'})['codes'] == found['codes'] and len(calls) == asked
