"""Our own FreeMarker against what the real one wrote, and what it can say about a template.

freemarker_exam.json holds more than three thousand small templates with what the FreeMarker of Sculpt made of them. local-app/freemarker_exam.py makes it.
"""
import importlib.util
import json
import os
from pathlib import Path

import pytest

from app.freemarker import builtins, language, parse
from app.freemarker.explain import Story
from app.freemarker.run import run
from app.schemas.workbench import ChangeRequest, Part
from app.services import template_questions, template_work

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('freemarker_exam', ROOT / 'local-app' / 'freemarker_exam.py')
exam = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exam)
JAVA = os.environ.get('RUN_JAVA_ACCEPTANCE') == '1'

TEMPLATE = '''<#assign body = JsonUtils.getJsonAsMap(input)>
<#assign ok = ["00", "000"]>
<#if ok?seq_contains((body.responseCode)!"")><#assign st = "SUCCESS"><#else><#assign st = "FAILED"></#if>
<#if !(body.receipt)?has_content><#stop "receipt is required"></#if>
{
  "status": "${st}",
  "amount": ${body.amount?c},
  "currency": "${(body.currency)!"KES"}",
  "msisdn": "${body.phone?replace("^0", "254", "r")?json_string}",
  "kind": "${(body.kind == "A")?then("PREPAID", "POSTPAID")}",
  "name": "${body.first?json_string} ${body.last?json_string}"
}'''
REPLY = {'responseCode': '05', 'amount': 1500, 'phone': '0712345678', 'first': 'Jane', 'last': 'Doe', 'kind': 'B', 'receipt': 'R1'}
PART = Part(direction='RESPONSE', template=TEMPLATE, source=json.dumps(REPLY))


def said(part, question):
    found = template_questions.answer(part, question)
    return found and ' | '.join([found['title'], *(line['text'] for line in found['lines']), *(card['text'] for card in found.get('cards', []))])


# ------------------------------------------------------------------ the language

def test_it_writes_what_the_real_freemarker_writes():
    wrong, count = [], 0
    for about, template, given, wrote in exam.unpacked(json.loads(exam.KEPT.read_text())):
        count += 1
        if not exam.same((wrote is not None, wrote or ''), exam.ours(template, given)):
            wrong.append((about, template[-200:], wrote))
    assert count > 3300 and not wrong[:3], len(wrong)


@pytest.mark.skipif(not JAVA, reason='Needs the renderer')
def test_a_fresh_exam_against_the_real_freemarker():
    url = os.environ.get('JAVA_RUNTIME_URL', 'http://127.0.0.1:8097')
    found = exam.cases(seed=os.getpid(), most=.3)
    wrong = [template for _, template, given in found if not exam.same(exam.real(template, given, url), exam.ours(template, given))]
    assert len(wrong) <= len(found) * .005, wrong[:3]


def test_every_part_of_the_language_is_told():
    assert set(builtins.NAMES) == set(language.BUILT_INS) and parse.DIRECTIVES <= set(language.DIRECTIVES)
    for kind in (language.BUILT_INS, language.DIRECTIVES, language.SIGNS):
        for name, (text, example, gives) in kind.items():
            assert text.endswith(('.', '}', ';', '>')), name
            if example:
                assert run('<#assign body=JsonUtils.getJsonAsMap(input)>' + example, '{}').output == gives, name


@pytest.mark.parametrize('template, says, hint', [
    ('{"a": "${body.x"}', 'is missing', ''), ('<#if a>x', 'is not closed', '</#if>'), ('<#iff a>x</#iff>', 'no directive', '<#if>'), ('${x?upperr_case}', 'no built-in', '?upper_case'),
    ('</#if>', 'closes nothing', ''), ('${"a" && b}', 'true or false is needed', ''), ('${body.}', 'name of a field', ''), ('<#list a as>x</#list>', 'a name', ''), ('<#switch a>x<#case 1></#switch>', 'can come first', '')])
def test_a_mistake_says_what_is_wrong_and_what_would_be_right(template, says, hint):
    with pytest.raises(parse.Mistake) as caught:
        parse.read(template)
    assert says in caught.value.message and hint in caught.value.hint


def test_a_template_without_an_end_is_stopped():
    for template in ('<#macro a><@a/></#macro><@a/>', '<#function f><#return f()></#function>${f()}', '<#list 1..100000 as i><#list 1..100000 as j>${j}</#list></#list>'):
        assert run(template, '{}').failure


