"""Tests for the two-app sync contract: the confirmation shape, the
frontend's catch-up outbox, the draft payloads, and the shared
confirmation write path — all deterministic, no models, no network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from document.word import Word
from pipeline.api.sync import (
    ConfirmationPayload,
    Outbox,
    demote_stale_jobs,
    draft_payloads,
    page_job_state,
    record_confirmation,
    reprocess_page_transcription,
    rotate_page,
    set_page_job,
)
from pipeline.boundary import Boundary
from pipeline.detect.reader import Reading
from pipeline.detection import Detection
from pipeline.layout import Layout, build_layout
from pipeline.model.token_usage import TokenUsage
from pipeline.model.vlm_answer import VlmAnswer
from pipeline.registry import RegistryError
from pipeline.transcribe.printed import TranscriptRead
from tools.archive import Archive
from tools.atomic import atomic_write
from tools.store import DiskStore


def _confirmation(**overrides: object) -> dict[str, object]:
    return {
        "batch_id": "adopt-0001",
        "doc_index": 1,
        "pages": ["p1.jpg", "p2.jpg"],
        "text": "Chère Maman.",
        "status": "confirmed",
        "confirmed_at": "2026-08-14T00:00:00Z",
        "title": "A letter to Maman",
        "date": "1963-05-14",
        "date_precision": "exact",
        **overrides,
    }


def test_validate_confirmation_accepts_the_shape() -> None:
    assert ConfirmationPayload.validate(_confirmation())["status"] == "confirmed"


def test_validate_confirmation_rejects_bad_shapes() -> None:
    with pytest.raises(ValueError, match="missing fields"):
        ConfirmationPayload.validate({"pages": []})
    with pytest.raises(ValueError, match="status"):
        ConfirmationPayload.validate(_confirmation(status="maybe"))
    with pytest.raises(ValueError, match="pages"):
        ConfirmationPayload.validate(_confirmation(pages=[]))


def test_validate_confirmation_rejects_a_page_that_is_not_a_name() -> None:
    """A page name is a safe relative path: a pile scanned into a dated
    subfolder keeps its nested name, while traversal, absolute paths and empty
    segments fail the read."""
    for bad in ("../p1.jpg", "/p1.jpg", "sub//p1.jpg", "sub/../p1.jpg", "..", "p1.jpg\u0000", ""):
        with pytest.raises(ValueError, match="pages"):
            ConfirmationPayload.validate(_confirmation(pages=["p1.jpg", bad]))
    # a non-string is no name at all
    with pytest.raises(ValueError, match="pages"):
        ConfirmationPayload.validate(_confirmation(pages=["p1.jpg", 7]))


def test_validate_confirmation_accepts_a_nested_page_name() -> None:
    """A pile scanned into a dated subfolder keeps its relative page names."""
    assert ConfirmationPayload.validate(_confirmation(pages=["2026-08-17/p1.jpg"]))["pages"] == ["2026-08-17/p1.jpg"]


def test_validate_confirmation_keeps_the_phone_export_spelling() -> None:
    """A duplicate export arrives as "name~2.jpg" — the guard must accept the
    real scan, not just reject the hostile name."""
    assert ConfirmationPayload.validate(_confirmation(pages=["p1.jpg", "p1~2.jpg"]))["pages"] == [
        "p1.jpg",
        "p1~2.jpg",
    ]


def test_validate_confirmation_rejects_non_integer_doc_index() -> None:
    # a float (1e309 -> OverflowError in the receiver's int()) or a bool
    # would 500 instead of 400
    with pytest.raises(ValueError, match="doc_index"):
        ConfirmationPayload.validate(_confirmation(doc_index=1.5))
    with pytest.raises(ValueError, match="doc_index"):
        ConfirmationPayload.validate(_confirmation(doc_index=1e309))
    with pytest.raises(ValueError, match="doc_index"):
        ConfirmationPayload.validate(_confirmation(doc_index=True))
    with pytest.raises(ValueError, match="doc_index"):
        ConfirmationPayload.validate(_confirmation(doc_index=0))
    with pytest.raises(ValueError, match="doc_index"):
        ConfirmationPayload.validate(_confirmation(doc_index=-2))


def test_validate_confirmation_accepts_a_rejection_without_text() -> None:
    # record_confirmation treats text=None as the rejection marker — the
    # validator must not demand a string for it
    payload = ConfirmationPayload.validate(_confirmation(status="rejected", text=None))
    assert payload["status"] == "rejected"
    with pytest.raises(ValueError, match="text"):
        ConfirmationPayload.validate(_confirmation(text=None))  # a CONFIRM needs the text


def test_outbox_catch_up_add_pending_mark_received(tmp_path: Path) -> None:
    outbox = Outbox(tmp_path / "outbox")
    item_id = outbox.add(_confirmation())
    pending = outbox.pending()
    assert [(i, p["status"]) for i, p in pending] == [(item_id, "confirmed")]
    outbox.mark_received([item_id])
    assert outbox.pending() == []
    assert list(tmp_path.glob("outbox/*.tmp")) == []  # atomic writes leave no temp siblings


def test_outbox_mark_received_rejects_traversal(tmp_path: Path) -> None:
    outbox = Outbox(tmp_path / "outbox")
    (tmp_path / "outbox").mkdir()
    victim = tmp_path / "victim.json"
    victim.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid outbox item id"):
        outbox.mark_received(["../../victim"])
    assert victim.exists()  # nothing outside the outbox was touched


def test_draft_payloads_serves_the_review_surface(tmp_path: Path) -> None:
    guess = tmp_path / "adopt-0001" / "ocr-guess"
    guess.mkdir(parents=True)
    (guess / "p1.txt").write_text("Chère Maman.", encoding="utf-8")
    (guess / "boundaries.json").write_text(
        json.dumps([{"pages": ["p1.jpg"], "greeting": "Chère Maman.", "signoff": None}]),
        encoding="utf-8",
    )
    drafts = draft_payloads("adopt-0001", tmp_path)
    assert drafts[0]["texts"]["p1.jpg"] == "Chère Maman."
    assert drafts[0]["greeting"] == "Chère Maman."


def test_draft_payloads_never_serves_a_bad_layout(tmp_path: Path) -> None:
    """Fail-fast (2026-08-17): a layout with a degenerate or out-of-image
    box is NOT served to the review surface — the page keeps its text but
    loses the layout, and a loud ``layout_errors`` marker names the
    violation. Wrong boxes must never reach the reviewer."""
    guess = tmp_path / "adopt-0001" / "ocr-guess"
    guess.mkdir(parents=True)
    (guess / "p1.txt").write_text("line one", encoding="utf-8")
    (guess / "p1.layout.json").write_text(
        json.dumps(
            {
                "page": "p1.jpg",
                "width": 100,
                "height": 100,
                "lines": [{"index": 0, "text": "line one", "box": [0, 0, 500, 10], "conf": 1.0, "words": []}],
                "unmatched": [],
            }
        ),
        encoding="utf-8",
    )
    (guess / "boundaries.json").write_text(
        json.dumps([{"pages": ["p1.jpg"], "greeting": None, "signoff": None}]),
        encoding="utf-8",
    )
    drafts = draft_payloads("adopt-0001", tmp_path)
    assert drafts[0]["layouts"] == {}  # the bad layout is not served
    assert "line one" in drafts[0]["texts"]["p1.jpg"]  # the text still shows
    assert drafts[0]["layout_errors"]["p1.jpg"], "the violation is named loudly"


def test_draft_payloads_places_each_point_with_a_caret(tmp_path: Path) -> None:
    """The point reaches the review with its page-space caret: the gap after
    the target row's word the quote resolved to, computed from the corrected
    row's own word boxes. The view draws the point; it never places one."""
    guess = tmp_path / "adopt-0001" / "ocr-guess"
    guess.mkdir(parents=True)
    (guess / "p1.rows.json").write_text(
        json.dumps(
            {
                "page": "p1.jpg",
                "width": 1200,
                "height": 200,
                "lines": [
                    {
                        "index": 0,
                        "text": "we played the Viols who",
                        "box": [0, 0, 1200, 40],
                        "orientation": 0,
                        "box_source": "rows-adjusted",
                        "words": [],
                        "kind": "body",
                    },
                    {
                        "index": 1,
                        "text": "my dear",
                        "box": [1000, 50, 1100, 90],
                        "orientation": 0,
                        "box_source": "rows-adjusted",
                        "words": [],
                        "kind": "interjection",
                        "interjection": {"target_row": 1, "char_offset": 19, "state": "proposed"},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (guess / "p1.row-adjustments.json").write_text(json.dumps({"lines": [[[0.0, 0.1], [1.0, 0.1]]]}), encoding="utf-8")
    (guess / "p1.rows-adjusted.json").write_text(
        json.dumps(
            {
                "rows": [
                    {
                        "id": "seg-1",
                        "kind": "body",
                        "number": 1,
                        "word_boxes": [
                            {"x0": 0, "y0": 0, "x1": 100, "y1": 40},
                            {"x0": 200, "y0": 0, "x1": 300, "y1": 40},
                            {"x0": 400, "y0": 0, "x1": 500, "y1": 40},
                            {"x0": 700, "y0": 0, "x1": 900, "y1": 40},
                            {"x0": 1000, "y0": 0, "x1": 1100, "y1": 40},
                        ],
                        "band": {"x0": 0, "y0": 0, "x1": 1100, "y1": 40},
                        "text": "we played the Viols who",
                        "stage": "raw",
                    },
                    {
                        "id": "seg-2",
                        "kind": "interjection",
                        "number": 2,
                        "word_boxes": [{"x0": 1000, "y0": 50, "x1": 1100, "y1": 90}],
                        "band": {"x0": 1000, "y0": 50, "x1": 1100, "y1": 90},
                        "text": "my dear",
                        "stage": "raw",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    (guess / "boundaries.json").write_text(
        json.dumps([{"pages": ["p1.jpg"], "greeting": None, "signoff": None}]), encoding="utf-8"
    )
    drafts = draft_payloads("adopt-0001", tmp_path)
    point = drafts[0]["layouts"]["p1.jpg"]["lines"][1]["interjection"]
    assert point["after"] == 4  # "we played the Viols"
    assert point["caret"] == [950.0, 20.0]  # the gap between "Viols" and "who"


def test_draft_payloads_falls_back_when_the_boxes_and_words_disagree(tmp_path: Path) -> None:
    """The correction's row and the reading's line can carry different word
    counts (a merged or dropped token). Indexing the line's word offset into
    those boxes put the caret in the middle of a word; a mismatch falls back
    to the line's own text count, so a point after the last word is the line's
    end."""
    guess = tmp_path / "adopt-0001" / "ocr-guess"
    guess.mkdir(parents=True)
    text = "The old hall hosted the Mallowfield Winter Concert Series"
    (guess / "p1.rows.json").write_text(
        json.dumps(
            {
                "page": "p1.jpg",
                "width": 900,
                "height": 80,
                "lines": [
                    {"index": 0, "text": text, "box": [0, 0, 900, 40], "orientation": 0, "words": [], "kind": "body"},
                    {
                        "index": 1,
                        "text": "This",
                        "box": [0, 40, 100, 80],
                        "orientation": 0,
                        "words": [],
                        "kind": "interjection",
                        "interjection": {"target_row": 1, "char_offset": len(text), "state": "proposed"},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (guess / "p1.row-adjustments.json").write_text(json.dumps({"lines": [[[0.0, 0.1], [1.0, 0.1]]]}), encoding="utf-8")
    boxes = [{"x0": i * 80, "y0": 0, "x1": i * 80 + 70, "y1": 40} for i in range(10)]
    (guess / "p1.rows-adjusted.json").write_text(
        json.dumps(
            {
                "rows": [
                    {
                        "id": "seg-1",
                        "kind": "body",
                        "number": 1,
                        "word_boxes": boxes,
                        "band": {"x0": 0, "y0": 0, "x1": 900, "y1": 40},
                        "text": text,
                        "stage": "raw",
                    },
                    {
                        "id": "seg-2",
                        "kind": "interjection",
                        "number": 2,
                        "word_boxes": [],
                        "band": {"x0": 0, "y0": 40, "x1": 100, "y1": 80},
                        "text": "This",
                        "stage": "raw",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    (guess / "boundaries.json").write_text(
        json.dumps([{"pages": ["p1.jpg"], "greeting": None, "signoff": None}]), encoding="utf-8"
    )
    drafts = draft_payloads("adopt-0001", tmp_path)
    point = drafts[0]["layouts"]["p1.jpg"]["lines"][1]["interjection"]
    assert point["after"] == 9
    # the 10th box is the interjection's own word ("This") detected in the
    # target row; the point after the 9th READING word is before it
    assert point["caret"] == [716.0, 20.0]


def test_draft_payloads_carries_the_layout_when_the_pass_has_run(tmp_path: Path) -> None:
    """TECHSPEC §16.16: the drafts payload gains the per-page layout (line
    boxes + per-word confidence) once the layout pass has written it —
    absent layouts stay absent, never fabricated."""
    guess = tmp_path / "adopt-0001" / "ocr-guess"
    guess.mkdir(parents=True)
    (guess / "p1.txt").write_text("line one\nline two", encoding="utf-8")
    (guess / "p1.layout.json").write_text(
        json.dumps(
            {
                "page": "p1.jpg",
                "width": 100,
                "height": 100,
                "lines": [{"index": 0, "text": "line one", "box": [0, 0, 50, 10], "conf": 1.0, "words": []}],
                "unmatched": [],
            }
        ),
        encoding="utf-8",
    )
    (guess / "boundaries.json").write_text(
        json.dumps([{"pages": ["p1.jpg"], "greeting": None, "signoff": None}]),
        encoding="utf-8",
    )
    drafts = draft_payloads("adopt-0001", tmp_path)
    assert drafts[0]["layouts"]["p1.jpg"]["lines"][0]["text"] == "line one"
    assert drafts[0]["layouts"]["p1.jpg"]["lines"][0]["box"] == [0, 0, 50, 10]
    # a page without a layout file contributes no entry
    assert set(drafts[0]["layouts"]) == {"p1.jpg"}
    # the covered orientations: a plain layout (no per-line orientation
    # fields) was read at the image's upright — [0]; absent layouts have
    # nothing covered (any rotate queues the old path)
    assert drafts[0]["orientations"] == {"p1.jpg": [0]}


def test_draft_payloads_carries_the_layout_revision(tmp_path: Path) -> None:
    """The drafts payload carries each layout's revision (the store version
    at write) so the review surface can DETECT a stale layout — a rebuild
    bumps the revision, and the client refreshes when the payload's
    revision differs from the one it rendered."""
    from pipeline.store import PipelineStore

    guess = tmp_path / "adopt-0001" / "ocr-guess"
    guess.mkdir(parents=True)
    (guess / "p1.txt").write_text("line one", encoding="utf-8")
    (guess / "boundaries.json").write_text(
        json.dumps([{"pages": ["p1.jpg"], "greeting": None, "signoff": None}]),
        encoding="utf-8",
    )
    store = PipelineStore(tmp_path)
    layout = {"page": "p1.jpg", "width": 100, "height": 100, "lines": [], "unmatched": []}
    path = "adopt-0001/ocr-guess/p1.layout.json"
    Layout.from_dict(layout).write_store(store, path)
    drafts = draft_payloads("adopt-0001", tmp_path)
    assert drafts[0]["layouts"]["p1.jpg"]["revision"] == 1


def test_draft_payloads_reports_the_multi_orientations(tmp_path: Path) -> None:
    """VR15: the combined layout's per-line orientations are the covered
    set the review surface uses for the view-only rotate rule — the
    postcard's 0° message + 270° address block."""
    guess = tmp_path / "adopt-0001" / "ocr-guess"
    guess.mkdir(parents=True)
    (guess / "p1.txt").write_text("We are from beauford", encoding="utf-8")
    (guess / "p1.layout.json").write_text(
        json.dumps(
            {
                "page": "p1.jpg",
                "width": 100,
                "height": 100,
                "lines": [
                    {
                        "index": 0,
                        "text": "We are from beauford",
                        "box": [0, 0, 50, 10],
                        "conf": 1.0,
                        "orientation": 0,
                        "words": [],
                    },
                    {
                        "index": 1,
                        "text": "HARBOTTLE, MORPETH",
                        "box": [60, 0, 70, 100],
                        "conf": 1.0,
                        "orientation": 270,
                        "words": [],
                    },
                ],
                "unmatched": [],
            }
        ),
        encoding="utf-8",
    )
    (guess / "boundaries.json").write_text(
        json.dumps([{"pages": ["p1.jpg"], "greeting": None, "signoff": None}]),
        encoding="utf-8",
    )
    drafts = draft_payloads("adopt-0001", tmp_path)
    assert drafts[0]["orientations"] == {"p1.jpg": [0, 270]}


def _registered_batch(tmp_path: Path, registry: Path) -> None:
    registry.mkdir()
    (registry / "adopt-0001.json").write_text(
        json.dumps({"batch_id": "adopt-0001", "path": str(tmp_path), "status": "review", "boundaries": None}),
        encoding="utf-8",
    )


def _archive(tmp_path: Path) -> Archive:
    return Archive(DiskStore(tmp_path / "archive"))


def test_record_confirmation_mints_the_item_and_updates_the_registry(tmp_path: Path) -> None:
    registry = tmp_path / "registry"
    _registered_batch(tmp_path, registry)
    document = Boundary(pages=["p1.jpg"])

    item_id = record_confirmation(
        "adopt-0001",
        1,
        document,
        "Chère Maman.",
        archive=_archive(tmp_path),
        title="A letter to Maman",
        date="1963-05-14",
        date_precision="exact",
        registry_dir=registry,
    )
    rejection = record_confirmation(
        "adopt-0001", 2, Boundary(pages=["p2.jpg"]), None, archive=_archive(tmp_path), registry_dir=registry
    )

    assert (item_id, rejection) == ("doc-1963-05-14", "")
    record = json.loads((registry / "adopt-0001.json").read_text(encoding="utf-8"))
    assert record["boundaries"] == [
        {
            "pages": ["p1.jpg"],
            "greeting": None,
            "signoff": None,
            "status": "confirmed",
            "item_id": "doc-1963-05-14",
        },
        {"pages": ["p2.jpg"], "greeting": None, "signoff": None, "status": "rejected"},
    ]
    transcription = tmp_path / "archive" / "assets" / "doc-1963-05-14" / "transcription.txt"
    assert transcription.read_text(encoding="utf-8") == "Chère Maman."
    assert (tmp_path / "archive" / "assets" / "doc-1963-05-14" / "item.json").is_file()


def test_record_confirmation_replaces_by_pages(tmp_path: Path) -> None:
    registry = tmp_path / "registry"
    _registered_batch(tmp_path, registry)
    archive = _archive(tmp_path)
    first = Boundary(pages=["p1.jpg"])
    record_confirmation(
        "adopt-0001",
        1,
        first,
        "v1",
        archive=archive,
        title="A letter",
        date="1963-05-14",
        date_precision="exact",
        registry_dir=registry,
    )
    record_confirmation(
        "adopt-0001",
        1,
        first,
        "v2",
        archive=archive,
        title="A letter",
        date="1963-05-14",
        date_precision="exact",
        registry_dir=registry,
    )
    record = json.loads((registry / "adopt-0001.json").read_text(encoding="utf-8"))
    assert len(record["boundaries"]) == 1  # same pages → replaced, not duplicated


def test_record_confirmation_rejects_unknown_batch_without_writing(tmp_path: Path) -> None:
    # a confirmation for a batch the backend never adopted must neither
    # fabricate a record nor leave a review-output file — RegistryError -> 4xx
    registry = tmp_path / "registry"
    registry.mkdir()
    with pytest.raises(RegistryError):
        record_confirmation(
            "adopt-9999",
            1,
            Boundary(pages=["p1.jpg"]),
            "text",
            archive=_archive(tmp_path),
            title="A letter",
            date="1963-05-14",
            date_precision="exact",
            registry_dir=registry,
        )
    assert not (tmp_path / "archive").exists()  # nothing minted for the unknown batch


def test_safe_page_name_allows_phone_suffixes_and_nested_piles(tmp_path: Path) -> None:
    """Phone export duplicates arrive as "name~2.jpg", and a pile scanned into
    a dated subfolder keeps its relative page name. Traversal stays blocked."""
    from pipeline.api.sync import safe_page_name

    assert safe_page_name("1782635795946-5f7905a9~2.jpg")
    assert safe_page_name("plain-name.jpg")
    assert safe_page_name("2026-08-17/2026-08-17-01.jpg")
    assert not safe_page_name("../etc/passwd")
    assert not safe_page_name("2026-08-17/../etc/passwd")
    assert not safe_page_name("/etc/passwd")
    assert not safe_page_name("a//b.jpg")
    assert not safe_page_name("..")


def test_draft_payloads_rejects_unsafe_page_names(tmp_path: Path) -> None:
    # page names from boundaries.json become path segments — a separator or ".."
    # must fail closed (defense-in-depth; the pipeline writes only plain names)
    guess = tmp_path / "adopt-0001" / "ocr-guess"
    guess.mkdir(parents=True)
    (guess / "boundaries.json").write_text(json.dumps([{"pages": ["../etc/passwd"]}]), encoding="utf-8")
    with pytest.raises(ValueError):
        draft_payloads("adopt-0001", tmp_path)
    (guess / "boundaries.json").write_text(json.dumps([{"pages": [".."]}]), encoding="utf-8")
    with pytest.raises(ValueError):
        draft_payloads("adopt-0001", tmp_path)


def test_draft_payloads_serves_a_nested_page_name(tmp_path: Path) -> None:
    """A pile scanned into a dated subfolder keeps its relative page name; the
    drafts read finds the text beside it and the review surface can render it."""
    guess = tmp_path / "adopt-0001" / "ocr-guess"
    guess.mkdir(parents=True)
    (guess / "p1.txt").write_text("Dear Mum", encoding="utf-8")
    (guess / "boundaries.json").write_text(json.dumps([{"pages": ["2026-08-17/p1.jpg"]}]), encoding="utf-8")
    drafts = draft_payloads("adopt-0001", tmp_path)
    assert drafts[0]["pages"] == ["2026-08-17/p1.jpg"]
    assert drafts[0]["texts"] == {"2026-08-17/p1.jpg": "Dear Mum"}


def test_rotate_page_remaps_the_words(tmp_path: Path) -> None:
    """A rotation remaps the reading's words with the rows — the drawn-lines
    correction groups those words on the rotated page, so a words file left
    in the old frame would build the rows at the wrong angle."""
    batch = tmp_path / "adopt-0002"
    (batch / "oriented").mkdir(parents=True)
    (batch / "ocr-guess").mkdir(parents=True)
    Image.new("RGB", (600, 1600), "white").save(batch / "oriented" / "p1.jpg")
    (batch / "ocr-guess" / "p1.rows.json").write_text(
        json.dumps(
            {
                "page": "p1.jpg",
                "width": 600,
                "height": 1600,
                "rotation": 0,
                "revision": 1,
                "lines": [{"index": 0, "text": "one", "box": [50, 400, 550, 500], "words": []}],
            }
        ),
        encoding="utf-8",
    )
    (batch / "ocr-guess" / "p1.words.json").write_text(
        json.dumps(
            {"words": [{"x0": 60, "y0": 410, "x1": 200, "y1": 480, "line": 0, "baseline": 480, "waistline": 410}]}
        ),
        encoding="utf-8",
    )

    assert rotate_page("adopt-0002", "p1.jpg", 1, tmp_path) is True

    words = json.loads((batch / "ocr-guess" / "p1.words.json").read_text(encoding="utf-8"))["words"]
    # the same rigid remap as the rows: (x, y) -> (height - y, x)
    assert [words[0][k] for k in ("x0", "y0", "x1", "y1")] == [1120, 60, 1190, 200]
    assert (words[0]["waistline"], words[0]["baseline"]) == (60, 200)  # the rotated box's own edges


def test_rotate_page_drops_the_drawn_lines(tmp_path: Path) -> None:
    """The correction describes boxes in the pre-turn frame; after the turn it
    no longer sits on the writing, so the rotate drops it with the rows it
    made (the fresh read proposes the rows again)."""
    batch = tmp_path / "adopt-0002"
    (batch / "oriented").mkdir(parents=True)
    (batch / "ocr-guess").mkdir(parents=True)
    Image.new("RGB", (600, 1600), "white").save(batch / "oriented" / "p1.jpg")
    (batch / "ocr-guess" / "p1.rows.json").write_text(
        json.dumps({"page": "p1.jpg", "width": 600, "height": 1600, "rotation": 0, "revision": 1, "lines": []}),
        encoding="utf-8",
    )
    drawn = batch / "ocr-guess" / "p1.row-adjustments.json"
    drawn.write_text(json.dumps({"lines": [[[0.1, 0.1], [0.9, 0.1]]]}), encoding="utf-8")
    (batch / "ocr-guess" / "p1.rows-adjusted.json").write_text(json.dumps({"rows": []}), encoding="utf-8")

    assert rotate_page("adopt-0002", "p1.jpg", 1, tmp_path) is True

    assert not drawn.exists()
    assert not (batch / "ocr-guess" / "p1.rows-adjusted.json").exists()


def test_rotate_page_fixes_the_orientation(tmp_path: Path) -> None:
    """The reviewer's orientation fix (2026-08-16): rotate the page by
    quarter-turns CW and re-anchor the layout in place — the transcription
    and flags stay (the rotation is a rigid remap; the words are
    rotation-invariant)."""
    batch = tmp_path / "adopt-0001"
    (batch / "oriented").mkdir(parents=True)
    (batch / "ocr-guess").mkdir(parents=True)
    image = Image.new("RGB", (600, 1600), "white")
    for x in range(0, 10):
        for y in range(0, 10):
            image.putpixel((x, y), (255, 0, 0))  # a red block at the top-left
    image.save(batch / "oriented" / "p1.jpg")
    layout = build_layout(
        "p1.jpg",
        600,
        1600,
        "line one\nline two",
        [
            Detection(box=[50, 400, 550, 900], text="line one", score=0.9, words=[]),
            Detection(box=[50, 1000, 550, 1500], text="noise", score=0.5, words=[]),
        ],
    )
    layout.write(batch / "ocr-guess" / "p1.layout.json")
    (batch / "ocr-guess" / "p1.selfreport.json").write_text(json.dumps([{"line": 1, "word": "one"}]), encoding="utf-8")

    rotate_page("adopt-0001", "p1.jpg", 1, tmp_path)

    rotated = Image.open(batch / "oriented" / "p1.jpg")
    assert rotated.size == (1600, 600)  # 90° CW swaps the dims
    # the original top-left block lands at the top-right after CW 90
    # (JPEG is lossy — the check tolerates the compression)
    pixel = rotated.getpixel((1594, 4))
    assert isinstance(pixel, tuple) and len(pixel) >= 3
    assert pixel[0] > 200 and pixel[1] < 60 and pixel[2] < 60
    new_layout = json.loads((batch / "ocr-guess" / "p1.layout.json").read_text(encoding="utf-8"))
    assert new_layout["width"] == 1600
    assert new_layout["height"] == 600
    # the first line's box: [50, 400, 550, 900] -> [h-y1, x0, h-y0, x1]
    assert new_layout["lines"][0]["box"] == [700, 50, 1200, 550]
    assert new_layout["lines"][0]["text"] == "line one"
    assert new_layout["rotation"] == 90  # the cumulative applied rotation
    # the selfreport flags survive the rotation
    assert new_layout["lines"][0]["words"][1]["conf"] == 0.0  # "one"


def test_rotate_page_preserves_the_per_line_orientations(tmp_path: Path) -> None:
    """Each segment's orientation is stored as data, and the reviewer's page
    rotation remaps it WITH the boxes — a 90° CW turn takes upright text
    to 90 and a 270 margin note to 0 (now upright). The rebuild must never
    drop the field: the drafts' covered-orientation set (VR15) and the
    aspect gate both read it."""
    batch = tmp_path / "adopt-0001"
    (batch / "oriented").mkdir(parents=True)
    (batch / "ocr-guess").mkdir(parents=True)
    Image.new("RGB", (100, 100), "white").save(batch / "oriented" / "p1.jpg")
    layout = {
        "page": "p1.jpg",
        "width": 100,
        "height": 100,
        "lines": [
            {
                "index": 0,
                "text": "We are from beauford",
                "box": [5, 40, 95, 55],
                "conf": 1.0,
                "orientation": 0,
                "words": [],
                "box_source": "segment",
            },
            {
                "index": 1,
                "text": "HARBOTTLE MORPETH",
                "box": [70, 5, 85, 95],
                "conf": 1.0,
                "orientation": 270,
                "words": [],
                "box_source": "segment",
            },
        ],
        "unmatched": [],
    }
    Layout.from_dict(layout).write(batch / "ocr-guess" / "p1.layout.json")

    rotate_page("adopt-0001", "p1.jpg", 1, tmp_path)

    new_layout = json.loads((batch / "ocr-guess" / "p1.layout.json").read_text(encoding="utf-8"))
    assert [line["text"] for line in new_layout["lines"]] == ["We are from beauford", "HARBOTTLE MORPETH"]
    # the orientation data is remapped with the rigid turn, never dropped
    assert [line["orientation"] for line in new_layout["lines"]] == [90, 0]


def test_rotate_page_is_idempotent_and_cumulative(tmp_path: Path) -> None:
    """The sync intents are the DESIRED cumulative rotation — a retried
    intent (the same quarters again) is a no-op, and two presses add up
    (offline queues must not over-rotate on redelivery)."""
    batch = tmp_path / "adopt-0001"
    (batch / "oriented").mkdir(parents=True)
    (batch / "ocr-guess").mkdir(parents=True)
    Image.new("RGB", (600, 1600), "white").save(batch / "oriented" / "p1.jpg")
    (batch / "classify.json").write_text('{"p1.jpg": {"kind": "printed", "confidences": {"printed": 0.9}}}')
    build_layout(
        "p1.jpg",
        600,
        1600,
        "line one",
        [Detection(box=[50, 400, 550, 900], text="line one", score=0.9, words=[])],
    ).write(batch / "ocr-guess" / "p1.layout.json")

    rotate_page("adopt-0001", "p1.jpg", 2, tmp_path)  # the reviewer pressed twice
    layout_after = json.loads((batch / "ocr-guess" / "p1.layout.json").read_text(encoding="utf-8"))
    assert layout_after["rotation"] == 180
    assert Image.open(batch / "oriented" / "p1.jpg").size == (600, 1600)  # 180° keeps the dims

    rotate_page("adopt-0001", "p1.jpg", 2, tmp_path)  # a retried intent: same desired
    layout_retried = json.loads((batch / "ocr-guess" / "p1.layout.json").read_text(encoding="utf-8"))
    assert layout_retried["rotation"] == 180  # no double rotation

    rotate_page("adopt-0001", "p1.jpg", 3, tmp_path)  # a further correction
    layout_final = json.loads((batch / "ocr-guess" / "p1.layout.json").read_text(encoding="utf-8"))
    assert layout_final["rotation"] == 270
    assert Image.open(batch / "oriented" / "p1.jpg").size == (1600, 600)


def test_rotate_page_guards(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no such page"):
        rotate_page("adopt-0001", "nope.jpg", 1, tmp_path)
    with pytest.raises(ValueError, match="invalid batch"):
        rotate_page("../evil", "p1.jpg", 1, tmp_path)
    with pytest.raises(ValueError, match="invalid batch"):
        rotate_page("adopt-0001", "..%2Fetc", 1, tmp_path)


def test_reprocess_failure_marks_the_page(tmp_path: Path) -> None:
    """A failed re-read marks the page "failed" (fail-fast — the stale text
    stays visible with the warning, never a silent wrong answer)."""
    batch = tmp_path / "adopt-0001"
    (batch / "oriented").mkdir(parents=True)
    (batch / "ocr-guess").mkdir(parents=True)
    Image.new("RGB", (600, 1600), "white").save(batch / "oriented" / "p1.jpg")
    (batch / "classify.json").write_text('{"p1.jpg": {"kind": "printed", "confidences": {"printed": 0.9}}}')
    build_layout(
        "p1.jpg",
        600,
        1600,
        "old text",
        [Detection(box=[50, 400, 550, 900], text="noise", score=0.4, words=[])],
    ).write(batch / "ocr-guess" / "p1.layout.json")
    set_page_job("adopt-0001", "p1.jpg", "transcribing", tmp_path)

    registry = _registry(tmp_path)

    def boom(image, **kw):
        raise RuntimeError("vision model unreachable")

    with pytest.raises(RuntimeError, match="unreachable"):
        reprocess_page_transcription("adopt-0001", "p1.jpg", tmp_path, registry_dir=registry, transcribe=boom)
    assert page_job_state("adopt-0001", tmp_path) == {"p1.jpg": "failed"}


def test_a_re_read_reads_the_page_again_through_the_pipeline(tmp_path: Path) -> None:
    """The re-read IS a re-read: it clears the page's receipts, runs the same
    read step the batch runs, and leaves the page read (so the next pass does
    not read it again)."""
    batch = tmp_path / "adopt-0001"
    (batch / "oriented").mkdir(parents=True)
    (batch / "ocr-guess").mkdir(parents=True)
    Image.new("RGB", (600, 1600), "white").save(batch / "oriented" / "p1.jpg")
    classify = {"p1.jpg": {"kind": "printed", "confidences": {"printed": 0.9}}}
    (batch / "classify.json").write_text(json.dumps(classify))
    # a stale read: the old text and its receipt
    (batch / "ocr-guess" / "p1.txt").write_text("OLD TEXT\n")
    (batch / "ocr-guess" / "p1.printed.json").write_text("{}")
    registry = _registry(tmp_path)
    calls: list[Path] = []

    def fresh(image: Path) -> TranscriptRead:
        calls.append(image)
        return TranscriptRead(
            "NEW TEXT",
            VlmAnswer("raw", TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2)),
        )

    reprocess_page_transcription(
        "adopt-0001",
        "p1.jpg",
        tmp_path,
        registry_dir=registry,
        transcribe=fresh,
        selfreport=lambda *_a, **_k: [],
        orientation_report_fn=lambda _image, _text: {},
    )
    assert calls == [batch / "oriented" / "p1.jpg"]
    assert (batch / "ocr-guess" / "p1.txt").read_text() == "NEW TEXT\n"
    assert (batch / "ocr-guess" / "p1.printed.json").is_file()
    assert page_job_state("adopt-0001", tmp_path) == {}


def _registry(tmp_path: Path) -> Path:
    """A batch record, as adoption leaves one (the read step loads it)."""
    registry = tmp_path / "registry"
    registry.mkdir()
    pile = tmp_path / "pile"
    pile.mkdir()
    record = {
        "batch_id": "adopt-0001",
        "path": str(pile),
        "status": "review",
        "arrived_at": "2026-01-01T00:00:00+00:00",
        "pages": {"p1.jpg": "hash-1"},
        "fingerprint": ["hash-1"],
    }
    (registry / "adopt-0001.json").write_text(json.dumps(record))
    return registry


def test_set_page_job_clears_when_empty(tmp_path: Path) -> None:
    set_page_job("adopt-0001", "p1.jpg", "transcribing", tmp_path)
    set_page_job("adopt-0001", "p1.jpg", None, tmp_path)
    assert page_job_state("adopt-0001", tmp_path) == {}
    assert not (tmp_path / "adopt-0001" / "ocr-guess" / ".jobs.json").exists()


def test_demote_stale_jobs_marks_killed_transcriptions_failed(tmp_path: Path) -> None:
    """A server restart kills the reprocess threads — pages left
    "transcribing" demote to "failed" (their re-read never completed; the
    text is stale and the warning must show, 2026-08-16)."""
    set_page_job("adopt-0001", "p1.jpg", "transcribing", tmp_path)
    set_page_job("adopt-0001", "p2.jpg", "failed", tmp_path)
    demote_stale_jobs(tmp_path)
    state = page_job_state("adopt-0001", tmp_path)
    assert state == {"p1.jpg": "failed", "p2.jpg": "failed"}


def test_rotate_page_accepts_desired_zero_rotate_back(tmp_path: Path) -> None:
    """A reviewer rotating the wrong way back to the ORIGINAL orientation
    sends the desired 0 — the delta is the no-op check, not the desired
    (2026-08-16: the early return on quarters==0 ignored the rotate-back)."""
    batch = tmp_path / "adopt-0001"
    (batch / "oriented").mkdir(parents=True)
    (batch / "ocr-guess").mkdir(parents=True)
    Image.new("RGB", (600, 1600), "white").save(batch / "oriented" / "p1.jpg")
    (batch / "classify.json").write_text('{"p1.jpg": {"kind": "printed", "confidences": {"printed": 0.9}}}')
    build_layout(
        "p1.jpg",
        600,
        1600,
        "line one",
        [Detection(box=[50, 400, 550, 900], text="line one", score=0.9, words=[])],
    ).write(batch / "ocr-guess" / "p1.layout.json")
    assert rotate_page("adopt-0001", "p1.jpg", 1, tmp_path) is True  # rotated 90
    assert rotate_page("adopt-0001", "p1.jpg", 0, tmp_path) is True  # back to the original
    layout = json.loads((batch / "ocr-guess" / "p1.layout.json").read_text(encoding="utf-8"))
    assert layout["rotation"] == 0
    assert rotate_page("adopt-0001", "p1.jpg", 0, tmp_path) is False  # now a true no-op


def test_rotate_page_recovers_a_half_rotated_crash(tmp_path: Path) -> None:
    """A crash between the image swap and the layout write (the pair is not
    transactional — bot review 2026-08-16) leaves the image rotated with a
    stale layout. The journal's {from, rotation} lets the next rotate
    complete the layout BEFORE the delta, so the boxes never misalign."""
    import json as _json

    batch = tmp_path / "adopt-0001"
    (batch / "oriented").mkdir(parents=True)
    (batch / "ocr-guess").mkdir(parents=True)
    Image.new("RGB", (600, 1600), "white").save(batch / "oriented" / "p1.jpg")
    (batch / "classify.json").write_text('{"p1.jpg": {"kind": "printed", "confidences": {"printed": 0.9}}}')
    build_layout(
        "p1.jpg",
        600,
        1600,
        "line one",
        [Detection(box=[50, 400, 550, 900], text="line one", score=0.9, words=[])],
    ).write(batch / "ocr-guess" / "p1.layout.json")
    assert rotate_page("adopt-0001", "p1.jpg", 1, tmp_path) is True  # 90
    # simulate the crash: the image is swapped (rotated), the layout is
    # stale (the OLD dims and rotation), and the journal records the intent
    layout = _json.loads((batch / "ocr-guess" / "p1.layout.json").read_text(encoding="utf-8"))
    layout["lines"][0]["box"] = [50, 400, 550, 900]  # the pre-turn box
    layout["width"] = 600
    layout["height"] = 1600
    layout["rotation"] = 0
    Layout.from_dict(layout).write(batch / "ocr-guess" / "p1.layout.json")
    atomic_write(
        batch / "oriented" / "p1.rotate.json",
        '{"from": 0, "rotation": 90}\n',
    )
    # the next intent to the SAME desired rotation is a no-op — the
    # recovery already brought the layout to 90 (the image's actual state)
    assert rotate_page("adopt-0001", "p1.jpg", 1, tmp_path) is False
    layout = _json.loads((batch / "ocr-guess" / "p1.layout.json").read_text(encoding="utf-8"))
    assert layout["rotation"] == 90
    assert not (batch / "oriented" / "p1.rotate.json").exists()  # the journal is cleaned


def test_rotate_page_discards_a_premature_journal(tmp_path: Path) -> None:
    """A crash BEFORE the image swap leaves the journal written with the
    image and layout still consistent — the next rotate discards it and
    proceeds from the layout's real state."""
    import json as _json

    batch = tmp_path / "adopt-0001"
    (batch / "oriented").mkdir(parents=True)
    (batch / "ocr-guess").mkdir(parents=True)
    Image.new("RGB", (600, 1600), "white").save(batch / "oriented" / "p1.jpg")
    (batch / "classify.json").write_text('{"p1.jpg": {"kind": "printed", "confidences": {"printed": 0.9}}}')
    build_layout(
        "p1.jpg",
        600,
        1600,
        "line one",
        [Detection(box=[50, 400, 550, 900], text="line one", score=0.9, words=[])],
    ).write(batch / "ocr-guess" / "p1.layout.json")
    # the premature journal: the intent never reached the image
    atomic_write(batch / "oriented" / "p1.rotate.json", '{"from": 0, "rotation": 90}\n')
    assert rotate_page("adopt-0001", "p1.jpg", 1, tmp_path) is True  # the normal rotate proceeds
    layout = _json.loads((batch / "ocr-guess" / "p1.layout.json").read_text(encoding="utf-8"))
    assert layout["rotation"] == 90
    assert not (batch / "oriented" / "p1.rotate.json").exists()


def test_drafts_carry_the_persisted_row_correction(tmp_path: Path) -> None:
    """A page the reviewer corrected carries both halves back: the drawn
    lines and the rows they made — a reopened page shows the correction,
    not the proposal it replaced."""
    batch = tmp_path / "adopt-0004"
    (batch / "ocr-guess").mkdir(parents=True)
    (batch / "ocr-guess" / "boundaries.json").write_text(
        json.dumps([{"pages": ["p1.jpg"], "greeting": None, "signoff": None}]), encoding="utf-8"
    )
    (batch / "ocr-guess" / "p1.txt").write_text("one two", encoding="utf-8")
    (batch / "ocr-guess" / "p1.rows.json").write_text(
        json.dumps({"page": "p1.jpg", "width": 100, "height": 200, "rotation": 0, "revision": 1, "lines": []}),
        encoding="utf-8",
    )
    drawn = {"lines": [[[0.1, 0.2], [0.5, 0.2]]]}
    corrected = {
        "rows": [
            {
                "id": "seg-1",
                "kind": "body",
                "number": 1,
                "word_boxes": [],
                "band": {"x0": 0.0, "y0": 0.0, "x1": 1.0, "y1": 1.0},
            }
        ]
    }
    (batch / "ocr-guess" / "p1.row-adjustments.json").write_text(json.dumps(drawn), encoding="utf-8")
    (batch / "ocr-guess" / "p1.rows-adjusted.json").write_text(json.dumps(corrected), encoding="utf-8")

    drafts = draft_payloads("adopt-0004", tmp_path)

    assert drafts[0]["row_adjustments"]["p1.jpg"] == drawn
    assert drafts[0]["adjusted_rows"]["p1.jpg"] == corrected


def test_a_handwriting_re_read_redetects_the_rows(tmp_path: Path) -> None:
    """Handwriting: the re-read re-runs ROW DETECTION on the image as it is now.

    The page's image has not moved (a rotation drops the drawn lines itself),
    so the reviewer's check stays on disk: an empty check ("rows are right")
    leaves the fresh reading to propose the rows again, and the page's text is
    the rows' new reading."""
    batch = tmp_path / "adopt-0001"
    (batch / "oriented").mkdir(parents=True)
    (batch / "ocr-guess").mkdir(parents=True)
    Image.new("L", (40, 40), 255).save(batch / "oriented" / "p1.jpg")
    classify = {"p1.jpg": {"kind": "handwriting", "confidences": {"handwriting": 0.9}}}
    (batch / "classify.json").write_text(json.dumps(classify))
    # the stale read and the reviewer's correction on the OLD orientation
    (batch / "ocr-guess" / "p1.txt").write_text("OLD TEXT\n")
    (batch / "ocr-guess" / "p1.rows.json").write_text("{}")
    (batch / "ocr-guess" / "p1.words.json").write_text("{}")
    (batch / "ocr-guess" / "p1.row-adjustments.json").write_text(json.dumps({"lines": []}))
    (batch / "ocr-guess" / "p1.rows-adjusted.json").write_text(json.dumps({"rows": []}))
    registry = _registry(tmp_path)
    fresh_reading = Reading(
        lines=[{"box": [0.0, 0.0, 40.0, 20.0], "text": "", "box_source": "reader", "words": [0]}],
        words=[Word(1.0, 1.0, 9.0, 9.0, line=0, baseline=9.0, waistline=1.0)],
        width=40,
        height=40,
    )

    reprocess_page_transcription(
        "adopt-0001",
        "p1.jpg",
        tmp_path,
        registry_dir=registry,
        reading=lambda _image: fresh_reading,
        rows_text=lambda _image, _out: {1: "FRESH ROW"},
        selfreport=lambda *_a, **_k: [],
        orientation_report_fn=lambda _image, _text: {},
    )
    guess = batch / "ocr-guess"
    assert (guess / "p1.txt").read_text() == "FRESH ROW\n"
    rows = json.loads((guess / "p1.rows.json").read_text())
    assert rows["lines"][0]["text"] == "FRESH ROW"
    assert (guess / "p1.words.json").is_file()
    assert (guess / "p1.row-adjustments.json").is_file()  # the check survives a re-read
    assert (guess / "p1.rows-adjusted.json").is_file()
