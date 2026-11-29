"""disposition_of."""

from __future__ import annotations

from loft.live.identity_map.basis_kinds import BasisKinds
from loft.live.identity_map.disposition import Disposition


def disposition_of(status: str | None, basis: dict[str, str] | None = None) -> Disposition:
    """The new disposition and basis for an identity record's old status.

    A missing status is an asserted edge/record (confirmed by knowledge); an
    old `estimated` becomes confirmed-with-recollection and keeps the
    reviewer's own text/by/when in the basis.
    """
    if status == "estimated":
        out = dict(BasisKinds.RECOLLECTED)
        for key, value in (basis or {}).items():
            out.setdefault(key, value)
        return Disposition("confirmed", out)
    if status == "proposed":
        return Disposition("proposed", dict(basis) if basis else dict(BasisKinds.RECOLLECTED))
    if status == "rejected":
        return Disposition("rejected", dict(basis) if basis else dict(BasisKinds.KNOWN))
    return Disposition("confirmed", dict(basis) if basis else dict(BasisKinds.KNOWN))
