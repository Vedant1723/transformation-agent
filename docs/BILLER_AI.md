# Biller AI

Four agents work on the organisation's own APIs, in every country, from plain requests or forms. They are modules of this service, so there is
one deployment. The transformation agent does not depend on them.

| Agent | Reads | Changes |
|---|---|---|
| Biller | categories, billers in a category, one biller with everything linked to it | create, update |
| Route | one route | create, update |
| Pass-through | all on a route, or one | create, update |
| Sculpt | one template | create, update |

Deleting is not offered, because the collection has no delete API.

## Searching

`POST /biller-ai/find` with `{"query": "umeme uganda", "kind": "biller"}` answers while someone types. It looks for one kind only, and calls the
organisation as little as possible:

| `kind` | Where it looks | Calls |
|---|---|---|
| `template`, `partner` | in what was learned from the live templates | none. With `deep`, one to the listing API when nothing has that name |
| `biller`, `route`, `passthrough` | in the list of billers of that country, with their routes | the list is read once, then kept in the database for everyone for 12 hours |

- What is saved from here is put into the list at once, for every instance. `POST /biller-ai/billers` with a country reads the list again.
- Without a country, only the countries whose billers were listed before are searched. `unread` names the others.
- Typing errors are corrected. `meant` says what was searched instead.
- 12 are listed, or as many as `most` says, up to 100. `total` says how many there are.
- The organisation has no search for routes. A route is found by its own name or by a biller that uses it. One that no biller uses is opened by its
  whole ID.
- `POST /biller-ai/partner` gives everything of one partner: which of its APIs are live in which country, and its billers. It comes from what was
  learned, so it calls nobody. A template whose name does not say what it is for gets its API from the fields that it reads. When these do not say it
  either, it is a line of its own under its own name (`known` is `false`). Words such as `prod`, `uat` or `template` in a name are no API.

## Requests it understands

- Fetch biller vcn-cd from DRC
- Change response timeout to 20 seconds on route acme-tz in Tanzania
- Create route acme-zm in Zambia with uri = https://api.partner.com
- Create biller Kilima Power in Kenya with category ELECTRICITY
- Copy template acme-ke-ProcessTxn to Uganda and Rwanda, or to all countries
- Compare biller acme in Uganda and Kenya
- Disable biller acme in Uganda

It asks when something is missing, and “it” or “its route” means the record that is open. Understanding is done by rules in `prompts.py`, with
tests. It is not a language model, and nothing is sent to an outside AI service.

## How a change is made safely

1. The live record is read and the request is turned into a draft that lists every difference. Nothing is sent.
2. A person confirms the draft.
3. The record is read again. If it changed in the meantime, the change is refused.
4. The change is sent, the record is read back, and any value that was not saved is reported.
5. The change is kept in the history with who made it, and with the whole record as it was before, without passwords.

Passwords and tokens inside a record are shown as dots and put back from the live record when it is saved. A copy gets them from the record that it
was made of (`source`, `keys` in `/biller-ai/apply`), so they never travel through the page.

### Going back

`POST /changes` with `{"kind": "template", "opco": "KE", "id": "acme-ke-ProcessTxn"}` lists every change of one record that was saved from here, whoever made
it. For a template, `lines` has the lines that changed. `POST /back` with the `id` of a change answers the record as it was before that change. What the
organisation's systems keep themselves (IDs, versions, dates) is as it is now. Nothing is sent: the page shows it as a change, and a person saves it as any
other, so the five steps above hold for it too, and going back can be undone in the same way. Changes that were saved before version 4 of the API, or outside
Biller AI, cannot be put back.

## The control room

`GET /room` answers every partner in every country at a glance, from what was learned and saved, without a call to the organisation.

| | |
|---|---|
| `apis` | The APIs that the live templates are for, in the order of a payment. `Other` is what no name says |
| `countries` | For each: how many templates and partners, and how many templates have a mistake |
| `rows` | A partner, and for each country one character per API: `1` live, `2` live and worth a look, `0` switched off, `-` not there. Those in most countries come first |
| `nameless` | Templates whose name does not say whose they are |
| `changes` | What was changed last from here, and by whom |

Whose a template is, and what it is for, comes from its name (`app/services/live_index.py`).

## New records

