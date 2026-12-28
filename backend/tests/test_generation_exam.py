"""The exam: every contract is read, both templates are made, and what they write for new inputs is compared with what an expert would send."""
import base64
import collections
import json
import re

import pytest

import generation_exam as exam
import generation_exam_banks  # noqa: F401 - puts its cases beside the others
from app.freemarker.explain import Story
from app.main import CONTEXT_PATH
from app.services.onboarding import fields_of
from test_generation_acceptance import client  # noqa: F401 - the fixture
from test_smart_templates import work  # noqa: F401 - the fixture

PLAIN_ANSWERS = True  # See conftest.py.

API = CONTEXT_PATH + '/api/v2/transformations/'
# The dialling code, the currency, its ISO number and the long code of each country that a contract is from.
LAND = {'KE': (254, 'KES', '404', 'KEN'), 'UG': (256, 'UGX', '800', 'UGA'), 'ZM': (260, 'ZMW', '967', 'ZMB'), 'CD': (243, 'CDF', '976', 'COD'), 'MZ': (258, 'MZN', '943', 'MOZ'), 'TZ': (255, 'TZS', '834', 'TZA'),
        'BW': (267, 'BWP', '072', 'BWA'), 'GH': (233, 'GHS', '936', 'GHA'), 'TD': (235, 'XAF', '950', 'TCD'), 'NG': (234, 'NGN', '566', 'NGA'), 'ZW': (263, 'ZWG', '924', 'ZWE'), 'NE': (227, 'XOF', '952', 'NER')}


def land_of(document):
    """The country of a partner, by the currency and the phone numbers in its document."""
    found = collections.Counter(land for land, (dial, money, *_) in LAND.items() for _ in re.findall(rf'(?<![\d])\+?{dial}\d{{8,9}}(?!\d)|\b{money}\b', document))
    return found.most_common(1)[0][0] if found else 'UG'


def there(node, land):
    """What is written for Uganda, for the country of this partner."""
    dial, money, number, long = LAND[land]
    if isinstance(node, dict):
        return {k: there(v, land) for k, v in node.items()}
    if isinstance(node, list):
        return [there(v, land) for v in node]
    if isinstance(node, str):
        return {'UG': land, 'UGX': money, '800': number, 'UGA': long}.get(node, re.sub(r'^(\+?)256(?=\d{9}$)', lambda m: m[1] + str(dial), node))
    return dial if node == 256 and not isinstance(node, bool) else node


def flat(node, path=''):
    if isinstance(node, dict):
        return {k: v for name, child in node.items() for k, v in flat(child, f'{path}.{name}' if path else name).items()}
    if isinstance(node, list):
        return {k: v for at, child in enumerate(node) for k, v in flat(child, f'{path}.{at}').items()}
    return {path: node}


def another(value):
    """Another value of the same shape, so that a constant from the sample shows."""
    if isinstance(value, str):
        return ''.join(str((int(c) * 7 + 3) % 10) if c.isdigit() and at else c for at, c in enumerate(value))
    return value * 3 + 1 if isinstance(value, (int, float)) and not isinstance(value, bool) else value


def bare(name):
    return re.sub(r'\{[^}]*\}', '', name)


def written(template, payload, side, fmt):
    given = 'XML' if isinstance(payload, str) else 'JSON'
    story = Story(template, payload if given == 'XML' else json.dumps(payload), side, given, fmt)
    assert not story.mistake, story.mistake
    made = story.result
    assert made.fine, made.failure or made.stopped
    return {bare(k): v for k, v in fields_of(made.output if fmt in ('XML', 'ISO') else json.loads(made.output), fmt).items()}


def right(got, wanted, asked, added, as_text, row):
    """Is it what the expert sends? Where the document cannot answer, a question is right."""
    for want in wanted if isinstance(wanted, list) else [wanted]:
        if isinstance(want, exam.Ask):
            if asked or str(row.get('source_field')).startswith('@now') and got:
                return True
        elif isinstance(want, exam.Add):
            if any(str(got) == str(v) for k, v in added.items() if re.search(want.like, k.split('.')[-1])):
                return True
        elif as_text and str(got) == (str(want).lower() if isinstance(want, bool) else str(want)):
            return True
        elif isinstance(got, bool) or isinstance(want, bool) or isinstance(got, str) or isinstance(want, str):
            if type(got) is type(want) and got == want:
                return True
        elif isinstance(got, (int, float)) and isinstance(want, (int, float)) and abs(got - want) < 1e-9:
            return True
    return False


