"""Tests for the GEDCOM 7.0 export (loft/archive/gedcom_document.py): the one-to-one
mapping holds, the output parses under gedcom7's strict ABNF grammar (a
successful parse IS the standard validation), and the export policy holds —
nothing unconfirmed leaves the archive (the alignment decision)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import gedcom7

from loft.archive.archive import Archive
from loft.archive.compat import CompatibilityExport
from loft.archive.gedcom_date import GedcomDate
from loft.archive.gedcom_document import GedcomDocument
from loft.archive.gedcom_person import GedcomPerson
from loft.archive.gedcom_shapes import GedcomShapes
from loft.archive.import_identity import sync_from_archive
from loft.document.date_value import DateValue
from loft.live.file_store import MemoryStore
from loft.live.store import LiveStore
from loft.records.records import ImportsTable, Item, PeopleTable, PlacesTable, ThemesTable

# the archive's own records for the export tests: the confirmed family (mum,
# dad, kid) plus a proposed stranger, and the town mum lived in
BASE_PEOPLE: list[dict[str, Any]] = [
    {
        "id": "p-mum",
        "name": "Mum",
        "pronouns": "she/her",
        "hue": "amber",
        "residence": [{"place": "pl-town", "from": "1973", "to": "1973", "status": "confirmed"}],
    },
    {"id": "p-dad", "name": "Dad", "pronouns": "he/him", "hue": "sky"},
    {"id": "p-kid", "name": "Kid", "hue": "rose"},
    {"id": "p-stranger", "name": "Stranger", "status": "proposed"},
]

BASE_RELATIONSHIPS: list[dict[str, Any]] = [
    {"a": "p-mum", "b": "p-dad", "kind": "spouse", "label_a": "spouse", "label_b": "spouse"},
    {"a": "p-mum", "b": "p-kid", "kind": "parent", "label_a": "child", "label_b": "parent"},
    {"a": "p-dad", "b": "p-kid", "kind": "parent", "label_a": "child", "label_b": "parent"},
    {"a": "p-mum", "b": "p-stranger", "kind": "parent", "label_a": "child", "label_b": "parent"},
]


def make_archive() -> Archive:
    archive = Archive(MemoryStore())
    archive.save_identity(
        "people",
        PeopleTable.from_dict({"people": BASE_PEOPLE, "relationships": BASE_RELATIONSHIPS}),
    )
    archive.save_identity("places", PlacesTable.from_dict({"places": [{"id": "pl-town", "name": "Town"}]}))
    archive.save_identity("themes", ThemesTable.from_dict({"themes": []}))
    archive.save_item(
        Item.from_dict(
            {
                "id": "story-x",
                "type": "story",
                "title": "X",
                "date": "2026-08-01",
                "date_precision": "exact",
                "story": "A family memory about Mum.",
                "told_by": "p-kid",
                "people": [{"id": "p-mum", "status": "confirmed"}],
                "places": [],
                "themes": [],
                "assets": [],
                "status": "catalogued",
                "created": "2026-08-05",
            }
        )
    )
    return archive


def _parse(text: str) -> list[Any]:
    return gedcom7.loads(text)  # a strict ABNF parse — failure here is a standards violation


def test_export_parses_and_honours_the_policy() -> None:
    """Confirmed people/edges export; proposed people and edges do not;
    stories shoehorn onto the people they reference as NOTES."""
    text = GedcomDocument.from_archive(make_archive()).to_text()
    records = _parse(text)
    indis = [r for r in records if r.tag == "INDI"]
    assert [r.xref for r in indis] == ["@P1@", "@P2@", "@P3@"]  # p-stranger excluded
    names = " ".join(r.text or "" for r in indis)
    assert "Stranger" not in names
    fams = [r for r in records if r.tag == "FAM"]
    assert len(fams) == 1  # the proposed parent edge (mum -> stranger) is not exported
    mum = next(r for r in indis if any(c.tag == "NAME" and c.text == "Mum" for c in r.children))
    assert any(c.tag == "NOTE" and "family memory" in c.text for c in mum.children)


def test_the_flipped_identity_tables_still_export_to_gedcom_7() -> None:
    """B1's condition: the compatibility exporter's old-shape tables are the
    GEDCOM export's input, so a person confirmed through the live service must
    leave the archive in a standards-parseable GEDCOM 7 document."""
    archive = make_archive()
    live = LiveStore.in_memory(app_version="test")
    archive.bind_identity_service(live.identities, CompatibilityExport(live, archive).write)
    sync_from_archive(live, archive)
    archive.confirm_person("p-stranger", actor="p-editor")  # the flipped archive verb
    records = _parse(GedcomDocument.from_archive(archive).to_text())
    indis = [r for r in records if r.tag == "INDI"]
    names = " ".join(child.text or "" for indi in indis for child in indi.children if child.tag == "NAME")
    assert "Stranger" in names  # confirmed through the service, exported as the old shape
    assert len(indis) == 4


def test_export_is_deterministic() -> None:
    assert (
        GedcomDocument.from_archive(make_archive()).to_text() == GedcomDocument.from_archive(make_archive()).to_text()
    )


def test_export_round_trips_dates_and_roles() -> None:
    archive = make_archive()
    archive.save_identity(
        "people",
        PeopleTable.from_dict(
            {
                "people": [
                    {
                        "id": "p-mum",
                        "name": "Mum",
                        "pronouns": "she/her",
                        "dob": {"date": "1947-05-11", "precision": "exact"},
                    },
                    {"id": "p-dad", "name": "Dad", "dob": {"date": "1938", "precision": "approx"}},
                ],
                "relationships": [
                    {"a": "p-mum", "b": "p-dad", "kind": "spouse", "label_a": "spouse", "label_b": "spouse"}
                ],
            }
        ),
    )
    text = GedcomDocument.from_archive(archive).to_text()
    _parse(text)
    assert "2 DATE 11 MAY 1947" in text  # exact full date
    assert "2 DATE ABT 1938" in text  # approx -> ABT prefix
    assert "1 WIFE @P2@" in text and "1 HUSB @P1@" in text  # roles from attested pronouns, sorted ids


def test_gedcom_date_mapping() -> None:
    assert GedcomDate("1871-01-07", "exact").payload() == "7 JAN 1871"
    assert GedcomDate("1901-01", "month").payload() == "JAN 1901"
    assert GedcomDate("1938", "year").payload() == "1938"
    assert GedcomDate("1917", "approx").payload() == "ABT 1917"
    assert GedcomDate("1881", "before").payload() == "BEF 1881"
    assert GedcomDate("1880", "between", "1881").payload() == "BET 1880 AND 1881"


def test_round_trip_is_exact_for_what_the_export_carries() -> None:
    """export -> import recovers the confirmed genealogy exactly: ids via
    REFN, names/aliases, dob/dod with bound precisions, occupations,
    residence, and the confirmed edges — proposed data never appears."""
    archive = make_archive()
    people_table = archive.get_identity("people")
    places_table = archive.get_identity("places")
    assert people_table is not None and places_table is not None
    confirmed = [p for p in people_table.people if p.status != "proposed"]
    confirmed_ids = {p.id for p in confirmed}
    confirmed_edges = [r for r in people_table.relationships if r.a in confirmed_ids and r.b in confirmed_ids]
    text = GedcomDocument.from_archive(archive).to_text()
    _parse(text)
    imported = GedcomDocument.from_text(text).wire_shapes()
    by_id = {p.id: p for p in imported.people}
    place_names = {p.id: p.name for p in places_table.places}
    assert set(by_id) == confirmed_ids
    for person in confirmed:
        got = by_id[person.id]
        assert got.name == person.name
        assert got.aliases == person.aliases
        # the archive's dated fact and the island's date record are
        # different types; their wire records are what must match
        assert (got.dob.to_dict() if got.dob else None) == (person.dob.to_dict() if person.dob else None)
        assert (got.dod.to_dict() if got.dod else None) == (person.dod.to_dict() if person.dod else None)
        assert got.occupations == person.occupations

        # residence status is archive-internal (confirmed-only exports; the
        # imported data is confirmed by construction), and the island's
        # imported residence carries the place NAME as given — the archive
        # residence's place id resolves to its name for the comparison
        exported = []
        for entry in person.residence:
            wire = {k: v for k, v in entry.items() if k != "status"}
            if wire.get("place") in place_names:
                wire["place"] = place_names[wire["place"]]
            exported.append(wire)
        got_residence = [{k: v for k, v in entry.to_dict().items() if k != "status"} for entry in got.residence]
        assert got_residence == exported

    def _norm(edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Spouse edges are undirected — the FAM's positional roles cannot
        carry the authoring direction, so the round-trip compares them as
        unordered pairs."""
        out = []
        for e in edges:
            e = dict(e)
            if e["kind"] == "spouse" and e["a"] > e["b"]:
                e["a"], e["b"] = e["b"], e["a"]
            out.append(e)
        return sorted(out, key=lambda r: (r["a"], r["kind"], r["b"]))

    expected_edges = [
        {"a": r.a, "b": r.b, "kind": r.kind} for r in confirmed_edges if r.a in confirmed_ids and r.b in confirmed_ids
    ]
    assert _norm([r.to_dict() for r in imported.relationships]) == _norm(expected_edges)


