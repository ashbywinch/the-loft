"""user_prompt."""

from __future__ import annotations


def user_prompt(universe: int) -> str:
    """The attempt's user message: the scope of the task in the render's
    numbers, so the model knows the id universe it must cover."""
    return (
        f"The image shows the letter with every detected word boxed and numbered 1..{universe}. "
        "Return every writing segment: its type, its transcript, and the word ids of the boxes it contains."
    )
