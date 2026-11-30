# ADR-0025: Module 6 engine semantics: numbering, idempotency, reversal, period lock, bill-wise, cost-centre

- **Status:** Accepted
- **Phase:** phase-1
- **Date:** 2026-11-28
- **Supersedes:** —
- **Superseded by:** —

> Transcribed from the project decision log. **Decision, Reasons, Alternatives and the
> reversal conditions are copied verbatim.** *Context*, *Implementation notes* and *Related*
> were added at transcription and are not part of the decision.

## Context
These are Module 6 decisions 3–8, plus an addendum on parties and tax lines. Decisions 1 and 2 are
[ADR-0020](0020-ledger-model.md) and [ADR-0021](0021-decimal-rounding.md). Together they complete the
engine's decision set.

## Decision

### Decision #3 — Voucher numbering: gapless per (company × voucher_type × FY), assigned at POST
- **Number assigned at POST time, never at draft creation** — abandoned drafts must not burn numbers
  (no gaps). Drafts are identified only by their UUID until posted.
- **Series = (company_id, voucher_type_id, fy_id)**, format = configurable prefix + zero-padded counter,
  **reset per FY** (GST tax invoices must be a consecutive serial, unique within a FY, ≤16 chars).
- **Gaplessness via a dedicated counter table** `voucher_number_sequences(company_id, voucher_type_id,
  fy_id, last_number, prefix, width)`: at post, `SELECT ... FOR UPDATE` the series row, increment,
  assign, **inside the same transaction that writes `ledger_entries`** — so a failed/rolled-back post
  releases the number (no gap). Contention is per-series only (acceptable; legal gaplessness > write
  concurrency for invoices).
- **Postgres sequences are NOT used** for numbered vouchers (they gap on rollback). Manual
  user-entered invoice numbers are allowed but validated unique within the series.
- Why: Indian GST law mandates consecutive, gapless, FY-unique invoice numbering; assigning at post +
  row-locked counter is the standard way to guarantee it under concurrency.
- Reverses if: a non-numbered internal voucher type needs high-throughput concurrent posting → use a
  Postgres sequence for THAT type only (gaps legally irrelevant there).

### Decision #4 — Posting idempotency: the voucher is the unit; a conditional status transition
- **A voucher posts at most once.** Posting is a guarded one-way transition:
  `UPDATE vouchers SET status='posted', ... WHERE id=? AND status='draft'` — if 0 rows affected, it is
  already posted (or not postable) → return the existing result, write nothing. Plus a **unique index
  guaranteeing one posted journal per voucher** (`ledger_entries` carry `voucher_id`; a partial unique
  guard prevents a second posting set). **The voucher_id IS the posting idempotency key.**
- **Draft-creation idempotency (for the automated extraction→draft path):** a **unique
  `(company_id, source, source_document_id, voucher_type_id)`** on `vouchers` so replaying the pipeline
  for one source document does not spawn duplicate drafts.
