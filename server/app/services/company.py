"""Company profile read + edit (plan 0010 BE4, contract K1 + K2, ADR-0028) and
the rules for a new company (plan 0020 AC1, ADR-0041).

ORM-free (P3): orchestrates the repository ports inside the request's RLS-scoped
transaction. ``books_status`` answers K1's ``books`` block; ``update_company``
applies K2's rules and writes one ``company.update`` audit row. Errors are typed
so the route maps them: ``CompanyInputError`` → 422, ``CompanyConflict`` → 409.
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Dict, Iterable, Optional

from app.domain import party_fields as pf
from app.ports import dto
from app.ports.audit_log_repo import AuditLogRepo
from app.ports.company_repo import CompanyRepo, DuplicateGSTIN

ENTITY_COMPANY = "company"
ACTION_COMPANY_UPDATE = "company.update"
ACTION_COMPANY_CREATE = "company.create"

TEXT_FIELDS = ("name", "gstin", "state_code", "pan", "registration_type",
               "address", "pincode")
# plan 0013 D1: the stock feature switch (boolean, not a profile string)
BOOL_FIELDS = ("stock_enabled",)
# plan 0018 C1 (C-C1): which GST return periods are offered; no data changes
CHOICE_FIELDS = {"gst_filing_frequency": ("monthly", "quarterly")}
EDITABLE_FIELDS = TEXT_FIELDS + BOOL_FIELDS + tuple(CHOICE_FIELDS)
REGISTRATION_TYPES = pf.REGISTRATION_TYPES
MAX_NAME_LEN = 200
# plan 0020 AC1: a new company also picks its first FY
CREATE_FIELDS = EDITABLE_FIELDS + ("fy_start",)
MAX_ADDRESS_LEN = 500


class CompanyInputError(ValueError):
    """Malformed company edit (→ 422)."""


class CompanyConflict(ValueError):
    """Duplicate GSTIN or name in the org, or a state change after posting
    (→ 409)."""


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


def _clean(body: Dict[str, Any]) -> Dict[str, Any]:
    """Validate the field set + types and normalise each value (K2 rules that
    need no other state)."""
    if not isinstance(body, dict):
        raise CompanyInputError("body must be a JSON object")
    unknown = sorted(set(body) - set(EDITABLE_FIELDS))
    if unknown:
        raise CompanyInputError(
            f"unknown field(s): {', '.join(unknown)}; editable fields are "
            f"{', '.join(EDITABLE_FIELDS)}")
    out: Dict[str, Any] = {}
    for key, value in body.items():
        if key in BOOL_FIELDS:
            if not isinstance(value, bool):
                raise CompanyInputError(f"{key} must be true or false")
            out[key] = value
            continue
        if key in CHOICE_FIELDS:
            allowed = CHOICE_FIELDS[key]
            if value not in allowed:
                raise CompanyInputError(
                    f"{key} must be one of {', '.join(allowed)}")
            out[key] = value
            continue
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise CompanyInputError(f"{key} must be a string")
        out[key] = value.strip()
    try:
        if "name" in out:
            out["name"] = pf.clean_name(out["name"], max_len=MAX_NAME_LEN)
        if "gstin" in out:
            out["gstin"] = pf.normalise_gstin(out["gstin"])
            if out["gstin"]:
                pf.check_gstin(out["gstin"])
        if "state_code" in out and out["state_code"]:
            pf.check_state_code(out["state_code"])
        if "pan" in out:
            out["pan"] = pf.clean_pan(out["pan"])
        if "registration_type" in out:
            pf.check_registration_type(out["registration_type"])
        if "pincode" in out:
            out["pincode"] = pf.clean_pincode(out["pincode"])
    except pf.FieldError as exc:
        raise CompanyInputError(str(exc)) from exc
    return out


# --- duplicate name (plan 0020, ADR-0041) -------------------------------------
def check_name_free(companies: CompanyRepo, org_id: uuid.UUID, name: str,
                    *, exclude_id: Optional[uuid.UUID] = None) -> None:
    """Company names are unique per org, trimmed + case-insensitive. An app
    check, not an index: orgs hold few companies and old data may repeat."""
    if any(c.id != exclude_id and pf.same_name(c.name, name)
           for c in companies.list_for_org(org_id)):
        raise CompanyConflict(
            f'A company named "{name}" already exists in this organization.')


# --- AC1 create ---------------------------------------------------------------
def clean_new_company(body: Dict[str, Any]) -> Dict[str, Any]:
    """Validate an AC1 create body and apply its defaults. ``fy_start`` comes
    back as the trimmed string (or None); the caller parses it."""
    unknown = sorted(set(body) - set(CREATE_FIELDS))
    if unknown:
        raise CompanyInputError(
            f"unknown field(s): {', '.join(unknown)}; accepted fields are "
            f"{', '.join(CREATE_FIELDS)}")
    fields = {k: v.strip() if isinstance(v, str) else v
              for k, v in body.items()}
    fy_start = fields.pop("fy_start", None)
    if fy_start is not None and not isinstance(fy_start, str):
        raise CompanyInputError("fy_start must be a string")
    # blank/absent registration type = "use the default", not an invalid value
    if fields.get("registration_type") in (None, ""):
        fields.pop("registration_type", None)
    out = _clean({"name": "", "gstin": "", "state_code": "", "pan": "",
                  "address": "", "pincode": "", "stock_enabled": True,
                  "gst_filing_frequency": "monthly", **fields})
    if len(out["address"]) > MAX_ADDRESS_LEN:
        raise CompanyInputError(
            f"address must be at most {MAX_ADDRESS_LEN} characters")

    gstin = out["gstin"]
    if gstin:
        derived = pf.gstin_state(gstin)
        if out["state_code"] not in ("", derived):
            raise CompanyInputError(str(pf.gstin_state_conflict(
                out["state_code"], gstin)))
        out["state_code"] = derived
        if out["pan"] and out["pan"] != gstin[2:12]:
            raise CompanyInputError(
                "PAN does not match the GSTIN (characters 3–12).")
        out["pan"] = gstin[2:12]
    elif not out["state_code"]:
        raise CompanyInputError(
            "Choose the company's state — there is no GSTIN to read it from.")

    rt = out.setdefault("registration_type",
                        "Regular" if gstin else "Unregistered")
    if gstin and rt == "Unregistered":
        raise CompanyInputError(
            "An Unregistered company has no GSTIN — clear it or pick "
            "Regular/Composition.")
    if not gstin and rt != "Unregistered":
        raise CompanyInputError(
            "A Regular or Composition registration needs a GSTIN.")
    out["fy_start"] = fy_start
    return out


def record_created(company: dto.Company, *, audit_repo: AuditLogRepo,
                   actor_user_id: Optional[uuid.UUID]) -> None:
    """The ``company.create`` audit row. The caller has set the NEW company's
    RLS context."""
    audit_repo.record(
        org_id=company.org_id, company_id=company.id,
        actor_user_id=actor_user_id, entity_type=ENTITY_COMPANY,
        entity_id=company.id, action=ACTION_COMPANY_CREATE,
        before=None, after=_snapshot(company))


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
        derived = pf.gstin_state(gstin)
        if "state_code" in changes and changes["state_code"] not in ("", derived):
            raise CompanyInputError(str(pf.gstin_state_conflict(
                changes["state_code"], gstin)))
        if "gstin" in changes or "state_code" in changes:
            changes["state_code"] = derived

    changes = {k: v for k, v in changes.items() if getattr(company, k) != v}
    if not changes:
        return company

    if "name" in changes:
        check_name_free(companies, company.org_id, changes["name"],
                        exclude_id=company.id)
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