`POST /biller-ai/choices` says what a form can offer in one country: the categories, the routes, the codes that are taken, and how codes are written
there (`habit`). Where most billers are called `acme-power-ke`, Kilima Power becomes `kilima-power-ke`; where they are called `UMEME`, it becomes
`KILIMA-POWER`. It comes from the list of billers.

`POST /biller-ai/new` completes a record from a few values, and `/biller-ai/apply` creates it. A biller can be created together with its route: the
route goes first. If the biller then fails, the route that is there already is linked and not created twice.

## Settings

Addresses are only in configuration, never in the code. The UI lists any that are missing.

| Variable | Meaning | Default |
|---|---|---|
| `ESB_BASE_URL` | Address with `{opco}` where the lower-case country code goes: `https://apps.{opco}.example.com` is called as `https://apps.tz.example.com` for Tanzania | `JAVA_RUNTIME_URL`, when its host name contains one country code |
| `ESB_PATH_…` | One path per operation, listed below | none |
| `ESB_ROUTE_PREFIX` | Path under which the gateway publishes routes. A new route listens on it, followed by its ID | none |
| `ESB_BEARER_TOKEN` | Token for these APIs | `JAVA_RUNTIME_BEARER_TOKEN` |
| `ESB_SERVICE_ID`, `ESB_CHANNEL_NAME` | `x-service-id` and `x-channel-name` | `INGRESS_SERVICE_ID`, `INGRESS_CHANNEL_NAME` |
| `ESB_APP_VERSION` | `x-app-version` | `1.0.0` |
| `ESB_ALLOW_WRITES` | `true` or `false`. With `false` everything can be read and tried, the page says **Read only**, and nothing can be saved, created or replicated | on only when the host name has a test label such as `uat`, `dev`, `sit` or `qa` |
| `PARTNER_DUMMY_URL` | Stands in for the domain of a partner whose document does not say it | `https://dummy.partner.example` |
| `HTTP_STATUS_PROPERTY` | The additional property that carries the HTTP status of the partner in a response template. Without that property at run time, the other conditions decide | `httpStatusCode` |
| `TEMPLATE_LEARNING_EVERY_HOURS` | How often the live templates of every country are read again to learn from them. The first time is within a minute of the start | `0`: only when a person starts it |

| Path setting | Sent with it |
|---|---|
| `ESB_PATH_BILLER_LIST` | `?categoryCode=` |
| `ESB_PATH_BILLER_CATEGORIES` | `?channel=` |
| `ESB_PATH_BILLER_GET`, `ESB_PATH_BILLER_UPDATE` | must contain `{code}` |
| `ESB_PATH_BILLER_CREATE` | |
| `ESB_PATH_ROUTE_GET` | `?routeId=` |
| `ESB_PATH_ROUTE_CREATE`, `ESB_PATH_ROUTE_UPDATE` | |
| `ESB_PATH_PASSTHROUGH_GET` | `?routeId=` |
| `ESB_PATH_PASSTHROUGH_CREATE` | |
| `ESB_PATH_PASSTHROUGH_UPDATE` | must contain `{id}` |
| `ESB_PATH_TEMPLATE_GET` | `?flowName=` and `&tenantId=` |
| `ESB_PATH_TEMPLATE_CREATE`, `ESB_PATH_TEMPLATE_UPDATE` | |
| `ESB_PATH_TEMPLATE_LIST` | `?name=&flowName=&paged=true&page=&size=&sort=`, plus an `opco` header as in its contract |

The timeout and certificate settings are shared with Sculpt: `JAVA_RUNTIME_TIMEOUT_SECONDS`, `JAVA_RUNTIME_TLS_VERIFY` and `SSL_CERT_FILE`.

Each call carries only `Authorization`, `x-service-id`, `x-channel-name`, `x-app-version`, `x-opco-id` and `x-country`, plus the JSON content type.

Updating a pass-through sends `api_url`, `request_url`, `app-version`, `service_id` and `use_rewrite_path_as_api_url`, as in the collection.
Check that on UAT.

## Access

People sign in to the UI with their AUUID only. The UI sends it as `x-auuid`, these APIs refuse calls without it (401), and it is
saved with each change and written to the logs. **Changes** shows a person only their own; the activity table holds everyone's. It is never sent to the organisation APIs.

