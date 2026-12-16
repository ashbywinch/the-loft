"""Editing an existing item while preserving its unchanged content and assets.

A remote story save or identity decision changes one part of an item; every
other content blob and asset catalog record stays as it is. The edit is one
superseding item event inside the caller's change, version-guarded by the
item row's own version.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from loft.live.errors import Conflict, NotFound, StaleVersion
from loft.live.item_row import AssetRecord, ItemContent, ItemRow, ItemState
from loft.live.items import ContentInput, Item, item_payload
from loft.live.person_row import RowPosition


class ItemEditor:
    """The item edit seam: one superseding version, preserved children."""

    def __init__(self, change: Any) -> None:
        self.change: Any = change

    def edit(
        self,
        item: Item,
        *,
        base: int,
        content: tuple[ContentInput, ...] = (),
        new_asset_files: dict[str, bytes] | None = None,
    ) -> Item:
        """Supersede the item at ``base`` with optional new content and asset bytes."""
        items = self.change.items
        current = items.get(item.id)
        if current is None:
            raise NotFound(f"no item {item.id}")
        if current.version != base:
            raise StaleVersion(current=current, base=base)
        version = base + 1
        sidecar = Item.from_dict(item.to_dict())
        catalog = self._catalog(sidecar, new_asset_files)
        contents_map: dict[str, ItemContent] = {row.kind: row for row in items.contents(sidecar.id)}
        for supplied in content:
            sha = self.change.content.put(supplied.data, mime="text/plain")
            contents_map[supplied.kind] = ItemContent(kind=supplied.kind, sha256=sha, trust=supplied.trust)
        final_contents = tuple(contents_map.values())
        payload = item_payload(sidecar, final_contents, tuple(catalog))
        event = self.change.append(
            entity_kind="item",
            entity_id=sidecar.id,
            event_type="superseded",
            entity_version=version,
            payload=payload,
        )
        positioned = tuple(replace(record, event_seq=event["seq"]) for record in catalog)
        saved = replace(sidecar, version=version)
        items.projection.write(
            ItemState(
                item=saved,
                position=RowPosition(
                    version=version,
                    event_no=event["event_no"],
                    event_seq=event["seq"],
                    updated_at=event["recorded_at"],
                ),
                refs=ItemRow.refs(sidecar),
                assets=ItemRow.assets(sidecar, positioned),
                contents=final_contents,
                catalog=positioned,
            ),
            base=base,
        )
        return saved

    def _catalog(self, sidecar: Item, new_asset_files: dict[str, bytes] | None) -> list[AssetRecord]:
        items = self.change.items
        existing: dict[str, AssetRecord] = {}
        for link in items.assets(sidecar.id):
            record = items.asset(link.asset_id)
            if record is not None:
                existing[record.asset_id] = record
        catalog: list[AssetRecord] = []
        for asset in sidecar.assets:
            asset_id = ItemRow.asset_id(sidecar.id, asset.file)
            supplied = (new_asset_files or {}).get(asset.file)
            if supplied is not None:
                catalog.append(ItemRow.catalog_entry(sidecar.id, asset, supplied, 0))
            elif asset_id in existing:
                catalog.append(existing[asset_id])
            else:
                raise Conflict(f"item {sidecar.id} has no bytes for asset {asset.file}")
        return catalog
