import { describe, expect, it } from "vitest";
import {
  ageInYears,
  dateFromParts,
  dateLabel,
  dateParts,
  dateValueFromLegacy,
  dateValueText,
  dayExists,
  daysFrom,
  fieldDateLabel,
  fieldDateValue,
  legacyFact,
  monthDayDistance,
  precisionFor,
  sortByDate,
  validDateValue,
  yearOf,
} from "../date.js";

const exact = { date: "1963-05-14", date_precision: "exact" };
const month = { date: "1971-05-16", date_precision: "month" };
const year = { date: "1980", date_precision: "year" };
const approx = { date: "1972", date_precision: "approx" };

describe("dateLabel honours precision", () => {
  it('exact dates read as "14 May 1963"', () => {
    expect(dateLabel(exact)).toBe("14 May 1963");
  });
  it('month precision reads as "May 1971"', () => {
    expect(dateLabel(month)).toBe("May 1971");
  });
  it("year precision reads as the year", () => {
    expect(dateLabel(year)).toBe("1980");
  });
  it('approximate reads as "circa 1972"', () => {
    expect(dateLabel(approx)).toBe("circa 1972");
  });
});

describe("daysFrom", () => {
  it("computes signed day distance from a reference date", () => {
    expect(daysFrom(exact, new Date(1963, 4, 15))).toBe(-1);
    expect(daysFrom(exact, new Date(1963, 4, 14))).toBe(0);
    expect(daysFrom(exact, new Date(1963, 4, 13))).toBe(1);
  });
  it("returns null for non-exact precision", () => {
    expect(daysFrom(month, new Date())).toBeNull();
  });
});

describe("monthDayDistance — on-this-day matching across years", () => {
  it("measures the same calendar day as zero regardless of the year gap", () => {
    // 14 May 1963 vs 14 May 2026: same month/day -> 0, even though 63 years apart
    expect(monthDayDistance(exact, new Date(2026, 4, 14))).toBe(0);
    expect(monthDayDistance(exact, new Date(2026, 4, 15))).toBe(-1);
    expect(monthDayDistance(exact, new Date(2026, 4, 13))).toBe(1);
  });
  it("wraps around the year boundary", () => {
    const newYear = { date: "1977-01-02", date_precision: "exact" };
    expect(monthDayDistance(newYear, new Date(2026, 11, 30))).toBe(3); // Jan 2 is 3 days after Dec 30
  });
  it("wraps by the reference year length so leap years stay exact", () => {
    const newYear = { date: "1977-01-01", date_precision: "exact" };
    // 31 Dec 2028 is a leap year: Jan 1 is 1 day away, not "today"
    expect(monthDayDistance(newYear, new Date(2028, 11, 31))).toBe(1);
    expect(monthDayDistance(newYear, new Date(2026, 11, 31))).toBe(1);
  });
  it("returns null for non-exact precision", () => {
    expect(monthDayDistance(month, new Date())).toBeNull();
  });
  it("handles leap-day items only in leap years", () => {
    const leap = { date: "1976-02-29", date_precision: "exact" };
    expect(monthDayDistance(leap, new Date(2026, 0, 1))).toBeNull(); // 2026 is not a leap year
    expect(monthDayDistance(leap, new Date(2028, 1, 29))).toBe(0); // leap year, same day
  });
});

describe("sorting and years", () => {
  it("yearOf extracts the year", () => {
    expect(yearOf(exact)).toBe(1963);
  });
  it("sortByDate orders by ISO date", () => {
    const sorted = sortByDate([year, exact, month]);
    expect(sorted.map((i) => i.date)).toEqual(["1963-05-14", "1971-05-16", "1980"]);
  });
});

describe("dateLabel bound precisions", () => {
  it("labels before/after/between honestly", () => {
    expect(dateLabel({ date: "1917", date_precision: "after" })).toBe("after 1917");
    expect(dateLabel({ date: "1881", date_precision: "before" })).toBe("before 1881");
    expect(dateLabel({ date: "1880", date2: "1881", date_precision: "between" })).toBe("between 1880 and 1881");
  });
});

describe("ageInYears — calculated, never stored", () => {
  it("computes the exact age from exact dates, handling a 29-Feb birth", () => {
    expect(ageInYears({ date: "1896-02-29", precision: "exact" }, { date: "1982-05-16", precision: "exact" })).toEqual({
      exact: 86,
    });
    expect(ageInYears({ date: "1896-02-29", precision: "exact" }, { date: "1900-02-28", precision: "exact" })).toEqual({
      exact: 3,
    });
    expect(ageInYears({ date: "1896-02-29", precision: "exact" }, { date: "1900-03-01", precision: "exact" })).toEqual({
      exact: 4,
    });
  });

  it("gives the honest range when either date is not exact", () => {
    expect(ageInYears({ date: "1892", precision: "year" }, { date: "1980", precision: "year" })).toEqual({
      from: 87,
      to: 88,
    });
    expect(ageInYears({ date: "1896-02-29", precision: "exact" }, { date: "1980-05", precision: "month" })).toEqual({
      from: 83,
      to: 84,
    });
  });

  it("returns null when a date is missing or not point-placed", () => {
    expect(ageInYears(null, { date: "1980", precision: "year" })).toBeNull();
    expect(ageInYears({ date: "1892", precision: "year" }, { date: "1917", precision: "after" })).toBeNull();
  });
});