def test_every_value_knows_where_it_comes_from():
    story = Story(TEMPLATE, json.dumps(REPLY), 'RESPONSE')
    assert {name: {story.name(path) for piece, _ in story.writers(name) for path in piece.o} for name in story.fields} == {
        'status': set(), 'amount': {'amount'}, 'currency': {'currency'}, 'msisdn': {'phone'}, 'kind': {'kind'}, 'name': {'first', 'last'}}
    # Also through a text that is put together, a variable, a macro and a list.
    built = '<#assign body = JsonUtils.getJsonAsMap(input)><#macro f n v>"${n}": "${v}"</#macro><#assign out = "{\\"tel\\": \\"" + body.phone + "\\", \\"sum\\": \\"" + body.amount?c + "\\"}"><#list [1] as i>[${out}, {<@f n="who" v=body.first/>}]</#list>'
    story = Story(built, json.dumps(REPLY), 'RESPONSE')
    assert {name: [story.name(path) for piece, _ in story.writers(name) for path in piece.o] for name in story.fields} == {'tel': ['phone'], 'sum': ['amount'], 'who': ['first']}


# ------------------------------------------------------------------ questions

@pytest.mark.parametrize('question, words', [
    ('why is status FAILED?', ['status is “FAILED”', 'responseCode is none of “00” or “000”', 'responseCode is “05”', '“SUCCESS” when responseCode is one of']),
    ('where does msisdn come from', ['It comes from phone, which is “0712345678”', 'The 0 in front is replaced by “254”']),
    ('why is currency KES', ['currency is missing in this input, so “KES” is used']),
    ('what is kind?', ['“PREPAID” when kind is “A”, and otherwise “POSTPAID”']),
    ('how is the name made', ['put together', 'first', 'last']),
    ('what happens when receipt is missing?', ['If receipt is missing', 'stops with the message “receipt is required”']),
    ('what if responseCode is 00?', ['status is “SUCCESS” instead of “FAILED”', 'The other 5 fields stay as they are']),
    ('what if responseCode is 00 and currency is TZS', ['status is “SUCCESS”', 'currency is “TZS” instead of “KES”']),
    ('what happens without phone', ['phone is missing in the input']),
    ('what if amount is 20', ['amount is “20” instead of “1500”']),
    ('where is phone used?', ['It fills msisdn', 'Without it']),
    ('what uses responseCode?', ['It decides about status']),
    ('when does it stop?', ['When receipt is missing or empty: “receipt is required”', 'amount, phone, kind, first, last']),
    ('is receipt required?', ['receipt is required']),
    ('is anything wrong with it?', ['Nothing is wrong with it']),
    ('what does this template do?', ['It writes 6 fields', 'It stops when receipt is missing or empty']),
    ('why does it fail?', ['With this input it works']),
    ('what does ?left_pad do?', ['Fills a text up on its left']),
    ('how do I put zeros in front?', ['Fills a text up on its left']),
    ('what does ! mean', ['what to use when a value is missing'])])
def test_a_question_is_answered(question, words):
    assert template_questions.is_question(question)
    answer = said(PART, question)
    assert all(word in answer for word in words), answer


@pytest.mark.parametrize('text', ['use phone for msisdn', 'can you remove kind?', 'remove kind', 'status is SUCCESS when responseCode is 00, otherwise FAILED', 'check that phone is required', 'phone is required', 'set kind to A', 'stop when phone is missing', 'when currency is missing send KES', 'please add branch?'])
def test_a_change_is_no_question(text):
    assert not template_questions.is_question(text)


def test_a_question_that_fits_several_fields_is_asked_back_and_nonsense_is_not_answered():
    part = Part(direction='RESPONSE', template='<#assign body = JsonUtils.getJsonAsMap(input)>{"a": {"ref": "${body.x}"}, "b": {"ref": "${body.y}"}}', source='{"x": "1", "y": "2"}')
    asked = template_work.change(ChangeRequest(part=part, text='why is ref 1?'))['question']
    assert sorted(asked['options']) == ['a.ref', 'b.ref'] and '{}' in asked['sentence']
    assert '1' in said(part, asked['sentence'].replace('{}', 'a.ref'))
    assert said(PART, 'what is the weather today in Nairobi') is None or 'moment' in said(PART, 'what is the weather today in Nairobi')
    with pytest.raises(Exception) as caught:
        template_work.change(ChangeRequest(part=PART, text='why oh why?'))
    assert 'why is status FAILED?' in caught.value.detail


# ------------------------------------------------------------------ what is wrong, and putting it right

@pytest.mark.parametrize('source, before, after, says', [
    ({}, '${body.kind}', '${(body.kind)!""}', 'kind is missing'),
    ({'other': {'kind': 'B'}}, '${body.pay.kind}', '${(body.pay.kind)!""}', 'pay.kind is missing'),
    ({'amount': 1500}, '"${body.amount}"', '"${body.amount?c}"', 'with a comma'),
    ({'name': 'x'}, '${body.name}', '${body.name?json_string}', 'a quote or a line break'),
    ({'kind': 1}, '${(body.kind == "1")?c}', '${(body.kind == 1)?c}', 'compared'),
    ({'sum': '5'}, '${body.sum - 1}', '${body.sum?number - 1}', 'A number is needed'),
    ({'on': True}, '${body.on}', '${body.on?c}', 'true and false')])
