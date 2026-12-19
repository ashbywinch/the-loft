"""identify."""

from __future__ import annotations

from loft.archive.memory import ChatClient, Knowledge
from loft.pipeline.identification import Identification
from loft.pipeline.identify.identifier import Identifier
from loft.records.records import Item


def identify(client: ChatClient, *, item: Item, text: str, knowledge: Knowledge) -> Identification:
    """Read one agreed document's text for the people and places it names.
    The module's face over `Identifier`, which owns the model call and the
    resolution."""
    return Identifier(item=item, text=text, knowledge=knowledge).read(client)
