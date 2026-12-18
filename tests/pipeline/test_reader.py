"""Tests for the page reader (tools/reader.py) on a synthetic page.

The page is drawn here, so its lines and words are known by construction: the
detector must find every line, cover every word, and never put two lines in one
box. Deterministic — no network, no model, no archive, no wall-clock.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from loft.document.detect.mark import Mark
from loft.pipeline.detect.line import Line
from loft.pipeline.detect.reader import Writing, ink_mask, read_page, reading_for_page

PAGE_W, PAGE_H = 900, 1400
LINE_SPACING = 60
FIRST_BASELINE = 120
LINES = 18
WORDS_PER_LINE = 7
WORD_W, WORD_H = 46, 20
WORD_GAP = 34
MARGIN_X = 60
WORD_W = 46
PAGE_HEIGHT = 4642  # page-01's height (tests/fixtures/page01.json) — the strokes' pitch scale


def synthetic_page(path: Path) -> tuple[list[tuple[int, int, int, int]], list[int]]:
    """A page of 'words' on evenly spaced lines; returns their boxes and baselines."""
    image = Image.new("L", (PAGE_W, PAGE_H), 255)
    draw = ImageDraw.Draw(image)
    words: list[tuple[int, int, int, int]] = []
    baselines: list[int] = []
    for line in range(LINES):
        baseline = FIRST_BASELINE + line * LINE_SPACING
        baselines.append(baseline)
        for word in range(WORDS_PER_LINE):
            x0 = MARGIN_X + word * (WORD_W + WORD_GAP)
            box = (x0, baseline - WORD_H, x0 + WORD_W, baseline)
            draw.rectangle(box, fill=0)
            words.append(box)
    image.save(path)
    return words, baselines


def inside(point: tuple[float, float], poly: list[list[float]]) -> bool:
    x, y = point
    hits = False
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hits = not hits
    return hits


@pytest.fixture(params=["split", "nosplit"])
def detected(request, tmp_path: Path) -> tuple:
    """Every pipeline test runs twice: with the splitter and without it.

    The nosplit run answers whether the mark finder alone already detects
    the words — any failure there is the detector's, not the cutter's."""
    page = tmp_path / "synthetic.png"
    words, baselines = synthetic_page(page)
    (tmp_path / "strokes.json").write_text(json.dumps({"strokes": []}), encoding="utf-8")
    read_page(page, tmp_path, split=request.param == "split")
    boxes = json.loads((tmp_path / "boxes.json").read_text(encoding="utf-8"))["boxes"]
    return boxes, words, baselines


def test_reading_for_page_carries_the_words(tmp_path: Path) -> None:
    """The reading carries the words — the same split words the CLI reading
    writes to words.json, with their own baselines and waistlines. The
    drawn-lines correction (`rows.adjust`) groups those words, so the
    pipeline persists them beside the rows; a reading that discarded them
    left the correction unreachable outside the gold tooling."""
    page = tmp_path / "synthetic.png"
    synthetic_page(page)
    trace = tmp_path / "trace"
    trace.mkdir()
    (trace / "strokes.json").write_text(json.dumps({"strokes": []}), encoding="utf-8")
    read_page(page, trace)  # the CLI reading, for the same page
    cli_words = json.loads((trace / "words.json").read_text(encoding="utf-8"))["words"]

    reading = reading_for_page(Image.open(page))
    assert (reading.width, reading.height) == (PAGE_W, PAGE_H)
    assert len(reading.lines) == LINES, f"{LINES} lines drawn, {len(reading.lines)} read"
    assert [word.to_dict() for word in reading.words] == cli_words, "the reading's words differ from the CLI reading's"
    assert {frozenset(word.to_dict()) for word in reading.words} == {
        frozenset({"x0", "y0", "x1", "y1", "line", "baseline", "waistline"})
    }
    # every word names one of the reading's own lines, and carries its ink lines
    assert {word.line for word in reading.words} <= {line["index"] for line in reading.lines}
    for word in reading.words:
        assert word.baseline is not None and word.waistline is not None, "every word carries its measured ink lines"
        assert word.baseline > word.waistline


def test_every_word_is_inside_exactly_one_box(detected) -> None:
    boxes, words, _ = detected
    for box in words:
        centre = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        hits = [one for one in boxes if inside(centre, one)]
        assert len(hits) == 1, f"word at {centre} is inside {len(hits)} boxes"


def test_no_box_holds_two_lines(detected) -> None:
    """A box whose height exceeds the line spacing has swallowed its neighbour."""
    boxes, _, _ = detected
    for box in boxes:
        ys = [corner[1] for corner in box]
        assert max(ys) - min(ys) < LINE_SPACING, f"box spans {max(ys) - min(ys):.0f}px, spacing is {LINE_SPACING}"


def test_a_line_with_no_ink_gets_no_box(tmp_path: Path) -> None:
    """The detector reports what it finds: a blank page yields no boxes."""
    blank = tmp_path / "blank.png"
    Image.new("L", (PAGE_W, PAGE_H), 255).save(blank)
    (tmp_path / "strokes.json").write_text(json.dumps({"strokes": []}), encoding="utf-8")
    assert read_page(blank, tmp_path) == []


def test_the_baseline_is_the_row_the_letters_stand_on() -> None:
    """The baseline is where the letters stand, whatever ascenders and
    descenders do - measured on the component's own ink.

    The old estimator (the modal ink row) landed 26px high on a word whose
    letters are all x-height: the densest rows are the letter bodies, so the
    mode sits at their top. The bottom-contour mode is exact here: descender
    columns are a minority, so the most common bottom row IS the baseline.
    """
    import numpy as np

    from loft.document.detect.mark import Ink

    baseline = 70
    ys, xs, _span = _letter_ink(baseline)
    ink = Ink(np.array(ys, dtype=np.float32), np.array(xs, dtype=np.float32))
    assert ink.baseline_row() == baseline


def test_the_waistline_is_the_top_of_the_letters_bodies() -> None:
    """A word's font size is baseline minus waistline - the x-height - and is
    blind to ascenders and descenders, which is what box height gets wrong.

    Constructed ink: 26px letter bodies, two ascenders reaching to 46px, one
    descender to 26px below. The waistline must be the top of the bodies
    (baseline - 26), not the ascender tops.
    """
    import numpy as np

    from loft.document.detect.mark import Ink

    baseline = 70
    ys, xs, _span = _letter_ink(baseline)
    ink = Ink(np.array(ys, dtype=np.float32), np.array(xs, dtype=np.float32))
    assert ink.waistline_row() == baseline - 26


GAP = 4  # the whitespace between letters: a letter's rows never run full width


def _letter_ink(baseline: int, columns: int = 60, letter_w: int = 10) -> tuple[list[int], list[int], int]:
    """Letters standing on `baseline` with `GAP` whitespace between them;
    ascenders at letters 1 and 4, one descender at letter 2. Returns the ink
    and the word's total span (letters + gaps) - what an underline would span.

    The letters must not touch: welded boxes make every row run the full
    width, which no real word does and which is indistinguishable from an
    underline. The span lets a test draw an underline ACROSS the whole word."""
    ys: list[int] = []
    xs: list[int] = []
    letters = columns // letter_w
    for letter in range(letters):
        x_start = letter * (letter_w + GAP)
        top = baseline - 46 if letter in (1, 4) else baseline - 26
        bottom = baseline + 26 if letter == 2 else baseline
        for column in range(x_start, x_start + letter_w):
            for y in range(top, bottom + 1):
                ys.append(y)
                xs.append(column)
    return ys, xs, letters * letter_w + (letters - 1) * GAP


def test_an_underline_is_no_word_and_enters_no_words_measurement(tmp_path: Path) -> None:
    """An underline is NOT a word - and it never gets measured, because it is
    gone before any measurement: its component is a streak and is dropped when
    the page's words are found. The word above it therefore measures ITS OWN
    ink (the letters' bottom), and no word is emitted for the underline.

    The reviewer's ruling: 'It's not a word. We are calculating these
    measurements for words. Why are we including underlines at all?'"""
    from PIL import Image, ImageDraw

    page = tmp_path / "page.png"
    image = Image.new("L", (200, 200), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 100, 86, 120), fill=0)  # the word, standing on row 120
    draw.rectangle((40, 124, 86, 127), fill=0)  # the underline below it
    image.save(page)
    (tmp_path / "strokes.json").write_text(json.dumps({"strokes": []}), encoding="utf-8")
    read_page(page, tmp_path)

    words = json.loads((tmp_path / "words.json").read_text(encoding="utf-8"))["words"]
    assert len(words) == 1, f"underline must not be a word: {len(words)} words emitted"
    assert words[0]["baseline"] == 120, f"baseline {words[0]['baseline']} - the underline entered the word"


