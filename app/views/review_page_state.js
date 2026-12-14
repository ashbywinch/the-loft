/**
 * The review session's per-page working state — one named record.
 *
 * Each page carries five maps the reviewer edits, all keyed by the line index:
 * the corrections, the reclassifications, the placements, the ticks and the
 * pieces. They live on the session, one map per page; this module names the
 * shapes, defaults them, and hands back the whole page's record, so a caller
 * never indexes a map that may not be there and the record's keys are spelled
 * once.
 *
 * @typedef {{text: string, original: string}} EditRecord
 *   The reviewer's correction of one line, and the line's text when it was made.
 * @typedef {{kind: string, original: string}} KindRecord
 *   A reclassification, and the line's text it was made on.
 * @typedef {{original: string, target_original: string, point: object}} PointRecord
 *   A phrase's placement: the phrase's text, its target row's text, and the point.
 * @typedef {string} VerifiedRecord
 *   A tick: the line's text the reviewer verified.
 * @typedef {{groups: number[][]}} RegionRecord
 *   The reviewer's pieces: the rows grouped as one block of writing.
 *
 * @typedef {Object} PageState
 * @property {Record<string, EditRecord>} edits
 * @property {Record<string, KindRecord>} kinds
 * @property {Record<string, PointRecord>} points
 * @property {Record<string, VerifiedRecord>} verified
 * @property {Record<string, RegionRecord>} regions
 */

/** The five per-page maps the session holds, each keyed by page. */
export const PAGE_FIELDS = ["edits", "kinds", "points", "verified", "regions"];

/**
 * One page's working state, defaulted — a read never sees undefined.
 *
 * @param {object} session
 * @param {string} page
 * @returns {PageState}
 */
export function pageState(session, page) {
  /** @type {PageState} */
  const state = {
    edits: session.edits?.[page] || {},
    kinds: session.kinds?.[page] || {},
    points: session.points?.[page] || {},
    verified: session.verified?.[page] || {},
    regions: session.regions?.[page] || {},
  };
  return state;
}

/**
 * One page's working state, created on the session if absent — the write path.
 *
 * @param {object} session
 * @param {string} page
 * @returns {PageState}
 */
export function ensurePage(session, page) {
  for (const field of PAGE_FIELDS) {
    session[field] = session[field] || {};
    session[field][page] = session[field][page] || {};
  }
  return pageState(session, page);
}

/**
 * Replace one of a page's maps — the write path's named setter.
 *
 * @param {object} session
 * @param {string} page
 * @param {"edits"|"kinds"|"points"|"verified"|"regions"} field
 * @param {object} value
 */
export function setPageField(session, page, field, value) {
  ensurePage(session, page);
  session[field][page] = value;
}

/** Drop one page's stored record from the session (its caller clears storage). */
export function forgetPage(session, page) {
  for (const field of PAGE_FIELDS) {
    if (session[field]) delete session[field][page];
  }
}

/** Drop every page's record from the session — a confirmed document's round trip. */
export function forgetPages(session) {
  for (const field of PAGE_FIELDS) session[field] = {};
}

/** Whether any page of the document holds working state. */
export function hasWorkingCopy(session) {
  return PAGE_FIELDS.some((field) =>
    Object.values(session[field] || {}).some((record) => Object.keys(record || {}).length > 0),
  );
}
