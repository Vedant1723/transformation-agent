"""The exact request from the UAT log of 21 Dec 2026 that failed with 'Mapping source items.code was not found.'"""
from test_generation_acceptance import client  # noqa: F401

BODY = {"direction": "REQUEST", "type": "JSONTOXML",
        "source": "{\n  \"transactionId\": \"TXN-10023\",\n  \"msisdn\": \"250788000111\",\n  \"amount\": 1500.5,\n  \"currencyCode\": \"RWF\",\n  \"customer\": {\n    \"firstName\": \"Asha\",\n    \"lastName\": \"Rao\"\n  },\n  \"items\": [\n    {\n      \"code\": \"ELEC\",\n      \"qty\": 1\n    },\n    {\n      \"code\": \"WATER\",\n      \"qty\": 2\n    }\n  ]\n}",
        "target": "<Payment>\n  <referenceId/>\n  <mobileNumber/>\n  <fullName/>\n  <amount>0</amount>\n  <currency/>\n  <channel/>\n  <items>\n    <item>\n      <code/>\n      <qty>0</qty>\n    </item>\n  </items>\n</Payment>",
        "headers": {}, "additionalProperties": {},
        "mappings": {"Payment.referenceId": "transactionId", "Payment.mobileNumber": "msisdn", "Payment.fullName": "customer.firstName", "Payment.amount": "amount",
                     "Payment.currency": "currencyCode", "Payment.items.item.code": "items.code", "Payment.items.item.qty": "items.qty"},
        "validations": [], "conditions": [], "filters": [], "message": "", "use_learned": False}


def test_reported_request_generates(client):
    response = client.post('/transformation-agent/api/v2/transformations/generate', json=BODY)
    assert response.status_code == 200, response.text
    data = response.json()['data']
    rows = {r['target_field']: r['source_field'] for r in data['mappings']}
    assert rows['Payment.items.item.code'] == 'items.0.code' and rows['Payment.items.item.qty'] == 'items.0.qty'
    assert '<#list' in data['template']
