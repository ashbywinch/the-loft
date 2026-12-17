// @vitest-environment node
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it } from "vitest";

import { ChatOptions, ModelVisionClient } from "../src/model_client";
import { parseRereadAnswer, RereadEngine, RereadPrompt, RereadPromptError } from "../src/reread";
import { RowAdjustments } from "../src/rows";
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
  type HarnessOptions,
} from "./support";

const RELEASE = "20261217T120000000000Z";
const PUBLISHED_AT = "2026-12-17T12:00:00.000Z";
const SECRET = "gateway-secret-token";
const PAGE_ID = "b1/p1.jpg";
const DOC_ID = "b1/doc-1";
const PAGE_SHA = "a".repeat(64);
const IMAGE_BYTES = new Uint8Array([1, 2, 3, 4]);
const PARITY = JSON.parse(
  readFileSync(new URL("../../tests/fixtures/row-adjust-parity.json", import.meta.url), "utf8"),
) as {
  page_size: { width: number; height: number };
  words: Array<Record<string, unknown>>;
  lines: Array<Array<[number, number]>>;
  rows: { rows: Array<Record<string, unknown>> };
};

let harness: Harness | null = null;

function setup(options: HarnessOptions = {}): Harness {
  harness = createHarness(options);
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
    seq: 43,
    published_at: PUBLISHED_AT,
    files: entries,
    content: [],
  });
}