def test_round_trip_preserves_bound_precisions() -> None:
    """before / after / between survive the full cycle."""
    archive = make_archive()
    archive.save_identity(
        "people",
        PeopleTable.from_dict(
            {
                "people": [
                    {
                        "id": "p-x",
                        "name": "X",
                        "dob": {"date": "1917", "precision": "after"},
                        "dod": {"date": "1880", "date2": "1881", "precision": "between"},
                    }
                ],
                "relationships": [],
            }
        ),
    )
    text = GedcomDocument.from_archive(archive).to_text()
    _parse(text)
    imported = GedcomDocument.from_text(text).wire_shapes().people[0]
    assert imported.dob is not None and imported.dod is not None
    assert imported.dob.to_dict() == {"date": "1917", "precision": "after"}
    assert imported.dod.to_dict() == {"date": "1880", "date2": "1881", "precision": "between"}


def test_multi_married_parent_children_route_by_co_parent() -> None:
    """A person with several marriages: each child goes to the FAM of its
    attested co-parent — never the parent's last spouse."""
    archive = Archive(MemoryStore())
    archive.save_identity(
        "people",
        PeopleTable.from_dict(
            {
                "people": [
                    {"id": "p-harper", "name": "Harper"},
                    {"id": "p-h1", "name": "Husband One"},
                    {"id": "p-h2", "name": "Husband Two"},
                    {"id": "p-k1", "name": "Kid One"},
                    {"id": "p-k2", "name": "Kid Two"},
                ],
                "relationships": [
                    {"a": "p-harper", "b": "p-h1", "kind": "spouse", "label_a": "spouse", "label_b": "spouse"},
                    {"a": "p-harper", "b": "p-h2", "kind": "spouse", "label_a": "spouse", "label_b": "spouse"},
                    # kid one belongs to the first marriage, kid two to the second
                    {"a": "p-harper", "b": "p-k1", "kind": "parent", "label_a": "child", "label_b": "parent"},
                    {"a": "p-h1", "b": "p-k1", "kind": "parent", "label_a": "child", "label_b": "parent"},
                    {"a": "p-harper", "b": "p-k2", "kind": "parent", "label_a": "child", "label_b": "parent"},
                    {"a": "p-h2", "b": "p-k2", "kind": "parent", "label_a": "child", "label_b": "parent"},
                ],
            }
        ),
    )
    archive.save_identity("places", PlacesTable.from_dict({"places": []}))
    archive.save_identity("themes", ThemesTable.from_dict({"themes": []}))
    text = GedcomDocument.from_archive(archive).to_text()
    records = _parse(text)
    fams = [r for r in records if r.tag == "FAM"]
    # two spouse Fams exist, each holding exactly one child — no silent
    # misattribution of kid one to the last spouse
    assert len(fams) == 2
    assert all(sum(1 for x in f.children if x.tag == "CHIL") == 1 for f in fams)
    # each child sits with its attested co-parent, not the last spouse
    parents_of = {
        c.pointer: {x.pointer for x in f.children if x.tag in ("HUSB", "WIFE")}
        for f in fams
        for c in f.children
        if c.tag == "CHIL"
    }
    # the xref map: sorted ids -> P1.. — p-h1=P1, p-h2=P2, p-harper=P3, p-k1=P4, p-k2=P5
    assert "@P1@" in parents_of["@P4@"] and "@P2@" not in parents_of["@P4@"]
    assert "@P2@" in parents_of["@P5@"] and "@P1@" not in parents_of["@P5@"]


