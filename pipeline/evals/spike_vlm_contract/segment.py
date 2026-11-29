"""Segment."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pipeline.evals.spike_vlm_contract.contract_error import ContractError


@dataclass(frozen=True)
class Segment:
    """One segment of the VLM's answer, judged against the render's numbered
    boxes: the id, the type, the word ids it read, its transcript (None for a
    rule that states none) and the word an injection lands after.

    The class owns the contract's wire record — ``{"id", "type", "word_ids",
    "transcript"?, "injection_point": {"after": <word id>}?}``: ``from_dict``
    reads it and is the whole per-segment contract (every rule both ways),
    ``to_dict`` writes it back.
    """

    VALID_TYPES = ("body", "injection", "marginalia", "rule")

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
            transcript=cls._transcript(segment_id, kind, raw.get("transcript")),
            word_ids=cls._word_ids(segment_id, raw.get("word_ids"), universe),
            injection_after=cls._injection_point(segment_id, kind, raw.get("injection_point"), universe),
        )

    @staticmethod
    def _transcript(segment_id: str, kind: str, raw_transcript: Any) -> str | None:
        """The segment's transcript: a rule may state none (None — the wire omits
        the key); every other type must state a non-empty one."""
        if kind == "rule":
            if raw_transcript is not None and not isinstance(raw_transcript, str):
                raise ContractError(f"{segment_id}: a rule's transcript, when present, is a string")
            return raw_transcript if isinstance(raw_transcript, str) else None
        if not isinstance(raw_transcript, str) or not raw_transcript:
            raise ContractError(f"{segment_id}: missing transcript")
        return raw_transcript

    @staticmethod
    def _word_ids(segment_id: str, raw_ids: Any, universe: int) -> tuple[int, ...]:
        """The word ids a segment read, or a refusal naming what is wrong with
        them: not a list of ints, one outside the render, one twice."""
        if not isinstance(raw_ids, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in raw_ids):
            raise ContractError(f"{segment_id}: word_ids must be a list of ints, got {raw_ids!r}")
        if not all(1 <= v <= universe for v in raw_ids):
            raise ContractError(f"{segment_id}: a word id outside 1..{universe}")
        if len(raw_ids) != len(set(raw_ids)):
            raise ContractError(f"{segment_id}: duplicate word ids {raw_ids!r}")
        return tuple(raw_ids)

    @staticmethod
    def _injection_point(segment_id: str, kind: str, raw_point: Any, universe: int) -> int | None:
        """The injection's required point (the word id the injection lands after),
        or None for non-injections — which FORBID the field outright."""
        if kind == "injection":
            if not isinstance(raw_point, dict):
                raise ContractError(f"{segment_id}: an injection REQUIRES injection_point")
            candidate = raw_point.get("after")
            if not isinstance(candidate, int) or isinstance(candidate, bool) or not 1 <= candidate <= universe:
                raise ContractError(
                    f"{segment_id}: injection_point.after must be a word id in 1..{universe}, got {candidate!r}"
                )
            return candidate
        if raw_point is not None:
            raise ContractError(f"{segment_id}: only an injection may carry injection_point ({raw_point!r})")
        return None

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
