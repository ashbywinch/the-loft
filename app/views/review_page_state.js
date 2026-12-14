/**
 * The review session's per-page working state.
 *
 * Each page carries five maps the reviewer edits, all keyed by the line index:
 * the corrections, the reclassifications, the placements, the ticks and the
 * pieces. They live on the session, one map per page; this class names the
 * shapes, defaults them, and owns every read and write of the record, so a
 * caller never indexes a map that may not be there and the record's keys are
 * spelled once.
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

export class PageRecords {
  /** The five per-page maps the session holds, each keyed by page. */
  static FIELDS = ["edits", "kinds", "points", "verified", "regions"];

  /**
   * The record of one session's pages (the session's five maps are its data).
   *
   * @param {object} session
   */
  constructor(session) {
    this.session = session;
  }

  /**
   * One page's working state, defaulted — a read never sees undefined.
   *
   * @param {string} page
   * @returns {PageState}
   */
  of(page) {
    /** @type {PageState} */
    const state = {
      edits: this.session.edits?.[page] || {},
      kinds: this.session.kinds?.[page] || {},
      points: this.session.points?.[page] || {},
      verified: this.session.verified?.[page] || {},
      regions: this.session.regions?.[page] || {},
    };
    return state;
  }

  /**
   * One page's working state, created on the session if absent — the write path.
   *
   * @param {string} page
   * @returns {PageState}
   */
  ensure(page) {
    for (const field of PageRecords.FIELDS) {
      this.session[field] = this.session[field] || {};
      this.session[field][page] = this.session[field][page] || {};
    }
    return this.of(page);
  }

  /**
   * Replace one of a page's maps — the write path's named setter.
   *
   * @param {string} page
   * @param {"edits"|"kinds"|"points"|"verified"|"regions"} field
   * @param {object} value
   */
  set(page, field, value) {
    this.ensure(page);
    this.session[field][page] = value;
  }

  /** Drop one page's record from the session (its caller clears storage). */
  forget(page) {
    for (const field of PageRecords.FIELDS) {
      if (this.session[field]) delete this.session[field][page];
    }
  }

  /** Drop every page's record — a confirmed document's round trip. */
  forgetAll() {
    for (const field of PageRecords.FIELDS) this.session[field] = {};
  }

  /** Whether any page of the document holds working state. */
  hasWork() {
    return PageRecords.FIELDS.some((field) =>
      Object.values(this.session[field] || {}).some((record) => Object.keys(record || {}).length > 0),
    );
  }
}
