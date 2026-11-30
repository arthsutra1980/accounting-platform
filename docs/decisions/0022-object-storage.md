# ADR-0022: Object storage: `BlobStorage` port, Cloudflare R2 now, swappable

- **Status:** Accepted — implemented (local disk + R2 adapter; no route serves originals)
- **Phase:** phase-1
- **Date:** 2026-11-28
- **Supersedes:** —
- **Superseded by:** —

> Transcribed from the project decision log. **Decision, Reasons, Alternatives and the
> reversal conditions are copied verbatim.** *Context*, *Implementation notes* and *Related*
> were added at transcription and are not part of the decision.

## Context
SRS §9 asks for S3-compatible object storage, flagged as a future decision in
[ADR-0013](0013-postgres-system-of-record.md). Source documents have to be kept for audit and
re-extraction.

## Decision
1. **New port `BlobStorage`** in `server/` (P3) — minimal surface: `put(key, bytes, content_type)`,
   `get(key) -> bytes`, `delete(key)`, `presigned_get_url(key, ttl)`, `exists(key)`. Domain/services
   depend on the port only.
2. **Adapters, selected by env `STORAGE_BACKEND` (P1/P2):**
   - **`R2BlobStorage` (prod, default now)** — Cloudflare R2 via the **S3-compatible API** using the
     boto3/aioboto3 S3 client pointed at the R2 endpoint. Config: `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`,
     `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `R2_ENDPOINT` (`https://<acct>.r2.cloudflarestorage.com`).
   - **`LocalDiskBlobStorage` (dev/test)** — writes under a configured dir; no cloud creds needed.
   - **Future `S3BlobStorage` / GCS** — the same port; because R2 speaks the S3 API, moving to AWS S3
     is mostly endpoint+creds config, so "swappable" is real, not aspirational.
3. **Bucket is PRIVATE.** Downloads are served via **short-TTL presigned GET URLs**, never public
   objects. Uploads go server-side through the port (the browser never gets write creds in v1).
4. **Key scheme (tenant-scoped, deterministic):**
   `org/{org_id}/company/{company_id}/{yyyy}/{mm}/{document_id}.{ext}`. Tenant prefix aids isolation,
   lifecycle rules and per-tenant cost accounting.
5. **Wire into the existing seam:** on upload, store the original bytes via `BlobStorage`, then set the
   already-existing **`documents.storage_ref`** column (`String(1024)`, currently unwritten) to the
   object key. Add **`content_sha256`** + **`byte_size`** + **`content_type`** columns to `documents`
   for integrity and dedupe detection. The original file becomes retrievable for audit, re-extraction,
   and the document-history view. (Extraction pipeline otherwise unchanged, P5.)
6. **Deletion = soft by default** (documents are audit evidence); hard-delete of blobs only via an
   explicit retention/admin path, never on the normal document-delete action.

## Reasons
- SRS §9 mandates S3-compatible object storage; retaining the source document is required for audit
  and for re-running extraction after a reader/model upgrade.
- A thin port + R2-via-S3-API gives the user Cloudflare now with a genuine one-config-line path to S3
  or GCS later (P1/P2) — the exact "could change in future, make it swappable" the user asked for.
- Presigned private access avoids leaking financial documents through public URLs (privacy).
- It must be designed alongside the DB core because `documents` references the blob and the
  OCR-as-service split (ADR-0024) fetches originals from it.

## Alternatives considered
- **Store PDFs as `bytea` in Postgres** — rejected: bloats the DB/backups, poor fit for large scans,
  against SRS §9. · **Public bucket + unguessable keys** — rejected: security-through-obscurity for
  financial docs. · **Browser-direct presigned PUT** — deferred: nice for large files later, but v1
  routes through the server so antivirus/size/type checks and the `documents` row stay authoritative.

## Consequences
**What would reverse this:**

- Egress/cost or latency pushing us off R2 → swap to S3/GCS behind the same port (config). · A need for
  very large direct uploads → add presigned PUT (additive). · Compliance requiring in-region storage →
  per-tenant bucket/region selection in the adapter.

## Implementation notes
- **Built (plan 0005, D0):** the `BlobStorage` port, `LocalDiskBlobStorage` (development /
  single-node), the key scheme, the three `documents` columns, and byte retention on upload.
- **R2 adapter built (plan 0007, 2026-11-30):** `R2BlobStorage` (`adapters/storage/r2.py`, boto3
  against R2's S3-compatible API, `r2:` references, never overwrites through a conditional put) and
  `presigned_get_url` on the port. Local disk answers it with `BlobNotSupported`. Tested against an
  in-memory fake only; **not yet run against real R2**. No route serves originals or hands out URLs.
  Switching backends does not move files: R2 refuses `local:` references.
- `get`, `exists` and `delete` also take the caller's organization and company, and the adapter
  refuses a ref outside that tenant's prefix.
- `STORAGE_BACKEND` is `local` (the default, unlike Decision 2's "default now" for R2) or `r2`. Any
  other value, or missing `R2_*` settings, fails when storage is first used. See the
  [runbook](../ops/async-ocr-ingestion.md).
- **Tested (plan 0005, D4):** over the API, the stored bytes match the recorded SHA-256; no route
  reads them or accepts or returns a ref; a forged ref pointing at another company is refused.

See the [accounting engine overview](../accounting-engine.md).

## Related
- [ADR-0003](0003-ports-and-adapters.md) — ports and adapters at real seams
- [ADR-0018](0018-auth-integration.md) — company-scoped `documents`
- [ADR-0020](0020-ledger-model.md) — vouchers reference their source document
- [ADR-0023](0023-redis-queue.md) — the queue whose jobs read originals
- [ADR-0024](0024-ocr-service.md) — OCR as a service; the worker reads the original from storage and
  sends it the bytes
