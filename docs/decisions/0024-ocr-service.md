# ADR-0024: OCR as an independent service: `HttpExtractor` behind the `InvoiceExtractor` port

- **Status:** Accepted — implemented (not yet deployed)
- **Phase:** phase-1
- **Date:** 2026-11-28
- **Supersedes:** —
- **Superseded by:** —

> Transcribed from the project decision log. **Decision, Reasons, Alternatives and the
> reversal conditions are copied verbatim.** *Context*, *Implementation notes* and *Related*
> were added at transcription and are not part of the decision.

## Context
[ADR-0004](0004-ocr-as-separate-service.md) put OCR behind an `InvoiceExtractor` port from the
start, with only the in-process adapter built; `OCR_MODE=http` raised `NotImplementedError`.

## Decision
1. **Keep the `InvoiceExtractor` port; implement the stubbed `HttpExtractor`** (today
   `OCR_MODE=http` → `NotImplementedError`). `OCR_MODE` stays the single switch:
   `in_process` (current default) | `http` (remote service). No caller changes — `process_file()`
   still calls `extract()` then `classify()`; the split is invisible above the port.
2. **The HTTP boundary mirrors the in-process call exactly:** request = file bytes + filename;
   response = the **pre-classify reading JSON** (`shared/models.py` contract) — parser + text-layer +
   Gemini readings merged, NOT classified. **`classify()` stays in `server/`** (P4: reader reads, code
   decides — accounting judgement never moves into the OCR service). Contract: `POST /extract`
   (multipart), returns the reading; health `GET /healthz`.
3. **v2 (with ADR-0022): accept a `storage_ref` instead of raw bytes** — the service fetches the
   original from `BlobStorage` (shared creds or a presigned GET). Keeps large PDFs out of the HTTP
   body and is the natural shape once uploads are persisted and extraction is enqueued. v1 (bytes-in)
   ships first for parity with today.
4. **Deployment:** `services/ocr/` becomes its own container holding the Google ADC creds
   (`GOOGLE_APPLICATION_CREDENTIALS`, `GOOGLE_CLOUD_PROJECT`, `LEDGERFLOW_LLM_MODEL/LOCATION`); the
   server holds only `OCR_SERVICE_URL`. This isolates the heavy Vision/Gemini deps + GCP creds from the
   API process and lets OCR scale independently.
5. **Async path:** when extraction is enqueued (ADR-0023 `TaskQueue`), the worker calls `HttpExtractor`
   with a `storage_ref`; synchronous small uploads can still call it inline. Queue is not required for
   the split itself.

## Reasons
- The seam was designed from the start (ADR-0004); the port already exists and is proven in-process,
  so this is implementing a planned adapter, not new architecture.
- Splitting isolates GCP creds + large ML deps and allows independent scaling / crash isolation of OCR.
- Mirroring the in-process signature keeps `classify` server-side (P4) and makes the switch a config
  change (P1/P2).
- Sequenced AFTER the engine because in-process extraction works end-to-end today — the split is an
  operational optimisation, not a blocker (P6).

## Alternatives considered
- **Move `classify` into the OCR service too** — rejected: violates P4 (accounting logic would leave
  the core) and couples tenant/masters context into the reader. · **gRPC instead of HTTP/JSON** —
  deferred: HTTP/JSON matches the existing contract and is easier to run/debug; revisit for perf. ·
  **Keep in-process forever** — fine until GCP-dep weight or scaling forces the split; the port means
  deferring costs nothing.

## Consequences
**What would reverse this:**

- In-process proving sufficient at target scale → leave `http` unimplemented (zero cost to keep the
  seam). · Latency of a network hop hurting interactive uploads → keep interactive in-process, use
  `http` only for the async/bulk path (the port allows both).

## Implementation notes
- **Built (plan 0007, 2026-11-30):** the standalone service (`services/ocr/service/app.py`, its own
  `requirements.txt` and `services/ocr/Dockerfile`) and `HttpExtractor`. `ocr_mode: in_process`
  remains the default. The image copies only the domain modules the reader imports, so it holds no
  classify or accounting code.
- **Addition to Decision 2:** besides the file bytes and filename, the request carries
  `company_gstin`. The reader compares it with the GSTINs on the page to tell supplier from buyer,
  and the in-process request context does not cross HTTP. A blank value never falls back to the
  environment's default company. The response is `{"invoices": [...]}`.
- **Authentication:** a shared secret (`OCR_SERVICE_SECRET`) in the `X-OCR-Service-Secret` header,
  checked before the body is read. If the service has no secret set, it refuses every request except
  `GET /healthz`.
- **Handoff is v1 (bytes-in):** the worker reads the original from storage and sends the bytes, so the
  bucket stays private and the service needs no storage credentials. Decision 3 (`storage_ref`) is
  **not built**.
- **Decision 5:** the job carries the `storage_ref`, but the worker finds the bytes through the
  tenant-scoped document row. No upload is read inline in a request any more; with `queue: inline`
  the job runs in the API process after the upload is committed.
- The server image still installs the reading dependencies, so one image serves both modes.
- **Not verified:** the image has not been built and the service has not been run against real Vision
  or Gemini (see the [runbook](../ops/async-ocr-ingestion.md#not-yet-verified)).

## Related
- [ADR-0004](0004-ocr-as-separate-service.md) — the `InvoiceExtractor` port
- [ADR-0010](0010-classify-on-core-server.md) — classify stays on the core server
- [ADR-0022](0022-object-storage.md), [ADR-0023](0023-redis-queue.md) — storage and background work
- [Async ingestion flow](../accounting-engine.md#documents-asynchronous-ingestion) and the
  [operations runbook](../ops/async-ocr-ingestion.md)
