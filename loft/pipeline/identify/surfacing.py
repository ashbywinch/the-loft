"""The surfacing quote, delegated to the shared TS identification engine."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from loft.pipeline.shared_engine import EngineBridgeError, SharedEngine


@dataclass(frozen=True)
class SurfacingInput:
    """The quote request: document text, candidate names and the model hint."""

    text: str
    names: list[str]
    hint: str


def surfacing_quote(text: str, names: Sequence[str], hint: str = "") -> str:
    """The first line of *text* naming one of *names*, from the shared engine."""
    try:
        result = SharedEngine.run("surfacing_quote", SurfacingInput(text=text, names=list(names), hint=hint))
    except EngineBridgeError as error:
        raise RuntimeError(error.message) from error
    if not isinstance(result, str):
        raise RuntimeError("the shared engine returned no surfacing quote")
    return result
