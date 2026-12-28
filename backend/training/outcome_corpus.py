"""How partners explain the values of a result: what our own outcome reader is trained with (train_outcome_reader.py).

A line is what stands beside a value: "2 = the draw is being checked". {slots} stand for words that can change. Everything here was written for this purpose:
no partner's document is in it.

done: it worked. waits: nobody knows yet, or somebody still has to do something. refused: it did not work. other: it says nothing about how it went.
"""

SLOTS = {
    'it': 'payment|payment|transaction|transfer|request|purchase|order|bill|invoice|ticket|deposit|collection|premium|fee|fees|contribution|donation|top up|topup|recharge|vend|token|loan|repayment|remittance|booking|registration|application|account|customer|member|bundle|subscription|package|policy|money|amount|credit|debit|instruction|operation|record|receipt|voucher|units|reservation|claim|entry|message|cover',
    'who': 'bank|partner|system|biller|provider|merchant|customer|office|operator|company|core system|shop|school|council|board|receiver|payer|issuer|switch|network|agent|cashier|manager|branch|insurer|back office|head office|supervisor|host|server|scheme|utility',
    'acc': 'account|ledger|bill|invoice|loan|wallet|policy|card|statement|meter|student|member|system|books|core system|customer',
    # It worked.
    'did': 'paid|posted|booked|settled|completed|credited|processed|executed|accepted|approved|successful|confirmed|delivered|finished|finalised|finalized|recorded|registered|applied|captured|received|sold|vended|renewed|activated|issued|created|opened|cleared|done|fulfilled|taken|validated|found|granted|authorised|authorized|disbursed|redeemed|loaded|sent|reconciled|collected|matched|verified|concluded|performed|carried out|passed|succeeded|paid out|closed successfully|put on the account|added to the account|taken over',
    'didf': 'payé|payée|réglé|réglée|soldée|soldé|traité|traitée|validé|validée|accepté|acceptée|effectué|effectuée|enregistré|enregistrée|confirmé|confirmée|terminé|terminée|crédité|comptabilisée|réussi|réussie|exécuté|approuvé|activé|clôturée|livré|trouvé|créé|encaissé|encaissée',
    'didp': 'pago|paga|liquidado|liquidada|processado|processada|aprovado|aprovada|aceite|aceito|concluído|concluída|efetuado|efetuada|registado|registado|registrada|registada|confirmado|confirmada|creditado|lançado|lançada|validado|executado|emitido|encontrado|criado|ativado|quitada',
    'itf': 'paiement|transaction|facture|opération|demande|transfert|virement|commande|client|compte|dossier|abonnement|recharge|achat|versement|montant',
    'itp': 'pagamento|transação|fatura|operação|pedido|transferência|compra|recarga|cliente|conta|contrato|recibo|valor|subscrição|depósito',
    # It did not.
    'bad': 'refused|rejected|declined|failed|denied|cancelled|canceled|aborted|expired|blocked|reversed|returned|invalid|unsuccessful|timed out|voided|dropped|bounced|sent back|given back|turned down|stopped|not possible|unknown|disputed|written off|thrown out|discarded|undone|void',
    'badf': 'refusé|refusée|rejeté|rejetée|échoué|échouée|annulé|annulée|expiré|expirée|invalide|bloqué|écartée|écarté|retourné|inexistant|inexistante|inconnu|inconnue|déclinée|abandonnée|erroné',
    'badp': 'recusado|recusada|rejeitado|rejeitada|falhou|falhado|falhada|cancelado|cancelada|anulado|anulada|expirado|expirada|inválido|inválida|bloqueado|devolvido|inexistente|desconhecido|negado|negada|não autorizado|estornado',
    'why': 'insufficient funds|insufficient balance|not enough money|wrong amount|amount too low|amount too high|limit exceeded|wrong PIN|unknown account|no such account|no such customer|account closed|account blocked|dormant account|customer not found|account not found|invalid account|invalid amount|invalid number|invalid reference|missing field|bad request|format error|system error|internal error|technical error|general error|service unavailable|time out|duplicate|duplicate reference|duplicate transaction|already exists|already used|not allowed|not permitted|access denied|unauthorised|wrong credentials|signature mismatch|bill not found|meter not found|policy lapsed|member unknown|student unknown|product not available|out of stock|no response from the host|host unreachable|expired card|do not honour|suspected fraud|not registered|number not registered|outside working hours|daily limit reached|currency not supported',
    'whyf': 'solde insuffisant|fonds insuffisants|compte inexistant|compte introuvable|compte bloqué|client inconnu|facture introuvable|facture inconnue|montant invalide|montant incorrect|référence invalide|doublon|erreur technique|erreur système|erreur interne|service indisponible|accès refusé|non autorisé|délai dépassé|plafond atteint|numéro invalide|abonné introuvable',
    'whyp': 'saldo insuficiente|conta inexistente|conta bloqueada|cliente não encontrado|fatura não encontrada|contrato inexistente|valor inválido|valor incorreto|referência inválida|duplicado|erro técnico|erro interno|erro do sistema|serviço indisponível|acesso negado|não autorizado|tempo esgotado|limite excedido|número inválido',
    # Nobody knows yet.
    'step': 'confirmed|approved|processed|posted|checked|verified|reviewed|authorised|settled|booked|released|validated|completed|paid|credited|cleared|decided|answered|finished|sent|signed',
    'doing': 'processed|checked|verified|reviewed|handled|validated|settled|posted|worked on|screened|examined|investigated|looked at|forwarded|prepared|reconciled|sent|routed|executed|retried|looked into',
    'doingv': 'matching|checking|verifying|processing|posting|settling|booking|validating|routing|sending|forwarding|clearing|screening|investigating|searching|preparing|reviewing|sorting|syncing|loading|calculating|collecting|delivering|dispatching|reconciling|confirming|approving|printing|activating|provisioning',
    'when': 'later|tonight|tomorrow|soon|within 24 hours|in the next batch|by the night run|with the next file|at the end of the day|within minutes|on the next working day|overnight',
}

