"""What the first page of a template needs: a flow name that says what it is, and the tests that have to pass before it is saved."""
import pytest

from app.schemas.workbench import NameRequest, Part, TestInput, TryRequest
from app.services import naming, template_tests
from app.services.presets import built_in
from app.transformations.document_partner import name_of
from test_smart_templates import java, work  # noqa: F401 - the fixture

PLAIN_ANSWERS = True  # See conftest.py.

LOAD = '<#assign body = JsonUtils.getJsonAsMap(input)>\n'


@pytest.mark.parametrize('title,said,url,name', [
    ('2. WALLET TO BANK TRANSFER', '', '', 'WalletToBankTransfer'), ('Account Validation API', '', '', 'AccountValidation'), ('KYC Lookup', '', '', 'KYCLookup'), ('Consultation Facture', '', '', 'ConsultationFacture'),
    ('POST /api/x', 'This API is used to credit the bank account of the customer after the wallet has been debited.', '', 'CreditBankAccount'), ('Request', 'Validates a meter number and returns the name.', '', 'ValidateMeterNumber'),
    ('POST /api/x', 'This API is used to get the bearer token.', '', 'GetBearerToken'), ('Operation 1', '', 'https://a.example/api/Mno/PostTransaction?x=1', 'PostTransaction'), ('', '', 'https://a.example/v1/customers/{id}/bills', 'Bills'), ('', '', '', '')])
def test_what_an_api_does_as_one_word(title, said, url, name):
    assert naming.topic(title, said, url) == name


def test_a_flow_name_for_an_api(work, monkeypatch):  # noqa: F811
    habits, there = {}, set()
    monkeypatch.setattr(naming, 'usual', lambda db, presets: habits)
    monkeypatch.setattr(naming, 'live', lambda db, opco: there)
    ask = lambda api='ProcessTxn', title='WALLET TO BANK TRANSFER', partner='Savings Finance Bank', taken=(): naming.propose(partner, 'UG', api, title, '', '', taken, None, built_in())
    # Nothing is live yet, so the document says it best. The other way is one click away.
    assert ask()['name'] == 'savings-finance-bank-ug-WalletToBankTransfer' and ask()['others'] == ['savings-finance-bank-ug-ProcessTxn']
    habits['ProcessTxn'] = {'pattern': '{partner}-{cc}-ProcessTxn', 'case': 'lower', 'join': '-', 'of': 40, 'like': 'acacia-power-ke-ProcessTxn'}
    named = ask()
    assert named['name'] == 'savings-finance-bank-ug-ProcessTxn' and 'acacia-power-ke-ProcessTxn' in named['why'] and named['others'] == ['savings-finance-bank-ug-WalletToBankTransfer']
    # Two payments of one partner cannot have one name.
    second = ask(taken=['Savings-Finance-Bank-UG-processtxn'])
    assert second['name'] == 'savings-finance-bank-ug-WalletToBankTransfer' and 'taken' in second['why']
    there.update({'savings-finance-bank-ug-processtxn', 'savings-finance-bank-ug-wallettobanktransfer'})
    assert ask()['name'] == 'savings-finance-bank-ug-WalletToBankTransfer-2'
    # An API of no known kind is written the way the others are.
    habits['ProcessTxn']['pattern'] = '{CC}_{partner}_ProcessTxn'
    habits['ProcessTxn']['join'] = '_'
    assert ask(api='', title='Reversal')['name'] == 'UG_savings_finance_bank_Reversal'
    assert ask(partner='')['name'] == ''
    assert NameRequest(opco='ug').opco == 'UG'
    with pytest.raises(ValueError):
        NameRequest(opco='XX')


@pytest.mark.parametrize('title,file,lines,urls,name', [
    ('Savings Finance Bank – MNO API Documentation', 'x.pdf', [], [], 'Savings Finance Bank'), ('MNO API Documentation', 'Savings_Finance_Bank_MNO_API_v1.2 (final).pdf', [], [], 'Savings Finance Bank'),
    ('API Documentation', 'doc.docx', ['API Documentation', 'Savings Finance Bank Limited', 'Version 1.2'], [], 'Savings Finance Bank'), ('Kilima Power Company Ltd: Payment Gateway Integration Guide', 'a.pdf', [], [], 'Kilima Power'),
    ('', 'api.yaml', [], ['https://uat.kilimapower.co.ke/pay'], 'Kilimapower'), ('', 'api.yaml', ['The API of Kilima Power for its partners.'], ['https://uat.kilimapower.co.ke/pay'], 'Kilima Power'), ('Payment API', 'spec.pdf', [], [], '')])
def test_who_a_document_is_from(title, file, lines, urls, name):
    assert name_of(title, file, lines, urls) == name


@java
def test_a_reply_that_says_no_has_to_be_another_status():
    good = LOAD + '{"status": <#if (body.code!) == "00">"SUCCESS"<#else>"FAILED"</#if>}'
    always = LOAD + '{"status": "SUCCESS"}'
    refused = TestInput(id='failure', source='{"code": "91"}', expect={'kind': 'failure', 'field': 'status', 'good': 'SUCCESS'}, required=True)
    run = lambda template: template_tests.run(TryRequest(part=Part(direction='RESPONSE', template=template, source='{"code": "00"}'), inputs=[refused]))['runs'][0]
    assert run(good)['ok'] is True and run(good)['said'] == 'status is FAILED'
    assert run(always)['ok'] is False and run(always)['said'] == 'The partner refuses, and status is still SUCCESS'
    assert run(LOAD + '{"status": "${body.missing}"}')['ok'] is False
    # The sample is the one that has to work. The others are worth trying.
    asked = template_tests.run(TryRequest(part=Part(direction='RESPONSE', template=good, source='{"code": "00"}')))['inputs']
    assert asked[0]['required'] and not any(one.get('required') for one in asked[1:])


def test_our_text_and_code_go_with_the_status_when_the_reply_has_none(work):  # noqa: F811
    build, _ = work
    side = build(response='{"responseCode": "00", "responseMessage": "Approved", "receiptNo": "R1"}', failure='{"responseCode": "51", "responseMessage": "Insufficient funds"}', preset='ProcessTxn')['sides']['response']
    message = next(row for row in side['rows'] if row['target_field'] == 'message')
    assert message['rule']['branches'][0]['from'] == 'responseMessage' and [b.get('then') for b in message['rule']['branches'][1:]] == ['Success'] and message['rule']['else'] == 'Failed'
