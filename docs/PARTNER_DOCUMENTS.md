# Partner documents to tested transformations

All paths are under `/transformation-agent/api/v2/transformations`. No new properties and no database migration are needed.

| Call | Purpose |
|---|---|
| `POST /documents` | Read a partner document and return its operations, samples and field rules |
| `GET /presets`, `POST /presets` | The organisation's standard API formats (list; save or delete) |
| `GET /documents/jobs/{job}` | How far a long document is, and the document itself when it is read. See [Large documents](#large-documents) |
| `POST /documents/parts` | One part of a large document. See [Large documents](#large-documents) |
| `POST /documents/plan` | The document's mapping plan in the planning prompt's format; with `plan`, runs the prompt's final check on a plan written elsewhere; with `include_prompt`, returns the filled-in prompt |
| `POST /documents/choice` | What a person says an operation is: one of the standard APIs, or `null` for none. See [Learning from choices](#learning-from-choices) |
| `POST /onboard` | Build and test the request and response transformations for one operation; with `plan`, follow that operation's plan |
| `GET /model` | Now also returns `data.field_model`: what has been learned and how well it works |
| `POST /contracts/classify` | Which contract up to 100 payloads are: `lookup`, `payment` (process transaction) or `other` |
| `GET /contracts/presets`, `POST /contracts/presets` | Fields to add into `customerParameters` or `orderDetails`: built in, learned, and saved ones (save or delete) |
| `POST /contracts/append` | Add a preset's fields into a payload's `customerParameters` or `orderDetails` |

## Documents

Send `{"filename": "partner.pdf", "content": "<base64>"}`, at most 10 MB before encoding. What is in the file counts, not its name.

| Kind | Read |
|---|---|
| Documents | PDF, Word (`.docx`, `.docm`, `.doc`), RTF, OpenDocument, PowerPoint, web pages, Markdown, plain text |
| Tables | Excel (`.xlsx`, `.xlsm`, `.xls`), `.ods`, CSV: one sheet for each API, one table for all of them, or several tables in a sheet |
| Contracts for programs | OpenAPI and Swagger, WSDL and XSD, Postman, Insomnia, HAR, `.http`, RAML, API Blueprint, SoapUI |
| Around them | E-mails with their attachments, and ZIP archives with up to 40 documents |
| Pictures | Scanned PDFs, PNG, JPEG and TIFF, when the server has OCR |

The header that every call needs ("every API call carries the bearer token") is given to each API that does not say it itself, and never when the document does not say so.

English, French, Portuguese and Swahili are understood. Messages of numbered fields (ISO 8583) are read from their tables and dumps.
Password-protected files are refused with an explanation. Of a PDF, the first 400 pages are read, or as many as 35 seconds allow; of any other
document about 2,500 pages; of a sheet 20,000 rows; and at most 400 APIs. When something was cut, `warnings` says so.

Reading is done by fixed rules inside this service. The file is not kept and is not sent anywhere. Only damage that documents commonly
cause is repaired (wrapped lines, curly quotes, comments, extra commas, `...` placeholders), and every repair is listed in `warnings`.

### Which type the messages have

Ours are JSON. Those of the partner are JSON, XML or ISO 8583, and the page shows the type of every API.

| What the document has | How the type is found |
|---|---|
| A sample | From the sample. ISO 8583 is read as `3=000000`, `DE3: 000000`, `[003] 000000`, `<isomsg>`, JSON with a key for each field, and as it is sent (type, bitmap, values). JSON with numbered fields that goes to an HTTP address stays JSON. |
| Only field tables | From what is said about this API (`Content-Type`, "the request is XML", `.asmx`, `?wsdl`), then from its other side, the other samples and the introduction. The sample is built in that type. When nothing says it, it is JSON, and a warning says so. |

Headers that are shown as JSON (`{"Authorization": "…", "Content-Type": "application/json"}`) and the settings of a program (`process.env.…`) are no message.

`....`, `…`, `. . .`, `etc` and `{....}` stand for what is not shown. In a list or between fields they are left out. As a value, a digital signature for
example, the field stays and is empty. What a sample leaves out like this is added from the field table of that side, and listed in `warnings`.
XML tags that are not closed are closed where it is clear how.

### cURL

`document_curl.py` reads cURL commands in documents and in pasted text: from Postman, a browser, Windows, PowerShell or a terminal, with `-d`, `--data-raw`,
`--data-urlencode`, `--form`, `--json`, `-G` or a heredoc, and with quotes and dashes that Word made pretty. Each address is an API of its own, named by its heading
or its address. What stands below a command is the answer. Several commands pasted at once are read like a document. Which of our APIs one is filled from is found
the way it is for every other API: by what is said about it, its name, its fields and its address.


A proxy in front of the service may refuse large requests with a 413 (ingress-nginx: over 1 MB). Documents can therefore also arrive in
parts; see [Large documents](#large-documents).

### The address

`document_address.py` gives every API its whole `url`. It becomes the `url` of the flow template. It is read from wherever the document says it:

| Where | For example |
|---|---|
| In the section of the API | `POST https://uat.partner.example/v1/pay`, a cURL command, a link behind words, or an address that a line break cut in two |
| In a list somewhere else | A table of the APIs with their addresses at the front or the back. It is matched by the name of the API |
| Once for all APIs | `Base URL: …`, a table of environments, "All requests are sent to …". The path of each API goes behind it |
| In pieces | Server, port and path on lines of their own |
| With a holder | `{{baseUrl}}/pay` or `<server_ip>:<port>`, where another line says what to put there |
| With a holder that lost its brace | `{baseurlK/pay`, `{baseurl/pay`, `baseurl}/pay`. The font of many PDF files hands out `}` as another sign or not at all. `document_braces.py` puts it back, in addresses and in samples. Only when brace and slash are both gone (`{baseurlpay`) nobody can tell |

An address for testing comes before the one for production, and `domains` lists all of them. `path` keeps the address as the document writes it, and `addressNote`
says how the whole one was put together. When the document has no domain, `PARTNER_DUMMY_URL` stands in, with `dummyUrl: true`. The page shows that, and one entry of
the real domain changes every API of the document.

**Who it is from.** `partner` is read by `document_partner.py` from the title, the top and bottom of the pages, the name of the file, the first page and the address, without the words for the kind of
document: "Savings Finance Bank – MNO API Documentation v1.2" is Savings Finance Bank. `plan.about.country` is the country that the document names.

**What changes in it.** `parameters` lists the parts that are different in every call, in the order of the address: `{"name", "in": "path" or "query", "example",
"description", "required"}`. They come from holders (`/accounts/{accountNumber}`, `:id`, `<id>`), from what stands behind the question mark, from tables called
"Path parameters" or "Query parameters", from a column "In", and from OpenAPI, Postman and RAML files. A fixed value such as `channel=AIRTEL` stays as it is, and the
real ID in a cURL command becomes a holder. A GET sends no message, so `request.inAddress` is true and what it asks is only there.

`/transformations/onboard` with `url` (`templateUrl`, or `url` without one) and `parameters` fills each of them the way a field of a message is filled, and answers with
the address as a template in `result.url`. See [The URL](BILLER_AI.md#the-url).

## Standard APIs

The answers of a lookup, a payment and its status have the organisation's own form; see [Our answer](#our-answer). The other built-in formats are made-up examples. Save the real ones once, in the UI or with:

```json
{"id": "ProcessTxn", "name": "Process transaction", "keywords": "payment|pay bill|vend",
 "request": {"...": "..."}, "response": {"...": "..."},
 "status": {"field": "status", "success": "SUCCESS", "failure": "FAILED"}}
```

Omit `id` to add another API. `{"action": "delete", "id": "ProcessTxn"}` returns to the example.

## Which of our APIs an operation is

`backend/app/transformations/purpose.py` decides it by what the operation does:

| Ours | The partner's operation |
|---|---|
| `LookupDetails` | reads any information from the partner's data: a customer, a bill, a balance, what can be bought |
| `ProcessTxn` | processes a transaction, or tells the partner that one was made |
| `CreateAccount` | creates the account of a customer |
| `TxnStatus` | asks about an earlier transaction |
| `AccountStatus` | asks whether an account is active, blocked or closed |

- **The description decides.** The first thing that it says is done counts: "validates the account and posts the payment" is a payment.
- **Without a description,** its name, its fields and its address are read together. Two of them have to agree, or one has to leave no doubt. `plan.basis`
  says what was used, and the page asks to check it.
- **Limits:** a DELETE and a refund are none of ours, a login is no lookup, and a GET pays only when it sends an amount.
- **Everything else is not forced into one of ours.** It comes back in `skipped` with the reason, the partner's own request and response, and
  `suggestion` when one of ours looks likely. The page shows those samples and offers a new template with them.

### Learning from choices

When a person picks another API, or none, `POST /documents/choice` with `{"name", "url", "request", "response", "preset"}` remembers it. The same
operation is then read that way by itself, in the next version of the document or in the one of another country: a person's own choice first, then
what most people chose. An operation that only has the same name elsewhere gets it as a hint. Rows of type `DOCUMENT_API` in `knowledge_items` hold
names and hashes, never sample values, and need no migration.

## Onboarding

Send `preset`, `plan`, and `request`, `response` and `errorResponse` as `/documents` returned them. `country`, such as `UG`, is optional: it decides how phone numbers,
countries and currencies are written where the document does not say it. The page sends the country that is chosen there. For each direction the service:

1. keeps every mapping that the plan is sure of, and matches the rest like a pasted sample: saved scenarios, identical names, the field model, common
   billing terms, and what the document says about a field ("Number printed on the meter" is the account, whatever the field is called);
   what a document says about a field comes before what its name suggests; see [What a document says about a field](#what-a-document-says-about-a-field);
2. adds to our request what only the customer can know; see [Fields that we do not send yet](#fields-that-we-do-not-send-yet);
3. adds checks from the partner's field table (mandatory, length, allowed values, range) on our mapped request fields;
4. makes missing optional fields blank instead of failing, which matters for declined payments;
5. decides from the partner's answer whether it worked; see [Did it work?](#did-it-work). What the partner does not send stays empty in our answer, and
   never shows a value of our example;
6. renders the sample, each mandatory field left empty, the partner's failure response, and empty and longer lists.

`result` has the same shape as `/generate`. A mapping with `check` is a proposal that a person should look at, and `reason` says where it comes from.
`open` lists what is still worth asking the partner: a field that nothing of ours fills, a value that the partner gives us, and a status that the
document does not explain. The other questions in `plan.review` were settled by these steps. Each entry in `tests` has `expected` (`render` or `reject`) and `ok`. When the renderer cannot be reached, the transformations are still returned and `test_problem` says why.

A failed answer in another form, such as `"data": ""` where a good one has an object, does not stop the template. An answer that is a list without an
object around it cannot be built, and `problems` says so.

### What a document says about a field

`field_reader.py` is a small model of our own. It reads the description, the name and the example of a field together, and says which of 50 things it is (the
account, our reference, the fee, who calls …) and how sure that is. `field_sense.py` takes from the same sentence what to write: a fixed value, a default, the values
that the field accepts, how long it is, and how a phone number, a country, a currency, a date or an amount is written. `understanding.py` decides with both.

- **The description counts more than the name.** `accountId: phone number of the player` is a phone number. Where the two do not agree, the field is marked `check`.
- **What cannot be the same for everybody is asked.** An account of ours at the partner, the phone number of somebody else than the payer, the second of two different
  account numbers, the ID of a thing that is no part of a payment, a password, a list of networks without Airtel, another way to pay than ours, and a sample value that belongs to one
  customer, such as a UUID: `check` is true, and `reason` says why.
- **A value from a list:** `01 = Cash, 02 = Mobile money` gives `02`. When no value is clearly ours, it is asked.
- **Sentences count like a table.** "We need the member number (`mem`), and in `t` you put the time as seconds since 1970" describes two fields (`document_prose.py`).
- **In an answer** it finds the field that says how the call went and which of its values are good ones, the text of the partner (also when the call failed), the partner's own
  reference beside ours that comes back, and the state of a payment or an account, translated into our words.
- **Words that it does not know make it unsure,** and what it is not sure of is asked.

It was trained on the sentences in `backend/training/field_corpus.py`, which were written for it: no partner's document is in there, and no other company's model was used.
To change it, add sentences there, then run this in `backend` (it needs `numpy` and `scipy`, the service does not):

```
python training/train_field_reader.py --check    # trains on two thirds of the sentences and tests on the others
python training/train_field_reader.py            # writes app/transformations/field_reader.json.gz
```

`tests/test_generation_exam.py` takes 109 contracts from the document to what both templates write for new inputs, and compares that with what an expert would send. When a
document was read wrongly, write a contract like it there first. That shows whether a new sentence or a new rule helps, and whether it breaks another one.

### What was saved before never stands in the way

A message that somebody saved before is filled the same way again. When that does not fit any more, the side is made from the document alone, and a warning says so
(`without_memory` in `onboarding.py`). `problems` in the answer says why a side is missing, and the Details page shows it.

### What people teach it

`field_lessons.py`. When a template that was made from a document is saved or approved, it shows what each field really was. Where the reader had read something else, or was
not sure, the words of that description become a lesson. From the next document on they are read right, also in other sentences. A person's own lessons come first, then what
most people taught. The names of fields in the live templates teach it as well.

The same message is filled as this person saved it the last time, and `reason` says so. Checks that were taken out stay out, and those that were added are there again.
Only the words of descriptions are kept, without names, numbers, examples or values:
rows of the types `DOCUMENT_FIELDS` and `FIELD_LESSON` in `knowledge_items`, without a migration. Deleting them makes it forget the lessons and nothing else.

### Fields that we do not send yet

`backend/app/transformations/request_gaps.py`. A constant from the document's example would be wrong for everybody else, so nothing is copied from it:

- **The account.** An enquiry or a payment with one field that nothing else explains takes it as the account or the reference that it is about.
- **What only the customer knows,** such as the package that is bought or a list of products, is added to our request: in `orderDetails` of a payment, in
  `customerParameters` of a lookup, otherwise in `customer` or `account`. Each one is marked `check`. Our example gets a value that the field table allows.
- **A number that the partner gave before** ("Returned by the lookup", "Our reference of the quotation") is not our own reference. It is added in the same way.
- **Who calls, and how:** a login, a token, an institution code, a command or a payment method is the same in every call and no question for the customer. The
  document's example stays, marked `check`; without one the field is left open. A payment method whose allowed values include mobile money gets that value.
- **A fixed value** is used when the description gives one: `Always "02"`, `Fixed value: AIRTEL`.

An ID that another API of the document gives, such as `projectId` of a list of projects, is a thing of the partner. It is never filled with our reference, but added to our request.
The same goes for "the value that you received back from section 5.3".

"All four request fields are required", and a list below "Required fields", make these fields required like a column of the table does. "Except" and "optional" are followed.

### How a value is written

Two samples show it, and the description of the field says it: the pattern of a date (`yyyyMMddHHmmss`, epoch milliseconds), a phone number with or without the country code
(`e.g. 254712345678`, "without the leading zero"), a country or a currency by its ISO number, its three letters or its dialling code, two decimals, or an amount in cents. An amount in
cents is marked `check` where the currency has none in practice, such as UGX and RWF. A reference that is longer than the partner accepts is replaced by our shorter one, or cut and marked.

### An API that none of ours fits

`"preset": "Own"` with `plan.about.name` builds both templates for an API such as "Register merchant" or "Reverse payment". Its format is a proposal (`own_format.py`), and the first
warning says so: our request has a `transactionId` and the fields that the partner needs, our response has `status`, `code` and `message` and then the partner's own fields. The page
offers it as *Generate its templates*. It never happens by itself, because somebody has to agree to a new format.

### Our answer

`answer_form.py` puts what a partner's answer says into this form, whatever the partner calls his fields:

```json
{"st": true, "msgid": "200", "msg": "JANE DOE", "additionalInfo": {"customerReferenceNo": "100200300", "fullName": "JANE DOE", "BRANCH": "Kampala"}}
{"st": true, "msgid": "200", "msg": "Payment received", "txnRes": {"partnerResponse": {"STATUS": "200", "TXNID": "T1", "MESSAGE": "Payment received"}, "authCode": "T1", "processingStatus": "PROCESSED"}}
```

| Field | What it gets |
|---|---|
| `st`, `msgid` | `true` and `200` for a success, `false` and `400` for everything else, also for a payment that is still going on |
| `msg` | The text of the partner. A lookup without one gets the name of the customer |
| `additionalInfo` | A map: `customerReferenceNo` and `fullName`, then all other details under the names of the partner. The result code and its text are not repeated |
| `txnRes.partnerResponse` | A map with all that the partner sends, also what only his failed answer has |
| `txnRes.authCode` | The partner's own number for the payment |
| `txnRes.processingStatus` | `PROCESSED`, `REJECTED` or `QUEUED` |

- **The values of a map are texts,** also numbers and yes or no. A missing one is `""`. Lists stay lists. Two fields with one name get the name around them as well: `payer_id` and `payee_id`. Keys and passwords are left out.
- **`processingStatus` is careful.** `PROCESSED` is only written for a success, and `REJECTED` only for a value that the document, its failed example or the live templates show as a refusal, or for every other value when the
  document says "any other code is an error". Everything else is `QUEUED`: a code that nobody mentions, no code at all, and a time-out or a system error, because then nobody knows what became of the money. When the
  *question* about a payment fails (not found, wrong credentials), that says nothing about the payment either.
- **When no refusal is known,** the row has `check`, and `reason` says so.
- A key that somebody adds to `additionalInfo` of the standard API, such as `amountDue`, is filled by what it means instead of by the partner's name.

A plan (`/documents`, `/plan`) uses plain names for these: `status`, `code`, `message`, `partnerReference`, `transactionStatus`, `customer.name`, `customer.accountNumber`. The rest of this page does so too.
A standard API that was saved here in another form keeps that form.

### Did it work?

`backend/app/transformations/reply_outcome.py` sets our status, and `code`, `message`, `transactionStatus` and `accountStatus` follow it. The first of these
that the document has decides:

1. the value of a result code that means success: from the sample, from the description of the field (`200 means success`, `0 = accepted, 1 = refused`) or from the
   list of result codes in the document (`00 | Success`), which `document_codes.py` reads in every language that is understood;
2. the state of the payment, when the document says what it can be: `PENDING, SUCCESSFUL, FAILED`;
3. `"posted": true` or `"error": false`, where the failed example has the opposite;
4. a field that only a good answer has, such as the receipt, the token or the name of the customer;
5. a field that only the failed answer has, such as `error` or `faultcode`. It is added to the good sample, empty, so that the template knows it.

- **PENDING is neither a success nor a failure.** A value for "still going on", such as REQUESTED or SUBMITTED, gives our status `PENDING`, our message `Pending` and our
  `transactionStatus` `PENDING`. That holds for a value that the document explains or shows, or that ISO 20022 defines, and never for one that nobody mentions. Our example has a
  code for success only, so `202` for such a payment is a proposal and marked `check`. A standard API that was saved with its own words has no word for it: there it counts as
  the value for a failure, and `reason` says so.
- **ISO 20022** (`iso20022.py`): `TxSts` ACSC and ACCC are settled, ACSP, ACCP, ACTC, ACWC, ACWP, ACFC, RCVD and PDNG are still going on, everything else is refused. What the document says
  about a code comes first; "e.g. ACSP" is an example and says nothing. When the example of the partner has a code that is not final, that is a question for the partner.
- **What one API explains, the others mean too.** "status is one of PENDING, SUCCESS, FAILED or EXPIRED" at the status API also settles the `status` in the answer of the payment
  (`document_shared.py`), when its value is one of them. An error that the document gives for every API is the `errorResponse` of each.
- **The usual words are a guess.** When the document does not say which value means success, `reason` says that SUCCESS, COMPLETED and so on are only the usual words.
- **`error.code` is what an error is called,** and no sign of a success, also in the sample of a schema, which shows a good and a failed answer in one. `success`, `verified` or
  `profileSaved` say it themselves.
- **The state of a bill or an account,** such as UNPAID, says nothing about the call: it is passed on, and the answer counts as a good one.
- **0 and false of a sample that was built from a field table or a schema** are nobody's values (`built` on the sample, `example` on a field). With a code that the document
  never explains, our status stays a question instead of a guess.
- **A sample that explains its own code,** `<ResponseCode>00</ResponseCode>` beside `<ResponseMessage>Success</ResponseMessage>`, needs no question.
- **An error code that only the failed answer has,** such as `"error_code": "KIT_UNKNOWN"`, becomes our `code` then. Otherwise `code` goes with our status.
- **Our own number that comes back** is not the reference of the partner: `operatorReference` is, beside a `reference` that our request sent.

#### What a value means

Partners say it in endless ways: "2 = the draw is being checked", "GREEN: we accepted the payment and will clear it today". Three parts read that:

| Part | What it does |
|---|---|
| `value_meanings.py` | Finds the values of a field and what is said about each: in its description, a sentence, a table, an annex, a comment in the sample or a bare list below the answer. Also ranges (`1000 to 1999`), classes (`4xx`) and prefixes (`codes that start with W`) |
| `outcome_reader.py` | Our own small model. It reads the words beside a value and says done, waits, refused or something else, and how sure it is |
| `outcome_rules.py` | Chooses the field that decides, also several yes-or-no fields together, and makes the condition of it |

They are read as one list, because that says more than each value alone. The found values are in `values` of the field of the sample. A value that could not be read counts as a failure, is
named in `reason`, and the status gets `check`. When the answer has its results in a list, the first one counts, because one payment is sent, and a warning says so. When the document
explains nothing, what [the live templates teach](BILLER_AI.md#what-a-result-means) is used.

The model is `outcome_reader.json.gz`, 83 KB, and is part of the image. Nothing of a partner's document goes into it. It is trained from sentences that were written for it
(`training/outcome_corpus.py`) and a list of words (`training/outcome_words.txt`), which was drawn from WordNet and read by hand (`training/NOTICE_WORDNET.txt`). To train it again, with
numpy and scipy installed:

```
python backend/training/train_outcome_reader.py --check --each 16000   # on sentences that it never saw, writes nothing
python backend/training/train_outcome_reader.py --each 16000
```

Of sentences that it never saw it gets about 7 in 10 right, and about 96 in 100 of those that it is sure of. That is why only the sure ones go without a `check`. It is no language model.

Only a status that the document explains in words, or by 00 or SUCCESS, is not marked `check`. Our `code` and `message` depend on the same condition and need no look of their
own: when somebody changes the condition of the status in a template, they go along (`Editor.follow` in `template_edit.py`).

**A reply can leave out its text or its code.** `message` and `code` have a fallback that goes with the status: `<#if …?has_content>` what the partner says
`<#elseif` its code means success `>Success<#else>Failed</#if>`. `?has_content` is false for a field that is missing, null or empty.

**Our answer keeps its form.** What the template writes has the fields of the standard API, all of them, in their order, and no other. Only the values follow the partner.
`test_business_outcomes.py` checks that for good and failed replies.

`/documents` says it for every API, also for those that none of ours fits:

```json
"outcome": {"field": "COMMAND.STATUS", "success": ["200"], "pending": [], "present": false, "message": "COMMAND.MESSAGE", "evidence": "The document says: “200 indicates success”", "check": false}
```

`present` means that the field only has to be there. With no `success` and `present` false, the document does not say which value is a good one.

Limits on optional fields are not turned into checks, because a check also rejects a missing value.

## The field model

The service's own model: a logistic regression over words in field names, trained on the live Sculpt templates (see
[BILLER_AI.md](BILLER_AI.md#learning-from-live-templates)) and then on approved mappings, which correct them. It is rebuilt from the database
after every approval and after live templates were read, so all instances agree, a replaced approval stops counting, and there are no model files or GPU jobs. `GET /model` reports
a held-out check once five payloads are approved, and `live` has the one on live templates.

It matches fields. It does not write templates and is not a language model. It is separate from the experimental transformer in `model-runs/`,
which still trains only when `FEEDBACK_AUTO_TRAIN` is enabled and is never activated automatically.

Approvals are shared by everyone using the same backend identity. In ingress mode that is every caller, across countries and partners.

Synthetic examples: `sample-data/partner-documents/`. Tests: `backend/tests/test_onboarding.py` and `backend/tests/test_end_to_end.py`.

## Contracts: lookup and process transaction

Each field name is reduced to what it means (`msisdn`, `mobileNumber` and `phone` are all a phone number), and each contract type is
known by its own fields: `customerParameters`, `customerReferenceNo` and `tenantId` for a lookup; `payer`, `payee`, `txn`, `txnAmount`
and `orderDetails` for a process transaction. A payload that fits neither clearly is `other`. The gateway envelope (`inputRequest`) is
looked inside. `generate` now returns `data.contract`, judged on the organisation's side: the source of a request, the target of a
response.

Presets come in four kinds:

- **Learned:** the `customerParameters` or `orderDetails` fields that appear together in your own transformations, most used first.
  Only field names are read, never values. Approved transformations count double, and rejected ones are ignored.
- **From live templates:** the same, seen in the templates that run in Sculpt.
- **Saved:** presets people save, up to 100. Like the standard APIs and learned mappings, they are shared by everyone using this backend.
- **Common:** a few built-in ones, such as `user_id`, `meterNumber` and `productCode`.

Adding a preset creates `customerParameters` or `orderDetails` when it is missing. Fields that are already there keep their values.
JSON keeps every digit of long numbers and its key order. XML is supported too.

Matching never connects one party of a payment to the other: `payer.name` is not filled from `payee.name`, and likewise for sender and
receiver, debit and credit.

## The document plan

`backend/app/transformations/prompts/document_plan.md` is the planning prompt, kept word for word. `document_plan.py` applies its
rules by fixed code, so no outside model is needed. `POST /documents` returns the plan with each operation (`plan`, `skipped`, `review`),
and `POST /onboard` with `plan` follows it.

- **Classification** and the standard API: see [Which of our APIs an operation is](#which-of-our-apis-an-operation-is). LOOKUP reads or validates (a status
  check is a lookup), PROCESS_TRANSACTION pays, posts, confirms, reverses or records, CREATE_ACCOUNT creates the account of a customer. OTHER and
  UNCERTAIN are listed in `skipped` with a reason. In the UI a person can still choose a standard API for them.
- **Evidence:** each operation, rule and result code carries an exact quote from the document. A result code with no quote gives no
  condition, and our status is then a question.
- **Never guessed:** a field is mapped only when the name is the same, a known alias, or the same billing meaning, from the field's
  name or its description ("your unique transaction reference"), and exactly one field fits. Anything else goes to `unmapped` with a
  question; mandatory ones are `blocking`. `/onboard` proposes something for them, marked `check`.
- **Secrets:** passwords, tokens, keys, PINs and credentials are `REDACTED` in samples, quotes, the prompt and the returned text.
- **Final check** (`document_plan.check`), on every plan, including one a model writes from the prompt: paths not in their sample or
  standard API are removed, quotes not in the document are removed, only the documented keys are kept, and every target field appears
  exactly once, in mappings, conditions or unmapped.

## Documents with pictures, tables and text

Only what the plan needs is used. Everything else is left out, and the page of the document lists the sections that gave nothing.

- **Each API's own section** is kept, without figure captions and without lines that carry an email address.
- **From everything else,** only what applies to every call is kept: authentication, encryption, base URLs and environments, and
  result-code tables (such as an error-code appendix). Revision history, contents pages, contact lists, glossaries, introductions,
  disclaimers and sign-offs are left out. This extract is all the plan reads, all quotes are checked against, and all a model is given
  through the prompt. Personal contact details never reach any of them.
- **Tables** are used when they document fields, headers or result codes. Others, such as revision history, contacts or sign-off
  tables, are ignored.
- **A cell with three things in it,** such as "email / string / mandatory", is read as the name, the type and whether it is needed.
- **What is printed across the page,** such as CONFIDENTIAL, is no text. Its letters used to land in the middle of addresses and names.
- **Pictures** count only when they hold a sample:
  - With OCR (Tesseract) on the server, a picture's text is used only if it is valid JSON or XML after repairing the quote damage OCR
    leaves. Logos, diagrams and photos are dropped.
  - Field names read from a picture are checked against the operation's field table: a name one letter off a documented field is
    corrected (`ramount` → `amount`), and the correction is reported.
  - Every sample read from a picture becomes a review question naming its page. It is blocking when no field table confirms its names.
  - Without OCR, or when a picture cannot be read, the sample is never guessed: a blocking question says which sample is a picture, on
    which page, and asks for it as text.
- **OCR is optional.** Build the image with `--build-arg INSTALL_OCR=true` to install Tesseract, and set `DOCUMENT_OCR=off` to turn it
  off. While somebody waits for the answer it starts no picture after 30 seconds, because a proxy gives up after 60. In the background it reads
  all pages of a scanned manual. Lines of a sample that make no sense are read a second time, larger and smaller. Each picture runs in its own process with a 20-second limit, and nothing leaves the server.

## Fields matched by what they mean

`app/transformations/semantic.py` has our own embeddings. A field becomes a vector from the words of its name and its description, the things of our glossary that
these words speak of, the letters of its name (acct is near account), and the shape of its example. The name and the description count most. The vectors are built in some
milliseconds from the glossary in that file, `billing_terms.py`, the standard APIs, those that somebody saved included, and the mappings that people approved. No model or
service from outside is used, and nothing is downloaded. They are built again when an approval or a saved standard API changes; rejected and replaced approvals no longer count.

The order is: explicit mapping, approved mapping, exact name, field model, billing terms and the rules around them, and embeddings last. They only fill what is still open.

- **A match is used only** with a cosine of at least 0.56 (`SEMANTIC_MIN_SCORE`), at least 0.12 ahead of the second (`SEMANTIC_MIN_MARGIN`), and a word that says what the field is:
  id, number and code alone are never enough. Its confidence is at most 0.80, its reason names the words, "Similar meaning: subscriber, phone", and it is always marked to be checked.
- **A word that nobody taught leaves the field open.** "Name of the mother of the customer" is close to the name of the customer, and is not it.
- **Never mixed up,** however alike: what was paid and what is still due, who pays and who is paid, debit and credit, our reference and the partner's, the date of the
  payment and another date, one sum and another (fee, tax, maximum), values of different types. `unsafe` says why.
- **What stays open** has `candidates` in its mapping row: the three likeliest fields with their scores and words. `unmapped_fields` is a list of names as before.
- **For the API:** `POST /generate` takes `descriptions` and `field_types` by field name, both optional. They belong to the partner: the target of a REQUEST, the source of a RESPONSE.
  `use_meaning: false` turns this step off.

`tests/semantic_cases.py` has fields with unusual names in English and French, and traps. On the part that was written last and measured once, 12 of 16 fields were
filled and none of 19 traps. When a real field is matched wrongly, add it there first, with a made-up name.

## What a document says, and what it leaves open

`app/transformations/document_facts.py` cuts a document into passages with their heading and page, and searches them for ten topics: `amount_unit`, `currency`, `date_format`, `timezone`,
`msisdn_format`, `authentication`, `duplicate_handling`, `timeout_retry`, `pending_status` and `reversal`. Each operation has them in `facts`:

```json
{"topic": "amount_unit", "status": "STATED", "page": 22, "quote": "Amount in cents", "heading": "10.4 Pay bill", "confidence": 0.91}
{"topic": "reversal", "status": "NOT_FOUND", "page": null, "quote": null, "confidence": 0.0}
{"topic": "timeout_retry", "status": "STATED", "page": null, "quote": null, "confidence": 0.5, "conflicts": [{"page": 17, "quote": "..."}, {"page": 140, "quote": "..."}]}
```

- The section of the API comes first, then what applies to all of them. What stands in the section of another API is never used, and neither is the layout of a settlement file.
- A passage counts only when it says the thing itself. An example ("e.g. UGX") is no statement. Nothing is filled in from what is usual.
- Statements that contradict each other are all given with their pages, and none is chosen.
- What matters and is missing or contradictory becomes a question in `questions` of the document: `{topic, question, operations}`.
- Quotes are word for word, without passwords, tokens, keys, PINs, phone numbers, e-mail addresses and long numbers of customers.
- What is said about the callback is not said about the calls that we make. Text for the screen of a customer ("Please try again shortly") is no rule about retries, and a
  unit that is denied ("not in cents") is not the unit.
- An example that shows it needs no question: `1500.00` shows decimals, `256772000000` shows the country code.

## Large documents

ingress-nginx refuses requests over 1 MB unless `proxy-body-size` is raised, and the service never sees them. So a document can also be
sent in parts, and the UI does this by itself:

1. `POST /documents/parts` for each part: `{"upload": "<32 hex characters, new for each upload>", "index": 0, "content": "<base64>"}`.
   At most 750 KB each. Sending a part again replaces it.
2. `POST /documents`: `{"filename": "...", "upload": "...", "parts": 2, "size": 913000}` joins and reads them. `size` is the number of
   bytes sent, and is optional.

- **Nothing is read half:** a missing part or a different `size` answers 409, and the document has to be sent again.
- **Any instance can take any part.** Parts wait in the shared database (`knowledge_items`, type `UPLOAD_PART`), without a migration.
- **They are not kept.** They are deleted once the document has been read, even when it could not be read. An upload that was never finished
  is deleted after 30 minutes, also when nobody uploads anything else.
- **Manuals of 100 pages and more are read in the background.** With `"background": true`, which the page sends for files over 100 KB, the
  answer is the document itself when it is read within 4 seconds. Otherwise it is a job, `{"job", "state", "page", "pages"}`, and
  `GET /documents/jobs/{job}` gives the same until it answers with the document. `state` is `waiting` (another large document is before it),
  `reading` or `sorting`. No gateway has to wait for longer than some seconds, and a document may take up to 25 minutes.
- **Any instance can be asked about a job.** What it says and what was read stand in the shared database (`knowledge_items`, type
  `DOCUMENT_JOB`), for 10 minutes and only for the one who sent the document. When the instance that reads a document is stopped, the answer is a 410 and
  the page sends the document again.
- **Several processes read the pages.** A document of more than 16 pages is read by helper processes, one for each processor of the container
  (at most 6) as far as its memory allows, so the service itself stays quick. `DOCUMENT_WORKERS` sets their number, and 0 turns them off. A page that a helper
  stops at costs that page only, and a warning names it.
- **What it takes:** about 10 pages a second for each processor, so a manual of 200 pages takes about 10 to 15 seconds with two of them. A scanned page takes 2 to 3 seconds of one processor.
- **Large documents take turns.** One of more than 1 MB is read at a time by each instance. In the background the others wait; without
  `background` they wait for 15 seconds, then get a 429 with their parts kept, and the page asks again by itself.
- **Uploads are kept apart by their random ID,** not by person: behind the ingress every request has the same service identity.
- **The limit is 10 MB and 400 pages** unless `DOCUMENT_MAX_MB` or `DOCUMENT_MAX_PAGES` says otherwise, however the document is sent, and also after unzipping. `"encoding": "gzip"` on `POST /documents` says that the
  document, or its joined parts, is gzipped.
- **The file never reaches the log,** also with `LOG_PAYLOADS=full`: only its name and length do.

## Is the deployed backend new enough?

`GET /transformation-agent/ready` returns `data.api_level` (`backend/app/version.py`). The UI compares it with the level it needs and says so
when the deployed backend is older. Level 1: documents in parts. Level 2: learning from live templates. Level 3: templates as a table, one search,
what is worth a look, and the same change in other countries. Level 4: the control room, and putting a record back to how it was. Level 5: groups and lists in
templates. Level 6: replicating several templates. Level 7: how an API of a document was recognised, and choices that are remembered. Level 8: conditions that are found, test cases of one's own, and whole addresses. Level 9: questions about templates, and
what puts a mistake right. Level 10: the changing parts of a URL,
and attributes of XML as fields. Level 11: suggested flow names, and tests that have to pass before saving. A backend without `api_level` is older than all of them. An older UI keeps working with a newer backend.

## Tests

`backend/tests/partner_contracts.py` writes made-up partners down in more than twenty forms, and `test_partner_contracts.py` expects the same APIs, fields and
standard APIs from every one of them. When a real document is read wrongly, add its way of writing there first, with made-up names.
`test_large_documents.py` prints a manual with contents, running headers, chapters about duties and tables without lines at their sides, and reads it with
helpers and in the background. `test_document_purpose.py` has the sentences and names that decide which API an operation is, `test_document_reading.py` damaged samples, field
lists, scans and very large files, `test_partner_templates.py` what the templates send and answer, and `test_document_codes.py` and
`test_document_formats.py` documents that only have field tables.
