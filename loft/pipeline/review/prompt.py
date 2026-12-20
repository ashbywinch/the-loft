"""The review prompts, loaded from the shared Worker JSON file.

Both the Python pipeline and the Worker's TypeScript port read the same file,
so the prompt text has one home and the two implementations cannot drift
apart.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from loft.pipeline.prompt_text import load_prompt_fields


@dataclass(frozen=True)
class ReviewPrompts:
    """The review pass's shared prompt and reply text, read from one JSON file."""

    _PATH = Path(__file__).resolve().parents[3] / "worker" / "src" / "review" / "prompt_text.json"
    _FIELDS = (
        "system",
        "verdict",
        "tools",
        "decisions",
        "reviewer",
        "uploaded_document",
        "claim_base",
        "claim_relation",
        "claim_line",
        "known_family",
        "facts_people",
        "facts_person",
        "facts_status",
        "facts_born",
        "facts_died",
        "facts_relation",
        "facts_items",
        "facts_item",
        "facts_draft",
        "question_rule",
        "new_statement_rule",
        "conversation",
        "role_family",
        "role_reasoning",
        "role_assistant",
        "previous_answer",
        "over_budget",
        "tool_result",
        "facts_ledger",
        "correction",
        "confirmation_attested",
        "confirmation_estimated",
        "confirmation_delete",
        "confirmation_pending",
        "default_guess",
        "steer",
        "steer_topic",
        "contradiction_reply",
        "reply_fallback",
        "documents_show",
        "evidence_system",
        "evidence_prompt",
        "evidence_answer",
    )

    system: str
    verdict: str
    tools: str
    decisions: str
    reviewer: str
    uploaded_document: str
    claim_base: str
    claim_relation: str
    claim_line: str
    known_family: str
    facts_people: str
    facts_person: str
    facts_status: str
    facts_born: str
    facts_died: str
    facts_relation: str
    facts_items: str
    facts_item: str
    facts_draft: str
    question_rule: str
    new_statement_rule: str
    conversation: str
    role_family: str
    role_reasoning: str
    role_assistant: str
    previous_answer: str
    over_budget: str
    tool_result: str
    facts_ledger: str
    correction: str
    confirmation_attested: str
    confirmation_estimated: str
    confirmation_delete: str
    confirmation_pending: str
    default_guess: str
    steer: str
    steer_topic: str
    contradiction_reply: str
    reply_fallback: str
    documents_show: str
    evidence_system: str
    evidence_prompt: str
    evidence_answer: str

    @classmethod
    def load(cls, path: Path | None = None) -> ReviewPrompts:
        """The prompt texts, failing loudly on a missing or malformed file."""
        target = path or cls._PATH
        return cls(**load_prompt_fields(target, cls._FIELDS))