def is_open(row):
    return bool(row.get('check')) or not (row.get('source_field') or row.get('rule') or row.get('fixed'))


@pytest.mark.parametrize('case', exam.CASES, ids=[case['id'] for case in exam.CASES])
def test_what_the_templates_of_a_contract_write(client, case):  # noqa: F811
    read = client.post(API + 'documents', json={'filename': f"{case['id']}.md", 'content': base64.b64encode(case['doc'].encode()).decode()})
    api, country = read.json()['data']['operations'][0], case.get('country')  # The one that is chosen on the page, where the document names none.
    land = country or land_of(case['doc'])
    assert api['preset'] == case['api']
    built = client.post(API + 'onboard', json={'preset': case['api'], 'plan': api['plan'], **({'country': country} if country else {}), **{side: api[side] for side in ('request', 'response', 'errorResponse')}}).json()['data']
    assert not built['problems']
    wrong = []

    side = built['request']
    known = there(exam.OURS[case['api']], land)
    sample = flat(side['source'])
    added = {k: another(v) for k, v in sample.items() if k not in known}
    sent = written(side['result']['template'], exam.nested({k: known.get(k, added.get(k)) for k in sample}), 'REQUEST', side['target_format'])
    rows = {bare(row['target_field']): row for row in side['result']['mappings']}

    def of(field, found):
        return next((k for k in found if k == field or k.split('.', 1)[-1] == field), field)
    for field, wanted in there(case['want'], land).items():
        row, got = rows.get(of(field, rows), {}), sent.get(of(field, sent))
        if not right(got, wanted, is_open(row), added, side['target_format'] == 'XML', row):
            wrong.append(f"request {field}: {got!r} instead of {wanted!r} from {row.get('source_field')!r}: {row.get('reason')}")

    side = built['response']
    rows = {row['target_field']: row for row in side['result']['mappings']}
    for reply, wanted in case['replies']:
        ours = written(side['result']['template'], exam.xml(case['xml'], reply) if case.get('xml') else reply, 'RESPONSE', 'JSON')
        for field, want in wanted.items():
            if not right(ours.get(field), want, is_open(rows.get(field, {})), {}, False, rows.get(field, {})):
                wrong.append(f"response {field}: {ours.get(field)!r} instead of {want!r} for {json.dumps(reply)[:80]}: {rows.get(field, {}).get('reason')}")
    assert not wrong, '\n'.join(wrong)


def test_the_same_contracts_as_a_pasted_text(work):  # noqa: F811
    """A person can paste the section of an API as well. What it says about each field counts there too."""
    build, _ = work
    good, wrong = 0, []
    for case in exam.CASES:
        country = case.get('country')
        found = build(text=case['doc'], preset=case['api'], **({'country': country} if country else {}))
        if found['kind'] != 'built':
            continue  # Two APIs, or long samples: it is read as a document.
        land = country or land_of(case['doc'])
        if 'request' not in found['sides']:
            wrong.append(f"{case['id']}: {found['problems']}")
            continue
        side = found['sides']['request']
        if '${' in (side.get('url') or ''):
            # A GET asks in its address, and has no message to compare.
            filled = {bare(row['target_field']).removeprefix('URL.') for row in side['rows'] if row['source_field']}
            wrong += [] if filled >= set(case['want']) else [f"{case['id']}: only {filled} in {side['url']}"]
            continue
        source = json.loads(side['source'])
        known, sample = there(exam.OURS[case['api']], land), flat(source)
        added = {k: another(v) for k, v in sample.items() if k not in known}
        sent = written(side['template'], exam.nested({k: known.get(k, added.get(k)) for k in sample}), 'REQUEST', side['target_format'])
        rows = {bare(row['target_field']): row for row in side['rows']}
        of = lambda field, among: next((k for k in among if k == field or k.split('.', 1)[-1] == field), field)
        for field, wanted in there(case['want'], land).items():
            row, got = rows.get(of(field, rows), {}), sent.get(of(field, sent))
            if right(got, wanted, is_open(row), added, side['target_format'] == 'XML', row):
                good += 1
            else:
                wrong.append(f"{case['id']} {field}: {got!r} instead of {wanted!r}")
    assert not wrong and good > 300, (good, wrong)
