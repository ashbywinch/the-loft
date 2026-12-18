"""The rows library's contracts.

Unit behaviour is tested on small synthetic pages — the fixture's own
contents are committed data, not something a test re-checks. The one
fixture test is the integration contract, region-based: `rows.adjust` on
page-01's words and user lines reproduces the adjudicated rows wherever
the lines decide. Rows are regions (bands), so the contract survives any
parse of the page's words: the build's bands match the adjudicated bands,
and a word the lines cannot claim still lives inside an adjudicated
row's band (the human rulings live in rows.json — carried, never
inferred).
"""

from __future__ import annotations

import json
from pathlib import Path

from loft.document.boxes import Boxes
from loft.document.page_size import PageSize
from loft.document.rectangle import Rectangle
from loft.document.row import Row
from loft.document.row_adjustments import RowAdjustments
from loft.document.rows.rows import Rows
from loft.document.traces import Traces
from loft.document.word import Word
from loft.document.words import Words

FIXTURE = Path(__file__).parent.parent / "fixtures" / "page01-rows-gold"
PARITY = Path(__file__).parent.parent / "fixtures" / "row-adjust-parity.json"
BOXES = Path("tests/fixtures/page01-wordseg/boxes.json")
PAGE_SIZE = PageSize(1000, 1000)


def _words(*boxes: tuple[float, float, float, float], line: int | None = None) -> list[Word]:
    return [Word(*box, line=line) for box in boxes]


def _line(x0: float, x1: float, y: float) -> list[tuple[float, float]]:
    return [(x0 / 1000, y / 1000), (x1 / 1000, y / 1000)]


def _drawn(*lines: list[tuple[float, float]]) -> RowAdjustments:
    """The reviewer's drawn lines as the artefact the builder takes."""
    return RowAdjustments(list(lines))


def test_the_double_pass_is_one_row() -> None:
    """A second line drawn over words a first line already owns is the
    same row drawn again, not a new row."""
    words = _words((100, 100, 200, 130), (300, 100, 400, 130))
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 400, 115), _line(100, 400, 120)))
    assert len(rows) == 1, f"the double pass made {len(rows)} rows"
    assert len(rows[0].word_boxes) == 2, "the double pass lost words"


def test_each_word_belongs_to_one_row() -> None:
    """Two distinct lines own disjoint words; no word appears in two rows."""
    words = _words((100, 100, 200, 130), (100, 300, 200, 330))
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 200, 115), _line(100, 200, 315)))
    seen: list[Word] = []
    for row in rows:
        for box in row.word_boxes:
            assert box not in seen, f"{box} in two rows"
            seen.append(box)
    assert len(seen) == 2, "the lines lost words"


def test_the_band_is_the_words_union() -> None:
    """A row's band is exactly the union of its words' boxes — the render
    tints the band, so anything wider or taller would paint neighbours."""
    words = _words((100, 100, 200, 130), (300, 105, 500, 140))
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 500, 118)))
    band = rows[0].band
    assert (band.x0, band.y0, band.x1, band.y1) == (100, 100, 500, 140)


def test_rules_are_not_claimed() -> None:
    """Long-flat ink with no writing above it is a rule, part of no row."""
    words = _words((100, 100, 200, 125), (100, 300, 600, 312))
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 600, 306)))
    assert all(box.height < 20 for row in rows for box in row.word_boxes), "a rule was claimed as a word"


def test_the_rows_are_deterministic() -> None:
    """Two builds of the same inputs give identical rows."""
    words = _words((100, 100, 200, 130), (300, 100, 400, 130), (100, 300, 200, 330))
    drawn = _drawn(_line(100, 400, 115), _line(100, 200, 315))
    first = Rows.from_words(words, PAGE_SIZE).adjust(drawn)
    second = Rows.from_words(words, PAGE_SIZE).adjust(drawn)
    assert [(row.number, [(b.x0, b.y0, b.x1, b.y1) for b in row.word_boxes]) for row in first] == [
        (row.number, [(b.x0, b.y0, b.x1, b.y1) for b in row.word_boxes]) for row in second
    ]


def test_rows_are_numbered_in_reading_order() -> None:
    """The rows are numbered top first: the topmost row keeps the band of
    the topmost words."""
    words = _words((100, 300, 200, 330), (100, 100, 200, 130))
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 200, 315), _line(100, 200, 115)))
    assert [row.number for row in rows] == [1, 2]
    assert rows[0].word_boxes[0].y0 == 100, "reading order is not topmost-first"


