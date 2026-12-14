/**
 * Date helpers — pure functions, fully unit-tested.
 * Every date carries a precision (PRD §6): exact | month | year | approx.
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

export function yearOf(item) {
  return Number.parseInt(item.date.slice(0, 4), 10);
}

export function monthIndex(item) {
  return Number.parseInt(item.date.slice(5, 7), 10) - 1;
}

export function dayOf(item) {
  return Number.parseInt(item.date.slice(8, 10), 10);
}

/** The age in years between two dated facts ({date, precision, date2}) —
 *  calculated at render, never stored. Exact dates give the exact age (a
 *  29-Feb birthday rolls over on 1 Mar in common years); anything coarser
 *  gives the honest possible range. Null when a date is missing or not
 *  point-placed ("after 1917" has no age). */
export function ageInYears(birth, death) {
  if (!birth || !death) return null;
  const yb = yearOf({ date: birth.date });
  const yd = yearOf({ date: death.date });
  if (!Number.isFinite(yb) || !Number.isFinite(yd)) return null;
  if (birth.precision !== "exact" || death.precision !== "exact") {
    if (birth.precision === "after" || birth.precision === "before" || birth.precision === "between") return null;
    if (death.precision === "after" || death.precision === "before" || death.precision === "between") return null;
    return { from: yd - yb - 1, to: yd - yb };
  }
  const [by, bm, bd] = birth.date.split("-").map(Number);
  const [dy, dm, dd] = death.date.split("-").map(Number);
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

/** Days between an exact date and a reference date (signed). */
export function daysFrom(item, reference) {
  if (item.date_precision !== "exact") return null;
  const [y, m, d] = item.date.split("-").map(Number);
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
  if (item.date_precision !== "exact") return null;
  const year = reference.getFullYear();
  const month = monthIndex(item);
  const day = dayOf(item);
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
  return [...items].sort((a, b) => a.date.localeCompare(b.date));
}

/** Recently added, not recently dated: the archive's own recorded/created
 *  stamp decides the "recent" feed — a story about 1963 recorded today is
 *  recent (user). created_at (full timestamp) breaks the tie
 *  between the stories added on the same day. */
export function sortByRecorded(items) {
  const stamp = (item) => item.created_at ?? item.recorded ?? item.created ?? item.date;
  return [...items].sort((a, b) => stamp(b).localeCompare(stamp(a)));
}
