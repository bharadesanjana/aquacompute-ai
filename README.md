# AquaCompute AI

AquaCompute AI is a local workspace for analyzing AI usage, reviewing efficiency
findings, estimating water footprints, and comparing optimization experiments.

## Windows setup and startup

Run the commands from the frontend directory. Use Node.js 20.19 or a compatible
22.12+ release and Python 3.10+ with SQLite 3.35+. This checkout was tested with
Node.js 26 and Python 3.14.

1. Install the frontend packages.

   ~~~powershell
   npm ci
   ~~~

2. Use the existing sibling Python environment if available. For a fresh
   checkout, create one inside the frontend directory and install the backend
   packages.

   ~~~powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   ~~~

   FastAPI and Uvicorn are required. LangGraph is optional at runtime.
   If the environment cannot install LangGraph, install just the required
   packages and keep the deterministic fallback.

   ~~~powershell
   .\.venv\Scripts\python.exe -m pip install fastapi uvicorn
   ~~~

3. Set the Vite backend target in the ignored root .env.local file if needed.
   The existing local setup uses port 8001. Without any override the Vite
   configuration defaults to port 8000.

   ~~~dotenv
   AQUA_API_PROXY_TARGET=http://127.0.0.1:8001
   ~~~

4. Launch both local servers.

   ~~~powershell
   .\Start-AquaCompute.ps1
   ~~~

   Open http://localhost:5173. The launcher runs backend.main:app on the
   loopback port resolved by Vite and starts Vite on port 5173. It validates
   the FastAPI routes and the Vite proxy, reuses healthy listeners, and leaves
   unrelated or stale processes alone. Launcher logs are in the ignored
   startup.local directory. For a different frontend port use -FrontendPort
   and include its origin in AQUA_CORS_ORIGINS before starting FastAPI.

For foreground logs, use separate PowerShell windows and the same configured
backend port. The example uses the existing sibling virtual environment.

~~~powershell
..\.venv\Scripts\python.exe -B -m uvicorn backend.main:app --host 127.0.0.1 --port 8001
~~~

~~~powershell
npm run dev -- --host localhost --port 5173 --strictPort
~~~

Use the Vite origin in the browser so dashboard requests and CSV downloads
use the session cookie. The FastAPI OpenAPI interface is at /docs on the
backend origin. A 401 from /api/auth/me without a session is expected.

## Architecture

| Area | Implementation |
| --- | --- |
| React and Vite | Landing page, registration, login, profile, and protected hash-routed dashboard. Vite proxies same-origin /api requests. |
| FastAPI and SQLite | Server-side sessions, application ownership checks, upload validation, authenticated reports, and stored experiment results. Repository code owns SQLite queries and transactions. |
| Usage and reports | Import UTF-8 daily CSVs with date, requests, tokens, and optional energy_kwh. Reimporting an application/date replaces that row. Reports export the selected application's stored rows. |
| Request telemetry and audit | Import request IDs, ISO timestamps with offsets, model, input/output tokens, SHA-256 fingerprints, and latency in ms. Execution ID, parent request ID, and energy are optional. Use public/demo/synthetic-request-logs.csv for a test application. Daily totals only support aggregate spike detection. |
| Water Footprint | Conditional estimates use supplied energy and explicit cooling and electricity water intensity factors. Coverage identifies the recorded days with energy. |
| Optimization Centre | Audit-backed recommendations and persistent review decisions. Accepting a recommendation records a decision. Implementation and validation are manual. |
| Impact Comparison | Local synthetic caching experiments and explicitly authorized Gemini REST experiments. The dashboard separates observed activity, synthetic activity, and conditional resource estimates. |
| Sustainability Analysis | Efficiency Auditor → Water Footprint Analyst → Optimization Agent. FastAPI streams step progress and results as NDJSON. LangGraph runs the three nodes when installed. The labeled local fallback runs the same services without Gemini. Graph tracing is disabled. |

## Environment variables

