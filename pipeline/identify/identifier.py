"""Identifier."""

from __future__ import annotations

import logging
import re
from typing import Any

from pipeline.identification import Identification
from pipeline.identify.identification_error import IdentificationError
from pipeline.identify.surfacing import surfacing_quote
from pipeline.mention import Mention
from pipeline.model.ai_client import AIClientError, json_object
from tools.decision_basis import DecisionBasis
from tools.memory import ChatClient, Knowledge
from tools.records import Item, Person, Place

logger = logging.getLogger(__name__)


class Identifier:
    """The pass over one agreed document: the model's mentions, resolved
    against the standing knowledge, as the records the review will agree.

    The model's quote is a hint only: the record's evidence is the document's
    own sentence naming the mention (`surfacing_quote`), and a name the text
    does not contain is not proposed. One class, because the model call and the
    resolution are one reading with one standing knowledge and one id space
    (docs/coding-standards.md: groups that travel together are a type).
    """

    max_people = 40
    max_places = 25
    system = """\
You read one document's transcription for a private family archive and list \
the people and places it names.

Return ONLY this JSON: {"people": [{"name": string, "match": string|null, \
"quote": string}], "places": [{"name": string, "match": string|null, \
"quote": string}]}

- "name" is the name as the document uses it.
- "match" is the id of the standing record the name refers to, or null.
- "quote" is the document's own words that name the entity — never a
  paraphrase.
- Do not list a name the document does not contain.
- Do not match a bare kinship term ("Mum", "Dad", "Gran", "Auntie") to a
  record: the family's own word does not identify the person.
- Do not match on the name alone when the match is uncertain — an unmatched
  name becomes a proposal to create a record, which the family reviews.
- Do not infer a relationship between two people, and do not add a fact the
  document does not state.
- Do not list the same entity twice.
"""

    def __init__(self, *, item: Item, text: str, knowledge: Knowledge) -> None:
        self._item: Item = item
        self._text: str = text
        self._knowledge: Knowledge = knowledge
        self._used: set[str] = {person.id for person in knowledge.people} | {place.id for place in knowledge.places}

    def read(self, client: ChatClient) -> Identification:
        """The document's people and places, or a loud IdentificationError —
        a malformed answer never reaches the archive."""
        try:
            parsed = json_object(client.chat(self.system, self._context()))
        except AIClientError as e:
            raise IdentificationError(f"identification failed: {e}") from e
        if not isinstance(parsed, dict):
            raise IdentificationError(f"identification is not an object: {parsed!r}")
        mentions = Mention.from_list(_entries(parsed, "people")) + Mention.from_list(_entries(parsed, "places"))
        people: dict[str, Person] = {}
        places: dict[str, Place] = {}
        for mention in mentions:
            quote = surfacing_quote(self._text, (mention.name,), hint=mention.quote)
            if not quote:
                # the model named something the document does not contain: there
                # is no evidence to propose, and the model's own wording is never
                # presented as the document's (R2)
                logger.warning("identify: %r is not in the document's text — not proposed", mention.name)
                continue
            if mention.kind == "person":
                person = self._person(mention, quote)
                people.setdefault(person.id, person)
            else:
                place = self._place(mention, quote)
                places.setdefault(place.id, place)
        return Identification(
            item_id=self._item.id,
            people=tuple(people.values())[: self.max_people],
            places=tuple(places.values())[: self.max_places],
        )

    def _context(self) -> str:
        return "\n\n".join(
            [
                f"The document: {self._item.title or self._item.id} ({self._item.date}).",
                "Standing knowledge:\n" + self._knowledge.render(),
                "The document's text, verbatim:\n" + self._text,
            ]
        )

    def _matched_or_minted(self, mention: Mention, record: type[Any], prefix: str, quote: str, **stated: str) -> Any:
        """The record a mention names: the model's match, a standing record of
        that type named the same, or a proposed record minted for the review —
        carrying the one field its kind states about the mention."""
        matched = self._matched(mention)
        if isinstance(matched, record):
            return matched
        return record(
            id=self._unique_id(prefix, _slug(mention.name)),
            name=mention.name,
            status="proposed",
            basis=self._basis(quote),
            **stated,
        )

    def _person(self, mention: Mention, quote: str) -> Person:
        """The record a person mention names. A kinship term is never resolved
        to a standing record — the alias could be the wrong relative — but two
        documents mentioning the same "Gran" share ONE proposed record."""
        return self._matched_or_minted(
            mention,
            Person,
            "p",
            quote,
            relation=f"Mentioned in {self._item.title or self._item.id}",
        )

    def _place(self, mention: Mention, quote: str) -> Place:
        """The record a place mention names: the model's match, a standing
        place named the same, or a proposed record minted for the review."""
        return self._matched_or_minted(
            mention,
            Place,
            "pl",
            quote,
            note=f"Mentioned in {self._item.title or self._item.id} — location unknown.",
        )

    def _matched(self, mention: Mention) -> Person | Place | None:
        """The standing record a mention already names — the model's match
        when it holds, else the record named the same. A bare kinship term
        resolves to nothing, and neither does a name the archive lacks."""
        if mention.kind == "person" and mention.is_kinship_term():
            return None
        if mention.match:
            matched = (
                self._knowledge.person(mention.match)
                if mention.kind == "person"
                else self._knowledge.place(mention.match)
            )
            if matched is not None:
                return matched
        if mention.kind == "person":
            return self._knowledge.person_named(mention.name)
        return self._knowledge.place_named(mention.name)

    def _basis(self, quote: str) -> dict[str, str]:
        """The proposal's evidence — the document's own sentence naming the
        mention, its name and its date. The quote is selected from the text
        (never the model's note), so a paraphrase cannot become evidence."""
        return DecisionBasis(text=quote, by="the document", when=self._item.date).to_dict()

    def _unique_id(self, prefix: str, slug: str) -> str:
        """The next free id for the slug — the id is minted once and never
        changes."""
        candidate = f"{prefix}-{slug}"
        if candidate not in self._used:
            self._used.add(candidate)
            return candidate
        n = 2
        while f"{candidate}-{n}" in self._used:
            n += 1
        unique = f"{candidate}-{n}"
        self._used.add(unique)
        return unique


# lucidlint: ignore record-shape the model's parsed JSON entries
def _entries(parsed: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """One list of the model's answer, each entry carrying its kind — the
    list's key is what makes an entry a person or a place."""
    raw = parsed.get(key)
    if not isinstance(raw, list):
        return []
    kind = "person" if key == "people" else "place"
    return [{"kind": kind, **entry} for entry in raw if isinstance(entry, dict)]


def _slug(name: str) -> str:
    """An id fragment from a name — lowercase letters, digits and hyphens."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:40] or "new"
