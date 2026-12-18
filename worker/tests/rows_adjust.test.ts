// @vitest-environment node
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import { PageSize, Rectangle, Row, RowAdjustments, Rows, Traces, Word } from "../src/rows";

const FIXTURE = new URL("../../tests/fixtures/page01-rows-gold/", import.meta.url);
const BOXES = new URL("../../tests/fixtures/page01-wordseg/boxes.json", import.meta.url);
const PARITY = new URL("../../tests/fixtures/row-adjust-parity.json", import.meta.url);
const PAGE_SIZE = new PageSize(1000, 1000);

function readJson(url: URL): Record<string, unknown> {
  return JSON.parse(readFileSync(url, "utf8")) as Record<string, unknown>;
}

function makeWords(boxes: Array<[number, number, number, number]>, line: number | null = null): Word[] {
  return boxes.map(([x0, y0, x1, y1]) => new Word(x0, y0, x1, y1, { line }));
}

function line(x0: number, x1: number, y: number): Array<[number, number]> {
  return [
    [x0 / 1000, y / 1000],
    [x1 / 1000, y / 1000],
  ];
}

function drawn(...lines: Array<Array<[number, number]>>): RowAdjustments {
  return new RowAdjustments(lines);
}

function wordsFromFixture(): Word[] {
  const raw = readJson(new URL("words.json", FIXTURE)) as { words: Array<Record<string, unknown>> };
  return raw.words.map((record) => {
    for (const key of ["x0", "y0", "x1", "y1", "line", "baseline", "waistline"]) {
      if (!(key in record)) throw new Error(`fixture word missing ${key}`);
    }
    return Word.fromDict(record);
  });
}

