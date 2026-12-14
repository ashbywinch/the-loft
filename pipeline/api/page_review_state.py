"""The review surface's page-state requests and answer.

The reviewer's ticks and placements are the page's own records (C5e-v): the
surface posts one request per change, and the draft payload returns them so a
device switch restores them. The request records validate the wire before the
service sees it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from loft.live.page_row import RowLink


@dataclass(frozen=True)
class ReviewTarget:
    """The page a review-state request names, and the reviewer writing it."""

    page_id: str
    reviewer: str


@dataclass(frozen=True)
class Tick:
    """One reviewer's verdict on one row: the row ordinal and whether it is
    checked."""

    ordinal: int
    checked: bool


@dataclass(frozen=True)
class TicksRequest:
    """The page's ticks for the signed-in reviewer — one request's body."""

    ticks: tuple[Tick, ...]

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> TicksRequest:
        entries = raw.get("ticks")
        if not isinstance(entries, list):
            raise ValueError("ticks must be a list")
        ticks: list[Tick] = []
        for entry in entries:
            if not isinstance(entry, Mapping):
                raise ValueError(f"a tick must be an object: {entry!r}")
            ordinal = entry.get("ordinal")
            if not isinstance(ordinal, int) or isinstance(ordinal, bool) or ordinal < 1:
                raise ValueError(f"a tick must name a row ordinal >= 1: {ordinal!r}")
            checked = entry.get("checked")
            if not isinstance(checked, bool):
                raise ValueError(f"a tick must say whether it is checked: {entry!r}")
            ticks.append(Tick(ordinal=ordinal, checked=checked))
        return cls(ticks=tuple(ticks))


@dataclass(frozen=True)
class LinkPlacement:
    """One insertion link as the surface sends it: the row the phrase sits
    in, its target and character offset, and the reviewer's state."""

    insertion_row: int
    target_row: int | None
    char_offset: int | None
    state: str

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> LinkPlacement:
        insertion = raw.get("insertion_row")
        if not isinstance(insertion, int) or isinstance(insertion, bool) or insertion < 1:
            raise ValueError(f"a link must name an insertion row >= 1: {insertion!r}")
        target = raw.get("target_row")
        if target is not None and (not isinstance(target, int) or isinstance(target, bool) or target < 1):
            raise ValueError(f"a link target must be a row >= 1: {target!r}")
        offset = raw.get("char_offset")
        if offset is not None and (not isinstance(offset, int) or isinstance(offset, bool) or offset < 0):
            raise ValueError(f"a link offset must be a non-negative integer: {offset!r}")
        state = raw.get("state")
        if state not in RowLink.STATES:
            raise ValueError(f"unknown link state: {state!r}")
        return cls(insertion_row=insertion, target_row=target, char_offset=offset, state=str(state))

    def to_row(self, page_id: str) -> RowLink:
        """The store record this link states."""
        return RowLink(
            page_id=page_id,
            insertion_row=self.insertion_row,
            target_row=self.target_row,
            char_offset=self.char_offset,
            state=self.state,
        )


@dataclass(frozen=True)
class LinksRequest:
    """The page's insertion links — one request's body."""

    links: tuple[LinkPlacement, ...]

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> LinksRequest:
        entries = raw.get("links")
        if not isinstance(entries, list):
            raise ValueError("links must be a list")
        links: list[LinkPlacement] = []
        for entry in entries:
            if not isinstance(entry, Mapping):
                raise ValueError(f"a link must be an object: {entry!r}")
            links.append(LinkPlacement.from_dict(entry))
        return cls(links=tuple(links))


@dataclass(frozen=True)
class DocumentReviewState:
    """The review state the drafts payload carries for one document: the
    signed-in reviewer's ticks and the page's insertion links, per page."""

    ticks: dict[str, dict[str, str]]
    links: dict[str, list[dict[str, Any]]]

    def to_dict(self) -> dict[str, Any]:
        return {"ticks": self.ticks, "links": self.links}


@dataclass(frozen=True)
class PageReviewStateAnswer:
    """The review-state route's answer."""

    batch_id: str
    page: str
    ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "batch_id": self.batch_id, "page": self.page}


def tick_states(ticks: TicksRequest) -> tuple[tuple[int, str], ...]:
    """The tick records a ticks request states."""
    return tuple((tick.ordinal, "checked" if tick.checked else "unchecked") for tick in ticks.ticks)