describe("dayExists — the platform's calendar, not a parser", () => {
  it("accepts a real day, including a leap day", () => {
    expect(dayExists(1976, 2, 29)).toBe(true);
    expect(dayExists(1963, 5, 14)).toBe(true);
  });

  it("rejects a day the month does not have", () => {
    expect(dayExists(2026, 2, 31)).toBe(false);
    expect(dayExists(1963, 13, 1)).toBe(false);
    expect(dayExists(1963, 5, 0)).toBe(false);
  });
});

describe("precisionFor — certainty is the reviewer's, granularity is the form's", () => {
  it("a year-only date is exact at year granularity, not uncertain", () => {
    expect(precisionFor("1963")).toBe("year");
    expect(precisionFor("1963-05")).toBe("month");
    expect(precisionFor("1963-05-14")).toBe("exact");
  });

  it("the stated certainty wins over the form's granularity", () => {
    expect(precisionFor("1963", "approx")).toBe("approx");
    expect(precisionFor("1881", "before")).toBe("before");
    expect(precisionFor("1917", "after")).toBe("after");
  });
});

describe("the date is assembled from its parts — nothing is parsed", () => {
  it("builds the archive's forms exactly", () => {
    expect(dateFromParts({ year: "1963" })).toBe("1963");
    expect(dateFromParts({ year: "1963", month: "05" })).toBe("1963-05");
    expect(dateFromParts({ year: "1963", month: "05", day: "14" })).toBe("1963-05-14");
  });

  it("refuses what is not a date: a day with no month, an impossible day, a short year", () => {
    expect(dateFromParts({ year: "1963", day: "14" })).toBe("");
    expect(dateFromParts({ year: "2026", month: "02", day: "31" })).toBe("");
    expect(dateFromParts({ year: "63" })).toBe("");
  });

  it("round-trips the archive's stored form", () => {
    expect(dateFromParts(dateParts("1963-05-14"))).toBe("1963-05-14");
    expect(validDateValue("1963-05-14")).toBe(true);
    expect(validDateValue("1963-5")).toBe(false);
  });
});

describe("the structured DateValue model — every form renders and anchors", () => {
  const cases = [
    [dateValueFromLegacy("1963-05-14", "exact"), "14 May 1963", 1963],
    [dateValueFromLegacy("1963", "year"), "1963", 1963],
    [dateValueFromLegacy("1963-05", "month"), "May 1963", 1963],
    [dateValueFromLegacy("1963-05-14", "approx"), "about 14 May 1963", 1963],
    [dateValueFromLegacy("1881", "before"), "before 1881", 1881],
    [dateValueFromLegacy("1917", "after"), "after 1917", 1917],
    [dateValueFromLegacy("1880", "between", "1881"), "between 1880 and 1881", 1880],
    [dateValueFromLegacy("1960-01-01", "period", "1970-01-01"), "from 1 January 1960 to 1 January 1970", 1960],
    [{ ...dateValueFromLegacy("1963", "exact"), phrase: "the summer of 1963" }, "the summer of 1963", 1963],
    [
      {
        calendar: "julian",
        type: "date",
        qualifier: null,
        range: null,
        from: { year: 1900, month: 2, day: 3 },
        to: null,
        phrase: null,
      },
      "3 February 1900 (julian)",
      1900,
    ],
    [
      {
        calendar: "gregorian",
        type: "date",
        qualifier: "estimated",
        range: null,
        from: { year: 1900 },
        to: null,
        phrase: null,
      },
      "1900 (estimated)",
      1900,
    ],
    [
      {
        calendar: "gregorian",
        type: "date",
        qualifier: "calculated",
        range: null,
        from: { year: 1900 },
        to: null,
        phrase: null,
      },
      "1900 (calculated)",
      1900,
    ],
  ];

  it("renders every form and anchors its year for the filters", () => {
    for (const [value, text, year] of cases) {
      expect(dateValueText(value)).toBe(text);
      expect(dateLabel({ date_json: value, date_text: text })).toBe(text);
      expect(dateLabel({ date_json: value })).toBe(text);
      expect(yearOf({ date_json: value })).toBe(year);
    }
  });

  it("reads a person's structured life dates", () => {
    const person = {
      dob_json: dateValueFromLegacy("1947-05-11", "exact"),
      dob_text: "11 May 1947",
      dod_json: dateValueFromLegacy("2010", "after"),
      dod_text: "after 2010",
    };
    expect(fieldDateLabel(person, "dob")).toBe("11 May 1947");
    expect(fieldDateLabel(person, "dod")).toBe("after 2010");
    expect(fieldDateValue(person, "dob").from).toEqual({ year: 1947, month: 5, day: 11 });
    expect(legacyFact(fieldDateValue(person, "dob"))).toMatchObject({ date: "1947-05-11", precision: "exact" });
  });
});
