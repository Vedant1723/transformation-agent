"""Learning from the live templates of every country, against the organisation API simulator over real HTTP."""
import json
import os
import re
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker

from app.biller_ai import config, countries, learning, service as organisation
from app.database.base import Base
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.main import service
from app.services import live_templates, template_check
from app.transformations import field_model
from app.transformations.payload_generator import generate_payload
from app.transformations.runtime_client import FreeMarkerRuntimeClient
from app.transformations.template_corrections import correct_bare_references
from app.transformations.template_reader import Unreadable, read_template
from test_biller_ai import org  # noqa: F401
from test_regex_payload import TEMPLATE as UAT

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'local-app'))
import org_templates  # noqa: E402

ALL = org_templates.templates()
TRANSFORM = '/transformation-agent/api/v2/transformations/'
LEARN = '/transformation-agent/api/v2/biller-ai/learning'
J = '<#assign body = JsonUtils.getJsonAsMap(input)>\n'
X = "<#assign body = xml['child::node()']>\n"
java = pytest.mark.skipif(os.getenv('RUN_JAVA_ACCEPTANCE') != '1', reason='needs the Java FreeMarker renderer')


# ------------------------------------------------------------------ reading one template

READS = {
    'aliases': ('REQUEST', J + '<#assign r = body.request><#assign a = r.payer.account>{"m":"${a.msisdn!""}","n":${r.amount?number?c}}', {'m': 'payer.account.msisdn', 'n': 'amount'}),
    'an alias that is set again': ('REQUEST', J + '<#assign v = body.request.a>{"m":"${v}",<#assign v = body.request.b>"n":"${v}"}', {'m': 'a', 'n': 'b'}),
    'bare references': ('RESPONSE', J + '{"m":"$body.data.msg"}', {'m': 'data.msg'}),
    'guards': ('REQUEST', J + '{"m": <#if body.request.a?has_content>"${body.request.a}"<#else>null</#if>, <#if !body.request.b??>"n":""<#else>"n":"${body.request.b}"</#if>}', {'m': 'a', 'n': 'b'}),
    'then': ('REQUEST', J + '{"m":"${(body.request.a?has_content)?then(body.request.a, "")}"}', {'m': 'a'}),
    'macros': ('REQUEST', J + '<#macro f n v="">"${n}":"${v}"</#macro>{<@f n="phone" v=body.request.a/>,<@f n="ref" v=body.request.b/>}', {'phone': 'a', 'ref': 'b'}),
    'a captured block': ('REQUEST', J + '<#assign who>+${body.request.a}</#assign>{"m":"${who}"}', {'m': 'a'}),
    'lists': ('REQUEST', J + '{"l":[<#list (body.request.items)![] as i>{"c":"${i.code}"}<#if i_has_next>,</#if></#list>]}', {'l.0.c': 'items.0.code'}),
    'a filtered list': ('REQUEST', J + '{"l":[<#list body.request.items?filter(x -> x.on) as i>{"c":"${i.code}"}<#sep>,</#list>]}', {'l.0.c': 'items.0.code'}),
    'soap': ('REQUEST', J + '<s:Envelope xmlns:s="urn:s"><s:Body><p:Tel xmlns:p="urn:p">${body.request.a?xml}</p:Tel></s:Body></s:Envelope>', {'{urn:s}Envelope.{urn:s}Body.{urn:p}Tel': 'a'}),
    'an xml reply': ('RESPONSE', X + '{"c":"${body.STATUS}","n":"${body["soap:Body"].NAME}"}', {'c': 'STATUS', 'n': 'Body.NAME'}),
    'headers and properties': ('REQUEST', J + '{"h":"${body.headers["x-id"]}","p":"${body.addProps.partner}"}', {'h': 'headers.x-id', 'p': 'addProps.partner'}),
    'changed values': ('REQUEST', J + '{"m":"256${body.request.a?substring(1)}","n":"${DateUtils.format(body.request.ts, "yyyy")}"}', {'m': 'a', 'n': 'ts'}),
    'counters': ('REQUEST', J + '<#assign n = 0><#assign all = []>{"l":[<#list body.request.items as i><#assign n++><#assign all += [i.code]>{"no":${n},"c":"${i.code}"}<#sep>,</#list>],"all":"${all?join(",")}"}', {'l.0.c': 'items.0.code'}),
    'a list by number': ('REQUEST', J + '{"l":[<#list 0..<body.request.items?size as i>{"c":"${body.request.items[i].code}"}<#sep>,</#list>]}', {'l.0.c': 'items.0.code'}),
    'one item of a list': ('REQUEST', J + '{"m":"${body.request.params?filter(p -> p.name == "m")?first.value}","n":"${(body.request.params![])[0].value}","f":"${body.request.items?first.code}"}', {'m': 'params.0.value', 'n': 'params.0.value', 'f': 'items.0.code'}),
    'form fields': ('REQUEST', J + 'phone=${body.request.a?url}&amp;ref=${body.request.b}\n&key=abc', {'phone': 'a', 'ref': 'b'}),
    'an address': ('REQUEST', J + '/v1/bills?meter=${body.request.a}', {'meter': 'a'}),
    'JSON in a form': ('REQUEST', J + 'data={"p":"${body.request.a}"}', {'data.p': 'a'}),
    'card messages': ('REQUEST', J + '0=0200\n4=${body.request.amount}', {'4': 'amount'}),
    'comments and single quotes': ('REQUEST', J + "{ // who\n 'p': '${body.request.a}' /* , \"x\": 1 */ }", {'p': 'a'}),
    'closed by the opposite condition': ('REQUEST', J + '<#if body.request.a?has_content>{"p":"${body.request.a}","q":{"r":"${body.request.b}"</#if><#if !body.request.a?has_content>{"p":""<#else>}</#if>}', {'p': 'a', 'q.r': 'b'}),
    'a helper before the output': ('REQUEST', J + '${log.info("x")!}\n{"p":"${body.request.a}"}', {'p': 'a'}),
    'a macro that prints any object': ('REQUEST', J + org_templates.PRINT + '{"p":"${body.request.a}","all":<@print it=body.request.b/>}', {'p': 'a'}),
    'a macro inside a macro of the same name': ('REQUEST', J + '<#macro o n>"${n}":{<#nested>}</#macro>{<@o n="x"><@o n="y">"p":"${body.request.a}"</@o></@o>}', {'x.y.p': 'a'}),
    'a list at the top': ('REQUEST', J + '[{"p":"${body.request.a}"}]', {'p': 'a'}),
    'an encoding of its own': ('REQUEST', J + '<?xml version="1.0" encoding="UTF-16"?>\n<M><P>${body.request.a}</P></M>', {'M.P': 'a'}),
    'a full name': ('REQUEST', J + '{"n":"${body.request.firstName} ${body.request.lastName}"}', {'n': '@fullname:firstName|lastName'}),
    # These are not what a field means, so they teach nothing.
    'conditions': ('RESPONSE', J + '{"s":"<#if body.code == "00">OK<#else>KO</#if>","t":"${(body.code == "00")?then("Y","N")}"}', {}),
    'cut out of a message': ('RESPONSE', J + '<#assign n = body.msg?matches(r"\\d+")>{"m":"<#list n as x>${x}</#list>","p":"${body.name?split(" ")[0]}"}', {}),
    'two fields in one': ('REQUEST', J + '{"m":"${body.request.a}${body.request.b}","t":"${body.request.x?number + body.request.y?number}"}', {}),
    'fixed and made values': ('REQUEST', J + '{"key":"abc","now":"${.now}","id":"${1 + 2}"}', {}),
    'a different field in each branch': ('REQUEST', J + '{<#if body.request.t == "A">"m":"${body.request.a}"<#else>"m":"${body.request.b}"</#if>}', {}),
}


@pytest.mark.parametrize('name', READS)
def test_reader(name):
    direction, template, fields = READS[name]
    assert read_template(template, direction)['fields'] == fields


