"""StageSurface — what the chain's stages read and write through.

The concrete implementation is `loft.live.stage_writes.StageWrites`; the chain
and the stage table are typed against this contract so a test can hand them a
recording surface with no database (TECHSPEC/08 §19.7). The reads are the live
rows the gap checks plan from; the writes are the stages' one change each."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from loft.records.boundary import Boundary
from loft.records.rows_reading import Correction, RowsReading


class StageSurface(Protocol):
    """The pipeline's classify/orient/read/group read-and-write surface."""

    def categories(self, batch_id: str) -> dict[str, str]: ...

    def rotations(self, batch_id: str) -> dict[str, int]: ...

    def reading(self, batch_id: str, page: str) -> RowsReading | None: ...

    def correction(self, batch_id: str, page: str) -> Correction | None: ...

    def page_text(self, batch_id: str, page: str) -> str | None: ...

    def grouped(self, batch_id: str) -> bool: ...

    def has_direct_read(self, batch_id: str, page: str) -> bool: ...

    def restart(self, batch_id: str) -> None: ...

    # lucidlint: ignore record-shape the classification wire; PageClassification is the record
    def classify(self, batch_id: str, categories: Mapping[str, str]) -> dict[str, Any]: ...

    def orient(self, batch_id: str, rotations: Mapping[str, int]) -> None: ...

    def read(self, batch_id: str, page: str, reading: RowsReading) -> None: ...

    def group(self, batch_id: str, boundaries: Sequence[Boundary]) -> None: ...

    def direct(self, batch_id: str, page: str, reading: RowsReading, *, kind: str) -> None: ...
