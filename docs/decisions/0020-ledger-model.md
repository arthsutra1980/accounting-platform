# ADR-0020: Ledger model: two-tier vouchers → immutable `ledger_entries`

- **Status:** Accepted
- **Phase:** phase-1
- **Date:** 2026-11-28
- **Supersedes:** —
- **Superseded by:** —

> Transcribed from the project decision log. **Decision, Reasons, Alternatives and the
> reversal conditions are copied verbatim.** *Context*, *Implementation notes* and *Related*
> were added at transcription and are not part of the decision.

## Context
The accounting engine (SRS Module 6) needs a book of record that can be audited. This decision is
foundational for it and pairs with [ADR-0021](0021-decimal-rounding.md). It builds on the Postgres
system-of-record in [ADR-0013](0013-postgres-system-of-record.md).

## Decision
1. **Two-tier model, not one.** A voucher is captured/edited as mutable draft lines, then **posting**
   writes an **immutable** journal. Two tables:
   - **`voucher_lines`** = the maker's editable draft input (voucher_id, ledger_id, debit, credit,
     line narration, optional party/stock/cost-centre refs, HSN, tax metadata). Mutable **only while
     the voucher is `draft`**. This is stages 6–7 of the lifecycle (draft voucher → review).
   - **`ledger_entries`** = the **append-only, immutable** posted journal — the book of record from
     which ALL balances, trial balance and reports derive. Written **once**, atomically, at post time
     (stage 8→9). Never UPDATEd, never DELETEd.
2. **Grain of `ledger_entries` = one row per (voucher, ledger, side).** Mirrors the posted voucher's
   lines plus posting metadata (posted_at, posted_by, period_id, entry_date, fy_id, org_id,
   company_id, posting idempotency key). No running balance stored on the row — balances are derived
   by aggregation (indexed), so there is no denormalised figure to drift.
3. **Debit/credit as two explicit NUMERIC columns, not one signed amount.** Each line has
   `debit NUMERIC(18,2)` and `credit NUMERIC(18,2)`; **exactly one is non-zero** (CHECK:
   `(debit = 0) <> (credit = 0)`). Chosen over a signed amount because it matches accounting/Tally
   convention, maps 1:1 to the trial balance, and makes the balance invariant a plain
   `SUM(debit) = SUM(credit)` check per voucher — enforced at post, refused otherwise.
4. **Posting is the only writer of `ledger_entries`**, inside one DB transaction, guarded by a unique
   idempotency key (ADR-0021 companion / Module-6 decision #4) so a retried Post posts once.
5. **Corrections never touch posted rows** — a posted voucher is reversed or cancelled by writing NEW
   contra `ledger_entries` (reversal) or a status flip + contra (cancellation); the original rows
   stand forever. Satisfies the "no silent edits" + "full audit trail" invariants structurally.
6. **`vouchers`** header carries: org_id, company_id, fy_id, voucher_type_id, number (gapless per
   type×FY — Module-6 decision #3), date, status (`draft|posted|cancelled|reversed`), narration,
   source (`manual|extraction`), source document_id (nullable), created_by, posted_by, timestamps.

## Reasons
- The whole value proposition is an **auditable, immutable general ledger** — so the immutable fact
  table IS the product, not over-engineering (passes P5/P6: this is a real seam, not speculative).
- Separating mutable draft (voucher_lines) from the immutable journal (ledger_entries) makes four
  invariants fall out of the schema rather than runtime discipline: draft≠posted (ledger_entries empty
  until post), no silent edits (immutable rows), idempotent posting (unique key), balanced Dr=Cr
  (CHECK + post-time sum). Explicit debit/credit columns keep it legible to accountants and auditors.
- One-signed-amount would be more compact but inverts accountant intuition and complicates trial
  balance (needs sign→side mapping everywhere); the storage saving is immaterial at NUMERIC(18,2).

## Alternatives considered
- **Single-table (voucher_lines ARE the ledger, flip a `posted` flag)** — rejected: mixes mutable
  draft and immutable record in one row; "immutable after post" becomes app-enforced discipline
  instead of a structural guarantee; harder to reason about audit. Simpler table count, worse safety.
- **Signed single `amount` column** — rejected (see §3).
- **Event-sourced ledger (append posting events, project balances)** — rejected as over-engineering
  for now (P6); the two-tier immutable journal already gives append-only auditability without an
  event-store's operational weight. Revisit only if we need full temporal replay.

## Consequences
**What would reverse this:**

- Trial-balance/report aggregation over `ledger_entries` proving too slow at scale → add a
  periodically-materialised balance table (a cache, the journal stays source of truth) — not a model
  change. · A need for full event replay/bitemporal history → consider event sourcing (new ADR).

## Implementation notes (at transcription)
- Realised as `voucher_lines` → `ledger_entries`; posting is in `app/services/posting.py`. A database
  trigger rejects `UPDATE` and `DELETE` on `ledger_entries`.
- §1: the line list there predates the [ADR-0025 addendum](0025-engine-semantics.md). HSN and tax
  metadata columns were dropped; tax is posted as its own ledger lines.
- §2: the journal has one row per posted draft **line** (`UNIQUE(voucher_id, line_no)`), so two lines on
  the same ledger and side stay two rows. There is no idempotency-key column: the voucher is the
  idempotency unit ([ADR-0025 #4](0025-engine-semantics.md)).
- §5–§6: corrections leave a reversed original `posted`; a cancelled one becomes `cancelled`. The
  `reversed` status is never set ([ADR-0025 #5](0025-engine-semantics.md)).

See the [accounting engine overview](../accounting-engine.md).

## Related
- [ADR-0021](0021-decimal-rounding.md) — column scales and rounding for these tables
- [ADR-0025](0025-engine-semantics.md) — numbering, idempotency, corrections, period lock
- [ADR-0016](0016-tenancy-rbac.md) — tenancy keys that row-level security uses
