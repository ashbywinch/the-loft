import { describe, expect, it, afterEach, vi } from "vitest";
import { paintTints, render, rowsRect, strokeLength, tintPath, turnLines, turnStrokes } from "../../views/rows.js";
import { ROWS_ORIGIN_KEY } from "../../views/review.js";

/** One page's two tints, as the drafts payload carries them: the colour and
 *  the rectangles the pipeline draws (no formula is re-derived here). */
const TINTS = [
  {
    colour: [242, 92, 92, 55],
    rects: [
      { x0: 100, y0: 200, x1: 300, y1: 260 },
      { x0: 300, y0: 210, x1: 460, y1: 270 },
    ],
  },
  {
    colour: [92, 242, 92, 55],
    rects: [{ x0: 100, y0: 300, x1: 460, y1: 360 }],
  },
];

const DRAFTS = {
  batch_id: "b1",
  documents: [
    {
      pages: ["p1.jpg", "p2.jpg"],
      texts: { "p1.jpg": "one", "p2.jpg": "two" },
      layouts: {},
      tints: { "p1.jpg": TINTS },
      row_adjustments: {},
      adjusted_rows: {},
    },
  ],
};

function stubFetch(answer = DRAFTS) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url) => {
      if (String(url).includes("/row-adjustments")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ ok: true, rows: [], violations: [], tints: [TINTS[0]] }),
        };
      }
      return { ok: true, status: 200, json: async () => answer };
    }),
  );
}

async function openPage() {
  const main = document.createElement("main");
  render(main, { arg: "b1", rest: ["rows", "b1", "0", "0"] }, {});
  await vi.waitFor(() => expect(main.querySelector(".rv-page")).toBeTruthy());
  const img = main.querySelector(".rv-page");
  Object.defineProperty(img, "naturalWidth", { value: 600, configurable: true });
  Object.defineProperty(img, "naturalHeight", { value: 800, configurable: true });
  const box = main.querySelector(".rv-imgbox");
  Object.defineProperty(box, "clientWidth", { value: 390, configurable: true });
  Object.defineProperty(box, "clientHeight", { value: 700, configurable: true });
  img.dispatchEvent(new Event("load"));
  return { main, img, box };
}

describe("the row review's tints — the pipeline's records, painted", () => {
  it("paints one path per row, filled and faded by the record", () => {
    const group = document.createElementNS("http://www.w3.org/2000/svg", "g");
    paintTints(group, TINTS);
    const paths = Array.from(group.children);
    expect(paths).toHaveLength(2);
    expect(paths[0].getAttribute("fill")).toBe("rgb(242 92 92)");
    expect(Number(paths[0].getAttribute("fill-opacity"))).toBeCloseTo(55 / 255, 6);
    expect(paths[1].getAttribute("fill")).toBe("rgb(92 242 92)");
  });

  it("one row is ONE path: its rectangles are subpaths, so overlaps fill once", () => {
    const d = tintPath(TINTS[0].rects);
    expect(d).toBe("M100 200H300V260H100ZM300 210H460V270H300Z");
  });

  it("the fit rect is the writing's union, not the page", () => {
    expect(rowsRect(TINTS)).toEqual({ x: 100, y: 200, width: 360, height: 160 });
    expect(rowsRect([])).toBeNull();
  });

  it("a stroke's length tells a line from a tap", () => {
    expect(
      strokeLength([
        { x: 0, y: 0 },
        { x: 30, y: 0 },
      ]),
    ).toBe(30);
    expect(strokeLength([{ x: 0, y: 0 }])).toBe(0);
  });
});

