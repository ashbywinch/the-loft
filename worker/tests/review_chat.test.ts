// @vitest-environment node
import { createHash } from "node:crypto";
import { afterEach, describe, expect, it } from "vitest";

import { reviewPrompt } from "../src/review";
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

const RELEASE = "20261216T120000000000Z";
const PUBLISHED_AT = "2026-12-16T12:00:00.000Z";
const SECRET = "gateway-secret-token";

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
          id: "doc-1",
          type: "document",
          title: "A letter from Harriet",
          date: "1971-05-01",
          date_precision: "exact",
          status: "catalogued",
          transcription_status: "confirmed",
          story: "",
          people: [],
          places: [],
          themes: [],
          assets: [],
        },
        {
          id: "item-war-record",
          type: "document",
          title: "The war record",
          date: "1917-04-02",
          date_precision: "exact",
          status: "catalogued",
          story: "Walter Whitlock died on 2 April 1917, aged 21 — the Commonwealth war record.",
          people: [],
          places: [],
          themes: [],
          assets: [],
        },
      ],
    },
    "transcripts.json": {
      "doc-1": "Dear Fern,\nWe swam at Mallowfield.\nHarriet",
    },
    "people.json": {
      people: [
        { id: "p-walter", name: "Walter Whitlock", relation: "sibling of Nora Whitlock", status: "proposed" },
        { id: "p-fern", name: "Fern", aliases: ["mamie"] },
      ],
      relationships: [],
    },
    "places.json": { places: [] },
    "themes.json": { themes: [] },
    "search.json": { documents: [] },
    ...extra,
  };
  for (const [path, value] of Object.entries(files)) {
    test.bucket.seed(`releases/${RELEASE}/${path}`, JSON.stringify(value));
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

async function insertSession(
  test: Harness,
  sessionId: string,
  subjectKind: string,
  subjectId: string | null,
): Promise<void> {
  await test.db
    .prepare(
      "INSERT INTO review_sessions (session_id, kind, subject_kind, subject_id, actor_account_id, status, " +
        "created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'open', ?, ?)",
    )
    .bind(
      sessionId,
      "import-review",
      subjectKind,
      subjectId,
      "acct-aria",
      "2026-12-16T12:00:00.000Z",
      "2026-12-16T12:00:00.000Z",
    )
    .run();
}

function modelReply(content: string, reasoning = "deliberated"): Response {
  return new Response(
    JSON.stringify({
      id: "response-1",
      choices: [
        {
          message: { content, reasoning },
          finish_reason: "stop",
        },
      ],
      usage: { completion_tokens: 10 },
    }),
    { status: 200, headers: { "Content-Type": "application/json" } },
  );
}

function modelHarness(): {
  test: Harness;
  calls: Array<{ url: string; headers: Headers; body: Record<string, unknown> }>;
  replies: string[];
  reasoning: string[];
} {
  const calls: Array<{ url: string; headers: Headers; body: Record<string, unknown> }> = [];
  const replies: string[] = [];
  const reasoning: string[] = [];
  const test = setup({
    env: { OPENAI_BASE_URL: "https://gateway.example/compat", OPENAI_API_KEY: SECRET },
    modelFetchImpl: async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      calls.push({
        url,
        headers: new Headers(init?.headers),
        body: JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>,
      });
      return modelReply(replies.shift() ?? "{}", reasoning.shift() ?? "deliberated");
    },
  });
  return { test, calls, replies, reasoning };
}

