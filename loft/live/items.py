"""The items collection — the repository both the store and a change expose.

TECHSPEC/08 §19.4: `store.items` reads current state; `change.items` writes
inside the change. One item is one aggregate: its event carries the sidecar,
the content shas and the asset catalog entries, and the projection writes the
item row plus its refs, assets and content in the same transaction.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from loft.live import item_row
from loft.live.content import ContentStore
from loft.live.errors import Conflict, NotFound, StaleVersion
from loft.live.item_row import AssetRecord, ItemAsset, ItemContent, ItemProjection, ItemRef, ItemRow, ItemState
from loft.live.person_row import RowPosition
from loft.live.repository import Repository
from loft.live.tables import ItemsTable
from tools.records import Item, split_content

if TYPE_CHECKING:
    from loft.live.change import Change


@dataclass(frozen=True)
class ContentInput:
    """One primary-content blob a save supplies: its kind, bytes and trust."""

    kind: str
    data: bytes
    trust: str


# lucidlint: ignore latent-class one item aggregate's read, save and edit halves; the repository owns the family
class Items(Repository[Item]):
    """The item collection: read through the store, write through a change."""

    PROJECTION = ItemProjection
    KIND = "item"

    def __init__(self, connection: sqlite3.Connection, content: ContentStore, change: Change | None = None) -> None:
        self.content_store: ContentStore = content
        super().__init__(connection, change)

    # -- reads -------------------------------------------------------------

    def all(self) -> tuple[Item, ...]:
        return tuple(self.require(item_id) for item_id in ItemsTable(self.connection).ids())

    def refs(self, item_id: str) -> tuple[ItemRef, ...]:
        return self.projection.refs(item_id)

    def assets(self, item_id: str) -> tuple[ItemAsset, ...]:
        return self.projection.assets(item_id)

    def asset(self, asset_id: str) -> AssetRecord | None:
        return self.projection.asset(asset_id)

    def contents(self, item_id: str) -> tuple[ItemContent, ...]:
        return self.projection.contents(item_id)

    def content_sha(self, item_id: str, kind: str) -> str | None:
        for content in self.contents(item_id):
            if content.kind == kind:
                return content.sha256
        return None

    def content(self, item_id: str, kind: str) -> bytes | None:
        sha = self.content_sha(item_id, kind)
        return None if sha is None else self.content_store.get(sha)

    # -- writes ------------------------------------------------------------

    def save(
        self,
        item: Item,
        *,
        base: int | None = None,
        content: tuple[ContentInput, ...] = (),
        files: dict[str, bytes] | None = None,
    ) -> Item:
        """Write a create (base None) or a supersede, version-checked.

        `files` supplies the bytes of every asset the sidecar lists; `content`
        supplies primary text the sidecar no longer carries. An inline
        `story`/`transcription` field is split out first (the write seam's
        rule), so the sidecar keeps metadata only.
        """
        if self.change is None:
            raise Conflict("items.save needs a change")
        split = split_content(item)
        sidecar = split.sidecar
        current = self.get(sidecar.id)
        if base is None:
            if current is not None:
                raise Conflict(f"item {sidecar.id} exists")
            event_type = "deleted" if sidecar.status == "deleted" else "created"
            version = 1
        else:
            if current is None:
                raise NotFound(f"no item {sidecar.id}")
            if current.version != base:
                raise StaleVersion(current=current, base=base)
            event_type = "deleted" if sidecar.status == "deleted" else "superseded"
            version = base + 1
        contents = self._content_rows(sidecar, split.content, content)
        supplied = files or {}
        catalog: list[AssetRecord] = []
        for asset in sidecar.assets:
            data = supplied.get(asset.file)
            if data is None:
                raise Conflict(f"item {sidecar.id} has no bytes for asset {asset.file}")
            catalog.append(item_row.ItemRow.catalog_entry(sidecar.id, asset, data, 0))
        payload = item_payload(sidecar, contents, tuple(catalog))
        event = self.change.append(
            entity_kind="item",
            entity_id=sidecar.id,
            event_type=event_type,
            entity_version=version,
            payload=payload,
        )
        positioned = tuple(replace(record, event_seq=event["seq"]) for record in catalog)
        saved = replace(sidecar, version=version)
        self.projection.write(
            ItemState(
                item=saved,
                position=RowPosition(
                    version=version,
                    event_no=event["event_no"],
                    event_seq=event["seq"],
                    updated_at=event["recorded_at"],
                ),
                refs=item_row.ItemRow.refs(sidecar),
                assets=item_row.ItemRow.assets(sidecar, positioned),
                contents=contents,
                catalog=positioned,
            ),
            base=base,
        )
        return saved

    def edit(
        self,
        item: Item,
        *,
        base: int,
        content: tuple[ContentInput, ...] = (),
        new_asset_files: dict[str, bytes] | None = None,
    ) -> Item:
        """Supersede an item while preserving its unchanged content and assets.

        A remote story save or identity decision changes one part of the item;
        every other content blob and asset catalog record stays as it is. The
        version guard is the row's own version."""
        if self.change is None:
            raise Conflict("items.edit needs a change")
        current = self.get(item.id)
        if current is None:
            raise NotFound(f"no item {item.id}")
        if current.version != base:
            raise StaleVersion(current=current, base=base)
        version = base + 1
        sidecar = Item.from_dict(item.to_dict())
        # the existing catalog record supplies the bytes of an unchanged asset;
        # a changed content asset names its new file in new_asset_files
        existing_catalog: dict[str, AssetRecord] = {}
        for link in self.assets(sidecar.id):
            record = self.asset(link.asset_id)
            if record is not None:
                existing_catalog[record.asset_id] = record
        catalog: list[AssetRecord] = []
        for asset in sidecar.assets:
            asset_id = ItemRow.asset_id(sidecar.id, asset.file)
            supplied = (new_asset_files or {}).get(asset.file)
            if supplied is not None:
                catalog.append(ItemRow.catalog_entry(sidecar.id, asset, supplied, 0))
            elif asset_id in existing_catalog:
                catalog.append(existing_catalog[asset_id])
            else:
                raise Conflict(f"item {sidecar.id} has no bytes for asset {asset.file}")
        contents_map: dict[str, ItemContent] = {row.kind: row for row in self.contents(sidecar.id)}
        for supplied_content in content:
            sha = self.content_store.put(supplied_content.data, mime="text/plain")
            contents_map[supplied_content.kind] = ItemContent(
                kind=supplied_content.kind, sha256=sha, trust=supplied_content.trust
            )
        final_contents = tuple(contents_map.values())
        payload = item_payload(sidecar, final_contents, tuple(catalog))
        event = self.change.append(
            entity_kind="item",
            entity_id=sidecar.id,
            event_type="superseded",
            entity_version=version,
            payload=payload,
        )
        positioned_catalog = tuple(replace(record, event_seq=event["seq"]) for record in catalog)
        saved = replace(sidecar, version=version)
        self.projection.write(
            ItemState(
                item=saved,
                position=RowPosition(
                    version=version,
                    event_no=event["event_no"],
                    event_seq=event["seq"],
                    updated_at=event["recorded_at"],
                ),
                refs=item_row.ItemRow.refs(sidecar),
                assets=item_row.ItemRow.assets(sidecar, positioned_catalog),
                contents=final_contents,
                catalog=positioned_catalog,
            ),
            base=base,
        )
        return saved

    def _content_rows(
        self, item: Item, split: dict[str, str], supplied: tuple[ContentInput, ...]
    ) -> tuple[ItemContent, ...]:
        """Merge the split content with the caller's, put the bytes, return rows."""
        change = self.change
        if change is None:
            raise Conflict("items.save needs a change")
        return build_contents(change.content, item, split, supplied)