| Setting | Purpose |
| --- | --- |
| AQUA_API_PROXY_TARGET | Local Vite proxy destination. The launcher resolves it from the same development configuration as Vite. |
| VITE_API_BASE_URL | Optional public API origin for a separate deployment. Leave unset for the local proxy. Only put public values in VITE_ variables. |
| AQUA_DB_PATH | SQLite path override. Default is backend/data/aquacompute.sqlite3. Use the same value for migrations and the server. |
| AQUA_CORS_ORIGINS | Comma-separated trusted frontend origins. Defaults include localhost and 127.0.0.1 on ports 5173 and 4173. |
| AQUA_SECURE_COOKIES | Set to 1 for HTTPS behind a proxy. Local loopback development supports HTTP. |
| GEMINI_API_KEY | Optional backend secret. Set it in the PowerShell session that starts FastAPI. The launcher also accepts a single GEMINI_API_KEY=value line in ignored backend/.env. A shell value takes precedence. |
| GEMINI_TIMEOUT_SECONDS | Optional Gemini socket timeout from 1 to 120 seconds. Default is 60. |

The launcher passes the Gemini key to FastAPI and removes it from the environment
used to launch Vite. To set it without echoing in PowerShell:

~~~powershell
$secret = Read-Host 'Gemini API key' -AsSecureString
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new('', $secret).Password
.\Start-AquaCompute.ps1
~~~

If FastAPI is already running, restart it from the key-bearing session to
apply environment or dependency changes. FastAPI started directly through
Uvicorn reads the process environment.

## Existing accounts and legacy applications

Back up the SQLite database and stop older FastAPI instances before moving
to the authenticated version. Startup applies an additive migration and
preserves application IDs and linked records. Legacy applications without
owners remain private. After the owner registers, use the local operator
command below with the same AQUA_DB_PATH as the server. Verify the account
and application independently before assignment.

~~~powershell
..\.venv\Scripts\python.exe -B -m backend.assign_legacy list
$email = Read-Host 'Verified owner email'
..\.venv\Scripts\python.exe -B -m backend.assign_legacy assign --application-id ID --email "$email"
~~~

The command assigns only an unowned application. Existing telemetry, review
decisions, and experiment history remain linked to that application. Refresh
the dashboard using the assigned account. New applications automatically belong
to the signed-in user.

## Verification

Run the complete backend suite from the frontend directory. Use the virtual
environment that starts FastAPI.

~~~powershell
..\.venv\Scripts\python.exe -B -m unittest backend.test_auth backend.test_api backend.test_auditor backend.test_optimization backend.test_experiments backend.test_gemini backend.test_sustainability -v
npm run build
npm run lint
~~~

The tests use temporary databases and mocked Gemini responses. The LangGraph
parity test runs when the package is installed.

For a metadata-only Gemini connection check, use the terminal holding the
key. Model discovery can succeed even when generation is unavailable.

~~~powershell
..\.venv\Scripts\python.exe -B -m backend.gemini_experiments --list-models
~~~

If you explicitly want to test generation, this diagnostic sends one request,
uses no retries, and writes no database records.

~~~powershell
..\.venv\Scripts\python.exe -B -m backend.gemini_diagnostic --model gemini-3.8-flash --confirm-live
~~~

## Known limitations

- Native LangGraph needs its Python package. Install with certificate checking
  enabled. If a corporate proxy requires a custom certificate, use its approved
  CA bundle with pip's --cert option. A network permission denial before an HTTP
  response requires access to the package index. The fallback remains usable
  with FastAPI and Uvicorn alone.
- Gemini requires a valid key, Python HTTPS connectivity, model access, and
  available provider capacity or quota. The readiness badge confirms key
  configuration. The metadata and generation checks test provider access
  separately. The REST client verifies TLS, never retries generation, and
  reports provider errors without logging credentials, prompts, or raw
  responses. The application-scoped in-memory response cache expires after
  ten minutes and clears when FastAPI restarts.
- Audit findings are rule-based observations or suspicions. Energy and water
  estimates depend on supplied measurements and assumptions. Synthetic runs
  do not measure real model tokens or infrastructure energy.
