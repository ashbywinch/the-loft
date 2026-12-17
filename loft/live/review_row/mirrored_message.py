"""One D1 review-log message the laptop mirrors into the canonical transcript."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MirroredMessage:
    """The session, position and words of one message pulled from D1."""

    session_id: str
    ordinal: int
    role: str
    text: str
    at: str
    thinking: str | None = None
    session_kind: str | None = None
    actor: str = "sync"

    def __post_init__(self) -> None:
        if not self.session_id.strip():
            raise ValueError("a mirrored message needs a session_id")
        if self.ordinal < 1:
            raise ValueError(f"message ordinal must be >= 1: {self.ordinal}")
        if self.role not in ("user", "assistant"):
            raise ValueError(f"unknown message role: {self.role!r}")
        if not self.at.strip():
            raise ValueError("a mirrored message needs its timestamp")

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> MirroredMessage:
        session_id = raw.get("session_id")
        ordinal = raw.get("ordinal")
        role = raw.get("role")
        text = raw.get("text")
        at = raw.get("created_at", raw.get("at"))
        thinking = raw.get("thinking")
        session_kind = raw.get("session_kind")
        if not isinstance(session_id, str):
            raise ValueError("session_id is required")
        if isinstance(ordinal, bool) or not isinstance(ordinal, int):
            raise ValueError("ordinal must be an integer >= 1")
        if not isinstance(role, str):
            raise ValueError("role must be user or assistant")
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        if not isinstance(at, str):
            raise ValueError("created_at is required")
        if thinking is not None and not isinstance(thinking, str):
            raise ValueError("thinking must be a string or null")
        if session_kind is not None and not isinstance(session_kind, str):
            raise ValueError("session_kind must be a string or null")
        return cls(
            session_id=session_id,
            ordinal=ordinal,
            role=role,
            text=text,
            at=at,
            thinking=thinking,
            session_kind=session_kind,
        )