def test_role_never_infers_gender() -> None:
    """A person without she/he pronouns is not forced into HUSB by default —
    the pair's position decides."""

    def role(pronouns: str | None, position: int) -> str:
        return GedcomPerson(id="p-x", name="X", pronouns=pronouns).role(position)

    assert role("she/her", 0) == "WIFE"
    assert role("he/him", 1) == "HUSB"
    assert role("they/them", 0) == "HUSB"  # positional, not inferred
    assert role("they/them", 1) == "WIFE"
    assert role(None, 1) == "WIFE"


def test_dated_marriage_exports_as_marr() -> None:
    """A dated spouse edge's date is attested data — it exports as 1 MARR,
    never dropped."""
    archive = Archive(MemoryStore())
    archive.save_identity(
        "people",
        PeopleTable.from_dict(
            {
                "people": [{"id": "p-a", "name": "A"}, {"id": "p-b", "name": "B"}],
                "relationships": [
                    {
                        "a": "p-a",
                        "b": "p-b",
                        "kind": "spouse",
                        "label_a": "spouse",
                        "label_b": "spouse",
                        "date": {"date": "1888-06-20", "precision": "exact"},
                    },
                ],
            }
        ),
    )
    archive.save_identity("places", PlacesTable.from_dict({"places": []}))
    archive.save_identity("themes", ThemesTable.from_dict({"themes": []}))
    text = GedcomDocument.from_archive(archive).to_text()
    assert "1 MARR" in text
    assert "2 DATE 20 JUN 1888" in text
    records = _parse(text)
    fam = [r for r in records if r.tag == "FAM"][0]
    assert any(c.tag == "MARR" for c in fam.children)


