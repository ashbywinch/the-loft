import { afterEach, describe, expect, it, beforeEach, vi } from "vitest";
import {
  bandAnchor,
  bandMargin,
  boxToDisplay,
  cleanup,
  clearEdits,
  correctedDocumentText,
  correctedPageText,
  charOffsetAfter,
  gapAtOffset,
  insertTextAfterWord,
  readingRows,
  unplacedInterjections,
  displayFrame,
  displayToOriginal,
  fitRect,
  widthFitRect,
  wordEndAfter,
  formatParts,
  lineIndexForY,
  loadEdits,
  loadKinds,
  loadVerified,
  ReviewSurface,
  saveVerified,
  ticksRequest,
  ticksFromServer,
  linksRequest,
  pointsFromServer,
  outboxAdd,
  outboxDrop,
  outboxPending,
  panViewToBox,
  pageRegions,
  pieceOf,
  joinPieces,
  splitPiece,
  regionKey,
  reconcilePoints,
  rowAdjustmentBody,
  ROWS_ORIGIN_KEY,
  strokeAt,
  tintAt,
  rowAdjustmentLine,
  strokesFromAdjustments,
  pagesAwaitingReRead,
  render,
  saveEdits,
  STORAGE_FAILURE_EVENT,
  saveKinds,
  clearKinds,
  verifiedProgress,
  viewRotation,
  zoomView,
} from "../../views/review.js";

describe("pagesAwaitingReRead", () => {
  it("names the pages a backend re-read is still working on", () => {
    const doc = { pages: ["p1.jpg", "p2.jpg"] };
    expect(pagesAwaitingReRead(doc, { "p2.jpg": "transcribing" })).toEqual(["p2.jpg"]);
    expect(pagesAwaitingReRead(doc, { "p2.jpg": "failed" })).toEqual([]);
    expect(pagesAwaitingReRead(doc, {})).toEqual([]);
    expect(pagesAwaitingReRead(null, {})).toEqual([]);
  });
});

/** One reviewable document: two pages, page 1 with a layout (two lines),
 *  page 2 with a layout (one line). */
const DOC = {
  batch_id: "adopt-1",
  pages: ["p1.jpg", "p2.jpg"],
  texts: { "p1.jpg": "line one\nline two", "p2.jpg": "line three" },
  layouts: {
    "p1.jpg": {
      page: "p1.jpg",
      width: 100,
      height: 100,
      lines: [
        { index: 0, text: "line one", box: [0, 0, 10, 10] },
        { index: 1, text: "line two", box: null },
      ],
      unmatched: [],
    },
    "p2.jpg": {
      page: "p2.jpg",
      width: 100,
      height: 100,
      lines: [{ index: 0, text: "line three", box: [0, 0, 5, 5] }],
      unmatched: [],
    },
  },
  status: "review",
};

describe("corrected text — the confirmation payload", () => {
  it("applies the reviewer's edits to the layout's verbatim lines", () => {
    expect(correctedPageText(DOC, "p1.jpg", { "p1.jpg": { 0: "LINE ONE" } })).toBe("LINE ONE\nline two");
    expect(correctedPageText(DOC, "p1.jpg", {})).toBe("line one\nline two");
  });

  it("a page with no layout is its raw guess text", () => {
    const doc = { ...DOC, layouts: {} };
    expect(correctedPageText(doc, "p1.jpg", {})).toBe("line one\nline two");
  });

  it("a grouped page reads as pieces: its lines, then a blank line between pieces", () => {
    // one piece of two lines: the rows keep the page's line breaks
    expect(correctedPageText(DOC, "p1.jpg", {}, {}, {}, { "p1.jpg": { groups: [[0, 1]] } })).toBe("line one\nline two");
    // two pieces: the blank line is the piece boundary
    expect(correctedPageText(DOC, "p1.jpg", {}, {}, {}, { "p1.jpg": { groups: [[0], [1]] } })).toBe(
      "line one\n\nline two",
    );
    // no grouping is exactly the reading, unchanged
    expect(correctedPageText(DOC, "p1.jpg", {}, {}, {}, {})).toBe("line one\nline two");
  });

  it("the document text joins pages with newlines (the CLI gate's shape)", () => {
    expect(correctedDocumentText(DOC, {})).toBe("line one\nline two\nline three");
    expect(correctedDocumentText(DOC, { "p1.jpg": { 0: "LINE ONE" } })).toBe("LINE ONE\nline two\nline three");
  });
});

describe("the outbox — nothing confirmed is lost to a failed push", () => {
  beforeEach(() => localStorage.clear());

  it("adds, lists, and drops payloads", () => {
    const payload = { batch_id: "b", doc_index: 1, status: "confirmed" };
    expect(outboxPending()).toEqual([]);
    outboxAdd(payload);
    expect(outboxPending()).toEqual([payload]);
    outboxDrop(payload);
    expect(outboxPending()).toEqual([]);
  });

  it("survives a malformed store (returns empty, never throws)", () => {
    localStorage.setItem("loft-review-outbox", "{not json");
    expect(outboxPending()).toEqual([]);
  });
});

describe("the reviewer's edits persist — resumable, VR9", () => {
  beforeEach(() => localStorage.clear());

  it("saves, restores, and clears per (batch, document)", () => {
    expect(loadEdits("b1", 2)).toEqual({});
    saveEdits("b1", 2, { "p1.jpg": { 0: "fixed line" } });
    expect(loadEdits("b1", 2)).toEqual({ "p1.jpg": { 0: "fixed line" } });
    // other documents and batches are untouched
    expect(loadEdits("b1", 3)).toEqual({});
    expect(loadEdits("b2", 2)).toEqual({});
    clearEdits("b1", 2);
    expect(loadEdits("b1", 2)).toEqual({});
  });

  it("survives a malformed store", () => {
    localStorage.setItem("loft-review-edits", "{nope");
    expect(loadEdits("b1", 0)).toEqual({});
  });
});

describe("formatParts — the strike and underline conventions", () => {
  it("splits ~~struck~~ and ~underlined~ into their kinds", () => {
    expect(formatParts("a ~~crossed out~~ and ~underlined~ word")).toEqual([
      { text: "a ", kind: null },
      { text: "crossed out", kind: "struck" },
      { text: " and ", kind: null },
      { text: "underlined", kind: "underlined" },
      { text: " word", kind: null },
    ]);
  });
});

describe("the batch list renders the real batches", () => {
  beforeEach(() => localStorage.clear());

  it("shows the open batches and hides confirmed ones", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          batches: [
            {
              batch_id: "b-open",
              label: "First pile",
              status: "review",
              pages: { a: 1, b: 2 },
              boundaries: [{ pages: ["a"], status: null }],
              documents_ready: [0],
            },
            {
              batch_id: "b-done",
              label: "Old pile",
              status: "confirmed",
              pages: {},
              boundaries: [{ pages: ["a"], status: "confirmed" }],
            },
          ],
        }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review" });
    await vi.waitFor(() => expect(main.textContent).toContain("First pile"));
    expect(main.textContent).toContain("1 of 1 documents ready to review · 0 confirmed");
    expect(main.textContent).not.toContain("Old pile");
    expect(main.textContent).not.toContain("No batches");
    vi.unstubAllGlobals();
  });

  it("a batch whose pages have not passed the row check is named as such, never offered", async () => {
    // the strip-era piles: boundaries and text, but no page was read as rows,
    // so there is nothing to review as words yet (the transcription stage is
    // after the row check)
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          batches: [
            {
              batch_id: "b-legacy",
              label: "PhotoScan",
              status: "review",
              pages: { a: 1, b: 2 },
              boundaries: [{ pages: ["a"], status: null }],
              documents_ready: [],
              pages_pending: [],
            },
          ],
        }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review" });
    await vi.waitFor(() => expect(main.textContent).toContain("PhotoScan"));
    expect(main.textContent).toContain("Before the row check");
    expect(main.textContent).not.toContain("Transcriptions — check the machine's reading");
    vi.unstubAllGlobals();
  });

  it("a partly checked document is listed, so its checked pages can be reviewed", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          batches: [
            {
              batch_id: "b-partly",
              label: "Half-checked pile",
              status: "review",
              pages: { a: 1, b: 2 },
              boundaries: [{ pages: ["a", "b"], status: null }],
              documents_ready: [],
              documents_partial: [0],
              pages_pending: ["b"],
            },
          ],
        }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review" });
    await vi.waitFor(() => expect(main.textContent).toContain("Half-checked pile"));
    expect(main.textContent).toContain("partly checked");
    expect(main.textContent).not.toContain("Before the row check — pages not yet read as rows");
    vi.unstubAllGlobals();
  });

  it("names the review queue the claims hold", async () => {
    const batch = {
      batch_id: "b-partly",
      label: "Half-checked pile",
      status: "review",
      pages: { a: 1, b: 2 },
      boundaries: [{ pages: ["a", "b"], status: null }],
      documents_ready: [],
      documents_partial: [0],
      pages_pending: ["b"],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn((url) =>
        Promise.resolve(
          String(url).includes("/api/claims")
            ? { ok: true, status: 200, json: async () => ({ counts: { document: 2, memory: 1 }, open: [] }) }
            : { ok: true, status: 200, json: async () => ({ batches: [batch] }) },
        ),
      ),
    );
    const main = document.createElement("main");
    render(main, { name: "review" });
    await vi.waitFor(() => expect(main.textContent).toContain("Review queue: 2 documents, 1 memory."));
    vi.unstubAllGlobals();
  });

  it("offers the sign-in gate on a 401", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 401 }));
    const main = document.createElement("main");
    render(main, { name: "review" });
    await vi.waitFor(() => expect(main.querySelector(".gate")).toBeTruthy());
    vi.unstubAllGlobals();
  });

  it("paints the review frame before the batches answer", async () => {
    let resolveFetch;
    const pending = new Promise((resolve) => {
      resolveFetch = resolve;
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(() => pending),
    );
    const main = document.createElement("main");
    render(main, { name: "review" });
    expect(main.querySelector(".rv-topbar")).not.toBeNull();
    expect(main.querySelector(".rv-note")?.textContent).toContain("Loading the work");
    resolveFetch({ ok: true, status: 200, json: async () => ({ batches: [] }) });
    await vi.waitFor(() => expect(main.textContent).toContain("No review work waiting"));
    vi.unstubAllGlobals();
  });

  it("retries after the workspace is mounted", async () => {
    let calls = 0;
    const batch = {
      batch_id: "adopt-0001",
      label: "The first pile",
      status: "pending",
      pages: { "p1.jpg": {} },
      pages_pending: ["p1.jpg"],
      boundaries: [{ pages: ["p1.jpg"], status: "review" }],
      documents_ready: [],
      documents_partial: [],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        calls += 1;
        if (calls === 1) {
          return {
            ok: false,
            status: 503,
            json: async () => ({ error: "the review workspace is not available", detail: "is the Loft disk mounted?" }),
          };
        }
        return { ok: true, status: 200, json: async () => ({ batches: [batch] }) };
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review" });
    await vi.waitFor(() => expect(main.textContent).toContain("is the Loft disk mounted?"));
    main.querySelector("button.btn").click();
    await vi.waitFor(() => expect(main.textContent).toContain("1 page to check"));
    vi.unstubAllGlobals();
  });

  it("surfaces the server's remedy when the workspace is not mounted", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: false,
        status: 503,
        json: async () => ({
          error: "the review workspace is not available",
          detail: "is the Loft disk mounted?",
        }),
      })),
    );
    const main = document.createElement("main");
    render(main, { name: "review" });
    await vi.waitFor(() => expect(main.textContent).toContain("is the Loft disk mounted?"));
    expect(main.textContent).toContain("Try again");
    vi.unstubAllGlobals();
  });

  it("times out with a retry when the batches do not answer", async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url, options) =>
          new Promise((_resolve, reject) => {
            options.signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
          }),
      ),
    );
    const main = document.createElement("main");
    render(main, { name: "review" });
    await vi.advanceTimersByTimeAsync(8000);
    expect(main.textContent).toContain("took too long");
    expect(main.textContent).toContain("Try again");
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });
});

describe("the review hub shows both transcriptions and import sessions", () => {
  beforeEach(() => localStorage.clear());

  it("shows import sessions when the state has pending imports", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batches: [] }),
      }),
    );
    const main = document.createElement("main");
    const state = {
      items: [],
      imports: [{ id: "import-documents", title: "The document import", status: "pending" }],
      people: [{ id: "p-judith", name: "Pearl Whitlock", relation: "cousin", status: "proposed" }],
      me: { person: "p-alex" },
    };
    render(main, { name: "review" }, state);
    await vi.waitFor(() => expect(main.textContent).toContain("The document import"));
    expect(main.textContent).toContain("1 person");
    // the card is a button that navigates to the import session
    expect(main.querySelector(".rv-card-title")?.textContent).toContain("The document import");
    vi.unstubAllGlobals();
  });
});

