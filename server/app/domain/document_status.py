"""The document status machine (plan 0005, D1.0.4).

    uploaded → extracted → reviewed → partially_bridged → bridged
    (uploaded → failed)

``TRANSITIONS`` lists every allowed move. Nothing moves backwards: reviewing or
re-bridging a document that is already (partially) bridged keeps its status.
``bridged`` / ``partially_bridged`` are set by the bridge (D1.2).
"""
from __future__ import annotations

UPLOADED = "uploaded"
EXTRACTED = "extracted"
REVIEWED = "reviewed"
PARTIALLY_BRIDGED = "partially_bridged"
BRIDGED = "bridged"
FAILED = "failed"

TRANSITIONS: dict[str, frozenset[str]] = {
    UPLOADED: frozenset({EXTRACTED, FAILED}),
    EXTRACTED: frozenset({REVIEWED, PARTIALLY_BRIDGED, BRIDGED}),
    REVIEWED: frozenset({REVIEWED, PARTIALLY_BRIDGED, BRIDGED}),
    PARTIALLY_BRIDGED: frozenset({PARTIALLY_BRIDGED, BRIDGED}),
    BRIDGED: frozenset({BRIDGED}),
    FAILED: frozenset(),
}

ALL = tuple(TRANSITIONS)


class InvalidTransition(ValueError):
    """The document's current status does not allow this action."""


def sources_of(target: str) -> frozenset[str]:
    """Every status that may move to ``target``."""
    return frozenset(s for s, allowed in TRANSITIONS.items()
                     if target in allowed)


def after_review(current: str) -> str:
    """The status once a reviewed reading is saved: ``reviewed``, except that a
    (partially) bridged document keeps its status, so a failed invoice can be
    corrected without the document forgetting its drafts."""
    allowed = TRANSITIONS.get(current, frozenset())
    if REVIEWED in allowed:
        return REVIEWED
    if current in allowed:
        return current
    raise InvalidTransition(f"a {current!r} document cannot be reviewed")
