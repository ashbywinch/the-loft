"""The errors a caller can act on — no SQLite exception escapes the boundary.

TECHSPEC/08 §19.3: a stale write carries the current value, a uniqueness
collision is a Conflict, a missing record is NotFound, and a busy lock is
Busy. The surface decides between a retry, a merge and a message."""

from __future__ import annotations

from loft.live.errors.busy import Busy
from loft.live.errors.conflict import Conflict
from loft.live.errors.lease_lost import LeaseLost
from loft.live.errors.live_error import LiveError
from loft.live.errors.not_found import NotFound
from loft.live.errors.stale_version import StaleVersion
from loft.live.errors.withdrawal_refused import WithdrawalRefused

__all__ = ["Busy", "Conflict", "LeaseLost", "LiveError", "NotFound", "StaleVersion", "WithdrawalRefused"]
