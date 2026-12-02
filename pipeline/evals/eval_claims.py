"""Eval for the review's claim walk — one real identification read through
the identity-first walk.

Not part of `make test`: this needs the model. Run with
`make eval ARGS="-k claim_walk"` (or `pytest -m eval_claims`).

The cases cover the walk the identification surface drives (INGEST-PLAN
slice 1):
- identity is asked first, the document's own sentence beside it;
- the disposition is offered only after identity is answered, with the quote;
- an unresolved identity still reaches the disposition question;
- every claim's evidence is the document's own line, never the model's note;
- a routing header counts as the evidence when the subject is named only
  there ("From: Aria & Jack Barlow").

One read runs once and the conditions share it (evals run once; a red
condition is fixed in the prompt or the text seam, never re-sampled).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import ClassVar

from pipeline.identification import Identification as Reading
from pipeline.identify import DocumentClaims, DocumentRecords, identify
from pipeline.model.ai_client import AIClient
from tools.claims import ClaimQueue
from tools.claims import Identification as IdentityAnswer
from tools.memory import Knowledge
from tools.records import Item


class WalkFixtures:
    """The eval's one document, its letter, and the knowledge the pass reads."""

    # A fictional letter (the Barlow family), naming Aria and Jack in the
    # routing header, Meg in the salutation, a place and three more people in
    # the body — and carrying a page marker between its two pages.
    LETTER: ClassVar[str] = (
        "From: Aria & Jack Barlow\n"
        "To: Meg Barlow\n"
        "\n"
        "My dear Meg,\n"
        "\n"
        "We came down to Mallowfield again this summer — Nora drove us over. Jack has\n"
        "been mending the clock in the village hall, and Mrs Quinn asked after Lily.\n"
        "— page 2 —\n"
        "Lily starts at the village school in September, and Pip is already there.\n"
        "\n"
        "Your loving mother,\n"
        "Aria"
    )
    ITEM: ClassVar[Item] = Item.from_dict(
        # lucidlint: ignore record-shape the eval's item wire — Item.from_dict owns the record
        {
            "id": "doc-1971-05-01",
            "type": "document",
            "title": "A letter from Aria",
            "date": "1971-05-01",
            "date_precision": "exact",
            "status": "catalogued",
            "assets": [],
            "people": [],
            "places": [],
            "themes": [],
        }
    )
    KNOWLEDGE: ClassVar[Knowledge] = Knowledge(people=(), places=())
    # the names the letter's own lines make unmistakable
    NAMES: ClassVar[tuple[str, ...]] = ("Aria", "Jack", "Mallowfield")


def run_walk(client: AIClient) -> WalkRun:
    """Run the document's identification pass ONCE and build the review's
    queue from its answer; the condition tests share the run."""
    identification = identify(
        client,
        item=WalkFixtures.ITEM,
        text=WalkFixtures.LETTER,
        knowledge=WalkFixtures.KNOWLEDGE,
    )
    item = replace(
        WalkFixtures.ITEM,
        raw={
            **WalkFixtures.ITEM.raw,
            "people": [ref.to_dict() for ref in identification.people_refs()],
            "places": [ref.to_dict() for ref in identification.place_refs()],
        },
    )
    queue = DocumentClaims(
        item=item,
        records=DocumentRecords(people=identification.people, places=identification.places),
        text=WalkFixtures.LETTER,
    ).read()
    return WalkRun(identification=identification, queue=queue)


