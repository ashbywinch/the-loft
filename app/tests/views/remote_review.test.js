import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render } from "../../views/review.js";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

async function flushAsync() {
  for (let count = 0; count < 10; count += 1) await Promise.resolve();
  await vi.advanceTimersByTimeAsync(0);
}

function reviewResponse(extra = {}) {
  return {
    release: "20261216T120000000000Z",
    published_at: "2026-12-16T12:00:00.000Z",
    counts: { import: 0, document: 1, memory: 0, integrity: 0 },
    claims: [{ claim_id: "c1", origin_kind: "document", origin_id: "b1/doc-1", state: "open" }],
    batches: [{ batch_id: "b1", label: "First pile", documents: ["b1/doc-1"] }],
    documents: [{ document_id: "b1/doc-1", batch_id: "b1", doc_index: 1, title: "A letter", status: "review" }],
    ...extra,
  };
}

function documentResponse(extra = {}) {
  const reading = {
    page: "p1.jpg",
    width: 600,
    height: 1600,
    rotation: 0,
    revision: 1,
    lines: [{ index: 0, text: "line one", box: [10, 20, 200, 60], orientation: 0, kind: "body" }],
  };
  return {
    document: {
      document_id: "b1/doc-1",
      batch_id: "b1",
      doc_index: 1,
      title: "A letter",
      status: "review",
      ...(extra.document || {}),
    },
    open_claim: extra.open_claim ?? { claim_id: "c1", state: "open" },
    pages: [
      {
        page: { page_id: "b1/p1.jpg", revision: 1, rotation: 0, ready: true },
        reading_state: { sha256: "reading-sha", corrected: "", rows: 1, words: 2 },
        reading,
        rows: [{ ordinal: 1, text: "line one", box: [10, 20, 200, 60], kind: "body", orientation: 0, revision: 1 }],
        adjustment: null,
        checks: [],
        links: [],
        image_url: `/img/${"a".repeat(64)}`,
      },
    ],
    claims: [extra.open_claim ?? { claim_id: "c1", state: "open" }],
    ...(extra.resource || {}),
  };
}

