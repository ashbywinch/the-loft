"""basis_after."""

from __future__ import annotations

from loft.live.identity_map.basis_kinds import BasisKinds
from loft.live.identity_map.constants import Basis


def basis_after(existing: dict[str, str] | None, disposition: Basis, stated: dict[str, str] | None = None) -> Basis:
    """The basis after a determination: the disposition's basis/confidence,
    with the reviewer's own words (or the record's evidence) alongside."""
    fields = BasisKinds.EVIDENCE
    evidence = {key: value for key, value in (existing or {}).items() if key in fields}
    evidence.update({key: value for key, value in (stated or {}).items() if key in fields})
    return {**disposition, **evidence}
