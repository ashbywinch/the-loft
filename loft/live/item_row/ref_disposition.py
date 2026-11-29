"""disposition."""

from __future__ import annotations

from loft.live.identity_map import Disposition, disposition_of
from tools.ref import Ref


def ref_disposition(ref: Ref) -> Disposition:
    """The ref's old status as the live disposition + basis (the A3 mapping)."""
    return disposition_of(ref.status)