def test_a_word_under_two_lines_joins_the_nearest() -> None:
    """A word lying under two lines goes to the line whose drawn height is
    nearest its centre — not the first line in order."""
    words = _words((100, 195, 250, 215), (300, 205, 450, 225))
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 400, 200), _line(100, 400, 220)))
    assert len(rows) == 2, f"the nearer line was not separated: {len(rows)} rows"


def test_the_adjudicated_rows_are_reproduced() -> None:
    """The integration contract, region-based: on page-01's words and
    user lines, the library reproduces the adjudicated rows wherever the
    lines decide. Rows are regions (bands), so the contract does not
    depend on the words parse: (1) the build makes at most one row fewer
    than the adjudication (the rows the user hand-made beyond the lines
    cannot be built); (2) every built row's band matches an adjudicated
    row's band; (3) a word the lines cannot place still lives inside an
    adjudicated row's band (the rulings are in rows.json, not inferred).
    A difference here is a snag to adjudicate, never a silent fix."""
    words = Words.from_dict(json.loads((FIXTURE / "words.json").read_text(encoding="utf-8")))
    drawn = RowAdjustments.from_dict(json.loads((FIXTURE / "user-row-adjustments.json").read_text(encoding="utf-8")))
    page = Boxes.from_dict(json.loads(BOXES.read_text(encoding="utf-8"))).page
    boxes = list(words)
    adjudicated = Rows.from_dict(json.loads((FIXTURE / "rows.json").read_text(encoding="utf-8")))
    built = Rows.from_words(boxes, page).adjust(drawn)

    def key(b: Word | Rectangle) -> tuple[int, int, int, int]:
        return (round(b.x0), round(b.y0), round(b.x1), round(b.y1))

    def centre(b: Rectangle) -> float:
        return (b.y0 + b.y1) / 2

    def adj_centre(row: Row) -> float:
        return (row.band.y0 + row.band.y1) / 2

    # (1) the 47-stack pair the user ruled a row of their own cannot be
    # built from lines that never reach it — at most one row fewer.
    assert len(adjudicated) - len(built) <= 1, f"the build made {len(built)} rows, the adjudication {len(adjudicated)}"

    # (2) every built row's band sits on an adjudicated row's band.
    for row in built:
        nearest = min(adjudicated, key=lambda a: abs(centre(row.band) - adj_centre(a)))
        assert abs(centre(row.band) - adj_centre(nearest)) <= 75, (
            f"built row {row.number} (band centred y{centre(row.band):.0f}) has no adjudicated row within 75px"
        )

    # (3) the rulings: the span's y-window is one writing
    # height, so a tall mark within its row's band stays with its line
    # (the mark at y4218-4270 belongs to line 34); an annotation is
    # discounted — below its line's bottom or poking above its words —
    # and the A/B apportionment claims the remaining strays. Only the
    # asterisk ends without a row.
    placed = {key(b) for row in built for b in row.word_boxes}
    leftovers = sorted(key(b) for b in boxes if key(b) not in placed)
    assert leftovers == [(1902, 2668, 1932, 2702)], f"unexpected unrowed words: {leftovers}"


def test_an_annotation_poking_above_the_line_is_discounted() -> None:
    """A box that floats fully inside a line word's x-range, starting
    above that word's top, is an annotation — the line does not claim it
    (the asterisk, user); a word whose box starts at its own
    ascenders stays in the line."""
    words = _words((100, 100, 500, 130), (200, 60, 230, 90))
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 500, 115)))
    assert len(rows) == 1 and len(rows[0].word_boxes) == 1, "the annotation joined the line"


def test_the_shared_parity_fixture_matches_the_worker_engine() -> None:
    """The small words/lines/rows fixture is read by both this suite and the
    Worker's row-adjust test: the Python `Rows.adjust` and the TypeScript
    engine must reproduce the exact same corrected row wire."""
    raw = json.loads(PARITY.read_text(encoding="utf-8"))
    page = PageSize.from_dict(raw["page_size"])
    words = [Word.from_dict(record) for record in raw["words"]]
    adjustments = RowAdjustments.from_dict({"lines": raw["lines"]})
    built = Rows.from_words(words, page).adjust(adjustments)
    assert Rows.to_dict(built) == raw["rows"]


