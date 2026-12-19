import { describe, expect, it } from "vitest";
import {
  adaptRemoteDocument,
  loadRemoteBatch,
  loadRemoteReview,
  newReviewKey,
  pendingClosed,
  pendingLabel,
  queueDocumentReopen,
  queueDocumentReview,
  queuePageReread,
} from "../remote_review.js";

const DOC_ID = "b1/doc-1";

function resource(extra = {}) {
  return {
    document: {
      document_id: DOC_ID,
      batch_id: "b1",
      doc_index: 1,
      title: "A letter",
      status: "review",
      date: "1960",
      date_precision: "year",
      greeting: "Dear Mum",
      signoff: "Love",
      ...(extra.document || {}),
    },
    open_claim: extra.open_claim ?? { claim_id: "c1", state: "open" },
    pages: extra.pages ?? [
      {
        page: { page_id: "b1/p1.jpg", revision: 1, ready: true },
        reading: {
          page: "p1.jpg",
          width: 600,
          height: 1600,
          rotation: 0,
          revision: 1,
          lines: [
            { index: 0, text: "line one", box: [0, 0, 10, 10], orientation: 0 },
            { index: 1, text: "line two", box: null, orientation: 90 },
          ],
        },
        rows: [{ ordinal: 1, text: "line one" }],
        adjustment: { sha256: "adj-sha", drawn: { lines: [[[0.1, 0.2]]] } },
        checks: [
          { ordinal: 1, reviewer_person_id: "p-aria", state: "checked" },
          { ordinal: 2, reviewer_person_id: "p-other", state: "checked" },
        ],
        links: [{ insertion_row: 1, target_row: 2, char_offset: 3, state: "proposed" }],
        image_url: `/img/${"a".repeat(64)}`,
      },
    ],
    ...(extra.resource || {}),
  };
}

describe("the remote review's wire adapter", () => {
  it("adapts a document resource into the review surface's drafts shape", () => {
    const doc = adaptRemoteDocument(resource(), "b1", "p-aria");
    expect(doc).toMatchObject({
      batch_id: "b1",
      document_id: DOC_ID,
      doc_index: 1,
      title: "A letter",
      status: "review",
      greeting: "Dear Mum",
      signoff: "Love",
      date: "1960",
      date_precision: "year",
      pages: ["p1.jpg"],
      texts: { "p1.jpg": "line one\nline two" },
      layouts: {
        "p1.jpg": {
          page: "p1.jpg",
          width: 600,
          height: 1600,
          revision: 1,
          lines: [
            { index: 0, text: "line one" },
            { index: 1, text: "line two" },
          ],
        },
      },
      orientations: { "p1.jpg": [0, 90] },
      row_adjustments: { "p1.jpg": { lines: [[[0.1, 0.2]]] } },
      ticks: { "p1.jpg": { 1: "checked" } },
      links: { "p1.jpg": [{ insertion_row: 1, target_row: 2, char_offset: 3, state: "proposed" }] },
      imageUrls: { "p1.jpg": `/img/${"a".repeat(64)}` },
      pages_ready: ["p1.jpg"],
      ready: true,
    });
    expect(doc.open_claim).toEqual({ claim_id: "c1", state: "open" });
  });

  it("marks only the pages past the row check as ready", () => {
    const doc = adaptRemoteDocument(
      resource({
        pages: [
          {
            page: { page_id: "b1/p1.jpg", revision: 1, rotation: 0, status: "rows_pending", ready: false },
            reading: {
              page: "p1.jpg",
              width: 600,
              height: 1600,
              rotation: 0,
              revision: 1,
              lines: [{ index: 0, text: "not checked", box: [0, 0, 10, 10], orientation: 0 }],
            },
            rows: [{ ordinal: 1, text: "not checked" }],
            adjustment: null,
            checks: [],
            links: [],
          },
          {
            page: { page_id: "b1/p2.jpg", revision: 1, rotation: 0, status: "transcripts_proposed", ready: true },
            reading: {
              page: "p2.jpg",
              width: 600,
              height: 1600,
              rotation: 0,
              revision: 1,
              lines: [{ index: 0, text: "ready line", box: [0, 0, 10, 10], orientation: 0 }],
            },
            rows: [{ ordinal: 1, text: "ready line" }],
            adjustment: null,
            checks: [],
            links: [],
          },
        ],
      }),
      "b1",
      "p-aria",
    );
    expect(doc.pages_ready).toEqual(["p2.jpg"]);
    expect(doc.ready).toBe(false);
  });

  it("keeps a reopened document reviewable and exposes the pending command", () => {
    const pending = resource({
      document: {
        status: "confirmed",
        pending: [{ operation: "op-1", kind: "document.review", outcome: "confirmed" }],
      },
    });
    const doc = adaptRemoteDocument(pending, "b1", "p-aria");
    expect(doc.status).toBe("review");
    expect(pendingClosed(doc)).toBe(true);
    expect(pendingLabel(doc)).toBe("Confirmed — waiting for the laptop to apply it.");
  });

  it("labels a pending reopen and a deferred review", () => {
    expect(pendingLabel({ pending: [{ operation: "op-2", kind: "document.reopen" }] })).toBe(
      "Reopen pending — the review text arrives when the laptop is on.",
    );
    expect(pendingLabel({ pending: [{ operation: "op-3", kind: "document.review", outcome: "deferred" }] })).toBe(
      "Deferred — waiting for the laptop to apply it.",
    );
    expect(pendingClosed({ pending: [{ operation: "op-3", kind: "document.review", outcome: "deferred" }] })).toBe(
      true,
    );
  });

  it("loads the open claims, their documents and the batch's open drafts", async () => {
    const calls = [];
    const fetchImpl = async (url) => {
      calls.push(url);
      if (url === "/api/review") {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            counts: { document: 1 },
            claims: [{ claim_id: "c1" }],
            batches: [{ batch_id: "b1", label: "First pile", documents: [DOC_ID] }],
            documents: [
              { document_id: DOC_ID, batch_id: "b1", doc_index: 1, status: "review" },
              {
                document_id: "b1/doc-pending",
                batch_id: "b1",
                doc_index: 2,
                status: "confirmed",
                pending: [{ operation: "op-1", kind: "document.review", outcome: "confirmed" }],
              },
            ],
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
            documents: [
              { document_id: DOC_ID, batch_id: "b1", doc_index: 1, status: "review" },
              { document_id: "b1/doc-pending", batch_id: "b1", doc_index: 2, status: "confirmed" },
            ],
          }),
        };
      }
      if (url === `/api/documents/${encodeURIComponent(DOC_ID)}`) {
        return { ok: true, status: 200, json: async () => resource() };
      }
      throw new Error(`unexpected ${url}`);
    };
    const loaded = await loadRemoteReview(fetchImpl);
    expect(loaded.review.counts.document).toBe(1);
    const batch = await loadRemoteBatch("b1", "p-aria", fetchImpl);
    expect(batch.batch).toMatchObject({
      batch_id: "b1",
      label: "First pile",
      remote: true,
      processing: {},
    });
    expect(batch.batch.documents.map((doc) => doc.document_id)).toEqual([DOC_ID]);
    expect(calls).toContain("/api/review");
  });

  it("reports a signed-out review read and a missing release loudly", async () => {
    expect(await loadRemoteReview(async () => ({ status: 401, ok: false }))).toEqual({ unauthorized: true });
    await expect(
      loadRemoteReview(async () => ({
        ok: false,
        status: 502,
        json: async () => ({ detail: "the read-model release could not be read" }),
      })),
    ).rejects.toThrow("the read-model release could not be read");
  });
});