describe("the plain-image viewer geometry", () => {
  it("bandAnchor: the first line box anchors the band", () => {
    const layout = {
      lines: [{ box: [100, 500, 900, 600] }, { box: [50, 700, 800, 780] }],
    };
    expect(bandAnchor(layout)).toBe(500);
  });

  it("bandAnchor: a boxless page falls back to the detector's first unmatched line", () => {
    const layout = {
      lines: [{ box: null }, { box: null }],
      unmatched: [{ box: [1546, 961, 1847, 1052] }, { box: [689, 998, 1824, 1194] }],
    };
    expect(bandAnchor(layout)).toBe(961);
  });

  it("bandAnchor: nothing known anchors at 0", () => {
    expect(bandAnchor({ lines: [] })).toBe(0);
    expect(bandAnchor({ lines: [{ box: null }], unmatched: [] })).toBe(0);
    expect(bandAnchor(null)).toBe(0);
  });

  it("bandMargin: half the TOPMOST box's height — the rec's boxes sit below the ink", () => {
    const layout = {
      lines: [
        // the reading-first line whose box is a mid-page fragment (page-05)
        { box: [0, 2611, 100, 2697] },
        // the topmost box — the rec's tall merged detection (134px)
        { box: [0, 2385, 100, 2519] },
      ],
    };
    // the margin comes from the TOPMOST box, not the first reading line —
    // the topmost box is what the ink starts near
    expect(bandMargin(layout)).toBe(67);
    expect(bandAnchor(layout)).toBe(2385);
    expect(bandMargin({ lines: [{ box: null }] })).toBe(0);
    expect(bandMargin(null)).toBe(0);
  });

  it("displayFrame is the identity at rot 0", () => {
    const f = displayFrame(0, 2544, 4642);
    expect(f).toEqual({ a: 1, b: 0, c: 0, d: 1, ox: 0, oy: 0, dw: 2544, dh: 4642 });
  });

  it("rot 90 swaps the dims and maps the original bottom-left to display (0,0)", () => {
    const f = displayFrame(90, 2544, 4642);
    expect([f.dw, f.dh]).toEqual([4642, 2544]);
    // original (x, y) → display (-y + h, x)
    expect(boxToDisplay(f, [0, 4632, 10, 4642])).toEqual({ x: 0, y: 0, width: 10, height: 10 });
  });

  it("rot 180 flips both axes; rot 270 maps the original top-right to display (0,0)", () => {
    const f180 = displayFrame(180, 100, 200);
    expect([f180.dw, f180.dh]).toEqual([100, 200]);
    expect(boxToDisplay(f180, [0, 0, 10, 10])).toEqual({ x: 90, y: 190, width: 10, height: 10 });
    const f270 = displayFrame(270, 100, 200);
    expect([f270.dw, f270.dh]).toEqual([200, 100]);
    expect(boxToDisplay(f270, [90, 0, 100, 10])).toEqual({ x: 0, y: 0, width: 10, height: 10 });
  });

  it("fitRect: the phone's band — the page fills the pane width, anchored at the writing", () => {
    // 812×131 phone pane; the 2544-wide page; the visible band is 2544×410
    const view = fitRect(812, 131, { x: 0, y: 2251, width: 2544, height: 410 });
    expect(view.x).toBe(0);
    expect(view.y).toBe(2251);
    expect(view.width).toBe(2544);
    expect(view.height).toBeCloseTo(2544 / (812 / 131), 5);
  });

  it("fitRect: a tall pane fits the whole page (height rules)", () => {
    const view = fitRect(600, 700, { x: 0, y: 0, width: 2544, height: 4642 });
    expect(view.height).toBe(4642);
    expect(view.width).toBeCloseTo(4642 * (600 / 700), 5);
  });

  it("fitRect: zoom-to-line fills the pane with the line", () => {
    // "Our week includes:" — box [597, 2338, 1066, 2417] (469×79); its
    // aspect (5.9) is slightly narrower than the pane's (6.2) → height-fit
    const view = fitRect(812, 131, { x: 0, y: 2338, width: 469, height: 79 });
    expect(view.height).toBe(79);
    expect(view.width).toBeCloseTo(79 * (812 / 131), 5);
  });

  it("widthFitRect: the letter's width fills the pane; the height follows the aspect — the vertical scroll has room", () => {
    // page-06-like: the tall letter [481, 2246, 1881, 4642] in a 654×524
    // pane. The old whole-letter fit made the letter one screen tall —
    // nothing to pan, tiny text. The width-fit: the letter's x-extent
    // fills the pane, the height follows the pane's aspect (the pan
    // reveals the rest), and the letter's center lands at the view's.
    const view = widthFitRect(654, 524, { x: 481, y: 2246, width: 1400, height: 2396 });
    expect(view.width).toBe(1400);
    expect(view.height).toBeCloseTo(1400 * (524 / 654), 5); // ~1121 < 2396 — the pan room!
    expect(view.x).toBe(481);
    expect(view.y).toBe(2246);
  });

  it("zoomView: the image point under the cursor stays put when zooming", () => {
    const paneW = 812,
      paneH = 131;
    const before = { x: 0, y: 100, width: 2544, height: 410 };
    const k = 2;
    const cx = paneW / 2,
      cy = paneH / 2;
    const after = zoomView(before, k, paneW, paneH, cx, cy, 2544);
    // the pane-center image point before and after
    const s = paneW / before.width;
    const ix = before.x + cx / s;
    const iy = before.y + cy / s;
    const s2 = paneW / after.width;
    expect(after.x + cx / s2).toBeCloseTo(ix, 6);
    expect(after.y + cy / s2).toBeCloseTo(iy, 6);
    expect(after.width).toBeCloseTo(before.width / k, 6);
  });

  it("zoomView clamps to [1/8, 8]× the image width", () => {
    const paneW = 812,
      paneH = 131;
    const wide = zoomView({ x: 0, y: 0, width: 2544, height: 410 }, 100, paneW, paneH, 0, 0, 2544);
    expect(wide.width).toBe(2544 / 8);
    const deep = zoomView({ x: 0, y: 0, width: 2544, height: 410 }, 0.0001, paneW, paneH, 0, 0, 2544);
    expect(deep.width).toBe(2544 * 8);
  });

  it("initialViewRect spans the WHOLE letter, not the first line", async () => {
    const { initialViewRect } = await import("../../views/review.js");
    // page-01-like: the reading-first line sits mid-letter; other lines
    // extend LEFT (the P.S. margin at x 526) and RIGHT (2017). The old
    // view anchored the first line's left edge — every other line needed
    // a jog; the view must cover the LETTER so the vertical scroll just
    // goes down.
    const layout = {
      lines: [
        { text: "A picture of life in Music College.", box: [757, 2252, 1547, 2365] },
        { text: "P.S. I had a whole Grade 3A", box: [526, 2247, 1044, 2294] },
        { text: "Orchestra for 3 performances of operas b", box: [547, 2600, 2017, 2690] },
      ],
    };
    const rect = initialViewRect(layout);
    expect(rect.x).toBeLessThanOrEqual(526); // the letter's left edge
    expect(rect.x + rect.width).toBeGreaterThanOrEqual(2017); // the letter's right edge
    expect(rect.y).toBeLessThanOrEqual(2247); // the letter's top, not below it
  });
});

describe("selecting a line pans only when it is out of view", () => {
  const view = { x: 0, y: 100, width: 500, height: 200 };

  it("leaves an already-visible line exactly where it is", () => {
    const rect = { x: 40, y: 140, width: 300, height: 40 };
    expect(panViewToBox(view, rect)).toBe(view);
  });

  it("pans down just enough for a line below the view", () => {
    const rect = { x: 40, y: 400, width: 300, height: 40 };
    expect(panViewToBox(view, rect, 8)).toEqual({ ...view, y: 248 });
  });

  it("pans up for a line above the view, without changing the scale", () => {
    const rect = { x: 40, y: 20, width: 300, height: 40 };
    const next = panViewToBox(view, rect, 8);
    expect(next).toEqual({ ...view, y: 12 });
    expect(next.width).toBe(view.width);
    expect(next.height).toBe(view.height);
  });

  it("pans sideways when the line is outside the horizontal view", () => {
    const rect = { x: -60, y: 140, width: 40, height: 40 };
    expect(panViewToBox(view, rect, 8)).toEqual({ ...view, x: -68 });
  });
});

describe("a word gap is found by token position, not by the word's text", () => {
  it("a repeated word resolves to the gap after the requested occurrence", () => {
    const text = "the cat sat on the the mat";
    expect(wordEndAfter(text, 5)).toBe("the cat sat on the".length);
    expect(wordEndAfter(text, 6)).toBe("the cat sat on the the".length);
    expect(wordEndAfter(text, 0)).toBe(0);
    expect(wordEndAfter(text, 99)).toBe(text.length);
  });
});

describe("the review's storage failures are observable", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  const failingStorage = () => {
    vi.stubGlobal("localStorage", {
      getItem: () => "{}",
      setItem: () => {
        throw new Error("quota exceeded");
      },
      removeItem: () => {},
      clear: () => {},
      key: () => null,
      length: 0,
    });
  };

  it("a failed classification write is logged and reported to the surface", () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const reported = [];
    const listener = (event) => reported.push(event.detail.message);
    window.addEventListener(STORAGE_FAILURE_EVENT, listener);
    failingStorage();
    try {
      saveKinds("b1", 0, { "p1.jpg": { 0: { kind: "note", original: "a line" } } });
    } finally {
      window.removeEventListener(STORAGE_FAILURE_EVENT, listener);
    }
    expect(error).toHaveBeenCalled();
    expect(reported).toEqual([
      "The reclassifications could not be saved on this device — this session still holds them, but a reload will not.",
    ]);
  });

  it("a failed clear is logged and reported to the surface", () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const reported = [];
    const listener = (event) => reported.push(event.detail.message);
    window.addEventListener(STORAGE_FAILURE_EVENT, listener);
    failingStorage();
    try {
      clearKinds("b1", 0);
    } finally {
      window.removeEventListener(STORAGE_FAILURE_EVENT, listener);
    }
    expect(error).toHaveBeenCalled();
    expect(reported).toEqual(["The saved reclassifications could not be cleared."]);
  });

  it("a failed save is shown in the surface while the reviewer is still there", () => {
    const live = {
      root: document.createElement("div"),
      batch: { batchId: "b9", documents: [] },
      docIndex: 0,
      pageIndex: 0,
      editing: null,
      selLine: null,
      moving: null,
    };
    const surface = new ReviewSurface();
    surface.bind(live);
    failingStorage();

    saveEdits("b9", 0, { "p1.jpg": { 0: { text: "my correction", original: "the line" } } });

    expect(live.root.querySelector(".rv-notice")?.textContent).toContain("The corrections could not be saved");
    surface.release();
  });

  it("a corrupt store is reported and starts fresh", () => {
    localStorage.setItem("loft-review-kinds", "{not json");
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const reported = [];
    const listener = (event) => reported.push(event.detail.message);
    window.addEventListener(STORAGE_FAILURE_EVENT, listener);
    try {
      expect(loadKinds("b1", 0)).toEqual({});
    } finally {
      window.removeEventListener(STORAGE_FAILURE_EVENT, listener);
    }
    expect(error).toHaveBeenCalled();
    expect(reported).toEqual(["The saved reclassifications could not be read — this session starts without them."]);
  });
});

describe("the storage listener lives with its session", () => {
  const session = () => ({
    root: document.createElement("div"),
    batch: { batchId: "b1", documents: [] },
    docIndex: 0,
    pageIndex: 0,
    editing: null,
    selLine: null,
    moving: null,
  });
  beforeEach(() => cleanup());
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  const storageListeners = (spy) =>
    spy.mock.calls.filter(([type]) => type === STORAGE_FAILURE_EVENT).map(([, fn]) => fn);

  it("binds one listener per session and shows its failure there", () => {
    const add = vi.spyOn(window, "addEventListener");
    const live = session();
    const surface = new ReviewSurface();

    surface.bind(live);

    expect(storageListeners(add)).toHaveLength(1);
    window.dispatchEvent(
      new CustomEvent(STORAGE_FAILURE_EVENT, { detail: { message: "The corrections could not be saved." } }),
    );
    expect(live.root.querySelector(".rv-notice")?.textContent).toBe("The corrections could not be saved.");
    surface.release();
  });

  it("a new session retires the previous listener and receives its own failures", () => {
    const add = vi.spyOn(window, "addEventListener");
    const remove = vi.spyOn(window, "removeEventListener");
    const first = session();
    const second = session();
    const surface = new ReviewSurface();
    surface.bind(first);
    const [firstListener] = storageListeners(add);

    surface.bind(second);

    expect(storageListeners(remove)).toEqual([firstListener]);
    window.dispatchEvent(new CustomEvent(STORAGE_FAILURE_EVENT, { detail: { message: "second" } }));
    expect(second.root.querySelector(".rv-notice")?.textContent).toBe("second");
    expect(first.root.querySelector(".rv-notice")).toBeNull();
    surface.release();
  });
});

describe("the dual-pane link — the image-y to line mapping", () => {
  const LAYOUT = {
    lines: [
      { index: 0, box: [0, 100, 100, 120] },
      { index: 1, box: [0, 200, 100, 220] },
      { index: 2, box: [0, 300, 100, 320] },
    ],
  };

  it("finds the line whose box contains the image y", () => {
    expect(lineIndexForY(LAYOUT, 0, { w: 100, h: 400 }, 110)).toBe(0);
    expect(lineIndexForY(LAYOUT, 0, { w: 100, h: 400 }, 210)).toBe(1);
  });

  it("falls to the first line below when y is in a gap", () => {
    const gapLayout = { lines: [LAYOUT.lines[0], LAYOUT.lines[2]] };
    expect(lineIndexForY(gapLayout, 0, { w: 100, h: 400 }, 150)).toBe(2);
    expect(lineIndexForY(gapLayout, 0, { w: 100, h: 400 }, 50)).toBe(0);
  });

  it("maps through the rotation's display frame", () => {
    // rot 90: the box [0,100,100,120] in a 100x400 image -> display
    // [400-120, 0, 400-100, 100] = [280, 0, 20, 100] — its display y 0..100
    expect(lineIndexForY(LAYOUT, 90, { w: 100, h: 400 }, 50)).toBe(0);
  });

  it("a box-less layout maps to nothing", () => {
    expect(lineIndexForY({ lines: [{ index: 0, box: null }] }, 0, { w: 100, h: 400 }, 50)).toBeNull();
  });
});

describe("marking a line fine — a verdict, not an edit", () => {
  it("the edit = the line's own text keeps the confirmed text unchanged", () => {
    saveEdits("adopt-1", 0, { "p1.jpg": { 0: { text: "line one", original: "line one" } } });
    expect(correctedDocumentText(DOC, { "p1.jpg": { 0: { text: "line one", original: "line one" } } })).toBe(
      "line one\nline two\nline three",
    );
  });

  it("a line checked off stays handled in a fresh session — the reviewer never redoes it (VR13)", () => {
    localStorage.clear();
    // session 1: the reviewer marks the line fine without editing — the
    // verdict is its own record, and the text it judged is its ticket
    saveVerified("adopt-1", 0, { "p1.jpg": { 0: "line one" } });
    // session 2: the reviewer returns — the handled line is still handled
    const verified = loadVerified("adopt-1", 0);
    expect(verifiedProgress(DOC, "p1.jpg", verified["p1.jpg"], {})).toEqual({ done: 1, total: 2 });
    // and no correction was invented: the confirmed text is the read's own
    expect(correctedDocumentText(DOC, loadEdits("adopt-1", 0))).toBe("line one\nline two\nline three");
  });
});

describe("the document list shows only awaiting documents", () => {
  beforeEach(() => localStorage.clear());

  it("a confirmed document is not listed — the list is the work still to do", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          batch_id: "adopt-1",
          label: "Pile",
          documents: [
            { ...DOC, status: "review", pages: ["p1.jpg"] },
            { ...DOC, status: "confirmed", pages: ["p2.jpg"] },
          ],
        }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1"] });
    await vi.waitFor(() => expect(main.textContent).toContain("Document 1 of 1"));
    expect(main.textContent).not.toContain("Confirmed");
    vi.unstubAllGlobals();
  });

  it("a fully confirmed batch shows the all-done note, not cards", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          batch_id: "adopt-1",
          label: "Pile",
          documents: [{ ...DOC, status: "confirmed", pages: ["p2.jpg"] }],
        }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1"] });
    await vi.waitFor(() => expect(main.textContent).toContain("confirmed."));
    expect(main.querySelectorAll(".rv-card").length).toBe(0);
    vi.unstubAllGlobals();
  });
});