describe("the D1 session log", () => {
  it("logs a user message idempotently by request key and serves the internal mirror route", async () => {
    const test = setup();
    const session = await signedIn(test, "aria@example.com", "acct-aria");
    await insertSession(test, "sess-1", "item", "doc-1");

    const first = await call(test.app, "/api/review-sessions/sess-1/messages", {
      method: "POST",
      cookie: session,
      headers: { "Idempotency-Key": "key-1" },
      json: { text: "I think so." },
    });
    expect(first.status).toBe(200);
    const firstBody = (await first.json()) as {
      message: Record<string, unknown>;
      assistant: unknown;
      reply: unknown;
      session_id: string;
    };
    expect(firstBody).toMatchObject({
      ok: true,
      session_id: "sess-1",
      message: {
        session_id: "sess-1",
        ordinal: 1,
        request_key: "key-1",
        role: "user",
        actor_account_id: "acct-aria",
        text: "I think so.",
      },
      assistant: null,
      reply: null,
    });
    expect(String(firstBody.message.created_at)).toMatch(/^2026-12-15T/);

    const retry = await call(test.app, "/api/review-sessions/sess-1/messages", {
      method: "POST",
      cookie: session,
      headers: { "Idempotency-Key": "key-1" },
      json: { text: "A different retry body." },
    });
    expect(retry.status).toBe(200);
    expect(await retry.json()).toEqual(firstBody);
    const rows = await test.db.prepare("SELECT COUNT(*) AS count FROM messages").first<{ count: number }>();
    expect(rows?.count).toBe(1);

    const messages = await call(test.app, "/api/review-sessions/sess-1/messages", { cookie: session });
    expect(await messages.json()).toMatchObject({
      session_id: "sess-1",
      next: 1,
      messages: [{ ordinal: 1, request_key: "key-1", role: "user", text: "I think so." }],
    });

    expect((await call(test.app, "/internal/messages?since=0")).status).toBe(401);
    const pulled = await call(test.app, "/internal/messages?since=0", { bearer: "service-token" });
    expect(pulled.status).toBe(200);
    const pulledBody = (await pulled.json()) as {
      messages: Array<Record<string, unknown>>;
      next: number;
    };
    expect(pulledBody.messages).toHaveLength(1);
    expect(pulledBody.messages[0]).toMatchObject({
      seq: 1,
      session_id: "sess-1",
      ordinal: 1,
      request_key: "key-1",
      role: "user",
      actor_account_id: "acct-aria",
      text: "I think so.",
      thinking: null,
      session_kind: "import-review",
    });
    expect(pulledBody.next).toBe(1);
    const after = await call(test.app, `/internal/messages?since=${pulledBody.next}`, { bearer: "service-token" });
    expect(await after.json()).toEqual({ messages: [], next: 1 });
    expect((await call(test.app, "/internal/messages?since=bad", { bearer: "service-token" })).status).toBe(400);

    const missingKey = await call(test.app, "/api/review-sessions/sess-1/messages", {
      method: "POST",
      cookie: session,
      json: { text: "No key." },
    });
    expect(missingKey.status).toBe(400);
    const blank = await call(test.app, "/api/review-sessions/sess-1/messages", {
      method: "POST",
      cookie: session,
      headers: { "Idempotency-Key": "key-blank" },
      json: { text: "   " },
    });
    expect(blank.status).toBe(400);
    expect(
      (await call(test.app, "/api/review-sessions/sess-1/messages", { method: "POST", json: { text: "x" } })).status,
    ).toBe(401);
  });
});

