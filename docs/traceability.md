# Requirement traceability and verification
Status is scoped to the code and test evidence; "local" never means verified deployed.

| Priority / requirement | Implementation path | Verification gate |
|---|---|---|
| P0 M1 discovery | docs/discovery.md; raw pack analyzed | Sources read; note reviewed |
| P0 M2 TMS key/pagination/rate/retry | app/tms.py, app/store.py | local transport tests; sandbox blocked at tenant creation |
| P0 M3 multilingual conversation | app/language.py, app/service.py | four languages, switch/clarify, confirmation tests; configured AI live test outstanding |
| P0 M4 actual TMS writes | app/service.py, app/tms.py | durable same-key retries; live write and response shape unverified |
| P0 eval exact contract | app/main.py | local HTTP contract test then public URL smoke |
| P0 M6 privacy/safety | app/language.py, app/store.py, app/service.py | opt-out/redaction/tenant/injection tests |
| P0 M5 ops console | static/index.html, app/main.py | authenticated real-data queue/chat/timeline/metrics/takeover |
| P1 persistent reminder | app/service.py, store | clock-driven one reminder and handoff |
| P2 G1 harness | scripts/evaluate.py | gold outcomes; no live/model claims without execution |
| P2 G2 brand config | app/policy.py | validate language/actions/timing; global safety immutable |
| P3 public deploy | Dockerfile, README | hosting credentials + persistent disk + key + evaluator flag + public smoke |

## Evidence for this delivery
- Local workflow/integration tests: see local-tests.txt (includes exact eval HTTP contract and simulated lost-response case).
- Gold replay: evaluation-initial.json (untuned initial regression) and evaluation-results.json (same-data regression after general parser improvements).
- UI: API/JavaScript syntax verified; browser rendering unverified.
- All real sandbox and public deployment gates remain open. No actual LLM usage measured. See verification.md.

**Version 0.2:** a separate localhost-only offline demo runs the actual services with synthetic scenarios; this is not an evaluator substitute. Windows startup code uses msvcrt and timezone data dependency. Actual HTTP demo was exercised; 28 local tests passed. Real sandbox key and public deployment gates remain open.