describe("the read's kinds and the interjection's point", () => {
  beforeEach(() => localStorage.clear());

  const pointing = {
    batch_id: "adopt-1",
    pages: ["p1.jpg"],
    texts: { "p1.jpg": "we played the Viols who\nmy dear" },
    tints: {
      "p1.jpg": [
        { colour: [242, 92, 92, 55], rects: [{ x0: 0, y0: 0, x1: 100, y1: 40 }] },
        { colour: [92, 242, 92, 55], rects: [{ x0: 1000, y0: 50, x1: 1100, y1: 90 }] },
      ],
    },
    layouts: {
      "p1.jpg": {
        page: "p1.jpg",
        width: 1200,
        height: 200,
        lines: [
          {
            index: 0,
            text: "we played the Viols who",
            box: [0, 0, 1200, 40],
            orientation: 0,
            box_source: "rows-adjusted",
            words: [],
            kind: "body",
          },
          {
            index: 1,
            text: "my dear",
            box: [1000, 50, 1100, 90],
            orientation: 0,
            box_source: "rows-adjusted",
            words: [],
            kind: "interjection",
            interjection: { target_row: 1, char_offset: 19, after: 4, caret: [950, 20], state: "proposed" },
          },
        ],
      },
    },
  };

  /** jsdom has no caret API. In a browser `caretPositionFromPoint(x, y)`
   *  reports the text node and offset under the pointer; stub exactly that,
   *  then tap the reading, so the click lands `offset` characters in. */
  function tapCaret(textEl, at) {
    let remaining = at;
    let node = null;
    let offset = 0;
    const walker = document.createTreeWalker(textEl, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const one = walker.currentNode;
      if (remaining <= one.textContent.length) {
        node = one;
        offset = remaining;
        break;
      }
      remaining -= one.textContent.length;
    }
    if (!node) {
      node = textEl;
      offset = 0;
    }
    Object.defineProperty(document, "caretPositionFromPoint", {
      configurable: true,
      value: () => ({ offsetNode: node, offset }),
    });
    try {
      textEl.closest(".rv-line").dispatchEvent(new MouseEvent("click", { bubbles: true, clientX: 1, clientY: 1 }));
    } finally {
      delete document.caretPositionFromPoint;
    }
  }

  it("reads the pointed interjection in its target line, at the point", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...pointing, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.textContent).toContain("we played the Viols"));
    // the interjection is not a line of its own; its words sit in the sentence
    expect(main.querySelectorAll('.rv-line[data-index="1"]').length).toBe(0);
    const inline = main.querySelector('.rv-line[data-index="0"] .rv-int');
    expect(inline).not.toBeNull();
    expect(inline.textContent).toContain("my dear");
    expect(inline.querySelector(".rv-pt")).toBeNull();
    // the text's verdict is the review's own Verified checkbox, on the inline
    expect(inline.querySelector(".rv-ok")).not.toBeNull();
    // the reading row wears the page row's own tint record as its band
    const row0 = main.querySelector('.rv-line[data-index="0"]');
    expect(row0.style.background).toContain("rgba(242, 92, 92");
    vi.unstubAllGlobals();
  });

  it("moves an interjection to the caret the reviewer taps", async () => {
    localStorage.clear();
    const moved = {
      ...pointing,
      layouts: {
        "p1.jpg": {
          ...pointing.layouts["p1.jpg"],
          lines: pointing.layouts["p1.jpg"].lines.map((line) =>
            line.kind === "interjection"
              ? { ...line, interjection: { ...line.interjection, after: 5, char_offset: 23 } }
              : line,
          ),
        },
      },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...moved, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-int")).not.toBeNull());
    // the model put it after "who"; select it and start a move
    main.querySelector(".rv-int__text").dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("Move this phrase"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Move this phrase").click();
    await vi.waitFor(() => expect(main.textContent).toContain("Tap where it belongs in the reading"));
    // tap just before "who" — the caret lands in the word's first half
    tapCaret(main.querySelector('.rv-line[data-index="0"] .rv-lt--target'), 19);
    await vi.waitFor(() => {
      const row = main.querySelector('.rv-line[data-index="0"]');
      const text = row.textContent;
      expect(text).toContain("my dear");
      expect(text.indexOf("Viols")).toBeLessThan(text.indexOf("my dear"));
      expect(text.indexOf("my dear")).toBeLessThan(text.indexOf("who"));
    });
    const points = JSON.parse(localStorage.getItem("loft-review-points") || "{}");
    expect(points["adopt-1"]["0"]["p1.jpg"]["1"].point.after).toBe(4);
    vi.unstubAllGlobals();
  });

  it("moves an interjection to the end of a line by tapping after its last word", async () => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...pointing, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-int")).not.toBeNull());
    main.querySelector(".rv-int__text").dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("Move this phrase"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Move this phrase").click();
    await vi.waitFor(() => expect(main.textContent).toContain("Tap where it belongs in the reading"));
    // the caret after the last word IS the end of the line — no control needed
    const textEl = main.querySelector('.rv-line[data-index="0"] .rv-lt--target');
    tapCaret(textEl, textEl.textContent.length);
    await vi.waitFor(() => {
      const text = main.querySelector('.rv-line[data-index="0"]').textContent;
      expect(text.indexOf("who")).toBeGreaterThan(-1);
      expect(text.indexOf("who")).toBeLessThan(text.indexOf("my dear"));
    });
    const points = JSON.parse(localStorage.getItem("loft-review-points") || "{}");
    expect(points["adopt-1"]["0"]["p1.jpg"]["1"].point.after).toBe(5);
    vi.unstubAllGlobals();
  });

  it("gates the confirm where the confirm is — the last page — and its button is the act", async () => {
    localStorage.clear();
    const twoPages = {
      batch_id: "adopt-1",
      pages: ["p1.jpg", "p2.jpg"],
      texts: { "p1.jpg": "we played the Viols who\nmy dear", "p2.jpg": "the second page" },
      layouts: {
        "p1.jpg": {
          page: "p1.jpg",
          width: 1200,
          height: 200,
          lines: [
            {
              index: 0,
              text: "we played the Viols who",
              box: [0, 0, 1200, 40],
              orientation: 0,
              box_source: "rows-adjusted",
              words: [],
              kind: "body",
            },
            {
              index: 1,
              text: "my dear",
              box: [1000, 50, 1100, 90],
              orientation: 0,
              box_source: "rows-adjusted",
              words: [],
              kind: "interjection",
              interjection: { target_row: 1, char_offset: null, after: null, state: "unset" },
            },
          ],
        },
        "p2.jpg": {
          page: "p2.jpg",
          width: 1200,
          height: 200,
          lines: [
            {
              index: 0,
              text: "the second page",
              box: [0, 0, 1200, 40],
              orientation: 0,
              box_source: "rows-adjusted",
              words: [],
              kind: "body",
            },
          ],
        },
      },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...twoPages, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="0"]')).not.toBeNull());
    // an earlier page never disables its advance, and carries no gate; Skip
    // would be the same call as Next, so it is not there
    expect(main.querySelector(".rv-foot__primary .rv-btn--primary").disabled).toBe(false);
    expect(main.querySelector(".rv-gate").textContent).toBe("");
    expect([...main.querySelectorAll(".rv-pane button")].some((b) => b.textContent.includes("Skip"))).toBe(false);
    main.querySelector(".rv-foot__primary .rv-btn--primary").click();
    await vi.waitFor(() => expect(main.querySelector(".rv-gate").textContent).toContain("Can’t confirm yet"));
    // the phrase is on the page the reviewer left — the button says so
    const place = main.querySelector(".rv-gate__place");
    expect(place.textContent).toBe("Place “my dear” on page 1");
    expect(main.querySelector(".rv-foot__primary .rv-btn--primary").disabled).toBe(true);
    // the remedy IS the act: it goes to the phrase and opens the caret
    place.click();
    await vi.waitFor(() => expect(main.querySelector(".rv-pane").dataset.state).toBe("move"));
    expect(main.querySelector(".rv-caret")).not.toBeNull();
    expect(main.querySelector(".rv-move__what").textContent).toContain("my dear");
    vi.unstubAllGlobals();
  });

  it("an interjection's edit keeps the whole phrase visible and open when the reviewer taps it", async () => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...pointing, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-int")).not.toBeNull());
    main.querySelector(".rv-int__text").dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("Edit the text"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Edit the text").click();
    await vi.waitFor(() => expect(main.querySelector(".rv-wfi")).not.toBeNull());
    const input = main.querySelector(".rv-wfi");
    // the whole phrase is the editor's value, and it is the SAME editor a row
    // gets — the same strike and underline controls
    expect(input.value).toBe("my dear");
    const controls = [...main.querySelectorAll(".rv-wfw .rv-fmtbtn")].map((b) => b.textContent);
    expect(controls).toEqual(["S̶", "U", "✓", "✕"]);
    // a tap to place the cursor is not a click on the target row: the edit
    // must not close
    input.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(main.querySelector(".rv-wfi")).not.toBeNull();
    expect(main.querySelector(".rv-ctx__excerpt").textContent).toContain("my dear");
    vi.unstubAllGlobals();
  });

  it("reclassifying an interjection to body keeps both rows — the phrase's and its target's", async () => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...pointing, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-int")).not.toBeNull());
    main.querySelector(".rv-int__text").dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("Edit the text"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Body").click();
    // the phrase becomes a row of its own — and the row it was read inside
    // stays, with its own words: reclassifying a phrase never deletes the row
    // it was read inside
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="1"]')).not.toBeNull());
    expect(main.querySelector('.rv-line[data-index="0"]').textContent).toContain("we played the Viols who");
    expect(main.querySelector('.rv-line[data-index="1"]').textContent).toContain("my dear");
    expect(main.querySelector(".rv-int")).toBeNull();
    vi.unstubAllGlobals();
  });

  it("reclassifying while the phrase is being edited still keeps both rows", async () => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...pointing, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-int")).not.toBeNull());
    main.querySelector(".rv-int__text").dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("Edit the text"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Edit the text").click();
    await vi.waitFor(() => expect(main.querySelector(".rv-wfi")).not.toBeNull());
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Body").click();
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="1"] .rv-wfi')).not.toBeNull());
    expect(main.querySelector('.rv-line[data-index="0"]').textContent).toContain("we played the Viols who");
    vi.unstubAllGlobals();
  });

  it("leaving the surface with an open edit keeps it — the browser's back too", async () => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...pointing, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="0"]')).not.toBeNull());
    main.querySelector('.rv-line[data-index="0"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("Edit the text"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Edit the text").click();
    await vi.waitFor(() => expect(main.querySelector(".rv-wfi")).not.toBeNull());
    const input = main.querySelector(".rv-wfi");
    input.value = "we played the Viols";
    // the reader leaves by the BROWSER's back, not the app's: the router's
    // cleanup is the only thing that runs, and it must accept the correction
    cleanup();
    const edits = JSON.parse(localStorage.getItem("loft-review-edits") || "{}");
    expect(edits["adopt-1"]?.["0"]?.["p1.jpg"]?.["0"]?.text).toBe("we played the Viols");
    vi.unstubAllGlobals();
  });

  it("ticking a row does not scroll the transcript", async () => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...pointing, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="0"]')).not.toBeNull());
    main.querySelector('.rv-line[data-index="0"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.querySelector(".rv-ctx__excerpt")).not.toBeNull());
    const spy = vi.spyOn(Element.prototype, "scrollIntoView");
    main.querySelector('.rv-line[data-index="0"] > .rv-ok').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() =>
      expect(main.querySelector('.rv-line[data-index="0"]').classList.contains("rv-line--verified")).toBe(true),
    );
    // the same row's panel re-rendered at the same height: no movement
    expect(spy).not.toHaveBeenCalled();
    spy.mockRestore();
    vi.unstubAllGlobals();
  });

  it("verifying a row does not mark its inline interjection verified", async () => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...pointing, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-int")).not.toBeNull());
    main.querySelector('.rv-line[data-index="0"] > .rv-ok').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() =>
      expect(main.querySelector('.rv-line[data-index="0"]').classList.contains("rv-line--verified")).toBe(true),
    );
    // the phrase is its own line with its own verdict: the row's tick must
    // not tick it, and its text must not wear the verified dimming
    const inline = main.querySelector(".rv-int");
    expect(inline.classList.contains("rv-int--verified")).toBe(false);
    expect(inline.querySelector(".rv-ok input").checked).toBe(false);
    const verified = JSON.parse(localStorage.getItem("loft-review-verified") || "{}");
    expect(verified["adopt-1"]?.["0"]?.["p1.jpg"]?.["1"]).toBeUndefined();
    vi.unstubAllGlobals();
  });

  it("selecting a line tints the page's own record for it — a fill, never an outline", async () => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...pointing, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="0"]')).not.toBeNull());
    // the tint layer is built when the page image loads
    const img = main.querySelector(".rv-page");
    Object.defineProperty(img, "naturalWidth", { value: 1200, configurable: true });
    Object.defineProperty(img, "naturalHeight", { value: 200, configurable: true });
    img.dispatchEvent(new Event("load"));
    main.querySelector('.rv-line[data-index="0"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.querySelector(".rv-ctx__excerpt")).not.toBeNull());
    // the selection is the page's own tint for the row's ink: a fill, never
    // a stroke over the ink
    const claim = main.querySelectorAll(".rv-claim path");
    expect(claim.length).toBe(1);
    expect(claim[0].style.stroke).toBe("");
    expect(claim[0].getAttribute("fill")).toContain("rgb(242 92 92");
    // no stale line box from the read's old geometry
    expect(main.querySelectorAll(".rv-lb").length).toBe(0);
    vi.unstubAllGlobals();
  });

  it("opens the page's row check and keeps the way back", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...pointing, status: "review" }] }),
      }),
    );
    sessionStorage.clear();
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-fixrows")).not.toBeNull());
    main.querySelector(".rv-fixrows").click();
    await vi.waitFor(() => expect(location.hash).toContain("#/rows/adopt-1/0/0"));
    expect(JSON.parse(sessionStorage.getItem(ROWS_ORIGIN_KEY)).batchId).toBe("adopt-1");
    vi.unstubAllGlobals();
  });

  it("accepts a proposed point with the page's confirm — no per-point confirmation", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...pointing, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-int")).not.toBeNull());
    // the proposed point is visible inline and its row is not blocked
    const confirm = main.querySelector(".rv-foot__primary .rv-btn--primary");
    expect(confirm?.disabled).toBe(false);
    expect([...main.querySelectorAll("button")].some((b) => b.textContent.includes("Confirm point"))).toBe(false);
    vi.unstubAllGlobals();
  });

  it("blocks the page's confirm on an UNSET point, naming the phrase", async () => {
    const unset = {
      ...pointing,
      layouts: {
        "p1.jpg": {
          ...pointing.layouts["p1.jpg"],
          lines: pointing.layouts["p1.jpg"].lines.map((line) =>
            line.kind === "interjection"
              ? { ...line, interjection: { ...line.interjection, char_offset: null, state: "unset" } }
              : line,
          ),
        },
      },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...unset, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-gate").textContent).toContain("Can’t confirm yet"));
    // the gate NAMES the phrase, and its remedy is the act itself
    expect(main.querySelector(".rv-gate").textContent).toContain("“my dear”");
    const place = main.querySelector(".rv-gate__place");
    expect(place.textContent).toBe("Place “my dear”");
    // an unset point has no place, so the phrase is its own row, not inline
    expect(main.querySelector(".rv-int")).toBeNull();
    const confirm = main.querySelector(".rv-foot__primary .rv-btn--primary");
    expect(confirm?.disabled).toBe(true);
    vi.unstubAllGlobals();
  });

  it("opens the placement when the unset row's Verified is ticked", async () => {
    const unset = {
      ...pointing,
      layouts: {
        "p1.jpg": {
          ...pointing.layouts["p1.jpg"],
          lines: pointing.layouts["p1.jpg"].lines.map((line) =>
            line.kind === "interjection"
              ? { ...line, interjection: { ...line.interjection, char_offset: null, state: "unset" } }
              : line,
          ),
        },
      },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...unset, status: "review" }] }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="1"]')).not.toBeNull());
    main.querySelector('.rv-line[data-index="1"] .rv-ok').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    // the tick opens the placement: the transcript becomes the caret surface
    await vi.waitFor(() => expect(main.textContent).toContain("Tap where it belongs in the reading"));
    expect(main.querySelector(".rv-lt--target")).not.toBeNull();
    expect(main.querySelector(".rv-caret")).not.toBeNull();
    vi.unstubAllGlobals();
  });

  it("lifting the requirement: reclassifying the unset row as body unblocks the page", async () => {
    const unset = {
      ...pointing,
      layouts: {
        "p1.jpg": {
          ...pointing.layouts["p1.jpg"],
          lines: pointing.layouts["p1.jpg"].lines.map((line) =>
            line.kind === "interjection"
              ? { ...line, interjection: { ...line.interjection, char_offset: null, state: "unset" } }
              : line,
          ),
        },
      },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [{ ...unset, status: "review" }] }),
      }),
    );
    localStorage.clear();
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="1"]')).not.toBeNull());
    main.querySelector('.rv-line[data-index="1"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.querySelector(".rv-kindbtn--current").textContent).toBe("Interjection"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Body").click();
    await vi.waitFor(() => expect(main.querySelector(".rv-foot__primary .rv-btn--primary")?.disabled).toBe(false));
    vi.unstubAllGlobals();
  });
});

