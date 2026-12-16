// @vitest-environment node
import { createHash } from "node:crypto";
import { afterEach, describe, expect, it } from "vitest";

import {
  call,
  completeLogin,
  cookieHeader,
  cookieValue,
  createHarness,
  invite,
  setCookies,
  startLogin,
  type Harness,
} from "./support";

const RELEASE = "20261216T120000000000Z";
const PUBLISHED_AT = "2026-12-16T12:00:00.000Z";
const OPEN_DOC = "b1/doc-1";
const CONFIRMED_DOC = "b1/doc-done";
const PAGE_SHA = "a".repeat(64);

let harness: Harness | null = null;

function setup(): Harness {
  harness = createHarness();
  return harness;
}

afterEach(() => {
  harness?.close();
  harness = null;
});

function manifestFor(files: Record<string, unknown>): string {
  const entries: Record<string, { sha256: string; size: number }> = {};
  for (const [path, value] of Object.entries(files)) {
    const body = typeof value === "string" ? value : JSON.stringify(value);
    entries[path] = { sha256: createHash("sha256").update(body).digest("hex"), size: Buffer.byteLength(body) };
  }
  return JSON.stringify({
    schema: 1,
    release: RELEASE,
    seq: 42,
    published_at: PUBLISHED_AT,
    files: entries,
    content: [],
  });
}

function seedRelease(test: Harness): void {
  const openClaim = {
    claim_id: "c1",
    origin_kind: "document",
    origin_id: OPEN_DOC,
    subject_kind: "document",
    subject_id: OPEN_DOC,
    phase: "disposition",
    state: "open",
    evidence_sha: "",
  };
  const files: Record<string, unknown> = {
    "batches.json": {
      batches: [
        {
          batch_id: "b1",
          label: "First pile",
          status: "review",
          pages: {
            "p1.jpg": {
              scan: { scan_id: "b1/p1.jpg", batch_id: "b1", page_id: "b1/p1.jpg", sha256: "scan-1" },
              page: {
                page_id: "b1/p1.jpg",
                image_asset_id: "b1/p1.jpg",
                sha256: "scan-1",
                revision: 1,
                rotation: 0,
                category: "writing",
                status: "rows_pending",
              },
              document_id: OPEN_DOC,
            },
          },
          documents: [
            {
              document_id: OPEN_DOC,
              batch_id: "b1",
              doc_index: 1,
              title: "A letter",
              status: "review",
              pages: ["p1.jpg"],
            },
            {
              document_id: CONFIRMED_DOC,
              batch_id: "b1",
              doc_index: 2,
              title: "Done letter",
              status: "confirmed",
              pages: ["p2.jpg"],
            },
          ],
        },
      ],
    },
    "review/index.json": {
      claims: [openClaim],
      batches: [{ batch_id: "b1", label: "First pile", documents: [OPEN_DOC] }],
      documents: [{ document_id: OPEN_DOC, batch_id: "b1", doc_index: 1, title: "A letter", status: "review" }],
    },
    [`review/${OPEN_DOC}.json`]: {
      document: {
        document_id: OPEN_DOC,
        item_id: "item-1",
        batch_id: "b1",
        doc_index: 1,
        title: "A letter",
        status: "review",
      },
      pages: [
        {
          page: { page_id: "b1/p1.jpg", revision: 1, rotation: 0 },
          reading_state: { sha256: "reading-sha", corrected: "", rows: 1, words: 2 },
          reading: { page: "p1.jpg", width: 600, height: 1600, rotation: 0, revision: 1, lines: [] },
          rows: [{ ordinal: 1, text: "line one", box: null, kind: "body", orientation: 0, revision: 1 }],
          adjustment: null,
          checks: [],
          links: [],
        },
      ],
      claims: [openClaim],
    },
    "media.json": {
      pages: { "b1/p1.jpg": { sha256: PAGE_SHA, content_type: "image/webp" } },
      assets: {},
      media: {},
    },
  };
  for (const [path, value] of Object.entries(files)) {
    test.bucket.seed(`releases/${RELEASE}/${path}`, JSON.stringify(value));
  }
  test.bucket.seed(`releases/${RELEASE}/manifest.json`, manifestFor(files));
}