describe("the row review screen", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("paints a loading state while the drafts are loading", async () => {
    let resolveFetch;
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise((resolve) => {
            resolveFetch = resolve;
          }),
      ),
    );
    const main = document.createElement("main");
    render(main, { arg: "b1", rest: ["rows", "b1", "0", "0"] }, {});
    expect(main.textContent).toContain("Loading the page");
    resolveFetch({ ok: true, status: 200, json: async () => DRAFTS });
    await vi.waitFor(() => expect(main.querySelector(".rv-page")).toBeTruthy());
  });

  it("the next-page jump respects every checked page, not just this one", async () => {
    stubFetch({
      ...DRAFTS,
      documents: [{ ...DRAFTS.documents[0], checked_pages: ["p2.jpg"] }],
    });
    const { main } = await openPage();
    main.querySelector(".rv-rowbar .rv-btn--primary").click();
    await vi.waitFor(() => expect(location.hash).toBe("#/review"));
  });

  it("paints the machine's rows before anything is drawn", async () => {
    stubFetch();
    const { main } = await openPage();
    const paths = main.querySelectorAll(".rv-tint path");
    expect(paths).toHaveLength(2);
    expect(main.querySelector(".rv-rowbar .rv-btn--primary").textContent).toBe("Rows are right");
    // the image toolbar's rotate acts: labelled, over the chrome (not the ink)
    const tools = main.querySelector(".rv-rowtools");
    expect(tools).not.toBeNull();
    const buttons = [...tools.querySelectorAll("button")];
    expect(buttons.map((b) => b.textContent)).toEqual(["Rotate left", "Rotate right"]);
  });

  it("a drawn line posts the whole normalised set and repaints the answer's tints", async () => {
    stubFetch();
    const { main, box } = await openPage();
    box.dispatchEvent(
      new PointerEvent("pointerdown", { pointerId: 1, clientX: 60, clientY: 300, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointermove", { pointerId: 1, clientX: 60, clientY: 320, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointermove", { pointerId: 1, clientX: 300, clientY: 320, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointerup", { pointerId: 1, clientX: 300, clientY: 320, pointerType: "touch" }),
    );
    await vi.waitFor(() => {
      const posted = fetch.mock.calls.find(([url]) => String(url).includes("/row-adjustments"));
      expect(posted).toBeTruthy();
    });
    const posted = fetch.mock.calls.find(([url]) => String(url).includes("/row-adjustments"));
    const body = JSON.parse(posted[1].body);
    expect(body.lines).toHaveLength(1);
    expect(body.lines[0].length).toBeGreaterThan(1);
    for (const [x, y] of body.lines[0]) {
      expect(x).toBeGreaterThanOrEqual(0);
      expect(x).toBeLessThanOrEqual(1);
      expect(y).toBeGreaterThanOrEqual(0);
      expect(y).toBeLessThanOrEqual(1);
    }
    // the answer's tints replace the painted rows
    await vi.waitFor(() => expect(main.querySelectorAll(".rv-tint path")).toHaveLength(1));
  });

  it("the finish records the page and opens the next page whose rows wait", async () => {
    stubFetch();
    const { main } = await openPage();
    main.querySelector(".rv-rowbar .rv-btn--primary").click();
    await vi.waitFor(() => expect(location.hash).toBe("#/rows/b1/0/1"));
    // nothing was drawn, so nothing was posted: the check is the record
    expect(fetch.mock.calls.some(([url]) => String(url).includes("/row-adjustments"))).toBe(false);
  });

  it("finishing from the transcript's Rows link returns to that batch, not the hub", async () => {
    const bothChecked = {
      ...DRAFTS,
      documents: [{ ...DRAFTS.documents[0], checked_pages: ["p1.jpg", "p2.jpg"] }],
    };
    stubFetch(bothChecked);
    sessionStorage.setItem(ROWS_ORIGIN_KEY, JSON.stringify({ batchId: "b1", docIndex: 0, pageIndex: 0 }));
    const { main } = await openPage();
    main.querySelector(".rv-rowbar .rv-btn--primary").click();
    await vi.waitFor(() => expect(location.hash).toBe("#/review/b1"));
    expect(sessionStorage.getItem(ROWS_ORIGIN_KEY)).toBeNull();
  });

  it("a tap on a drawn line removes it", async () => {
    stubFetch();
    const { main, box } = await openPage();
    // one finger, one short tap: no stroke, so the line it lands on goes
    const draw = (from, to) => {
      box.dispatchEvent(
        new PointerEvent("pointerdown", { pointerId: 1, clientX: from, clientY: 300, pointerType: "touch" }),
      );
      window.dispatchEvent(
        new PointerEvent("pointermove", { pointerId: 1, clientX: to, clientY: 300, pointerType: "touch" }),
      );
      window.dispatchEvent(
        new PointerEvent("pointerup", { pointerId: 1, clientX: to, clientY: 300, pointerType: "touch" }),
      );
    };
    draw(60, 300);
    await vi.waitFor(() => expect(main.querySelectorAll(".rv-stroke")).toHaveLength(1));
    draw(200, 200);
    await vi.waitFor(() => {
      const posted = fetch.mock.calls.filter(([url]) => String(url).includes("/row-adjustments"));
      expect(JSON.parse(posted.at(-1)[1].body).lines).toHaveLength(0);
    });
  });

  it("a failed turn leaves the drawn lines in the frame they were drawn", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        if (String(url).includes("/rotate")) {
          return { ok: false, status: 500, json: async () => ({ error: "no turn" }) };
        }
        if (String(url).includes("/row-adjustments")) {
          return {
            ok: true,
            status: 200,
            json: async () => ({ ok: true, rows: [], violations: [], tints: [TINTS[0]] }),
          };
        }
        return { ok: true, status: 200, json: async () => DRAFTS };
      }),
    );
    const { main, box } = await openPage();
    box.dispatchEvent(
      new PointerEvent("pointerdown", { pointerId: 1, clientX: 60, clientY: 300, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointermove", { pointerId: 1, clientX: 300, clientY: 300, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointerup", { pointerId: 1, clientX: 300, clientY: 300, pointerType: "touch" }),
    );
    await vi.waitFor(() =>
      expect(fetch.mock.calls.some(([url]) => String(url).includes("/row-adjustments"))).toBe(true),
    );
    const posts = () => fetch.mock.calls.filter(([url]) => String(url).includes("/row-adjustments")).length;
    const before = posts();
    [...main.querySelectorAll(".rv-rowtools button")].find((b) => b.textContent === "Rotate right").click();
    await vi.waitFor(() =>
      expect(main.querySelector(".rv-rowbar .rv-btn--primary").textContent).toContain("Could not turn"),
    );
    // the image never moved, so the turned lines were never posted
    expect(posts()).toBe(before);
  });

  it("turns the page and posts the drawn lines in the new frame", async () => {
    stubFetch();
    const { main, box } = await openPage();
    box.dispatchEvent(
      new PointerEvent("pointerdown", { pointerId: 1, clientX: 60, clientY: 300, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointermove", { pointerId: 1, clientX: 300, clientY: 300, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointerup", { pointerId: 1, clientX: 300, clientY: 300, pointerType: "touch" }),
    );
    await vi.waitFor(() =>
      expect(fetch.mock.calls.some(([url]) => String(url).includes("/row-adjustments"))).toBe(true),
    );
    const before = fetch.mock.calls.filter(([url]) => String(url).includes("/row-adjustments")).length;
    [...main.querySelectorAll(".rv-rowtools button")].find((b) => b.textContent === "Rotate right").click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([url]) => String(url).includes("/rotate"))).toBe(true));
    const rotate = fetch.mock.calls.find(([url]) => String(url).includes("/rotate"));
    expect(JSON.parse(rotate[1].body)).toEqual({ quarters: 1 });
    // the lines are posted again, turned into the rotated frame
    await vi.waitFor(() => {
      const posts = fetch.mock.calls.filter(([url]) => String(url).includes("/row-adjustments"));
      expect(posts.length).toBeGreaterThan(before);
    });
    const posts = fetch.mock.calls.filter(([url]) => String(url).includes("/row-adjustments"));
    const turned = JSON.parse(posts.at(-1)[1].body).lines;
    expect(turned).toHaveLength(1);
    for (const [x, y] of turned[0]) {
      expect(x).toBeGreaterThanOrEqual(0);
      expect(x).toBeLessThanOrEqual(1);
      expect(y).toBeGreaterThanOrEqual(0);
      expect(y).toBeLessThanOrEqual(1);
    }
  });
});

