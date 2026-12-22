# Run everything on this computer

Double-click `start-app.cmd`. It starts the renderer, backend and UI, then opens the browser. Close it with Ctrl+C.

The UI must be in `biller-ai-ui` (or `transformation-agent-ui`), inside this project or beside it.

Needs Python 3.13, Java 8 or newer, and Node: 22.22.3 or later for the UI on the latest Angular, 22.12 or later (such as 22.13.1 with npm 10.9.2) for
its branch whose name ends with `node-22-13`. The first start downloads packages.

By default templates run in `renderer/`, a small local FreeMarker server that uses the same request format as Sculpt. It is not Sculpt, so
confirm with the real server before relying on a result. To use your own systems instead, create `runtime-private/settings.env` with one
`NAME=value` per line, using the names in `configmap.yaml`:

```text
JAVA_RUNTIME_URL=https://YOUR-SCULPT-HOST
JAVA_RUNTIME_REQUEST_PATH=/YOUR/REQUEST/PATH
JAVA_RUNTIME_RESPONSE_PATH=/YOUR/RESPONSE/PATH
JAVA_RUNTIME_BEARER_TOKEN=YOUR-TOKEN
```

Billers, routes, pass-throughs and templates come from `org_simulator.py`, with about 470 templates in 14 countries from `org_templates.py` to learn from: invented records, kept in memory until you close the window. It is used
only while `JAVA_RUNTIME_URL` and `ESB_BASE_URL` are not set. To use your own systems here, put the settings in
`runtime-private/settings.env`, one `NAME=value` per line. Git ignores that folder. Confirmed changes then reach your real systems.

Data goes to `runtime-private/local.sqlite`, never to the organisation database. Logs are in `runtime-private/logs`. `backend.log` shows every step, including the exact call sent to the
renderer as a curl command. To watch it live, run this in PowerShell:

```powershell
Get-Content runtime-private\logs\backend.log -Wait -Tail 30
```

It contains the payloads you test with. Set `$env:LOG_PAYLOADS='masked'` before starting if they hold real customer data.

Not for deployment. `renderer/lib` contains Apache FreeMarker 2.3.32 (Apache License 2.0) and Jaxen (BSD style licence).