describe("the reading's pieces in the transcript", () => {
  function stub() {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          batch_id: "adopt-1",
          label: "Pile",
          documents: [{ ...DOC, status: "review" }],
          processing: {},
        }),
      }),
    );
  }

  afterEach(() => vi.unstubAllGlobals());

  it("joins two lines into one piece: one block, one tick, one kind", async () => {
    localStorage.clear();
    stub();
    const main = document.createElement("main");
    render(main, { arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="0"]')).toBeTruthy());
    main.querySelector('.rv-line[data-index="0"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.querySelector(".rv-ctx__piece")).toBeTruthy());
    [...main.querySelectorAll(".rv-ctx__piece .rv-kindbtn")]
      .find((button) => button.textContent === "Join with the piece below")
      .click();
    // one block holds both lines, and the tick is drawn once
    await vi.waitFor(() => expect(main.querySelectorAll(".rv-block--piece").length).toBe(1));
    const block = main.querySelector(".rv-block--piece");
    expect([...block.querySelectorAll(".rv-line")].map((row) => row.dataset.index)).toEqual(["0", "1"]);
    expect(block.querySelectorAll(".rv-ok").length).toBe(1);
    expect(main.querySelector(".rv-ctx__piece .rv-ctx__note").textContent).toBe("One piece of 2 lines.");
    // typing the piece types every line of it
    [...main.querySelectorAll(".rv-ctx__kinds .rv-kindbtn")].find((button) => button.textContent === "Note").click();
    await vi.waitFor(() => expect(main.querySelectorAll(".rv-block--piece .rv-line--note").length).toBe(2));
    // one tick verifies both lines of the piece
    main.querySelector(".rv-block--piece .rv-ok").dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("2 of 2 lines verified"));
    expect(main.querySelectorAll(".rv-block--piece .rv-ok--checked").length).toBe(1);
    // and the split act returns the two lines to their own pieces
    [...main.querySelectorAll(".rv-ctx__piece .rv-kindbtn")]
      .find((button) => button.textContent === "Split after this line")
      .click();
    await vi.waitFor(() => expect(main.querySelectorAll(".rv-block--piece").length).toBe(0));
  });
});

