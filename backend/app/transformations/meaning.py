"""What a field means: its name in the languages and abbreviations partners use, and the kind of value its sample holds.

numeroTelephone, MSISDN and customer_mobile_no are all a phone number. +250788123456 and 0788123456 are the same one.
Values are only looked at while a request is handled. Nothing here is stored.
"""
import functools
import re
import unicodedata
from datetime import datetime

# One word for each group of words that mean the same in a payment message: English, French, Portuguese, Spanish and Swahili, and what people shorten.
_SAME = """
phone: phone phne telephone tel mobile mob msisdn cell cellphone gsm telefone telefono telemovel simu
number: number no num nbr nmbr nr numero nro namba nambari
amount: amount amt amnt montant valor monto montante importe kiasi sum somme quantia
total: total totale
currency: currency ccy curr cur devise monnaie moeda moneda sarafu
contact: contact contacto mawasiliano
wallet: wallet momo mpesa
account: account acct acc acnt accnt accts compte conta cuenta akaunti
reference: reference ref referencia kumbukumbu
transaction: transaction txn trx trans tran trn trxn tranx txns tx transacao muamala
id: id ident identifier identifiant identificador
name: name nme nm nom nome nombre jina
first: first prenom
last: last surname
full: full complet
customer: customer cust cliente mteja consumer
client: client
subscriber: subscriber subs subscr abonne assinante souscripteur
insured: insured assure segurado
tenant: tenant locataire inquilino mpangaji
member: member membre membro mwanachama adherent
owner: owner proprietaire proprietario mmiliki
parent: parent guardian tuteur mzazi
holder: holder titulaire titular
payer: payer payeur pagador pyr
beneficiary: beneficiary ben benef bnf bene beneficiaire beneficiario
date: date dt jour fecha tarehe
time: time heure hora ts tm timestamp datetime horodatage saa
status: status sts stts statut etat state estado hali
code: code cde cod codigo cd
message: message msg mensagem ujumbe
description: description desc descr libelle designation descricao maelezo
reason: reason motif raison motivo sababu
note: note narration narrative narr nar remark comment commentaire memo observation objet remittance rmtinf ustrd
balance: balance bal solde saldo salio
outstanding: outstanding arrear impaye arriere unpaid debt dette divida deni owed owing restant reste devedor
penalty: penalty penalite multa amende fine
due: due dues payable
premium: premium prime
deposit: deposit depot deposito
repayment: repayment remboursement reembolso
our: our notre nosso nuestro
control: control ctr ctrl controle prn
serial: serial ser serie
registration: registration reg immatriculation matricule matricula
return: return retour retorno
paid: paid paye pago
bill: bill invoice facture fatura ankara
receipt: receipt recu recibo risiti rcpt bordereau quittance
token: token jeton
voucher: voucher
confirmation: confirmation confirm
channel: channel canal chanel chan
type: type typ tipo aina
country: country pays pais opco nchi
language: language langue lang idioma lugha
address: address adresse addr endereco anwani
email: email mail courriel
payment: payment paiement pmt pymt pagamento malipo pay reglement versement encaissement
meter: meter compteur contador mita
decoder: decoder decodeur descodificador decodificador
fee: fee frais commission taxa ada charge
tax: tax taxe tva vat kodi
partner: partner partenaire provider fournisseur supplier fornecedor proveedor parceiro
biller: biller facturier entidade
merchant: merchant marchand commercant comerciante
creditor: creditor cdtr
debtor: debtor dbtr
sender: sender emetteur expediteur remetente remitente
recipient: recipient destinataire destinatario
buyer: buyer acheteur comprador
service: service servico huduma
response: response respone resp reponse resposta jibu rsp
request: request req rq rqst requete pedido ombi
result: result resultat resultado
error: error err erreur erro
success: success successful succeeded succes sucesso
external: external ext externe externo
original: original orig origine
expiry: expiry expiration expires expire expired exp echeance validade vencimento
birth: birth dob naissance nascimento nacimiento
student: student pupil learner eleve etudiant aluno mwanafunzi
policy: policy police apolice
contract: contract contrat contrato
card: card carte cartao kadi
quantity: quantity qty quantite qte quantidade idadi
price: price prix preco bei
unit: unit unite unidade
branch: branch agence agencia tawi guichet
teller: teller cashier caissier
operator: operator operateur operadora
network: network reseau mtandao
package: package forfait formule bouquet bundle pacote kifurushi
plot: plot stand erf parcelle kiwanja
plate: plate plaque placa
vehicle: vehicle vehicule veiculo gari
loan: loan pret emprestimo mkopo
house: house maison nyumba
tin: tin tpin nif
month: month mois mwezi
year: year annee mwaka
user: user utilisateur usuario
credit: credit cr crdt
debit: debit dr dbt
bank: bank bnk banque banco
text: text txt texte texto
reversal: reversal rvsl
"""
SAME = {word: group for line in _SAME.strip().splitlines() for group, _, words in [line.partition(':')] for word in words.split()}
# More words that are glued together in names such as CUSTOMERNAME and acctno, so that they can be told apart.
_ALSO = ('paid due code pin serial session trace batch terminal agent operator network region city zone session message value list item line detail info data body header payload '
         'smartcard decoder consumer control registration employee tenant property house plot vehicle plate order cart product sku category source target sender receiver debit credit '
         'vendor utility of method mode package plan ip min max start end begin new old current previous next last created updated modified request callback notify url uri key secret hash sign signature version is has allowed'.split())
