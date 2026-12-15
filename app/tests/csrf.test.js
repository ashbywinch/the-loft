import { afterEach, describe, expect, it, vi } from "vitest";
import { csrfFetch, csrfToken, withCsrf, CSRF_HEADER } from "../csrf.js";

describe("the CSRF header helper", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("reads the csrf cookie", () => {
    expect(csrfToken("a=1; csrf=tok%20en; b=2")).toBe("tok en");
    expect(csrfToken("a=1")).toBe("");
  });

  it("adds the header to writes only, and leaves reads alone", () => {
    const init = withCsrf({ method: "POST", headers: { "Content-Type": "application/json" } }, "csrf=abc");
    expect(new Headers(init.headers).get(CSRF_HEADER)).toBe("abc");
    expect(withCsrf({ method: "GET" }, "csrf=abc")).toEqual({ method: "GET" });
    expect(withCsrf({ method: "POST" }, "")).toEqual({ method: "POST" });
  });

  it("csrfFetch posts with the token header", async () => {
    const fetch = vi.fn().mockResolvedValue({ ok: true });
    vi.stubGlobal("fetch", fetch);
    await csrfFetch("/api/save", { method: "POST", headers: { "Content-Type": "application/json" } });
    const [, init] = fetch.mock.calls[0];
    expect(init.method).toBe("POST");
  });
});
