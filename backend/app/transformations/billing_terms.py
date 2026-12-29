"""Common biller names for the same thing. Suggestions only: always shown for checking.

Each list runs from the most to the least specific name, and the most specific
field present is the one suggested. Names are compared by their words, so nomClient,
CUST_NAME and customer.name are all “customer name”.
"""
import re

from app.transformations.meaning import words
from app.transformations.structure import local_name

TERMS = {
    'our reference': 'transactionid txnid transactionreference transactionref txnreference txnref transactionnumber requestid requestreference paymentreference paymentid externaltransactionid externalid externalreference clientreference clienttransactionid merchantreference originalreference messageid traceid tracenumber trace stan referencenumber referenceid reference ref',
    'account': 'accountnumber accountno acctnumber acctno accountid accountreference customeraccount customeraccountnumber customerreferenceno customerreferencenumber meternumber meterno customernumber customerno customerreference customerref clientnumber clientno clientcode customeridentifier consumernumber subscriberid subscribernumber smartcardnumber smartcard decodernumber contractnumber policynumber studentid studentnumber registrationnumber billnumber billreference invoicenumber controlnumber customerid customercode account',
    'phone': 'msisdn mobilenumber mobileno mobile phonenumber phoneno phone customermsisdn payermsisdn customerphone payerphone payermobile senderphone sendermsisdn contactnumber telephone',
    'amount': 'amount paymentamount paidamount amountpaid transactionamount txnamount totalamount amt paymentvalue transactionvalue',
    'amount due': 'amountdue dueamount outstandingbalance outstandingamount billamount totaldue balancedue invoiceamount outstanding balance',
    'currency': 'currency currencycode paymentcurrency curr ccy',
    'customer name': 'customername custname accountname accountholdername subscribername consumername clientname fullname payername sendername beneficiaryname accountholder holdername holder name',
    'result code': 'responsecode resultcode statuscode respcode returncode code',
    'result text': 'responsemessage resultmessage statusmessage returnmessage responsedescription resultdescription statusdescription returndescription resultdesc responsedesc message description reason detail details text info',
    'partner reference': 'partnerreference providerreference billerreference receiptnumber receiptno receiptid receipt confirmationnumber confirmationcode billertransactionid partnertransactionid vendorreference',
    'token': 'token electricitytoken energytoken rechargetoken metertoken prepaidtoken tokennumber tokenvalue vouchercode voucher pin',
    'channel': 'channel sourcechannel paymentchannel channelcode channelid channelname',
    'payment status': 'paymentstatus transactionstatus txnstatus',
    'payment time': 'transactiondate transactiontime transactiontimestamp paymentdate paymenttime requesttime requestdate requesttimestamp timestamp datetime date time',
    'biller code': 'billercode billerid merchantcode merchantid payeecode payeeid companycode partnercode',
    'due date': 'duedate paymentduedate billduedate expirydate expirationdate expiry',
    'note': 'narration narrative note notes remarks remark comment comments memo reason paymentreason paymentdescription transactiondescription',
}
ORDER = {name: (concept, rank) for concept, names in TERMS.items() for rank, name in enumerate(names.split())}
# The same names by their words, so other languages, abbreviations and another word order find them too.
BY_WORDS = {}
for _name, _found in ORDER.items():
    BY_WORDS.setdefault(frozenset(words(_name)), _found)
REASON = 'Common billing term for the same thing'


CENTS = {'cent', 'minor', 'subunit'}  # The same amount, written in another unit.
# What the fields of an ISO 8583 message mean, by their number.
ISO = {'4': 'amount', '7': 'payment time', '12': 'payment time', '13': 'payment time', '37': 'our reference', '49': 'currency', '102': 'account'}

# A description that makes an amount the one that is due.
DUE = re.compile(r'(?i)\b(?:amount|total|balance|sum|fees?)\b(?![^.;,]{0,25}\b(?:want|wish|like|choos|decid|prefer)\w*)[^.;,]{0,25}?\b(?:due|payable|outstanding|unpaid|owed|to (?:be )?(?:paid|pay|settled?|collected?))\b|'
                 r'\b(?:due|payable|outstanding|unpaid) (?:amount|balance|total|sum|fees?)\b')

# The value of a request that the partner gave us before: "Returned by the lookup", "Our reference of the quotation". In its document "our" is the partner.
_BEFORE = re.compile(r'(?i)\b(?:returned|received|obtained|given|provided|sent back)\b[^.]{0,40}\b(?:from|by|in|with|during|after)\b|\b(?:generated|issued|assigned) by (?!you\b|your\b|(?:the )?(?:client|caller|merchant|sender|partner|third|psp|payment service provider|vendor|bank|mno|telco|(?:mobile )?operator|wallet|agent|payer)\b)|\b\w+-generated\b|'
                     r'\bour (?:\w+ ){0,3}(?:reference|id|number|code)\b|\bfrom the (?:previous|earlier|look-?up|validation|enquiry|inquiry|quot\w+|preview|check|first)\b')
_OURS = re.compile(r'(?i)\b(?:your|yours|by you|unique|client|caller|merchant|third party)\b')


def from_before(text):
    """Does a description say that the partner gave us this value in an earlier answer? Then it is no reference of ours."""
    return bool(_BEFORE.search(str(text or ''))) and not _OURS.search(str(text or ''))


def _find(*parts):
    found = frozenset(w for p in parts for w in words(local_name(p)))
    if found & CENTS and 'amount' in found:
        return BY_WORDS.get(found - CENTS)
    return ORDER.get(''.join(re.sub(r'[^a-z0-9]', '', local_name(p).lower()) for p in parts)) or BY_WORDS.get(found)


def concept(path):
    parts = [p for p in path if not isinstance(p, int)]
    if parts and len(parts) == 1 and str(parts[0]) in ISO:
        return ISO[str(parts[0])], 0
    if not parts or not re.search(r'[a-zA-Z]', str(parts[-1])):
        return None
    if len(parts) > 1:
        # payer.name and customer.number only make sense with their parent.
        joined = _find(parts[-2], parts[-1])
        # txnAmount.total and price.value are what their parent is.
        joined = joined or (_find(parts[-2]) if set(words(local_name(parts[-1]))) <= {'total', 'value', 'sum', 'amount'} else None)
        if joined:
            return joined
    if set(words(local_name(parts[-1]))) <= {'name', 'number', 'id'} and len(parts) > 1:
        return None
    return _find(parts[-1])


def suggest(target, candidates, direction='RESPONSE'):
    wanted = concept(target)
    if not wanted:
        return None
    # What a reply says about its result, a request says about the payment.
    same = {'note', 'result text'} if wanted[0] in ('note', 'result text') else {wanted[0]}
    found = sorted(((match[0] != wanted[0], match[1]), name) for name, path in candidates.items() if (match := concept(path)) and match[0] in same)
    if not found or (len(found) > 1 and found[0][0] == found[1][0]):
        return None
    return found[0][1]


def only(candidates, wanted):
    """The one field with this meaning, or None when there are none or several."""
    found = [name for name, path in candidates.items() if (match := concept(path)) and match[0] == wanted]
    return found[0] if len(found) == 1 else None