# A whole name of two letters, in partners' shortest messages.
TINY = {'am': ('amount',), 'rd': ('response', 'description'), 'bc': ('bank', 'code'), 'ph': ('phone',), 'an': ('account', 'number'), 'ac': ('account',), 'cu': ('currency',), 'nm': ('name',), 'rf': ('reference',), 'ch': ('channel',), 'rc': ('response', 'code'), 'rctext': ('response', 'text'), 'rcdesc': ('response', 'description')}
LITTLE = {'in', 'de', 'du', 'des', 'la', 'le', 'les', 'd', 'l', 'of', 'the', 'do', 'da', 'dos', 'das', 'ya', 'wa', 'za', 'et', 'and'}
KNOWN = {word for word in [*SAME, *_ALSO] if len(word) > 1 and word not in ('cr', 'dr', 'nm', 'rq', 'nar', 'typ', 'ben')}  # These stand alone. In the middle of a word they mean nothing.
# With one of these beside it, client is the customer and data is a date. In English a client is a system that calls, and data is anything.
_FRENCH = {'nom', 'numero', 'num', 'compte', 'compteur', 'prenom', 'adresse', 'telephone', 'tel', 'solde', 'libelle', 'code', 'montant', 'facture', 'refere', 'du', 'abonne'} - {'code', 'telephone'}
_PORTUGUESE = {'pagamento', 'valor', 'moeda', 'conta', 'telefone', 'vencimento', 'transacao', 'operacao', 'emissao', 'validade', 'nascimento'}


# What a name often ends with, although nobody knows what stands before it: INSTDAMT is an amount, and ENDTOENDID an ID.
_ENDS = re.compile(r'(.{3,})(amt|acct|ccy|msisdn|phone|phne|number|amount|account|currency|reference|date|id)$|(.+)(ref)$')
_WHOLE = {'unpaid', 'prepaid', 'postpaid', 'valid', 'invalid', 'avoid', 'hybrid', 'android', 'liquid', 'solid', 'rapid', 'fluid', 'grid', 'update', 'validate', 'candidate', 'mandate', 'liquidate', 'consolidate', 'headphone', 'microphone', 'href', 'pref'}


@functools.lru_cache(maxsize=8192)
def _split(word):
    """customermsisdn as customer, msisdn: when every part is a known word, or at least the last one."""
    if word in KNOWN or len(word) < 4:
        return (word,)
    best = {0: ()}
    for end in range(2, len(word) + 1):
        for start in range(max(0, end - 14), end - 1):
            if start in best and word[start:end] in KNOWN:
                parts = best[start] + (word[start:end],)
                # Fewer, longer words are the likelier reading.
                if end not in best or len(parts) < len(best[end]):
                    best[end] = parts
    if len(word) in best:
        return best[len(word)]
    ending = _ENDS.match(word) if word not in _WHOLE else None
    return (ending[1] or ending[3], ending[2] or ending[4]) if ending else (word,)


