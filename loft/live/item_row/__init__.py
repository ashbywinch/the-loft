"""The item projection's row mapping — the domain type owns no SQL.

TECHSPEC/05 §18.4: the item's scalar fields become columns, the small nested
structures JSON columns, its refs/assets/content child rows, and the shared
version/event columns carry its position in the log. The content bytes live
in the content store; `item_content` holds the sha and the trust."""

from __future__ import annotations

from loft.live.item_row.asset_record import AssetRecord
from loft.live.item_row.item_asset import ItemAsset
from loft.live.item_row.item_content import ItemContent
from loft.live.item_row.item_projection import ItemProjection
from loft.live.item_row.item_ref import ItemRef
from loft.live.item_row.item_row import ItemRow
from loft.live.item_row.item_state import ItemState
from loft.live.item_row.json_value import json_value

__all__ = [
    "json_value",
    "ItemRef",
    "ItemAsset",
    "AssetRecord",
    "ItemContent",
    "ItemRow",
    "ItemState",
    "ItemProjection",
]
