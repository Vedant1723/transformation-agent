# Partner documents to tested transformations

All paths are under `/transformation-agent/api/v2/transformations`. No new properties and no database migration are needed.

| Call | Purpose |
|---|---|
| `POST /documents` | Read a partner document and return its operations, samples and field rules |
| `GET /presets`, `POST /presets` | The organisation's standard API formats (list; save or delete) |
| `POST /documents/parts` | One part of a large document (at most about 750 KB), so no request is over a proxy's 1 MB limit; then `POST /documents` with `upload` and `parts` joins and reads them |
| `POST /documents/plan` | The document's mapping plan in the planning prompt's format; with `plan`, runs the prompt's final check on a plan written elsewhere; with `include_prompt`, returns the filled-in prompt |
| `POST /onboard` | Build and test the request and response transformations for one operation; with `plan`, follow that operation's plan |
| `GET /model` | Now also returns `data.field_model`: what has been learned and how well it works |
| `POST /contracts/classify` | Which contract up to 100 payloads are: `lookup`, `payment` (process transaction) or `other` |
| `GET /contracts/presets`, `POST /contracts/presets` | Fields to add into `customerParameters` or `orderDetails`: built in, learned, and saved ones (save or delete) |
| `POST /contracts/append` | Add a preset's fields into a payload's `customerParameters` or `orderDetails` |

## Documents

Send `{"filename": "partner.pdf", "content": "<base64>"}`, at most 10 MB before encoding. Supported: PDF with text, `.docx`, `.xlsx`,
Postman collections, OpenAPI/Swagger (JSON or YAML), Markdown and text. Scanned PDFs, `.doc`, `.xls` and password-protected files are
refused with an explanation.

Reading is done by fixed rules inside this service. The file is not stored and is not sent anywhere. Only damage that documents commonly
cause is repaired (wrapped lines, curly quotes, comments, extra commas, `...` placeholders), and every repair is listed in `warnings`.

The ingress must allow a body of about 14 MB on this path; many default to 1 MB and answer 413.

## Standard APIs

The built-in formats are made-up examples. Save the real ones once, in the UI or with:

```json
{"id": "ProcessTxn", "name": "Process transaction", "keywords": "payment|pay bill|vend",
 "request": {"...": "..."}, "response": {"...": "..."},
 "status": {"field": "status", "success": "SUCCESS", "failure": "FAILED"}}
```

Omit `id` to add another API. `{"action": "delete", "id": "ProcessTxn"}` returns to the example. `keywords` and, failing that, the
partner's field names decide which API is suggested for an operation.

## Onboarding

Send `preset`, and `request`, `response` and `errorResponse` as `/documents` returned them. For each direction the service:

1. maps fields: saved scenarios, identical names, the field model, then common billing terms;
2. adds checks from the partner's field table (mandatory, length, allowed values, range) on our mapped request fields;
3. makes missing optional fields blank instead of failing, which matters for declined payments;
4. maps the partner's result code to our status values;
5. renders the sample, each mandatory field left empty, the partner's failure response, and empty and longer lists.

`result` has the same shape as `/generate`. Each entry in `tests` has `expected` (`render` or `reject`) and `ok`. When the renderer cannot be
reached, the transformations are still returned and `test_problem` says why.

**`unmapped_fields` must be resolved before use.** Until then the template sends the document's sample value for every customer. Connect the
field, or map it to `=VALUE`.

Limits on optional fields are not turned into checks, because a check also rejects a missing value.

## The field model

The service's own model: a logistic regression over words in field names, trained only on approved mappings. It is rebuilt from the database
after every approval, so all instances agree, a replaced approval stops counting, and there are no model files or GPU jobs. `GET /model` reports
a held-out check once five payloads are approved.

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

Presets come in three kinds:

- **Learned:** the `customerParameters` or `orderDetails` fields that appear together in your own transformations, most used first.
  Only field names are read, never values. Approved transformations count double, and rejected ones are ignored.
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

- **Classification** uses what the document says an operation does: never its name, URL or method. LOOKUP reads or validates (a
  status check is a lookup). PROCESS_TRANSACTION pays, posts, confirms, reverses or records. OTHER and UNCERTAIN are listed in `skipped`
  with a reason; an operation the document never describes is UNCERTAIN. In the UI a person can still choose a standard API for it.
- **Evidence:** each operation, rule and result code carries an exact quote from the document. A result code with no quote gives no
  condition, and our status is then a question.
- **Never guessed:** a field is mapped only when the name is the same, a known alias, or the same billing meaning, from the field's
  name or its description ("your unique transaction reference"), and exactly one field fits. Anything else goes to `unmapped` with a
  question; mandatory ones are `blocking`. When the plan is followed, unmapped fields stay empty instead of being filled by matching.
- **Secrets:** passwords, tokens, keys, PINs and credentials are `REDACTED` in samples, quotes, the prompt and the returned text.
- **Final check** (`document_plan.check`), on every plan, including one a model writes from the prompt: paths not in their sample or
  standard API are removed, quotes not in the document are removed, only the documented keys are kept, and every target field appears
  exactly once, in mappings, conditions or unmapped.

## Documents with pictures, tables and text

Only what the plan needs is used. Everything else is left out, and the partner page lists the sections that gave nothing.

- **Each API's own section** is kept, without figure captions and without lines that carry an email address.
- **From everything else,** only what applies to every call is kept: authentication, encryption, base URLs and environments, and
  result-code tables (such as an error-code appendix). Revision history, contents pages, contact lists, glossaries, introductions,
  disclaimers and sign-offs are left out. This extract is all the plan reads, all quotes are checked against, and all a model is given
  through the prompt. Personal contact details never reach any of them.
- **Tables** are used when they document fields, headers or result codes. Others, such as revision history, contacts or sign-off
  tables, are ignored.
- **Pictures** count only when they hold a sample:
  - With OCR (Tesseract) on the server, a picture's text is used only if it is valid JSON or XML after repairing the quote damage OCR
    leaves. Logos, diagrams and photos are dropped.
  - Field names read from a picture are checked against the operation's field table: a name one letter off a documented field is
    corrected (`ramount` → `amount`), and the correction is reported.
  - Every sample read from a picture becomes a review question naming its page. It is blocking when no field table confirms its names.
  - Without OCR, or when a picture cannot be read, the sample is never guessed: a blocking question says which sample is a picture, on
    which page, and asks for it as text.
- **OCR is optional.** Build the image with `--build-arg INSTALL_OCR=true` to install Tesseract, and set `DOCUMENT_OCR=off` to turn it
  off. It reads at most 25 pictures per document, each in its own process with a 20-second limit, and nothing leaves the server.

## Large uploads

A proxy in front of the backend, such as ingress-nginx, refuses requests over 1 MB by default. The UI keeps every request under that:

- **Compression:** the file is gzipped in the browser when that makes it at least 10% smaller (`encoding: gzip`). JSON, YAML and XML
  contracts shrink several times.
- **Parts:** anything still over 600 KB (PDF, Word and Excel barely compress) is sent in parts of 600 KB to `POST /documents/parts`,
  then `POST /documents` with `upload` and `parts` joins and reads them. Parts are kept per person in the existing knowledge table
  (type `UPLOAD_PART`), so no migration is needed and any backend pod can join them. They are deleted once joined, or after an hour.
- **Limit:** the file is still at most 10 MB, checked after joining and after unzipping.
