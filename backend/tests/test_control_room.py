"""Every partner in every country at a glance, who changed what, and putting back how a record was."""
import json
import time

from app.biller_ai import records, room
from app.services import presets
from tests.test_biller_ai import BASE, ask, org  # noqa: F401
from tests.test_template_learning import java, learn  # noqa: F401

WORK = '/transformation-agent/api/v2/workbench/'
KEEP = ('action', 'kind', 'opco', 'params', 'body', 'fingerprint')


def save(org, draft, who='B0123456'):  # noqa: F811
    answer = org.client.post(BASE + 'apply', json={**{k: draft[k] for k in KEEP}, 'confirmed': True}, headers={'x-auuid': who})
    assert answer.status_code == 200, answer.text
    return answer.json()['data']


def changes(org, kind, opco, ident, **more):  # noqa: F811
    return org('changes', {'kind': kind, 'opco': opco, 'id': ident, **more})['changes']


# ------------------------------------------------------------------ at a glance

def test_the_control_room_shows_every_partner_in_every_country(learn):
    learn(opcos=['KE', 'UG', 'TZ'])
    seen = learn.org.client.get(BASE + 'room').json()['data']
    assert [api['name'] for api in seen['apis'][:2]] == ['Customer details', 'Process transaction'] and [c['opco'] for c in seen['countries']] == ['KE', 'TZ', 'UG']
    assert seen['templates'] == sum(c['templates'] for c in seen['countries']) > 60 and seen['read'] and seen['read_at'] and not seen['running'] and not seen['before']
    okra, moringa = (next(row for row in seen['rows'] if row['id'] == who) for who in ('okra-water', 'moringa-energy'))
    # Its payment always answers success, in both countries. The payment of the other one is not live in Uganda.
    assert okra['name'] == 'Okra Water' and okra['templates'] == 2 and {opco: state[:2] for opco, state in okra['at'].items()} == {'KE': '-2', 'UG': '-2'}
    assert {opco: state[:2] for opco, state in moringa['at'].items()} == {'KE': '11', 'UG': '1-'}
    # Those in most countries come first, and the numbers of a country are those of its templates.
    many = [len(row['at']) for row in seen['rows']]
    assert many == sorted(many, reverse=True) and seen['look'] == sum(c['look'] for c in seen['countries']) == 3
    assert all(set(state) <= set('-012') and len(state) == len(seen['apis']) for row in seen['rows'] for state in row['at'].values())


def test_an_empty_control_room_says_that_nothing_was_read(org):  # noqa: F811
    seen = org.client.get(BASE + 'room').json()['data']
    assert (seen['rows'], seen['countries'], seen['templates'], seen['read'], seen['read_at'], seen['changes']) == ([], [], 0, False, None, [])


def test_the_control_room_is_quick_with_thousands_of_templates(learn):
    from app.knowledge.db_models import KnowledgeItemModel as Item
    from app.models.user import UserModel
    from app.services import live_templates
    apis, places = ('ProcessTxn', 'LookupDetails', 'TxnStatus'), ('KE', 'UG', 'TZ', 'RW', 'ZM')
    learn.db.add_all([Item(**live_templates.EVERYONE, knowledge_type=live_templates.TEMPLATE, key=f'{c}|{c}|p{n}-{c.lower()}-{a}', source='x', value={}, metadata_json={'flow': f'partner{chr(97 + n % 26)}{chr(97 + n // 26 % 26)}{chr(97 + n // 676)}-{c.lower()}-{a}', 'country': c, 'tenant': c, 'found': []}) for n in range(400) for c in places for a in apis])
    learn.db.commit()
    user = UserModel(id=1, username='t', email='t@example.com', password_hash='x', is_active=True)
    room.overview(learn.db, user, presets.built_in())
    began = time.perf_counter()
    seen = room.overview(learn.db, user, presets.built_in())
    assert seen['templates'] == 6000 and len(seen['rows']) == 400 and time.perf_counter() - began < 1.5


# ------------------------------------------------------------------ who changed what