def test_what_is_wrong_comes_with_what_puts_it_right(source, before, after, says):
    part = Part(direction='RESPONSE', template='<#assign body = JsonUtils.getJsonAsMap(input)>\n{"a": "x", "v": ' + (before if before[0] == '"' else f'"{before}"') + '}', source=json.dumps(source))
    found = Story(part.template, part.source, 'RESPONSE').problems()[0]
    assert says in found['text'] and found['line'] == 2
    result = template_work._in_the_code(part, found['fixes'][0]['edits'])
    assert after in result['template'] and not Story(result['template'], part.source, 'RESPONSE').problems()


def test_a_field_that_moved_is_found():
    part = Part(direction='REQUEST', template='<#assign body = JsonUtils.getJsonAsMap(input)>\n{"meter": "${body.request.customerParameters.accountNumber}"}', source='{"orderDetails": {"accountNumber": "77"}}')
    story = Story(part.template, part.source)
    found, = story.problems()
    assert [fix['text'] for fix in found['fixes']] == ['Write nothing when it is missing', 'Use orderDetails.accountNumber'] and found['line'] == 2
    assert template_work._in_the_code(part, found['fixes'][1]['edits'])['template'].endswith('"${body.request.orderDetails.accountNumber}"}')


def test_a_fix_for_a_template_that_changed_is_refused():
    with pytest.raises(Exception) as caught:
        template_work._in_the_code(PART, [{'start': 0, 'end': 4, 'before': 'nope', 'after': ''}])
    assert caught.value.status_code == 409


def test_xml_and_requests_are_explained_with_the_names_of_the_page():
    source = '<s:Envelope xmlns:s="urn:s"><s:Body><reply><code>00</code><tel>07</tel></reply></s:Body></s:Envelope>'
    template = '''<#assign body = xml['child::node()']>\n<#assign r = body["*[local-name()='Body']/*[local-name()='reply']"]>\n{"status": "<#if r.code == "00">OK<#else>NO</#if>", "tel": "${r.tel}"}'''
    part = Part(direction='RESPONSE', source_format='XML', template=template, source=source)
    assert 'It comes from tel, which is “07”' in said(part, 'where does tel come from') and 'code is “00”' in said(part, 'why is status OK')
    assert 'NO' in said(part, 'what if code is 05')
    odd = Part(direction='RESPONSE', source_format='XML', template='''<#assign body = xml['child::node()']>\n{"a": "${body["s:Body"].reply.code}"}''', source=source)
    assert 'nothing says what the prefix s stands for' in Story(odd.template, odd.source, 'RESPONSE', 'XML').end()
    # The lines that a request gets in front do not count, and headers and properties have their own names.
    request = Part(template='<#assign body = JsonUtils.getJsonAsMap(input)>\n{\n"a": "${body.request.txn.ref}",\n"k": "${body.addProps.key}",\n"h": "${body.headers["x-id"]}"}', source='{"txn": {"ref": "R"}}', headers={'x-id': 'H'}, properties={'key': 'K'})
    story = template_questions.story_of(request)
    assert [story.why(name)['lines'][0]['line'] for name in ('a', 'k', 'h')] == [3, 4, 5] and [story.why(name)['lines'][0]['fields'] for name in ('a', 'k', 'h')] == [['txn.ref'], ['addProps.key'], ['headers.x-id']]


@pytest.mark.skipif(not JAVA, reason='Needs the renderer')
def test_a_template_that_stops_says_why_in_plain_words():
    broken = PART.model_copy(update={'source': json.dumps({k: v for k, v in REPLY.items() if k != 'kind'})})
    found = template_work.view(broken)
    assert found['test']['status'] == 'failed' and found['wrong']['text'].startswith('The template stops: kind is missing in the input.') and found['wrong']['fixes']
    assert template_work.view(PART)['wrong'] is None


def test_the_start_page_answers_questions_about_freemarker_only():
    assert template_questions.about_freemarker('what does ?json_string do?')['cards'][0]['name'] == '?json_string'
    assert template_questions.about_freemarker('how do I format a date?')['code']
    for text in ('fetch biller demo-power from Kenya', 'what is the current template of demo-power in Kenya', 'which templates use orderDetails', 'list templates'):
        assert template_questions.about_freemarker(text) is None


@pytest.mark.parametrize('end, line, text', [('<#if x>', 5, '<#if> in line 5 is not closed.'), ('<#if x>\n</#list>', 6, '<#if> in line 5 is still open.'), ('</#if>', 5, 'closes nothing'), ('<#assign y = >', 5, 'expression is missing')])
def test_a_mistake_is_in_the_line_that_the_person_sees(end, line, text):
    # For a request, lines are put in front of the template before it runs. Nobody sees these.
    from app.freemarker.explain import Story
    found = Story(f'<#assign body = JsonUtils.getJsonAsMap(input)>\n{{\n  "a": 1\n}}\n{end}', '{"x": true}', 'REQUEST', 'JSON', 'JSON').problems()[0]
    assert found['line'] == line and text in found['text']