**It is not a security check.** There is no password, so anyone can type another person's AUUID. Keep the VPN and ingress rules, and add real sign-in
before allowing changes outside test environments.

| Own to each person | Common to everyone |
|---|---|
| Conversation, open records and drafts (until the page is closed) | Billers, routes, pass-throughs and templates |
| Transformations and partner documents (in their browser) | Standard APIs |
| Their list of changes, and the country they last used | What was learned from live templates and approvals |

The ingress must pass `x-auuid` through. The transformation APIs do not require it.

## Working on a template

The template text is the only state. The page never parses one: it sends the whole text, and gets back the table that was read from it, the checks,
and what it writes for the sample. All paths are under `/transformation-agent/api/v2/workbench`, and none of them saves anything.

| Call | What it does |
|---|---|
| `POST /live` | A live template by country and flow name: both sides as a table, and what is worth a look in them (`found`) |
| `POST /open` | The same for any template text, with or without a sample |
| `POST /build` | Templates for both sides from samples of the partner (with `url` and `method` when they are known), or from anything pasted: JSON, XML, ISO lines, cURL with its reply, a template, a Sculpt record. Our side comes from a standard API (`preset`, or the one that fits), or from our own samples: `"ours": {"request": …, "response": …}` |
| `POST /change` | One change, or several: `{"target": "status", "source": "result_code"}`, or in words, `send the date as 22/12/2026` |
| `POST /test` | Tries a template with inputs. Without `inputs` it suggests those worth trying; with them it says what each gives (`runs`), whether that is as it should be, and what would put it right. A test case of one's own says what it expects: `"expect": {"kind": "own", "checks": [{"field": "status", "operator": "eq", "value": "FAILED"}]}`, or `{"kind": "own", "stops": true, "text": "part of the message"}` |
| `POST /name` | A flow name for a new template: `{"partner", "opco", "api", "title", "about", "url", "taken"}` gives `name`, `others`, `why`, and `like`, the live one that it follows |
| `POST /approve` | Remembers how the fields are filled, for the next partner |
| `POST /draft` | What saving to Sculpt would change, line by line. With `was`, the live templates as they were when they were opened, a side that was not touched stays as it is live, and `warnings` says when somebody else changed the same side since. The answer goes to `/biller-ai/apply`, which saves it |
| `POST /elsewhere` | The same change in the other countries of this partner, as a draft for each |
| `POST /replicate` | The whole template for one or more other countries, as a draft for each |

- **A change touches one expression.** Everything else in the template stays as it was, down to the spaces, and the result is read again to
  make sure that the change did what was asked.
- **What cannot be shown as a table** (macros of its own, plain text) opens as code, with its output beside it. What it writes is listed too.
- **The table is complete.** Empty objects and lists, attributes of XML, fields with unusual names and what only shows when the template runs are in it.
- **A paste is understood like a document.** `POST /build` works out what each field is with the same model (`field_reader.py`), knows which numbers of the request come back
  in the reply, and reads the field table or the sentences around the samples when the pasted text has them. Our own samples (`ours`) are matched by name and value, because
  nothing is known about them.
- **An attribute of XML is a field** like any other: `Pay.Amount.@currency` takes a field of ours, a fixed value, a format or a condition, and can be removed.
- **Groups and lists** are made on the way: `{"add": "customer.address.city"}`, `{"add": "items[].code", "source": "lines.0.sku"}`. `"exact": true` counts from
  the top level; without it, the end of a name is enough. A list that is begun like this gets one item for every item of the list that its first field
  comes from. `{"target": "items", "each": "lines"}` does the same with one that has a single item, and `{"target": "customer", "remove": true}` takes a
  whole group or list away. `lists` in the answer says which list of the input fills which one of the output.
- **Only some items of a list:** `{"target": "items", "only": {"field": "lines.0.type", "operator": "in", "value": ["BILL"]}}`, and `"only": null` for all of
  them. `lists` in the answer has the condition, or its code when it is written in another way.
- **When the input does not have a field:** `{"target": "currency", "absent": "KES"}` writes KES, `""` leaves it empty, and `null` stops the template, so that
  nothing is sent. `absent` of a row says how it is now. In words: `send KES when currency is missing`.
- **Checks** stop the template before it writes anything: `{"check": {"field": "meter", "type": "length", "value": 10, "message": "The meter number has 10
  digits"}}`. The types are `required`, `min`, `max`, `length`, `min_length`, `max_length`, `enum`, `regex`, `type` (number or boolean) and `email`.
