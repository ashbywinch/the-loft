"""The item commands: story save and the identity decision on a mention."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, ClassVar

from loft.live.errors import Conflict, NotFound, StaleVersion
from loft.live.identity_map import BasisKinds, basis_after, renders_estimated
from loft.live.item_editor import ItemEditor
from loft.live.items import ContentInput, default_trust
from loft.live.outbox.command_request import CommandRequest
from loft.live.review_map import MappedBasis
from loft.records.asset import Asset
from loft.records.records import Item, Person, Place
from loft.records.ref import Ref

BASIS_KINDS = frozenset({"document", "knowledge", "recollection", "inference"})
CONFIDENCES = frozenset({"certain", "probable", "possible"})


class ItemCommands:
    """Apply one item command inside its change."""

    REF_KEYS: ClassVar[tuple[tuple[str, str], ...]] = (
        ("people", "person"),
        ("places", "place"),
        ("orgs", "org"),
        ("themes", "theme"),
        ("items", "item"),
    )

    def __init__(self, change: Any, request: CommandRequest) -> None:
        self.change: Any = change
        self.request: CommandRequest = request

    def run(self) -> None:
        if self.request.kind == "item.story":
            self.story()
        elif self.request.kind == "identity.decide":
            self.identity_decide()
        elif self.request.kind == "item.identify":
            self.identify()
        else:
            raise ValueError(f"unknown item command kind: {self.request.kind!r}")

    def story(self) -> None:
        text = self.request.payload.get("text")
        if not isinstance(text, str):
            raise ValueError("item.story needs a text string")
        current = self.change.items.require(self.request.target_id)
        base = current.version if self.request.base_version is None else self.request.base_version
        if current.version != base:
            raise StaleVersion(current=current, base=base)
        raw = dict(current.to_dict())
        raw.pop("story", None)
        assets = [dict(asset) for asset in raw.get("assets") or [] if isinstance(asset, dict)]
        version = base + 1
        filename = "story.txt" if version == 1 else f"story-{version}.txt"
        existing = next((asset for asset in assets if asset.get("kind") == "story"), None)
        if existing is not None:
            existing["file"] = filename
        else:
            assets.append(Asset(kind="story", file=filename, caption=Item.CONTENT_CAPTIONS["story"]).to_dict())
        raw["assets"] = assets
        sidecar = Item.from_dict(raw)
        data = text.encode("utf-8")
        ItemEditor(self.change).edit(
            sidecar,
            base=base,
            content=(ContentInput(kind="story", data=data, trust=default_trust(sidecar, "story")),),
            new_asset_files={filename: data},
        )

    def identity_decide(self) -> None:
        ref_id = self.request.payload.get("ref_id")
        if not isinstance(ref_id, str) or not ref_id.strip():
            raise ValueError("identity.decide needs a ref_id")
        decision = self.request.payload.get("decision")
        if decision not in ("attested", "estimated", "pending", "delete"):
            raise ValueError(f"unknown identity decision: {decision!r}")
        basis = self._decision_basis(decision)
        current = self.change.items.require(self.request.target_id)
        raw = dict(current.to_dict())
        ref_key = next(
            (
                key
                for key, _kind in self.REF_KEYS
                if any(str(entry.get("id", "")) == ref_id for entry in raw.get(key) or [] if isinstance(entry, dict))
            ),
            None,
        )
        if ref_key is None:
            raise NotFound(f"item {current.id} has no ref {ref_id}")
        if decision == "pending":
            return
        ref_kind = next(kind for key, kind in self.REF_KEYS if key == ref_key)
        collection = self._collection(ref_kind)
        record = collection.get(ref_id) if collection is not None else None
        refs = [dict(entry) for entry in raw.get(ref_key) or [] if isinstance(entry, dict)]
        if decision == "delete":
            raw[ref_key] = [entry for entry in refs if str(entry.get("id", "")) != ref_id]
        else:
            status = "confirmed"
            if decision == "estimated" and (record is None or record.status != "confirmed"):
                status = "estimated"
            for entry in refs:
                if str(entry.get("id", "")) == ref_id:
                    entry["status"] = status
            raw[ref_key] = refs
        sidecar = Item.from_dict(raw)
        ItemEditor(self.change).edit(sidecar, base=current.version)
        self._decide_record(ref_kind, ref_id, decision, basis)

    def identify(self) -> None:
        people = self._identity_records("people", Person)
        places = self._identity_records("places", Place)
        current = self.change.items.require(self.request.target_id)
        if current.type != "document":
            raise ValueError(f"item {current.id} is not a document")
        for person in people:
            existing = self.change.people.get(person.id)
            if existing is None:
                if person.status != "proposed":
                    raise NotFound(f"no person {person.id}")
                self.change.people.save(replace(person, status="proposed"))
            elif existing.status == "rejected":
                raise Conflict(f"person {person.id} was rejected and cannot be proposed again")
        for place in places:
            existing = self.change.places.get(place.id)
            if existing is None:
                if place.status != "proposed":
                    raise NotFound(f"no place {place.id}")
                self.change.places.save(replace(place, status="proposed"))
            elif existing.status == "rejected":
                raise Conflict(f"place {place.id} was rejected and cannot be proposed again")
        raw = dict(current.to_dict())
        people_ids = [person.id for person in people]
        place_ids = [place.id for place in places]
        raw["people"] = [ref.to_dict() for ref in self._merged_refs(raw.get("people"), people_ids)]
        raw["places"] = [ref.to_dict() for ref in self._merged_refs(raw.get("places"), place_ids)]
        raw["identified"] = True
        sidecar = Item.from_dict(raw)
        if sidecar.to_dict() == current.to_dict():
            return
        ItemEditor(self.change).edit(sidecar, base=current.version)

    def _identity_records(self, key: str, record_type: type[Any]) -> list[Any]:
        raw = self.request.payload.get(key)
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ValueError(f"item.identify needs {key} to be a list")
        records: list[Any] = []
        for entry in raw:
            if not isinstance(entry, dict):
                raise ValueError(f"each {key[:-1]} must be an object")
            records.append(record_type.from_dict(entry))
        return records

    @staticmethod
    def _merged_refs(existing: Any, ids: list[str]) -> list[Ref]:
        by_id: dict[str, Ref] = {}
        for entry in existing or []:
            if isinstance(entry, dict):
                ref = Ref.from_dict(entry, "item")
                by_id.setdefault(ref.id, ref)
        for record_id in ids:
            by_id.setdefault(record_id, Ref(id=record_id, status="proposed"))
        return list(by_id.values())

    def _optional_vocab(self, field: str, allowed: frozenset[str]) -> str | None:
        value = self.request.payload.get(field)
        if value is None:
            return None
        if not isinstance(value, str) or value not in allowed:
            raise ValueError(f"unknown {field}: {value!r}")
        return value

    def _decision_basis(self, decision: str) -> MappedBasis:
        if decision == "estimated":
            words = self._basis_object()
            return MappedBasis(
                text=words.get("text", ""),
                by=words.get("by", ""),
                when=words.get("when", ""),
                note=words.get("note", ""),
            )
        return MappedBasis(
            basis=self._optional_vocab("basis", BASIS_KINDS) or "",
            confidence=self._optional_vocab("confidence", CONFIDENCES) or "",
        )

    def _basis_object(self) -> dict[str, str]:
        raw = self.request.payload.get("basis")
        if not isinstance(raw, dict):
            raise ValueError("estimated needs a basis object with text")
        text = raw.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("estimated needs a basis text")
        basis: dict[str, str] = {"text": text}
        for key in ("by", "when", "note"):
            value = raw.get(key)
            if isinstance(value, str) and value:
                basis[key] = value
        return basis

    def _decide_record(self, kind: str, ref_id: str, decision: str, basis: MappedBasis) -> None:
        if kind == "person":
            collection = self.change.people
        elif kind == "place":
            collection = self.change.places
        elif kind == "org":
            collection = self.change.orgs
        elif kind == "theme":
            collection = self.change.themes
        else:
            return
        record = collection.get(ref_id)
        if record is None:
            raise NotFound(f"no {kind} {ref_id}")
        if decision == "delete":
            if record.status == "proposed" and not self._referenced_elsewhere(ref_id, kind):
                collection.reject(ref_id)
            return
        raw = dict(record.to_dict())
        if decision == "estimated":
            if record.status == "confirmed":
                return
            raw["basis"] = basis_after(raw.get("basis"), BasisKinds.RECOLLECTED, basis.to_dict())
        else:
            if record.status == "confirmed" and not renders_estimated(record.basis):
                return
            if kind in ("person", "place"):
                existing = raw.get("basis") if isinstance(raw.get("basis"), dict) else None
                if basis.basis or basis.confidence or existing is not None or record.status == "proposed":
                    pair = MappedBasis(
                        basis=basis.basis or "knowledge",
                        confidence=basis.confidence or "certain",
                    ).to_dict()
                    raw["basis"] = basis_after(existing, pair)
        raw["status"] = "confirmed"
        updated = type(record).from_dict(raw)
        if updated.to_dict() != record.to_dict():
            collection.save(updated, base=record.version)

    def _collection(self, kind: str) -> Any | None:
        if kind == "person":
            return self.change.people
        if kind == "place":
            return self.change.places
        if kind == "org":
            return self.change.orgs
        if kind == "theme":
            return self.change.themes
        return None

    def _referenced_elsewhere(self, ref_id: str, kind: str) -> bool:
        return any(item.status == "catalogued" and item.references(ref_id, kind) for item in self.change.items.all())