def test_dated_marriage_round_trips_onto_the_spouse_edge() -> None:
    """Export emits 1 MARR; import reads it back onto the spouse edge —
    a dated marriage survives the round trip."""
    archive = make_archive()
    archive.save_identity(
        "people",
        PeopleTable.from_dict(
            {
                "people": [{"id": "p-a", "name": "A"}, {"id": "p-b", "name": "B"}],
                "relationships": [
                    {
                        "a": "p-a",
                        "b": "p-b",
                        "kind": "spouse",
                        "label_a": "spouse",
                        "label_b": "spouse",
                        "date": {"date": "1888-06-20", "precision": "exact"},
                    },
                ],
            }
        ),
    )
    archive.save_identity("places", PlacesTable.from_dict({"places": []}))
    archive.save_identity("themes", ThemesTable.from_dict({"themes": []}))
    text = GedcomDocument.from_archive(archive).to_text()
    imported = GedcomDocument.from_text(text).wire_shapes()
    assert [r.to_dict() for r in imported.relationships] == [
        {"a": "p-a", "b": "p-b", "kind": "spouse", "date": {"date": "1888-06-20", "precision": "exact"}}
    ]


def test_residence_place_is_the_name_as_given() -> None:
    """A GEDCOM RESI naming a place outside any place set is only text —
    the island has no destination coupling: the place NAME is written as
    given (a place entity is created for it), never a link, never an
    error (the invented unknown-place ValueError is gone)."""
    text = "\n".join(
        [
            "0 HEAD",
            "0 @I1@ INDI",
            "1 REFN p-a",
            "1 NAME Beatrice",
            "1 RESI",
            "2 DATE FROM 1960 TO 1970",
            "2 PLAC Nowhere-in-Particular",
            "2 NOTE Lived in the village.",
            "0 TRLR",
        ]
    )
    shapes = GedcomDocument.from_text(text).wire_shapes()
    (residence,) = shapes.people[0].residence
    assert residence.place == "Nowhere-in-Particular"  # the name as given
    assert residence.note == "Lived in the village."
    assert [p.name for p in shapes.places] == ["Nowhere-in-Particular"]  # all entries at import, places included
    # the round trip re-emits both the PLAC and the NOTE
    out = GedcomDocument.from_text(text).to_text()
    assert "2 PLAC Nowhere-in-Particular" in out

    assert "2 NOTE Lived in the village." in out
    assert GedcomDocument.from_text(out).wire_shapes() == shapes


def test_one_sided_residence_dates_export_cleanly() -> None:
    """A residence with only one date side emits that side — never a
    dangling 'TO ' (review-bot finding on PR #61: hand-authored
    residences can carry a single side)."""
    doc = GedcomDocument.from_shapes(
        GedcomShapes.from_dict(
            {
                "people": [
                    {
                        "id": "p-a",
                        "name": "Beatrice",
                        "residence": [{"from": "1900", "to": ""}, {"from": "", "to": "1910"}],
                    }
                ],
                "relationships": [],
                "places": [],
            }
        )
    )
    out = doc.to_text()
    assert "2 DATE FROM 1900" in out
    assert "2 DATE TO 1910" in out
    assert "FROM 1900 TO " not in out  # no dangling side
    _parse(out)  # the one-sided dates still parse under the strict grammar


