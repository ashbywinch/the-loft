"""ItemRow."""

from __future__ import annotations

import hashlib
import json
import mimetypes
from typing import Any, ClassVar

from loft.live.errors import Conflict
from loft.live.identity_map import Disposition, date_value, disposition_of
from loft.live.item_row.asset_record import AssetRecord
from loft.live.item_row.item_asset import ItemAsset
from loft.live.item_row.item_ref import ItemRef
from loft.live.person_row import RowPosition
from tools.asset import Asset
from tools.records import Item
from tools.ref import Ref


class ItemRow:
    """The item rows: the item, its refs, its assets and its content."""

    @staticmethod
    def json_value(value: Any) -> str | None:
        """The JSON column text for a value, or None when it has no value."""
        return None if value is None else json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    REF_KINDS: ClassVar[dict[str, str]] = {
        "people": "person",
        "places": "place",
        "orgs": "org",
        "themes": "theme",
        "items": "item",
    }

    REF_ACCESSORS: ClassVar[dict[str, str]] = {
        "people": "people_refs",
        "places": "place_refs",
        "orgs": "org_refs",
        "themes": "theme_refs",
        "items": "item_refs",
    }

    MAPPED: ClassVar[frozenset[str]] = frozenset(
        {
            "id",
            "type",
            "title",
            "date",
            "date2",
            "date_precision",
            "status",
            "source",
            "description",
            "provenance",
            "sensitive",
            "created",
            "identified",
            "date_mentions",
            "people",
            "places",
            "orgs",
            "themes",
            "items",
            "assets",
            "supersedes",
        }
    )

    COLUMNS: ClassVar[tuple[str, ...]] = (
        "item_id",
        "type",
        "title",
        "date_json",
        "date",
        "date2",
        "date_precision",
        "status",
        "source",
        "description",
        "provenance",
        "sensitive",
        "created",
        "identified",
        "date_mentions_json",
        "extra_json",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )

    @classmethod
    def asset_id(cls, item_id: str, file: str) -> str:
        """The asset's stable id — its item and its file name, never a sha."""
        return f"{item_id}/{file}"

    @classmethod
    def asset_path(cls, item_id: str, file: str) -> str:
        """Where the bytes are today: the archive-relative item folder. The
        exporter re-homes them in A8; the import records where it read them."""
        return f"assets/{item_id}/{file}"

    @classmethod
    def to_values(cls, item: Item, position: RowPosition) -> tuple[Any, ...]:
        """The column values for one item row, in `items`' column order."""
        raw = item.raw
        date = item.date
        precision = item.date_precision
        date_json = ItemRow.json_value(date_value(date, precision, raw.get("date2")).to_dict()) if date else None
        extra = {key: value for key, value in raw.items() if key not in cls.MAPPED}
        mentions = raw.get("date_mentions")
        return (
            item.id,
            item.type,
            item.title,
            date_json,
            date or None,
            str(raw.get("date2") or "") or None,
            precision or None,
            item.status,
            str(raw.get("source") or "") or None,
            str(raw.get("description") or "") or None,
            str(raw.get("provenance") or "") or None,
            1 if item.sensitive else 0,
            str(raw.get("created") or "") or None,
            1 if item.identified else 0,
            ItemRow.json_value(mentions) if mentions else None,
            ItemRow.json_value(extra) if extra else None,
            position.version,
            position.event_no,
            position.event_seq,
            position.updated_at,
        )

    @classmethod
    def refs(cls, item: Item) -> tuple[ItemRef, ...]:
        """The item's links, mapped to the disposition + basis and deduped by
        id — the projection's key is (item, kind, id), so a repeated link is
        the same link."""
        out: list[ItemRef] = []
        for plural, kind in cls.REF_KINDS.items():
            seen: set[str] = set()
            for ref in getattr(item, cls.REF_ACCESSORS[plural]):
                if ref.id in seen:
                    continue
                seen.add(ref.id)
                disposition = _disposition(ref)
                out.append(
                    ItemRef(
                        kind=kind,
                        ref_id=ref.id,
                        status=disposition.decision,
                        date=ref.date,
                        basis=disposition.basis,
                    )
                )
        return tuple(out)

    @classmethod
    def assets(cls, item: Item, catalog: tuple[AssetRecord, ...]) -> tuple[ItemAsset, ...]:
        """The item's asset edges, in sidecar order; every one has a catalog row."""
        by_file = {record.asset_id: record for record in catalog}
        out: list[ItemAsset] = []
        for ordinal, asset in enumerate(item.assets):
            asset_id = cls.asset_id(item.id, asset.file)
            if asset_id not in by_file:
                raise Conflict(f"item {item.id} has no asset catalog row for {asset.file}")
            out.append(
                ItemAsset(asset_id=asset_id, kind=asset.kind, file=asset.file, caption=asset.caption, ordinal=ordinal)
            )
        return tuple(out)

    @classmethod
    def catalog_entry(cls, item_id: str, asset: Asset, data: bytes, event_seq: int) -> AssetRecord:
        """The catalog row for one sidecar asset, computed from its bytes."""
        mime = mimetypes.guess_type(asset.file)[0] or "application/octet-stream"
        return AssetRecord(
            asset_id=cls.asset_id(item_id, asset.file),
            sha256=hashlib.sha256(data).hexdigest(),
            kind=asset.kind,
            mime=mime,
            size=len(data),
            path=cls.asset_path(item_id, asset.file),
            event_seq=event_seq,
        )


def _disposition(ref: Ref) -> Disposition:
    """The ref's old status as the live disposition + basis (the A3 mapping)."""
    return disposition_of(ref.status)
