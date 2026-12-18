"""The crop-grid run's read boundary: a crop's read is a `CropRead` — a read
that happened — or the `ReadFailure` that kept it from happening; never `None`,
so no caller can hold a read that never was. A failed rotated re-read stays a
value on the result, never a silent fallback — the crop's lines are the upright
read's, and the run's report says which crop's re-read did not land, and why.

No model calls: the client is the VLM seam's own `urlopen` injection (DI, never
a monkeypatch) — the upright read lands, the rotated re-read raises.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from loft.evals.eval_crop_grid import DEFAULT_VISION_OPTIONS, CropRead, PageCropRun, ReadFailure, read_crop, run
from loft.evals.eval_geometry import CropReading
from loft.live.pipeline_store import PipelineStore
from loft.pipeline.layout import Layout
from loft.pipeline.layout_line import LayoutLine
from loft.pipeline.model.ai_client import AIClient
from loft.pipeline.model.config import ModelConfig
from loft.pipeline.model.vlm import VlmError, VlmOptions

# a vertical crop reading: the box is taller than wide (a postcard's message),
# which is what sends the crop to the rotated re-read
VERTICAL = json.dumps({"lines": [{"text": "the postcard's message", "box": [400, 100, 600, 900]}]})


class _Response:
    """The urlopen context-manager shim: one chat-completions body."""

    def __init__(self, content: str) -> None:
        self._body = json.dumps(
            {
                "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                "usage": {"total_tokens": 11},
            }
        ).encode()

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def read(self) -> bytes:
        return self._body


def _upright_then(answer: Any, *, dead: bool = True) -> tuple[list[int], Any]:
    """A fake client for one crop: the first call (the upright read) answers
    with the vertical reading, the second (the rotated re-read) either raises
    or answers with *answer* — the only second call a crop ever makes."""
    calls: list[int] = []

    def urlopen(request: Any, timeout: float | None = None) -> _Response:
        calls.append(1)
        if len(calls) == 1:
            return _Response(VERTICAL)
        if dead:
            raise VlmError("the rotated read died")
        return _Response(answer)

    return calls, urlopen


def _options(urlopen: Any) -> VlmOptions:
    return VlmOptions(api_key="test-key", urlopen=urlopen)


def test_the_default_options_are_the_vision_models_gateway_read() -> None:
    """The module's default names the VALUE — the vision model's options at the
    client's gateway endpoint and key — not the crop pipeline step using it."""
    assert DEFAULT_VISION_OPTIONS.model == ModelConfig.CHAT_MODEL
    assert DEFAULT_VISION_OPTIONS.endpoint == AIClient.DEFAULT_BASE_URL


def test_a_failed_rotated_re_read_is_surfaced_and_keeps_the_upright_read(tmp_path: Path) -> None:
    """The re-read dies: the crop still reads (the upright lines), and the
    result carries the failure — a caller can tell the page was read
    upright-only and why, instead of the exception vanishing. The text is
    vertical on the page either way: the upright read's tall boxes are what
    sent the crop to the re-read, so its lines keep orientation 90."""
    page = tmp_path / "page.png"
    Image.new("RGB", (100, 100), "white").save(page)
    calls, urlopen = _upright_then(VERTICAL)

    read = read_crop(CropReading(0.0, 0.0, 100.0, 100.0, []), page, tmp_path, 0, _options(urlopen))

    assert len(calls) == 2  # the upright read, then the rotated re-read
    assert isinstance(read, CropRead)
    assert [line.text for line in read.lines] == ["the postcard's message"]
    assert read.lines[0].orientation == 90  # vertical on the page, whichever read it
    assert read.failure == ReadFailure(kind="call", detail="VlmError: the rotated read died")


def test_a_rotated_re_read_with_no_usable_lines_is_surfaced_too(tmp_path: Path) -> None:
    """A re-read that answers but measures nothing is the same fallback — the
    upright read stands in, and the result says so rather than reporting a
    rotation that never happened. The answer cost its tokens, so the read's
    cost counts both calls."""
    page = tmp_path / "page.png"
    Image.new("RGB", (100, 100), "white").save(page)
    calls, urlopen = _upright_then(json.dumps({"lines": []}), dead=False)

    read = read_crop(CropReading(0.0, 0.0, 100.0, 100.0, []), page, tmp_path, 0, _options(urlopen))

    assert len(calls) == 2
    assert isinstance(read, CropRead)
    assert [line.text for line in read.lines] == ["the postcard's message"]
    assert read.failure == ReadFailure(kind="answer", detail="the rotated read gave no usable lines")
    assert read.tokens == 22  # both calls' tokens — the answer cost them


