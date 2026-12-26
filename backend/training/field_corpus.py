"""How partners describe the fields of their messages: what our own field reader is trained with (train_field_reader.py).

One block for each thing that a field can be. A line is a sentence as documents write it, {slots} stand for the words that can change, and what
stands after "names:" is how partners call such a field. Everything here was written for this purpose: no partner's document is in it.
"""

SLOTS = {
    # Who is who. In a partner's document "you" is us, and "we" is the partner.
    'payer': 'customer|customer|payer|subscriber|client|person who pays|person paying|user|sender|buyer|paying customer|end user|consumer|depositor|initiator|member|account holder|wallet holder|paying party|payor|remitter|person who made the payment',
    'whom': 'customer|customer|subscriber|consumer|client|member|student|pupil|learner|patient|tenant|taxpayer|policy holder|policyholder|borrower|insured person|farmer|passenger|player|donor|resident|owner|house owner|employee|citizen|applicant|household|guest|property owner|account holder|user|beneficiary',
    'receiver': 'receiver|recipient|beneficiary|person who receives it|person who gets the airtime|person to be credited|payee|friend|person getting the bundle|receiving party|destination|line that is topped up|person the money is sent to',
    'us': 'partner|client|caller|operator|mobile operator|mobile money operator|MNO|telco|bank|aggregator|merchant|third party|channel partner|vendor|sender|originator|wallet provider|PSP|integrator|calling system|client application|paying institution|agent system|payment provider|gateway|acquirer|collecting agent|financial institution|bank or operator',
    'them': 'biller|provider|utility|company|school|authority|our system|the core system|the billing system|the server|the platform|BRAND|BRAND|BRAND|the insurer|the council|the merchant|the back office|the host',
    'our_them': 'our|the system|the server|BRAND|the biller|the provider|the platform|the utility|the authority|the core banking system',
    # What it is about.
    'phone': 'phone number|phone number|mobile number|MSISDN|msisdn|telephone number|mobile phone number|cell number|cellphone number|contact number|mobile no|phone|mobile|telephone|phone no.|tel no|mobile money number|wallet number|Airtel Money number|GSM number|mobile wallet number|cell phone|handset number',
    'payment': 'payment|transaction|purchase|collection|deposit|transfer|bill payment|request|contribution|repayment|top up|topup|vend|sale|operation|remittance|debit|receipt of money|settlement',
    'thing': 'meter|electricity meter|water meter|prepaid meter|smart card|smartcard|decoder|IUC|policy|insurance policy|loan|loan account|contract|card|fuel card|membership|student|admission|registration|property|plot|house|stand|vehicle|solar kit|device|connection|installation|water connection|line|licence|bill|invoice|booking|order|ticket|savings account|account|customer account|subscription|plate',
    'unique': 'unique|unique|distinct|globally unique|system generated|unique and never repeated',
    'number': 'number|number|no.|id|ID|identifier|code|reference|ref',
    'id': 'id|ID|identifier|reference|reference number|ref|number|key|transaction id|code',
    'amount': 'amount|amount|sum|value|money|total amount|transaction amount|sum of money|payment amount',
    'date': 'date|date and time|time|timestamp|datetime|date/time|moment|day|day and time|time stamp',
    'format': 'yyyy-MM-dd|yyyyMMddHHmmss|dd/MM/yyyy|yyyy-MM-dd HH:mm:ss|ISO 8601|YYYY-MM-DD|dd-MM-yyyy|yyyy-MM-ddTHH:mm:ss|DDMMYYYY|epoch milliseconds|Unix time|ddMMyyyy HHmmss|yyyy/MM/dd',
    'answer': 'response|result|reply|answer|request|call|operation|transaction|processing',
    'lookup': 'lookup|validation|enquiry|inquiry|verification|query|quote|quotation|preview|previous step|account check|validate call|earlier call|Get Packages|name enquiry|bill query|session call',
    'package': 'package|bundle|data bundle|bouquet|plan|tariff|subscription plan|product|offer|airtime product|service package|channel package|cover|fund|class of travel|ticket type',
    'ccy': 'KES|UGX|TZS|RWF|ZMW|NGN|MWK|USD|XAF|CDF|XOF|GHS|MZN|MGA|SCR',
    'country': 'Kenya|Uganda|Tanzania|Rwanda|Zambia|Nigeria|Malawi|Chad|Niger|Gabon|Madagascar|Congo',
    'inst': 'school|company|hospital|institution|organisation|utility|shop|university|college|church|council|authority|clinic|business|ministry|department|merchant|biller|supplier|service provider|bank|insurer|fund|landlord|estate|outlet',
    'n': '10|12|15|20|25|30|32|36|40|50|64|100|255',
}

# What stands before and behind a description without changing what the field is.
BEFORE = ['', '', '', '', '', '', 'The ', 'The ', 'This is the ', 'Contains the ', 'Specifies the ', 'Indicates the ', 'Holds the ', 'Represents the ', 'Provide the ', 'Enter the ', 'Pass the ', 'Denotes the ', 'Must contain the ', 'Should be the ', 'Carries the ', 'Mandatory. ', 'Required. ', 'Optional. ', 'Your ']
BEHIND = ['', '', '', '', '', '', '', '', '.', '.', ' (mandatory)', ' (optional)', '. Maximum {n} characters.', '. Mandatory.', '. Optional.', '. This field is required.', '. Must not be empty.', ' as a string', '. Max length {n}', ', up to {n} characters', '. Alphanumeric.', '. Cannot be null.',
          '. Leave it empty when it is not known.', '. It is validated.', ', if available', '. Case sensitive.', '. Used for reconciliation.', '. Digits only.', ' (string)', ' - required', '. See the table below.', '. Shown on the receipt.', ' as sent by the {us}', ', exactly as printed', '. No spaces.']