describe("the reading's kinds by placement", () => {
  const KIND_DOC = {
    batch_id: "adopt-1",
    pages: ["p1.jpg"],
    texts: { "p1.jpg": "the first line\na note\nmargin words\nin the middle\nright words" },
    layouts: {
      "p1.jpg": {
        page: "p1.jpg",
        width: 1000,
        height: 400,
        lines: [
          { index: 0, text: "the first line", box: [0, 0, 900, 40], kind: "body", words: [] },
          { index: 1, text: "a note", box: [0, 60, 900, 90], kind: "note", words: [] },
          { index: 2, text: "margin words", box: [40, 120, 160, 180], kind: "marginalia", words: [] },
          { index: 3, text: "", box: [500, 200, 520, 240], kind: "body", words: [] },
          {
            index: 4,
            text: "in the middle",
            box: [700, 60, 900, 100],
            kind: "interjection",
            words: [],
            interjection: { target_row: 1, char_offset: 9, after: 2, state: "proposed", caret: [400, 20] },
          },
          { index: 5, text: "right words", box: [800, 250, 980, 300], kind: "marginalia", words: [] },
          { index: 6, text: "|", box: [500, 320, 510, 340], kind: "body", words: [] },
          { index: 7, text: "—", box: [600, 320, 700, 340], kind: "body", words: [] },
        ],
      },
    },
    status: "review",
  };

  function stub(doc = KIND_DOC) {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          batch_id: "adopt-1",
          label: "Pile",
          documents: [{ ...doc, status: "review" }],
          processing: {},
        }),
      }),
    );
  }

  afterEach(() => vi.unstubAllGlobals());

  it("a row with no words is not a row and carries no kind", async () => {
    localStorage.clear();
    stub();
    const main = document.createElement("main");
    render(main, { arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-line")).toBeTruthy());
    expect(main.querySelector('.rv-line[data-index="3"]')).toBeNull();
    // a rule or flourish is not a row either ("|", "—")
    expect(main.querySelector('.rv-line[data-index="6"]')).toBeNull();
    expect(main.querySelector('.rv-line[data-index="7"]')).toBeNull();
    // body, note, the two marginalia — the pointed interjection is inline
    expect(main.querySelectorAll(".rv-line")).toHaveLength(4);
  });

  it("marginalia sits in a margin column on the page's own side", async () => {
    localStorage.clear();
    stub();
    const main = document.createElement("main");
    render(main, { arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-line--marginalia")).toBeTruthy());
    expect(main.querySelector('.rv-line[data-index="2"]').classList.contains("rv-line--margin-left")).toBe(true);
    expect(main.querySelector('.rv-line[data-index="5"]').classList.contains("rv-line--margin-right")).toBe(true);
  });

  it("one click selects — it does not edit; the panel says what the line is", async () => {
    localStorage.clear();
    stub();
    const main = document.createElement("main");
    render(main, { arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="0"]')).toBeTruthy());
    main.querySelector('.rv-line[data-index="0"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    // the excerpt names the row, and the pressed kind says what it is —
    // no "This line is body writing." sentence repeating the button
    await vi.waitFor(() => expect(main.querySelector(".rv-ctx__excerpt").textContent).toContain("the first line"));
    expect(main.querySelector(".rv-wfi")).toBeNull();
    expect(main.querySelector(".rv-kindbtn--current").textContent).toBe("Body");
    expect(main.querySelector(".rv-kindbtn--current").getAttribute("aria-pressed")).toBe("true");
    // the four kind choices and the text edit, then this piece's own acts
    const labels = [...main.querySelectorAll(".rv-ctx__kinds .rv-kindbtn")].map((b) => b.textContent);
    expect(labels).toEqual(["Body", "Interjection", "Marginalia", "Note", "Edit the text"]);
    // a one-line piece can be joined, and there is nothing to split off
    const piece = [...main.querySelectorAll(".rv-ctx__piece .rv-kindbtn")].map((b) => b.textContent);
    expect(piece).toEqual(["Join with the piece below"]);
    expect(main.querySelector(".rv-ctx__piece .rv-ctx__note").textContent).toBe("This piece is one line.");
    // a second click lets the row go
    main.querySelector('.rv-line[data-index="0"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.querySelector(".rv-ctx__excerpt")).toBeNull());
  });

  it("a body line made an interjection opens the target mode", async () => {
    localStorage.clear();
    stub();
    const main = document.createElement("main");
    render(main, { arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="0"]')).toBeTruthy());
    main.querySelector('.rv-line[data-index="0"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.querySelector(".rv-kindbtn--current").textContent).toBe("Body"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Interjection").click();
    await vi.waitFor(() => expect(main.textContent).toContain("Tap where it belongs in the reading"));
    expect(main.querySelector(".rv-lt--target")).not.toBeNull();
    expect(main.querySelector(".rv-caret")).not.toBeNull();
    // the row panel carries the one message; the page-level gate note is hidden
    expect(main.querySelector(".rv-gate").textContent).toBe("");
  });

  it("a kind choice reclassifies the row and persists", async () => {
    localStorage.clear();
    stub();
    const main = document.createElement("main");
    render(main, { arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="0"]')).toBeTruthy());
    main.querySelector('.rv-line[data-index="0"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.querySelector(".rv-kindbtn--current").textContent).toBe("Body"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Note").click();
    await vi.waitFor(() => expect(main.querySelector(".rv-kindbtn--current").textContent).toBe("Note"));
    expect(main.querySelector('.rv-line[data-index="0"]').classList.contains("rv-line--note")).toBe(true);
    const kinds = JSON.parse(localStorage.getItem("loft-review-kinds") || "{}");
    expect(kinds["adopt-1"]?.["0"]?.["p1.jpg"]?.["0"]?.kind).toBe("note");
  });
});

describe("the Verified control and the page's progress", () => {
  const DOC = {
    batch_id: "adopt-1",
    pages: ["p1.jpg"],
    texts: { "p1.jpg": "one line\ntwo lines" },
    layouts: {
      "p1.jpg": {
        page: "p1.jpg",
        width: 100,
        height: 200,
        lines: [
          { index: 0, text: "one line", box: [0, 0, 100, 30], kind: "body", words: [] },
          { index: 1, text: "two lines", box: [0, 50, 100, 80], kind: "body", words: [] },
        ],
      },
    },
    status: "review",
  };

  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [DOC], processing: {} }),
      }),
    );
  });
  afterEach(() => vi.unstubAllGlobals());

  it("is neutral until ticked; ticking marks the row verified and counts it", async () => {
    const main = document.createElement("main");
    render(main, { arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-ok")).toBeTruthy());
    expect(main.querySelector(".rv-ok").classList.contains("rv-ok--checked")).toBe(false);
    expect(main.textContent).toContain("0 of 2 lines verified");
    main.querySelector('.rv-line[data-index="0"] .rv-ok').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("1 of 2 lines verified"));
    expect(main.querySelector('.rv-line[data-index="0"]').classList.contains("rv-line--verified")).toBe(true);
    expect(main.querySelector('.rv-line[data-index="0"] .rv-ok').classList.contains("rv-ok--checked")).toBe(true);
  });

  it("marks every verifiable row with one press", async () => {
    const main = document.createElement("main");
    render(main, { arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.textContent).toContain("0 of 2 lines verified"));
    main.querySelector(".rv-progressbtn").click();
    await vi.waitFor(() => expect(main.textContent).toContain("2 of 2 lines verified"));
    expect([...main.querySelectorAll(".rv-ok")].every((ok) => ok.classList.contains("rv-ok--checked"))).toBe(true);
  });
});

describe("the labelled pagers", () => {
  const TWO = {
    batch_id: "adopt-2",
    label: "Two documents",
    documents: [
      {
        pages: ["a1.jpg", "a2.jpg"],
        texts: { "a1.jpg": "doc one page one", "a2.jpg": "doc one page two" },
        layouts: {},
        status: "review",
      },
      {
        pages: ["b1.jpg", "b2.jpg"],
        texts: { "b1.jpg": "doc two page one", "b2.jpg": "doc two page two" },
        layouts: {},
        status: "review",
      },
    ],
    processing: {},
  };

  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => TWO }));
  });
  afterEach(() => vi.unstubAllGlobals());

  it("names both sequences, each with its arrows", async () => {
    const main = document.createElement("main");
    render(main, { arg: "adopt-2", rest: ["review", "adopt-2", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-pagers--wide")).toBeTruthy());
    const labels = [...main.querySelectorAll(".rv-pagers--wide .rv-pager__label")].map((l) => l.textContent);
    expect(labels).toEqual(["Document 1 of 2", "Page 1 of 2"]);
    expect(main.querySelectorAll(".rv-pagers--wide .rv-pager__arrow")).toHaveLength(4);
    // the phone's one linear pager walks every page in order
    expect(main.querySelector(".rv-pagers--narrow .rv-pager__label").textContent).toBe("Page 1 of 4");
  });

  it("the document and page arrows move their own sequence", async () => {
    const main = document.createElement("main");
    render(main, { arg: "adopt-2", rest: ["review", "adopt-2", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-pagers--wide")).toBeTruthy());
    // page next: the page pager's last arrow
    const pageArrows = main.querySelectorAll(".rv-pagers--wide .rv-pager:nth-child(2) .rv-pager__arrow");
    pageArrows[1].click();
    await vi.waitFor(() =>
      expect(main.querySelector(".rv-pagers--wide .rv-pager:nth-child(2) .rv-pager__label").textContent).toBe(
        "Page 2 of 2",
      ),
    );
    // document next: the document pager's last arrow
    const docArrows = main.querySelectorAll(".rv-pagers--wide .rv-pager:nth-child(1) .rv-pager__arrow");
    docArrows[1].click();
    await vi.waitFor(() =>
      expect(main.querySelector(".rv-pagers--wide .rv-pager:nth-child(1) .rv-pager__label").textContent).toBe(
        "Document 2 of 2",
      ),
    );
    expect(main.querySelector(".rv-pagers--narrow .rv-pager__label").textContent).toBe("Page 3 of 4");
  });

  it("the phone's linear pager crosses a document boundary in order", async () => {
    const main = document.createElement("main");
    render(main, { arg: "adopt-2", rest: ["review", "adopt-2", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-pagers--narrow")).toBeTruthy());
    const arrows = main.querySelectorAll(".rv-pagers--narrow .rv-pager__arrow");
    arrows[1].click();
    await vi.waitFor(() =>
      expect(main.querySelector(".rv-pagers--narrow .rv-pager__label").textContent).toBe("Page 2 of 4"),
    );
    main.querySelectorAll(".rv-pagers--narrow .rv-pager__arrow")[1].click();
    await vi.waitFor(() =>
      expect(main.querySelector(".rv-pagers--narrow .rv-pager__label").textContent).toBe("Page 3 of 4"),
    );
    // page 3 is document two's first page — the split has disappeared
    expect(main.textContent).toContain("doc two page one");
  });
});

describe("the page's tint for a row — geometry, not position", () => {
  const TINTS = [
    { colour: [242, 92, 92, 55], rects: [{ x0: 0, y0: 0, x1: 100, y1: 40 }] },
    { colour: [92, 242, 92, 55], rects: [{ x0: 0, y0: 60, x1: 100, y1: 100 }] },
  ];

  it("finds the tint that covers the row's box centre", () => {
    expect(tintAt(TINTS, [0, 65, 90, 95])).toBe(TINTS[1]);
  });

  it("falls back to the first tint the box overlaps (a reading line wider than the band)", () => {
    expect(tintAt(TINTS, [0, 0, 900, 40])).toBe(TINTS[0]);
  });

  it("has no tint without a box or a record", () => {
    expect(tintAt(TINTS, null)).toBeNull();
    expect(tintAt([], [0, 0, 9, 9])).toBeNull();
    expect(tintAt(TINTS, [0, 500, 900, 520])).toBeNull();
  });
});

describe("a placement's reconcile — the contract is the phrase AND its target text", () => {
  const LAYOUT = {
    lines: [
      { index: 0, text: "we played the Viols who", kind: "body" },
      { index: 1, text: "my dear", kind: "interjection" },
    ],
  };
  const POINT = {
    point: { target_row: 1, char_offset: 22, after: 4, state: "proposed" },
    original: "my dear",
    target_original: "we played the Viols who",
  };

  it("keeps a placement while the phrase and the target still read as it recorded", () => {
    expect(reconcilePoints({ 1: POINT }, LAYOUT)).toEqual({ 1: POINT });
    // the same map by reference when nothing was dropped
    const points = { 1: POINT };
    expect(reconcilePoints(points, LAYOUT)).toBe(points);
  });

  it("drops it when the target row's text changed — its word gaps moved", () => {
    const edited = { 0: { text: "we played the Viols whom", original: "we played the Viols who" } };
    expect(reconcilePoints({ 1: POINT }, LAYOUT, edited)).toEqual({});
  });

  it("drops it when the phrase's own text changed", () => {
    const relaid = { lines: [{ ...LAYOUT.lines[0] }, { ...LAYOUT.lines[1], text: "my dearest" }] };
    expect(reconcilePoints({ 1: POINT }, relaid)).toEqual({});
  });

  it("drops a placement that cannot name the text it was computed against", () => {
    // a record from before the contract, or one the map never held: `after`
    // counts words of a text nobody recorded, so the gap it names is a guess
    const unanchored = { point: POINT.point, original: "my dear" };
    expect(reconcilePoints({ 1: unanchored }, LAYOUT)).toEqual({});
  });
});

describe("the point's pure helpers", () => {
  it("gapAtOffset is the nearest word gap to a caret — half a word each side", () => {
    const text = "we played the Viols who";
    expect(gapAtOffset(text, 0)).toBe(0);
    // "we" runs 0..1; the caret's halfway point decides before or after
    expect(gapAtOffset(text, 1)).toBe(1);
    // the space after a word belongs to the gap it closes
    expect(gapAtOffset(text, 2)).toBe(1);
    // the caret before "who" is the gap after the fourth word
    expect(gapAtOffset(text, 19)).toBe(4);
    // the end of the line is a valid caret position — no special control
    expect(gapAtOffset(text, text.length)).toBe(5);
    expect(gapAtOffset("", 4)).toBe(0);
  });

  it("charOffsetAfter lands on a word boundary", () => {
    expect(charOffsetAfter("we played the Viols who", 0)).toBe(0);
    expect(charOffsetAfter("we played the Viols who", 2)).toBe("we played".length);
    expect(charOffsetAfter("we played the Viols who", 99)).toBe("we played the Viols who".length);
  });

  it("an interjection is inserted after its word in the confirmed text", () => {
    expect(insertTextAfterWord("we played the Viols who", "my dear", 5)).toBe("we played the Viols who my dear");
    expect(insertTextAfterWord("we played the Viols who", "my dear", 0)).toBe("my dear we played the Viols who");
  });

  it("only an unset point blocks; the note names the phrase", () => {
    const doc = {
      pages: ["p1.jpg"],
      texts: {},
      layouts: {
        "p1.jpg": {
          width: 100,
          height: 100,
          lines: [
            { index: 0, text: "body line", box: [0, 0, 100, 20], kind: "body", words: [] },
            {
              index: 1,
              text: "my dear",
              box: [0, 30, 100, 50],
              kind: "interjection",
              words: [],
              interjection: { target_row: 1, char_offset: 0, after: 0, state: "unset" },
            },
          ],
        },
      },
    };
    const unset = unplacedInterjections(doc, "p1.jpg", {}, {}, {});
    expect(unset.map((l) => l.text)).toEqual(["my dear"]);
    // a proposed point is placed, accepted by the page's confirm
    const proposed = {
      lines: [
        doc.layouts["p1.jpg"].lines[0],
        {
          ...doc.layouts["p1.jpg"].lines[1],
          interjection: { target_row: 1, char_offset: 4, after: 1, state: "proposed" },
        },
      ],
    };
    expect(
      unplacedInterjections(
        { ...doc, layouts: { "p1.jpg": { ...doc.layouts["p1.jpg"], ...proposed } } },
        "p1.jpg",
        {},
        {},
        {},
      ),
    ).toEqual([]);
  });

  it("readingRows puts a pointed interjection inline and hides a wordless row", () => {
    const doc = {
      pages: ["p1.jpg"],
      texts: {},
      layouts: {
        "p1.jpg": {
          width: 100,
          height: 100,
          lines: [
            { index: 0, text: "body line", box: [0, 0, 100, 20], kind: "body", words: [] },
            { index: 1, text: "", box: [0, 20, 100, 30], kind: "body", words: [] },
            {
              index: 2,
              text: "my dear",
              box: [0, 40, 100, 50],
              kind: "interjection",
              words: [],
              interjection: { target_row: 1, char_offset: 4, after: 1, state: "proposed" },
            },
          ],
        },
      },
    };
    const { rows, inline } = readingRows(doc, "p1.jpg", {}, {}, {});
    expect(rows.map((r) => r.line.index)).toEqual([0]);
    expect(inline.get(0).map((r) => r.line.index)).toEqual([2]);
  });
});

describe("a multi-orientation page renders (VR15)", () => {
  it("shows the line texts, a check button on EVERY line, and the skip button", async () => {
    // the combined multi layout's shape (tools/layout.multi_layout): every
    // line carries its text and its Verified control.
    const multiDoc = {
      batch_id: "adopt-1",
      pages: ["p1.jpg"],
      texts: { "p1.jpg": "weak line\nclean" },
      layouts: {
        "p1.jpg": {
          page: "p1.jpg",
          width: 100,
          height: 100,
          rotation: 0,
          lines: [
            {
              index: 0,
              text: "weak line",
              box: [1, 1, 50, 10],
              orientation: 0,
            },
            {
              index: 1,
              text: "clean",
              box: [1, 20, 50, 30],
              orientation: 270,
            },
          ],
          unmatched: [],
        },
      },
      greeting: null,
      signoff: null,
      status: "review",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [multiDoc], processing: {} }),
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-line")).toBeTruthy());
    // the line texts render
    expect(main.textContent).toContain("weak");
    expect(main.textContent).toContain("clean");
    // the check (mark-fine) button is on EVERY line — the multi pages are
    // provisional, the reviewer checks each line as they read it
    expect(main.querySelectorAll(".rv-line .rv-ok").length).toBe(2);
    // the action bar: the skip (advance without confirming) + the confirm
    const skip = [...main.querySelectorAll(".rv-pane button")].find((b) => b.textContent.includes("Skip"));
    expect(skip).toBeTruthy();
    expect(main.querySelector(".rv-pane .rv-btn--primary")).toBeTruthy();
    vi.unstubAllGlobals();
  });

  it("selecting a non-horizontal line rotates the view to read it", () => {
    // the per-line read rotation: a 270° line reads
    // horizontally when the view turns 90°; a 0° line leaves the view put.
    expect(viewRotation({ rotation: 0, readRotation: 0 })).toBe(0);
    expect(viewRotation({ rotation: 0, readRotation: 90 })).toBe(90);
    expect(viewRotation({ rotation: 90, readRotation: 270 })).toBe(0); // combined mod 360
  });
});

describe("reconcileEdits", () => {
  const layout = {
    lines: [
      { index: 0, text: "P.S. I had a whole Grade 3A" },
      { index: 1, text: "theory paper to work before" },
      { index: 2, text: "my first Theory lesson today." },
    ],
  };

  it("keeps an edit whose line's text is unchanged", async () => {
    const { reconcileEdits } = await import("../../views/review.js");
    expect(reconcileEdits({ 1: "theory paper to work before" }, layout)).toEqual({
      1: "theory paper to work before",
    });
  });

  it("re-maps an edit by exact text when the index moved", async () => {
    const { reconcileEdits } = await import("../../views/review.js");
    expect(reconcileEdits({ 5: "theory paper to work before" }, layout)).toEqual({
      1: "theory paper to work before",
    });
  });

  it("orphans an edit whose line's transcription changed (no fuzzy re-map)", async () => {
    const { reconcileEdits } = await import("../../views/review.js");
    // the rebuilt transcription differs from the corrected text by 1 char —
    // the OLD fuzzy match (edit distance <=3) kept it, attaching the user's
    // correction to a changed line; the exact rule orphans it (the user
    // re-verifies the changed line)
    expect(reconcileEdits({ 0: "P.S.] I had a whole Grade 3A" }, layout)).toEqual({});
  });
});

describe("lineScrollFor", () => {
  // the page-03-like structure: the transcription's DISPLAY order (the
  // reading order — the P.S. block first, then the address, then the body)
  // vs the image's physical y positions
  const LAYOUT = {
    lines: [
      { text: "P.S. I had a whole Grade 3A", box: [526, 2247, 1044, 2294] },
      { text: "theory paper to work before", box: [540, 2297, 1042, 2340] },
      { text: "Queen Alexandra's House,", box: [1176, 2272, 1925, 2370] },
      { text: "Chere Maman.", box: [628, 2551, 1140, 2655] },
      { text: "I've come to the conclusion", box: [620, 2628, 1905, 2757] },
    ],
  };
  const FRAME = { a: 1, b: 0, c: 0, d: 1, ox: 0, oy: 0, dw: 2544, dh: 4642 };
  // the transcript's DOM offsets for the five lines, in display order
  const OFFSETS = [0, 40, 80, 120, 160];

  it("scrolls the transcript to the line at the image's view top — NOT the proportional fraction", async () => {
    const { lineScrollFor } = await import("../../views/review.js");
    // the image view at y 2600: the physical line there is the body's
    // "Chere Maman." (y 2551-2655) — display index 3 — offset 120
    expect(lineScrollFor(2600, LAYOUT, FRAME, OFFSETS)).toBe(120);
    // the view at y 2300: the physical line there is "theory paper" (the
    // P.S. block, y 2297-2340 — the first display-order line containing it)
    expect(lineScrollFor(2300, LAYOUT, FRAME, OFFSETS)).toBe(40);
  });

  it("clamps to the first line when the view is above all boxes", async () => {
    const { lineScrollFor } = await import("../../views/review.js");
    expect(lineScrollFor(100, LAYOUT, FRAME, OFFSETS)).toBe(0);
  });
});

describe("layout staleness — the drafts' revisions vs the rendered layout", () => {
  it("collectLayoutRevisions records each page's layout revision", async () => {
    const { collectLayoutRevisions } = await import("../../views/review.js");
    const docs = [
      { pages: ["p1.jpg", "p2.jpg"], layouts: { "p1.jpg": { revision: 3 }, "p2.jpg": { revision: 1 } } },
      { pages: ["p3.jpg"], layouts: {} },
    ];
    expect(collectLayoutRevisions(docs)).toEqual({ "p1.jpg": 3, "p2.jpg": 1 });
  });

  it("staleLayoutPages finds the pages whose layout revision changed", async () => {
    const { staleLayoutPages } = await import("../../views/review.js");
    const docs = [{ pages: ["p1.jpg", "p2.jpg"], layouts: { "p1.jpg": { revision: 3 }, "p2.jpg": { revision: 4 } } }];
    expect(staleLayoutPages({ "p1.jpg": 3, "p2.jpg": 1 }, docs)).toEqual(["p2.jpg"]);
  });

  it("staleLayoutPages finds a page that gained a layout since the render", async () => {
    const { staleLayoutPages } = await import("../../views/review.js");
    const docs = [{ pages: ["p1.jpg"], layouts: { "p1.jpg": { revision: 1 } } }];
    expect(staleLayoutPages({}, docs)).toEqual(["p1.jpg"]);
  });

  it("staleLayoutPages ignores pages without a layout", async () => {
    const { staleLayoutPages } = await import("../../views/review.js");
    const docs = [{ pages: ["p1.jpg"], layouts: {} }];
    expect(staleLayoutPages({}, docs)).toEqual([]);
  });
});

/** The behavior tests: the approve tick needs TWO clicks on refused
 *  pages, and scrolling the image leaves the transcript behind.
 *  Behavior, not implementation. */

/** Enter a date the way the strip now takes it: its parts. */
function typeDate(main, { year = "", month = "", day = "" } = {}) {
  for (const [selector, value] of [
    [".rv-facts__year", year],
    [".rv-facts__month", month],
    [".rv-facts__day", day],
  ]) {
    const field = main.querySelector(selector);
    field.value = value;
    field.dispatchEvent(new Event(selector === ".rv-facts__month" ? "change" : "input", { bubbles: true }));
  }
}

const LONG_DOC = (batchId, n) => ({
  batch_id: batchId,
  label: "Long pile",
  documents: [
    {
      pages: ["p1.jpg"],
      texts: { "p1.jpg": Array.from({ length: n }, (_, i) => `line number ${i}`).join("\n") },
      layouts: {
        "p1.jpg": {
          page: "p1.jpg",
          width: 100,
          height: 1500,
          lines: Array.from({ length: n }, (_, i) => ({
            index: i,
            text: `line number ${i}`,
            box: [0, i * 40, 100, i * 40 + 30],
          })),
        },
      },
      status: "review",
    },
  ],
  processing: {},
});

describe("the verify control — a 44px checkbox named by its row", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => LONG_DOC("b1", 3) }));
  });
  afterEach(() => vi.unstubAllGlobals());

  it("is a real checkbox, named by the row, with no repeated visible text", async () => {
    // The row's own text is the label (docs/UI.md's .link-toggle names the
    // item, not the action); a repeated "Verified" beside every row only
    // repeated the action. The accessible name carries the row.
    const main = document.createElement("main");
    render(main, { arg: "b1", rest: ["review", "b1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-ok")).toBeTruthy());
    const input = main.querySelector(".rv-ok input");
    expect(input?.type).toBe("checkbox");
    expect(input.getAttribute("aria-label")).toBe("Verify: line number 0");
    expect(main.querySelector(".rv-ok").textContent.trim()).toBe("");
    expect([...main.querySelectorAll(".rv-ok")].map((ok) => ok.textContent.trim())).toEqual(["", "", ""]);
    expect(input.checked).toBe(false);
    // the label's click checks the box AND records the edit (one click)
    main.querySelector(".rv-ok").dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => {
      const fresh = main.querySelector(".rv-ok input");
      expect(fresh.checked).toBe(true);
    });
    const verified = JSON.parse(localStorage.getItem("loft-review-verified") || "{}");
    expect(verified["b1"]?.["0"]?.["p1.jpg"]?.["0"]).toBe("line number 0");
    // a verdict is not a correction: the line has no edit record
    expect(
      JSON.parse(localStorage.getItem("loft-review-edits") || "{}")["b1"]?.["0"]?.["p1.jpg"]?.["0"],
    ).toBeUndefined();
  });
});

