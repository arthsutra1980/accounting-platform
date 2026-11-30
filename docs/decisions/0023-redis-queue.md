# ADR-0023: Redis roles + background work: `TaskQueue` port, mechanism deferred

- **Status:** Accepted — implemented (RQ adapter; not yet run against real Redis)
- **Phase:** phase-1
- **Date:** 2026-11-28
- **Supersedes:** —
- **Superseded by:** —

> Transcribed from the project decision log. **Decision, Reasons, Alternatives and the
> reversal conditions are copied verbatim.** *Context*, *Implementation notes* and *Related*
> were added at transcription and are not part of the decision.

## Context
Until invoice reading moved off the request, Redis held only sessions
([ADR-0015](0015-auth-identity.md)). The posting engine needs no queue. Asynchronous ingestion is the
first real background job.

## Decision
1. **Redis roles are explicit and bounded:** (a) **server-side sessions** — built, ADR-0015, keep as
   is; (b) **optional cache / rate-limit / posting-idempotency keys** — add only when a concrete need
   appears; NOT a general dumping ground. Redis is **not** a system-of-record (Postgres is, ADR-0013).
2. **Background processing goes behind a `TaskQueue` port** (`enqueue(job, payload)` + a worker
   entrypoint) — the real swappable seam. **The mechanism is DEFERRED (P6): we build the port when the
   first real async job lands, not before.** Module 6 does NOT need it — posting is synchronous and
   transactional; a queue there would be accidental complexity.
3. **First real async consumers (when they arrive):** OCR extraction when split out to a service
   (ADR-0024), bulk/Tally import, report/GST-return generation. The **initial adapter recommendation
   is RQ** (Redis-native, simplest, matches the existing Upstash Redis) behind the port; **Celery** is
   the documented upgrade if we need richer retries/scheduling/fan-out; **Cloud Tasks/SQS** remain
   portable alternatives (P1).
4. **CAVEAT (durable):** RQ/Celery workers need a **persistent TCP Redis connection** (blocking
   BRPOP). Upstash serverless Redis supports TCP on paid tiers but is HTTP-first; if the queue adapter
   can't hold a stable connection to the session Redis, run a **separate dedicated Redis** for the
   queue (or pick Cloud Tasks). Don't assume the sessions Redis instance can also back the worker.

## Reasons
- The honest state is: sessions are the only Redis use today, and nothing in Module 6 needs a queue.
  Building Celery/RQ now would be speculative (violates P6). Defining the *port* now keeps the boundary
  so OCR-as-service and bulk import drop in cleanly later.
- Naming RQ-first-then-Celery gives executors a default without locking the mechanism.

## Alternatives considered
- **Pick Celery and build it now** — rejected (P6): no current consumer; operational weight unearned.
  · **No queue, do async inline** (background threads / FastAPI BackgroundTasks) — acceptable for the
  very first lightweight async need, but doesn't survive restarts/retries; the port lets us start there
  and upgrade. · **Postgres-as-queue (SKIP LOCKED)** — viable fallback if we want zero new infra;
  documented as an adapter option.

## Consequences
**What would reverse this:**

- A heavy async workload arriving sooner than expected → implement the adapter earlier (the port is
  ready). · Upstash connection limits biting → dedicated queue Redis or Cloud Tasks adapter.

## Implementation notes
- **Built (plan 0007, 2026-11-30):** the `TaskQueue` port (`ports/task_queue.py`),
  `InlineTaskQueue` (the default: the job runs in the API process, no Redis), `RqTaskQueue` and the
  worker (`python -m app.worker`). The first consumer is document extraction.
- **Chosen mechanism:** RQ on a **dedicated** Redis (`QUEUE_REDIS_URL`, no fallback to `REDIS_URL`).
  The setting is `queue: inline|redis`. The Postgres `SKIP LOCKED` fallback is **not built**.
- **Retries:** one try and 3 retries (10, 60 and 300 s with RQ; no delays inline), then the document
  is `failed`. RQ keeps the failed job in its `FailedJobRegistry` for 14 days. Inline keeps no
  dead-letter.
- **Lost jobs:** `python -m app.requeue_stale` re-queues documents left `queued` or `processing` for
  30 minutes. It must be scheduled by the operator.
- **Not verified:** tests use a stand-in `rq` module. No run against real RQ or a real queue Redis
  has been made yet (see the [runbook](../ops/async-ocr-ingestion.md#not-yet-verified)).
- Idempotency comes from the database, not the queue: a job claims its document with a conditional
  `queued → processing` update.

## Related
- [ADR-0005](0005-queue-first-extraction.md) — queue-first extraction (per-tenant fairness and
  quota backpressure are **not** built)
- [ADR-0022](0022-object-storage.md), [ADR-0024](0024-ocr-service.md) — the other halves of
  asynchronous ingestion
- [Async ingestion flow](../accounting-engine.md#documents-asynchronous-ingestion) and the
  [operations runbook](../ops/async-ocr-ingestion.md)
