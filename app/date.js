/**
 * Date helpers — pure functions, fully unit-tested.
 * Dates are the structured DateValue (date_json / date_text) where the
 * projection carries them, with the older {date, date_precision, date2}
 * wire kept as the fallback for old data and tests.
 */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const FULL_MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

function isDateValue(value) {
  return Boolean(
    value &&
    (value.from !== undefined ||
      value.to !== undefined ||
      value.range !== undefined ||
      value.qualifier !== undefined ||
      value.phrase !== undefined ||
      value.calendar !== undefined),
  );
}

function legacyParts(value) {
  const { year = "", month = "", day = "", extra } = dateParts(value);
  if (extra || !validDateValue(value)) return {};
  const out = { year: Number(year) };
  if (month) out.month = Number(month);
  if (day) out.day = Number(day);
  return out;
}

function statedParts(date, precision) {
  const parts = legacyParts(date);
  if (precision === "year") return parts.year ? { year: parts.year } : {};
  if (precision === "month") {
    const out = {};
    if (parts.year) out.year = parts.year;
    if (parts.month) out.month = parts.month;
    return out;
  }
  return parts;
}

export function dateValueFromLegacy(date, precision = "exact", date2 = null, phrase = null) {
  const qualifier = { approx: "about", estimated: "estimated", calculated: "calculated" }[precision] ?? null;
  let type = "date";
  let range = null;
  let from = date ? statedParts(date, precision) : null;
  let to = date2 ? legacyParts(date2) : null;
  if (precision === "before" || precision === "after" || precision === "between") {
    type = "range";
    range = precision;
    if (precision === "before") {
      from = null;
      to = legacyParts(date);
    } else if (precision === "after") {
      from = legacyParts(date);
      to = null;
    } else {
      from = legacyParts(date);
      to = date2 ? legacyParts(date2) : null;
    }
  } else if (precision === "period") {
    type = "period";
  }
  return { calendar: "gregorian", type, qualifier, range, from, to, phrase };
}

function partsIso(parts) {
  if (!parts || parts.year == null) return "";
  const year = String(parts.year).padStart(4, "0");
  if (parts.month == null) return year;
  const month = String(parts.month).padStart(2, "0");
  if (parts.day == null) return `${year}-${month}`;
  return `${year}-${month}-${String(parts.day).padStart(2, "0")}`;
}

function partsText(parts) {
  if (!parts) return "";
  const year = parts.year ?? "";
  if (parts.day && parts.month) return `${parts.day} ${FULL_MONTHS[parts.month - 1]} ${year}`;
  if (parts.month) return `${FULL_MONTHS[parts.month - 1]} ${year}`;
  return String(year);
}

export function dateValueText(value) {
  if (!value) return "";
  if (value.phrase) return value.phrase;
  let text;
  if (value.range === "before") {
    text = `before ${partsText(value.to)}`;
  } else if (value.range === "after") {
    text = `after ${partsText(value.from)}`;
  } else if (value.range === "between") {
    text = `between ${partsText(value.from)} and ${partsText(value.to)}`;
  } else if (value.type === "period") {
    if (value.from && value.to) text = `from ${partsText(value.from)} to ${partsText(value.to)}`;
    else if (value.from) text = `from ${partsText(value.from)}`;
    else if (value.to) text = `to ${partsText(value.to)}`;
    else text = "";
  } else {
    text = partsText(value.from);
    if (value.qualifier === "about") text = `about ${text}`;
    else if (value.qualifier === "estimated" || value.qualifier === "calculated") {
      text = `${text} (${value.qualifier})`;
    }
  }
  if (value.calendar && value.calendar !== "gregorian" && text) text = `${text} (${value.calendar})`;
  return text;
}

export function dateValueOf(value) {
  if (!value) return null;
  if (value.date_json) return value.date_json;
  if (isDateValue(value)) return value;
  if (value.date)
    return dateValueFromLegacy(value.date, value.precision ?? value.date_precision ?? "exact", value.date2 ?? null);
  return null;
}

export function dateTextOf(value) {
  if (!value) return "";
  if (typeof value.date_text === "string" && value.date_text) return value.date_text;
  const structured = dateValueOf(value);
  return structured ? dateValueText(structured) : "";
}

export function fieldDateValue(record, field) {
  if (!record) return null;
  if (record[`${field}_json`]) return record[`${field}_json`];
  return dateValueOf(record[field]);
}

export function fieldDateLabel(record, field) {
  const text = record?.[`${field}_text`];
  if (typeof text === "string" && text) return text;
  const json = record?.[`${field}_json`];
  if (json) return dateValueText(json);
  const raw = record?.[field];
  if (!raw) return "";
  if (isDateValue(raw)) return dateValueText(raw);
  return dateLabel({ date: raw.date, date_precision: raw.precision ?? raw.date_precision, date2: raw.date2 });
}