function seedRelease(
  test: Harness,
  options: { words?: unknown; hasImage?: boolean; hasImageObject?: boolean } = {},
): void {
  const files: Record<string, unknown> = {
    "batches.json": {
      batches: [
        {
          batch_id: "b1",
          label: "First pile",
          status: "review",
          arrived_at: "2026-12-16T11:00:00+00:00",
          pages: {
            "p1.jpg": {
              scan: { scan_id: PAGE_ID, batch_id: "b1", page_id: PAGE_ID, sha256: "scan-1" },
              page: {
                page_id: PAGE_ID,
                image_asset_id: PAGE_ID,
                sha256: "scan-1",
                revision: 3,
                rotation: 0,
                category: "writing",
                status: "rows_pending",
              },
              document_id: DOC_ID,
            },
          },
          documents: [
            {
              document_id: DOC_ID,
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
    "review/index.json": {
      claims: [],
      batches: [{ batch_id: "b1", label: "First pile", documents: [DOC_ID] }],
      documents: [{ document_id: DOC_ID, batch_id: "b1", doc_index: 1, title: "A letter", status: "review" }],
    },
    [`review/${DOC_ID}.json`]: {
      document: { document_id: DOC_ID, batch_id: "b1", doc_index: 1, title: "A letter", status: "review" },
      pages: [
        {
          page: { page_id: PAGE_ID, revision: 3, rotation: 0 },
          reading_state: { sha256: "reading-sha", corrected: "", rows: 4, words: 7 },
          reading: {
            page: "p1.jpg",
            width: PARITY.page_size.width,
            height: PARITY.page_size.height,
            rotation: 0,
            revision: 3,
            lines: [],
            ...(options.words === undefined ? { words: PARITY.words } : { words: options.words }),
          },
          rows: [],
          adjustment: null,
          checks: [],
          links: [],
        },
      ],
      claims: [],
    },
    "media.json": {
      pages: options.hasImage === false ? {} : { [PAGE_ID]: { sha256: PAGE_SHA, content_type: "image/webp" } },
      assets: {},
      media: {},
    },
  };
  for (const [path, value] of Object.entries(files)) {
    test.bucket.seed(`releases/${RELEASE}/${path}`, JSON.stringify(value));
  }
  test.bucket.seed(`releases/${RELEASE}/manifest.json`, manifestFor(files));
  if (options.hasImageObject !== false) {
    test.bucket.seedBytes(`media/${PAGE_SHA}`, IMAGE_BYTES, "image/webp");
  }
}

async function signedIn(test: Harness, email = "aria@example.com", accountId = "acct-aria"): Promise<string> {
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

function modelReply(content: string): Response {
  return new Response(
    JSON.stringify({
      id: "response-1",
      choices: [{ message: { content }, finish_reason: "stop" }],
      usage: { completion_tokens: 10 },
    }),
    { status: 200, headers: { "Content-Type": "application/json" } },
  );
}

function answerForRows(texts: string[]): string {
  return JSON.stringify({ rows: texts.map((text, index) => ({ row: index + 1, text })) });
}

function modelHarness(): {
  test: Harness;
  calls: Array<{ url: string; headers: Headers; body: Record<string, unknown> }>;
  replies: string[];
} {
  const calls: Array<{ url: string; headers: Headers; body: Record<string, unknown> }> = [];
  const replies: string[] = [];
  const test = setup({
    env: { OPENAI_BASE_URL: "https://gateway.example/compat", OPENAI_API_KEY: SECRET },
    modelFetchImpl: async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      calls.push({
        url,
        headers: new Headers(init?.headers),
        body: JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>,
      });
      return modelReply(replies.shift() ?? "{}");
    },
  });
  return { test, calls, replies };
}

function reread(
  test: Harness,
  session: string,
  options: {
    key?: string | null;
    ifMatch?: string | null;
    json?: unknown;
    page?: string;
  } = {},
): Promise<Response> {
  const headers: Record<string, string> = {};
  const key = options.key === undefined ? "key-reread" : options.key;
  if (key !== null) headers["Idempotency-Key"] = key;
  if (options.ifMatch !== null) headers["If-Match"] = options.ifMatch ?? '"3"';
  return call(test.app, `/api/pages/${encodeURIComponent(options.page ?? PAGE_ID)}/reread-requests`, {
    method: "POST",
    cookie: session,
    headers,
    json: options.json === undefined ? { lines: PARITY.lines } : options.json,
  });
}

class FakeVision implements ModelVisionClient {
  lastReasoning = "";
  calls: Array<{ system: string; user: string; imageDataUrl: string; reasoning: boolean }> = [];
  constructor(private readonly answer: string) {}
  async vision(system: string, user: string, imageDataUrl: string, options: ChatOptions = {}): Promise<string> {
    this.calls.push({ system, user, imageDataUrl, reasoning: Boolean(options.reasoning) });
    return this.answer;
  }
}

describe("the remote re-read engine", () => {
  it("builds the corrected rows with the TS engine, prompts with the view bands and parses the rows", async () => {
    const model = new FakeVision(answerForRows(["one two", "three four", "five six", "seven"]));
    const engine = new RereadEngine(model);
    const adjustments = RowAdjustments.fromDict({ lines: PARITY.lines });
    const reading = {
      width: PARITY.page_size.width,
      height: PARITY.page_size.height,
      words: PARITY.words,
    };
    const result = await engine.read(reading, adjustments, "data:image/webp;base64,AQIDBA==");
    expect(result.rows.map((row) => row.number)).toEqual([1, 2, 3, 4]);
    expect(result.texts).toEqual({ "1": "one two", "2": "three four", "3": "five six", "4": "seven" });
    expect(model.calls).toHaveLength(1);
    expect(model.calls[0].system).toBe(RereadPrompt.SYSTEM);
    expect(model.calls[0].system).toContain("nothing added, nothing removed");
    expect(model.calls[0].user).toContain("row 1: band [100, 100, 400, 130]");
    expect(model.calls[0].user).toContain("row 2: band [100, 180, 400, 210]");
    expect(model.calls[0].user).toContain("row 4: band [100, 340, 200, 370]");
    expect(model.calls[0].imageDataUrl).toBe("data:image/webp;base64,AQIDBA==");
    expect(model.calls[0].reasoning).toBe(false);
  });

  it("validates the published words before calling the model", async () => {
    const model = new FakeVision(answerForRows([]));
    const engine = new RereadEngine(model);
    const adjustments = RowAdjustments.fromDict({ lines: PARITY.lines });
    await expect(
      engine.read({ width: 1000, height: 1000, words: [] }, adjustments, "data:image/webp;base64,AQIDBA=="),
    ).rejects.toThrow(/no words/);
    expect(model.calls).toHaveLength(0);
  });

  it("parses fenced answers and rejects missing, duplicate or out-of-range rows", () => {
    expect(parseRereadAnswer('```json\n{"rows":[{"row":1,"text":" a "},{"row":2,"text":"b"}]}\n```', 2)).toEqual({
      "1": "a",
      "2": "b",
    });
    expect(() => parseRereadAnswer('{"rows":[{"row":1,"text":"a"}]}', 2)).toThrow(/omits rows 2/);
    expect(() => parseRereadAnswer('{"rows":[{"row":1,"text":"a"},{"row":1,"text":"b"}]}', 2)).toThrow(/twice/);
    expect(() => parseRereadAnswer('{"rows":[{"row":3,"text":"a"}]}', 2)).toThrow(/outside 1\.\.2/);
    expect(() => parseRereadAnswer('{"rows":[{"row":1,"text":7}]}', 1)).toThrow(/no text string/);
    expect(() => parseRereadAnswer("not json", 1)).toThrow(/not JSON/);
  });

  it("validates the reread prompt fields", () => {
    expect(() => RereadPrompt.load({ system: "s", header: "h" })).toThrow(RereadPromptError);
    expect(RereadPrompt.load({ system: "s", header: "h", format: "f" })).toEqual({
      system: "s",
      header: "h",
      format: "f",
    });
  });
});

describe("the remote re-read Worker route", () => {
  it("calls the VLM with the published view image, queues page.reread idempotently and never leaks the key", async () => {
    const { test, calls, replies } = modelHarness();
    seedRelease(test);
    const session = await signedIn(test);
    replies.push(answerForRows(["one two", "three four", "five six", "seven"]));

    const response = await reread(test, session, { key: "key-reread" });
    expect(response.status).toBe(202);
    const body = (await response.json()) as {
      operation: string;
      status: string;
      reason: string | null;
      applied_at: string | null;
    };
    expect(body).toMatchObject({ status: "pending", reason: null, applied_at: null });
    expect(response.headers.get("location")).toBe(`/api/operations/${body.operation}`);
    expect(JSON.stringify(body)).not.toContain(SECRET);

    expect(calls.length).toBe(1);
    expect(calls[0].url).toBe("https://gateway.example/compat/chat/completions");
    expect(calls[0].headers.get("authorization")).toBe(`Bearer ${SECRET}`);
    expect(calls[0].body).toMatchObject({
      model: "dynamic/fallback2",
      temperature: 0,
      reasoning: { enabled: false },
      response_format: { type: "json_object" },
    });
    const messages = calls[0].body.messages as Array<{ role: string; content: unknown }>;
    expect(messages[0]).toEqual({ role: "system", content: RereadPrompt.SYSTEM });
    const content = messages[1].content as Array<Record<string, unknown>>;
    expect(content[0]).toMatchObject({ type: "text" });
    expect(String(content[0].text)).toContain("row 1: band [100, 100, 400, 130]");
    expect(content[1]).toMatchObject({ type: "image_url" });
    const imageUrl = (content[1].image_url as { url: string }).url;
    expect(imageUrl).toBe(`data:image/webp;base64,${Buffer.from(IMAGE_BYTES).toString("base64")}`);

    const row = await test.db
      .prepare(
        "SELECT actor_account_id, kind, target_kind, target_id, payload_json, base_version " +
          "FROM commands WHERE command_id = ?",
      )
      .bind(body.operation)
      .first<Record<string, unknown>>();
    expect(row).toMatchObject({
      actor_account_id: "acct-aria",
      kind: "page.reread",
      target_kind: "page",
      target_id: PAGE_ID,
      base_version: 3,
    });
    expect(JSON.parse(String(row?.payload_json))).toEqual({
      lines: PARITY.lines,
      texts: { "1": "one two", "2": "three four", "3": "five six", "4": "seven" },
    });
    expect(test.bucket.gets).toContain(`media/${PAGE_SHA}`);
    expect(test.bucket.gets.every((key) => key === `media/${PAGE_SHA}` || key.startsWith(`releases/${RELEASE}/`))).toBe(
      true,
    );

    const retry = await reread(test, session, {
      key: "key-reread",
      ifMatch: '"999"',
      json: { lines: [] },
    });
    expect(retry.status).toBe(202);
    expect(((await retry.json()) as { operation: string }).operation).toBe(body.operation);
    expect(calls).toHaveLength(1);
    const count = await test.db.prepare("SELECT COUNT(*) AS count FROM commands").first<{ count: number }>();
    expect(count?.count).toBe(1);
  });

  it("refuses an unauthenticated request and validates ids, headers, body and the release", async () => {
    const { test } = modelHarness();
    seedRelease(test);
    expect(
      (await call(test.app, `/api/pages/${encodeURIComponent(PAGE_ID)}/reread-requests`, { method: "POST" })).status,
    ).toBe(401);
    const session = await signedIn(test);

    expect((await reread(test, session, { page: "b1/missing.jpg", key: "k-missing" })).status).toBe(404);
    expect((await reread(test, session, { key: "k-match", ifMatch: '"2"' })).status).toBe(412);
    expect((await reread(test, session, { key: "k-no-match", ifMatch: null })).status).toBe(400);
    expect((await reread(test, session, { key: "k-bad-match", ifMatch: "abc" })).status).toBe(400);
    expect((await reread(test, session, { key: null })).status).toBe(400);
    expect((await reread(test, session, { key: "k-bad-lines", json: { lines: "nope" } })).status).toBe(400);
    expect((await reread(test, session, { key: "k-empty", json: { lines: [] } })).status).toBe(422);
    expect((await reread(test, session, { key: "k-bad-point", json: { lines: [[[0.1, "x"]]] } })).status).toBe(422);
    const count = await test.db.prepare("SELECT COUNT(*) AS count FROM commands").first<{ count: number }>();
    expect(count?.count).toBe(0);
  });

  it("refuses a page without published words or a view image, and reports a model failure without queueing", async () => {
    const { test } = modelHarness();
    seedRelease(test, { words: [] });
    const session = await signedIn(test);
    expect((await reread(test, session, { key: "k-no-words" })).status).toBe(422);
    expect(test.bucket.gets.some((key) => key.startsWith("media/"))).toBe(false);

    harness?.close();
    const noModel = setup();
    seedRelease(noModel);
    const noModelSession = await signedIn(noModel);
    const unavailable = await reread(noModel, noModelSession, { key: "k-no-ai" });
    expect(unavailable.status).toBe(503);
    expect(unavailable.headers.get("content-type")).toContain("application/problem+json");
    expect(JSON.stringify(await unavailable.json())).not.toContain(SECRET);

    harness?.close();
    const noImage = modelHarness();
    seedRelease(noImage.test, { hasImage: false });
    const noImageSession = await signedIn(noImage.test);
    expect((await reread(noImage.test, noImageSession, { key: "k-no-image" })).status).toBe(422);
    expect(noImage.calls).toHaveLength(0);

    harness?.close();
    const missingObject = modelHarness();
    seedRelease(missingObject.test, { hasImageObject: false });
    const missingObjectSession = await signedIn(missingObject.test);
    expect((await reread(missingObject.test, missingObjectSession, { key: "k-no-object" })).status).toBe(502);
    expect(missingObject.calls).toHaveLength(0);

    harness?.close();
    const badAnswer = modelHarness();
    seedRelease(badAnswer.test);
    const badSession = await signedIn(badAnswer.test);
    badAnswer.replies.push("not json");
    const failed = await reread(badAnswer.test, badSession, { key: "k-bad-answer" });
    expect(failed.status).toBe(502);
    expect(failed.headers.get("content-type")).toContain("application/problem+json");
    expect(JSON.stringify(await failed.json())).not.toContain(SECRET);
    const rows = await badAnswer.test.db.prepare("SELECT COUNT(*) AS count FROM commands").first<{ count: number }>();
    expect(rows?.count).toBe(0);
  });
});
