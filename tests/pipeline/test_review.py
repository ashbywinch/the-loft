"""The ported Python review pass's contract checks (the Worker suite holds the full engine parity)."""

from __future__ import annotations

from typing import Any

from loft.pipeline.review import investigate
from loft.records.records import Person, ReviewContext


class DeliberatingClient:
    """A scripted model client whose last_reasoning tracks each draw."""

    def __init__(self, responses: list[str], deliberations: list[str]) -> None:
        self.responses: list[str] = responses
        self.deliberations: list[str] = deliberations
        self.calls: list[tuple[str, str]] = []
        self.last_reasoning: str = ""

    def chat(self, system: str, user: str, *, reasoning: bool = False) -> str:  # noqa: ARG002 — mirrors AIClient.chat
        self.calls.append((system, user))
        answer = self.responses.pop(0)
        self.last_reasoning = self.deliberations.pop(0)
        return answer


def _facts() -> ReviewContext:
    person = Person.from_dict({"id": "p-quentin", "name": "Quentin Whitlock", "relation": "brother of Pearl Whitlock"})
    return ReviewContext(
        people=(person,),
        items=({"id": "item-1", "title": "The war record", "story": "Walter Whitlock died in 1916."},),
        relationships=(),
    )


def test_a_draw_without_deliberation_is_drawn_again() -> None:
    client = DeliberatingClient(
        [
            '{"relevant": false, "contradiction": {"found": false, "detail": ""}, "confidence": "dont_know"}',
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "Grandma used to say so.", "findings": []}',
        ],
        ["", "the war record says he died"],
    )
    person: Any = Person.from_dict(
        {"id": "p-quentin", "name": "Quentin Whitlock", "relation": "brother of Pearl Whitlock"}
    )
    result = investigate(
        client,
        text="Grandma used to say so.",
        person=person,
        who="Alex",
        facts=_facts(),
    )
    assert result.relevant == "true"
    assert len(client.calls) == 2
    assert client.calls[0] == client.calls[1]
