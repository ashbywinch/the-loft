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

function seedRelease(test: Harness, extra: Record<string, unknown> = {}): void {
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
          has_transcription: true,
          people: [
            { id: "p-aria", status: "confirmed" },
            { id: "p-other", status: "proposed" },
          ],
          places: [{ id: "pl-mallowfield", status: "confirmed" }],
          themes: [{ id: "t-letters", status: "confirmed" }],
          assets: [{ kind: "page", file: "page-1.jpg", caption: "Page 1" }],
        },
        {
          id: "letter-2",
          type: "letter",
          title: "Second letter",
          date: "1961",
          date_precision: "year",
          status: "catalogued",
          has_transcription: true,
          people: [],
          places: [],
          themes: [],
          assets: [],
        },
      ],
    },
    "transcripts.json": { "letter-1": "Hello world", "letter-2": "Second text" },
    "people.json": {
      people: [
        { id: "p-aria", name: "Aria Barlow" },
        { id: "p-other", name: "Other Barlow" },
      ],
      relationships: [{ a: "p-aria", b: "p-other", kind: "sibling", label_a: "sister", label_b: "sister" }],
    },
    "places.json": { places: [{ id: "pl-mallowfield", name: "Mallowfield" }] },
    "themes.json": { themes: [{ id: "t-letters", title: "Letters", items: [] }] },
    "search.json": {
      documents: [
        { id: "letter-1", kind: "item", title: "First letter", text: "First letter Hello world Aria Barlow" },
        { id: "p-aria", kind: "person", title: "Aria Barlow", text: "Aria Barlow" },
      ],
    },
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
              scan: {
                scan_id: "b1/p1.jpg",
                batch_id: "b1",
                page_id: "b1/p1.jpg",
                sha256: "sha-page-1",
              },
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
        {
          batch_id: "b2",
          label: "Second pile",
          status: "confirmed",
          arrived_at: "2026-12-14T11:00:00+00:00",
          pages: {},
          documents: [],
        },
      ],
    },
    "review/b1/doc-1.json": {
      document: {
        document_id: "b1/doc-1",
        batch_id: "b1",
        doc_index: 1,
        title: "A letter",
        status: "review",
      },
      pages: [
        {
          page: { page_id: "b1/p1.jpg", sha256: "sha-page-1" },
          reading_state: { sha256: "reading-sha", corrected: "", rows: 1, words: 2 },
          reading: { page: "p1.jpg", lines: [] },
          rows: [
            {
              ordinal: 1,
              source: "machine",
              trust: "guess",
              text: "line one",
              box: null,
              kind: "body",
              orientation: 0,
              revision: 1,
            },
          ],
          adjustment: null,
          checks: [],
          links: [],
        },
      ],
      claims: [
        {
          claim_id: "c1",
          origin_kind: "document",
          origin_id: "b1/doc-1",
          subject_kind: "document",
          subject_id: "b1/doc-1",
          phase: "disposition",
          state: "open",
          evidence_sha: "",
        },
      ],
    },
    ...extra,
  };
  for (const [path, value] of Object.entries(files)) {
    test.bucket.seed(`releases/${RELEASE}/${path}`, typeof value === "string" ? value : JSON.stringify(value));
  }
  test.bucket.seed(`releases/${RELEASE}/manifest.json`, manifestFor(files));
}

async function signedIn(test: Harness, email: string, accountId: string): Promise<string> {
  const invited = await invite(test, email, { account_id: accountId });
  expect(invited.status).toBe(201);
  const callback = await completeLogin(test, await startLogin(test), {
    email,
    sub: `google-${accountId}`,
  });
  expect(callback.status).toBe(302);
  const session = cookieValue(setCookies(callback), "session");
  expect(session).toBeTruthy();
  return cookieHeader("session", session!);
}

async function insertCommand(
  test: Harness,
  accountId: string,
  commandId: string,
  kind: string,
  targetKind: string,
  targetId: string,
  payload: unknown,
): Promise<void> {
  await test.db
    .prepare(
      "INSERT INTO commands (command_id, actor_account_id, kind, target_kind, target_id, payload_json, " +
        "idempotency_key, outcome, received_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
    )
    .bind(
      commandId,
      accountId,
      kind,
      targetKind,
      targetId,
      JSON.stringify(payload),
      `key-${commandId}`,
      "2026-12-16T12:00:00.000Z",
    )
    .run();
}

