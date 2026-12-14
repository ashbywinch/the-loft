import { beforeEach, describe, expect, it, vi } from "vitest";
import { migrateOwedRotations } from "../orientation_migration.js";

const KEY = "loft-review-orientations";

describe("the reorientation intents an older build stored", () => {
  beforeEach(() => localStorage.clear());

  it("posts each owed rotation once and forgets the store", async () => {
    localStorage.setItem(
      KEY,
      JSON.stringify({
        "adopt-1|p1.jpg": { desired: 2, acked: 0 },
        "adopt-1|p2.jpg": { desired: 2, acked: 2 },
      }),
    );
    const calls = [];
    const fetchImpl = vi.fn(async (url, options) => {
      calls.push([url, options]);
      return { ok: true };
    });

    expect(await migrateOwedRotations(fetchImpl)).toBe(1);

    expect(calls).toHaveLength(1);
    expect(calls[0][0]).toBe("/api/sync/batch/adopt-1/page/p1.jpg/rotate");
    expect(JSON.parse(calls[0][1].body)).toEqual({ quarters: 2 });
    expect(localStorage.getItem(KEY)).toBeNull();
  });

  it("posts nothing when nothing is owed", async () => {
    localStorage.setItem(KEY, JSON.stringify({ "adopt-1|p1.jpg": { desired: 1, acked: 1 } }));
    const fetchImpl = vi.fn(async () => ({ ok: true }));

    expect(await migrateOwedRotations(fetchImpl)).toBe(0);

    expect(fetchImpl).not.toHaveBeenCalled();
    expect(localStorage.getItem(KEY)).toBeNull();
  });

  it("keeps an owed rotation for the next boot when the backend is unreachable", async () => {
    localStorage.setItem(KEY, JSON.stringify({ "adopt-1|p1.jpg": { desired: 1, acked: 0 } }));
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("network down");
    });

    expect(await migrateOwedRotations(fetchImpl)).toBe(0);

    expect(JSON.parse(localStorage.getItem(KEY))).toEqual({ "adopt-1|p1.jpg": { desired: 1, acked: 0 } });
  });

  it("keeps an entry the backend rejects", async () => {
    localStorage.setItem(KEY, JSON.stringify({ "adopt-1|p1.jpg": { desired: 3, acked: 0 } }));
    const fetchImpl = vi.fn(async () => ({ ok: false, status: 409 }));

    await migrateOwedRotations(fetchImpl);

    expect(JSON.parse(localStorage.getItem(KEY))).toEqual({ "adopt-1|p1.jpg": { desired: 3, acked: 0 } });
  });

  it("forgets an entry that cannot name a page", async () => {
    localStorage.setItem(KEY, JSON.stringify({ nopage: { desired: 1, acked: 0 } }));
    const fetchImpl = vi.fn(async () => ({ ok: true }));

    await migrateOwedRotations(fetchImpl);

    expect(fetchImpl).not.toHaveBeenCalled();
    expect(localStorage.getItem(KEY)).toBeNull();
  });

  it("removes the obsolete rotate store", async () => {
    localStorage.setItem("loft-review-rotates", JSON.stringify({ "adopt-1|p1.jpg": 1 }));

    await migrateOwedRotations(vi.fn(async () => ({ ok: true })));

    expect(localStorage.getItem("loft-review-rotates")).toBeNull();
  });
});