@dataclass(frozen=True)
class WalkRun:
    """One read's claims — the output every condition verifies."""

    identification: Reading
    queue: ClaimQueue

    @classmethod
    def conditions(cls) -> tuple[tuple[str, Callable[[WalkRun], str | None]], ...]:
        """Every condition, in the order the condition tests run them."""
        return (
            ("identity first", WalkRun.identity_first),
            ("disposition after identity", WalkRun.disposition_after_identity),
            ("the unresolved path reaches disposition", WalkRun.unresolved_reaches_disposition),
            ("the evidence is the document's own line", WalkRun.the_quote),
            ("the AI note is never evidence", WalkRun.the_ai_note_demoted),
            ("the routing header is the evidence", WalkRun.the_header_evidence),
            ("every mentioned name is claimed", WalkRun.every_name_claimed),
        )

    def transcript(self) -> str:
        """The letter and every claim's questions — a failure's evidence
        without running the read again."""
        claims = "\n".join(
            f"- {claim.subject_name}: identity={claim.questions().identity!r}; "
            f"disposition={claim.questions().disposition!r}"
            for claim in self.queue.claims
        )
        return f"The letter:\n{WalkFixtures.LETTER}\n\nThe claims ({len(self.queue.claims)}):\n{claims}"

    def identity_first(self) -> str | None:
        first = self.queue.current
        if first is None:
            return "the read produced no claims"
        question = first.next_question() or ""
        if first.phase != "identity":
            return f"the first claim starts at {first.phase!r}, not identity — {question!r}"
        if not question.startswith(("Who is ", "What is ")):
            return f"the first question is not the identity question: {question!r}"
        if first.subject_name not in question:
            return f"the identity question never names its subject ({first.subject_name!r}): {question!r}"
        return None

    def disposition_after_identity(self) -> str | None:
        for claim in self.queue.claims:
            answered = claim.answered(IdentityAnswer(kind="unresolved"))
            question = answered.next_question() or ""
            if not question.startswith("Should "):
                return f"{claim.subject_name}: disposition was not offered after identity — {question!r}"
            if claim.source.quote and claim.source.quote not in question:
                return f"{claim.subject_name}: the disposition question drops the evidence — {question!r}"
            if question == claim.questions().identity:
                return f"{claim.subject_name}: the identity question was asked again — {question!r}"
        return None

    def unresolved_reaches_disposition(self) -> str | None:
        first = self.queue.current
        if first is None:
            return "the read produced no claims"
        answered = first.answered(IdentityAnswer(kind="unresolved"))
        if answered.phase != "disposition":
            return f"an unresolved identity did not reach disposition: phase is {answered.phase!r}"
        return None

    def the_quote(self) -> str | None:
        document = _document_text(WalkFixtures.LETTER)
        for claim in self.queue.claims:
            quote = claim.source.quote
            if not quote:
                return f"{claim.subject_name} has no evidence — the walk would assert a claim without a quote"
            if quote not in document:
                return f"{claim.subject_name}: the evidence is not the letter's words: {quote!r}"
            if not _named(quote, claim.subject_name):
                return f"{claim.subject_name}: the evidence does not name the subject: {quote!r}"
        return None

    def the_ai_note_demoted(self) -> str | None:
        """Every proposal's basis is a verbatim line of the letter — the
        model's own phrasing is never evidence."""
        document = _document_text(WalkFixtures.LETTER)
        for record in (*self.identification.people, *self.identification.places):
            text = str((record.basis or {}).get("text", ""))
            if not text:
                return f"{record.name} was proposed without evidence"
            if text not in document:
                return f"{record.name}: the proposal's evidence is not the letter's own words: {text!r}"
        return None

    def the_header_evidence(self) -> str | None:
        aria = next((claim for claim in self.queue.claims if _named(claim.subject_name, "Aria")), None)
        if aria is None:
            return f"the letter's writer is not claimed — subjects: {[c.subject_name for c in self.queue.claims]}"
        if not aria.source.quote.startswith("From:"):
            return f"Aria is named only in the routing header; the evidence is {aria.source.quote!r}"
        return None

    def every_name_claimed(self) -> str | None:
        subjects = [claim.subject_name for claim in self.queue.claims]
        missing = [name for name in WalkFixtures.NAMES if not any(_named(subject, name) for subject in subjects)]
        if missing:
            return f"the walk lost a mentioned name: {missing} — subjects: {subjects}"
        return None


def _named(text: str, name: str) -> bool:
    """Does *text* name *name* — the full name or its first word?"""
    first = name.split()[0] if name.split() else name
    return name.casefold() in text.casefold() or first.casefold() in text.casefold()


def _document_text(text: str) -> str:
    """The document's text with its line breaks flattened — the form a quote
    takes once a hard-wrapped line is joined."""
    return " ".join(text.split())
