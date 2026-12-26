"""Countries and their currencies in the ways that partners write them: UG, UGA, 800, 256 and Uganda; UGX and 800."""
import re

# ISO 3166 code: (three letters, number, dialling code, name, currency)
COUNTRIES = {line[0]: tuple(line[1:]) for line in (row.split('|') for row in '''UG|UGA|800|256|Uganda|UGX
KE|KEN|404|254|Kenya|KES
TZ|TZA|834|255|Tanzania|TZS
RW|RWA|646|250|Rwanda|RWF
ZM|ZMB|894|260|Zambia|ZMW
MW|MWI|454|265|Malawi|MWK
NG|NGA|566|234|Nigeria|NGN
CD|COD|180|243|DR Congo|CDF
CG|COG|178|242|Congo|XAF
GA|GAB|266|241|Gabon|XAF
TD|TCD|148|235|Chad|XAF
NE|NER|562|227|Niger|XOF
MG|MDG|450|261|Madagascar|MGA
SC|SYC|690|248|Seychelles|SCR
GH|GHA|288|233|Ghana|GHS
MZ|MOZ|508|258|Mozambique|MZN
BW|BWA|072|267|Botswana|BWP
BI|BDI|108|257|Burundi|BIF
SS|SSD|728|211|South Sudan|SSP
ET|ETH|231|251|Ethiopia|ETB
ZW|ZWE|716|263|Zimbabwe|ZWG
ZA|ZAF|710|27|South Africa|ZAR
NA|NAM|516|264|Namibia|NAD
LS|LSO|426|266|Lesotho|LSL
SZ|SWZ|748|268|Eswatini|SZL
AO|AGO|024|244|Angola|AOA
CM|CMR|120|237|Cameroon|XAF
CI|CIV|384|225|Ivory Coast|XOF
SN|SEN|686|221|Senegal|XOF
ML|MLI|466|223|Mali|XOF
BF|BFA|854|226|Burkina Faso|XOF
BJ|BEN|204|229|Benin|XOF
TG|TGO|768|228|Togo|XOF
GN|GIN|324|224|Guinea|GNF
SL|SLE|694|232|Sierra Leone|SLE
LR|LBR|430|231|Liberia|LRD
GM|GMB|270|220|Gambia|GMD
SO|SOM|706|252|Somalia|SOS
EG|EGY|818|20|Egypt|EGP
MA|MAR|504|212|Morocco|MAD
IN|IND|356|91|India|INR'''.splitlines())}
CURRENCY_NUMBERS = dict(pair.split() for pair in '''UGX 800|KES 404|TZS 834|RWF 646|ZMW 967|MWK 454|NGN 566|CDF 976|XAF 950|XOF 952|MGA 969|SCR 690|GHS 936|MZN 943|BWP 072|BIF 108|SSP 728|ETB 230|ZWG 924|ZAR 710|NAD 516|LSL 426|SZL 748|AOA 973|GNF 324|SLE 925|LRD 430|GMD 270|SOS 706|EGP 818|MAD 504|INR 356|USD 840|EUR 978|GBP 826'''.split('|'))
# Where Airtel works, and the two currencies that partners use besides the local ones. A template only carries these.
AIRTEL = ('UG', 'KE', 'TZ', 'RW', 'ZM', 'MW', 'NG', 'CD', 'CG', 'GA', 'TD', 'NE', 'MG', 'SC')
WHOLE = {'UGX', 'RWF', 'XAF', 'XOF', 'BIF', 'GNF', 'KMF', 'DJF'}  # These have no cents.
FRENCH, PORTUGUESE = {'CD', 'CG', 'GA', 'TD', 'NE', 'MG', 'CM', 'CI', 'SN', 'ML', 'BF', 'BJ', 'TG', 'GN', 'BI'}, {'MZ', 'AO'}
FORMS = {'alpha3': 0, 'number': 1, 'dial': 2, 'name': 3}
BY_DIAL = {found[2]: code for code, found in COUNTRIES.items()}
BY_CURRENCY = {}
for _code, _found in COUNTRIES.items():
    BY_CURRENCY.setdefault(_found[4], []).append(_code)
_NAMES = re.compile(r'\b(' + '|'.join(sorted((found[3] for found in COUNTRIES.values()), key=len, reverse=True)) + r')\b')
_PHONES = re.compile(r'(?<![\d.])\+?(' + '|'.join(sorted(BY_DIAL, key=len, reverse=True)) + r')(?:\d{8,9}|\d?[xXN]{8,9})(?![\dxX])')
_HOSTS = re.compile(r'(?i)https?://[^\s/"\'<>]*\.(?:co|or|go|ac|com|net|org|gov|gouv)?\.?([a-z]{2})(?=[/:\s"\'<>]|$)')
_MONEY = re.compile(r'\b(' + '|'.join(CURRENCY_NUMBERS) + r')\b')


def table(form):
    """{what we send: what the partner takes} for a template: KEN for KE, or 404 for KES."""
    if form == 'currency':
        return {**{COUNTRIES[code][4]: CURRENCY_NUMBERS[COUNTRIES[code][4]] for code in AIRTEL}, 'USD': CURRENCY_NUMBERS['USD'], 'EUR': CURRENCY_NUMBERS['EUR']}
    return {code: COUNTRIES[code][FORMS[form]] for code in AIRTEL}


def country_of(text):
    """The country that a document is for, going by its phone numbers, currency, addresses and what it calls the country. '' when it does not say."""
    text, votes = str(text or ''), {}

    def vote(code, much):
        votes[code] = votes.get(code, 0) + much
    for found in _PHONES.finditer(text):
        vote(BY_DIAL[found[1]], 3)
    for found in _NAMES.finditer(text):
        vote(next(code for code, one in COUNTRIES.items() if one[3] == found[1]), 2)
    for found in _HOSTS.finditer(text):
        if found[1].upper() in COUNTRIES:
            vote(found[1].upper(), 2)
    for found in _MONEY.finditer(text):
        for code in BY_CURRENCY.get(found[1], ()):
            vote(code, 1 / len(BY_CURRENCY[found[1]]))
    ranked = sorted(votes.items(), key=lambda pair: -pair[1])
    # An overview of several countries is about none of them.
    return ranked[0][0] if ranked and ranked[0][1] >= 1 and (len(ranked) == 1 or ranked[0][1] >= 2 * ranked[1][1]) else ''
