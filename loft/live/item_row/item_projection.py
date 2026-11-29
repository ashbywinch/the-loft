"""ItemProjection."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from typing import Any

from loft.live.errors import Conflict, StaleVersion
from loft.live.identity_map import date_value
from loft.live.item_row.asset_record import AssetRecord
from loft.live.item_row.item_asset import ItemAsset
from loft.live.item_row.item_content import ItemContent
from loft.live.item_row.item_ref import ItemRef
from loft.live.item_row.item_row import ItemRow
from loft.live.item_row.item_state import ItemState
from loft.live.item_row.json_value import json_value
from tools.dated_fact import DatedFact
from tools.records import Item


class ItemProjection:
    """One connection's item rows: the reader and the guarded writer."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection: sqlite3.Connection = connection

    def current_version(self, item_id: str) -> int | None:
        row = self.connection.execute("SELECT version FROM items WHERE item_id = ?", (item_id,)).fetchone()
        return None if row is None else int(row["version"])

    def get(self, item_id: str) -> Item | None:
        """The item a projection row holds, with its refs and assets, or None."""
        row = self.connection.execute("SELECT * FROM items WHERE item_id = ?", (item_id,)).fetchone()
        if row is None:
            return None
        raw: dict[str, Any] = json.loads(row["extra_json"] or "{}")
        raw["id"] = row["item_id"]
        raw["type"] = row["type"]
        raw["title"] = row["title"]
        raw["status"] = row["status"]
        if row["date"] is not None:
            raw["date"] = row["date"]
        if row["date2"] is not None:
            raw["date2"] = row["date2"]
        if row["date_precision"] is not None:
            raw["date_precision"] = row["date_precision"]
        for field_name in ("source", "description", "provenance", "created"):
            if row[field_name] is not None:
                raw[field_name] = row[field_name]
        if row["sensitive"]:
            raw["sensitive"] = True
        if row["identified"]:
            raw["identified"] = True
        if row["date_mentions_json"] is not None:
            raw["date_mentions"] = json.loads(row["date_mentions_json"])
        refs = self.refs(item_id)
        for plural, kind in ItemRow.REF_KINDS.items():
            matching: list[dict[str, Any]] = []
            for ref in refs:
                if ref.kind != kind:
                    continue
                # lucidlint: ignore record-shape the get row wire; the keys are the table's columns
                entry: dict[str, Any] = {"id": ref.ref_id, "status": ref.status}
                if ref.date is not None:
                    entry["date"] = ref.date.to_dict()
                matching.append(entry)
            if matching:
                raw[plural] = matching
        assets = self.assets(item_id)
        if assets:
            # lucidlint: ignore record-shape the get row wire; the keys are the table's columns
            raw["assets"] = [{"kind": asset.kind, "file": asset.file, "caption": asset.caption} for asset in assets]
        return replace(Item.from_dict(raw), version=row["version"])

    def refs(self, item_id: str) -> tuple[ItemRef, ...]:
        rows = self.connection.execute(
            """SELECT ref_kind, ref_id, status, date, date2, date_precision, basis_json
               FROM item_refs WHERE item_id = ? ORDER BY rowid""",
            (item_id,),
        ).fetchall()
        return tuple(
            ItemRef(
                kind=row["ref_kind"],
                ref_id=row["ref_id"],
                status=row["status"],
                date=(
                    DatedFact.from_dict(
                        {
                            "date": row["date"],
                            "precision": row["date_precision"] or "exact",
                            **({"date2": row["date2"]} if row["date2"] else {}),
                        }
                    )
                    if row["date"]
                    else None
                ),
                basis=json.loads(row["basis_json"]) if row["basis_json"] else None,
            )
            for row in rows
        )

    def assets(self, item_id: str) -> tuple[ItemAsset, ...]:
        rows = self.connection.execute(
            """SELECT edge.asset_id, edge.kind, edge.caption, edge.ordinal, asset.path
               FROM item_assets edge LEFT JOIN assets asset ON asset.asset_id = edge.asset_id
               WHERE edge.item_id = ? ORDER BY edge.ordinal""",
            (item_id,),
        ).fetchall()
        return tuple(
            ItemAsset(
                asset_id=row["asset_id"],
                kind=row["kind"],
                file=(row["path"] or row["asset_id"]).rsplit("/", 1)[-1],
                caption=row["caption"] or "",
                ordinal=row["ordinal"],
            )
            for row in rows
        )

    def contents(self, item_id: str) -> tuple[ItemContent, ...]:
        rows = self.connection.execute(
            "SELECT kind, sha256, trust FROM item_content WHERE item_id = ? ORDER BY rowid",
            (item_id,),
        ).fetchall()
        return tuple(ItemContent(kind=row["kind"], sha256=row["sha256"], trust=row["trust"]) for row in rows)

    def asset(self, asset_id: str) -> AssetRecord | None:
        row = self.connection.execute("SELECT * FROM assets WHERE asset_id = ?", (asset_id,)).fetchone()
        if row is None:
            return None
        return AssetRecord(
            asset_id=row["asset_id"],
            sha256=row["sha256"],
            kind=row["kind"],
            mime=row["mime"],
            size=row["size"],
            path=row["path"],
            derivative_of=row["derivative_of"],
            event_seq=row["event_seq"],
        )

    def write(self, state: ItemState, *, base: int | None) -> None:
        """Upsert the item and replace its child rows; a zero-row upsert is stale."""
        values = ItemRow.to_values(state.item, state.position)
        placeholders = ", ".join("?" for _ in values)
        assignments = ", ".join(f"{column} = excluded.{column}" for column in ItemRow.COLUMNS if column != "item_id")
        cursor = self.connection.execute(
            f"""INSERT INTO items ({", ".join(ItemRow.COLUMNS)}) VALUES ({placeholders})
                ON CONFLICT (item_id) DO UPDATE SET {assignments}
                WHERE items.version IS ?""",
            (*values, base),
        )
        if cursor.rowcount == 0:
            raise StaleVersion(current=self.get(state.item.id), base=base)
        self._write_catalog(state.catalog)
        self._write_refs(state.item.id, state.refs, state.position.event_seq)
        self._write_assets(state.item.id, state.assets)
        self._write_contents(state.item.id, state.contents)

    def _write_catalog(self, catalog: tuple[AssetRecord, ...]) -> None:
        for record in catalog:
            existing = self.connection.execute(
                "SELECT sha256, kind, mime, size, path FROM assets WHERE asset_id = ?",
                (record.asset_id,),
            ).fetchone()
            if existing is not None:
                stored = (existing["sha256"], existing["kind"], existing["mime"], existing["size"], existing["path"])
                wanted = (record.sha256, record.kind, record.mime, record.size, record.path)
                if stored != wanted:
                    raise Conflict(f"asset {record.asset_id} exists with different bytes")
                continue
            self.connection.execute(
                """INSERT INTO assets (asset_id, sha256, kind, mime, size, path, derivative_of, event_seq)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    record.asset_id,
                    record.sha256,
                    record.kind,
                    record.mime,
                    record.size,
                    record.path,
                    record.derivative_of,
                    record.event_seq,
                ),
            )

    def _write_refs(self, item_id: str, refs: tuple[ItemRef, ...], event_seq: int) -> None:
        self.connection.execute("DELETE FROM item_refs WHERE item_id = ?", (item_id,))
        for ref in refs:
            date = ref.date
            self.connection.execute(
                """INSERT INTO item_refs (item_id, ref_kind, ref_id, status, date_json, date, date2,
                                          date_precision, basis_json, event_seq)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    item_id,
                    ref.kind,
                    ref.ref_id,
                    ref.status,
                    json_value(date_value(date.date, date.precision, date.date2).to_dict()) if date else None,
                    date.date if date else None,
                    date.date2 if date and date.date2 else None,
                    date.precision if date else None,
                    json_value(ref.basis),
                    event_seq,
                ),
            )

    def _write_assets(self, item_id: str, assets: tuple[ItemAsset, ...]) -> None:
        self.connection.execute("DELETE FROM item_assets WHERE item_id = ?", (item_id,))
        for asset in assets:
            self.connection.execute(
                """INSERT INTO item_assets (item_id, asset_id, kind, caption, ordinal)
                   VALUES (?, ?, ?, ?, ?)""",
                (item_id, asset.asset_id, asset.kind, asset.caption, asset.ordinal),
            )

    def _write_contents(self, item_id: str, contents: tuple[ItemContent, ...]) -> None:
        self.connection.execute("DELETE FROM item_content WHERE item_id = ?", (item_id,))
        for content in contents:
            self.connection.execute(
                "INSERT INTO item_content (item_id, kind, sha256, trust) VALUES (?, ?, ?, ?)",
                (item_id, content.kind, content.sha256, content.trust),
            )
