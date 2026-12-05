"""ClaimOpening — the queue's ask: what should be reviewed, and why."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ClaimOpening:
    """One claim to open unless its origin already has an open one.

    ``evidence`` is the reviewer's starting point (the document, the session's
    title, the finding's text); the write stores it as a content blob and keeps
    its sha on the row. An opening with no evidence keeps an empty sha.
    """

    origin_kind: str
    origin_id: str
    subject_kind: str
    subject_id: str
    phase: str
    evidence: str = ""
