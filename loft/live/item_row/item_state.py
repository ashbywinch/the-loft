"""ItemState."""

from __future__ import annotations

from dataclasses import dataclass

from loft.live.item_row.asset_record import AssetRecord
from loft.live.item_row.item_asset import ItemAsset
from loft.live.item_row.item_content import ItemContent
from loft.live.item_row.item_ref import ItemRef
from loft.live.person_row import RowPosition
from loft.records.records import Item


@dataclass(frozen=True)
class ItemState:
    """One item row and its child rows — the aggregate the projection writes."""

    item: Item
    position: RowPosition
    refs: tuple[ItemRef, ...]
    assets: tuple[ItemAsset, ...]
    contents: tuple[ItemContent, ...]
    catalog: tuple[AssetRecord, ...]
