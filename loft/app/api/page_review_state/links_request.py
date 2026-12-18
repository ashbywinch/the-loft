"""The links request body."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from loft.app.api.page_review_state.link_placement import LinkPlacement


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