def test_estimated_people_and_edges_export_with_their_evidence() -> None:
    """(user: "Estimated things should be IN along with the
    conversation that generated the estimate, so we know what the evidence
    is for this estimate") — an estimated person and an estimated edge are
    part of the family record — they export, each annotated with a NOTE
    carrying the review conversation's recorded basis (who said it, when,
    their own words). Proposed records still stay out."""
    archive = make_archive()
    archive.save_identity(
        "people",
        PeopleTable.from_dict(
            {
                "people": BASE_PEOPLE
                + [
                    {
                        "id": "p-cousin",
                        "name": "Cousin",
                        "status": "estimated",
                        "basis": {"text": "Mum always said she was a cousin.", "by": "Kid", "when": "2026-08-09"},
                    }
                ],
                "relationships": BASE_RELATIONSHIPS
                + [
                    {
                        "a": "p-mum",
                        "b": "p-cousin",
                        "kind": "parent",
                        "label_a": "child",
                        "label_b": "parent",
                        "status": "estimated",
                    },
                    {
                        "a": "p-mum",
                        "b": "p-stranger",
                        "kind": "parent",
                        "label_a": "child",
                        "label_b": "parent",
                        "status": "proposed",
                    },
                ],
            }
        ),
    )
    archive.save_identity(
        "imports",
        ImportsTable.from_dict(
            {
                "imports": [
                    {
                        "id": "import-documents",
                        "title": "The document import",
                        "status": "pending",
                        "attempts": [
                            {
                                "started": "2026-08-09",
                                "messages": [],
                                "decisions": [
                                    {
                                        "person_id": "p-cousin",
                                        "decision": "estimated",
                                        "when": "2026-08-09",
                                        "basis": {
                                            "text": "Mum always said she was a cousin.",
                                            "by": "Kid",
                                            "when": "2026-08-09",
                                        },
                                    }
                                ],
                            }
                        ],
                    }
                ]
            }
        ),
    )
    text = GedcomDocument.from_archive(archive).to_text()
    records = _parse(text)
    indis = [r for r in records if r.tag == "INDI"]
    cousin = next(r for r in indis if any(c.tag == "NAME" and c.text == "Cousin" for c in r.children))
    assert not any(any(c.tag == "NAME" and c.text == "Stranger" for c in r.children) for r in indis)
    note = next(c.text for c in cousin.children if c.tag == "NOTE")
    assert 'Estimated — from Kid\'s recollection (2026-08-09): "Mum always said she was a cousin."' in note
    fams = [r for r in records if r.tag == "FAM"]
    # the estimated parent edge exports a single-parent FAM with the evidence
    # note; the proposed edge creates nothing
    assert len(fams) == 2
    fam = next(f for f in fams if any(c.tag == "NOTE" and "Estimated" in (c.text or "") for c in f.children))
    assert "from Kid's recollection" in next(c.text for c in fam.children if c.tag == "NOTE")


MAXIMAL70 = Path(__file__).parent / "fixtures" / "maximal70.ged"


def _maximal_shapes() -> GedcomShapes:
    return GedcomDocument.from_text(MAXIMAL70.read_text(encoding="utf-8")).wire_shapes()


def test_maximal70_round_trip_both_directions() -> None:
    """The fixture pins the closed record set: a construct the fixture
    exercises and the export re-emits must have its record; nothing is
    dropped as a parse-time convenience. import -> export -> import is
    identical on the confirmed subset, both directions (export -> import
    -> export is stable too)."""
    shapes = _maximal_shapes()
    # the old importer dropped every record without a REFN (I2/I3/I4) and
    # their edges — the fixture's flag of that error: ids fall back to the
    # record's xref
    assert [p.id for p in shapes.people] == ["1", "I2", "I3", "I4"]
    person = shapes.people[0]
    assert person.name.startswith("Lt. Cmndr. Joseph")
    assert person.aliases == ("John /Doe/", "Aka", "Immigrant Name")
    assert person.dob is not None and person.dod is not None
    assert person.dob.to_dict() == {"date": "2000-01-01", "precision": "exact"}
    assert person.dod.to_dict() == {"date": "2022-03-28", "precision": "exact"}
    assert person.occupations == ("occu",)
    assert [entry.to_dict() for entry in person.residence] == [{"from": "", "to": "", "place": ""}]
    # the F1 family rides the round trip: spouse + parents. The F1-level
    # ASSO (the record's ROLE OTHER association with @I3@) is outside the
    # closed set: the export re-emits only person-level ASSOs, so it has
    # no record (nothing the export re-emits may be dropped — nothing it
    # does not re-emit needs one)
    assert sorted((r.a, r.kind, r.b) for r in shapes.relationships) == [
        ("1", "parent", "I4"),
        ("1", "spouse", "I2"),
        ("I2", "parent", "I4"),
    ]
    spouse = next(r for r in shapes.relationships if r.kind == "spouse")
    assert spouse.date is not None
    assert spouse.date.to_dict() == {"date": "2022-03-27", "precision": "exact"}
    # places: every distinct PLAC payload name becomes a Place — including
    # the nested SOUR DATA payload (the recursive walk)
    assert [p.id for p in shapes.places] == [
        "place",
        "some-city-some-county-some-state-some-country",
        "somewhere",
    ]

    out = GedcomDocument.from_text(MAXIMAL70.read_text(encoding="utf-8")).to_text()
    _parse(out)  # the strict ABNF parse is the standards validation
    assert "0 @PL1@ PLAC" in out and "1 REFN place" in out and "1 NAME Place" in out

    # both directions of the round trip
    assert GedcomDocument.from_text(out).wire_shapes() == shapes
    assert GedcomDocument.from_text(out).to_text() == out


