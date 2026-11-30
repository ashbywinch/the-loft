"""The /api/auth/device/poll reply.

The headless tool's envelope: the grant completed, or the grant's own answer
(pending, or why it ended) under ``ok``. The session cookie rides the
completion's NAVIGATION, never this reply.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pipeline.api.device_poll_answer import DevicePollAnswer


@dataclass(frozen=True)
class DevicePollReply:
    """The device-poll route's answer: complete, or the grant's state."""

    answer: DevicePollAnswer | None = None
    complete: bool = False

    @classmethod
    def completed(cls) -> DevicePollReply:
        """The grant is approved — the tool navigates to the completion."""
        return cls(complete=True)

    @classmethod
    def of(cls, answer: DevicePollAnswer) -> DevicePollReply:
        """The grant is still pending, or ended — its own answer rides ``ok``."""
        return cls(answer=answer)

    def to_dict(self) -> dict[str, Any]:
        """The reply as its wire record."""
        if self.complete:
            return {"ok": True, "complete": True}
        answer = self.answer.to_dict() if self.answer is not None else {}
        return {"ok": False, **answer}