FIELDS = r"""
[phone]
{phone} of the {payer}
{payer} {phone}
{payer}'s {phone}
{phone} that pays
{phone} that paid
{phone} that is charged
{phone} that will be debited
{phone} which made the payment
{phone} from which the money was sent
{phone} from which the payment was made
{phone} the payment came from
{phone} used for the payment
{phone} used to pay
{phone} that started the {payment}
{phone} initiating the {payment}
{phone} to be charged
{phone} to be debited
{phone} in international format
{phone} in the format 2547XXXXXXXX
{phone} with country code
{phone} without the leading zero
{phone} including the country code, without +
{phone}, nine digits
{phone}
{phone} of the person who pays
{phone} of the one who paid
{phone} of the depositor
{phone} for the SMS receipt
{phone} for notifications
{phone} to which the confirmation SMS is sent
{phone} that receives the SMS with the token
{phone} registered for mobile money
{phone} linked to the wallet
{phone} of the wallet
{phone} of the caller
{phone} of the person who asks
Number of the phone that paid
Number of the wallet that was debited
Local number of the {payer}, without dialling code
Source {phone}
Debit party {phone}
Who paid, as a {phone}
Digits of the {phone} after the country code
Contact of the {payer}
Contact {phone}
Numéro de téléphone du client
Numéro de téléphone du payeur
Téléphone du client au format international
Téléphone de la personne qui paie
MSISDN du client
Numéro mobile du client
Numéro de l'abonné mobile money
Numéro qui a payé
Numéro du compte mobile money débité
Número de telefone do cliente
Telefone do cliente
Telefone de quem pagou
Número de telemóvel do pagador
Número do telemóvel que pagou
MSISDN do cliente
{phone} on which the customer is registered
{phone} the money came from
Payer mobile, country code first
Payer cell
Cust phone no
Subscriber's line
Line that paid
Line of the customer
Who pays: {phone}
Customer's handset
{phone} we should notify
{phone} of the wallet that is debited
Number of the wallet, country code first
Number of the player's phone
Wallet that is debited
Wallet of the payer
Sender's wallet
Local format, 10 digits
E.164 without +
Digits only, country code first
Format 2557XXXXXXXX
The {phone} of the {payer}. It is also the account number
{phone} of the {payer}, which is the customer id at BRAND
{phone} (MSISDN) of the {payer}
{phone} in E.164
Mobile no. of customer
Tel. no of depositor
Numéro de téléphone du client avec indicatif, sans +
Numéro du portefeuille débité
Número da carteira que pagou
Mobile number of the customer making the payment
Mobile number of the customer that paid, in international format
Mobile number validated according to E.164
Payer's cell phone number, 255XXXXXXXXX
Numéro de téléphone du payeur, au format 243XXXXXXXXX
The party number, a mobile number for MSISDN
Number of the party that pays, for example an MSISDN
{phone} to which messages are sent
{phone} to send messages to
{phone} for text messages
{phone} of the {payer} for the receipt
{phone} on which the {payer} is reached
{phone} to contact the {payer}
{phone} of the wallet to debit
Country code, area code and number
Area code and number, digits only
{phone} of the {whom} for messages
names: msisdn phone phoneNumber mobile mobileNumber mobile_no customerPhone customer_msisdn payerPhone payer_mobile senderMsisdn tel telephone cellNumber contactNumber contact PhoneNo MSISDN paidBy payer from source_msisdn debitMsisdn walletNumber wallet numeroTelephone telefone telephoneClient PyrCellNum notifyPhone smsNumber subscriberMsisdn customerMobile initiator requestedBy localNumber gsm cell momoNumber momo_number partyIdentifier payerPartyId mob MOB PH ph CELLNO custTel PyrCellNum tel_payeur payer.partyId partyId

[receiver phone]
{phone} of the {receiver}
{receiver} {phone}
{receiver}'s {phone}
{phone} that gets the {package}
{phone} that gets the airtime
{phone} that receives the {package}
{phone} to recharge
{phone} to top up
{phone} to be credited
{phone} to load
{phone} to be topped up
{phone} that the {package} is bought for
{phone} to which the {package} is sent
{phone} where the airtime goes
{phone} which is to be recharged
Destination {phone}
Credit party {phone}
Line that gets the {package}
Line to be recharged
Number to recharge
Number to top up
Number that gets the airtime
Numéro à recharger
Numéro de téléphone du bénéficiaire
Téléphone du bénéficiaire
Número a recarregar
Telefone do beneficiário
{phone} the airtime is for
{phone} the voucher is sent to
Airtime is loaded on this {phone}
Line for which the data is bought
Whose line is recharged
{phone} of the person who gets the money
{phone} of the payee
{phone} of the friend
{phone} of the credit side
{phone} of the wallet to credit
{phone} on the receiving side
{phone} that will be topped up
names: beneficiary beneficiaryMsisdn receiver recipientPhone receiverMsisdn destination destinationNumber to targetMsisdn target topupNumber creditMsisdn benefMobile rechargeNumber line dest_msisdn recipient

[account]
{thing} number
{thing} number of the {whom}
Number of the {thing}
Number of the {thing} of the {whom}
{whom}'s {thing} number
{whom} {number}
{whom} number
{whom}'s account number
{whom}'s account number with {them}
Account number
Account number of the {whom}
Account number of the {whom} at {them}
Account number that the {whom} typed
Account number to check
Account number to validate
Account number to be credited
Account number to be paid
Account that is paid
Account to credit
Account to which the {payment} belongs
Account the money goes to
Account of the {whom} at the biller
Account the bill belongs to
Customer reference
Customer reference number
Customer number printed on the bill
Customer number
Customer account
Customer id
{number} that identifies the {whom}
{number} that identifies the {whom} at {them}
{number} by which {them} knows the {whom}
{number} which the {whom} enters
{number} entered by the customer
{number} typed by the customer
{number} printed on the {thing}
{number} printed on the bill
{number} on the {thing}
{number} of the {thing}
Serial number of the {thing}
Registration number of the {whom}
Membership number
Membership number of the {whom}
Control number
Control number of the bill
Control number that is paid
Bill number
Bill number that is being paid
Bill reference
Bill to be paid
Invoice that is paid
Invoice number
Invoice number that is paid
Payment registration number
Payment registration number issued by the authority
PRN issued to the taxpayer
Tax identification number of the taxpayer
Policy that the premium is for
Policy that is paid for
Loan that is repaid
Loan that the repayment is for
Loan account of the borrower
Card that is topped up
Card to load
Order that is paid
Order that is paid for
Booking that is paid
Booking reference of the {whom}
{thing} that is paid for
{thing} that the {payment} is for
{thing} to be credited
{thing} to be recharged
{thing} to renew
{thing} the customer wants to pay for
Which {thing} is paid
Which customer is paid for
Who the payment is for
Who the payment is made for
Whose account is credited
Plate number of the vehicle
Unique number of the {whom} at {them}
Unique identifier of the {whom}
Unique identifier of the {thing}
Identifier of the {whom}
Identification of the {thing}
Id of the {whom}
Code of the {whom}
Employer number at the fund
Index number of the candidate
Pay reference of the customer
Reference that the customer enters
Reference given to the customer by {them}
Reference on the bill
Reference of the bill
Destination account
Beneficiary account number
Receiving account
Till or account number to pay
Numéro de compteur
Numéro du compteur
Numéro de client
Numéro du client
Numéro d'abonné
Numéro de l'abonné
Numéro de contrat
Numéro du contrat du client
Numéro de police
Numéro de facture
Numéro de la facture à payer
Référence client
Référence du client chez {them}
Référence de la facture
Identifiant du client
Identifiant de l'élève
Matricule de l'étudiant
Numéro de carte de l'abonné
Compte du client à créditer
Número do contador
Número do cliente
Número do cliente na factura
Número da conta do cliente
Número da factura
Número do contrato
Referência do cliente
Número da apólice
Matrícula do estudante
Conta do cliente a creditar
Acct no
Acct number of cust
Cust ID
Cust ref no
Customer's ID in our books
Id of the customer in the billing system
Key of the customer
Customer account in the ledger
Customer key
Account, as printed on the invoice
Account at the bank
Account number at the bank
Mortgage account number
Loan no.
Bill that is settled
Bill being settled
The bill the customer wants to pay
Meter to be credited
Meter to vend for
Decoder to renew
Vehicle that is parked
Number plate of the vehicle
Number plate
Registration plate
Licence plate of the car
Code of the tenant
Code of the farmer
Plot the rate is paid for
Stand number of the property
Unit or house number of the tenant
Person the payment is for
Child the fees are paid for
Learner number
Exam number of the candidate
Number under which the member is registered
Number on the customer card
Number that is printed on the cylinder card
Number that you find on the bill
Number that the customer reads from the {thing}
What the customer types to identify himself
Value that the customer entered as reference
Text that the customer enters as account
Customer number that is printed on the {thing}
{whom} no.
{whom}'s ID
{thing} serial
{thing} ref
Identification assigned by an institution to identify an account
Identification of the account of the customer
Unambiguous identification of the account to which a credit entry is made
Unambiguous identification of the account of the debtor
Account identification, for example an IBAN
IBAN of the account
IBAN
Payment code of the student
Payment code of the pupil, given on the pay slip
The unique ten digit payment code of the student
Payment code that the school gave to the student
Code that the customer was given to pay with
Number that the customer pays with
{thing} code of the {whom}
Employer number
Employer number at the fund
Employee number
Payroll number of the member
Utility reference, like a meter number, a smart card number or an account
Reference like a meter number or an account
Account number for which the customer is making the payment
Account number of the customer with the biller
Customer's reference number with us
Customer reference number at the corporation
The unique identifier of the customer at the biller
Customer control number
Customer control number for the bill
Control number presented by the payer
Registration number presented by the taxpayer
Payment registration number presented by the taxpayer
Number shown on the demand note
Demand note that is paid
Assessment that is paid
Declaration that the duty is paid for
Number of the declaration
Référence de l'abonné figurant sur la facture
Référence client figurant sur la facture
Phone number, meter number, or smartcard number
Phone number, meter number or account number of the customer
Meter number, phone number or account number
Customer identifier, e.g. phone number or meter number
Card or account number
Account number or phone number that is credited
Id of the {whom} who pays
Id of the {whom} who makes this payment
Id of the {whom} for this payment
Id of the account to get the bills for
Id of the account that is asked about
Account for which the payments are wanted
The account that is looked up
Code of the account holder
Code of the holder of the account
{whom} that the bills belong to
IBAN of the {whom}
Number the {whom} is known by
Unique code of the {whom}
Account to look at
Account that the document belongs to
Number printed on the front of the {thing}
Number printed on the label of the {thing}
Number on the side of the {thing}
Number shown on the display of the {thing}
Number engraved on the {thing}
Digits on the face of the {thing}
Number on the sticker of the {thing}
Id of the customer in your system
Unique id of the user in your system
Id for the account
ID único do cliente no seu sistema
Identifiant unique du client dans votre système
names: account accountNumber accountNo acctNo account_id customerNumber customer_no customerId customerRef customerReference custRef meterNumber meterNo meter smartcard smartCardNumber iuc decoderNo policyNumber policyNo studentNumber studentId regNo registrationNumber admissionNo memberNo membershipNumber loanAccount loanId loanNo contractNo cardNumber billNumber billRef invoiceNo invoiceNumber controlNumber control_no PRN prn tin plateNumber plotNumber serialNumber propertyId consumerNo subscriberNo subscriberId reference referenceNumber payRef orderId order.id bookingRef BillCtrNum accountReference AccountNo farmerCode employerNo numeroCompteur numeroClient numAbonne refClient codeClient contrat numeroFacture numeroContador numeroCliente conta referencia clientNumber destinationAccount creditAccount toAccount houseNo standNo utilityref vehicleReg patientId playerId userId identifier cust CUSTNO ACNO acno meterSerial MeterSerial plate numAbonne loan policy student billRef BILLNO acc a/c accno tenant_code advice.customer customer partyIdentifier utilityAccount consumer hhid CreditorAccount.Identification DebtorAccount.Identification iban beneficiaryAccountNumber BillRefNumber PayCtrNum paymentCode employerNo utilityref utilityAccount custRef ref_abonne strPRN customerCode billersCode customerIdentifier param1

[amount]
{amount}
{amount} paid
{amount} paid by the {payer}
{amount} that was paid
{amount} that is paid
{amount} that the {payer} paid
{amount} that the {payer} pays
{amount} to pay
{amount} to be paid by the {payer}
{amount} to be charged
{amount} to collect
{amount} to be collected from the {payer}
{amount} to deposit
{amount} to be credited
{amount} to credit
{amount} to transfer
{amount} to load on the {thing}
{amount} to top up
{amount} of the {payment}
{amount} of the {payment} in {ccy}
{amount} of the payment, as a whole number
{amount} received
{amount} received from the {payer}
{amount} tendered
{amount} collected
{amount} that was collected
{amount} debited from the {payer}
{amount} in cents
{amount} in the smallest unit of the currency
{amount} in minor units
{amount} in the local currency
{amount} in the local currency, without decimals
{amount} with two decimals
{amount} with 2 decimal places
{amount} in whole shillings
{amount} in {ccy}
{amount}, without decimals
{amount}, no commas
{amount} multiplied by 100
{amount} being repaid
{amount} that was repaid
{amount} of the premium
{amount} of the contribution
{amount} of airtime
Premium that was paid
Premium that is paid
Contribution of the member
Price that the customer pays
Price paid
Price of the {package}
Price of the ticket
How much the customer paid
How much is paid
How much to charge
How much was collected
What the customer paid
What the customer pays, in cents
Money that was paid
Money received from the customer
Face value of the airtime
Value of the {payment}
Value of the airtime
Montant
Montant payé
Montant payé par le client
Montant du paiement
Montant de la transaction
Montant à payer
Montant versé
Montant en francs, sans décimales
Montant en centimes
Prix du forfait
Somme versée par le client
Valor
Valor pago
Valor do pagamento
Valor pago pelo cliente
Valor em meticais
Valor a pagar pelo cliente
Montante do pagamento
Montante pago
Tendered amount
Tender amount in {ccy}
Txn amt
Amt paid
Amt in {ccy}
Pymt amount
Payment amount
Stake
Stake of the player
Stake that is paid
Fare
Fare that was paid
Rent that was paid
Donation
Offering of the member
Value to be loaded
Value that is credited
How much money moves
Decimal as a string
Amount, two decimals, no separators
Amount with a decimal point and two decimals
Amount in pesewas, i.e. GHS 1.00 is sent as 100
Tendered amount in thebe (1 pula = 100 thebe)
Amount in kobo
Amount in cents, 10.50 is sent as 1050
Amount in minor units, zero filled
Money that the {payer} handed over
Settled amount
Amount that is settled
Amount to settle
Sum paid, tax included
Montant TTC payé par le client
Valor entregue pelo cliente
A number of monetary units specified in an active currency
Amount of money to be moved between the debtor and creditor, before deduction of charges
Amount of money to be moved between the debtor and the creditor
Amount of money, as a decimal in a string
Amount in the smallest currency unit
Amount is accepted in the smallest currency unit
Total amount to be charged to the {payer}
Total amount the customer has to be debited
{amount} in local money
Money that is sent
Money that is spent
How much money is moved
{amount} for the {payment}
Exact {amount}
{amount} as a positive number
Value of the {payment} in the currency above
{amount} as an integer
names: amount amt paidAmount amountPaid txnAmount transactionAmount total value price premium sum paymentAmount amount_paid trxAmount TrxAmt installmentAmount contribution topUpAmount depositAmount money principal montant montantPaye valor valorPago montante collectionAmount tenderedAmount minorUnits amountInCents units_value faceValue requestedAmount debitAmount fare rent AMT TenderAmount stake settleAmount montantTTC charge amount.amount amtPaid txnAmt pymtAmt fareAmount advice.amount valueAmount InstructedAmount.Amount instructedAmount money.amount

[amount due]
{amount} due
{amount} that is due
{amount} due today
{amount} that is due today
{amount} due for payment
{amount} that the {whom} has to pay
{amount} that the {whom} must pay
{amount} the {whom} should pay
{amount} the {whom} owes
{amount} the {whom} still owes
{amount} owed
{amount} owed by the {whom}
{amount} still open
{amount} still to be paid
{amount} that is still open
{amount} outstanding
{amount} payable
{amount} to be paid
{amount} to settle the bill
{amount} of the open bill
{amount} of the bill
{amount} of the invoice
{amount} of the unpaid bills
Outstanding balance
Outstanding balance of the {whom}
Outstanding amount
Outstanding debt
Unpaid balance
Unpaid amount
Balance due
Balance to pay
Balance that is due
Balance that the {whom} has to pay
Balance of the bill
Balance on the account that must be paid
Balance outstanding on the {thing}
Open balance
Open amount of the bill
Total due
Total due on the account
Total of the open bills
Total of all unpaid bills
Total outstanding
Total arrears
Sum of all open bills
Sum of the open invoices
Sum that is owed
Arrears of the {whom}
Arrears
Debt of the {whom}
What the {whom} owes
What the {whom} still owes
What the {whom} has to pay
What is due
What is owed, in cents
How much the {whom} owes
How much is due
How much must be paid
Fees that are due
Fee balance of the student
School fees outstanding
Next instalment that is due
Next premium due
Premium that is due
Rent due
Tax payable
Montant dû
Montant à payer par le client
Montant de la facture
Montant restant à payer
Montant impayé
Solde à payer
Solde dû
Reste à payer
Total des factures impayées
Dette du client
Valor em dívida
Valor a pagar
Valor da factura
Montante em dívida
Saldo devedor
Total em dívida
Everything that is still to be repaid
Everything that is still open
Amount to pay in full
Amount to pay
Amount to settle in full
Full amount that is due
Amount needed to clear the account
Amount to clear the debt
Due amt
Amt due
Bill amt
O/S balance
What it costs to renew
What must be paid to renew
How much the customer still has to pay
Outstanding fees
Outstanding rent
Unpaid premium
Balance the customer should pay before the due date
Statement balance
Total owed by the customer
Montant total à régler
Fees that the student has not paid
Fees that are not paid yet
What has not been paid yet
Fees outstanding for the student
Contribution that is payable for the month
Contribution and penalty together
Amount payable for the {thing}
Amount payable
Tax that has to be paid
Duty that has to be paid
Total payable
Premium payable
Debt that is still open
{amount} of the open bill after discounts
{amount} still owed in total
{amount} for the next bill
names: amountDue dueAmount outstanding outstandingBalance balance balanceDue totalDue amountOwed due billAmount invoiceAmount arrears payable totalOutstanding openAmount debt feesDue premiumDue nextInstallment BalanceDue amount_due montantDu montantAPayer solde soldeDu resteAPayer valorDivida valorAPagar divida order.balance openBalance unpaid totalAmount BillAmt statementBalance loan.totalOutstanding outstandingAmt osBalance dueAmt amountToPay toPay payableAmount totalToPay renewalAmount outstandingFees total_due total_contribution amountPayable payable_amount feesBalance

[fee]
Fee of the {us}
Fee
Fee charged to the {payer}
Fee of the {payment}
Fees charged
Service fee
Service charge
Transaction fee
Transaction charges
Convenience fee
Commission
Commission of the {us}
Commission of the agent
Charge for the service
Charges on top of the amount
Cost of the transaction
Levy
Excise duty on the fee
Surcharge
Frais
Frais de service
Frais de la transaction
Commission de l'opérateur
Taxa de serviço
Comissão
Commission amount
Amount of the commission
Amount of commission for the {payment}
Amount of commission that is charged
Commission that is taken
Commission rate in money
VAT
VAT amount
VAT that is included
Value added tax on the fee
GST
GST on the transaction
Tax on the {payment}
Tax amount
Stamp duty
Handling fee
Bank charges
Charge of the bank
Cost of the transfer
What the {payment} costs
Montant de la commission
Montant des frais
Valor da comissão
Valor da taxa
Tax that was charged in the {payment}
GST that was charged
VAT that was charged
Tax incurred
Levy that was charged
Fee that was charged for the {payment}
names: fee fees charge charges serviceFee transactionFee commission convenienceFee surcharge levy frais fraisService taxa comissao order.fee operatorFee serviceCharge

[total with fee]
{amount} and fee together
{amount} including fees
{amount} plus the fee
{amount} including charges
Total amount including the fee
Total of amount and fees
Total that the customer was charged
Total charged to the customer, fee included
Sum of amount and fee
Gross amount
Gross amount with charges
Grand total
Montant total frais compris
Montant TTC frais inclus
Valor total com taxas
names: total totalAmount grandTotal grossAmount totalCharged amountWithFee order.total totalPaid total_with_fee montantTotal valorTotal

[balance]
Balance after the {payment}
Balance of the account after the {payment}
Balance of the loan after the repayment
Balance of the wallet after the deposit
Balance of the {thing} after the payment
Remaining balance after the payment
Remaining balance of the loan
New balance
New balance of the account
New balance of the {whom}
Balance before the {payment}
Balance before the payment
Previous balance
Available balance
Available balance of the account
Available funds
Current balance of the wallet
Current balance of the card
Account balance
Account balance of the customer
Book balance
Ledger balance
Prepaid balance on the card
Credit on the account
Money left on the {thing}
Money that is left
Savings of the member
Closing balance
Opening balance
Balance of the partner
Float balance
Float balance of the vendor
Deposit of the vendor that is left
Solde après l'opération
Nouveau solde
Solde disponible
Saldo após o pagamento
Novo saldo
Saldo disponível
The current utility account balance of the organization that receives the payment
names: balance newBalance balanceAfter availableBalance currentBalance remainingBalance accountBalance ledgerBalance walletBalance balance_before previousBalance closingBalance vendorBalance floatBalance loanBalance nouveauSolde soldeApres novoSaldo saldo OrgAccountBalance

[other amount]
Minimum amount that can be paid
Minimum amount
Minimum payment
Maximum amount
Maximum amount that can be paid
Lowest amount that is accepted
Highest amount that is accepted
Limit of the account
Credit limit
Loan limit
Tax
Tax amount
Tax on the amount
VAT
VAT amount
VAT that is included
Amount of tax
Amount of the discount
Amount before tax
Amount without VAT
Amount that went to the arrears
Amount that was used for the debt
Amount deducted for arrears
Discount
Discount given
Rebate
Penalty
Penalty for late payment
Late payment fine
Interest
Interest on the loan
Principal of the loan
Deposit that was paid at the start
Price per unit
Unit price
Tariff per unit
Rate per kWh
Cost per unit
Exchange rate
Exchange rate that was used
Amount in US dollars
Amount refunded
Amount paid so far
Amount paid last time
Last payment amount
Previous payment
Monthly rent
Monthly instalment
Yearly premium
Original loan amount
Sum insured
Salary of the member
Fixed charge
Standing charge
Debt that was recovered
TVA
Montant minimum
Montant hors taxe
Pénalité de retard
Remise
IVA
Valor mínimo
Multa por atraso
Desconto
Smallest payment
Smallest payment that is accepted
Largest payment that is accepted
Amount that was lent
Amount that was borrowed
Amount of the last instalment
Regular instalment
Next instalment, without arrears
Amount used for the fixed charge
Amount that was taken for debt
Price per kWh
Credit that is allowed
Amount that was paid before
Total paid this year
Amount without tax
Excise duty
Maximum amount for each payment
Maximum amount that the consent allows
Highest amount of a single payment
{amount} without tax
{amount} before tax
{amount} excluding tax
{amount} net of tax
Net amount
Price of one item
Unit cost
{amount} on hold
{amount} that was held
{amount} of the adjustment
Largest loan that can be taken
{amount} at maturity
Sum of the items before discount
Subtotal
Subtotal of the invoice
{amount} that was refunded
names: minAmount maxAmount minimum maximum tax vat taxAmount discount penalty interest unitPrice rate exchangeRate usdAmount limit creditLimit lastPaymentAmount paidSoFar monthlyRent installment sumInsured fixedCharge debtRecovered arrearsPaid tva penalite remise iva multa desconto tariffRate principalAmount loan.principal minimumPayment maxPayment lentAmount lastInstalment MaximumAmount.Amount maxAmount

[currency]
Currency
Currency code
Currency of the {payment}
Currency of the {amount}
Currency of the price
Currency of the account
Currency of the balance
Currency in which the customer pays
Currency in which the {amount} is given
Currency that was used
ISO currency code
ISO 4217 currency code
ISO 4217 code of the currency
ISO 4217
ISO code of the currency
Three letter currency code
Three letter ISO code of the currency
Three-letter code of the currency, for example {ccy}
3 letter currency code
Numeric currency code
Numeric ISO 4217 code of the currency
Numeric code of the currency, for example 404
Currency, always {ccy}
Currency, e.g. {ccy}
{ccy} or USD
{ccy}
Local currency
Transaction currency
Which currency the amount is in
Monnaie
Devise
Devise du paiement
Devise du montant, code ISO
Code devise
Code ISO de la devise
Code de la monnaie, {ccy}
Moeda
Moeda do pagamento
Código da moeda
Código ISO da moeda
A code allocated to a currency by a maintenance agency under an international identification scheme
Currency in which the amount is expressed
The currency of the amount, in ISO 4217 format
Currency, by default the one of the account
Currency to pay in
Currency in which it is charged
Currency of the invoice
Moeda no formato ISO
names: currency currencyCode currency_code ccy CCy curr txnCurrency amountCurrency paymentCurrency devise codeDevise monnaie moeda codigoMoeda isoCurrency cur money.currency

[reference]
{unique} {id} of the {payment}
{unique} {id} of the {payment} at the {us}
{unique} {id} of the {payment} generated by the {us}
{unique} {id} generated by the {us}
{unique} {id} from the {us}
{unique} {id} of the request
{unique} {id} for each {payment}
{unique} {id} for every request
{unique} {id} for this request
{unique} {id} for this {payment}
{unique} {id} per {payment}
{unique} for each {payment}
{unique} for every request
Unique transaction id
Unique transaction reference
Unique reference
Unique request id
Unique id
Unique id of the message
Unique message number
Your unique {id}
Your unique transaction reference
Your {id} for this {payment}
Your {id} for this request
Your reference
Your reference number
Your transaction id
Your own reference of the {payment}
{id} of the {payment} at the {us}
{id} of the {payment} at your side
{id} of the {payment} in your system
{id} of the {payment} in the system of the {us}
{id} of the {payment} of the {us}
{id} that the {us} gives to the {payment}
{id} assigned by the {us}
{id} created by the {us}
{id} generated by the {us}
{id} generated by the client for each request
{id} from the {us}
{id} from the mobile money platform
{id} of the {us}
{id} of the mobile money transaction
{id} by which you know the {payment}
{id} of the {payment}
{id} of the {payment}, max {n} characters
{id} of the {payment}. A second call with the same id is ignored
{id} used to avoid duplicates
{id} to detect a duplicate
{id} to prevent double posting
{id} for idempotency
{id} for tracing the request
{id} to trace the message
{id} for reconciliation
{us} reference
{us} transaction id
{us} transaction reference
{us} receipt number
Receipt number of the {us}
Receipt number of the mobile money operator
Receipt of the operator
Receipt number that the customer got by SMS
Confirmation code of the mobile money transaction
Mobile money transaction id
Mobile money receipt number
Mobile money reference
Airtel Money transaction id
Airtel transaction reference
Bank reference
Bank reference of the deposit
External reference
External transaction id
External id of the {payment}
Third party reference
Third party transaction id
Third party transaction identifier
Transaction id
Transaction reference
Transaction reference number
Transaction number
Transaction id from the client
Transaction id of the partner
Payment id
Payment reference
Payment reference of the {us}
Reference of the {payment}
Reference of the payment at the {us}
Reference of the {us}
Reference number
Request id
Request reference
Request identifier
Message id
Message id of the request
Message identifier, unique per request
Correlation id
Conversation id
Trace number
Trace id of the request
System trace audit number
Retrieval reference number
Idempotency key
Sequence number of the message
A random UUID
UUID of the request
UUID for each request
UUID generated by the caller
Any unique string
Référence unique de la transaction
Référence unique de l'opération
Référence de l'opération chez l'opérateur
Référence de la transaction chez le partenaire
Référence unique du paiement
Référence du paiement
Référence du partenaire
Identifiant unique de la requête
Identifiant de la transaction
Numéro unique de la transaction
Numéro de la transaction chez l'opérateur
Votre référence
Referência única da transacção
Referência da transacção na operadora
Referência do pagamento
Referência única do pagamento
Identificador único do pedido
Identificador da transacção
Número da transacção na operadora
A sua referência
Key of the payment in the system of the sender
Key of the payment at your side
Txn ref
Txn id of the operator
Trx no
Reference of the client for this {payment}
Reference of the operator for this {payment}
Reference that you choose
Reference you will use to ask for the status
Reference that is unique on your side
A reference of your choice, unique
Your transaction number
Your own number of the payment
Your order number
The {id} of the payment that is asked about
The paymentRef of the earlier request
The requestId of the payment that you ask about
{id} of the original payment
{id} of the payment to look up
{id} that was sent with the payment
Unique, used to find duplicates
Unique, so that a payment is not posted twice
Unique for each {payment}
Must be different for each {payment}
Never send the same value twice
GUID
UUID v4
Client generated GUID
Operator's receipt
Receipt from the wallet
M-Pesa style confirmation code
Transfer id
Unique id of the transfer
Id of the batch
Identifiant de la transaction chez l'opérateur
Unique identification assigned by the initiating party to unambiguously identify the transaction
Unique identification as assigned by the instructing party to identify the instruction
Unique identification passed on unchanged throughout the entire chain
Point to point reference, as assigned by the instructing party
Unique request identifier, used to make the call idempotent
Client reference that is echoed back
Unique transaction id from the payment service provider
Receipt number issued by the PSP
Receipt number issued by the operator
Payment's unique id in the client's system
The payment's unique id in the payer client's system
The reference that uniquely identifies the transaction on the vendor side
Unique identifier of the transaction in the vendor's system
Unique per vendor. Use this in case of a resend
Unique transaction ID for the payment request
External id is used as a reference to the transaction
Unique 12 digit reference, starting with your prefix
Numéro unique de la transaction attribué par l'opérateur
Unique order id provided by the merchant
Order id provided by the {us}
Order id that you sent
Your order or invoice id
The {id} that you sent
The {id} of the request
The {id} of the request, echoed back
The same {id} as in the request
Same {id} that was sent in the request
Echo of the request id
Client generated value, unique per request
Is a client generated value, unique per request, used to track and trace a message
Reference that you sent, returned unchanged
Your reference, echoed back
Key that makes sure that the {payment} is only done once
Idempotency key of the {us}
Idempotency key that the client makes
Reference that the {us} gives to the {payment}
Merchant reference for this payment
The merchant's reference of the {payment}
Id that the third party gave to the message
Identifier made by the third party for the message
Id of the message at the {us}
Correlation id made by the {us}
{id} of the order at the merchant
Id of the NOUN in your app, for idempotency
Your own id for idempotency
Key that makes the call idempotent
Id in your application, so that nothing is done twice
Unique identifier assigned by the {us}
Unique identifier of what is paid, assigned by the {us}
Id that the {us} gave to the {payment}
Order id that uniquely identifies the order
Order id in your system
Unique id of the order in your system
Order number of the {us}
The invoice reference from your system. It must be unique
Invoice number in your own system, never used twice
Reference of the invoice in your system, unique across all {payment}s
Order reference of the {us}, unique for every {payment}
names: transactionId txnId txn_id requestId request_id reference referenceNumber ref refNo transactionReference transactionRef txnRef trxId externalId externalRef externalReference partnerReference partnerRef clientReference merchantReference messageId msgId correlationId traceId stan rrn idempotencyKey uuid uniqueId paymentId paymentRef paymentReference bankReference receiptNo receiptNumber operatorReference momoRef PspReceiptNumber PayRefId batchId ourRef yourRef third_party_id thirdPartyId sourceReference referenceTransaction idTransaction numTransaction refPartenaire referenciaTransacao idTransacao transacao conversationId orderRef txn operatorTransactionId TXID txid extRef clientTxnId ClientRef externalKey transferId txn_ref originalReference paymentReferenceId origRef ticket idTransaction operatorTxn REFNO clientReferenceId EndToEndIdentification InstructionIdentification x_idempotency_key TransID TrxId PspReceiptNumber requestReference vendorReference payerTransactionID transactionNumber transid num_transaction

[partner reference]
{id} of the {payment} at {them}
{id} of the {payment} in our system
{id} of the {payment} in our ledger
{id} of the {payment} at BRAND
{id} of the {payment} generated by {them}
{id} generated by {them}
{id} generated by our system
{id} generated by the server
{id} assigned by {them}
{id} given by {them}
{id} from {them}
{id} of BRAND
{id} of the posting
{id} of the posting in our ledger
{id} of the deposit
{id} of the order at BRAND
{id} of the credit
{id} of the booking
{id} of the ticket
{id} of the payout
{id} of the contribution
{id} of the renewal
{id} of the sale
{id} of the record
{id} of the receipt
{id} by which we know the {payment}
{id} to quote when you contact us
{id} for support
{id} for queries about the {payment}
{id} that BRAND gives to the payment
Our {id}
Our reference
Our reference of the {payment}
Our reference for this payment
Our transaction id
Our internal {id}
Internal {id}
Internal reference
Internal id of the transaction
Receipt
Receipt of BRAND
Receipt of the payment
Receipt of the authority
Receipt number
Receipt number of BRAND
Receipt number of the {payment}
Receipt number issued by {them}
Receipt number for the customer
Receipt to be shown to the customer
Number of the receipt
Number of the receipt that was issued
Number of our receipt
Official receipt number
Fiscal receipt number
Approval code
Approval code of the issuer
Authorisation code
Authorization code
Authorisation number
Confirmation number
Confirmation code
Confirmation number of BRAND
Voucher number of the posting
Biller transaction id
Biller reference
Provider reference
Provider transaction id
Host reference
Gateway reference
System reference
System transaction id
System generated reference
Reference generated by the system
Reference of BRAND
Reference of the biller
Reference number of BRAND
Reference of the {payment} in the billing system
Transaction number of the vending system
Transaction id of BRAND
Journal number
Folio number
Référence de BRAND
Référence du reçu
Numéro de reçu
Numéro du reçu
Numéro de quittance
Référence générée par le système
Référence de la transaction chez BRAND
Número do recibo
Número do recibo emitido
Referência de BRAND
Referência gerada pelo sistema
Number of the document
Number of the document that was posted
Document number
Number of the journal entry
Number of the entry in the ledger
Number of the certificate
Certificate number
Number of the permit
Number of the parking permit
Permit that was issued
Number of the ticket that was sold
Ticket that was issued
Number of the cover note
Settlement id
Id of the settlement
Host reference
Host ref
Our id of the payment
Our number for the payment
Number of the transaction at BRAND
Under this number the payment is in our books
Under this number you find the payment in our portal
Proof of payment number
Numéro de la transaction chez BRAND
Numéro de l'opération chez BRAND
Número da operação na BRAND
Unique identification as assigned by the service provider to identify the payment
Unique identification, as assigned by the account servicing institution, for the transaction
Identifier of the transaction in our platform
Reference of the switch
Gateway reference of the payment
Id that the hub gave to the payment
Receipt number from the billing system
The number of the receipt that was created for the payment
Unique identifier generated by the wallet
Financial transaction id of the platform
Numéro de la quittance
Unique identifier that {them} generated for the request
Unique id that {them} created for this {payment}
Reference that {them} generated for this {payment}
Reference generated by {them} for this {payment}
Identifier generated by {them} for the message
Identifier that BRAND made for the request
Reference returned by {them}
Transaction reference returned by {them}
Receipt number that {them} generated to confirm the {payment}
Number that proves the {payment}
Id that {them} gave to the conversation
Conversation id of BRAND
BRAND transaction id
BRAND reference number
BRAND receipt
Transaction id on the side of BRAND
Id for the request that {them} made
The id that {them} gave to this request
{them}'s id for the request
names: receipt receiptNumber receiptNo receipt_no transactionId reference providerReference billerReference partnerReference confirmationNumber confirmationCode approvalCode authCode authorizationCode orderId payoutId depositId creditId postingId contributionId renewalId saleId paymentId id internalId internalReference systemRef hostRef vendRef voucherNo journalNo billerTxnId providerTransactionId gatewayRef txnNo ticketNo recordId numeroRecu quittance recibo referenceExterne posting ourReference transaction_ref HREF rcpt permit settlementId documentNumber starviewId rentReceipt ticketNumber numTransaction journal docNo receiptRef certificateNo coverNote fulfilment permitNo proofNumber postingRef transactionRef beepTransactionID financialTransactionId airtel_money_id num_quittance

[earlier value]
{id} returned by the {lookup}
{id} that was returned by the {lookup}
{id} received in the {lookup}
{id} from the {lookup}
{id} from the {lookup} response
{id} of the {lookup}
{id} you got from the {lookup}
{id} given in the answer of the {lookup}
{id} as returned by {lookup}
Value of the {lookup} response
Same value as in the {lookup} response
Session id returned by the {lookup}
Session returned by the {lookup}
Token returned by the {lookup}
Token of the validation, not a secret
Validation id from the {lookup}
Quote id
Quotation number from the {lookup}
Enquiry reference
Enquiry id returned earlier
Reference returned by the validation
Reference of the validation
Lookup reference
Echo the value that you received in the {lookup}
Référence retournée par la vérification
Identifiant reçu lors de la vérification
Referência devolvida pela consulta
Internal reference of {them} for the {payment}, empty until it is processed
Reference that {them} fills in later
Id of the session that was opened before
Session that the login opened
names: lookupId validationId validationRef enquiryId inquiryRef quoteId quotationId sessionId sessionRef lookupReference validationToken quoteRef previewId billQueryId verificationId requestToken refConsulta

[date]
{date} of the {payment}
{date} of the payment
{date} of the transaction, {format}
{date} of the payment in the format {format}
{date} of the request
{date} of the request, {format}
{date} when the {payment} was made
{date} when the customer paid
{date} when the money was received
{date} when the request was sent
{date} when the request is sent
{date} at which the payment was made
{date} on which the customer paid
{date} the payment was received
{date} the payment took place
{date} the request was created
{date} the message was sent
{date} in the format {format}
{date} ({format})
{date}, {format}
{format}
Transaction date
Transaction date and time
Transaction time
Transaction timestamp
Payment date
Payment date and time
Request date
Request time
Request timestamp
Timestamp of the request
Timestamp of the {payment}
Timestamp
Unix time of the payment
Unix time of the payment in milliseconds
Unix timestamp in seconds
Epoch milliseconds
Milliseconds since 1970
When the customer paid
When the payment was made
When the money was received
When it was paid
When the request was sent
Local time of the transaction
Local date of the transaction
Local transaction time
Local transaction date
Current time
Current date and time
Current timestamp
Value date
Posting date
Creation time of the request
Day of the payment
Day of the payment (ISO 8601 date)
Day on which it was paid
Hour of the payment, HH:mm
Time of day of the payment, HHmmss
ISO 8601 with time zone
ISO 8601 timestamp
Date du paiement
Date et heure du paiement
Date de la transaction
Date de l'opération
Date de l'opération au format jj/mm/aaaa hh:mm
Date et heure de la requête
Heure de la transaction
Horodatage de la requête
Data do pagamento
Data e hora do pagamento
Data da transacção
Data e hora da transacção
Data do pedido
Hora do pagamento
HHmm
HH:mm
HHmmss
HH:mm:ss
MMddHHmmss
Time, HH:mm
Hour and minute of the payment
Transmission date and time
ISO local date and time without zone
Value date yyyyMMdd
Txn date
Trx dt
Pymt dt
Date/time stamp
When it happened
When the payment took place
Moment of the payment
Heure du paiement, HH:mm
When the event took place
Moment of the event
Time of the event
Time of the event in seconds
Time at which the event was sent
Time of the request in UTC
Date on which the {payment} was processed
Date on which the {payment} was made
Horário do pagamento
Data e hora do evento
Heure de l'opération
Date and time at which the message was made
When this was sent
names: date transactionDate txnDate paymentDate paidAt paid_at payDate requestDate requestTime timestamp ts dateTime transactionTime paymentTime valueDate createdAt sentAt requestTimestamp TrxDtTm time transactionTimestamp pay_time datePaiement dateOperation dateTransaction heure dataPagamento dataHora dataTransacao postingDate localTime meta.createdAt header.sentAt trxDate payHour hour VDT vdt TerminalTime epoch askedAt time_of_payment postingDate txnTs trxDt clock localTs transmissionTime

[other date]
Due date
Due date of the bill
Date by which it must be paid
Date until which it must be paid
Last day to pay
Payment deadline
Date on which the bill expires
Expiry date
Expiry date of the {thing}
Expiry of the subscription
Expiry of the token
Date until which the {package} is valid
Valid until
Valid from
Validity in days
Start date of the {package}
Start date of the cover
End date of the cover
End date of the {package}
Date of birth
Date of birth of the {whom}
Birth date
Day of birth
Date when the account was opened
Date of the last payment
Last payment date
Date of the last purchase
Date of the bill
Bill date
Invoice date
Date of the journey
Departure date
Travel date
Next renewal date
Next payment date
Date of the next instalment
Month that is paid for
Month that is paid
Month of the bill
Period that is paid for
Period that the contribution covers
Billing period
Year that is paid for
Tax year
Tax period
School term that is paid
Term and year
First day of the period
Last day of the period
Date when the record was created
Creation date of the account
Date from which it counts
Reading date of the meter
Date d'échéance
Date d'expiration
Date de naissance
Date limite de paiement
Mois payé
Période payée
Data de vencimento
Data de validade
Data de nascimento
Mês pago
Período de facturação
When the transfer is no longer valid
Until when the offer stands
Date on which the cover ends
Last date for the payment
When the account was opened
When the subscription ends
New expiry date
Next due date
Only transactions on or after this date
Only transactions before this date
Shows only transactions after this date and time
Transactions from this date on
Start of the period for which the transactions are wanted
End of the period for which the transactions are wanted
Start date of the search
End date of the search
From date
To date
First date of the statement
Date from which the list starts
Date up to which the list goes
Filter: created after this time
Latest date that is returned
Payroll month
Payroll month in the format MMYYYY
Month of the payroll
Date and time from which the consent is valid
Date and time until which the consent is valid
Date and time at which the consent is expected to be valid from
Date and time at which it is valid to
Date you wish the standing order to start
Date you wish the standing order to stop
Moment at which the link expires
Time at which the order was cancelled
Indicates when the booking was cancelled
Indicating when the delivery was placed
Indicating when the parcel was picked up
When the record was last changed
Time of the last change
Timestamp of the last update
Last modified
When it was modified
When it was deleted
When it was closed
When the group was created
When the card was issued
Time of arrival
Arrival time
Planned arrival time
Scheduled arrival
Scheduled departure
Planned departure
Departure time
Start time of the trip
End time of the trip
Time when the session ends
Time at which the code expires
Expiration timestamp
Value date
Value date of the credit
Value date of the debit
Date on which the account will be debited
Date on which the money is credited
Settlement date
Booking date
Date of the appointment
First day that is shown
Last day that is shown
ISO date for the filter
Birthdate of the {whom}
Birthdate
Data de início
Data de criação
Date de création
names: dueDate expiryDate expiry validUntil validFrom startDate endDate dateOfBirth dob birthDate openedOn lastPaymentDate billDate invoiceDate travelDate departureDate renewalDate nextPaymentDate period month year billingPeriod taxPeriod term expirationDate dateEcheance dateExpiration dateNaissance mois periode dataVencimento dataNascimento mes nextDueDate billMonth coverStart coverEnd expiration paymentDueDate coverEnd renewalDate nextDue validity newExpiry fromDate toDate dateFrom dateTo startTime endTime since until posted_at_start createdAfter createdBefore payrollMonth expiresAt expires_at ToDateTime FromDateTime EndDate StartDate

[customer name]
Name of the {payer}
Name of the {whom}
Name of the person who pays
Name of the person who paid
Name of the account holder
Name of the account owner
Name of the owner of the {thing}
Name of the holder of the {thing}
Name of the depositor
Name on the account
Name on the bill
Name on the {thing}
Name that the account is registered in
Name under which the {thing} is registered
Name of the borrower
Full name
Full name of the {payer}
Full name of the {whom}
Full names of the {whom}
First and last name of the {whom}
First and last name
{payer} name
{payer}'s name
{whom} name
{whom}'s name
{whom}'s full name
Customer name
Account name
Account holder
Account holder name
Payer name
Owner of the {thing}
Owner of the account
Holder of the policy
Who owns the {thing}
Who the {thing} belongs to
Who paid, by name
Registered name
Registered owner
Complete name of the customer
Name
Nom du client
Nom complet du client
Nom et prénom du client
Nom de l'abonné
Nom du titulaire
Nom du titulaire du compte
Nom du payeur
Nom de la personne qui paie
Nom de l'élève
Titulaire du contrat
Nome do cliente
Nome completo do cliente
Nome do titular
Nome do titular da conta
Nome do pagador
Nome do estudante
Titular da conta
Name on the card
Name that belongs to the number
Cust name
Acct name
Who the account belongs to
Name of the policy holder
Name of the parent
Name of the tenant
Client's names
Name of the payer
Name of the account, as assigned by the account servicing institution
Name by which the {payer} is known
Name of the creditor
Name of the debtor
Creditor name
Debtor name
The creditor's name
Name of the person or company that owns the account
Name of the {whom} who orders
Name of the person who orders
Name in full of the {whom}
Given name and family name
First name and family name of the {whom}
names: customerName customer_name name fullName fullname accountName accountHolder payerName payer_name subscriberName studentName ownerName memberName holderName clientName names custName beneficiaryName policyHolder customer.name PyrName nomClient nomComplet nom titulaire nomeCliente nome titular farmerName depositorName registeredName holder borrower.fullName cust_name acctName custNm CNAME payerNm CreditorAccount.Name DebtorAccount.Name creditorName debtorName bnfName

[first name]
First name
First name of the {whom}
First name of the {payer}
First names
First and middle names
Given name
Given name of the {whom}
Given names
Forename
Christian name
Other names
Other names of the {whom}
Middle name
Prénom
Prénom du client
Prénoms
Primeiro nome
Primeiro nome do cliente
Nomes próprios
Given name or first name
First or given name
First name as in the travel document
First name as in the passport
names: firstName first_name givenName forename otherNames middleName prenom prenoms primeiroNome fname givenNames

[last name]
Last name
Last name of the {whom}
Last name of the {payer}
Surname
Surname of the {whom}
Family name
Family name of the {whom}
Second name
Nom de famille
Nom de famille du client
Apelido
Apelido do cliente
Sobrenome
Último nome
Last name or surname
Last name at birth
Family name at birth
Surname as in the passport
names: lastName last_name surname familyName secondName nomFamille apelido sobrenome lname

[biller]
Name of the {inst}
Name of the {inst}
Name of the {inst} that is paid
Registered name of the {inst}
{inst} name
Code of the {inst}
Code of the {inst} that is paid
{inst} code
Id of the {inst}
{inst} id
{inst} that is paid
{inst} that receives the money
Which {inst} is paid
Code of the biller
Code of the biller that is paid
Code of the biller, as in the list of billers
Code of the merchant that is paid
Code of the company that is paid
Code of the service provider
Code of the utility
Code of the school that is paid
Biller code
Biller id
Biller that is paid
Biller to pay
Biller name
Name of the biller
Name of the biller that is paid
Name of the merchant that is paid
Name of the company that is paid
Name of the utility
Merchant code
Merchant that gets the money
Merchant that is paid
Who is paid
Who gets the money
Which biller is paid
Which company is paid
Which utility the bill is from
Institution that is paid
Institution that receives the money
School that is paid
Organisation that gets the money
Payee code
Payee that gets the money
Short code of the biller
Till number of the merchant
Paybill number
Business short code that receives the payment
Service provider code
Code du facturier
Code du marchand
Facturier à payer
Nom du facturier
Código da entidade
Entidade a pagar
Nome da entidade
Name of the school
Name of the company
Name of the institution
Name of the hospital
Name of the utility that is vended for
Name of the service provider
Code of the school
Code of the hospital
Code of the service, that is the biller, that the payment is for
Utility code from the list of billers
Service provider code
Shortcode of the organisation that receives the payment
The organization's shortcode used to identify an organization and receive the transaction
Name of the shop
Name of the store
Name of the business
Business name
Trading name
Name of the organisation that gets the money
Merchant name
Name of the merchant
The name of the merchant
Name of the vendor that is paid
Name of the supplier
Code of the merchant
Id of the merchant
Id of the biller
Biller id in the message
Name of the operator of the service
Supplier name
Vendor name that is paid
Name of the shop that is paid
Payee name of the company
School name that is paid
names: billerCode billerId biller school.name company.name institution.name hospital.name merchant.name biller.name schoolName companyName institutionName biller_code merchantCode merchantId merchant payeeCode payee companyCode company institutionCode schoolCode serviceProvider spCode SpCode paybill shortCode businessShortCode till tillNumber utilityCode billerName merchantName codeFacturier facturier entidade codigoEntidade providerCode school.name schoolCode utilitycode serviceCode BusinessShortCode SpCode

[caller]
Id that BRAND gave to the {us}
Id that BRAND gave you
Id of the {us}
Id of the {us}, given by BRAND
Id given to the {us} at registration
Id given to you during onboarding
Id assigned to the partner
Id under which you are registered
Code of the {us}
Code of the {us}, given by us
Code of the partner
Code given to the partner
Code assigned to your institution
Code that identifies the {us}
Code that identifies the calling system
Partner id
Partner code
Partner id assigned by BRAND
Partner name
Name of the partner
Name of the calling system
Name of the client application
Name of the sending system
Your partner id
Your client id
Your user name
Your vendor code
Your merchant id at BRAND
Client id
Client id issued by us
Client code
Client name
Client identifier assigned at onboarding
Vendor id
Vendor code
Vendor code issued by BRAND
Vendor code of the operator
Institution code of the {us}
Institution id
User of the partner
User of the {us}
User name
User name of the {us}
User name of the API
User name given by us
Username
Username for the service
Username for the API
Login
Login name of the {us}
Login of the partner
API user
API user name
Account of the partner at BRAND
Float account of the partner
Settlement account of the partner
Sender id
Sender of the message
Who sends the message
Who calls the service
Who is calling
Who sends the request
Source system
Source of the request
Source of the transaction
System that sends the request
System that calls
Application that calls
Application id
Application code
Originating system
Originator of the message
Agent id given by BRAND
Agent code of the {us}
Merchant id assigned to the {us}
Merchant id that you got from us
Terminal id assigned to the partner
Collection account number of the {us}
Requesting institution
Identifiant du partenaire
Identifiant fourni par BRAND
Code du partenaire
Code partenaire attribué par BRAND
Nom d'utilisateur
Nom d'utilisateur du partenaire
Login du partenaire
Émetteur du message
Código do parceiro
Identificador do parceiro
Utilizador do parceiro
Nome de utilizador
Código atribuído ao parceiro
User name that BRAND gives to the partner
User name that you got from BRAND
Name under which you are known at BRAND
Who you are
Your id at BRAND
Your code at BRAND
Code of the partner: {us}
Unique identifier of the payment vendor, supplied by us
Allocated by the vending host
Allocated to the vendor by the host
Id assigned to you by the switch
The API username that was created for the client
Identification of the source
System from where the request is sent
Name of the aggregator
Name of the PSP, as registered
Vendor id, the float account that is debited
Identifiant de l'opérateur fourni par BRAND
Client identifier
Identifier of the client application
Client id for the sign-in
Id that the broker gave to the third party
Service provider id that was allocated to you
Id of the tenant that calls
Workspace that calls
names: partnerId partnerCode partner clientId client_id vendorId vendorCode vendor username userName user apiUser login userId institutionId institutionCode bankCode senderId sender source sourceSystem system applicationId appId appCode agentId agentCode merchantId originator PspCode PspName channelId consumerKeyId requester requestor caller accountId partnerName codePartenaire identifiantPartenaire utilisateur utilizador codigoParceiro header.sender collectionAccount spId auth.username usr loginName partnerKey requestSource sourceId paymentVendorCode vendorNumber aggregator TerminalId PspName vendor identifiant_operateur

[secret]
Password
Password of the {us}
Password of the partner
Password of the user
Password for the service
Password given by us
Encrypted password
Password, base64 encoded
Password, hashed with SHA-256
Secret
Secret key
Shared secret
API key
API key of the partner
Access token
Access key
Token for authentication
Token for the authentication of the {us}
Token from the login
Bearer token
Security token
Security code of the partner
PIN
PIN of the partner
PIN of the agent
PIN of the {payer}
Signature
Signature of the request
Signature of the message
Digital signature
Hash of the request
Hash of all fields and the secret key
Hash of the fields
HMAC of the body
HMAC-SHA256 of the message
SHA-256 of accountId, amount, transactionId and the secret key
SHA256 hash of the reference, the amount and the key
MD5 of the user name, the reference and the password
MD5 hash
Checksum
Checksum of the message
Checksum over all fields
Credential of the partner
Encrypted credential
Mot de passe
Mot de passe du partenaire
Clé secrète
Signature de la requête
Clé API
Jeton d'accès
Palavra-passe
Senha
Senha do parceiro
Assinatura do pedido
Chave secreta
Password that BRAND gives to the partner
Password that you got from BRAND
The login token returned from the session call
Token you got when you logged in
Encrypted at rest
Private key, PEM encoded
Proof that the message was not changed
names: password pwd passwd secret secretKey apiKey api_key accessToken authToken token pin signature sign hash checksum hmac securityCode credential authorization key digest motDePasse cle signature_hash senha chave assinatura passcode privateKey auth.password pass PWD

[payment method]
How the customer paid
How the customer pays
How it was paid
How the payment was made
How the money was paid
Payment method
Payment method that was used
Payment mode
Payment type
Payment type: cash, card or mobile money
Payment channel
Payment channel: bank, mobile or cash
Payment instrument
Payment option
Method of payment
Mode of payment
Means of payment
Way of paying
Way in which the customer paid
Type of payment
Type of the payment, 1 for cash and 2 for mobile money
Channel through which the customer paid
Channel of the payment
Channel through which it was paid
Kind of payment: CASH, MOBILE or CHEQUE
Tender type
Instrument
One of MOBILE_MONEY, CARD, BANK_TRANSFER
CA = cash, CQ = cheque, MM = mobile money
01 = Cash, 02 = Mobile money, 03 = Card
CASH, CARD or MOBILE
MOBILE_MONEY or BANK
WALLET, CARD or CASH
Cash, cheque, card or mobile money
MM for mobile money, BK for bank
1 bank, 2 mobile money, 3 card, 4 cash
Funding source: wallet, bank or card
Mode de paiement
Moyen de paiement
Moyen de paiement utilisé
Mode de règlement: espèces, chèque ou mobile money
Canal de paiement
Type de paiement
Modo de pagamento
Meio de pagamento
Forma de pagamento
Forma de pagamento: numerário, cartão ou carteira móvel
Tipo de pagamento
MOB for mobile money, BRN for branch, ATM
Channel: MOB for mobile money, BRN for branch, ATM
ESPECES, CARTE ou MOBILE_MONEY
How the money was collected
How the money came in
Source of the money: CASH, BANK or WALLET
Tender: cash, card, mobile
Pay mode code
CASH or CHEQUE or MOBILE
CASH, CHEQUE, CREDITCARD, MOBILE
Used payment channel: MOB for mobile, BANK for a branch, ATM, POS
Canal d'encaissement : 1 = guichet, 2 = mobile money, 3 = banque
Canal d'encaissement
Guichet, banque ou mobile money
Payment method selected by the user
Id of the payment method that the user chose
names: paymentMethod paymentMode paymentType payment_method payMode payMethod mode method paymentChannel paymentInstrument paymentOption tenderType instrument PaymentMode pay_channel PyrPayMode UsdPayChnl channel fundingSource modePaiement moyenPaiement modeReglement formaPagamento meioPagamento tipoPagamento payType payment_type CHN tender collectionMode moneySource MODE UsdPayChnl methodofPayment

[operator]
Name of the mobile operator
Name of the mobile operator: AIRTEL, MTN or SAFARICOM
Name of the operator
Name of the network
Name of the mobile network
Name of the mobile money provider
Name of the bank or operator
Name of the bank
Name of the telco
Name of the wallet provider
Name of the PSP
Mobile operator
Mobile operator that collected the money
Mobile network
Mobile network operator
Mobile network of the customer
Mobile money operator
Mobile money provider
Network of the phone number
Network of the payer
Network operator
Network: AIRTEL, MTN, VODACOM or TIGO
Operator that collected the money
Operator that took the payment
Operator of the wallet
Operator: MTN, AIRTEL or ORANGE
Telecom operator
Telco
Telco code
Wallet provider
Which operator took the payment
Which network the customer uses
Which mobile money service was used
Which wallet was used
Provider of the wallet: MPESA, AIRTEL_MONEY, TIGOPESA
Provider of mobile money
MNO
MNO code
MNO that sends the payment
MTN, AIRTEL or VODAFONE
AIRTEL or MTN
airtel_money
AIRTEL
Bank or mobile operator that collected the money
Bank code of the operator
Collecting bank or operator
PSP that collected the money
Issuer of the wallet
Opérateur mobile
Opérateur mobile money
Nom de l'opérateur
Opérateur: AIRTEL, ORANGE ou MOOV
Réseau du client
Operadora
Operadora móvel
Nome da operadora
Operadora: AIRTEL, MPESA ou EMOLA
Rede do cliente
names: operator operatorName operatorCode network networkCode networkOperator mno mnoCode telco telcoCode provider providerCode walletProvider wallet mobileOperator bank bankName pspName psp carrier issuer operateur reseau operadora rede meta.provider collector mobileNetwork

[channel]
Channel
Channel of the request
Channel through which the customer came
Channel through which the request was made
Channel that the customer used
Channel from which the request comes
Channel: USSD, APP or WEB
Channel, for example USSD
Channel used by the customer: USSD, WEB or APP
Channel code
Channel name
Channel id
Where the customer started the payment: USSD, APP or WEB
Where the request comes from: app, web or USSD
Access channel
Access channel of the customer
Delivery channel
Source channel
Entry point of the customer
Interface that the customer used
USSD, APP or WEB
USSD or APP
USSD, SMS, APP
Touch point: agent, app, USSD
Origin of the transaction: MOBILE, WEB, POS or ATM
Canal
Canal utilisé par le client
Canal de la demande: USSD, APP ou WEB
Canal de origem
Canal usado pelo cliente
names: channel channelCode channelName sourceChannel accessChannel requestChannel origin medium canal channelType entryPoint touchPoint initiationChannel chnl

[kind of transaction]
Type of the transaction
Type of transaction
Transaction type
Transaction type: PAYMENT or REVERSAL
Transaction type, C2B or B2C
Type of the request
Type of request
Type of operation
Type of the message
Type: PAYMENT, REFUND
Kind of transaction
Kind of the transaction: SALE or REFUND
Operation type
Operation to perform
Operation code
Action to perform
Action
Command
Command name
Command id
Command that is executed
Name of the operation
Name of the function to call
Name of the service that is called
Request type
Request type code
Message type
Message type indicator
Service type
Service code of the function
Transaction code
Transaction code of the core system
Processing code
Purpose of the payment
Purpose code
Purpose of the transfer, for example BILL_PAYMENT
Category of the transaction
Category of the payment
REPAYMENT for loan repayments, SAVINGS for deposits to a savings account
PAYMENT for payments and REVERSAL for reversals
DEPOSIT or WITHDRAWAL
CREDIT or DEBIT
C for credit, D for debit
C2B, B2C or B2B
SALE, VOID or REFUND
What the money is for: FEES, HOSTEL or TRANSPORT
What is paid: PREMIUM, LOAN or CLAIM
What the payment is for: rent, deposit or water
Reason code of the payment
Payment category
Payment purpose
Revenue type
Account type that is credited: savings or loan
Type de transaction
Type d'opération
Nature de l'opération
Motif du paiement: FRAIS, INSCRIPTION
Tipo de transacção
Tipo de operação
Tipo de pedido
DZ for customer payments, KZ for vendor payments
Type of the document: DZ for payments, KR for invoices
Entry type
Posting type
Business transaction code
JACKPOT or QUICK
Type of vend: CREDIT or FREE
Message type indicator: 0200 for a vend request
U50000 to vend a token, 310000 for a customer info request
Processing code of the message
The transaction type specified during the payment request
Payment option of the bill: 1 - Full, 2 - Partial, 3 - Exact
names: transactionType txnType txn_type type operation operationType action command requestType messageType serviceType transactionCode processingCode purpose purposeCode paymentPurpose category paymentCategory commandId function method txnCode typeTransaction typeOperation tipoTransacao tipo eventType paymentFor revenueType trxType documentType postingType vendType entryType txnKind DOCTYPE mti TransactionType BillPayOpt

[product]
Code of the {package}
Code of the {package}, as returned by Get Packages
Code of the {package} that is bought
Code of the {package} that the customer chose
Code of the {package} from the catalogue
Code of the {package} from the list of products
Code of the product
Code of the service that is paid
Id of the {package}
Id of the {package} from the catalogue
Id of the {package} the customer bought
Id of the {package} to buy
Name of the {package}
Name of the {package} that was bought
{package} code
{package} id
{package} name
{package} that the customer chose
{package} that the customer has
{package} the customer is on
{package} of the {whom}
{package} to buy
{package} to renew
{package} that is bought
{package} that was bought
{package} of the account
Current {package}
Current {package} of the subscriber
Which {package} is bought
Which {package} the customer wants
What is bought
What the customer buys
What the customer chose
Which product is paid
Which service is paid
Which service is paid for: WATER or SEWER
Service that is paid for
Service that is paid: ELECTRICITY or WATER
Service code
Service id
WATER for water, SEWER for sewerage only
Product code
Product code from the product list
Product id
Product name
Product that is sold
Item code
Item that is bought
Tariff
Tariff of the meter
Tariff class
Tariff code
Seat number
Route of the bus
Number of the seat
Plan the member is on
Fund that is chosen
Code du forfait
Code du produit
Forfait choisi par le client
Bouquet choisi
Nom du forfait
Service payé
Código do pacote
Código do produto
Pacote escolhido pelo cliente
Nome do pacote
Serviço que é pago
JACKPOT or QUICK, the game that is played
Game that is played
Kind of fuel
Size of the cylinder
Class of the ticket
Route that is booked
Fund the money goes to
WALLET or FIXED, the product of the account
Product of the account that is opened
Payment code of the payment item
Code of the payment item, from the list of items
Userkey of the product that is paid for
Product that is vended
Group that the member joins
Code of the group that the member joins
Name of the item
Item name
Name of the article
Article name
Title of the product
Name of the plan
Plan name
Id of the plan
Tariff id
Id of the tariff
Plan code from the list of plans
Item in the basket
Kind of service
Type of service
Class of the seat
Name of the charge
Name of the service charge
Service name
Name of the service
Name of the charge that is added
Charge name
Name of the fee
Name of the tariff
Name of the package
Name of the category of the item
Product type
Name of the film
Name of the route
names: packageCode package packageId bundleId bundle bundleCode bouquet bouquetCode planId plan planCode productId product productCode product_code productName itemCode item sku serviceCode serviceId service tariff tariffCode tariffClass offerId offer currentPackage currentPlan variationCode route seat seatNo codeForfait forfait codeProduit bouquetActuel codigoPacote pacote codigoProduto servico fundCode className game svc fuelType cylinderSize ticketClass account.product productKey productUserkey paymentItem group_code productName

[count]
Number of months
Number of months that are paid
Number of months that are paid. Send 1 when nothing was chosen
Number of months to renew
Number of units
Number of units that are bought
Number of tickets
Number of passengers
Number of items
Number of days
Number of days the bundle is valid
Number of years
Number of weeks
Number of persons
Number of rooms
Number of nights
Number of copies
Number of bills
Number of open bills
Number of payments in the batch
Number of attempts
Number of records
Number of pages
How many months are paid
How many units are bought
How many tickets
How many items
How many bills are open
How many payments the message has
Months to pay for
Months that are paid
Months that were added
Quantity
Quantity that is bought
Quantity of the product
Quantity, 1 by default
Count of the items
Duration in months
Duration of the subscription in months
Duration of the bundle in days
Duration in days
Units
Units bought
Units in kWh
Units of electricity
Units that were bought
Units on the token
Energy in kWh
kWh that the token gives
Cubic metres of water
Litres of fuel
Days of light that were added
Days that were added
Size of the page
Page number
Weight in kilograms
Attempt number
Meter reading
Last meter reading
Nombre de mois
Nombre de mois payés
Durée en mois
Nombre d'unités
Quantité
Nombre de kWh
Nombre de factures
Número de meses
Duração em meses
Quantidade
Unidades compradas
Número de bilhetes
How many
Number of cylinders
Number of trips
Always 1
Durée en mois, 1 par défaut
Number of phases
Number of stops
Number of guests
Number of adults
Number of children
Number of persons in the household
Total number of items
Total number of records
Total number of pages
Number of items on this page
Number of records on one page
Records per page
How many records to return
Page size
Number of shares
Number of retries
names: months numberOfMonths noOfMonths quantity qty units unit duration period_months count itemCount numItems tickets passengers days years noOfUnits kwh energy page pageSize size totalRecords attempts reading noOfTickets nombreMois duree quantite unites nbMois meses quantidade unidades duracao retryCount credit.days litres ticket.count dureeMois noOfItems advice.quantity pieces trips

[country]
Country
Country code
Country of the {payer}
Country of the {payment}
Country where the customer is
Country where the payment is made
Country in which the wallet is
Country in which the customer lives
Country of the wallet
Country of the operator
ISO country code
ISO code of the country
ISO 3166 code of the country
ISO 3166 alpha-2
ISO 3166 alpha-3, for example KEN
Two letter country code
Two letter ISO code of the country
Two letter code of the country, for example KE
Three letter ISO code of the country
2 letter country code
Alpha-3 code of the country
Numeric country code
Country dialling code, for example 254
Country dialling code
Dialling code of the country
International dialling code
Dial code
Country calling code
Prefix of the country, for example 256
Name of the country, for example {country}
Market in which the operator works
Pays
Pays du client
Code pays
Code du pays
Code pays ISO
Indicatif du pays
País
Código do país
País do cliente
Nation with its own government
Country code of the wallet
names: country countryCode country_code countryIso isoCountry countryOfPayment customerCountry payerCountry dialCode dial_code callingCode countryPrefix pays codePays codigoPais pais market nationality_country countryId receiver.country region_country

[language]
Language
Language code
Language of the {whom}
Language of the customer
Language of the message
Language of the answer
Language of the SMS
Language of the texts, en or fr
Language in which the message is written
Preferred language
en or fr. Default en
en or fr
EN or SW
ISO 639 language code
Locale
Langue
Langue du message
Langue du client: fr ou en
Idioma
Idioma da mensagem
Língua do cliente
names: language lang languageCode locale preferredLanguage langue codeLangue idioma lingua smsLanguage

[note]
Free text
Free text of the {payer}
Free text about the payment
Any text
Any text that you want to add
Any text you want to appear on the statement
Any other information
Text of the {payer}
Text for the statement
Text that appears on the statement
Text that appears on the receipt
Note of the {payer}
Note
Note about the payment
Remarks
Remark of the customer
Comment
Comments
Comment of the customer
Narration
Narration of the {payment}
Narration for the statement
Narrative
Narrative of the transaction
Description of the {payment}
Description of what is paid
Description of the payment
Description of the transaction
Description of the purchase
Short description of the payment
Short description
Payment details
Payment description
Payment narration
Details of the payment
Details of the transaction
Details about the payment
Reason for the payment
Reason of the payment
Reason for payment as the customer typed it
Message from the payer
Message of the customer
Message to the receiver
Memo
What the payment is for, as free text
What the customer wrote
Additional information
Additional information about the payment
Extra information
Libellé
Libellé de l'opération
Libellé du paiement
Commentaire
Commentaire du client
Motif du paiement
Description du paiement
Texte libre
Descrição
Descrição do pagamento
Descrição da transacção
Observações
Comentário
Texto livre
At most 25 characters
At most 35 characters
Text on the document
Text of the document header
Header text
Item text
Whatever the payer wrote
Text for the ledger
Message that will be written in the payer transaction history message field
Message that the payer sees in his history
Message that will be written in the payee transaction history note field
Shown to the customer when the operator allows it
Shown to the customer
Shown on the phone of the customer
Text that the customer sees on his phone
What the customer reads when he confirms
Any additional information or comment that can be sent along
Additional comment that is sent along with the request
Message to send to the {payer}
Text of the message to the {payer}
Message for the {payer}
Text that is sent as an SMS
Description
Description of the event
Description of the item
Descrição do evento
Message shown to the {payer}
Message that goes with the {payment}
Custom message
names: narration narrative note notes remark remarks comment comments description memo paymentDescription paymentDetails details transactionDescription reason additionalInfo info freeText libelle commentaire motif descricao observacao comentario paymentNarration text message desc order_info trxDesc headerText itemText statementText paymentText NARR narr advice.headerText bookingText payerMessage payeeNote TransactionDesc transactionDesc metadata.description payment.description

[email]
Email
Email address
Email address of the {payer}
Email address of the {whom}
Email of the {payer}
E-mail address
E-mail of the customer for the receipt
Where the receipt is mailed to
Adresse e-mail du client
Adresse électronique
Courriel du client
Correio electrónico do cliente
Endereço de e-mail
Email address to send it to
Email address for the receipt
Email of the guest
Email of the {whom}
Email address that is used to sign in
Email do cliente
Email do utilizador
Adresse mail
names: email emailAddress customerEmail payerEmail mail PyrEmail courriel eMail adresseEmail

[place]
Address
Address of the {whom}
Address of the customer
Address of the property
Address of the {thing}
Physical address
Postal address
Street
Street and house number
Street of the property
City
City of the customer
City where the customer lives
Town
Town of the customer
District
District of the customer
Region
Region of the customer
Region code
Province
County
Village
Location
Location of the {thing}
Location of the property
Location of the customer
Area
Area where the meter is
Zone
Zone of the customer
Postcode
Zip code
Branch of the customer
Branch where the account is
Branch where the account is held
Supply area
Latitude
Longitude
GPS position of the agent
Adresse du client
Ville du client
Commune
Quartier
Endereço do cliente
Cidade
Distrito
Morada do cliente
Bairro
Name of the street
Name of a street or thoroughfare
Name of the town
Name of the city
Name of a built-up area, with defined boundaries, and a local government
Name of the district where the customer lives
Name of the village
Name of the region
Number of the building
Number that identifies the position of a building on a street
Identifier for a group of letters and numbers that is added to a postal address
City of the bank
Province of the bank
Where the property is
Where the meter stands
Where the customer lives
State or province
State, province or region
State, county or district
Name of the state
Name of the province
Full name of the state
Full name of the region
Locality
Locality of the {whom}
Locality of the address
Suburb
Municipality
County of the address
Postal code
Postal code of the {whom}
Postal code of the residence
Zip or postal code
House number
House number or name
Number or name of the house
Name or number of the building
Apartment, suite or unit
Address line 1
Address line 2
First line of the address
Second line of the address
Street number
Street number of the {whom}'s address
Latitude and longitude
Coordinates of the shop
Latitude of the place
Longitude of the place
Province where the office is
Full address
Morada
Endereço completo
Adresse complète
State name
Name of the county
County name
Name of the country region
Name of the suburb
City name
Street name
Name of the building
Name of the estate
Subdivision of the country, such as a state or a county
Part of the country, for instance a region
Identifies a subdivision of a country
State, region or county
Two letter code of the state
Code of the state or province
State or province code, for example CA
Two-character code of the province
IATA code of the airport
Code of the city
Airport or city
names: address customerAddress street city town district region province county village location area zone postcode zipCode postalCode branch latitude longitude adresse ville commune quartier endereco cidade distrito morada bairro addressLine1 supplyArea state StreetName TownName BuildingNumber bankCity

[identity]
Number of the national identity card
National id
National id number
National id number of the {whom}
National identity number
Identity card number
Identity number of the customer
Id card number
Number of the identity document
Number of the id document of the customer
Number of the passport or identity card
Passport number
Type of the identity document
Type of identity document: NATIONAL_ID, PASSPORT
Kind of identity document
Document type
Document number
Id type
Id number of the customer
Social security number
Gender
Gender of the {whom}
M or F
Marital status
Occupation of the customer
Nationality
Date of issue of the identity card
Numéro de la carte d'identité
Numéro de pièce d'identité
Type de pièce d'identité
Sexe
Número do bilhete de identidade
Número do documento de identificação
Tipo de documento
Sexo
Nationality of the customer, as country code
Country of birth
Country that issued the document
Residence country of the customer
Citizenship
Number of the document chosen in the id type
As on the national ID
Type of the identity document of the member
names: nationalId national_id idNumber idNo identityNumber passportNumber passportNo documentNumber documentType idType identityType nin nrc ssn gender sex maritalStatus occupation nationality numeroPiece typePiece sexe bilheteIdentidade numeroDocumento tipoDocumento nida birthCountry residenceCountry issuingCountry nationalityCode id_type id_number

[link]
Address that is called with the result
Address to which the result is sent
Address to which we send the result
Address for the callback
Callback address
Callback URL
Callback URL for the result
URL that is called when the payment is done
URL that is called with the result
URL for the notification
URL of the callback
URL to which the result is posted
URL to redirect the customer to
Return URL
Redirect URL
Notification URL
Webhook URL
Webhook for the result
Where the result is sent
Where we send the result
Your URL for the result
Link to the receipt
Link to the bill as PDF
URL of the receipt
URL de retour
URL de notification
Adresse de rappel
URL de retorno
Endereço de callback
URL that we call when the payment is settled
Where we post the outcome
URL where the customers are redirected after they paid
This is the URL where the system will send the final status
URL of the page
Full URL of the page
Web address of the page
URL to open
URL to which the {payer} returns
Address of the video on the web
URL of the logo
URL of the terms and conditions
URL completa da página
URL de referência
Adresse de la page
names: callbackUrl callback callback_url notifyUrl notificationUrl webhook webhookUrl returnUrl redirectUrl resultUrl responseUrl url link receiptUrl urlRetour urlNotification urlRetorno queueTimeoutUrl

[switch]
true when it is a test
true for a test payment
true when the customer agreed
true if the payment is partial
true when a receipt should be printed
true when an SMS should be sent
true if a part of the bill can be paid
true when only a part can be paid
false when the meter is blocked
true when the account can receive payments
Whether an SMS is sent
Whether a receipt is sent
Whether the payment is a test
Whether the customer accepted the terms
Whether the customer may pay less
Whether partial payment is allowed
Whether it is a reversal
Whether duplicates are allowed
Whether to send a notification
Is it a test
Is it a reversal
Is partial payment allowed
Send an SMS: Y or N
Y or N
Yes or no
1 for yes and 0 for no
Flag for partial payments
Flag that says whether the bill can be paid in parts
Test flag
Print the receipt
Indicates if an SMS is sent
Indicates whether the customer can pay more than the bill
Vrai si le paiement partiel est accepté
Envoyer un SMS au client: O ou N
Indica se o pagamento parcial é permitido
Whether to include the address of the source
Include the details in the answer
true to return the full record, false for a short one
Default: false. Returns more fields when it is true
NOUN can be included in the document
Shows the reference on the receipt
Prints the external id on the invoice
Includes the reference in the file
names: isTest test testMode sendSms sms partial partialAllowed allowPartial isPartial printReceipt consent termsAccepted isReversal offline notify flag exactAmount canPay autoRenew renewAutomatically overpaymentAllowed sendReceipt active blocked includeSource expand verbose withDetails full

[version]
Version of the API
Version of the message
Version of the protocol
Version of the interface
Version
API version
Protocol version
Message version, always 1.0
Schema version
Format of the answer
Format of the response: JSON or XML
Response format
Encoding
Content type
JSON-RPC version
Namespace of the message
Version du protocole
Version du message
Versão da mensagem
Versão da API
names: version apiVersion api_version protocolVersion messageVersion schemaVersion format responseFormat jsonrpc encoding contentType versao dataFormat

[seller]
Agent who took the payment
Agent who made the sale
Agent code
Agent number
Id of the agent
Id of the agent who served the customer
Id of the cashier
Id of the teller
Id of the terminal
Id of the terminal that is used
Id of the device
Id of the device that is used
Id of the shop
Id of the branch
Branch code
Branch where it was paid
Branch of the bank
Branch that took the money
Code of the branch
Code of the outlet
Code of the teller
Cashier
Cashier who took the money
Teller id
Terminal id
Terminal number
Terminal that is used
POS id
Point of sale
Operator who entered the payment
Employee who entered the payment
Outlet where it was sold
Shop where it was sold
Store
IP address of the caller
IP address of the {us}
IP address of the customer
IMEI of the phone
Code de l'agence
Code du caissier
Identifiant du terminal
Point de vente
Código do agente
Balcão
Terminal
Terminal of the vendor
Terminal of the vendor, POS001 when there are no terminals
Full name of the loan officer
Name of the loan officer
Name of the agent
Name of the teller
Name of the cashier
Name of the employee who took the payment
Name of the operator who captured it
Name of the relationship manager
Name of the branch
Branch name
Name of the outlet
Outlet name
Name of the till
names: agentCode agentNumber agent tellerId teller cashier cashierId terminalId terminal terminalNumber deviceId device posId branchCode branchId outlet outletId storeId store shopId ipAddress ip clientIp imei codeAgence caissier guichet pointVente balcao operatorId enteredBy createdBy terminalID

[result code]
Result code
Result code, 0 = success
Result code of the {answer}
Result of the {answer}
Result of the {answer}: SUCCESS or FAILED
Response code
Response code, 00 = success
Response code of the {answer}
Response status
Return code
Return code: 0 is success, anything else is an error
Status code
Status code of the {answer}
Status code, 200 for success
Status of the {answer}
Status of the {answer}, true or false
Status of the call
Status of the API call
Status of the request
Code of the result
Code that says whether it worked
Code that tells if the call was successful
Code
Numeric code of the result
Code: 200 is a success
HTTP like code: 200 is a success
0 = success
0 = successful, any other value is an error
0 accepted, 1 rejected
0 means success, 1 means failure
00 means approved
00 when the payment was posted
00 when the payment was found
000 when the notification was accepted
0 when the account exists
0 = the account exists
0 = found, 1 = not found
1 when it worked and 0 when it failed
200 when everything went well
200 for success, 4xx for errors
S means success, E means error, P means that it is still being processed
SUCCESS or FAILED
SUCCESS or ERROR
OK or ERROR
OK or NOK
OK, DUPLICATE or ERROR
ACCEPTED or REJECTED
ACCEPTED or REFUSED
APPROVED or DECLINED
DELIVERED, or REJECTED with a reason
Y or N
Y when it was accepted and N when it was refused
true or false
true when the payment was posted
true when it worked
true when the call was successful
true if the customer was found
true if the request was accepted
true on success, false on failure
Whether the call worked
Whether the payment was accepted
Whether the request was successful
Whether the customer was found
Whether the account exists
Whether the account is valid
Tells whether it worked
Says if the payment was posted
Outcome of the call
Outcome of the {answer}
Outcome: SUCCESS or FAILURE
Success flag
Success indicator
Was it successful
Was the account found
Did it work
See the table of codes
See the list of response codes
One of the codes in the table
Code retour
Code de retour: 0 pour un succès
Code réponse
Code du résultat
Résultat de l'opération
Statut de la réponse
Statut de l'opération: SUCCES ou ECHEC
0 = succès, autre valeur = erreur
Vrai si le paiement est accepté
Código de resposta
Código de retorno: 0 para sucesso
Resultado da operação
Estado da resposta
Estado do pedido: SUCESSO ou ERRO
0 = sucesso, outro valor = erro
ACK or NACK
000 OK, others see table of errors
0 found, 1 not found, 2 closed
1 = sold, 0 = refused
0 = no error
0 when the order was taken
0 when the request could be processed
RENT-200 is a success, everything else is an error
S = success, E = error, W = warning (posted)
Success or Failure
REUSSI ou ECHOUE
COMMITTED, RESERVED or ABORTED
true when the account was created
true when the customer was found
Says whether the order was taken
Status code of the post
Outcome of the request
131 when the authentication was successful
7101 is Successful, others are errors
Stable code of the response
Code for the client to act on
Machine readable code of the {answer}
Short code for what happened
Code that tells how the call went
Response code for programs
Whether the request was accepted or not
Says whether the request is accepted
Indicates if the request was accepted
Says if the {them} accepts the request
1 on success
1 when it worked
names: resultCode responseCode statusCode returnCode respCode code status success result rc ResultCode StatusCode TrxStsCode responseStatus state ok isSuccess successful found valid exists accepted acknowledged batchStatus resultat codeRetour codeReponse statut codigoResposta codigoRetorno resultado estado sucesso retCode resp_code outcome header.status errorFlag res RSP rsp created Outcome ack result.code status.code transferState committed sold accepted TrxStsCode PostError returnCode authStatusCode response_code resultcode

[result text]
Text of the result
Text of the {answer}
Text of the response code
Text that says what happened
Text that explains the code
Text that explains the result
Text for the customer
Text
Message
Message of the {answer}
Message about the result
Message for the customer
Message that describes the result
Message that explains the result
Message in plain words
Message to display
Message to show to the customer
Description of the result
Description of the {answer}
Description of the status
Description of the response code
Description of the code
Description of the return code
Description
Result description
Result message
Response message
Response description
Status message
Status description
Meaning of the code
Meaning of the response code
Explanation of the code
Explanation of the result
Human readable result
Human readable message
Human-readable description of the status
What happened
What happened, in words
What went wrong or that it worked
Additional information about the result
Details of the result
Detail of the outcome
Narrative of the response
Remark about the result
Libellé de la réponse
Libellé du code retour
Message de retour
Message de la réponse
Description du résultat
Description du statut
Mensagem de resposta
Mensagem do resultado
Descrição do resultado
Descrição do código
Descrição do estado
Response text
Resp text
Resp msg
Answer in words
Says what happened
Short validation result description
Meaning of the response code
Message of the utility
Libellé du code
names: message msg responseMessage resultMessage statusMessage description responseDescription resultDescription resultDesc ResultDesc statusDescription statusDesc responseDesc returnMessage text resultText remark narrative info detail details display libelle libelleRetour messageRetour mensagem descricao descricaoResultado mensagemResposta respDesc messageText body.narrative RMSG rmsg rd rspText msgText status.text result.text ErrorDesc response_msg narrative

[error code]
Error code
Error code, only when it failed
Error code when the call failed
Code of the error
Code of the error, empty on success
Number of the error
Type of the error
Kind of error
Short name of the error
Only when it failed, a code
Machine readable error
Error type
Code d'erreur
Code de l'erreur
Código do erro
Código de erro
names: errorCode error_code errCode error.code errorType error faultcode errorNumber errCd codeErreur codigoErro fault.code

[error text]
Error message
Error message, only when it failed
Error description
Error text
Text of the error
Text of the error, empty on success
Description of the error
Details of the error
Message of the error
Message when the request failed
Only when it failed
Only present when it failed
Only in case of an error
Only for errors
Only if status is ERROR
Reason
Reason of the error
Reason for the error
Reason for the failure
Reason of the failure
Reason of a refusal
Reason why it was refused
Reason why it failed
Reason why nothing was found
Reason when it is N
Reason when ok is false
Reason of the rejection
Reason, when the payment was rejected
Reason for the decline
Why it failed
Why it was refused
Why it was rejected
Why nothing was found
Why the payment was not accepted
What went wrong
What is wrong
More about an error
More about the error
Explanation of the failure
Cause of the error
Cause of the failure
Failure reason
Decline reason
Rejection reason
Message d'erreur
Description de l'erreur
Raison du refus
Motif du rejet
Motif de l'échec
Mensagem de erro
Descrição do erro
Motivo da recusa
Motivo do erro
Motivo da falha
Only with NACK
Says why
Says why it failed
Says why it was refused
Reason why the order was not taken
Raison de l'échec
Text, only when the status is not 0
Only when the payment is refused
Empty when it worked, otherwise the reason
What was wrong, one line for each problem
List of the problems
Problems that were found
A description of the validation error
Explanation of the error
Short summary of the error
What is wrong, in words
What went wrong with this entry
names: errorMessage error_message errorMsg errorDescription errorDesc errorText error error.message errors faultstring reason failureReason declineReason rejectReason cause why errorDetail errMsg info messageErreur motifRejet raison mensagemErro descricaoErro motivo remark fault.reason exception cause rejectReason motif refusalReason why errorInformation.errorDescription note errors.0 problems

[token]
Token
Token to key into the meter
Token to enter on the meter
Token to load on the meter
Token for the meter
Token that the customer enters
Token that the customer types into the meter
Token of 20 digits
Token that was generated
Token of the purchase
The 20 digit token
The token to key into the meter
Electricity token
Energy token
Prepaid token
Prepaid electricity token
Recharge token
Credit token
Recharge code
Recharge code to enter in the kit
Recharge PIN
Recharge pin of the voucher
Voucher code
Voucher code for the customer
Voucher PIN
Voucher number to redeem
PIN of the voucher
PIN of the scratch card
Code that the customer enters on the meter
Code that unlocks the kit
Code that activates the device
Code to be typed on the keypad
Unlock code for the solar kit
STS token
Digits for the meter
Jeton de recharge
Code de recharge à saisir sur le compteur
Code à saisir sur le compteur
Jeton d'électricité
Código de recarga
Código para inserir no contador
Token de energia
Recarga para o contador
20 digits
Digits that the customer types into the meter
Digits to load the units
Vend token
Token number, 20 digits
Token, units and tariff separated by |
PIN or token for prepaid services
Prepaid token
names: token tokenValue tokenNumber electricityToken energyToken rechargeToken rechargeCode rechargePin voucherCode voucherPin voucher pinCode stsToken meterToken tokenCode unlockCode activationCode creditToken jeton codeRecharge codigoRecarga recarga tokens.0.value token1 prepaidToken TokenNumber tokenNo stsCode vendToken

[payment state]
Status of the payment
Status of the transaction
Status of the original payment
Status of the original transaction
Status of the payment at BRAND
State of the payment
State of the transaction
State of the original transaction
Payment status
Payment status: PAID, PENDING or FAILED
Transaction status
Transaction status: COMPLETED, PENDING, FAILED or REVERSED
Current status of the payment
Current state of the transaction
Final status of the payment
POSTED, PENDING or REVERSED
PENDING, PAID or FAILED
COMPLETED, PENDING or FAILED
SUCCESS, PENDING or FAILED
SETTLED, PROCESSING or CANCELLED
P = pending, C = completed, F = failed
0 = pending, 1 = paid, 2 = failed
TS = success, TF = failed, TIP = in progress
Whether the payment was posted, is pending or was reversed
What became of the payment
What happened to the payment
Where the payment stands
Progress of the payment
Statut du paiement
Statut de la transaction
État de la transaction
Statut du paiement: PAYE, EN_COURS ou ECHEC
Estado do pagamento
Estado da transacção
Estado do pagamento: PAGO, PENDENTE ou FALHADO
SETTLED when the money reached the biller, REJECTED when the biller refused it
1 = paid, 2 = still open, 3 = failed
COMMITTED, RESERVED or ABORTED
TS (Transaction Success), TF (Transaction Failed), TIP (Transaction in Progress)
SUCCESS, PENDING or FAIL
State of the order
State of the payment order
Current status of the {payment}
Current status of the payment order
Status of the payout
Status of the transfer
Status of the payout request
PENDING, PAID or EXPIRED
submitted, pending, approved or rejected
names: paymentStatus transactionStatus txnStatus trxStatus paymentState transactionState status state originalStatus payment_status statutPaiement statutTransaction estadoPagamento estadoTransacao finalStatus txn_status orderStatus processingStatus paymentState transferState settlementStatus

[account state]
Status of the account
Status of the {thing}
Status of the {whom}
Status of the subscription
Status of the customer
Status of the policy
Status of the meter
State of the account
State of the {thing}
State of the subscription
Account status
Account status: ACTIVE, SUSPENDED or CLOSED
Account state
Subscription status
Policy status
Customer status
Meter status
Loan status
A = active, S = suspended, C = closed
A = active, I = inactive
1 = active, 2 = blocked, 3 = closed
ACTIVE, DORMANT or CLOSED
ACTIVE or INACTIVE
ACTIVE, SUSPENDED or CLOSED
Active, Lapsed or Cancelled
OPEN, BLOCKED or CLOSED
Whether the account is active
Whether the account is open or closed
Whether the account can be used
Whether the subscription is active
Whether the policy is in force
Whether the meter is active or blocked
true when the account is active
true when the account can be used
false when the account is blocked
Condition of the account
Situation of the account
Statut du compte
État du compte
État du compte: ACTIF, SUSPENDU ou FERME
Statut de l'abonnement
Estado da conta
Estado da conta: ACTIVA, SUSPENSA ou ENCERRADA
Situação da conta
true when the account may not be used
true when the account may be used
true when the account is blocked
true when the subscriber is disconnected
false when the account is closed
Whether the line is barred
Whether the customer may pay
Can the account be used
Is the account open
Is the subscription still running
names: accountStatus account_status status state accountState subscriptionStatus policyStatus customerStatus meterStatus memberStatus loanStatus active isActive standing condition statutCompte etatCompte estadoConta situacao walletStatus cardStatus studentStatus blocked suspended closed enabled usable barred isBlocked isOpen disconnected

[kind of account]
Type of the account
Type of account
Account type
Account type: SAVINGS or CURRENT
Type of account to open
Type of account that is opened
Kind of account
Kind of account to open: WALLET or SAVINGS
Product of the account: savings or loan
W for wallet, S for savings
S = savings, C = current, W = wallet
SAVINGS or CURRENT
WALLET, SAVINGS or LOAN
Account class
Account category
Class of the account
Which account is opened
Type of identifier: MSISDN or ACCOUNT
Type of customer
Type of customer: INDIVIDUAL or BUSINESS
Customer type
Customer category
Customer category, for example DOMESTIC
Customer class
Kind of customer: PERSON or COMPANY
I = individual, C = company
PREPAID or POSTPAID
Whether the meter is prepaid or postpaid
Type of the meter
Meter type: prepaid or postpaid
Type of the party
Category of the member
Type de compte
Type de client: PARTICULIER ou ENTREPRISE
Catégorie du client
Tipo de conta
Tipo de cliente
Categoria do cliente
WALLET or FIXED
SAVINGS, WALLET or FIXED
Product that is opened for the customer: WALLET or FIXED
MSISDN, EMAIL or PARTY_CODE
MSISDN or ACCOUNT_ID
Type of the number of the party: MSISDN, EMAIL
Which kind of number identifies the payer: MSISDN, IBAN or EMAIL
Kind of identifier, such as MSISDN
names: accountType account_type acctType customerType customer_type customerCategory category customerClass meterType partyType payerType typeCompte typeClient tipoConta tipoCliente accountClass accountCategory memberType identifierType clientType productType payer.partyIdType partyIdType idType payer.idType payee.partyIdType

[status we send]
Status of the payment at the {us}
Status of the payment at the operator: always SUCCESS
Status of the money collection
Status of the mobile money transaction
Status of the debit
Status of the collection, SUCCESS when the money was taken
SUCCESS when the customer was debited
Result of the debit
COMPLETED once the money was collected
Whether the wallet was debited
Whether the customer was charged
Statut du débit chez l'opérateur
Estado do débito na operadora
State of the wallet transaction
What the wallet said
Status of the order that you report
New status
Status to set
names: status paymentStatus transactionStatus debitStatus collectionStatus txnStatus momoStatus operatorStatus resultCode statutDebit

[session]
Session id
Session id of the USSD session
Id of the session
Id of the USSD session
Session of the customer
Session key of the login
Session number
Identifiant de session
Identificador da sessão
Id of the dialogue
Id of the menu session
Bearer token
Bearer token of the session
Session token
Access token
Access token for the next calls
JWT
JWT of the login
Signed JWT
Token for the Authorization header
Token that goes into the Authorization header
Token that grants access to the API
Token of the login, valid for one hour
Refresh token
Token that the login returned
Security token of the session
OAuth token
Jeton d'accès
Token de acesso
names: sessionId session session_id sessionKey ussdSessionId sessionNumber idSession

[container]
Object with the {payment}
Object with the details of the customer
List of the bills
List of the open bills
List of payments
List of the items
List of errors
Array of the products
Details of the customer
Data of the answer
Body of the message
Header of the message
Data of the request
Key and value pairs
More fields as name and value
Extra fields of the biller
Extra data
Any other data
Value of the parameter
Name of the parameter
Name of the field
Reserved for future use
Not used
For internal use
Internal use only
Leave it empty
Filler
names: data body header payload details items list bills payments extra params parameters extraData customFields attributes metadata meta key value filler reserved unused field1 customer request response errors
[something else]
Name of the department
Name of the role
Name of the file
Name of the event
Name of the product category
Name of the project
Name of the city branch manager
Name of the payment means
Name of the billing profile
Name of the device model
Name of the campaign
Name of the shareholder company
Title of the event
Title of the page
Title of the report
Title of the book
Sort field
Sort order, asc or desc
Field to sort by
Filter for the list
Filter by type
Filter transactions after this date
Search text
Search criteria
Query that is run
Cursor of the next page
Cursor to fetch the next page
Token of the next page
Offset of the first record
Limit of the records that are returned
Page to return
Id of the webhook
Id of the notification
Id of the event
Id of the file
Id of the attachment
Id of the location
Id of the department
Id of the project
Id of the task
Id of the rule
Id of the job
Id of the campaign
Id of the user who created it
Identifier of the resource
Resource identifier
Resource type
Entity type
Object type, always "charge"
Status of the ticket
Status of the job
Status of the address validation
Status of the delivery
Status of the document
Colour of the item
Colour of the vehicle
Make of the vehicle
Model of the vehicle
Engine capacity
Width of the image
Height of the image
Weight of the parcel
Size of the file in bytes
Image as base64
Picture of the customer
Photo of the document
Logo of the company
Attachment, base64 encoded
File that is attached
Content of the file
Wallet address on the blockchain
Contract address of the token
Chain on which the token lives
Block number
Gas price
Hash of the block
Amount of the token to sell in wei
Public key of the account
Certificate of the client
Encryption algorithm
Algorithm that was used to sign
Key id of the certificate
Risk score
Rating of the customer
Priority of the message
Severity of the problem
Level of the user
Points of the loyalty programme
Loyalty points
Number of the shelf
Seat map
Weather at the location
Temperature
Time zone
Time zone of the client
Frequency of the payment: daily, weekly or monthly
Interval between two attempts
Time to live in seconds
Timeout in seconds
Expiry time of the access token in seconds
Retries that are left
Tags of the item
Labels
Keywords
Additional parameters for the provider
Metadata as key and value
Data that is returned unchanged
Opaque data that is echoed back
Unknown
To be defined
Not in use at the moment
Ignored
See the documentation
As agreed with the partner
Depends on the biller
Permissions of the user
Scope of the token
Grant type, always client_credentials
Token type, always Bearer
Browser of the customer
Operating system of the device
Screen that is shown next
Menu text
Position in the list
Row number
Index of the item in the list
Relationship to the member
Name of the next of kin
Phone of the next of kin
Name of the emergency contact
Name of the witness
Name of the teacher
Grade of the student
Class of the student
Marks of the student
Number of dependants
Employer of the member
Income of the customer
Source of funds
Crop that is grown
Size of the farm in acres
Nom du fichier
Nom de l'agence de voyage
Ordre de tri
Nombre d'éléments par page
Nome do ficheiro
Ordem de apresentação
true when it was a leap year
Key of the record
Primary key
Foreign key to the customer table
Checksum of the file
Language of the page
Name of the template
Reading of the scale
Number of the counter in the hall
Distance in kilometres
Height above sea level
Name of the NOUN
Name of the NOUN
Name of a NOUN
Name of the NOUN of the partner
Full name of the NOUN
NOUN name
NOUN name
Id of the NOUN
Id of the NOUN
Unique id of the NOUN
Unique identifier of the NOUN
Identifier of the NOUN
Identifier of a NOUN
Identification of the NOUN
NOUN id
NOUN identifier
Number of the NOUN
NOUN number
Number that identifies the NOUN
Code of the NOUN
NOUN code
Code that identifies the NOUN
Type of the NOUN
Type of NOUN
Kind of NOUN
NOUN type
Status of the NOUN
NOUN status
State of the NOUN
Description of the NOUN
NOUN description
Reference of the NOUN
NOUN reference
NOUN
NOUN
NOUN of the NOUN
NOUN of the customer
The NOUN that was used
Details of the NOUN
Value of the NOUN
Address of the NOUN
Version of the NOUN
Language of the NOUN
Date of the NOUN
Which NOUN is used
Whether the NOUN is shown
Number of the NOUN in the NOUN
Name of the identification scheme, in a coded form
Name of the application that the end user sees
Name of the organisation that the end user sees
Business number of the merchant
Tax number of the merchant
Registration number of the company
Amount of time to wait
Number of units to wait before the next attempt
Maximum number of items in the answer
Number of messages to return
Token that allows the payment to be completed without another authorisation
Token for the checkout page
Token that stands for the card
Token of the saved card
Signed token of the payment link
Category code of the merchant, ISO 18245
ISO 18245 category code
Maximum number of instructions
Total number of records per page
Routing number of the bank account
Bank account routing number
Name of the bank where the account is held
Bank branch of the account
Payment context
Name of the check
Name of the risk check
Name of the rule
Name of the state machine
Name of the field with the error
Code of the field with the error
Code of the area for the report
Unit of the measure
Unit code
Amount of electricity that is produced
Amount of energy in a year
Amount of water that is used
Amount of data in gigabytes
Id of the photo
Id of the video
Unique id of the picture
Id of the input
Include times in the output
Whether times are shown
Fetch all balances of the tokens
Balance updates of the tokens
Id of the user at the login provider
Pseudonym of the user at the login provider
Date format that is used
Phone model
Name of the network interface
Email template
Currency format of the report
Customer satisfaction
Account manager
Payment terms in words
Strategy name
Name of the strategy
Name of the data set
Name of the instance
Instance name
Name of the table
Table name
Name of the field
Field name
Name of the team
Name of the tag
Name of the server
Name of the job
Name of the environment
Name of the index
Name of the queue
Name of the language
Name of the colour
Name of the unit
Display name of the device
Name of the bank product category
Fetch the NOUN of these NOUN
Fetch all NOUN of the NOUN
Include the NOUN in the answer
Include NOUN
Return the NOUN as well
Time taken to read the NOUN
Time that the job took
How long the NOUN took
Processing time
Time taken by the server
Hash of the document
Hash of the file as hex
Opaque identifier
Opaque value
Schedule of the payouts
How often it is calculated
How often the charge is taken
Frequency
Frequency of the NOUN
Name of the NOUN file
Default name of the NOUN
NOUN type name
Filter the NOUN by name
Filter NOUN whose name contains this text
Filter the calls by text
Search in the names
Text that the name contains
Type of the phone
Id of the phone call
API key of the phone
User who created the payment
Id of the user that created the payment
Id of the user who made the entry
Created by
Changed by
Id of the user that approved it
Fetch all NOUN
Fetch all NOUN that match
Fetch the balance updates of the NOUN
Fetch all transactions of the NOUN
Filter by status
Filter by description
Filter by name
Filter by date
Filter by account
Filter by customer
Only return NOUN with this status
Name of the group
Name of the NOUN group
Name of the pattern
Name of the list
Long name of the code
Name that belongs to the code
Status of the record
Extension of the phone number
Answer to the question of the NOUN
Level of the account holder
Tier of the account holder
Base64 encoded NOUN
Processing tier
Name of the NOUN pattern
Pattern name
Updates that match the filter
Balance updates of the NOUN
names: title sort sortBy order orderBy filter query q search cursor nextCursor offset limit skip webhookId eventId fileId taskId ruleId jobId projectId resourceId resourceType entityType objectType object kind color colour make model width height weight size image photo picture logo attachment fileName content address chainId blockNumber gas publicKey certificate algorithm keyId risk score rating priority severity level points tags labels keywords metadata echo data permissions scope grantType tokenType expiresIn ttl timeout retries browser os menu position index relationship nextOfKin employer income frequency interval timezone encoding locationId departmentName grade class dependants cardToken redirectAuthToken paymentToken checkoutToken routingNumber merchantCategoryCode mcc
"""

