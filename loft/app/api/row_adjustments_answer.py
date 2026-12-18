"""The row-adjustments answer.

The corrected rows the build produced from the reviewer's drawn lines — the
same rows the correction persisted beside the lines that made them, so the
surface renders exactly what the file holds — the violations the same
traces hold (`Rows.validate`), so a drawing that caught no writing is named
to the person who drew it — and the rows' tints (`RowTint`: the colour and
the rectangles each row is drawn as), so the screen paints the pipeline's own
geometry rather than deriving it again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from loft.document.row_tint import RowTint


@dataclass(frozen=True)
class RowAdjustmentsAnswer:
    """The row-adjustments route's answer: the page's corrected rows, and what
    the traces broke."""

    batch_id: str
    page: str
    rows: list[dict[str, Any]]
    violations: tuple[str, ...] = field(default=())
    tints: list[RowTint] = field(default_factory=list)
    ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        """The answer as its wire record."""
        return {
            "ok": self.ok,
            "batch_id": self.batch_id,
            "page": self.page,
            "rows": self.rows,
            "violations": list(self.violations),
            "tints": [tint.to_dict() for tint in self.tints],
        }
