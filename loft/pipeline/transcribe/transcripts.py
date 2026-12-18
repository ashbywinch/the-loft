"""Transcribing a page's rows: the machine's per-row text.

A TRANSCRIPT is one page's texts, each a `RowTranscript` (loft/document/row_transcript.py); the
DETECTOR's reading (`tools/reader.py`'s `Reading`) is a different thing — the
fitted lines and split words `words.json` holds. This module turns the former out
of the latter.

A page is read by NUMBERING ITS ROWS — one numbered chip per row, drawn at the
end of the line it belongs to and in that row's own colour, over the row's
tinted band — and asking the model for the writing of each numbered row. The
page arrives as short bands (bands reach the model at the page's own
resolution; one tall image does not), each band carrying exactly the rows it
holds. A row the bands leave blank or doubled is then shown ALONE: a crop of
its own words with everything else painted over in the paper's colour, so a
neighbour's writing cannot be read as this row's.

This is the pipeline's read stage (`tools/pipeline.py`'s `_read_pages`) and it
is also its own eval: there is no confirmed transcript for these pages yet, so
the run checks what needs none — the contract holds (every numbered row
appears in exactly one transcript, none missing, none twice), the kinds are
counted, and the transcript is not degenerate (no row without words, plausible
words per row, transcripts distinct — a model repeating one line down the page
is a failure with no gold needed).

The raw answer and the numbered renders are written beside the run, so a
failure is diagnosed from the artifact rather than re-billed — to
`work/eval-rows-transcript/`, a generated directory (gitignored): they are
outputs of a real page, never repo content.

Usage: PYTHONPATH=. .venv/bin/python -m pipeline.transcribe.transcripts [page...]
"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from operator import attrgetter
from pathlib import Path

import numpy as np
from PIL import Image

from loft.document.numbered_rows import NumberedRows
from loft.document.page_size import PageSize
from loft.document.rectangle import Rectangle
from loft.document.row import Row
from loft.document.row_adjustments import RowAdjustments
from loft.document.row_transcript import RowTranscript
from loft.document.rows.render import render_rows
from loft.document.rows.rows import Rows
from loft.document.transcript import Transcript, TranscriptError
from loft.document.word import Word
from loft.document.words import Words
from loft.pipeline.detect.reader import reading_for_page
from loft.pipeline.model.config import ModelConfig
from loft.pipeline.model.token_usage import TokenUsage
from loft.pipeline.model.vlm import VlmOptions, transcribe_images_vlm
from loft.pipeline.model.vlm_answer import VlmAnswer
from loft.pipeline.transcribe.page_bands import PageBands
from loft.pipeline.transcribe.row_reading import RowReading
from loft.pipeline.transcribe.row_texts import RowTexts
from loft.pipeline.transcribe.transcription_report import TranscriptionReport


def words_from(path: Path) -> list[Word]:
    """The words a rows file was adjudicated against: the committed parse, so
    the numbering the reviewer's decision was made in is the numbering the
    reader is shown."""
    return list(Words.from_dict(json.loads(path.read_text(encoding="utf-8"))))


def drawn_lines(path: Path) -> RowAdjustments:
    """The reviewer's drawn row lines a fixture carries — the artefact's own
    reader validates them."""
    return RowAdjustments.from_dict(json.loads(path.read_text(encoding="utf-8")))


def words_for(image_path: Path, image: Image.Image) -> list[Word]:
    """The page's words, as the rows builder wants them: the reading's own
    words, each carrying its reading line."""
    reading = reading_for_page(image)
    return list(reading.words)


@dataclass(frozen=True)
class Transcriber:
    """One page being read: its rows, where its artifacts go, and what reads it.

    The transcription is ONE pass over this — the bands, the rows they leave, the
    answer, the verdict — so the pass travels as this record rather than as five
    arguments threaded through four functions.
    """

    OUT_DIR = Path("work/eval-rows-transcript")
    # the page the other real-model evals already use (a cursive letter, our best
    # case); a page with no confirmed transcript is still readable
    SYSTEM = (
        "You read a scanned page of handwriting. The image shows the page with its rows "
        "numbered: one numbered chip per row of writing, in reading order, sitting beside "
        "the row it labels. The number IS the row's number.\n\n"
        "Each chip is drawn in the colour of the line it belongs to, and every line of "
        "writing is tinted that same colour: the chip and its row are one colour. When it "
        "is unclear which line a number belongs to — the writing is crowded, the chip sits "
        "between two lines, or two chips are close together — the tint decides it: match "
        "the chip to the line whose tint is the SAME colour as the chip, and read that line "
        "as that number's row.\n\n"
        "For every numbered row, return its writing. Group the rows that are ONE piece of "
        "writing into ONE segment, listing its rows in order — a sentence broken across "
        "rows, a quotation or a quoted passage, an address, a date line, a marginal note "
        "that runs down the margin, an inserted phrase. Do not return a block of writing "
        "as one segment per row; never give a row two transcripts. A row you cannot read "
        'comes back with "transcript": "" — never guess at it and never dwell on it; an '
        "empty transcript is the correct answer for writing you cannot make out.\n\n"
        "Types:\n"
        "- body: the running text\n"
        "- interjection: writing meant to be read inside other text, wherever it sits on "
        "the page — in the margin too. It REQUIRES interjection_after: the row it goes "
        "into; and interjection_after_text: the words immediately before the point, "
        "copied from that row's own transcript, so the point sits after them (omit it "
        "only when the page gives no place)\n"
        "- marginalia: writing in the margin LEFT or RIGHT of the body's whole text "
        "block — running down beside the body, outside it (bar a few letters that stray "
        "in). Anything ABOVE or BELOW the body's text is not marginalia: a postscript is "
        "body writing; a heading, address or date line is a note. Marginalia has NO "
        "interjection_after\n"
        "- note: a separated block that is not the running text and not in the margin — a "
        "quoted passage, an address or a date block, a boxed or bracketed aside. It may "
        "cover several rows. It has NO interjection_after.\n\n"
        "Transcribe verbatim, reading the handwriting; a word the writer crossed out is "
        "~~word~~, an underlined word is ~word~. Never tidy the spelling, never drop words.\n\n"
        "The page may arrive as several images: bands of the same page, top to "
        "bottom, in order, and neighbouring bands share a little of the page. They "
        "are ONE page — read the rows of every band and answer once, covering "
        "every number from the first band to the last. A row visible in two bands "
        "is still ONE row: read it once, in the band that shows it whole.\n\n"
        "Reply with JSON only:\n"
        '{"segments": [\n'
        '  {"rows": [1], "type": "body", "transcript": "Mallowfield Opera Centre"},\n'
        '  {"rows": [2, 3], "type": "body", "transcript": "a sentence that runs on"},\n'
        '  {"rows": [4], "type": "interjection", "transcript": "my dear", '
        '"interjection_after": 1, "interjection_after_text": "Mallowfield Opera Centre"},\n'
        '  {"rows": [5], "type": "marginalia", "transcript": "Send this first"},\n'
        '  {"rows": [6, 7, 8], "type": "note", "transcript": "a quoted passage that runs over three rows"},\n'
        '  {"rows": [9], "type": "body", "transcript": ""}\n'
        "]}\n"
        "Every numbered row must appear exactly once. No prose before or after the JSON."
    )

    image_path: Path
    rows: list[Row]
    fixture: Path | None = None
    call: Callable[..., VlmAnswer] | None = None
    model: str | None = None
    # a prompt variant for the evals and one-off measurements; None is the
    # pipeline's own system prompt
    system: str | None = None
    # let the model think before it answers (the trace lands in the usage record)
    reasoning: bool = False
    out_dir: Path = OUT_DIR

    def transcribe(self) -> TranscriptionReport:
        """One page, one model call, and every checkable condition measured."""
        image = Image.open(self.image_path)
        # the rows THIS pass transcribes are the caller's: the draft rows over a
        # live parse, or the reviewer's corrected rows on a re-read — the reading
        # happens against the CORRECT rows, never the draft the geometry proposed
        rows = self.rows
        if not rows:
            # a page the reader found no writing on: no strips to cut, no call to
            # pay for, and nothing to record — the stage leaves its marker unwritten
            return TranscriptionReport(
                page=self.image_path.name,
                rows=0,
                transcripts={},
                band_notes=["no rows on the page"],
            )
        # the strips are cut from the REVIEW SURFACE'S OWN rendering — the rows
        # tinted in their per-row hues by `render_rows` (the same function the
        # review surface and the reading sheet use), then numbered with the same
        # `.rv-rownum` pill. The model sees what the reviewer sees.
        self.out_dir.mkdir(parents=True, exist_ok=True)
        bands = _cut_and_save_strips(image, rows, self.out_dir, self.image_path.stem)

        # the universe is the rows NUMBERED, each once: neighbouring bands overlap,
        # so a row can appear in two of them with its own single number
        drawn = len({number for strip in bands.numbered for number in strip.numbers.values()})

        # ONE BAND PER CALL, each told exactly which rows it carries, and each
        # given what the earlier bands read — the same continuity the pipeline's
        # transcription prompt uses. A call per band also keeps every image at full
        # resolution (one band, not three) and asks for a smaller answer, so no
        # completion is cut off mid-JSON.
        started = time.monotonic()
        band_transcripts = _Bands(
            bands=bands,
            stem=self.image_path.stem,
            out_dir=self.out_dir,
            model=self.model,
            system=self.system,
            reasoning=self.reasoning,
            seam=VlmSeam(self.call),
        ).read()
        every = sorted({number for strip in bands.numbered for number in strip.numbers.values()})
        needing = _rows_needing_a_second_look(band_transcripts.transcripts, every)
        alone = self.unsettled(needing)
        answer = self.answer(band_transcripts.transcripts, alone)
        seconds = time.monotonic() - started
        refusals, usage = band_transcripts.refusals, band_transcripts.usage

        # the per-row text, whether or not the WHOLE page passes the contract: the
        # reviewer sees the machine's attempt (stage raw) and corrects it, and a
        # refusal is the eval's verdict on the page — not a reason to serve no
        # transcript at all. The pipeline's read stage reads this; the eval reports the
        # refusal beside it.
        report = TranscriptionReport(
            page=self.image_path.name,
            # the endpoint and the model the transcript ACTUALLY used, and how long it
            # took: a run that answers in under a second is not reading a page
            endpoint=_endpoint(),
            model=self.model or ModelConfig.CHAT_MODEL,
            seconds=round(seconds, 1),
            rows=len(rows),
            words=sum(len(row.word_boxes) for row in rows),
            strips=len(bands.numbered),
            usage=usage,
            renders=[str(path) for path in bands.paths],
            # the per-row map the layout consumes: a grouped segment's text
            # belongs to its span, recorded on its FIRST row — the rows it
            # covers are joined into one line by the reading, never given the
            # same text twice
            transcripts={
                str(segment["rows"][0]): str(segment.get("transcript", ""))
                for segment in json.loads(answer).get("segments", [])
                if segment.get("rows")
            },
            # a band's refusal is a working note — those rows were shown alone and
            # may well have been read there; the verdict below is the COMBINED
            # transcript's
            band_notes=refusals,
        )
        # the transcript is written where the page's other artifacts live. It was
        # computed and dropped before this (the reviewer's copy came from a step
        # run by hand), and an assembled transcript nobody can read back is not a
        # transcript the pipeline can serve.
        (self.out_dir / f"{self.image_path.stem}.answer.json").write_text(
            json.dumps(VlmAnswer(answer, usage).to_dict(), indent=1)
        )
        try:
            transcript = Transcript.from_answer(answer, rows=drawn)
        except TranscriptError as exc:
            return replace(report, refused=str(exc))
        return report.measured(transcript)

    def unsettled(self, needing: list[int]) -> dict[int, str]:
        """The rows the bands could not settle, read one at a time from masked
        crops — each crop keeps ONLY the row's own words, everything else painted
        over in the paper's colour, so no neighbour's ink can be read as this row's
        (a crop rectangle was not enough: rows 36/37 interleave vertically and no
        rectangle holds one without the other)."""
        if not needing:
            return {}
        print(f"  {len(needing)} row(s) the bands could not settle: {needing} — reading them alone")
        return {
            read.number: read.text
            for read in transcribe_rows_alone(
                self.image_path,
                numbers=needing,
                rows=self.rows,
                fixture=self.fixture,
                call=self.call,
                out_dir=self.out_dir,
            )
        }

    def answer(self, band_transcripts: list[RowTranscript], alone: dict[int, str]) -> str:
        """The page's transcript: every row, the bands' text where it settled a row
        and the row-alone text where it did not."""
        # the bands' segments ARE the page's segments: a piece of writing that
        # spans rows stays one segment (its rows in order), which is what makes
        # a multi-line note, quotation or marginal block a single item instead
        # of a row-per-row split
        transcripts: list[RowTranscript] = [
            RowTranscript(
                rows=tuple(one.rows),
                text=one.text,
                kind=one.kind,
                interjection_after=one.interjection_after,
                interjection_after_text=one.interjection_after_text,
            )
            for one in band_transcripts
        ]
        # A segment that names the SAME rows as one already read is the bands
        # overlapping, and keeping both duplicates the page's lines (the same
        # sentence twice, in the text and in the layout). A segment that adds a
        # row is kept whole — its text belongs to all of its rows.
        seen_rows: set[tuple[int, ...]] = set()
        read_once: list[RowTranscript] = []
        for one in transcripts:
            if one.rows in seen_rows:
                continue
            seen_rows.add(one.rows)
            read_once.append(one)
        transcripts = read_once
        # A row the second look read alone REPLACES the band's reading of it: the
        # band carried its neighbours' ink and came back blank or doubled, the
        # masked crop carried only that row's ink. Dropping every single-row
        # segment that names it is what makes the read-again worth doing.
        # A row read alone from a masked crop keeps the band's kind and its
        # point: the crop says what the writing says, never what it is (VR24 —
        # the kind is the page's, and a crop cannot see the page).
        settled = {number for number, text in alone.items() if text}
        replaced: dict[int, tuple[str, int | None, str | None]] = {}
        kept: list[RowTranscript] = []
        for one in transcripts:
            if len(one.rows) == 1 and one.rows[0] in settled:
                replaced.setdefault(
                    one.rows[0],
                    (one.kind, one.interjection_after, one.interjection_after_text),
                )
                continue
            kept.append(one)
        transcripts = kept
        covered = {number for one in transcripts for number in one.rows}
        for row in sorted(self.rows, key=attrgetter("number")):
            if row.number in covered:
                continue
            kind, interjection_after, interjection_after_text = replaced.get(row.number, ("body", None, None))
            transcripts.append(
                RowTranscript(
                    rows=(row.number,),
                    text=alone.get(row.number) or "",
                    kind=kind,
                    interjection_after=interjection_after,
                    interjection_after_text=interjection_after_text,
                )
            )
        transcripts.sort(key=attrgetter("rows"))
        return json.dumps({"segments": [one.to_dict() for one in transcripts]})


def transcribe(
    image_path: Path,
    *,
    fixture: Path | None = None,
    call: Callable[..., VlmAnswer] | None = None,
    model: str | None = None,
    out_dir: Path | None = None,
) -> TranscriptionReport:
    """One page transcribed: its rows, its bands, its transcript, its verdict.

    The rows are the reviewer's drawn lines when a fixture carries them, the
    detector's own otherwise — the pass itself is `Transcriber.transcribe`.
    """
    image = Image.open(image_path)
    words = words_from(fixture / Words.FILE) if fixture else words_for(image_path, image)
    builder = Rows.from_words(words, PageSize(image.width, image.height))
    rows = builder.adjust(drawn_lines(fixture / RowAdjustments.FIXTURE)) if fixture else builder.rows()
    return Transcriber(
        image_path=image_path,
        rows=rows,
        fixture=fixture,
        call=call,
        model=model,
        out_dir=out_dir or Transcriber.OUT_DIR,
    ).transcribe()


def _cut_and_save_strips(image: Image.Image, rows: list[Row], out_dir: Path, stem: str) -> PageBands:
    """The page's bands, numbered, written beside the run — and their paths, for
    the answer beside them."""
    # the band count comes from the writing's height and the measured
    # readable band height — not from a fixed number of strips
    numbered = NumberedRows.render_strips(render_rows(image, rows), rows)
    paths = []
    for index, strip in enumerate(numbered):
        path = out_dir / f"{stem}.strip-{index + 1}.jpg"
        strip.image.save(path, quality=88)
        paths.append(path)
    return PageBands(numbered=numbered, paths=paths)


def row_transcripts(
    image_path: Path,
    out_dir: Path,
    *,
    model: str | None = None,
    call: Callable[..., VlmAnswer] | None = None,
) -> RowTexts:
    """The page's rows read: each row's writing, its kind, and — for an
    interjection — the point it goes into.

    This is what the pipeline's read stage consumes. A page whose transcript
    returns nothing answers with no rows — the caller must leave its marker
    unwritten, not record an empty transcript as done.
    """
    report = transcribe(image_path, model=model, call=call, out_dir=out_dir or Transcriber.OUT_DIR)
    return RowTexts.from_report(report)


# one helper for the masked crops: which rows, over which row set, what reads
# them, where the crops and answers go — the seams are the tests' and the eval's
# lucidlint: ignore long-param-list a parameter object would be ceremony for one helper's DI seams
def transcribe_rows_alone(
    image_path: Path,
    *,
    numbers: list[int],
    rows: list[Row] | None = None,
    fixture: Path | None = None,
    call: Callable[..., VlmAnswer] | None = None,
    out_dir: Path | None = None,
) -> list[RowReading]:
    """Read named rows ONE AT A TIME, each from a MASKED crop of its own words
    only.

    A row is a piece of writing that the reviewer's lines separated, and in the
    tight stacks its band overlaps its neighbours' — a crop of the band shows
    three rows' ink, so the reader sees the same writing three times. Each crop
    keeps only the row's own words, everything else painted over in the paper's
    colour, and the piece is alone; the running transcript gives it the thread
    of the letter.

    ``rows`` is the pass's own row set (the corrected rows on a re-read); the
    fixture's words + drawn lines are the eval's way of stating the same set.
    """
    image = Image.open(image_path)
    if rows is None:
        words = words_from(fixture / Words.FILE) if fixture else words_for(image_path, image)
        builder = Rows.from_words(words, PageSize(image.width, image.height))
        rows = builder.adjust(drawn_lines(fixture / RowAdjustments.FIXTURE)) if fixture else builder.rows()
    ordered = sorted(rows, key=lambda row: row.number)
    out_dir = out_dir or Transcriber.OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = image_path.stem
    alone = _AlonePage(image=image, out_dir=out_dir, stem=stem, seam=VlmSeam(call), ordered=ordered)
    read: list[RowReading] = []
    for row in ordered:
        if row.number in numbers and row.word_boxes:
            _record_read(alone, row, read)
    # persisted like every other transcript: a row read once is never paid for
    # twice, and the assembly below reads the file rather than re-asking
    (out_dir / f"{stem}.alone.json").write_text(
        json.dumps({"rows": {str(one.number): one.text for one in read}}, indent=1)
    )
    return read


def _record_read(alone: _AlonePage, row: Row, read: list[RowReading]) -> None:
    """One row's read alone — the running transcript threads it with the
    rows read so far — recorded in the read list."""
    read.append(RowReading(number=row.number, text=alone.text_of(row, read)))


@dataclass(frozen=True)
class VlmSeam:
    """The vision call seam: the injected call, or the default model call."""

    call: Callable[..., VlmAnswer] | None = None

    def read_image(self, path: Path, options: VlmOptions) -> VlmAnswer:
        """One image's VLM read — the injected seam when there is one."""
        if self.call is not None:
            return self.call([path], options=options)
        return transcribe_images_vlm([path], options=options)


