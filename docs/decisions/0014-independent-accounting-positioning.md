# ADR-0014: Independent accounting system — integrations are targets, not dependencies

- **Status:** Accepted
- **Phase:** phase-1
- **Date:** 2026-11-24
- **Supersedes:** —
- **Superseded by:** —

## Context
The Phase-0 framing ("invoices → TallyPrime-ready output") treated Tally as the destination. SRS §14
names independence "the foundation of the product architecture and long-term commercial strategy."

## Decision
Adopt the canonical positioning:

> **LedgerFlow (product: "Ledgerline v2") is an independent, AI-powered accounting & GST compliance
> platform for Indian businesses and CA firms. Its own double-entry general ledger is the single
> source of truth. Tally, Zoho Books, BUSY and Marg are import / export / sync integration targets —
> never dependencies.**

"The reader reads, the code decides" (P4) is unchanged — invoice OCR is the document front-door, not
the product. This decision is promoted to a durable principle, **P11** (see `../principles.md`).

## Reasons
- SRS §14 requires it; treating Tally as the destination re-couples the product to the dependency the
  SRS exists to remove.
- As a principle it guards future design: integrations go behind ports (P3), never into the core.

## Alternatives considered
- Keep "Tally-first/export" positioning — rejected: contradicts SRS §14 and the commercial strategy.
- Leave it implicit in planning notes — rejected: the stale framing lives in repo docs contributors read.

## Consequences
- Doc edits: README summary + `architecture.md` §1 one-line purpose reframed; **P11** added to
  `principles.md`. A strategic pivot to sell as a Tally add-on would be a new ADR.