describe("the turn's pure half — the lines turn with the page", () => {
  it("a clockwise turn maps (x, y) -> (1 - y, x)", () => {
    expect(
      turnLines(
        [
          [
            [0.2, 0.3],
            [0.6, 0.3],
          ],
        ],
        1,
      ),
    ).toEqual([
      [
        [0.7, 0.2],
        [0.7, 0.6],
      ],
    ]);
  });

  it("an anticlockwise turn maps (x, y) -> (y, 1 - x)", () => {
    expect(
      turnLines(
        [
          [
            [0.2, 0.3],
            [0.6, 0.3],
          ],
        ],
        -1,
      ),
    ).toEqual([
      [
        [0.3, 0.8],
        [0.3, 0.4],
      ],
    ]);
  });

  it("the page px strokes turn with the page's own dimensions swapped", () => {
    expect(
      turnStrokes(
        [
          [
            { x: 10, y: 20 },
            { x: 30, y: 20 },
          ],
        ],
        { w: 100, h: 200 },
        1,
      ),
    ).toEqual([
      [
        { x: 180, y: 10 },
        { x: 180, y: 30 },
      ],
    ]);
  });
});

describe("the remote row review", () => {
  afterEach(() => vi.unstubAllGlobals());

  function pageBody(tints) {
    return {
      page: { page_id: "b1/p1.jpg", revision: 1, rotation: 0, ready: false },
      reading: {
        page: "p1.jpg",
        width: 600,
        height: 800,
        rotation: 0,
        revision: 1,
        lines: [{ index: 0, text: "one", box: [10, 20, 100, 60], orientation: 0 }],
      },
      rows: [{ ordinal: 1, text: "one" }],
      adjustment: null,
      checks: [],
      links: [],
      image_url: `/img/${"a".repeat(64)}`,
      tints,
    };
  }

  it("loads the page from the Worker resources and queues a correction without /api/sync", async () => {
    let corrected = false;
    const fetchMock = vi.fn(async (url, init = {}) => {
      const method = init.method || "GET";
      if (url === "/api/review") {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            counts: { document: 1 },
            batches: [{ batch_id: "b1", label: "First pile" }],
            documents: [{ document_id: "b1/doc-1", batch_id: "b1", doc_index: 1 }],
          }),
        };
      }
      if (url === "/api/batches/b1") {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            batch_id: "b1",
            label: "First pile",
            documents: [{ document_id: "b1/doc-1", batch_id: "b1", doc_index: 1, pages: ["p1.jpg"] }],
          }),
        };
      }
      if (url.startsWith("/api/pages/b1%2Fp1.jpg/correction") && method === "PUT") {
        corrected = true;
        return { ok: true, status: 202, json: async () => ({ operation: "op-1", status: "pending" }) };
      }
      if (url === "/api/pages/b1%2Fp1.jpg") {
        return { ok: true, status: 200, json: async () => pageBody(corrected ? [TINTS[1]] : TINTS) };
      }
      throw new Error(`unexpected ${method} ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    const main = document.createElement("main");
    render(main, { arg: "b1", rest: ["rows", "b1", "0", "0"] }, { remote: true, me: { person: "p-aria" } });
    await vi.waitFor(() => expect(main.querySelector(".rv-page")).toBeTruthy());
    expect(main.querySelector(".rv-page").getAttribute("src")).toBe(`/img/${"a".repeat(64)}`);
    expect(main.querySelectorAll(".rv-tint path")).toHaveLength(2);
    const img = main.querySelector(".rv-page");
    Object.defineProperty(img, "naturalWidth", { value: 600, configurable: true });
    Object.defineProperty(img, "naturalHeight", { value: 800, configurable: true });
    const box = main.querySelector(".rv-imgbox");
    Object.defineProperty(box, "clientWidth", { value: 390, configurable: true });
    Object.defineProperty(box, "clientHeight", { value: 700, configurable: true });
    img.dispatchEvent(new Event("load"));
    box.dispatchEvent(
      new PointerEvent("pointerdown", { pointerId: 1, clientX: 50, clientY: 200, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointermove", { pointerId: 1, clientX: 50, clientY: 240, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointermove", { pointerId: 1, clientX: 250, clientY: 240, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointerup", { pointerId: 1, clientX: 250, clientY: 240, pointerType: "touch" }),
    );
    await vi.waitFor(() => expect(corrected).toBe(true));
    const put = fetchMock.mock.calls.find(
      ([url, init]) => String(url).includes("/correction") && init?.method === "PUT",
    );
    expect(JSON.parse(put[1].body).lines).toHaveLength(1);
    expect(put[1].headers).toMatchObject({ "Idempotency-Key": expect.any(String), "If-Match": '"1"' });
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/api/sync"))).toBe(false);
    await vi.waitFor(() => expect(main.querySelectorAll(".rv-tint path")).toHaveLength(1));
  });
});

describe("the remote row review retries", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("reuses the idempotency key when the same correction is retried", async () => {
    let attempts = 0;
    const fetchMock = vi.fn(async (url, init = {}) => {
      const method = init.method || "GET";
      if (url === "/api/review") {
        return {
          ok: true,
          status: 200,
          json: async () => ({ counts: { document: 1 }, batches: [], documents: [] }),
        };
      }
      if (url === "/api/batches/b1") {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            batch_id: "b1",
            label: "First pile",
            documents: [{ document_id: "b1/doc-1", batch_id: "b1", doc_index: 1, pages: ["p1.jpg"] }],
          }),
        };
      }
      if (url.startsWith("/api/pages/b1%2Fp1.jpg/correction") && method === "PUT") {
        attempts += 1;
        if (attempts === 1) {
          return { ok: false, status: 503, json: async () => ({ detail: "the outbox is temporarily unavailable" }) };
        }
        return { ok: true, status: 202, json: async () => ({ operation: "op-1", status: "pending" }) };
      }
      if (url === "/api/pages/b1%2Fp1.jpg") {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            page: { page_id: "b1/p1.jpg", revision: 1, rotation: 0, ready: false },
            reading: { page: "p1.jpg", width: 600, height: 800, rotation: 0, revision: 1, lines: [] },
            rows: [],
            adjustment: null,
            checks: [],
            links: [],
            image_url: `/img/${"a".repeat(64)}`,
            tints: [TINTS[0]],
          }),
        };
      }
      throw new Error(`unexpected ${method} ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    const main = document.createElement("main");
    render(main, { arg: "b1", rest: ["rows", "b1", "0", "0"] }, { remote: true, me: { person: "p-aria" } });
    await vi.waitFor(() => expect(main.querySelector(".rv-page")).toBeTruthy());
    const img = main.querySelector(".rv-page");
    Object.defineProperty(img, "naturalWidth", { value: 600, configurable: true });
    Object.defineProperty(img, "naturalHeight", { value: 800, configurable: true });
    const box = main.querySelector(".rv-imgbox");
    Object.defineProperty(box, "clientWidth", { value: 390, configurable: true });
    Object.defineProperty(box, "clientHeight", { value: 700, configurable: true });
    img.dispatchEvent(new Event("load"));
    box.dispatchEvent(
      new PointerEvent("pointerdown", { pointerId: 1, clientX: 50, clientY: 200, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointermove", { pointerId: 1, clientX: 50, clientY: 240, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointermove", { pointerId: 1, clientX: 250, clientY: 240, pointerType: "touch" }),
    );
    window.dispatchEvent(
      new PointerEvent("pointerup", { pointerId: 1, clientX: 250, clientY: 240, pointerType: "touch" }),
    );
    await vi.waitFor(() => expect(attempts).toBe(1));
    await vi.waitFor(() =>
      expect(main.querySelector(".rv-rowbar .rv-btn--primary").textContent).toBe("Could not save — try again"),
    );
    main.querySelector(".rv-rowbar .rv-btn--primary").click();
    await vi.waitFor(() => expect(attempts).toBe(2));
    const posts = fetchMock.mock.calls.filter(
      ([url, init]) => String(url).includes("/correction") && init?.method === "PUT",
    );
    expect(posts[0][1].headers["Idempotency-Key"]).toBe(posts[1][1].headers["Idempotency-Key"]);
  });
});
