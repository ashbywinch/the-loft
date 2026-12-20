"""The conversation as text — one rendering for the prompt and the evidence.

A review turn's conversation is sent to the model (the next turn's prompt) and
reported when the turn fails (the eval's evidence). Both read this one
rendering, so what the model saw and what a failure shows can never drift: the
reviewer's words, the assistant's reasoning, and the assistant's speech, in
order, labelled with the roles the prompt's instructions use.
"""

from __future__ import annotations

from loft.pipeline.prompt_text import fill_prompt
from loft.pipeline.review.prompt import ReviewPrompts
from loft.records.records import Message


def render_history(messages: tuple[Message, ...]) -> str:
    """The conversation so far, verbatim — the family's words and the
    assistant's reasoning and speech, in order.

    The next turn's prompt reads it (the model needs its own history to do its
    job), and a finished turn's evidence reads it again for the answer it gave,
    so the prompt and a failing run's report are one text."""
    prompts = ReviewPrompts.load()
    lines: list[str] = []
    # branching append: user vs assistant, and the assistant also emits a conditional
    # reasoning line — a comprehension would need sentinel tuples
    for m in messages:
        if m.role == "user":
            lines.append(fill_prompt(prompts.role_family, text=m.text))
        else:
            if m.thinking:
                lines.append(fill_prompt(prompts.role_reasoning, thinking=m.thinking))
            lines.append(fill_prompt(prompts.role_assistant, text=m.text))
    return "\n".join(lines)