function response(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

describe("the remote review hub", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.useFakeTimers();
  });

  it("lists the open claims and marks the caller's pending changes", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        response(
          reviewResponse({
            counts: { import: 0, document: 2, memory: 0, integrity: 0 },
            batches: [
              {
                batch_id: "b1",
                label: "First pile",
                status: "review",
                pages: { "p1.jpg": "sha-1", "p2.jpg": "sha-2" },
                boundaries: [
                  { pages: ["p1.jpg"], status: null },
                  { pages: ["p2.jpg"], status: null },
                ],
                pages_pending: [],
                documents_ready: [0],
                documents_partial: [],
                documents: ["b1/doc-1"],
              },
            ],
            claims: [
              { claim_id: "c1", origin_kind: "document", origin_id: "b1/doc-1", state: "open" },
              { claim_id: "c2", origin_kind: "document", origin_id: "b1/doc-2", state: "open", pending: true },
            ],
            documents: [
              { document_id: "b1/doc-1", batch_id: "b1", doc_index: 1, title: "A letter", status: "review" },
              {
                document_id: "b1/doc-2",
                batch_id: "b1",
                doc_index: 2,
                title: "A reopened letter",
                status: "review",
                pending: [{ operation: "op-2", kind: "document.reopen" }],
              },
            ],
          }),
        ),
      ),
    );
    const main = document.createElement("main");
    render(main, { name: "review" }, { remote: true, me: { person: "p-aria" }, items: [], people: [] });
    await flushAsync();
    expect(main.textContent).toContain("First pile");
    expect(main.textContent).toContain("1 of 2 documents ready to review · 0 confirmed");
    expect(fetch).toHaveBeenCalledWith("/api/review", expect.anything());
    expect(main.textContent).toContain("A reopened letter");
    expect(main.textContent).toContain("Reopen pending — the review text arrives when the laptop is on.");
    expect(main.textContent).toContain("Review queue: 2 documents.");
    expect(main.querySelectorAll(".rv-card--button, button.rv-card").length).toBeGreaterThan(0);
  });

  it("shows row checks and before-row-check batches like the local review hub", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        response(
          reviewResponse({
            counts: { import: 0, document: 1, memory: 0, integrity: 0 },
            batches: [
              {
                batch_id: "rows",
                label: "Rows pile",
                status: "review",
                pages_pending: ["p1.jpg"],
                documents_ready: [],
                documents_partial: [],
                boundaries: [{ pages: ["p1.jpg"], greeting: null, signoff: null }],
                documents: [],
              },
              {
                batch_id: "ready",
                label: "Ready pile",
                status: "review",
                pages_pending: [],
                documents_ready: [0],
                documents_partial: [],
                boundaries: [{ pages: ["p1.jpg"], greeting: null, signoff: null }],
                documents: ["ready/doc-1"],
              },
              {
                batch_id: "gate",
                label: "Gate pile",
                status: "review",
                pages_pending: [],
                documents_ready: [],
                documents_partial: [],
                boundaries: [{ pages: ["p1.jpg"], greeting: null, signoff: null }],
                documents: [],
              },
            ],
            documents: [
              {
                document_id: "ready/doc-1",
                batch_id: "ready",
                doc_index: 1,
                title: "A letter",
                status: "review",
              },
            ],
          }),
        ),
      ),
    );
    const main = document.createElement("main");
    render(main, { name: "review" }, { remote: true, me: { person: "p-aria" }, items: [], people: [] });
    await flushAsync();
    expect(main.textContent).toContain("Check the rows — pages the machine has read");
    expect(main.textContent).toContain("Rows pile");
    expect(main.textContent).toContain("1 page to check");
    expect(main.textContent).toContain("Transcriptions — check the machine's reading of scanned pages");
    expect(main.textContent).toContain("Before the row check — pages not yet read as rows");
    expect(main.textContent).toContain("Gate pile");
  });

  it("shows a confirmed pending document under pending changes instead of open work", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        response(
          reviewResponse({
            counts: { import: 0, document: 0, memory: 0, integrity: 0 },
            claims: [],
            documents: [
              {
                document_id: "b1/doc-1",
                batch_id: "b1",
                doc_index: 1,
                title: "A letter",
                status: "confirmed",
                pending: [{ operation: "op-1", kind: "document.review", outcome: "confirmed" }],
              },
            ],
          }),
        ),
      ),
    );
    const main = document.createElement("main");
    render(main, { name: "review" }, { remote: true, me: { person: "p-aria" }, items: [], people: [] });
    await flushAsync();
    expect(main.textContent).toContain("Pending changes");
    expect(main.textContent).toContain("Confirmed — waiting for the laptop to apply it.");
    expect(main.textContent).not.toContain("Review queue:");
  });

  it("offers the sign-in gate when the remote review read is unauthorized", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => response({}, 401)),
    );
    const main = document.createElement("main");
    render(main, { name: "review" }, { remote: true, me: null, items: [], people: [] });
    await flushAsync();
    expect(main.querySelector(".gate")).toBeTruthy();
  });
});

