"""Tests for content routing: the print/cursive density split, the
classify_pages shape, run_classify's idempotency, and classify_page's
reading of the vision model's answer — the deterministic contracts plus
the one model call, driven through its injected transport."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline.classify import classify_pages, run_classify
from pipeline.model.vlm import VlmError
from pipeline.page_classification import PageClassification
from pipeline.page_classifier import PageClassifier

# the call's key is a seam like its transport: a unit test must never depend on
# the environment holding one (CI ran `make coverage` with a secret because of it)
KEY = "test-key"


class _BytesResponse:
    """The urlopen context-manager shim returning fixed bytes."""

    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self) -> _BytesResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


def _completion(content: str) -> bytes:
    body = {
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"completion_tokens": 7},
    }
    return json.dumps(body).encode()


def test_classify_pages_records_the_kind(tmp_path: Path) -> None:
    root = tmp_path / "pile"
    root.mkdir()
    pages = [root / "a.jpg", root / "b.jpg"]
    for p in pages:
        p.write_bytes(b"x")

    def fake(_page: Path) -> PageClassification:
        return PageClassification("photo")

    result = classify_pages(pages, fake, root)
    assert result["a.jpg"].kind == "photo"
    assert result["b.jpg"].kind == "photo"


def test_classify_pages_keys_by_relative_path_for_nested_piles(tmp_path: Path) -> None:
    root = tmp_path / "pile"
    (root / "sub").mkdir(parents=True)
    pages = [root / "top.JPG", root / "sub" / "nested.png"]
    for p in pages:
        p.write_bytes(b"x")

    def fake(_page: Path) -> PageClassification:
        return PageClassification("text")

    result = classify_pages(pages, fake, root)
    assert sorted(result) == ["sub/nested.png", "top.JPG"]  # relative keys, no basename collision


def test_run_classify_is_idempotent(tmp_path: Path) -> None:
    registry = tmp_path / "registry"
    registry.mkdir()
    batch = "adopt-0001"
    (registry / f"{batch}.json").write_text(
        json.dumps({"batch_id": batch, "path": str(tmp_path / "folder"), "pages": {"a.jpg": "h"}}),
        encoding="utf-8",
    )
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "a.jpg").write_bytes(b"x")

    calls = {"n": 0}

    def fake(_page: Path) -> PageClassification:
        calls["n"] += 1
        return PageClassification("photo")

    first = run_classify(batch, registry_dir=registry, work_dir=tmp_path / "work", classifier=fake)
    second = run_classify(batch, registry_dir=registry, work_dir=tmp_path / "work", classifier=fake)
    assert first == second
    assert calls["n"] == 1  # the classifier ran once — the stage is a cache
    written = json.loads((tmp_path / "work" / batch / "classify.json").read_text(encoding="utf-8"))
    assert written["a.jpg"]["kind"] == "photo"
    assert list(written["a.jpg"]) == ["kind"]  # the wire record is the kind alone


def test_classify_page_reads_the_models_kind(tmp_path: Path) -> None:
    """The page's kind is the vision model's reading of the image; a malformed
    or out-of-vocabulary answer fails loudly rather than becoming a routing
    guess (the classifier decides what gets transcribed)."""
    image = tmp_path / "p.png"
    image.write_bytes(b"\x89PNG fake bytes")

    def good(request: object, timeout: float | None = None) -> _BytesResponse:
        return _BytesResponse(_completion('{"kind": "photograph"}'))

    result = PageClassifier(api_key=KEY, urlopen=good).classify(image)
    assert result.kind == "photograph"

    def unknown_kind(request: object, timeout: float | None = None) -> _BytesResponse:
        return _BytesResponse(_completion('{"kind": "postcard"}'))

    with pytest.raises(VlmError):
        PageClassifier(api_key=KEY, urlopen=unknown_kind).classify(image)

    def garbage(request: object, timeout: float | None = None) -> _BytesResponse:
        return _BytesResponse(_completion("I could not classify this page"))

    with pytest.raises(VlmError):
        PageClassifier(api_key=KEY, urlopen=garbage).classify(image)


def test_the_classification_record_is_the_kind(tmp_path: Path) -> None:
    """The classifier's answer is one thing: the category. It is the routing
    decision, so it is the whole record — `{"kind": ...}` on the wire. An OLD
    record on disk may carry fields the record no longer has; the reader ignores
    them rather than refusing a page that was classified under the old shape."""
    image = tmp_path / "p.png"
    image.write_bytes(b"\x89PNG fake bytes")

    def printed(request: object, timeout: float | None = None) -> _BytesResponse:
        return _BytesResponse(_completion('{"kind": "printed"}'))

    result = PageClassifier(api_key=KEY, urlopen=printed).classify(image)
    assert result == PageClassification("printed")
    assert result.to_dict() == {"kind": "printed"}
    assert PageClassification.from_dict(result.to_dict()) == result
    assert PageClassification.from_dict({"kind": "form", "confidences": {"form": 0.8}, "medium": "handwritten"}) == (
        PageClassification("form")
    )


def test_the_read_route_is_the_category_table() -> None:
    """The category decides how the page is read (docs/PLAN/page-categories.md):
    a photograph, a drawing or a postcard's picture side is not read; printed
    writing is one direct read; handwriting takes the row pipeline; a form is
    structured. A record written in the old vocabulary routes by what it named."""

    assert PageClassification.read_route({"kind": "photograph"}) == "none"
    assert PageClassification.read_route({"kind": "drawing"}) == "none"
    assert PageClassification.read_route({"kind": "postcard_face"}) == "none"
    assert PageClassification.read_route({"kind": "printed"}) == "direct"
    assert PageClassification.read_route({"kind": "handwriting"}) == "rows"
    assert PageClassification.read_route({"kind": "form"}) == "structured"
    # the pre-2026-11-02 records
    assert PageClassification.read_route({"kind": "text"}) == "rows"
    assert PageClassification.read_route({"kind": "photo"}) == "none"
