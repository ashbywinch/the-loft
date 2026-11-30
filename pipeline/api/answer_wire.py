"""AnswerWire."""

from __future__ import annotations

from typing import Any, Protocol


class AnswerWire(Protocol):
    """A route answer that writes its own wire: the record names the shape."""

    def to_dict(self) -> Any: ...
