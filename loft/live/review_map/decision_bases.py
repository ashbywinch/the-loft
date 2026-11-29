"""DecisionBases."""

from __future__ import annotations


class DecisionBases:
    """The two basis/confidence pairs the migration assigns."""

    KNOWN: dict[str, str] = {"basis": "knowledge", "confidence": "certain"}
    RECOLLECTED: dict[str, str] = {"basis": "recollection", "confidence": "possible"}