- **API-level retry safety (thin add):** accept an optional caller `Idempotency-Key` on the post
  endpoint, recorded key→result (TTL'd), for network-retry dedupe. Lead with the voucher-transition
  guarantee; the request key is an API-layer convenience, not the core mechanism.
- Why: making the voucher the idempotency unit needs no extra token plumbing for the common case and is
  airtight under DB constraints; the source-doc unique key stops pipeline replays duplicating drafts.
- Reverses if: a use case posts the same logical voucher under different ids → add a business-key
  idempotency token (the API key path already exists).

### Decision #5 — Reversal vs cancellation: both contra-only, distinguished by date policy + status
- **No silent edits — both correct a posted voucher only by posting CONTRA `ledger_entries`, never by
  editing posted rows.** One posting mechanism, two policies:
  - **Cancellation (void):** the voucher should never have existed (duplicate / entered in error).
    Posts an exact contra **same-dated** as the original (net ledger effect = 0), sets the original
    `status='cancelled'`, links `cancelled_by_voucher_id`. The **number is retained & flagged**
    (reported as cancelled for GST, never reused). Allowed only while the period is open (or via
    authorised unlock).
  - **Reversal:** a legitimate later unwinding (accrual/provision reversal, cross-period correction).
    Creates a **new reversal voucher** (its own number) with contra lines dated the **reversal date**,
    linking `reverses_voucher_id`. The **original stays `posted`** (it was a valid posting) and gains a
    `reversal_voucher_id`/`reversed_at` pointer.
  - Semantic line: **cancelled = void, netted same-period; reversed = genuinely unwound by a later
    dated entry.** Status machine: `draft → posted → {cancelled}`; reversal adds a linked voucher, not
    a void status on the original.
- Why: matches accounting/Tally convention and the "no silent edits + full audit trail" invariants;
  keeping the original `posted` on reversal preserves the truth that it was a real transaction.
- Reverses if: auditors want the original flipped to `reversed` on reversal → add that status (links
  already exist); purely cosmetic.

### Decision #6 — Period lock = monthly; FY close carries BS balances via a system opening voucher
- **Granularity = month** (aligns with GST monthly filing). `financial_periods(company_id, fy_id,
  month, status open|locked)`; a posting's **date** maps to its period; **posting/editing in a locked
  period is refused** unless an authorised role (CA/Admin) unlocks it (logged to the audit trail).
- **FY close:** locks all 12 periods, then:
  - **Balance-sheet ledgers** (asset/liability/equity) — closing balance **carries forward** as the new
    FY's **opening balance**, written as a special **`opening_balance` voucher** dated the new FY-start
    (so opening balances live in the same immutable journal — everything is a `ledger_entry`).
  - **P&L ledgers** (income/expense) — **do NOT carry**; net profit/loss is transferred to **retained
    earnings/capital** and they reset to zero for the new FY.
- **Opening balances are derived + regenerable** while the prior FY is unlocked (a later authorised
  prior-FY adjustment re-derives the opening voucher); once the prior FY is **finally locked**, opening
  is fixed. (Provisional-vs-final "soft close" sophistication deferred — v1 = lock + generate + allow
  authorised unlock/regenerate.)
- Why: month is the natural GST lock unit; modelling opening balances as a journal voucher keeps one
  source of truth and makes carry-forward auditable; deriving them keeps prior-period corrections honest.
- Reverses if: users need arbitrary-date "locked through X" cutoffs → add a cutoff date alongside the
  monthly flags; if soft/provisional close is needed → add a provisional-close state.

### Decision #7 — Bill-wise outstanding: capture the metadata NOW, defer allocation/ageing
- **Record bill-wise refs from day one** (cheap, unreconstructable later): voucher lines against a
  **party ledger** carry an optional **`bill_ref`** (bill number/date) + **`bill_type`**
  (`new | against | advance | on_account`); these flow onto `ledger_entries`.
- **Defer the mechanism:** the **payment-allocation engine** (matching receipts/payments to specific
  bills) and **ageing/outstanding reports** are built in the AR/AP + reporting phase, NOT Module 6.
- Why: P6 — the metadata is lost if not captured at entry, but the allocation/ageing logic is
  substantial and belongs with receivables/payables; recording the seam now avoids a later backfill.
- Reverses if: outstanding reports are needed sooner → build the allocation engine earlier (data is
  already captured).

### Addendum (2026-11-28) — Parties as a separate identity table; tax as ledger lines
- **Parties = their own table, NOT inline on ledgers** (user decision). `parties`(company_id, name,
  party_type, gstin, state_code, pan, address, pincode, registration_type) holds party **identity**; a
  party links to its **AR/AP control ledger** via `ledgers.party_id` (nullable FK). Party identity and
  the accounting ledger are separate concepts — the balance lives on the ledger, the identity on the
  party. (Supersedes the masters-lite "party fields inline on ledgers" sketch.) Anchors bill-wise
  outstanding + GST party details later.
- **Tax is modelled as its OWN double-entry lines, not columns on a goods line** — confirmed by reading
  the existing `classify()._build_journal` (see design.md "Extraction → draft-voucher bridge"). So
  `voucher_lines` stays pure double-entry (ledger_id + Dr/Cr); **dropped the speculative `hsn`/
  `tax_rate` columns.** Per-line HSN/qty item detail (item-mode/stock) goes to a deferred
  `voucher_item_lines` table in the inventory phase; for Module 6 (money-only/accounting mode, stock
  deferred) the journal lines ARE the voucher lines.
- Why: matches the proven extraction output and Tally-native double entry; keeps the immutable journal
  a clean ledger×Dr/Cr fact table; avoids speculative columns (P5/P6).

### Decision #8 — Cost-centre accounting: nullable seam column NOW, feature deferred
- **Add a nullable `cost_centre_id` to `voucher_lines` AND `ledger_entries` now** (the analytical
  dimension seam), but **do NOT build** the cost-centre master, allocation, or segmented reports yet.
- Why: a nullable column is near-zero cost today, whereas adding a dimension to the **immutable,
  append-only `ledger_entries`** later means a migration + consideration on the largest table. The one
  deliberate exception to strict YAGNI, justified by the journal's append-only nature. (Flagged as a
  judgment call — if we'd rather hold the line on YAGNI, the column can wait and take the later
  migration.)
