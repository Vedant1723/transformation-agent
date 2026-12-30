# From a contract to the onboarding record of a biller

`POST /api/v2/biller-ai/onboarding` makes the complete record of a biller from its contract. Nothing is saved.

```
{ "opco": "KE",
  "document": <the answer of POST /transformations/documents>,
  "answers": { "msisdn": "100200300", "api:refund": "ReverseTxn", "api:rates": null },
  "environment": "UAT" }
```

The answer has the `record` and a `report`. With BACKBONE it has the `templates` too, because a BACKBONE mapping has no pass-through that could hold them.

| In the report | What it is |
|---|---|
| `missing` | The contract does not say it, and nobody can work it out. The value stays empty. `complete` is false until it is answered. |
| `confirm` | There is a value, and somebody has to look at it: a name that was chosen, a field that was added to our request. |
| `later` | The partner wants it, and the record does not have it yet: a login with a token, or an encrypted message. |
| `fromContract` | The value and the words of the contract. |
| `derived` | The value and how it was worked out. |
| `defaults` | The same for every biller, because the contract says nothing else. |
| `notUsed` | Settings of the contract that have no place in the record, such as a ledger account. |

`answers` count more than the contract. A key is a field of the biller, or `api:` and the name of the API in the contract: the name that the platform uses for it, or `null` to leave it out.

## The rules

`backend/app/biller_ai/onboarding_rules.json` has one rule for every value of the record, in the order of the record. `GET /api/v2/biller-ai/onboarding/rules` shows them. To change a default, change the file.

| Kind | Meaning |
|---|---|
| `default` | The same for every biller. With `said`, the setting of the contract counts when it is there. |
| `contract` | The contract has to say it. With `required`, it is asked for. |
| `derived` | Worked out. `how` says it. |
| `system` | The platform fills it in: dates, and who changed it. Always null. |

`status` is always `DISABLED`: a new biller starts switched off, whatever the contract says.

## What is worked out

**Names.** `routeId`, `partnerForm`, `downstreamName` and the address of the account are the code. A pass-through is `{code}-{api}-{seq}`, its template `{code}-{code}-{api}-{seq}`, a form `{code}_{api}`, and the url of a mapping is the name of the API in small letters: `/lookup-details1`.

**APIs.** What an API does decides its name: a lookup is `LookupDetails`, then `LookupDetails1`, a payment `ProcessTxn`, a status check `TxnStatus`. When the money is pulled they are `ProcessTxnPull` and `TxnStatusPull`. Any other one gets a name that a live biller uses when the words fit (`apiNames` in the rules), and it has to be confirmed. When no name fits, it is left out and asked for. An API that only gives a token is in no flow. One that the partner calls is no API of ours.

**Flow.** The lookups in the order in which one needs the answer of another, then the payment. `fetchRequirement` is what the contract says. Otherwise it is MANDATORY with a lookup, and UNSUPPORTED without one.

**Address.** The pass-through is always called with POST. The method of the partner is in the template. When the address has parts that change, or with GET, `transformURL` is true and the template has the path. Otherwise the template has the domain, and the pass-through the path.

**A list as the answer.** A template cannot read a list that has no object around it. `accessRequestParams` is set then, and the list is `responseBody`. An empty list is no success.

**Answers.** A lookup gives `st, msgid, msg, additionalInfo`, a payment, a status check and `ReverseTxn` give `st, msgid, msg, txnRes`. When the contract says that a good answer to the payment only takes it on, `processingStatus` is `QUEUED`, and never `PROCESSED`.

**Forms.** A form asks for what the partner needs and the platform does not have (`ourOwn` in the rules):

| Where the value comes from | Field |
|---|---|
| The customer types it | visible, editable |
| A list of an earlier lookup | visible, type `array`, `prevResKeyHierarchy` is the list; the customer reads the name beside the code |
| One value of an earlier lookup | hidden, from `additionalInfo`; an amount is visible |
| It was asked in an earlier step | hidden, from `additionalInfo.lookupRequest` |

One choice that gives several values has `multiplePrevResKeys`, and says in `prevResKeyListParentHierarchy` where each one goes. Limits and mandatory come from `formFieldMapping`. A pattern is only there when the contract gives one.

## What is never done

- A name, an address or a code of one biller is never used for another one.
- A user, a password, a key, a token or a PIN of a contract is never written into the record. It is asked for.
- A login with a token and the encryption of a message are only reported, under `later`. The templates make the plain message.

## Contracts in our documentation standard

`document_standard.py` reads them: the API inventory, the settings of the Control Room, the environments, `formFieldMapping`, the schemas and the use cases. What the use cases say about a response code decides `processingStatus`, and counts more than what other partners mean by the same code.