async function signedIn(
  test: Harness,
  email: string,
  accountId: string,
  personId: string | null = null,
): Promise<string> {
  const invited = await invite(test, email, { account_id: accountId });
  expect(invited.status).toBe(201);
  const callback = await completeLogin(test, await startLogin(test), {
    email,
    sub: `google-${accountId}`,
  });
  expect(callback.status).toBe(302);
  const session = cookieValue(setCookies(callback), "session");
  expect(session).toBeTruthy();
  if (personId) {
    const linked = await call(test.app, `/internal/accounts/${accountId}/person`, {
      bearer: "service-token",
      json: { person_id: personId },
    });
    expect(linked.status).toBe(200);
  }
  return cookieHeader("session", session!);
}

function write(
  test: Harness,
  session: string,
  path: string,
  options: { method?: string; json?: unknown; key: string },
): Promise<Response> {
  return call(test.app, path, {
    method: options.method ?? "PUT",
    cookie: session,
    headers: { "Idempotency-Key": options.key },
    ...(options.json !== undefined ? { json: options.json } : {}),
  });
}

describe("the remote review round trip", () => {
  it("serves open claims, overlays a pending confirmation and reopen for the author only", async () => {
    const test = setup();
    seedRelease(test);
    const aria = await signedIn(test, "aria@example.com", "acct-aria", "p-aria");
    const other = await signedIn(test, "other@example.com", "acct-other", "p-other");

    const queue = await call(test.app, "/api/review", { cookie: aria });
    expect(queue.status).toBe(200);
    expect(await queue.json()).toMatchObject({
      release: RELEASE,
      published_at: PUBLISHED_AT,
      counts: { import: 0, document: 1, memory: 0, integrity: 0 },
      claims: [{ claim_id: "c1", state: "open" }],
      documents: [{ document_id: OPEN_DOC, batch_id: "b1", doc_index: 1, status: "review" }],
      batches: [{ batch_id: "b1", label: "First pile", documents: [OPEN_DOC] }],
    });

    const open = await call(test.app, `/api/documents/${encodeURIComponent(OPEN_DOC)}`, { cookie: aria });
    expect(await open.json()).toMatchObject({
      document: { document_id: OPEN_DOC, status: "review" },
      open_claim: { claim_id: "c1", state: "open" },
      pages: [{ image_url: `/img/${PAGE_SHA}` }],
    });

    const confirmed = await write(test, aria, `/api/documents/${encodeURIComponent(OPEN_DOC)}/review`, {
      key: "k-confirm",
      json: { outcome: "confirmed" },
    });
    expect(confirmed.status).toBe(202);
    const confirmedBody = (await confirmed.json()) as { operation: string; status: string };
    expect(confirmedBody.status).toBe("pending");

    const pendingQueue = await call(test.app, "/api/review", { cookie: aria });
    expect(await pendingQueue.json()).toMatchObject({
      counts: { document: 0 },
      claims: [],
      documents: [
        {
          document_id: OPEN_DOC,
          status: "confirmed",
          pending: [{ operation: confirmedBody.operation, kind: "document.review", outcome: "confirmed" }],
        },
      ],
    });
    const pendingDoc = await call(test.app, `/api/documents/${encodeURIComponent(OPEN_DOC)}`, { cookie: aria });
    expect(await pendingDoc.json()).toMatchObject({
      document: {
        document_id: OPEN_DOC,
        status: "confirmed",
        pending: [{ operation: confirmedBody.operation, kind: "document.review", outcome: "confirmed" }],
      },
      claims: [],
      open_claim: null,
    });

    const otherQueue = await call(test.app, "/api/review", { cookie: other });
    expect(await otherQueue.json()).toMatchObject({
      counts: { document: 1 },
      claims: [{ claim_id: "c1", state: "open" }],
      documents: [{ document_id: OPEN_DOC, status: "review" }],
    });
    const otherDoc = await call(test.app, `/api/documents/${encodeURIComponent(OPEN_DOC)}`, { cookie: other });
    const otherBody = (await otherDoc.json()) as { document: Record<string, unknown>; open_claim: unknown };
    expect(otherBody.document).toMatchObject({ document_id: OPEN_DOC, status: "review" });
    expect(otherBody.document.pending).toBeUndefined();
    expect(otherBody.open_claim).toMatchObject({ claim_id: "c1", state: "open" });

    const reopened = await write(test, aria, `/api/documents/${encodeURIComponent(CONFIRMED_DOC)}/review`, {
      method: "DELETE",
      key: "k-reopen",
    });
    expect(reopened.status).toBe(202);
    const reopenedBody = (await reopened.json()) as { operation: string; status: string };
    const reopenedDoc = await call(test.app, `/api/documents/${encodeURIComponent(CONFIRMED_DOC)}`, { cookie: aria });
    expect(await reopenedDoc.json()).toMatchObject({
      document: {
        document_id: CONFIRMED_DOC,
        status: "review",
        pending: [{ operation: reopenedBody.operation, kind: "document.reopen" }],
      },
      open_claim: {
        claim_id: `pending-${reopenedBody.operation}`,
        origin_id: CONFIRMED_DOC,
        state: "open",
        pending: true,
      },
    });
    const reopenedQueue = await call(test.app, "/api/review", { cookie: aria });
    const reopenedBodyQueue = (await reopenedQueue.json()) as {
      counts: { document: number };
      claims: Array<{ claim_id: string; origin_id: string; pending?: boolean }>;
      documents: Array<{ document_id: string; status: string; pending?: unknown[] }>;
    };
    expect(reopenedBodyQueue.counts.document).toBe(1);
    expect(reopenedBodyQueue.claims.map((claim) => [claim.claim_id, claim.origin_id, claim.pending])).toEqual([
      [`pending-${reopenedBody.operation}`, CONFIRMED_DOC, true],
    ]);
    expect(reopenedBodyQueue.documents.find((doc) => doc.document_id === CONFIRMED_DOC)).toMatchObject({
      status: "review",
      pending: [{ operation: reopenedBody.operation, kind: "document.reopen" }],
    });

    const otherReopen = await call(test.app, `/api/documents/${encodeURIComponent(CONFIRMED_DOC)}`, { cookie: other });
    const otherReopenBody = (await otherReopen.json()) as { document: Record<string, unknown>; open_claim: unknown };
    expect(otherReopenBody.document).toMatchObject({ document_id: CONFIRMED_DOC, status: "confirmed" });
    expect(otherReopenBody.document.pending).toBeUndefined();
    expect(otherReopenBody.open_claim).toBeNull();
  });

  it("fails the review read loudly for a corrupt pending review outcome", async () => {
    const test = setup();
    seedRelease(test);
    const session = await signedIn(test, "aria@example.com", "acct-aria", "p-aria");
    await test.db
      .prepare(
        "INSERT INTO commands (command_id, actor_account_id, kind, target_kind, target_id, payload_json, " +
          "idempotency_key, outcome, received_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
      )
      .bind(
        "cmd-bad-review",
        "acct-aria",
        "document.review",
        "document",
        OPEN_DOC,
        JSON.stringify({ outcome: "maybe" }),
        "key-bad-review",
        "2026-12-16T12:00:00.000Z",
      )
      .run();
    const response = await call(test.app, "/api/review", { cookie: session });
    expect(response.status).toBe(502);
    expect(response.headers.get("content-type")).toContain("application/problem+json");
    expect(test.logger.errors.some((line) => line.includes("cmd-bad-review"))).toBe(true);
  });
});
