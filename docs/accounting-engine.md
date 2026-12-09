# Accounting engine (Module 6)

LedgerFlow's own double-entry engine. Its immutable general ledger is the **single source of truth**
for the books ([P11](principles.md)). It follows **P4**: the reader reads, the code decides.
Extraction produces a draft; only deterministic code posts, and only when someone with posting
permission asks it to.

| Read next | |
|---|---|
| Schema | [Module 6 ERD](diagrams/erd-module6.md) |
| Ledger model | [ADR-0020](decisions/0020-ledger-model.md) |
| Money and rounding | [ADR-0021](decisions/0021-decimal-rounding.md) |
| Source-document storage | [ADR-0022](decisions/0022-object-storage.md) |
| Background jobs and the OCR service | [ADR-0023](decisions/0023-redis-queue.md), [ADR-0024](decisions/0024-ocr-service.md), [runbook](ops/async-ocr-ingestion.md) |
| Numbering, idempotency, corrections, periods, FY close | [ADR-0025](decisions/0025-engine-semantics.md) |
| Tenancy and roles | [ADR-0013](decisions/0013-postgres-system-of-record.md), [ADR-0016](decisions/0016-tenancy-rbac.md) |
| API snapshots | [documents and bridge](api/openapi-documents.json), [financial years](api/openapi-financial-years.json) |

## From a file to the books

Each step is its own call. Nothing is booked until someone posts. All paths are under `/api/v1`.