describe("the remote review's outbox writes", () => {
  it("queues a confirmation with one Idempotency-Key and accepts the operation", async () => {
    const calls = [];
    const fetchImpl = async (url, init) => {
      calls.push([url, init]);
      return {
        ok: true,
        status: 202,
        json: async () => ({ operation: "op-1", status: "pending" }),
      };
    };
    const result = await queueDocumentReview(DOC_ID, "confirmed", "key-1", fetchImpl);
    expect(result).toEqual({
      ok: true,
      operation: "op-1",
      status: "pending",
      body: { operation: "op-1", status: "pending" },
    });
    expect(calls).toHaveLength(1);
    expect(calls[0][0]).toBe(`/api/documents/${encodeURIComponent(DOC_ID)}/review`);
    expect(calls[0][1]).toMatchObject({
      method: "PUT",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "Idempotency-Key": "key-1",
      },
    });
    expect(JSON.parse(calls[0][1].body)).toEqual({ outcome: "confirmed" });
  });

  it("queues a reopen with DELETE and returns the problem detail on a refusal", async () => {
    const calls = [];
    const skipped = await queueDocumentReopen(DOC_ID, "key-2", async (url, init) => {
      calls.push([url, init]);
      return { ok: true, status: 202, json: async () => ({ operation: "op-2", status: "pending" }) };
    });
    expect(skipped).toMatchObject({ ok: true, operation: "op-2" });
    expect(calls[0][1]).toMatchObject({ method: "DELETE" });
    expect(calls[0][1]).toMatchObject({ headers: { "Idempotency-Key": "key-2" } });
    expect(calls[0][1].body).toBeUndefined();

    const refused = await queueDocumentReview(DOC_ID, "confirmed", "key-3", async () => ({
      ok: false,
      status: 404,
      json: async () => ({ detail: "no such document" }),
    }));
    expect(refused).toEqual({ ok: false, status: 404, detail: "no such document" });
  });

  it("queues a page re-read with the drawn lines, revision and one Idempotency-Key", async () => {
    const calls = [];
    const lines = [
      [
        [0.1, 0.2],
        [0.9, 0.2],
      ],
    ];
    const fetchImpl = async (url, init) => {
      calls.push([url, init]);
      return {
        ok: true,
        status: 202,
        json: async () => ({ operation: "op-reread", status: "pending" }),
      };
    };
    const result = await queuePageReread("b1/p1.jpg", lines, 3, "key-reread", fetchImpl);
    expect(result).toEqual({
      ok: true,
      operation: "op-reread",
      status: "pending",
      body: { operation: "op-reread", status: "pending" },
    });
    expect(calls).toHaveLength(1);
    expect(calls[0][0]).toBe("/api/pages/b1%2Fp1.jpg/reread-requests");
    expect(calls[0][1]).toMatchObject({
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "Idempotency-Key": "key-reread",
        "If-Match": '"3"',
      },
    });
    expect(JSON.parse(calls[0][1].body)).toEqual({ lines });

    expect(
      await queuePageReread("b1/p1.jpg", lines, 3, "key-reread", async () => ({ status: 401, ok: false })),
    ).toEqual({ unauthorized: true });
    const refused = await queuePageReread("b1/p1.jpg", lines, 3, "key-reread", async () => ({
      ok: false,
      status: 412,
      json: async () => ({ detail: "the published version is 4, not 3" }),
    }));
    expect(refused).toEqual({
      ok: false,
      status: 412,
      detail: "the published version is 4, not 3",
    });
  });

  it("makes a fresh idempotency key for each press", () => {
    expect(newReviewKey()).toBeTruthy();
    expect(newReviewKey()).not.toBe(newReviewKey());
  });
});
