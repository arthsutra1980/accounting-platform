"""The document status machine (plan 0005, D1.0.4).

    queued → processing → extracted → reviewed → partially_bridged → bridged
                        ↘ failed
                        ↘ rejected_duplicate

``queued`` / ``processing`` belong to the extraction job (plan 0007): an upload
starts ``queued``, a job claims it as ``processing``, and a failed attempt with
retries left (or a stale claim) hands it back to ``queued``. ``uploaded`` is the
column default and the state of older rows.

``rejected_duplicate`` is the extraction job's verdict that the company already
holds this invoice (same supplier GSTIN + invoice number, plan 0008). It is
never bridged. A reviewed-reading save may move it to ``reviewed`` ("Fix &
re-check", plan 0008 BE4): the save runs the duplicate check again on the
edited identity and is refused while it still matches.

``failed`` and ``rejected_duplicate`` documents can be re-queued by a user
(``REQUEUEABLE``) to be read again. A ``queued`` / ``processing`` one
(``IN_EXTRACTION``) can too, but only once its job looks lost: untouched for
``extraction_job.STALE_AFTER``, the same rule the stale sweep uses (plan 0008
BE5).

``TRANSITIONS`` lists every allowed move. Apart from that hand-back, the
re-queue and the duplicate fix nothing moves backwards: reviewing or
re-bridging a document that is already (partially) bridged keeps its status.
``bridged`` / ``partially_bridged`` are set by the bridge (D1.2).
"""
from __future__ import annotations

UPLOADED = "uploaded"
QUEUED = "queued"
PROCESSING = "processing"
EXTRACTED = "extracted"
REVIEWED = "reviewed"
PARTIALLY_BRIDGED = "partially_bridged"
BRIDGED = "bridged"
FAILED = "failed"
REJECTED_DUPLICATE = "rejected_duplicate"

TRANSITIONS: dict[str, frozenset[str]] = {
    UPLOADED: frozenset({QUEUED, EXTRACTED, FAILED}),
    QUEUED: frozenset({PROCESSING}),
    PROCESSING: frozenset({EXTRACTED, FAILED, QUEUED, REJECTED_DUPLICATE}),
    EXTRACTED: frozenset({REVIEWED, PARTIALLY_BRIDGED, BRIDGED}),
    REVIEWED: frozenset({REVIEWED, PARTIALLY_BRIDGED, BRIDGED}),
    PARTIALLY_BRIDGED: frozenset({PARTIALLY_BRIDGED, BRIDGED}),
    BRIDGED: frozenset({BRIDGED}),
    FAILED: frozenset({QUEUED}),
    REJECTED_DUPLICATE: frozenset({QUEUED, REVIEWED}),
}

ALL = tuple(TRANSITIONS)

# What a user may re-queue. Not ``sources_of(QUEUED)``: that also holds the
# job's own hand-back from ``processing``.
REQUEUEABLE = frozenset({FAILED, REJECTED_DUPLICATE})

# Owned by the extraction job; a user may re-queue these only once stale.
IN_EXTRACTION = frozenset({QUEUED, PROCESSING})

# A document that made vouchers is their evidence, and discarding it would also
# let the same invoice be uploaded and booked again.
UNDISCARDABLE = frozenset({PARTIALLY_BRIDGED, BRIDGED})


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