def _letter_ink(baseline: int, columns: int = 60, letter_w: int = 10) -> tuple[list[int], list[int], int]:
    """Letters standing on `baseline` with `GAP` whitespace between them;
    ascenders at letters 1 and 4, one descender at letter 2. Returns the ink
    and the word's total span (letters + gaps) - what an underline would span.

    The letters must not touch: welded boxes make every row run the full
    width, which no real word does and which is indistinguishable from an
    underline. The span lets a test draw an underline ACROSS the whole word."""
    ys: list[int] = []
    xs: list[int] = []
    letters = columns // letter_w
    for letter in range(letters):
        x_start = letter * (letter_w + GAP)
        top = baseline - 46 if letter in (1, 4) else baseline - 26
        bottom = baseline + 26 if letter == 2 else baseline
        for column in range(x_start, x_start + letter_w):
            for y in range(top, bottom + 1):
                ys.append(y)
                xs.append(column)
    return ys, xs, letters * letter_w + (letters - 1) * GAP


def _underline_row(ink: list[list[int]]) -> int:
    """The row of the longest continuous ink run in the word's ink - an
    underline is a flat stroke running most of the word's width, which no
    letter row is. In box height terms: the row, in the word's box, whose
    run is longest."""
    rows: dict[int, set[int]] = {}
    for dx, dy in ink:
        rows.setdefault(dy, set()).add(dx)
    best, best_len = 0, 0
    for y, cols in rows.items():
        ordered = sorted(cols)
        run = 1
        longest = 1
        for c1, c2 in zip(ordered, ordered[1:], strict=False):
            run = run + 1 if c2 == c1 + 1 else 1
            longest = max(longest, run)
        if longest > best_len:
            best, best_len = y, longest
    return best


