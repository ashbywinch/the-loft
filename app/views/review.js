/**
 * The transcription-review surface (TECHSPEC/03 §16.16 + the locked wireframe):
 * the reviewer checks the machine's drafts against the pages
 * before they are archived. The page image (a plain <img> in a scaled
 * layer) shows the page's row tints and, on selection, pans to the row and
 * tints its ink more strongly — a fill, never an outline, and never a
 * position lookup (the tint list is not the reading's row list). The
 * transcription pane shows the VLM's verbatim lines in their kinds
 * (body, interjection, marginalia, note). A row is selected, then chosen:
 * its kind and its text are edited from the pane, and its Verified tick
 * records a verdict — a correction is not a verdict, and lifting the tick
 * leaves the correction in place.
 * The only gate is confirmation — Confirm & Next records the
 * corrected document through the sync seam (POST /api/sync/confirmations)
 * with a localStorage outbox as the catch-up when the backend is
 * unreachable (TECHSPEC/04 §17.5: nothing confirmed is ever lost to a
 * failed push).
 *
 * Phone portrait shows a "turn your phone sideways" prompt; phone
 * landscape splits horizontally (letter full-width on top, words below);
 * tablet/desktop split vertically (letter left, words right) — the locked
 * design (VR8, user).
 */

import { el } from "../ui.js";
import { csrfFetch } from "../csrf.js";
import { dateFromParts, dateLabel, dateParts, precisionFor, validDateValue } from "../date.js";
import { navigate } from "../router.js";
import { gateScreen } from "../gate.js";
import { documentsToIdentify, drafts as draftItems, isMine, me, pendingImports, proposedPeople } from "../data.js";
import {
  loadRemoteBatch,
  loadRemoteReview,
  newReviewKey,
  pendingClosed,
  pendingLabel,
  queueDocumentReview,
} from "../remote_review.js";
import { paintTints, tintPath } from "./rows.js";
import { PageRecords } from "./review_page_state.js";

const OUTBOX_KEY = "loft-review-outbox";
const EDITS_KEY = "loft-review-edits";
/** The reviewer's reclassifications, keyed like the edits. */
const KINDS_KEY = "loft-review-kinds";
/** The reviewer's placed points, keyed like the edits. */
const POINTS_KEY = "loft-review-points";
/** The reviewer's verification, keyed page → line → the text that was
 *  verified. The text is the record's point: a line re-read under the tick
 *  no longer matches, so a stale tick cannot outlive the text it was a
 *  judgement about. */
const VERIFIED_KEY = "loft-review-verified";
/** Where the row screen was opened from: the batch it returns to on finishing. */
export const ROWS_ORIGIN_KEY = "loft-rows-origin";

// -- a device store that cannot save is shown, never swallowed --------------
// The session keeps the reviewer's work; the device copy is what survives a
// reload. A full or unavailable store is the one failure the reviewer must
// see while they can still act, so every storage catch logs the cause and
// raises the surface's failure event; the open session listens for it.
export const STORAGE_FAILURE_EVENT = "loft:review-storage-failure";

function storageFailed(message, error) {
  console.error(`review: ${message}`, error);
  window.dispatchEvent(new CustomEvent(STORAGE_FAILURE_EVENT, { detail: { message } }));
}

/** One banner per session — the first failure the reviewer can still act on. */
function showNotice(session, message) {
  if (!session || session.notice) return;
  session.notice = message;
  session.root?.prepend(noticeEl(message));
}

function noticeEl(message) {
  return el("div", { class: "rv-notice", role: "status" }, message);
}

/** The live review surface: the session the router's cleanup releases.
 *
 *  One instance holds it, so the visibility handler, the storage listener and
 *  cleanup share the same session without a loose module variable; binding a
 *  new session retires the last listener, and release removes the live one. */
export class ReviewSurface {
  constructor() {
    this.session = null;
  }

  bind(session) {
    if (this.session && this.session !== session && this.session.storageListener) {
      window.removeEventListener(STORAGE_FAILURE_EVENT, this.session.storageListener);
      delete this.session.storageListener;
    }
    session.storageListener = (event) => showNotice(session, event.detail.message);
    window.addEventListener(STORAGE_FAILURE_EVENT, session.storageListener);
    this.session = session;
  }

  release() {
    const session = this.session;
    if (session?.storageListener) {
      window.removeEventListener(STORAGE_FAILURE_EVENT, session.storageListener);
      delete session.storageListener;
    }
    this.session = null;
    return session;
  }
}

const surface = new ReviewSurface();

// -- the reviewer's edits persist (VR9: bounded and resumable) ----------------
// The confirmed write happens only on the last page, but the fixes must
// survive an accidental exit mid-document — per (batch, doc), restored on
// reopen, cleared once the confirmation lands.

export function loadEdits(batchId, docIndex) {
  try {
    const all = JSON.parse(localStorage.getItem(EDITS_KEY) || "{}");
    return all?.[batchId]?.[String(docIndex)] || {};
  } catch (error) {
    storageFailed("The saved corrections could not be read — this session starts without them.", error);
    return {};
  }
}

/** Reconcile edits against a layout: when the layout changes (new pipeline
 *  run, re-aligned lines), the edits' line indices can become stale. For
 *  each edit, if the text at its index no longer matches, try to find the
 *  edit's text elsewhere in the layout and re-map the index. Edits that
 *  can't be matched are dropped — the reviewer re-checks those lines.
 *  Returns a new edits dict with the re-mapped indices. */
export function reconcileEdits(edits, layout) {
  // An edit (a corrected text, or a "mark fine" of the verbatim text)
  // stays valid ONLY while the line it belongs to still carries the same
  // text. When the pipeline rebuilds a page and the transcription changes,
  // the old edits must ORPHAN — the reviewer re-verifies the changed lines.
  // The match is EXACT: a fuzzy re-map attaches old corrections to the
  // wrong lines after a rebuild, mixing the reviewer's text into the raw
  // transcription.
  if (!layout || !layout.lines) return edits;
  const lines = layout.lines;
  const result = {};
  for (const [idxStr, edit] of Object.entries(edits)) {
    const idx = Number(idxStr);
    // the old string format (the verbatim mark-fine) doubles as its own
    // original; the object format records what it changed FROM
    const original = typeof edit === "string" ? edit : (edit?.original ?? "");
    const lineAtIdx = lines.find((l) => l.index === idx);
    if (lineAtIdx && lineAtIdx.text === original) {
      result[idx] = edit; // the line still carries what the edit changed FROM
      continue;
    }
    // The line at this index changed (or moved). Keep the edit only when
    // its ORIGINAL text exists elsewhere in the layout.
    const matched = lines.find((l) => l.text === original);
    if (matched && !result[matched.index]) {
      result[matched.index] = edit;
      continue;
    }
    // The transcription changed under this edit — orphan it.
  }
  return result;
}

/** The layout revisions of every page in a drafts payload — the
 *  rendered page must refresh when the server's revision moves on. */
export function collectLayoutRevisions(documents) {
  const revisions = {};
  for (const doc of documents || []) {
    for (const page of doc.pages || []) {
      const revision = doc.layouts?.[page]?.revision;
      if (revision !== undefined) revisions[page] = revision;
    }
  }
  return revisions;
}

/** The pages whose server-side layout revision differs from the one the
 *  surface rendered — the stale set the refresh acts on. A page that
 *  gained a layout since the render is stale too (the recorded revision
 *  is absent); a page without a layout on either side is not. */
export function staleLayoutPages(recorded, documents) {
  const stale = [];
  for (const doc of documents || []) {
    for (const page of doc.pages || []) {
      const revision = doc.layouts?.[page]?.revision;
      if (revision !== undefined && recorded?.[page] !== revision) stale.push(page);
    }
  }
  return stale;
}

export function saveEdits(batchId, docIndex, edits) {
  try {
    const all = JSON.parse(localStorage.getItem(EDITS_KEY) || "{}");
    all[batchId] = all[batchId] || {};
    all[batchId][String(docIndex)] = edits;
    localStorage.setItem(EDITS_KEY, JSON.stringify(all));
  } catch (error) {
    storageFailed(
      "The corrections could not be saved on this device — this session still holds them, but a reload will not.",
      error,
    );
  }
}

export function clearEdits(batchId, docIndex) {
  try {
    const all = JSON.parse(localStorage.getItem(EDITS_KEY) || "{}");
    delete all?.[batchId]?.[String(docIndex)];
    localStorage.setItem(EDITS_KEY, JSON.stringify(all));
  } catch (error) {
    storageFailed("The saved corrections could not be cleared.", error);
  }
}

/** One document's five per-page maps, as stored on the device, with the
 *  page's ticks and links from the service filled in for a page the device
 *  has none for (a device switch). */
function loadPageState(batchId, docIndex, doc = null) {
  const state = {
    edits: loadEdits(batchId, docIndex),
    kinds: loadKinds(batchId, docIndex),
    points: loadPoints(batchId, docIndex),
    verified: loadVerified(batchId, docIndex),
    regions: loadRegions(batchId, docIndex),
  };
  if (doc) hydrateServerState(doc, state);
  return state;
}

/** The reviewer's ticks the draft payload carries for one page, as the
 *  verified map the surface renders. Only checked rows are ticks; the row's
 *  ordinal is 1-based, the surface's line index 0-based. */
export function ticksFromServer(ticks, lines, edits = {}) {
  const verified = {};
  for (const [ordinal, tickState] of Object.entries(ticks || {})) {
    if (tickState !== "checked") continue;
    const index = Number(ordinal) - 1;
    const line = (lines || []).find((one) => one.index === index);
    if (line) verified[index] = editedText(line, edits);
  }
  return verified;
}

/** The page's insertion links the draft payload carries, as the surface's
 *  placement map — rebuilt against the layout's own line texts so the
 *  exact-text reconciliation still holds. */
export function pointsFromServer(links, lines, edits = {}) {
  const points = {};
  for (const link of links || []) {
    const index = Number(link.insertion_row) - 1;
    const phrase = (lines || []).find((one) => one.index === index);
    if (!phrase) continue;
    const target =
      link.target_row == null ? null : (lines || []).find((one) => one.index === Number(link.target_row) - 1);
    points[index] = {
      point: {
        target_row: link.target_row ?? null,
        char_offset: link.char_offset ?? null,
        state: link.state || "proposed",
      },
      original: phrase.text ?? "",
      target_original: target ? editedText(target, edits) : "",
    };
  }
  return points;
}

/** Fill a page's ticks and links from the draft payload when the device has
 *  none — a fresh browser sees what another device recorded. */
function hydrateServerState(doc, state) {
  for (const page of doc.pages || []) {
    const lines = pageLines(doc, page);
    const edits = state.edits?.[page] || {};
    const hasTicks = doc.ticks && Object.prototype.hasOwnProperty.call(doc.ticks, page);
    if (hasTicks && !Object.keys(state.verified?.[page] || {}).length) {
      state.verified[page] = ticksFromServer(doc.ticks[page], lines, edits);
    }
    const hasLinks = doc.links && Object.prototype.hasOwnProperty.call(doc.links, page);
    if (hasLinks && !Object.keys(state.points?.[page] || {}).length) {
      state.points[page] = pointsFromServer(doc.links[page], lines, edits);
    }
  }
}

/** Forget one document's working copy on the device (the round trip landed). */
function clearPageStorage(batchId, docIndex) {
  clearEdits(batchId, docIndex);
  clearKinds(batchId, docIndex);
  clearPoints(batchId, docIndex);
  clearVerified(batchId, docIndex);
  clearRegions(batchId, docIndex);
}

// -- the reviewer's reclassifications and placements (same resumability) ------

function loadReviewMap(key, batchId, docIndex, label) {
  try {
    const all = JSON.parse(localStorage.getItem(key) || "{}");
    return all?.[batchId]?.[String(docIndex)] || {};
  } catch (error) {
    storageFailed(`The saved ${label} could not be read — this session starts without them.`, error);
    return {};
  }
}

function saveReviewMap(key, batchId, docIndex, value, label) {
  try {
    const all = JSON.parse(localStorage.getItem(key) || "{}");
    all[batchId] = all[batchId] || {};
    all[batchId][String(docIndex)] = value;
    localStorage.setItem(key, JSON.stringify(all));
  } catch (error) {
    storageFailed(
      `The ${label} could not be saved on this device — this session still holds them, but a reload will not.`,
      error,
    );
  }
}

export function loadKinds(batchId, docIndex) {
  return loadReviewMap(KINDS_KEY, batchId, docIndex, "reclassifications");
}

export function saveKinds(batchId, docIndex, kinds) {
  saveReviewMap(KINDS_KEY, batchId, docIndex, kinds, "reclassifications");
}

export function loadPoints(batchId, docIndex) {
  return loadReviewMap(POINTS_KEY, batchId, docIndex, "placements");
}

export function loadVerified(batchId, docIndex) {
  return loadReviewMap(VERIFIED_KEY, batchId, docIndex, "ticks");
}

export function saveVerified(batchId, docIndex, verified) {
  saveReviewMap(VERIFIED_KEY, batchId, docIndex, verified, "ticks");
}

/** The ticks request body for one page's verified map: one checked row per
 *  tick, in the page's own 1-based row ordinals. */
export function ticksRequest(verified) {
  return {
    ticks: Object.keys(verified || {}).map((index) => ({
      ordinal: Number(index) + 1,
      checked: true,
    })),
  };
}

/** The links request body for one page's placement map: the row the phrase
 *  sits in, its target and character offset, and the state. */
export function linksRequest(points) {
  return {
    links: Object.entries(points || {}).map(([index, entry]) => {
      const point = entry?.point || {};
      const placed = point.target_row != null && point.state !== "unset";
      return {
        insertion_row: Number(index) + 1,
        target_row: point.target_row ?? null,
        char_offset: point.char_offset ?? null,
        state: point.state || (placed ? "proposed" : "unset"),
      };
    }),
  };
}

/** Save one page's ticks/link through the service — one request per change.
 *  The device copy stays the local record; a failed request is logged, not
 *  an unhandled rejection. */
async function postPageState(session, page, kind, body) {
  try {
    const res = await csrfFetch(
      `/api/sync/batch/${encodeURIComponent(session.batch.batchId)}/page/${encodeURIComponent(page)}/${kind}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(body),
      },
    );
    if (!res.ok) console.error(`review: the page's ${kind} could not be saved (${res.status})`);
  } catch (error) {
    console.error(`review: the page's ${kind} could not be saved`, error);
  }
}

/** Send this page's ticks as one change and keep the in-memory payload in
 *  step, so navigating within the document does not replace them. */
function syncTicks(session, page) {
  const state = session.pages.of(page);
  const doc = session.batch.documents?.[session.docIndex];
  if (doc) {
    const checked = Object.fromEntries(
      Object.keys(state.verified || {}).map((index) => [String(Number(index) + 1), "checked"]),
    );
    session.batch.documents[session.docIndex] = {
      ...doc,
      ticks: { ...(doc.ticks || {}), [page]: checked },
    };
  }
  void postPageState(session, page, "ticks", ticksRequest(state.verified));
}

/** Send this page's insertion links as one change and keep the in-memory
 *  payload in step. */
function syncLinks(session, page) {
  const state = session.pages.of(page);
  const body = linksRequest(state.points);
  const doc = session.batch.documents?.[session.docIndex];
  if (doc) {
    session.batch.documents[session.docIndex] = {
      ...doc,
      links: { ...(doc.links || {}), [page]: body.links.map((link) => ({ ...link })) },
    };
  }
  void postPageState(session, page, "links", body);
}

export function clearVerified(batchId, docIndex) {
  clearReviewMap(VERIFIED_KEY, batchId, docIndex, "ticks");
}

/** The page's tint record for a row: the one whose rectangles cover the most
 *  of the row's box. The tint list and the reading's rows are different row
 *  lists (a drawn correction vs the read), so a position can never join
 *  them — the row's ink can, and the band a row mostly sits in is the colour
 *  the page shows under it. Exported for tests. */
export function tintAt(tints, box) {
  if (!box || !tints?.length) return null;
  const overlap = (r) =>
    Math.max(0, Math.min(box[2], r.x1) - Math.max(box[0], r.x0)) *
    Math.max(0, Math.min(box[3], r.y1) - Math.max(box[1], r.y0));
  let best = null;
  let bestArea = 0;
  for (const tint of tints) {
    const covered = (tint.rects || []).reduce((sum, rect) => sum + overlap(rect), 0);
    if (covered > bestArea) {
      best = tint;
      bestArea = covered;
    }
  }
  return best;
}

/** Whether a row is verified: its ticket holds the row's CURRENT text. An
 *  edit after the tick leaves it unverified — correcting a line is not
 *  saying it is right, and saying it is right is not an edit. */
export function isVerified(verified, line, edits) {
  return verified?.[line.index] === editedText(line, edits);
}

export function savePoints(batchId, docIndex, points) {
  saveReviewMap(POINTS_KEY, batchId, docIndex, points, "placements");
}

function clearReviewMap(key, batchId, docIndex, label) {
  try {
    const all = JSON.parse(localStorage.getItem(key) || "{}");
    delete all?.[batchId]?.[String(docIndex)];
    localStorage.setItem(key, JSON.stringify(all));
  } catch (error) {
    storageFailed(`The saved ${label} could not be cleared.`, error);
  }
}

export function clearKinds(batchId, docIndex) {
  clearReviewMap(KINDS_KEY, batchId, docIndex, "reclassifications");
}

export function clearPoints(batchId, docIndex) {
  clearReviewMap(POINTS_KEY, batchId, docIndex, "placements");
}

/** Drop a reclassification whose line changed under it — the same exact-text
 *  rule as the edits: the reviewer re-classifies a line they can still read
 *  as the line they classified. */
export function reconcileKinds(kinds, layout) {
  const source = kinds || {};
  if (!layout?.lines) return source;
  const out = {};
  let dropped = false;
  for (const [idx, entry] of Object.entries(source)) {
    const line = layout.lines.find((one) => one.index === Number(idx));
    if (line && line.text === entry?.original) out[idx] = entry;
    else dropped = true;
  }
  return dropped ? out : source;
}

/** Drop a placement whose phrase or target line changed under it. */
export function reconcilePoints(points, layout, edits = {}) {
  const source = points || {};
  if (!layout?.lines) return source;
  const out = {};
  let dropped = false;
  for (const [idx, entry] of Object.entries(source)) {
    const line = layout.lines.find((one) => one.index === Number(idx));
    const target = layout.lines.find((one) => one.index === (entry?.point?.target_row ?? 0) - 1);
    // the phrase AND the target's text are the placement's contract: editing
    // the target moves its word gaps, so the old point no longer names one.
    // The target text is REQUIRED: an entry that cannot name the text its
    // `after` was computed against (a record from before the contract, or a
    // proposal the map never held) cannot be checked when the reading
    // changes, and a guessed gap would insert the phrase at the wrong word.
    const targetHolds =
      typeof entry?.target_original === "string" && editedText(target || {}, edits) === entry.target_original;
    if (line && target && line.text === entry?.original && targetHolds) out[idx] = entry;
    else dropped = true;
  }
  return dropped ? out : source;
}

// the document's own facts (title, date) persist like the edits do: a
// reviewer who typed them and lost the page must not retype them, and a
// confirmed document's facts live in the archive, so they clear on confirm
const DOC_FACTS_KEY = "loft-review-docfacts";

export function loadDocFacts(batchId, docIndex) {
  try {
    const all = JSON.parse(localStorage.getItem(DOC_FACTS_KEY) || "{}");
    return all?.[batchId]?.[String(docIndex)] || null;
  } catch (error) {
    storageFailed("The document's saved facts could not be read — its fields start empty.", error);
    return null;
  }
}

export function saveDocFacts(batchId, docIndex, facts) {
  try {
    const all = JSON.parse(localStorage.getItem(DOC_FACTS_KEY) || "{}");
    all[batchId] = all[batchId] || {};
    all[batchId][String(docIndex)] = facts;
    localStorage.setItem(DOC_FACTS_KEY, JSON.stringify(all));
  } catch (error) {
    storageFailed(
      "The document's facts could not be saved on this device — this session still holds them, but a reload will not.",
      error,
    );
  }
}

export function clearDocFacts(batchId, docIndex) {
  try {
    const all = JSON.parse(localStorage.getItem(DOC_FACTS_KEY) || "{}");
    delete all?.[batchId]?.[String(docIndex)];
    localStorage.setItem(DOC_FACTS_KEY, JSON.stringify(all));
  } catch (error) {
    storageFailed("The saved document facts could not be cleared.", error);
  }
}

/** Save the current page\'s review state (scroll, view, selected line) to
 * localStorage so the reviewer never loses their place (VR9, VR17).
 * Keyed by batch + page index; expects the doc index to validate. */
export function saveResumePosition(batchId, docIndex, pageId, selLine, view, scrollTop, readRotation) {
  try {
    const key = `rv-res-${batchId}-${pageId}`;
    const data = JSON.stringify({ docIndex, selLine, view, scrollTop, readRotation, ts: Date.now() });
    localStorage.setItem(key, data);
  } catch (error) {
    storageFailed("The review position could not be saved on this device.", error);
  }
}

export function loadResumePosition(batchId, pageId) {
  try {
    const key = `rv-res-${batchId}-${pageId}`;
    const raw = localStorage.getItem(key);
    if (!raw) return null;
    return JSON.parse(raw);
  } catch (error) {
    storageFailed("The saved review position could not be read.", error);
    return null;
  }
}

export function clearResumePosition(batchId, pageId) {
  try {
    localStorage.removeItem(`rv-res-${batchId}-${pageId}`);
  } catch (error) {
    storageFailed("The saved review position could not be cleared.", error);
  }
}

/** Save the current session page's resume position before navigation. */
function saveCurrentResumePosition(session) {
  const { batch, docIndex, pageIndex, selLine, view, readRotation } = session;
  const doc = batch.documents[docIndex];
  const pageId = doc?.pages?.[pageIndex];
  if (pageId !== undefined && session.txBody) {
    saveResumePosition(batch.batchId, docIndex, pageId, selLine, view, session.txBody.scrollTop ?? 0, readRotation);
  }
}

/** The full bounding box of all lines in the layout, or null if there
 * are no line boxes. The margin is the line-0 top: the band anchor\'s
 * half-line margin. */
export function initialViewRect(layout) {
  // The WHOLE letter, centered. A first-line zoom is the wrong anchor: the
  // first line is not the extent every later line needs, so the letter
  // would jog sideways as the reviewer reads down.
  // The letter's full extent fills the pane; the vertical scroll then
  // reveals the rest with the letter centered the whole way down.
  return contentBounds(layout);
}

function contentBounds(layout) {
  const lines = (layout?.lines || []).filter((l) => l.box);
  if (!lines.length) return null;
  const allX = lines.flatMap((l) => [l.box[0], l.box[2]]);
  const allY = lines.flatMap((l) => [l.box[1], l.box[3]]);
  const r = Math.max(allX[1] - allX[0], allY[1] - allY[0]) * 0.05;
  return {
    x: Math.min(...allX) - r,
    y: Math.min(...allY) - r,
    width: Math.max(...allX) - Math.min(...allX) + 2 * r,
    height: Math.max(...allY) - Math.min(...allY) + 2 * r,
  };
}

/** Reject (bin) persistence: a simple localStorage marker so the batch
 *  list filters rejected documents across page loads. The bin is
 *  recoverable (AC30): clearRejection reinstates the document. */
export function saveRejection(batchId, docIndex) {
  try {
    const key = `rv-rej-${batchId}-${docIndex}`;
    localStorage.setItem(key, "1");
  } catch (error) {
    storageFailed("The rejected document could not be recorded on this device.", error);
  }
}

export function loadRejections(batchId) {
  try {
    const prefix = `rv-rej-${batchId}-`;
    const set = new Set();
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k && k.startsWith(prefix)) set.add(k.slice(prefix.length));
    }
    return set;
  } catch (error) {
    storageFailed("The rejected documents could not be read — the list starts empty.", error);
    return new Set();
  }
}