describe("the remote review hub mirrors the local hub", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.useFakeTimers();
  });

  it("renders the same review hub as the local batches answer for the same batches", async () => {
    const batches = [
      {
        batch_id: "rows",
        label: "Rows pile",
        status: "review",
        pages: { "p1.jpg": "sha-1" },
        boundaries: [{ pages: ["p1.jpg"], status: null }],
        pages_pending: ["p1.jpg"],
        documents_ready: [],
        documents_partial: [],
        documents: [],
      },
      {
        batch_id: "ready",
        label: "Ready pile",
        status: "review",
        pages: { "p1.jpg": "sha-2" },
        boundaries: [{ pages: ["p1.jpg"], status: null }],
        pages_pending: [],
        documents_ready: [0],
        documents_partial: [],
        documents: ["ready/doc-1"],
      },
      {
        batch_id: "gate",
        label: "Gate pile",
        status: "review",
        pages: { "p1.jpg": "sha-3", "p2.jpg": "sha-4" },
        boundaries: [{ pages: ["p1.jpg", "p2.jpg"], status: null }],
        pages_pending: [],
        documents_ready: [],
        documents_partial: [],
        documents: [],
      },
    ];
    const counts = { import: 0, document: 1, memory: 0, integrity: 0 };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        if (url === "/api/sync/batches") return response({ batches });
        if (url === "/api/claims") return response({ counts, open: [] });
        if (url === "/api/review") {
          return response({
            release: "r1",
            published_at: "2026-12-19T00:00:00+00:00",
            counts,
            claims: [{ claim_id: "c1", origin_kind: "document", origin_id: "ready/doc-1", state: "open" }],
            batches,
            documents: [{ document_id: "ready/doc-1", batch_id: "ready", doc_index: 1, status: "review" }],
          });
        }
        throw new Error(`unexpected fetch ${url}`);
      }),
    );
    const local = document.createElement("main");
    render(local, { name: "review" }, { remote: false, items: [], people: [], imports: [], me: null });
    const remote = document.createElement("main");
    render(remote, { name: "review" }, { remote: true, items: [], people: [], imports: [], me: null });
    await flushAsync();
    expect(remote.innerHTML).toBe(local.innerHTML);
  });

  it("renders the import, identify and draft sections identically from the same state", async () => {
    const counts = { import: 1, document: 0, memory: 0, integrity: 0 };
    const state = () => ({
      items: [
        {
          id: "d1",
          type: "story",
          status: "draft",
          title: "A memory in progress",
          people: [],
          places: [],
          told_by: null,
        },
        {
          id: "doc-item",
          type: "document",
          status: "catalogued",
          title: "A letter to check",
          transcription: "Some words",
          people: [{ id: "p1", status: "proposed" }],
          places: [],
          identified: false,
        },
      ],
      people: [{ id: "p1", name: "Proposed Person", status: "proposed" }],
      places: [],
      imports: [{ id: "imp-1", title: "Imported papers", status: "pending" }],
      me: null,
      remote: undefined,
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        if (url === "/api/sync/batches") return response({ batches: [] });
        if (url === "/api/claims") return response({ counts, open: [] });
        if (url === "/api/review") {
          return response({
            release: "r1",
            published_at: "2026-12-19T00:00:00+00:00",
            counts,
            claims: [],
            batches: [],
            documents: [],
          });
        }
        throw new Error(`unexpected fetch ${url}`);
      }),
    );
    const localState = state();
    localState.remote = false;
    const remoteState = state();
    remoteState.remote = true;
    const local = document.createElement("main");
    render(local, { name: "review" }, localState);
    const remote = document.createElement("main");
    render(remote, { name: "review" }, remoteState);
    await flushAsync();
    expect(remote.innerHTML).toBe(local.innerHTML);
    expect(remote.textContent).toContain("Import sessions");
    expect(remote.textContent).toContain("Identify people/places");
    expect(remote.textContent).toContain("A memory in progress");
  });

  it("renders one transcription card per batch, not one per document", async () => {
    const ready = Array.from({ length: 22 }, (_, index) => index);
    const partial = [22, 23];
    const documents = Array.from({ length: 24 }, (_, index) => ({
      document_id: `printed/doc-${index + 1}`,
      batch_id: "printed",
      doc_index: index + 1,
      title: `Letter number ${index + 1}`,
      status: "review",
    }));
    const batches = [
      {
        batch_id: "printed",
        label: "Printed pile",
        status: "review",
        pages: Object.fromEntries(Array.from({ length: 24 }, (_, index) => [`p${index + 1}.jpg`, `sha-${index}`])),
        boundaries: Array.from({ length: 24 }, (_, index) => ({ pages: [`p${index + 1}.jpg`], status: null })),
        pages_pending: [],
        documents_ready: ready,
        documents_partial: partial,
        documents: documents.map((doc) => doc.document_id),
      },
      {
        batch_id: "strip",
        label: "Strip pile",
        status: "review",
        pages: { "s1.jpg": "sha-s1", "s2.jpg": "sha-s2" },
        boundaries: [{ pages: ["s1.jpg", "s2.jpg"], status: null }],
        pages_pending: [],
        documents_ready: [],
        documents_partial: [],
        documents: [],
      },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url) => {
        if (url === "/api/review") {
          return response({
            release: "r1",
            published_at: "2026-12-19T00:00:00+00:00",
            counts: { import: 0, document: 24, memory: 0, integrity: 0 },
            claims: documents.map((doc, index) => ({
              claim_id: `c${index + 1}`,
              origin_kind: "document",
              origin_id: doc.document_id,
              state: "open",
            })),
            batches,
            documents,
          });
        }
        throw new Error(`unexpected fetch ${url}`);
      }),
    );
    const main = document.createElement("main");
    render(main, { name: "review" }, { remote: true, me: null, items: [], people: [] });
    await flushAsync();
    expect(main.textContent).toContain("Printed pile");
    expect(main.textContent).toContain("22 of 24 documents ready to review · 2 partly checked · 0 confirmed");
    expect(main.textContent).toContain("Before the row check");
    expect(main.querySelectorAll(".rv-card").length).toBe(2);
    expect(main.textContent).not.toContain("Letter number 1");
  });
});

