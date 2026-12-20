"""The /api/identify/decide answer.

The entity as it now stands (a delete answers with the gone marker), the
receipt the family sees, and how many of the document's entities still
wait — the accurate remaining count from the server's post-decision truth.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from loft.pipeline.identify.identifier_prompt import IdentifierPrompts
from loft.pipeline.prompt_text import fill_prompt
from loft.records.decision_basis import DecisionBasis


def receipt(name: str, decision: str, basis: DecisionBasis | None, confirmed: bool = False) -> str:
    """The confirmation's rendered words — the receipt the family sees, in
    the genealogist's voice, naming the consequence (fact / guess / later /
    gone), never the statuses. ``confirmed`` is the record's own standing: a
    person the archive already holds as a fact is never called a guess."""
    prompts = IdentifierPrompts.load()
    if decision in ("attested", "estimated") and confirmed:
        return fill_prompt(prompts.receipt_already, name=name)
    if decision == "attested":
        return fill_prompt(prompts.receipt_attested, name=name)
    if decision == "estimated":
        text = (basis.text if basis is not None else "") or prompts.default_guess
        return fill_prompt(prompts.receipt_estimated, name=name, text=text)
    if decision == "delete":
        return fill_prompt(prompts.receipt_delete, name=name)
    return fill_prompt(prompts.receipt_pending, name=name)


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
