# Organisation Java renderer

Configure JAVA_RUNTIME_PROTOCOL=sculpt, JAVA_RUNTIME_URL with the server origin,
JAVA_RUNTIME_REQUEST_PATH=/sculpt/template/validate/v3 and
JAVA_RUNTIME_RESPONSE_PATH=/sculpt/template/validate/v2.
Supply JAVA_RUNTIME_BEARER_TOKEN privately; no real token is included in code.

REQUEST sends type, template, input.inputRequest, input.inputHeaders,
input.additionalProperties. RESPONSE sends type, template, responseObj,
idealObject and input.additionalProperties. idealObject is always an empty
string, even when scoring supplies expected output. Expected-output comparisons
remain local to the backend and are not sent to Sculpt.

Sculpt st/data is normalized to success/output. st=false is a render rejection;
HTTP errors remain HTTP errors. Existing test output parsing still rejects
invalid JSON/XML even when Sculpt says st=true. No success is inferred from
HTTP 200 alone.

Feedback cases with expected_error need to know that a template's own <#stop>
fired. Sculpt has no typed error for this, so the adapter recognises it only when
the error text has a line equal to a <#stop> message declared in that template.
Other rejections stay ordinary render failures. Confirm this against a real
Sculpt rejection: if it rewrites FreeMarker messages, such cases will not pass.

The type is SOURCE + TO + TARGET (e.g. JSONTOJSON). Only JSONTOJSON was
confirmed by supplied contracts; XML/ISO enum names and failure examples need
live acceptance. ISO remains textual fields, not packed ISO8583.

Java is no longer part of API readiness. /ready still checks database/schema
and model files when auto-training is enabled. Java health requests are disabled
for Sculpt; status is NOT_CHECKED, not UP. Legacy training capability gates may
remain blocked until typed validation-rejection behavior is verified.

Use app.main:app, not the limited anonymous preview. Keep legacy protocol only
for the original local renderer. No calls to the organisation service were made
during mocked contract tests. Rotate any bearer token pasted into chat.

## Connections

Calls that only read or render share open connections, which are closed after 20 seconds without a call. On HTTPS that saves a handshake for each call.
No cookies are kept, so a call carries only the headers it was given. When an open connection was closed at that moment, the call is repeated once on a
new one. Calls that change something always get a connection of their own and are never repeated. This holds for the organisation's other APIs too.

Both sides of a template, and a failed reply when there is one, are rendered at the same time.

## HTTPS certificates

If the log says the certificate was not accepted, mount your CA certificates as a PEM file and set `SSL_CERT_FILE` to its path.

`JAVA_RUNTIME_TLS_VERIFY=false` skips the check for calls to the Java service only, and logs a warning at startup. Anyone able to
intercept the traffic could then read the token and payloads, so use it for short UAT tests, never in production.
