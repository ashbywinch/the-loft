"""The review's queue of claims — the conversation is the queue.

The queue is depth-first: a claim's fan-out, the claims its resolution
surfaces, is pushed onto the FRONT (``discovered``), so it is worked
immediately after the current claim is bottomed out; the seeded document
claims (``seeded``) follow behind. The current claim is always the first —
one rule, so the queue and the walk cannot disagree.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from tools.claims.claim import Claim


@dataclass(frozen=True)
class ClaimQueue:
    """The open claims, the current one first."""

    claims: tuple[Claim, ...] = ()

    @property
    def current(self) -> Claim | None:
        """The claim being worked — the front of the queue."""
        return self.claims[0] if self.claims else None

    def seeded(self, claims: tuple[Claim, ...]) -> ClaimQueue:
        """Append the pre-existing claims behind the work already queued."""
        return replace(self, claims=self.claims + tuple(claims))

    def discovered(self, claims: tuple[Claim, ...]) -> ClaimQueue:
        """Push newly surfaced claims to the front — depth-first: a claim's
        consequences are worked before the next pre-existing claim."""
        return replace(self, claims=tuple(claims) + self.claims)

    def advanced(self) -> ClaimQueue:
        """Drop the current claim — the next one is now current."""
        return replace(self, claims=self.claims[1:])

    def closed(self) -> bool:
        """Is every claim resolved?"""
        return not self.claims
