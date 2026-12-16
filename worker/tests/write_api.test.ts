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
const PAGE_PATH = "/api/pages/b1%2Fp1.jpg";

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
  const files: Record<string, unknown> = {
    "index.json": {
      generated: "2026-12-16",
      items: [
        {
          id: "letter-1",
          type: "letter",
          title: "First letter",
          date: "1960",
          date_precision: "year",
          status: "catalogued",
          people: [{ id: "p-other", status: "proposed" }],
          places: [],
          orgs: [],
          themes: [],
          assets: [],
        },
      ],
    },
    "transcripts.json": { "letter-1": "Hello world" },
    "people.json": { people: [{ id: "p-other", name: "Other Barlow" }], relationships: [] },
    "places.json": { places: [] },
    "themes.json": { themes: [] },
    "search.json": { documents: [] },
    "continuity.json": { missed_nights: 0, threshold_nights: 1, last_verified_export_at: null },
    "batches.json": {
      batches: [
        {
          batch_id: "b1",
          label: "First pile",
          status: "review",
          arrived_at: "2026-12-15T11:00:00+00:00",
          pages: {
            "p1.jpg": {
              scan: { scan_id: "b1/p1.jpg", batch_id: "b1", page_id: "b1/p1.jpg", sha256: "sha-page-1" },
              page: {
                page_id: "b1/p1.jpg",
                image_asset_id: "b1/p1.jpg",
                sha256: "sha-page-1",
                revision: 1,
                rotation: 0,
                category: "writing",
                status: "rows_pending",
              },
              document_id: "b1/doc-1",
            },
          },
          documents: [
            {
              document_id: "b1/doc-1",
              batch_id: "b1",
              doc_index: 1,
              title: "A letter",
              status: "review",
              pages: ["p1.jpg"],
            },
          ],
        },
      ],
    },
  };
  for (const [path, value] of Object.entries(files)) {
    test.bucket.seed(`releases/${RELEASE}/${path}`, JSON.stringify(value));
  }
  test.bucket.seed(`releases/${RELEASE}/manifest.json`, manifestFor(files));
}

async function signedIn(test: Harness): Promise<string> {
  const invited = await invite(test, "aria@example.com", { account_id: "acct-aria" });
  expect(invited.status).toBe(201);
  const callback = await completeLogin(test, await startLogin(test), {
    email: "aria@example.com",
    sub: "google-acct-aria",
  });
  expect(callback.status).toBe(302);
  const session = cookieValue(setCookies(callback), "session");
  expect(session).toBeTruthy();
  const linked = await call(test.app, "/internal/accounts/acct-aria/person", {
    bearer: "service-token",
    json: { person_id: "p-aria" },
  });
  expect(linked.status).toBe(200);
  return cookieHeader("session", session!);
}

function write(
  test: Harness,
  session: string,
  path: string,
  options: {
    method?: string;
    json?: unknown;
    key?: string;
    ifMatch?: string;
  } = {},
): Promise<Response> {
  const headers: Record<string, string> = {};
  if (options.key !== undefined) {
    headers["Idempotency-Key"] = options.key;
  }
  if (options.ifMatch !== undefined) {
    headers["If-Match"] = options.ifMatch;
  }
  return call(test.app, path, {
    method: options.method ?? "PUT",
    cookie: session,
    headers,
    ...(options.json !== undefined ? { json: options.json } : {}),
  });
}

async function commandCount(test: Harness): Promise<number> {
  const row = await test.db.prepare("SELECT COUNT(*) AS count FROM commands").first<{ count: number }>();
  return row?.count ?? 0;
}