# Names that say nothing or lead astray: what the description says must win over them.
VAGUE = 'field1 field2 param1 value data item element code id number ref key info f1 p2 arg input attribute text content var1 x1 udf1 userDefined1 extra1 custom1 parameter1 fld_3 col2 additionalField reference1 name1 val'.split()
# Sentences that say nothing about what a field is. Then its name has to do.
NOTHING = """Required|Mandatory|Optional|Conditional|Required when the NOUN is used|Required if the NOUN is enabled|Required when `NOUN` is set|Required for NOUN partners|Required when opting in to the NOUN|Mandatory for the NOUN|Optional, see the NOUN section|Optional for the NOUN|Optional and only sent when the NOUN is true
See the NOUN guide for details|See the section on the NOUN|See below|See the table below|Only sent when the NOUN is active|Only returned for the NOUN|Only useful when the NOUN is known|Only for the NOUN|Must match the value that was registered for the NOUN|Must be the same as in the NOUN|As configured in the NOUN
As shown in the NOUN|Ignored when the NOUN is missing|Null when nothing was found|Null for older NOUN records|Null until the NOUN is finished|Not used in this version|Added in version 2|Deprecated|Deprecated, use the new NOUN instead|Same rule as for the NOUN|Same format as in the NOUN|The same limits as for the NOUN endpoint
Allowed characters are letters and signs of the NOUN|Needed for the NOUN|Used by the NOUN|Used to open the NOUN|Used for the NOUN check|Set once the NOUN is finished|Set by the NOUN|Set when the NOUN is captured|Filled by the NOUN|Filled automatically|Appears when a NOUN falls back|Between 1 and 255 characters|Max 255 characters|Required, max 255 characters
Lowercase before hashing|Lower case|Case sensitive|Can be left out|Can be blank|May be empty for the NOUN|Exactly as on the NOUN|Exactly as in the NOUN document|Validated against the NOUN|Comes from the NOUN|Comes from the NOUN service|Without it the NOUN is rejected|Defaults to the one of the NOUN|Defaults to the NOUN|Never logged
Sent to the NOUN|Passed on to the NOUN|Shown in the NOUN|Search field|Filter|Filter of the NOUN|Find by this value|Obligatoire|Obligatoire si le NOUN est actif|Voir le NOUN|Facultatif|Obrigatório|Opcional|Igual ao pedido do NOUN|Apenas para o NOUN|Ver NOUN""".replace('\n', '|').split('|')
# What can stand behind any sentence, with a word in it that nobody knows. It changes nothing about what the field is.
ASIDE = [' shown on the NOUN', ' as shown on the NOUN', ' from the NOUN', ' in the NOUN', ' as listed in the NOUN', ' as registered with the NOUN', ' as registered at the NOUN', ' printed on the NOUN', ', see the NOUN', ' (see NOUN)', ' (NOUN)', ' when the NOUN is open', ' if the NOUN is known', ' at the time of the NOUN',
         ' in NOUN format', ' as used by the NOUN', ' that the NOUN shows', ', as the NOUN has it', '. Comes from the NOUN', '. Used for the NOUN', '. Kept in the NOUN', ' while the NOUN runs', ' returned by the NOUN', ' of this NOUN', ' of the current NOUN', ' to the NOUN', ' with the NOUN', ' for each NOUN', ' and the NOUN']