export function clearRejection(batchId, docIndex) {
  try {
    localStorage.removeItem(`rv-rej-${batchId}-${docIndex}`);
  } catch (error) {
    storageFailed("The rejected document could not be restored on this device.", error);
  }
}

// -- pure helpers (exported for tests) ----------------------------------------

/** The corrected text of one page: the reading as the surface shows it —
 *  pointed interjections read inside their target row, marginalia and notes
 *  as their own rows, rows with no words omitted. A page with no layout is
 *  its raw guess. */
export function correctedPageText(doc, page, edits, kinds = {}, points = {}, regions = {}) {
  const { rows, inline } = readingRows(doc, page, edits?.[page] || {}, kinds?.[page], points?.[page]);
  const texts = new Map();
  for (const row of rows) {
    let text = row.text;
    const list = [...(inline.get(row.line.index) || [])].sort(
      (a, b) =>
        pointAfter(b.line, effectivePoint(b.line, points?.[page]) || {}) -
        pointAfter(a.line, effectivePoint(a.line, points?.[page]) || {}),
    );
    for (const interjection of list) {
      text = insertTextAfterWord(
        text,
        interjection.text,
        pointAfter(interjection.line, effectivePoint(interjection.line, points?.[page]) || {}),
      );
    }
    texts.set(row.line.index, text);
  }
  const flat = rows.map((row) => texts.get(row.line.index)).join("\n");
  // a page the reviewer grouped reads as pieces: its lines inside a piece,
  // a blank line between pieces — the archive's text keeps the page's blocks.
  // An ungrouped page is exactly the reading, one line per row.
  if (!Array.isArray(regions?.[page]?.groups) || !regions[page].groups.length) return flat;
  const { groups } = pageRegions(
    regions[page],
    rows.map((row) => row.line.index),
  );
  return groups
    .map((group) =>
      group
        .map((index) => texts.get(index))
        .filter((text) => text !== undefined)
        .join("\n"),
    )
    .filter(Boolean)
    .join("\n\n");
}

/** The corrected document text — the page's text, pages joined with "\n", the
 *  shape the CLI review gate confirms (tools/pipeline.py review()). */
export function correctedDocumentText(doc, edits, kinds = {}, points = {}, regions = {}) {
  return doc.pages.map((p) => correctedPageText(doc, p, edits, kinds, points, regions)).join("\n");
}

// -- the outbox (the JS mirror of tools/sync.py Outbox: nothing confirmed
//    is lost to a failed push) ------------------------------------------------

export function outboxPending() {
  try {
    const items = JSON.parse(localStorage.getItem(OUTBOX_KEY) || "[]");
    return Array.isArray(items) ? items : [];
  } catch {
    return [];
  }
}

export function outboxAdd(payload) {
  const items = outboxPending();
  items.push(payload);
  localStorage.setItem(OUTBOX_KEY, JSON.stringify(items));
}

export function outboxDrop(payload) {
  const key = JSON.stringify(payload);
  localStorage.setItem(OUTBOX_KEY, JSON.stringify(outboxPending().filter((p) => JSON.stringify(p) !== key)));
}