@dataclass(frozen=True)
class _AlonePage:
    """The page whose rows are read one at a time: its image, where the crops
    and transcripts are kept, and what writes the transcripts."""

    ALONE_MARGIN = 24  # px: air around a row read on its own

    @staticmethod
    def masked_row(row: Row, page: Image.Image, ordered: list[Row]) -> Image.Image:
        """The page's region for this row with EVERYTHING but the row's own words
        painted over in the paper's colour.

        The crop rectangle holds the row's words plus a little air; the mask then
        erases whatever else that rectangle contains. A rectangle alone cannot
        isolate a row whose region interleaves a neighbour's (page-01's 36/37, 76px
        of vertical overlap): there is no rectangle holding one without the other.
        Painting the neighbour over leaves only this row's writing to be read, and
        it is exactly what "read this row alone" means."""
        rect = _AlonePage.row_crop(row, PageSize(page.width, page.height))
        # PIL's crop wants its own 4-tuple; the record is the Rectangle above it
        region = np.asarray(page.convert("RGB").crop((int(rect.x0), int(rect.y0), int(rect.x1), int(rect.y1)))).copy()
        paper = np.array(NumberedRows.background_of(page, ordered))
        mask = np.zeros((region.shape[0], region.shape[1]), dtype=bool)
        pad = 2  # word boxes hug the ink; a couple of px so the strokes are never shaved
        for word in row.word_boxes:
            x0 = max(0, int(word.x0) - rect.x0 - pad)
            y0 = max(0, int(word.y0) - rect.y0 - pad)
            x1 = min(region.shape[1], int(word.x1) - rect.x0 + pad)
            y1 = min(region.shape[0], int(word.y1) - rect.y0 + pad)
            mask[y0:y1, x0:x1] = True
        region[~mask] = paper[:3]
        return Image.fromarray(region.astype("uint8"), "RGB")

    @staticmethod
    def row_crop(row: Row, size: PageSize) -> Rectangle:
        """The rectangle holding one row's words plus a little air — neighbours may
        be inside it, which the mask removes."""
        width, height = size.width, size.height
        left = max(0, int(min(word.x0 for word in row.word_boxes)) - _AlonePage.ALONE_MARGIN)
        right = min(width, int(max(word.x1 for word in row.word_boxes)) + _AlonePage.ALONE_MARGIN)
        top = max(0, int(min(word.y0 for word in row.word_boxes)) - _AlonePage.ALONE_MARGIN)
        bottom = min(height, int(max(word.y1 for word in row.word_boxes)) + _AlonePage.ALONE_MARGIN)
        return Rectangle(left, top, right, bottom)

    image: Image.Image
    out_dir: Path
    stem: str
    seam: VlmSeam
    ordered: list[Row]

    def text_of(self, row: Row, above: list[RowReading]) -> str:
        """One row transcribed from a masked crop of its own words only — no
        neighbour's ink, nothing else in the image to confuse it with."""
        path = self.out_dir / f"{self.stem}.row-{row.number}.jpg"
        self.masked_row(row, self.image, self.ordered).save(path, quality=90)
        read_above = "\n".join(f"row {one.number}: {one.text}" for one in above[-6:])
        prompt = (
            f"This is ONE row of a handwritten letter: row {row.number}, alone. Transcribe exactly what it says, "
            "word for word, keeping any crossing-out as ~~word~~ and any underline as ~word~. If the piece begins or "
            "ends mid-sentence, transcribe just what is here"
            + (f". The rows immediately above it read:\n{read_above}" if read_above else ".")
        )
        options = VlmOptions(system=Transcriber.SYSTEM, user_text=prompt)
        answer = self.seam.read_image(path, options)
        row_transcripts = Transcript.from_answer(answer.answer, rows=[row.number]).row_transcripts
        text = row_transcripts[0].text if row_transcripts else ""
        print(f"  row {row.number}: {text!r}")
        return text


