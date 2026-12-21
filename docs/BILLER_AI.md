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

## Requests it understands

- Fetch biller vcn-cd from DRC
- Change response timeout to 20 seconds on route acme-tz in Tanzania
- Create route acme-zm in Zambia with uri = https://api.partner.com
- Copy template acme-ProcessTxn from Kenya to Uganda
- Compare biller acme in Uganda and Kenya
- Disable biller acme in Uganda

It asks when something is missing, and “it” or “its route” means the record that is open. Understanding is done by rules in `prompts.py`, with
tests. It is not a language model, and nothing is sent to an outside AI service.

## How a change is made safely

1. The live record is read and the request is turned into a draft that lists every difference. Nothing is sent.
2. A person confirms the draft.
3. The record is read again. If it changed in the meantime, the change is refused.
4. The change is sent, the record is read back, and any value that was not saved is reported.
5. The change is kept in the history, without passwords.

Passwords and tokens inside a record are shown as dots and put back from the live record when it is saved.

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
| `ESB_ALLOW_WRITES` | `true` or `false` | on only when the host name has a test label such as `uat`, `dev`, `sit` or `qa` |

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
| Their list of changes, and the country they last used | What the model learned from approvals |

The ingress must pass `x-auuid` through. The transformation APIs do not require it.

## Sculpt templates and Transform

- **Every template is tested when it is read.** Each side (request, response) is rendered with the sample saved in the template
  (`requestInput`, `responsePayload`) and compared with the expected output (`idealRequestOutput`, `responseIdealResponse`).
  Without a sample, one is made from the fields the template reads. Results: works, not as expected (with the fields that differ),
  fails (with the renderer's error), or not tested (for example when the renderer is down).
- **Find a template by flow name and tenant.** The tenant is the country unless it is given: in the Sculpt form (Tenant ID), or in words, "show template X tenant UG in Kenya".
  A tenant that differs from the country is allowed, with a warning before saving.
- **Saving does not test again.** Transformations are tested when they are built, so a template draft is not rendered a second time.
  The template editor still tests as you edit, and Test runs it on demand.
- **Review or change in Transform** opens the live template as a version in the transformation workbench, with what it maps and how it tested.
  Asking "open template X in Kenya in Transform" does the same.
- **Send to Sculpt** from Transform finds the flow: it prepares a change when it exists, otherwise a new template, then shows the differences
  and tests. It sends the template, the sample and the expected output for each side.

Rendering uses the same renderer as the transformation agent (`JAVA_RUNTIME_*`).

## API

All under `/transformation-agent/api/v2/biller-ai`: `GET /status`, `POST /ask`, `POST /read`, `POST /new`, `POST /draft`, `POST /apply`, `GET /history`.