async function postConfirmation(payload) {
  const res = await csrfFetch("/api/sync/confirmations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`confirmation rejected (${res.status})`);
}

async function postApproval(payload) {
  const res = await csrfFetch("/api/sync/approvals", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`approval rejected (${res.status})`);
}

/** Push one queued item to the endpoint it belongs to: a page approval or a
 *  document-level confirmation/rejection. */
async function postPayload(payload) {
  return payload.kind === "approval" ? postApproval(payload) : postConfirmation(payload);
}

/** Push a confirmation; on failure it stays in the outbox. The outbox is
 *  retried on every subsequent confirm and on the batch screen. Returns
 *  whether the backend recorded it. */
async function confirmDocument(payload) {
  try {
    await postPayload(payload);
  } catch (error) {
    console.warn("review: push failed — kept in the outbox", error);
    outboxAdd(payload);
    return false;
  }
  await retryOutbox();
  return true;
}

/** Retry the outbox's pending confirmations (the laptop was off); drop
 *  each item once the backend records it. */
async function retryOutbox() {
  for (const item of outboxPending()) {
    try {
      await postPayload(item);
      outboxDrop(item);
    } catch {
      return; // still unreachable — leave the rest
    }
  }
}

// -- the view -----------------------------------------------------------------

export function render(main, ctx, state) {
  if (ctx.arg) {
    // #/review/<batch>/<doc>/<page> — the surface's position lives in the
    // URL, so a refresh restores the current page, never the document
    // list. rest is [review, <batch>, <doc>, <page>] — the batch is ctx.arg.
    const doc = Number(ctx.rest?.[2]);
    const page = Number(ctx.rest?.[3]);
    const initial = Number.isInteger(doc) && Number.isInteger(page) ? { doc, page } : null;
    renderBatch(main, ctx.arg, state, initial);
  } else {
    renderBatchList(main, state);
  }
}

/** The sign-in gate (the sync APIs are private) — same screen as the
 *  archive gate so the reviewer knows what to do. */
function signedOut(main) {
  main.replaceChildren(gateScreen());
}

const BATCH_TIMEOUT_MS = 8000;

/** The review hub's frame — painted before the batches answer, so a slow
 *  connection is never an empty page. */
function reviewTopbar(backTarget = "home") {
  return el("div", { class: "rv-topbar" }, [
    el("button", { class: "rv-back", onclick: () => navigate(backTarget) }, "← Home"),
    el("div", { class: "rv-topbar-titles" }, [el("div", { class: "rv-tt" }, "Review")]),
  ]);
}

/** An error screen is never a dead end (a non-technical user cannot be
 *  expected to find the browser's back arrow). Every
 *  failure renders the top bar with a back arrow, the message, and a retry
 *  when the caller can offer one. */
function renderError(main, message, backTarget = "home", retry = null) {
  const root = el("div", { class: "rv" }, [
    reviewTopbar(backTarget),
    el("div", { class: "rv-note" }, message),
    retry ? el("button", { class: "btn", onclick: retry }, "Try again") : null,
  ]);
  main.replaceChildren(root);
}

/** The review queue's counts — the claims the live store holds (C1). A
 *  static host has no API, so the note is simply absent there. */
async function claimsSummary() {
  try {
    const res = await fetch("/api/claims", { headers: { Accept: "application/json" } });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

/** The queue line: how many claims each origin kind holds. */
function claimsNote(summary) {
  const counts = summary?.counts ?? {};
  const total = Object.values(counts).reduce((sum, count) => sum + Number(count || 0), 0);
  if (!total) return null;
  const parts = ["import", "document", "memory", "integrity"]
    .filter((kind) => counts[kind])
    .map((kind) => `${counts[kind]} ${kind}${counts[kind] === 1 ? "" : "s"}`);
  return el("div", { class: "rv-note" }, `Review queue: ${parts.join(", ")}.`);
}

/** The review hub's work sections — shared by the LAN and remote hubs so
 *  both present the same batches as rows to check, transcriptions and
 *  before-row-check work. */
function hubBatchSections(batches) {
  const isOpen = (b) => b.status !== "confirmed" && (b.boundaries ?? []).some((x) => x.status !== "confirmed");
  const started = (b) => (b.documents_ready ?? []).length + (b.documents_partial ?? []).length;
  return {
    toCheck: batches.filter((b) => (b.pages_pending || []).length),
    open: batches.filter((b) => isOpen(b) && started(b) > 0),
    beforeGate: batches.filter((b) => isOpen(b) && (b.boundaries ?? []).length > 0 && started(b) === 0),
  };
}

/** The remote review's hub: open claims and their documents from the release,
 *  with the caller's pending commands shown beside them. */
async function renderRemoteBatchList(main, state) {
  main.replaceChildren(reviewTopbar(), el("div", { class: "rv-note" }, "Loading the work…"));
  let review;
  try {
    const loaded = await loadRemoteReview();
    if (loaded.unauthorized) return signedOut(main);
    review = loaded.review;
  } catch (error) {
    renderError(main, `Could not load the review work (${error.message}).`, "home", () =>
      renderRemoteBatchList(main, state),
    );
    return;
  }
  const documents = Array.isArray(review?.documents) ? review.documents : [];
  const batches = Array.isArray(review?.batches) ? review.batches : [];
  const labels = new Map(batches.map((batch) => [batch.batch_id, batch.label || batch.batch_id]));
  const pending = documents.filter(pendingClosed);
  const open = documents.filter((doc) => !pendingClosed(doc));
  const sections = hubBatchSections(batches);
  main.replaceChildren(reviewTopbar());
  const queue = claimsNote({ counts: review?.counts });
  if (queue) main.append(queue);
  if (!open.length && !pending.length && !sections.toCheck.length && !sections.beforeGate.length) {
    if (queue) main.append(el("div", { class: "rv-note" }, "No transcriptions are waiting for review."));
    else renderError(main, "No review work waiting — everything is confirmed.");
    return;
  }
  if (sections.toCheck.length) {
    main.append(el("h2", { class: "rv-section-title" }, "Check the rows — pages the machine has read"));
    const list = el("div", { class: "rv-list" });
    for (const batch of sections.toCheck) {
      const count = batch.pages_pending.length;
      const first = batch.pages_pending[0];
      const docIndex = (batch.boundaries || []).findIndex((boundary) => (boundary.pages || []).includes(first));
      const pageIndex = (batch.boundaries?.[docIndex]?.pages || []).indexOf(first);
      const card = el(
        "button",
        {
          class: "rv-card",
          onclick: () => {
            sessionStorage.removeItem(ROWS_ORIGIN_KEY);
            if (docIndex >= 0 && pageIndex >= 0) navigate(`#/rows/${batch.batch_id}/${docIndex}/${pageIndex}`);
            else navigate(`review/${batch.batch_id}`);
          },
        },
        [
          el("div", { class: "rv-card-main" }, [
            el("div", { class: "rv-card-title" }, batch.label || batch.batch_id),
            el("div", { class: "rv-card-sub" }, `${count} page${count === 1 ? "" : "s"} to check`),
          ]),
          el("span", { class: "rv-chip" }, "Rows to check"),
        ],
      );
      list.append(card);
    }
    main.append(list);
  }
  if (open.length) {
    main.append(
      el("h2", { class: "rv-section-title" }, "Transcriptions — check the machine's reading of scanned pages"),
    );
    const list = el("div", { class: "rv-list" });
    const ordered = [...open].sort(
      (a, b) =>
        String(a.batch_id).localeCompare(String(b.batch_id)) || Number(a.doc_index || 0) - Number(b.doc_index || 0),
    );
    for (const doc of ordered) {
      const batchId = String(doc.batch_id || "");
      const batchDocs = open
        .filter((entry) => String(entry.batch_id) === batchId)
        .sort((a, b) => Number(a.doc_index || 0) - Number(b.doc_index || 0));
      const index = Math.max(
        0,
        batchDocs.findIndex((entry) => entry.document_id === doc.document_id),
      );
      const title = doc.title || `Document ${doc.doc_index || index + 1}`;
      const note = doc.pending?.length ? pendingLabel(doc) : "";
      const sub = `${labels.get(batchId) || batchId}${note ? ` · ${note}` : ""}`;
      const card = el("button", { class: "rv-card", onclick: () => navigate(`review/${batchId}/${index}/0`) }, [
        el("div", { class: "rv-card-main" }, [
          el("div", { class: "rv-card-title" }, title),
          el("div", { class: "rv-card-sub" }, sub),
        ]),
        el("span", { class: "rv-chip" }, doc.pending?.length ? "Pending" : "Awaiting review"),
      ]);
      list.append(card);
    }
    main.append(list);
  }
  if (sections.beforeGate.length) {
    main.append(el("h2", { class: "rv-section-title" }, "Before the row check — pages not yet read as rows"));
    const list = el("div", { class: "rv-list" });
    for (const batch of sections.beforeGate) {
      const boundaries = (batch.boundaries || []).length;
      const pages = Object.keys(batch.pages || {}).length;
      const card = el("button", { class: "rv-card", onclick: () => navigate(`review/${batch.batch_id}`) }, [
        el("div", { class: "rv-card-main" }, [
          el("div", { class: "rv-card-title" }, batch.label || batch.batch_id),
          el(
            "div",
            { class: "rv-card-sub" },
            `${boundaries} documents · ${pages} pages — no page has passed the row check`,
          ),
        ]),
        el("span", { class: "rv-chip" }, "Before the row check"),
      ]);
      list.append(card);
    }
    main.append(list);
  }
  if (pending.length) {
    main.append(el("h2", { class: "rv-section-title" }, "Pending changes — waiting for the laptop"));
    const list = el("div", { class: "rv-list" });
    for (const doc of pending) {
      const title = doc.title || `Document ${doc.doc_index || ""}`;
      list.append(
        el("div", { class: "rv-card" }, [
          el("div", { class: "rv-card-main" }, [
            el("div", { class: "rv-card-title" }, title),
            el("div", { class: "rv-card-sub" }, pendingLabel(doc)),
          ]),
          el("span", { class: "rv-chip" }, "Pending"),
        ]),
      );
    }
    main.append(list);
  }
}

async function renderBatchList(main, state) {
  if (state?.remote) return renderRemoteBatchList(main, state);
  // Paint the frame synchronously: the batch list reads the registry and
  // work files, and a slow/offline connection must not leave a blank page.
  main.replaceChildren(reviewTopbar(), el("div", { class: "rv-note" }, "Loading the work…"));
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), BATCH_TIMEOUT_MS);
  let batches;
  try {
    const res = await fetch("/api/sync/batches", {
      headers: { Accept: "application/json" },
      signal: controller.signal,
    });
    if (res.status === 401) return signedOut(main);
    if (!res.ok) {
      // Surface the server's remedy, not an internal status code — an
      // unmounted workspace must say so (the review work is not "none").
      let detail = "";
      try {
        const body = await res.json();
        detail = String(body.detail || body.error || "");
      } catch {
        // a non-JSON failure still falls back to the status line below
      }
      throw new Error(detail || `batches (${res.status})`);
    }
    batches = (await res.json()).batches;
  } catch (error) {
    const message = controller.signal.aborted
      ? "The work list took too long to load. Check the connection and try again."
      : `Could not load the batches (${error.message}).`;
    renderError(main, message, "home", () => renderBatchList(main, state));
    return;
  } finally {
    clearTimeout(timer);
  }
  main.replaceChildren();
  // a batch with nothing left to review (all boundaries confirmed, or the
  // registry says so) does not belong on the review hub; the empty message
  // appears only when there is no review work anywhere — state is always the
  // app state object, so `!state` never fires
  // The transcription review is the stage AFTER the row check: only a batch
  // whose documents have all their pages checked is reviewable words. A batch
  // with boundaries but none ready is waiting on the row check (its pages may
  // predate the reader entirely — the strip-era piles), so it is named as
  // such, never offered as transcription work.
  const sections = hubBatchSections(batches);
  const toCheck = sections.toCheck;
  const open = sections.open;
  const beforeGate = sections.beforeGate;
  const toIdentify = state ? documentsToIdentify(state) : [];
  const hasWork =
    toCheck.length > 0 ||
    open.length > 0 ||
    beforeGate.length > 0 ||
    toIdentify.length > 0 ||
    (state && (pendingImports(state).length > 0 || draftItems(state.items).length > 0));
  if (!hasWork) {
    renderError(main, "No review work waiting — everything is confirmed.");
    return;
  }
  main.append(reviewTopbar());
  const queue = claimsNote(await claimsSummary());
  if (queue) main.append(queue);

  if (toCheck.length) {
    main.append(el("h2", { class: "rv-section-title" }, "Check the rows — pages the machine has read"));
    const list = el("div", { class: "rv-list" });
    for (const batch of toCheck) {
      const count = batch.pages_pending.length;
      // the card opens the first page still waiting — the row screen works
      // one page at a time (docs/PLAN/row-review-ux.md)
      const first = batch.pages_pending[0];
      const docIndex = (batch.boundaries || []).findIndex((boundary) => (boundary.pages || []).includes(first));
      const pageIndex = (batch.boundaries?.[docIndex]?.pages || []).indexOf(first);
      const card = el(
        "button",
        {
          class: "rv-card",
          onclick: () => {
            sessionStorage.removeItem(ROWS_ORIGIN_KEY);
            if (docIndex >= 0 && pageIndex >= 0) navigate(`#/rows/${batch.batch_id}/${docIndex}/${pageIndex}`);
            else navigate(`review/${batch.batch_id}`);
          },
        },
        [
          el("div", { class: "rv-card-main" }, [
            el("div", { class: "rv-card-title" }, batch.label || batch.batch_id),
            el("div", { class: "rv-card-sub" }, `${count} page${count === 1 ? "" : "s"} to check`),
          ]),
          el("span", { class: "rv-chip" }, "Rows to check"),
        ],
      );
      list.append(card);
    }
    main.append(list);
  }

  if (open.length) {
    main.append(
      el("h2", { class: "rv-section-title" }, "Transcriptions — check the machine's reading of scanned pages"),
    );
    const list = el("div", { class: "rv-list" });
    for (const batch of open) {
      const boundaries = batch.boundaries || [];
      const confirmed = boundaries.filter((b) => b.status === "confirmed").length;
      const ready = (batch.documents_ready ?? []).length;
      const partial = (batch.documents_partial ?? []).length;
      const progress = `${ready} of ${boundaries.length} documents ready to review${
        partial ? ` · ${partial} partly checked` : ""
      } · ${confirmed} confirmed`;
      const card = el("button", { class: "rv-card", onclick: () => navigate(`review/${batch.batch_id}`) }, [
        el("div", { class: "rv-card-main" }, [
          el("div", { class: "rv-card-title" }, batch.label || batch.batch_id),
          el("div", { class: "rv-card-sub" }, progress),
        ]),
        el("span", { class: "rv-chip" }, confirmed && confirmed === boundaries.length ? "Reviewed" : "Awaiting review"),
      ]);
      list.append(card);
    }
    main.append(list);
  }

  // Batches whose documents sit before the row check: nothing to review as
  // words yet — the pages need their rows checked (or, when they predate the
  // reader, re-reading) before the transcription queue can hold them.
  if (beforeGate.length) {
    main.append(el("h2", { class: "rv-section-title" }, "Before the row check — pages not yet read as rows"));
    const list = el("div", { class: "rv-list" });
    for (const batch of beforeGate) {
      const boundaries = (batch.boundaries || []).length;
      const pages = Object.keys(batch.pages || {}).length;
      const card = el("button", { class: "rv-card", onclick: () => navigate(`review/${batch.batch_id}`) }, [
        el("div", { class: "rv-card-main" }, [
          el("div", { class: "rv-card-title" }, batch.label || batch.batch_id),
          el(
            "div",
            { class: "rv-card-sub" },
            `${boundaries} documents · ${pages} pages — no page has passed the row check`,
          ),
        ]),
        el("span", { class: "rv-chip" }, "Before the row check"),
      ]);
      list.append(card);
    }
    main.append(list);
  }

  // Import sessions — identity extraction from documents (a document, etc.)
  if (state) {
    const pending = pendingImports(state);
    if (pending.length) {
      const count = proposedPeople(state).length;
      const note =
        count === 1
          ? "1 person from the import is waiting to be confirmed — the tree shows only confirmed family."
          : `${count} people from the import are waiting to be confirmed — the tree shows only confirmed family.`;
      main.append(el("h2", { class: "rv-section-title" }, "Import sessions — confirm who belongs in the family tree"));
      const list = el("div", { class: "rv-list" });
      pending.forEach((session) => {
        const card = el("button", { class: "rv-card", onclick: () => navigate(`import/${session.id}`) }, [
          el("div", { class: "rv-card-main" }, [
            el("div", { class: "rv-card-title" }, session.title || "Import session"),
            el("div", { class: "rv-card-sub" }, note),
          ]),
          el("span", { class: "rv-chip" }, "Awaiting review"),
        ]);
        list.append(card);
      });
      main.append(list);
    }
  }

  // Identify people/places — an agreed document's mentions (stage 8). A
  // document the pass has not read is listed here too: opening it runs the
  // pass once.
  if (toIdentify.length) {
    main.append(el("h2", { class: "rv-section-title" }, "Identify people/places — the names a document carries"));
    const list = el("div", { class: "rv-list" });
    for (const item of toIdentify) {
      const refs = [...(item.people ?? []), ...(item.places ?? [])];
      const proposed = refs.filter((ref) => ref.status === "proposed").length;
      const sub = item.identified
        ? `${proposed} ${proposed === 1 ? "mention" : "mentions"} awaiting a decision`
        : "Read for people and places";
      const card = el("button", { class: "rv-card", onclick: () => navigate(`identify/${item.id}`) }, [
        el("div", { class: "rv-card-main" }, [
          el("div", { class: "rv-card-title" }, item.title || item.id),
          el("div", { class: "rv-card-sub" }, sub),
        ]),
        el("span", { class: "rv-chip" }, "Identities"),
      ]);
      list.append(card);
    }
    main.append(list);
  }

  // Drafts — unfinished stories are review work too
  if (state) {
    const allDrafts = draftItems(state.items);
    const signedIn = me(state);
    const shown = signedIn ? allDrafts.filter((d) => isMine(d, state)) : allDrafts;
    if (shown.length) {
      const label = signedIn ? "Your unfinished stories" : "Unfinished stories";
      main.append(el("h2", { class: "rv-section-title" }, `${label} — pick up where you left off`));
      const list = el("div", { class: "rv-list" });
      shown.forEach((d) => {
        const title = d.title || d.text?.slice(0, 60) || "Untitled";
        const card = el("button", { class: "rv-card", onclick: () => navigate(`/item/${d.id}`) }, [
          el("div", { class: "rv-card-main" }, [
            el("div", { class: "rv-card-title" }, title),
            el("div", { class: "rv-card-sub" }, "Click to continue this story"),
          ]),
          el("span", { class: "rv-chip" }, "Draft"),
        ]);
        list.append(card);
      });
      main.append(list);
    }
  }
}

/** The batch's document cards — the wireframe's VIEW 1 with real data. */
async function renderBatch(main, batchId, state, initial = null) {
  if (state?.remote) {
    let data;
    try {
      const loaded = await loadRemoteBatch(batchId, state.me?.person ?? null);
      if (loaded.unauthorized) return signedOut(main);
      data = loaded.batch;
    } catch (error) {
      renderError(main, `Could not load the drafts (${error.message}).`);
      return;
    }
    showLoadedBatch(main, batchId, state, initial, data, true);
    return;
  }
  let data;
  try {
    const res = await fetch(`/api/sync/batch/${encodeURIComponent(batchId)}/drafts`, {
      headers: { Accept: "application/json" },
    });
    if (res.status === 401) return signedOut(main);
    if (!res.ok) throw new Error(`drafts (${res.status})`);
    data = await res.json();
  } catch (error) {
    renderError(main, `Could not load the drafts (${error.message}).`);
    return;
  }
  await retryOutbox();
  showLoadedBatch(main, batchId, state, initial, data, false);
}

function showLoadedBatch(main, batchId, state, initial, data, remote) {
  // a document's checked pages are its reviewable pages: the unchecked ones
  // carry the machine's draft rows, so they wait (the transcript stage is
  // after the row check). The document itself can only be confirmed once
  // EVERY page is past the check.
  const documents = (data.documents || []).map((doc) => {
    // an answer without the field predates the gate: every page counts as
    // checked (the server always sends it)
    const readyPages = doc.pages_ready ?? doc.pages ?? [];
    const waitingPages = (doc.pages || []).filter((p) => !readyPages.includes(p));
    if (!waitingPages.length) return doc;
    return { ...doc, pages: (doc.pages || []).filter((p) => readyPages.includes(p)), waitingPages };
  });
  const label = data.label || batchId;
  const confirmed = documents.filter((d) => d.status === "confirmed").length;
  const root = el("div", { class: "rv" }, [
    el("div", { class: "rv-topbar" }, [
      el("button", { class: "rv-back", onclick: () => navigate("review") }, "← Review"),
      el("div", { class: "rv-topbar-titles" }, [
        el("div", { class: "rv-tt" }, label),
        el("div", { class: "rv-ts" }, `${confirmed} of ${documents.length} in this batch confirmed`),
      ]),
    ]),
  ]);
  main.replaceChildren(root);
  if (!documents.length) {
    root.append(el("div", { class: "rv-note" }, "This batch has no text documents to review."));
    root.append(el("button", { class: "rv-btn", onclick: () => renderBatchList(root, state) }, "← Back to review"));
    return;
  }
  // The transcription stage sits after the row check: a document whose pages
  // have not passed it is not reviewable words yet, however someone reached
  // this URL (the hub does not offer it; a deep link must not either).
  // after the mapping above, `doc.pages` IS the checked pages: a document with
  // none has nothing reviewable yet (it is before the row check), while one
  // with some can be reviewed page by page
  const beforeGate = (doc) => !(doc?.pages ?? []).length;
  const batch = { batchId, label, documents, processing: data.processing || {}, remote };
  if (initial) {
    const { doc, page } = initial;
    if (Number.isInteger(doc) && doc >= 0 && doc < documents.length && beforeGate(documents[doc])) {
      root.append(
        el("div", { class: "rv-note" }, "This document's pages have not passed the row check — check its rows first."),
      );
      root.append(el("button", { class: "rv-btn", onclick: () => navigate("review") }, "← Review"));
      return;
    }
    if (Number.isInteger(doc) && doc >= 0 && doc < documents.length) {
      const session = makeSession(batch, doc);
      session.pageIndex = Math.min(Math.max(page, 0), documents[doc].pages.length - 1);
      renderSurface(root, session);
      return;
    }
  }
  // Confirmed and rejected documents are not listed — the review list is
  // the work still to do. The original documents index is kept for the
  // confirmation payload (the CLI gate's 1-based boundaries order).
  // apply persisted rejections before filtering
  const rejectedSet = remote ? new Set() : loadRejections(batchId);
  documents.forEach((d, i) => {
    if (rejectedSet.has(String(i))) d.status = "rejected";
  });
  const awaiting = documents
    .map((doc, i) => ({ doc, i }))
    .filter(({ doc }) => doc.status !== "confirmed" && doc.status !== "rejected" && !beforeGate(doc));
  const waiting = documents.map((doc, i) => ({ doc, i })).filter(({ doc }) => beforeGate(doc));
  if (waiting.length) {
    root.append(
      el(
        "div",
        { class: "rv-note" },
        `${waiting.length} document${waiting.length === 1 ? "" : "s"} in this batch cannot be reviewed as words yet — no page has passed the row check.`,
      ),
    );
  }
  if (!awaiting.length) {
    root.append(
      el(
        "div",
        { class: "rv-note" },
        waiting.length
          ? "No page in this batch is past the row check yet."
          : `All ${documents.length} document${documents.length === 1 ? "" : "s"} in this batch ${documents.length === 1 ? "is" : "are"} confirmed.`,
      ),
    );
    return;
  }
  const list = el("div", { class: "rv-list" });
  awaiting.forEach(({ doc, i }, n) => {
    const chip = el("span", { class: "rv-chip" }, "Awaiting review");
    // the hint that makes a document identifiable: its greeting, or the
    // first line of its first page — never the technical page ids
    const hint =
      doc.greeting ||
      (doc.pages[0] && doc.texts?.[doc.pages[0]]
        ? doc.texts[doc.pages[0]]
            .split("\n")
            .find((l) => l.trim())
            ?.trim()
            .slice(0, 48)
        : null);
    const card = el(
      "button",
      {
        class: "rv-card",
        onclick: () => openReview(root, batch, i),
      },
      [
        el("div", { class: "rv-card-main" }, [
          el("div", { class: "rv-card-title" }, `Document ${n + 1} of ${awaiting.length}`),
          el("div", { class: "rv-card-sub" }, `${doc.pages.length} pages${hint ? ` · begins “${hint}”` : ""}`),
        ]),
        chip,
      ],
    );
    list.append(card);
  });
  root.append(list);
}

// -- the review surface -------------------------------------------------------

/** The surface's position lives in the URL (#/review/<batch>/<doc>/<page>),
 * so a browser refresh restores the current page. replaceState keeps the
 * flips in-place (fast, selection preserved) while making the position
 * refreshable. */
function syncSurfaceUrl(session) {
  if (!session?.batch?.batchId) return;
  const target = `#/review/${session.batch.batchId}/${session.docIndex}/${session.pageIndex}`;
  if (location.hash !== target) history.replaceState(null, "", target);
}

function makeSession(batch, docIndex) {
  const session = {
    layoutRevisions: collectLayoutRevisions(batch.documents), // page -> revision, the staleness baseline
    processingWas: false, // the re-read poll's previous processing state
    visHandler: null, // the visibility-change refresh handler
    remote: Boolean(batch.remote),
    batch,
    docIndex,
    pageIndex: 0,
    edits: {}, // page -> {lineIndex: correctedText} — resumable (VR9), loaded below
    kinds: {}, // page -> {lineIndex: {kind, original}} — the reviewer's reclassification
    points: {}, // page -> {lineIndex: {point, original}} — the reviewer's placement
    verified: {}, // page -> {lineIndex: the text the reviewer verified}
    regions: {}, // page -> {groups: [[lineIndex, …]]} — the reviewer's pieces
    moving: null, // the interjection line being moved in the transcript
    ctxHost: null, // the pane's selected-row region (its kinds and its acts)
    moveHost: null, // the pane's caret-mode bar
    factsHost: null, // the pane's title/date region (the last page)
    gateHost: null, // the pane's gate: what blocks the confirm, and its remedy
    statusHost: null, // the pane's footer: verified count + bulk act
    pane: null, // the pane itself (its data-state drives which regions show)
    factsBlocked: false, // the confirm was pressed with a title or date missing
    selLine: null, // selected transcription line (or null)
    editing: null, // line index in edit mode (or null)
    root: null, // the rv DOM root (filled by renderSurface)
    txBody: null, // the transcription pane body
    imgBox: null, // the page-image pane (filled by openViewer)
    layer: null, // the transform-scaled layer: the <img> + the line boxes
    img: null, // the page <img>
    imgSize: null, // {w, h} — the image's natural size, once loaded
    view: null, // the visible rectangle in display px {x, y, width, height}
    contentTop: 0, // the writing's first line-box top (rot 0) — the band anchor
    resizer: null, // the pane resize observer (re-fit when it becomes visible)
    userMoved: false, // the reviewer has panned/zoomed — stop auto-fitting
    lastFitSize: null, // the pane size the initial view fitted against
    rotation: 0, // the view keeps the page's own orientation; the rows screen turns the page
    syncLock: false, // the dual-pane link's feedback lock
    processingTimer: null, // the poll while the backend re-reads the page
    reviewKeys: {}, // the remote command idempotency keys per document
    advanceTimer: null, // the remote confirmation's advance delay
  };
  session.pages = new PageRecords(session);
  // a load failure is a device-store failure too: listen before loading, so
  // the session can show what it could not read
  surface.bind(session);
  Object.assign(session, loadPageState(batch.batchId, docIndex, batch.documents[docIndex]));
  return session;
}

function openReview(main, batch, docIndex) {
  renderSurface(main, makeSession(batch, docIndex));
}

// The surface's text limits, named: a truncated string is a surface decision,
// not a number to repeat, and every one of them is read back by a test.
const TITLE_EVIDENCE_CHARS = 48; // the document's first words, as a title offer
const VERIFY_LABEL_CHARS = 48; // the tick's accessible name
const EXCERPT_CHARS = 70; // the row panel's excerpt
const PHRASE_LABEL_CHARS = 40; // a phrase inside a sentence of the panel
const MOVE_LABEL_CHARS = 48; // the phrase being moved

/** The document's own title evidence: the greeting that opened it, else the
 *  first words it says. The reviewer confirms or edits it — the app never
 *  invents a title, it offers the document's own. */
export function titleEvidence(doc) {
  if (doc?.greeting) return doc.greeting;
  const first = doc?.texts?.[doc?.pages?.[0]]
    ?.split("\n")
    .find((line) => line.trim())
    ?.trim()
    .slice(0, TITLE_EVIDENCE_CHARS);
  return first || "";
}

function docTitle(doc) {
  return titleEvidence(doc) || doc.pages?.[0] || "Document";
}

const MONTH_OPTIONS = [
  ["01", "Jan"],
  ["02", "Feb"],
  ["03", "Mar"],
  ["04", "Apr"],
  ["05", "May"],
  ["06", "Jun"],
  ["07", "Jul"],
  ["08", "Aug"],
  ["09", "Sep"],
  ["10", "Oct"],
  ["11", "Nov"],
  ["12", "Dec"],
];

/** A confirmed document's facts as the archive holds them: a reading, never
 *  a field — the working copy has been replaced by the archive's copy. */
function archivedFacts(doc) {
  const date = doc.date ? dateLabel({ date: doc.date, date_precision: doc.date_precision || "year" }) : "not known";
  return el("div", { class: "rv-facts__row" }, [
    el("div", { class: "rv-facts__field" }, [
      el("span", { class: "rv-facts__label" }, "Title"),
      el("span", { class: "rv-facts__value" }, doc.title || titleEvidence(doc)),
    ]),
    el("div", { class: "rv-facts__field" }, [
      el("span", { class: "rv-facts__label" }, "Date"),
      el("span", { class: "rv-facts__value" }, date),
    ]),
  ]);
}

/** The facts as the wire carries them: ONE object under `facts`, the same
 *  shape the server's DocumentFacts reads (the flat keys an older build sent
 *  still parse). */
export function factsWire(facts) {
  return {
    title: (facts?.title || "").trim(),
    date: (facts?.date || "").trim(),
    date_precision: precisionFor((facts?.date || "").trim(), facts?.certainty),
  };
}

/** A document's archived facts as the strip edits them: the payload's flat
 *  fields — the boundary record's review state — into the local shape. */
export function factsFromDocument(doc) {
  return {
    title: doc?.title || titleEvidence(doc),
    date: doc?.date || "",
    certainty: ["approx", "before", "after"].includes(doc?.date_precision) ? doc.date_precision : "exact",
  };
}

/** The facts a document still needs before it can be agreed — named, so the
 *  gate says which one is missing instead of demanding both; a title already
 *  given is never asked for again. A date the archive cannot prove counts as
 *  missing, and is named separately. */
export function missingFacts(facts) {
  const missing = [];
  if (!(facts?.title || "").trim()) missing.push("title");
  if (!(facts?.date || "").trim() || !validDateValue(facts.date)) missing.push("date");
  return missing;
}

/** A written date the archive cannot prove: non-empty, but not a real
 *  calendar year / month / day. */
export function invalidDate(facts) {
  const date = (facts?.date || "").trim();
  return Boolean(date) && !validDateValue(date);
}

/** Every page of every document, in order — the phone's one linear pager. */
export function flatPages(batch) {
  return (batch?.documents || []).flatMap((doc, docIndex) =>
    (doc.pages || []).map((page, pageIndex) => ({ docIndex, pageIndex, page })),
  );
}

/** A labelled pager: a name and the sequence's place, with its two arrows. */
function pager(label, onPrev, onNext, prevOff, nextOff, what) {
  return el("div", { class: "rv-pager" }, [
    el(
      "button",
      {
        class: "rv-pager__arrow",
        type: "button",
        "aria-label": `Previous ${what}`,
        title: `Previous ${what}`,
        disabled: prevOff,
        onclick: onPrev,
      },
      "←",
    ),
    el("span", { class: "rv-pager__label" }, label),
    el(
      "button",
      {
        class: "rv-pager__arrow",
        type: "button",
        "aria-label": `Next ${what}`,
        title: `Next ${what}`,
        disabled: nextOff,
        onclick: onNext,
      },
      "→",
    ),
  ]);
}

/** Move the surface to a page — the pager's one way through. A document
 *  change reloads that document's own edits, kinds and placements; the
 *  reviewer's work never leaks across documents. */
function goToPosition(session, targetDoc, targetPage) {
  const { batch } = session;
  if (!batch.documents[targetDoc]) return;
  acceptEdit(session);
  saveCurrentResumePosition(session);
  session.docIndex = targetDoc;
  session.pageIndex = Math.max(0, Math.min(targetPage, batch.documents[targetDoc].pages.length - 1));
  Object.assign(session, loadPageState(batch.batchId, targetDoc, batch.documents[targetDoc]));
  session.selLine = null;
  session.editing = null;
  session.moving = null;
  renderSurface(session.root, session);
}

/** Settle the page's working state before it is shown.
 *
 *  A confirmed document has produced the archive's copy, so the working copy
 *  is dropped — the surface renders the agreed text from here. Until it lands
 *  (`doc.text` absent), the working copy stays, so nothing is lost while the
 *  push is in flight. Otherwise a classification or placement whose line
 *  changed since it was made is reconciled and saved, so render only reads.
 */
function prepareSessionPage(session) {
  const { batch, docIndex } = session;
  const doc = batch.documents[docIndex];
  if (!doc) return;
  if (doc.status === "confirmed" && typeof doc.text === "string") {
    if (session.pages.hasWork()) {
      clearPageStorage(batch.batchId, docIndex);
      session.pages.forgetAll();
    }
    return;
  }
  const page = doc.pages[session.pageIndex];
  if (page === undefined) return;
  const layout = doc.layouts?.[page] || null;
  const state = session.pages.ensure(page);
  const edits = reconcileEdits(state.edits, layout);
  if (edits !== state.edits) {
    state.edits = edits;
    saveEdits(batch.batchId, docIndex, session.edits);
  }
  const kinds = reconcileKinds(state.kinds, layout);
  if (kinds !== state.kinds) {
    state.kinds = kinds;
    saveKinds(batch.batchId, docIndex, session.kinds);
  }
  const points = reconcilePoints(state.points, layout, state.edits);
  if (points !== state.points) {
    state.points = points;
    savePoints(batch.batchId, docIndex, session.points);
  }
}

function renderSurface(main, session) {
  const { batch, docIndex } = session;
  const doc = batch.documents[docIndex];
  if (!doc) {
    renderError(main, "No more documents in this batch.");
    return;
  }
  const page = doc.pages[session.pageIndex];
  session.readOnly = doc.status === "confirmed" && typeof doc.text === "string";
  prepareSessionPage(session);
  // a page being reworked on the backend must not be shown — land on the
  // next available page instead: its text is not reviewable yet
  if (isReworking(batch, page)) {
    // land on the next available page after this one — never backward
    // (a wrap would loop the confirm on a doc whose tail is all reworking)
    const next = nextAvailableAfter(doc, batch, session.pageIndex);
    if (next !== -1) {
      session.pageIndex = next;
      session.selLine = null;
      session.editing = null;
      session.moving = null;
      renderSurface(main, session);
      return;
    }
    // the rest of the document is being reworked — show this page's
    // fixing note
  }
  const root = el("div", { class: "rv" });
  if (session.notice) root.append(noticeEl(session.notice));
  // One bar for the whole chrome: back, the document's name, and the
  // pagers. The wide form names the two sequences; the phone collapses them
  // into one linear walk through every page of every document.
  const topbar = el("div", { class: "rv-topbar" }, [
    el(
      "button",
      {
        class: "rv-back",
        onclick: async () => {
          saveCurrentResumePosition(session);
          acceptEdit(session);
          navigate(`review/${batch.batchId}`);
        },
      },
      `← ${batch.label || "Documents"}`,
    ),
    el("div", { class: "rv-topbar-titles" }, [el("div", { class: "rv-tt" }, docTitle(doc))]),
  ]);
  const widePagers = el("div", { class: "rv-pagers rv-pagers--wide" }, [
    pager(
      `Document ${docIndex + 1} of ${batch.documents.length}`,
      () => goToPosition(session, docIndex - 1, 0),
      () => goToPosition(session, docIndex + 1, 0),
      docIndex === 0,
      docIndex === batch.documents.length - 1,
      "document",
    ),
    pager(
      `Page ${session.pageIndex + 1} of ${doc.pages.length}`,
      () => goToPosition(session, docIndex, session.pageIndex - 1),
      () => goToPosition(session, docIndex, session.pageIndex + 1),
      session.pageIndex === 0,
      session.pageIndex === doc.pages.length - 1,
      "page",
    ),
  ]);
  const flat = flatPages(batch);
  const flatIndex = flat.findIndex((one) => one.docIndex === docIndex && one.pageIndex === session.pageIndex);
  const narrow = el("div", { class: "rv-pagers rv-pagers--narrow" }, [
    pager(
      `Page ${flatIndex + 1} of ${flat.length}`,
      () => {
        const prev = flat[flatIndex - 1];
        if (prev) goToPosition(session, prev.docIndex, prev.pageIndex);
      },
      () => {
        const next = flat[flatIndex + 1];
        if (next) goToPosition(session, next.docIndex, next.pageIndex);
      },
      flatIndex <= 0,
      flatIndex >= flat.length - 1,
      "page",
    ),
  ]);
  topbar.append(widePagers, narrow);

  const rotate = el("div", { class: "rv-rotate" }, [
    el("div", { class: "rv-rotate-icon" }, "↻"),
    el("h2", {}, "Turn your phone sideways"),
    el("p", {}, "The review screen works in landscape — the letter image needs the width."),
  ]);

  const imgPane = el("div", { class: "rv-imgpane" });
  const imgBox = el("div", { class: "rv-imgbox" });
  imgPane.append(imgBox);
  // No floating controls: the page turns on the ROW screen (the reviewer's
  // drawn lines need the same turn), and fingers pinch to zoom.

  const txBody = el("div", { class: "rv-txb", tabindex: "-1" });
  const txPane = el("div", { class: "rv-txpane" }, [txBody]);
  const split = el("div", { class: "rv-split" }, [imgPane, txPane]);
  // the dual-pane link: scrolling the words pans the picture so both panes
  // show the same text (the reverse runs inside renderView)
  txBody.addEventListener("scroll", () => syncImageFromTx(session));
  txBody.addEventListener("keydown", (event) => handleMoveKey(session, event));
  // clicking away from a line accepts the open edit — one click edits, a
  // click away accepts; the line's own click stops propagation
  txBody.addEventListener("click", (e) => {
    if (e.target.closest(".rv-line")) return;
    acceptEdit(session);
  });
  // The boxes are touchable (the overlay's own click handler) — the
  // image pane itself does not start edits.

  // The orientation fix's async half: while the backend re-reads the page's
  // text on the corrected image, the document is greyed with a note and the
  // confirm is blocked — the old text was read from the wrong-way page and
  // is unreliable. The reviewer navigates on; a poll
  // refreshes the page when the re-read lands.
  const pageState = (batch.processing || {})[page];
  // The re-read's async state, stated honestly (PRD VR10 AC12/AC14): a page
  // being re-read, or one whose re-read failed, is flagged — the text was
  // read before the page's orientation changed, so it may be stale until the
  // re-read lands. Never blames a correction the reviewer didn't make.
  if (pageState === "transcribing" || pageState === "failed") {
    const note = el(
      "div",
      { class: "rv-note rv-note--fixing" },
      pageState === "transcribing"
        ? "Re-reading this page's text — it was read before the page's orientation changed. You can review another document meanwhile."
        : "This page's re-read failed — the reading model was unreachable. The text below may be stale.",
    );
    if (pageState === "failed") {
      note.append(
        el("button", { class: "rv-btn rv-btn--ghost", onclick: () => rereadPage(session) }, "Re-read the page"),
      );
    }
    txPane.prepend(note);
  }
  session.pageProcessing = pageState;

  // Fail-fast: a page whose layout failed validation is
  // never shown with wrong boxes — the boxes are withheld and the reason
  // is stated loudly. The reviewer must never see boxes that don't
  // correspond to the page.
  const layoutError = doc.layout_errors?.[page];
  if (layoutError) {
    txPane.prepend(
      el(
        "div",
        { class: "rv-note rv-note--fixing" },
        `This page's word boxes were rejected (${String(layoutError).slice(0, 120)}…) — showing the text without boxes.`,
      ),
    );
  }

  // the honest label: only the LAST page's press confirms — earlier pages
  // just advance; the page rail is the pager.
  // The page chips carry the flag dots — the reviewer taps a flagged chip
  // to jump; there is no separate "Next flagged" button.
  const isLastPage = session.pageIndex === doc.pages.length - 1;
  const skipBtn = el(
    "button",
    {
      class: "rv-btn rv-btn--ghost",
      onclick: () => skipNext(session),
      title: "Move on without confirming — come back later",
    },
    "Skip →",
  );
  const rejectBtn = el(
    "button",
    {
      class: "rv-btn rv-btn--ghost",
      onclick: () => rejectDoc(session),
      title: "Move this document to the bin — it can be recovered",
    },
    "Bin →",
  );
  const confirmBtn = el(
    "button",
    {
      class: "rv-btn rv-btn--primary",
      onclick: () => confirmNext(session),
      disabled: session.pageProcessing === "transcribing",
    },
    isLastPage ? "✓ Confirm & Next →" : "Next page →",
  );
  const checkRows = el(
    "button",
    {
      class: "rv-btn rv-fixrows",
      type: "button",
      title: "Words landed in the wrong row? Draw the correct row lines.",
      onclick: async () => {
        // the row detection is what can be wrong: a word claimed by the wrong
        // row is fixed by drawing the lines again, and the page is re-read
        saveCurrentResumePosition(session);
        acceptEdit(session);
        sessionStorage.setItem(
          ROWS_ORIGIN_KEY,
          JSON.stringify({ batchId: batch.batchId, docIndex, pageIndex: session.pageIndex }),
        );
        navigate(`#/rows/${batch.batchId}/${docIndex}/${session.pageIndex}`);
      },
    },
    "Fix the rows",
  );
  // The pane: one region per kind of fact, one message at a time. The row's
  // context appears with the selection; the facts on the last page; the gate
  // only where the confirm is blocked; the move bar only in caret mode.
  const ctxHost = el("div", { class: "rv-ctx" });
  const moveHost = el("div", { class: "rv-move" });
  const factsHost = el("div", { class: "rv-facts" });
  const gateHost = el("div", { class: "rv-gate" });
  const statusHost = el("div", { class: "rv-foot__status" });
  const acts = el(
    "div",
    { class: "rv-foot__acts" },
    isLastPage ? [checkRows, skipBtn, rejectBtn] : [checkRows, rejectBtn],
  );
  const primary = el("div", { class: "rv-foot__primary" }, [confirmBtn]);
  const foot = el("div", { class: "rv-foot" }, [statusHost, acts, primary]);
  const actionBar = el("div", { class: "rv-pane", "data-state": "default" }, [
    ctxHost,
    moveHost,
    factsHost,
    gateHost,
    foot,
  ]);
  session.factsBlocked = false;
  // the document's own facts: an item cannot exist without a title and a
  // date (the archive's item model), and only the reviewer knows them. Shown
  // on EVERY page of the document: they belong to the document, not the page,
  // so a date typed on one page stays visible whichever page the pager shows.
  // Keyed by document — a reviewer confirming document 2 must never carry
  // document 1's title into it.
  {
    if (session.readOnly) {
      factsHost.append(archivedFacts(doc));
    } else {
      session.docFacts = session.docFacts || {};
      const facts = (session.docFacts[session.docIndex] ||=
        loadDocFacts(batch.batchId, session.docIndex) || factsFromDocument(doc));
      const persist = () => saveDocFacts(batch.batchId, session.docIndex, facts);
      // the date as its parts — the form's own state, never free text
      const parts = dateParts(facts.date);
      // the facts gate is press-only: it appears when the confirm was pressed
      // with either field empty, and leaves as soon as both are filled
      const settled = () => {
        if (!missingFacts(facts).length) {
          session.factsBlocked = false;
          factsHost.classList.remove("is-failed");
        }
        refreshPointGate(session);
      };
      const titleField = el("label", { class: "rv-facts__field" }, [
        el("span", { class: "rv-facts__label" }, "Title"),
        el("input", {
          class: "field rv-facts__title",
          type: "text",
          value: facts.title,
          oninput: (e) => {
            facts.title = e.target.value;
            persist();
            settled();
          },
        }),
      ]);
      const dateField = el("div", { class: "rv-facts__field rv-facts__field--date" }, [
        el("span", { class: "rv-facts__label" }, "Date"),
        el("span", { class: "rv-facts__pair" }, [
          // the date is entered as PARTS — year, month, day — never as free
          // text: a phone keyboard has no hyphen, a month is often known only
          // as a word, and turning prose into a date is a library's job, not a
          // form's. A year alone is a complete answer.
          el("label", { class: "rv-facts__part" }, [
            el("span", { class: "rv-facts__partlabel" }, "Year"),
            el("input", {
              class: "field rv-facts__year",
              type: "text",
              inputmode: "numeric",
              maxlength: "4",
              placeholder: "1963",
              "aria-describedby": "rv-facts-date-hint",
              value: parts.year,
              oninput: (e) => {
                parts.year = e.target.value.replace(/\D/g, "").slice(0, 4);
                applyParts();
              },
            }),
          ]),
          el("label", { class: "rv-facts__part" }, [
            el("span", { class: "rv-facts__partlabel" }, "Month"),
            el(
              "select",
              {
                class: "field rv-facts__month",
                onchange: (e) => {
                  parts.month = e.target.value;
                  applyParts();
                },
              },
              [["", "—"], ...MONTH_OPTIONS].map(([value, label]) => el("option", { value }, label)),
            ),
          ]),
          el("label", { class: "rv-facts__part" }, [
            el("span", { class: "rv-facts__partlabel" }, "Day"),
            el("input", {
              class: "field rv-facts__day",
              type: "text",
              inputmode: "numeric",
              maxlength: "2",
              placeholder: "—",
              value: parts.day,
              oninput: (e) => {
                parts.day = e.target.value.replace(/\D/g, "").slice(0, 2);
                applyParts();
              },
            }),
          ]),
          // the certainty is the model's own vocabulary (approx = about,
          // before, after): a year-only date stays EXACT at year granularity,
          // so uncertainty is its own field
          el(
            "select",
            {
              class: "field rv-facts__certainty",
              "aria-label": "How certain is the date",
              onchange: (e) => {
                facts.certainty = e.target.value;
                persist();
                showDate();
                settled();
              },
            },
            [
              ["exact", "Exact"],
              ["approx", "About"],
              ["before", "Before"],
              ["after", "After"],
            ].map(([value, label]) => el("option", { value }, label)),
          ),
        ]),
      ]);
      factsHost.append(el("div", { class: "rv-facts__row" }, [titleField, dateField]));
      session.factsParts = parts;
      // what the archive will show for this date, or why it cannot: the
      // reviewer's own certainty and granularity, said back (FamilySearch shows
      // the standardised date beneath the field for the same reason)
      const hint = el("div", { class: "rv-facts__hint", id: "rv-facts-date-hint" });
      factsHost.append(hint);
      function applyParts() {
        facts.date = dateFromParts(parts);
        persist();
        showDate();
        settled();
      }
      function showDate() {
        if (!parts.year) {
          hint.textContent = "a year is enough, if that is all you know";
          return;
        }
        if (parts.day && !parts.month) {
          hint.textContent = "add a month before the day";
          return;
        }
        if (!facts.date) {
          hint.textContent = "that day does not exist in that month";
          return;
        }
        hint.textContent = dateLabel({ date: facts.date, date_precision: precisionFor(facts.date, facts.certainty) });
      }
      showDate();
      if (doc.waitingPages?.length) {
        // the document is confirmed whole, and these pages still carry the
        // machine's draft rows — name them instead of offering the confirm
        factsHost.append(
          el(
            "div",
            { class: "rv-facts__waiting rv-waiting" },
            `${doc.waitingPages.length} page${doc.waitingPages.length === 1 ? "" : "s"} of this document (${doc.waitingPages.join(", ")}) ${
              doc.waitingPages.length === 1 ? "has" : "have"
            } not passed the row check — check the rows to finish it.`,
          ),
        );
      }
    }
  }
  session.ctxHost = ctxHost;
  session.moveHost = moveHost;
  session.factsHost = factsHost;
  session.gateHost = gateHost;
  session.statusHost = statusHost;
  session.pane = actionBar;
  session.confirmBtn = confirmBtn;
  refreshPointGate(session);

  root.append(topbar, rotate, split, actionBar);
  main.replaceChildren(root);
  if (session.factsParts) {
    const month = root.querySelector(".rv-facts__month");
    if (month) month.value = session.factsParts.month || "";
    const certainty = root.querySelector(".rv-facts__certainty");
    const facts = session.docFacts?.[session.docIndex];
    if (certainty && facts) certainty.value = facts.certainty || "exact";
  }

  session.root = root;
  session.txBody = txBody;
  session.fixingNote = null;
  syncSurfaceUrl(session);
  renderRowPanel(session);
  renderProgress(session);

  /** Re-fetch the drafts and re-render when the server's state moved on —
   *  the page's re-read landed (the old transcription is gone, the stale
   *  edits orphan) OR any layout revision changed (a rebuild while the
   *  page was open leaves stale revisions — the rendered page must
   *  refresh when the server's revision moves on). The
   *  view/selection survive (they live on the session); the edits
   *  reconcile against the new layout at the re-render (the exact-text
   *  rule). Returns true when the surface re-rendered. */
  async function refreshBatchState(session) {
    const { batch, docIndex } = session;
    const page = batch.documents?.[docIndex]?.pages?.[session.pageIndex];
    if (!page) return false;
    try {
      const data = await (
        await fetch(`/api/sync/batch/${encodeURIComponent(batch.batchId)}/drafts`, {
          headers: { Accept: "application/json" },
        })
      ).json();
      if (!Array.isArray(data.documents)) return false;
      const stale = staleLayoutPages(session.layoutRevisions, data.documents);
      const reReadLanded = session.processingWas && !(data.processing || {})[page];
      if (!stale.length && !reReadLanded) return false;
      const currentChanged = collectLayoutRevisions(data.documents)[page] !== session.layoutRevisions?.[page];
      session.processingWas = !!(data.processing || {})[page];
      session.batch.documents = data.documents;
      session.batch.processing = data.processing || {};
      session.layoutRevisions = collectLayoutRevisions(data.documents);
      if (reReadLanded) {
        delete session.edits[page];
        delete session.kinds[page];
        delete session.points[page];
        saveEdits(batch.batchId, docIndex, session.edits);
        saveKinds(batch.batchId, docIndex, session.kinds);
        savePoints(batch.batchId, docIndex, session.points);
      }
      // re-render only when THIS page's layout moved on (a rebuild of
      // another document must not yank the reviewer's position — the
      // batch's fresh data is there for the next navigation)
      if (currentChanged || reReadLanded) {
        renderSurface(session.root, session);
        return true;
      }
      return false;
    } catch {
      // backend unreachable — retry next tick / next focus
      return false;
    }
  }

  // the poll: while the backend re-reads this page's text, refresh when the
  // re-read lands (the old transcription is replaced, the stale edits
  // cleared, the flags recomputed from the new self-report)
  clearInterval(session.processingTimer);
  session.processingTimer = null;
  session.processingWas = !!(session.batch.processing || {})[page];
  if (pageState === "transcribing") {
    session.processingTimer = setInterval(() => {
      void refreshBatchState(session);
    }, 5000);
  }
  // When the reviewer comes back to the tab, re-check the layouts and
  // refresh if the server's moved on — the only moment the stale geometry
  // matters is the moment it is looked at.
  if (surface.session?.visHandler) document.removeEventListener("visibilitychange", surface.session.visHandler);
  session.visHandler = () => {
    if (document.visibilityState === "visible") void refreshBatchState(session);
  };
  document.addEventListener("visibilitychange", session.visHandler);
  renderTx(session);
  openViewer(session, imgBox);
}

// -- the page-image viewer: a plain <img> in a transform-scaled layer --------
// The plain viewer paints in ANY browser — an <img> and a CSS
// transform — so a screenshot can verify the actual pixels. The view is a
// rectangle in DISPLAY pixels: the rotated image's own axes, so rotation
// turns the image AND the boxes together.

/** The rotation's display frame: display = R·original + (ox, oy), the
 *  image's rotated bounding box in display px (dw × dh). 90° multiples. */
export function displayFrame(rotation, w, h) {
  switch (((rotation % 360) + 360) % 360) {
    case 90:
      return { a: 0, b: 1, c: -1, d: 0, ox: h, oy: 0, dw: h, dh: w };
    case 180:
      return { a: -1, b: 0, c: 0, d: -1, ox: w, oy: h, dw: w, dh: h };
    case 270:
      return { a: 0, b: -1, c: 1, d: 0, ox: 0, oy: w, dw: h, dh: w };
    default:
      return { a: 1, b: 0, c: 0, d: 1, ox: 0, oy: 0, dw: w, dh: h };
  }
}

/** A line box (original px [x0, y0, x1, y1]) → its bounding rect in the
 *  display frame. */
export function boxToDisplay(frame, box) {
  const xs = [frame.a * box[0] + frame.c * box[1] + frame.ox, frame.a * box[2] + frame.c * box[3] + frame.ox];
  const ys = [frame.b * box[0] + frame.d * box[1] + frame.oy, frame.b * box[2] + frame.d * box[3] + frame.oy];
  return { x: Math.min(...xs), y: Math.min(...ys), width: Math.abs(xs[1] - xs[0]), height: Math.abs(ys[1] - ys[0]) };
}

/** A display-frame point → the original image point: the inverse of
 *  `boxToDisplay`, so a stroke drawn on the rotated/scaled view lands on
 *  the page's own coordinates (the space the row lines are stored in). */
export function displayToOriginal(frame, x, y) {
  const dx = x - frame.ox;
  const dy = y - frame.oy;
  const det = frame.a * frame.d - frame.b * frame.c;
  return { x: (frame.d * dx - frame.c * dy) / det, y: (-frame.b * dx + frame.a * dy) / det };
}

/** A drawn stroke shorter than this (page px) is a tap, not a row line. */
const ROW_STROKE_MIN = 24;

/** One drawn stroke (original-px points) → the wire line the correction
 *  takes: normalised [x, y] pairs clamped to the page. Null for a tap. */
export function rowAdjustmentLine(points, size) {
  if (!size || !points || points.length < 2) return null;
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  if (Math.max(...xs) - Math.min(...xs) + (Math.max(...ys) - Math.min(...ys)) < ROW_STROKE_MIN) return null;
  const clamp = (v) => Math.max(0, Math.min(1, Number(v.toFixed(4))));
  return points.map((p) => [clamp(p.x / size.w), clamp(p.y / size.h)]);
}

/** The drawn strokes → the correction request body: the whole set, every
 *  time — the merge is the library's, and an incomplete set is the normal
 *  case (a correct row needs no line). */
export function rowAdjustmentBody(strokes, size) {
  return { lines: (strokes || []).map((s) => rowAdjustmentLine(s, size)).filter(Boolean) };
}

/** The drawn stroke nearest ``point`` within ``tolerance`` page px — the
 *  line a tap deletes, or null. The distance is to the stroke's segments,
 *  never just its vertices (a long line is deletable along its whole
 *  length). */
export function strokeAt(strokes, point, tolerance) {
  let best = null;
  let bestDistance = tolerance;
  (strokes || []).forEach((points, index) => {
    for (let i = 1; i < points.length; i += 1) {
      const a = points[i - 1];
      const b = points[i];
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const lengthSq = dx * dx + dy * dy;
      const t = lengthSq ? Math.max(0, Math.min(1, ((point.x - a.x) * dx + (point.y - a.y) * dy) / lengthSq)) : 0;
      const distance = Math.hypot(point.x - (a.x + t * dx), point.y - (a.y + t * dy));
      if (distance <= bestDistance) {
        bestDistance = distance;
        best = index;
      }
    }
  });
  return best;
}

/** The persisted drawn lines (normalised) → original-px strokes for drawing
 *  back on a reopened page. */
export function strokesFromAdjustments(adjustments, size) {
  if (!size || !adjustments?.lines) return [];
  return adjustments.lines.map((line) => line.map(([x, y]) => ({ x: x * size.w, y: y * size.h })));
}

/** The band's anchor: the writing's top in page px — the first line box,
 *  or (when the content association found no boxes — page-02's cursive
 *  defeats the rec model) the detector's first unmatched line: its
 *  geometry is real even though no confident text anchor exists
 *  (tools/layout.py: "their geometry is real; a confident text anchor is
 *  not"). 0 when nothing is known (a blank page). */
export function bandAnchor(layout) {
  const boxTops = (layout?.lines || []).filter((l) => l.box).map((l) => l.box[1]);
  if (boxTops.length) return Math.min(...boxTops);
  const detTops = (layout?.unmatched || []).map((u) => u.box?.[1]).filter((y) => y !== undefined);
  return detTops.length ? Math.min(...detTops) : 0;
}

/** Half the topmost box's height: the margin the band anchor and pan floor
 *  need so the page's FIRST line is reachable, not clipped. The rec's
 *  detection boxes sit a fraction of a line BELOW the true ink tops (the
 *  top line is often merged into the next line's taller box — page-05's
 *  first line had no box at all, its ink 83px above the topmost box;
 *  page-02's cursive first line is 60px below its ink), so an anchor at
 *  the topmost box's own top clips the first line and the pan floor would
 *  hide it entirely. Half a line covers the observed shifts; the writing
 *  still dominates the view above it. */
export function bandMargin(layout) {
  const boxes = (layout?.lines || []).filter((l) => l.box);
  if (!boxes.length) return 0;
  const top = boxes.reduce((a, b) => (a.box[1] <= b.box[1] ? a : b));
  return (top.box[3] - top.box[1]) / 2;
}

/** Zoom the view by ``k`` around the pane point (cx, cy) — the image point
 *  under the cursor stays put. The visible width is clamped to
 *  [1/8, 8]× the image's display width (OSD's maxZoomPixelRatio 8). */
export function zoomView(view, k, paneW, paneH, cx, cy, imgW) {
  const s = paneW / view.width;
  const ix = view.x + cx / s;
  const iy = view.y + cy / s;
  const width = Math.min(Math.max(view.width / k, imgW / 8), imgW * 8);
  const height = (width * paneH) / paneW;
  const s2 = paneW / width;
  return { x: ix - cx / s2, y: iy - cy / s2, width, height };
}

/** The view that shows ``rect`` (display px) in a pane: the rect fills one
 *  dimension, the pane's aspect rules the other (fitBounds semantics). */
export function fitRect(paneW, paneH, rect) {
  const paneAspect = paneW / paneH;
  const rectAspect = rect.width / rect.height;
  if (rectAspect >= paneAspect) {
    return { x: rect.x, y: rect.y, width: rect.width, height: rect.width / paneAspect };
  }
  return { x: rect.x, y: rect.y, width: rect.height * paneAspect, height: rect.height };
}

/** The width-fit — the letter's horizontal extent fills the pane, the
 *  height follows the pane's aspect. The whole-letter height-fit makes the
 *  letter one screen tall — nothing to pan, tiny text. The width-fit keeps
 *  the letter readable AND centered (the x-extent fills
 *  the view), and the vertical scroll reveals the rest. */
export function widthFitRect(paneW, paneH, rect) {
  // The height cap: on a pane taller than the content's
  // aspect, the aspect-slice exceeds the content — the view shows the
  // WHOLE writing, the pan range is ~0, and the wheel's pan is
  // swallowed (page-01's fit: view 2376px vs writing 2336px, the
  // range 25px of margin). Capping
  // the view at 80% of the content guarantees the pan room; the
  // vertical scroll reveals the rest, and the transcript can follow.
  return {
    x: rect.x,
    y: rect.y,
    width: rect.width,
    height: Math.min((rect.width * paneH) / paneW, rect.height * 0.8),
  };
}

/** One SVG polyline per stroke, in page pixels (the layer's space). */
/** The wheel's two behaviors: PAN when the view shows a slice of the
 *  writing (the transcript-follow works), ZOOM when the view shows ~all
 *  of the writing's vertical extent — the degenerate state where the pan
 *  can never change the visible line (the pinch-zoom-out can reach it;
 *  the fit's cap cannot). A pure classifier, testable without the DOM. */
export function wheelZoomOrPan(view, layout) {
  const lines = (layout?.lines || []).filter((l) => l.box);
  if (!lines.length) return "pan"; // the layout-less pages: the band fit always leaves the room
  const tops = lines.map((l) => l.box[1]);
  const bottoms = lines.map((l) => l.box[3]);
  const writingH = Math.max(...bottoms) - Math.min(...tops);
  return view.height >= writingH * 0.9 ? "zoom" : "pan";
}

/** Paint the current view: the layer's transform maps original-image points
 *  to the pane with the view's rectangle at the pane's origin. */
const SVG_NS = "http://www.w3.org/2000/svg";

/** The page's tint records as the SVG layer the row screen paints. The
 *  tints are the pipeline's records — no colour rule is computed here.
 *
 *  There is no selection mark: a selected row is shown by the reading's own
 *  outline and by the page panning to its line. The tints are a page record:
 *  painting a selected row's tint as an outline redraws the reading's
 *  geometry over the ink, and indexing the correction's tints by the
 *  READING's row number names a different row. The two row lists are
 *  different artefacts; an index may not mean both. */
function tintLayer(doc, page, size) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", "rv-tints");
  svg.setAttribute("viewBox", `0 0 ${size.w} ${size.h}`);
  svg.setAttribute("width", String(size.w));
  svg.setAttribute("height", String(size.h));
  const rows = document.createElementNS(SVG_NS, "g");
  paintTints(rows, doc.tints?.[page] || []);
  const claim = document.createElementNS(SVG_NS, "g");
  claim.setAttribute("class", "rv-claim");
  svg.append(rows, claim);
  return { svg, claim };
}

