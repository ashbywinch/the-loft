"""Transcribing a page's rows: the engine's rules — the alone path shows one
row and nothing else, and the page entry answers row number to its text."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from loft.document.interjection_point import InterjectionPoint
from loft.document.page_size import PageSize
from loft.document.rectangle import Rectangle
from loft.document.row import Row
from loft.document.row_transcript import RowTranscript
from loft.document.word import Word
from loft.pipeline.model.token_usage import TokenUsage
from loft.pipeline.model.vlm import VlmOptions
from loft.pipeline.model.vlm_answer import VlmAnswer
from loft.pipeline.transcribe.transcription_report import TranscriptionReport
from loft.pipeline.transcribe.transcripts import Transcriber, _AlonePage, row_transcripts, transcribe

PAGE = PageSize(2544, 4642)
PAPER = (247, 243, 232)
INK = (60, 60, 60)
FOREIGN = (200, 80, 80)  # a neighbour's ink, painted so it cannot be mistaken


def _row(number: int, words: list[tuple[float, float, float, float]]) -> Row:
    boxes = [Word(x0, y0, x1, y1) for x0, y0, x1, y1 in words]
    band = Rectangle(
        min(w.x0 for w in boxes),
        min(w.y0 for w in boxes),
        max(w.x1 for w in boxes),
        max(w.y1 for w in boxes),
    )
    return Row(id=f"seg-{number}", kind="body", number=number, word_boxes=boxes, band=band)


def test_the_mask_erases_a_neighbour_that_interleaves_vertically() -> None:
    """Rows 36 and 37 interleave in Y — 76px of band overlap — so NO crop
    rectangle holds one without the other, which is why both "alone" crops kept
    showing the same writing. A mask does not need the rectangle: it paints
    every pixel outside the row's own word boxes over in the paper's colour.
    The fixture is the real shape: the neighbour's word sits at the row's
    height, in the gap between the row's own words — inside the crop, in no
    word box (measured: the duplicate pairs' boxes never overlap)."""
    page = Image.new("RGB", (700, 300), PAPER)
    page_draw = ImageDraw.Draw(page)
    page_draw.rectangle((100, 100, 200, 140), fill=INK)
    page_draw.rectangle((400, 100, 500, 140), fill=INK)
    page_draw.rectangle((250, 110, 350, 150), fill=FOREIGN)  # the interleaved neighbour
    row = _row(36, [(100, 100, 200, 140), (400, 100, 500, 140)])
    neighbour = _row(37, [(250, 110, 350, 150)])
    masked = np.asarray(_AlonePage.masked_row(row, page, [row, neighbour])).astype(int)
    assert not (np.abs(masked - FOREIGN).max(axis=2) <= 20).any(), "the neighbour's ink survived the mask"
    assert (np.abs(masked - INK).max(axis=2) <= 20).any(), "the row's own ink was erased by the mask"


def test_the_mask_keeps_the_rows_own_ink_untouched() -> None:
    """The erase must not shave the row's own strokes: inside the word boxes
    the pixels are the page's own, outside them everything is paper."""
    page = Image.new("RGB", (700, 300), PAPER)
    ImageDraw.Draw(page).rectangle((100, 100, 300, 140), fill=INK)
    row = _row(1, [(100, 100, 300, 140)])
    masked = np.asarray(_AlonePage.masked_row(row, page, [row])).astype(int)
    origin = np.asarray(page.crop((76, 76, 324, 164))).astype(int)
    box = (slice(24, 64), slice(24, 224))  # word (100,100)-(300,140) in crop coords
    assert (np.abs(masked[box] - origin[box]).max()) <= 20, "the row's words were altered by the mask"


def test_the_rect_holds_only_the_rows_words_plus_air() -> None:
    row = _row(2, [(100, 400, 200, 440)])
    rect = _AlonePage.row_crop(row, PAGE)
    assert (rect.x0, rect.y0, rect.x1, rect.y1) == (76, 376, 224, 464)


def test_the_engine_reads_a_page_of_rows(tmp_path: Path) -> None:
    """The engine end to end with the model stubbed: the page's rows come from
    its words, the rows are rendered and numbered, each band is asked for
    exactly the rows it holds, and the answer is assembled per row.

    The words come from a fixture because the reader reads scanned handwriting
    — a synthetic page is not ink to it; the pipeline's own stage test covers
    the reader seam."""
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    (fixture / "words.json").write_text(
        json.dumps(
            {
                "words": [
                    {"x0": 250, "y0": 200, "x1": 320, "y1": 250, "line": 0, "baseline": 250, "waistline": 200},
                    {"x0": 250, "y0": 500, "x1": 320, "y1": 550, "line": 1, "baseline": 550, "waistline": 500},
                ]
            }
        ),
        encoding="utf-8",
    )
    (fixture / "user-row-adjustments.json").write_text(
        json.dumps({"lines": [[[0.3, 0.16], [0.6, 0.16]], [[0.3, 0.38], [0.6, 0.38]]]}),
        encoding="utf-8",
    )
    page_path = tmp_path / "p1.jpg"
    Image.new("RGB", (900, 1400), PAPER).save(page_path)
    asked: list[int] = []

    def stub_call(paths: list[Path], *, options: VlmOptions) -> VlmAnswer:
        """Answer for exactly the rows the prompt names, as the model must."""
        numbers = sorted({int(n) for n in re.findall(r"row (\d+)", options.user_text or "")})
        asked.extend(n for n in numbers if n not in asked)
        segments = [{"rows": [n], "type": "body", "transcript": f"writing of row {n}"} for n in numbers]
        return VlmAnswer(json.dumps({"segments": segments}), TokenUsage(total_tokens=1, reasoning=""))

    report = transcribe(page_path, fixture=fixture, call=stub_call, out_dir=tmp_path)

    assert asked, "the prompt named no rows — no rows were built from the fixture's words"
    assert report.transcripts == {str(number): f"writing of row {number}" for number in asked}
    assert (tmp_path / "p1.answer.json").is_file(), "the reading was not persisted beside the page"
    assert report.rows == 2, f"the fixture's two lines should make two rows, got {report.rows}"


def test_a_segment_spanning_two_rows_stays_one_segment(tmp_path: Path) -> None:
    """The model may answer one sentence across several rows (a letter's
    sentence runs on). The sentence belongs to the first row of its span: the
    page text joins the rows, so copying it onto every row repeats it in the
    transcript and in the published document."""
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    (fixture / "words.json").write_text(
        json.dumps(
            {
                "words": [
                    {"x0": 250, "y0": 200, "x1": 320, "y1": 250, "line": 0, "baseline": 250, "waistline": 200},
                    {"x0": 250, "y0": 500, "x1": 320, "y1": 550, "line": 1, "baseline": 550, "waistline": 500},
                ]
            }
        ),
        encoding="utf-8",
    )
    (fixture / "user-row-adjustments.json").write_text(
        json.dumps({"lines": [[[0.3, 0.16], [0.6, 0.16]], [[0.3, 0.38], [0.6, 0.38]]]}),
        encoding="utf-8",
    )
    page_path = tmp_path / "p1.jpg"
    Image.new("RGB", (900, 1400), PAPER).save(page_path)

    def stub_call(paths: list[Path], *, options: VlmOptions) -> VlmAnswer:
        numbers = sorted({int(n) for n in re.findall(r"row (\d+)", options.user_text or "")})
        segments = [{"rows": numbers, "type": "body", "transcript": "one sentence across both rows"}]
        return VlmAnswer(json.dumps({"segments": segments}), TokenUsage(total_tokens=1, reasoning=""))

    report = transcribe(page_path, fixture=fixture, call=stub_call, out_dir=tmp_path)

    # the span's text is recorded on its FIRST row: the answer keeps the segment
    # as one piece of writing, and the reading joins the rows it covers into one
    # line — the second row never carries the same sentence again
    assert report.transcripts == {"1": "one sentence across both rows"}


def test_a_page_whose_reading_answers_nothing_reads_nothing(tmp_path: Path) -> None:
    """An empty page must come back empty, not invented: the stage leaves the
    page's marker unwritten on an empty mapping."""
    page_path = tmp_path / "empty.jpg"
    Image.new("RGB", (400, 400), PAPER).save(page_path)

    read = row_transcripts(page_path, tmp_path, call=lambda *_a, **_k: VlmAnswer('{"segments": []}', TokenUsage()))

    assert read.rows == {}


def _two_row_fixture(tmp_path: Path) -> Path:
    """A two-row page the reader seam can group: its words, the reviewer's
    lines, and an image the strips are cut from."""
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    (fixture / "words.json").write_text(
        json.dumps(
            {
                "words": [
                    {"x0": 250, "y0": 200, "x1": 320, "y1": 250, "line": 0, "baseline": 250, "waistline": 200},
                    {"x0": 250, "y0": 500, "x1": 320, "y1": 550, "line": 1, "baseline": 550, "waistline": 500},
                ]
            }
        ),
        encoding="utf-8",
    )
    (fixture / "user-row-adjustments.json").write_text(
        json.dumps({"lines": [[[0.3, 0.16], [0.6, 0.16]], [[0.3, 0.38], [0.6, 0.38]]]}),
        encoding="utf-8",
    )
    Image.new("RGB", (900, 1400), PAPER).save(tmp_path / "p1.jpg")
    return fixture


def test_the_read_prompt_names_the_four_kinds_and_the_points_words() -> None:
    """The prompt is the product: the model can only answer with words it is
    given. The four kinds, the two point fields and the quote are in it — and
    the retired words are not."""
    system = Transcriber.SYSTEM
    for kind in ("body", "interjection", "marginalia", "note"):
        assert f"- {kind}:" in system, f"the read prompt does not name {kind!r}"
    assert '"type": "interjection"' in system
    assert "interjection_after:" in system
    assert "interjection_after_text:" in system
    assert "the words immediately before the point" in system
    assert "so the point sits after them" in system
    assert "injection" not in system, "the retired word is back in the read prompt"


def test_an_interjection_is_read_with_its_point(tmp_path: Path) -> None:
    """One real answer through the engine: the kind is the reading's, the quote
    is resolved against the row it names, and the report says both — the text
    alone would lose the decision."""
    fixture = _two_row_fixture(tmp_path)
    page_path = tmp_path / "p1.jpg"

    def stub_call(paths: list[Path], *, options: VlmOptions) -> VlmAnswer:
        numbers = sorted({int(n) for n in re.findall(r"row (\d+)", options.user_text or "")})
        segments = [
            {"rows": [1], "type": "body", "transcript": "we played the Viols"},
            {
                "rows": [2],
                "type": "interjection",
                "transcript": "and sang",
                "interjection_after": 1,
                "interjection_after_text": "the Viols",
            },
        ]
        assert 1 in numbers and 2 in numbers
        return VlmAnswer(json.dumps({"segments": segments}), TokenUsage(total_tokens=1, reasoning=""))

    report = transcribe(page_path, fixture=fixture, call=stub_call, out_dir=tmp_path)

    assert report.row_kinds == {"1": "body", "2": "interjection"}
    assert report.interjections == {
        "2": InterjectionPoint(target_row=1, char_offset=len("we played the Viols"), state="proposed")
    }
    assert report.measures is not None
    assert report.measures.kinds == {"body": 1, "interjection": 1}
    assert report.measures.interjections_point_at_a_row
    assert report.measures.interjections_at_a_word == 1

    read_back = TranscriptionReport.from_dict(json.loads(json.dumps(report.to_dict())))
    assert read_back.row_kinds == report.row_kinds
    assert read_back.interjections == report.interjections


def test_a_prompt_variant_reaches_the_model(tmp_path: Path) -> None:
    """A variant prompt is a measurement's instrument: what the model is told
    must be exactly the variant, or the comparison measures nothing."""
    _two_row_fixture(tmp_path)  # writes the page image the strips are cut from
    page_path = tmp_path / "p1.jpg"
    seen: list[str] = []

    def stub_call(paths: list[Path], *, options: VlmOptions) -> VlmAnswer:
        seen.append(options.system)
        numbers = sorted({int(n) for n in re.findall(r"row (\d+)", options.user_text or "")})
        segments = [{"rows": [n], "type": "body", "transcript": f"writing of row {n}"} for n in numbers]
        return VlmAnswer(json.dumps({"segments": segments}), TokenUsage(total_tokens=1, reasoning=""))

    rows = [_row(1, [(250, 200, 320, 250)]), _row(2, [(250, 500, 320, 550)])]
    Transcriber(
        image_path=page_path,
        rows=rows,
        call=stub_call,
        system="A VARIANT PROMPT",
        out_dir=tmp_path,
    ).transcribe()

    assert seen and set(seen) == {"A VARIANT PROMPT"}


def test_a_row_read_alone_keeps_the_bands_kind_and_point(tmp_path: Path) -> None:
    """The masked crop says what the writing says, never what it is: a row the
    band called an interjection stays one when it is re-read alone (VR24)."""
    page_path = tmp_path / "p1.jpg"
    Image.new("RGB", (900, 1400), PAPER).save(page_path)
    rows = [_row(1, [(250, 200, 320, 250)]), _row(2, [(250, 500, 320, 550)])]
    band = [
        RowTranscript(rows=(1,), text="we played the Viols", kind="body", interjection_after=None),
        RowTranscript(
            rows=(2,),
            text="",
            kind="interjection",
            interjection_after=1,
            interjection_after_text="the Viols",
        ),
    ]
    transcriber = Transcriber(image_path=page_path, rows=rows, out_dir=tmp_path)

    answer = json.loads(transcriber.answer(band, alone={2: "and sang"}))
    by_row = {segment["rows"][0]: segment for segment in answer["segments"]}

    assert by_row[2]["transcript"] == "and sang"
    assert by_row[2]["type"] == "interjection"
    assert by_row[2]["interjection_after"] == 1
    assert by_row[2]["interjection_after_text"] == "the Viols"


def test_a_row_read_alone_replaces_the_bands_doubled_reading() -> None:
    """A band read the row twice (or blank); the masked crop read it once. The
    transcript carries the crop's text, one segment, with the band's kind."""
    from types import SimpleNamespace

    from loft.pipeline.transcribe.transcripts import RowTranscript, Transcriber

    transcriber = Transcriber.__new__(Transcriber)
    object.__setattr__(transcriber, "rows", [SimpleNamespace(number=1), SimpleNamespace(number=2)])
    bands = [
        RowTranscript(rows=(1,), text="the same words here", kind="note", interjection_after=None),
        RowTranscript(rows=(1,), text="the same words here", kind="note", interjection_after=None),
        RowTranscript(rows=(2,), text="the second line", kind="body", interjection_after=None),
    ]

    answer = json.loads(transcriber.answer(bands, {1: "the settled line"}))

    assert [segment["rows"] for segment in answer["segments"]] == [[1], [2]]
    assert answer["segments"][0]["transcript"] == "the settled line"
    assert answer["segments"][0]["type"] == "note"


def test_a_row_named_by_two_bands_is_read_once() -> None:
    """Bands overlap at their edges: the same row named by two segments is one
    line on the page, not two."""
    from types import SimpleNamespace

    from loft.pipeline.transcribe.transcripts import RowTranscript, Transcriber

    transcriber = Transcriber.__new__(Transcriber)
    object.__setattr__(transcriber, "rows", [SimpleNamespace(number=1)])
    bands = [
        RowTranscript(rows=(1,), text="the line", kind="body", interjection_after=None),
        RowTranscript(rows=(1,), text="the line again", kind="body", interjection_after=None),
    ]

    answer = json.loads(transcriber.answer(bands, {}))

    assert [segment["rows"] for segment in answer["segments"]] == [[1]]
