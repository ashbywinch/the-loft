"""Segment."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pipeline.evals.spike_vlm_contract.contract_error import ContractError
from pipeline.evals.spike_vlm_contract.injection_point import injection_point
from pipeline.evals.spike_vlm_contract.transcript import transcript
from pipeline.evals.spike_vlm_contract.word_ids import word_ids


@dataclass(frozen=True)
class Segment:
    VALID_TYPES = ("body", "injection", "marginalia", "rule")

    """One segment of the VLM's answer, judged against the render's numbered
    boxes: the id, the type, the word ids it read, its transcript (None for a
    rule that states none) and the word an injection lands after.

    The class owns the contract's wire record — ``{"id", "type", "word_ids",
    "transcript"?, "injection_point": {"after": <word id>}?}``: ``from_dict``
    reads it and is the whole per-segment contract (every rule both ways),
    ``to_dict`` writes it back.
    """

    id: str
    type: str
    transcript: str | None
    word_ids: tuple[int, ...]
    injection_after: int | None

    @classmethod
    def from_dict(cls, raw: dict[str, Any], universe: int) -> Segment:
        """One wire record as a segment, or a loud refusal naming what is wrong
        with it. ``universe`` is the render's word count: the id space every
        word id and every injection point must land in."""
        segment_id = raw.get("id")
        if not isinstance(segment_id, str) or not segment_id:
            raise ContractError(f"a segment has no id: {raw!r}")
        kind = raw.get("type")
        if kind not in Segment.VALID_TYPES:
            raise ContractError(f"{segment_id}: unknown type {kind!r} (not {Segment.VALID_TYPES})")
        return cls(
            id=segment_id,
            type=kind,
            transcript=transcript(segment_id, kind, raw.get("transcript")),
            word_ids=word_ids(segment_id, raw.get("word_ids"), universe),
            injection_after=injection_point(segment_id, kind, raw.get("injection_point"), universe),
        )

    def to_dict(self) -> dict[str, Any]:
        """The segment as the contract's wire record — the keys the model sent,
        and only those."""
        out: dict[str, Any] = {"id": self.id, "type": self.type}
        if self.transcript is not None:
            out["transcript"] = self.transcript
        out["word_ids"] = list(self.word_ids)
        if self.injection_after is not None:
            out["injection_point"] = {"after": self.injection_after}
        return out