- **Our own samples** are used as they are. `ours.request` can be the payload, or the whole sample of a flow template with `inputRequest`, `inputHeaders` and
  `additionalProperties`. With an empty `inputRequest`, only the headers and additional properties are taken from it, and the request from the standard API.
  `preset` in the answer is `null` when no standard API was needed.
- **Testing** is made of the sample. It tries every value that a condition asks for, what each check should stop, empty and longer lists, an amount with seven
  digits, a text with quotes, `&` and `<`, and the input without each field that is used. `ok` of a run is `true`, `false`, or `null` when only a person can say:
  a field that is missing makes the template fail, and whether that can happen is not known here. `fixes` are changes of the template text, by character.
  Without a phone number, an account, an amount or our reference nothing should be sent, so failing is right there.
- **Tests that have to pass before saving.** The page asks for four things, and keeps Save to Sculpt off until they are so: the template works with its sample, what it
  writes is valid JSON or XML, the failed reply of the document is no success (`"expect": {"kind": "failure", "field": "status", "good": "SUCCESS"}`), and the test cases that
  somebody wrote come out as they should. The sample has `"required": true` among the suggested inputs. The other suggestions only show what to look at. A result belongs to
  the template, its sample and its test cases as they were: any change asks for a new test, and undoing the change brings the result back. Of a live template only the sides that
  were changed are tested. The lock is in the page. `/draft` and `/apply` do not check it.
- **The output is real.** Each side is rendered with the sample in the template (`requestInput`, `responsePayload`). Without one, a sample is made
  from the fields that the template reads, with what they would hold in that country: a phone number, its currency, the date of today. It is only shown:
  a live template does not get it with a change (`made` says so). A sample that a person writes is saved.
- **A template is named by country and flow name.** The tenant is the country unless another one is given.
- **`$body.x` without braces** is shown completed, but saved as it is, unless `complete` is set.

### The URL

Sculpt fills the `url` of a flow template from the same input as the message, so it can be FreeMarker too:

```
<#assign body=JsonUtils.getJsonAsMap(input)>https://api.partner.example/customers/${body.request.orderDetails.accountNumber}?type=WATER
```

A part of a request has it as `url`. Every part of it that is filled at run time, and everything behind the question mark, is a row called `URL.accountNumber`, with
`where` saying `path` or `query`. It is changed like any other field: another source, a fixed value, a condition, a check, an added or a removed parameter.

- `pattern` in the answer is the address as people read it: `https://api.partner.example/customers/{accountNumber}?type=WATER`. `{"address": "…"}` as a change takes one
  written like that. What filled `{accountNumber}` goes along with the name, and `{orderDetails.accountNumber}` is one of our own fields.
- `names` says what the partner calls the parts of the path. The address itself does not say it, so it is sent along.
- A parameter that can be missing is left out with its name: `<#if (…)?has_content>&from=${…}</#if>`. A number is written without commas.
- Values are not encoded, as in the templates that are live.
- `test.url` is the address that is called with the sample. A test case can say what a part of it should be: `{"field": "URL.type", "operator": "eq", "value": "WATER"}`.
- **An API without a message,** such as a GET, has a request template that only sets things up and checks what comes in. A live one can be empty.
- An address that nobody changed stays letter for letter as it is live. A part that nothing fills yet is said before saving.
- What fills the parts is remembered with an approval, and the names behind the question mark are learned from live templates like the names of a message.

**A check goes along.** "accountNumber is required" is about the field that fills an output. When another field fills it, the check asks for that one, and when the
output is taken out, its check goes too. It stays as long as the first field is sent somewhere else.

**How a field is matched,** the most certain first: the same name, the same telling value in both samples, what was learned, the same meaning
(`msisdn`, `mobileNo` and `telephone` are one thing; French and Portuguese names too), and then what is left when everything else is taken.
A payer is never matched with a payee. Dates, phone numbers, decimals, cents and capitals are converted when the samples show that they must be.
A status depends on the partner's result code, so a failure is never reported as a success.

**What is not certain says so.** `check` is true, `reason` says why, and `suggestions` has the likely answers. A password never gets a value in
the template: it is passed in `addProps`.