describe("the Worker read API", () => {
  it("serves paginated release resources, ETags and conditional reads", async () => {
    const test = setup();
    const session = await signedIn(test, "aria@example.com", "acct-aria");
    seedRelease(test);

    const release = await call(test.app, "/api/release", { cookie: session });
    expect(release.status).toBe(200);
    expect(release.headers.get("x-published-at")).toBe(PUBLISHED_AT);
    expect(await release.json()).toMatchObject({
      release: RELEASE,
      seq: 42,
      published_at: PUBLISHED_AT,
      manifest_url: "/api/release/manifest.json",
      continuity: { missed_nights: 0, threshold_nights: 1 },
    });

    const first = await call(test.app, "/api/items?limit=1", { cookie: session });
    expect(first.status).toBe(200);
    const firstBody = (await first.json()) as {
      items: Array<Record<string, unknown>>;
      next: string | null;
      total: number;
    };
    expect(firstBody.total).toBe(2);
    expect(firstBody.items).toHaveLength(1);
    expect(firstBody.items[0]).toMatchObject({
      id: "letter-1",
      transcription: "Hello world",
      content: { transcription: "Hello world" },
      refs: {
        people: [
          { id: "p-aria", status: "confirmed" },
          { id: "p-other", status: "proposed" },
        ],
      },
      assets: [{ kind: "page", file: "page-1.jpg", caption: "Page 1" }],
    });
    expect(firstBody.next).toBeTruthy();
    const etag = first.headers.get("etag");
    expect(etag).toMatch(/^"42-/);
    const cached = await call(test.app, "/api/items?limit=1", {
      cookie: session,
      headers: { "If-None-Match": etag ?? "" },
    });
    expect(cached.status).toBe(304);
    expect(await cached.text()).toBe("");

    const second = await call(test.app, "/api/items?limit=1&cursor=" + encodeURIComponent(firstBody.next ?? ""), {
      cookie: session,
    });
    const secondBody = (await second.json()) as { items: Array<Record<string, unknown>>; next: string | null };
    expect(secondBody.items[0]).toMatchObject({ id: "letter-2", transcription: "Second text" });
    expect(secondBody.next).toBeNull();

    const item = await call(test.app, "/api/items/letter-1", { cookie: session });
    expect(item.status).toBe(200);
    expect(await item.json()).toMatchObject({
      id: "letter-1",
      transcription: "Hello world",
      refs: { places: [{ id: "pl-mallowfield", status: "confirmed" }] },
    });

    const people = await call(test.app, "/api/people?limit=1", { cookie: session });
    expect(await people.json()).toMatchObject({
      total: 2,
      items: [{ id: "p-aria", name: "Aria Barlow" }],
      relationships: [{ a: "p-aria", b: "p-other" }],
    });
    const person = await call(test.app, "/api/people/p-other", { cookie: session });
    expect(await person.json()).toMatchObject({ id: "p-other", name: "Other Barlow" });
    expect((await call(test.app, "/api/places/pl-mallowfield", { cookie: session })).status).toBe(200);
    expect((await call(test.app, "/api/themes/t-letters", { cookie: session })).status).toBe(200);

    const search = await call(test.app, "/api/search?q=hello", { cookie: session });
    expect(await search.json()).toMatchObject({
      total: 1,
      items: [{ id: "letter-1", kind: "item" }],
    });

    const batches = await call(test.app, "/api/batches?limit=1", { cookie: session });
    const batchBody = (await batches.json()) as { items: Array<Record<string, unknown>>; next: string | null };
    expect(batchBody.items[0]).toMatchObject({ batch_id: "b1" });
    expect(batchBody.next).toBeTruthy();
    const batch = await call(test.app, "/api/batches/b1", { cookie: session });
    expect(await batch.json()).toMatchObject({
      batch_id: "b1",
      documents: [{ document_id: "b1/doc-1", pages: ["p1.jpg"] }],
    });
    const doc = await call(test.app, "/api/documents/b1%2Fdoc-1", { cookie: session });
    expect(await doc.json()).toMatchObject({
      document: { document_id: "b1/doc-1", status: "review" },
      pages: [{ page: { page_id: "b1/p1.jpg" } }],
      open_claim: { claim_id: "c1" },
    });
    const page = await call(test.app, "/api/pages/b1%2Fp1.jpg", { cookie: session });
    expect(await page.json()).toMatchObject({
      page: { page_id: "b1/p1.jpg", sha256: "sha-page-1" },
      rows: [{ ordinal: 1, text: "line one" }],
      image_url: "/img/sha-page-1",
    });

    const me = await call(test.app, "/api/me", { cookie: session });
    expect(await me.json()).toMatchObject({ authenticated: true, person: null, role: "curator" });

    expect((await call(test.app, "/api/items/missing", { cookie: session })).status).toBe(404);
    expect((await call(test.app, "/api/items?limit=zero", { cookie: session })).status).toBe(400);
    expect((await call(test.app, "/api/items?cursor=not-base64", { cookie: session })).status).toBe(400);
  });

  it("serves view images from media and points item assets and pages at them", async () => {
    const test = setup();
    const session = await signedIn(test, "aria@example.com", "acct-aria");
    const pageSha = "a".repeat(64);
    const assetSha = "b".repeat(64);
    seedRelease(test, {
      "media.json": {
        pages: { "b1/p1.jpg": { sha256: pageSha, content_type: "image/webp" } },
        assets: { "letter-1/page-1.jpg": { sha256: assetSha, content_type: "image/webp" } },
        media: {
          [pageSha]: { content_type: "image/webp", size: 4 },
          [assetSha]: { content_type: "image/webp", size: 4 },
        },
      },
    });
    const imageBytes = new Uint8Array([1, 2, 3, 4]);
    test.bucket.seedBytes(`media/${pageSha}`, imageBytes, "image/webp");
    test.bucket.seedBytes(`media/${assetSha}`, imageBytes, "image/webp");

    const item = await call(test.app, "/api/items/letter-1", { cookie: session });
    expect(await item.json()).toMatchObject({
      assets: [
        {
          file: "page-1.jpg",
          sha256: assetSha,
          url: `/img/${assetSha}`,
          content_type: "image/webp",
        },
      ],
    });
    const page = await call(test.app, "/api/pages/b1%2Fp1.jpg", { cookie: session });
    expect(await page.json()).toMatchObject({ image_url: `/img/${pageSha}` });

    expect((await call(test.app, `/img/${pageSha}`)).status).toBe(401);
    const image = await call(test.app, `/img/${pageSha}`, { cookie: session });
    expect(image.status).toBe(200);
    expect(image.headers.get("content-type")).toBe("image/webp");
    expect(image.headers.get("cache-control")).toBe("public, max-age=31536000, immutable");
    expect(image.headers.get("etag")).toBe(`"${pageSha}"`);
    expect([...new Uint8Array(await image.arrayBuffer())]).toEqual([1, 2, 3, 4]);
    expect((await call(test.app, "/img/not-a-sha", { cookie: session })).status).toBe(400);
    expect((await call(test.app, `/img/${"c".repeat(64)}`, { cookie: session })).status).toBe(404);
  });

  it("overlays the caller's own pending commands without exposing them to another account", async () => {
    const test = setup();
    const aria = await signedIn(test, "aria@example.com", "acct-aria");
    const other = await signedIn(test, "other@example.com", "acct-other");
    seedRelease(test);
    await insertCommand(test, "acct-aria", "cmd-story", "item.story", "item", "letter-1", {
      text: "A pending telling",
    });
    await insertCommand(test, "acct-aria", "cmd-ref", "identity.decide", "item", "letter-1", {
      ref_id: "p-other",
      decision: "attested",
      basis: "document",
      confidence: "certain",
    });
    await insertCommand(test, "acct-aria", "cmd-row", "page.row_texts", "page", "b1/p1.jpg", {
      texts: { "1": "pending row text" },
    });
    await insertCommand(test, "acct-aria", "cmd-rotation", "page.rotation", "page", "b1/p1.jpg", {
      rotation: 90,
    });

    const ariaItem = await call(test.app, "/api/items/letter-1", { cookie: aria });
    const ariaBody = (await ariaItem.json()) as {
      story?: string;
      refs: { people: Array<{ id: string; status: string }> };
    };
    expect(ariaBody.story).toBe("A pending telling");
    const moved = ariaBody.refs.people.find((ref) => ref.id === "p-other");
    expect(moved?.status).toBe("confirmed");

    const otherItem = await call(test.app, "/api/items/letter-1", { cookie: other });
    const otherBody = (await otherItem.json()) as {
      story?: string;
      refs: { people: Array<{ id: string; status: string }> };
    };
    expect(otherBody.story).toBeUndefined();
    expect(otherBody.refs.people.find((ref) => ref.id === "p-other")?.status).toBe("proposed");

    const ariaPage = await call(test.app, "/api/pages/b1%2Fp1.jpg", { cookie: aria });
    expect(await ariaPage.json()).toMatchObject({
      page: { rotation: 90 },
      rows: [{ ordinal: 1, text: "pending row text" }],
    });
    const otherPage = await call(test.app, "/api/pages/b1%2Fp1.jpg", { cookie: other });
    expect(await otherPage.json()).toMatchObject({ page: { rotation: 0 }, rows: [{ text: "line one" }] });

    const operation = await call(test.app, "/api/operations/cmd-story", { cookie: aria });
    expect(operation.status).toBe(200);
    expect(await operation.json()).toMatchObject({ operation: "cmd-story", status: "pending" });
    expect((await call(test.app, "/api/operations/cmd-story", { cookie: other })).status).toBe(404);
  });

  it("fails the read loudly when a pending command payload is corrupt", async () => {
    const test = setup();
    const session = await signedIn(test, "aria@example.com", "acct-aria");
    seedRelease(test);
    await test.db
      .prepare(
        "INSERT INTO commands (command_id, actor_account_id, kind, target_kind, target_id, payload_json, " +
          "idempotency_key, outcome, received_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
      )
      .bind(
        "cmd-corrupt",
        "acct-aria",
        "item.story",
        "item",
        "letter-1",
        "{not json",
        "key-cmd-corrupt",
        "2026-12-16T12:00:00.000Z",
      )
      .run();

    const response = await call(test.app, "/api/items/letter-1", { cookie: session });
    expect(response.status).toBe(502);
    expect(response.headers.get("content-type")).toContain("application/problem+json");
    expect(test.logger.errors.some((line) => line.includes("cmd-corrupt"))).toBe(true);
  });

  it("reads D1 review sessions and their messages", async () => {
    const test = setup();
    const session = await signedIn(test, "aria@example.com", "acct-aria");
    await test.db
      .prepare(
        "INSERT INTO review_sessions (session_id, kind, subject_kind, subject_id, actor_account_id, status, " +
          "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
      )
      .bind(
        "sess-1",
        "chat",
        "item",
        "letter-1",
        "acct-aria",
        "open",
        "2026-12-16T12:00:00.000Z",
        "2026-12-16T12:00:00.000Z",
      )
      .run();
    await test.db
      .prepare(
        "INSERT INTO messages (session_id, ordinal, request_key, role, actor_account_id, text, created_at) " +
          "VALUES (?, ?, ?, ?, ?, ?, ?)",
      )
      .bind("sess-1", 1, "req-1", "user", "acct-aria", "What year?", "2026-12-16T12:00:00.000Z")
      .run();
    await test.db
      .prepare(
        "INSERT INTO messages (session_id, ordinal, request_key, role, actor_account_id, text, created_at) " +
          "VALUES (?, ?, ?, ?, ?, ?, ?)",
      )
      .bind("sess-1", 2, null, "assistant", null, "1960.", "2026-12-16T12:00:01.000Z")
      .run();

    const detail = await call(test.app, "/api/review-sessions/sess-1", { cookie: session });
    expect(await detail.json()).toMatchObject({ session_id: "sess-1", kind: "chat", status: "open" });
    const messages = await call(test.app, "/api/review-sessions/sess-1/messages?after=1", { cookie: session });
    expect(await messages.json()).toEqual({
      session_id: "sess-1",
      messages: [
        {
          ordinal: 2,
          request_key: null,
          role: "assistant",
          actor_account_id: null,
          text: "1960.",
          created_at: "2026-12-16T12:00:01.000Z",
        },
      ],
      next: 2,
    });
    expect((await call(test.app, "/api/review-sessions/missing", { cookie: session })).status).toBe(404);
  });
});