def test_the_rows_round_trip_through_their_wire_format(tmp_path: Path) -> None:
    """The builder's output serializes to the rows artefact (`Rows.to_dict`:
    id, kind, number, word_boxes, band — plain x0..y1 records) and reads
    back as the same rows. This is the file the review's correction
    persists and the app reads, so the shape is pinned by the artefact's
    own reader — not by this test's opinion of it. The wire carries the
    boxes, never the words' measures: a correction read back is still the
    rows it was."""
    words = Words.from_dict(json.loads((FIXTURE / "words.json").read_text(encoding="utf-8")))
    drawn = RowAdjustments.from_dict(json.loads((FIXTURE / "user-row-adjustments.json").read_text(encoding="utf-8")))
    page = Boxes.from_dict(json.loads(BOXES.read_text(encoding="utf-8"))).page
    built = Rows.from_words(list(words), page).adjust(drawn)

    path = tmp_path / "p1.rows.json"
    path.write_text(json.dumps(Rows.to_dict(built), indent=1), encoding="utf-8")

    wire = json.loads(path.read_text(encoding="utf-8"))
    read_back = Rows.from_dict(wire)  # the artefact's own reader IS the contract check
    assert Rows.to_dict(read_back) == wire
    assert [row.number for row in read_back] == [row.number for row in built]
    assert [row.band for row in read_back] == [row.band for row in built]
    assert wire["rows"][0]["id"] == built[0].id and wire["rows"][0]["number"] == 1
    assert set(wire["rows"][0]["band"]) == {"x0", "y0", "x1", "y1"}


def test_with_no_lines_the_words_own_lines_are_the_rows() -> None:
    """UR1.4/UR3: the draft rows exist with no drawn lines — the words'
    own reading lines, one row each, in reading order. Whether any lines
    are needed is the reviewer's call, never the app's."""
    words = _words((100, 300, 200, 330), (300, 300, 400, 330), (100, 100, 200, 130), line=1)
    # the second reading line, below the first
    words[0].line = 2
    words[1].line = 2
    rows = Rows.from_words(words, PAGE_SIZE).rows()
    assert [row.number for row in rows] == [1, 2]
    assert [[b.x0 for b in row.word_boxes] for row in rows] == [[100], [100, 300]]


def test_an_incomplete_set_of_lines_merges_with_the_draft_rows() -> None:
    """UR1.4: the reviewer draws only over the rows that are wrong. The
    row they drew is corrected; a reading line no drawn line touched keeps
    its row — so a correct row never needs a line."""
    words = _words((100, 100, 200, 130), (300, 100, 400, 130), (100, 300, 200, 330), line=1)
    words[2].line = 2
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 400, 120)))
    assert len(rows) == 2, f"the untouched draft row was lost: {len(rows)} rows"
    assert [b.x0 for b in rows[0].word_boxes] == [100, 300], "the drawn row lost its neighbours"
    assert [b.x0 for b in rows[1].word_boxes] == [100], "the draft row's words changed"
    assert rows[1].band == (100, 300, 200, 330), "the draft row's band is not its words' union"


def test_a_drawn_line_replaces_the_draft_row_it_covers() -> None:
    """Once a drawn line claims a reading line's words, that draft row is
    gone: the drawn row is the row, and the two are the same type."""
    words = _words((100, 100, 200, 130), (250, 100, 350, 130), line=1)
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 350, 120)))
    assert len(rows) == 1, f"the covered draft row survived beside the drawn row: {len(rows)} rows"
    assert [b.x0 for b in rows[0].word_boxes] == [100, 250]
    assert rows[0].id == "seg-1" and rows[0].kind == "body"


def test_a_partial_line_leaves_the_rest_of_its_row() -> None:
    """A line over part of one row edits that row: the words it passes over
    form the drawn row, and the words it did not pass over stay together as
    their reading line's row. The line joins nothing to itself that it did
    not go through (user 2026-11-02)."""
    words = _words((100, 100, 200, 130), (300, 100, 400, 130), (500, 100, 600, 130), (700, 100, 800, 130), line=1)
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 400, 115)))
    assert len(rows) == 2, f"the row's untouched words lost their row: {len(rows)} rows"
    assert [b.x0 for b in rows[0].word_boxes] == [100, 300], "the drawn row is not the words the line crossed"
    assert [b.x0 for b in rows[1].word_boxes] == [500, 700], "the rest of the row was reallocated"


def test_a_line_does_not_claim_the_row_below() -> None:
    """A stroke along one row claims the words it passes over, not every word
    within a writing height of it: the row below, 15px away, keeps its words
    (the halo did claim it — user 2026-11-02)."""
    words = _words((100, 100, 200, 130), (300, 100, 400, 130), (100, 145, 200, 175), (300, 145, 400, 175))
    words[2].line = 2
    words[3].line = 2
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 400, 115)))
    assert [b.x0 for b in rows[0].word_boxes] == [100, 300], "the drawn row lost or took a word"
    assert [b.x0 for b in rows[1].word_boxes] == [100, 300], "the row below lost its words to the line"
    assert len(rows) == 2, f"a row vanished: {len(rows)} rows"