DEEP = J + '{' + '<#if body.a?has_content>' * 60 + '"x":"${body.x}"' + '<#else>"x":"${body.y}"</#if>' * 60 + '}'


@pytest.mark.parametrize('template, says', [(DEEP, 'nested too deeply'), (J + '<#macro m><@m/></#macro><@m/>', 'put together while it runs'), (J + '<#if body.a>{"a":1}', 'not closed'), (J + '{"a":"${body.a"}', 'not closed'), (J + 'x {${body.a}', 'not JSON'), (J + '{"a"', 'not JSON'), (J + '{"a":{', 'not complete'), (J + 'plain ${body.a} text', '^Writes plain text'), ('${input}', '^Passes its input on'), (J + '${JsonUtils.toJson(body.data)}', '^Passes its input on'), ('x' * 300_001, 'too long')])
def test_what_cannot_be_read_says_why(template, says):
    with pytest.raises(Unreadable, match=says):
        read_template(template, 'RESPONSE')


def test_a_huge_template_does_not_hold_up_the_others():
    # 250 KB with 3,000 conditions took 27 seconds while bare references were looked up one by one.
    template = J + '{' + ',\n'.join(f'"f{i}": <#if body.request.a{i}?has_content>"$body.request.a{i}"<#else>null</#if>' for i in range(3000)) + '}'
    began = time.monotonic()
    sides, why = learning.read_record({'requestTemplate': template, 'requestTransformationType': 'JSONTOJSON'})
    assert not why and len(sides[0]['fields']) == live_templates.MAX_FIELDS and time.monotonic() - began < 5
    assert learning.read_record({'requestTemplate': J + '<#if body.a>' * 12000, 'requestTransformationType': 'JSONTOJSON'})[1].startswith('Could not be read')


def test_reader_finds_what_the_simulated_templates_map():
    for _, record, truth in ALL:
        for side, fields in truth.items():
            kind, template = record[f'{side}TransformationType'], record[f'{side}Template']
            assert read_template(template, side.upper(), kind.split('TO')[1])['fields'] == fields, record['flowName']


# The untidy part of a real system, as the first run on UAT showed it.
@pytest.mark.parametrize('saved', [True, False])
@pytest.mark.parametrize('name, learns', [(name, learns) for name, _, _, learns in org_templates.EVERYDAY])
def test_everyday_templates(name, learns, saved):
    record = next(r for _, r, _ in org_templates.everyday() if r['flowName'] == f'misc-{name}-cd')
    sides, why = learning.read_record(record if saved else {**record, 'requestInput': None})
    assert sides[0]['fields'] == learns if isinstance(learns, dict) else why.startswith(learns) and not sides


@java
@pytest.mark.parametrize('name, learns', [(name, learns) for name, _, _, learns in org_templates.RUN])
def test_what_cannot_be_read_is_run(name, learns):
    record = next(r for _, r, _ in org_templates.everyday() if r['flowName'] == f'misc-{name}-cd')
    assert learning.read_record(record)[1].startswith('Could not be read')
    sides, why = learning.read_record(record, live_templates.by_running)
    assert not why and sides[0]['fields'] == learns and sides[0]['how'] == {'traced': len(learns)}


@java
def test_running_agrees_with_reading():
    # Two ways that know nothing of each other: what the text says, and what comes out.
    compared = 0
    for _, record, truth in ALL:
        for side, fields in truth.items():
            source, target = record[side + 'TransformationType'].split('TO')
            _, given, _ = live_templates._input(side.upper(), record[side + 'Template'], source, learning.sculpt.unwrap(record[learning.sculpt.SIDES[side][1]])[0], None, None)
            ran = template_check.trace(record[side + 'Template'], side.upper(), source, target, given)
            read = live_templates.example(side.upper(), record[side + 'Template'], source, target, learning.sculpt.unwrap(record[learning.sculpt.SIDES[side][1]])[0])['fields']
            # A value that a condition is about cannot be told from the text it is compared with.
            assert ran and all(read.get(t) == s for t, s in ran['fields'].items()) and len(ran['fields']) >= len(read) - 1, (record['flowName'], side, ran and ran['fields'], read)
            compared += len(ran['fields'])
    assert compared > 1500


def test_only_made_up_values_and_the_templates_own_texts_are_sent(monkeypatch):
    sent = []
    def execute(self, template, payload, *a, **k):
        sent.append(payload)
        return {'success': True, 'output': json.dumps({'tel': '+' + payload['msisdn'], 'sum': payload['amount'], 'state': payload['status']})}
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', execute)
    ran = template_check.trace('<#if body.request.status == "PAID">${x}</#if>', 'REQUEST', 'JSON', 'JSON', {'msisdn': '0788123456', 'amount': 1500, 'status': 'SECRET', 'active': True})
    assert ran['fields'] == {'tel': 'msisdn', 'sum': 'amount', 'state': 'status'}
    assert sent == [{'msisdn': '70001313', 'amount': 70002626, 'status': 'PAID', 'active': True}, {'msisdn': '70001313', 'amount': 70002626, 'status': '70003939', 'active': True}]


def test_what_running_cannot_tell_is_not_learned(monkeypatch):
    outputs = iter(['{"a": "70001313", "b": "70001313/70002626", "c": "x"}', '{"a": "70002626", "b": "", "c": "x"}'])
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda *a, **k: {'success': True, 'output': next(outputs)})
    # Another field in each branch, two fields in one, and a fixed text.
    assert template_check.trace('body.request.z == "1"', 'REQUEST', 'JSON', 'JSON', {'x': '', 'y': '', 'z': ''}) is None
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda self, template, payload, *a, **k: {'success': True, 'output': json.dumps(payload)})
    assert template_check.trace('t', 'REQUEST', 'JSON', 'JSON', {'x': '', 'y': ''}) is None  # Everything came out as it went in.
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda *a, **k: {'success': False, 'output': '', 'error': 'no'})
    assert template_check.trace('t', 'REQUEST', 'JSON', 'JSON', {'x': ''}) is None


def test_a_real_template_from_uat():
    # A regex result and a value that depends on the status are not learned.
    assert live_templates.example('RESPONSE', UAT, 'XML', 'JSON')['fields'] == {'txn_status': 'root.TXNSTATUS', 'msgId': 'root.TXNSTATUS', 'msg': 'root.MESSAGE'}


@java
def test_freemarker_agrees_with_the_reader():
    assert template_check.check(UAT, live_templates.example('RESPONSE', UAT, 'XML', 'JSON')) == 'same'
    results = []
    for _, record, truth in ALL:
        sides, why = learning.read_record({**record, 'status': 'ENABLED'})
        results += [template_check.check(record[f"{side['direction'].lower()}Template"], side) for side in sides if side['fields']]
    assert len(results) > 350 and results.count('same') == len(results), {r: results.count(r) for r in set(results)}


def test_a_template_that_was_read_wrongly_is_noticed(monkeypatch):
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda self, template, payload, *a, **k: {'success': True, 'output': json.dumps({'phone': payload['msisdn'], 'ref': payload['id']})})
    side = {'direction': 'REQUEST', 'source_format': 'JSON', 'target_format': 'JSON', 'sources': ['msisdn', 'id'], 'fields': {'phone': 'msisdn', 'ref': 'id'}}
    assert template_check.check('t', side) == 'same'
    assert template_check.check('t', {**side, 'fields': {'phone': 'id'}}) == 'different'
    assert learning.doubtful({'checked': 6, 'different': 2}) and not learning.doubtful({'checked': 6, 'different': 1}) and not learning.doubtful({'checked': 2, 'different': 2})