def _rows_needing_a_second_look(transcripts: list[RowTranscript], numbers: list[int]) -> list[int]:
    """The rows a band reading left blank or doubled.

    A band's image carries its rows' ink plus their neighbours', so a row in a
    tight stack comes back empty (the model read the line once) or doubled (it
    read the same line twice). Those are exactly the rows to show alone."""
    # a row no segment names was not read at all; a row named by a segment that
    # SPANS rows is covered — the sentence is one reading of the whole span
    unread = [number for number in numbers if not _covered(transcripts, number)]
    # doubling is the model reading ONE line twice: two single-row segments with
    # the same words. A multi-row segment is a sentence across rows, by design
    seen: dict[str, int] = {}
    doubled: list[int] = []
    for one in transcripts:
        if len(one.rows) != 1:
            continue
        text = " ".join(one.text.lower().split())
        if len(text.split()) < 4:
            continue
        number = one.rows[0]
        if text in seen:
            doubled.append(number)
        seen[text] = number
    return sorted(set(unread) | set(doubled))


def _covered(transcripts: list[RowTranscript], number: int) -> bool:
    """Does any segment name this row — alone or as part of a span?"""
    return any(number in one.rows for one in transcripts)


def _endpoint() -> str:
    """The endpoint the calls go to — as the client resolves it, so the report
    cannot describe a different one than was used."""
    return VlmOptions().endpoint


