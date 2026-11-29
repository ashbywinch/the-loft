"""The identity migration's status and date mapping (TECHSPEC/11 §What maps).

The old record status is a *disposition* plus the basis and confidence it was
held with: `confirmed` was knowledge, `estimated` was a recollection, and a
proposal stays a proposal. The old `date`/`date2`/`date_precision` triple
becomes the structured `DateValue` (§18.4); the flat columns stay derived."""

from __future__ import annotations

from loft.live.identity_map.basis_after import basis_after
from loft.live.identity_map.basis_kinds import BasisKinds
from loft.live.identity_map.date_parts import date_parts
from loft.live.identity_map.date_value import date_value
from loft.live.identity_map.disposition import Disposition
from loft.live.identity_map.disposition_of import disposition_of
from loft.live.identity_map.renders_estimated import renders_estimated
from loft.live.identity_map.stated_date_parts import stated_date_parts

__all__ = [
    "basis_after",
    "BasisKinds",
    "date_parts",
    "date_value",
    "Disposition",
    "disposition_of",
    "renders_estimated",
    "stated_date_parts",
]
