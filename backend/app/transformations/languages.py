"""A French, Portuguese or Swahili line of a partner document, word by word in English, so that one set of rules reads them all.

Not a translation for people: only the words that say what an API does, what a label labels and what a table column holds are
turned into English. Everything else stays as it is, and what a document says is always quoted in its own words.
"""
import functools
import re
import unicodedata

_FRENCH = """
the: le la les l
a: un une
of: de du des d
to: a au aux pour afin vers
by: par selon
with: avec
in: dans en
and: et
or: ou
then: puis ensuite
if: si
that: que qui dont
which: quel quelle quels quelles lequel laquelle
is: est
are: sont
was: ete
has: ont
this: ce cet cette ces ceci
its: son sa ses leur leurs
all: tous toutes tout toute
already: deja
before: avant
after: apres suite
when: lorsque lors quand
on: sur
not: pas non
used: utilise utilisee utilises utilisees sert servant permet permettant permettre
new: nouveau nouvel nouvelle nouveaux nouvelles
call: appel appele appelee appeler
query: consult* interrog* requet*
request: requete requetes demande demander
search: recherch*
retrieve: recuper*
get: obten* obtient
returns: retourn* renvoi* renvoy* restitu*
shows: affich*
list: liste listes lister listing
verify: verifi* verif
validate: valider validation valide*
check: controle controler controles
know: connaitre savoir
provides: fournir fournit fournissant fournis
gives: donne donner donnant indique indiquer communique
see: voir visualiser
find: trouver trouve
read: lire lecture
pay: payer paye payee regler verser
paid: payes payees paies regle reglee
payment: paiement* reglement* versement* encaissement*
buy: acheter achete
purchase: achat achats
sale: vente ventes
sell: vendre vendu
credit: crediter credite
debit: debiter debite
transfer: transfert transferts transferer virement virements
recharge: recharg*
collect: encaisser
deposit: depot depots deposer
withdrawal: retrait retraits
subscribe: souscrire
subscription: souscription* abonnement*
renew: renouveler renouvelle
renewal: renouvellement*
contribution: cotisation*
refund: rembours*
cancel: annul*
reverse: extourn* contrepass*
create: creer cree creation creations
open: ouvrir ouvre ouverture
register: enregistr* inscri* immatricul*
add: ajout*
enrol: enrol*
modify: modifi*
update: maj
delete: supprim* suppression*
change: changer changement*
activate: activer activation
deactivate: desactiv*
suspend: suspendre suspension
block: bloquer blocage
terminate: resili*
send: envoyer envoi envois envoie transmettre transmet
sent: envoye envoyee envoyes envoyees transmis transmise
submit: soumettre soumet soumission
confirm: confirm*
notify: notifi*
inform: informer informe
initiate: initi*
make: effectuer effectue realiser realise
execute: execut*
process: traiter traite traitement
receive: recevoir recoit
start: lancer
report: signaler declarer
mark: marquer
status: statut statuts
state: etat etats
result: resultat resultats
customer: client clients cliente clientele
subscriber: abonne abonnes abonnee souscripteur
member: membre membres adherent adherents
user: utilisateur utilisateurs usager usagers
student: etudiant etudiants eleve eleves
taxpayer: contribuable contribuables
holder: titulaire titulaires
beneficiary: beneficiaire beneficiaires
merchant: marchand marchands commercant commercants
partner: partenaire partenaires
tenant: locataire locataires
insured: assure assures
farmer: agriculteur agriculteurs
account: compte comptes
wallet: portefeuille portefeuilles
card: carte cartes
policy: police polices
contract: contrat contrats
meter: compteur compteurs
line: ligne lignes
bill: facture factures
balance: solde soldes
amount: montant montants
unpaid: impaye impayee impayes impayees
due: du
fees: frais redevance redevances scolarite
debt: dette dettes creance creances
name: nom noms prenom
number: numero numeros
tariff: tarif tarifs
package: forfait forfaits bouquet bouquets
product: produit produits
price: prix
details: detail
information: informations infos renseignements
data: donnees
statement: releve releves
history: historique
receipt: recu recus quittance quittances
order: commande commandes
tax: taxe taxes impot impots
declaration: declarations
active: actif actifs
inactive: inactif
suspended: suspendu suspendue
blocked: bloque bloquee
exists: existe existant
login: connexion connecter
authenticate: authentifi*
authentication: authentification
token: jeton jetons
access: acces
response: reponse reponses retour
example: exemple exemples
success: succes reussite
successful: reussi reussie reussis
error: erreur erreurs
failure: echec echecs
failed: echoue echouee
field: champ champs
parameter: parametre parametres
mandatory: obligatoire obligatoires
optional: facultatif facultative optionnel optionnelle
required: requis requise
length: longueur taille
label: libelle libelles
value: valeur valeurs
method: methode methodes
header: entete entetes
headers: entetes
body: corps
input: entree entrees
output: sortie sorties
code: codes
meaning: signification
purpose: objet objectif but
remark: remarque remarques observation observations
password: motdepasse
yes: oui
no: non
"""
_PORTUGUESE = """
the: o os as
a: um uma
of: de do da dos das
to: ao aos para
by: por pelo pela
with: com
in: em no na
and: e
or: ou
if: se caso
that: que
which: qual quais
is: esta sao
was: foi
this: este esta esse essa deste desta
its: seu sua seus suas
all: todos todas todo toda
before: antes
after: depois apos
when: quando
used: usado usada utilizado utilizada permite serve
new: novo nova novos novas
query: consult*
search: pesquis* busca buscar procura
get: obter obtem obtencao
returns: devolv* retorn*
shows: mostra mostrar apresenta
list: lista listar listagem
verify: verific*
validate: validar validacao valida
know: saber conhecer
provides: fornece fornecer
pay: pagar paga
paid: pago pagos
payment: pagament*
buy: comprar
purchase: compra compras
credit: creditar
debit: debitar
transfer: transferenc* transferir
recharge: recarreg* recarga recargas
deposit: deposito depositos depositar
withdrawal: levantamento levantamentos saque
renew: renovar
renewal: renovacao
refund: reembols*
cancel: cancel* anula*
reverse: estorn* reversao
create: criar cria criacao
open: abrir abertura
register: regist* cadastr* inscr*
add: adicion*
modify: modific* alterar altera alteracao
update: atualiz* actualiz*
delete: elimin* apagar
activate: ativar activar
deactivate: desativ* desactiv*
suspend: suspender
block: bloquear
send: enviar envia envio
sent: enviado enviada enviados
submit: submet* submissao
confirm: confirm*
notify: notific*
inform: informar informa
initiate: inici*
make: efetuar efectuar efetua realizar
execute: execut*
process: process*
receive: receber recebe
status: situacao
state: estado estados
result: resultado resultados
customer: cliente clientes
subscriber: assinante assinantes
member: membro membros
user: utilizador usuario
student: estudante aluno
taxpayer: contribuinte
account: conta contas
wallet: carteira
card: cartao cartoes
policy: apolice
contract: contrato
meter: contador
bill: fatura factura faturas
balance: saldo saldos
amount: valor montante
debt: divida
fees: taxas propinas
name: nome
number: numero
data: dados
information: informacoes informacao
details: detalhes
history: historico
receipt: recibo
order: encomenda
active: ativo activo
suspended: suspenso
blocked: bloqueado
exists: existe
authenticate: autentic*
transaction: transac*
response: resposta respostas
request: pedido pedidos requisicao
example: exemplo exemplos
success: sucesso
error: erro erros
failure: falha
field: campo campos
parameter: parametro parametros
type: tipo
mandatory: obrigatorio obrigatoria
optional: opcional
length: tamanho comprimento
description: descricao
value: valores
method: metodo
headers: cabecalhos cabecalho
body: corpo
code: codigo codigos
"""
_SWAHILI = """
customer: mteja wateja
member: mwanachama wanachama
student: mwanafunzi wanafunzi
account: akaunti
balance: salio
debt: deni madeni
status: hali
payment: malipo
transaction: muamala miamala
purchase: ununuzi manunuzi
registration: usajili
bill: ankara bili
fee: ada
tax: kodi
name: jina majina
number: namba nambari
amount: kiasi
receipt: risiti stakabadhi
reference: kumbukumbu
phone: simu
meter: mita
water: maji
electricity: umeme luku
school: shule
date: tarehe
information: taarifa habari maelezo
new: mpya wapya
service: huduma
this: hii hiki huu
of: ya za wa la cha vya
by: kwa kwenye
and: na
if: kama iwapo
or: au
request: ombi maombi
response: jibu majibu
example: mfano mifano
error: kosa makosa hitilafu
success: mafanikio imefanikiwa
mandatory: lazima
optional: hiari
type: aina
length: urefu
"""
# Swahili puts who and when in front of a verb: hutafuta, inatafuta and kutafuta are all "searches".
_SWAHILI_VERBS = """
searches for: tafut
checks: angali kagu
verifies: hakik thibitish
pays: lip
buys: nunu
registers: sajil
opens: fungu
returns: rudish
gets: pat chuku
shows: onesh onyesh
gives: to-a
sends: tum-a
receives: poke
cancels: ghair batil
deletes: fut-a
changes: badil rekebish
used to: tumik
"""
_SWAHILI += '\n'.join(f"{line.partition(': ')[0]}: " + ' '.join(before + verb.replace('-', '') + ('' if verb.endswith('-a') else '*') for verb in line.partition(': ')[2].split() for before in (
    '', 'hu', 'ku', 'ina', 'inayo', 'ita', 'itaka', 'ime', 'una', 'ana')) for line in _SWAHILI_VERBS.strip().splitlines())