/** The old fact shape {date, precision, date2} for a structured value — the
 *  age arithmetic and the tree's short life line keep their precision rules. */
export function legacyFact(value) {
  const structured = dateValueOf(value);
  if (!structured || !isDateValue(structured) || value?.precision || value?.date_precision) {
    if (value && value.date && !isDateValue(value)) {
      return { date: value.date, precision: value.precision ?? value.date_precision ?? "exact", date2: value.date2 };
    }
  }
  if (!structured) return null;
  const v = structured;
  if (v.phrase) return { date: "", precision: "approx" };
  if (v.range === "before" || v.range === "after" || v.range === "between") {
    return { date: partsIso(v.from ?? v.to), precision: v.range, date2: partsIso(v.to) || undefined };
  }
  if (v.type === "period")
    return { date: partsIso(v.from ?? v.to), precision: "between", date2: partsIso(v.to) || undefined };
  const date = partsIso(v.from);
  const precision = v.from?.day ? "exact" : v.from?.month ? "month" : "year";
  const quality = v.qualifier === "about" || v.qualifier ? "approx" : precision;
  return { date, precision: quality, date2: undefined };
}

export function yearOf(item) {
  const structured = dateValueOf(item);
  if (structured) {
    const parts = structured.from ?? structured.to;
    if (parts?.year != null) return Number(parts.year);
    const phraseYear = /\b(\d{4})\b/.exec(structured.phrase || "");
    if (phraseYear) return Number(phraseYear[1]);
    return Number.NaN;
  }
  return Number.parseInt((item?.date || "").slice(0, 4), 10);
}

export function monthIndex(item) {
  const structured = dateValueOf(item);
  if (structured?.from?.month != null) return Number(structured.from.month) - 1;
  return Number.parseInt((item?.date || "").slice(5, 7), 10) - 1;
}

export function dayOf(item) {
  const structured = dateValueOf(item);
  if (structured?.from?.day != null) return Number(structured.from.day);
  return Number.parseInt((item?.date || "").slice(8, 10), 10);
}

/** The age in years between two dated facts ({date, precision, date2}) —
 *  calculated at render, never stored. Exact dates give the exact age (a
 *  29-Feb birthday rolls over on 1 Mar in common years); anything coarser
 *  gives the honest possible range. Null when a date is missing or not
 *  point-placed ("after 1917" has no age). */
export function ageInYears(birth, death) {
  if (!birth || !death) return null;
  const b = legacyFact(birth);
  const d = legacyFact(death);
  if (!b || !d) return null;
  const yb = Number.parseInt((b.date || "").slice(0, 4), 10);
  const yd = Number.parseInt((d.date || "").slice(0, 4), 10);
  if (!Number.isFinite(yb) || !Number.isFinite(yd)) return null;
  if (b.precision !== "exact" || d.precision !== "exact") {
    if (b.precision === "after" || b.precision === "before" || b.precision === "between") return null;
    if (d.precision === "after" || d.precision === "before" || d.precision === "between") return null;
    return { from: yd - yb - 1, to: yd - yb };
  }
  const [by, bm, bd] = b.date.split("-").map(Number);
  const [dy, dm, dd] = d.date.split("-").map(Number);
  let age = dy - by;
  if (dm < bm || (dm === bm && dd < bd)) age -= 1;
  return { exact: age };
}

/** A real calendar date in the archive's flexible forms — `1963`,
 *  `1963-05`, `1963-05-14` — the mirror of `tools/dated_fact.py`'s
 *  `viable_date`: the same three forms, the same impossible dates rejected.
 *  Granularity is the precision's business; the form only has to be true. */
export function dayExists(year, month, day) {
  // the platform's calendar answers the only question a day raises: does it
  // exist in that month? Numbers in, a calendar out — no text is parsed, no
  // locale is guessed (docs/coding-standards.md: no hand-written date parser)
  if (![year, month, day].every(Number.isInteger)) return false;
  if (year < 1 || month < 1 || month > 12 || day < 1 || day > 31) return false;
  const at = new Date(year, month - 1, day);
  return at.getFullYear() === year && at.getMonth() === month - 1 && at.getDate() === day;
}

/** A date's parts from the archive's own canonical form — a split of
 *  `1963[-05[-14]]`, not a reading of a date expression. */
export function dateParts(value) {
  const [year = "", month = "", day = "", ...rest] = (value || "").trim().split("-");
  return { year, month, day, extra: rest.length };
}

const isFourDigits = (value) => value.length === 4 && [...value].every((c) => c >= "0" && c <= "9");
const isTwoDigits = (value) => value.length === 2 && [...value].every((c) => c >= "0" && c <= "9");