- SQLite and the launcher target local development. Accounts use salted
  scrypt hashes, expiring HttpOnly sessions, and ownership checks. Use HTTPS
  and trusted origins when deploying beyond loopback. Email verification and
  password recovery are outside the current account flow.

## Deploy on Render

Create one **Docker Web Service** from a Git branch containing this directory.
FastAPI serves the Vite build and the API from one HTTPS origin. This keeps
the existing Strict session cookie and lets React reach the deployed API at
the same origin. The Windows launcher and local Vite proxy are still available
for development.

| Render setting | Value |
| --- | --- |
| Runtime | Docker |
| Root Directory | Blank if this directory is the repository root; `frontend` if the Git repository contains it as a subdirectory |
| Dockerfile Path | `./Dockerfile`, relative to the chosen Root Directory |
| Docker Build Context | `.`, relative to the chosen Root Directory |
| Docker Command | Leave blank. The image starts `uvicorn backend.main:app` on `0.0.0.0:$PORT` with one worker. |
| Health Check Path | `/health` |
| Instance | One paid web instance with a persistent disk for durable SQLite |
| Disk mount path | `/var/data` |
| `AQUA_DB_PATH` | `/var/data/aquacompute.sqlite3` |
| `AQUA_CORS_ORIGINS` | The assigned public HTTPS origin, for example `https://aquacompute-ai.onrender.com`, with no trailing slash. Add any custom HTTPS origin you use. |
| `VITE_API_BASE_URL` | Leave unset for this same-origin deployment. The optional build-time override accepts a public API origin. |
| `GEMINI_API_KEY` | Optional backend secret in Render's Environment settings. |

The Docker image sets `AQUA_SERVE_FRONTEND=1`, `AQUA_SECURE_COOKIES=1`,
and `AQUA_ENABLE_LOCAL_MODELS=0`. The default local behavior remains
API-only FastAPI, local model access enabled, and the SQLite file under
`backend/data` unless `AQUA_DB_PATH` is set. Vite hash routes work from
`https://<service>.onrender.com/#/dashboard` with no rewrite.

Render creates a fresh SQLite database on the disk; the project's local
database and secrets stay out of Git and the image. To bring existing records
over, use a consistent SQLite backup and transfer it privately to the disk
before opening the hosted app to users. A free Render instance has an
ephemeral filesystem and can lose accounts and imported records on restart
or redeploy. Keep SQLite on a single service instance.

The live AI Demo comparison and semantic cache lookups depend on server-local
Ollama. Render cannot reach Ollama or LM Studio running on your laptop.
The hosted comparison shows that it is disabled. The FAQ assistant can use
Gemini when configured and otherwise uses its labeled synthetic fallback.
Known FAQ, exact and normalized cache lookups, synthetic Impact Comparison,
and deterministic sustainability analysis do not require Ollama.

For a smoke test, open the deployed `/health`, register or sign in from the
deployed home page, then open the dashboard and verify that records are
still present after a service restart. See [Docker on Render](https://render.com/docs/docker)
and [Render persistent disks](https://render.com/docs/disks).

## Signed-in AI Demo

Select an application and open AI Demo. Start a fresh cache, then submit the
same question twice. The page displays the provider, answer, cache status,
and provider calls for that run. The app tries configured Gemini first,
then an already running loopback Ollama or LM Studio model. A clearly marked
synthetic FAQ answer is used if neither provider returns usable text.
Provider attempts and synthetic executions are counted separately.

For semantic cache matching, run `ollama pull qwen3-embedding:0.6b`
with Ollama running locally. Exact, normalized and known FAQ matches still
take precedence. Semantic matching compares questions within the same
application and demo run. Low-confidence matches or an unavailable embedding
model produce cache misses. Embedding requests do not count as generation calls.

If the existing local account password is unavailable, open a PowerShell
terminal in this directory and run the password reset against the same
AQUA_DB_PATH used by FastAPI. Enter the new password at the hidden prompts.
Application ownership and linked records remain in place.

    ..\.venv\Scripts\python.exe -B -m backend.reset_password --email owner@example.com