def build_contents(
    content_store: Any, item: Item, split: dict[str, str], supplied: tuple[ContentInput, ...]
) -> tuple[ItemContent, ...]:
    """Put every primary-content blob and return its projection rows."""
    inputs: dict[str, ContentInput] = {
        kind: ContentInput(kind=kind, data=text.encode("utf-8"), trust=default_trust(item, kind))
        for kind, text in split.items()
    }
    for supplied_row in supplied:
        inputs[supplied_row.kind] = supplied_row
    out: list[ItemContent] = []
    for kind, entry in inputs.items():
        sha = content_store.put(entry.data, mime="text/plain")
        out.append(ItemContent(kind=kind, sha256=sha, trust=entry.trust))
    return tuple(out)


@dataclass(frozen=True)
class ItemPayload:
    """The item event's payload: the sidecar, its content by kind, its assets."""

    item: Item
    content: dict[str, ItemContent]
    assets: tuple[AssetRecord, ...]

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ItemPayload:
        """The sidecar, its content rows and its asset catalog an event carries."""
        return cls(
            item=Item.from_dict(raw["item"]),
            content={kind: ItemContent.from_dict(kind, entry) for kind, entry in (raw.get("content") or {}).items()},
            assets=tuple(AssetRecord.from_dict(entry) for entry in raw.get("assets") or []),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "item": self.item.to_dict(),
            "content": {kind: row.to_dict() for kind, row in self.content.items()},
            "assets": [record.to_dict() for record in self.assets],
        }


def item_payload(item: Item, contents: tuple[ItemContent, ...], catalog: tuple[AssetRecord, ...]) -> str:
    """The event payload: the sidecar, its content shas and its asset catalog."""
    return json.dumps(
        ItemPayload(item, {row.kind: row for row in contents}, catalog).to_dict(),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def default_trust(item: Item, kind: str) -> str:
    """The old archive's only draft marker is `transcription_status`, plus the
    item's own draft status; everything else was treated as verified."""
    if item.status == "draft":
        return "draft"
    if kind == "transcription" and item.raw.get("transcription_status") == "draft":
        return "draft"
    return "confirmed"