/** The archive's form from the parts — the app ASSEMBLES its own date, it
 *  never parses one: four digits for the year, a month from the list, a day
 *  the platform's calendar confirms. A year alone is complete; a day with no
 *  month is not a date. */
export function dateFromParts(parts) {
  const year = parts?.year || "";
  const month = parts?.month || "";
  const day = parts?.day || "";
  if (!isFourDigits(year)) return "";
  if (!month) return day ? "" : year;
  if (!isTwoDigits(month) || Number(month) < 1 || Number(month) > 12) return "";
  if (!day) return `${year}-${month}`;
  if (!isTwoDigits(day)) return "";
  return dayExists(Number(year), Number(month), Number(day)) ? `${year}-${month}-${day}` : "";
}

/** Whether a stored date is one the archive can hold. */
export function validDateValue(value) {
  return dateFromParts(dateParts(value)) === (value || "").trim();
}

/** What the archive records for a typed date and the reviewer's certainty:
 *  the certainty when it says something (about / before / after), else the
 *  date's own granularity — a year-only date is exact at year granularity,
 *  never uncertain. */
export function precisionFor(date, certainty = "exact") {
  if (certainty !== "exact") return certainty;
  const length = (date || "").trim().length;
  if (length === 10) return "exact";
  if (length === 7) return "month";
  return "year";
}

/** Human label honouring precision: "14 May 1963" / "May 1963" / "1963" / "circa 1963". */
export function dateLabel(item) {
  if (!item) return "";
  if (typeof item.date_text === "string" && item.date_text) return item.date_text;
  if (item.date_json) return dateValueText(item.date_json);
  if (isDateValue(item)) return dateValueText(item);
  const year = yearOf(item);
  switch (item.date_precision) {
    case "exact":
      return `${dayOf(item)} ${MONTHS[monthIndex(item)]} ${year}`;
    case "month":
      return `${FULL_MONTHS[monthIndex(item)]} ${year}`;
    case "approx":
      return `circa ${year}`;
    case "before":
      return `before ${year}`;
    case "after":
      return `after ${year}`;
    case "between":
      return `between ${year} and ${item.date2 ? yearOf({ date: item.date2 }) : "?"}`;
    default:
      return String(year);
  }
}

/** The chronological key for sorting: the structured value's anchor year/
 *  month/day when present, else the old date string. */
export function dateSortKey(item) {
  const structured = dateValueOf(item);
  if (structured) {
    const iso = partsIso(structured.from ?? structured.to);
    if (iso) return iso;
  }
  return item?.date || "";
}

/** Days between an exact date and a reference date (signed). */
export function daysFrom(item, reference) {
  const fact = legacyFact(item);
  if (!fact || fact.precision !== "exact") return null;
  const [y, m, d] = fact.date.split("-").map(Number);
  const at = new Date(y, m - 1, d);
  const ref = new Date(reference.getFullYear(), reference.getMonth(), reference.getDate());
  return Math.round((at - ref) / 86_400_000);
}

/**
 * Signed day distance from an item's month/day to a reference date's
 * month/day, in the reference's year — with wrap-around (Dec 30 vs Jan 2 is 3
 * days). Used by the on-this-day moment (PRD §9 F1). Returns null for
 * non-exact precision.
 */
export function monthDayDistance(item, reference) {
  const fact = legacyFact(item);
  if (!fact || fact.precision !== "exact") return null;
  const year = reference.getFullYear();
  const month = Number.parseInt(fact.date.slice(5, 7), 10) - 1;
  const day = Number.parseInt(fact.date.slice(8, 10), 10);
  // 29 Feb only exists in leap years — otherwise Date rolls silently to 1 Mar
  if (month === 1 && day === 29 && !isLeapYear(year)) return null;
  const at = new Date(year, month, day);
  const ref = new Date(year, reference.getMonth(), reference.getDate());
  let raw = Math.round((at - ref) / 86_400_000);
  // Wrap by the reference year's actual length: 365 vs 366 keeps the
  // year-boundary distance exact in leap years (Dec 31 leap -> Jan 1 is 1).
  const yearDays = isLeapYear(year) ? 366 : 365;
  if (raw > 183) raw -= yearDays;
  if (raw < -183) raw += yearDays;
  return raw;
}

function isLeapYear(year) {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
}

export function sortByDate(items) {
  return [...items].sort((a, b) => dateSortKey(a).localeCompare(dateSortKey(b)));
}

/** Recently added, not recently dated: the archive's own recorded/created
 *  stamp decides the "recent" feed — a story about 1963 recorded today is
 *  recent (user). created_at (full timestamp) breaks the tie
 *  between the stories added on the same day. */
export function sortByRecorded(items) {
  const stamp = (item) => item.created_at ?? item.recorded ?? item.created ?? item.date;
  return [...items].sort((a, b) => stamp(b).localeCompare(stamp(a)));
}
