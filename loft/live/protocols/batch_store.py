"""BatchStore."""

from __future__ import annotations

from typing import Any, Protocol

from loft.live.protocols.page_store import PageStore


class BatchStore(PageStore, Protocol):
    """What a batch-level write needs beyond the page surface (B6a): the batch
    and scan rows the adoption and the stage writes read, and the document
    collection the grouping writes."""

    batches: Any
    documents: Any
    claims: Any
    accounts: Any

    def apply_command(self, request: Any) -> Any: ...

    def applied_through(self) -> int: ...

    def advance_applied_through(self, seq: int) -> int: ...

    def messages_through(self) -> int: ...

    def advance_messages_through(self, seq: int) -> int: ...
