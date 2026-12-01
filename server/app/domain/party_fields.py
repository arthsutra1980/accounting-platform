"""Shared field rules for parties, ledgers and the company profile (plan 0011 BE3).

Pure (no ORM, no I/O, P3). One place for the rules that the company profile (K2),
the New entry ledger create (C3), the Masters party create/edit (M5/M6) and the
inbox bridge all apply, so a GSTIN is normalised and validated the same way
everywhere (ADR-0029: trim, remove whitespace, upper-case before validate /
compare / store).

Every rule raises :class:`FieldError` with the user-facing message; callers
re-raise it as their own typed 422 error (``CompanyInputError``,
``LedgerInputError``, …) without changing the text.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

from .config import STATE_CODES
from .validate import PAN_RE, validate_gstin

NAME_MAX_LEN = 120
REGISTRATION_TYPES = ("Regular", "Composition", "Unregistered")
_PIN_RE = re.compile(r"^[0-9]{6}$")
_WS_RE = re.compile(r"\s+")


class FieldError(ValueError):
    """A field value breaks a rule (→ 422 with this message)."""


# --- names -------------------------------------------------------------------
def clean_name(raw: Optional[str], *, max_len: int = NAME_MAX_LEN) -> str:
    """Trimmed name: 1..``max_len`` characters, no control characters or line
    breaks."""
    name = (raw or "").strip()
    if not name:
        raise FieldError("name must not be blank")
    if len(name) > max_len:
        raise FieldError(f"name must be at most {max_len} characters")
    if any(unicodedata.category(ch) == "Cc" for ch in name):
        raise FieldError(
            "name must not contain control characters or line breaks")
    return name


def same_name(a: Optional[str], b: Optional[str]) -> bool:
    """Names compare case- and surrounding-space-insensitively (the DB unique
    index is on ``lower(name)``)."""
    return (a or "").strip().casefold() == (b or "").strip().casefold()


# --- GSTIN / state -------------------------------------------------------------
def normalise_gstin(raw: Optional[str]) -> str:
    """The GSTIN as compared and stored: whitespace removed, upper-case ('' when
    blank). Does not validate."""
    return _WS_RE.sub("", raw or "").upper()


def check_gstin(gstin: str) -> str:
    """Validate a normalised, non-blank GSTIN; returns it."""
    ok, reason = validate_gstin(gstin)
    if not ok:
        raise FieldError(f"gstin: {reason}")
    return gstin


def gstin_state(gstin: str) -> str:
    """The state a (valid) GSTIN is registered in: its first two digits."""
    return gstin[:2]


def check_state_code(state_code: str) -> str:
    """A 2-digit GST state code from the state table; returns it."""
    sc = state_code
    if len(sc) != 2 or not sc.isdigit() or sc not in STATE_CODES:
        raise FieldError(
            f"state_code {sc!r} is not a valid 2-digit GST state code")
    return sc


def state_name(state_code: Optional[str]) -> Optional[str]:
    """The state's name, or None for an empty / unknown code."""
    return STATE_CODES.get(state_code or "") or None


def gstin_state_conflict(state_code: str, gstin: str) -> FieldError:
    """The error for an explicit ``state_code`` that disagrees with the GSTIN."""
    return FieldError(
        f"state_code {state_code!r} conflicts with the GSTIN, which is "
        f"registered in state {gstin_state(gstin)}")


# --- PAN / PIN / registration ----------------------------------------------------
def clean_pan(raw: Optional[str]) -> str:
    """Upper-cased PAN, '' when blank."""
    pan = (raw or "").strip().upper()
    if pan and not PAN_RE.match(pan):
        raise FieldError(f"pan {pan!r} is not a valid PAN (AAAAA0000A)")
    return pan


def clean_pincode(raw: Optional[str]) -> str:
    """6-digit PIN, '' when blank."""
    pin = (raw or "").strip()
    if pin and not _PIN_RE.match(pin):
        raise FieldError("pincode must be 6 digits")
    return pin


def check_registration_type(value: str) -> str:
    if value not in REGISTRATION_TYPES:
        raise FieldError(
            f"registration_type must be one of {', '.join(REGISTRATION_TYPES)}")
    return value


def party_registration(gstin: str, registration_type: Optional[str]) -> str:
    """A party's registration type, given its (normalised) GSTIN: defaults to
    ``Regular`` with a GSTIN, ``Unregistered`` without; ``Unregistered`` with a
    GSTIN, or ``Regular``/``Composition`` without one, is a contradiction."""
    rt = (registration_type or "").strip()
    if not rt:
        return "Regular" if gstin else "Unregistered"
    check_registration_type(rt)
    if gstin and rt == "Unregistered":
        raise FieldError(
            "registration_type 'Unregistered' cannot have a GSTIN; clear the "
            "GSTIN or choose Regular or Composition")
    if not gstin and rt != "Unregistered":
        raise FieldError(
            f"registration_type {rt!r} needs a GSTIN")
    return rt