# Things that no field of ours is about. The reader never learns these words: it learns what a sentence with an unknown word in it is worth.
NOUNS = """scheme street application project gadget heartbeat workflow container bucket cluster warehouse shelf parcel shipment carrier courier voyage vessel aircraft runway hangar recipe ingredient chapter paragraph lesson quiz teacher classroom laboratory
specimen vaccine ward surgeon ambulance clinic engine gearbox tyre battery sensor antenna satellite orbit telescope galaxy planet crop harvest tractor silo barn fence orchard vineyard bottle barrel crate pallet forklift crane scaffold beam rafter tile brick mortar
gallery sculpture canvas brush palette orchestra violin trumpet concert stadium referee league coach jersey trophy marathon lane gym treadmill swimmer lifeguard beach harbour lighthouse anchor compass helmet harness rope tent campsite trail summit glacier volcano
earthquake hurricane rainfall humidity pressure altitude bearing velocity torque voltage frequency waveform amplifier circuit transistor resistor capacitor firmware bootloader kernel thread mutex semaphore queue topic broker shard replica snapshot backup archive
folder playlist episode podcast season actor director studio script scene camera lens tripod printer toner cartridge scanner keyboard monitor desk chair lamp curtain carpet blanket pillow mattress wardrobe drawer kettle toaster oven fridge freezer dishwasher
survey respondent questionnaire hypothesis experiment dataset classifier neuron gradient tensor polygon vertex texture shader sprite avatar guild quest dungeon inventory armour spell potion achievement leaderboard tournament bracket seed cohort segment funnel
persona landing banner headline byline newsroom columnist editor publisher bookshelf librarian isbn journalist podium senate parliament ballot constituency embassy visa customs tariffline quota embargo pipeline refinery turbine reactor dam reservoir sluice canal lock
excavator quarry mine shaft ore smelter foundry mould lathe drill press weld rivet flange gasket valve pump nozzle hose filter membrane catalyst enzyme protein genome allele chromosome bacteria virus antibody serum plasma syringe bandage splint crutch""".split()