MEANINGS = r"""
[done]
what you want to see
what you hope for
that is what you want
the good answer
in
in the {acc}
{it} {did}, {who} notified later
{did}, {who} notified later
le {itf} est émis
émis
émise
billet émis
le billet est émis
emitido
enrolled
enrolled as a member
was a member already
was a customer already
the {who} has it
the {who} has it now
the customer has it
the customer got it
the customer got what he paid for
the customer can use it
the customer can use the {it} now
can be used
can be used now
can be used straight away
usable
ready to use
in use
switched on
turned on
the light is on
the {it} is active
the {it} is running
the {it} is running now
the {it} runs until the end of the month
the {it} is yours
the seat is yours
it is yours
yours
the {it} is on the phone
the airtime is on the phone
airtime loaded
units loaded
the units are on the meter
the token works
the balance went down
the balance of the {acc} went down
the balance of the {acc} went up
the debt went down
the debt is gone
nothing left to pay
nothing more to pay
nothing is owed any more
no balance left
balance is zero
the {it} is fully paid
the {it} is closed and paid
everything is paid
all paid
the money was booked
the money was booked, a part of the {it} is still open
the money was booked, the receipt follows later
the money was booked, but the {it} is not fully paid
the {it} was posted, the receipt follows by e-mail
the {it} was posted, printing takes a moment
{it} posted, balance still open
the money reached the {who}
the money reached its {acc}
reached the {who}
reached the customer
arrived
arrived at the {who}
arrived on the {acc}
landed
landed on the {acc}
the {who} received the money
the {who} was paid
the {who} has been paid
beneficiary paid
paid to the {who}
paid to beneficiary
credited to beneficiary
handed out
handed to the customer
collected by the customer
picked up
picked up by the receiver
receiver took the cash
cash was given out
give the receipt to the customer
give the receipt
you can give the receipt
you can deliver
deliver the goods
deliver the service
you may give the service
release the goods
tell the customer that it worked
nothing to do
nothing more to do
no further action
case closed, all fine
we did what you asked
we did it
we have done it
we have everything
we wrote it to the {acc}
written to the {acc}
entered on the {acc}
stands on the {acc}
shown on the {acc}
the {acc} was updated
the {acc} was credited
the {acc} was topped up
{acc} updated
{acc} credited
{acc} opened
{acc} ready
the {acc} can be used
the {acc} is open and can be used
{acc} is ready to use
matched
matched and {did}
exact match
one match
one {it} has this number
exactly one
exactly one found
one result
we know the {it}
we know him
we know this customer
the {it} is ours
the {it} belongs to us
the {it} is there
is there
it exists
there is one
{it} is known
the number is right
the number is correct
number correct
correct
right
in order
all in order
as expected
clean
clear
good to go
go ahead
continue
proceed
you can pay
you can continue with the payment
can be paid
{it} can be paid
payment is possible
within the limit
signed off
agreed
agreed by the {who}
the {who} said yes
the {who} agreed
the {who} took it
the {who} accepted the money
the {who} let it through
let through
got through
through
perfect
great
thank you
thank you, {did}
thanks
bravo
c'est bon
tout va bien
l'argent est arrivé
argent reçu
le {itf} est sur le compte
le compte a été crédité
bénéficiaire payé
rien à faire
tudo bem
o dinheiro chegou
dinheiro recebido
a conta foi creditada
beneficiário pago
nada a fazer
pode ser usado
malipo yamefika
pesa imefika
mteja amelipa
hakuna kosa
imethibitishwa
imetumwa kikamilifu
{it} {did}
{it} was {did}
the {it} was {did}
the {it} is {did}
the {it} has been {did}
{it} has been {did}
{did}
{did}
{did} by the {who}
{did} on the {acc}
{it} {did} successfully
successfully {did}
success
success
successful
successful {it}
ok
okay
OK, {it} {did}
all good
all is well
everything went well
everything went fine
everything is fine
fine
no error
no errors
no problem
without errors
without problems
no fault
it worked
that worked
worked
yes
yes, {did}
true
positive
positive answer
accepted
accepted and {did}
approved
approved by the {who}
the {who} accepted it
the {who} approved the {it}
the {who} has {did} it
the {who} got the money
the money is on the {acc}
the money has arrived
money arrived
the amount is on the {acc}
the {it} is on the {acc}
the {it} is in the {acc}
we put the money on the {acc}
we booked it
we {did} it
we took it
we have it on the {acc}
the {it} is now on the {acc}
the {it} appears on the {acc}
is on the {acc}
put on the {acc}
added to the {acc}
the {who} has the money
{it} went through
went through
gone through
the {it} got through
the {it} is final
final and {did}
the {it} exists
{it} exists
the {acc} exists
{it} found
the {it} was found
valid
the {it} is valid
{it} valid
known {it}
delivered to the {who}
handed over
paid out
paid out to the {who}
in full
paid in full
fully paid
fully {did}
settled in full
settled
settlement completed
settlement done
money moved
the units were sold
the token is in the answer
the token was given out
the goods were handed over
the service was given
the {it} was made
{it} made
{it} complete
complete
completed
completed without errors
processing completed
processing is complete
processing finished
request processed
request completed
operation successful
operation completed
the {it} succeeded
{it} succeeded
{it} confirmed by the {who}
confirmed
confirmed by the {who}
the {who} confirmed the {it}
already {did}, counts as success
already {did} before, treat as success
already posted (treat as success)
duplicate, but {did}
{did} with a remark
{did} with a warning
success with a warning
{did}, see the receipt
{did}, receipt in the answer
nothing to complain about
green
passed
pass
good
good {it}
affirmative
served
all done
done
finished
ready and paid
closed, everything paid
{it} closed and paid
won
closed won
granted
live
active and paid
honoured
honored
the {it} was honoured
cleared
cleared by the {who}
funds received
money received by the {who}
funds credited
funds were credited to the {acc}
customer credited
beneficiary credited
{it} {didf}
{itf} {didf}
{itf} {didf}
le {itf} est {didf}
la {itf} a été {didf}
{didf}
{didf}
succès
opération réussie
{itf} avec succès
opération effectuée avec succès
tout est en ordre
aucune erreur
pas d'erreur
sans erreur
accord
oui
trouvé
{itf} trouvé
déjà payé, compté comme succès
{itp} {didp}
{itp} {didp}
o {itp} foi {didp}
a {itp} foi {didp}
{didp}
{didp}
sucesso
{itp} com sucesso
operação realizada com sucesso
tudo certo
sem erros
nenhum erro
sim
{itp} encontrado
malipo yamekamilika
imekamilika
imefanikiwa
malipo yamefanikiwa
malipo yamepokelewa
yamelipwa
imelipwa
imekubaliwa
ndiyo
sawa

[waits]
it was not found at once, we are looking for it
not found at first, our team looks for it
the customer is not known yet, our staff looks for him
we could not match it, our people look at it
could not be matched, a person checks it
could not be booked at once, we try again tonight
it did not work at once, we try again by ourselves
in suspense
on the suspense account until we find the customer
sits in the suspense account
unallocated, to be sorted out by our team
our staff looks for it
our team looks at it
somebody at our side sorts it out
parked until we know whose it is
the number is not known, so our team will call the customer
{doingv}
{doingv} the {it}
we are {doingv} the {it}
{doingv} by the {who}
nobody has touched it
nobody has looked at it yet
it arrived here
it is here, nobody has touched it
in limbo
limbo
we are looking for the {it}
we are looking for the customer
looking for the customer it belongs to
on the list, no seat yet
le client est sur la liste d'attente
sur liste d'attente
sur la liste d'attente
na lista de espera
we got it and are working on it
we got it and work on it
we got your request and are working on it
we have it and will {step} it
we have it, but nothing is decided
we have your request
we are working on it
we work on it
we are on it
we are looking at it
we are still looking at it
we are checking it
we are checking the {it}
we check it first
we will look at it
we will tell you
we will let you know
we will come back to you
we let you know when it is done
you will hear from us
you will get a message when it is done
the {who} is looking at it
the {who} is still looking at the {it}
the {who} looks at it
the {who} is asking the {who}
the {who} was asked
the {who} has been asked
asked the {who}
with the {who}
with the {who} now
now with the {who}
lies with the {who}
lies at the {who}
at the {who}
at the beneficiary bank
at the receiving bank
at the other bank
at another {who}
between two {who}s
on the way
on its way
on its way to the {who}
on the road
travelling
in between
in the middle
halfway
half done
not there yet
not here yet
has not arrived yet
the money has not arrived yet
the money is on the way
the money is on its way to the {who}
money is held
the money is held until the {who} decides
the money is parked
the money is in between
the money sits in a suspense account
sits in a suspense account until somebody matches it
in a suspense account
in suspense
on a suspense account
on a waiting list
in line
stands in line
in the pipeline
in the batch
in tonight's batch
in the next file
goes out with the next file
goes out {when}
comes {when}
happens {when}
done {when}
is done {when}
until the {who} matched it
until our staff matched it
until somebody looked at it
until the {who} says yes
as soon as the {who} says yes
as soon as the {who} answers
when the {who} answers
if the {who} agrees
our staff looks at it
our staff has to look at it
our staff will look at it
staff has to match it
a colleague has to look at it
goes to a person
a human has to decide
has to wait
has to wait for the {who}
has to wait for the night run
has to wait until {when}
you have to wait
please wait
wait
wait for the callback
wait for our message
hold on
be patient
do nothing yet
do not deliver yet
do not give the service yet
do not send it again
do not repeat it, ask for the status
no need to send it again
ask for the state in some minutes
ask again after five minutes
ask again after a minute
ask again in an hour
come back later
come back in some minutes
look again later
poll again
poll until it changes
retry the query later
entered
entered, nothing else happened
{it} entered
{it} captured, not {step}
{it} registered, not {step}
noted
{it} noted
noted, not {step} yet
written down
written down, not {step}
logged
logged for the {who}
drafted
draft
opened, not {step}
{it} opened
{it} open
still to pay
not paid yet
unpaid until now
waiting for funds
waiting for money
waiting for the money
waiting for the {it}
waiting for documents
waiting for papers
waiting for a signature
waiting for the second signature
waiting for the network
waiting for stock
the customer still has to show his ID
the customer has to show a document
documents missing, waiting
the customer has to do something
the customer has to press a key
the customer has to confirm
the customer has to answer
the customer was asked to confirm
the customer got a prompt
the phone of the customer is ringing
the {who} has to do something
the {who} still has to do something
the {who} has to answer
the {who} has not decided
first the {who}, then the {who}
sent to accounts for a check
sent for a check
sent for approval
sent to the back office
given to the {who} for a check
being looked at
being looked at by the {who}
being sorted out
being fixed, will be tried again
will be tried again
tries again {when}
we try again {when}
we keep trying
trying
trying to reach the {who}
retrying
warming up
starting
about to start
not started yet
started, not finished
running, not finished
long running
takes a while
takes some time
takes up to a day
can take some hours
not sure yet
we do not know yet
we do not know
nobody knows
no news
no news yet
not clear yet
unclear
the {who} did not say
the {who} did not answer in time, the result is open
connection lost, the result is open
the result is open
result open
to be continued
to do
todo
next
on demand
on l'a reçu et on y travaille
nous vérifions
la banque vérifie
chez la banque
en route
attendre
il faut attendre
le client doit confirmer
en attente du client
saisi
saisie, pas encore traitée
recebemos e estamos a tratar
estamos a verificar
o banco está a verificar
no banco
a caminho
esperar
é preciso esperar
o cliente tem de confirmar
registado, ainda não tratado
subiri
tafadhali subiri
tunashughulikia
inaendelea
bado inaendelea
inakaguliwa
pending
pending
pending {it}
{it} pending
the {it} is pending
pending at the {who}
pending {step}
pending approval
pending confirmation from the {who}
pending review
not yet {step}
not yet {step}
not {step} yet
the {it} is not {step} yet
the {it} has not been {step} yet
the {who} has not answered yet
no answer from the {who} yet
no final answer yet
no result yet
not final
not final yet
not finished yet
not decided yet
undecided
unknown yet
still {doing}
still being {doing}
still open
still running
still in progress
still at the {who}
still with the {who}
still on its way
the {it} is still being {doing}
the {it} is being {doing}
is being {doing}
being {doing}
being {doing} by the {who}
{it} is being {doing}
in progress
{it} in progress
in process
in processing
processing
processing
processing {it}
{it} processing
the {who} is processing it
the {who} is working on it
the {who} is checking it
under review
under investigation
under process
under way
underway
under verification
in review
in the queue
queued
queued
queued for the {when}
{it} queued
the {it} is queued for {when}
in transit
on hold
on hold for a check
held
held by the {who}
held for approval
held for a manual check
parked
parked for a check
parked until the {who} decides
suspended until the {who} decides
waiting
waits
waits for the {who}
waits for approval
waits for the {who} to confirm
waiting for the {who}
waiting for confirmation
waiting for approval by the {who}
waiting to be {step}
awaiting {who}
awaiting confirmation
awaiting approval
awaiting settlement
awaiting the answer of the {who}
to be {step}
to be {step} {when}
to be {step} by the {who}
still to be {step}
still has to be {step}
has to be {step}
has to be {step} first
needs to be {step}
must still be {step}
must be {step} by the {who}
the {who} still has to {step} it
the {who} still has to confirm
the {who} must confirm first
the {who} has to look at it
somebody has to look at it first
somebody has to check it first
someone must look at it
a person has to check it
needs a manual check
manual check needed
manual review
needs approval
approval needed
requires approval
requires confirmation
requires a second approval
confirmation needed
will be {step}
will be {step} {when}
will be {step} by the {who}
the {it} will be {step} {when}
the answer follows
the answer comes {when}
the result follows
the result comes by callback
the final result is sent by callback
final answer by callback
the token follows
the token follows by SMS
the receipt follows
result follows {when}
follows {when}
ask again
ask again later
ask again {when}
check again later
check the status later
query the status later
try the status call later
please query the status
use the status call to find out
received
received, not {step} yet
received but not {step}
received and queued
received, will be {step} {when}
received, waiting to be {step}
request received
{it} received, {doing} started
taken in
taken in, the {who} still has to confirm
taken in for processing
accepted for processing
accepted for processing, not final
accepted, not {step} yet
accepted but not {step} yet
accepted, processing
accepted and queued
accepted, settlement in process
accepted, waiting for the {who}
initiated
{it} initiated
{it} started
started
created, not paid yet
created, waits for the customer
new
new {it}
submitted
submitted to the {who}
sent to the {who}
sent to the {who}, no answer yet
forwarded to the {who}
passed on to the {who}
handed to the {who}, no answer yet
scheduled
scheduled for {when}
planned
planned for {when}
planned for tonight
delayed
delayed at the {who}
the {who} is slow
slow, comes {when}
reserved
reserved, not {step} yet
authorised, not captured yet
partly processed, the rest follows
partially paid
partially {step}
partly paid
partially {doing}
part of the {it} is {step}
half paid
open
unconfirmed
unsettled, comes {when}
waiting for the customer to enter his PIN
the customer has to approve on his phone
the customer has not entered the PIN yet
prompt sent to the customer
screening
in screening
at compliance
compliance check
ready for pickup
ready for collection
ready to be paid out
ready, not collected yet
yellow
later
maybe
in doubt
result unknown, ask again
timeout, result unknown, query the status
no answer in time, check the status
outcome unknown
indeterminate
en attente
en attente de confirmation
en attente de validation
{itf} en attente
en cours
{itf} en cours
en cours de traitement
{itf} en cours de vérification
{itf} en cours de traitement
en traitement
en contrôle
en vérification
à valider
à confirmer
à traiter
sera traité plus tard
sera confirmé
pas encore {didf}
pas encore traité
{itf} reçue, pas encore {didf}
reçu, traitement en cours
en file d'attente
en suspens
initié
initiée
pendente
{itp} pendente
em processamento
{itp} em processamento
em análise
em curso
em andamento
em verificação
aguarda
aguarda confirmação
{itp} aguarda confirmação
aguardando
aguardando aprovação
à espera de confirmação
à espera
por confirmar
por aprovar
ainda não {didp}
ainda não processado
ainda em processamento
será processado mais tarde
em fila
recebido, em processamento
iniciado
inasubiri
inasubiri uthibitisho
inashughulikiwa
malipo yanashughulikiwa
bado
bado haijakamilika

[refused]
{itf} déjà {didf}
{itf} déjà soldé
déjà soldé
{itp} já {didp}
{it} already {did}
{it} already paid
already settled
already exists
out
we did not take it
belongs to another customer
belongs to somebody else
{it} belongs to another customer
the number belongs to another customer
the customer has moved out
moved out
has left
left the {it}
cut off
cut off for good
was cut off
not reachable
{who} not reachable
the {who} could not be reached
unexpected problem
unexpected error
something unexpected happened
it does not belong here
we could not find out what it is for
no room
no place left
full
fully booked
plus de place
il n'y a plus de place
complet
não há lugar
esgotado
archived
saiu
something is wrong
something is wrong with your request
something is wrong with the {it}
something is wrong on our side
something is wrong on your side
there is something wrong
there is a mistake
there is a mistake in the request
a mistake
your mistake
our mistake
your side is wrong
your request is wrong
your request was wrong
we do not understand it
we do not understand the request
we cannot read it
we cannot do it
we cannot do that
we cannot take it
we cannot find it
we cannot find the {it}
we do not have it
we do not have this {it}
we do not know it
we do not know this {it}
we do not know him
we do not know this customer
we ignore it
we ignore the {it}
we ignored it
we threw it away
we threw it out
we gave it back
we sent it back
we send the money back
we stopped it
ignored
nobody
nobody has this number
nobody has it
nobody found
none
none found
none has it
nothing found
no result
no match
no customer with this number
more than one has it
more than one {it} has this number
several found
several {it}s found
not unique
not clear which one is meant
ambiguous
no {it} with this number
empty
the money goes back
the money goes back to the customer
the money will go back
give the money back
give the money back to the customer
you should give the money back
you must give the money back
give it back
pay it back
refund the customer
please refund
return the money
the customer gets his money back
the money was not booked
the money was not taken over
the money did not arrive
the money never arrived
the {it} was given to somebody else
the {it} is gone
the {it} is sold out
sold out
gone
taken by somebody else
somebody else has it
already taken
taken already
too small
too big
too much
too little
too many
too early
too late for that
over the limit
under the limit
beyond the limit
outside the limit
no money
no money on the {acc}
not enough
not enough on the {acc}
the {acc} is empty
the customer has no money
the customer has not enough money
the {acc} is closed for good
closed for good
closed for ever
shut
shut down
the {who} is shut
the {who} is down
down
out of order
broken
does not work
is not working
not working
crashed
the system crashed
the {who} said no
the {who} says no
the {who} did not want it
the {who} did not agree
the {who} threw it out
the {who} sent it back
returned by the {who}
returned by beneficiary bank
withdrawn
withdrawn by the {who}
withdrawn by sender
taken back
taken back by the {who}
pulled back
recalled
called off
the customer changed his mind
the customer did not answer
the customer did not confirm in time
the customer was too slow
the customer hung up
the customer pressed no
wrong key
the prompt ran out
ran out of time
ran out
runs already
{it} runs already
is running already
exists already
has one already
was there before
was paid before
{it} was paid before
invoice was paid before
sent twice
sent before
twice
second time
the same {it} came before
we had this one before
not our customer
not ours
not our {it}
not one of ours
not on the list
on the black list
blacklisted
barred
banned
locked
the {it} is locked
not in the system
not there
is not there
is missing
missing
something is missing
a field is missing
fields missing
half of it is missing
nonsense
rubbish
does not fit
does not match
the names do not match
mismatch
different
too different
not the same
not the right {it}
not right
not good
bad
bad number
stop
stopped
do nothing, it failed
do not try again
do not send it again, it is refused
try with another {it}
try another number
correct it and send it again
send it again with the right data
check your data
check the number
check the number and try again
call us
call support
contact support
contact us
quelque chose ne va pas
nous ne connaissons pas ce client
nous ne connaissons pas ce compte
on ne trouve pas
rendre l'argent au client
l'argent est rendu
rendu au client
retiré par le client
trop tard
trop petit
trop grand
déjà payé
algo está errado
não conhecemos este cliente
não encontramos
devolver o dinheiro ao cliente
o dinheiro volta
retirado pelo cliente
tarde demais
já foi pago
haijulikani
hatujui
mteja hajulikani
rudisha pesa
pesa imerudishwa
imekatishwa
imefutwa
muda umeisha
{it} {bad}
{it} was {bad}
the {it} was {bad}
the {it} is {bad}
the {it} has been {bad}
{bad}
{bad}
{bad}
{bad} by the {who}
{bad}, see the reason
{bad}, see remark
{bad}, see the text
{bad}: {why}
{why}
{why}
{why}
{why}
{why}
{why}, {bad}
{it} {bad}: {why}
failure
fail
failed
error
error
error in the {it}
errors
an error
an error happened
an error occurred
any error
technical failure
problem
a problem
problem with the {it}
something went wrong
went wrong
it did not work
did not work
that did not work
not {did}
not {did}
the {it} was not {did}
{it} not {did}
the {it} is not {did}
the {it} could not be {did}
could not be {did}
could not be found
cannot be {did}
can not be {did}
was never {did}
never {did}
nothing was {did}
nothing was booked
nothing was sold
nothing happened
no {it} was made
no {it}
no money moved
the money was not taken
no
no, see the reason
false
negative
negative answer
not ok
not found
{it} not found
not known
the {it} is not known
the {it} does not exist
{it} does not exist
there is no such {it}
no such {it}
unknown {it}
{it} unknown
invalid {it}
invalid
wrong {it}
wrong
incorrect
incorrect {it}
missing {it}
bad {it}
the {who} refused it
the {who} refused the {it}
the {who} rejected it
the {who} declined
the {who} does not want it
we refuse it
we refused it
we do not want it
we do not take it
we did not take the {it}
we could not {step} it
unable to {step} it
unable
unable to process
not able to {step} it
not enough money on the {acc}
the money went back
the money goes back to the {who}
returned to sender
returned to the {who}
returned to the payer
refunded
refunded to the customer
{it} refunded
reversed
reversal
charged back
cancelled by the customer
cancelled by the {who}
the customer said no
the customer did not approve
the customer cancelled
not approved
not accepted
not authorised
not permitted
not allowed
not eligible
not possible
not valid
not registered
not successful
unsuccessful
without success
expired
the {it} expired
too late
too late, {it} closed
timed out
gave up
given up
abandoned
stopped by the {who}
blocked by the {who}
caught by a check
fraud
the {it} is closed
lapsed
the {acc} is blocked
the {acc} is closed
duplicate
duplicate {it}
already paid before, refused
was sent before
{it} exists already
too many attempts
too many requests
dead
lost
red
closed lost
do not deliver
do not give the service
void
{itf} {badf}
{itf} {badf}
le {itf} est {badf}
la {itf} a été {badf}
{badf}
{badf}
{whyf}
{whyf}
{whyf}
échec
échec du {itf}
{itf} échoué
erreur
une erreur est survenue
non
non {didf}
{itf} non {didf}
non trouvé
introuvable
n'existe pas
le {itf} n'existe pas
le {itf} n'a pas été {didf}
rejet
refus
refus de la banque
{itp} {badp}
{itp} {badp}
o {itp} foi {badp}
a {itp} foi {badp}
{badp}
{badp}
{whyp}
{whyp}
{whyp}
falha
falha no {itp}
erro
ocorreu um erro
não
não {didp}
{itp} não {didp}
não encontrado
{itp} não encontrado
não existe
recusa
haijafanikiwa
imeshindikana
malipo yameshindikana
imekataliwa
haipo
hapana
kosa

[other]
who pays
how it was paid
kind of customer
kind of {it}
type of {it}
main meter
sub meter
new tariff
old tariff
first class
second class
morning
evening
night tariff
small
medium
large
red wine
blue
household
industry
farm
school
hospital
shop
village
town
kilogram
litre
piece
box
prepaid
postpaid
prepaid meter
postpaid meter
cash
card
mobile money
bank transfer
cheque
credit card
debit card
voucher
individual
company
corporate customer
private customer
male
female
gold
silver
standard
premium
basic plan
domestic
international
water
electricity
gas
television
rent
tuition
exam fee
monthly
weekly
daily
yearly
one time
per month
English
French
Portuguese
Swahili
Kenya
Uganda
shillings
dollars
local currency
USSD
web
app
branch
agent
teller
online
savings account
current account
loan account
wallet
passport
national ID
driving licence
phone number
meter number
account number
north
south
city
rural
first name
last name
version of the message
test system
live system
day
month
year
hours
minutes
number of units
kilowatt hours
adult
child
economy
business class
single
return ticket
high priority
low priority
normal
express
sender pays the charges
receiver pays the charges
shared charges
prépayé
postpayé
espèces
carte
particulier
entreprise
mensuel
dinheiro
cartão
particular
empresa
mensal
"""
