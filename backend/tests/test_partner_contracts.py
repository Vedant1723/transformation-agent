"""Partners write the same contract in many ways. Whatever the form, the same APIs come out of it, each with the one of ours that does the same."""
import re

import pytest

from app.services.presets import built_in
from app.transformations import document_plan
from app.transformations.document_parser import parse_document
from app.transformations.document_payloads import names_of
from partner_contracts import FORMS, JSON_ONLY, PARTNERS, leaf_names, write

CASES = [(partner, form) for partner in PARTNERS for form in FORMS if not (partner == 'water' and form in JSON_ONLY) and not (partner != 'water' and form == 'wsdl')]
bare = lambda name: re.sub(r'\W|_', '', name.split('.')[-1]).lower()
fields = lambda record: {bare(name) for name in names_of(record['payload'], record['format'])} if record else set()
wanted = lambda sample: {bare(name) for name, _ in leaf_names(sample)}


@pytest.mark.parametrize('partner, form', CASES, ids=lambda value: value)
def test_every_form_gives_the_same_apis(partner, form):
    partner = PARTNERS[partner]
    result = parse_document(f'contract.{form}', write(form, partner))
    plan = document_plan.build(result, built_in())
    chosen = {one['name']: one['preset'] for one in plan['operations']}
    found = {bare(item['name']): item for item in result['operations']}
    names = {bare(api.request.split('>')[0].strip('<').removesuffix('Request')) if form == 'wsdl' else bare(api.name): api for api in partner.apis}
    assert set(found) == set(names)
    for name, api in names.items():
        item = found[name]
        assert chosen.get(item['name']) == api.ours, item['name']
        if api.request:
            assert fields(item['request']) >= wanted(api.request), item['name']
        assert fields(item['response']) >= wanted(api.response), item['name']
        if form not in ('csv', 'xlsx', 'wsdl'):
            assert item['method'] == api.method and item['url'].startswith(partner.base), item['name']
