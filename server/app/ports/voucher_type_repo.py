"""Port: voucher types (Sales/Purchase/Payment/… — Phase C0).

Tenant-data under RLS. Each type carries its numbering config (prefix + width);
the live per-FY counter lives in ``voucher_number_sequences`` (driven at POST,
C2). Type codes + names are unique within a company. ``find_by_code`` makes the
voucher-type seed idempotent.
"""
from __future__ import annotations

import uuid
from typing import List, Optional, Protocol

from .dto import VoucherType


class VoucherTypeRepo(Protocol):
    def get(self, voucher_type_id: uuid.UUID) -> Optional[VoucherType]: ...

    def find_by_code(self, company_id: uuid.UUID,
                     code: str) -> Optional[VoucherType]: ...

    def list_for_company(self, company_id: uuid.UUID) -> List[VoucherType]: ...

    def create(self, *, org_id: uuid.UUID, company_id: uuid.UUID, name: str,
               code: str, nature: str, number_prefix: str = "",
               number_width: int = 4, is_system: bool = False) -> VoucherType: ...