describe("the Worker review chat", () => {
  it("runs the investigation against the published facts, logs both rows and keeps the key in the Worker", async () => {
    const { test, calls, replies, reasoning } = modelHarness();
    seedRelease(test);
    await insertSession(test, "sess-1", "person", "p-walter");
    const session = await signedIn(test, "aria@example.com", "acct-aria");
    replies.push(
      JSON.stringify({
        relevant: "true",
        contradiction: { found: "false", detail: "" },
        confidence: "think_so",
        note: "",
        findings: [
          {
            text: "The war record says Walter Whitlock died on 2 April 1917.",
            item_id: "item-war-record",
          },
        ],
        question: "Was this the Walter you remember?",
      }),
    );
    reasoning.push("deliberated");

    const response = await call(test.app, "/api/review-sessions/sess-1/messages", {
      method: "POST",
      cookie: session,
      headers: { "Idempotency-Key": "key-chat" },
      json: { text: "I think Walter died in the war." },
    });
    expect(response.status).toBe(200);
    const body = (await response.json()) as Record<string, unknown>;
    expect(body).toMatchObject({
      ok: true,
      session_id: "sess-1",
      message: { ordinal: 1, role: "user", request_key: "key-chat", text: "I think Walter died in the war." },
      assistant: { ordinal: 2, role: "assistant", request_key: null, actor_account_id: null },
      reply:
        "The documents show: The war record says Walter Whitlock died on 2 April 1917. Was this the Walter you remember?",
      relevant: "true",
      confidence: "think_so",
      question: "Was this the Walter you remember?",
    });
    expect(JSON.stringify(body)).not.toContain(SECRET);
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe("https://gateway.example/compat/chat/completions");
    expect(calls[0].headers.get("authorization")).toBe(`Bearer ${SECRET}`);
    expect(calls[0].body).toMatchObject({
      model: "dynamic/fallback2",
      temperature: 0.3,
      reasoning: { enabled: true },
      response_format: { type: "json_object" },
    });
    const messages = calls[0].body.messages as Array<{ role: string; content: string }>;
    expect(messages[0]).toEqual({ role: "system", content: reviewPrompt().system });
    expect(messages[1].content).toContain("The claim under review: whether Walter Whitlock was related to the family");
    expect(messages[1].content).toContain("Known family (the archive's attested facts):");
    expect(messages[1].content).toContain("The war record");
    expect(messages[1].content).toContain("[family] I think Walter died in the war.");

    const retry = await call(test.app, "/api/review-sessions/sess-1/messages", {
      method: "POST",
      cookie: session,
      headers: { "Idempotency-Key": "key-chat" },
      json: { text: "I think Walter died in the war." },
    });
    expect(retry.status).toBe(200);
    const retryBody = (await retry.json()) as Record<string, unknown>;
    expect(retryBody.message).toEqual(body.message);
    expect(retryBody.assistant).toEqual(body.assistant);
    expect(retryBody.reply).toBe(body.reply);
    expect(calls).toHaveLength(1);

    const traced = await test.db
      .prepare("SELECT ordinal, role, request_key, thinking FROM messages ORDER BY ordinal")
      .all<Record<string, unknown>>();
    expect(traced.results).toHaveLength(2);
    expect(traced.results[0]).toMatchObject({ ordinal: 1, role: "user", request_key: "key-chat", thinking: null });
    expect(traced.results[1]).toMatchObject({ ordinal: 2, role: "assistant", request_key: null });
    expect(String(traced.results[1].thinking)).toContain('"reasoning":"deliberated"');

    replies.push(
      JSON.stringify({
        relevant: "true",
        contradiction: { found: "false", detail: "" },
        confidence: "dont_know",
        note: "",
        findings: [],
        question: "What else do you remember?",
      }),
    );
    const second = await call(test.app, "/api/review-sessions/sess-1/messages", {
      method: "POST",
      cookie: session,
      headers: { "Idempotency-Key": "key-chat-2" },
      json: { text: "I don't remember more." },
    });
    expect(second.status).toBe(200);
    expect(calls).toHaveLength(2);
    const secondMessages = calls[1].body.messages as Array<{ role: string; content: string }>;
    expect(secondMessages[1].content).toContain("[family] I think Walter died in the war.");
    expect(secondMessages[1].content).toContain("[assistant reasoning]");
    expect(secondMessages[1].content).toContain(
      "[assistant] The documents show: The war record says Walter Whitlock died on 2 April 1917. Was this the Walter you remember?",
    );
    expect(secondMessages[1].content).toContain("[family] I don't remember more.");
  });

  it("refuses a person-targeted chat without a configured model client and keeps the worker key out of responses", async () => {
    const test = setup();
    seedRelease(test);
    await insertSession(test, "sess-1", "person", "p-walter");
    const session = await signedIn(test, "aria@example.com", "acct-aria");
    const response = await call(test.app, "/api/review-sessions/sess-1/messages", {
      method: "POST",
      cookie: session,
      headers: { "Idempotency-Key": "key-no-ai" },
      json: { text: "I think so." },
    });
    expect(response.status).toBe(503);
    expect(response.headers.get("content-type")).toContain("application/problem+json");
    expect(JSON.stringify(await response.json())).not.toContain("OPENAI");
  });
});