def _fixture_mask(marks: list[Mark]) -> np.ndarray:
    """The ink mask the marks came from, rebuilt from their pixels."""
    height = int(max(m.pix[0].max() for m in marks if m.pix[0].size)) + 1
    width = int(max(m.pix[1].max() for m in marks if m.pix[1].size)) + 1
    mask = np.zeros((height, width), dtype=bool)
    for m in marks:
        mask[m.pix[0], m.pix[1]] = True
    return mask


def _fixture_marks() -> list[Mark]:
    """Page-01's real marks, committed as data — the detector's output on
    the canonical scan, WITHOUT the scan: real-world data enters tests as
    the marks file, never by opening the archive's images."""
    records = json.loads(Path(__file__).parent.parent.joinpath("fixtures", "page01-marks.json").read_text())["marks"]
    return [
        Mark(
            x0=r["x0"],
            y0=r["y0"],
            x1=r["x1"],
            y1=r["y1"],
            baseline=r["baseline"],
            waistline=r["waistline"],
            area=r["area"],
            cx=r["cx"],
            pix=(np.asarray(r["pix"][0], dtype=np.int64), np.asarray(r["pix"][1], dtype=np.int64)),
            line=r["line"],
            id=r["id"],
        )
        for r in records
    ]


def _fixture_strokes() -> list[list[tuple[float, float]]]:
    """The reviewer's traced strokes, committed (tests/fixtures/page01-wordseg)."""
    path = Path(__file__).parent.parent / "fixtures" / "page01-wordseg" / "strokes.json"
    return json.loads(path.read_text())["strokes"]


@pytest.fixture(scope="module")
def page01_marks() -> dict:
    """The mark finder's output on page-01, from the committed marks file.
    No line fitting, no box splitting. User: the four-word block (upper
    pair over Myra Hess) must arrive as left and right marks apart, each
    spanning both lines (the vertical weld is the splitter's job)."""

    return {m.id: m for m in _fixture_marks()}


def test_marks_separate_the_blocks_left_and_right_pair(page01_marks) -> None:
    """Left mark (Myra stack) and right mark (Hess stack) are apart: no one
    small mark covers both middles (x~1900 and x~1975 at y~2570)."""
    left_ids = _covering(page01_marks, 1900, 2570)
    right_ids = _covering(page01_marks, 1975, 2570)
    assert left_ids, "no small mark covers the left pair's middle"
    assert right_ids, "no small mark covers the right pair's middle"
    assert left_ids.isdisjoint(right_ids), f"left and right share mark(s): {left_ids & right_ids}"


