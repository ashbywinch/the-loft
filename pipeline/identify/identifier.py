"""The identification engine facade over the shared TS implementation.

The model reading and its resolution against standing knowledge live once in
``worker/src/identify``; this module keeps the Python API and converts the
shared wire result back into the archive's typed records.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from pipeline.identification import Identification
from pipeline.identify.identification_error import IdentificationError
from tools.memory import ChatClient, Knowledge
from tools.records import Item, Person, Place
from tools.shared_engine import EngineBridgeError, SharedEngine


@dataclass(frozen=True)
class IdentifyInput:
    """The shared identification pass's input: document, text and knowledge."""

    item: Item
    text: str
    knowledge: Knowledge


class Identifier:
    """The stage-7 reading of one agreed document via the shared TS engine."""

    def __init__(self, *, item: Item, text: str, knowledge: Knowledge) -> None:
        self._item: Item = item
        self._text: str = text
        self._knowledge: Knowledge = knowledge

    def read(self, client: ChatClient) -> Identification:
        """The document's people and places through the shared engine."""
        try:
            raw = SharedEngine.run(
                "identify",
                IdentifyInput(item=self._item, text=self._text, knowledge=self._knowledge),
                client=client,
            )
        except EngineBridgeError as error:
            if error.kind == "identification":
                raise IdentificationError(error.message) from error
            raise IdentificationError(f"identification failed: {error.message}") from error
        if not isinstance(raw, dict):
            raise IdentificationError(f"identification is not an object: {raw!r}")
        people_by_id = {person.id: person for person in self._knowledge.people}
        places_by_id = {place.id: place for place in self._knowledge.places}
        people: list[Person] = []
        for entry in raw.get("people", []):
            if not isinstance(entry, dict):
                continue
            record = Person.from_dict(entry)
            existing = people_by_id.get(record.id)
            people.append(existing if existing is not None else replace(record, status="proposed"))
        places: list[Place] = []
        for entry in raw.get("places", []):
            if not isinstance(entry, dict):
                continue
            record = Place.from_dict(entry)
            existing = places_by_id.get(record.id)
            places.append(existing if existing is not None else replace(record, status="proposed"))
        return Identification(
            item_id=str(raw.get("item_id") or self._item.id),
            people=tuple(people),
            places=tuple(places),
        )
