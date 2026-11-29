"""The person projection's row mapping — the domain type owns no SQL.

TECHSPEC/05 §18.4: scalar fields become columns, the small nested structures
JSON columns, and the shared version/event columns carry the projection's
position in the log. A2 projects people only."""

from __future__ import annotations

from loft.live.person_row.from_row import from_row
from loft.live.person_row.person_projection import PersonProjection
from loft.live.person_row.row_position import RowPosition
from loft.live.person_row.to_row import to_row

__all__ = ["from_row", "PersonProjection", "RowPosition", "to_row"]
