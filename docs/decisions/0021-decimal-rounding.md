# ADR-0021: Decimal precision & GST rounding (per-line, HALF_UP, Round-Off ledger)

- **Status:** Accepted
- **Phase:** phase-1
- **Date:** 2026-11-28
- **Supersedes:** —
- **Superseded by:** —

> Transcribed from the project decision log. **Decision, Reasons, Alternatives and the
> reversal conditions are copied verbatim.** *Context*, *Implementation notes* and *Related*
> were added at transcription and are not part of the decision.

## Context
Foundational for Module 6. It settles the exact `NUMERIC` scales and rounding rules, completing the
money rule in [ADR-0013](0013-postgres-system-of-record.md).

## Decision

### Column types (Postgres NUMERIC ↔ Python Decimal, never float)
- **Money / amounts** (debit, credit, taxable value, tax amounts, totals): **`NUMERIC(18,2)`** — INR
  to the paisa. (18 integer+fraction digits ⇒ up to ~10^16; ample for any Indian book.)
- **Quantity:** **`NUMERIC(18,3)`** (3 dp default; covers weight/volume trades).
- **Unit rate / price:** **`NUMERIC(18,4)`** (prices commonly carry 4 dp).
- **Percentages** (GST rate, discount %): **`NUMERIC(9,4)`** (e.g. `18.0000`).
- **Exchange rate** (future multi-currency): `NUMERIC(18,6)`.

### Rounding
1. **Mode = `ROUND_HALF_UP`, applied via Python `Decimal.quantize(Decimal("0.01"), ROUND_HALF_UP)`**
   for all money. This is Indian commercial convention and matches GST computation (not banker's
   HALF_EVEN). One mode everywhere — no per-call ambiguity.
2. **Tax is computed and rounded PER LINE to 2 dp, then summed** (per HSN/rate line: taxable value →
   CGST/SGST or IGST each rounded to 2 dp). This matches how e-invoice (IRN) and GSTR-1 line items are
   computed, so our numbers reconcile with the portal/IRP line by line. (NOT compute-at-invoice-level.)
3. **Invoice-level whole-rupee round-off is OPTIONAL and explicit.** When a company rounds the invoice
   grand total to the nearest rupee, the paise difference is posted to a dedicated **"Round Off"
   ledger** (an Indirect Expense/Income head) so the voucher stays balanced (Dr=Cr). The engine never
   silently absorbs rounding into a tax or party line. Default: round-off **on** for sales/purchase
   totals, configurable per company (forward-compat).
4. **CGST+SGST vs IGST** is decided by place-of-supply (company state vs party state) in `classify`
   (`_compute_taxes`) — already implemented; the ledger engine consumes the already-split tax lines.
   (Note: isolated extraction runs need the seed company's state code set, else the split is wrong.)
5. **Store what you compute** — persist the per-line rounded tax values; do not re-round on read.

## Reasons
- Per-line HALF_UP rounding is what the GST system itself does; computing at invoice level would drift
  from GSTR-1/2B and the IRP by a paisa or two per line — unacceptable for a reconciliation product.
- The explicit Round-Off ledger keeps the immutable journal perfectly balanced while still showing a
  clean whole-rupee invoice total, exactly as Tally does — auditors expect this line.
- Fixed NUMERIC scales + a single rounding mode remove a whole class of floating/ambiguous-rounding
  bugs that are poison in an accounting engine.

## Alternatives considered
- **ROUND_HALF_EVEN (banker's)** — rejected: not the Indian GST/commercial convention; would mismatch
  the portal. · **Round at invoice total only** — rejected: drifts from per-line GSTR/IRP figures. ·
  **Absorb round-off into the tax or a party line** — rejected: distorts tax ledgers / party balances;
  a dedicated Round Off head is the auditable norm.

## Consequences
**What would reverse this:**

- A trade needing >3 dp quantities or >4 dp rates → widen that column (scale change, isolated). · A
  future GST-law change to rounding → change the central rounding helper + Round-Off policy (one
  place). · Multi-currency → the exchange-rate column + a currency dimension (new ADR).

## Implementation notes (at transcription)
- The one rounding helper is `app/domain/money.py`. It refuses a `float` input.
- Extraction still computes in floats with Python `round()` (not HALF_UP). The extraction → draft
  bridge (`app/domain/bridge.py`) converts to `Decimal` and recomputes only the Round Off line, so that
  tax and party amounts are never adjusted. It refuses a gap of ₹1 or more.
- §3: per-company configuration of whole-rupee round-off is **not built**.

See the [accounting engine overview](../accounting-engine.md).

## Related
- [ADR-0020](0020-ledger-model.md) — the ledger model these types apply to
- [ADR-0025](0025-engine-semantics.md) — tax modelled as ledger lines (addendum)
- [ADR-0010](0010-classify-on-core-server.md) — `classify`, which splits CGST/SGST/IGST