@dataclass(frozen=True)
class _Bands:
    """The bands of one page, ready to read: their renders on disk and what
    reads them."""

    bands: PageBands
    stem: str
    out_dir: Path
    model: str | None
    system: str | None
    reasoning: bool
    seam: VlmSeam

    def read(self) -> _BandTranscripts:
        """Every band read in its own call, with the running transcript as
        context."""
        transcripts: list[str] = []
        usage = TokenUsage()
        one: list[RowTranscript] = []
        refusals: list[str] = []
        for index in range(len(self.bands.numbered)):
            read = self._one(index, transcripts)
            usage = usage.plus(read.usage)
            if read.refusal:
                refusals.append(read.refusal)
                continue
            one.extend(read.transcripts)
            transcripts.extend(read.context)
        combined = json.dumps({"segments": [one.to_dict() for one in one]})
        return _BandTranscripts(transcripts=one, refusals=refusals, usage=usage, answer=combined)

    def _one(self, index: int, so_far: list[str]) -> _BandTranscript:
        """One band read, parsed, and turned into the context it contributes."""
        strip = self.bands.numbered[index]
        numbers = sorted(strip.numbers.values())
        band_text = band_prompt(index, len(self.bands.numbered), numbers, so_far)
        system = self.system or Transcriber.SYSTEM
        options = (
            VlmOptions(system=system, user_text=band_text, model=self.model, reasoning=self.reasoning)
            if self.model
            else VlmOptions(system=system, user_text=band_text, reasoning=self.reasoning)
        )
        answer = self._call(index, options)
        try:
            band = Transcript.from_answer(answer.answer, rows=numbers)
        except TranscriptError as exc:
            return _BandTranscript(transcripts=[], usage=answer.usage, context=[], refusal=f"band {index + 1}: {exc}")
        return _BandTranscript(
            transcripts=list(band.row_transcripts),
            usage=answer.usage,
            context=[f"row {number}: {band.text_of(number)}" for number in numbers],
            refusal="",
        )

    def _call(self, index: int, options: VlmOptions) -> VlmAnswer:
        """One band's call, and its answer written beside the run."""
        path = self.bands.paths[index]
        answer = self.seam.read_image(path, options)
        (self.out_dir / f"{self.stem}.band-{index + 1}.answer.json").write_text(json.dumps(answer.to_dict(), indent=1))
        return answer