describe("the approve tick — one click marks the line fine", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => LONG_DOC("b1", 3) }));
  });
  afterEach(() => vi.unstubAllGlobals());

  it("the FIRST click on an unchecked line's ○ marks it ✓ and records the verdict", async () => {
    const main = document.createElement("main");
    render(main, { arg: "b1", rest: ["review", "b1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-ok")).toBeTruthy());
    const btn = main.querySelector(".rv-ok");
    expect(btn.classList.contains("rv-ok--checked")).toBe(false);
    btn.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    // renderTx replaces the DOM — re-query (the user's report: the tick
    // needed two clicks)
    await vi.waitFor(() => {
      const fresh = main.querySelector(".rv-ok");
      expect(fresh.classList.contains("rv-ok--checked")).toBe(true);
    });
    const verified = JSON.parse(localStorage.getItem("loft-review-verified") || "{}");
    expect(verified["b1"]?.["0"]?.["p1.jpg"]?.["0"]).toBe("line number 0");
    expect(
      JSON.parse(localStorage.getItem("loft-review-edits") || "{}")["b1"]?.["0"]?.["p1.jpg"]?.["0"],
    ).toBeUndefined();
  });

  it("an edit is not a verdict, and lifting a tick keeps the correction", async () => {
    const main = document.createElement("main");
    render(main, { arg: "b1", rest: ["review", "b1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-line")).toBeTruthy());
    // correct line 0 through the pane's own Edit
    main.querySelector('.rv-line[data-index="0"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("Edit the text"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Edit the text").click();
    await vi.waitFor(() => expect(main.querySelector(".rv-wfi")).toBeTruthy());
    const input = main.querySelector(".rv-wfi");
    input.value = "my correction";
    input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await vi.waitFor(() =>
      expect(main.querySelector('.rv-line[data-index="0"] .rv-lt').textContent).toBe("my correction"),
    );
    // editing is not saying the line is right
    expect(main.querySelector('.rv-line[data-index="0"] .rv-ok input').checked).toBe(false);
    expect(main.textContent).toContain("0 of 3 lines verified");
    // tick it, then lift the tick: the correction stays — a verdict is not a
    // correction
    main.querySelector('.rv-line[data-index="0"] .rv-ok').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="0"] .rv-ok input').checked).toBe(true));
    main.querySelector('.rv-line[data-index="0"] .rv-ok').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.querySelector('.rv-line[data-index="0"] .rv-ok input').checked).toBe(false));
    expect(main.querySelector('.rv-line[data-index="0"] .rv-lt').textContent).toBe("my correction");
    const edits = JSON.parse(localStorage.getItem("loft-review-edits") || "{}");
    expect(edits["b1"]?.["0"]?.["p1.jpg"]?.["0"]?.text).toBe("my correction");
  });

  it("an edit after the tick leaves the row unverified — the ticket is the text it judged", async () => {
    const main = document.createElement("main");
    render(main, { arg: "b1", rest: ["review", "b1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-ok")).toBeTruthy());
    main.querySelector('.rv-line[data-index="0"] .rv-ok').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("1 of 3 lines verified"));
    // the reviewer then changes the line: the tick no longer holds
    main.querySelector('.rv-line[data-index="0"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("Edit the text"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Edit the text").click();
    await vi.waitFor(() => expect(main.querySelector(".rv-wfi")).toBeTruthy());
    const input = main.querySelector(".rv-wfi");
    input.value = "a different reading";
    input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("0 of 3 lines verified"));
    expect(main.querySelector('.rv-line[data-index="0"] .rv-ok input').checked).toBe(false);
  });
});

describe("the approve tick on a LAYOUT-LESS page (the refused set)", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          batch_id: "b2",
          label: "Refused pile",
          documents: [
            {
              pages: ["p1.jpg"],
              texts: { "p1.jpg": "raw line one\nraw line two" },
              layouts: {}, // no layout — the page was refused
              status: "review",
            },
          ],
          processing: {},
        }),
      }),
    );
  });
  afterEach(() => vi.unstubAllGlobals());

  it("one click marks the raw line fine (doc 0's refused pages)", async () => {
    const main = document.createElement("main");
    render(main, { arg: "b2", rest: ["review", "b2", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-ok")).toBeTruthy());
    const btn = main.querySelector(".rv-ok");
    btn.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => {
      const fresh = main.querySelector(".rv-ok");
      expect(fresh.classList.contains("rv-ok--checked")).toBe(true);
    });
    const verified = JSON.parse(localStorage.getItem("loft-review-verified") || "{}");
    expect(verified["b2"]?.["0"]?.["p1.jpg"]?.["0"]).toBe("raw line one");
  });
});

describe("the dual-pane link — scrolling the image pans the transcript", () => {
  beforeEach(() => {
    localStorage.clear();
    // jsdom reports offsetTop 0 for everything — stub the line offsets
    // at the PROTOTYPE, BEFORE the render: renderTx re-creates the
    // .rv-line elements, and the sync reads the offsets the render
    // recorded — a per-element stub would die with the elements, and a
    // post-render stub would arrive after the record. Each line's
    // offset is its data-index x 40, the same state a real browser has.
    Object.defineProperty(HTMLElement.prototype, "offsetTop", {
      configurable: true,
      get() {
        const idx = this.dataset && this.dataset.index;
        return idx === undefined ? 0 : Number(idx) * 40;
      },
    });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => LONG_DOC("b3", 30) }));
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    const orig = Object.getOwnPropertyDescriptor(Element.prototype, "offsetTop");
    if (orig && orig.get && orig.get.__orig) orig.get.__orig();
  });

  it("a wheel over the image pans the view AND the transcript follows", async () => {
    const main = document.createElement("main");
    render(main, { arg: "b3", rest: ["review", "b3", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-page")).toBeTruthy());
    // jsdom never loads images or lays out — drive both so the view
    // initializes and the transcript can overflow
    const img = main.querySelector(".rv-page");
    Object.defineProperty(img, "naturalWidth", { value: 100, configurable: true });
    Object.defineProperty(img, "naturalHeight", { value: 1500, configurable: true });
    const imgbox = main.querySelector(".rv-imgbox");
    Object.defineProperty(imgbox, "clientWidth", { value: 500, configurable: true });
    Object.defineProperty(imgbox, "clientHeight", { value: 800, configurable: true });
    const txb = main.querySelector(".rv-txb");
    Object.defineProperty(txb, "clientHeight", { value: 300, configurable: true });
    img.dispatchEvent(new Event("load"));
    const layer = main.querySelector(".rv-layer");
    await vi.waitFor(() => expect(layer.style.transform).not.toBe(""));
    const beforeTransform = layer.style.transform;
    imgbox.dispatchEvent(new WheelEvent("wheel", { deltaY: 240, bubbles: true, cancelable: true }));
    // The wheel must PAN the image — renderView re-runs and the layer
    // moves — AND the transcript must follow: the sync inside
    // renderView scrolls it to the line now at the view's top. The
    // assertions cover both the pan and the follow.
    await vi.waitFor(() => expect(layer.style.transform).not.toBe(beforeTransform));
    await vi.waitFor(() => expect(txb.scrollTop).toBeGreaterThan(0));
  });
});

describe("the dual-pane link on LAYOUT-LESS pages (the refused set, phone report)", () => {
  beforeEach(() => {
    localStorage.clear();
    const raw = Array.from({ length: 30 }, (_, i) => `raw line ${i}`).join("\n");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          batch_id: "b4",
          label: "Refused long pile",
          documents: [
            {
              pages: ["p1.jpg"],
              texts: { "p1.jpg": raw },
              layouts: {}, // refused: no geometry
              status: "review",
            },
          ],
          processing: {},
        }),
      }),
    );
  });
  afterEach(() => vi.unstubAllGlobals());

  it("scrolling the transcript pans the image by the same FRACTION", async () => {
    const main = document.createElement("main");
    render(main, { arg: "b4", rest: ["review", "b4", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-page")).toBeTruthy());
    const img = main.querySelector(".rv-page");
    Object.defineProperty(img, "naturalWidth", { value: 100, configurable: true });
    Object.defineProperty(img, "naturalHeight", { value: 1500, configurable: true });
    const imgbox = main.querySelector(".rv-imgbox");
    Object.defineProperty(imgbox, "clientWidth", { value: 500, configurable: true });
    Object.defineProperty(imgbox, "clientHeight", { value: 800, configurable: true });
    const txb = main.querySelector(".rv-txb");
    Object.defineProperty(txb, "clientHeight", { value: 300, configurable: true });
    Object.defineProperty(txb, "scrollHeight", { value: 1200, configurable: true });
    Array.from(main.querySelectorAll(".rv-line")).forEach((el, i) => {
      Object.defineProperty(el, "offsetTop", { value: i * 40, configurable: true });
      Object.defineProperty(el, "offsetHeight", { value: 30, configurable: true });
    });
    img.dispatchEvent(new Event("load"));
    const layer = main.querySelector(".rv-layer");
    await vi.waitFor(() => expect(layer.style.transform).not.toBe(""));
    const before = layer.style.transform;
    // scroll the transcript halfway -> the image pans halfway down
    txb.scrollTop = 600;
    txb.dispatchEvent(new Event("scroll"));
    await vi.waitFor(() => expect(layer.style.transform).not.toBe(before));
  });

  it("dragging the image scrolls the transcript by the same FRACTION", async () => {
    const main = document.createElement("main");
    render(main, { arg: "b4", rest: ["review", "b4", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-page")).toBeTruthy());
    const img = main.querySelector(".rv-page");
    Object.defineProperty(img, "naturalWidth", { value: 100, configurable: true });
    Object.defineProperty(img, "naturalHeight", { value: 1500, configurable: true });
    const imgbox = main.querySelector(".rv-imgbox");
    Object.defineProperty(imgbox, "clientWidth", { value: 500, configurable: true });
    Object.defineProperty(imgbox, "clientHeight", { value: 800, configurable: true });
    const txb = main.querySelector(".rv-txb");
    Object.defineProperty(txb, "clientHeight", { value: 300, configurable: true });
    Object.defineProperty(txb, "scrollHeight", { value: 1200, configurable: true });
    Array.from(main.querySelectorAll(".rv-line")).forEach((el, i) => {
      Object.defineProperty(el, "offsetTop", { value: i * 40, configurable: true });
      Object.defineProperty(el, "offsetHeight", { value: 30, configurable: true });
    });
    img.dispatchEvent(new Event("load"));
    // drag the image down 200px: the view pans, the transcript follows
    imgbox.dispatchEvent(
      new PointerEvent("pointerdown", { pointerId: 1, clientX: 100, clientY: 300, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointermove", { pointerId: 1, clientX: 100, clientY: 100, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointerup", { pointerId: 1, clientX: 100, clientY: 100, pointerType: "touch" }),
    );
    await vi.waitFor(() => expect(txb.scrollTop).toBeGreaterThan(0));
  });
});

describe("the layout-less resume must not corrupt the pan floor", () => {
  beforeEach(() => {
    localStorage.clear();
    const raw = Array.from({ length: 30 }, (_, i) => `raw line ${i}`).join("\n");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({
          batch_id: "b5",
          label: "Refused resume",
          documents: [
            {
              pages: ["p1.jpg"],
              texts: { "p1.jpg": raw },
              layouts: {}, // refused: no geometry
              status: "review",
            },
          ],
          processing: {},
        }),
      }),
    );
  });
  afterEach(() => vi.unstubAllGlobals());

  it("scrolling the transcript to the top after a mid-page resume shows the image top", async () => {
    // The user panned the image to the middle (saved view.y = 600) while
    // the transcript stayed at the top (saved scrollTop = 0). On re-open
    // the resume must restore BOTH positions — and the pan floor (the
    // page's writing top, 0 for a layout-less page) must NOT be the saved
    // position: the image must still be able to reach the top.
    const { saveResumePosition } = await import("../../views/review.js");
    saveResumePosition("b5", 0, "p1.jpg", 0, { x: 0, y: 600, width: 500, height: 800 }, 0, 0);

    const main = document.createElement("main");
    render(main, { arg: "b5", rest: ["review", "b5", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-page")).toBeTruthy());
    const img = main.querySelector(".rv-page");
    Object.defineProperty(img, "naturalWidth", { value: 100, configurable: true });
    Object.defineProperty(img, "naturalHeight", { value: 1500, configurable: true });
    const imgbox = main.querySelector(".rv-imgbox");
    Object.defineProperty(imgbox, "clientWidth", { value: 500, configurable: true });
    Object.defineProperty(imgbox, "clientHeight", { value: 800, configurable: true });
    const txb = main.querySelector(".rv-txb");
    Object.defineProperty(txb, "clientHeight", { value: 300, configurable: true });
    Object.defineProperty(txb, "scrollHeight", { value: 1200, configurable: true });
    Array.from(main.querySelectorAll(".rv-line")).forEach((el, i) => {
      Object.defineProperty(el, "offsetTop", { value: i * 40, configurable: true });
      Object.defineProperty(el, "offsetHeight", { value: 30, configurable: true });
    });
    img.dispatchEvent(new Event("load"));
    const layer = main.querySelector(".rv-layer");
    await vi.waitFor(() => expect(layer.style.transform).not.toBe(""));
    // let the resume's syncLock release (released on the next rAF) — the
    // user's scroll happens after the page settles
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));

    // scroll the transcript back to the very top — the image must pan
    // all the way up (translateY 0 = the image's top at the pane's top)
    txb.scrollTop = 0;
    txb.dispatchEvent(new Event("scroll"));
    await vi.waitFor(() => {
      const m = layer.style.transform.match(/translate\(([-\d.]+)px,\s*([-\d.]+)px\)/);
      expect(m).toBeTruthy();
      expect(Number(m[2])).toBe(0); // the pan floor was NOT the saved y
    });
  });
});

describe("the fit guarantees a pan range (the wheel is never swallowed)", () => {
  beforeEach(() => {
    localStorage.clear();
    Object.defineProperty(HTMLElement.prototype, "offsetTop", {
      configurable: true,
      get() {
        const idx = this.dataset && this.dataset.index;
        return idx === undefined ? 0 : Number(idx) * 40;
      },
    });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => LONG_DOC("b7", 30) }));
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    delete HTMLElement.prototype.offsetTop;
  });

  it("the width fit caps the view at 80% of the content — the pan room exists on the tall pane, and the wheel pans + the transcript follows", async () => {
    const main = document.createElement("main");
    render(main, { arg: "b7", rest: ["review", "b7", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-page")).toBeTruthy());
    const img = main.querySelector(".rv-page");
    Object.defineProperty(img, "naturalWidth", { value: 100, configurable: true });
    Object.defineProperty(img, "naturalHeight", { value: 1500, configurable: true });
    const imgbox = main.querySelector(".rv-imgbox");
    Object.defineProperty(imgbox, "clientWidth", { value: 500, configurable: true });
    Object.defineProperty(imgbox, "clientHeight", { value: 8000, configurable: true }); // the tall pane
    const txb = main.querySelector(".rv-txb");
    Object.defineProperty(txb, "clientHeight", { value: 300, configurable: true });
    img.dispatchEvent(new Event("load"));
    const layer = main.querySelector(".rv-layer");
    await vi.waitFor(() => expect(layer.style.transform).not.toBe(""));
    const scale = (t) => Number((t.match(/scale\(([\d.]+)\)/) || [0, 0])[1]);
    const beforeScale = scale(layer.style.transform);
    const beforeScroll = txb.scrollTop;
    imgbox.dispatchEvent(new WheelEvent("wheel", { deltaY: 240, bubbles: true, cancelable: true }));
    await vi.waitFor(() => expect(txb.scrollTop).not.toBe(beforeScroll));
    // the wheel PANNED (the scale unchanged — the fit left the room)
    expect(scale(layer.style.transform)).toBe(beforeScale);
  });
});

describe("wheelZoomOrPan — the degenerate view (the whole writing visible) zooms, the rest pans", () => {
  it("classifies the view against the writing's extent", async () => {
    const { wheelZoomOrPan } = await import("../../views/review.js");
    const layout = {
      lines: [{ box: [100, 2280, 500, 2323] }, { box: [100, 2365, 500, 2400] }, { box: [100, 2448, 500, 2495] }],
    };
    // the view shows the whole writing (the degenerate fit) -> zoom
    expect(wheelZoomOrPan({ width: 500, height: 240 }, layout)).toBe("zoom");
    // the view shows a slice -> pan
    expect(wheelZoomOrPan({ width: 500, height: 100 }, layout)).toBe("pan");
    // no layout (the layout-less pages: the band fit always leaves room) -> pan
    expect(wheelZoomOrPan({ width: 500, height: 300 }, null)).toBe("pan");
  });
});

describe("editing a line applies the correction", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => LONG_DOC("b8", 3) }));
  });
  afterEach(() => vi.unstubAllGlobals());

  it("a corrected line keeps the correction after the accept's re-render", async () => {
    // The accept stores the edit and re-renders; the render reconciles
    // the edits against the layout — and the exact-match rule
    // (`lineAtIdx.text === text`) only survives edits that EQUAL the
    // layout's line text (the mark-fine ticks). A correction differs from
    // the line, falls into the re-map branch, and gets orphaned — the
    // original text comes back. The correction must survive: the edit
    // records what it CHANGED FROM, and the reconcile matches that.
    const main = document.createElement("main");
    render(main, { arg: "b8", rest: ["review", "b8", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-line")).toBeTruthy());
    const line = main.querySelector('.rv-line[data-index="0"]');
    line.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    // select, then choose: the first click selects; the text edits from the
    // action bar's row panel
    await vi.waitFor(() => expect(main.textContent).toContain("Edit the text"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Edit the text").click();
    await vi.waitFor(() => expect(main.querySelector(".rv-wfi")).toBeTruthy());
    const input = main.querySelector(".rv-wfi");
    input.value = "my correction";
    input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await vi.waitFor(() => {
      const shown = main.querySelector('.rv-line[data-index="0"] .rv-lt');
      expect(shown?.textContent).toBe("my correction");
    });
    const edits = JSON.parse(localStorage.getItem("loft-review-edits") || "{}");
    expect(edits["b8"]?.["0"]?.["p1.jpg"]?.["0"]?.text ?? edits["b8"]?.["0"]?.["p1.jpg"]?.["0"]).toBe("my correction");
  });
});

describe("the row correction's pure half", () => {
  it("displayToOriginal is the exact inverse of the display frame", () => {
    // a display point (the reviewer's finger) maps back to the page point
    // the frame put there — under every rotation the viewer can be in
    for (const rotation of [0, 90, 180, 270]) {
      const f = displayFrame(rotation, 2544, 4642);
      const dx = f.a * 100 + f.c * 200 + f.ox;
      const dy = f.b * 100 + f.d * 200 + f.oy;
      expect(displayToOriginal(f, dx, dy)).toEqual({ x: 100, y: 200 });
    }
  });

  it("a stroke normalises to 0..1 page fractions; a tap is dropped", () => {
    const size = { w: 1000, h: 2000 };
    const line = rowAdjustmentLine(
      [
        { x: 100, y: 500 },
        { x: 600, y: 500 },
      ],
      size,
    );
    expect(line).toEqual([
      [0.1, 0.25],
      [0.6, 0.25],
    ]);
    expect(
      rowAdjustmentLine(
        [
          { x: 100, y: 500 },
          { x: 105, y: 502 },
        ],
        size,
      ),
    ).toBeNull(); // a tap, not a row
    expect(rowAdjustmentLine([{ x: 100, y: 500 }], size)).toBeNull();
  });

  it("the body carries only the line strokes, clamped to the page", () => {
    const size = { w: 100, h: 100 };
    const body = rowAdjustmentBody(
      [
        [
          { x: -10, y: 50 },
          { x: 200, y: 50 },
        ], // overshoots: clamped
        [{ x: 10, y: 10 }], // a tap
      ],
      size,
    );
    expect(body.lines).toEqual([
      [
        [0, 0.5],
        [1, 0.5],
      ],
    ]);
  });

  it("persisted adjustments come back as page-px strokes", () => {
    const strokes = strokesFromAdjustments(
      {
        lines: [
          [
            [0.1, 0.2],
            [0.5, 0.2],
          ],
        ],
      },
      { w: 1000, h: 2000 },
    );
    expect(strokes).toEqual([
      [
        { x: 100, y: 400 },
        { x: 500, y: 400 },
      ],
    ]);
    expect(strokesFromAdjustments(null, { w: 1000, h: 2000 })).toEqual([]);
  });

  it("a tap finds the drawn line it lands on, vertex or mid-segment", () => {
    // a long line is deletable along its whole length, not only at its
    // recorded points (the pinch that drew it recorded two)
    const strokes = [
      [
        { x: 100, y: 500 },
        { x: 600, y: 500 },
      ],
      [
        { x: 100, y: 700 },
        { x: 600, y: 700 },
      ],
    ];
    expect(strokeAt(strokes, { x: 350, y: 505 }, 20)).toBe(0); // mid-segment
    expect(strokeAt(strokes, { x: 600, y: 700 }, 20)).toBe(1); // a vertex
    expect(strokeAt(strokes, { x: 350, y: 600 }, 20)).toBeNull(); // between the lines
    expect(strokeAt([], { x: 350, y: 500 }, 20)).toBeNull();
  });
});

describe("a document whose pages have not all passed the row check", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("reviews the checked pages and approves them one at a time", async () => {
    // the transcript stage runs per page on checked rows; approval is per
    // page, so the checked page is approved now and the document completes
    // when its sibling has passed its check too
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        if (String(url).includes("/confirmations")) {
          return { ok: true, status: 200, json: async () => ({ ok: true }) };
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            batch_id: "b-half",
            label: "Half-checked",
            processing: {},
            documents: [
              {
                pages: ["a.jpg", "b.jpg"],
                texts: { "a.jpg": "checked page text", "b.jpg": "unchecked page text" },
                layouts: {},
                pages_ready: ["a.jpg"],
                ready: false,
                status: "draft",
              },
            ],
          }),
        };
      }),
    );
    const main = document.createElement("main");
    render(main, { arg: "b-half", rest: ["review", "b-half", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-page")).toBeTruthy());
    const img = main.querySelector(".rv-page");
    Object.defineProperty(img, "naturalWidth", { value: 100, configurable: true });
    Object.defineProperty(img, "naturalHeight", { value: 1500, configurable: true });
    img.dispatchEvent(new Event("load"));
    await vi.waitFor(() => expect(main.querySelector(".rv-waiting")).toBeTruthy());
    expect(main.querySelector(".rv-waiting").textContent).toContain("b.jpg");
    // only the checked page is in the review; the archive needs the
    // document's own facts before it can hold any page of it
    const title = main.querySelector(".rv-facts__title");
    title.value = "A letter";
    title.dispatchEvent(new Event("input", { bubbles: true }));
    typeDate(main, { year: "1915", month: "05", day: "02" });
    const confirm = main.querySelector(".rv-pane .rv-btn--primary");
    expect(confirm.textContent).toContain("Confirm");
    confirm.click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([url]) => String(url).includes("/approvals"))).toBe(true));
    const [, options] = fetch.mock.calls.find(([url]) => String(url).includes("/approvals"));
    const payload = JSON.parse(options.body);
    expect(payload.page).toBe("a.jpg");
    expect(payload.text).toBe("checked page text");
    // b.jpg has not passed its row check: a document confirmation now would
    // agree a document missing a page
    expect(fetch.mock.calls.some(([url]) => String(url).includes("/confirmations"))).toBe(false);
  });
});