def _skeleton(word):
    """channel as chnl: how people shorten a word, without its vowels and double letters."""
    return re.sub(r'(.)\1+', r'\1', word[:1] + re.sub(r'[aeiou]', '', word[1:]))


# An abbreviation that two words share, such as cst, stands for neither.
SHORT = {}
for _word in [w for w in SAME.values() if len(w) > 3] + [w for w in _ALSO if len(w) > 3]:
    SHORT.setdefault(_skeleton(_word), set()).add(SAME.get(_word, _word))
SHORT = {short: next(iter(found)) for short, found in SHORT.items() if len(found) == 1 and len(short) > 2}


@functools.lru_cache(maxsize=16384)
def words(part):
    """The words of a name, in one language: acctNo gives account, number."""
    if str(part).lower() in TINY:
        return TINY[str(part).lower()]
    part = unicodedata.normalize('NFKD', re.sub(r'^\{[^}]*\}', '', str(part)))
    part = ''.join(c for c in part if not unicodedata.combining(c))
    part = re.sub(r'([a-z0-9])([A-Z])|([A-Z]+)(?=[A-Z][a-z])', r'\1\3 \2', part)
    found, plain = [], [word for raw in re.findall(r'[A-Za-z]+|\d+', part) for word in _split(raw.lower())]
    french, portuguese = _FRENCH & set(plain), _PORTUGUESE & set(plain)
    if 'client' in plain[1:] and plain[plain.index('client') - 1] in ('code', 'ref', 'reference', 'num', 'no', 'id', 'identifiant', 'tel', 'telephone', 'login', 'compte', 'contrat'):
        french = {'client'}  # codeClient is French for the number of a customer. A client code, the other way round, belongs to a system that calls.
    if 'term' in plain and 'id' in plain:
        plain = ['terminal' if word == 'term' else word for word in plain]
    if {'nom', 'prenom'} <= set(plain):
        plain = ['full' if word == 'prenom' else word for word in plain]
    for before, after in zip(plain, plain[1:]):
        if (before, after) in (('mobile', 'money'), ('airtel', 'money')):
            at = plain.index(before)
            plain[at:at + 2] = ['wallet' if before == 'mobile' else 'airtel']  # Mobile money is who moves the money, not a phone.
            break
        if (before, after) == ('smart', 'card'):
            at = plain.index('smart')
            plain[at:at + 2] = ['smartcard']
            break
        if before == 'open' and SAME.get(after) in ('amount', 'balance'):
            plain[plain.index('open')] = 'outstanding'
            break
    for word in plain:
        if word not in KNOWN and len(word) > 2 and not re.search(r'[aeiou]', word[1:]):
            word = SHORT.get(re.sub(r'(.)\1+', r'\1', word), word)  # CHNL, BLR, MTR
        word = 'customer' if word == 'client' and french else 'date' if word == 'data' and portuguese else word
        if word not in SAME and len(word) > 3 and word.endswith('s') and not word.endswith('ss'):
            word = word[:-2] if word.endswith('sses') else word[:-1]
        found.append(SAME.get(word, word))
    if len(found) > 1 and found[-1] == 'du':
        found[-1] = 'due'  # montantDu is the amount due; dateDuPaiement is the date of the payment.
    short = [w for w in found if w not in LITTLE]
    return tuple(short or found)


# ------------------------------------------------------------------ kinds of values