@dataclass(frozen=True)
class _BandTranscripts:
    """What the bands produced: the row transcripts, the refusals that happened,
    the total usage, and the combined answer."""

    transcripts: list[RowTranscript]
    refusals: list[str]
    usage: TokenUsage
    answer: str


@dataclass(frozen=True)
class _BandTranscript:
    """What one band's call produced: its row transcripts, the usage it cost, the
    line of context it adds for the bands below, or the refusal that stopped it."""

    transcripts: list[RowTranscript]
    usage: TokenUsage
    context: list[str]
    refusal: str


def band_prompt(index: int, of: int, numbers: list[int], so_far: list[str]) -> str:
    """What each band is told: exactly which rows it carries, and the reading of
    the bands above it for the thread of the letter."""
    carried = ", ".join(f"row {number}" for number in numbers)
    above = "\n".join(so_far)
    prompt = (
        f"This image is band {index + 1} of {of} of one page, and it carries exactly {carried} — no others. "
        "Return the writing on those rows, as ONE segment per piece of writing: rows that are one "
        "quotation, address, date block, marginal note or sentence broken across rows are ONE segment, "
        "its rows listed in order. Never split one piece of writing into a segment per row"
    )
    return prompt + (f". The writing above it, already read, is:\n{above}" if above else ".")


def main(argv: list[str] | None = None) -> int:
    args = list(argv or sys.argv[1:])
    alone: list[int] = []
    if "--alone" in args:
        index = args.index("--alone")
        alone = [int(n) for n in args[index + 1].split(",")]
        del args[index : index + 2]
    fixture = None
    if "--fixture" in args:
        index = args.index("--fixture")
        fixture = Path(args[index + 1])
        del args[index : index + 2]
    pages = [Path(arg) for arg in args]
    if not pages:
        print("usage: python -m pipeline.transcribe.transcripts [--alone N,N] [--fixture DIR] <page> [page ...]")
        return 2
    code = 0
    for page in pages:
        if not page.is_file():
            print(f"SKIP {page}: not on this box")
            continue
        if alone:
            print(f"reading rows {alone} one at a time, each from its own crop")
            transcribe_rows_alone(page, numbers=alone, fixture=fixture)
            continue
        report = transcribe(page, fixture=fixture)
        print(json.dumps(report.to_dict(), indent=1))
        if report.refused is not None:
            print(f"REFUSED: {report.refused}")
            code = 1
    return code


if __name__ == "__main__":
    raise SystemExit(main())