def test_each_mark_spans_both_lines(page01_marks) -> None:
    """Each side's mark welds the upper word to the lower: the left mark
    covering (1900, 2570) also reaches the upper line (y <= 2540), and so
    does the right mark covering (1975, 2570)."""
    from loft.document.detect.mark import Components

    for x, y in ((1900, 2570), (1975, 2570)):
        covering = list(_covering(page01_marks, x, y))
        assert covering, f"no small mark covers ({x}, {y})"
        tops = [page01_marks[sid].y0 * Components.SCALE for sid in covering]
        assert min(tops) <= 2545, f"mark(s) {covering} start at {min(tops):.0f}, reach no upper word"


def _covering(page01_marks, x: float, y: float) -> set[str]:
    """Ids of small marks covering point (x, y) in page px — the giant
    welded shape 4847 spans the whole block and is excluded by area."""
    from loft.document.detect.mark import Components

    found = set()
    for s in page01_marks.values():
        if s.area >= 2000:
            continue
        if (
            s.x0 * Components.SCALE <= x <= s.x1 * Components.SCALE
            and s.y0 * Components.SCALE <= y <= s.y1 * Components.SCALE
        ):
            found.add(s.id)
    return found


@pytest.fixture(scope="module")
def page01_shapes() -> tuple:
    """Page-01's detector state, from the committed marks and strokes —
    no scan, no image. The splitter's inputs, run once per session: the
    user-verified one-word cases below pin its outputs, so a change in
    find_marks or fit_lines that moves a case fails loudly here, not
    silently in a sheet."""
    from loft.pipeline.detect.reader import LineFitter
    from loft.pipeline.detect.ruler import Ruler, writing_scale

    shapes = [m for m in _fixture_marks()]
    strokes = _fixture_strokes()
    traced = sorted(float(np.median([p[1] for p in s])) * PAGE_HEIGHT / 2 for s in strokes)
    ratio = Ruler.line_ratio(Ruler.traced_pitch(traced), writing_scale([s.height for s in shapes]))
    scale = Ruler.of([s.height for s in shapes], ratio)
    return {s.id: s for s in shapes}, LineFitter(scale).fit(shapes), scale


# Live splitter status, measured against the min-overlap waist rule
# (WAIST_RUN=10, WAIST_OVERLAP=0.5) — the status each pin below asserts.
# Whole (1 piece): 19583, 3780, 22082. Split: 4503→2, 9690→2, 6475→2,
# 5555→3, 1970→2, 683→3, 2723→2, 2875→2, 2911→2, 5514→2, 23194→3, 23150→2,
# 4847→4. The one-word pins below FAIL on this code: that is the open defect
# the waist-rule tunings chase, not a passing suite. Do not mark them green
# until the splitter earns it.
_ONE_WORD_CASES = {
    "19583": 1,
    "4503": 1,
    "9690": 1,
    "6475": 1,
    "5555": 1,
    "3780": 1,
    "1970": 1,
    "683": 1,
}


@pytest.mark.parametrize("raw_id", sorted(_ONE_WORD_CASES))
def test_one_word_is_never_split(page01_shapes, raw_id: str) -> None:
    """A connected word stays one mark: the row-to-line assignment may wobble
    mid-body, but the ink never narrows to a waist there, so no cut is real."""
    from loft.pipeline.detect.reader import split_shapes

    by_id, lines, scale = page01_shapes
    got = split_shapes([by_id[raw_id]], lines, scale.unit)
    assert len(got) == _ONE_WORD_CASES[raw_id], (
        f"id={raw_id}: {len(got)} pieces ({[(int(p.y0 * 2), int(p.y1 * 2)) for p in got]}), want one whole word"
    )


@pytest.fixture(scope="module")
def page01_writing() -> tuple:
    """The writing as the pipeline finds it — the find_writing fixpoint
    (which strips the rules and underlines) over the mask rebuilt from
    the committed marks' pixels; no scan, no image."""
    from loft.pipeline.detect.reader import Writing

    marks = _fixture_marks()
    mask = _fixture_mask(marks)
    traced = sorted(float(np.median([p[1] for p in s])) * PAGE_HEIGHT / 2 for s in _fixture_strokes())
    writing = Writing.of(mask, traced)
    return {s.id: s for s in writing.marks}, writing.lines, writing.scale, writing.stripped