# Words that only one of the languages has. English ones count against a translation, so that an English sentence is never touched.
_ENGLISH = set("""the of and to is are was be been this that these with by for from in on an it its when which who whose if whether not has have will can may must should or as at used use uses using
returns return gets get checks check verifies verify validates creates create payment payments customer account status request response field mandatory your you we our they before after all any each only both""".split())


def _read(table):
    exact, stems = {}, {}
    for line in table.strip().splitlines():
        english, _, words = line.partition(': ')
        for word in words.split():
            (stems if word.endswith('*') else exact).setdefault(word.rstrip('*'), english)
    return exact, stems


LANGUAGES = {'fr': _read(_FRENCH), 'pt': _read(_PORTUGUESE), 'sw': _read(_SWAHILI)}
# Short words that are the same in several languages say little about which one it is.
_WEAK = {'a', 'o', 'e', 'de', 'en', 'no', 'as', 'la', 'le', 'du', 'des', 'on', 'code', 'codes', 'declarations', 'retour', 'data', 'non', 'don', 'est', 'son', 'sale', 'per', 'but', 'pay', 'credit', 'debit'}


def bare(text):
    """Without accents, and with the plain apostrophe."""
    text = unicodedata.normalize('NFKD', str(text)).replace('’', "'").replace('œ', 'oe')
    return ''.join(c for c in text if not unicodedata.combining(c))