def test_import_writes_the_folder_and_refuses_double_import(tmp_path) -> None:
    """The island is the folder: an import writes the record files into
    the named folder; a target that exists and is non-empty is refused;
    a fresh folder gets an identical structure."""
    import json

    from loft.cli.cli import main

    f1 = tmp_path / "island-1"
    f2 = tmp_path / "island-2"
    assert main(["gedcom", "import", str(MAXIMAL70), str(f1)]) == 0
    assert (f1 / "people.json").is_file() and (f1 / "places.json").is_file()
    assert json.loads((f1 / "places.json").read_text(encoding="utf-8")) == {
        "places": [
            {"id": "place", "name": "Place"},
            {
                "id": "some-city-some-county-some-state-some-country",
                "name": "Some City, Some County, Some State, Some Country",
            },
            {"id": "somewhere", "name": "Somewhere"},
        ]
    }
    # the same file into the SAME folder again is refused (exists, non-empty)
    assert main(["gedcom", "import", str(MAXIMAL70), str(f1)]) == 1
    # ... and a fresh folder gets an identical structure
    assert main(["gedcom", "import", str(MAXIMAL70), str(f2)]) == 0
    assert (f2 / "people.json").read_bytes() == (f1 / "people.json").read_bytes()
    assert (f2 / "places.json").read_bytes() == (f1 / "places.json").read_bytes()


def test_status_faithfulness(tmp_path) -> None:
    """``1 _LOFT_STATUS pending`` marks the record pending; unmarked
    records are not. Pending people, edges and places stay out of the
    export, and re-import of the confirmed subset is identical."""
    text = "\n".join(
        [
            "0 HEAD",
            "0 @I1@ INDI",
            "1 REFN p-a",
            "1 NAME Beatrice",
            "1 _LOFT_STATUS pending",
            "0 @I2@ INDI",
            "1 REFN p-b",
            "1 NAME Edward",
            "0 @F1@ FAM",
            "1 _LOFT_STATUS pending",
            "1 HUSB @I1@",
            "1 WIFE @I2@",
            "0 @PL1@ PLAC",
            "1 NAME Riverfield",
            "1 _LOFT_STATUS pending",
            "0 @PL2@ PLAC",
            "1 NAME Mallowfield",
            "0 TRLR",
        ]
    )
    shapes = GedcomDocument.from_text(text).wire_shapes()
    assert {p.id: p.status for p in shapes.people} == {"p-a": "pending", "p-b": None}
    assert [r.to_dict() for r in shapes.relationships] == [
        {"a": "p-a", "b": "p-b", "kind": "spouse", "status": "pending"}
    ]
    assert [{"id": pl.id, "name": pl.name, "status": pl.status} for pl in shapes.places] == [
        {"id": "mallowfield", "name": "Mallowfield", "status": None},
        {"id": "riverfield", "name": "Riverfield", "status": "pending"},
    ]
    # nothing pending leaves — people, edges, places; the confirmed
    # subset round-trips exactly
    out = GedcomDocument.from_text(text).to_text()
    assert "Beatrice" not in out and "_LOFT_STATUS" not in out
    assert "Riverfield" not in out and "Mallowfield" in out  # the pending PLAC record stays out
    reimported = GedcomDocument.from_text(out).wire_shapes()
    assert reimported.people == tuple(p for p in shapes.people if p.status != "pending")
    assert reimported.places == tuple(p for p in shapes.places if p.status != "pending")