| Step | Call | Permission | What it changes |
|---|---|---|---|
| 1. Upload | `POST /extract` | `documents:write` | A `queued` document per file, with its original. `202` with the document ids; the reading is [added in the background](#documents-asynchronous-ingestion) |
| 2. Review | `PUT /documents/{id}/extraction` | `documents:write` | The saved reading. This is what gets bridged |
| 3. Bridge | `POST /documents/{id}/bridge` | `vouchers:write`, `documents:read` | A draft voucher per bookable invoice |
| 4. Check the drafts | `GET /vouchers?status=draft`, `PUT /vouchers/{id}` | `vouchers:read`, `vouchers:write` | Drafts only |
| 5. Post | `POST /vouchers/{id}/post` | `vouchers:post` | A number and `ledger_entries` |
| 6. Report | `GET /trial-balance?fy_id=…` | `reports:read` | Nothing |

A financial year covering the invoice date must exist first (`POST /financial-years`). The whole path
is tested over HTTP in `server/tests/test_api_end_to_end.py`.

## Lifecycle: stages 6–10

```mermaid
flowchart LR
    S["Seed company<br/>chart of accounts + FY"] --> D
    X["Classified invoice"] -- bridge --> D["6. Draft voucher"]
    M["Manual entry"] --> D
    D --> R["7. Review / edit"]
    R --> P["8. Approve &amp; post"]
    P --> L["9. ledger_entries"]
    L --> T["10. Trial balance"]
    P -. "cancel / reverse<br/>(contra entries)" .-> L
```

1. **Seed.** `POST /api/v1/financial-years` seeds the account-group tree, system ledgers (with stable
   codes) and seven voucher types, then creates the year with 12 open monthly periods. Re-running the
   seed creates no duplicates.
2. **Draft (6).** A voucher is entered by hand, or the extraction bridge builds one from
   `classify().journal[]`. The bridge resolves each ledger *name* to a ledger id and creates the party
   and its receivable or payable ledger when needed. An unknown name is an error; nothing goes to
   Suspense. It converts float amounts to `Decimal`, rebalances through Round Off only, and does not
   recompute GST. Bridging the same document again returns the existing voucher. It runs through
   [the bridge route](#documents-bridge-to-drafts); uploading never creates a voucher by itself.
3. **Review (7).** A draft can be edited or deleted. It has no number and no ledger effect.
4. **Post (8→9).** In one transaction: check the lines balance, the ledgers belong to the company and
   the month is open; claim the draft; assign the next gapless number; append `ledger_entries`.
   Posting twice writes one journal.
5. **Trial balance (10).** Computed from `ledger_entries` alone, for a financial year and optionally
   as of a date. No running balance is stored.

## Corrections and period control

| Action | Effect |
|---|---|
| **Cancel** | Same-dated contra. The original becomes `cancelled` and keeps its number. |
| **Reverse** | A new voucher with contra lines on the reversal date, within the same FY. The original stays `posted`; the two are linked. |
| **Lock / unlock month** | Posting into a locked month is refused, contra entries included. |
| **Close FY** | Locks all 12 months, carries balance-sheet balances into the new year's `opening_balance` voucher, and moves the profit or loss to Retained Earnings. |
| **Regenerate opening** | Re-derives the carried opening after a prior-year adjustment, while the prior FY is `closed`. |
| **Lock FY** | Final and irreversible. The year's months can no longer be unlocked, nor its carried opening regenerated. |

Cancel and reverse require a reason. Posting, cancel, reverse, period lock and unlock, FY close, FY
lock and an opening regeneration that changes something each write one `audit_logs` row.

**A voucher is unwound at most once.** Cancel and reverse each build the contra as a draft, then
claim the original with one guarded `UPDATE` (still `posted`, no reversal yet), and only then post.
All of it is one transaction. Of two concurrent calls on one voucher, in any mix, one succeeds and
the other answers `409` and writes nothing. So:

- a reversed voucher cannot be reversed again or cancelled;
- a cancelled voucher cannot be reversed;
- a partial unique index on `vouchers.reverses_voucher_id` stops a second reversal of one original.

If the reversal voucher is itself cancelled, the original keeps its reversal link, so the original can
then be neither reversed nor cancelled. Correct it with a manual voucher.

### Financial-year routes

| Route | Permission | Body |
|---|---|---|
| `POST /financial-years/{id}/close` | `periods:manage` | `{new_fy_id}` |
| `POST /financial-years/{id}/regenerate-opening` | `periods:manage` | `{new_fy_id, reason}` |
| `POST /financial-years/{id}/lock` | `fy:finalize` | `{confirm_label, reason}` |

- `new_fy_id` must be the year that starts the day after `{id}` ends, for close and regenerate.
- `reason` needs at least 5 characters after trimming. `confirm_label` must equal the year's label.
- Regenerate does nothing when the derived lines equal the live opening: no voucher, number or audit
  row, and the same opening voucher is returned. Otherwise it cancels the old opening and posts a new
  one, or only cancels it when nothing is left to carry (`opening_voucher: null`). To adjust the prior
  year first, unlock the month, post, then regenerate.
- Lock needs a `closed` year.
- A year that is not in the active company is `404`, in either position. A refused state or a refused
  posting (a locked month, say) is `409`. A short reason or wrong label is `422`.

## Documents: storage

Originals are audit evidence, so they sit behind the `BlobStorage` port
([ADR-0022](decisions/0022-object-storage.md)).

- **Checks before anything is read:** at most 50 files per request, 25 MB per file and 100 MB in
  all (`413`); the type is read from the file's bytes, not its name or `Content-Type` (`415`); an
  `.xlsx` is also checked for zip bombs and XML entity declarations (`422`).
- **Keys are built by the server** from the organization, company and document ids, plus an
  extension taken from the detected type. `documents.storage_ref` holds `scheme:key`;
  `content_sha256`, `byte_size` and `content_type` describe the bytes. Documents uploaded before
  this have none of the four.
- **Fail closed:** bytes are written after the row is flushed and before commit. If storing fails,
  the request is `503` and nothing is saved; if the transaction later rolls back, the bytes are
  deleted again (best effort).
- **Tenancy:** a ref is read only from a row loaded under row-level security, and the adapter also
  refuses a ref outside the caller's organization and company. **No route serves originals**, and no
  route accepts or returns a ref.

`storage_backend` selects the adapter:

- `local` (default), files under `storage_dir`: for development or a single node. Originals are lost
  if that directory is not on a durable volume, and it is not shared between instances.
- `r2`: a private Cloudflare R2 bucket. See the [runbook](ops/async-ocr-ingestion.md#cloudflare-r2).

## Documents: asynchronous ingestion

No file is read during the upload request (plan 0007). The diagram shows the production profile.

```mermaid
sequenceDiagram
    participant C as Client
    participant A as API
    participant S as Storage (R2)
    participant Q as Queue (RQ)
    participant W as Worker
    participant O as OCR service
    C->>A: POST /extract (files)
    A->>S: store each original
    A->>A: create document (queued), commit
    A->>Q: enqueue one job per document
    A-->>C: 202 + document ids
    Q->>W: job
    W->>W: claim: queued → processing
    W->>S: get the original
    W->>O: POST /extract (bytes, filename, company GSTIN)
    O-->>W: reading, not classified
    W->>W: classify() under the document's company
    W->>W: save: extracted (or retry, or failed)
    C->>A: poll GET /documents
```

1. **Upload.** The API checks the files, stores the originals and creates `queued` documents. If
   storing fails, the answer is `503`: no document and no job. Jobs are enqueued only **after the
   commit**. If enqueuing then fails, it is only logged, and the stale-document sweep recovers it.
2. **Claim.** The worker moves the document `queued → processing` with a conditional update, so a
   redelivered job does nothing. It finds the document under the job's organization and company
   (row-level security), and the bytes through that row, not through the job's `storage_ref`.
3. **Read.** The extractor returns what is printed. Under `ocr_mode: http` this is the OCR service.
   No database transaction is open while the file is read.
4. **Classify** runs on the server, under the document's company (**P4**): its GSTIN tells supplier
   from buyer, and its state code decides the intra- or inter-state split. A GSTR-2A import is parsed
   by the server itself and never goes to the OCR service.
5. **Save.** The reading is stored only if this attempt still holds the claim.

Nothing is bridged or posted automatically. Retries, dead-letter and recovery of lost jobs are in the
[runbook](ops/async-ocr-ingestion.md#retries-failures-and-recovery).

### Configuration toggles

| `config.yaml` key | Default | Production | Selects |
|---|---|---|---|
| `storage_backend` | `local` | `r2` | Where originals are kept |
| `ocr_mode` | `in_process` | `http` | Reading in this process, or by the OCR service |
| `ocr_service_url` | empty | the service's base URL | Used by `ocr_mode: http` |
| `queue` | `inline` | `redis` | Jobs run in the API process, or in `python -m app.worker` |

Secrets (`R2_*`, `OCR_SERVICE_SECRET`, `QUEUE_REDIS_URL`) go in `.env` or the environment. With the
defaults, the same handler runs in one process with no Redis, R2 or OCR service, which is how the
tests cover it.

`DUPLICATE_INVOICE` and `STOCK_UNIT_CONFLICT` warnings compare the invoices within **one file**,
because each file is its own job.

## Documents: upload and review

`POST /api/v1/extract` (PDF, PNG, JPEG) checks each file by its bytes and keeps the original (see
[storage](#documents-storage)). It answers `202` with one entry per file. A new document is `queued` with no invoices; poll `GET /documents`, then read
`GET /documents/{id}`:

```json
{"documents": [{"id": "…", "filename": "…", "status": "queued", "invoices": [], "duplicate": false}]}
```

Both changes (a flat invoice array replaced by this shape, then `200` with readings replaced by
`202`) are **breaking** for clients. Snapshot:
[openapi-documents.json](api/openapi-documents.json).

**GSTR-2A is never booked.** GSTR-2A files go to `POST /api/v1/gst/recon/runs` (plan 0018 D), which
matches them against the purchase register; booking them would count those purchases twice. The v1
`/import/gstr2a` and `/reconcile` were retired in plan 0018 D6; documents of kind `gstr2a` stored
before that stay readable. The bridge answers
`422` for a document of any kind but `invoice`, or one whose reading holds a `gstr2a` row.

**Duplicate uploads.** When a company sends `/extract` a file it already holds (same SHA-256,
whatever the name), nothing is saved or queued. That file's entry is the existing document, with its
current status and reading and `duplicate: true`. This also applies to a repeat within one request.
A `failed` or discarded document does not count, so the file can be retried or added again. Companies are matched separately, so
one never learns what another has uploaded. A per-file lock held until commit stops two simultaneous
uploads both saving it; the database index is not unique. GSTR-2A imports are not deduplicated.
Only identical bytes match here: a re-scan of the same paper invoice is a different file, and is
caught after it is read by the [invoice duplicate check](#duplicate-invoices-rejected_duplicate).

`PUT /api/v1/documents/{id}/extraction` saves the reviewed reading. Send one entry per stored
invoice, in order. Only printed fields are taken; tax, journal and warnings are recomputed. An
invoice's position is its identity (`vouchers.source_item_key`), so invoices cannot be added or
removed. Saving does not change existing vouchers. An omitted or `null` field keeps its stored
value; `items`, when sent, replaces all of that invoice's lines.

> **Send `invoice_total` whenever you correct amounts.** The stored `invoice_total` is not always the
> printed one: when taxable value plus GST differs from the printed total by ₹1 or more, the stored
> value is the computed total, with only a `TOTAL_MISMATCH` warning. Correcting just the lines then
> compares them with that computed figure, so the printed total and its Round Off line are lost and
> the draft is booked at taxable value plus GST.

### Document status

| Status | Meaning | Can move to |
|---|---|---|
| `uploaded` | No reading yet (the column default and older rows). Cannot be reviewed or bridged | `queued`, `extracted`, `failed` |
| `queued` | Waiting for the extraction job. Cannot be reviewed or bridged | `processing` |
| `processing` | A job is reading it. Cannot be reviewed or bridged | `extracted`, `failed`, `queued` (retry or stale) |
| `extracted` | Read, not yet reviewed. It can be bridged as it is: the API does not require a review | `reviewed`, `partially_bridged`, `bridged` |
| `reviewed` | A reviewed reading is saved | `reviewed`, `partially_bridged`, `bridged` |
| `partially_bridged` | Bridged, with at least one invoice not booked | `partially_bridged`, `bridged` |
| `bridged` | Every invoice had a voucher when it was bridged | `bridged` |
| `failed` | The file could not be read. Re-queue it, or upload it again | `queued` (re-queue) |
| `rejected_duplicate` | The company already holds this invoice (same supplier GSTIN + invoice number). Never bridged | `reviewed` (Fix & re-check), `queued` (re-queue) |

Apart from a retry handing `processing` back to `queued`, a user's re-queue and the Fix & re-check
of a duplicate, it never moves backwards: saving a review of a bridged or partly bridged document
keeps its status. The rules live in `domain/document_status.py`. A **discarded** document keeps its
status; discarding is a separate flag (`discarded_at`), see [the inbox](#documents-inbox).
`GET /api/v1/documents/{id}` returns the status, the reading and the vouchers made from it.

`services/fy_resolver.py` picks the financial year for a date: exactly one open year, otherwise
`NO_FY`, `FY_CLOSED`, `FY_LOCKED`, `AMBIGUOUS` or `BAD_DATE`.

## Documents: inbox

The Document Inbox (plan 0008) is built on the routes above plus three more: discard, re-queue and
the duplicate re-check on save. The client polls `GET /documents` while any document is `queued` or
`processing`.

### List and detail payloads

`GET /api/v1/documents` returns one light row per live (not discarded) document of the active
company, newest first, with the vouchers made from it. The query count does not grow with the
number of documents. Beyond the identity and status fields each row carries:

| Field | Meaning |
|---|---|
| `invoice_count`, `party_name`, `invoice_number`, `total` | From the reading (first invoice; `total` sums every invoice). `null` before it is read |
| `party_is_new` | `true` if bridging would create a party for any invoice (exact name match against the party masters); `null` for non-invoice kinds and when there is nothing to bridge yet (queued, processing, failed) |
| `stale` | `true` only for a live `queued` / `processing` document untouched for 30 minutes (`extraction_job.STALE_AFTER`): its job looks lost and it may be re-queued |
| `confidence` | Always `null` today: the reader does not report one yet |

`GET /api/v1/documents/{id}` adds the stored `extraction`, the inbox view of each invoice (with a
per-invoice `party_is_new`), `stale`, `discarded_at`, `stock_masters: "deferred"` (stock is not built;
no stock item is created on posting) and, for a `rejected_duplicate` document, `duplicate`:
`{reason, original_document_id, original_filename}` (the original's fields are `null` once it is no
longer in the inbox). A discarded document can still be read by id.

### Duplicate invoices (`rejected_duplicate`)

Same-file uploads are caught by SHA-256 before anything is saved (see above). A **re-scan** of an
invoice the company already holds is caught after it is read:

- **Identity.** Only a one-invoice `invoice` document has one: its supplier GSTIN (trimmed,
  upper-cased) and invoice number (upper-cased, punctuation dropped, leading zeros in digit groups
  dropped; the same `invoice_key` as reconciliation). A multi-invoice file or a GSTR-2A import never
  has one, so it is never rejected. The identity is stored in `documents.party_gstin` /
  `invoice_number` with every reading.
- **Match.** Another document of the same company with the same identity that is a live `invoice`
  and not `queued`, `processing`, `failed` or `rejected_duplicate`. The oldest match is the original.
- **Verdict.** The extraction job saves the reading but sets `rejected_duplicate` with a
  `DUPLICATE_DOCUMENT` error naming the original's file. It is never bridged (`409`).
- **Race safety.** The check and the write run under a transaction-scoped advisory lock on
  (company, GSTIN, invoice number), taken by the extraction job and by a reviewed-reading save, so two
  documents cannot both pass as the same invoice.

### Saving edits: the duplicate re-check and "Fix & re-check"

Every `PUT /documents/{id}/extraction` recomputes the identity from the edited reading, writes it,
and runs the duplicate check again (excluding the document itself). So:

- Editing a document **into** a duplicate of another live document is refused with `409`
  `code: "duplicate"`, and nothing is saved.
- **Fix & re-check:** a `rejected_duplicate` document can be saved without reading it again. If the
  corrected GSTIN / invoice number is clean, it becomes `reviewed` (into Review) and the duplicate
  info clears. If it still matches, it stays `rejected_duplicate` and the save is refused with `409`
  `code: "duplicate"`. Both fields must be filled in: a blank or incomplete GSTIN or invoice number
  on a rejected document is refused with `422` `code: "identity_required"` (other statuses may still
  save a reading with no identity).

### Discard

`DELETE /api/v1/documents/{id}` (`documents:write`) answers `204`. It is a **soft** discard
(ADR-0022): `discarded_at` is set, the row and the stored original are kept as audit evidence, and
nothing is ever hard-deleted. A discarded document leaves the inbox list, no longer counts for the
SHA-256 or invoice duplicate checks (so the same file or invoice can be added again), and cannot be
reviewed, bridged or re-queued (`409`). A `bridged` or `partially_bridged` document cannot be
discarded (`409`): it is the evidence for its vouchers. Discarding twice is harmless.

A document may be discarded while it is being read: the job's result is then dropped (nothing is
written), it logs an INFO line and exits without a retry.

### Re-queue

`POST /api/v1/documents/{id}/requeue` (`documents:write`) answers `202` with the same entry shape as
an upload (`status: "queued"`), and the job runs after the commit. The old reading and identity are
cleared, and the duplicate check runs again when it is read, so a real duplicate is rejected again
while its original is in the inbox (use Fix & re-check for a misread invoice number instead).

| Current state | Result |
|---|---|
| `failed`, `rejected_duplicate` | Re-queued with a fresh retry budget |
| `queued` / `processing`, `stale` | Re-queued; it **keeps** its attempt count, so a late result from the abandoned job is dropped |
| `queued` / `processing`, not stale yet | `409` `code: "still_processing"` with `retry_after_seconds`; nothing changes |
| Discarded, no stored original, or any other status | `409` with a message |

### Error codes

Most refusals have a plain-string `detail`. These three carry an object, so a client can branch on
`detail.code`:

| Route | Status | `detail` |
|---|---|---|
| `PUT /documents/{id}/extraction` | `409` | `{code: "duplicate", message, original: {id, filename, status}}` |
| `PUT /documents/{id}/extraction` | `422` | `{code: "identity_required", message}` (a `rejected_duplicate` document saved without GSTIN + invoice number) |
| `POST /documents/{id}/requeue` | `409` | `{code: "still_processing", message, retry_after_seconds}` |

### The inbox flow

1. Upload → `queued` → `processing` → `extracted` (or `failed` / `rejected_duplicate`), seen by polling.
2. Review: Edit OCR saves through `PUT …/extraction` (→ `reviewed`). CGST/SGST/IGST are never taken
   from the client: the server recomputes them, with the intra- or inter-state split decided by
   `classify()` under the company (P4).
3. **Approve & post is two steps (P4):** `POST …/bridge` makes the draft(s), one per invoice; the
   user then posts each with `POST /vouchers/{id}/post`. Nothing is posted by the bridge.
4. A posted document shows under Processed. A failed or rejected one can be re-queued; any document
   not yet bridged can be discarded.

## Documents: bridge to drafts

`POST /api/v1/documents/{id}/bridge` (needs `vouchers:write` and `documents:read`) makes a **draft**
from each invoice in the saved reading. It recomputes each invoice first, so a stored journal is
never used, and posts nothing. Each invoice has its own savepoint: a failed one leaves no voucher,
party or ledger, and the rest are kept. The answer is `200` with one entry per invoice, in order:

```json
{"items": [{"invoice_index": 0, "status": "created", "voucher_id": "…", "voucher_status": "draft",
            "error_code": null, "message": null}]}
```

`status` is `created`, `existing` or `error`.

**Bridging again** never overwrites or regenerates a voucher:

| The invoice's voucher is | Result |
|---|---|
| A draft, edited by hand or not | `existing`, `voucher_status: draft`; the draft is left as it is |
| Posted (reversed ones included) | `existing`, `voucher_status: posted`; not updated from the reading, not returned to draft |
| Deleted (only a draft can be) | `created`: a new draft from the current reading. This is how to discard and redo |
| Cancelled | `error` `VOUCHER_CANCELLED`, with that voucher's id and status; nothing is made |

This holds whatever the invoice's direction is now, except after a delete, so flipping it cannot book
it twice. A cancelled voucher keeps its idempotency key; to book that invoice after all, enter a
manual voucher.

| `error_code` | Meaning |
|---|---|
| `NOT_BRIDGEABLE` | The invoice has an error-severity exception, or is neither a purchase nor a sale |
| `BAD_DATE`, `NO_FY`, `FY_CLOSED`, `FY_LOCKED`, `AMBIGUOUS` | No single open financial year takes the date |
| `MONTH_LOCKED` | The date's month is locked |
| `IMBALANCE` | The journal is off by ₹1 or more; the message gives the difference and each line |
| `UNRESOLVED_NAME` | A journal name has no ledger, or a party name clashes with another ledger |
| `INVALID_READING`, `INVALID_LINES`, `BRIDGE_ERROR` | The stored invoice or its lines are unusable, or the masters are not seeded |
| `INTERNAL_ERROR` | The invoice could not be saved; details are only in the server log |
| `VOUCHER_CANCELLED` | The invoice's voucher was cancelled. The only error that carries a `voucher_id` and `voucher_status` |

| Response | When |
|---|---|
| `404` | No such document in the active company |
| `409` | The status does not allow bridging (`uploaded`, `queued`, `processing`, `rejected_duplicate`), or the document is discarded |
| `413` | More than 500 invoices |
| `422` | GSTR-2A, not an invoice document, or `failed`; or no invoice is bridgeable (`detail` is then `{message, items}`, or a message with an empty `items` for an empty reading) |

A refused request writes nothing and leaves the status alone. Otherwise the document becomes
`bridged` only when **every** invoice in the reading has a voucher that is not cancelled, else
`partially_bridged`; a `NOT_BRIDGEABLE` invoice counts as not booked. A `partially_bridged` document
can have no voucher at all. Because the status never moves backwards, a `bridged` document stays
`bridged` if a voucher is later cancelled. The bridge locks the document row, as saving a
review does, so the two cannot interleave on one document.

## Invariants and what enforces them

| Invariant | Enforced by |
|---|---|
| Debits equal credits | Posting service, before any write |
| Each line is a debit or a credit, not both or neither | Database `CHECK` on both line tables |
| Posted rows never change | Database trigger on `ledger_entries` rejects `UPDATE` and `DELETE` |
| A voucher posts at most once | Conditional `draft → posted` update, plus `UNIQUE(voucher_id, line_no)` |
| Numbers are gapless | Counter row locked inside the posting transaction |
| One draft per source invoice and voucher type | `UNIQUE(company_id, source, source_document_id, source_item_key, voucher_type_id)` |
| A voucher is cancelled or reversed, once | Guarded `UPDATE` claim, plus a partial unique index on `vouchers.reverses_voucher_id` |
| A voucher's date is within its financial year | `vouchers.create_draft` / `edit_draft` |
| Money is exact | `NUMERIC` ↔ `Decimal`, one `ROUND_HALF_UP` helper; the API sends money as strings |
| Companies are isolated | Forced row-level security on the 11 engine tables and `documents`, keyed on organization **and** company |

**Foreign keys versus row-level security:** Postgres foreign-key checks run with row-level security
bypassed, so the database alone would let a draft be *stored* against another company's ledger,
financial-year or voucher-type id if the caller already knew that id. The service closes this at both
tiers: draft capture (`vouchers.create_draft` / `edit_draft`) and posting look every referenced master
up under row-level security and reject anything that is not the active company's — raising
`CrossCompanyReference` (surfaced as `404`) on capture and refusing the post otherwise. A cross-company
reference to one of those masters therefore never reaches a stored draft or the journal.

**Not yet checked:** `POST /api/v1/vouchers` with `source: "extraction"` does not check that
`source_document_id` is the company's own document. A caller who already knows another company's
document id can store a draft **in their own company** that names it. The other company's rows are
not read or changed, it does not see that draft, and its own bridge is unaffected. The bridge route
does check ownership.

## Code map

| Layer | Location (`server/app/`) |
|---|---|
| Domain (pure, no ORM) | `domain/{money,coa,numbering,periods,trial_balance,bridge}.py` |
| Services | `services/{extraction_job,masters_seed,extraction_bridge,document_storage,document_review,fy_resolver,vouchers,posting,corrections,periods,fy_close,trial_balance,audit}.py` |
| Ports | `ports/` |
| Adapters | `adapters/persistence/{models,repositories}.py`, `adapters/storage/{local_disk,r2}.py`, `adapters/task_queue/`, `adapters/extraction/` |
| Composition root | `deps.py` |
| HTTP API ([ADR-0019](decisions/0019-api-versioning.md)) | `api/{accounting,documents}.py` under `/api/v1` |

**Maker-checker:** `vouchers:write` drafts; `vouchers:post` posts, cancels and reverses;
`periods:manage` creates years, locks months, closes years and regenerates opening balances;
`fy:finalize` (admins and the CA role only) performs the irreversible final year lock;
`vouchers:read` and `reports:read` cover reads. Role mapping is in `services/authz.py`.

## Testing

The tests need a real Postgres, set in `TEST_DATABASE_URL`. The role **must be `NOSUPERUSER
NOBYPASSRLS` and own the schema**, or row-level security is silently skipped. The role also needs
`CREATEDB`, because the migration and concurrency tests create throwaway databases. The suite runs
migrations down and up, so never point it at a real database.

- `server/tests/test_engine_end_to_end.py` — stages 6–10 in one path, through the services
- `server/tests/test_api_end_to_end.py` — upload to reversal over HTTP, with exact ledger figures
- `server/tests/test_engine_rls_isolation.py` — two-company isolation for all 12 tenant tables, the
  engine services, the API routes and the blob layer; it also checks the test role. It fails when a
  new tenant table, or a new route taking a document or financial-year id, is not added to it

## Not in this module

Full masters, sales and purchase workflows, inventory and item lines, cost centres, bill-wise
allocation and ageing, GST returns, bank reconciliation, P&L and balance-sheet reports, a route that
serves originals, an `Idempotency-Key` header, manual reference numbers,
a 16-character invoice-number check, a per-company Round Off setting, and any frontend.
