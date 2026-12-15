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

async function signIn(test: Harness, email: string, sub: string, accountId?: string): Promise<Response> {
  const invited = await invite(test, email, accountId ? { account_id: accountId } : {});
  expect(invited.status).toBe(201);
  const attempt = await startLogin(test);
  return completeLogin(test, attempt, { email, sub });
}

describe("the Worker's Google OAuth flow", () => {
  it("signs an invited account in with PKCE, binds the subject and gates /api and /img", async () => {
    const test = setup();
    const invited = await invite(test, "aria@example.com", { account_id: "acct-aria", role: "owner" });
    expect(invited.status).toBe(201);

    const attempt = await startLogin(test);
    expect(attempt.response.status).toBe(302);
    expect(attempt.setCookieHeaders).toHaveLength(1);
    expect(attempt.setCookieHeaders[0]).toContain("loft_oauth=");
    expect(attempt.setCookieHeaders[0]).toContain("HttpOnly");
    expect(attempt.setCookieHeaders[0]).toContain("Secure");
    expect(attempt.setCookieHeaders[0]).toContain("SameSite=Lax");
    expect(attempt.setCookieHeaders[0]).toContain("Path=/auth");
    const url = attempt.authorizationUrl;
    expect(url.origin + url.pathname).toBe("https://accounts.google.com/o/oauth2/v2/auth");
    expect(url.searchParams.get("client_id")).toBe("client-id");
    expect(url.searchParams.get("redirect_uri")).toBe("https://loft.example/auth/callback");
    expect(url.searchParams.get("response_type")).toBe("code");
    expect(url.searchParams.get("scope")).toBe("openid email profile");
    expect(url.searchParams.get("state")).toBe(attempt.state);
    expect(url.searchParams.get("nonce")).toBe(attempt.nonce);
    expect(url.searchParams.get("prompt")).toBe("select_account");
    expect(url.searchParams.get("code_challenge_method")).toBe("S256");
    const expectedChallenge = createHash("sha256").update(attempt.verifier).digest("base64url");
    expect(url.searchParams.get("code_challenge")).toBe(expectedChallenge);

    const callback = await completeLogin(test, attempt, { email: "Aria@Example.com", sub: "google-sub-1" });
    expect(callback.status).toBe(302);
    expect(callback.headers.get("location")).toBe("https://loft.example/");
    const cookies = setCookies(callback);
    expect(cookies.some((cookie) => cookie.startsWith("loft_oauth=;") && cookie.includes("Max-Age=0"))).toBe(true);
    const sessionCookie = cookieValue(cookies, "session");
    expect(sessionCookie).toBeTruthy();
    expect(sessionCookie).not.toContain(".");
    const sessionHeader = cookies.find((cookie) => cookie.startsWith("session="));
    expect(sessionHeader).toContain("HttpOnly");
    expect(sessionHeader).toContain("Secure");
    expect(sessionHeader).toContain("SameSite=Lax");
    expect(sessionHeader).toContain("Path=/");
    expect(sessionHeader).toContain("Max-Age=43200");

    expect(test.google.tokenRequests).toHaveLength(1);
    const tokenRequest = test.google.tokenRequests[0];
    expect(tokenRequest.get("code")).toBe("test-code");
    expect(tokenRequest.get("client_id")).toBe("client-id");
    expect(tokenRequest.get("client_secret")).toBe("client-secret");
    expect(tokenRequest.get("redirect_uri")).toBe("https://loft.example/auth/callback");
    expect(tokenRequest.get("grant_type")).toBe("authorization_code");
    expect(tokenRequest.get("code_verifier")).toBe(attempt.verifier);

    const accounts = (await (await call(test.app, "/internal/accounts", { bearer: "service-token" })).json()) as {
      accounts: Array<Record<string, unknown>>;
    };
    expect(accounts.accounts[0]).toMatchObject({
      account_id: "acct-aria",
      email: "aria@example.com",
      subject: "google-sub-1",
      status: "active",
      last_seen_at: "2026-12-15T12:00:00.000Z",
    });

    const session = cookieHeader("session", sessionCookie!);
    const anonymousApi = await call(test.app, "/api/batches");
    expect(anonymousApi.status).toBe(401);
    expect(anonymousApi.headers.get("content-type")).toContain("application/problem+json");
    expect((await call(test.app, "/api/batches", { cookie: session })).status).toBe(404);
    expect((await call(test.app, "/img/abc", {})).status).toBe(401);
    expect((await call(test.app, "/img/abc", { cookie: session })).status).toBe(404);
    expect((await call(test.app, "/health")).status).toBe(200);
  });

  it("refuses an uninvited email with 403 and a log line", async () => {
    const test = setup();
    await invite(test, "aria@example.com");
    const attempt = await startLogin(test);
    const callback = await completeLogin(test, attempt, { email: "stranger@example.com", sub: "google-sub-x" });
    expect(callback.status).toBe(403);
    expect(callback.headers.get("content-type")).toContain("application/problem+json");
    const body = (await callback.json()) as Record<string, unknown>;
    expect(body).toMatchObject({ status: 403, title: "Forbidden" });
    expect(cookieValue(setCookies(callback), "session")).toBeNull();
    expect(test.logger.warnings).toContain(
      "remote auth: refused sign-in for stranger@example.com — not an invited account",
    );
    const accounts = (await (await call(test.app, "/internal/accounts", { bearer: "service-token" })).json()) as {
      accounts: unknown[];
    };
    expect(accounts.accounts).toHaveLength(1);
  });

  it("revokes sessions at logout and on disabling the account", async () => {
    const test = setup();
    const callback = await signIn(test, "aria@example.com", "google-sub-1", "acct-aria");
    expect(callback.status).toBe(302);
    const sessionCookie = cookieValue(setCookies(callback), "session")!;
    const session = cookieHeader("session", sessionCookie);
    expect((await call(test.app, "/api/batches", { cookie: session })).status).toBe(404);

    const logout = await call(test.app, "/auth/logout", { method: "POST", cookie: session });
    expect(logout.status).toBe(200);
    expect(await logout.json()).toEqual({ ok: true });
    expect((await call(test.app, "/api/batches", { cookie: session })).status).toBe(401);

    const second = await startLogin(test);
    const signedInAgain = await completeLogin(test, second, { email: "aria@example.com", sub: "google-sub-1" });
    expect(signedInAgain.status).toBe(302);
    const secondCookie = cookieValue(setCookies(signedInAgain), "session")!;
    const secondSession = cookieHeader("session", secondCookie);

    const disabled = await call(test.app, "/internal/accounts/acct-aria/disable", {
      method: "POST",
      bearer: "service-token",
    });
    expect(disabled.status).toBe(200);
    expect((await call(test.app, "/api/batches", { cookie: secondSession })).status).toBe(401);

    const denied = await completeLogin(test, await startLogin(test), {
      email: "aria@example.com",
      sub: "google-sub-1",
    });
    expect(denied.status).toBe(403);
    expect(test.logger.warnings).toContain(
      "remote auth: refused sign-in for aria@example.com — the account is disabled",
    );
  });

  it("refuses a Google identity already bound to another account with 409", async () => {
    const test = setup();
    await invite(test, "aria@example.com", { account_id: "acct-aria" });
    await invite(test, "other@example.com", { account_id: "acct-other" });
    const first = await completeLogin(test, await startLogin(test), { email: "aria@example.com", sub: "shared-sub" });
    expect(first.status).toBe(302);
    const second = await completeLogin(test, await startLogin(test), {
      email: "other@example.com",
      sub: "shared-sub",
    });
    expect(second.status).toBe(409);
    expect(cookieValue(setCookies(second), "session")).toBeNull();
    expect(test.logger.warnings).toContain(
      "remote auth: refused sign-in for other@example.com — Google identity is already bound to another account",
    );
  });

  it("refuses a Google identity that differs from the bound subject", async () => {
    const test = setup();
    expect((await signIn(test, "aria@example.com", "google-sub-1")).status).toBe(302);
    const attempt = await startLogin(test);
    const denied = await completeLogin(test, attempt, { email: "aria@example.com", sub: "google-sub-2" });
    expect(denied.status).toBe(403);
    expect(test.logger.warnings).toContain(
      "remote auth: refused sign-in for aria@example.com — Google identity does not match the bound subject",
    );
  });

  it("refuses a tampered, expired or mismatched OAuth transaction and a wrong nonce", async () => {
    const test = setup();
    await invite(test, "aria@example.com");

    const tampered = await startLogin(test);
    const badCookie = tampered.stateCookieValue.slice(0, -2) + "aa";
    const tamperedCallback = await call(
      test.app,
      `/auth/callback?code=test-code&state=${encodeURIComponent(tampered.state)}`,
      { cookie: cookieHeader("loft_oauth", badCookie) },
    );
    expect(tamperedCallback.status).toBe(400);
    expect(test.google.tokenRequests).toHaveLength(0);

    const expired = await startLogin(test);
    test.advance(601);
    const expiredCallback = await completeLogin(test, expired, { email: "aria@example.com", sub: "google-sub-1" });
    expect(expiredCallback.status).toBe(400);

    const wrongNonce = await startLogin(test);
    const nonceCallback = await completeLogin(
      test,
      wrongNonce,
      { email: "aria@example.com", sub: "google-sub-1" },
      {
        nonce: "not-the-nonce",
      },
    );
    expect(nonceCallback.status).toBe(401);
    expect(test.logger.warnings.some((line) => line.includes("nonce"))).toBe(true);
  });

  it("refuses an ID token with the wrong audience, an unverified email or a bad signature", async () => {
    const test = setup();
    await invite(test, "aria@example.com");
    for (const overrides of [{ aud: "another-client" }, { email_verified: false }, { iss: "https://evil.example" }]) {
      const attempt = await startLogin(test);
      const callback = await completeLogin(
        test,
        attempt,
        { email: "aria@example.com", sub: "google-sub-1" },
        overrides,
      );
      expect(callback.status).toBe(401);
    }
    const attempt = await startLogin(test);
    test.google.tokenToReturn = test.google.signIdToken({
      iss: "https://accounts.google.com",
      aud: "client-id",
      sub: "google-sub-1",
      email: "aria@example.com",
      email_verified: true,
      nonce: attempt.nonce,
      iat: Math.floor(test.now / 1000),
      exp: Math.floor(test.now / 1000) + 600,
    });
    const parts = test.google.tokenToReturn.split(".");
    parts[2] = parts[2].slice(0, -4) + (parts[2].endsWith("AAAA") ? "BBBB" : "AAAA");
    test.google.tokenToReturn = parts.join(".");
    const badSignature = await call(
      test.app,
      `/auth/callback?code=test-code&state=${encodeURIComponent(attempt.state)}`,
      { cookie: cookieHeader("loft_oauth", attempt.stateCookieValue) },
    );
    expect(badSignature.status).toBe(401);
  });

  it("serves a sign-in landing page at the root and shows the signed-in account", async () => {
    const test = setup();
    const anonymous = await call(test.app, "/");
    expect(anonymous.status).toBe(200);
    expect(anonymous.headers.get("content-type")).toContain("text/html");
    const anonymousHtml = await anonymous.text();
    expect(anonymousHtml).toContain('href="/auth/google"');
    expect(anonymousHtml).not.toContain("Signed in as");

    const callback = await signIn(test, "aria@example.com", "google-sub-1");
    const session = cookieHeader("session", cookieValue(setCookies(callback), "session")!);
    const signedIn = await call(test.app, "/", { cookie: session });
    expect(signedIn.status).toBe(200);
    const html = await signedIn.text();
    expect(html).toContain("Signed in as aria@example.com.");
    expect(html).toContain('action="/auth/logout"');

    const revoked = await call(test.app, "/auth/logout", { method: "POST", cookie: session });
    expect(revoked.status).toBe(200);
    const afterLogout = await call(test.app, "/", { cookie: session });
    expect(await afterLogout.text()).toContain('href="/auth/google"');
  });

  it("expires a session server-side after twelve hours", async () => {
    const test = setup();
    const callback = await signIn(test, "aria@example.com", "google-sub-1");
    const session = cookieHeader("session", cookieValue(setCookies(callback), "session")!);
    expect((await call(test.app, "/api/batches", { cookie: session })).status).toBe(404);
    test.advance(12 * 60 * 60 + 1);
    expect((await call(test.app, "/api/batches", { cookie: session })).status).toBe(401);
  });

  it("reports a failed Google token exchange without issuing a session", async () => {
    const test = setup();
    await invite(test, "aria@example.com");
    const attempt = await startLogin(test);
    test.google.tokenToReturn = null;
    const callback = await call(test.app, `/auth/callback?code=test-code&state=${encodeURIComponent(attempt.state)}`, {
      cookie: cookieHeader("loft_oauth", attempt.stateCookieValue),
    });
    expect(callback.status).toBe(401);
    expect(cookieValue(setCookies(callback), "session")).toBeNull();
  });
});
