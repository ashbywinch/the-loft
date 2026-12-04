"""StageSurface — what the chain's classify and orient stages write through.

The concrete implementation is `loft.live.stage_writes.StageWrites`; the chain
is typed against this contract so a test can hand it a recording surface with no
database (TECHSPEC/08 §19.7)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from pipeline.boundary import Boundary
from pipeline.rows_reading import RowsReading


class StageSurface(Protocol):
    """The pipeline's classify/orient/read/group write surface."""

    def categories(self, batch_id: str) -> dict[str, str]: ...

    # lucidlint: ignore record-shape the classification wire; PageClassification is the record
    def classify(self, batch_id: str, categories: Mapping[str, str]) -> dict[str, Any]: ...

    def orient(self, batch_id: str, rotations: Mapping[str, int]) -> None: ...

    def read(self, batch_id: str, page: str, reading: RowsReading) -> None: ...

    def group(self, batch_id: str, boundaries: Sequence[Boundary]) -> None: ...

    def direct(self, batch_id: str, page: str, reading: RowsReading, *, kind: str) -> None: ...
