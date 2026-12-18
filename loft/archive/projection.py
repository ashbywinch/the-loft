"""The derivation engine — everything computed from the archive's primary
data, in one place (docs/TECHSPEC/07-exports.md): resolved items (highest sidecar,
primary content embedded from its file), identity tables, the index and
transcripts. Publish (batch), import (scan ingest) and the capture server
(site stories) all derive through this module — never a second copy of the
rules. Derived output is regenerable: same archive, same output.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Mapping
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from loft.archive.item_assets import ItemAssets
from loft.archive.placeholders import PlaceholderAvatar, asset_svg
from loft.archive.projection_dates import attach_date_fields
from loft.archive.projection_index import ProjectionIndex
from loft.archive.published_ids import PublishedIds
from loft.live.atomic import atomic_write
from loft.records.records import (
    ImportsTable,
    Item,
    OrgsTable,
    PeopleTable,
    Person,
    Place,
    PlacesTable,
    ThemesTable,
)
from loft.records.search_documents import SearchIndexWire, search_documents

if TYPE_CHECKING:
    pass


class ProjectionSource(Protocol):
    """What the projection reads — the file archive, or the live store's view
    of the same records (B7's parity)."""

    def item_ids(self) -> list[str]: ...

    def get_item(self, item_id: str) -> Item | None: ...

    def read_content(self, item_id: str, filename: str) -> str | None: ...

    def get_identity(self, name: str) -> Any | None: ...

    def proposed_people(self) -> list[Person]: ...

    def proposed_places(self) -> list[Place]: ...

    def read_file_bytes(self, item_id: str, filename: str) -> bytes | None: ...


class DeriveError(RuntimeError):
    """Raised when the archive cannot be derived (missing identity table, …)."""


def _embed_content(
    read_content: Callable[[str, str], str | None],
    item_id: str,
    raw: Any,
    kind: str,
    assets: list[Any],
) -> list[Any]:
    """Embed one primary-content text into *raw* and drop its content asset.

    A file-archive sidecar carries the text through an asset entry; an inline
    sidecar or the live store carries it as a content blob with no entry."""
    entry = next((asset for asset in assets if asset.get("kind") == kind), None)
    if entry is None and raw.get(kind):
        return assets
    filename = str(entry["file"]) if entry else f"{kind}.txt"
    text = read_content(item_id, filename)
    if text is None and entry is not None:
        # a sidecar referencing a content file the archive doesn't have is
        # silent data loss — a partial Drive sync is the realistic trigger
        # (PRD §7); publish fails loudly instead of shipping a blank text
        raise DeriveError(f"{item_id}: content file {filename} referenced by its sidecar is missing")
    if text is not None:
        raw[kind] = text
    if entry is not None:
        return [asset for asset in assets if asset is not entry]
    return assets


# lucidlint: ignore latent-class the source is the injected boundary; these are the engine's steps
def resolved_items(archive: ProjectionSource) -> list[Item]:
    """Every live item as the projection publishes it: the highest sidecar,
    tombstoned items gone, primary content (story / transcription) embedded
    from its content file and the content asset entries stripped — the
    projection embeds text, the reader never renders a content file as an
    image. The projection's copy is derived, never re-validated: the sidecar
    was validated at the archive's write seam."""
    items: list[Item] = []
    for item_id in archive.item_ids():
        item = archive.get_item(item_id)
        if item is None:
            continue  # tombstoned — gone from the projection
        raw = dict(item.raw)
        raw.pop("supersedes", None)  # the supersession chain is archive-internal, not projection content
        if not raw.get("chat"):
            raw.pop("chat", None)  # a capture record exists or it doesn't — never an empty field
        assets = list(raw.get("assets") or [])
        for kind in Item.CONTENT_FILES:
            assets = _embed_content(archive.read_content, item_id, raw, kind, assets)
        # the projection's items carry the content fields per type (the app
        # reads them unconditionally — app/views/stories.js, item.js): story
        # everywhere (descriptions on letters/photos/objects), transcription
        # on stories/letters/documents only
        raw.setdefault("story", "")
        if raw.get("type") in ("story", "letter", "document"):
            raw.setdefault("transcription", "")
        raw["assets"] = assets
        items.append(Item(raw))
    return items


def imports_projection(archive: ProjectionSource) -> ImportsTable:
    """The import sessions — empty when the archive has none; a missing imports
    table is a legitimate archive, not an error."""
    return archive.get_identity("imports") or ImportsTable(imports=())


def build_transcripts(items: list[Item]) -> dict[str, str]:
    """id -> transcription for every item that has one."""
    return {it.id: str(it.raw.get("transcription")) for it in items if it.raw.get("transcription")}


def _same_person(a: Person, b: Person) -> bool:
    """Two records are the same person when the name matches and the dates
    don't disagree — a proposed record whose dob differs from the table's
    is a different person with the same name (the record book has three
    Richards, two Eleanors, two Stephens), not a fragment to dedup."""
    a_dob = a.dob.date if a.dob else None
    b_dob = b.dob.date if b.dob else None
    return a_dob is None or b_dob is None or a_dob == b_dob


def people_projection(archive: ProjectionSource) -> PeopleTable:
    """The people projection: the identity table plus any proposed records —
    the propose/confirm seam means a catalogued story's ref to a proposed
    person must resolve in the published projection. A proposed record whose
    id is already confirmed was promoted: the table wins, the stale file is
    skipped. The cast never fragments: a proposed record whose NAME already
    exists in the table or in an earlier proposal is skipped when it names
    the same person — same name AND no contradicting dob; distinct dobs are
    distinct people (the record book's repeated names)."""
    table = archive.get_identity("people")
    if table is None:
        raise DeriveError("archive has no people identity table")
    known = {p.id for p in table.people}
    by_name: dict[str, list[Person]] = {}
    # setdefault group-by in one pass keeps first-seen key order; a dict comprehension
    # cannot group without an O(n²) rescan or sorted+groupby changing the key order
    # setdefault group-by — no one-pass dict comprehension
    for person in table.people:
        by_name.setdefault(person.name.strip().lower(), []).append(person)
    people = list(table.people)
    for person in archive.proposed_people():
        if person.id in known:
            continue
        candidates = by_name.get(person.name.strip().lower(), [])
        if any(_same_person(candidate, person) for candidate in candidates):
            continue
        people.append(person)
        by_name.setdefault(person.name.strip().lower(), []).append(person)
    return replace(table, people=tuple(people))


def places_projection(archive: ProjectionSource) -> PlacesTable:
    """The places projection — the same proposed merge as people, plus a
    name-dedup: a proposed record whose NAME already exists in the table is
    skipped — a story mention mints a fresh id for a name already held."""
    table = archive.get_identity("places")
    if table is None:
        raise DeriveError("archive has no places identity table")
    known = {p.id for p in table.places}
    known_names = {p.name.strip().lower() for p in table.places}
    added_names: set[str] = set()
    places = list(table.places)
    for place in archive.proposed_places():
        key = place.name.strip().lower()
        if place.id in known or key in known_names or key in added_names:
            continue
        added_names.add(key)
        places.append(place)
    return replace(table, places=tuple(places))


def orgs_projection(archive: ProjectionSource) -> OrgsTable:
    """The organisations projection — the identity table, or an empty list
    when the archive predates the orgs seam (an archive with no orgs table must
    still publish). No proposed merge: an org the family engaged with is
    confirmed at import review; a proposed-org seam can join later."""
    return archive.get_identity("orgs") or OrgsTable(orgs=())


def avatar_files(people: tuple[Person, ...]) -> dict[str, str]:
    """avatar-<id>.svg -> content, derived from the people records (the
    avatar owns its initials and its stable colour)."""
    return {f"avatar-{person.id}.svg": PlaceholderAvatar(person).svg() for person in people}


def asset_differences(left: list[ItemAssets], right: list[ItemAssets]) -> list[str]:
    """The asset files whose bytes differ between two projections."""
    by_item = {assets.item_id: assets.files for assets in left}
    other = {assets.item_id: assets.files for assets in right}
    differing: list[str] = []
    for item_id in sorted(set(by_item) | set(other)):
        mine = by_item.get(item_id, {})
        theirs = other.get(item_id, {})
        for name in sorted(set(mine) | set(theirs)):
            if mine.get(name) != theirs.get(name):
                differing.append(f"{item_id}/{name}")
    return differing


def asset_contents(archive: ProjectionSource, items: list[Item]) -> list[ItemAssets]:
    """Every asset publish writes, one record per item: copied from the
    archive when the scan is there (raw bytes — a scan is binary, never
    decoded as text), else a generated placeholder. A real scan always
    wins over the stand-in."""
    out: list[ItemAssets] = []
    for item in items:
        files: dict[str, str | bytes] = {}
        for asset in item.assets:
            real = archive.read_file_bytes(item.id, asset.file)
            files[asset.file] = real if real is not None else asset_svg(item, asset.file)
        out.append(ItemAssets(item_id=item.id, files=files))
    return out


# An extraction states its kind in the singular (person, place, theme, item,
# org) — the published set it must resolve against is the plural table.
def _validate_refs(items: list[Item], ids: PublishedIds, themes: ThemesTable) -> None:
    """Every link a catalogued item carries must resolve in the published
    projection — a ref to an entity the reader cannot see is dangling.
    Items are the special case: a draft artifact is hidden from everyone
    but its owner, so a confirmed item ref to a draft (or missing) target
    is dangling even though the item exists. A theme record's curated
    items list must resolve too — a tombstoned letter left in a theme is a
    dangling card."""
    by_id = {it.id: it for it in items}
    for item in items:
        if item.status != "catalogued":
            continue
        _RefChecker(ids, by_id).check(item)
    _check_theme_items(themes, by_id)


class _RefChecker:
    """The dangling-link checks for the published projection — owns the
    resolution maps (the published id sets and by_id) the three per-item
    checks all read, with one check per catalogued item as its entry point.
    The (by_id, item) clump the checks used to thread is this object's
    state."""

    _EXTRACTION_TABLES = {"person": "people", "place": "places", "theme": "themes", "item": "items", "org": "orgs"}

    def __init__(self, ids: PublishedIds, items: Mapping[str, Item]) -> None:
        self._ids: PublishedIds = ids
        self._items: Mapping[str, Item] = items

    def check(self, item: Item) -> None:
        """Every link a catalogued item carries must resolve in the
        published projection — a ref to an entity the reader cannot see is
        dangling."""
        self._check_kind_refs(item)
        self._check_comment(item)
        self._check_extractions(item)

    def _check_kind_refs(self, item: Item) -> None:
        """The item's people/places/themes/orgs/items refs — each must resolve
        in the published projection. A confirmed ref to a draft (or missing)
        target is dangling even though the item exists."""
        for kind, refs in (
            ("people", item.people_refs),
            ("places", item.place_refs),
            ("themes", item.theme_refs),
            ("orgs", item.org_refs),
            ("items", item.item_refs),
        ):
            for ref in refs:
                if not self._ids.holds(kind, ref.id):
                    raise DeriveError(f"{item.id} links {ref.id}, which is not in the published projection")
                if kind == "items" and ref.status == "confirmed":
                    self._require_catalogued(
                        ref.id,
                        subject=item.id,
                        action="confirms a link to",
                        remedy="catalogue the artifact or downgrade the link to proposed",
                    )

    def _check_comment(self, item: Item) -> None:
        """The anchor a story comments on is a link too — a draft or
        tombstoned target is invisible to every visitor but the owner."""
        comment_on = item.raw.get("comment_on")
        if comment_on:
            if not self._ids.holds("items", comment_on):
                raise DeriveError(f"{item.id} comments on {comment_on}, which is not in the published projection")
            self._require_catalogued(
                comment_on,
                subject=item.id,
                action="comments on",
                remedy="catalogue the artifact or remove the comment link",
            )

    def _check_extractions(self, item: Item) -> None:
        """The item's extraction matches — same promise as a link, so each
        must resolve in the same projection sets; an item match is the same
        dangling class as a confirmed ref. Extraction kinds use the singular;
        "org" joins with the story-flow parity."""
        for extraction in (item.raw.get("chat") or {}).get("extractions") or []:
            if extraction.get("on") is False:
                continue  # the reviewer unticked it — excluded content is not a link
            match = extraction.get("match")
            if not match:
                continue  # an unresolved extraction (kinship filter) is honest output
            table = _RefChecker._EXTRACTION_TABLES.get(str(extraction.get("kind") or ""), "")
            if not self._ids.holds(table, match):
                raise DeriveError(
                    f"{item.id} extraction {extraction.get('name')!r} matches {match}, "
                    "which is not in the published projection"
                )
            if extraction.get("kind") == "item":
                self._require_catalogued(
                    match,
                    subject=item.id,
                    action=f"extraction {extraction.get('name')!r} matches",
                    remedy="catalogue the artifact or clear the match",
                )

    def _require_catalogued(self, target_id: str, subject: str, action: str, remedy: str) -> None:
        """A link's target must be a catalogued item — a draft artifact is
        hidden from everyone but its owner, so a confirmed link to a draft
        (or missing) target is dangling even though the item exists."""
        target = self._items.get(target_id)
        if target is not None and target.status == "catalogued":
            return
        state = "missing from the archive" if target is None else "still a draft"
        raise DeriveError(f"{subject} {action} {target_id}, which is {state} — {remedy}")


def _check_theme_items(themes: ThemesTable, items: Mapping[str, Item]) -> None:
    """A theme record's curated items list must resolve too — a tombstoned
    letter left in a theme is a dangling card."""
    for theme in themes.themes:
        for item_id in theme.item_ids():
            target = items.get(item_id)
            if target is None:
                raise DeriveError(f"theme {theme.id} lists {item_id}, which is not in the published projection")
            if target.status != "catalogued":
                raise DeriveError(
                    f"theme {theme.id} lists {item_id}, which is still a draft — "
                    "catalogue the artifact or remove it from the theme"
                )


class ProjectionFiles:
    """The projection's wire file names — the one home for the directory's
    names, read by publish and the capture server alike."""

    INDEX = "index.json"


def projection_json(archive: ProjectionSource, *, today: date | None = None) -> dict[str, str]:
    """Every derived JSON file for the static projection: index, people,
    places, orgs, themes, imports, transcripts — filename -> the text publish
    writes. One call, one shape — publish and the capture server refresh
    from here (docs/CONTRIBUTIONS.md)."""
    items = resolved_items(archive)
    people = people_projection(archive)
    places = places_projection(archive)
    orgs = orgs_projection(archive)
    themes = archive.get_identity("themes")
    if themes is None:
        raise DeriveError("archive has no themes identity table")
    _validate_refs(
        items,
        PublishedIds(
            people=frozenset(p.id for p in people.people),
            places=frozenset(p.id for p in places.places),
            themes=frozenset(t.id for t in themes.themes),
            orgs=frozenset(o.id for o in orgs.orgs),
            items=frozenset(it.id for it in items),
        ),
        themes=themes,
    )
    imports = imports_projection(archive)
    # the table's internal supersession chain is archive metadata; like every
    # other identity table, the projection publishes the records only
    imports_wire = imports.to_dict()
    files: dict[str, str] = {}
    index = ProjectionIndex.build(items, today=today)
    files[ProjectionFiles.INDEX] = json.dumps(index.to_dict(), indent=1, ensure_ascii=False)
    people_wire = people.to_dict()
    for person in people_wire.get("people", []):
        for field in ("dob", "dod"):
            attach_date_fields(person, field, json_key=f"{field}_json", text_key=f"{field}_text")
    for relationship in people_wire.get("relationships", []):
        attach_date_fields(relationship, "date")
    files["people.json"] = json.dumps(people_wire, indent=1, ensure_ascii=False)
    files["places.json"] = json.dumps(places.to_dict(), indent=1, ensure_ascii=False)
    files["orgs.json"] = json.dumps(orgs.to_dict(), indent=1, ensure_ascii=False)
    files["themes.json"] = json.dumps(themes.to_dict(), indent=1, ensure_ascii=False)
    files["imports.json"] = json.dumps(imports_wire, indent=1, ensure_ascii=False)
    files["transcripts.json"] = json.dumps(build_transcripts(items), indent=1, ensure_ascii=False)
    documents = search_documents(
        items=items,
        people=people.people,
        places=places.places,
        orgs=orgs.orgs,
        themes=themes.themes,
    )
    files["search.json"] = json.dumps(
        asdict(SearchIndexWire(documents=[document.wire() for document in documents])),
        indent=1,
        ensure_ascii=False,
    )
    return files


def _parity_value(value: Any) -> Any:
    """A JSON value in the form parity compares: empty optional fields and
    False flags omitted, object key order ignored, list order preserved."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, entry in value.items():
            cleaned = _parity_value(entry)
            if cleaned is None or cleaned is False or cleaned == "" or cleaned == [] or cleaned == {}:
                continue
            out[key] = cleaned
        return out
    if isinstance(value, list):
        return [_parity_value(entry) for entry in value]
    return value


def _parity_document(name: str, text: str) -> Any:
    """Compare published JSON semantically — the stored shape's omitted
    defaults, key order and an asserted ref's implicit confirmed status do
    not change what the reader sees."""
    data = _parity_value(json.loads(text))
    if name == ProjectionFiles.INDEX and isinstance(data, dict):
        for item in data.get("items") or []:
            for key in ("people", "places", "orgs", "themes", "items"):
                for ref in item.get(key) or []:
                    if isinstance(ref, dict):
                        ref.setdefault("status", "confirmed")
    return data


def projection_differences(left: Mapping[str, str], right: Mapping[str, str]) -> list[str]:
    """The published files whose JSON differs semantically between two
    projections — the parity gate's one comparison."""
    differing: list[str] = []
    for name in sorted(set(left) | set(right)):
        if name not in left or name not in right:
            differing.append(name)
            continue
        if _parity_document(name, left[name]) != _parity_document(name, right[name]):
            differing.append(name)
    return differing


def _remove_dir(path: Path) -> None:
    """A re-publish replaces the previous output wholesale — drop *path*
    when an earlier copy is already there."""
    if path.exists():
        shutil.rmtree(path)


class Projection:
    """The derived app-facing surface (app/data) — the noun behind
    ``Archive.publish()``. The projection is a cache: never hand-edited; a
    change is a change to the archive, then re-publish (TECHSPEC §3-5).
    """

    def __init__(self, archive: ProjectionSource, out: Path) -> None:
        self.archive: ProjectionSource = archive
        self.out: Path = Path(out)

    def build(self) -> None:
        """Regenerate the projection at *out* from the archive — derived, so
        the write path may replace freely (the archive is the store, not
        this)."""
        out = self.out
        archive = self.archive
        out.mkdir(parents=True, exist_ok=True)

        # the assets are the long tail of a publish (scan copies) — swap them
        # FIRST, then the JSONs atomically last: a failure mid-copy leaves the
        # old JSONs serving the old assets, a consistent projection (the
        # alternative — fresh JSONs over a half-written assets/ — serves broken
        # images until the next publish). The swap itself is a millisecond
        # window; re-running publish always repairs.
        staged = out / "assets.tmp"
        _remove_dir(staged)
        staged.mkdir(parents=True)

        items = resolved_items(archive=archive)
        for item_assets in asset_contents(archive, items):
            folder = staged / item_assets.item_id
            folder.mkdir(parents=True, exist_ok=True)
            for filename, content in item_assets.files.items():
                if isinstance(content, bytes):
                    (folder / filename).write_bytes(content)
                else:
                    (folder / filename).write_text(content, encoding="utf-8")

        files = projection_json(archive=archive)
        # the avatars follow the published cast — the people table people.json
        # carries, so an avatar and a person card never disagree
        people = PeopleTable.from_dict(json.loads(files["people.json"]))
        for filename, content in avatar_files(people.people).items():
            (staged / filename).write_text(content, encoding="utf-8")

        assets_dir = out / "assets"
        _remove_dir(assets_dir)
        staged.rename(assets_dir)

        for filename, content in files.items():
            atomic_write(out / filename, content)