def test_a_malformed_rotated_answer_falls_back_instead_of_crashing(tmp_path: Path) -> None:
    """The re-read's answer is parsed by a total conversion: a truncated JSON
    echo and plain text both become a `Transcription` (no failing arm), so the
    crop falls back to the upright read with an `answer` failure. No JSON or
    parse exception can escape the crop run — the failure is the call's, never
    the answer's."""
    page = tmp_path / "page.png"
    Image.new("RGB", (100, 100), "white").save(page)
    calls, urlopen = _upright_then('{"lines": [{"text": ', dead=False)  # the truncated JSON echo

    read = read_crop(CropReading(0.0, 0.0, 100.0, 100.0, []), page, tmp_path, 0, _options(urlopen))

    assert len(calls) == 2
    assert isinstance(read, CropRead)
    assert [line.text for line in read.lines] == ["the postcard's message"]
    assert read.failure == ReadFailure(kind="answer", detail="the rotated read gave no usable lines")


def test_a_landed_rotated_re_read_replaces_the_upright_read(tmp_path: Path) -> None:
    """The re-read that lands is not a failure: its horizontal reading is the
    crop's, the box is remapped into the crop frame, and both calls' tokens are
    the read's cost."""
    page = tmp_path / "page.png"
    Image.new("RGB", (100, 100), "white").save(page)
    horizontal = json.dumps({"lines": [{"text": "the postcard's message", "box": [100, 400, 900, 600]}]})
    calls, urlopen = _upright_then(horizontal, dead=False)

    read = read_crop(CropReading(0.0, 0.0, 100.0, 100.0, []), page, tmp_path, 0, _options(urlopen))

    assert len(calls) == 2
    assert isinstance(read, CropRead)
    assert read.failure is None
    assert [line.text for line in read.lines] == ["the postcard's message"]
    assert read.lines[0].orientation == 90  # vertical on the page, read horizontally
    assert read.tokens == 22  # both calls' tokens


def test_the_run_reports_the_failed_re_read(tmp_path: Path) -> None:
    """The end-to-end ledger: the upright read's line reaches the layout, no
    crop failed, and the report names the crop whose rotated re-read did."""
    work_dir = tmp_path / "work"
    oriented = work_dir / "batch-1" / "oriented"
    oriented.mkdir(parents=True)
    Image.new("RGB", (1000, 1000), "white").save(oriented / "p1.jpg")
    layout = Layout(
        page="p1.jpg",
        width=1000,
        height=1000,
        lines=[LayoutLine(index=0, text="a line", box=[100.0, 100.0, 900.0, 200.0], conf=0.99, words=[])],
        unmatched=[],
    )
    PipelineStore(work_dir).write("batch-1/ocr-guess/p1.layout.json", json.dumps(layout.to_dict()))
    calls, urlopen = _upright_then(VERTICAL)

    report = run(PageCropRun("batch-1", "p1", work_dir, cols=1, rows=1, options=_options(urlopen)))

    assert len(calls) == 2
    assert report.failed_crops == 0
    assert report.re_read_failures == ["crop 0: call: VlmError: the rotated read died"]
    assert report.lines == 1
    assert report.boxless == 0
    assert report.tokens == 11  # the upright read's own — the dead call cost nothing


def test_a_dead_upright_read_is_the_crops_own_failure(tmp_path: Path) -> None:
    """The upright call dies: `read_crop` returns the failure — a `ReadFailure`,
    not a `CropRead` — so no caller can hold a read that never happened. The
    kind says the call died, and the run counts the crop failed."""
    page = tmp_path / "page.png"
    Image.new("RGB", (100, 100), "white").save(page)

    def urlopen(request: Any, timeout: float | None = None) -> _Response:
        raise VlmError("the upright read died")

    read = read_crop(CropReading(0.0, 0.0, 100.0, 100.0, []), page, tmp_path, 0, _options(urlopen))

    assert read == ReadFailure(kind="call", detail="VlmError: the upright read died")


def test_an_image_that_cannot_be_cut_is_a_failure_value_not_an_exception(tmp_path: Path) -> None:
    """A missing (or corrupt) page image is the crop's failure too: the image
    helper's `OSError` is caught at the read's one boundary and returned as an
    `image` failure, so one bad crop cannot crash the run. No model call is
    made — there is no crop image to send."""
    called: list[int] = []

    def urlopen(request: Any, timeout: float | None = None) -> _Response:
        called.append(1)
        return _Response(VERTICAL)

    read = read_crop(CropReading(0.0, 0.0, 100.0, 100.0, []), tmp_path / "missing.png", tmp_path, 0, _options(urlopen))

    assert isinstance(read, ReadFailure)
    assert read.kind == "image"
    assert "FileNotFoundError" in read.detail
    assert called == []  # the image failed before any call