/** The selected row's ink: the page's own tint record for that row, at a
 *  stronger opacity, so the reviewer can see what is selected. No outline,
 *  and no lookup by position: the tint is found by the row's box (tintAt),
 *  because the tint list is not the reading's row list. */
function paintClaim(session) {
  const group = session.claimGroup;
  if (!group) return;
  group.replaceChildren();
  const { batch, docIndex, pageIndex } = session;
  const doc = batch?.documents?.[docIndex];
  const page = doc?.pages?.[pageIndex];
  if (!doc || !page || session.selLine === null) return;
  const line = pageLines(doc, page).find((one) => one.index === session.selLine);
  const tint = tintAt(doc.tints?.[page] || [], line?.box);
  if (!tint) return;
  const [red, green, blue, alpha] = tint.colour;
  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute("d", tintPath(tint.rects));
  path.setAttribute("fill", `rgb(${red} ${green} ${blue})`);
  path.setAttribute("fill-opacity", String(Math.min(1, (alpha / 255) * 2.4)));
  group.append(path);
}

function renderView(session) {
  const { imgBox, layer, view, imgSize } = session;
  if (!view || !imgSize || !layer) return;
  const paneW = imgBox.clientWidth;
  const paneH = imgBox.clientHeight;
  if (!paneW || !paneH) return;
  const s = paneW / view.width;
  // the caret and any other page-space mark keep their SCREEN size (the row
  // screen's --rv-inv convention); the layer's scale would otherwise shrink
  // them to a few pixels at the whole-page fit
  layer.style.setProperty("--rv-inv", String(1 / s));
  const display = viewRotation(session); // the per-line read rotation
  const f = displayFrame(display, imgSize.w, imgSize.h);
  layer.style.transform = `translate(${(f.ox - view.x) * s}px, ${(f.oy - view.y) * s}px) scale(${s}) rotate(${display}deg)`;
  syncTxFromImage(session); // the dual-pane link: the words follow the picture
}

