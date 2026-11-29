"""The people collection — the repository both the store and a change expose.

TECHSPEC/08 §19.4: `store.people` reads current state; `change.people` writes
inside the change. One class owns both halves, so the collection has one name
and the write half cannot be used outside a transaction."""

from __future__ import annotations

from loft.live.people.merge_note import MergeNote
from loft.live.people.merge_payload import MergePayload
from loft.live.people.people import People

__all__ = ["MergeNote", "MergePayload", "People"]
