/**
 * The remote review's data adapter and outbox writes.
 *
 * The static app's review route reads the release through the Worker's
 * resources: `/api/review` lists the open claims and their documents, and
 * `/api/documents/{id}` carries one open document's pages, rows and claims.
 * The review view still renders the same drafts shape the LAN route serves,
 * so the adapter owns the wire translation and the command requests.
 */

async function responseDetail(response, fallback) {
  try {
    const body = await response.json();
    return String(body.detail || body.title || body.error || "") || fallback;
  } catch {
    return fallback;
  }
}

function fetchDefault(url, init) {
  return fetch(url, init);
}

/** The open claims and their document strip, with the caller's pending overlay. */
export async function loadRemoteReview(fetchImpl = fetchDefault) {
  const response = await fetchImpl("/api/review", {
    headers: { Accept: "application/json" },
    cache: "no-cache",
  });
  if (response.status === 401) return { unauthorized: true };
  if (!response.ok) {
    throw new Error(await responseDetail(response, `review (${response.status})`));
  }
  return { review: await response.json() };
}

/** The open documents of one batch, adapted to the review surface's drafts shape. */
export async function loadRemoteBatch(batchId, reviewer, fetchImpl = fetchDefault) {
  const loaded = await loadRemoteReview(fetchImpl);
  if (loaded.unauthorized) return { unauthorized: true };
  const review = loaded.review;
  const summaries = (review.documents || [])
    .filter((doc) => doc.batch_id === batchId && !pendingClosed(doc))
    .sort((left, right) => Number(left.doc_index || 0) - Number(right.doc_index || 0));
  const documents = [];
  for (const summary of summaries) {
    const response = await fetchImpl(`/api/documents/${encodeURIComponent(summary.document_id)}`, {
      headers: { Accept: "application/json" },
      cache: "no-cache",
    });
    if (response.status === 401) return { unauthorized: true };
    if (!response.ok) {
      throw new Error(await responseDetail(response, `document ${summary.document_id} (${response.status})`));
    }
    documents.push(adaptRemoteDocument(await response.json(), batchId, reviewer));
  }
  const batch = (review.batches || []).find((entry) => entry.batch_id === batchId);
  return {
    batch: {
      batch_id: batchId,
      label: batch?.label || batchId,
      documents,
      processing: {},
      remote: true,
    },
  };
}

/** One open document resource -> the drafts record the review view renders. */
export function adaptRemoteDocument(resource, batchId, reviewer) {
  const document = resource?.document || {};
  const pagesInfo = Array.isArray(resource?.pages) ? resource.pages : [];
  const names = [];
  const texts = {};
  const layouts = {};
  const orientations = {};
  const row_adjustments = {};
  const tints = {};
  const ticks = {};
  const links = {};
  const imageUrls = {};
  const readyStatuses = new Set(["rows_adjusted", "transcripts_proposed"]);
  const readyNames = new Set();
  for (const entry of pagesInfo) {
    if (!entry || typeof entry !== "object") continue;
    const state = entry.page && typeof entry.page === "object" ? entry.page : {};
    const pageId = typeof state.page_id === "string" ? state.page_id : "";
    const name = pageId.startsWith(`${batchId}/`) ? pageId.slice(batchId.length + 1) : pageId;
    if (!name || names.includes(name)) continue;
    names.push(name);
    const status = typeof state.status === "string" ? state.status : "";
    if (!status || readyStatuses.has(status)) readyNames.add(name);
    const reading = entry.reading && typeof entry.reading === "object" ? entry.reading : null;
    const rows = Array.isArray(entry.rows) ? entry.rows : [];
    const lines = reading && Array.isArray(reading.lines) ? reading.lines : [];
    texts[name] = lines.length
      ? lines.map((line) => String(line?.text ?? "")).join("\n")
      : rows.map((row) => String(row?.text ?? "")).join("\n");
    if (reading) {
      layouts[name] = { ...reading, page: name };
      orientations[name] = [...new Set(lines.map((line) => Number(line?.orientation ?? 0)))].sort(
        (left, right) => left - right,
      );
    }
    if (entry.adjustment && entry.adjustment.drawn !== undefined) {
      row_adjustments[name] = entry.adjustment.drawn;
    }
    ticks[name] = {};
    for (const check of Array.isArray(entry.checks) ? entry.checks : []) {
      if (!reviewer || check?.reviewer_person_id !== reviewer) continue;
      ticks[name][String(check.ordinal)] = String(check.state || "checked");
    }
    links[name] = Array.isArray(entry.links) ? entry.links.map((link) => ({ ...link })) : [];
    if (typeof entry.image_url === "string") imageUrls[name] = entry.image_url;
  }
  const pages = names.filter((name) => texts[name] !== undefined);
  const pagesReady = pages.filter((name) => readyNames.has(name));
  const pending = Array.isArray(document.pending) ? document.pending : [];
  return {
    batch_id: batchId,
    document_id: String(document.document_id || ""),
    doc_index: Number(document.doc_index || 0),
    title: document.title ?? null,
    greeting: document.greeting ?? null,
    signoff: document.signoff ?? null,
    date: document.date ?? "",
    date_precision: document.date_precision ?? "",
    status: resource?.open_claim ? "review" : String(document.status || "review"),
    pages,
    texts,
    layouts,
    layout_errors: {},
    orientations,
    row_adjustments,
    adjusted_rows: {},
    tints,
    ticks,
    links,
    pages_ready: pagesReady,
    ready: pages.length > 0 && pagesReady.length === pages.length,
    imageUrls,
    pending,
    open_claim: resource?.open_claim ?? null,
  };
}