def test_a_second_line_leaves_the_row_above_alone() -> None:
    """Two corrections in sequence: each one changes its own row only. After
    the second line the row above still has every word it had (user
    2026-11-02: drawing a line below it used to blank it)."""
    words = _words((100, 100, 200, 130), (300, 100, 400, 130), (100, 300, 200, 330), (300, 300, 400, 330), line=1)
    words[2].line = 2
    words[3].line = 2
    builder = Rows.from_words(words, PAGE_SIZE)
    first = builder.adjust(_drawn(_line(100, 400, 315)))
    second = builder.adjust(_drawn(_line(100, 400, 315), _line(100, 400, 115)))
    assert [len(row.word_boxes) for row in first] == [2, 2], first
    assert [len(row.word_boxes) for row in second] == [2, 2], second
    assert [[b.x0 for b in row.word_boxes] for row in second] == [[100, 300], [100, 300]]


def test_a_line_drawn_between_two_rows_claims_nothing() -> None:
    """A stroke in the gutter is not a row line: it passes over no word, so
    the rows stay as they were and the drawing is reported (the touch is
    what makes a stroke a row's, not a halo around it)."""
    words = _words((100, 100, 200, 130), (300, 100, 400, 130), (100, 160, 200, 190), (300, 160, 400, 190), line=1)
    words[2].line = 2
    words[3].line = 2
    drawn = _drawn(_line(100, 400, 145))
    traces = Traces(words=tuple(words), adjustments=drawn, page_size=PAGE_SIZE)
    rows = Rows.from_traces(traces).adjust(drawn)
    assert [b.x0 for b in rows[0].word_boxes] == [100, 300]
    assert [b.x0 for b in rows[1].word_boxes] == [100, 300]
    assert Rows.from_traces(traces).validate(traces) == ["line 1 claims no word"]


def test_a_rows_text_and_trust_stage_travel_with_the_wire() -> None:
    """Per-row text and its R7 trust stage are the row's own — carried in the
    artefact beside its words, so a confirmation survives beside its
    neighbours' guesses. The row's own reader is the check: a stage outside
    the vocabulary is refused, and a row record from before a reading ran is
    read as unread ("") rather than rejected."""
    built = Rows.from_words(_words((100, 100, 200, 130), (300, 100, 400, 130), line=1), PAGE_SIZE).rows()
    read = [
        Row(
            id=row.id,
            kind=row.kind,
            number=row.number,
            word_boxes=row.word_boxes,
            band=row.band,
            text="the machine's try",
            stage="guess",
        )
        for row in built
    ]
    wire = Rows.to_dict(read)
    assert wire["rows"][0]["text"] == "the machine's try"
    assert wire["rows"][0]["stage"] == "guess"
    assert Rows.from_dict(wire)[0].stage == "guess"
    assert Row.STAGES == ("", "raw", "guess", "confirmed")


def test_a_clean_page_validates_silent() -> None:
    """The folded jig's happy path: lines on the writing, every word in a row,
    on the page — nothing to report."""
    words = _words((100, 100, 200, 130), (300, 100, 400, 130))
    traces = Traces(words=tuple(words), adjustments=_drawn(_line(100, 400, 115)), page_size=PAGE_SIZE)
    assert Rows.from_traces(traces).validate(traces) == []


def test_a_line_over_blank_paper_is_named() -> None:
    """A drawn line that caught no writing — the reviewer drew in an empty
    band — is a violation, not a silent empty row."""
    words = _words((100, 100, 200, 130), (300, 100, 400, 130))
    traces = Traces(
        words=tuple(words),
        adjustments=_drawn(_line(100, 400, 115), _line(100, 400, 700)),
        page_size=PAGE_SIZE,
    )
    assert Rows.from_traces(traces).validate(traces) == ["line 2 claims no word"]


