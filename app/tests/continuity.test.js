import { describe, expect, it } from "vitest";
import { continuityBanner } from "../ui.js";

describe("the continuity banner", () => {
  it("appears after one missed night", () => {
    const banner = continuityBanner({
      continuity: {
        last_verified_export_at: "2026-12-05T02:00:00+00:00",
        missed_nights: 1,
        threshold_nights: 1,
      },
    });
    expect(banner).not.toBeNull();
    expect(banner.textContent).toContain("1 night");
    expect(banner.textContent).toContain("2026-12-05");
  });

  it("stays out of the way when the export is current", () => {
    expect(
      continuityBanner({
        continuity: {
          last_verified_export_at: "2026-12-06T02:00:00+00:00",
          missed_nights: 0,
          threshold_nights: 1,
        },
      }),
    ).toBeNull();
  });

  it("says so when the archive has never been backed up", () => {
    const banner = continuityBanner({
      continuity: { last_verified_export_at: null, missed_nights: null, threshold_nights: 1 },
    });
    expect(banner).not.toBeNull();
    expect(banner.textContent).toContain("has not been backed up");
  });

  it("renders nothing when the projection carries no continuity record", () => {
    expect(continuityBanner({})).toBeNull();
  });
});
