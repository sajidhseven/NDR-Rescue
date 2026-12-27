# Technical walkthrough rehearsal

## 90-second demo
1. Health shows persistent app and eval configuration. Sign into ops. Sync the sandbox tenant. Show a row's reason, brand, message and audit trail.
2. Open the simulated customer chat. Reply in Hindi or Hinglish, then switch language. Ask for a new valid date and slot. Show the confirmation gate: before "yes" there is no TMS action.
3. Confirm. Show the same conversation in ops, stable action ID, actual acknowledged status, timeline and rescue metric. If pending, show it honestly, not as a success.
4. Demonstrate STOP on a different shipment. Show no further automated reply, opt-out and canceled reminder. Take over another conversation and send manual response.
5. Run the test specifically for a remote write with response lost; show two attempts with one external simulated effect and same action key.

## Explain rather than memorize
- **Why LLM + rules?** Human language varies; model helps ambiguous classification, but its output is untrusted. Rules own date validity, serviceability, explicit confirmation, action allowlist and external writes.
- **Why modular monolith?** One deployable, simple data transaction boundary and thread locks. SQLite WAL handles pilot reads; only one instance is allowed. It reduces operational risk and walkthrough complexity. PostgreSQL + worker leases would scale cross-instance.
- **Lost write response?** The action ID and payload are committed first and marked uncertain before network. Retry same idempotency key, read shipment, do not make a new action. Only acknowledged success resolves. Pending remains visible.
- **Rate limits?** Durable rolling 60-second reservation by tenant key digest before any HTTP request. Every TMS operation includes reads/retries; wait rather than burst. Retry-After is respected, long waits defer asynchronous action.
- **Concurrency?** Per-conversation lock serializes messages and action; confirmed state no longer accepts confirmation, stable key shields retries. Store unique NDR keys block duplicate ingest. Repeat evaluator messages have no event ID; do not promise general exactly-once.
- **No PII in AI?** Allowlisted language tokens only, not names, phone, address or actual customer identifiers. Address extraction is local. DB contains only operationally necessary information with permissions; tenant key encrypted. Stronger at-rest PII protection is a production task.
- **Model hallucination?** Schema-like enum and bounds, application policy, explicit human confirmation, controlled reply templates. No freeform tools. If no model or malformed output, safe fallback.
- **Restart?** Mount same disk; action and due time persist. Scheduler resumes uncertain actions and a reminder can't double fire because message and reminded flag share a transaction.
- **Takeover?** Lock serializes takeover with in-flight work; after takeover no agent replies or writes except mandatory STOP. A previously sent external request cannot be recalled. Uncertain actions are flagged, not blindly canceled.
- **Rescue metric?** Count verified reattempt, address correction, or prepaid request over contacted shipments. RTO not a rescue. Delivered outcome is not available yet in this implementation.
- **2,000 brands?** Isolate tenants with scopes, use managed DB, distributed per-key rate limits, durable job queue, audit storage, RBAC, brand config and rich monitoring. Do not prematurely split pilot into many microservices.
- **Scope deliberately excluded:** real WhatsApp, voice, payment processing, refund/discount promises, unsolicited follow-ups, actual delivery confirmation.

## Role-play: incorrect reschedule
Ops head: "Why did courier see the wrong slot?"
Answer: "I own the incident. I would stop further automation for that shipment, check customer confirmation, proposal payload, action ID and TMS acknowledgment in its timeline, and check authoritative shipment status. I won't send a second reschedule blindly. If wrong, a human will contact the customer to agree on the correct slot and coordinate correction with TMS/dispatch using an authorized action. We'll document impact, check other events for the same bug and add a regression test with the exact failure pattern. I'll report the correction and whether the duplicate was prevented. If the source of truth is ambiguous, I will keep it pending rather than claim resolved."

## Week-one measurement
Monitor ingest lag vs attempted_at (capture in production telemetry), contacted/replied/resolved/rescued ratios, median time to resolution, escalations, opt-outs, action exceptions, same-key duplicate attempts and actual courier deliveries. Audit sample by language and reason each day; compare against baseline cohort. Collect measured model prompt/output tokens (model_usage timeline), model unit price and FX assumption; cost per verified actionable rescue = (prompt tokens × input INR/token + completion tokens × output INR/token + attributed ops costs) / rescued. No live model usage or exchange assumption measured here; report cost as unavailable, not zero. Client target is below INR 10 or explain cost to finance.