- Reverses if: cost centres are never adopted → the nullable column is harmless dead weight (drop in a
  later migration); if adopted → add the master + allocation + reports on top of the existing column.

## Reasons
Recorded with each decision above (the *Why* bullets).

## Alternatives considered
Not recorded as a separate list; where one was weighed it is noted inline.

## Consequences
Each decision above states what would reverse it (the *Reverses if* bullets).

## Implementation notes (at transcription)
- **#3** Implemented (`voucher_number_sequences`, locked at post). Manual user-entered invoice numbers
  are **not built**, and the 16-character GST limit is not enforced by the engine.
- **#4** The conditional status transition and the source-document unique key are implemented; since
  plan 0005 the key also holds `source_item_key`, the invoice's position in its document.
  `UNIQUE(voucher_id, line_no)` on `ledger_entries` is the "one posted journal per voucher" guard. The
  optional `Idempotency-Key` request header is **deferred** to a later plan (proposed 0006): posting
  and bridging are already safe to retry in the database.
- **#5** Implemented. A reversal is dated within the original's financial year. A `reason` is required
  for both cancellation and reversal. The `reversed` status is never set. Since plan 0005 (D3.0)
  **reversal is atomic**: it claims the original with a guarded `UPDATE` before posting, backed by a
  partial unique index on `vouchers.reverses_voucher_id`. Cancel claims in the same order, and a
  reversed voucher cannot be cancelled. A reversal voucher can itself be cancelled; the original then
  keeps its reversal link and can be neither reversed nor cancelled.
- **#6** Posting into a locked month is refused, including the contra posts of cancel and reverse.
  Creating or editing a **draft** by hand in a locked month is not refused; it fails when posted. The
  extraction bridge does refuse one (`MONTH_LOCKED`). Since plan 0005 (D2), FY lock and
  opening-balance regeneration have API routes; the lock needs the `fy:finalize` permission (admins
  and the CA role). Regeneration is an explicit call, not automatic, and does nothing when the
  balances are unchanged. Close and regeneration accept only the immediately following year.
  Retained Earnings is a seeded system ledger.
- **#7, #8** The columns exist on `voucher_lines` and `ledger_entries`. Allocation, ageing and the
  cost-centre master are deferred; `cost_centre_id` has no foreign key.

See the [accounting engine overview](../accounting-engine.md).

## Related
- [ADR-0020](0020-ledger-model.md) — the two-tier immutable ledger
- [ADR-0021](0021-decimal-rounding.md) — money types, rounding, Round Off ledger
- [ADR-0019](0019-api-versioning.md) — the `/api/v1` surface the engine is exposed on
- [ADR-0016](0016-tenancy-rbac.md) — roles behind maker-checker permissions
