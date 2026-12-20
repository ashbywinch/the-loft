"""The /api/identify/decide answer.

The entity as it now stands (a delete answers with the gone marker), the
receipt the family sees, and how many of the document's entities still
wait — the accurate remaining count from the server's post-decision truth.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from loft.pipeline.shared_engine import EngineBridgeError, SharedEngine
from loft.records.decision_basis import DecisionBasis


@dataclass(frozen=True)
class DecisionReceiptInput:
    """The receipt request: the name, decision, basis and standing."""

    name: str
    decision: str
    basis: dict[str, str] | None
    confirmed: bool


def receipt(name: str, decision: str, basis: DecisionBasis | None, confirmed: bool = False) -> str:
    """The confirmation's rendered words — the receipt the family sees, from
    the shared identification engine (fact / guess / later / gone)."""
    try:
        message = SharedEngine.run(
            "decision_receipt",
            DecisionReceiptInput(
                name=name,
                decision=decision,
                basis=basis.to_dict() if basis is not None else None,
                confirmed=confirmed,
            ),
        )
    except EngineBridgeError as error:
        raise RuntimeError(error.message) from error
    if not isinstance(message, str):
        raise RuntimeError("the shared engine returned no decision receipt")
    return message


@dataclass(frozen=True)
class IdentifyDecideAnswer:
    """The decide route's answer: the decided entity and the review's state."""

    kind: Literal["person", "place"]
    entity: dict[str, Any] | None
    message: str
    pending: int
    ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        """The answer as its wire record."""
        return {
            "ok": self.ok,
            "kind": self.kind,
            "entity": self.entity,
            "message": self.message,
            "pending": self.pending,
        }