describe("the review hub's portal sections", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("lists the pages waiting on a check, even when every document is confirmed", async () => {
    // a batch whose boundaries are all confirmed still has pages to check:
    // the rows item is the page's own queue (UR2)
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        status: 200,
        json: async () => ({
          batches: [
            {
              batch_id: "b7",
              label: "A pile",
              status: "review",
              boundaries: [{ status: "confirmed" }],
              pages_pending: ["p1.jpg", "p2.jpg"],
            },
          ],
        }),
      })),
    );
    const main = document.createElement("main");
    render(main, {}, { items: [], people: [], imports: [] });
    await vi.waitFor(() => expect(main.textContent).toContain("Check the rows"));
    expect(main.textContent).toContain("2 pages to check");
    expect(main.textContent).toContain("A pile");
  });

  it("lists the documents whose people and places wait, and opens the identification surface", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ batches: [] }) })),
    );
    const state = {
      items: [
        {
          id: "doc-1971-05-01",
          type: "document",
          title: "A letter from Fern",
          transcription: "Dear Fern,",
          people: [],
          places: [],
        },
      ],
      people: [],
      imports: [],
    };
    const main = document.createElement("main");
    render(main, {}, state);
    await vi.waitFor(() => expect(main.textContent).toContain("Identify people/places"));
    expect(main.textContent).toContain("A letter from Fern");
    expect(main.textContent).toContain("Read for people and places");
    const card = [...main.querySelectorAll(".rv-card")].find((node) => node.textContent.includes("A letter from Fern"));
    expect(card).toBeTruthy();
    card.click();
    expect(location.hash).toBe("#/identify/doc-1971-05-01");
  });
});

describe("confirming a document asks for its own facts (an item needs a title and a date)", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        if (String(url).includes("/confirmations")) {
          return { ok: true, status: 200, json: async () => ({ ok: true, item_id: "doc-1963-05-14" }) };
        }
        return { ok: true, status: 200, json: async () => LONG_DOC("b5", 2) };
      }),
    );
  });
  afterEach(() => vi.unstubAllGlobals());

  async function surface(main) {
    render(main, { arg: "b5", rest: ["review", "b5", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-line")).toBeTruthy());
    await vi.waitFor(() => expect(main.querySelector(".rv-facts")).toBeTruthy());
  }

  it("refuses to confirm without them, and says why — never an invented item", async () => {
    // focus needs a live document: the surface is attached, then removed
    const main = document.createElement("main");
    document.body.append(main);
    try {
      await surface(main);
      // the title field starts from the document's own first words — the
      // same string the top bar shows — so the reviewer confirms it rather
      // than retyping it
      expect(main.querySelector(".rv-facts__title").value).toBe("line number 0");
      main.querySelector(".rv-btn--primary").click();
      await vi.waitFor(() => expect(main.querySelector(".rv-facts").classList.contains("is-failed")).toBe(true));
      // the gate says what is MISSING (the date), not both facts, right
      // above the field that fixes it, and the cursor is already there
      expect(main.querySelector(".rv-gate").textContent).toContain("needs its date");
      expect(document.activeElement).toBe(main.querySelector(".rv-facts__year"));
      expect(fetch.mock.calls.some(([url]) => String(url).includes("/confirmations"))).toBe(false);

      // an empty title is named too, and both empty are named together
      const title = main.querySelector(".rv-facts__title");
      title.value = "";
      title.dispatchEvent(new Event("input", { bubbles: true }));
      await vi.waitFor(() => expect(main.querySelector(".rv-gate").textContent).toContain("needs its title and date"));
      main.querySelector(".rv-btn--primary").click();
      await vi.waitFor(() => expect(document.activeElement).toBe(main.querySelector(".rv-facts__title")));
    } finally {
      main.remove();
    }
  });

  it("takes a year the reviewer only knows as a year, and says how it will read", async () => {
    const main = document.createElement("main");
    await surface(main);
    typeDate(main, { year: "1963" });
    // the strip says back what the archive will show — the same label the
    // item page renders
    await vi.waitFor(() => expect(main.querySelector(".rv-facts__hint").textContent).toBe("1963"));
    main.querySelector(".rv-btn--primary").click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([url]) => String(url).includes("/approvals"))).toBe(true));
    const [, options] = fetch.mock.calls.find(([url]) => String(url).includes("/approvals"));
    const payload = JSON.parse(options.body);
    expect(payload.date).toBe("1963");
    expect(payload.date_precision).toBe("year");
  });

  it("takes a month chosen from a list — no hyphen, no number pad", async () => {
    const main = document.createElement("main");
    await surface(main);
    typeDate(main, { year: "1963", month: "05" });
    // the hint shows the archive's reading of the reviewer's words
    await vi.waitFor(() => expect(main.querySelector(".rv-facts__hint").textContent).toBe("May 1963"));
    main.querySelector(".rv-btn--primary").click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([url]) => String(url).includes("/approvals"))).toBe(true));
    const [, options] = fetch.mock.calls.find(([url]) => String(url).includes("/approvals"));
    const payload = JSON.parse(options.body);
    expect(payload.date).toBe("1963-05");
    expect(payload.date_precision).toBe("month");
  });

  it("records the reviewer's certainty — about a year is not a guess at a day", async () => {
    const main = document.createElement("main");
    await surface(main);
    typeDate(main, { year: "1963" });
    const certainty = main.querySelector(".rv-facts__certainty");
    certainty.value = "approx";
    certainty.dispatchEvent(new Event("change", { bubbles: true }));
    await vi.waitFor(() => expect(main.querySelector(".rv-facts__hint").textContent).toBe("circa 1963"));
    main.querySelector(".rv-btn--primary").click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([url]) => String(url).includes("/approvals"))).toBe(true));
    const [, options] = fetch.mock.calls.find(([url]) => String(url).includes("/approvals"));
    const payload = JSON.parse(options.body);
    expect(payload.date).toBe("1963");
    expect(payload.date_precision).toBe("approx");
  });

  it("names an impossible date and refuses to confirm it", async () => {
    const main = document.createElement("main");
    await surface(main);
    typeDate(main, { year: "2026", month: "02", day: "31" });
    await vi.waitFor(() =>
      expect(main.querySelector(".rv-facts__hint").textContent).toContain("that day does not exist"),
    );
    main.querySelector(".rv-btn--primary").click();
    // the entry is answered where it is made; the gate names the fact the
    // document still lacks
    await vi.waitFor(() => expect(main.querySelector(".rv-gate").textContent).toContain("needs its date"));
    expect(fetch.mock.calls.some(([url]) => String(url).includes("/approvals"))).toBe(false);
  });

  it("shows the document's facts on every page — a date typed on one page is not lost on another", async () => {
    const twoPages = {
      ...LONG_DOC("b7", 2),
      documents: [
        {
          ...LONG_DOC("b7", 2).documents[0],
          pages: ["p1.jpg", "p2.jpg"],
          texts: { "p1.jpg": "page one", "p2.jpg": "page two" },
          layouts: {},
        },
      ],
    };
    fetch.mockResolvedValue({ ok: true, status: 200, json: async () => twoPages });
    const main = document.createElement("main");
    render(main, { arg: "b7", rest: ["review", "b7", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-line")).not.toBeNull());
    // page 1 of 2 — not the document's last page — still carries the facts
    await vi.waitFor(() => expect(main.querySelector(".rv-facts__year")).not.toBeNull());
    typeDate(main, { year: "1963" });
    // on to page 2: the same document, the same date
    main.querySelector('[aria-label="Next page"]').click();
    await vi.waitFor(() => expect(main.querySelector(".rv-facts__year").value).toBe("1963"));
    main.querySelector('[aria-label="Previous page"]').click();
    await vi.waitFor(() => expect(main.querySelector(".rv-facts__year").value).toBe("1963"));
  });

  it("confirms the DOCUMENT with its facts, so a reopened document reads them back", async () => {
    const main = document.createElement("main");
    await surface(main);
    const title = main.querySelector(".rv-facts__title");
    title.value = "A letter to Maman";
    title.dispatchEvent(new Event("input", { bubbles: true }));
    typeDate(main, { year: "1963" });
    main.querySelector(".rv-btn--primary").click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([url]) => String(url).includes("/confirmations"))).toBe(true));
    const [, options] = fetch.mock.calls.find(([url]) => String(url).includes("/confirmations"));
    const payload = JSON.parse(options.body);
    // the boundary the document was reviewed as, and the facts the archive
    // will hold — what a reopened document renders instead of an empty strip
    expect(payload.status).toBe("confirmed");
    expect(payload.pages).toEqual(["p1.jpg"]);
    expect(payload.doc_index).toBe(1);
    expect(payload.title).toBe("A letter to Maman");
    expect(payload.date).toBe("1963");
    expect(payload.date_precision).toBe("year");
    expect(payload.text).toBeTruthy();
  });

  it("a confirmed document reads as the archive's copy, and the working copy is dropped", async () => {
    localStorage.clear();
    // the reviewer's working copy of this document
    saveEdits("b10", 0, { "p1.jpg": { 0: { text: "my correction", original: "page one" } } });
    fetch.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => {
        const doc = LONG_DOC("b10", 2).documents[0];
        return {
          batch_id: "b10",
          label: "Long pile",
          processing: {},
          documents: [
            {
              ...doc,
              status: "confirmed",
              item_id: "doc-1962",
              title: "A picture of life in Music College.",
              date: "1962",
              date_precision: "approx",
              text: "A picture of life in Music College.\nAgreed second line.",
            },
          ],
        };
      },
    });
    const main = document.createElement("main");
    render(main, { arg: "b10", rest: ["review", "b10", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-line")).not.toBeNull());
    // the archive's copy is the reading; nothing to edit or verify
    expect(main.textContent).toContain("Agreed second line.");
    expect(main.querySelector(".rv-ok")).toBeNull();
    expect(main.querySelector(".rv-wfi")).toBeNull();
    expect(main.textContent).toContain("agreed — the reading is the archive's own copy");
    // the facts are the archive's, read only
    expect(main.querySelector(".rv-facts__title")).toBeNull();
    expect(main.querySelector(".rv-facts").textContent).toContain("A picture of life in Music College.");
    expect(main.querySelector(".rv-facts").textContent).toContain("circa 1962");
    // and the working copy has been replaced, not kept beside it
    const edits = JSON.parse(localStorage.getItem("loft-review-edits") || "{}");
    expect(edits["b10"]?.["0"]?.["p1.jpg"]?.["0"]).toBeUndefined();
  });

  it("a reopened confirmed document shows the facts the archive kept", async () => {
    // the boundary now carries the confirmation; the local copy was cleared
    fetch.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => {
        const doc = LONG_DOC("b9", 2).documents[0];
        return {
          batch_id: "b9",
          label: "Long pile",
          processing: {},
          documents: [
            {
              ...doc,
              status: "confirmed",
              item_id: "doc-1962",
              title: "A picture of life in Music College.",
              date: "1962",
              date_precision: "approx",
              confirmed_at: "2026-12-12T13:35:03Z",
            },
          ],
        };
      },
    });
    const main = document.createElement("main");
    render(main, { arg: "b9", rest: ["review", "b9", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-facts__year")).not.toBeNull());
    expect(main.querySelector(".rv-facts__title").value).toBe("A picture of life in Music College.");
    expect(main.querySelector(".rv-facts__year").value).toBe("1962");
    expect(main.querySelector(".rv-facts__certainty").value).toBe("approx");
    expect(main.querySelector(".rv-facts__hint").textContent).toBe("circa 1962");
  });

  it("sends the title and the date with the confirmation", async () => {
    const main = document.createElement("main");
    await surface(main);
    const title = main.querySelector(".rv-facts__title");
    title.value = "A letter to Maman";
    title.dispatchEvent(new Event("input", { bubbles: true }));
    typeDate(main, { year: "1963", month: "05", day: "14" });
    main.querySelector(".rv-btn--primary").click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([url]) => String(url).includes("/approvals"))).toBe(true));
    const [, options] = fetch.mock.calls.find(([url]) => String(url).includes("/approvals"));
    const payload = JSON.parse(options.body);
    expect(payload.title).toBe("A letter to Maman");
    expect(payload.page).toBeTruthy();
    expect(payload.date).toBe("1963-05-14");
    expect(payload.date_precision).toBe("exact");
  });
});