describe("the remote review surface", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.useFakeTimers();
  });

  it("queues a confirmation with Idempotency-Key and shows the pending state", async () => {
    const fetchMock = vi.fn(async (url, init = {}) => {
      if (url === "/api/review") return response(reviewResponse());
      if (url === "/api/batches/b1") {
        return response({
          batch_id: "b1",
          label: "First pile",
          documents: [{ document_id: "b1/doc-1", batch_id: "b1", doc_index: 1, status: "review" }],
        });
      }
      if (url === `/api/documents/${encodeURIComponent("b1/doc-1")}` && (init.method || "GET") === "GET") {
        return response(documentResponse());
      }
      if (url === `/api/documents/${encodeURIComponent("b1/doc-1")}/review` && init.method === "PUT") {
        return response({ operation: "op-confirm", status: "pending" }, 202);
      }
      throw new Error(`unexpected fetch ${init.method || "GET"} ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    const main = document.createElement("main");
    render(
      main,
      { name: "review", arg: "b1", rest: ["review", "b1", "0", "0"] },
      { remote: true, me: { person: "p-aria" }, items: [], people: [] },
    );
    await flushAsync();
    expect(main.querySelector(".rv-line")).not.toBeNull();
    expect(main.querySelector(".rv-page").getAttribute("src")).toBe(`/img/${"a".repeat(64)}`);
    const confirm = main.querySelector(".rv-foot__primary .rv-btn--primary");
    expect(confirm.disabled).toBe(false);
    confirm.click();
    await flushAsync();
    expect(main.textContent).toContain("Confirmed — pending until the laptop applies it.");
    const [, put] = fetchMock.mock.calls.find(
      ([url, init]) => url === `/api/documents/${encodeURIComponent("b1/doc-1")}/review` && init?.method === "PUT",
    );
    expect(put.headers["Idempotency-Key"]).toBeTruthy();
    expect(put.headers["Content-Type"]).toBe("application/json");
    expect(JSON.parse(put.body)).toEqual({ outcome: "confirmed" });
    cleanup();
  });

  it("shows the problem detail when a remote confirmation is refused", async () => {
    const fetchMock = vi.fn(async (url, init = {}) => {
      if (url === "/api/review") return response(reviewResponse());
      if (url === "/api/batches/b1") {
        return response({
          batch_id: "b1",
          label: "First pile",
          documents: [{ document_id: "b1/doc-1", batch_id: "b1", doc_index: 1, status: "review" }],
        });
      }
      if (url === `/api/documents/${encodeURIComponent("b1/doc-1")}`) return response(documentResponse());
      if (init.method === "PUT") {
        return response({ detail: "no such document" }, 404);
      }
      throw new Error(`unexpected fetch ${init.method || "GET"} ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      const main = document.createElement("main");
      render(
        main,
        { name: "review", arg: "b1", rest: ["review", "b1", "0", "0"] },
        { remote: true, me: { person: "p-aria" }, items: [], people: [] },
      );
      await flushAsync();
      expect(main.querySelector(".rv-line")).not.toBeNull();
      main.querySelector(".rv-foot__primary .rv-btn--primary").click();
      await flushAsync();
      expect(main.textContent).toContain("Could not save the review — no such document.");
      expect(consoleSpy).toHaveBeenCalled();
    } finally {
      consoleSpy.mockRestore();
    }
  });
});
