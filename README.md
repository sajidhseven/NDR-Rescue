# Dellivery NDR Rescue
Production-minded hackathon pilot for failed COD deliveries. FastAPI + SQLite (persistent disk), restrained ops console, WhatsApp-style **simulated** customer chat, and optional OpenAI intent classification. A real TMS write is made only after confirmation and deterministic validation.

**Verification status — 26 Dec 2026 IST:** pilot pack and TMS root docs inspected. Tenant creation returned HTTP 500 repeatedly, including the latest retry; no authenticated sandbox or public deployment was available. Local tests and gold replays use a deliberately simulated HTTP transport. Do not submit this as verified live until the checklist below passes.

## 1. Try the complete offline demo first (Windows or Linux)
This intentionally uses synthetic shipments and a simulated TMS via the **same** persistent conversation service. No sandbox credentials, external AI or actual customer messages are used. Evaluator hooks are disabled in demo mode. The data is isolated under `demo_data/`, separate from the real sandbox database.

First run on Windows PowerShell (in the extracted ndr-rescue folder):
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m scripts.demo
```

Linux/macOS:
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m scripts.demo
```

Open http://127.0.0.1:8000. There is no login in localhost-only demo mode.
- Select **DEMO-001** (or another open shipment), then **Open customer chat**.
- Request an available date in ISO format (today through +3 days in IST, excluding Sunday) and a slot, e.g. `Deliver YYYY-MM-DD evening`. Reply `Yes` to confirm.
- Refresh the queue to see persisted state, action record, audit timeline and recalculated metrics. Try **DEMO-002** for address correction, **DEMO-003** for Hindi payment-mode flow, **DEMO-004** for Tamil timing, or **DEMO-005** for human takeover. **DEMO-008/009/010/012** are synthetic examples already processed through the workflow.
- To start over with a separate demo database, stop the server and run `python -m scripts.demo --fresh`. Do not use demo mode for the hackathon's public evaluator.
- The code has been tested on Linux and contains the Windows-compatible file lock and timezone dependency; Windows itself still needs verification.

## 2. Connect the actual sandbox
Python 3.12 recommended.
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env (never commit it). Add OPS_PASSWORD, TMS_API_KEY and optional OPENAI_API_KEY.
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```
Open http://127.0.0.1:8000, sign in as **ops** with the configured password. Without a configured password, only loopback dev mode with eval disabled is permitted. Without a TMS key the ops queue is intentionally empty. The customer interface is a simulated chat, not WhatsApp Business integration. Click Sync TMS; the background poller also polls every five minutes and creates conversations for open NDRs. Click an AWB, then Open customer chat to simulate a reply. The evaluator uses exactly the same Service.

### Acquire a sandbox key
```bash
curl --request POST 'https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants' \
  --header 'Content-Type: application/json' --data '{"name":"NDR rescue pilot"}'
```
Use the returned key in .env; never paste it into GitHub or frontend code. If this returns 500, wait and retry boundedly; if unavailable, contact the TMS team for a working key. The documented API supports bearer auth, paged feed, shipment reads, idempotent writes and pincode serviceability. Authenticated response schemas (including NDR list envelope and serviceability field) require live verification: see `app/tms.py` adapters. A malformed or unrecognized schema fails closed.

### Configure AI
Set OPENAI_API_KEY and OPENAI_MODEL. The model sees only vocabulary-allowlisted text with unrecognized tokens replaced; explicit rules handle safety and common intents. The provider can be unavailable without blocking core deterministic flows. Model outputs are constrained entities/intent, never messages or arbitrary tool calls. The model has not been exercised against a real endpoint in this environment.

## 3. Local verification
```bash
python -m unittest discover -v
python -m scripts.evaluate /path/to/pilot_pack/sample_conversations.jsonl
```
Do not commit the pilot data, private credentials, SQLite database, encryption key, or real customer data. The harness uses a fixed Monday reference date because real production must reject Sundays; otherwise relative date gold labels may conflict. Mock TMS serviceability is not evidence of actual serviceability. See docs/evaluation-initial.json and docs/evaluation-results.json for in-sample regression measurements, docs/local-tests.txt for actual executed tests.

## 4. Deploy (not yet deployed)
- Create a public GitHub repository now containing this source only; review `git status` before adding.
- Build the supplied Dockerfile on a Docker-capable public host; run exactly one worker and one instance with a **persistent volume mounted at /data**. Use HTTPS, not public plaintext HTTP. The key file and database must survive restarts together. Back them up securely; restrict filesystem and platform access.
- Set DATA_DIR=/data, TMS_API_KEY to your sandbox key, OPS_PASSWORD to a strong private password, OPENAI_API_KEY where available, ENABLE_EVAL=true, TMS_BASE_URL to the documented sandbox. Do not expose credentials in environment build logs.
- Set a public port via PORT; configure host health check /health. Check that health returns eval_enabled true, tms_configured true, ai_configured true when expected.
- Ensure outbound HTTPS to the TMS and model provider; inspect errors without recording customer text or credentials.
- Test real TMS contract and both exact evaluator endpoints on public URL. An unknown response envelope must be corrected against observed live API data, not guessed. Do not change payload fields without evidence.
- Verify persistent volume, restart recovery, real invalid/valid pincode, one reminder, lost-response retry (simulated failure injection + live same-key replay on dedicated test shipment), tenant isolation, ops auth and takeover, and evaluator exact response.

### Public evaluator smoke test
Use a dedicated sandbox AWB, not a real production shipment. Start a new conversation; follow initial agent guidance. Only send explicit confirmation to a sandbox shipment you intend to modify.
```bash
export LIVE_BASE=https://YOUR-DEPLOYED-APP
export TMS_API_KEY='YOUR-SANDBOX-KEY' # in your terminal only
python -m scripts.live_smoke --awb YOUR_TEST_AWB --message "Please deliver tomorrow morning"
# When the proposal is correct and valid, rerun with --message "Yes" and --conversation-id ID.
```
If tomorrow is Sunday use an available date. Hook request/response schema is exact:
- POST /api/eval/conversations: {"awb":"...","tms_api_key":"..."} -> {"conversation_id":"...","messages":[{"text":"..."}]}
- POST /api/eval/conversations/{id}/messages: {"text":"..."} -> {"messages":[{"text":"..."}]}
No additional evaluator auth when enabled; conversation IDs are unguessable capability tokens. Keep the IDs private. Ops is authenticated and only sees the configured tenant; evaluator tenants are isolated. Rate limit is 30 TMS requests/minute per key, not a public ingress quota. A staff-facing production version needs ingress abuse protection, real identity and RBAC, WhatsApp opt-in/channel integration, key rotation, privacy review and load tests.

## 5. Read this before walkthrough
- docs/discovery.md — two-page discovery note and client targets
- docs/traceability.md — implementation-to-verification map
- docs/architecture.md — request lifecycle, trade-offs and failure modes
- docs/walkthrough.md — short explanatory walkthrough and incident role-play
- docs/evaluation-results.json — simulated gold-label replay results

### Optional G2 brand settings
Set `BRAND_CONFIG_JSON` to a JSON map of exact brand names to policies: `tone` ("professional" or "warm"), `languages` (subset of en, hi, hinglish, ta), `actions` (subset of globally supported actions, **must include opt-out**), `reminder_seconds`, `escalation_seconds`. Unsupported brand action/language is routed to ops; global validation, mandatory opt-out and confirmation cannot be overridden. Invalid configurations fail at application startup.