def test_export_four_refusals(tmp_path) -> None:
    """Swapped parameters cannot make a mess: the export refuses before
    writing when the first argument is not an import folder, the
    destination is the import folder or inside it, the destination is an
    existing directory, or an existing file."""
    from loft.cli.cli import main

    island = tmp_path / "island"
    main(["gedcom", "import", str(MAXIMAL70), str(island)])

    # 1. a bare file path, or a folder without the imported structure
    assert main(["gedcom", "export", str(MAXIMAL70), str(tmp_path / "out.ged")]) == 1
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["gedcom", "export", str(empty), str(tmp_path / "out.ged")]) == 1
    # 2. the destination is the import folder or any path inside it
    assert main(["gedcom", "export", str(island), str(island)]) == 1
    assert main(["gedcom", "export", str(island), str(island / "inside.ged")]) == 1
    # 3. an existing directory, 4. an existing file
    dest_dir = tmp_path / "dest-dir"
    dest_dir.mkdir()
    assert main(["gedcom", "export", str(island), str(dest_dir)]) == 1
    existing = tmp_path / "existing.ged"
    existing.write_text("already here", encoding="utf-8")
    assert main(["gedcom", "export", str(island), str(existing)]) == 1
    assert existing.read_text(encoding="utf-8") == "already here"

    # a clean destination exports the confirmed subset
    out = tmp_path / "out.ged"
    assert main(["gedcom", "export", str(island), str(out)]) == 0
    assert out.exists()


def test_export_reads_the_folder() -> None:
    """Export re-emits the confirmed subset from the folder's record
    files — the round trip through the folder is the same document."""
    doc = GedcomDocument.from_text(MAXIMAL70.read_text(encoding="utf-8"))
    assert doc.to_text() == GedcomDocument.from_shapes(doc.wire_shapes()).to_text()


def test_person_association_role_round_trips() -> None:
    """A person-level ASSO (GEDCOM 7's ROLE, the earlier RELA) becomes an
    edge of its label — and re-emits as an ASSO, so the closed set holds
    for associations too."""
    text = "\n".join(
        [
            "0 HEAD",
            "0 @I1@ INDI",
            "1 REFN p-a",
            "1 NAME Beatrice",
            "1 ASSO @I2@",
            "2 ROLE OTHER",
            "0 @I2@ INDI",
            "1 REFN p-b",
            "1 NAME Edward",
            "0 TRLR",
        ]
    )
    shapes = GedcomDocument.from_text(text).wire_shapes()
    assert [r.to_dict() for r in shapes.relationships] == [{"a": "p-a", "b": "p-b", "kind": "other"}]
    out = GedcomDocument.from_text(text).to_text()
    assert "1 ASSO @P2@" in out and "2 RELA other" in out
    assert GedcomDocument.from_text(out).wire_shapes() == shapes


def test_import_refuses_a_regular_file_target(tmp_path) -> None:
    """A swapped import argument (a bare file as the folder) refuses
    cleanly — never a NotADirectoryError traceback (review-bot finding
    on PR #61)."""
    from loft.cli.cli import main

    file_target = tmp_path / "existing.txt"
    file_target.write_text("not a folder", encoding="utf-8")
    assert main(["gedcom", "import", str(MAXIMAL70), str(file_target)]) == 1
    assert file_target.read_text(encoding="utf-8") == "not a folder"  # untouched


def test_export_refuses_a_missing_parent_directory(tmp_path) -> None:
    """A destination whose parent directory does not exist is refused
    cleanly — never a FileNotFoundError traceback (the swapped/mistyped
    path case the refusals guard against; review-bot finding)."""
    from loft.cli.cli import main

    island = tmp_path / "island"
    main(["gedcom", "import", str(MAXIMAL70), str(island)])
    missing = tmp_path / "no-such-dir" / "out.ged"
    assert main(["gedcom", "export", str(island), str(missing)]) == 1
    assert not missing.exists()


def test_places_sort_by_id_not_name() -> None:
    """The island's places file is id-ordered like every other record
    file — a PLAC record whose REFN does not sort like its name must not
    reorder the table (review-bot finding on PR #61)."""
    text = "\n".join(
        [
            "0 HEAD",
            "0 @PL1@ PLAC",
            "1 REFN zzz",
            "1 NAME Alpha",
            "0 @PL2@ PLAC",
            "1 REFN aaa",
            "1 NAME Zebra",
            "0 TRLR",
        ]
    )
    places = GedcomDocument.from_text(text).wire_shapes().places
    assert [p.id for p in places] == ["aaa", "zzz"]
    assert [p.name for p in places] == ["Zebra", "Alpha"]


