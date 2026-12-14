import { describe, expect, it } from "vitest";
import {
  ensurePage,
  forgetPage,
  forgetPages,
  hasWorkingCopy,
  pageState,
  setPageField,
} from "../../views/review_page_state.js";

const session = () => ({
  edits: { "p1.jpg": { 0: { text: "my correction", original: "the line" } } },
  kinds: {},
  points: {},
  verified: { "p2.jpg": { 1: "a line" } },
  regions: {},
});

describe("one page's working state", () => {
  it("reads a page with no record as five empty maps", () => {
    expect(pageState(session(), "p9.jpg")).toEqual({ edits: {}, kinds: {}, points: {}, verified: {}, regions: {} });
  });

  it("reads the page's own record", () => {
    expect(pageState(session(), "p1.jpg").edits).toEqual({ 0: { text: "my correction", original: "the line" } });
    expect(pageState(session(), "p2.jpg").verified).toEqual({ 1: "a line" });
  });

  it("creates the record on the session when one is written", () => {
    const live = session();
    ensurePage(live, "p3.jpg").edits[2] = { text: "fixed", original: "raw" };
    expect(live.edits["p3.jpg"]).toEqual({ 2: { text: "fixed", original: "raw" } });
    expect(live.kinds["p3.jpg"]).toEqual({});
  });

  it("replaces one field by name", () => {
    const live = session();
    setPageField(live, "p4.jpg", "verified", { 0: "text" });
    expect(live.verified["p4.jpg"]).toEqual({ 0: "text" });
  });

  it("forgets one page, not the document", () => {
    const live = session();
    forgetPage(live, "p1.jpg");
    expect(live.edits["p1.jpg"]).toBeUndefined();
    expect(live.verified["p2.jpg"]).toEqual({ 1: "a line" });
  });

  it("forgets every page on the round trip", () => {
    const live = session();
    forgetPages(live);
    expect(live).toEqual({ edits: {}, kinds: {}, points: {}, verified: {}, regions: {} });
  });

  it("knows when any page holds work and when none does", () => {
    expect(hasWorkingCopy(session())).toBe(true);
    expect(hasWorkingCopy({ edits: { "p1.jpg": {} }, kinds: {}, points: {}, verified: {}, regions: {} })).toBe(false);
  });
});