# A template can give an object a short name first. The sample has to have the object, not a text in its place.
SHORT_NAMES = {
    'an object': (J + '<#assign txn = body.request.txn>{"txn":"${txn.ref}","b":"${body.request.txn.ts}"}', {'txn': {'ref': 'DEMO_ref', 'ts': 'DEMO_ts'}}),
    'the request': (J + '<#assign req = body.request><#assign who = req.payer>{"m":"${who.msisdn}","a":"${req.amount}"}', {'amount': 10, 'payer': {'msisdn': 'DEMO_msisdn'}}),
    'with a default, and a list': (J + '<#assign o = (body.request.order)!{}>{"l":[<#list o.items![] as i><#assign p = i.price>"${p.value}"<#sep>,</#list>]}', {'order': {'items': [{'price': {'value': 'DEMO_value'}}]}}),
    'two at once, one set again': (J + '<#assign a = body.request.a b = body.request.b>{"x":"${a.k}",<#assign a = b>"y":"${a.k}"}', {'a': {'k': 'DEMO_k'}, 'b': {'k': 'DEMO_k'}}),
    'a loop variable with the same name': (J + '<#assign i = body.request.top>{"t":"${i.x}","l":[<#list body.request.items as i>"${i.y}"</#list>]}', {'top': {'x': 'DEMO_x'}, 'items': [{'y': 'DEMO_y'}]}),
    'words that only look like it': (J + '<#assign trim = body.request.a>{"trim":"${body.request.b?trim}","c":"${body.request.trim!"trim"}","a":"${trim.z}"}', {'a': {'z': 'DEMO_z'}, 'b': 'DEMO_b', 'trim': 'DEMO_trim'}),
}


@pytest.mark.parametrize('name', SHORT_NAMES)
def test_samples_are_made_for_templates_with_short_names(name):
    template, body = SHORT_NAMES[name]
    assert generate_payload(template, 'JSON', 'REQUEST')['input_payload']['inputRequest'] == body


@java
def test_a_made_sample_renders():
    for template, _ in SHORT_NAMES.values():
        made = generate_payload(template, 'JSON', 'REQUEST')['input_payload']['inputRequest']
        assert FreeMarkerRuntimeClient().execute(template, made, 'REQUEST')['success'], template
    for _, record, truth in ALL:
        for side in truth:
            kinds = record[side + 'TransformationType'].split('TO')
            made = generate_payload(record[side + 'Template'], kinds[0], side.upper())['input_payload']
            body, more = (made['inputRequest'], {'additionalProperties': made['additionalProperties'], 'headers': made['inputHeaders']}) if side == 'request' else (made, {})
            answer = FreeMarkerRuntimeClient().execute(correct_bare_references(record[side + 'Template'])[0], body, side.upper(), source_format=kinds[0], target_format=kinds[1], **more)
            assert answer['success'], (record['flowName'], side, answer)


# ------------------------------------------------------------------ learning from every country

@pytest.fixture
def learn(org, monkeypatch, tmp_path):  # noqa: F811
    """The service with a database of its own, in which every thread has its own connection."""
    import app.database.session as session
    engine = create_engine(f"sqlite:///{tmp_path / 'learn.db'}")
    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine, autoflush=False)
    def database():
        with make() as db:
            yield db
    service.state.integration_api.dependency_overrides[session.get_db] = database
    monkeypatch.setattr(session, 'SessionLocal', make)
    monkeypatch.setattr(session, 'engine', engine)
    db = make()
    monkeypatch.setattr(learning, 'PAUSES', (0, 0, 0))
    learning._closing.clear()
    # Without a renderer: reading does not need one.
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda *a, **k: (_ for _ in ()).throw(ValueError('no renderer')))

    def run(**body):
        answer = org.client.post(LEARN, json=body)
        assert answer.status_code == 202, answer.text
        for _ in range(600):
            state = org.client.get(LEARN).json()['data']
            if not state['running'] and not learning._worker.locked():
                return state
            time.sleep(.05)
        raise AssertionError(state)
    run.org, run.db = org, db
    yield run
    db.close()
    engine.dispose()


def rows(db, kind):
    db.expire_all()
    return db.scalars(select(Item).where(Item.knowledge_type == kind).order_by(Item.key)).all()


def of(state, opco):
    return next(c for c in state['countries'] if c['opco'] == opco)


def test_every_country_is_read_and_learned_from(learn):
    state = learn()
    assert {c['opco'] for c in state['countries'] if c['state'] == 'done'} == set(countries.OPCOS) and not state['problem']
    # The simulator has one more template in each country, demo-cards.
    assert sum(c['read'] for c in state['countries']) == len(ALL) + len(org_templates.everyday()) + len(org_templates.flawed()) + len(org_templates.local()) + 14 == len(rows(learn.db, live_templates.TEMPLATE))
    skipped = [s for c in state['countries'] for s in c['skipped']]
    reasons = {s['reason'] for s in skipped}
    assert {'Disabled in Sculpt', 'No request or response template', 'Only fixed values', 'Passes its input on as it is', 'Writes plain text, not fields'} < reasons
    # What has nothing to learn is told apart from what could not be read, with up to three examples of each.
    assert all(s['unread'] == s['reason'].startswith('Could not be read') and s['example'] == s['examples'][0] and len(s['examples']) == min(s['count'], 3) for s in skipped) and any(s['unread'] for s in skipped)
    learned = state['learned']
    assert learned['templates'] == sum(c['learned'] for c in state['countries']) > 200 and learned['fields'] > 400
    # It is checked on partners it was not shown, and helps there.
    assert learned['check']['correct'] > learned['check']['correct_by_name_only'] and learned['check']['correct'] >= learned['check']['tested'] * .98


def test_only_names_are_kept(learn):
    learn()
    kept = json.dumps([[r.key, r.value, r.metadata_json] for kind in (live_templates.TEMPLATE, live_templates.PATTERN, live_templates.MODEL, learning.RUN) for r in rows(learn.db, kind)])
    keys = {record['headers']['x-api-key'] for _, record, _ in ALL}
    for value in [*keys, *org_templates.VALUES.values(), 'https://', '.example', '${', '<#', 'x-api-key', 'JsonUtils']:
        if value not in ('00', 'Success', 'amount'):
            assert f'"{value}"' not in kept and (len(value) < 6 or value not in kept), value


def test_the_second_run_reads_only_what_changed(learn):
    first = learn(opcos=['KE'])
    assert of(first, 'KE')['changed'] == of(first, 'KE')['read'] > 10 and of(first, 'UG')['state'] == 'never'
    built = rows(learn.db, live_templates.MODEL)[0].id
    again = of(learn(opcos=['KE']), 'KE')
    assert again['changed'] == 0 and again['learned'] == of(first, 'KE')['learned'] and again['skipped'] == of(first, 'KE')['skipped']
    assert rows(learn.db, live_templates.MODEL)[0].id == built  # Nothing changed, so nothing is rebuilt.
    here = learn.org.server.countries['KE'].templates
    gone, changed = list(here)[3], list(here)[4]
    here.pop(gone)
    here[changed]['requestTemplate'] = J + '{"brandNew":"${body.request.msisdn}"}'
    third = of(learn(opcos=['KE']), 'KE')
    assert (third['changed'], third['removed']) == (1, 1)
    assert {r.metadata_json['flow'] for r in rows(learn.db, live_templates.TEMPLATE)} == set(here)
    assert of(learn(opcos=['KE'], again=True), 'KE')['changed'] == len(here)


def test_one_country_that_fails_does_not_stop_the_others(learn):
    asked = []
    def trouble(code, path, query):
        asked.append(code)
        return {'UG': 401, 'TZ': 500, 'RW': 503 if asked.count('RW') == 1 else None}.get(code)
    learn.org.server.trouble = trouble
    state = learn()
    # A refused token stays refused; other failures can pass, as in RW.
    assert asked.count('UG') == 1 and asked.count('TZ') == 2 and of(state, 'RW')['state'] == 'done'
    assert of(state, 'UG')['state'] == of(state, 'TZ')['state'] == 'failed' and 'Uganda' in of(state, 'UG')['problem'] and '500' in of(state, 'TZ')['problem']
    assert sum(c['state'] == 'done' for c in state['countries']) == 12 and state['learned']['templates'] > 150
    learn.org.server.trouble = None
    assert of(learn(opcos=['UG']), 'UG')['state'] == 'done'
    # Once it was read, a failure takes nothing away.
    learn.org.server.trouble = lambda *a: 403
    after = learn(opcos=['UG'])
    assert 'still used' in of(after, 'UG')['problem'] and 'still used' not in of(state, 'UG')['problem'] and after['learned']['templates'] > state['learned']['templates']


