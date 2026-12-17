# Operational logging

Application logs are structured JSON written to **stderr**, suitable for collection by the deployment supervisor. Worker stdout remains reserved for its existing machine-readable JSON result.

## Coverage

51 modules are instrumented: API controllers/response handling, service workflows, transformation generation/testing/diagnostics/tools, Java integration, mapping/learning repositories, model orchestration and feedback workers. Database sessions also log open/close and failures.

- INFO: request start/end, status, duration, service/workflow start/end, job steps, checkpoint loading, baseline evaluation, optimizer progress, candidate evaluation and artifact completion.
- DEBUG: detailed method entry/exit and timings for domain, repository and runtime integration methods.
- WARNING/ERROR: handled and propagated exceptions, with exception class and sanitized stack locations. Existing exception responses and propagation are preserved.

Numerical/tokenization inner loops, generators and third-party library internals are not exhaustively decorated. Training emits progress at the first update and every 50 updates rather than dumping tensor operations or token-by-token output.

Every HTTP request receives a generated `X-Request-ID` response header. Matching logs contain `correlation_id`; jobs use `job-<id>`. The correlation ID is forwarded to model/training subprocesses. Clients cannot inject arbitrary text into the generated request ID.

## What one test looks like

With `LOG_FORMAT=text` and `LOG_PAYLOADS=full`:

```text
15:42:10 INFO    [3f9a1c22] Received POST /transformation-agent/api/v2/transformations/test
15:42:10 INFO    [3f9a1c22] Request body, 412 bytes
         body: {"template": "...", "input_payload": {"msisdn": "250788000111"}, ...}
15:42:10 INFO    [3f9a1c22] Calling Sculpt: POST https://SCULPT-HOST/sculpt/template/validate/v3 (request, JSONTOXML, with a token)
         curl: curl -X POST 'https://SCULPT-HOST/...' -H 'Authorization: Bearer YOUR-TOKEN' -d '{...}'
15:42:10 INFO    [3f9a1c22] Sculpt rendered the template in 45 ms (132 characters)
         output: <Payment>...
15:42:10 INFO    [3f9a1c22] Test passed: the output is valid XML
15:42:10 INFO    [3f9a1c22] Answered POST /transformation-agent/api/v2/transformations/test with 200 in 61 ms
```

The code in brackets is the start of the `X-Request-ID` response header, so one request can be followed from start to end.
Failures also say what to check: a refused token, a wrong address, a timeout or an untrusted certificate.

## Configuration

| Variable | Values | Default |
|---|---|---|
| `LOG_LEVEL` | `DEBUG` adds every internal method | `INFO` |
| `LOG_PAYLOADS` | `masked`: field names and structure. `full`: real values, the template and a runnable curl. `off`: sizes and results only | `masked` |
| `LOG_FORMAT` | `json` for log collectors, `text` for a terminal | `json` |

Restart the API and worker after a change. `scripts.run_local` uses `text` and `full`.

Use `full` only with test data: it writes customer names, phone numbers and account numbers to the log. The application logs a
warning at startup when it is on. Bodies longer than 32,000 characters are cut. Health checks are logged only when they fail or at `DEBUG`.

Production API launch:

```text
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --no-access-log
```

The application supplies its own request logs. Disabling Uvicorn's separate access log avoids recording raw query strings. Configure your gateway/proxy log redaction separately. The local launcher already disables that access log.

Collect stderr separately for API and worker. Configure retention, access control and rotation in the deployment log collector; the application does not create unbounded log files or provide log rotation. Third-party warnings/startup lines may still be plain text alongside the application JSON records.

## Privacy

In every mode, the Sculpt token is replaced by `YOUR-TOKEN`, and the database URL, gateway key, incoming headers, query strings and
uploaded files are never logged. Fields that look like credentials (`password`, `pin`, `otp`, `token`, card numbers, and ISO fields 2,
35, 36, 45, 52 and 55) are shown as `***`. This works from field names, so a secret stored under an unrelated name is not recognised:
another reason to keep `full` out of production.

With `masked`, values, templates, constants and quoted text in error messages are hidden. Unknown paths are logged as `unmatched`, and
exception locations contain the file, line and function only. Do not enable SQL parameter logging in production.

All payload logging goes through `app/core/activity.py`.

## Verification

80 tests passed, including secret-redaction, unknown-path/query redaction, request-ID propagation, job context, handled exceptions and INFO/DEBUG behavior. A real isolated four-step training job verified that stderr logs do not corrupt the child-worker JSON protocol; it did not activate weights.

Evidence:
- `sample-data/logging-regression.xml`
- `sample-data/logging-worker-events.log` (synthetic data only)
- `sample-data/logging-worker-verification.json`

Instrumentation tooling remains outside the deployable project. Recovery checkpoint: `D:\ai-control-room\backups\logging-20261013-155127`.
