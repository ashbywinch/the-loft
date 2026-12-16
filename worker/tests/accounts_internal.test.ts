// @vitest-environment node
import { afterEach, describe, expect, it } from "vitest";

import { ConfigError, WorkerConfig } from "../src/config";
import type { Env } from "../src/config";
import { call, createHarness, invite, type Harness } from "./support";

let harness: Harness | null = null;

function setup(): Harness {
  harness = createHarness();
  return harness;
}

afterEach(() => {
  harness?.close();
  harness = null;
});

describe("the internal accounts API", () => {
  it("requires the Worker service token on every internal route", async () => {
    const test = setup();
    for (const [path, options] of [
      ["/internal/accounts", {}],
      ["/internal/accounts", { method: "POST", json: { email: "aria@example.com" } }],
      ["/internal/accounts/acct-1/person", { method: "POST", json: { person_id: "p-aria" } }],
      ["/internal/accounts/acct-1/disable", { method: "POST" }],
      ["/internal/accounts/acct-1/enable", { method: "POST" }],
    ] as const) {
      const missing = await call(test.app, path, options);
      expect(missing.status).toBe(401);
      expect(missing.headers.get("content-type")).toContain("application/problem+json");
      const wrong = await call(test.app, path, { ...options, bearer: "wrong-token" });
      expect(wrong.status).toBe(401);
    }
    const allowed = await call(test.app, "/internal/accounts", { bearer: "service-token" });
    expect(allowed.status).toBe(200);
    expect(await allowed.json()).toEqual({ accounts: [] });
  });

  it("invites, lists, links a person, disables and enables an account", async () => {
    const test = setup();
    const created = await invite(test, "Aria@Example.com", { role: "owner", account_id: "acct-aria" });
    expect(created.status).toBe(201);
    const account = (await created.json()) as Record<string, unknown>;
    expect(account).toMatchObject({
      account_id: "acct-aria",
      email: "aria@example.com",
      subject: null,
      person_id: null,
      role: "owner",
      status: "invited",
      activated_at: null,
      last_seen_at: null,
    });
    expect(account.invited_at).toBe("2026-12-15T12:00:00.000Z");
    expect(account.updated_at).toBe("2026-12-15T12:00:00.000Z");

    const duplicate = await invite(test, "ARIA@example.com");
    expect(duplicate.status).toBe(409);
    const duplicateId = await invite(test, "other@example.com", { account_id: "acct-aria" });
    expect(duplicateId.status).toBe(409);
    const malformed = await invite(test, "not-an-email");
    expect(malformed.status).toBe(400);
    const badRole = await invite(test, "other@example.com", { role: "admin" });
    expect(badRole.status).toBe(400);

    const linked = await call(test.app, "/internal/accounts/acct-aria/person", {
      method: "POST",
      bearer: "service-token",
      json: { person_id: "p-aria" },
    });
    expect(linked.status).toBe(200);
    expect(await linked.json()).toMatchObject({ account_id: "acct-aria", person_id: "p-aria" });
    const badPerson = await call(test.app, "/internal/accounts/acct-aria/person", {
      method: "POST",
      bearer: "service-token",
      json: { person_id: "not a person id" },
    });
    expect(badPerson.status).toBe(400);
    const missing = await call(test.app, "/internal/accounts/acct-missing/person", {
      method: "POST",
      bearer: "service-token",
      json: { person_id: "p-aria" },
    });
    expect(missing.status).toBe(404);

    test.advance(5);
    const disabled = await call(test.app, "/internal/accounts/acct-aria/disable", {
      method: "POST",
      bearer: "service-token",
    });
    expect(disabled.status).toBe(200);
    expect(await disabled.json()).toMatchObject({ status: "disabled", person_id: "p-aria" });
    const enabled = await call(test.app, "/internal/accounts/acct-aria/enable", {
      method: "POST",
      bearer: "service-token",
    });
    expect(enabled.status).toBe(200);
    expect(await enabled.json()).toMatchObject({ status: "invited" });

    const listed = await call(test.app, "/internal/accounts", { bearer: "service-token" });
    expect(listed.status).toBe(200);
    const body = (await listed.json()) as { accounts: Array<Record<string, unknown>> };
    expect(body.accounts).toHaveLength(1);
    expect(body.accounts[0]).toMatchObject({ account_id: "acct-aria", person_id: "p-aria" });
  });

  it("accepts stable account ids with underscores", async () => {
    const test = setup();
    const created = await invite(test, "under@example.com", { account_id: "acct_under_1" });
    expect(created.status).toBe(201);
    expect(await created.json()).toMatchObject({ account_id: "acct_under_1" });
  });

  it("filters the account list by the updated_at cursor", async () => {
    const test = setup();
    const first = (await (await invite(test, "first@example.com", { account_id: "acct-first" })).json()) as Record<
      string,
      unknown
    >;
    test.advance(10);
    const second = (await (await invite(test, "second@example.com", { account_id: "acct-second" })).json()) as Record<
      string,
      unknown
    >;
    const since = await call(test.app, `/internal/accounts?since=${encodeURIComponent(String(second.updated_at))}`, {
      bearer: "service-token",
    });
    const body = (await since.json()) as { accounts: Array<Record<string, unknown>> };
    expect(body.accounts.map((account) => account.account_id)).toEqual(["acct-second"]);
    expect(first.account_id).toBe("acct-first");
  });

  it("names the missing configuration at startup instead of serving forgeable sessions", () => {
    expect(() => new WorkerConfig({} as Env)).toThrow(ConfigError);
    expect(() => new WorkerConfig({} as Env)).toThrow(/DB.*GOOGLE_CLIENT_ID.*WORKER_SERVICE_TOKEN/);
  });
});