# Both sides leave something to be found by running: a value with a condition, and one that is joined from two.
BOTH_OPEN = {'flowName': 'both-open-ke-ProcessTxn', 'tenantId': 'KE', 'status': 'ENABLED', 'url': 'https://api.both.example/pay', 'requestTransformationType': 'JSONTOJSON', 'responseTransformationType': 'JSONTOJSON',
             'requestInput': '{"inputRequest": {"txn": {"id": "T1", "amount": "5"}, "meta": {"channel": "USSD", "kind": "A"}}}', 'responsePayload': '{"status": "OK", "text": "fine", "ref": "9"}',
             'requestTemplate': J + '{"id": "${body.request.txn.id}", "channel": "<#if body.request.meta.kind == \"A\">${body.request.meta.channel}<#else>none</#if>", "both": "${body.request.txn.id}-${body.request.txn.amount}"}',
             'responseTemplate': J + '{"message": "${body.text}", "code": "<#if body.status == \"OK\">200<#else>400</#if>", "reference": "<#if body.status == \"OK\">${body.ref}<#else>-</#if>"}'}


def test_a_template_with_something_open_on_both_sides(learn):
    """In UAT this one stopped a whole country: TypeError at learning.py:121."""
    asked = []
    def run(side, *_):
        asked.append(side)
        return {'fields': {'channel': 'meta.channel'} if side == 'REQUEST' else {'reference': 'ref'}, 'sources': [], 'how': {'traced': 1}, 'shape': []}
    sides, why = learning.read_record(BOTH_OPEN, run, run)
    assert asked == ['REQUEST', 'RESPONSE'] and not why and sides[0]['fields']['channel'] == 'meta.channel' and sides[1]['fields']['reference'] == 'ref'
    learn(opcos=['KE'])
    learn.org.server.countries['KE'].templates[BOTH_OPEN['flowName']] = BOTH_OPEN
    state = of(learn(opcos=['KE']), 'KE')
    assert state['state'] == 'done' and state['changed'] == 1 and state['read'] == len(learn.org.server.countries['KE'].templates)


def test_one_template_that_nobody_expected_does_not_stop_a_country(learn, monkeypatch):
    monkeypatch.setattr(live_templates, 'by_following', lambda *a: None)  # This is about asking the renderer.
    learn(opcos=['KE'])
    here = learn.org.server.countries['KE'].templates
    here['odd-ke-Pay'] = {**BOTH_OPEN, 'flowName': 'odd-ke-Pay', 'url': 'https://[to be filled in]/pay'}
    odd, reading = 'odd-ke-Pay', live_templates.example
    def example(direction, template, *given):
        return {}['no such key'] if template in (BOTH_OPEN['requestTemplate'], BOTH_OPEN['responseTemplate']) else reading(direction, template, *given)
    monkeypatch.setattr(live_templates, 'example', example)
    monkeypatch.setattr(live_templates, 'by_running', lambda *a: None)
    told = []
    monkeypatch.setattr(learning.activity, 'step', lambda name, text, *a, **k: told.append(text))
    state = of(learn(opcos=['KE']), 'KE')
    assert state['state'] == 'done' and state['read'] == len(here) and state['learned'] > 10
    reason, = [r for r in state['skipped'] if 'error in Biller AI' in r['reason']]
    where = 'KeyError at test_template_learning.py:'
    assert where in reason['reason'] and reason['examples'] == [odd] and reason['unread']
    # The log names it as well, once.
    line, = [t for t in told if 'error in Biller AI' in t]
    assert where in line and 'with 1 of the templates, such as odd-ke-Pay. The others were read.' in line
    # Its address is no address, so nobody knows the partner. Once the template can be read, it is read.
    kept = next(r for r in rows(learn.db, live_templates.TEMPLATE) if r.metadata_json['flow'] == odd)
    assert kept.metadata_json['partner'] == '' and kept.value == {'sides': []}
    monkeypatch.setattr(live_templates, 'example', reading)
    again = of(learn(opcos=['KE']), 'KE')
    assert again['changed'] == 1 and not [r for r in again['skipped'] if 'error in Biller AI' in r['reason']]


def test_a_listing_that_is_suddenly_empty_or_gone_takes_nothing_away(learn):
    before = learn(opcos=['KE'])['learned']['templates']
    here = learn.org.server.countries['KE'].templates
    kept = dict(here)
    here.clear()
    state = learn(opcos=['KE'])
    assert of(state, 'KE')['state'] == 'failed' and f'there were {len(kept)} before. What was read before is still used.' in of(state, 'KE')['problem'] and state['learned']['templates'] == before
    here.update(kept)
    learn.org.server.trouble = lambda *a: 404
    state = learn(opcos=['KE', 'UG'])
    assert [of(state, c)['state'] for c in ('KE', 'UG')] == ['failed'] * 2 and 'found nothing' in of(state, 'UG')['problem'] and len(rows(learn.db, live_templates.TEMPLATE)) == len(kept)


def test_a_country_without_templates(learn):
    learn.org.server.countries['NE'] = type('Empty', (), {'templates': {}})()
    assert of(learn(opcos=['NE']), 'NE')['state'] == 'done' and of(learn(opcos=['NE']), 'NE')['read'] == 0


def test_a_page_that_fails_on_the_way_is_asked_for_again(learn):
    asked = []
    def trouble(code, path, query):
        asked.append(int(query['page']))
        return 503 if asked.count(1) in (1, 2) and int(query['page']) == 1 else None
    learn.org.server.trouble, learn.org.server.largest_page = trouble, 7
    found = of(learn(opcos=['KE']), 'KE')
    # The API's own page size is smaller than what was asked for. Nothing is missed or read twice.
    assert found['state'] == 'done' and found['read'] == len(learn.org.server.countries['KE'].templates) > 7 and asked.count(1) == 3


def test_slow_pages_are_asked_for_in_smaller_pieces(monkeypatch):
    from fastapi import HTTPException
    asked = []
    def call(operation, opco, *, params, **_):
        page, size = params['page'], params['size']
        asked.append((page, size))
        if size > 12 and page * size >= 48:
            raise HTTPException(504, 'slow')
        found = [{'flowName': f'f{i}', 'tenantId': 'KE'} for i in range(100)][page * size:(page + 1) * size]
        return {'content': found, 'totalElements': 100, 'size': size, 'last': (page + 1) * size >= 100}
    monkeypatch.setattr(learning, 'call', call)
    names = [row['flowName'] for page, _ in learning.pages('KE') for row in page]
    assert names == [f'f{i}' for i in range(100)] and asked[:4] == [(0, 48), (1, 48), (2, 24), (4, 12)]
    monkeypatch.setattr(learning, 'PAUSES', (0, 0, 0))
    monkeypatch.setattr(learning, 'call', lambda *a, **k: (_ for _ in ()).throw(HTTPException(504, 'always slow')))
    with pytest.raises(HTTPException, match='always slow'):
        list(learning.pages('KE'))
    monkeypatch.setattr(learning, 'call', lambda *a, **k: {'content': [{'flowName': 'same'}] * 48, 'totalElements': 100, 'size': 48, 'last': False})
    with pytest.raises(HTTPException, match='same page twice'):
        list(learning.pages('KE'))


