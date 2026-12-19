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

let harness: Harness | null = null;

function setup(): Harness {
  harness = createHarness();
  return harness;
}

afterEach(() => {
  harness?.close();
  harness = null;
});

function manifestFor(release: string, seq: number, publishedAt: string, files: Record<string, string>): string {
  const entries: Record<string, { sha256: string; size: number }> = {};
  for (const [path, body] of Object.entries(files)) {
    entries[path] = { sha256: createHash("sha256").update(body).digest("hex"), size: Buffer.byteLength(body) };
  }
  return JSON.stringify({
    schema: 1,
    release,
    seq,
    published_at: publishedAt,
    files: entries,
    content: [],
  });
}

async function signedInSession(test: Harness): Promise<string> {
  const invited = await invite(test, "aria@example.com");
  expect(invited.status).toBe(201);
  const callback = await completeLogin(test, await startLogin(test), {
    email: "aria@example.com",
    sub: "google-sub-1",
  });
  expect(callback.status).toBe(302);
  const session = cookieValue(setCookies(callback), "session");
  expect(session).toBeTruthy();
  return cookieHeader("session", session!);
}

describe("the read-model release served by the Worker", () => {
  it("requires a signed-in session and returns 404 before any release exists", async () => {
    const test = setup();
    const anonymous = await call(test.app, "/api/release");
    expect(anonymous.status).toBe(401);
    const session = await signedInSession(test);
    const missing = await call(test.app, "/api/release", { cookie: session });
    expect(missing.status).toBe(404);
    const missingFile = await call(test.app, "/api/release/index.json", { cookie: session });
    expect(missingFile.status).toBe(404);
  });

  it("serves the newest folder with a manifest and ignores a partial newer upload", async () => {
    const test = setup();
    const session = await signedInSession(test);
    const oldRelease = "20261215T110000000000Z";
    const newRelease = "20261215T120000000000Z";
    const oldIndex = '{"release":"old"}';
    const oldManifest = manifestFor(oldRelease, 7, "2026-12-15T11:00:00.000Z", { "index.json": oldIndex });
    test.bucket.seed(`releases/${oldRelease}/index.json`, oldIndex);
    test.bucket.seed(`releases/${oldRelease}/manifest.json`, oldManifest);
    test.bucket.seed(`releases/${newRelease}/index.json`, '{"release":"new"}');
    test.bucket.seed(`releases/${oldRelease}/unlisted.json`, '{"secret":true}');

    const meta = await call(test.app, "/api/release", { cookie: session });
    expect(meta.status).toBe(200);
    expect(await meta.json()).toEqual({
      release: oldRelease,
      seq: 7,
      published_at: "2026-12-15T11:00:00.000Z",
      manifest_url: "/api/release/manifest.json",
      continuity: null,
    });
    const index = await call(test.app, "/api/release/index.json", { cookie: session });
    expect(index.status).toBe(200);
    expect(index.headers.get("x-published-at")).toBe("2026-12-15T11:00:00.000Z");
    expect(await index.text()).toBe(oldIndex);
    const manifest = await call(test.app, "/api/release/manifest.json", { cookie: session });
    expect(manifest.status).toBe(200);
    expect(await manifest.text()).toBe(oldManifest);
    const unlisted = await call(test.app, "/api/release/unlisted.json", { cookie: session });
    expect(unlisted.status).toBe(404);

    const newIndex = '{"release":"new"}';
    test.bucket.seed(
      `releases/${newRelease}/manifest.json`,
      manifestFor(newRelease, 8, "2026-12-15T12:00:00.000Z", { "index.json": newIndex }),
    );
    const current = await call(test.app, "/api/release", { cookie: session });
    expect(await current.json()).toMatchObject({ release: newRelease, seq: 8 });
    const served = await call(test.app, "/api/release/index.json", { cookie: session });
    expect(await served.text()).toBe(newIndex);
  });

  it("reports the live release on the service-token internal route", async () => {
    const test = setup();
    const anonymous = await call(test.app, "/internal/release");
    expect(anonymous.status).toBe(401);
    const wrong = await call(test.app, "/internal/release", { bearer: "wrong" });
    expect(wrong.status).toBe(401);
    const missing = await call(test.app, "/internal/release", { bearer: "service-token" });
    expect(missing.status).toBe(404);

    const release = "20261215T110000000000Z";
    test.bucket.seed(
      `releases/${release}/manifest.json`,
      manifestFor(release, 9, "2026-12-15T11:00:00.000Z", { "index.json": "{}" }),
    );
    const current = await call(test.app, "/internal/release", { bearer: "service-token" });
    expect(current.status).toBe(200);
    expect(await current.json()).toEqual({
      release,
      seq: 9,
      published_at: "2026-12-15T11:00:00.000Z",
    });
  });

  it("exposes the LAN auth aliases for the static app and logs out through /api/auth/logout", async () => {
    const test = setup();
    const login = await call(test.app, "/api/auth/login");
    expect(await login.json()).toEqual({ auth_url: "https://loft.example/auth/google" });
    const anonymousMe = await call(test.app, "/api/auth/me");
    expect(await anonymousMe.json()).toEqual({ authenticated: false });

    const session = await signedInSession(test);
    const me = await call(test.app, "/api/auth/me", { cookie: session });
    expect(await me.json()).toMatchObject({
      authenticated: true,
      email: "aria@example.com",
      person: null,
      is_family: true,
    });

    const logout = await call(test.app, "/api/auth/logout", { method: "POST", cookie: session });
    expect(logout.status).toBe(200);
    expect((await call(test.app, "/api/release", { cookie: session })).status).toBe(401);
    expect(await (await call(test.app, "/api/auth/me", { cookie: session })).json()).toEqual({
      authenticated: false,
    });
  });

  it("refuses path traversal and reports a corrupt manifest loudly", async () => {
    const test = setup();
    const session = await signedInSession(test);
    const release = "20261215T110000000000Z";
    test.bucket.seed(`releases/${release}/index.json`, "{}");
    test.bucket.seed(
      `releases/${release}/manifest.json`,
      manifestFor(release, 1, "2026-12-15T11:00:00.000Z", { "index.json": "{}" }),
    );
    const traversal = await call(test.app, "/api/release/..%2Fsecret", { cookie: session });
    expect(traversal.status).toBe(400);
    expect(traversal.headers.get("content-type")).toContain("application/problem+json");

    test.bucket.seed(`releases/${release}/manifest.json`, "not json");
    const corrupt = await call(test.app, "/api/release", { cookie: session });
    expect(corrupt.status).toBe(502);
    expect(corrupt.headers.get("content-type")).toContain("application/problem+json");
  });
});
