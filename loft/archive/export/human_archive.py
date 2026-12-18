"""The human archive — the dated document leg, its views and its manifest.

TECHSPEC/07 §18.8: one `item.json` per catalogued item, the confirmed text as
plain UTF-8, the confirmed identity tables with basis/confidence, the readable
views, `README.md`, and `manifest.json` + `manifest.sha256`. The images are
never copied: item page refs and the manifest record the scan area's paths and
hashes, and the manifest verifies the document leg.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, ClassVar

from loft.archive.export.asset_json import AssetJson
from loft.archive.export.counts import Counts
from loft.archive.export.date_tree import DateTree, date_text
from loft.archive.export.error import ExportError
from loft.archive.export.export_report import ExportReport
from loft.archive.export.export_verification import ExportVerification
from loft.archive.export.identity_export import IdentityExport
from loft.archive.export.identity_files import IdentityFiles
from loft.archive.export.item_json import ContentEntry, ItemJson, ViewerExtra
from loft.archive.export.json_document import JsonDocument
from loft.archive.export.manifest import Manifest
from loft.archive.export.manifest_asset import ManifestAsset
from loft.archive.export.manifest_page import ManifestPage
from loft.archive.export.ref_json import RefBasis, RefJson
from loft.archive.export.ref_kind import RefKind
from loft.archive.export.table_json import TableJson
from loft.live.content_identity import ContentIdentity
from loft.live.identity_map import date_value
from loft.live.items import ItemContent
from loft.live.path_overlap import paths_overlap
from loft.live.store import LiveStore
from loft.live.tables import ReviewMessagesTable
from loft.records.loft_paths import LoftPaths
from loft.records.records import Item, Org, Person, Place, Relationship
from loft.records.theme import Theme


class HumanArchive:
    """The human archive: the document leg, the views and the manifest."""

    SCHEMA: ClassVar[int] = 2
    LIVE_ROOTS: ClassVar[tuple[Path, ...]] = (
        LoftPaths.ARCHIVE_DIR,
        LoftPaths.WORKSPACE / "archive",
        LoftPaths.WORKSPACE / "backup",
        LoftPaths.HUMAN_ARCHIVE_DIR,
    )
    VIEWER_EXTRA: ClassVar[tuple[str, ...]] = (
        "told_by",
        "recorded",
        "created",
        "sources",
        "comment_on",
        "clarification",
        "evidence",
        "reflection",
        "kind",
        "facts",
    )
    CONTENT_KINDS: ClassVar[dict[str, str]] = {"story": "story.txt", "transcription": "transcription.txt"}
    REF_KINDS: ClassVar[tuple[RefKind, ...]] = (
        RefKind(kind="person", collection="people", label="name"),
        RefKind(kind="place", collection="places", label="name"),
        RefKind(kind="org", collection="orgs", label="name"),
        RefKind(kind="theme", collection="themes", label="title"),
        RefKind(kind="item", collection="items", label="title"),
    )

    def __init__(self, store: LiveStore, out: Path) -> None:
        self.store: LiveStore = store
        self.out: Path = out
        self._items: tuple[Item, ...] = ()
        self._tree: DateTree | None = None

    def write(self) -> ExportReport:
        """Write the human archive to the scratch path."""
        self._check_out()
        self._items = tuple(item for item in self.store.items.all() if item.status == "catalogued")
        self._tree = DateTree(self._items)
        self.out.mkdir(parents=True, exist_ok=True)
        self._write_items()
        self._write_identities()
        manifest = self._manifest()
        self._write_views()
        self._write_readme()
        files = self._write_manifest(manifest)
        return ExportReport(out=self.out, counts=manifest.counts, files=files)

    def verify(self) -> ExportVerification:
        """Verify every file, the counts, and that nothing unfinished was
        exported: no draft text, no proposed identity, no thinking blob."""
        findings: list[str] = []
        self._items = tuple(item for item in self.store.items.all() if item.status == "catalogued")
        self._tree = DateTree(self._items)
        counts = self._counts()
        if not (self.out / "manifest.sha256").is_file():
            return ExportVerification(findings=("manifest.sha256 is missing",), counts=counts)
        findings.extend(self._verify_manifest())
        findings.extend(self._verify_items())
        findings.extend(self._verify_identities())
        findings.extend(self._verify_thinking())
        manifest = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        manifest_counts = manifest.get("counts", {})
        findings.extend(
            f"manifest {key} count does not match the store"
            for key, value in counts.to_dict().items()
            if manifest_counts.get(key) != value
        )
        return ExportVerification(findings=tuple(findings), counts=counts)

    # -- the document leg --------------------------------------------------

    def _check_out(self) -> None:
        out = self.out.resolve()
        for root in self.LIVE_ROOTS:
            live = root.resolve()
            if paths_overlap(out, live):
                raise ExportError(f"refusing to write the human archive inside the live tree: {out}")
        if out.exists() and any(out.iterdir()):
            raise ExportError(f"{out} is not an empty scratch directory")

    def _write_items(self) -> None:
        for item in self._items:
            leaf = self._tree.leaf(item) if self._tree is not None else "All Time"
            directory = self.out / "documents" / leaf / item.id
            directory.mkdir(parents=True, exist_ok=True)
            self._write_json(directory / "item.json", self._item_json(item, directory))

    def _item_json(self, item: Item, directory: Path) -> ItemJson:
        raw = item.raw
        value = date_value(item.date, item.date_precision, raw.get("date2")) if item.date else None
        content: list[ContentEntry] = []
        for kind, filename in self.CONTENT_KINDS.items():
            row = self._content_row(item, kind)
            if row is None:
                continue
            if row.trust == "confirmed":
                content.append(ContentEntry(kind, filename))
                (directory / filename).write_bytes(self.store.items.content(item.id, kind) or b"")
            else:
                content.append(ContentEntry(kind, "pending"))
        viewer_extra = tuple(ViewerExtra(key, raw[key]) for key in self.VIEWER_EXTRA if key in raw)
        return ItemJson(
            schema=self.SCHEMA,
            id=item.id,
            type=item.type,
            title=item.title,
            date=value,
            date_text=date_text(value),
            description=item.description,
            source=item.source,
            provenance=item.provenance,
            sensitive=item.sensitive,
            people=self._refs(item.id, "person"),
            places=self._refs(item.id, "place"),
            orgs=self._refs(item.id, "org"),
            themes=self._refs(item.id, "theme"),
            items=self._refs(item.id, "item"),
            assets=self._asset_refs(item),
            content=tuple(content),
            viewer_extra=viewer_extra,
        )

    def _refs(self, item_id: str, kind: str) -> tuple[RefJson, ...]:
        refs: list[RefJson] = []
        for ref in self.store.items.refs(item_id):
            if ref.kind != kind or ref.status != "confirmed":
                continue
            basis = None
            if ref.basis:
                basis = RefBasis(
                    basis=str(ref.basis.get("basis") or ""),
                    confidence=str(ref.basis.get("confidence") or ""),
                    text=str(ref.basis.get("text") or ""),
                    by=str(ref.basis.get("by") or ""),
                    when=str(ref.basis.get("when") or ""),
                )
            info = next(entry for entry in self.REF_KINDS if entry.kind == kind)
            record = getattr(self.store, info.collection).get(ref.ref_id)
            label = getattr(record, info.label) if record is not None else ref.ref_id
            refs.append(RefJson(ref.ref_id, "confirmed", label=label, label_key=info.label, basis=basis))
        return tuple(refs)

    def _asset_refs(self, item: Item) -> tuple[AssetJson, ...]:
        refs: list[AssetJson] = []
        seen: set[str] = set()
        for asset in self.store.items.assets(item.id):
            record = self.store.items.asset(asset.asset_id)
            if record is None or record.kind in self.CONTENT_KINDS:
                continue
            if record.sha256 in seen:
                continue
            seen.add(record.sha256)
            refs.append(
                AssetJson(
                    kind=record.kind,
                    file=asset.file,
                    sha256=record.sha256,
                    caption=asset.caption,
                    path=record.path,
                )
            )
        for document in self.store.documents.all():
            if document.item_id != item.id:
                continue
            for page in self.store.documents.pages(document.document_id):
                page_state = self.store.pages.get(page.page_id)
                if page_state is None or page_state.sha256 in seen:
                    continue
                seen.add(page_state.sha256)
                batch_id, _, page_file = page.page_id.partition("/")
                refs.append(
                    AssetJson(
                        kind="page",
                        file=page_file,
                        sha256=page_state.sha256,
                        caption="",
                        batch=batch_id,
                    )
                )
        return tuple(refs)

    # -- the identity tables and views -------------------------------------

    def _write_identities(self) -> None:
        for name, table in self._identity_tables().files():
            self._write_json(self.out / f"{name}.json", table)

    def _identity_tables(self) -> IdentityFiles:
        """The published identity tables — the confirmed records only, so the
        writer and the verify derive them once."""
        return IdentityFiles(
            people=TableJson("people", tuple(self._person(p) for p in self._confirmed_people())),
            places=TableJson("places", tuple(self._place(p) for p in self._confirmed_places())),
            orgs=TableJson("orgs", tuple(self._org(o) for o in self._confirmed_orgs())),
            themes=TableJson("themes", tuple(self._theme(t) for t in self._confirmed_themes())),
            relationships=TableJson(
                "relationships", tuple(self._relationship(edge) for edge in self._confirmed_relationships())
            ),
        )

    def _confirmed_people(self) -> list[Person]:
        return [person for person in self.store.people.all() if person.status == "confirmed"]

    def _confirmed_places(self) -> list[Place]:
        return [place for place in self.store.places.all() if place.status == "confirmed"]

    def _confirmed_orgs(self) -> list[Org]:
        return [org for org in self.store.orgs.all() if org.status == "confirmed"]

    def _confirmed_themes(self) -> list[Theme]:
        return [theme for theme in self.store.themes.all() if self._theme_confirmed(theme)]

    def _confirmed_relationships(self) -> list[Relationship]:
        """The viewer-facing edges: an asserted edge has no status (the class's
        documented "asserted with no review seam"), a confirmed edge says so,
        and an old ``estimated`` edge is a confirmed recollection displayed as
        estimated. A ``proposed`` edge waits in the DB, never here."""
        return [edge for edge in self.store.relationships.all() if edge.status in (None, "", "confirmed", "estimated")]

    @staticmethod
    def _person(person: Person) -> IdentityExport:
        return IdentityExport(person, omit=("email",))

    @staticmethod
    def _place(place: Place) -> IdentityExport:
        return IdentityExport(place)

    @staticmethod
    def _org(org: Org) -> IdentityExport:
        return IdentityExport(org, estimated=False)

    @staticmethod
    def _theme_confirmed(theme: Theme) -> bool:
        return str(theme.to_dict().get("status", "confirmed")) == "confirmed"

    @staticmethod
    def _theme(theme: Theme) -> IdentityExport:
        return IdentityExport(theme, estimated=False)

    @staticmethod
    def _relationship(edge: Relationship) -> IdentityExport:
        return IdentityExport(edge)

    def _write_views(self) -> None:
        people = self._confirmed_people()
        places = self._confirmed_places()
        orgs = self._confirmed_orgs()
        themes = self._confirmed_themes()
        self._write(self.out / "PEOPLE.md", self._people_view(people))
        self._write(self.out / "PLACES.md", self._places_view(places))
        self._write(self.out / "THEMES.md", self._themes_view(themes))
        self._write(self.out / "ORGS.md", self._orgs_view(orgs))
        self._write(self.out / "RELATIONSHIPS.md", self._relationships_view(self._confirmed_relationships()))
        self._write(self.out / "INDEX.md", self._index_view())

    def _people_view(self, people: list[Person]) -> str:
        lines = ["# The people", "", "The cast, as the archive holds them.", ""]
        for person in people:
            lines.extend([f"## {person.name}", ""])
            if person.years and person.years != "—":
                lines.append(f"- Years: {person.years}")
            if person.relation:
                lines.append(f"- Relation: {person.relation}")
            if person.bio:
                lines.append(f"- {person.bio}")
            if person.aliases:
                lines.append(f"- Also known as: {', '.join(person.aliases)}")
            if person.occupations:
                lines.append(f"- Occupations: {', '.join(person.occupations)}")
            if person.residence:
                places = []
                for residence in person.residence:
                    place = self.store.places.get(str(residence.get("place", "")))
                    places.append(place.name if place else str(residence.get("place", "")))
                lines.append(f"- Lived at: {', '.join(places)}")
            lines.extend([""])
        return "\n".join(lines)

    @staticmethod
    def _places_view(places: list[Place]) -> str:
        lines = ["# The places", "", ""]
        for place in places:
            lines.extend([f"## {place.name}", ""])
            if place.address:
                lines.append(f"- Address: {place.address}")
            if place.note:
                lines.append(f"- {place.note}")
            if place.precision:
                lines.append(f"- Precision: {place.precision}")
            lines.append("")
        return "\n".join(lines)

    def _themes_view(self, themes: list[Theme]) -> str:
        lines = ["# The story doors", "", ""]
        for theme in themes:
            lines.extend([f"## {theme.title}", ""])
            subtitle = str(theme.to_dict().get("subtitle", ""))
            if subtitle:
                lines.append(subtitle)
                lines.append("")
            for entry in theme.to_dict().get("items") or []:
                item = self.store.items.get(str(entry.get("id", "")))
                lines.append(f"- {item.title if item else entry.get('id', '')}")
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _orgs_view(orgs: list[Org]) -> str:
        lines = ["# The organisations", "", ""]
        for org in orgs:
            lines.extend([f"## {org.name}", ""])
            if org.address:
                lines.append(f"- Address: {org.address}")
            if org.branch:
                lines.append(f"- Branch: {org.branch}")
            if org.note:
                lines.append(f"- {org.note}")
            lines.append("")
        return "\n".join(lines)

    def _relationships_view(self, edges: list[Relationship]) -> str:
        lines = ["# The family edges", "", ""]
        for edge in edges:
            a = self.store.people.get(edge.a)
            b = self.store.people.get(edge.b)
            labels = " / ".join(label for label in (edge.label_a, edge.label_b) if label)
            suffix = f" ({labels})" if labels else ""
            lines.append(f"- {a.name if a else edge.a} — {edge.kind} — {b.name if b else edge.b}{suffix}")
        lines.append("")
        return "\n".join(lines)

    def _index_view(self) -> str:
        lines = ["# The archive", "", "The dated index; open a leaf to read the words.", ""]
        by_year: dict[str, list[Item]] = {}
        for item in self._items:
            raw_date = item.date or ""
            year = raw_date[:4] if len(raw_date) >= 4 else "Undated"
            by_year.setdefault(year, []).append(item)
        for year in sorted(by_year):
            lines.extend([f"## {year}", ""])
            for item in sorted(by_year[year], key=lambda entry: (entry.date, entry.title)):
                leaf = self._tree.leaf(item) if self._tree is not None else "All Time"
                content = next(
                    (row for row in self.store.items.contents(item.id) if row.kind in self.CONTENT_KINDS), None
                )
                target = (
                    f"documents/{leaf}/{item.id}/{self.CONTENT_KINDS[content.kind]}"
                    if content is not None and content.trust == "confirmed"
                    else f"documents/{leaf}/{item.id}/item.json"
                )
                label = item.date or "Undated"
                lines.append(f"- {label} — [{item.title}](<{target}>)")
            lines.append("")
        return "\n".join(lines)

    # -- the manifest and the README ---------------------------------------

    def _write_readme(self) -> None:
        self._write(
            self.out / "README.md",
            "\n".join(
                [
                    "# The Loft — the human archive",
                    "",
                    "This is the family archive as a person reads it. It is the **document leg**:",
                    "the dated `documents/` tree, the confirmed text, the identity tables and the",
                    "readable views. The **image leg** is the scan area; the page references in",
                    "`item.json` and `manifest.json` name each scan by batch, path and sha256.",
                    "",
                    "## Read it",
                    "",
                    "- `INDEX.md` — the dated index, linking into `documents/`.",
                    "- `documents/` — one folder per item: `item.json` (who, where, when) and the",
                    "  confirmed `transcription.txt` or `story.txt` when the words are confirmed.",
                    "- `PEOPLE.md`, `PLACES.md`, `THEMES.md`, `ORGS.md`, `RELATIONSHIPS.md` — the",
                    "  human renders of the JSON tables beside them.",
                    "",
                    "JSON is the machine form; Markdown is the human form. Both are generated from",
                    "the live database; edit neither by hand.",
                    "",
                    "## Verify it",
                    "",
                    "Run `sha256sum -c manifest.sha256` in this folder. `manifest.json` records the",
                    "exported point, the counts and every page's current path and hash. A moved",
                    "scan is re-found by its sha256.",
                    "",
                    "No app, no database and no network are needed to read this tree.",
                    "",
                    "## Restore the system",
                    "",
                    "This is a publication, not a backup. The **operational backup** (`db.sql`,",
                    "`content/`, `events/`, the schema and the manifest) restores the full system,",
                    "including drafts and history. See its `README.md`.",
                    "",
                ]
            ),
        )

    # -- the manifest and the README ---------------------------------------

    def _counts(
        self,
        pages: tuple[ManifestPage, ...] | None = None,
        assets: tuple[ManifestAsset, ...] | None = None,
    ) -> Counts:
        page_rows = self._manifest_pages() if pages is None else pages
        asset_rows = self._manifest_assets() if assets is None else assets
        return Counts(
            items=len(self._items),
            people=len(self._confirmed_people()),
            places=len(self._confirmed_places()),
            orgs=len(self._confirmed_orgs()),
            themes=len(self._confirmed_themes()),
            relationships=len(self._confirmed_relationships()),
            pages=len(page_rows),
            assets=len(asset_rows),
        )

    def _manifest_pages(self) -> tuple[ManifestPage, ...]:
        return tuple(
            ManifestPage(
                batch=batch.batch_id,
                page=scan.page_id.partition("/")[2],
                path=scan.path,
                sha256=scan.sha256,
            )
            for batch in self.store.batches.all()
            for scan in self.store.batches.scans(batch.batch_id)
        )

    def _manifest_assets(self) -> tuple[ManifestAsset, ...]:
        assets: dict[str, ManifestAsset] = {}
        for item in self._items:
            for asset in self.store.items.assets(item.id):
                record = self.store.items.asset(asset.asset_id)
                if record is not None and record.kind not in self.CONTENT_KINDS:
                    assets[record.path] = ManifestAsset(path=record.path, sha256=record.sha256, kind=record.kind)
        return tuple(assets.values())

    def _manifest(self) -> Manifest:
        pages = self._manifest_pages()
        assets = self._manifest_assets()
        counts = self._counts(pages, assets)
        identity = ContentIdentity.of(self.store.connection)
        return Manifest(
            schema=self.SCHEMA,
            exported_through=identity.exported_through,
            exported_at=identity.last_event_at,
            content_id=identity.content_id,
            counts=counts,
            pages=pages,
            assets=assets,
        )

    def _write_manifest(self, manifest: Manifest) -> int:
        self._write_json(self.out / "manifest.json", manifest)
        files = sorted(self._files())
        lines = [f"{_sha(self.out / name)}  {name}" for name in files]
        self._write(self.out / "manifest.sha256", "\n".join(lines) + "\n")
        return len(files) + 1

    def _verify_manifest(self) -> list[str]:
        findings: list[str] = []
        listed = self._manifest_digests()
        for name, digest in listed.items():
            path = self.out / name
            if not path.is_file():
                findings.append(f"manifest lists a missing file: {name}")
            elif _sha(path) != digest:
                findings.append(f"{name} does not match its sha256")
        actual = self._files()
        if actual - set(listed):
            findings.append(f"files not in manifest.sha256: {sorted(actual - set(listed))}")
        return findings

    def _manifest_digests(self) -> dict[str, str]:
        """The manifest's file name -> sha256 pairs, in file order."""
        digests: dict[str, str] = {}
        for line in (self.out / "manifest.sha256").read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            digest, _, name = line.partition("  ")
            digests[name] = digest
        return digests

    def _verify_identities(self) -> list[str]:
        """Every published identity record is the confirmed one: a proposed,
        rejected or vanished record is a guess the archive must not state."""
        findings: list[str] = []
        for name, expected in self._identity_tables().files():
            path = self.out / f"{name}.json"
            if not path.is_file():
                findings.append(f"{name}.json is missing")
                continue
            published = json.loads(path.read_text(encoding="utf-8")).get(name, [])
            wanted = {self._record_key(record): record for record in expected.to_dict()[name]}
            found = {self._record_key(record): record for record in published}
            findings.extend(
                f"{name}.json holds {key}, which is not a confirmed record"
                for key in sorted(found.keys() - wanted.keys())
            )
            findings.extend(
                f"{name}.json is missing confirmed record {key}" for key in sorted(wanted.keys() - found.keys())
            )
            findings.extend(
                f"{name}.json differs from confirmed record {key}"
                for key in sorted(wanted.keys() & found.keys())
                if found[key] != wanted[key]
            )
        return findings

    @staticmethod
    # lucidlint: ignore record-shape the published identity record wire; the old table's shape is the contract
    def _record_key(record: dict[str, Any]) -> str:
        """One published record's identity: its id, or an edge's ends and kind."""
        if record.get("id"):
            return str(record["id"])
        return f"{record.get('a')}-{record.get('b')}-{record.get('kind')}"

    def _verify_thinking(self) -> list[str]:
        """A review message's thinking blob is the model's reasoning, never
        family content; a published file whose sha is one was exported by
        mistake."""
        thinking = ReviewMessagesTable(self.store.connection).thinking_shas()
        if not thinking:
            return []
        published = set(self._manifest_digests().values())
        return [f"thinking blob {sha} was exported" for sha in sorted(thinking & published)]

    def _verify_items(self) -> list[str]:
        findings: list[str] = []
        exported = {path.parent.name for path in (self.out / "documents").rglob("item.json")}
        expected = {item.id for item in self._items}
        if exported != expected:
            findings.append(
                f"item leaves differ: missing {sorted(expected - exported)}, extra {sorted(exported - expected)}"
            )
        for item in self._items:
            directory = self._leaf_dir(item)
            if not (directory / "item.json").is_file():
                findings.append(f"item {item.id} has no item.json")
                continue
            data = json.loads((directory / "item.json").read_text(encoding="utf-8"))
            for kind, filename in self.CONTENT_KINDS.items():
                content = self._content_row(item, kind)
                if content is None:
                    continue
                if content.trust == "confirmed":
                    if data.get(kind) != filename or not (directory / filename).is_file():
                        findings.append(f"item {item.id} {kind} was not exported as confirmed text")
                elif data.get(kind) != "pending" or (directory / filename).is_file():
                    findings.append(f"item {item.id} {kind} was exported despite being a draft")
        return findings

    def _leaf_dir(self, item: Item) -> Path:
        leaf = self._tree.leaf(item) if self._tree is not None else "All Time"
        return self.out / "documents" / leaf / item.id

    # -- file helpers ------------------------------------------------------

    def _content_row(self, item: Item, kind: str) -> ItemContent | None:
        """The item's content row of one kind, or None when it carries none."""
        return next((row for row in self.store.items.contents(item.id) if row.kind == kind), None)

    def _files(self) -> set[str]:
        """Every file the export has written, by its path relative to the out dir."""
        return {
            path.relative_to(self.out).as_posix()
            for path in self.out.rglob("*")
            if path.is_file() and path.name != "manifest.sha256"
        }

    @staticmethod
    def _write_json(path: Path, data: JsonDocument) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(data.to_dict(), sort_keys=True, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def _write(path: Path, text: str) -> None:
        path.write_text(text, encoding="utf-8")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
