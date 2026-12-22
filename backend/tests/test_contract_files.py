"""API contract files: OpenAPI 3 and Swagger 2.0, with examples or with schemas only."""
import base64
import json

from app.services.presets import built_in
from app.transformations import document_plan
from app.transformations.document_parser import parse_document
from test_generation_acceptance import client  # noqa: F401

SCHEMAS = {'EnquiryRequest': {'type': 'object', 'required': ['meterNo'], 'properties': {
               'meterNo': {'type': 'string', 'maxLength': 11, 'description': 'Customer meter number'}, 'phone': {'type': 'string'}}},
           'EnquiryResponse': {'type': 'object', 'properties': {'respCode': {'type': 'string'}, 'custName': {'type': 'string'},
                                                                'items': {'type': 'array', 'items': {'$ref': '#/components/schemas/Item'}}}},
           'Item': {'type': 'object', 'properties': {'code': {'type': 'string'}, 'qty': {'type': 'integer'}}}}
DOES = 'Validates the meter number and returns the customer name and outstanding balance.'


def openapi3():
    return {'openapi': '3.0.1', 'info': {'title': 'K', 'version': '1'}, 'components': {'schemas': SCHEMAS}, 'paths': {'/enquiry': {'post': {
        'summary': 'Bill Enquiry', 'description': DOES,
        'requestBody': {'content': {'application/json': {'schema': {'$ref': '#/components/schemas/EnquiryRequest'}}}},
        'responses': {'200': {'description': 'OK', 'content': {'application/json': {'schema': {'$ref': '#/components/schemas/EnquiryResponse'}}}}}}}}}


def swagger2(examples=False):
    definitions = json.loads(json.dumps(SCHEMAS).replace('#/components/schemas/', '#/definitions/'))
    body = {'$ref': '#/definitions/EnquiryRequest'}
    answer = {'description': 'OK', 'schema': {'$ref': '#/definitions/EnquiryResponse'}}
    if examples:
        body = {'type': 'object', 'example': {'meterNo': '04123456789', 'phone': '255700000111'}}
        answer = {'description': 'OK', 'examples': {'application/json': {'respCode': '00', 'custName': 'Juma'}}}
    return {'swagger': '2.0', 'info': {'title': 'K', 'version': '1'}, 'host': 'api.kilima.example', 'basePath': '/v1', 'schemes': ['https'],
            'definitions': definitions, 'paths': {'/enquiry': {'post': {'summary': 'Bill Enquiry', 'description': DOES,
                'parameters': [{'in': 'body', 'name': 'body', 'required': True, 'schema': body}], 'responses': {'200': answer}}}}}


def read(spec):
    return parse_document('contract.json', json.dumps(spec, indent=2).encode())


def test_schema_only_contracts_are_read_and_their_rules_quoted():
    for spec in (openapi3(), swagger2()):
        document = read(spec)
        [op] = document['operations']
        assert op['request']['payload'] == {'meterNo': '', 'phone': ''}
        assert op['response']['payload'] == {'respCode': '', 'custName': '', 'items': [{'code': '', 'qty': 0}]}
        [planned] = document_plan.build(document, built_in())['operations']
        rules = {(r['field'], r['type'], r['value']): r['evidence'] for r in planned['request_plan']['rules']}
        assert rules[('customerReferenceNo', 'required', None)] == '"required": [ "meterNo" ]'
        assert rules[('customerReferenceNo', 'max_length', 11)].startswith('"meterNo": { "type": "string", "maxLength": 11')


def test_swagger2_examples_and_address():
    [op] = read(swagger2(examples=True))['operations']
    assert op['url'] == 'https://api.kilima.example/v1/enquiry'
    assert op['request']['payload'] == {'meterNo': '04123456789', 'phone': '255700000111'}
    assert op['response']['payload'] == {'respCode': '00', 'custName': 'Juma'}


def test_contract_upload_through_the_api(client):
    for spec in (openapi3(), swagger2(), swagger2(examples=True)):
        content = base64.b64encode(json.dumps(spec).encode()).decode()
        response = client.post('/transformation-agent/api/v2/transformations/documents', json={'filename': 'contract.json', 'content': content})
        assert response.status_code == 200, response.text
        assert response.json()['data']['operations'][0]['plan']['category'] == 'LOOKUP'


def test_a_rule_without_a_quote_is_dropped():
    rules, _ = document_plan.rules_of({'a': 'b'}, [{'path': 'a', 'required': True, 'max_length': 5}])
    assert rules == []


