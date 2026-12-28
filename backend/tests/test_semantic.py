"""Fields matched by what they mean: with our own embeddings, only where nothing else fills a field, and never for things that must not be mixed up."""
import pytest

from app.knowledge.db_models import KnowledgeItemModel as Item
from app.schemas.transformations import TransformationChatRequest
from app.services import field_learning, presets
from app.transformations import semantic
from app.transformations.semantic import Field, Space, base, unsafe
from app.transformations.workbench import generate
from semantic_cases import OURS, asked
from test_generation_acceptance import client  # noqa: F401
from test_uploads import db  # noqa: F401


def one(name, description='', value=None, kind=''):
    return Field(tuple(name.split('.')), description, kind, value)


@pytest.mark.parametrize('which, least', [('TUNE', 26), ('HELD', 16), ('FRESH', 14), ('LAST', 13), ('NEWEST', 12)])
def test_unusual_names_in_english_and_french(which, least):
    """A wrong one is worse than a missing one: none may be wrong, and at least as many as today have to be found."""
    right, wrong = 0, []
    for name, target, sources, wanted in asked(which):
        found = base().best(target, sources)
        if found and found.accepted:
            right += found.name == wanted
            wrong += [] if found.name == wanted else [(name, found.name, found.score)]
    assert wrong == [] and right >= least


@pytest.mark.parametrize('target, source, says', [
    (one('amount', '', 10), one('arr', 'Amount that is still due', 100), 'still due'), (one('amountDue', '', 10), one('paid', 'Amount paid', 100), 'still due'),
    (one('msisdn', '', '0788000000'), one('tel', 'Phone of the beneficiary', '0788000001'), 'who is paid'), (one('payer.name'), one('payee.name'), 'who is paid'),
    (one('msisdn', '', '0788000000'), one('tel', 'Téléphone du bénéficiaire', '0788000001'), 'who is paid'), (one('debitAccount'), one('creditAccount'), 'debited'),
    (one('transactionId', '', 'A1'), one('slip', 'Number of our receipt', 'R1'), 'reference'), (one('partnerReference', '', 'A1'), one('echo', 'Your reference, sent back', 'R1'), 'reference'),
    (one('requestDate', '', '2026-01-01'), one('validTo', 'Expiry date of the bill', '2026-02-01'), 'date of something else'), (one('transactionDate', '', '2026-01-01'), one('fin', "Date d'échéance", '2026-02-01'), 'date of something else'),
    (one('amount', '', 10), one('when', 'Date of the payment', '2026-01-01'), 'different types'), (one('amount', '', 10), one('fee', 'Fee for the payment', 1), 'another sum')])
def test_pairs_that_must_never_be_mixed_up(target, source, says):
    assert says in unsafe(target, source) and says in unsafe(source, target)
    assert base().best(target, {'it': source}) is None


def test_short_names_are_known():
    ours = {name: Field((name,), value=value) for name, value in OURS.items()}
    for theirs, wanted in (('acct_no', 'customerReferenceNo'), ('txnRefNo', 'transactionId'), ('mobileNo', 'msisdn'), ('ccy', 'currency'), ('txnAmt', 'amount')):
        assert base().rank(one(theirs, '', OURS[wanted]), ours)[0][1] == wanted


@pytest.mark.parametrize('name', ['idNumber', 'address.line1', 'code', 'person.id', 'number', 'item.value', 'reference'])
def test_words_that_say_nothing_alone_fill_nothing(name):
    ours = {n: Field((n,), value=value) for n, value in OURS.items()}
    assert not base().best(one(name, '', 'A-1'), ours).accepted


def test_a_word_that_nobody_taught_leaves_the_field_open():
    ours = {'customerName': one('customerName', '', 'Jane Doe')}
    assert base().best(one('n1', 'Name of the customer'), ours).accepted
    found = base().best(one('n1', 'Name of the godmother of the customer'), ours)
    assert not found.accepted and found.others[0]['field'] == 'customerName'


# ---------------------------------------------------------------- in generation

SOURCE = {'msisdn': '0788000000', 'currency': 'KES', 'amount': '2500', 'transactionId': 'AT26X0099'}


def rows(**more):
    data = generate(TransformationChatRequest(**more))
    return {row['target_field']: row for row in data['mappings']}


