# Architecture — single-process pilot
```
TMS feed / evaluator AWB lookup ---> TMS client (Bearer, per-key sliding window)
              |                                  ^
              v                                  |
      Tenant + NDR dedupe               confirmed action / same-key replay
              |                                  |
              v                                  |
       Conversation store <---- deterministic policy + service
               ^                     |       ^
               |                     v       |
    Ops / customer chat <---- localized reply  privacy-limited language analysis
                                      (optional structured model)
        Persistent scheduler: reminders, escalation, pending writes; periodic feed poll
```

## Modules and lifecycle
| File | Responsibility, rationale |
|---|---|
| app/main.py | HTTP and exact evaluator contracts; no alternate evaluator logic. Operator Basic auth, default-tenant scope, public tokenized chat, health, worker startup. |
| app/config.py | Environmental configuration, no built-in secret. |
| app/store.py | SQLite WAL transactions, encrypted bearer keys, durable state/messages/actions/timeline/reminder schedule/rate reservations/sync status. Store key file and DB on the same secured persistent volume. |
| app/tms.py | Single request path for rate admission, timeout, GET pagination and retries, documented idempotency keys. Response-envelope adapters are explicitly provisional until real sandbox authentication succeeds. |
| app/language.py | Script and Roman-language detection, local semantic patterns, address parsing; optional structured classifier on token-allowlisted text. Unknown data never reaches model. |
| app/policy.py | Action allowlist, exact payload validation, IST dates and slots, pincode syntax; actual serviceability requires TMS. |
| app/copy.py | Localized templates in four languages; avoids unrestricted claims and payment-link invention. |
| app/service.py | State machine, explicit confirmation, persistent pending action, same-key retry, reminder and takeover. |
| static/ | Distinct ops and simulated customer UIs; use real APIs and stored data. |
| tests/, scripts/ | HTTP transport failure injection, local contract and replay; dedicated live smoke script. |

### State transitions
New event -> AWAITING_CUSTOMER (one contact) -> COLLECTING_DETAILS or AWAITING_CONFIRMATION. Proposed change must be confirmed separately. Changed instructions invalidate the old proposal. Explicit yes -> ACTION_PENDING (durable record) -> RESOLVED / RTO_CONFIRMED if acknowledged, ACTION_RECONCILIATION if uncertain; permanent rejection -> HUMAN_TAKEOVER. Unknown/unserviceable pincode never writes. No replies -> one persistent reminder -> HUMAN_TAKEOVER. Abuse -> polite handoff. STOP -> OPTED_OUT immediately, then opt-out write with stable key, no further outreach. Human takeover cancels outreach and suppresses pending automated changes for manual review.

### Concurrency and failure semantics
A single worker and a process lock are deliberate pilot constraints. Thread-striped locks serialize messages, actions, reminder and takeover per conversation. A request reserves its quota in SQLite BEGIN IMMEDIATE before sending. At most 30 reservations per key within sliding 60 seconds, including retries and reconciliation; restart retains quota. Retry GET on transient failures, 429 with Retry-After, bounded exponential backoff/jitter. A write is marked uncertain before any network call so a process crash cannot erase its identity. A lost response is not failure: fetch authoritative shipment, then replay the **same** documented key and payload. The real timeline structure is unknown; no inference from unverified fields. A successful same-key replay is acknowledgment. Permanently uncertain or suppressed actions go to manual review. Exactly-once is not claimed; depends on provider's deduplication semantics, retention and atomicity. Idempotency keys never change on retry. Tests simulate the remote write succeeding before losing the response.

### State and privacy
Only the confirmed action payload goes to TMS. Customer messages and necessary address details remain in protected local storage; bearer keys encrypted using Fernet with the private file key. Model receives only vocabulary-restricted text (unknown spans/digits removed). Data encryption at-rest for all PII, access audits, true multi-user RBAC, key rotation, retention/delete workflows and abuse throttling need production sign-off. No raw PII logging or model traces. Operator password protects queue; IDs are high-entropy capability tokens, never embed in public links. Configured tenant scope excludes evaluator conversations. A single process deliberately trades horizontal scale for simple reliable serialization; shared PostgreSQL, scoped job claims and distributed key rate limiting are the next scale step.

### Known limitations
Sandbox tenant HTTP 500 blocks authenticated integration, actual response schema, real pincode and idempotency tests. Actual model key not provided. No real WhatsApp channel, voice, confirmed delivery status, public deployment, or public repository. Local mock tests cannot establish live behavior. Rate limit/error handling is bounded best effort; large initial 2,000-row backlog requires >40 read calls and is polled asynchronously. TMS reconciliation reads shipment but cannot verify undocumented timeline fields; relies on successful native idempotent replay. Explicit inbound IDs supported internally; evaluator has no message-id field, repeated confirmations cannot create a second action, but generic repeated texts can repeat a non-consequential question. A crash between successful action acknowledgment and reply persistence can leave the customer's reply absent, even though TMS action remains durable.

## Local offline demonstration
`scripts/demo.py` launches the same Service using synthetic events and the explicitly test-only HTTP transport, on loopback with separate demo_data. Eval is disabled, model calls are disabled, and UI labels all data and writes simulated. `app/process_lock.py` holds one OS lock on POSIX or Windows.
