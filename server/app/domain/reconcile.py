"""Invoice identity shared by the inbox's duplicate detection.

The v1 GSTR-2A vs books ``reconcile()`` that lived here was retired in plan
0018 D6 (D-C8); purchase reconciliation is now ``domain/gst_recon.py``.
``invoice_key`` stays: ``services/extraction`` uses it.
"""
from __future__ import annotations

import re


def invoice_key(party_gstin: str, invoice_number: str) -> tuple:
    """What makes two readings the same invoice: (supplier GSTIN, normalised
    invoice number). Shared with the inbox's duplicate detection."""
    num = re.sub(r"[^A-Z0-9]", "", (invoice_number or "").upper())
    num = re.sub(r"(?<!\d)0+(\d)", r"\1", num)     # drop leading zeros in groups
    return ((party_gstin or "").strip().upper(), num)