describe("the remote write API and outbox", () => {
  it("queues page ticks idempotently with If-Match and returns 202 + the operation", async () => {
    const test = setup();
    const session = await signedIn(test);
    seedRelease(test);

    const first = await write(test, session, `${PAGE_PATH}/ticks`, {
      key: "idem-ticks-1",
      ifMatch: '"1"',
      json: { ticks: [{ ordinal: 1, checked: true }] },
    });
    expect(first.status).toBe(202);
    const body = (await first.json()) as { operation: string; status: string };
    expect(body.status).toBe("pending");
    expect(first.headers.get("location")).toBe(`/api/operations/${body.operation}`);
    const row = await test.db
      .prepare(
        "SELECT actor_account_id, kind, target_kind, target_id, base_version, payload_json " +
          "FROM commands WHERE command_id = ?",
      )
      .bind(body.operation)
      .first<Record<string, unknown>>();
    expect(row).toMatchObject({
      actor_account_id: "acct-aria",
      kind: "page.ticks",
      target_kind: "page",
      target_id: "b1/p1.jpg",
      base_version: 1,
    });
    expect(JSON.parse(String(row?.payload_json))).toEqual({ ticks: [{ ordinal: 1, checked: true }] });

    const operation = await call(test.app, `/api/operations/${body.operation}`, { cookie: session });
    expect(operation.status).toBe(200);
    expect(await operation.json()).toMatchObject({ operation: body.operation, status: "pending" });

    const retry = await write(test, session, `${PAGE_PATH}/ticks`, {
      key: "idem-ticks-1",
      ifMatch: '"999"',
      json: { ticks: [{ ordinal: 2, checked: false }] },
    });
    expect(retry.status).toBe(202);
    expect(retry.headers.get("location")).toBe(`/api/operations/${body.operation}`);
    expect(((await retry.json()) as { operation: string }).operation).toBe(body.operation);
    const retryWithBadBody = await write(test, session, `${PAGE_PATH}/ticks`, {
      key: "idem-ticks-1",
      json: {},
    });
    expect(retryWithBadBody.status).toBe(202);
    expect(retryWithBadBody.headers.get("location")).toBe(`/api/operations/${body.operation}`);
    expect(await commandCount(test)).toBe(1);
  });

  it("refuses a stale If-Match with 412 problem+json and writes no command", async () => {
    const test = setup();
    const session = await signedIn(test);
    seedRelease(test);

    const stale = await write(test, session, `${PAGE_PATH}/ticks`, {
      key: "idem-stale",
      ifMatch: '"0"',
      json: { ticks: [{ ordinal: 1, checked: true }] },
    });
    expect(stale.status).toBe(412);
    expect(stale.headers.get("content-type")).toContain("application/problem+json");
    expect(await commandCount(test)).toBe(0);

    const missingKey = await write(test, session, `${PAGE_PATH}/ticks`, {
      ifMatch: '"1"',
      json: { ticks: [{ ordinal: 1, checked: true }] },
    });
    expect(missingKey.status).toBe(400);
    const missingMatch = await write(test, session, `${PAGE_PATH}/ticks`, {
      key: "idem-no-match",
      json: { ticks: [{ ordinal: 1, checked: true }] },
    });
    expect(missingMatch.status).toBe(400);
    const badTicks = await write(test, session, `${PAGE_PATH}/ticks`, {
      key: "idem-bad",
      ifMatch: '"1"',
      json: { ticks: [{ ordinal: 0, checked: "yes" }] },
    });
    expect(badTicks.status).toBe(422);
    const unknownPage = await write(test, session, "/api/pages/b1%2Fmissing.jpg/ticks", {
      key: "idem-missing",
      ifMatch: '"1"',
      json: { ticks: [{ ordinal: 1, checked: true }] },
    });
    expect(unknownPage.status).toBe(404);
    expect(await commandCount(test)).toBe(0);
  });

  it("maps every resource write to its outbox kind and validates its shape", async () => {
    const test = setup();
    const session = await signedIn(test);
    seedRelease(test);

    const rotation = await write(test, session, `${PAGE_PATH}/rotation`, {
      key: "k-rot",
      ifMatch: '"1"',
      json: { rotation: 90 },
    });
    expect(rotation.status).toBe(202);
    const badRotation = await write(test, session, `${PAGE_PATH}/rotation`, {
      key: "k-rot-bad",
      ifMatch: '"1"',
      json: { rotation: 45 },
    });
    expect(badRotation.status).toBe(422);

    const rowTexts = await write(test, session, `${PAGE_PATH}/row-texts`, {
      key: "k-texts",
      ifMatch: '"1"',
      json: { texts: { "1": "edited text" } },
    });
    expect(rowTexts.status).toBe(202);
    const correction = await write(test, session, `${PAGE_PATH}/correction`, {
      key: "k-corr",
      ifMatch: '"1"',
      json: {
        lines: [
          [
            [0.1, 0.2],
            [0.9, 0.2],
          ],
        ],
      },
    });
    expect(correction.status).toBe(202);

    const review = await write(test, session, "/api/documents/b1%2Fdoc-1/review", {
      key: "k-doc",
      json: { outcome: "confirmed", note: "looks right" },
    });
    expect(review.status).toBe(202);
    const reopen = await write(test, session, "/api/documents/b1%2Fdoc-1/review", {
      method: "DELETE",
      key: "k-reopen",
    });
    expect(reopen.status).toBe(202);

    const decide = await write(test, session, "/api/items/letter-1/refs/p-other", {
      method: "PATCH",
      key: "k-id",
      json: { decision: "attested", basis: "document", confidence: "certain" },
    });
    expect(decide.status).toBe(202);
    const badDecision = await write(test, session, "/api/items/letter-1/refs/p-other", {
      method: "PATCH",
      key: "k-id-bad",
      json: { decision: "maybe" },
    });
    expect(badDecision.status).toBe(422);
    const unknownRef = await write(test, session, "/api/items/letter-1/refs/p-missing", {
      method: "PATCH",
      key: "k-id-missing",
      json: { decision: "attested", basis: "document", confidence: "certain" },
    });
    expect(unknownRef.status).toBe(404);

    const story = await write(test, session, "/api/items/letter-1/story", {
      key: "k-story",
      json: { text: "A remembered story" },
    });
    expect(story.status).toBe(202);
    const badStory = await write(test, session, "/api/items/letter-1/story", {
      key: "k-story-bad",
      json: { text: 42 },
    });
    expect(badStory.status).toBe(400);

    const rows = await test.db
      .prepare("SELECT kind, target_kind, target_id, payload_json FROM commands ORDER BY seq")
      .all<Record<string, string>>();
    expect(rows.results.map((row) => [row.kind, row.target_kind, row.target_id])).toEqual([
      ["page.rotation", "page", "b1/p1.jpg"],
      ["page.row_texts", "page", "b1/p1.jpg"],
      ["page.correction", "page", "b1/p1.jpg"],
      ["document.review", "document", "b1/doc-1"],
      ["document.reopen", "document", "b1/doc-1"],
      ["identity.decide", "item", "letter-1"],
      ["item.story", "item", "letter-1"],
    ]);
    const payloads = rows.results.map((row) => JSON.parse(row.payload_json));
    expect(payloads[0]).toEqual({ rotation: 90 });
    expect(payloads[1]).toEqual({ texts: { "1": "edited text" } });
    expect(payloads[3]).toEqual({ outcome: "confirmed", note: "looks right" });
    expect(payloads[4]).toEqual({});
    expect(payloads[5]).toEqual({
      ref_id: "p-other",
      decision: "attested",
      basis: "document",
      confidence: "certain",
    });
    expect(payloads[6]).toEqual({ text: "A remembered story" });
  });

  it("pulls the outbox since a cursor, requires the service token and records results", async () => {
    const test = setup();
    const session = await signedIn(test);
    seedRelease(test);
    const created = await write(test, session, `${PAGE_PATH}/ticks`, {
      key: "k-outbox",
      ifMatch: '"1"',
      json: { ticks: [{ ordinal: 1, checked: true }] },
    });
    const operation = ((await created.json()) as { operation: string }).operation;

    expect((await call(test.app, "/internal/outbox?since=0")).status).toBe(401);
    expect((await call(test.app, "/internal/outbox?since=0", { bearer: "wrong" })).status).toBe(401);
    const pulled = await call(test.app, "/internal/outbox?since=0", { bearer: "service-token" });
    expect(pulled.status).toBe(200);
    const body = (await pulled.json()) as {
      commands: Array<Record<string, unknown>>;
      next: number;
    };
    expect(body.commands).toHaveLength(1);
    expect(body.commands[0]).toMatchObject({
      command_id: operation,
      actor_account_id: "acct-aria",
      actor_person_id: "p-aria",
      kind: "page.ticks",
      target_kind: "page",
      target_id: "b1/p1.jpg",
      base_version: 1,
      payload: { ticks: [{ ordinal: 1, checked: true }] },
      outcome: "pending",
    });
    expect(body.next).toBe(body.commands[0].seq);
    expect((await call(test.app, "/internal/outbox?since=bad", { bearer: "service-token" })).status).toBe(400);
    const after = await call(test.app, `/internal/outbox?since=${String(body.next)}`, { bearer: "service-token" });
    expect(((await after.json()) as { commands: unknown[] }).commands).toEqual([]);

    const result = await call(test.app, `/internal/outbox/${operation}/result`, {
      bearer: "service-token",
      json: { outcome: "applied" },
    });
    expect(result.status).toBe(200);
    expect(await result.json()).toMatchObject({ operation, status: "applied" });
    const operationView = await call(test.app, `/api/operations/${operation}`, { cookie: session });
    expect(await operationView.json()).toMatchObject({ operation, status: "applied" });

    const parked = await call(test.app, "/internal/outbox/cmd-missing/result", {
      bearer: "service-token",
      json: { outcome: "parked", reason: "stale" },
    });
    expect(parked.status).toBe(404);
    const badOutcome = await call(test.app, `/internal/outbox/${operation}/result`, {
      bearer: "service-token",
      json: { outcome: "done" },
    });
    expect(badOutcome.status).toBe(400);
  });
});