def test_an_underline_does_not_join_words(page01_writing) -> None:
    """User: 'the words are only joined by the underline. We shouldn't
    consider an underline as joining anything.' The ink that arrived as one
    mark holding five words under one underline therefore comes back as
    five separate marks — the underline's ink is out of the raster."""
    from loft.document.detect.mark import Components

    marks, _lines, _scale, _stripped = page01_writing
    window = [
        s
        for s in marks.values()
        if s.x0 * Components.SCALE >= 1164
        and s.x1 * Components.SCALE <= 1802
        and s.y0 * Components.SCALE >= 3640
        and s.y1 * Components.SCALE <= 3718
    ]
    # six marks: the underline's residue is stripped before the weld, so the
    # five words return separately AND the island that was inside the weld's
    # envelope (mark 13897, "Henny"'s W) is exposed as its own component
    # instead of hidden — a joining decision for the gap rule.
    assert len(window) == 6, f"{len(window)} marks in the five-word window, want 6 incl. the exposed island"


@pytest.fixture(scope="module")
def page01_words() -> list[tuple[float, float, float, float]]:
    """The pipeline's words: the page measured and cut, as (x0, y0, x1, y1)
    in page pixels — the boxes the renders draw. From the committed marks
    (the mask rebuilt from their pixels); no scan, no image."""
    from loft.document.detect.mark import Components
    from loft.pipeline.detect.reader import Writing

    marks = _fixture_marks()
    mask = _fixture_mask(marks)
    traced = sorted(float(np.median([p[1] for p in s])) * PAGE_HEIGHT / Components.SCALE for s in _fixture_strokes())
    writing = Writing.of(mask, traced)
    return [
        (
            word.x0 * Components.SCALE,
            word.y0 * Components.SCALE,
            word.x1 * Components.SCALE,
            word.y1 * Components.SCALE,
        )
        for word in writing.cut(writing.scale.unit).marks
    ]


def _words_within(words, window: tuple[float, float, float, float]) -> list:
    """The words whose box lies inside the window (page px)."""
    x0, y0, x1, y1 = window
    return [w for w in words if w[0] >= x0 and w[2] <= x1 and w[1] >= y0 and w[3] <= y1]


def test_the_box_above_342_is_two_words(page01_words) -> None:
    """User, on the render: 'your box 2 in the image shows two words
    stacked' — box 334 (x1416-1520, y4492-4544) holds word 1 (y4492-4536) and
    the top of word 2 (y4538-4544, its rest in 342's component below, up to
    y4570). The window reaches y4600 so the merged second word counts."""
    inside = _words_within(page01_words, (1405.0, 4480.0, 1530.0, 4600.0))
    assert len(inside) == 2, f"{len(inside)} word box(es) at x1416-1520 y4492-4544, want the two stacked words"


def test_the_box_47_is_two_words(page01_words) -> None:
    """User: box 47 (x1950-2002, y2542-2596) 'is also two words
    stacked' — one word box."""
    inside = _words_within(page01_words, (1940.0, 2535.0, 2010.0, 2605.0))
    assert len(inside) == 2, f"{len(inside)} word box(es) at x1950-2002 y2542-2596, want the two words"


def test_no_word_box_contains_another(page01_words) -> None:
    """User: box 37 (x1484-2010, y2276-2768) 'is obviously not a word since
    it contains many other word boxes' — a box holding another whole box is
    a weld, not a word."""
    nested = [
        (outer, inner)
        for outer in page01_words
        for inner in page01_words
        if outer != inner
        and outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and outer[2] >= inner[2]
        and outer[3] >= inner[3]
    ]
    assert not nested, f"{len(nested)} word box(es) contain another, e.g. {nested[0]}"