def test_stopping_keeps_what_was_read(learn, monkeypatch):
    learn.org.server.largest_page = 3
    reached = threading.Event()
    def trouble(code, path, query):
        if int(query['page']) >= 1:
            reached.set()
            time.sleep(.3)
    learn.org.server.trouble = trouble
    learn.org.client.post(LEARN, json={'opcos': ['KE', 'UG']})
    assert reached.wait(10)
    state = learn.org.client.post(LEARN + '/stop').json()['data']
    assert of(state, 'KE')['state'] in ('stopping', 'stopped') and of(state, 'UG')['state'] in ('waiting', 'stopped', 'stopping')
    for _ in range(200):
        state = learn.org.client.get(LEARN).json()['data']
        if not state['running'] and not learning._worker.locked():
            break
        time.sleep(.05)
    assert of(state, 'KE')['state'] == 'stopped' and 0 < of(state, 'KE')['read'] < len(learn.org.server.countries['KE'].templates)
    learn.org.server.trouble = None
    assert of(learn(opcos=['KE']), 'KE')['state'] == 'done'


def test_a_job_left_behind_is_taken_over_but_one_at_work_is_not(learn):
    learning._queue(learn.db, ['KE', 'UG'], False, 'x')
    jobs = learning._jobs(learn.db)
    assert learning._take(learn.db, jobs['KE'], 'one') and not learning._take(learn.db, learning._jobs(learn.db)['KE'], 'two')
    learn.db.execute(update(Item).where(Item.key == 'UG', Item.knowledge_type == learning.RUN).values(source='running gone', updated_at=learning._now() - timedelta(minutes=6)))
    learn.db.commit()
    learning.work()
    jobs = learning._jobs(learn.db)
    assert jobs['UG'].source == 'done' and jobs['KE'].source == 'running one'
    # The first one lost its job in the meantime, so what it writes no longer counts.
    learn.db.execute(update(Item).where(Item.key == 'KE', Item.knowledge_type == learning.RUN).values(source='running two'))
    learn.db.commit()
    with pytest.raises(learning.Stopped):
        learning._put(learn.db, jobs['KE'], 'one', value={})


def test_an_instance_that_shuts_down_hands_its_job_back(learn):
    learning._queue(learn.db, ['KE'], False, 'x')
    row = learning._jobs(learn.db)['KE']
    assert learning._take(learn.db, row, 'me')
    learning._closing.set()
    try:
        learning._country(learn.db, row, 'me')
    finally:
        learning._closing.clear()
    assert learning._jobs(learn.db)['KE'].source == learning.WAITING


def test_only_an_instance_that_reads_as_well_takes_a_job(learn):
    learning._queue(learn.db, ['KE', 'UG'], False, 'x')
    of = lambda key: learning._jobs(learn.db)[key]
    waiting = lambda: sorted(row.key for row in learn.db.scalars(select(Item).where(learning._open())))
    assert waiting() == ['KE', 'UG'] and of('KE').source == f'waiting {learning.VERSION}' and learning.busy(learn.db)
    # A job of a later version is not for this one, but it can be stopped. One of an earlier version is.
    for key, source in (('KE', f'waiting {learning.VERSION + 1}'), ('UG', 'waiting')):
        learn.db.execute(update(Item).where(Item.id == of(key).id).values(source=source))
    learn.db.commit()
    assert waiting() == ['UG'] and learning._take(learn.db, of('UG'), 'me') and of('UG').metadata_json['version'] == learning.VERSION
    learning.stop(learn.db)
    assert of('KE').source == 'stopped' and of('UG').source == 'stopping'


def test_automatic_runs(learn, monkeypatch):
    assert learning.due(learn.db) == []  # Off unless it is set.
    monkeypatch.setenv('TEMPLATE_LEARNING_EVERY_HOURS', '24')
    assert learning.due(learn.db) == list(countries.OPCOS)
    monkeypatch.setattr(learning, 'begin', learning.work)
    learning.look()
    assert learning.due(learn.db) == [] and learning.status(learn.db)['learned']['templates'] > 200
    learn.db.execute(update(Item).where(Item.key == 'KE', Item.knowledge_type == learning.RUN).values(updated_at=learning._now() - timedelta(hours=25)))
    learn.db.commit()
    assert learning.due(learn.db) == ['KE']
    # A version that reads better does not wait for the next day. An older instance, during a deploy, leaves it alone.
    learning.look()
    monkeypatch.setattr(learning, 'VERSION', learning.VERSION - 1)
    assert learning.due(learn.db) == []
    monkeypatch.setattr(learning, 'VERSION', learning.VERSION + 2)
    assert learning.due(learn.db) == list(countries.OPCOS)
    monkeypatch.setenv('TEMPLATE_LEARNING_EVERY_HOURS', '0')
    assert learning.due(learn.db) == []
    monkeypatch.setenv('TEMPLATE_LEARNING_EVERY_HOURS', 'daily')
    with pytest.raises(ValueError, match='TEMPLATE_LEARNING_EVERY_HOURS'):
        config.validate()


def test_a_country_that_was_read_wrongly_is_not_used(learn, monkeypatch):
    # Every field comes out with another field's value.
    def swapped(self, template, payload, direction='REQUEST', *a, **k):
        if not isinstance(payload, dict):
            raise ValueError('xml')
        flat = [str(v) for v in re.findall(r'\d{8}', json.dumps(payload))]
        sides, why = learning.read_record({'requestTemplate': template, 'requestTransformationType': 'JSONTOJSON'} if direction == 'REQUEST' else {'responseTemplate': template, 'responseTransformationType': 'JSONTOJSON'})
        if why:
            return {'success': False, 'output': '', 'error': why}
        side = sides[0]
        out = {}
        for i, target in enumerate(side['fields']):
            org_templates.put(out, target, flat[-1 - i % len(flat)])
        return {'success': True, 'output': json.dumps(out)}
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', swapped)
    state = learn(opcos=['KE'])
    assert of(state, 'KE')['checked'] >= 3 and of(state, 'KE')['different'] >= 3 and 'is not used' in of(state, 'KE')['problem']
    assert state['learned']['templates'] == 0


def test_templates_that_cannot_be_read_are_followed_without_any_call(learn, monkeypatch):
    asked = []
    monkeypatch.setattr(live_templates, 'by_running', lambda direction, template, *a: asked.append(template))
    state = learn(opcos=['KE'])
    assert not any(name in str(of(state, 'KE')['skipped']) for name in ('misc-object-first-ke', 'misc-built-as-text-ke'))
    kept = {r.key: r.value['sides'][0] for r in rows(learn.db, live_templates.TEMPLATE) if 'misc-' in r.key and r.value['sides']}
    assert kept['KE/KE/misc-object-first-ke']['fields'] == {'contact': 'payer.account.details.msisdn', 'sum': 'payer.txnAmount.total'}
    assert 'payer.account.details.msisdn' in kept['KE/KE/misc-built-as-text-ke']['fields'].values()
    assert not any('contact' in template for template in asked)


def test_templates_that_cannot_be_read_are_run(learn, monkeypatch):
    monkeypatch.setattr(live_templates, 'by_following', lambda *a: None)  # This is about asking the renderer.
    def execute(self, template, payload, *a, **k):
        if 'contact' not in template:
            return {'success': False, 'output': '', 'error': 'not this one'}
        return {'success': True, 'output': json.dumps({'contact': payload['payer']['account']['details']['msisdn'], 'sum': payload['payer']['txnAmount']['total']})}
    assert 'misc-object-first-ke' in str(of(learn(opcos=['KE']), 'KE')['skipped'])
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', execute)
    # It was read before and did not change, so it is not looked at again...
    assert 'misc-object-first-ke' in str(of(learn(opcos=['KE']), 'KE')['skipped'])
    # ...until someone asks for that, or reading improves.
    state = learn(opcos=['KE'], again=True)
    assert 'misc-object-first-ke' not in str(of(state, 'KE')['skipped']) and 'misc-built-as-text-ke' in str(of(state, 'KE')['skipped'])
    kept = next(r for r in rows(learn.db, live_templates.TEMPLATE) if r.key == 'KE/KE/misc-object-first-ke').value['sides'][0]
    assert kept['fields'] == {'contact': 'payer.account.details.msisdn', 'sum': 'payer.txnAmount.total'} and kept['how'] == {'traced': 2}


