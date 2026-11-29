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
| Numbering, idempotency, corrections, periods, FY close | [ADR-0025](decisions/0025-engine-semantics.md) |
| Tenancy and roles | [ADR-0013](decisions/0013-postgres-system-of-record.md), [ADR-0016](decisions/0016-tenancy-rbac.md) |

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
| **Regenerate opening / lock FY** | Opening balances can be re-derived while the prior FY is `closed`, and are fixed once it is `locked`. Services only; no API route yet. |

Cancel and reverse require a reason. Posting, cancel, reverse, period lock and unlock, FY close, FY
lock and opening regeneration each write one `audit_logs` row.

## Documents: upload and review

`POST /api/v1/extract` (PDF, PNG, JPEG) and `/api/v1/import/gstr2a` (XLSX) check each file by its
bytes, keep the original behind the `BlobStorage` port and record its SHA-256, size and sniffed type.
If the original cannot be stored, nothing is saved. Both return one entry per file:

```json
{"documents": [{"id": "…", "filename": "…", "status": "extracted", "invoices": [], "duplicate": false}]}
```

This replaced a flat invoice array, which is a **breaking change** for clients.
Snapshot: [openapi-documents.json](api/openapi-documents.json).

**Duplicate uploads.** When a company sends `/extract` a file it already holds (same SHA-256,
whatever the name), nothing is read or saved. That file's entry is the existing document, with its
current status and reading and `duplicate: true`. This also applies to a repeat within one request.
A `failed` document does not count, so the file can be retried. Companies are matched separately, so
one never learns what another has uploaded. A per-file lock held until commit stops two simultaneous
uploads both saving it; the database index is not unique. GSTR-2A imports are not deduplicated.
Only identical bytes match: a re-scan of the same paper invoice is a different file.

`PUT /api/v1/documents/{id}/extraction` saves the reviewed reading. Send one entry per stored
invoice, in order. Only printed fields are taken; tax, journal and warnings are recomputed. An
invoice's position is its identity (`vouchers.source_item_key`), so invoices cannot be added or
removed. Saving does not change existing vouchers.

Status: `uploaded → extracted → reviewed → partially_bridged → bridged`, or `failed`. It never moves
backwards. `GET /api/v1/documents/{id}` lists the vouchers made from a document. The bridge sets the
two bridged statuses.

`services/fy_resolver.py` picks the financial year for a date: exactly one open year, otherwise
`NO_FY`, `FY_CLOSED`, `FY_LOCKED`, `AMBIGUOUS` or `BAD_DATE`.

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
| `409` | The status does not allow bridging (`uploaded`) |
| `413` | More than 500 invoices |
| `422` | GSTR-2A, not an invoice document, or `failed`; or no invoice is bridgeable (`detail` is then `{message, items}`, or a message with an empty `items` for an empty reading) |

A refused request writes nothing and leaves the status alone. Otherwise the document becomes
`bridged` only when **every** invoice in the reading has a voucher that is not cancelled, else
`partially_bridged`; a `NOT_BRIDGEABLE` invoice counts as not booked. A `partially_bridged` document
can have no voucher at all. Because the status never moves backwards, a `bridged` document stays
`bridged` if a voucher is later cancelled. The bridge locks the document row, as saving a
review does, so the two cannot interleave on one document.

The local-disk storage adapter is for development or a single node. Originals are lost if
`STORAGE_DIR` is not on a durable volume, and it is not shared between instances.

## Invariants and what enforces them

| Invariant | Enforced by |
|---|---|
| Debits equal credits | Posting service, before any write |
| Each line is a debit or a credit, not both or neither | Database `CHECK` on both line tables |
| Posted rows never change | Database trigger on `ledger_entries` rejects `UPDATE` and `DELETE` |
| A voucher posts at most once | Conditional `draft → posted` update, plus `UNIQUE(voucher_id, line_no)` |
| Numbers are gapless | Counter row locked inside the posting transaction |
| One draft per source invoice and voucher type | `UNIQUE(company_id, source, source_document_id, source_item_key, voucher_type_id)` |
| A voucher's date is within its financial year | `vouchers.create_draft` / `edit_draft` |
| Money is exact | `NUMERIC` ↔ `Decimal`, one `ROUND_HALF_UP` helper; the API sends money as strings |
| Companies are isolated | Forced row-level security on all 11 engine tables, keyed on organization **and** company |

**Foreign keys versus row-level security:** Postgres foreign-key checks run with row-level security
bypassed, so the database alone would let a draft be *stored* against another company's ledger,
financial-year or voucher-type id if the caller already knew that id. The service closes this at both
tiers: draft capture (`vouchers.create_draft` / `edit_draft`) and posting look every referenced master
up under row-level security and reject anything that is not the active company's — raising
`CrossCompanyReference` (surfaced as `404`) on capture and refusing the post otherwise. A cross-company
reference therefore never reaches a stored draft or the journal.

## Code map

| Layer | Location (`server/app/`) |
|---|---|
| Domain (pure, no ORM) | `domain/{money,coa,numbering,periods,trial_balance,bridge}.py` |
| Services | `services/{masters_seed,extraction_bridge,vouchers,posting,corrections,periods,fy_close,trial_balance,audit}.py` |
| Ports | `ports/` |
| Persistence adapter | `adapters/persistence/{models,repositories}.py` |
| Composition root | `deps.py` |
| HTTP API ([ADR-0019](decisions/0019-api-versioning.md)) | `api/accounting.py` under `/api/v1` |

**Maker-checker:** `vouchers:write` drafts; `vouchers:post` posts, cancels and reverses;
`periods:manage` creates years, locks months, closes years and regenerates opening balances;
`fy:finalize` (admins and the CA role only) performs the irreversible final year lock;
`vouchers:read` and `reports:read` cover reads. Role mapping is in `services/authz.py`.

## Testing

The tests need a real Postgres, set in `TEST_DATABASE_URL`. The role **must be `NOSUPERUSER
NOBYPASSRLS` and own the schema**, or row-level security is silently skipped. The role also needs
`CREATEDB`, because the migration and concurrency tests create throwaway databases. The suite runs
migrations down and up, so never point it at a real database.

- `server/tests/test_engine_end_to_end.py` — stages 6–10 in one path
- `server/tests/test_engine_rls_isolation.py` — two-company isolation for all 11 tables, the engine
  services and the API routes; it also checks the test role

## Not in this module

Full masters, sales and purchase workflows, inventory and item lines, cost centres, bill-wise
allocation and ageing, GST returns, bank reconciliation, P&L and balance-sheet reports, a cloud object-storage adapter,
and any frontend.