def test_compressed_uploads(client):
    import gzip
    spec = json.dumps({**openapi3(), 'info': {'title': 'K', 'version': '1', 'description': 'meter token payment ' * 60_000}}).encode()
    assert len(spec) > 1_000_000
    packed = gzip.compress(spec)
    assert len(packed) < 100_000  # What travels: well under a 1 MB proxy limit.
    def send(data, encoding='gzip'):
        return client.post('/transformation-agent/api/v2/transformations/documents',
                           json={'filename': 'contract.json', 'content': base64.b64encode(data).decode(), 'encoding': encoding})
    response = send(packed)
    assert response.status_code == 200 and response.json()['data']['operations'][0]['name'] == 'Bill Enquiry'
    # Unzipped past 10 MB is refused without unzipping it all; damaged data is refused too.
    bomb = gzip.compress(b' ' * 50_000_000)
    refused = send(bomb)
    assert refused.status_code == 422 and 'larger than 10 MB' in refused.text
    assert send(b'not gzip').status_code == 422
    plan = client.post('/transformation-agent/api/v2/transformations/documents/plan',
                       json={'filename': 'contract.json', 'content': base64.b64encode(packed).decode(), 'encoding': 'gzip'})
    assert plan.status_code == 200


def test_a_document_sent_in_parts(client):
    import uuid
    from pathlib import Path
    pdf = (Path(__file__).resolve().parents[2] / 'sample-data' / 'partner-documents' / 'kilima-power.pdf').read_bytes()
    api = '/transformation-agent/api/v2/transformations/'
    size = len(pdf) // 3 + 1
    pieces = [pdf[i:i + size] for i in range(0, len(pdf), size)]
    upload = uuid.uuid4().hex
    for index, piece in reversed(list(enumerate(pieces))):  # Order of arrival does not matter.
        sent = client.post(api + 'documents/parts', json={'upload': upload, 'index': index, 'content': base64.b64encode(piece).decode()})
        assert sent.status_code == 200, sent.text
    whole = client.post(api + 'documents', json={'filename': 'kilima-power.pdf', 'upload': upload, 'parts': len(pieces)})
    assert whole.status_code == 200, whole.text
    assert [o['name'] for o in whole.json()['data']['operations']] == ['Bill Enquiry', 'Bill Payment']
    # The parts are gone once joined, so the same upload cannot be read twice.
    again = client.post(api + 'documents', json={'filename': 'kilima-power.pdf', 'upload': upload, 'parts': len(pieces)})
    assert again.status_code == 422 and 'did not arrive' in again.text
    # A missing part is reported, never read as a shorter file.
    upload = uuid.uuid4().hex
    client.post(api + 'documents/parts', json={'upload': upload, 'index': 0, 'content': base64.b64encode(pieces[0]).decode()})
    missing = client.post(api + 'documents', json={'filename': 'kilima-power.pdf', 'upload': upload, 'parts': 3})
    assert missing.status_code == 422 and 'did not arrive' in missing.text
    # Content or an upload: one of the two.
    assert client.post(api + 'documents', json={'filename': 'x.pdf'}).status_code == 422
    assert client.post(api + 'documents/parts', json={'upload': 'not-an-id', 'index': 0, 'content': 'AA=='}).status_code == 422
    assert client.post(api + 'documents/parts', json={'upload': upload, 'index': 20, 'content': 'AA=='}).status_code == 422


def test_old_parts_are_cleared(client):
    import time
    import uuid
    from app.knowledge.db_models import KnowledgeItemModel as Item
    from app.services import onboarding
    api = '/transformation-agent/api/v2/transformations/'
    old, new = uuid.uuid4().hex, uuid.uuid4().hex
    client.post(api + 'documents/parts', json={'upload': old, 'index': 0, 'content': 'AA=='})
    from app.database.session import get_db
    db = client.app.state.integration_api.dependency_overrides[get_db]()
    for row in db.query(Item).filter(Item.knowledge_type == onboarding.PART_KIND).all():
        row.metadata_json = {'at': time.time() - onboarding.PART_LIFETIME - 1}
    db.commit()
    client.post(api + 'documents/parts', json={'upload': new, 'index': 0, 'content': 'AA=='})
    keys = [r.key for r in db.query(Item).filter(Item.knowledge_type == onboarding.PART_KIND).all()]
    assert keys == [f'{new}:0']
