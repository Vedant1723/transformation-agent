"""Which of our five APIs a partner's API is: by what the document says it does, and only without that by its name, address and fields."""
import pytest

from app.transformations import purpose
from app.transformations.document_plan import understand
from app.transformations.purpose import ACCOUNT_STATUS, CREATE, LOOKUP, OTHER, PAY, TXN_STATUS, UNDO


def judged(name, about='', method='POST', url='', request=None, response=None):
    side = lambda payload: payload and {'format': 'JSON', 'payload': payload}
    return understand({'name': name, 'method': method, 'url': url, 'text': [name, about], 'request': side(request), 'response': side(response)})


# The names say nothing on purpose, or something else: the description decides.
SAID = [
    (LOOKUP, 'Returns the name of the customer who owns the meter and what he owes.'),
    (LOOKUP, 'Lists the bouquets that can be sold to a subscriber, with their prices.'),
    (LOOKUP, 'Gives the balance of the customer before the payment is made.'),
    (LOOKUP, 'Calculates what a transfer would cost.'),
    (LOOKUP, 'Rechercher un abonné par son numéro de compteur.'),
    (LOOKUP, 'Consulta os dados do cliente pelo número do contador.'),
    (LOOKUP, 'Huduma hii hutafuta taarifa za mteja kwa namba ya mita.'),
    (PAY, 'Posts the payment of a bill to the billing system.'),
    (PAY, 'Notifies the school that the fees of a student have been paid.'),
    (PAY, 'Sells airtime: tops up the phone number with the given amount.'),
    (PAY, 'Enregistre le paiement d’une facture.'),
    (PAY, 'Regista o pagamento de uma factura.'),
    (PAY, 'Validates the account and posts the payment in one step.'),
    (CREATE, 'Registers a new customer and gives back his number.'),
    (CREATE, 'Opens a savings account for a member.'),
    (CREATE, 'Permet de créer un compte pour un nouveau client.'),
    (TXN_STATUS, 'Tells whether a payment was received, for example after a timeout.'),
    (TXN_STATUS, 'Returns the final status of a transaction.'),
    (TXN_STATUS, 'Permet de vérifier le statut d’une transaction.'),
    (ACCOUNT_STATUS, 'Checks whether the account of a customer is active or blocked.'),
    (ACCOUNT_STATUS, 'Returns the status of a subscriber account.'),
    (UNDO, 'Reverses a payment that was made by mistake.'),
    (UNDO, 'Cancels a transaction of the same day.'),
    (OTHER, 'Returns the access token that every other call needs.'),
    (OTHER, 'Changes the PIN of the customer.'),
    (OTHER, 'Checks that the service is up.'),
]


@pytest.mark.parametrize('expected, about', SAID, ids=[about[:40] for _, about in SAID])
def test_the_description_decides(expected, about):
    found = judged('Service 7', about)
    assert (found['purpose'], found['basis']) == (expected, ['description'])