describe("the Worker identify request", () => {
  it("runs identification on the published transcript, queues an idempotent command and retries without a second model call", async () => {
    const { test, calls, replies } = modelHarness();
    seedRelease(test);
    const session = await signedIn(test, "aria@example.com", "acct-aria");
    replies.push(
      JSON.stringify({
        people: [
          { name: "Fern", match: "p-fern", quote: "Dear Fern" },
          { name: "Harriet", match: null, quote: "Harriet" },
        ],
        places: [{ name: "Mallowfield", match: null, quote: "Mallowfield" }],
      }),
    );
    const first = await call(test.app, "/api/items/doc-1/identify-requests", {
      method: "POST",
      cookie: session,
      headers: { "Idempotency-Key": "key-identify" },
      json: {},
    });
    expect(first.status).toBe(202);
    const body = (await first.json()) as { operation: string; status: string };
    expect(body.status).toBe("pending");
    expect(first.headers.get("location")).toBe(`/api/operations/${body.operation}`);
    expect(JSON.stringify(body)).not.toContain(SECRET);
    expect(calls).toHaveLength(1);
    expect(calls[0].headers.get("authorization")).toBe(`Bearer ${SECRET}`);
    const messages = calls[0].body.messages as Array<{ role: string; content: string }>;
    expect(messages[1].content).toContain("The document: A letter from Harriet (1971-05-01).");
    expect(messages[1].content).toContain(
      "The document's text, verbatim:\nDear Fern,\nWe swam at Mallowfield.\nHarriet",
    );

    const command = await test.db
      .prepare("SELECT actor_account_id, kind, target_kind, target_id, payload_json FROM commands WHERE command_id = ?")
      .bind(body.operation)
      .first<Record<string, unknown>>();
    expect(command).toMatchObject({
      actor_account_id: "acct-aria",
      kind: "item.identify",
      target_kind: "item",
      target_id: "doc-1",
    });
    const payload = JSON.parse(String(command?.payload_json)) as {
      item_id: string;
      people: Array<Record<string, unknown>>;
      places: Array<Record<string, unknown>>;
    };
    expect(payload.item_id).toBe("doc-1");
    expect(payload.people).toEqual([
      { id: "p-fern", name: "Fern", aliases: ["mamie"] },
      {
        id: "p-harriet",
        name: "Harriet",
        aliases: [],
        years: "—",
        relation: "Mentioned in A letter from Harriet",
        bio: "",
        status: "proposed",
        basis: { text: "Harriet", by: "the document", when: "1971-05-01" },
      },
    ]);
    expect(payload.places).toEqual([
      {
        id: "pl-mallowfield",
        name: "Mallowfield",
        note: "Mentioned in A letter from Harriet — location unknown.",
        precision: "",
        lat: null,
        lng: null,
        x: null,
        y: null,
        status: "proposed",
        basis: {
          text: "We swam at Mallowfield.",
          by: "the document",
          when: "1971-05-01",
        },
      },
    ]);

    const retry = await call(test.app, "/api/items/doc-1/identify-requests", {
      method: "POST",
      cookie: session,
      headers: { "Idempotency-Key": "key-identify" },
      json: {},
    });
    expect(retry.status).toBe(202);
    expect(((await retry.json()) as { operation: string }).operation).toBe(body.operation);
    expect(calls).toHaveLength(1);
    const count = await test.db.prepare("SELECT COUNT(*) AS count FROM commands").first<{ count: number }>();
    expect(count?.count).toBe(1);

    expect(
      (
        await call(test.app, "/api/items/missing/identify-requests", {
          method: "POST",
          cookie: session,
          headers: { "Idempotency-Key": "key-missing" },
          json: {},
        })
      ).status,
    ).toBe(404);
    expect(
      (
        await call(test.app, "/api/items/doc-1/identify-requests", {
          method: "POST",
          cookie: session,
          json: {},
        })
      ).status,
    ).toBe(400);
  });

  it("refuses identification without a configured model client", async () => {
    const test = setup();
    seedRelease(test);
    const session = await signedIn(test, "aria@example.com", "acct-aria");
    const response = await call(test.app, "/api/items/doc-1/identify-requests", {
      method: "POST",
      cookie: session,
      headers: { "Idempotency-Key": "key-no-ai" },
      json: {},
    });
    expect(response.status).toBe(503);
    expect(response.headers.get("content-type")).toContain("application/problem+json");
    const count = await test.db.prepare("SELECT COUNT(*) AS count FROM commands").first<{ count: number }>();
    expect(count?.count).toBe(0);
  });

  it("answers the identification resource with claims and overlays the pending proposals for the caller only", async () => {
    const { test, calls, replies } = modelHarness();
    seedRelease(test);
    const aria = await signedIn(test, "aria@example.com", "acct-aria");
    const other = await signedIn(test, "other@example.com", "acct-other");

    const before = await call(test.app, "/api/items/doc-1/identification", { cookie: aria });
    expect(before.status).toBe(200);
    const beforeBody = (await before.json()) as { item: Record<string, unknown> };
    expect(beforeBody).toMatchObject({ ok: true, item: { id: "doc-1" }, claims: [], pending: 0 });
    expect(beforeBody.item.identified).toBeUndefined();

    replies.push(
      JSON.stringify({
        people: [
          { name: "Fern", match: "p-fern", quote: "Dear Fern" },
          { name: "Harriet", match: null, quote: "Harriet" },
        ],
        places: [{ name: "Mallowfield", match: null, quote: "Mallowfield" }],
      }),
    );
    const requested = await call(test.app, "/api/items/doc-1/identify-requests", {
      method: "POST",
      cookie: aria,
      headers: { "Idempotency-Key": "key-identify-resource" },
      json: {},
    });
    expect(requested.status).toBe(202);
    expect(calls).toHaveLength(1);

    const after = await call(test.app, "/api/items/doc-1/identification", { cookie: aria });
    expect(after.status).toBe(200);
    const body = (await after.json()) as {
      item: { identified: boolean; people: Array<{ id: string; status: string }>; places: Array<{ id: string }> };
      people: Array<{ id: string; name: string }>;
      places: Array<{ id: string; name: string; status?: string }>;
      claims: Array<{
        id: string;
        assertion: { subject: { id: string; name: string; kind: string } };
        source: { quote: string };
        questions: { identity: string; disposition: string };
      }>;
      pending: number;
    };
    expect(body.ok).toBe(true);
    expect(body.item.identified).toBe(true);
    expect(body.item.people.map((ref) => [ref.id, ref.status])).toEqual([
      ["p-fern", "proposed"],
      ["p-harriet", "proposed"],
    ]);
    expect(body.item.places.map((ref) => [ref.id, ref.status])).toEqual([["pl-mallowfield", "proposed"]]);
    expect(body.people.map((person) => [person.id, person.name])).toEqual([
      ["p-fern", "Fern"],
      ["p-harriet", "Harriet"],
    ]);
    expect(body.places.map((place) => [place.id, place.name])).toEqual([["pl-mallowfield", "Mallowfield"]]);
    expect(body.claims.map((claim) => claim.assertion.subject.id)).toEqual(["p-fern", "p-harriet", "pl-mallowfield"]);
    expect(body.claims.map((claim) => claim.questions.identity)).toEqual([
      "Who is Fern?",
      "Who is Harriet?",
      "What is Mallowfield?",
    ]);
    expect(body.claims[2].source.quote).toBe("We swam at Mallowfield.");
    expect(body.pending).toBe(3);

    const item = await call(test.app, "/api/items/doc-1", { cookie: aria });
    expect(await item.json()).toMatchObject({
      id: "doc-1",
      identified: true,
      refs: {
        people: [
          { id: "p-fern", status: "proposed" },
          { id: "p-harriet", status: "proposed" },
        ],
        places: [{ id: "pl-mallowfield", status: "proposed" }],
      },
    });

    const otherResource = await call(test.app, "/api/items/doc-1/identification", { cookie: other });
    const otherBody = (await otherResource.json()) as { item: Record<string, unknown> };
    expect(otherBody).toMatchObject({
      item: { id: "doc-1" },
      people: [],
      places: [],
      claims: [],
      pending: 0,
    });
    expect(otherBody.item.identified).toBeUndefined();
  });

  it("queues an estimated identity decision with the family's words and answers the projected result", async () => {
    const { test, replies } = modelHarness();
    seedRelease(test);
    const aria = await signedIn(test, "aria@example.com", "acct-aria");
    replies.push(
      JSON.stringify({
        people: [{ name: "Harriet", match: null, quote: "Harriet" }],
        places: [{ name: "Mallowfield", match: null, quote: "Mallowfield" }],
      }),
    );
    expect(
      (
        await call(test.app, "/api/items/doc-1/identify-requests", {
          method: "POST",
          cookie: aria,
          headers: { "Idempotency-Key": "key-decide-setup" },
          json: {},
        })
      ).status,
    ).toBe(202);

    const basis = { text: "my cousin", by: "Aria", when: "2026-12-16" };
    const decided = await call(test.app, "/api/items/doc-1/refs/p-harriet", {
      method: "PATCH",
      cookie: aria,
      headers: { "Idempotency-Key": "key-harriet-guess" },
      json: { decision: "estimated", basis },
    });
    expect(decided.status).toBe(202);
    expect(await decided.json()).toMatchObject({
      kind: "person",
      entity: { id: "p-harriet", name: "Harriet", status: "estimated", basis },
      message: "Done — I've recorded Harriet as a guess: 'my cousin'.",
      pending: 1,
    });
    const command = await test.db
      .prepare("SELECT kind, payload_json FROM commands WHERE idempotency_key = ?")
      .bind("key-harriet-guess")
      .first<Record<string, unknown>>();
    expect(command).toMatchObject({ kind: "identity.decide" });
    expect(JSON.parse(String(command?.payload_json))).toEqual({
      ref_id: "p-harriet",
      decision: "estimated",
      basis,
    });

    const after = await call(test.app, "/api/items/doc-1/identification", { cookie: aria });
    const body = (await after.json()) as {
      people: Array<{ id: string; status?: string; basis?: Record<string, string> }>;
      claims: Array<{ assertion: { subject: { id: string } } }>;
      pending: number;
    };
    expect(body.people.find((person) => person.id === "p-harriet")).toMatchObject({
      status: "estimated",
      basis,
    });
    expect(body.claims.map((claim) => claim.assertion.subject.id)).toEqual(["pl-mallowfield"]);
    expect(body.pending).toBe(1);

    const missingBasis = await call(test.app, "/api/items/doc-1/refs/pl-mallowfield", {
      method: "PATCH",
      cookie: aria,
      headers: { "Idempotency-Key": "key-mallowfield-no-basis" },
      json: { decision: "estimated" },
    });
    expect(missingBasis.status).toBe(422);

    const deleted = await call(test.app, "/api/items/doc-1/refs/pl-mallowfield", {
      method: "PATCH",
      cookie: aria,
      headers: { "Idempotency-Key": "key-mallowfield-delete" },
      json: { decision: "delete" },
    });
    expect(deleted.status).toBe(202);
    expect(await deleted.json()).toMatchObject({
      kind: "place",
      entity: { id: "pl-mallowfield", gone: true },
      message: "Done — Mallowfield is not recorded after all.",
      pending: 0,
    });
  });
});