function paneScale(session) {
  return session.imgBox.clientWidth / session.view.width;
}

function fitBounds(session, rect) {
  const imgBox = session.imgBox;
  session.view = fitRect(imgBox.clientWidth, imgBox.clientHeight, rect);
  renderView(session);
}

/** The page-image pane: the plain <img> with the detector's line boxes as
 *  absolutely-positioned guides inside a transform-scaled layer. */
function openViewer(session, imgBox) {
  const { batch, docIndex, pageIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  const layout = doc.layouts?.[page] || null;
  session.layout = layout;

  session.resizer?.disconnect();
  session.imgBox = imgBox;
  session.layer = null;
  session.img = null;
  session.imgSize = null;
  session.view = null;
  session.contentTop = 0;
  session.userMoved = false;
  session.readRotation = 0; // the per-line read rotation resets per page

  const layer = el("div", { class: "rv-layer" });
  const img = el("img", { class: "rv-page", alt: "" });
  layer.append(img);
  imgBox.append(layer);
  session.layer = layer;
  session.img = img;

  img.onload = () => {
    session.imgSize = { w: img.naturalWidth, h: img.naturalHeight };
    // The layer's coordinate system is IMAGE pixels: it must be explicitly
    // sized to the image, or the absolute-position shrink-to-fit caps it at
    // the pane width and the transform scales it AGAIN — the letter renders
    // at pane×scale px, a 5× sliver pushed off-pane.
    layer.style.width = `${img.naturalWidth}px`;
    layer.style.height = `${img.naturalHeight}px`;
    const tints = tintLayer(doc, page, session.imgSize);
    layer.append(tints.svg);
    session.claimGroup = tints.claim;
    paintClaim(session);
    if (layout) {
      // the page's writing starts at the first line box — the initial band
      // anchors there (the top margin is blank, user); a page
      // whose content association found no boxes anchors at the detector's
      // first line instead (page-02 — the rec model cannot read its cursive).
      // The anchor gets a HALF-LINE margin: the rec's detection boxes sit
      // below the true ink tops (page-05's first line "piano-practising
      // facilities. At the" had NO box — its ink starts 83px above the
      // topmost box; page-02's is 60px above), so without the margin the
      // first line's top is clipped and the pan floor would hide it.
      session.contentTop = bandAnchor(layout) - bandMargin(layout);
    }

    // Restore the resume position: the scroll, image view,
    // selected line, and read rotation from the last session on this page.
    const saved = loadResumePosition(batch.batchId, page);
    if (saved && saved.docIndex === docIndex && saved.selLine !== undefined) {
      session.visibleLine = saved.selLine;
      session.readRotation = saved.readRotation ?? session.readRotation;
      if (saved.view) {
        // Restore the view, but NOT contentTop: the pan floor is the
        // PAGE's writing-top anchor (the bandAnchor computed above, 0
        // for a layout-less page) — overwriting it with the saved
        // position made the image unable to pan back up, and the
        // layout-less fractional sync mapped through the wrong range.
        session.view = saved.view;
      } else {
        initialView(session, session.contentTop);
      }
      // RenderView fires syncTxFromImage which sets scrollTop from the
      // image view. We set the scrollTop AFTER renderView so our saved
      // scroll position wins.
      if (session.view) renderView(session);
      session.txBody.scrollTop = saved.scrollTop ?? 0;
      // Highlight the selected line without a full renderTx (which would
      // reset the scroll position). The existing text elements are already
      // in the DOM from renderSurface's renderTx call.
      if (saved.selLine !== null) {
        const prev = session.txBody.querySelector(".rv-line--sel");
        if (prev) prev.classList.remove("rv-line--sel");
        const txLine = session.txBody.querySelector(`.rv-line[data-index="${saved.selLine}"]`);
        if (txLine) txLine.classList.add("rv-line--sel");
      }
    } else if (session.selLine !== null) {
      initialView(session, session.contentTop);
      // The fit MUST paint before the pan — syncImageFromTx returns early
      // when the y already matches (no render!), leaving the layer
      // untransformed.
      renderView(session);
      syncImageFromTx(session);
    } else {
      initialView(session, session.contentTop);
      renderView(session);
    }
  };
  img.onerror = () => {
    layer.remove();
    imgBox.append(el("div", { class: "rv-note" }, "Could not load the page image."));
  };
  img.src =
    doc.imageUrls?.[page] || `/api/sync/batch/${encodeURIComponent(batch.batchId)}/page/${encodeURIComponent(page)}`;

  // The pane is HIDDEN while portrait shows the rotate prompt — a fit at
  // open measures a 0-sized pane and lands wrong (the letter becomes a
  // microscopic strip, user). Re-fit when the pane resizes to a
  // genuinely visible size, but never fight the reviewer's own pans/zooms
  // after that.
  session.resizer = new ResizeObserver(() => {
    if (session.selLine !== null || session.userMoved) return;
    if (imgBox.clientHeight <= 0) return;
    const size = [imgBox.clientWidth, imgBox.clientHeight];
    if (session.lastFitSize && size[0] === session.lastFitSize[0] && size[1] === session.lastFitSize[1]) return;
    if (session.imgSize) {
      initialView(session, session.contentTop ?? 0);
      // The re-fit must PAINT — the onload's fit may have hit the hidden
      // 0-sized pane and returned without rendering, and this resize is
      // the pane becoming visible.
      renderView(session);
    }
  });
  session.resizer.observe(imgBox);

  // Drag to pan, pinch to zoom — pointer events give the persona's touch
  // and the tester's mouse the same path (touch-action: none keeps the
  // browser from hijacking the pan into a scroll). The move/up listeners
  // live on window so the drag survives the pointer leaving the pane —
  // and the flow works where pointer capture is flaky (the
  // verification browser drops the move/up stream after a capture call).
  const pointers = new Map();
  let dragStart = null;
  let pinchStart = null;
  const onMove = (e) => {
    if (!pointers.has(e.pointerId) || !session.view) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 1 && dragStart) {
      const s = paneScale(session);
      session.view.x = dragStart.view.x - (e.clientX - dragStart.x) / s;
      session.view.y = dragStart.view.y - (e.clientY - dragStart.y) / s;
      clampView(session); // never pan into the margins
      session.userMoved = true;
      renderView(session);
    } else if (pointers.size === 2 && pinchStart && session.imgSize) {
      const [a, b] = [...pointers.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y);
      const k = pinchStart.dist ? dist / pinchStart.dist : 1;
      const rect = imgBox.getBoundingClientRect();
      const cx = (a.x + b.x) / 2 - rect.left;
      const cy = (a.y + b.y) / 2 - rect.top;
      const f = displayFrame(viewRotation(session), session.imgSize.w, session.imgSize.h);
      session.view = zoomView(session.view, k, imgBox.clientWidth, imgBox.clientHeight, cx, cy, f.dw);
      clampView(session); // never zoom off the page's edges
      pinchStart = { dist, view: { ...session.view } };
      session.userMoved = true;
      renderView(session);
    }
  };
  const onUp = (e) => {
    pointers.delete(e.pointerId);
    dragStart = null;
    pinchStart = null;
    if (!pointers.size) {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    }
  };
  const onDown = (e) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 1) {
      dragStart = { view: { ...session.view }, x: e.clientX, y: e.clientY };
      pinchStart = null;
    } else if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      dragStart = null;
      pinchStart = { dist: Math.hypot(a.x - b.x, a.y - b.y) };
    }
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  };
  imgBox.addEventListener("pointerdown", onDown);
  // Mouse-wheel pans the image vertically — the pan runs
  // through renderView, which syncs the transcript.
  imgBox.addEventListener(
    "wheel",
    (e) => {
      if (!session.view) return;
      e.preventDefault();
      // The fit zoom shows the whole writing — the view's height ~=
      // the writing's height, so the pan never changes the visible
      // line and the transcript can never follow (page-01's fit: view
      // 2376px vs writing 2336px, the pan range 25px of margin).
      // When the view shows ~all of the writing's vertical extent the
      // wheel ZOOMS — the standard image-viewer behavior — giving the
      // view a pan range, after which the pan + the transcript-follow
      // work.
      const layout = doc.layouts?.[page];
      if (wheelZoomOrPan(session.view, layout) === "zoom") {
        const f = displayFrame(viewRotation(session), session.imgSize.w, session.imgSize.h);
        const k = e.deltaY > 0 ? 1.35 : 1 / 1.35;
        const rect = imgBox.getBoundingClientRect();
        session.view = zoomView(
          session.view,
          k,
          imgBox.clientWidth,
          imgBox.clientHeight,
          e.clientX - rect.left,
          e.clientY - rect.top,
          f.dw,
        );
        clampView(session);
        session.userMoved = true;
        renderView(session);
        return;
      }
      const s = paneScale(session);
      session.view.y += e.deltaY / s;
      clampView(session);
      session.userMoved = true;
      renderView(session);
    },
    { passive: false },
  );
  // not a click).
  imgBox.addEventListener("click", (e) => {
    e.stopPropagation(); // the imgPane's click-away must not fight this
    if (!session.view || !session.imgSize) return;
    const rect = imgBox.getBoundingClientRect();
    const s = paneScale(session);
    const imageX = session.view.x + (e.clientX - rect.left) / s;
    const imageY = session.view.y + (e.clientY - rect.top) / s;
    // blank margin is a click-away, not a selection
    const layout = doc.layouts?.[page];
    let idx = null;
    if (layout) {
      const f = displayFrame(viewRotation(session), session.imgSize.w, session.imgSize.h);
      for (const line of layout.lines) {
        if (!line.box) continue;
        const r = boxToDisplay(f, line.box);
        if (imageX >= r.x && imageX <= r.x + r.width && imageY >= r.y && imageY <= r.y + r.height) {
          idx = line.index;
          break;
        }
      }
    }
    if (idx !== null) selectLine(session, idx);
    else acceptEdit(session);
  });
}

/** The line whose box's display-y range contains (or sits just below) the
 *  image y — the image-pane-to-transcription mapping (the dual-pane link's
 *  pure half). Exported for tests. */
export function lineIndexForY(layout, rotation, imgSize, y) {
  const f = displayFrame(rotation, imgSize.w, imgSize.h);
  let firstBelow = null;
  for (const line of layout.lines) {
    if (!line.box) continue;
    const rect = boxToDisplay(f, line.box);
    if (y >= rect.y && y <= rect.y + rect.height) return line.index;
    if (rect.y >= y && (firstBelow === null || rect.y < firstBelow)) firstBelow = line.index;
  }
  return firstBelow;
}

/** The transcription scrolled — pan the image so the top visible line's
 *  box sits near the pane's top, at the SAME zoom: the panes show the same
 *  text, and selecting never zooms. */
function syncImageFromTx(session) {
  if (session.syncLock || !session.view || !session.imgSize) return;
  const txb = session.txBody;
  if (!txb) return;
  const { batch, docIndex, pageIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  const layout = doc.layouts?.[page];
  if (!layout) {
    // A LAYOUT-LESS page (the refused set): no boxes to pan to, but
    // the document still has position — the transcript's scroll FRACTION
    // maps to the same fraction of the page height (a layout-less page has
    // no boxes to name a line).
    const f = displayFrame(viewRotation(session), session.imgSize.w, session.imgSize.h);
    const span = Math.max(1, txb.scrollHeight - txb.clientHeight);
    const frac = Math.min(1, Math.max(0, txb.scrollTop / span));
    session.view.y = frac * Math.max(0, f.dh - session.view.height);
    clampView(session);
    renderView(session);
    return;
  }
  // so subtract the pane's own root offset (comparing them
  // raw picks a line ~6 rows off on the phone — the panes drift apart)
  const base = txb.offsetTop;
  let topEl = null;
  for (const el of txb.querySelectorAll(".rv-line")) {
    const contentPos = el.offsetTop - base;
    if (contentPos + el.offsetHeight > txb.scrollTop) {
      topEl = el;
      break;
    }
  }
  const topIndex = Number(topEl?.dataset.index);
  if (!isNaN(topIndex) && topIndex !== session.visibleLine) {
    session.visibleLine = topIndex;
    const doc = session.batch.documents[session.docIndex];
    const page = doc.pages[session.pageIndex];
    const line = doc.layouts?.[page]?.lines.find((l) => l.index === topIndex);
    const newOrientation = line?.orientation ?? 0;
    if (newOrientation !== session.readRotation) {
      session.readRotation = newOrientation;
      renderView(session);
    }
  }
  const line = layout.lines.find((l) => l.index === topIndex);
  if (!line?.box) return;
  const f = displayFrame(viewRotation(session), session.imgSize.w, session.imgSize.h);
  const rect = boxToDisplay(f, line.box);
  const margin = session.imgBox.clientHeight * 0.08;
  const y = Math.min(Math.max(rect.y - margin, 0), Math.max(f.dh - session.view.height, 0));
  if (Math.abs(session.view.y - y) < 4) return;
  // a LARGE movement (a selection jump, the initial align) eases out —
  // never a dislocating leap (P18); the per-event scroll-follow steps are
  // small and the 60fps scroll events smooth them, so the transition only
  // lags the follow.
  if (Math.abs(session.view.y - y) > 150) {
    session.layer.classList.add("rv-layer--smooth");
    setTimeout(() => session.layer?.classList.remove("rv-layer--smooth"), 220);
  }
  session.syncLock = true;
  session.view.y = y;
  renderView(session);
  session.syncLock = false;
}

/** The image view moved — scroll the transcription so the line at the
 *  view's top is near the pane's top (the dual-pane link's other half).
 *  DIRECT, not smooth: the image drag is direct manipulation and must
 *  track 1:1 (P18 — no dislocating moves). The sync guard is held until
 *  the NEXT frame so the programmatic scroll's own events cannot re-trigger
 *  the image-side sync and fight the drag — the established dual-pane
 *  pattern: isSyncing + requestAnimationFrame. */
export function lineScrollFor(viewY, layout, frame, offsets) {
  // The transcript shows the LINE at the image's view top; a proportional
  // fraction alone tracks the scroll without naming a line. The physical y
  // selects the line whose box is there (the first below when the view sits
  // in a gap), and the
  // transcript scrolls to THAT line's offset — the transcript's top is
  // the actual line from the image.
  const lines = layout?.lines || [];
  let firstBelow = null;
  let idx = null;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line.box) continue;
    const rect = boxToDisplay(frame, line.box);
    if (viewY >= rect.y && viewY <= rect.y + rect.height) {
      idx = i;
      break;
    }
    if (rect.y >= viewY && (firstBelow === null || rect.y < firstBelow.y)) {
      firstBelow = { y: rect.y, i };
    }
  }
  if (idx === null && firstBelow !== null) idx = firstBelow.i;
  return idx === null ? 0 : (offsets[idx] ?? 0);
}

