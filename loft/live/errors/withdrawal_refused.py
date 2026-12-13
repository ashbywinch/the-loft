"""WithdrawalRefused — a change cannot be withdrawn safely as asked."""

from __future__ import annotations

from collections.abc import Sequence

from loft.live.errors.conflict import Conflict


class WithdrawalRefused(Conflict):
    """The withdrawal would overwrite a later edit, undo a merge that has moved,
    or undo a kind that has no compensation yet. The findings name each entity
    (and, for a conflict, its field) so the operator can see exactly what is in
    the way."""

    def __init__(self, findings: Sequence[str]) -> None:
        self.needs_attention: tuple[str, ...] = tuple(findings)
        super().__init__("the withdrawal is refused: " + "; ".join(self.needs_attention))
