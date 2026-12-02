"""Inbox stock matcher — pure, no ORM, no I/O (plan 0012b BE2, ADR-0031; P3/P4).

Decides, for each line of an OCR'd invoice, what stock does with it. **Nothing
is created or mapped automatically** — a line that no mapping / item name / SAC
rule claims is ``needs_item`` and a human resolves it.

  * ``description_key`` — the normalised form of a line description (also
    applied to item names), the join key of mappings and of the exact name match;
  * ``uqc_for`` — a reading's free-text unit → the GST UQC code it stands for;
  * ``StockIndex`` — items + mappings indexed once per request (no per-line I/O);
  * ``classify_line`` — the lookup order and the status rules::

        party mapping → company mapping → exact item key (exactly one) →
        SAC 99… → needs_item

    then, for a matched item: unit mismatch → ``needs_unit``; missing/≤0
    quantity or missing value → ``needs_qty``. Statuses are computed on read and
    again at bridge time; never stored.
"""
from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional

from .money import QTY_QUANTUM, quantize_money
from .stock import StockInputError

KEY_MAX = 120
RAW_MAX = 500            # a longer raw description is refused (422) on T3/T6

# statuses
MATCHED = "matched"
NEEDS_ITEM = "needs_item"
NEEDS_UNIT = "needs_unit"
NEEDS_QTY = "needs_qty"
NOT_STOCK = "not_stock"
BLOCKING = frozenset({NEEDS_ITEM, NEEDS_UNIT, NEEDS_QTY})

# via
VIA_MAPPING_PARTY = "mapping_party"
VIA_MAPPING = "mapping"
VIA_NAME = "name"
VIA_SAC = "sac"
VIA_DISABLED = "disabled"

MSG_NO_DESCRIPTION = "This line has no description"
MSG_NEEDS_ITEM = "Choose, create or skip a stock item for this line"
MSG_NEEDS_QTY = "Enter the quantity"
MSG_NEEDS_VALUE = "Enter the line amount"

# 0012 unit map: reading text (lower-cased, trailing '.' removed) -> UQC.
UNIT_TO_UQC: Dict[str, str] = {
    "nos": "NOS", "no": "NOS", "number": "NOS",
    "pc": "PCS", "pcs": "PCS", "piece": "PCS", "pieces": "PCS",
    "kg": "KGS", "kgs": "KGS",
    "g": "GMS", "gm": "GMS", "gms": "GMS",
    "l": "LTR", "ltr": "LTR", "litre": "LTR",
    "ml": "MLT",
    "m": "MTR", "mtr": "MTR", "metre": "MTR",
    "box": "BOX", "set": "SET",
    "dozen": "DOZ", "doz": "DOZ",
    "pair": "PRS", "prs": "PRS",
}

_JOIN_X = re.compile(r"(?<=\d)\s*[x×*]\s*(?=\d)")
# a dot inside an abbreviation ("M.S.", "Pvt.") is dropped, not turned into a
# space, so "M.S. Angle" and "MS Angle" collide; a dot between digits ("1.5")
# stays a separator so 1.5 and 15 do not.
_ABBREV_DOT = re.compile(r"(?<=[^\W\d_])\.(?=[^\W\d_]|\s|$)")
_WS = re.compile(r"\s+")


# --- the key ---------------------------------------------------------------------
def description_key(raw: Any) -> str:
    """NFKC → strip control/format (incl. bidi) → lower-case → ``40 X 40`` /
    ``40*40`` / ``40×40`` → ``40x40`` → abbreviation dots dropped → every other
    non-letter/digit becomes a space → collapse, trim → first 120 characters.
    Bounded: only the first ``RAW_MAX`` characters are looked at. Never raises;
    non-strings and blanks give ``""``."""
    if not isinstance(raw, str):
        return ""
    s = unicodedata.normalize("NFKC", raw[:RAW_MAX])
    s = "".join(" " if ch in "\t\n\r\x0b\x0c" else ch for ch in s
                if ch in "\t\n\r\x0b\x0c"
                or unicodedata.category(ch) not in ("Cc", "Cf"))
    s = s.lower()
    s = _JOIN_X.sub("x", s)
    s = _ABBREV_DOT.sub("", s)
    # letters, digits and combining marks (Indic scripts) are kept
    s = "".join(ch if unicodedata.category(ch)[0] in "LNM" else " " for ch in s)
    s = _WS.sub(" ", s).strip()
    return s[:KEY_MAX].rstrip()


def check_raw_description(raw: Any) -> None:
    """T3/T6 input guard: a string of at most ``RAW_MAX`` characters."""
    if not isinstance(raw, str):
        raise StockInputError("description must be a string")
    if len(raw) > RAW_MAX:
        raise StockInputError(
            f"description must be at most {RAW_MAX} characters")


def uqc_for(unit_text: Any) -> Optional[str]:
    """The UQC a reading's unit text stands for; unknown/empty → ``None``."""
    if not isinstance(unit_text, str):
        return None
    return UNIT_TO_UQC.get(unit_text.strip().lower().rstrip(".").strip())