def test_a_landed_re_read_is_remapped_into_the_frame_the_crop_was_cut_at(tmp_path: Path) -> None:
    """The crop is not square: 200 wide × 100 tall, so its +90 rotation is
    100 × 200 and a swapped frame would put the remapped box in the wrong
    aspect. The full rotated frame maps back onto the full crop frame — the
    cut and the remap use the one saved crop file, whose rotated frame
    `_RotatedCrop.saved_at` reads back from the file it wrote."""
    page = tmp_path / "page.png"
    Image.new("RGB", (200, 100), "white").save(page)
    full_rotated_frame = json.dumps({"lines": [{"text": "the postcard's message", "box": [0, 0, 1000, 1000]}]})
    calls, urlopen = _upright_then(full_rotated_frame, dead=False)

    read = read_crop(CropReading(0.0, 0.0, 200.0, 100.0, []), page, tmp_path, 0, _options(urlopen))

    assert len(calls) == 2
    assert isinstance(read, CropRead)
    assert read.lines[0].box == [0.0, 0.0, 200.0, 100.0]


def test_the_frame_is_the_pixel_crop_the_model_reads_not_the_float_bounds(tmp_path: Path) -> None:
    """A crop's bounds are floats, but the file the model reads is the pixel
    rectangle the cut made: 0.6 + 199.8 → the 200-pixel edge, not 199.8 (nor
    the 199 its truncation suggests). The full rotated frame maps back onto
    that 200 × 99 image, so the answer's box is the saved file's own frame."""
    page = tmp_path / "page.png"
    Image.new("RGB", (201, 100), "white").save(page)
    full_rotated_frame = json.dumps({"lines": [{"text": "the postcard's message", "box": [0, 0, 1000, 1000]}]})
    calls, urlopen = _upright_then(full_rotated_frame, dead=False)

    read = read_crop(CropReading(0.6, 0.5, 199.8, 99.4, []), page, tmp_path, 0, _options(urlopen))

    assert len(calls) == 2
    assert isinstance(read, CropRead)
    assert read.lines[0].box == [0.0, 0.0, 200.0, 99.0]


def test_a_crop_that_is_not_a_rectangle_cannot_be_built() -> None:
    """A crop's rectangle is finite and spans at least one pixel each way: the
    edge float that would make `int()` raise (nan/inf) or PIL refuse (an empty
    image — a zero, negative or sub-pixel side, since the cut truncates x and
    x + w) is refused where the crop is built, so the image boundary only ever
    sees the `OSError` it owns."""
    with pytest.raises(ValueError, match="finite"):
        CropReading(float("nan"), 0.0, 10.0, 10.0, [])
    with pytest.raises(ValueError, match="finite"):
        CropReading(0.0, 0.0, float("inf"), 10.0, [])
    with pytest.raises(ValueError, match="at least one pixel"):
        CropReading(0.0, 0.0, 0.0, 10.0, [])
    with pytest.raises(ValueError, match="at least one pixel"):
        CropReading(0.0, 0.0, 10.0, -1.0, [])
    with pytest.raises(ValueError, match="at least one pixel"):
        CropReading(10.2, 10.0, 0.4, 50.0, [])  # truncates to an empty cut


def test_the_smallest_crop_the_type_allows_reaches_the_call(tmp_path: Path) -> None:
    """The one-pixel floor is what the cut needs: it truncates a crop's float
    edges, and at a fractional origin 0.6 + 1.0 still cuts a pixel, so the
    smallest built crop reaches the model call instead of PIL's empty-image
    `ValueError` (which the boundary does not catch)."""
    page = tmp_path / "page.png"
    Image.new("RGB", (4, 4), "white").save(page)

    def urlopen(request: Any, timeout: float | None = None) -> _Response:
        raise VlmError("the call is the model's, not the cut's")

    read = read_crop(CropReading(0.6, 0.5, 1.0, 1.0, []), page, tmp_path, 0, _options(urlopen))

    assert read == ReadFailure(kind="call", detail="VlmError: the call is the model's, not the cut's")


def test_a_crop_that_cannot_be_saved_is_a_failure_value_not_a_read(tmp_path: Path) -> None:
    """A crop that could not be written has no file to send, so there is no
    read to carry: the save's `OSError` reaches `read_crop`'s one boundary and
    becomes the crop's own `image` failure."""
    page = tmp_path / "page.png"
    Image.new("RGB", (100, 100), "white").save(page)

    def urlopen(request: Any, timeout: float | None = None) -> _Response:
        raise AssertionError("no call without a crop file")

    read = read_crop(CropReading(0.0, 0.0, 100.0, 100.0, []), page, tmp_path / "missing", 0, _options(urlopen))

    assert isinstance(read, ReadFailure)
    assert read.kind == "image"