describe("the document's facts survive a lost page and stay once agreed", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        if (String(url).includes("/confirmations")) {
          return { ok: true, status: 200, json: async () => ({ ok: true, item_id: "doc-1963-05-14" }) };
        }
        return { ok: true, status: 200, json: async () => LONG_DOC("b6", 1) };
      }),
    );
  });
  afterEach(() => vi.unstubAllGlobals());

  it("types them once, restores them on a reload, and keeps them when confirmed", async () => {
    const main = document.createElement("main");
    render(main, { arg: "b6", rest: ["review", "b6", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-facts")).toBeTruthy());
    const title = main.querySelector(".rv-facts__title");
    title.value = "A letter to Maman";
    title.dispatchEvent(new Event("input", { bubbles: true }));
    typeDate(main, { year: "1963", month: "05", day: "14" });

    // a lost page: the surface re-renders fresh, as a reload would
    const again = document.createElement("main");
    render(again, { arg: "b6", rest: ["review", "b6", "0", "0"] });
    await vi.waitFor(() => expect(again.querySelector(".rv-facts")).toBeTruthy());
    expect(again.querySelector(".rv-facts__title").value).toBe("A letter to Maman");
    expect(again.querySelector(".rv-facts__year").value).toBe("1963");
    expect(again.querySelector(".rv-facts__month").value).toBe("05");
    expect(again.querySelector(".rv-facts__day").value).toBe("14");

    again.querySelector(".rv-btn--primary").click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([url]) => String(url).includes("/approvals"))).toBe(true));
    // the working copy is NOT spent by confirming: the surface keeps drawing
    // what the reviewer agreed, and the archive holds a copy of it
    const stored = JSON.parse(localStorage.getItem("loft-review-docfacts") || "{}");
    expect(stored?.["b6"]?.["0"]?.title).toBe("A letter to Maman");
    expect(stored?.["b6"]?.["0"]?.date).toBe("1963-05-14");
  });
});

describe("the reading's regions — the reviewer's grouping of lines into pieces", () => {
  it("a page with no grouping is one piece per line", () => {
    expect(pageRegions(undefined, [0, 1, 2]).groups).toEqual([[0], [1], [2]]);
  });

  it("keeps the stored grouping, drops lines that vanished, and adds new ones", () => {
    const page = { groups: [[0, 1], [3], [9]] };
    // line 3 vanished from the re-read; line 4 is new
    expect(pageRegions(page, [0, 1, 4]).groups).toEqual([[0, 1], [4]]);
  });

  it("finds the piece that holds a line, and a lone line is its own piece", () => {
    const page = {
      groups: [
        [0, 1],
        [2, 3],
      ],
    };
    expect(pieceOf(page, 3)).toEqual([2, 3]);
    expect(pieceOf(page, 7)).toEqual([7]);
  });

  it("joins a piece with the one above or below it", () => {
    const page = { groups: [[0, 1], [2, 3], [4]] };
    expect(joinPieces(page, 2, "above").groups).toEqual([[0, 1, 2, 3], [4]]);
    expect(joinPieces(page, 2, "below").groups).toEqual([
      [0, 1],
      [2, 3, 4],
    ]);
    // no neighbour in that direction: the page is unchanged
    expect(joinPieces(page, 0, "above")).toBe(page);
    expect(joinPieces(page, 4, "below")).toBe(page);
  });

  it("splits a piece after a line", () => {
    const page = { groups: [[0, 1, 2, 3]] };
    expect(splitPiece(page, 1).groups).toEqual([
      [0, 1],
      [2, 3],
    ]);
    // splitting after the last line of a piece changes nothing
    expect(splitPiece(page, 3)).toBe(page);
    // a line in no piece has nothing to split
    expect(splitPiece(page, 9)).toBe(page);
  });

  it("keys a piece by its first line", () => {
    expect(regionKey([7, 8])).toBe("7");
  });
});

describe("the review surface's ticks and placements through the service", () => {
  const POINTING = {
    batch_id: "adopt-1",
    pages: ["p1.jpg"],
    texts: { "p1.jpg": "we played the Viols who\nmy dear" },
    layouts: {
      "p1.jpg": {
        page: "p1.jpg",
        width: 1200,
        height: 200,
        lines: [
          {
            index: 0,
            text: "we played the Viols who",
            box: [0, 0, 1200, 40],
            orientation: 0,
            box_source: "rows-adjusted",
            words: [],
            kind: "body",
          },
          {
            index: 1,
            text: "my dear",
            box: [1000, 50, 1100, 90],
            orientation: 0,
            box_source: "rows-adjusted",
            words: [],
            kind: "interjection",
            interjection: { target_row: 1, char_offset: 19, after: 4, state: "proposed" },
          },
        ],
      },
    },
  };

  /** A fetch that serves the drafts payload on GET and records every write
   *  POST so the test can read its URL and body. */
  function serviceFetch(doc) {
    const posts = [];
    const fetch = vi.fn(async (url, options = {}) => {
      const target = String(url);
      if (target.includes("/drafts")) {
        return { ok: true, status: 200, json: async () => ({ batch_id: "adopt-1", label: "Pile", documents: [doc] }) };
      }
      posts.push({ url: target, options });
      return { ok: true, status: 200, json: async () => ({ ok: true }) };
    });
    vi.stubGlobal("fetch", fetch);
    return { posts };
  }

  afterEach(() => vi.unstubAllGlobals());

  it("restores another device's ticks and placement from the draft payload", async () => {
    localStorage.clear();
    const unset = {
      ...POINTING,
      layouts: {
        "p1.jpg": {
          ...POINTING.layouts["p1.jpg"],
          lines: [
            POINTING.layouts["p1.jpg"].lines[0],
            {
              ...POINTING.layouts["p1.jpg"].lines[1],
              interjection: { target_row: 1, char_offset: null, after: null, state: "unset" },
            },
          ],
        },
      },
      ticks: { "p1.jpg": { 1: "checked" } },
      links: { "p1.jpg": [{ insertion_row: 2, target_row: 1, char_offset: 19, state: "proposed" }] },
    };
    serviceFetch({ ...unset, status: "review" });
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-int")).not.toBeNull());
    expect(main.querySelector('.rv-line[data-index="0"]').classList.contains("rv-line--verified")).toBe(true);
    expect(main.textContent).toContain("1 of 2 lines verified");
    expect(main.querySelector('.rv-line[data-index="0"]').textContent).toContain("my dear");
  });

  it("sends a tick change through the service as one request", async () => {
    localStorage.clear();
    const { posts } = serviceFetch({ ...POINTING, status: "review" });
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-ok")).toBeTruthy());
    main.querySelector('.rv-line[data-index="0"] > .rv-ok input').click();
    await vi.waitFor(() => expect(posts.length).toBe(1));
    expect(posts[0].url).toBe("/api/sync/batch/adopt-1/page/p1.jpg/ticks");
    expect(posts[0].options.method).toBe("POST");
    expect(JSON.parse(posts[0].options.body)).toEqual({ ticks: [{ ordinal: 1, checked: true }] });
    // unticking writes the empty list to the same endpoint
    main.querySelector('.rv-line[data-index="0"] > .rv-ok input').click();
    await vi.waitFor(() => expect(posts.length).toBe(2));
    expect(JSON.parse(posts[1].options.body)).toEqual({ ticks: [] });
  });

  it("sends a placement change through the service as one request", async () => {
    localStorage.clear();
    const { posts } = serviceFetch({ ...POINTING, status: "review" });
    const main = document.createElement("main");
    render(main, { name: "review", arg: "adopt-1", rest: ["review", "adopt-1", "0", "0"] });
    await vi.waitFor(() => expect(main.querySelector(".rv-int")).not.toBeNull());
    main.querySelector(".rv-int__text").dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(main.textContent).toContain("Move this phrase"));
    [...main.querySelectorAll(".rv-kindbtn")].find((b) => b.textContent === "Move this phrase").click();
    await vi.waitFor(() => expect(main.textContent).toContain("Tap where it belongs in the reading"));
    const textEl = main.querySelector('.rv-line[data-index="0"] .rv-lt--target');
    // jsdom has no caretPositionFromPoint: stub the caret at the end of the line
    textEl.getBoundingClientRect = () => ({ left: 0, top: 0, right: 100, bottom: 100, width: 100, height: 100 });
    const walker = document.createTreeWalker(textEl, NodeFilter.SHOW_TEXT);
    const last = [];
    while (walker.nextNode()) last.push(walker.currentNode);
    const node = last[last.length - 1];
    document.caretPositionFromPoint = () => ({ offsetNode: node, offset: node.textContent.length });
    textEl.dispatchEvent(new MouseEvent("click", { bubbles: true, clientX: 10, clientY: 10 }));
    await vi.waitFor(() => expect(posts.length).toBe(1));
    expect(posts[0].url).toBe("/api/sync/batch/adopt-1/page/p1.jpg/links");
    const body = JSON.parse(posts[0].options.body);
    expect(body.links).toHaveLength(1);
    expect(body.links[0].insertion_row).toBe(2);
    expect(body.links[0].target_row).toBe(1);
    expect(body.links[0].state).toBe("proposed");
    expect(typeof body.links[0].char_offset).toBe("number");
  });

  it("builds the wire records from the surface's maps and back", () => {
    expect(ticksRequest({ 0: "line one" })).toEqual({ ticks: [{ ordinal: 1, checked: true }] });
    const lines = POINTING.layouts["p1.jpg"].lines;
    expect(ticksFromServer({ 1: "checked", 2: "unchecked" }, lines, {})).toEqual({ 0: "we played the Viols who" });
    const links = [{ insertion_row: 2, target_row: 1, char_offset: 4, state: "proposed" }];
    const points = pointsFromServer(links, lines, {});
    expect(points[1].point).toEqual({ target_row: 1, char_offset: 4, state: "proposed" });
    expect(points[1].original).toBe("my dear");
    expect(points[1].target_original).toBe("we played the Viols who");
    expect(linksRequest(points)).toEqual({ links });
  });
});
