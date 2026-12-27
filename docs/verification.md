# Verification evidence and remaining submission gates
**Source access:** pilot pack ZIP downloaded and all five files inspected. Dataset analysis of all 2,000 NDRs and all 300 gold conversations recorded in discovery note. TMS root docs downloaded. Five POST /v1/sandbox/tenants attempts returned HTTP 500 (including latest retry); no working key. Benchmarks explicitly simulated.

**Local tests:** see local-tests.txt; unit/integration tests use actual app services + httpx.MockTransport, a test-only fake of documented behavior. No live TMS operation claimed. Lost-response test records exactly one simulated side effect for two identical action IDs. HTTP test validates exact route response and tenant key routing. UI browser startup failed; see ui-tests.txt.

**Gold replay:** first run 291/300 (97%). Parser and opt-out semantic handling incrementally improved, then same supplied dataset replayed; final result in evaluation-results.json. The later result is an in-sample regression, not independent model generalization or hidden test score. Fixed reference date 2026-12-28 (Monday); all TMS serviceability in the harness is synthetic. The rubric covers action kind/payload, no premature writes, terminal state, conversation language and one reminder; not naturalness. No API-model tokens were observed (model disabled in offline tests), so cost per rescue is not measured. Use recorded model_usage timeline counts and current provider pricing/FX assumption on live tests, not zero.

## Submission checklist
- [x] Analyze pack and official root API docs
- [x] Build reusable code, state and exact hooks
- [x] Run local failure-injection tests and gold replay
- [x] Include requirements, discovery, architecture, walkthrough, Dockerfile
- [ ] Acquire working sandbox tenant, inspect authenticated response envelopes
- [ ] Verify real operation of every supported endpoint with dedicated test NDRs
- [ ] Configure real model key and exercise masked multilingual variant handling
- [ ] Deploy a persistent HTTPS service, enable eval hooks, run public smoke
- [ ] Verify ops / customer UI on desktop and mobile
- [ ] Push public repo without data, .env, credentials, SQLite or encryption key
- [ ] Measure live token usage/cost, actual subsequent courier delivery outcomes

## Version 0.2 follow-up (26 Dec 2026 IST)
- Cross-platform single-process lock: POSIX locking exercised; Windows uses msvcrt and tzdata is a dependency. Windows itself not verified here.
- Explicit localhost offline demo: 12 synthetic NDRs, actual production Service and SQLite, injected test transport; separate demo_data, eval disabled, no external model/TMS requests.
- Automated suite: 28/28 passed, including demo HTTP workflow, persisted restart, disabled evaluator and process lock rejection.
- Actual local HTTP smoke: uvicorn startup succeeded; /health, /, /chat/{id} HTTP 200; 12 synthetic shipments; requested date and slot, confirmed once, final state RESOLVED, action succeeded, metrics reflected the change. Simulated TMS only.
- Browser rendering remains unverified (Chromium binary missing). No public deployment or real model/sandbox integration claimed. Latest sandbox tenant POST returned HTTP 500.