PLACEHOLDERS = {'', 'string', 'str', 'text', 'value', 'xxx', 'xxxx', 'null', 'none', 'n/a', 'na', 'tbd', '?', '-', 'x', 'number', 'integer', 'int', 'date', 'datetime', 'optional', 'mandatory', 'required', 'example', 'sample', 'todo'}
CURRENCIES = set('AED AOA BIF BWP CDF CHF CNY CVE DJF DZD EGP ERN ETB EUR GBP GHS GMD GNF INR JPY KES KMF LRD LSL LYD MAD MGA MRU MUR MWK MZN NAD NGN RWF SCR SDG SLE SLL SOS SSP STN SZL TND TZS UGX USD XAF XOF ZAR ZMW ZWL ZWG'.split())
SUCCESS_WORDS = {'success', 'successful', 'succeeded', 'ok', 'approved', 'completed', 'complete', 'paid', 'accepted', 'processed', 'done', 'succes', 'reussi', 'sucesso', 'ts'}
SUCCESS_CODES = {'0', '00', '000', '0000', '00000', '200', '201', '1000', *SUCCESS_WORDS, 'true', 's', 'y', 'yes'}
# (what it looks like, how Python reads it, how FreeMarker writes it). Without separators a date needs a name that says so.
DATES = [
    (r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?', '%Y-%m-%dT%H:%M:%S', "yyyy-MM-dd'T'HH:mm:ss"),
    (r'\d{4}-\d\d-\d\dT\d\d:\d\d', '%Y-%m-%dT%H:%M', "yyyy-MM-dd'T'HH:mm"), (r'\d{8}T\d{6}', '%Y%m%dT%H%M%S', "yyyyMMdd'T'HHmmss"),
    (r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:\.\d+)?', '%Y-%m-%d %H:%M:%S', 'yyyy-MM-dd HH:mm:ss'), (r'\d{4}-\d\d-\d\d \d\d:\d\d', '%Y-%m-%d %H:%M', 'yyyy-MM-dd HH:mm'),
    (r'\d{4}-\d\d-\d\d', '%Y-%m-%d', 'yyyy-MM-dd'), (r'\d{4}/\d\d/\d\d \d\d:\d\d:\d\d', '%Y/%m/%d %H:%M:%S', 'yyyy/MM/dd HH:mm:ss'), (r'\d{4}/\d\d/\d\d \d\d:\d\d', '%Y/%m/%d %H:%M', 'yyyy/MM/dd HH:mm'), (r'\d{4}/\d\d/\d\d', '%Y/%m/%d', 'yyyy/MM/dd'),
    (r'\d\d/\d\d/\d{4} \d\d:\d\d:\d\d', '%d/%m/%Y %H:%M:%S', 'dd/MM/yyyy HH:mm:ss'), (r'\d\d/\d\d/\d{4} \d\d:\d\d', '%d/%m/%Y %H:%M', 'dd/MM/yyyy HH:mm'), (r'\d\d/\d\d/\d{4}', '%d/%m/%Y', 'dd/MM/yyyy'),
    (r'\d\d-\d\d-\d{4} \d\d:\d\d:\d\d', '%d-%m-%Y %H:%M:%S', 'dd-MM-yyyy HH:mm:ss'), (r'\d\d-\d\d-\d{4} \d\d:\d\d', '%d-%m-%Y %H:%M', 'dd-MM-yyyy HH:mm'), (r'\d\d-\d\d-\d{4}', '%d-%m-%Y', 'dd-MM-yyyy'), (r'\d\d\.\d\d\.\d{4}', '%d.%m.%Y', 'dd.MM.yyyy'),
    (r'\d\d\.\d\d\.\d{4} \d\d:\d\d:\d\d', '%d.%m.%Y %H:%M:%S', 'dd.MM.yyyy HH:mm:ss'), (r'\d\d\.\d\d\.\d{4} \d\d:\d\d', '%d.%m.%Y %H:%M', 'dd.MM.yyyy HH:mm'),
    (r'\d\d [A-Z][a-z]{2} \d{4} \d\d:\d\d:\d\d', '%d %b %Y %H:%M:%S', 'dd MMM yyyy HH:mm:ss'), (r'\d\d-[A-Z][a-z]{2}-\d{4} \d\d:\d\d:\d\d', '%d-%b-%Y %H:%M:%S', 'dd-MMM-yyyy HH:mm:ss'),
    (r'\d\d [A-Z][a-z]{2} \d{4}', '%d %b %Y', 'dd MMM yyyy'), (r'\d\d-[A-Z][a-z]{2}-\d{4}', '%d-%b-%Y', 'dd-MMM-yyyy'),
    (r'\d\d:\d\d:\d\d', '%H:%M:%S', 'HH:mm:ss'), (r'\d\d:\d\d', '%H:%M', 'HH:mm'),
]
PLAIN_DATES = [(r'20\d{12}', '%Y%m%d%H%M%S', 'yyyyMMddHHmmss'), (r'20\d{10}', '%Y%m%d%H%M', 'yyyyMMddHHmm'), (r'20\d{6}', '%Y%m%d', 'yyyyMMdd'), (r'\d{4}20\d\d', '%d%m%Y', 'ddMMyyyy'), (r'\d\d/\d\d/\d\d', '%d/%m/%y', 'dd/MM/yy')]
CLOCK = [(r'\d{6}', '%H%M%S', 'HHmmss'), (r'\d{4}', '%H%M', 'HHmm')]  # Only when the name says time and not date.
# Date fields of an ISO 8583 message, by their number.
ISO_DATES = {'7': [(r'\d{10}', '%m%d%H%M%S', 'MMddHHmmss')], '12': [(r'\d{6}', '%H%M%S', 'HHmmss')], '13': [(r'\d{4}', '%m%d', 'MMdd')]}


def read_date(text, named=False):
    """(moment, pattern) of a date in any usual way of writing it, or None. `named`: what when() says about the field's name, or True."""
    text = str(text).strip()
    for looks, python, pattern in named if isinstance(named, list) else DATES + (PLAIN_DATES if named else []) + (CLOCK if named == 'time' else []):
        if not re.fullmatch(looks, text):
            continue
        plain = re.sub(r'(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?$', '', text) if 'T' in pattern else re.sub(r'(:\d\d)\.\d+$', r'\1', text)
        for python, pattern in ((python, pattern), (python.replace('%d/%m', '%m/%d').replace('%d-%m-%Y', '%m-%d-%Y'), pattern.replace('dd/MM', 'MM/dd').replace('dd-MM-yyyy', 'MM-dd-yyyy'))):
            try:
                return datetime.strptime(plain, python), pattern
            except ValueError:
                continue  # 12/22/2026 is month first.
    if named and re.fullmatch(r'1[5-9]\d{8}|2\d{9}', text):
        return datetime.utcfromtimestamp(int(text)), 'epoch seconds'
    if named and re.fullmatch(r'1[5-9]\d{11}|2\d{12}', text):
        return datetime.utcfromtimestamp(int(text) / 1000), 'epoch milliseconds'
    return None


def when(path):
    """What the name of a field says about how its date is written, for read_date: False when it is about no date, 'time' when only about the time of day."""
    if path and len(path) == 1 and str(path[0]) in ISO_DATES:
        return ISO_DATES[str(path[0])]
    return is_time(path) and ('time' if 'time' in words(path[-1]) and 'date' not in words(path[-1]) else True)


def is_time(path):
    """Does the name say when? paymentDate and timestamp do, and so do paid_at and loadedOn."""
    named = words(path[-1]) if path else ()
    return len(path) == 1 and str(path[0]) in ISO_DATES or bool({'date', 'time', 'expiry'} & set(named)) or len(named) > 1 and named[-1] in ('at', 'on') and (named[-2] in ('paid', 'sent', 'made', 'done') or named[-2].endswith('ed') and named[-2] not in ('based', 'located'))


# With one of these in its name, a long number is a number that somebody was given, and no moment or phone.
# The number of who pays is the one of a phone: payerNumber, numero_payeur.
_PAYS = {'payer', 'sender', 'receiver', 'recipient', 'caller', 'debtor', 'depositor', 'payeur'}
_NUMBERED = {'number', 'id', 'reference', 'code', 'serial', 'account', 'receipt', 'token', 'control', 'trace', 'stan', 'rrn', 'key', 'amount', 'balance', 'total', 'meter', 'card', 'policy', 'bill', 'transaction', 'customer', 'subscriber', 'student'}


def kind_of(value, path=()):
    """date, phone, currency, number, boolean, email, address, id, code or text. '' when the sample does not say."""
    if isinstance(value, bool):
        return 'boolean'
    if value is None:
        return ''
    named = words(path[-1]) if path else ()
    text = str(value).strip()
    if text.lower() in PLACEHOLDERS or re.fullmatch(r'(?i)\{\{?.*\}?\}|<.*>|\[.*\]|(?:x|\*)+', text):
        return ''
    if read_date(text, when(path)) or re.fullmatch(r'1[5-9]\d{11}', text) and not _NUMBERED & set(named):
        return 'date'  # 1766390400000 is a moment, whatever it is called.
    if isinstance(value, (int, float)):
        return 'phone' if 'phone' in named and len(text) >= 8 else 'number'
    if text.upper() in CURRENCIES and text == text.upper():
        return 'currency'
    if re.fullmatch(r'[^\s@]+@[^\s@]+\.[a-zA-Z]{2,}', text):
        return 'email'
    if re.match(r'(?i)https?://', text):
        return 'address'
    if re.fullmatch(r'(?i)[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', text):
        return 'id'
    # A meter number can look like 0412 883 746 as well. With a plus, or in a field that is about no such number, it is a phone.
    if re.fullmatch(r'(?:\+|00)[1-9]\d{9,13}', text) or re.fullmatch(r'0[1-9]\d{7,9}', text) and (not _NUMBERED & set(named) or _PAYS & set(named)) or {'phone', 'contact'} & set(named) and re.fullmatch(r'\+?\d[\d\s-]{6,16}\d', text):
        return 'phone'
    if re.fullmatch(r'2[2-6]\d[1-9]\d{7,8}', text) and not _NUMBERED & set(named):
        return 'phone'  # An African country code without a plus.
    if re.fullmatch(r'(?i)true|false', text):
        return 'boolean'
    if re.fullmatch(r'-?\d{1,12}\.\d{1,4}', text):
        return 'number'
    if re.fullmatch(r'\d+', text):
        return 'digits'
    return 'text' if re.search(r'\s', text) or not re.search(r'\d', text) else 'id'


# What can go into a field that needs a certain kind. Anything can go into a field that takes text.
TAKES = {'date': {'date'}, 'currency': {'currency'}, 'email': {'email'}, 'address': {'address'}, 'number': {'number', 'digits'}, 'phone': {'phone', 'digits'}, 'boolean': {'boolean'}}


def fits(target, source):
    """Could this source fill this target, going by their samples? An empty sample never rules anything out."""
    return not target or not source or target not in TAKES or source in TAKES[target]


def _phone(text):
    return re.sub(r'\D', '', str(text)).lstrip('0')


def comparable(value):
    """What two ways of writing the same thing have in common. Equal keys only say that a closer look is worth it."""
    if isinstance(value, bool) or value is None:
        return ()
    text = str(value).strip()
    keys, digits = {text.casefold()}, re.sub(r'\D', '', text)
    if 7 <= len(digits) <= 15:
        keys.add('~' + digits[-7:])
    moment = read_date(text, True)
    if moment:
        keys.add('@' + moment[0].date().isoformat())
    if re.fullmatch(r'-?\d{1,15}(\.\d+)?', text):
        keys.add(f'={float(text):g}')
    return keys


def same_value(target, source, target_path=(), source_path=()):
    """Do both samples hold the same thing, however it is written? Only for values that would not be equal by chance."""
    if isinstance(target, bool) or isinstance(source, bool) or target is None or source is None:
        return False
    a, b = str(target).strip(), str(source).strip()
    kinds = kind_of(target, target_path), kind_of(source, source_path)
    if not all(kinds):
        return False
    if kinds == ('date', 'date'):
        one, two = read_date(a, when(target_path) or True), read_date(b, when(source_path) or True)
        return bool(one and two) and (one[0] == two[0] or one[0].date() == two[0].date() and ('HH' not in one[1] or 'HH' not in two[1]))
    if 'phone' in kinds:
        one, two = _phone(a), _phone(b)
        short, long = sorted((one, two), key=len)
        return len(short) >= 7 and long.endswith(short) and len(long) - len(short) <= 4
    if a.casefold() == b.casefold():
        return len(a) >= 3 and a.casefold() not in SUCCESS_CODES and a.casefold() not in ('false', 'failed', '100', '123')
    if set(kinds) <= {'number', 'digits'}:
        try:
            return float(a) == float(b) and abs(float(a)) >= 100 and float(a) != 100 and len(re.sub(r'\D', '', b)) <= 9
        except ValueError:
            return False
    return False