def test_a_renderer_that_is_down_is_not_asked_for_every_template(learn, monkeypatch):
    monkeypatch.setattr(live_templates, 'by_following', lambda *a: None)  # This is about asking the renderer.
    asked = []
    def down(*a, **k):
        asked.append(1)
        raise httpx.ConnectError('down')
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', down)
    state = learn(opcos=['KE'])
    assert of(state, 'KE')['state'] == 'done' and len(asked) == learning.FAILURES and of(state, 'KE')['learned'] > 15
    # What it could not run now is tried again next time, also when it did not change.
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda self, template, payload, *a, **k: {'success': True, 'output': json.dumps({'contact': payload['payer']['account']['details']['msisdn']})} if 'contact' in template else {'success': False, 'output': '', 'error': 'x'})
    again = of(learn(opcos=['KE']), 'KE')
    assert 0 < again['changed'] < 10 and again['learned'] == of(state, 'KE')['learned'] + 1


@pytest.mark.parametrize('status, asks', [(500, 'every one'), (400, 'every one'), (503, 'five'), (401, 'five')])
def test_an_error_about_a_template_is_not_taken_for_a_renderer_that_is_down(learn, monkeypatch, status, asks):
    monkeypatch.setattr(live_templates, 'by_following', lambda *a: None)  # This is about asking the renderer.
    asked = []
    def execute(self, template, *a, **k):
        asked.append(template)
        request = httpx.Request('POST', 'https://sculpt.example')
        raise httpx.HTTPStatusError('no', request=request, response=httpx.Response(status, request=request))
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', execute)
    first = of(learn(opcos=['KE']), 'KE')
    assert first['state'] == 'done' and (len(asked) == learning.FAILURES if asks == 'five' else all(any(word in t for t in asked) for word in ('contact', 'trace', 'pick(')))
    # An answer about the template is an answer: it is not asked again until the template changes.
    assert (of(learn(opcos=['KE']), 'KE')['changed'] > 0) == (asks == 'five')


def test_a_page_that_takes_long_gives_signs_of_life(learn, monkeypatch):
    monkeypatch.setattr(learning, 'SIGN', 0)
    seen = []
    learning.learn_country('KE', learn.db, True, lambda counts: seen.append(counts['read']))
    # One for each template, not only one for the page: another instance would take the job over after five minutes.
    assert len(seen) > 20 and seen == sorted(seen)


# ------------------------------------------------------------------ using it

def generate(learn, **body):
    answer = learn.org.client.post(TRANSFORM + 'generate', json={'use_learned': True, **body})
    assert answer.status_code == 200, answer.text
    data = answer.json()['data']
    return data, {r['target_field']: r['source_field'] for r in data['mappings']}, {r['target_field']: r['reason'] for r in data['mappings']}


OURS = {'payer': {'account': {'details': {'msisdn': '1'}}, 'txnAmount': {'total': '1', 'currency': 'K'}}, 'payee': {'code': 'x'}, 'txn': {'ref': 'r', 'ts': 't', 'note': 'n', 'externalId': 'e'},
        'orderDetails': {'accountNumber': '5'}, 'meta': {'channel': 'c'}}


def test_a_new_partner_benefits_from_what_was_learned(learn):
    partner = {'txnInfo': {'trxId': '', 'ccy': '', 'acctNo': '', 'mobile': '', 'trxTime': ''}}
    before, fields, _ = generate(learn, direction='REQUEST', source=OURS, target=partner)
    assert before['live_mapping_count'] == before['model_mapping_count'] == 0
    learn()
    after, fields, reasons = generate(learn, direction='REQUEST', source=OURS, target=partner)
    assert fields == {'txnInfo.trxId': 'txn.ref', 'txnInfo.ccy': 'payer.txnAmount.currency', 'txnInfo.acctNo': 'orderDetails.accountNumber', 'txnInfo.mobile': 'payer.account.details.msisdn', 'txnInfo.trxTime': 'txn.ts'}
    assert after['model_mapping_count'] > 0 and any('live templates' in r for r in reasons.values())
    unused, fields, _ = generate(learn, direction='REQUEST', source=OURS, target=partner, use_learned=False)
    assert unused['model_mapping_count'] == unused['live_mapping_count'] == 0


def test_the_same_output_uses_the_live_mapping_and_approvals_come_first(learn, monkeypatch):
    learn.org.server.countries.clear()
    learn(opcos=['KE'])
    strange = {'flowName': 'odd-ke-ProcessTxn', 'tenantId': 'KE', 'status': 'ENABLED', 'url': 'https://api.odd.example/x', 'requestTransformationType': 'JSONTOJSON',
               'requestTemplate': J + '{"zz1":"${body.request.txn.note}","zz2":"${body.request.payee.code}","fixed":"SECRET-1"}', 'requestInput': json.dumps({'inputRequest': OURS, 'inputHeaders': {}, 'additionalProperties': {}})}
    learn.org.server.countries['KE'].templates[strange['flowName']] = strange
    learn(opcos=['KE'])
    target = {'zz1': '', 'zz2': '', 'fixed': ''}
    data, fields, reasons = generate(learn, direction='REQUEST', source=OURS, target=target)
    assert (fields['zz1'], fields['zz2'], fields['fixed']) == ('txn.note', 'payee.code', '')
    assert reasons['zz1'] == 'Used in a live template' and data['live_template'] == {'flow': 'odd-ke-ProcessTxn', 'country': 'KE', 'uses': 1} and data['learned_match'] == 'none'
    assert 'odd-ke-ProcessTxn' in data['learning_status'] and data['unmapped_fields'] == ['fixed'] and 'SECRET-1' not in json.dumps(data)
    # A payload without one of its fields is something else.
    without = {k: v for k, v in OURS.items() if k != 'payee'}
    assert generate(learn, direction='REQUEST', source=without, target=target)[0]['live_template'] is None
    # What a person approves is used instead, from then on.
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda self, *a, **k: {'success': True, 'output': '{}'})
    context = {'direction': 'REQUEST', 'source': OURS, 'target': target, 'mappings': {'zz1': 'txn.externalId', 'zz2': 'payee.code', 'fixed': '=A'}}
    saved = learn.org.client.post(TRANSFORM + 'feedback', json={'context': context, 'template': 't', 'expected_output': '{}', 'approved': True, 'sanitized': True})
    assert saved.json()['data']['learning']['saved'], saved.text
    data, fields, _ = generate(learn, direction='REQUEST', source=OURS, target=target)
    assert fields == {'zz1': 'txn.externalId', 'zz2': 'payee.code', 'fixed': '=A'} and data['learned_match'] == 'exact' and data['live_template'] is None


def test_an_approval_corrects_what_live_templates_say(learn, monkeypatch):
    learn()
    target = {'wrap': {'narration': ''}, 'x': '', 'y': ''}
    assert generate(learn, direction='REQUEST', source=OURS, target=target)[1]['wrap.narration'] == 'txn.note'
    monkeypatch.setattr(FreeMarkerRuntimeClient, 'execute', lambda self, *a, **k: {'success': True, 'output': '{}'})
    for name in ('narration', 'narrationText'):
        context = {'direction': 'REQUEST', 'source': OURS, 'target': {name: '', 'other': 'x'}, 'mappings': {name: 'txn.externalId'}}
        assert learn.org.client.post(TRANSFORM + 'feedback', json={'context': context, 'template': 't', 'expected_output': '{}', 'approved': True, 'sanitized': True}).json()['data']['learning']['saved']
    assert generate(learn, direction='REQUEST', source=OURS, target=target)[1]['wrap.narration'] == 'txn.externalId'


def test_status_and_presets_show_what_was_learned(learn):
    assert learn.org.client.get(TRANSFORM + 'model').json()['data']['field_model']['live'] is None
    learn()
    shown = learn.org.client.get(TRANSFORM + 'model').json()['data']['field_model']
    assert shown['live']['templates'] > 200 and shown['live']['updated_at'].endswith('Z') and shown['approved_payloads'] == 0
    presets = learn.org.client.get(TRANSFORM + 'contracts/presets?kind=payment').json()['data']['presets']
    assert any(p.get('live') and p['fields'].keys() == {'accountNumber'} and p['uses'] > 20 for p in presets)


