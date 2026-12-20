"""The identification engine facade over the shared TS implementation.

The model reading and its resolution against standing knowledge live once in
``worker/src/identify``; this module keeps the Python API and converts the
shared wire result back into the archive's typed records.
"""

from __future__ import annotations

from dataclasses import dataclass

from loft.archive.memory import Knowledge
from loft.pipeline.identification import Identification
from loft.pipeline.identify.identification_error import IdentificationError
from loft.pipeline.shared_engine import EngineBridgeError, SharedEngine
from loft.records.records import Item, Person, Place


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

    def read(self, client: object) -> Identification:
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
            people.append(people_by_id.get(record.id, record))
        places: list[Place] = []
        for entry in raw.get("places", []):
            if not isinstance(entry, dict):
                continue
            record = Place.from_dict(entry)
            places.append(places_by_id.get(record.id, record))
        return Identification(
            item_id=str(raw.get("item_id") or self._item.id),
            people=tuple(people),
            places=tuple(places),
        )