function syncTxFromImage(session) {
  if (session.syncLock || !session.view || !session.imgSize) return;
  const txb = session.txBody;
  if (!txb) return;
  const { batch, docIndex, pageIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  const layout = doc.layouts?.[page];
  if (!layout) {
    // A layout-less page: the view's fraction of the page height maps to
    // the transcript's scroll fraction.
    const f = displayFrame(viewRotation(session), session.imgSize.w, session.imgSize.h);
    const span = Math.max(1, txb.scrollHeight - txb.clientHeight);
    const frac = Math.min(1, Math.max(0, session.view.y / Math.max(1, f.dh - session.view.height)));
    const target = frac * span;
    if (Math.abs(txb.scrollTop - target) < 2) return;
    session.syncLock = true;
    txb.scrollTop = target;
    requestAnimationFrame(() => {
      session.syncLock = false;
    });
    return;
  }
  const f = displayFrame(viewRotation(session), session.imgSize.w, session.imgSize.h);
  // The offsets are re-queried AT the sync: the query,
  // the target, and the scrollTop assignment are synchronous — no
  // render can interleave — so the cached copy adds staleness (a
  // render after the cache with different content) without protection.
  const base = txb.offsetTop;
  const offsets = [...txb.querySelectorAll(".rv-line")].map((el) => el.offsetTop - base);
  const target = lineScrollFor(session.view.y, layout, f, offsets);
  if (Math.abs(txb.scrollTop - target) < 2) return;
  session.syncLock = true;
  txb.scrollTop = target;
  requestAnimationFrame(() => {
    session.syncLock = false;
  });
}

/** Clamp the view to the content's bounds — a pan never scrolls off into
 *  the blank top margin. The y-floor is the writing's top (the band anchor);
 *  a rotated view's floor is the page's own top. */
function clampView(session) {
  if (!session.view || !session.imgSize) return;
  const f = displayFrame(viewRotation(session), session.imgSize.w, session.imgSize.h);
  session.view.x = Math.min(Math.max(session.view.x, 0), Math.max(f.dw - session.view.width, 0));
  const floor = viewRotation(session) % 180 === 0 ? Math.max(session.contentTop ?? 0, 0) : 0;
  session.view.y = Math.min(Math.max(session.view.y, floor), Math.max(f.dh - session.view.height, floor));
}

/** The whole page back in view — the initial fit and the pane-resize
 *  re-fit (the Fit button is gone, user — fingers pinch). The
 *  band is pane-aware: on a short pane (the phone) it fits the letter's
 *  WIDTH — the readable view; on a tall pane the whole page. The content
 *  band is a rot-0 notion — after a rotation, fit the whole page. */
function fitPage(session, { markMoved = true } = {}) {
  if (!session.imgSize) return;
  if (markMoved) session.userMoved = true;
  const f = displayFrame(viewRotation(session), session.imgSize.w, session.imgSize.h);
  const imgBox = session.imgBox;
  const paneAspect = imgBox.clientWidth / Math.max(imgBox.clientHeight, 1);
  if (viewRotation(session) % 180 === 0 && paneAspect > (f.dw / f.dh) * 1.5) {
    // the band whose WIDTH is the page's width and whose aspect matches the
    // pane — fitBounds fits both dims, so the page fills the pane's width
    const visibleH = f.dw / paneAspect;
    // anchor the band at the writing, clamping to the page bounds
    const bandTop = Math.min(Math.max(session.contentTop ?? 0, 0), Math.max(f.dh - visibleH, 0));
    fitBounds(session, { x: 0, y: bandTop, width: f.dw, height: visibleH });
  } else {
    fitBounds(session, { x: 0, y: 0, width: f.dw, height: f.dh });
  }
}

/** The current (batch id, page name) the session is showing. */
function currentPage(session) {
  const doc = session.batch.documents[session.docIndex];
  return { batchId: session.batch.batchId, page: doc.pages[session.pageIndex] };
}

/** The combined display rotation: the page's own orientation plus the
 *  per-line read rotation (selecting a line whose text runs sideways turns
 *  the view so that line reads horizontally — a pure view change). */
export function viewRotation(session) {
  return ((((session.rotation ?? 0) + (session.readRotation ?? 0)) % 360) + 360) % 360;
}

/** A page being reworked on the backend: its transcription re-read is in
 *  flight (the async treatment after a rotate) — it must not appear in the
 *  review flow until the backend has updated it. A page the reviewer merely
 *  reoriented is
 *  shown as its desired orientation (VR10) — reworking is about the text,
 *  not the orientation. */
export function isReworking(batch, page) {
  return (batch?.processing || {})[page] === "transcribing";
}

/** The next available page index strictly AFTER ``from`` (never backward —
 *  a wrap would loop the confirm on a doc whose tail is all reworking);
 *  -1 when the rest of the document is being reworked. */
function nextAvailableAfter(doc, batch, from) {
  for (let i = from + 1; i < doc.pages.length; i++) {
    if (!isReworking(batch, doc.pages[i])) return i;
  }
  return -1;
}

/** Retry a failed re-read (PRD VR10 AC14): ask the backend to re-run the
 *  reprocess over the current image, then re-render. Orientation is
 *  untouched — this only re-runs OCR. */
async function rereadPage(session) {
  const { batchId, page } = currentPage(session);
  try {
    const res = await csrfFetch(
      `/api/sync/batch/${encodeURIComponent(batchId)}/page/${encodeURIComponent(page)}/reread`,
      {
        method: "POST",
      },
    );
    if (!res.ok) return;
    const data = await (
      await fetch(`/api/sync/batch/${encodeURIComponent(batchId)}/drafts`, { headers: { Accept: "application/json" } })
    ).json();
    if (Array.isArray(data.documents)) {
      session.batch.documents = data.documents;
      session.batch.processing = data.processing || {};
    }
  } catch {
    // backend unreachable — the failed note stays; the reviewer can retry
  }
  const main = session.root?.parentElement;
  if (main) renderSurface(main, session);
}

/** The default view: on a short pane (the phone's horizontal split) the
 *  whole-page fit is a keyhole — fit the letter's WIDTH to the pane so a
 *  readable band shows and the reviewer pans vertically. The band is
 *  positioned at the page's CONTENT, not its top — a scanned page's top
 *  margin is blank, and a fit to the top shows empty paper.
 *  Tall panes keep the whole page in view. Records the pane size it fitted
 *  against, so the resize handler can tell a real change from noise. */
/** The default view: show the FULL bounding box of all line boxes so the
 *  reviewer sees the entire card at once. On very wide/thin pages the
 *  zoom fills the pane width with the full height visible. */
function initialView(session, contentTop = 0) {
  if (!session.imgSize) return;
  session.lastFitSize = [session.imgBox.clientWidth, session.imgBox.clientHeight];
  session.contentTop = contentTop;
  const doc = session.batch.documents[session.docIndex];
  const page = doc.pages[session.pageIndex];
  const layout = doc.layouts?.[page];
  const bounds = initialViewRect(layout) ?? contentBounds(layout);
  if (bounds) {
    const paneW = session.imgBox.clientWidth;
    const paneH = session.imgBox.clientHeight;
    session.view = widthFitRect(paneW, paneH, bounds);
  } else {
    fitPage(session, { markMoved: false });
  }
}

/** Highlight the line's box and the transcription line; the box list is
 *  re-rendered by the caller when the surface is static. */
function syncSelection(session, lineIndex) {
  session.selLine = lineIndex;
  session.visibleLine = lineIndex;
  session.editing = null;
  paintClaim(session);
}

/** Accept the open edit — the user's model: one click edits,
 *  a click away ACCEPTS; there is no separate save button. */
function acceptEdit(session) {
  if (session.editing === null) return;
  const input = session.txBody?.querySelector(".rv-wfi");
  if (input) {
    applyEdit(session, session.editing, input.value);
  } else {
    session.editing = null;
    renderTx(session);
  }
}

/** The action bar's row panel's Edit action: the text edits from the
 *  selected state (select, then choose). The view is already focused by the
 *  selection. */
function startEdit(session, lineIndex) {
  if (session.editing !== null && session.editing !== lineIndex) acceptEdit(session);
  if (session.selLine !== lineIndex) {
    syncSelection(session, lineIndex);
    focusLine(session, lineIndex);
  }
  session.editing = lineIndex;
  renderTx(session);
  renderRowPanel(session);
}

/** Apply the line's corrected text. The correction is not a verdict: it
 *  persists (resumable, VR9) and the row's panel and the page's progress
 *  follow, but the row is verified only when the reviewer ticks it. */
function applyEdit(session, lineIndex, text) {
  const { batch, docIndex, pageIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  // The edit records what it CHANGED FROM: the reconcile's
  // exact-match must compare the line's CURRENT text against the
  // ORIGINAL — matching against the correction itself can never hold, so
  // every correction would orphan at the next render and the user's
  // edits would never apply. The layout-less pages (no line) record an
  // empty original; their edits are never reconciled.
  const line = pageLines(doc, page).find((l) => l.index === lineIndex);
  const original = line?.text ?? "";
  session.pages.ensure(page).edits[lineIndex] = { text, original };
  saveEdits(batch.batchId, docIndex, session.edits);
  session.editing = null;
  session.selLine = lineIndex;
  renderTx(session);
  renderRowPanel(session);
  renderProgress(session);
  refreshPointGate(session);
  // The accept ADVANCES the review: a line down, eased, so the next
  // content comes into view — the reviewer never reads a line whose
  // original they can't see. The advance fires whenever the accepted line
  // is NOT the top visible row (a line above it is still in view): three
  // rows visible and the SECOND is ticked → scroll up a line so the next
  // line becomes the middle row and the image (through the dual-pane link)
  // shows its original centered. A TOP-row accept holds — the next line is
  // already the second row. Without the advance, the browser's
  // scroll-anchoring (the edit row shrinks on accept) drifts the view up.
  // The advance fires ONLY when the next line continues physically BELOW:
  // the page's marginal notes sit far ABOVE the reading order (line 28's
  // box at y2725 vs line 27's at y4142) — advancing to one yanks the
  // image far back up. A note's accept holds the view instead; the
  // reviewer scrolls on.
  requestAnimationFrame(() => {
    const txb = session.txBody;
    const el = txb?.querySelector(".rv-line--sel");
    if (!txb || !el) return;
    const tRect = txb.getBoundingClientRect();
    const above = txb.querySelector(`.rv-line[data-index="${Number(el.dataset.index) - 1}"]`);
    const hasLineAbove = above ? above.getBoundingClientRect().bottom > tRect.top : false;
    if (!hasLineAbove) return; // the accepted line is the top visible row — hold
    const f = displayFrame(viewRotation(session), session.imgSize.w, session.imgSize.h);
    const current = pageLines(doc, page).find((l) => l.index === Number(el.dataset.index));
    const next = pageLines(doc, page).find((l) => l.index === Number(el.dataset.index) + 1);
    const curTop = current?.box ? boxToDisplay(f, current.box).y : null;
    const nextTop = next?.box ? boxToDisplay(f, next.box).y : null;
    if (nextTop === null || curTop === null || nextTop < curTop) return; // the next line is above — hold
    txb.scrollBy({ top: el.offsetHeight + 8, behavior: "smooth" });
  });
}

/** Mark a line fine: record that its CURRENT text is verified, with the text
 *  as the ticket. No correction is written — saying the line is right is not
 *  an edit, and a later edit leaves the row unverified until it is ticked
 *  again: an edit is never a verdict. */
function applyMarkedFine(session, lineIndex, group = [lineIndex]) {
  const { batch, docIndex, pageIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  const lines = pageLines(doc, page);
  const state = session.pages.of(page);
  const next = { ...state.verified };
  for (const index of group) {
    const line = lines.find((one) => one.index === index);
    if (line) next[index] = editedText(line, state.edits);
  }
  session.pages.set(page, "verified", next);
  saveVerified(batch.batchId, docIndex, session.verified);
  syncTicks(session, page);
  renderTx(session);
  renderRowPanel(session);
  renderProgress(session);
  refreshPointGate(session);
}
/** The edit row's small control: a format or accept button that never
 *  bubbles to the row's own click. */
function formatButton(label, title, act) {
  return el(
    "button",
    {
      class: "rv-fmtbtn rv-fmtbtn--row",
      type: "button",
      title,
      onclick: (event) => {
        event.stopPropagation();
        act();
      },
    },
    label,
  );
}

function cancelEdit(session) {
  session.editing = null;
  renderTx(session);
  renderRowPanel(session);
}

/** The ONE text editor — a row's and an inline interjection's alike. It was
 *  two implementations that drifted: the interjection had no strike, no
 *  underline, no accept and no discard. One editor: the input, the two
 *  format controls, accept and discard; the caller places it. */
function textEditor(session, line, text) {
  const input = el("input", {
    class: "rv-wfi",
    value: text,
    // enterkeyhint "done": the mobile keyboard's action key becomes Done,
    // which dismisses the keyboard
    enterkeyhint: "done",
    // an interjection's editor sits in ANOTHER row (its target), and the
    // row's click selects that row — a tap to place the cursor must not
    // leave the edit
    onclick: (event) => event.stopPropagation(),
    onpointerdown: (event) => event.stopPropagation(),
    onmousedown: (event) => event.stopPropagation(),
    onkeydown: (event) => {
      if (event.key === "Enter") applyEdit(session, line.index, input.value);
      else if (event.key === "Escape") cancelEdit(session);
    },
  });
  return el("div", { class: "rv-wfw" }, [
    input,
    formatButton("S̶", "Strike through the selection (~~word~~)", () => wrapSelection(input, "~~")),
    formatButton("U", "Underline the selection (~word~)", () => wrapSelection(input, "~")),
    formatButton("✓", "Save correction (Enter)", () => applyEdit(session, line.index, input.value)),
    formatButton("✕", "Discard correction (Escape)", () => cancelEdit(session)),
  ]);
}

/** Wrap the input's selection in a format marker (~~ strike, ~ underline)
 *  and keep the selection on the wrapped text — the edit row's format
 *  buttons. With no selection, drop the markers at the cursor
 *  with the cursor between them. */
function wrapSelection(input, marker) {
  const s = input.selectionStart;
  const e = input.selectionEnd;
  const text = input.value;
  if (e > s) {
    input.value = text.slice(0, s) + marker + text.slice(s, e) + marker + text.slice(e);
    input.selectionStart = s + marker.length;
    input.selectionEnd = e + marker.length;
  } else {
    input.value = text.slice(0, s) + marker + marker + text.slice(s);
    input.selectionStart = input.selectionEnd = s + marker.length;
  }
  input.focus();
}

/** Render a token with its ~~struck~~ spans as line-through text — the
 *  VLM marks crossed-out words with tildes; the reviewer must see them as
 *  crossed out, not literal tildes. */
/** Exported for tests: the format split of a token — ~~struck~~ (the
 *  crossed-out words) and ~underlined~ (underlined in the letter, user)
 *  — the surface renders them, never literal tildes. */
export function formatParts(text) {
  const parts = [];
  const re = /~~([^~]+)~~|~([^~]+)~/g;
  let last = 0;
  let m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parts.push({ text: text.slice(last, m.index), kind: null });
    parts.push({ text: m[1] ?? m[2], kind: m[1] !== undefined ? "struck" : "underlined" });
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push({ text: text.slice(last), kind: null });
  if (!parts.length) parts.push({ text, kind: null });
  return parts;
}

/** Render the transcription pane: the reading's rows in their kinds, the
 *  selected row's panel, the editing row as an input. The scroll position
 *  survives the re-render: replacing the children resets it, which drifts the
 *  panes apart until the next scroll re-aligns them. */
/** The number of words in the target line before the point. The server sends
 *  it with the caret; an older payload is read from the offset. */
function pointAfter(line, point) {
  if (typeof point.after === "number") return point.after;
  const text = line.text || "";
  return text
    .slice(0, point.char_offset || 0)
    .split(/\s+/)
    .filter(Boolean).length;
}

/** The character offset after the `after`-th word — the point record's
 *  offset for a phrase placed at a word gap, and the place a rendered
 *  insertion is split. Counted by TOKEN POSITION, never by the word's text:
 *  a repeated word ("the … the") must not resolve to its first occurrence. */
export function wordEndAfter(text, after) {
  const tokens = [...(text || "").matchAll(/\S+/g)];
  if (after <= 0) return 0;
  if (after >= tokens.length) return (text || "").length;
  return tokens[after - 1].index + tokens[after - 1][0].length;
}

/** The character offset after the `after`-th word (the point record's
 *  offset). */
export function charOffsetAfter(text, after) {
  return wordEndAfter(text, after);
}

/** The word gap nearest a character offset: a tap in the first half of a word
 *  places before it, in the second half after it; whitespace belongs to the
 *  gap after the words before it. The caret model — no special word/end
 *  targets. Exported for tests. */
export function gapAtOffset(text, offset) {
  const tokens = [...(text || "").matchAll(/\S+/g)];
  return tokens.filter((token) => offset >= token.index + token[0].length / 2).length;
}

/** The phrase inserted after the `after`-th word of a line — the confirmed
 *  text's own reading of an interjection (what the screen shows). */
export function insertTextAfterWord(text, phrase, after) {
  const tokens = [...(text || "").matchAll(/\S+/g)];
  const at =
    after <= 0
      ? 0
      : after >= tokens.length
        ? (text || "").length
        : tokens[after - 1].index + tokens[after - 1][0].length;
  return `${text.slice(0, at)} ${phrase} ${text.slice(at)}`.replace(/\s+/g, " ").trim();
}

/** The page's lines as the review reads them: the layout's own lines, or a
 *  layout-less page's raw guess lines (the refused set). */
export function pageLines(doc, page) {
  const layout = doc?.layouts?.[page];
  if (layout) return layout.lines || [];
  return (doc?.texts?.[page] || "")
    .split("\n")
    .filter(Boolean)
    .map((text, index) => ({ index, text, box: null, words: [] }));
}

/** Whether a row's text holds a word — a rule or flourish (`|`, `—`) is
 *  not writing and is not shown as a row. */
export function rowHasWords(text) {
  return /[\p{L}\p{N}]/u.test(text || "");
}

/** The row's shown text: the reviewer's correction when one exists. */
export function editedText(line, edits) {
  const edit = edits?.[line.index];
  return typeof edit === "string" ? edit : (edit?.text ?? line.text ?? "");
}

/** The row's effective kind: the reviewer's reclassification, else the
 *  read's kind. Body is the default; a row with no words carries none. */
export function effectiveKind(line, kinds) {
  return kinds?.[line.index]?.kind ?? line.kind ?? "body";
}

/** The row's effective point: the reviewer's placement, else the read's. */
export function effectivePoint(line, points) {
  return points?.[line.index]?.point ?? line.interjection ?? null;
}

/** Whether a point has a place the surface can draw and insert at. Unset
 *  is the state of a point with no offset — it blocks the page's confirm. */
export function placedPoint(point) {
  return Boolean(point && point.state !== "unset" && point.target_row != null);
}

/** The page's reading rows, arranged by kind: the body and the notes stay in
 *  the flow, marginalia carries its page side, and a pointed interjection
 *  moves into the row it reads inside. A row with no words is not a row —
 *  the lone rule at the page's margin disappears. */
export function readingRows(doc, page, edits, kinds = {}, points = {}) {
  const rows = [];
  for (const line of pageLines(doc, page)) {
    const text = editedText(line, edits);
    if (!rowHasWords(text)) continue;
    rows.push({ line, text, kind: effectiveKind(line, kinds) });
  }
  const width = doc?.layouts?.[page]?.width || 0;
  for (const row of rows) {
    if (row.kind === "marginalia" && row.line.box && width) {
      row.margin = (row.line.box[0] + row.line.box[2]) / 2 < width / 2 ? "left" : "right";
    }
  }
  const byIndex = new Map(rows.map((row) => [row.line.index, row]));
  const inline = new Map();
  const own = [];
  for (const row of rows) {
    const point = effectivePoint(row.line, points);
    const target = row.kind === "interjection" && placedPoint(point) ? byIndex.get(point.target_row - 1) : null;
    if (target && target.kind !== "interjection") {
      if (!inline.has(target.line.index)) inline.set(target.line.index, []);
      inline.get(target.line.index).push(row);
      continue;
    }
    own.push(row);
  }
  for (const list of inline.values()) {
    list.sort((a, b) => {
      const pa = effectivePoint(a.line, points);
      const pb = effectivePoint(b.line, points);
      return pointAfter(a.line, pa || {}) - pointAfter(b.line, pb || {});
    });
  }
  return { rows: own, inline };
}

/** A page's progress: the rows with words, and how many the reviewer has
 *  verified. Every reading row counts once, including an inline interjection. */
export function verifiedProgress(doc, page, verified, edits, kinds = {}, points = {}) {
  const { rows, inline } = readingRows(doc, page, edits, kinds, points);
  const all = [...rows, ...[...inline.values()].flat()];
  return {
    done: all.filter((row) => isVerified(verified, row.line, edits)).length,
    total: all.length,
  };
}

// -- the reading's regions: the reviewer's grouping of lines into pieces ------
// A region is the archive's text block (ALTO's TextBlock, Transkribus's text
// region): the lines that are ONE piece of writing. The read proposes none;
// the reviewer groups in the transcript, and the piece is typed and verified
// as a whole — its kind is written to every line it holds, so one piece can
// never carry two kinds.

const REGIONS_KEY = "loft-review-regions";

export function loadRegions(batchId, docIndex) {
  return loadReviewMap(REGIONS_KEY, batchId, docIndex, "pieces");
}

export function saveRegions(batchId, docIndex, regions) {
  saveReviewMap(REGIONS_KEY, batchId, docIndex, regions, "pieces");
}

export function clearRegions(batchId, docIndex) {
  clearReviewMap(REGIONS_KEY, batchId, docIndex, "pieces");
}

/** One page's regions: the stored grouping restricted to the lines that still
 *  exist, in page order, with any ungrouped line its own piece. A page with
 *  no stored grouping is one piece per line — nothing is grouped until the
 *  reviewer groups it. */
export function pageRegions(page, indices) {
  const stored = page?.groups;
  const known = new Set(indices);
  const groups = [];
  if (Array.isArray(stored)) {
    for (const group of stored) {
      const lines = (group || []).filter((index) => known.has(index));
      if (lines.length) groups.push(lines);
    }
  }
  const seen = new Set(groups.flat());
  for (const index of indices) if (!seen.has(index)) groups.push([index]);
  groups.sort((a, b) => a[0] - b[0]);
  return { groups };
}

/** A region's key is its first line's index — stable while the region keeps
 *  its first line, which a join and a split both do. */
export function regionKey(group) {
  return String(group[0]);
}

/** The piece that holds a line; a line no page grouping names is its own
 *  piece. */
export function pieceOf(page, lineIndex) {
  return (page?.groups || []).find((group) => group.includes(lineIndex)) || [lineIndex];
}

/** Join the piece that holds `lineIndex` with its neighbour above or below.
 *  Returns the page unchanged when there is no neighbour to join. */
export function joinPieces(page, lineIndex, direction) {
  const groups = (page?.groups || []).map((group) => [...group]);
  const at = groups.findIndex((group) => group.includes(lineIndex));
  if (at < 0) return page;
  const other = direction === "above" ? at - 1 : at + 1;
  if (other < 0 || other >= groups.length) return page;
  const joinAt = Math.min(at, other);
  const merged = [...groups[joinAt], ...groups[joinAt + 1]];
  return { groups: [...groups.slice(0, joinAt), merged, ...groups.slice(joinAt + 2)] };
}

/** Split the piece that holds `lineIndex` AFTER that line. Returns the page
 *  unchanged when the line ends its piece (nothing to split off). */
export function splitPiece(page, lineIndex) {
  const groups = (page?.groups || []).map((group) => [...group]);
  const at = groups.findIndex((group) => group.includes(lineIndex));
  if (at < 0) return page;
  const group = groups[at];
  const cut = group.indexOf(lineIndex);
  if (cut === group.length - 1) return page;
  return {
    groups: [...groups.slice(0, at), group.slice(0, cut + 1), group.slice(cut + 1), ...groups.slice(at + 1)],
  };
}

/** The interjections the page cannot be confirmed with: the reviewer's
 *  effective kind is interjection, the row has words, and its point has no
 *  place (unset, or no target row the reading holds). A proposed point is
 *  placed — the page's own confirm accepts it; only an unset one blocks. */
export function unplacedInterjections(doc, page, edits, kinds = {}, points = {}) {
  const visible = new Set(
    pageLines(doc, page)
      .filter((line) => rowHasWords(editedText(line, edits)))
      .map((line) => line.index),
  );
  return pageLines(doc, page).filter((line) => {
    if (!visible.has(line.index)) return false;
    if (effectiveKind(line, kinds) !== "interjection") return false;
    const point = effectivePoint(line, points);
    return !placedPoint(point) || !visible.has(point.target_row - 1);
  });
}

/** Every unplaced interjection in a DOCUMENT, with its page — the last
 *  page's confirm publishes the whole document, so it gates on all pages. */
export function unplacedInDocument(doc, edits, kinds = {}, points = {}) {
  return (doc?.pages || []).flatMap((page, pageIndex) =>
    unplacedInterjections(doc, page, edits?.[page] || {}, kinds?.[page], points?.[page]).map((line) => ({
      pageIndex,
      page,
      line,
    })),
  );
}

/** Put `node` into a rendered line at the gap after its `after`-th word. The
 *  displayed text drops the ~~/~ markers, so the raw end is mapped through
 *  the same formatting the line itself used. */
function insertAfterWord(textEl, raw, after, node) {
  const end = wordEndAfter(raw, after);
  const shown = formatParts(raw.slice(0, end))
    .map((part) => part.text)
    .join("").length;
  let remaining = shown;
  const walker = document.createTreeWalker(textEl, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      // an inline interjection already inserted in this row must not advance
      // the character count of the row's own text (a second phrase would
      // otherwise land inside the first one's span)
      return node.parentElement?.closest?.(".rv-int") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
    },
  });
  while (walker.nextNode()) {
    const textNode = walker.currentNode;
    if (remaining > textNode.textContent.length) {
      remaining -= textNode.textContent.length;
      continue;
    }
    if (remaining >= textNode.textContent.length) {
      textNode.after(node);
      return;
    }
    const tail = document.createTextNode(textNode.textContent.slice(remaining));
    textNode.textContent = textNode.textContent.slice(0, remaining);
    textNode.after(tail);
    tail.before(node);
    return;
  }
  textEl.append(node);
}

/** The struck and underlined conventions as rendered text. */
function appendFormatted(node, text) {
  for (const part of formatParts(text || "")) {
    node.append(
      part.kind === "struck"
        ? el("span", { class: "rv-struck" }, part.text)
        : part.kind === "underlined"
          ? el("span", { class: "rv-underlined" }, part.text)
          : part.text,
    );
  }
}

/** The interjection's words at its point, inside the target row: the text
 *  (editable when selected) and the reviewer's Verified checkbox. */
function inlineInterjection(session, row) {
  const { batch, docIndex, pageIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  const state = session.pages.of(page);
  const verified = isVerified(state.verified, row.line, state.edits);
  const wrap = el("span", {
    class:
      "rv-int" + (session.selLine === row.line.index ? " rv-int--sel" : "") + (verified ? " rv-int--verified" : ""),
  });
  const tint = tintAt(doc.tints?.[page] || [], row.line.box);
  if (tint) {
    const [red, green, blue, alpha] = tint.colour;
    wrap.style.background = `rgba(${red}, ${green}, ${blue}, ${alpha / 255})`;
  }
  const text = el("span", { class: "rv-int__text" });
  appendFormatted(text, row.text);
  text.addEventListener("click", (event) => {
    event.stopPropagation();
    selectLine(session, row.line.index);
  });
  wrap.append(text);
  wrap.append(verifiedControl(session, row.line.index, row.kind));
  return wrap;
}

/** The reviewer's verdict on one row's text: a 44px checkbox at the row's
 *  end. The row's own text is the label (a repeated "Verified" beside every
 *  row only repeated the action — docs/UI.md's .link-toggle names the item);
 *  the checkbox's accessible name carries the row. An interjection whose
 *  point is unset cannot be ticked (its row opens the placement instead). */
/** The Verified tick of a piece: one tick for the whole group of lines. It
 *  is checked only when every line in the piece is verified, and presses
 *  write or lift each line's own record — the verdict is per line at rest,
 *  one act at the surface. */
function verifiedControl(session, lineIndex, kind, group = [lineIndex]) {
  const { batch, docIndex, pageIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  const lines = pageLines(doc, page);
  const state = session.pages.of(page);
  const edits = state.edits;
  const line = lines.find((one) => one.index === lineIndex);
  const verifiedMap = state.verified;
  const members = group.filter((index) => lines.some((one) => one.index === index));
  const isChecked =
    members.length > 0 &&
    members.every((index) =>
      isVerified(
        verifiedMap,
        lines.find((one) => one.index === index),
        edits,
      ),
    );
  const blocked = kind === "interjection" && !placedPoint(effectivePoint(line || {}, state.points));
  const text = line ? editedText(line, edits) : "";
  const one = members.length <= 1;
  const name = one
    ? text
      ? `Verify: ${text.length > VERIFY_LABEL_CHARS ? `${text.slice(0, VERIFY_LABEL_CHARS)}…` : text}`
      : "Verify this line"
    : `Verify this piece (${members.length} lines)`;
  return el(
    "label",
    {
      class: "rv-ok" + (isChecked ? " rv-ok--checked" : ""),
      title: isChecked
        ? `Mark this ${one ? "line" : "piece"} as not verified`
        : `Mark this ${one ? "line" : "piece"} as verified`,
      onclick: (event) => {
        event.stopPropagation();
        if (blocked) {
          // the tick opens the placement: there is nothing to verify until
          // the phrase says where it goes
          selectLine(session, lineIndex);
          startMove(session, lineIndex);
          return;
        }
        if (isChecked) {
          // un-ticking lifts the judgment and NOTHING else: the reviewer's
          // correction to the row stays
          const next = { ...verifiedMap };
          for (const index of members) delete next[index];
          session.pages.set(page, "verified", next);
          saveVerified(batch.batchId, docIndex, session.verified);
          syncTicks(session, page);
          renderTx(session);
          renderRowPanel(session);
          renderProgress(session);
          refreshPointGate(session);
        } else {
          applyMarkedFine(session, lineIndex, members);
        }
      },
    },
    [el("input", { type: "checkbox", checked: isChecked, "aria-label": name })],
  );
}

/** The page's confirm gate, updated in place after a kind change or a
 *  placement. The note names the phrase; only unset points block. */
function refreshPointGate(session) {
  if (session.readOnly) {
    session.gateHost?.replaceChildren();
    return;
  }
  const { batch, docIndex, pageIndex } = session;
  const doc = batch?.documents?.[docIndex];
  const page = doc?.pages?.[pageIndex];
  if (!doc || !page) return;
  // the gate exists only where the confirm does: the last page publishes the
  // whole document. Earlier pages never disable their advance on a phrase —
  // the row's own tick already refuses it, and the last page catches it.
  const isLastPage = pageIndex === doc.pages.length - 1;
  const waiting = isLastPage ? unplacedInDocument(doc, session.edits, session.kinds, session.points) : [];
  const reworking = isLastPage ? pagesAwaitingReRead(doc, batch.processing) : [];
  if (session.confirmBtn) {
    session.confirmBtn.disabled = session.pageProcessing === "transcribing" || waiting.length > 0;
  }
  const host = session.gateHost;
  if (!host) return;
  host.replaceChildren();
  // the row's own sentence says it once while the reviewer is on that row,
  // and the move bar is the message in caret mode
  const onBlocker = waiting.some((entry) => entry.pageIndex === pageIndex && entry.line.index === session.selLine);
  let why = "";
  if (reworking.length) {
    why = reworking.includes(page)
      ? "this page is being read again."
      : `page ${reworking.join(", ")} is being read again.`;
  } else if (session.factsBlocked) {
    const facts = session.docFacts?.[session.docIndex] || {};
    const need = missingFacts(facts);
    why = invalidDate(facts)
      ? "this document needs a date like 1963, 1963-05 or 1963-05-14."
      : need.length
        ? `this document needs its ${need.join(" and ")}.`
        : "";
  }
  const hide = session.moving !== null || !isLastPage || onBlocker || (!waiting.length && !why);
  if (hide) return;
  const many = waiting.length > 1;
  const acts = el(
    "div",
    { class: "rv-gate__acts" },
    waiting.map((entry) => placeButton(session, entry)),
  );
  host.append(el("span", { class: "rv-gate__lead" }, "Can’t confirm yet — "));
  if (why) host.append(el("span", { class: "rv-gate__why" }, why));
  if (many) host.append(el("span", { class: "rv-gate__why" }, "these phrases have no place:"));
  if (acts.childElementCount) host.append(acts);
}

/** A phrase's name as a button label: the reviewer's own words, short enough
 *  to sit in the bar. */
function phraseLabel(text, limit = 34) {
  const clean = (text || "").trim();
  return clean.length > limit ? `${clean.slice(0, limit - 1)}…` : clean;
}

/** The gate's remedy: a button that goes to the phrase. The act it names is
 *  the act it does — no note telling the reviewer to place a line. */
function placeButton(session, entry) {
  const { pageIndex } = session;
  const text = editedText(entry.line, session.pages.of(entry.page).edits);
  const elsewhere = entry.pageIndex !== pageIndex;
  const button = el(
    "button",
    { class: "btn rv-gate__place", type: "button" },
    elsewhere ? `Place “${phraseLabel(text)}” on page ${entry.pageIndex + 1}` : `Place “${phraseLabel(text)}”`,
  );
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    goToPhrase(session, entry);
  });
  return button;
}

/** Take the reviewer to the phrase and open the caret. Another page is a move
 *  (the pager brings them back); an automatic return would dislocate them. */
function goToPhrase(session, entry) {
  const { docIndex } = session;
  if (entry.pageIndex !== session.pageIndex) goToPosition(session, docIndex, entry.pageIndex);
  selectLine(session, entry.line.index);
  startMove(session, entry.line.index);
}

/** Pan the view the least distance that brings a display rect into it, at
 *  the CURRENT zoom. A rect already in view returns the same view — selecting
 *  a visible line never moves or zooms the page. Exported for tests. */
export function panViewToBox(view, rect, pad = 8) {
  if (!view || !rect) return view;
  const inside =
    rect.x >= view.x &&
    rect.y >= view.y &&
    rect.x + rect.width <= view.x + view.width &&
    rect.y + rect.height <= view.y + view.height;
  if (inside) return view;
  let x = view.x;
  let y = view.y;
  if (rect.x < view.x) x = rect.x - pad;
  else if (rect.x + rect.width > view.x + view.width) x = rect.x + rect.width - view.width + pad;
  if (rect.y < view.y) y = rect.y - pad;
  else if (rect.y + rect.height > view.y + view.height) y = rect.y + rect.height - view.height + pad;
  return { ...view, x, y };
}

/** The line's own focus: the per-line read rotation, and a PAN (never a
 *  zoom) only when the line is out of view. The reviewer's zoom is their
 *  own; selecting a line is not a reason to change it. */
function focusLine(session, lineIndex) {
  const { batch, docIndex, pageIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  const lines = pageLines(doc, page);
  const line = lines.find((l) => l.index === lineIndex);
  // a selected interjection's own ink can sit anywhere; the PAGE place that
  // matters is its point — focus the target row, so the caret is in view and
  // the reviewer sees the line the phrase goes into
  const state = session.pages.of(page);
  const point = line && effectiveKind(line, state.kinds) === "interjection" ? effectivePoint(line, state.points) : null;
  const target = placedPoint(point) ? lines.find((l) => l.index === point.target_row - 1) : null;
  const focus = target || line;
  const orientation = focus?.orientation ?? 0;
  const rotated = orientation !== (session.readRotation ?? 0);
  // the pass at orientation D reads its text with the image rotated CSS D°
  // (pass_at rotates -D in PIL = D in CSS) — the display rotation is the
  // orientation itself, not its mirror
  session.readRotation = orientation;
  if (!focus?.box || !session.imgBox?.clientWidth || !session.view || !session.imgSize) {
    if (rotated) renderView(session);
    return;
  }
  const f = displayFrame(viewRotation(session), session.imgSize.w, session.imgSize.h);
  const rect = boxToDisplay(f, focus.box);
  if (!rotated) {
    const next = panViewToBox(
      session.view,
      rect,
      Math.max(8, Math.min(session.view.width, session.view.height) * 0.04),
    );
    if (next === session.view) return; // already in view: never move
    session.view = next;
    clampView(session);
    session.userMoved = true;
    renderView(session);
    return;
  }
  // a rotated line changes the frame: fit its box — the one case where the
  // orientation itself needs a new view
  const pad = Math.max(rect.width, rect.height) * 0.04;
  fitBounds(session, {
    x: rect.x - pad,
    y: rect.y - pad,
    width: rect.width + 2 * pad,
    height: rect.height + 2 * pad,
  });
  clampView(session);
  session.userMoved = true;
}

/** Select a row — the first click only selects (select, then choose; the text
 *  edits from the action bar's row panel, never from the first tap). */
function selectLine(session, lineIndex) {
  if (session.editing !== null && session.editing !== lineIndex) acceptEdit(session);
  session.moving = null;
  session.caret = null;
  syncSelection(session, lineIndex);
  focusLine(session, lineIndex);
  renderTx(session);
  renderRowPanel(session);
}

/** A click on a row: select it; a click on the selected row lets it go. */
function toggleSelect(session, lineIndex) {
  if (session.selLine === lineIndex) {
    syncSelection(session, null);
    renderTx(session);
    renderRowPanel(session);
    return;
  }
  selectLine(session, lineIndex);
}

/** The reviewer's reclassification of one row — a body line made an
 *  interjection, a note made marginalia. It persists with the review and
 *  the action bar's own sentence follows it. */
/** One page's pieces as the transcript shows them — the rows with words
 *  (an inline interjection is not a piece of its own) — and the piece that
 *  holds the given line. */
function pieceGroups(session, page, lineIndex) {
  const doc = session.batch.documents[session.docIndex];
  const state = session.pages.of(page);
  const { rows } = readingRows(doc, page, state.edits, state.kinds, state.points);
  const { groups } = pageRegions(
    state.regions,
    rows.map((row) => row.line.index),
  );
  return { rows, groups, group: groups.find((one) => one.includes(lineIndex)) || [lineIndex] };
}

/** Store a new grouping for the page and redraw the surface it changed. */
function setPieces(session, page, regions) {
  const { batch, docIndex } = session;
  session.pages.set(page, "regions", regions);
  saveRegions(batch.batchId, docIndex, session.regions);
  renderTx(session);
  renderRowPanel(session);
  renderProgress(session);
  refreshPointGate(session);
}

/** Join the selected line's piece with its neighbour above or below. */
function joinPiece(session, lineIndex, direction) {
  const page = session.batch.documents[session.docIndex].pages[session.pageIndex];
  const { groups } = pieceGroups(session, page, lineIndex);
  const next = joinPieces({ groups }, lineIndex, direction);
  if (next.groups === groups) return;
  setPieces(session, page, next);
}

/** Split the selected line's piece after that line. */
function splitPieceAt(session, lineIndex) {
  const page = session.batch.documents[session.docIndex].pages[session.pageIndex];
  const { groups } = pieceGroups(session, page, lineIndex);
  const next = splitPiece({ groups }, lineIndex);
  if (next.groups === groups) return;
  setPieces(session, page, next);
}

/** Type the PIECE a line belongs to: its kind is written to every line the
 *  piece holds, so a piece can never carry two kinds (one region, one type —
 *  the layout tools' TextRegion). */
function setLineKind(session, lineIndex, kind) {
  const { batch, docIndex, pageIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  const lines = pageLines(doc, page);
  const line = lines.find((one) => one.index === lineIndex);
  if (!line) return;
  const { group } = pieceGroups(session, page, lineIndex);
  const state = session.pages.ensure(page);
  for (const index of group) {
    const member = lines.find((one) => one.index === index);
    if (!member) continue;
    if ((member.kind || "body") === kind) delete state.kinds[index];
    else state.kinds[index] = { kind, original: member.text };
  }
  saveKinds(batch.batchId, docIndex, session.kinds);
  renderTx(session);
  renderRowPanel(session);
  renderProgress(session);
  refreshPointGate(session);
  // a line just made an interjection has no point: open the placement now,
  // rather than showing a message with no obvious next act
  if (kind === "interjection" && !placedPoint(effectivePoint(line, state.points))) {
    startMove(session, lineIndex);
  }
}

export const KIND_LABELS = {
  body: "body writing",
  interjection: "an interjection",
  marginalia: "marginalia",
  note: "a note",
};

/** The selected row's context region: its text, the four kinds, the text
 *  edit, and — for an interjection — where it reads and the act that moves
 *  it. One sentence about placement, and it sits beside its own button; the
 *  pressed kind button says what the line is, so no "This line is…" sentence
 *  repeats it. */
function renderRowPanel(session) {
  const host = session.ctxHost;
  const pane = session.pane;
  if (!host || !pane) return;
  host.replaceChildren();
  session.moveHost?.replaceChildren();
  if (session.readOnly) {
    pane.dataset.state = "default";
    host.append(
      el("div", { class: "rv-ctx__note" }, "This document is agreed — the reading is the archive's own copy of it."),
    );
    return;
  }
  const moving = session.moving !== null;
  pane.dataset.state = moving ? "move" : session.selLine === null ? "default" : "row";
  if (moving) {
    renderMove(session);
    return;
  }
  const { batch, docIndex, pageIndex } = session;
  const doc = batch?.documents?.[docIndex];
  const page = doc?.pages?.[pageIndex];
  if (!doc || !page || session.selLine === null) return;
  const line = pageLines(doc, page).find((one) => one.index === session.selLine);
  if (!line) return;
  const state = session.pages.of(page);
  const kind = effectiveKind(line, state.kinds);
  const text = editedText(line, state.edits);
  const excerpt = text.length > EXCERPT_CHARS ? `${text.slice(0, EXCERPT_CHARS)}…` : text;
  host.append(el("div", { class: "rv-ctx__excerpt" }, `“${excerpt}”`));
  const kinds = el("div", { class: "rv-ctx__kinds" });
  for (const [value, label] of [
    ["body", "Body"],
    ["interjection", "Interjection"],
    ["marginalia", "Marginalia"],
    ["note", "Note"],
  ]) {
    const button = el(
      "button",
      {
        class: "btn rv-kindbtn" + (kind === value ? " rv-kindbtn--current" : ""),
        type: "button",
        "aria-pressed": String(kind === value),
        // the current value stays legible and focusable: aria states it, and
        // the HTML disabled attribute would dim the reviewer's own answer
        "aria-disabled": String(kind === value),
        title: `Make this line ${KIND_LABELS[value]}`,
      },
      label,
    );
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      if (kind === value) return;
      setLineKind(session, line.index, value);
    });
    kinds.append(button);
  }
  const edit = el("button", { class: "btn rv-kindbtn", type: "button" }, "Edit the text");
  edit.disabled = session.editing === line.index;
  edit.addEventListener("click", (event) => {
    event.stopPropagation();
    startEdit(session, line.index);
  });
  kinds.append(edit);
  host.append(kinds);
  // the piece: its size, and the acts that shape the grouping. Pieces are made
  // here, in the transcript — the layout tools' merge and split, on text
  // rather than drawn geometry.
  const { rows: pieceRows, groups, group } = pieceGroups(session, page, line.index);
  if (pieceRows.some((row) => row.line.index === line.index)) {
    const at = groups.findIndex((one) => one.includes(line.index));
    const piece = el("div", { class: "rv-ctx__piece" });
    piece.append(
      el(
        "div",
        { class: "rv-ctx__note" },
        group.length > 1 ? `One piece of ${group.length} lines.` : "This piece is one line.",
      ),
    );
    const pieceActs = el("div", { class: "rv-ctx__pieceacts" });
    const pieceAct = (label, act) => {
      const button = el("button", { class: "btn rv-kindbtn", type: "button" }, label);
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        act();
      });
      return button;
    };
    if (at > 0) pieceActs.append(pieceAct("Join with the piece above", () => joinPiece(session, line.index, "above")));
    if (at >= 0 && at < groups.length - 1) {
      pieceActs.append(pieceAct("Join with the piece below", () => joinPiece(session, line.index, "below")));
    }
    if (group.indexOf(line.index) < group.length - 1) {
      pieceActs.append(pieceAct("Split after this line", () => splitPieceAt(session, line.index)));
    }
    if (pieceActs.children.length) piece.append(pieceActs);
    host.append(piece);
  }
  if (kind === "interjection") {
    const point = effectivePoint(line, state.points);
    const placed = placedPoint(point);
    const note = el("div", {
      class: "rv-ctx__note" + (placed ? " rv-ctx__note--placed" : " rv-ctx__note--unplaced"),
    });
    if (!placed) {
      // true on every page: the document is published whole, so the phrase
      // gates the confirm wherever it sits
      note.textContent = "This phrase has no place yet — the document can’t be confirmed until it has one.";
    } else {
      const target = pageLines(doc, page).find((one) => one.index === point.target_row - 1);
      const targetText = target ? editedText(target, state.edits) : "";
      const before = targetText.match(/\S+/g) || [];
      const word = before[Math.max(0, pointAfter(target || line, point) - 1)];
      note.textContent = word
        ? `Reads in “${phraseLabel(targetText, PHRASE_LABEL_CHARS)}” after “${word}”.`
        : `Reads at the start of “${phraseLabel(targetText, PHRASE_LABEL_CHARS)}”.`;
    }
    const move = el(
      "button",
      { class: "btn rv-kindbtn", type: "button" },
      placed ? "Move this phrase" : "Place this phrase",
    );
    move.addEventListener("click", (event) => {
      event.stopPropagation();
      startMove(session, line.index);
    });
    host.append(el("div", { class: "rv-ctx__place" }, [note, move]));
  }
  // the panel just changed the action bar's height; the row it describes must
  // stay in view (the phone's pane is short). A re-render for the SAME row at
  // the same height (a tick, a progress update) must not move the reader:
  // ticking a row scrolled the transcript "randomly" whenever the selected
  // row sat at the edge of the pane.
  const height = host.offsetHeight;
  const moved = session.selLine !== session.lastPanelSel || height !== session.lastPanelHeight;
  session.lastPanelSel = session.selLine;
  session.lastPanelHeight = height;
  if (moved) {
    session.txBody?.querySelector(".rv-line--sel, .rv-int--sel")?.scrollIntoView({ block: "nearest" });
  }
}