def test_requests_are_checked(learn, monkeypatch):
    client = learn.org.client
    assert client.post(LEARN, json={'opcos': ['XX']}).status_code == 422
    assert client.post(LEARN, json={}, headers={'x-auuid': ''}).status_code == 401
    monkeypatch.delenv('ESB_PATH_TEMPLATE_LIST')
    answer = client.post(LEARN, json={})
    assert answer.status_code == 503 and 'ESB_PATH_TEMPLATE_LIST' in answer.text


def test_script(learn, monkeypatch, capsys):
    from scripts import learn_from_templates as script
    monkeypatch.setattr(sys, 'argv', ['x', '--countries', 'ke,ug'])
    assert script.main() == 0
    said = capsys.readouterr().out
    assert said.count('Kenya') == said.count('Uganda') == 1 and 'field matches from' in said and 'Tanzania' not in said
    learn.org.server.trouble = lambda *a: 403
    monkeypatch.setattr(sys, 'argv', ['x', '--countries', 'TZ'])
    assert script.main() == 1 and 'Tanzania           failed: The Tanzania API refused' in capsys.readouterr().out
    monkeypatch.setattr(sys, 'argv', ['x', '--status'])
    assert script.main() == 0 and 'Kenya' in capsys.readouterr().out
    monkeypatch.setattr(script, 'follow', lambda *a: (_ for _ in ()).throw(KeyboardInterrupt))
    monkeypatch.setattr(sys, 'argv', ['x', '--countries', 'KE'])
    assert script.main() == 130 and not learning.status(learn.db)['running']
    monkeypatch.delenv('ESB_PATH_TEMPLATE_LIST')
    assert script.main() == 2 and 'ESB_PATH_TEMPLATE_LIST' in capsys.readouterr().err
    monkeypatch.setattr(sys, 'argv', ['x', '--countries', 'Kenia'])
    with pytest.raises(SystemExit):
        script.main()


def test_reading_many_templates_does_not_fill_the_log(learn, monkeypatch):
    import io
    import logging
    from app.core.observability import JsonFormatter, logger
    monkeypatch.setenv('LOG_PAYLOADS', 'full')
    written = io.StringIO()
    handler = logging.StreamHandler(written)
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    try:
        learn(opcos=['KE'])
    finally:
        logger.removeHandler(handler)
    log = written.getvalue()
    assert 'Reading the live templates of Kenya' in log and 'requestTemplate' not in log and 'JsonUtils' not in log and 'demo-key' not in log


# ------------------------------------------------------------------ in between, by itself

MINE = {'flowName': 'kilima-power-ke-ProcessTxn', 'tenantId': 'KE', 'url': 'https://api.kilima.example/pay', 'status': 'ENABLED', 'requestTransformationType': 'JSONTOJSON', 'requestInput': '',
        'requestTemplate': J + '{"compteurNo":"${body.request.orderDetails.accountNumber}","sommeTTC":"${body.request.payer.txnAmount.total}"}'}


def test_what_a_person_opens_is_learned_from_once(learn):
    assert learning.learn_seen(learn.db, 'KE', MINE)
    row = rows(learn.db, live_templates.TEMPLATE)[0]
    assert row.key == 'KE/KE/kilima-power-ke-ProcessTxn' and row.value['sides'][0]['fields'] == {'compteurNo': 'orderDetails.accountNumber', 'sommeTTC': 'payer.txnAmount.total'} and row.metadata_json['fingerprint'] == ''
    # The same again is nothing new, and a summary says nothing.
    assert not learning.learn_seen(learn.db, 'KE', MINE) and not learning.learn_seen(learn.db, 'KE', {'flowName': 'x', 'tenantId': 'KE'}) and len(rows(learn.db, live_templates.TEMPLATE)) == 1
    assert learning.learn_seen(learn.db, 'KE', {**MINE, 'requestTemplate': MINE['requestTemplate'].replace('compteurNo', 'numeroCompteur')})
    assert 'numeroCompteur' in rows(learn.db, live_templates.TEMPLATE)[0].value['sides'][0]['fields']


def test_a_template_that_the_last_reading_knows_is_not_looked_at_again(learn):
    learn(opcos=['KE'])
    row = next(r for r in rows(learn.db, live_templates.TEMPLATE) if not r.metadata_json['why'])
    record = organisation.fetch('template', 'KE', {'id': row.metadata_json['flow'], 'tenantId': row.metadata_json['tenant']})
    before = row.updated_at
    assert not learning.learn_seen(learn.db, 'KE', record) and rows(learn.db, live_templates.TEMPLATE)[0].updated_at <= before


def test_opening_and_finding_teach_in_the_background_while_the_service_runs(learn, monkeypatch):
    flow = next(record['flowName'] for country, record, _ in org_templates.templates() if country == 'KE' and record.get('requestTemplate'))
    organisation.fetch('template', 'KE', {'id': flow})
    assert learning._heard.empty()  # Nothing listens in a script or a test.
    learning._listening.set()
    try:
        organisation.fetch('template', 'KE', {'id': flow})
        organisation.search_templates('UG', 'process', 0, 3)
        assert learning._heard.qsize() == 4
        thread = threading.Thread(target=learning._listen, daemon=True)
        thread.start()
        for _ in range(100):
            if len(rows(learn.db, live_templates.TEMPLATE)) == 4 and learning._heard.empty():
                break
            time.sleep(.05)
        found = rows(learn.db, live_templates.TEMPLATE)
        assert len(found) == 4 and found[0].metadata_json['flow'] == flow
    finally:
        learning._listening.clear()
    # A burst is no reason to wait or to fail.
    learning._listening.set()
    try:
        learning.noticed('KE', [MINE] * 1000)
        assert learning._heard.full()
    finally:
        learning._listening.clear()
        while not learning._heard.empty():
            learning._heard.get_nowait()