const IMPORT_SESSION = {
  imports: [
    {
      id: "import-documents",
      kind: "import-review",
      title: "The document import",
      status: "pending",
      current: null,
      attempts: [],
    },
  ],
};

describe("the remote import review", () => {
  it("records the walk, runs the review investigation and projects the decision for the caller only", async () => {
    const { test, calls, replies } = modelHarness();
    seedRelease(test, { "imports.json": IMPORT_SESSION });
    const aria = await signedIn(test, "aria@example.com", "acct-aria");
    const other = await signedIn(test, "other@example.com", "acct-other");

    const started = await call(test.app, "/api/review-sessions/import-documents/start", {
      method: "POST",
      cookie: aria,
    });
    expect(started.status).toBe(200);
    expect(await started.json()).toEqual({ ok: true, messages: [] });

    const recorded = await call(test.app, "/api/review-sessions/import-documents/messages", {
      method: "POST",
      cookie: aria,
      headers: { "Idempotency-Key": "key-claim" },
      json: {
        role: "assistant",
        kind: "import-review",
        subject_kind: "batch",
        text: "Next: Walter Whitlock. Does that fit what you remember?",
      },
    });
    expect(recorded.status).toBe(200);
    expect(await recorded.json()).toMatchObject({
      ok: true,
      message: {
        role: "assistant",
        text: "Next: Walter Whitlock. Does that fit what you remember?",
      },
    });

    replies.push(
      JSON.stringify({
        relevant: "true",
        contradiction: { found: "false", detail: "" },
        confidence: "think_so",
        note: "fine",
        findings: [],
        question: "What makes you think so?",
      }),
    );
    const chat = await call(test.app, "/api/review-sessions/import-documents/messages", {
      method: "POST",
      cookie: aria,
      headers: { "Idempotency-Key": "key-text" },
      json: {
        person_id: "p-walter",
        kind: "import-review",
        subject_kind: "batch",
        text: "I think Walter died in the war.",
      },
    });
    expect(chat.status).toBe(200);
    expect(await chat.json()).toMatchObject({
      ok: true,
      reply: "What makes you think so?",
      relevant: "true",
      confidence: "think_so",
      question: "What makes you think so?",
    });
    expect(calls).toHaveLength(1);

    const resumed = await call(test.app, "/api/review-sessions/import-documents/start", {
      method: "POST",
      cookie: aria,
    });
    expect(await resumed.json()).toEqual({
      ok: true,
      messages: [
        "Next: Walter Whitlock. Does that fit what you remember?",
        "I think Walter died in the war.",
        "What makes you think so?",
      ],
    });

    const decided = await call(test.app, "/api/review-sessions/import-documents/decisions", {
      method: "POST",
      cookie: aria,
      headers: { "Idempotency-Key": "key-decide" },
      json: { person_id: "p-walter", decision: "attested" },
    });
    expect(decided.status).toBe(202);
    const decidedBody = (await decided.json()) as {
      person: Record<string, unknown>;
      message: string;
      pending: number;
      operation: string;
    };
    expect(decidedBody).toMatchObject({
      person: { id: "p-walter", name: "Walter Whitlock" },
      message: "Done — Walter Whitlock joins the tree as a fact.",
      pending: 0,
    });
    expect(decidedBody.person.status).toBeUndefined();

    const command = await test.db
      .prepare("SELECT kind, target_kind, target_id, payload_json FROM commands WHERE idempotency_key = ?")
      .bind("key-decide")
      .first<Record<string, unknown>>();
    expect(command).toMatchObject({
      kind: "review.decide",
      target_kind: "person",
      target_id: "p-walter",
    });
    expect(JSON.parse(String(command?.payload_json))).toMatchObject({
      session_id: "import-documents",
      person_id: "p-walter",
      decision: "attested",
    });

    const messages = await call(test.app, "/api/review-sessions/import-documents/messages", { cookie: aria });
    const messageRows = (await messages.json()) as { messages: Array<Record<string, unknown>> };
    expect(messageRows.messages.at(-1)).toMatchObject({
      role: "assistant",
      text: "Done — Walter Whitlock joins the tree as a fact.",
    });

    const ariaPeople = await call(test.app, "/api/people?limit=500", { cookie: aria });
    const ariaPerson = (await ariaPeople.json()) as { items: Array<Record<string, unknown>> };
    const ariaWalter = ariaPerson.items.find((person) => person.id === "p-walter");
    expect(ariaWalter?.status).toBeUndefined();
    const otherPeople = await call(test.app, "/api/people?limit=500", { cookie: other });
    const otherPerson = (await otherPeople.json()) as { items: Array<Record<string, unknown>> };
    expect(otherPerson.items.find((person) => person.id === "p-walter")?.status).toBe("proposed");

    const ariaImports = await call(test.app, "/api/imports", { cookie: aria });
    const ariaSessions = (await ariaImports.json()) as { imports: Array<Record<string, unknown>> };
    expect(ariaSessions.imports[0]).toMatchObject({
      id: "import-documents",
      status: "reviewed",
      current: null,
      attempts: [
        {
          decisions: [
            {
              person_id: "p-walter",
              decision: "attested",
              last: true,
            },
          ],
        },
      ],
    });
    const otherImports = await call(test.app, "/api/imports/import-documents", { cookie: other });
    expect(await otherImports.json()).toMatchObject({
      id: "import-documents",
      status: "pending",
      attempts: [],
    });
  });

  it("queues an estimated review decision with the family's words and validates the request", async () => {
    const test = setup();
    seedRelease(test, { "imports.json": IMPORT_SESSION });
    const aria = await signedIn(test, "aria@example.com", "acct-aria");
    const basis = { text: "Mum told me so", by: "Aria", when: "2026-12-19" };
    const decided = await call(test.app, "/api/review-sessions/import-documents/decisions", {
      method: "POST",
      cookie: aria,
      headers: { "Idempotency-Key": "key-estimate" },
      json: { person_id: "p-walter", decision: "estimated", basis },
    });
    expect(decided.status).toBe(202);
    const decidedBody = (await decided.json()) as {
      operation: string;
      person: Record<string, unknown>;
      message: string;
      pending: number;
    };
    expect(decidedBody).toMatchObject({
      person: { id: "p-walter", status: "estimated", basis },
      message: "Done — I've recorded Walter Whitlock as a guess: 'Mum told me so'.",
      pending: 0,
    });

    const people = await call(test.app, "/api/people/p-walter", { cookie: aria });
    expect(await people.json()).toMatchObject({ id: "p-walter", status: "estimated", basis });

    const retry = await call(test.app, "/api/review-sessions/import-documents/decisions", {
      method: "POST",
      cookie: aria,
      headers: { "Idempotency-Key": "key-estimate" },
      json: { person_id: "p-walter", decision: "estimated", basis },
    });
    expect(retry.status).toBe(202);
    expect(((await retry.json()) as { operation: string }).operation).toBe(decidedBody.operation);
    const commands = await test.db
      .prepare("SELECT COUNT(*) AS count FROM commands WHERE kind = 'review.decide'")
      .first<{ count: number }>();
    expect(commands?.count).toBe(1);
    const messages = await test.db
      .prepare("SELECT COUNT(*) AS count FROM messages WHERE role = 'assistant'")
      .first<{ count: number }>();
    expect(messages?.count).toBe(1);

    const missingBasis = await call(test.app, "/api/review-sessions/import-documents/decisions", {
      method: "POST",
      cookie: aria,
      headers: { "Idempotency-Key": "key-bad-basis" },
      json: { person_id: "p-walter", decision: "estimated" },
    });
    expect(missingBasis.status).toBe(422);
    const badDecision = await call(test.app, "/api/review-sessions/import-documents/decisions", {
      method: "POST",
      cookie: aria,
      headers: { "Idempotency-Key": "key-bad-decision" },
      json: { person_id: "p-walter", decision: "maybe" },
    });
    expect(badDecision.status).toBe(422);
    const missingKey = await call(test.app, "/api/review-sessions/import-documents/decisions", {
      method: "POST",
      cookie: aria,
      json: { person_id: "p-walter", decision: "attested" },
    });
    expect(missingKey.status).toBe(400);
    const missingSession = await call(test.app, "/api/review-sessions/no-such-session/decisions", {
      method: "POST",
      cookie: aria,
      headers: { "Idempotency-Key": "key-missing-session" },
      json: { person_id: "p-walter", decision: "attested" },
    });
    expect(missingSession.status).toBe(404);
  });
});