def test_the_crossed_out_rows_split_at_the_gap(page01_shapes) -> None:
    """id=4847's two crossed-out rows are two pieces (user: 'each crossed-out
    line its own box'). The gap rule cuts at the near-empty rows y2730-2734
    between the bands — the boundary lands in the gap, neither row loses its
    ink."""
    from loft.document.detect.mark import Components
    from loft.pipeline.detect.reader import split_shapes

    by_id, lines, scale = page01_shapes
    got = split_shapes([by_id["4847"]], lines, scale.unit)
    assert len(got) == 2, f"4847 gave {len(got)} piece(s), want the two crossed-out rows"
    upper, lower = sorted(got, key=lambda p: p.y0)
    assert 2720 <= upper.y1 * Components.SCALE <= 2748, (
        f"split at {upper.y1 * Components.SCALE:.0f}, outside the gap y2730-2734"
    )
    assert lower.y1 * Components.SCALE >= 2760, "the lower row lost its bottom"


def test_the_split_pair_is_one_word(page01_shapes) -> None:
    """User, ruling on the zoomed cut rows: raw 5514 is a SINGLE word and
    must not be divided; the contrary reading came from the render boxes
    rather than from the ink."""
    from loft.pipeline.detect.reader import split_shapes

    by_id, lines, scale = page01_shapes
    got = split_shapes([by_id["5514"]], lines, scale.unit)
    assert len(got) == 1, f"id=5514: {len(got)} pieces, want one whole word"


def test_the_pupil_block_reads_four_words(page01_shapes) -> None:
    """User: the block reads 'Pupil of / Myra Hess' — four words.
    Rulings from the case sheets: raw 2723 is ONE digit (the mid-body cut
    y2556 is a chop, must refuse). Raw 2875's upper piece is a word fragment
    that must NOT be split off (user: 'that upper piece is indeed a word
    fragment that shouldn't be split. That's unrelated to the fact that the
    picture contains two words'), so the mid-word chop stays merged; the
    picture's TWO words are 'of' and 'hess', and user ruled box 47 (same
    mark) splits there — the gap rule cuts at y2558. Raw 2911 welds the word
    on the line above to the word below and that separation is correct (2
    pieces). No rule/underline is claimed in 2875."""
    from loft.pipeline.detect.reader import split_shapes

    by_id, lines, scale = page01_shapes
    pupil = split_shapes([by_id["2723"]], lines, scale.unit)
    of_hess = split_shapes([by_id["2875"]], lines, scale.unit)
    myra_hess = split_shapes([by_id["2911"]], lines, scale.unit)
    assert len(pupil) == 1, f"2723 (one digit) split in {len(pupil)}"
    assert len(of_hess) == 2, f"2875 gave {len(of_hess)} piece(s), want 'of' | 'hess' (user 2026-09-17)"
    assert len(myra_hess) == 2, f"2911 (upper word + lower word) gave {len(myra_hess)} piece(s), want 2"


def test_stacked_pair_stays_two_words(page01_shapes) -> None:
    """User: render 327 (raw 23194's upper piece) sits above a separate
    lower word with clean paper between — the split is correct and the
    pieces must stay two words, never merged."""
    from loft.document.detect.mark import Components
    from loft.pipeline.detect.reader import split_shapes

    by_id, lines, scale = page01_shapes
    got = split_shapes([by_id["23194"]], lines, scale.unit)
    assert len(got) == 2, f"id=23194: {len(got)} pieces, want the two words apart"
    assert got[0].y1 * Components.SCALE < got[1].y0 * Components.SCALE, "the stacked pieces overlap"


def test_the_gapped_marks_keep_their_own_pieces(page01_shapes) -> None:
    """User, ruling against each mark's OWN outlined sheet: raw 22082
    (render 324) is ONE piece; raw 23150 (render 332) is TWO — its cut
    stands."""
    from loft.pipeline.detect.reader import split_shapes

    by_id, lines, scale = page01_shapes
    assert len(split_shapes([by_id["22082"]], lines, scale.unit)) == 1, "render 324 (22082) split"
    assert len(split_shapes([by_id["23150"]], lines, scale.unit)) == 2, "render 332 (23150) did not split in two"

    # Marks the user ruled hold more than one word: welded ink the detector
    # reports as one word. 18092 = "life" over "facilities"; 7105 = "some
    # composition". 14187's five words are covered by the underline test
    # below — they were welded by the underline, not by each other.


_WELDED_CASES = {
    "18092": 2,
    "7105": 2,
}