def test_a_template_that_is_saved_and_heard_of_at_the_same_moment_is_one(learn, monkeypatch):
    from app.database.session import SessionLocal
    from app.services import live_index
    together = threading.Barrier(6)
    def save():
        with SessionLocal() as db:
            together.wait()
            learning.learn_saved(db, 'KE', MINE)
    threads = [threading.Thread(target=save) for _ in range(6)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert len(rows(learn.db, live_templates.TEMPLATE)) == 1 == len(live_index.entries(learn.db))
    # Another instance reads the country while someone saves a template here. It is shown once, and kept once when the reading ends.
    record = next(record for country, record, _ in org_templates.templates() if country == 'KE' and record.get('requestTemplate'))
    learn(opcos=['KE'])
    everything = len(rows(learn.db, live_templates.TEMPLATE))
    reading = learning.fingerprint
    def slowly(row):
        if row['flowName'] == record['flowName']:
            monkeypatch.setattr(learning, 'fingerprint', reading)
            with SessionLocal() as db:
                db.add(Item(**live_templates.EVERYONE, knowledge_type=live_templates.TEMPLATE, key=f"KE/KE/{record['flowName']}", source='sculpt', value={'sides': []}, metadata_json={'country': 'KE', 'tenant': 'KE', 'flow': record['flowName'], 'why': '', 'found': []}))
                db.commit()
                assert len(rows(db, live_templates.TEMPLATE)) == everything + 1 and len(live_index.entries(db)) == everything
        return reading(row)
    monkeypatch.setattr(learning, 'fingerprint', slowly)
    learn(opcos=['KE'], again=True)
    assert len(rows(learn.db, live_templates.TEMPLATE)) == everything == len(live_index.entries(learn.db))


def cut(times=1, on='DELETE FROM knowledge_items'):
    """A connection that went away while nobody used it: the first statements after that fail."""
    from sqlalchemy import event
    from sqlalchemy.exc import OperationalError
    left = [times]

    class Gone(Exception):
        sqlstate = None

    def fail(connection, cursor, statement, *_):
        if left[0] and statement.startswith(on):
            left[0] -= 1
            raise OperationalError(statement, {}, Gone('consuming input failed: server closed the connection unexpectedly\n\tThis probably means more.'))
    return fail, event


def test_what_was_learned_is_saved_although_the_connection_was_cut_meanwhile(learn, monkeypatch):
    import app.database.session as session
    learn()
    before = learn.db.scalar(select(Item.updated_at).where(Item.knowledge_type == live_templates.MODEL))
    monkeypatch.setattr(live_templates, 'PAUSE', 0)
    waited, train = [], field_model.train
    # Nothing holds a connection while the model is worked out: with thousands of templates that takes longer than a proxy waits.
    monkeypatch.setattr(field_model, 'train', lambda rows: (waited.append(db.in_transaction()), train(rows))[1])
    fail, event = cut(times=2)
    event.listen(session.engine, 'before_cursor_execute', fail)
    try:
        with session.SessionLocal() as db:
            assert live_templates.rebuild(db)['templates'] > 50
    finally:
        event.remove(session.engine, 'before_cursor_execute', fail)
    learn.db.expire_all()
    models = learn.db.scalars(select(Item.updated_at).where(Item.knowledge_type == live_templates.MODEL)).all()
    assert waited and not any(waited) and len(models) == 1 and models[0] > before and rows(learn.db, live_templates.PATTERN)


def test_a_database_that_stays_away_is_said_with_its_reason_and_tried_again_after_a_restart(learn, monkeypatch):
    import app.database.session as session
    from app.core import observability
    learn()
    monkeypatch.setattr(live_templates, 'PAUSE', 0)
    told = []
    monkeypatch.setattr(observability.logger, 'log', lambda level, name, extra=None: told.append((name, extra['safe_fields'])))
    fail, event = cut(times=99)
    learning._want_library(learn.db)
    event.listen(session.engine, 'before_cursor_execute', fail)
    try:
        learning.work()
    finally:
        event.remove(session.engine, 'before_cursor_execute', fail)
    reasons = [fields['reason'] for name, fields in told if name in ('operation.failed', 'exception.handled') and fields.get('operation', '').endswith(('rebuild', 'library'))]
    assert reasons == ['consuming input failed: server closed the connection unexpectedly'] * 2
    assert sum(name == 'learning.save_again' for name, _ in told) == live_templates.TRIES - 1
    state = learn.org.client.get(LEARN).json()['data']
    assert 'could not be built' in state['problem'] and state['learned']['templates'] > 50, 'The previous one stays in use.'
    # Another version, or only a restart, is a good moment to try again.
    learning.renew()
    for _ in range(200):
        state = learn.org.client.get(LEARN).json()['data']
        if not state['running'] and not learning._worker.locked():
            break
        time.sleep(.02)
    assert not state['problem'] and not state['running']


def test_no_transaction_is_open_while_the_templates_of_a_country_are_run(learn, monkeypatch):
    import app.database.session as session
    made, open_now = session.SessionLocal, []
    sessions = []
    monkeypatch.setattr(session, 'SessionLocal', lambda: sessions.append(made()) or sessions[-1])
    monkeypatch.setattr(template_check, 'check', lambda *a, **k: open_now.append([db.in_transaction() for db in sessions]))
    learn(opcos=['KE'])
    assert open_now and not any(any(states) for states in open_now)


@pytest.mark.parametrize('state, said, wanted', [
    ('57014', 'canceling statement due to statement timeout', ' (57014, canceling statement due to statement timeout)'),
    ('25P03', 'terminating connection due to idle-in-transaction timeout', ' (25P03, terminating connection due to idle-in-transaction timeout)'),
    (None, 'connection failed: connection to server at "10.1.2.3", port 5432 failed: timeout\nand more', ' (connection failed: connection to server at …, port 5432 failed: timeout)'),
    ('23505', 'duplicate key value violates unique constraint: Key (username)=(jane) already exists', ' (23505)'), ('22001', 'value too long: 0788123456', ' (22001)')])
def test_the_log_says_why_a_database_refused_and_nothing_about_the_data(state, said, wanted):
    from sqlalchemy.exc import DBAPIError
    from app.core.observability import place, reason

    class Refused(Exception):
        sqlstate = state
    assert reason(DBAPIError('INSERT', {}, Refused(said))) == wanted and reason(ValueError('0788123456')) == ''
    assert place(DBAPIError('INSERT', {}, Refused(said))) == 'DBAPIError' + wanted


def test_the_model_follows_once_things_have_settled(learn, monkeypatch):
    monkeypatch.setattr(learning, 'begin', learning.work)
    old = lambda kind, **ago: (learn.db.execute(update(Item).where(Item.knowledge_type == kind).values(updated_at=learning._now() - timedelta(**ago))), learn.db.commit())
    learning.look()
    assert live_templates.summary(learn.db) is None and not learning._behind(learn.db)  # There is nothing yet.
    learning.learn_seen(learn.db, 'KE', MINE)
    learning.look()
    assert live_templates.summary(learn.db) is None  # Someone may be at it still.
    old(live_templates.TEMPLATE, minutes=4)
    learning.look()
    assert live_templates.summary(learn.db)['templates'] == 1 and not learning._behind(learn.db)
    built = rows(learn.db, live_templates.MODEL)[0].id
    learning.look()
    assert rows(learn.db, live_templates.MODEL)[0].id == built  # Not without a reason.
    # When people never stop, it is built after half an hour all the same.
    learning.learn_saved(learn.db, 'KE', {**MINE, 'flowName': 'baobab-water-ke-ProcessTxn'})
    assert not learning._behind(learn.db)
    old(live_templates.MODEL, minutes=31)
    assert learning._behind(learn.db)
    learning.look()
    assert live_templates.summary(learn.db)['templates'] == 2
    # One that failed is not tried every minute.
    learning.learn_saved(learn.db, 'KE', {**MINE, 'flowName': 'acacia-tv-ke-ProcessTxn'})
    old(live_templates.TEMPLATE, minutes=4)
    old(live_templates.MODEL, minutes=9)
    learn.db.execute(update(Item).where(Item.knowledge_type == learning.RUN, Item.key == learning.LIBRARY).values(source='failed', updated_at=learning._now()))
    learn.db.commit()
    assert not learning._behind(learn.db)


def test_a_model_that_would_mislead_is_not_used(learn, monkeypatch):
    learn()
    assert live_templates.base_model(learn.db).weights and live_templates.summary(learn.db)['held_back'] is False
    monkeypatch.setattr(field_model, 'check', lambda model, rows: {'tested': 100, 'correct': 60, 'correct_by_name_only': 70})
    live_templates.rebuild(learn.db)
    assert live_templates.base_model(learn.db) is None and live_templates.summary(learn.db)['held_back'] is True
    assert learn.org.client.get(LEARN).json()['data']['learned']['held_back'] is True


def test_names_that_many_templates_share_are_learned_from_once(monkeypatch):
    """With thousands of templates it took a minute while every pair of names was learned from as often as it was seen."""
    rows_ = [(list(side['fields'].items()), side['sources']) for _, record, _ in org_templates.templates()[:60] for side in learning.read_record(record)[0] if side['fields']]
    asked, features = [], field_model.features
    monkeypatch.setattr(field_model, 'features', lambda *names: (asked.append(names), features(*names))[1])
    one = field_model.train(rows_, most_wrong=99)
    first = len(asked)
    many = field_model.train(rows_ * 40, most_wrong=99)
    assert len(asked) == 2 * first and len(set(asked)) == first
    # And it knows the same.
    pick = lambda model: [model.best(field_model.path_of(t), {s: field_model.path_of(s) for s in sources}) for mapped, sources in rows_ for t, _ in mapped]
    right = lambda model: sum(bool(best) and best[0] == s for best, s in zip(pick(model), [s for mapped, _ in rows_ for _, s in mapped]))
    assert right(one) == right(many) > 300