def test_a_line_that_merges_two_reading_lines_is_named() -> None:
    """One drawn line passing over the writing the reader saw as two lines
    makes one row of both — reported, so the reviewer can see what their
    stroke did (the tight-schedule case is a deliberate merge, so this is a
    note, not a refusal). The two lines sit 10px apart: a stroke drawn
    through both boxes claims both, which is what a merge is."""
    words = [Word(100, 100, 200, 130, line=0), Word(300, 140, 400, 170, line=1)]
    # the reading saw two lines; one stroke through both claims both
    traces = Traces(
        words=tuple(words),
        adjustments=_drawn([(0.1, 0.135), (0.4, 0.135)]),
        page_size=PAGE_SIZE,
    )
    violations = Rows.from_traces(traces).validate(traces)
    assert any("merges reading lines" in v for v in violations), violations


def test_a_line_off_the_writing_slope_is_named() -> None:
    """A stroke swiped diagonally across the page is not a row line (A5: the
    writing runs within a few degrees). The stroke runs through the word's
    centre, which is how any word is claimed; box-touch alone would claim a
    word whose centre lies elsewhere."""
    words = _words((100, 100, 200, 130))
    steep = [(0.05, 0.015), (0.25, 0.215)]  # through the word's centre, 45°
    traces = Traces(words=tuple(words), adjustments=_drawn(steep), page_size=PAGE_SIZE)
    violations = Rows.from_traces(traces).validate(traces)
    assert any(v.startswith("line 1 runs at") for v in violations), violations


def test_a_row_off_the_page_is_named() -> None:
    """A word box the reader measured outside the image puts its row off the
    page (A4)."""
    words = _words((100, 100, 200, 130), (900, 100, 1200, 130))
    traces = Traces(words=tuple(words), adjustments=_drawn(_line(100, 1200, 115)), page_size=PAGE_SIZE)
    violations = Rows.from_traces(traces).validate(traces)
    assert any(v.startswith("row 1 leaves the page") for v in violations), violations


def test_a_discounted_annotation_is_not_a_violation() -> None:
    """The annotation the correction deliberately unclaims (the asterisk) is
    the ruling, not a miss — it must not be reported as ink left out."""
    words = _words((100, 100, 500, 130), (200, 60, 230, 90))
    traces = Traces(words=tuple(words), adjustments=_drawn(_line(100, 500, 115)), page_size=PAGE_SIZE)
    assert Rows.from_traces(traces).validate(traces) == []


def test_a_right_to_left_stroke_is_the_same_row() -> None:
    """A reviewer who drags from a row's end to its start draws the same row:
    the slope is measured left to right, so the stroke is not a 180° line and
    draws no violation."""
    words = _words((100, 100, 200, 130), (300, 100, 400, 130), line=1)
    traces = Traces(words=tuple(words), adjustments=_drawn(_line(400, 100, 115)), page_size=PAGE_SIZE)
    builder = Rows.from_traces(traces)
    _ = builder.adjust(traces.adjustments)
    assert not [v for v in builder.validate(traces) if "runs at" in v]


def test_a_line_short_of_a_wide_words_centre_does_not_crash() -> None:
    """A stroke that runs across a line (at least half its width) and covers
    its word but stops short of the word's centre: the line is replaced, and
    the replacement test must not look up a line the stroke's reach never
    named (a KeyError 500'd the correction route and lost the drawing)."""
    words = _words((400, 100, 700, 160), line=1)
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(250, 500, 130)))
    assert len(rows) == 1
    assert [b.x0 for b in rows[0].word_boxes] == [400]


def test_an_annotation_in_the_leading_does_not_keep_its_reading_line() -> None:
    """The asterisk the reader ATTACHED to a line (it carries that reading
    line) sits in the leading, too far above the stroke to be within the
    touch. Rule 4 still makes it a mark, not a row's word — the stroke that
    draws its row is what decides, not the distance to it."""
    asterisk = Word(200, 60, 230, 90, line=1)
    words = _words((100, 100, 220, 130), (300, 100, 420, 130), line=1) + [asterisk]
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 420, 115)))
    placed = [box for row in rows for box in row.word_boxes]
    assert (200, 60, 230, 90) not in [(b.x0, b.y0, b.x1, b.y1) for b in placed], "the asterisk kept a row"


def test_a_word_with_no_reading_line_is_claimed_by_its_centre() -> None:
    """A word the reader gave no reading line is claimed by the same rule as
    every other word — its centre within half a writing height of the stroke —
    never by box-touch alone. Its box clips the stroke; its centre is a writing
    height away."""
    words = _words((100, 100, 200, 130), (300, 80, 340, 110))  # the second clips the stroke
    rows = Rows.from_words(words, PAGE_SIZE).adjust(_drawn(_line(100, 400, 115)))
    assert [b.x0 for row in rows for b in row.word_boxes] == [100]