def _word(word, exact, stems):
    if word in exact:
        return exact[word]
    for size in range(len(word), 3, -1):
        if word[:size] in stems:
            return stems[word[:size]]
    return None


def _language(words):
    """The language that most words belong to, or None for English and for what cannot be told."""
    english = sum(w in _ENGLISH for w in words)
    best = None
    for name, (exact, stems) in LANGUAGES.items():
        hits = sum(1 for w in words if w not in _WEAK and w not in _ENGLISH and _word(w, exact, stems))
        # With a clear word, the small ones count too.
        hits += sum(.5 for w in words if w in _WEAK and w in exact) if hits else 0
        if hits > english and (best is None or hits > best[0]):
            best = (hits, name)
    return best[1] if best else None


@functools.lru_cache(maxsize=8192)
def english(text):
    """The text with the words that matter in English. English text comes back as it is, only without accents."""
    plain = re.sub(r"(?i)\b(codes?|messages?|parametres?|donnees|statut|libelle) (?:de |d'|du )?retour\b", r'response \1', re.sub(r'(?i)\ben[- ]?tetes?\b', 'headers', bare(text)))
    # Words for an address that no English text has.
    plain = re.sub(r"(?i)\bpoints? d'acces\b|\bpontos? de acesso\b", 'endpoint', re.sub(r"(?i)\b(?:adresse|url|endereco) (?:de )?base\b", 'base url', plain))
    if len(plain) > 4000:
        return plain
    # "Réponse (400 Bad Request)" is French: the words after an HTTP status are always English.
    words = re.findall(r"[a-z]+", re.sub(r'\b[1-5]\d\d[ :-]+[a-z]+(?: [a-z]+){0,2}', ' ', plain.lower()) if re.search(r'[1-5]\d\d', plain) else plain.lower())
    name = _language(words) if words else None
    if name is None:
        return plain
    exact, stems = LANGUAGES[name]
    plain = re.sub(r'(?i)\bmises? a jour\b|\bmettre a jour\b|\bmet a jour\b', 'update', plain)
    plain = re.sub(r'(?i)\ba partir (?:de|du|des|d)\b', 'by', plain)
    plain = re.sub(r"(?i)\bpermet(?:tent|tant|tre|te|tem|tir)?(?: aux? [\w-]+| a l'[\w-]+| ao [\w-]+| ao?s [\w-]+)? (?:de |d')", 'used to ', plain)
    plain = re.sub(r'(?i)\bmots? de passe\b', 'password', plain)
    plain = re.sub(r'(?i)\bchiffre d.affaires\b', 'turnover', plain)
    plain = re.sub(r"(?i)\b([ldnsjmtc]|qu)'(?=\w)", lambda m: {'l': 'the ', 'd': 'of '}.get(m[1].lower(), ''), plain)
    if name == 'fr' and re.search(r'(?i)\b(?:prets?|credits?|emprunts?|echeances?)\b', plain):
        plain = re.sub(r'(?i)\bremboursements?\b', 'repayment', plain)

    def turn(match):
        word = match[0]
        found = _word(word.lower(), exact, stems)
        if not found:
            return word
        return found.capitalize() if word[0].isupper() else found
    return re.sub(r'[A-Za-z]+', turn, plain)