def test_everyone_sees_who_changed_a_record_and_can_put_it_back(org):  # noqa: F811
    route = lambda: org.server.countries['UG'].routes['demo-water-ug']
    ask(org, 'show route demo-water-ug in UG')
    was = json.loads(json.dumps(route()))
    save(org, ask(org, 'change response timeout to 21 seconds on route demo-water-ug in UG')['draft'], 'B0000001')
    save(org, ask(org, 'change connect timeout to 9 seconds on route demo-water-ug in UG')['draft'], 'B0000002')
    found = changes(org, 'route', 'UG', 'demo-water-ug')
    assert [(c['by'], c['ok'], c['back'], [d['path'] for d in c['changes']]) for c in found] == [('B0000002', True, True, ['metadata.connect-timeout']), ('B0000001', True, True, ['metadata.response-timeout'])]
    assert changes(org, 'route', 'KE', 'demo-water-ug') == [] == changes(org, 'biller', 'UG', 'demo-water-ug')
    # Before the first of them: both are undone. It is only a draft until a person saves it.
    back = org('back', {'change': found[-1]['id']})
    assert (back['kind'], back['opco'], back['params']['id']) == ('route', 'UG', 'demo-water-ug') and 'demo-password' not in json.dumps([back, found])
    assert route()['metadata']['response-timeout'] == '21000'
    draft = org('draft', {'action': 'update', **{k: back[k] for k in ('kind', 'opco', 'params')}, 'body': back['record']})
    assert {c['path'] for c in draft['changes']} == {'metadata.connect-timeout', 'metadata.response-timeout'}
    save(org, draft)
    assert route()['metadata'] == was['metadata'] and route()['filters'] == was['filters']  # With its password.
    assert len(changes(org, 'route', 'UG', 'demo-water-ug')) == 3


def test_an_earlier_version_of_a_template_comes_back_line_by_line(org):  # noqa: F811
    flow = 'moringa-energy-ke-ProcessTxn'
    live = lambda: next(t for t in org.server.countries['KE'].templates.values() if t['flowName'] == flow)
    opened = org.client.post(WORK + 'live', json={'opco': 'KE', 'flow': flow}).json()['data']
    was = json.loads(json.dumps(live()))
    part = opened['sides']['request']
    changed = org.client.post(WORK + 'change', json={'part': {k: part[k] for k in ('direction', 'source_format', 'target_format', 'template', 'source', 'headers', 'properties', 'target', 'notes')}, 'changes': [{'target': 'source', 'source': '=AIRTEL_KENYA'}]}).json()['data']
    parts = [{k: side[k] for k in ('direction', 'source_format', 'target_format', 'template', 'source', 'headers', 'properties', 'target', 'notes')} for side in (changed, opened['sides']['response'])]
    save(org, org.client.post(WORK + 'draft', json={'opco': 'KE', 'params': opened['params'], 'parts': parts, 'values': {'url': 'https://new.moringa-energy.example/pay'}}).json()['data'])
    assert 'AIRTEL_KENYA' in live()['requestTemplate']
    (one,) = changes(org, 'template', 'KE', flow, tenantId='KE')
    assert [(line['kind'], line['text'].strip()) for line in one['lines']['request'] if line['kind'] in '+-'] == [('-', '"source": "AIRTEL_KE",'), ('+', '"source": "AIRTEL_KENYA",')] and list(one['lines']) == ['request']
    assert [c['path'] for c in one['changes']] == ['url'] and 'requestTemplate' not in json.dumps(one['changes'])
    assert changes(org, 'template', 'KE', flow, tenantId='other') == [] and len(changes(org, 'template', 'KE', flow)) == 1
    back = org('back', {'change': one['id']})['record']
    assert back['requestTemplate'] == was['requestTemplate'] and back['url'] == was['url'] and back['headers']['Authorization'] == records.HIDDEN
    save(org, org('draft', {'action': 'update', 'kind': 'template', 'opco': 'KE', 'params': opened['params'], 'body': back}))
    assert (live()['requestTemplate'], live()['url'], live()['headers']) == (was['requestTemplate'], was['url'], was['headers'])


def test_what_the_systems_keep_themselves_is_not_put_back(org):  # noqa: F811
    before = {'id': 7, 'optLock': 1, 'version': '1.0', 'name': 'A', 'rows': [{'id': 1, 'x': 1}], 'deep': {'updatedAt': 'then', 'y': 1}}
    live = {'id': 7, 'optLock': 4, 'version': '1.3', 'name': 'B', 'rows': [{'id': 1, 'x': 2}, {'id': 2}], 'deep': {'updatedAt': 'now', 'y': 2}, 'updatedAt': 'now', 'extra': 1}
    assert records.as_before(before, live) == {'id': 7, 'optLock': 4, 'version': '1.3', 'name': 'A', 'rows': [{'id': 1, 'x': 1}], 'deep': {'updatedAt': 'now', 'y': 1}, 'updatedAt': 'now'}


def test_a_change_that_failed_or_is_new_has_nothing_to_put_back(org):  # noqa: F811
    made = org('new', {'kind': 'route', 'opco': 'KE', 'values': {'routeId': 'kilima', 'uri': 'https://api.kilima.example'}})
    save(org, made)
    (one,) = changes(org, 'route', 'KE', 'kilima')
    assert one['action'] == 'create' and not one['back'] and 'not kept' in org('back', {'change': one['id']}, 404)['detail'] and org('back', {'change': 99999}, 404)
    latest = org.client.get(BASE + 'room').json()['data']['changes']
    assert [(c['summary'], c['by'], 'changes' in c) for c in latest] == [('Created route “kilima” in Kenya', 'B0123456', False)]
