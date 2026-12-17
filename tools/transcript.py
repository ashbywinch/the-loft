"""The conversation rendering, delegated to the shared TS review engine."""

from __future__ import annotations

from tools.records import Message
from tools.shared_engine import EngineBridgeError, SharedEngine


def render_history(messages: tuple[Message, ...]) -> str:
    """The conversation as text, through the shared engine's one renderer."""
    try:
        result = SharedEngine.run("render_history", {"messages": list(messages)})
    except EngineBridgeError as error:
        raise RuntimeError(error.message) from error
    if not isinstance(result, str):
        raise RuntimeError("the shared engine returned no rendered history")
    return result