# (ours, name, method, address, request, response): no description at all.
UNSAID = [
    (LOOKUP, 'getCustomerDetails', 'POST', '', {'accountNumber': '7781'}, {'customerName': 'Asha Rao', 'amountDue': 120}),
    (LOOKUP, 'Rechercher Abonné', 'POST', '', {'numeroAbonne': '7781'}, {'nomClient': 'Asha Rao'}),
    (LOOKUP, 'bill_presentment', 'GET', 'https://x.example/bills/{billNumber}', {'billNumber': ''}, {'amountDue': 120}),
    (PAY, 'PostPayment', 'POST', '', {'reference': 'T1', 'accountNumber': '7781', 'amount': 120}, {'receiptNumber': 'R1'}),
    (PAY, 'SVC_002', 'POST', 'https://x.example/ws', {'txnRef': 'T1', 'meterNumber': '7781', 'amount': 120, 'currency': 'KES'}, {'token': '1234'}),
    (CREATE, 'openAccount', 'POST', 'https://x.example/accounts', {'firstName': 'Asha', 'lastName': 'Rao', 'dateOfBirth': '1990-01-01'}, {'accountNumber': '7781'}),
    (TXN_STATUS, 'queryTransactionStatus', 'POST', '', {'transactionId': 'T1'}, {'status': 'COMPLETED'}),
    (TXN_STATUS, 'requery', 'GET', 'https://x.example/payments/{id}', {'id': ''}, {'paymentStatus': 'PAID', 'receiptNumber': 'R1'}),
    (ACCOUNT_STATUS, 'checkaccountstatus', 'POST', '', {'accountNumber': '7781'}, {'accountStatus': 'ACTIVE'}),
    (UNDO, 'reversePayment', 'POST', 'https://x.example/payments/reverse', {'transactionId': 'T1', 'amount': 120}, None),
    (OTHER, 'generateToken', 'POST', 'https://x.example/oauth/token', {'username': 'u', 'password': 'p'}, {'access_token': 'x', 'expires_in': 3600}),
    (OTHER, 'updateCustomerAddress', 'PUT', '', {'customerId': '1', 'address': 'Plot 1'}, None),
    (OTHER, 'Payment Callback', 'POST', '', {'transactionId': 'T1', 'amount': 5}, None),
    (OTHER, 'Mark Notification Read', 'PATCH', 'https://x.example/notifications/{id}/read', None, None),
    # Nothing here says what it does, and guessing would be wrong half of the time.
    (None, 'Service 7', 'POST', 'https://x.example/ws', {'a': '1', 'b': '2'}, {'c': '3'}),
    (None, 'Send Bulk Notification', 'POST', 'https://x.example/notifications/bulk', {'title': 'Hello', 'text': 'x'}, None),
    (None, 'Create Support Ticket', 'POST', 'https://x.example/support/tickets', {'subject': 'Help', 'message': 'It does not work'}, None),
]


@pytest.mark.parametrize('expected, name, method, url, request_, response', UNSAID, ids=[one[1] for one in UNSAID])
def test_name_fields_and_address_together(expected, name, method, url, request_, response):
    found = judged(name, '', method, url, request_, response)
    assert found['purpose'] == expected
    assert 'description' not in found['basis'] or name == 'Payment Callback'


@pytest.mark.parametrize('expected, name, about, method', [
    # An API that takes something away is none of ours, whatever else its text says.
    (OTHER, 'Remove Payee', 'Returns 409 if the account of the payee has payments.', 'DELETE'),
    (UNDO, 'Payment', 'Takes the payment back.', 'DELETE'),
    # What is only read pays nothing.
    (TXN_STATUS, 'Get all payments', 'Payments of the last month, page by page.', 'GET'),
    (TXN_STATUS, 'Daily contributions', 'Contributions of each day for the chart.', 'GET'),
    (LOOKUP, 'Channel breakdown', 'Total contributions by payment channel.', 'GET'),
    # Money that goes back is no payment to the partner, and who logs in is no customer that is looked up.
    (UNDO, 'Refund a payment', 'Sends money back to the payer.', 'POST'),
    (OTHER, 'Login', 'Checks the username and gives back the details of the user.', 'POST'),
    (OTHER, 'Subscription', 'This endpoint toggles a subscription status.', 'PUT'),
])
def test_the_method_and_a_clear_name_limit_what_the_text_can_mean(expected, name, about, method):
    assert judged(name, about, method)['purpose'] == expected


def test_a_get_with_an_amount_pays():
    """Some old gateways take payments in the address."""
    found = judged('Pay', 'Pays a bill.', 'GET', 'https://x.example/pay?account={account}&amount={amount}&ref={ref}', {'account': '', 'amount': '', 'ref': ''})
    assert found['purpose'] == PAY


def test_what_only_looks_likely_is_a_suggestion():
    found = judged('Loan Service', '', 'POST', '', {'accountNumber': '7781'}, {'code': '0'})
    assert (found['purpose'], found['category'], found['suggestion']) == (None, 'UNCERTAIN', LOOKUP)


@pytest.mark.parametrize('name, words', [('getAccountStatus', ['get', 'account', 'status']), ('querysubscriberstate', ['query', 'subscriber', 'state']), ('requesttopay', ['request', 'pay']),
                                         ('Statut du compte', ['status', 'account']), ('ConsultaCliente', ['query', 'customer']), ('unregister_customer', ['unregister', 'customer'])])
def test_names_are_read_in_words(name, words):
    assert purpose.name_words(name) == words