/** Caret mode's own bar: the phrase being moved, one instruction, and the
 *  exit. The pane holds nothing else while the reviewer is placing — the
 *  reading above is the target and the act. */
function renderMove(session) {
  const { batch, docIndex, pageIndex } = session;
  const doc = batch?.documents?.[docIndex];
  const page = doc?.pages?.[pageIndex];
  const line = pageLines(doc, page).find((one) => one.index === session.moving);
  const text = line ? editedText(line, session.pages.of(page).edits) : "";
  const cancel = el("button", { class: "btn rv-move__cancel", type: "button" }, "Cancel");
  cancel.addEventListener("click", (event) => {
    event.stopPropagation();
    cancelMove(session);
  });
  session.moveHost.append(
    el("div", { class: "rv-move__row" }, [
      el("div", { class: "rv-move__what" }, `Moving “${phraseLabel(text, MOVE_LABEL_CHARS)}”`),
      cancel,
    ]),
    el(
      "div",
      { class: "rv-move__how" },
      "Tap where it belongs in the reading — it goes in the nearest gap between words.",
    ),
  );
  const caretLine = session.caret?.lineIndex;
  session.txBody?.querySelector(`.rv-line[data-index="${caretLine}"]`)?.scrollIntoView({ block: "nearest" });
  session.txBody?.focus();
}

/** The page's progress and the bulk act. */
function renderProgress(session) {
  const host = session.statusHost;
  if (!host) return;
  host.replaceChildren();
  if (session.readOnly) return;
  const { batch, docIndex, pageIndex } = session;
  const doc = batch?.documents?.[docIndex];
  const page = doc?.pages?.[pageIndex];
  if (!doc || !page) return;
  const state = session.pages.of(page);
  const { done, total } = verifiedProgress(doc, page, state.verified, state.edits, state.kinds, state.points);
  if (!total) return;
  const markAll = el(
    "button",
    { class: "btn rv-progressbtn", type: "button", disabled: done === total },
    "Mark all as verified",
  );
  markAll.addEventListener("click", (event) => {
    event.stopPropagation();
    markAllVerified(session);
  });
  host.append(
    el("div", { class: "rv-progress" }, `${done} of ${total} ${total === 1 ? "line" : "lines"} verified`),
    markAll,
  );
}

/** Mark every row the reviewer can verify: every row with words whose
 *  interjection point is placed. An unplaced interjection is left for its
 *  own placement — it cannot be verified, and the gate names it. */
