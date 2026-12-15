"""One read-model release file: its relative path, bytes and content type."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar


@dataclass(frozen=True)
class ReadModelFile:
    """One JSON file inside a dated release folder."""

    CONTENT_TYPE: ClassVar[str] = "application/json; charset=utf-8"

    path: str
    body: bytes
    content_type: str = CONTENT_TYPE

    def __post_init__(self) -> None:
        if not self.path or self.path.startswith("/") or ".." in self.path.split("/"):
            raise ValueError(f"invalid release file path: {self.path!r}")