# --- numbers ---------------------------------------------------------------------
def _dec(x: Any) -> Optional[Decimal]:
    if x is None or isinstance(x, bool):
        return None
    try:
        d = Decimal(str(x).strip()) if not isinstance(x, Decimal) else x
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def line_qty(line: Any) -> Optional[Decimal]:
    """The quantity HALF_UP to 3 dp, or ``None`` when absent."""
    d = _dec(getattr(line, "quantity", None))
    return None if d is None else d.quantize(QTY_QUANTUM, ROUND_HALF_UP)


def line_value(line: Any) -> Optional[Decimal]:
    """``taxable_value``, else ``amount``, else qty × rate (all quantized to
    paise, 0.00 allowed — free goods); ``None`` when none of them exists."""
    for name in ("taxable_value", "amount"):
        d = _dec(getattr(line, name, None))
        if d is not None:
            return quantize_money(d)
    qty, rate = _dec(getattr(line, "quantity", None)), _dec(
        getattr(line, "rate", None))
    if qty is not None and rate is not None:
        return quantize_money(qty * rate)
    return None


# --- data ------------------------------------------------------------------------
@dataclass(frozen=True)
class ItemRef:
    id: uuid.UUID
    name: str
    unit: str


@dataclass(frozen=True)
class MappingRef:
    id: uuid.UUID
    key: str
    stock_item_id: Optional[uuid.UUID]        # None = not a stock item
    party_id: Optional[uuid.UUID] = None


@dataclass(frozen=True)
class LineStock:
    status: str
    via: Optional[str]
    key: str
    item: Optional[ItemRef] = None
    mapping: Optional[MappingRef] = None
    message: Optional[str] = None

    @property
    def blocking(self) -> bool:
        return self.status in BLOCKING


@dataclass
class StockIndex:
    """Items + mappings indexed for O(1) lookups; build once per request."""

    items: Dict[uuid.UUID, ItemRef] = field(default_factory=dict)
    by_key: Dict[str, List[ItemRef]] = field(default_factory=dict)
    company: Dict[str, MappingRef] = field(default_factory=dict)
    party: Dict[tuple, MappingRef] = field(default_factory=dict)

    @classmethod
    def build(cls, items: Iterable[ItemRef],
              mappings: Iterable[MappingRef]) -> "StockIndex":
        ix = cls()
        for it in items:
            ix.items[it.id] = it
            ix.by_key.setdefault(description_key(it.name), []).append(it)
        for mp in mappings:
            if mp.party_id is None:
                ix.company[mp.key] = mp
            else:
                ix.party[(mp.party_id, mp.key)] = mp
        return ix

    def name_match(self, key: str) -> Optional[ItemRef]:
        """The one item whose name key equals ``key``; none or several → None."""
        hits = self.by_key.get(key, [])
        return hits[0] if len(hits) == 1 else None


# --- classification ----------------------------------------------------------------
def _is_sac(hsn_sac: Any) -> bool:
    return isinstance(hsn_sac, str) and hsn_sac.strip().startswith("99")


def _check_item(line: Any, key: str, item: ItemRef, via: str,
                mapping: Optional[MappingRef]) -> LineStock:
    def out(status, message=None):
        return LineStock(status, via, key, item, mapping, message)

    reading_uqc = uqc_for(getattr(line, "unit", None))
    if reading_uqc is not None and reading_uqc != item.unit:
        return out(NEEDS_UNIT,
                   f"Invoice says {reading_uqc}; the item is in {item.unit} "
                   "— fix the unit on the line or choose another item")
    qty = line_qty(line)
    if qty is None or qty <= 0:
        return out(NEEDS_QTY, MSG_NEEDS_QTY)
    if line_value(line) is None:
        return out(NEEDS_QTY, MSG_NEEDS_VALUE)
    return out(MATCHED)


def classify_line(line: Any, party_id: Optional[uuid.UUID], index: StockIndex,
                  *, stock_enabled: bool = True) -> LineStock:
    """The stock status of one reading line (see the module docstring).
    ``party_id`` is the invoice's party as the bridge would resolve it (None
    when it does not exist yet — no party-scoped mapping can apply)."""
    key = description_key(getattr(line, "description", None))
    if not stock_enabled:
        return LineStock(NOT_STOCK, VIA_DISABLED, key)
    if not key:
        return LineStock(NEEDS_ITEM, None, key, message=MSG_NO_DESCRIPTION)

    mapping, via = None, None
    if party_id is not None:
        mapping = index.party.get((party_id, key))
        via = VIA_MAPPING_PARTY
    if mapping is None:
        mapping, via = index.company.get(key), VIA_MAPPING
    if mapping is not None:
        if mapping.stock_item_id is None:
            return LineStock(NOT_STOCK, via, key, mapping=mapping)
        item = index.items.get(mapping.stock_item_id)
        if item is not None:
            return _check_item(line, key, item, via, mapping)
        # a mapping to an item that is gone cannot be honoured → fall through
    item = index.name_match(key)
    if item is not None:
        return _check_item(line, key, item, VIA_NAME, None)
    if _is_sac(getattr(line, "hsn_sac", None)):
        return LineStock(NOT_STOCK, VIA_SAC, key)
    return LineStock(NEEDS_ITEM, None, key, message=MSG_NEEDS_ITEM)
