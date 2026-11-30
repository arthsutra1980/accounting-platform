"""Port: gapless voucher numbering (Phase C2.2, ADR-0025 #3).

The series is ``(company_id, voucher_type_id, fy_id)``; the live counter lives in
``voucher_number_sequences``. ``next_number`` is called **inside the posting
transaction** (C2.3): it ``SELECT … FOR UPDATE``'s the series row (find-or-create
on first use), increments ``last_number``, and returns the formatted number. The
row lock serialises concurrent posts of the same series so numbers are
consecutive and gapless; because the increment lives in the posting transaction,
a rolled-back post releases the number (no gap). Postgres sequences are
deliberately NOT used — they gap on rollback.
"""
from __future__ import annotations

import uuid
from typing import Protocol


class NumberingRepo(Protocol):
    def next_number(self, *, org_id: uuid.UUID, company_id: uuid.UUID,
                    voucher_type_id: uuid.UUID, fy_id: uuid.UUID,
                    prefix: str, width: int) -> str:
        """Allocate the next gapless number for the series, locking the counter
        row (``SELECT … FOR UPDATE``). Creates the series row from ``prefix`` /
        ``width`` on first use. Must run inside the caller's posting transaction
        so a rollback releases the number."""
        ...
