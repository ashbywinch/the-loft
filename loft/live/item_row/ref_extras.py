"""RefExtras — the sidecar ref fields beyond id, status and date."""

from __future__ import annotations

from collections.abc import MutableMapping
from dataclasses import dataclass
from typing import Any

from loft.records.records import Item


@dataclass(frozen=True)
class RefExtras:
    """The extra ref data the item projection keeps in its row's extra_json.

    A sidecar ref may carry fields beyond the ``Ref`` record — the per-place
    ``people`` list is the product's presence attribution. The table's ref
    rows keep the Ref columns; these fields travel beside them so the
    projection's read returns the same ref shape the file archive wrote."""

    by_kind: dict[str, dict[str, dict[str, Any]]]

    @classmethod
    def of(cls, item: Item) -> RefExtras:
        """The extras carried by *item*'s sidecar refs."""
        out: dict[str, dict[str, dict[str, Any]]] = {}
        for plural in ("people", "places", "orgs", "themes", "items"):
            extras: dict[str, dict[str, Any]] = {}
            for entry in item.raw.get(plural) or []:
                if not isinstance(entry, dict):
                    continue
                ref_id = str(entry.get("id", "")).strip()
                extra = {
                    key: value
                    for key, value in entry.items()
                    if key not in ("id", "status", "date") and value not in (None, "", [], {})
                }
                if ref_id and extra:
                    extras[ref_id] = extra
            if extras:
                out[plural] = extras
        return cls(out)

    @classmethod
    def from_dict(cls, raw: Any) -> RefExtras:
        """Read the stored extras; an empty/absent value is no extras."""
        if not isinstance(raw, dict):
            return cls({})
        out: dict[str, dict[str, dict[str, Any]]] = {}
        for plural, by_id in raw.items():
            if not isinstance(by_id, dict):
                continue
            refs = {str(ref_id): dict(extra) for ref_id, extra in by_id.items() if isinstance(extra, dict) and extra}
            if refs:
                out[str(plural)] = refs
        return cls(out)

    def to_dict(self) -> dict[str, dict[str, dict[str, Any]]]:
        return {
            plural: {ref_id: dict(extra) for ref_id, extra in by_id.items()} for plural, by_id in self.by_kind.items()
        }

    def add_to(self, plural: str, ref_id: str, entry: MutableMapping[str, Any]) -> None:
        """Copy one ref's extras into the row-mapping entry."""
        entry.update(self.by_kind.get(plural, {}).get(ref_id, {}))

    def __bool__(self) -> bool:
        return bool(self.by_kind)
