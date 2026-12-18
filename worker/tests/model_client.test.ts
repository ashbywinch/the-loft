// @vitest-environment node
import { describe, expect, it } from "vitest";

import { ModelClient } from "../src/model_client";

function response(content: string): Response {
  return new Response(JSON.stringify({ choices: [{ message: { content }, finish_reason: "stop" }] }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function client(fetchImpl: typeof fetch, sleeps: number[] = []): ModelClient {
  return new ModelClient({ baseUrl: "https://gateway.example/compat", apiKey: "token" }, fetchImpl, async (ms) => {
    sleeps.push(ms);
  });
}

describe("ModelClient transport failures", () => {
  it("retries once when reading the response body is terminated", async () => {
    let calls = 0;
    const fetchImpl: typeof fetch = async () => {
      calls += 1;
      if (calls === 1) {
        const broken = response("ignored");
        // A response whose body stream is aborted: text() rejects like undici's
        // fetch when the gateway drops a connection mid-response.
        Object.defineProperty(broken, "text", {
          value: async () => {
            throw new TypeError("terminated");
          },
        });
        return broken;
      }
      return response('{"ok":true}');
    };
    const sleeps: number[] = [];
    const answer = await client(fetchImpl, sleeps).chat("system", "user");
    expect(answer).toBe('{"ok":true}');
    expect(calls).toBe(2);
    expect(sleeps).toEqual([1500]);
  });

  it("fails loudly when the response body stays unreadable", async () => {
    let calls = 0;
    const fetchImpl: typeof fetch = async () => {
      calls += 1;
      const broken = response("ignored");
      Object.defineProperty(broken, "text", {
        value: async () => {
          throw new TypeError("terminated");
        },
      });
      return broken;
    };
    await expect(client(fetchImpl).chat("system", "user")).rejects.toThrow(
      "model API response could not be read: TypeError: terminated",
    );
    expect(calls).toBe(3);
  });

  it("retries a dropped request before giving up", async () => {
    let calls = 0;
    const fetchImpl: typeof fetch = async () => {
      calls += 1;
      if (calls === 1) throw new TypeError("fetch failed");
      return response('{"ok":true}');
    };
    const sleeps: number[] = [];
    const answer = await client(fetchImpl, sleeps).chat("system", "user");
    expect(answer).toBe('{"ok":true}');
    expect(calls).toBe(2);
    expect(sleeps).toEqual([1500]);
  });
});