function markAllVerified(session) {
  const { batch, docIndex, pageIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  const state = session.pages.of(page);
  const pageVerified = { ...state.verified };
  for (const line of pageLines(doc, page)) {
    const text = editedText(line, state.edits);
    if (isVerified(pageVerified, line, state.edits)) continue;
    if (!rowHasWords(text)) continue;
    const kind = effectiveKind(line, state.kinds);
    if (kind === "interjection" && !placedPoint(effectivePoint(line, state.points))) continue;
    pageVerified[line.index] = text;
  }
  session.pages.set(page, "verified", pageVerified);
  saveVerified(batch.batchId, docIndex, session.verified);
  syncTicks(session, page);
  renderTx(session);
  renderRowPanel(session);
  renderProgress(session);
  refreshPointGate(session);
}

/** The rows a moving phrase can land in: every reading row with words that is
 *  not itself an interjection. */
function moveTargets(session) {
  const { batch, docIndex, pageIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  const state = session.pages.of(page);
  return pageLines(doc, page)
    .filter((line) => rowHasWords(editedText(line, state.edits)) && effectiveKind(line, state.kinds) !== "interjection")
    .map((line) => ({ line, text: editedText(line, state.edits) }));
}

/** The caret position the phrase is being moved to, or null before the first
 *  move. Kept on the session so the pointer and the keyboard share it. */
function startMove(session, lineIndex) {
  const { batch, docIndex, pageIndex } = session;
  const page = batch.documents[docIndex].pages[pageIndex];
  const phrase = pageLines(batch.documents[docIndex], page).find((one) => one.index === lineIndex);
  const point = phrase ? effectivePoint(phrase, session.pages.of(page).points) : null;
  const targets = moveTargets(session);
  const target = placedPoint(point) ? targets.find((one) => one.line.index === point.target_row - 1) : targets[0];
  session.moving = lineIndex;
  session.editing = null;
  session.caret = target
    ? {
        lineIndex: target.line.index,
        after: placedPoint(point)
          ? Math.min(pointAfter(target.line, point), (target.text.match(/\S+/g) || []).length)
          : 0,
      }
    : null;
  renderTx(session);
  renderRowPanel(session);
  session.txBody?.focus();
}

function cancelMove(session) {
  session.moving = null;
  session.caret = null;
  renderTx(session);
  renderRowPanel(session);
}

/** A pointer's character offset inside a line's rendered text — the browser's
 *  own caret model (caretPositionFromPoint, caretRangeFromPoint fallback).
 *  A point past the text is its end; before it, its start. */
function caretOffsetIn(textEl, x, y) {
  let node = null;
  let offset = 0;
  if (document.caretPositionFromPoint) {
    const pos = document.caretPositionFromPoint(x, y);
    if (pos) {
      node = pos.offsetNode;
      offset = pos.offset;
    }
  } else if (document.caretRangeFromPoint) {
    const range = document.caretRangeFromPoint(x, y);
    if (range) {
      node = range.startContainer;
      offset = range.startOffset;
    }
  }
  if (node && textEl.contains(node)) {
    const range = document.createRange();
    range.selectNodeContents(textEl);
    // a stale offset from a node the last render replaced must not throw
    const limit = node.nodeType === Node.TEXT_NODE ? node.length : node.childNodes.length;
    range.setEnd(node, Math.min(offset, limit));
    return range.toString().length;
  }
  const rect = textEl.getBoundingClientRect();
  if (x < rect.left) return 0;
  if (x > rect.right) return textEl.textContent.length;
  return null;
}

/** A tap on the reading text: place the phrase at the nearest gap to the
 *  caret the browser reports. Tapping after the last word is the end of the
 *  line, because that is where the caret is. */
function placeAtPointer(session, line, event, textEl) {
  const { batch, docIndex, pageIndex } = session;
  const page = batch.documents[docIndex].pages[pageIndex];
  const offset = caretOffsetIn(textEl, event.clientX, event.clientY);
  if (offset === null) return;
  moveInterjectionTo(session, line, gapAtOffset(editedText(line, session.pages.of(page).edits), offset));
}

/** Keyboard caret movement in move mode: Word's move-text model — arrows
 *  move the caret by word and line, Enter places it, Escape cancels. */
function handleMoveKey(session, event) {
  if (session.moving === null) return;
  if (event.key === "Escape") {
    event.preventDefault();
    cancelMove(session);
    return;
  }
  if (event.key === "Enter") {
    event.preventDefault();
    if (session.caret) {
      const target = moveTargets(session).find((one) => one.line.index === session.caret.lineIndex);
      if (target) moveInterjectionTo(session, target.line, session.caret.after);
    }
    return;
  }
  const targets = moveTargets(session);
  if (!targets.length) return;
  let index = targets.findIndex((one) => one.line.index === session.caret?.lineIndex);
  if (index < 0) index = 0;
  const count = (target) => (target.text.match(/\S+/g) || []).length;
  let after = session.caret?.after ?? 0;
  if (event.key === "ArrowLeft") {
    if (after > 0) after -= 1;
    else if (index > 0) {
      index -= 1;
      after = count(targets[index]);
    } else return;
  } else if (event.key === "ArrowRight") {
    if (after < count(targets[index])) after += 1;
    else if (index < targets.length - 1) {
      index += 1;
      after = 0;
    } else return;
  } else if (event.key === "ArrowUp") {
    if (index === 0) return;
    index -= 1;
    after = Math.min(after, count(targets[index]));
  } else if (event.key === "ArrowDown") {
    if (index === targets.length - 1) return;
    index += 1;
    after = Math.min(after, count(targets[index]));
  } else return;
  event.preventDefault();
  session.caret = { lineIndex: targets[index].line.index, after };
  renderTx(session);
}

/** Move the selected interjection to the gap before the target row's word
 *  `after` (0 = the start; the row's word count = the end). The transcript is
 *  the authority: no page mark, no geometry compensation. */
function moveInterjectionTo(session, line, after) {
  const { batch, docIndex, pageIndex } = session;
  const page = batch.documents[docIndex].pages[pageIndex];
  const interjection = session.moving;
  if (interjection === null) return;
  const state = session.pages.ensure(page);
  const text = editedText(line, state.edits);
  const phrase = pageLines(batch.documents[docIndex], page).find((one) => one.index === interjection);
  state.points[interjection] = {
    point: {
      target_row: line.index + 1,
      char_offset: charOffsetAfter(text, after),
      after,
      state: "proposed",
    },
    original: phrase?.text ?? "",
    target_original: text,
  };
  savePoints(batch.batchId, docIndex, session.points);
  syncLinks(session, page);
  session.moving = null;
  syncSelection(session, interjection);
  renderTx(session);
  renderRowPanel(session);
  renderProgress(session);
  refreshPointGate(session);
  session.txBody?.querySelector(".rv-int--sel")?.scrollIntoView({ block: "nearest" });
}

/** Render the reading; in move mode the rows are the target surface instead:
 *  every word is a button and the phrase is placed before the tapped one. */
function renderTx(session) {
  const { batch, docIndex, pageIndex } = session;
  if (session.readOnly) {
    // the archive's copy: the agreed text as it stands, nothing to edit
    const txb = session.txBody;
    const agreed = batch.documents[docIndex].text || "";
    txb.replaceChildren(
      ...agreed
        .split("\n")
        .filter((line) => line.trim())
        .map((line) => el("div", { class: "rv-line rv-line--body" }, line)),
    );
    return;
  }
  const doc = batch.documents[docIndex];
  const page = doc.pages[pageIndex];
  const state = session.pages.of(page);
  const txb = session.txBody;
  const savedScroll = txb?.scrollTop ?? 0;

  session.txBody.replaceChildren();
  const { rows, inline } = readingRows(doc, page, state.edits, state.kinds, state.points);
  // one block per piece: the rows of a group share a block element, so the
  // piece's typing and its one Verified read as one thing
  const visible = rows.filter((row) => !(session.moving !== null && row.kind === "interjection"));
  const pieces = pageRegions(
    state.regions,
    visible.map((row) => row.line.index),
  );
  const pieceAt = new Map();
  for (const group of pieces.groups) for (const index of group) pieceAt.set(index, group);
  const blocks = new Map();
  const anchors = new Map();
  for (const row of visible) {
    const group = pieceAt.get(row.line.index) || [row.line.index];
    const key = regionKey(group);
    if (!blocks.has(key)) {
      const blockEl = el("div", { class: "rv-block" + (group.length > 1 ? " rv-block--piece" : "") });
      blockEl.dataset.piece = key;
      blocks.set(key, blockEl);
      anchors.set(key, row.line.index);
      session.txBody.append(blockEl);
    }
  }

  visible.forEach((row) => {
    const line = row.line;
    const shown = row.text;
    const verified = isVerified(state.verified, line, state.edits);
    const sel = session.selLine === line.index ? " rv-line--sel" : "";
    const margin = row.margin ? ` rv-line--margin-${row.margin}` : "";
    const checked = verified ? " rv-line--verified" : "";
    // one dense row: the text + the actions — no number gutter (line numbers
    // cost screen real estate and carry nothing the reviewer acts on)
    const lineEl = el("div", { class: `rv-line${sel} rv-line--${row.kind}${margin}${checked}` });
    lineEl.dataset.index = String(line.index); // the dual-pane link's anchor
    // the row wears the page row's own tint record as a full band (the
    // 44px touch row is the row's shape; a tint on the text alone read as
    // a thin stripe floating in the row)
    // the row wears the page's own tint for its ink (tintAt), never the tint
    // at its position: the tint list and the reading's rows are two row lists
    const rowTint = tintAt(batch.documents[docIndex].tints?.[page] || [], line.box);
    if (rowTint) {
      const [red, green, blue, alpha] = rowTint.colour;
      lineEl.style.background = `rgba(${red}, ${green}, ${blue}, ${alpha / 255})`;
    }

    if (session.editing === line.index) {
      lineEl.append(textEditor(session, line, shown));
    } else if (session.moving !== null) {
      // the caret target surface: the reading text itself, as in any editor
      const textEl = el("span", { class: "rv-lt rv-lt--target" });
      appendFormatted(textEl, shown);
      if (session.caret?.lineIndex === line.index) {
        insertAfterWord(textEl, shown, session.caret.after, el("span", { class: "rv-caret", "aria-hidden": "true" }));
      }
      lineEl.append(textEl);
      lineEl.addEventListener("click", (event) => {
        event.stopPropagation();
        placeAtPointer(session, line, event, textEl);
      });
    } else {
      const textEl = el("span", { class: "rv-lt" });
      appendFormatted(textEl, shown);
      const inlineHere = inline.get(line.index) || [];
      // an interjection being edited is not drawn in the sentence: its
      // editor is the row's, below (one editor for both kinds of line)
      const editingHere = inlineHere.find((one) => session.editing === one.line.index);
      for (const interjection of inlineHere) {
        if (session.editing === interjection.line.index) continue;
        insertAfterWord(
          textEl,
          shown,
          pointAfter(line, effectivePoint(interjection.line, state.points) || {}),
          inlineInterjection(session, interjection),
        );
      }
      lineEl.append(textEl);
      const group = pieceAt.get(line.index) || [line.index];
      if (anchors.get(regionKey(group)) === line.index) {
        lineEl.append(verifiedControl(session, line.index, row.kind, group));
      }
      if (editingHere) lineEl.append(textEditor(session, editingHere.line, editingHere.text));
      // one click selects (no edit); the action bar edits from the selection
      lineEl.addEventListener("click", () => {
        if (session.editing === line.index) return;
        toggleSelect(session, line.index);
      });
    }
    blocks.get(regionKey(pieceAt.get(line.index) || [line.index]))?.append(lineEl);
  });
  // restore the scroll — a re-render of the same content must not move the
  // reader (P18: no dislocating moves); the selected line's scrollIntoView
  // below overrides it only when the SELECTION changed (an edit-accept of
  // the same line must not yank the view back to it)
  if (savedScroll > 0 && txb.scrollHeight > savedScroll) txb.scrollTop = savedScroll;
  if (session.selLine !== null && session.selLine !== session.lastSelRendered) {
    const selected = session.txBody.querySelector(".rv-line--sel, .rv-int--sel");
    selected?.scrollIntoView({ block: "nearest" });
  }
  session.lastSelRendered = session.selLine;
  // the editor takes the cursor once it is in the document (focus() on a
  // detached element does nothing), at the end of its text
  if (session.editing !== null) {
    const input = txb.querySelector(".rv-wfi");
    input?.focus();
    input?.setSelectionRange(input.value.length, input.value.length);
  }
}

/** Confirm & Next: the last page confirms the document through the sync
 *  seam (outbox fallback), then moves on; earlier pages just advance. The
 *  confirmation is blocked while the page's orientation fix is in flight
 *  (the text would be the stale pre-fix reading). */
/** Skip — advance WITHOUT confirming, giving up on a line for now. The
 *  page, and on the last page the document, stays unconfirmed — the
 *  reviewer can come back to it. */
function skipNext(session) {
  acceptEdit(session);
  const { batch, docIndex } = session;
  const doc = batch.documents[docIndex];
  if (session.pageIndex < doc.pages.length - 1) {
    const next = nextAvailableAfter(doc, batch, session.pageIndex);
    session.pageIndex = next === -1 ? session.pageIndex + 1 : next;
    session.selLine = null;
    session.editing = null;
    session.moving = null;
    renderSurface(session.root, session);
    return;
  }
  // the last page — the next document, nothing confirmed
  openReview(session.root, batch, (docIndex + 1) % batch.documents.length);
}

/** Reject — soft-delete to the recoverable bin (AC30). The document
 *  disappears from the pending list; the rejection is stored in
 *  localStorage and survives page reload. A future 'Bin' view will
 *  list rejected documents and offer a restore button. */
function rejectDoc(session) {
  acceptEdit(session);
  if (session.remote) {
    void rejectRemoteDocument(session);
    return;
  }
  const { batch, docIndex } = session;
  const doc = batch.documents[docIndex];
  saveRejection(batch.batchId, docIndex);
  doc.status = "rejected";
  // advance to the next document still awaiting review
  const next = batch.documents.findIndex((d, i) => i > docIndex && d.status !== "confirmed" && d.status !== "rejected");
  if (next !== -1) {
    openReview(session.root, batch, next);
  } else {
    navigate(`review/${batch.batchId}`);
  }
}

function remoteReviewKey(session, doc) {
  const key = `document:${doc.document_id || session.docIndex}`;
  if (!session.reviewKeys[key]) session.reviewKeys[key] = newReviewKey();
  return { key, field: key };
}

async function queueRemoteOutcome(session, doc, outcome) {
  const { key, field } = remoteReviewKey(session, doc);
  const result = await queueDocumentReview(doc.document_id, outcome, key);
  if (result.unauthorized) {
    session.root
      ?.querySelector(".rv-pane")
      ?.replaceChildren(
        el("div", { class: "rv-note rv-note--fixing" }, "Your session expired — sign in again to queue this review."),
      );
    return null;
  }
  if (!result.ok) {
    console.error(`review: the remote ${outcome} did not queue (${result.status}): ${result.detail}`);
    session.root
      ?.querySelector(".rv-pane")
      ?.replaceChildren(
        el("div", { class: "rv-note rv-note--fixing" }, `Could not save the review — ${result.detail}. Try again.`),
      );
    return null;
  }
  delete session.reviewKeys[field];
  doc.pending = [...(doc.pending || []), { operation: result.operation, kind: "document.review", outcome }];
  return result;
}

async function settleRemoteDocument(session) {
  const { batch, docIndex } = session;
  const doc = batch.documents[docIndex];
  const result = await queueRemoteOutcome(session, doc, "confirmed");
  if (!result) return;
  doc.status = "confirmed";
  session.root
    ?.querySelector(".rv-pane")
    ?.replaceChildren(el("div", { class: "rv-note rv-note--ok" }, "Confirmed — pending until the laptop applies it."));
  const next = batch.documents.findIndex((d, i) => i > docIndex && d.status !== "confirmed" && d.status !== "rejected");
  clearTimeout(session.advanceTimer);
  if (next !== -1) {
    session.advanceTimer = setTimeout(() => openReview(session.root, batch, next), 1800);
  } else {
    session.advanceTimer = setTimeout(() => navigate(`review/${batch.batchId}`), 2200);
  }
}

async function rejectRemoteDocument(session) {
  const { batch, docIndex } = session;
  const doc = batch.documents[docIndex];
  const result = await queueRemoteOutcome(session, doc, "rejected");
  if (!result) return;
  doc.status = "rejected";
  session.root
    ?.querySelector(".rv-pane")
    ?.replaceChildren(el("div", { class: "rv-note rv-note--ok" }, "Binned — pending until the laptop applies it."));
  const next = batch.documents.findIndex((d, i) => i > docIndex && d.status !== "confirmed" && d.status !== "rejected");
  clearTimeout(session.advanceTimer);
  if (next !== -1) {
    session.advanceTimer = setTimeout(() => openReview(session.root, batch, next), 1800);
  } else {
    session.advanceTimer = setTimeout(() => navigate(`review/${batch.batchId}`), 2200);
  }
}

/** The document's pages a backend re-read is still working on. Their text is
 *  not settled: approving one archives the pre-re-read draft and takes the
 *  document out of the queue, so the approval waits for them. */
export function pagesAwaitingReRead(doc, processing) {
  return (doc?.pages || []).filter((page) => (processing || {})[page] === "transcribing");
}

async function confirmNext(session) {
  // an agreed document is not confirmed again: its archive copy IS the record
  if (session.readOnly) return skipNext(session);
  // ONE confirm at a time. The press posts a page approval per page and then
  // the document's confirmation; a second press while that runs would post
  // the whole set again.
  if (session.confirming) return;
  session.confirming = true;
  session.confirmBtn?.setAttribute("aria-busy", "true");
  if (session.confirmBtn) session.confirmBtn.disabled = true;
  try {
    await settleDocument(session);
  } finally {
    session.confirming = false;
    session.confirmBtn?.removeAttribute("aria-busy");
    refreshPointGate(session);
  }
}

async function settleDocument(session) {
  const { batch, docIndex } = session;
  const doc = batch.documents[docIndex];
  const page = doc.pages[session.pageIndex];
  const pageState = (batch.processing || {})[page];
  if (pageState === "transcribing") return;
  const isLastPage = session.pageIndex === doc.pages.length - 1;
  const waitingPoints = unplacedInDocument(doc, session.edits, session.kinds, session.points);
  if (isLastPage && waitingPoints.length) {
    // defensive: the primary is disabled while a phrase is unplaced, and the
    // gate beside it names each phrase with its own place button. An earlier
    // page's advance is never blocked — its button says "Next page", and the
    // last page catches the phrase.
    refreshPointGate(session);
    return;
  }
  const reworking = pagesAwaitingReRead(doc, batch.processing);
  if (isLastPage && reworking.length) {
    // the reviewer may have advanced past a page being re-read: approving the
    // document now would archive that page's stale text
    refreshPointGate(session);
    return;
  }
  acceptEdit(session);
  if (session.pageIndex < doc.pages.length - 1) {
    // advance to the next AVAILABLE page — a page being reworked on the
    // backend is skipped (the reviewer must get past it to the next one,
    // user)
    const next = nextAvailableAfter(doc, batch, session.pageIndex);
    session.pageIndex = next === -1 ? session.pageIndex + 1 : next;
    session.selLine = null;
    session.editing = null;
    session.moving = null;
    renderSurface(session.root, session);
    return;
  }
  if (session.remote) {
    await settleRemoteDocument(session);
    return;
  }
  const facts = session.docFacts?.[session.docIndex] || {};
  if (missingFacts(facts).length) {
    // the archive cannot hold a document without its own facts, and the app
    // never invents them: reveal the fields (a phone hides them behind the
    // selected row), put the cursor in the empty one, and say why at the gate
    session.factsBlocked = true;
    if (session.selLine !== null) {
      session.editing = null;
      session.moving = null;
      syncSelection(session, null);
      renderTx(session);
      renderRowPanel(session);
    }
    session.factsHost?.classList.add("is-failed");
    const need = missingFacts(facts);
    // the empty field takes the cursor: a missing date is the YEAR field
    const field = need.length === 1 && need[0] === "date" ? ".rv-facts__year" : ".rv-facts__title";
    session.factsHost?.querySelector(field)?.focus();
    refreshPointGate(session);
    return;
  }
  // approval is per page: a checked page never waits for its siblings. The
  // backend assembles the document's item from the approved pages and
  // catalogues it once every text page is approved.
  const base = {
    kind: "approval",
    batch_id: batch.batchId,
    // one shape, one parser on the other side
    ...factsWire(facts),
  };
  let pushed = true;
  for (const page of doc.pages) {
    const approval = {
      ...base,
      page,
      text: correctedPageText(doc, page, session.edits, session.kinds, session.points, session.regions),
    };
    if (!(await confirmDocument(approval))) pushed = false;
  }
  if (pushed && !doc.waitingPages?.length) {
    // the DOCUMENT's confirmation, not only its pages' approvals: the
    // registry's boundary records the agreed state and the facts, which is
    // what a reopened document reads back (and what stops it looking like an
    // unfilled draft). Only when EVERY page has passed the row check — the
    // surface shows a partially checked document as its ready pages alone,
    // and confirming that subset would agree a document missing a page. A
    // re-agreement supersedes the item the page set already became; the
    // server owns that id.
    const confirmation = {
      kind: "confirmation",
      batch_id: batch.batchId,
      doc_index: docIndex + 1,
      pages: [...doc.pages],
      greeting: doc.greeting ?? null,
      signoff: doc.signoff ?? null,
      status: "confirmed",
      confirmed_at: new Date().toISOString(),
      text: correctedDocumentText(doc, session.edits, session.kinds, session.points, session.regions),
      ...factsWire(facts),
    };
    if (!(await confirmDocument(confirmation))) pushed = false;
  }
  // The working copy STAYS: the corrections, kinds, placements, ticks and
  // facts are what the surface renders, and the archive's item is a copy of
  // them. The document's STATUS says it is agreed; the working copy is not
  // spent by agreeing it.
  //
  // The status is only "confirmed" when every push landed. A failed approval
  // stays in the outbox for the next attempt, and the document remains in the
  // review as unfinished — marking it done here would hide a page the archive
  // never received.
  if (pushed) doc.status = "confirmed";
  session.root
    .querySelector(".rv-pane")
    ?.replaceChildren(
      el(
        "div",
        { class: "rv-note rv-note--ok" },
        !pushed
          ? "Saved on this device — will sync when the archive's computer is reachable."
          : doc.waitingPages?.length
            ? `Page${doc.pages.length === 1 ? "" : "s"} ${doc.pages.join(", ")} approved — the document completes when ${doc.waitingPages.join(", ")} ${doc.waitingPages.length === 1 ? "is" : "are"} approved too.`
            : `Document ${docIndex + 1} of ${batch.documents.length} saved to the family archive.`,
      ),
    );
  // advance to the next document still awaiting review — the confirmed/
  // rejected ones stay in the list with their done chips, so a raw
  // index+1 can land on one and reopen it as a fresh surface
  const next = batch.documents.findIndex((d, i) => i > docIndex && d.status !== "confirmed");
  if (next !== -1) {
    setTimeout(() => openReview(session.root, batch, next), 1800);
  } else {
    setTimeout(() => navigate(`review/${batch.batchId}`), 2200);
  }
}

// -- the view's own wiring (app.js calls cleanup before each route) -----------

export function cleanup() {
  // Leaving the surface must never cost the reviewer's work. The in-app back
  // and the pagers already accept an open edit; the router's cleanup is the
  // path the BROWSER's back (and any other route change) takes, and it was
  // the one place a half-typed correction vanished. Everything else the
  // reviewer changed is persisted as it happens (edits, kinds, placements,
  // ticks, the document's facts), and cleared only by the confirmation.
  const session = surface.release();
  if (session) {
    acceptEdit(session);
    saveCurrentResumePosition(session);
  }
  // the pane's ResizeObserver and the reprocess poll are the only
  // long-lived resources — the DOM itself is discarded by the router's
  // replaceChildren
  clearInterval(session?.processingTimer);
  clearTimeout(session?.advanceTimer);
  session?.resizer?.disconnect();
}
