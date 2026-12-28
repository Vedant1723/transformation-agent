"""Documents seldom call a field what it is: “Number under the lamp”, “Anything that you never send twice”. What is meant has to be understood."""
import pytest

from app.transformations import field_sense, purpose
from app.transformations.meaning import words

# Written apart from the sentences that the reader learned from.
SAID = [('request', 'x', said, part) for said, part in [
    ('Settlement account of the MNO held with the bank. It is shared during onboarding.', 'caller'), ('Account to be credited with the proceeds', 'account'), ('Chosen by the caller, unique', 'reference'), ('System trace audit number, six digits, changes with each message', 'reference'),
    ('The number the customer keys in, from his bill or meter', 'account'), ('Wallet that is debited, 12 digits', 'phone'), ('Sort code of the bank of the beneficiary', 'bank'), ('Name of the person who sends the money', 'customer name'), ('Month that the contribution is for', 'other date'),
    ('Text shown on the statement of the customer', 'note'), ('Number of the national ID', 'identity'), ('Where the final result is posted to', 'link'), ('Phone he dialled from', 'phone'), ('Compte du client à créditer', 'account'), ('Conta que recebe o dinheiro', 'account')]] + \
    [('response', 'x', said, part) for said, part in [
        ('Explanation of the code', 'result text'), ('Reason of a rejection', 'error text'), ('Reference of the core banking system', 'partner reference'), ('What is owed, as text', 'amount due'), ('A active, D dormant, C closed', 'account state'), ('20 digit code to key into the meter', 'token'), ('Registered owner', 'customer name')]]


@pytest.mark.parametrize('side, name, said, part', SAID)
def test_a_sentence_says_what_a_field_is(side, name, said, part):
    assert field_sense.of((name,), {'description': said}, '', side).part == part


@pytest.mark.parametrize('name, wanted', [('TrnAmt', ('transaction', 'amount')), ('CrAcct', ('credit', 'account')), ('RspTxt', ('response', 'text')), ('acctSts', ('account', 'status')), ('acctNm', ('account', 'name')), ('driver', ('driver',)), ('creation', ('creation',))])
def test_the_short_names_of_banks(name, wanted):
    assert words(name) == wanted


@pytest.mark.parametrize('said, wanted', [('01 Airtel, 02 MTN, 03 Cash office', {'01': 'Airtel', '02': 'MTN', '03': 'Cash office'}), ('Airtel Money or MTN MoMo', {'Airtel Money': '', 'MTN MoMo': ''})])
def test_operators_in_a_list(said, wanted):
    assert field_sense.codes(said) == wanted


@pytest.mark.parametrize('said, wanted', [('Says whether an account can receive money.', 'AccountStatus'), ('Tells whether the account of a saver may be credited.', 'AccountStatus'), ('Enrols a mobile money customer as a saver.', 'CreateAccount')])
def test_what_an_api_does(said, wanted):
    assert set(purpose.says(said)[0]) == {wanted}


def test_a_value_that_others_are_put_together_to():
    from app.transformations import understanding
    values = {'acc': '7001', 'ref': 'MP2300001', 'details': '7001/MP2300001', 'text': 'Payment for 7001', 'code': '7001X', 'when': '2023'}
    rows = {'acc': {'source_field': 'account.number'}, 'ref': {'source_field': 'txn.ref'}, 'details': {'source_field': ''}, 'text': {'source_field': ''}, 'code': {'source_field': ''}, 'when': {'source_field': ''}}
    assert understanding._put_together(rows, {}, values, (), {}) == {'details': ('@text:{account.number}/{txn.ref}', True), 'text': ('@text:Payment for {account.number}', False)}


def test_one_payment_is_one_entry():
    from app.transformations import understanding
    values = {'count': 1, 'entries.0.seq': 1, 'entries.0.amount': 5}
    senses = understanding.read([{'path': 'count', 'description': 'Number of entries'}, {'path': 'entries.0.seq', 'description': 'Position in the batch, from 1'}], values)
    assert [understanding._counted(name, senses[name], values) for name in values] == [1, 1, None]
