"""BasisKinds."""

from __future__ import annotations

from loft.live.identity_map.constants import Basis
from loft.records.records import RecordField


class BasisKinds:
    """The two basis/confidence pairs the migration assigns, and the evidence
    fields a reviewer's own words ride in."""

    KNOWN: Basis = {"basis": "knowledge", "confidence": "certain"}
    RECOLLECTED: Basis = {"basis": "recollection", "confidence": "possible"}
    # the record's own vocabulary (RecordField.BASIS_EVIDENCE_FIELDS), so a
    # field the wire carries is a field the migration keeps
    EVIDENCE: tuple[str, ...] = RecordField.BASIS_EVIDENCE_FIELDS
