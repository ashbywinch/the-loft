"""The withdrawal rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class WithdrawalsTable(Table):
    """The withdrawal rows."""

    TABLE = "withdrawals"
    ID_COLUMN = "withdrawal_id"
    VERSION_COLUMN = None
    COLUMNS = (
        "withdrawal_id",
        "target_kind",
        "target_ref",
        "affected_change_ids",
        "compensation_change_id",
        "needs_attention",
        "reason",
        "at",
        "event_seq",
    )