/** Whether a document's pending command awaits the laptop's apply. */
export function pendingClosed(document) {
  const entries = Array.isArray(document?.pending) ? document.pending : [];
  return entries.some((entry) => entry?.kind === "document.reopen" || entry?.kind === "document.review");
}

/** The pending state's plain-language line for a review card. */
export function pendingLabel(document) {
  const entries = Array.isArray(document?.pending) ? document.pending : [];
  for (const entry of entries) {
    if (entry?.kind === "document.reopen") {
      return "Reopen pending — the review text arrives when the laptop is on.";
    }
    if (entry?.kind === "document.review" && entry?.outcome === "confirmed") {
      return "Confirmed — waiting for the laptop to apply it.";
    }
    if (entry?.kind === "document.review" && entry?.outcome === "rejected") {
      return "Rejected — waiting for the laptop to apply it.";
    }
    if (entry?.kind === "document.review" && entry?.outcome === "deferred") {
      return "Deferred — waiting for the laptop to apply it.";
    }
  }
  return "";
}

function newReviewKey() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `review-${Math.random().toString(16).slice(2)}-${Math.random().toString(16).slice(2)}`;
}

async function queueDocumentCommand(documentId, method, body, key, fetchImpl) {
  const headers = { Accept: "application/json", "Idempotency-Key": key };
  const init = { method, headers };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const response = await fetchImpl(`/api/documents/${encodeURIComponent(documentId)}/review`, init);
  if (response.status === 401) return { unauthorized: true };
  if (!response.ok) {
    return {
      ok: false,
      status: response.status,
      detail: await responseDetail(response, `the review did not save (${response.status})`),
    };
  }
  const payload = await response.json();
  return { ok: true, operation: payload.operation, status: payload.status || "pending", body: payload };
}

/** Queue one document review outcome; the caller keeps the key for a retry. */
export async function queueDocumentReview(documentId, outcome, key, fetchImpl = fetchDefault) {
  return queueDocumentCommand(documentId, "PUT", { outcome }, key, fetchImpl);
}

/** Queue a reopen for a confirmed or rejected document. */
export async function queueDocumentReopen(documentId, key, fetchImpl = fetchDefault) {
  return queueDocumentCommand(documentId, "DELETE", undefined, key, fetchImpl);
}

/** Queue one remote re-read of a page's corrected rows; the caller keeps the key for a retry. */
export async function queuePageReread(pageId, lines, revision, key, fetchImpl = fetchDefault) {
  const response = await fetchImpl(`/api/pages/${encodeURIComponent(pageId)}/reread-requests`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      "Idempotency-Key": key,
      "If-Match": `"${revision}"`,
    },
    body: JSON.stringify({ lines }),
  });
  if (response.status === 401) return { unauthorized: true };
  if (!response.ok) {
    return {
      ok: false,
      status: response.status,
      detail: await responseDetail(response, `the re-read did not queue (${response.status})`),
    };
  }
  const payload = await response.json();
  return { ok: true, operation: payload.operation, status: payload.status || "pending", body: payload };
}

export { newReviewKey };
