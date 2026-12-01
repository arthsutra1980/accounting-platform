"""Company profile read + edit (plan 0010 BE4, contract K1 + K2, ADR-0028).

ORM-free (P3): orchestrates the repository ports inside the request's RLS-scoped
transaction. ``books_status`` answers K1's ``books`` block; ``update_company``
applies K2's rules and writes one ``company.update`` audit row. Errors are typed
so the route maps them: ``CompanyInputError`` → 422, ``CompanyConflict`` → 409.
"""
from __future__ import annotations

import re
import uuid
from datetime import date
from typing import Any, Dict, Iterable, Optional

from app.domain.config import STATE_CODES
from app.domain.validate import PAN_RE, validate_gstin
from app.ports import dto
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.company_repo import CompanyRepo, DuplicateGSTIN

ENTITY_COMPANY = "company"
ACTION_COMPANY_UPDATE = "company.update"

EDITABLE_FIELDS = ("name", "gstin", "state_code", "pan", "registration_type",
                   "address", "pincode")
REGISTRATION_TYPES = ("Regular", "Composition", "Unregistered")
MAX_NAME_LEN = 200
_PIN_RE = re.compile(r"^[0-9]{6}$")


class CompanyInputError(ValueError):
    """Malformed company edit (→ 422)."""


class CompanyConflict(ValueError):
    """Duplicate GSTIN in the org, or a state change after posting (→ 409)."""


# --- K1 books status ---------------------------------------------------------
def books_status(fys: Iterable[dto.FinancialYear], today: date) -> dict:
    """K1 ``books``: ready = ≥1 FY; current = the open FY containing today,
    else the latest open FY, else None; earliest = smallest start_date."""
    rows = sorted(fys, key=lambda f: f.start_date)
    open_rows = [f for f in rows if f.status == "open"]
    current = next((f for f in open_rows
                    if f.start_date <= today <= f.end_date), None)
    if current is None and open_rows:
        current = open_rows[-1]
    return {"ready": bool(rows),
            "current_fy_id": str(current.id) if current else None,
            "earliest_fy_id": str(rows[0].id) if rows else None}


# --- K2 edit -----------------------------------------------------------------
def _snapshot(c: dto.Company) -> dict:
    return {k: getattr(c, k) for k in EDITABLE_FIELDS}


def _clean(body: Dict[str, Any]) -> Dict[str, str]:
    """Validate the field set + types and normalise each value (K2 rules that
    need no other state)."""
    if not isinstance(body, dict):
        raise CompanyInputError("body must be a JSON object")
    unknown = sorted(set(body) - set(EDITABLE_FIELDS))
    if unknown:
        raise CompanyInputError(
            f"unknown field(s): {', '.join(unknown)}; editable fields are "
            f"{', '.join(EDITABLE_FIELDS)}")
    out: Dict[str, str] = {}
    for key, value in body.items():
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise CompanyInputError(f"{key} must be a string")
        out[key] = value.strip()
    if "name" in out:
        if not out["name"]:
            raise CompanyInputError("name must not be blank")
        if len(out["name"]) > MAX_NAME_LEN:
            raise CompanyInputError(
                f"name must be at most {MAX_NAME_LEN} characters")
    if "gstin" in out:
        g = out["gstin"].upper().replace(" ", "")
        if g:
            ok, reason = validate_gstin(g)
            if not ok:
                raise CompanyInputError(f"gstin: {reason}")
        out["gstin"] = g
    if "state_code" in out and out["state_code"]:
        sc = out["state_code"]
        if len(sc) != 2 or not sc.isdigit() or sc not in STATE_CODES:
            raise CompanyInputError(
                f"state_code {sc!r} is not a valid 2-digit GST state code")
    if "pan" in out:
        out["pan"] = out["pan"].upper()
        if out["pan"] and not PAN_RE.match(out["pan"]):
            raise CompanyInputError(
                f"pan {out['pan']!r} is not a valid PAN (AAAAA0000A)")
    if ("registration_type" in out
            and out["registration_type"] not in REGISTRATION_TYPES):
        raise CompanyInputError(
            f"registration_type must be one of {', '.join(REGISTRATION_TYPES)}")
    if "pincode" in out and out["pincode"] and not _PIN_RE.match(out["pincode"]):
        raise CompanyInputError("pincode must be 6 digits")
    return out


def update_company(company: dto.Company, body: Dict[str, Any], *,
                   companies: CompanyRepo, has_posted_vouchers: bool,
                   audit_repo: AuditLogRepo,
                   actor_user_id: Optional[uuid.UUID]) -> dto.Company:
    """Apply a K2 patch to ``company`` and audit it. Unchanged → no write."""
    changes = _clean(body)

    # A GSTIN states the registration's state: derive state_code from it; an
    # explicit state_code that disagrees is a contradiction (422).
    gstin = changes.get("gstin", company.gstin or "")
    if gstin:
        derived = gstin[:2]
        if "state_code" in changes and changes["state_code"] not in ("", derived):
            raise CompanyInputError(
                f"state_code {changes['state_code']!r} conflicts with the "
                f"GSTIN, which is registered in state {derived}")
        if "gstin" in changes or "state_code" in changes:
            changes["state_code"] = derived

    changes = {k: v for k, v in changes.items() if getattr(company, k) != v}
    if not changes:
        return company

    if "gstin" in changes and changes["gstin"]:
        other = companies.find_by_gstin(company.org_id, changes["gstin"])
        if other is not None and other.id != company.id:
            raise CompanyConflict(
                f"Another company in this organization already has GSTIN "
                f"{changes['gstin']}.")
    if "state_code" in changes and has_posted_vouchers:
        raise CompanyConflict(
            "The state cannot change once vouchers are posted — place of supply "
            "on posted entries depends on it.")

    try:
        updated = companies.update(company.id, changes)
    except DuplicateGSTIN as exc:
        raise CompanyConflict(str(exc)) from exc
    audit_repo.record(
        org_id=company.org_id, company_id=company.id,
        actor_user_id=actor_user_id, entity_type=ENTITY_COMPANY,
        entity_id=company.id, action=ACTION_COMPANY_UPDATE,
        before=_snapshot(company), after=_snapshot(updated))
    return updated