def test_existing_folder_target_any_content_is_refused(tmp_path) -> None:
    """The import refusal is 'exists and is non-empty' — an EMPTY existing
    folder is a legal target (the double-import test covers the refusal);
    a folder with any content, even unrelated, is refused."""
    from loft.cli.cli import main

    cluttered = tmp_path / "cluttered"
    cluttered.mkdir()
    (cluttered / "notes.txt").write_text("unrelated", encoding="utf-8")
    assert main(["gedcom", "import", str(MAXIMAL70), str(cluttered)]) == 1
    empty = tmp_path / "empty-target"
    empty.mkdir()
    assert main(["gedcom", "import", str(MAXIMAL70), str(empty)]) == 0


def test_the_iso_forms_render_as_their_gedcom_payload() -> None:
    """The payload renders from the parsed parts, so the GEDCOM we export and the
    DateValue the rows store read one parse of the date (`GedcomDate.parts`)."""
    assert GedcomDate("1888-06-20").payload() == "20 JUN 1888"
    assert GedcomDate("1938-06").payload() == "JUN 1938"
    assert GedcomDate("1881").payload() == "1881"
    assert GedcomDate("1938-6").payload() == "JUN 1938"  # the library accepts an unpadded month
    assert GedcomDate("(about the war)").payload() == "(about the war)"  # a date the forms do not state


def test_an_impossible_date_states_no_parts() -> None:
    assert DateValue.parts("1938-13") == {}
    assert DateValue.parts("1938-02-30") == {}
    assert DateValue.parts("20 JUN 1888") == {}  # a payload form: from_payload converts it first


def test_every_date_value_form_round_trips_through_the_gedcom_adapter() -> None:
    """Spike 33: every DateValue form — exact, year, month, about,
    estimated, calculated, before/after/between, period, phrase and a
    non-Gregorian calendar — goes out as GEDCOM payload and comes back equal."""
    from loft.document.date_text import date_text

    cases = [
        DateValue.from_legacy("1963-05-14", "exact"),
        DateValue.from_legacy("1963", "year"),
        DateValue.from_legacy("1963-05", "month"),
        DateValue.from_legacy("1963-05-14", "approx"),
        DateValue.from_legacy("1881", "before"),
        DateValue.from_legacy("1917", "after"),
        DateValue.from_legacy("1880", "between", "1881"),
        DateValue.from_legacy("1960-01-01", "period", "1970-01-01"),
        DateValue.from_legacy("1963", "exact", phrase="the summer of 1963"),
        DateValue(
            calendar="julian",
            type="date",
            qualifier=None,
            range_=None,
            from_={"year": 1900, "month": 2, "day": 3},
            to=None,
            phrase=None,
        ),
        DateValue(
            calendar="gregorian",
            type="date",
            qualifier="estimated",
            range_=None,
            from_={"year": 1900},
            to=None,
            phrase=None,
        ),
        DateValue(
            calendar="gregorian",
            type="date",
            qualifier="calculated",
            range_=None,
            from_={"year": 1900},
            to=None,
            phrase=None,
        ),
    ]
    for value in cases:
        payload = GedcomDate.from_value(value).payload()
        back = GedcomDate.from_payload(payload).to_value()
        assert back == value, (payload, value, back)
    assert date_text(cases[3]) == "about 14 May 1963"
    assert date_text(cases[7]) == "from 1 January 1960 to 1 January 1970"
    assert date_text(cases[8]) == "the summer of 1963"
    assert date_text(cases[9]) == "3 February 1900 (julian)"
    assert date_text(cases[10]) == "1900 (estimated)"
    assert date_text(cases[11]) == "1900 (calculated)"


def test_the_island_wire_carries_richer_dates_as_date_json_and_back() -> None:
    value = DateValue(
        calendar="gregorian",
        type="date",
        qualifier="estimated",
        range_=None,
        from_={"year": 1900},
        to=None,
        phrase=None,
    )
    wire = GedcomDate.from_value(value).to_dict()
    assert "date_json" in wire and wire["date_text"] == "1900 (estimated)"
    assert GedcomDate.from_dict(wire).to_value() == value