@pytest.mark.parametrize("raw_id", sorted(_WELDED_CASES))
def test_a_welded_mark_yields_its_words(page01_shapes, raw_id: str) -> None:
    """A mark holding several words comes back as several pieces: the words
    are welded (no clean column gap), so the splitter must find them anyway.
    User rulings."""
    from loft.pipeline.detect.reader import split_shapes

    by_id, lines, scale = page01_shapes
    got = split_shapes([by_id[raw_id]], lines, scale.unit)
    assert len(got) == _WELDED_CASES[raw_id], f"id={raw_id}: {len(got)} piece(s), want {_WELDED_CASES[raw_id]}"


def test_a_detached_line_is_a_rule_or_an_underline_and_a_fragment_is_neither(page01_shapes) -> None:
    """A line the writer drew cedes from the words; a word's fragment does not.

    User, on the boxed pieces: 7105's lower piece is a rule (it is not
    directly aligned with the words above), 9676's is an underline (it is),
    and 683's bottom fragment, 2875's upper piece and 6475's first piece are
    not lines at all — they stay with their words."""
    from loft.pipeline.detect.reader import split_shapes

    by_id, lines, scale = page01_shapes
    pieces = split_shapes(list(by_id.values()), lines, scale.unit)

    def kinds(mark_id: str) -> list[str | None]:
        family = [piece for piece in pieces if piece.id.split("_")[0] == mark_id]
        return [piece.classify_line([o for o in family if o is not piece], pieces, scale.unit) for piece in family]

    assert kinds("7105") == [None, "rule"], f"7105: {kinds('7105')}, want its lower piece a rule"
    assert kinds("9676") == [None, "underline"], f"9676: {kinds('9676')}, want its lower piece an underline"
    for mark_id in ("683", "2875", "6475"):
        assert not any(kinds(mark_id)), f"{mark_id}: {kinds(mark_id)} — none of that ink is a line"


def test_every_mark_indexes_the_lines_the_writing_keeps(tmp_path: Path) -> None:
    """A mark's line index is an index into the writing's OWN lines.

    `_settled` drops the fitted lines no shape ended on, so the attachment
    must number the marks against the filtered list it is given — numbering
    against the wider pre-filter fit leaves marks pointing at lines the
    writing does not have. That is the words' own line structure (the draft
    rows a page shows before any line is drawn), so the leak showed up as a
    page whose rows were numbered past the rows it had: page-01 read 39
    lines with 41 word-lines; the draft rows came out 41."""
    page = tmp_path / "p.png"
    synthetic_page(page)
    writing = Writing.of(ink_mask(Image.open(page)), [])
    marks = writing.marks
    assert marks
    baseline = marks[0].baseline
    # the fit before the filter: an empty line above the marks' own, which
    # the filter then drops (the shape of the page-01 leak)
    dropped = Line(a=0.0, b=baseline - 2 * LINE_SPACING)
    kept_line = Line(a=0.0, b=baseline)
    wide = Writing(marks=marks, lines=[dropped, kept_line], scale=writing.scale, stripped=0)
    kept = [kept_line]

    wide._attach(kept)

    assert {mark.line for mark in marks} == {0}, "a mark points at a line the writing dropped"
    assert len(kept_line.shapes) == len(marks), "the kept line lost the marks it holds"


def _mark(x0: float, y0: float, x1: float, y1: float) -> Mark:
    """A shape with a box and nothing else — `covered_by` reads geometry only."""
    return Mark(
        x0=x0,
        y0=y0,
        x1=x1,
        y1=y1,
        baseline=y1,
        waistline=y0,
        area=(x1 - x0) * (y1 - y0),
        cx=(x0 + x1) / 2,
        pix=(np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)),
    )


def test_a_sparsely_sampled_drag_covers_the_words_between_its_points() -> None:
    """A fast drag is sampled at a few points far apart. The line is the
    segments between the samples, so testing the samples alone would miss the
    words between them."""
    from loft.document.point import Point
    from loft.pipeline.detect.reader import covered_by

    shape = _mark(10, 0, 20, 20)  # half-resolution: page x 20..40, y 0..40
    stroke = [Point(0, 10), Point(80, 10)]  # samples either side of the word
    assert covered_by(stroke, [shape], 0.0) == [shape]
    # a stroke running beside the word, not through it, still covers nothing
    beside = [Point(0, 200), Point(80, 200)]
    assert covered_by(beside, [shape], 0.0) == []
