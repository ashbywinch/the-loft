"""One D1 review-log message as the Worker's internal pull returns it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RemoteMessage:
    """One D1 message row: its mirror cursor, session position and words."""

    seq: int
    session_id: str
    ordinal: int
    request_key: str | None
    role: str
    actor_account_id: str | None
    text: str
    thinking: str | None
    created_at: str
    session_kind: str | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> RemoteMessage:
        seq = raw.get("seq")
        ordinal = raw.get("ordinal")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            raise ValueError(f"a remote message needs a non-negative seq: {seq!r}")
        if isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 1:
            raise ValueError(f"a remote message needs an ordinal >= 1: {ordinal!r}")
        session_id = raw.get("session_id")
        role = raw.get("role")
        text = raw.get("text")
        created_at = raw.get("created_at")
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("a remote message needs a session_id")
        if role not in ("user", "assistant", "system"):
            raise ValueError(f"unknown remote message role: {role!r}")
        if not isinstance(text, str):
            raise ValueError("a remote message needs text")
        if not isinstance(created_at, str) or not created_at.strip():
            raise ValueError("a remote message needs created_at")
        request_key = raw.get("request_key")
        if request_key is not None and not isinstance(request_key, str):
            raise ValueError("request_key must be a string or null")
        actor = raw.get("actor_account_id")
        if actor is not None and not isinstance(actor, str):
            raise ValueError("actor_account_id must be a string or null")
        thinking = raw.get("thinking")
        if thinking is not None and not isinstance(thinking, str):
            raise ValueError("thinking must be a string or null")
        session_kind = raw.get("session_kind")
        if session_kind is not None and not isinstance(session_kind, str):
            raise ValueError("session_kind must be a string or null")
        return cls(
            seq=seq,
            session_id=session_id,
            ordinal=ordinal,
            request_key=request_key,
            role=role,
            actor_account_id=actor,
            text=text,
            thinking=thinking,
            created_at=created_at,
            session_kind=session_kind,
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "seq": self.seq,
            "session_id": self.session_id,
            "ordinal": self.ordinal,
            "request_key": self.request_key,
            "role": self.role,
            "actor_account_id": self.actor_account_id,
            "text": self.text,
            "thinking": self.thinking,
            "created_at": self.created_at,
        }
        if self.session_kind is not None:
            out["session_kind"] = self.session_kind
        return out
