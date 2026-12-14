import { describe, expect, it } from "vitest";
import { PageRecords } from "../../views/review_page_state.js";

const session = () => ({
  edits: { "p1.jpg": { 0: { text: "my correction", original: "the line" } } },
  kinds: {},
  points: {},
  verified: { "p2.jpg": { 1: "a line" } },
  regions: {},
});

const records = () => new PageRecords(session());

describe("one page's working state", () => {
  it("reads a page with no record as five empty maps", () => {
    expect(records().of("p9.jpg")).toEqual({ edits: {}, kinds: {}, points: {}, verified: {}, regions: {} });
  });

  it("reads the page's own record", () => {
    const pages = records();
    expect(pages.of("p1.jpg").edits).toEqual({ 0: { text: "my correction", original: "the line" } });
    expect(pages.of("p2.jpg").verified).toEqual({ 1: "a line" });
  });

  it("creates the record on the session when one is written", () => {
    const live = session();
    const pages = new PageRecords(live);
    pages.ensure("p3.jpg").edits[2] = { text: "fixed", original: "raw" };
    expect(live.edits["p3.jpg"]).toEqual({ 2: { text: "fixed", original: "raw" } });
    expect(live.kinds["p3.jpg"]).toEqual({});
  });

  it("replaces one field by name", () => {
    const live = session();
    new PageRecords(live).set("p4.jpg", "verified", { 0: "text" });
    expect(live.verified["p4.jpg"]).toEqual({ 0: "text" });
  });

  it("forgets one page, not the document", () => {
    const live = session();
    new PageRecords(live).forget("p1.jpg");
    expect(live.edits["p1.jpg"]).toBeUndefined();
    expect(live.verified["p2.jpg"]).toEqual({ 1: "a line" });
  });

  it("forgets every page on the round trip", () => {
    const live = session();
    new PageRecords(live).forgetAll();
    expect(live).toEqual({ edits: {}, kinds: {}, points: {}, verified: {}, regions: {} });
  });

  it("knows when any page holds work and when none does", () => {
    expect(records().hasWork()).toBe(true);
    const empty = session();
    empty.edits = { "p1.jpg": {} };
    empty.verified = {};
    expect(new PageRecords(empty).hasWork()).toBe(false);
  });
});