def test_a_description_belongs_to_the_partner_and_fills_what_is_open():
    told = {'coin': 'Currency of the payment', 'tint': 'Colour of the label', 'arr': 'Amount still to be paid'}
    asked_for = {'direction': 'REQUEST', 'source': {'payload': SOURCE}, 'target': {'payload': {'coin': 'UGX', 'tint': 'red', 'arr': 100, 'amount': 5}}}
    without, found = rows(**asked_for), rows(**asked_for, descriptions=told)
    assert without['coin']['source_field'] == ''
    assert found['coin']['source_field'] == 'currency' and found['coin']['confidence'] == semantic.MOST_SURE and found['coin']['check']
    assert found['coin']['reason'].startswith('Similar meaning: currency') and found['coin']['semantic']['margin'] >= semantic.MIN_MARGIN
    assert found['tint']['source_field'] == '' and found['arr']['source_field'] == '' and found['amount']['source_field'] == 'amount'
    answer = rows(direction='RESPONSE', source={'payload': {'preuve': 'R-1', 'zone': 'Est'}}, target={'payload': {'partnerReference': 'X1'}}, descriptions={'preuve': 'Numéro de reçu du paiement', 'zone': 'Quartier'})
    assert answer['partnerReference']['source_field'] == 'preuve' and answer['partnerReference']['confidence'] <= .8


def test_what_is_not_clear_comes_with_the_three_likeliest_fields():
    answer = rows(direction='RESPONSE', source={'payload': {'a1': 'Jean', 'a2': 'Marie', 'a3': 'x', 'a4': 'y'}}, target={'payload': {'customerName': 'Jane Doe'}},
                  descriptions={'a1': 'Name of the holder', 'a2': 'Name of the mother of the holder', 'a3': 'Name of the customer', 'a4': 'Name of the subscriber'})['customerName']
    assert answer['source_field'] == '' and answer['check'] and len(answer['candidates']) == 3
    assert [one['score'] for one in answer['candidates']] == sorted((one['score'] for one in answer['candidates']), reverse=True) and all(one['words'] for one in answer['candidates'])


def test_everything_else_comes_first():
    asked_for = {'direction': 'REQUEST', 'source': {'payload': SOURCE}, 'target': {'payload': {'coin': 'UGX'}}, 'descriptions': {'coin': 'Currency of the payment'}}
    assert rows(**asked_for, mappings={'coin': 'transactionId'})['coin']['reason'] == 'Explicit mapping'
    learned = generate(TransformationChatRequest(**asked_for), {'coin': 'msisdn'})['mappings'][0]
    assert (learned['source_field'], learned['confidence']) == ('msisdn', 1.0)
    assert rows(**asked_for, use_meaning=False)['coin']['source_field'] == ''


# ---------------------------------------------------------------- learning

def test_approvals_teach_words_and_stop_when_they_are_replaced():
    target, ours = one('zumi', '', 'x'), {'msisdn': one('msisdn', '', '0788000000'), 'billerCode': one('billerCode', '', 'B')}
    assert not base().best(target, ours).accepted
    space = Space([([('zumi', 'billerCode')], ['billerCode', 'msisdn'])])
    assert space.best(target, ours).name == 'billerCode' and space.best(target, ours).score > base().best(target, ours).score + .3
    assert Space().version == base().version != space.version


def test_the_space_is_rebuilt_after_an_approval_and_after_a_rejection(client, db):
    def saved(status):
        return Item(knowledge_type='TRANSFORMATION_PATTERN', key='zumi-shape', value={'mappings': {'zumi': 'billerCode'}}, confidence=1, scope='USER', user_id=4242, source='user-feedback', metadata_json={'status': status, 'source_paths': ['billerCode', 'msisdn']})
    known = lambda: 'zumi' in field_learning.current_model(4242, db).space.means
    assert not known()
    item = saved('approved')
    db.add(item)
    db.commit()
    assert known()
    item.metadata_json = {**item.metadata_json, 'status': 'rejected'}
    db.commit()
    assert not known()
    # A standard API that somebody saves counts too.
    before = field_learning.current_model(4242, db).space
    db.add(Item(knowledge_type=presets.KIND, key='mine', value={'name': 'Mine', 'keywords': '', 'request': {'quibbleNo': '1'}, 'response': {'st': True}, 'status': {'field': 'st', 'success': True, 'failure': False}}, confidence=1, scope='USER', user_id=4242, source='user', metadata_json={}))
    db.commit()
    assert field_learning.current_model(4242, db).space is not before


def test_nothing_is_read_from_outside():
    import inspect
    text = inspect.getsource(semantic)
    assert not any(word in text for word in ('requests', 'httpx', 'urllib', 'open(', 'torch', 'transformers', 'http://', 'https://'))