**Names of new templates** follow the live ones. When most payments are called `acme-power-ke-ProcessTxn`, then Kilima Power in Uganda becomes
`kilima-power-ug-ProcessTxn`: send `partner` and `api` to `/draft` instead of `name`. `POST /name` gives such a name before anything is saved. Without live ones to follow, or for an API
that is none of ours, the last part comes from what the document says: "WALLET TO BANK TRANSFER" becomes `WalletToBankTransfer`. The other one is always in `others`, and a name that is
live already, or in `taken`, is not suggested.

### Asking about a template

The box above the table also takes questions. The answer comes from running the template, so it says what the template does and not what it looks like:

| Question | What the answer has |
|---|---|
| `why is status FAILED?`, `where does msisdn come from?` | The input behind it, what happens to it on the way, the condition that decided, and what the other values would need |
| `what happens when email is missing?`, `what if amount is 0 and channel is USSD?` | Every field that would be different, or the message with which it would stop |
| `where is phone used?` | What it fills, and what it decides about |
| `when does it stop?`, `is receipt required?` | Its own checks, and the fields it cannot do without although nothing checks them |
| `is anything wrong with it?` | What stops it now, numbers written as 1,500, and texts that would break the message with a quote or an & in them. Each comes with a button that puts it right |
| `what does this template do?` | Its fields, choices, lists and checks in a few lines |
| `what does ?left_pad do?`, `how do I put zeros in front?` | What it means, with an example and what the example writes. The start page answers these too |

A template that stops says why in the same plain words, with what puts it right. The message of FreeMarker itself is under Details.
A template that can only be changed in the code can be asked about as well: a click on a field says where its value comes from.

Nothing leaves the server for this and no other model is asked. `app/freemarker` is a FreeMarker of our own, which knows for every character of the
output which part of the template wrote it, from which input, and under which conditions. See [FREEMARKER.md](FREEMARKER.md).

### The same change in other countries

`/elsewhere` takes what `/draft` takes. It works out what was changed, field by field, and makes the same change in every country where the partner
is live and that field was filled in the same way. Each country answers `ready` with a draft, `different` with the reason, or `already`. A template that
would stop working is not offered. Nothing is saved until a person saves it.

### The same template in other countries

`/replicate` with `{"opco": "KE", "params": {"id": "acme-ke-ProcessTxn"}, "to": [{"opco": "UG"}, {"opco": "RW"}]}` prepares the template for each
country. Without `to` it only says where the template (`there`) and the partner (`near`) are live already, and which other templates the partner has in
the same country (`along`), without a call. The page only offers those. Several templates are several calls, one for each with all of its countries.
`parts` and `values` are what was changed on the page and is not saved yet: the templates with their samples, and every other field.

What belongs to the country is changed: the currency, the dialling code, the country in every way of writing it, currency and country numbers, the time
zone, the name of the flow and the tenant. Only texts of the output are touched, never the names of fields or the code, and `changed` lists each change.

| | |
|---|---|
| Address | From another template of the partner in that country, when there is one: its host, with this path. Otherwise the same address, with the country in it changed. What fills it stays. `comes` says which |
| Keys in headers | From that other template too. Otherwise the keys of the first country are used, and the page says so |
| Live there already | Only its request and response templates are replaced. Its address, keys and samples stay. `off` says that it is disabled there |
| Every other field | As it is in the first country |
| Texts that name the country, such as “Kenya Power bill” | Not changed by themselves, because it can be the name of a company. `says` lists them, and `texts` in `to` writes them differently |
| `name`, `tenant` in `to` | Another name or tenant. In the same country, a name of its own is needed |

A template that would not run any more is not offered. Nothing is saved until a person saves it, and one country that fails does not stop the others.

## Learning from live templates

The templates that run today already say which of our fields each partner name means. The listing API gives them for each country, so they
can be read and learned from. All of these do the same:

| | |
|---|---|
| In the UI | **Knowledge**, **Live templates**: all countries, or one |
| Over HTTP | `POST /biller-ai/learning` with `{"opcos": ["KE", "UG"], "again": false}`. No `opcos` means every country. `GET /biller-ai/learning` shows how far it is, `POST /biller-ai/learning/stop` stops after the current page |
| In a terminal | in `backend`: `python -m scripts.learn_from_templates --countries KE,UG`. It ends with 1 when a country failed |
| By itself | every `TEMPLATE_LEARNING_EVERY_HOURS` hours, and within a minute of deploying a version that reads templates better. In between from every template that is opened, found or saved here: see [By itself](#by-itself) |

**What happens**

1. Each country is a job in the database, so one that fails does not stop the others. An instance works on three at a time, and instances
   share the jobs. A job goes on in another instance at once when its own is stopped normally, and after five minutes when it was killed.
2. The listing is read page by page: 48 templates at a time, and fewer when that takes too long.
3. Only new and changed templates are processed (`again` processes all). What the listing no longer has is forgotten.
4. `requestTransformationType` and `responseTransformationType` give the formats. `requestTemplate` and `responseTemplate` are read, not
   run, to see which input field fills each output field. `requestInput` and `responsePayload` say which other fields there were to choose
   from; a template without one gets a sample made from the fields it reads.
   A template that cannot be read this way is run in Sculpt instead, once or twice: every input field gets a different made-up number, and
   where each number comes out shows the mapping. Sculpt only gets those numbers and texts that the template itself compares with, never a
   saved sample. When running fails five times in a row, the rest of that country is only read, and the others are tried again next time.
5. Six templates of each country are rendered once with made-up numbers, to confirm that they were read correctly. When more than a
   quarter come out differently, that country is not used and the page says so.
6. The patterns and the model are rebuilt from everything that was read. The previous ones stay in use until then.
7. Every template is looked at for mistakes. See [Worth a look](#worth-a-look).

No sample or expected output is needed for any of this: `idealRequestOutput` and `responseIdealResponse` are not used. The mapping is in the
template itself.

**What is learned:** a field that is passed on, also when it is formatted on the way, and what the results of partners mean. A value that is joined from
several fields or is fixed teaches nothing.

#### What a result means

A response template of a live partner says which of his values are a success, still going on, or a failure. `template_outcomes.py` finds the values that it compares with and runs it with each of
them, in our own FreeMarker and without a call to Sculpt. So it does not matter how it was written: `<#if>`, `<#switch>`, a list with `seq_contains`, `?then`, a flag that was assigned
before, or a yes or no. What at least 80 % of the partners agree on is kept, as `TS`, `00` or `IN_PROGRESS` with the name of the field, and never anything longer than such a word.

A document that does not explain its codes is then read with it. `reason` says from how many partners it comes, and with fewer than three the status keeps its `check`. What the document itself
says always comes first. Where a template has `processingStatus`, that one counts and not `st`, which is `false` for a payment that is still going on as well. `learned.results` in `GET /biller-ai/learning` is the number of such codes. A template that decides only by "there is an error code" teaches nothing here.

**Why a template is not used:** the page lists the reasons in two groups. Most have *nothing to learn from*: no request or response template,
only fixed values, values that depend on conditions, the input passed on as it is, plain text, or disabled in Sculpt. The others *could not be
read*: neither reading nor running shows what they map.

**What is kept:** field names, formats, the flow name and tenant, how often a mapping is used, what is worth a look, and a fingerprint that shows
whether a template changed. Of an address only the names of its parameters are kept, and which of our fields fills them. Not kept, and never logged in any
`LOG_PAYLOADS` mode: sample values, fixed values, headers, addresses and template text.

**How it is used,** in this order:

1. What a person approved for the same payload.
2. A live template with the same output fields, when this payload has every field that it reads. `data.live_template` names it.
3. The field model. It learns from live templates first and from approvals after that, so an approval corrects what live templates say.
   Its matches are marked to be checked, unless the name was seen with the same meaning often enough.

Templates that cannot be read are followed instead: our own FreeMarker runs them and says which input every value comes from. That needs no call to Sculpt.
Only what that cannot follow is still run by the renderer.

### By itself

A template that is saved to Sculpt from here is learned from at once. So is one that somebody opens, or that a search finds in Sculpt, when it is new or
another one than before. It was read for that person anyway, so this makes no call of its own, and nobody waits for it: it happens in the background.
A template that somebody opens and that Sculpt neither has nor lists any more is forgotten, so it is not found again.

The model is built again three minutes after the last such change, or after half an hour when people never stop. One instance does it. It takes a few
seconds for 5000 templates, because the names that many of them share are learned from once.

**A model that would mislead is not used.** When it does worse than the names alone, on partners that it was not shown, matching goes by names and
rules until a later model is better. `held_back` in `GET /biller-ai/learning` says so, and the page does too.

**What it knows** shows what was learned: the names that partners use for each of our fields (`GET /biller-ai/knowledge`), and what it would do with a
name that you type (`POST /biller-ai/knowledge/try`). It can also be asked what a document means: with `"text": "Phone number of the payer"` it says what that is, how
sure it is, the words that decided, and which of our fields fills it. How it learned that, and how people teach it more, is in
[PARTNER_DOCUMENTS.md](PARTNER_DOCUMENTS.md#what-a-document-says-about-a-field).

After every run it is tested on a fifth of the partners, which it is not shown for that. The page and `GET /biller-ai/learning` give the result.

This does not go through `POST /transformations/feedback`: that stores the payloads, renders every template twice, and keeps the newest 400
approvals, so live templates would push out what people approved. The rows are in `knowledge_items` with the types `LIVE_TEMPLATE`,
`LIVE_PATTERN`, `LIVE_MODEL_2` and `LEARNING_RUN`, without a migration. Deleting those rows makes it forget all of this and nothing else. The lists of
billers are in the same table with the type `BILLER_LIST`; without them, they are read again.

**Deploying a new version** loses nothing. When it matches in another way, it builds its own model within seconds, from what was read already. The
model of the version before (`LIVE_MODEL`) is kept for two weeks, so going back works at once. A version that reads templates better says so on
the first page, and one click reads them again. With `TEMPLATE_LEARNING_EVERY_HOURS` that happens by itself.

## Worth a look

A template can work for years and still be wrong. While the live templates are read, these are found:

| Kind | What it means |
|---|---|
| `broken` | FreeMarker stops at a mistake in the template, so every call with it fails |
| `number` | The number of a meter, a policy or an account is written like a phone number, with another start. Versions before December 27 did that when the example of the partner began with 0 |
| `always` | The answer to our side is a fixed success, although the partner's reply says how it went |
| `typo` | A field of ours that nobody else uses, a letter or two away from one that many templates use |
| `bare` | `$body.x` without braces, when the renderer prints that as text. It is asked with one made-up value |
| `reference` | A payment without any reference of ours, so the partner cannot tell when it is sent twice |
| `secret` | A password or key that stands in the template |
| `beside` | It asks for one field and sends another: `<#if (body.request.a)?has_content>` around `${body.request.b}`. Changing the source of an optional field did that before December 28. One click puts it right |

`POST /biller-ai/review` lists them for all countries or one (`{"opco": "KE"}`), the most serious first. `/workbench/live` gives them for one template
with the change that puts it right, where there is one. Only the names of fields are kept, never a value. Typing errors are not learned from.

These are hints for a person. Nothing is changed by itself.

## Speed

Measured with 5768 live templates, two instances and PostgreSQL, all on one computer with two processors:

| | Alone | While both instances read and learn everything again |
|---|---|---|
| Finding a template or a partner | 17 ms | 35 ms |
| Opening a template | 80 ms, and the time Sculpt takes for one template | 120 ms |
| Everything that is worth a look | 65 ms | 110 ms |
| The control room | 65 ms | 120 ms |
| Reading and learning all of them | about two minutes, in the background | |
| Building the model again | about six seconds, in the background | |

What someone waits for is mostly the organisation's APIs. So the page asks them as little as possible: nothing while someone types, one call to open a
route, one for each part of a biller, and both sides of a template are rendered at the same time.

## API

All under `/transformation-agent/api/v2/biller-ai`:

| | |
|---|---|
| Find and read | `GET /status`, `GET /room`, `POST /find`, `POST /billers`, `POST /partner`, `POST /choices`, `POST /ask`, `POST /read`, `POST /templates` |
| Change | `POST /new`, `POST /draft`, `POST /apply`, `GET /history`, `POST /changes`, `POST /back` |
| Learn | `GET /learning`, `POST /learning`, `POST /learning/stop`, `GET /knowledge`, `POST /knowledge/try`, `POST /review` |
| For older versions of the UI | `POST /template-test`, `POST /template-open` |

`/ask` with a comparison lists real differences in `changes`, and the ones that every country has (currency, system IDs, addresses) in `usual`.
