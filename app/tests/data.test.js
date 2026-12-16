import { afterEach, describe, expect, it, vi } from "vitest";
import { documentsToReview, loadBootstrap, loadSearch, loadTranscripts } from "../data.js";

afterEach(() => vi.unstubAllGlobals());

describe("the bootstrap read", () => {
  it("surfaces the operator's remedy, not an internal status code", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: false,
        status: 503,
        json: async () => ({
          error: "the archive projection is not published",
          detail: "run loft publish",
        }),
      })),
    );
    await expect(loadBootstrap()).rejects.toThrow("run loft publish");
  });
});

describe("the private layer's refusal", () => {
  it("tells a signed-in stranger apart from nobody signed in", async () => {
    // 401 = nobody signed in (the sign-in gate); 403 = signed in, not family.
    // Both must never read as "the archive is empty".
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: false,
        status: 403,
        json: async () => ({ error: "not on this archive's family list" }),
      })),
    );
    expect(await loadBootstrap()).toEqual({ signedIn: true, notAMember: true });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ ok: false, status: 401, json: async () => ({}) })),
    );
    expect(await loadBootstrap()).toEqual({ signedIn: false });
  });
});

describe("the remote release data base", () => {
  it("walks the release files served by the Worker and reads text and search from that base", async () => {
    const fetchMock = vi.fn(async (url) => {
      if (url === "/api/bootstrap") {
        return { ok: false, status: 404, json: async () => ({}) };
      }
      if (url === "/api/auth/me") {
        return {
          ok: true,
          status: 200,
          json: async () => ({ authenticated: true, email: "aria@example.com", person: "p-aria" }),
        };
      }
      if (url === "/api/release") {
        return { ok: true, status: 200, json: async () => ({ release: "20261215T120000000000Z" }) };
      }
      const bodies = {
        "/api/release/index.json": { generated: "2026-12-15", items: [] },
        "/api/release/people.json": { people: [], relationships: [] },
        "/api/release/places.json": { places: [] },
        "/api/release/themes.json": { themes: [] },
        "/api/release/transcripts.json": { "letter-1": "Hello" },
        "/api/release/search.json": { documents: [] },
      };
      if (url === "/api/release/imports.json" || url === "/api/release/continuity.json") {
        return { ok: false, status: 404, json: async () => ({}) };
      }
      if (url in bodies) {
        return { ok: true, status: 200, json: async () => bodies[url] };
      }
      throw new Error(`unexpected fetch ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    const answer = await loadBootstrap();
    expect(answer.signedIn).toBe(true);
    expect(answer.state.continuity).toBeNull();
    expect(answer.state.imports).toEqual([]);
    expect(await loadTranscripts()).toEqual({ "letter-1": "Hello" });
    expect(await loadSearch()).toEqual({ documents: [] });
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/bootstrap",
      "/api/auth/me",
      "/api/release",
      "/api/release/index.json",
      "/api/release/people.json",
      "/api/release/places.json",
      "/api/release/themes.json",
      "/api/release/imports.json",
      "/api/release/continuity.json",
      "/api/release/transcripts.json",
      "/api/release/search.json",
    ]);
  });

  it("reports a missing published release instead of failing on a data file", async () => {
    const fetchMock = vi.fn(async (url) => {
      if (url === "/api/bootstrap") return { ok: false, status: 404, json: async () => ({}) };
      if (url === "/api/auth/me") {
        return {
          ok: true,
          status: 200,
          json: async () => ({ authenticated: true, email: "aria@example.com", person: "p-aria" }),
        };
      }
      if (url === "/api/release") {
        return {
          ok: false,
          status: 404,
          json: async () => ({ detail: "no read-model release has been published" }),
        };
      }
      throw new Error(`unexpected fetch ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    await expect(loadBootstrap()).rejects.toThrow("no read-model release has been published");
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(["/api/bootstrap", "/api/auth/me", "/api/release"]);
  });
});

describe("the front door's transcripts count", () => {
  it("counts the documents whose row check is part-done", () => {
    // the hub lists a part-checked document under documents_partial: its
    // checked pages are already reviewable, so counting only the fully
    // checked ones made a half-checked batch contribute nothing
    const batches = [
      { status: "review", documents_ready: [0], documents_partial: [1, 2] },
      { status: "confirmed", documents_ready: [3], documents_partial: [4] },
    ];
    expect(documentsToReview(batches)).toBe(3);
  });
});