describe("Rows.adjust", () => {
  it("keeps a double pass as one row", () => {
    const words = makeWords([
      [100, 100, 200, 130],
      [300, 100, 400, 130],
    ]);
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 400, 115), line(100, 400, 120)));
    expect(rows).toHaveLength(1);
    expect(rows[0].wordBoxes).toHaveLength(2);
  });

  it("puts each word in exactly one row", () => {
    const words = makeWords([
      [100, 100, 200, 130],
      [100, 300, 200, 330],
    ]);
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 200, 115), line(100, 200, 315)));
    const seen = new Set<Word>();
    for (const row of rows) {
      for (const box of row.wordBoxes) {
        expect(seen.has(box)).toBe(false);
        seen.add(box);
      }
    }
    expect(seen.size).toBe(2);
  });

  it("makes the band the exact union of the words' boxes", () => {
    const words = makeWords([
      [100, 100, 200, 130],
      [300, 105, 500, 140],
    ]);
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 500, 118)));
    const band = rows[0].band;
    expect([band.x0, band.y0, band.x1, band.y1]).toEqual([100, 100, 500, 140]);
  });

  it("does not claim rules", () => {
    const words = makeWords([
      [100, 100, 200, 125],
      [100, 300, 600, 312],
    ]);
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 600, 306)));
    expect(rows.every((row) => row.wordBoxes.every((box) => box.height < 20))).toBe(true);
  });

  it("is deterministic", () => {
    const words = makeWords([
      [100, 100, 200, 130],
      [300, 100, 400, 130],
      [100, 300, 200, 330],
    ]);
    const d = drawn(line(100, 400, 115), line(100, 200, 315));
    const first = Rows.fromWords(words, PAGE_SIZE).adjust(d);
    const second = Rows.fromWords(words, PAGE_SIZE).adjust(d);
    const shape = (rows: Row[]) => rows.map((row) => [row.number, row.wordBoxes.map((b) => [b.x0, b.y0, b.x1, b.y1])]);
    expect(shape(first)).toEqual(shape(second));
  });

  it("numbers rows in reading order", () => {
    const words = makeWords([
      [100, 300, 200, 330],
      [100, 100, 200, 130],
    ]);
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 200, 315), line(100, 200, 115)));
    expect(rows.map((row) => row.number)).toEqual([1, 2]);
    expect(rows[0].wordBoxes[0].y0).toBe(100);
  });

  it("gives a word under two lines to the nearer one", () => {
    const words = makeWords([
      [100, 195, 250, 215],
      [300, 205, 450, 225],
    ]);
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 400, 200), line(100, 400, 220)));
    expect(rows).toHaveLength(2);
  });

  it("matches the shared Python/Worker parity fixture exactly", () => {
    const raw = readJson(PARITY) as {
      page_size: Record<string, unknown>;
      words: Array<Record<string, unknown>>;
      lines: Array<Array<[number, number]>>;
      rows: { rows: Array<Record<string, unknown>> };
    };
    const page = PageSize.fromDict(raw.page_size);
    const words = raw.words.map((record) => Word.fromDict(record));
    const adjustments = RowAdjustments.fromDict({ lines: raw.lines });
    const built = Rows.fromWords(words, page).adjust(adjustments);
    expect(Rows.toDict(built)).toEqual(raw.rows);
  });

  it("reproduces the adjudicated fixture rows", () => {
    const words = wordsFromFixture();
    const adjustments = RowAdjustments.fromDict(readJson(new URL("user-row-adjustments.json", FIXTURE)));
    const boxes = readJson(BOXES) as { page: Record<string, unknown> };
    const page = PageSize.fromDict(boxes.page);
    const adjudicated = Rows.fromDict(readJson(new URL("rows.json", FIXTURE)));
    const built = Rows.fromWords(words, page).adjust(adjustments);
    const key = (box: { x0: number; y0: number; x1: number; y1: number }) =>
      `${Math.round(box.x0)},${Math.round(box.y0)},${Math.round(box.x1)},${Math.round(box.y1)}`;
    const centre = (box: Rectangle) => (box.y0 + box.y1) / 2;

    expect(adjudicated.length - built.length).toBeLessThanOrEqual(1);
    for (const row of built) {
      const nearest = Math.min(...adjudicated.map((a) => Math.abs(centre(row.band) - centre(a.band))));
      expect(nearest).toBeLessThanOrEqual(75);
    }
    const placed = new Set(built.flatMap((row) => row.wordBoxes.map((box) => key(box))));
    const leftovers = words
      .map((word) => key(word))
      .filter((box) => !placed.has(box))
      .sort();
    expect(leftovers).toEqual(["1902,2668,1932,2702"]);
  });

  it("discounts an annotation poking above the line", () => {
    const words = makeWords([
      [100, 100, 500, 130],
      [200, 60, 230, 90],
    ]);
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 500, 115)));
    expect(rows).toHaveLength(1);
    expect(rows[0].wordBoxes).toHaveLength(1);
  });

  it("round-trips rows through their wire format", () => {
    const words = wordsFromFixture();
    const adjustments = RowAdjustments.fromDict(readJson(new URL("user-row-adjustments.json", FIXTURE)));
    const boxes = readJson(BOXES) as { page: Record<string, unknown> };
    const page = PageSize.fromDict(boxes.page);
    const built = Rows.fromWords(words, page).adjust(adjustments);
    const wire = JSON.parse(JSON.stringify(Rows.toDict(built))) as { rows: Array<Record<string, unknown>> };
    const readBack = Rows.fromDict(wire);
    expect(Rows.toDict(readBack)).toEqual(wire);
    expect(readBack.map((row) => row.number)).toEqual(built.map((row) => row.number));
    expect(readBack.map((row) => row.band.toDict())).toEqual(built.map((row) => row.band.toDict()));
    expect(wire.rows[0].id).toBe(built[0].id);
    expect(wire.rows[0].number).toBe(1);
    expect(Object.keys(wire.rows[0].band as Record<string, unknown>).sort()).toEqual(["x0", "x1", "y0", "y1"]);
  });

  it("uses the words' own lines as draft rows when no lines are drawn", () => {
    const words = makeWords(
      [
        [100, 300, 200, 330],
        [300, 300, 400, 330],
        [100, 100, 200, 130],
      ],
      2,
    );
    words[2].line = 1;
    const rows = Rows.fromWords(words, PAGE_SIZE).rows();
    expect(rows.map((row) => row.number)).toEqual([1, 2]);
    expect(rows.map((row) => row.wordBoxes.map((b) => b.x0))).toEqual([[100], [100, 300]]);
  });

  it("merges an incomplete set of lines with the draft rows", () => {
    const words = makeWords(
      [
        [100, 100, 200, 130],
        [300, 100, 400, 130],
        [100, 300, 200, 330],
      ],
      1,
    );
    words[2].line = 2;
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 400, 120)));
    expect(rows).toHaveLength(2);
    expect(rows[0].wordBoxes.map((b) => b.x0)).toEqual([100, 300]);
    expect(rows[1].wordBoxes.map((b) => b.x0)).toEqual([100]);
    expect(rows[1].band.toDict()).toEqual({ x0: 100, y0: 300, x1: 200, y1: 330 });
  });

  it("replaces the draft row a drawn line covers", () => {
    const words = makeWords(
      [
        [100, 100, 200, 130],
        [250, 100, 350, 130],
      ],
      1,
    );
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 350, 120)));
    expect(rows).toHaveLength(1);
    expect(rows[0].wordBoxes.map((b) => b.x0)).toEqual([100, 250]);
    expect(rows[0].id).toBe("seg-1");
    expect(rows[0].kind).toBe("body");
  });

  it("leaves the rest of a partially covered row", () => {
    const words = makeWords(
      [
        [100, 100, 200, 130],
        [300, 100, 400, 130],
        [500, 100, 600, 130],
        [700, 100, 800, 130],
      ],
      1,
    );
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 400, 115)));
    expect(rows).toHaveLength(2);
    expect(rows[0].wordBoxes.map((b) => b.x0)).toEqual([100, 300]);
    expect(rows[1].wordBoxes.map((b) => b.x0)).toEqual([500, 700]);
  });

  it("does not claim the row below", () => {
    const words = makeWords(
      [
        [100, 100, 200, 130],
        [300, 100, 400, 130],
        [100, 145, 200, 175],
        [300, 145, 400, 175],
      ],
      1,
    );
    words[2].line = 2;
    words[3].line = 2;
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 400, 115)));
    expect(rows[0].wordBoxes.map((b) => b.x0)).toEqual([100, 300]);
    expect(rows[1].wordBoxes.map((b) => b.x0)).toEqual([100, 300]);
    expect(rows).toHaveLength(2);
  });

  it("leaves the row above alone when a second line is drawn", () => {
    const words = makeWords(
      [
        [100, 100, 200, 130],
        [300, 100, 400, 130],
        [100, 300, 200, 330],
        [300, 300, 400, 330],
      ],
      1,
    );
    words[2].line = 2;
    words[3].line = 2;
    const builder = Rows.fromWords(words, PAGE_SIZE);
    const first = builder.adjust(drawn(line(100, 400, 315)));
    const second = builder.adjust(drawn(line(100, 400, 315), line(100, 400, 115)));
    expect(first.map((row) => row.wordBoxes.length)).toEqual([2, 2]);
    expect(second.map((row) => row.wordBoxes.length)).toEqual([2, 2]);
    expect(second.map((row) => row.wordBoxes.map((b) => b.x0))).toEqual([
      [100, 300],
      [100, 300],
    ]);
  });

  it("claims nothing for a line drawn in the gutter", () => {
    const words = makeWords(
      [
        [100, 100, 200, 130],
        [300, 100, 400, 130],
        [100, 160, 200, 190],
        [300, 160, 400, 190],
      ],
      1,
    );
    words[2].line = 2;
    words[3].line = 2;
    const d = drawn(line(100, 400, 145));
    const traces = new Traces(words, d, PAGE_SIZE);
    const rows = Rows.fromTraces(traces).adjust(d);
    expect(rows[0].wordBoxes.map((b) => b.x0)).toEqual([100, 300]);
    expect(rows[1].wordBoxes.map((b) => b.x0)).toEqual([100, 300]);
    expect(Rows.fromTraces(traces).validate(traces)).toEqual(["line 1 claims no word"]);
  });

  it("carries per-row text and trust stage on the wire", () => {
    const built = Rows.fromWords(
      makeWords(
        [
          [100, 100, 200, 130],
          [300, 100, 400, 130],
        ],
        1,
      ),
      PAGE_SIZE,
    ).rows();
    const read = built.map(
      (row) =>
        new Row({
          id: row.id,
          kind: row.kind,
          number: row.number,
          wordBoxes: row.wordBoxes,
          band: row.band,
          text: "the machine's try",
          stage: "guess",
        }),
    );
    const wire = Rows.toDict(read);
    expect((wire.rows[0] as Record<string, unknown>).text).toBe("the machine's try");
    expect((wire.rows[0] as Record<string, unknown>).stage).toBe("guess");
    expect(Rows.fromDict(wire)[0].stage).toBe("guess");
    expect(Row.STAGES).toEqual(["", "raw", "guess", "confirmed"]);
  });

  it("validates a clean page silently", () => {
    const words = makeWords([
      [100, 100, 200, 130],
      [300, 100, 400, 130],
    ]);
    const traces = new Traces(words, drawn(line(100, 400, 115)), PAGE_SIZE);
    expect(Rows.fromTraces(traces).validate(traces)).toEqual([]);
  });

  it("names a line over blank paper", () => {
    const words = makeWords([
      [100, 100, 200, 130],
      [300, 100, 400, 130],
    ]);
    const traces = new Traces(words, drawn(line(100, 400, 115), line(100, 400, 700)), PAGE_SIZE);
    expect(Rows.fromTraces(traces).validate(traces)).toEqual(["line 2 claims no word"]);
  });

  it("names a line merging two reading lines", () => {
    const words = [new Word(100, 100, 200, 130, { line: 0 }), new Word(300, 140, 400, 170, { line: 1 })];
    const traces = new Traces(
      words,
      new RowAdjustments([
        [
          [0.1, 0.135],
          [0.4, 0.135],
        ],
      ]),
      PAGE_SIZE,
    );
    const violations = Rows.fromTraces(traces).validate(traces);
    expect(violations.some((v) => v.includes("merges reading lines"))).toBe(true);
  });

  it("names a line off the writing slope", () => {
    const words = makeWords([[100, 100, 200, 130]]);
    const steep: Array<[number, number]> = [
      [0.05, 0.015],
      [0.25, 0.215],
    ];
    const traces = new Traces(words, new RowAdjustments([steep]), PAGE_SIZE);
    const violations = Rows.fromTraces(traces).validate(traces);
    expect(violations.some((v) => v.startsWith("line 1 runs at"))).toBe(true);
  });

  it("names a row off the page", () => {
    const words = makeWords([
      [100, 100, 200, 130],
      [900, 100, 1200, 130],
    ]);
    const traces = new Traces(words, drawn(line(100, 1200, 115)), PAGE_SIZE);
    const violations = Rows.fromTraces(traces).validate(traces);
    expect(violations.some((v) => v.startsWith("row 1 leaves the page"))).toBe(true);
  });

  it("does not report a discounted annotation as a violation", () => {
    const words = makeWords([
      [100, 100, 500, 130],
      [200, 60, 230, 90],
    ]);
    const traces = new Traces(words, drawn(line(100, 500, 115)), PAGE_SIZE);
    expect(Rows.fromTraces(traces).validate(traces)).toEqual([]);
  });

  it("treats a right-to-left stroke as the same row", () => {
    const words = makeWords(
      [
        [100, 100, 200, 130],
        [300, 100, 400, 130],
      ],
      1,
    );
    const traces = new Traces(words, drawn(line(400, 100, 115)), PAGE_SIZE);
    const builder = Rows.fromTraces(traces);
    builder.adjust(traces.adjustments);
    expect(builder.validate(traces).filter((v) => v.includes("runs at"))).toEqual([]);
  });

  it("does not crash when a line stops short of a wide word's centre", () => {
    const words = makeWords([[400, 100, 700, 160]], 1);
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(250, 500, 130)));
    expect(rows).toHaveLength(1);
    expect(rows[0].wordBoxes.map((b) => b.x0)).toEqual([400]);
  });

  it("does not give an annotation in the leading a reading-line row", () => {
    const asterisk = new Word(200, 60, 230, 90, { line: 1 });
    const words = [
      ...makeWords(
        [
          [100, 100, 220, 130],
          [300, 100, 420, 130],
        ],
        1,
      ),
      asterisk,
    ];
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 420, 115)));
    const placed = rows.flatMap((row) => row.wordBoxes).map((b) => [b.x0, b.y0, b.x1, b.y1]);
    expect(placed).not.toContainEqual([200, 60, 230, 90]);
  });

  it("claims a word with no reading line by its centre", () => {
    const words = makeWords([
      [100, 100, 200, 130],
      [300, 80, 340, 110],
    ]);
    const rows = Rows.fromWords(words, PAGE_SIZE).adjust(drawn(line(100, 400, 115)));
    expect(rows.flatMap((row) => row.wordBoxes).map((b) => b.x0)).toEqual([100]);
  });

  it("rejects non-finite wire numbers loudly", () => {
    expect(() => PageSize.fromDict({ width: Number.NaN, height: 100 })).toThrow(/width/);
    expect(() => PageSize.fromDict({ width: "100", height: 100 })).toThrow(/width/);
    expect(() => Rectangle.fromDict({ x0: 0, y0: 0, x1: Number.POSITIVE_INFINITY, y1: 10 })).toThrow(/x1/);
    expect(() => Rectangle.fromDict({ x0: "0", y0: 0, x1: 10, y1: 10 })).toThrow(/x0/);
    expect(() => Word.fromDict({ x0: 0, y0: Number.NaN, x1: 10, y1: 10 })).toThrow(/y0/);
    expect(() => Word.fromDict({ x0: 0, y0: 0, x1: 10, y1: 10, line: "1" })).toThrow(/line/);
    expect(() => Word.fromDict({ x0: 0, y0: 0, x1: 10, y1: 10, baseline: Number.NaN })).toThrow(/baseline/);
    expect(() =>
      Row.fromDict({
        id: "seg-1",
        kind: "body",
        number: Number.NaN,
        word_boxes: [],
        band: { x0: 0, y0: 0, x1: 10, y1: 10 },
      }),
    ).toThrow(/number/);
  });
});
