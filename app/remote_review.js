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

/** One batch's documents, adapted to the review surface's drafts shape.
 *  The batch resource lists every document (a before-row-check batch has
 *  waiting documents, not only claim-backed ones); the review index supplies
 *  the caller's pending overlay so a pending closed document is skipped. */
export async function loadRemoteBatch(batchId, reviewer, fetchImpl = fetchDefault) {
  const loaded = await loadRemoteReview(fetchImpl);
  if (loaded.unauthorized) return { unauthorized: true };
  const review = loaded.review || {};
  const pendingById = new Map(
    (Array.isArray(review.documents) ? review.documents : []).map((doc) => [String(doc.document_id || ""), doc]),
  );
  const resource = await fetchImpl(`/api/batches/${encodeURIComponent(batchId)}`, {
    headers: { Accept: "application/json" },
    cache: "no-cache",
  });
  if (resource.status === 401) return { unauthorized: true };
  if (!resource.ok) {
    throw new Error(await responseDetail(resource, `batch ${batchId} (${resource.status})`));
  }
  const batchResource = await resource.json();
  const summaries = (Array.isArray(batchResource.documents) ? batchResource.documents : [])
    .filter((doc) => !pendingClosed(pendingById.get(String(doc.document_id || ""))))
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
    const adapted = adaptRemoteDocument(await response.json(), batchId, reviewer);
    const pending = pendingById.get(String(summary.document_id || ""))?.pending;
    if (pending) adapted.pending = pending;
    documents.push(adapted);
  }
  const reviewBatch = (review.batches || []).find((entry) => entry.batch_id === batchId);
  return {
    batch: {
      batch_id: batchId,
      label: batchResource.label || reviewBatch?.label || batchId,
      documents,
      processing: {},
      remote: true,
    },
  };
}

/** One page of one batch, shaped like the local row screen's drafts answer. */
export async function loadRemoteRows(batchId, docIndex, pageIndex, reviewer, fetchImpl = fetchDefault) {
  const loaded = await loadRemoteReview(fetchImpl);
  if (loaded.unauthorized) return { unauthorized: true };
  const batchResponse = await fetchImpl(`/api/batches/${encodeURIComponent(batchId)}`, {
    headers: { Accept: "application/json" },
    cache: "no-cache",
  });
  if (batchResponse.status === 401) return { unauthorized: true };
  if (!batchResponse.ok)
    throw new Error(await responseDetail(batchResponse, `batch ${batchId} (${batchResponse.status})`));
  const batch = await batchResponse.json();
  const summary = [...(Array.isArray(batch.documents) ? batch.documents : [])].sort(
    (left, right) => Number(left.doc_index || 0) - Number(right.doc_index || 0),
  )[docIndex];
  const page = summary?.pages?.[pageIndex];
  if (!summary || !page) return { documents: [] };
  const pageId = String(page).startsWith(`${batchId}/`) ? String(page) : `${batchId}/${page}`;
  const pageResponse = await fetchImpl(`/api/pages/${encodeURIComponent(pageId)}`, {
    headers: { Accept: "application/json" },
    cache: "no-cache",
  });
  if (pageResponse.status === 401) return { unauthorized: true };
  if (!pageResponse.ok) throw new Error(await responseDetail(pageResponse, `page ${pageId} (${pageResponse.status})`));
  const resource = await pageResponse.json();
  const state = resource?.page && typeof resource.page === "object" ? resource.page : {};
  const reading = resource?.reading && typeof resource.reading === "object" ? resource.reading : null;
  const rows = Array.isArray(resource?.rows) ? resource.rows : [];
  const lines = reading && Array.isArray(reading.lines) ? reading.lines : [];
  const text = lines.length
    ? lines.map((line) => String(line?.text ?? "")).join("\n")
    : rows.map((row) => String(row?.text ?? "")).join("\n");
  const ticks = {};
  for (const check of Array.isArray(resource?.checks) ? resource.checks : []) {
    if (!reviewer || check?.reviewer_person_id !== reviewer) continue;
    ticks[String(check.ordinal)] = String(check.state || "checked");
  }
  const adjusted = resource?.adjustment && resource.adjustment.drawn !== undefined ? resource.adjustment.drawn : null;
  return {
    documents: [
      {
        batch_id: batchId,
        document_id: String(summary.document_id || ""),
        doc_index: Number(summary.doc_index || 0),
        title: summary.title ?? null,
        status: String(summary.status || "review"),
        pages: Array.isArray(summary.pages) ? summary.pages.map(String) : [String(page)],
        texts: { [page]: text },
        layouts: reading ? { [page]: { ...reading, page } } : {},
        layout_errors: {},
        orientations: reading
          ? { [page]: [...new Set(lines.map((line) => Number(line?.orientation ?? 0)))].sort((a, b) => a - b) }
          : {},
        row_adjustments: adjusted !== null ? { [page]: adjusted } : {},
        adjusted_rows: {},
        tints: { [page]: Array.isArray(resource?.tints) ? resource.tints : [] },
        ticks: { [page]: ticks },
        links: { [page]: Array.isArray(resource?.links) ? resource.links.map((link) => ({ ...link })) : [] },
        imageUrls: typeof resource?.image_url === "string" ? { [page]: resource.image_url } : {},
        pageRevisions: { [page]: Number(state.revision || 0) },
        checked_pages: state.ready === true ? [page] : [],
        pages_ready: state.ready === true ? [page] : [],
        ready: state.ready === true,
      },
    ],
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
  const readyNames = new Set();
  for (const entry of pagesInfo) {
    if (!entry || typeof entry !== "object") continue;
    const state = entry.page && typeof entry.page === "object" ? entry.page : {};
    const pageId = typeof state.page_id === "string" ? state.page_id : "";
    const name = pageId.startsWith(`${batchId}/`) ? pageId.slice(batchId.length + 1) : pageId;
    if (!name || names.includes(name)) continue;
    names.push(name);
    if (state.ready === true) readyNames.add(name);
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

async function queuePageWrite(pageId, action, body, revision, key, fetchImpl) {
  const response = await fetchImpl(`/api/pages/${encodeURIComponent(pageId)}/${action}`, {
    method: "PUT",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      "Idempotency-Key": key,
      "If-Match": `"${revision}"`,
    },
    body: JSON.stringify(body),
  });
  if (response.status === 401) return { unauthorized: true };
  if (!response.ok) {
    return {
      ok: false,
      status: response.status,
      detail: await responseDetail(response, `the page did not save (${response.status})`),
    };
  }
  const payload = await response.json();
  return { ok: true, operation: payload.operation, status: payload.status || "pending", body: payload };
}

/** Queue the reviewer's drawn row lines on one remote page. */
export async function queuePageCorrection(pageId, lines, revision, key, fetchImpl = fetchDefault) {
  return queuePageWrite(pageId, "correction", { lines }, revision, key, fetchImpl);
}

/** Queue one remote page rotation (the desired cumulative degrees). */
export async function queuePageRotation(pageId, rotation, revision, key, fetchImpl = fetchDefault) {
  return queuePageWrite(pageId, "rotation", { rotation }, revision, key, fetchImpl);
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

/** The remote review's identify read/write adapters.
 *
 * The remote branch reads the item's identification resource and queues each
 * decision through the Worker's ref resource. The LAN branch keeps its local
 * `/api/identify/...` endpoints; remote never calls them.
 */
export async function loadRemoteIdentify(itemId, { identified = false } = {}, fetchImpl = fetchDefault) {
  if (!identified) {
    const requested = await fetchImpl(`/api/items/${encodeURIComponent(itemId)}/identify-requests`, {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "Idempotency-Key": newReviewKey(),
      },
      body: "{}",
    });
    if (requested.status === 401) return { unauthorized: true };
    if (!requested.ok) {
      return { error: await responseDetail(requested, `identify (${requested.status})`) };
    }
  }
  const response = await fetchImpl(`/api/items/${encodeURIComponent(itemId)}/identification`, {
    headers: { Accept: "application/json" },
    cache: "no-cache",
  });
  if (response.status === 401) return { unauthorized: true };
  if (response.status === 404) return { notFound: true };
  if (!response.ok) {
    return { error: await responseDetail(response, `identify (${response.status})`) };
  }
  return { answer: await response.json() };
}

/** Queue one identification decision on the remote item ref resource. */
export async function queueRemoteIdentityDecision(itemId, refId, decision, basis, key, fetchImpl = fetchDefault) {
  const body = basis === null || basis === undefined ? { decision } : { decision, basis };
  const response = await fetchImpl(`/api/items/${encodeURIComponent(itemId)}/refs/${encodeURIComponent(refId)}`, {
    method: "PATCH",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      "Idempotency-Key": key,
    },
    body: JSON.stringify(body),
  });
  if (response.status === 401) return { unauthorized: true };
  if (!response.ok) {
    return {
      ok: false,
      status: response.status,
      detail: await responseDetail(response, `the decision did not save (${response.status})`),
    };
  }
  const payload = await response.json();
  return { ok: true, operation: payload.operation, status: payload.status || "pending", body: payload };
}

/** Start (or continue) the import-review walk and return its recorded lines. */
export async function startRemoteReview(sessionId, fetchImpl = fetchDefault) {
  const response = await fetchImpl(`/api/review-sessions/${encodeURIComponent(sessionId)}/start`, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: "{}",
  });
  if (!response.ok) {
    throw new Error(await responseDetail(response, `start (${response.status})`));
  }
  return await response.json();
}

/** Record one app-rendered review line (the opening or a claim) in the D1 log. */
export async function recordRemoteReviewMessage(sessionId, role, text, fetchImpl = fetchDefault) {
  const response = await fetchImpl(`/api/review-sessions/${encodeURIComponent(sessionId)}/messages`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      "Idempotency-Key": newReviewKey(),
    },
    body: JSON.stringify({ role, text, kind: "import-review", subject_kind: "batch" }),
  });
  if (!response.ok) {
    throw new Error(await responseDetail(response, `record message (${response.status})`));
  }
  return await response.json();
}

/** Run the free-text review turn against the Worker's published facts. */
export async function checkRemoteReviewText(sessionId, personId, text, fetchImpl = fetchDefault) {
  const response = await fetchImpl(`/api/review-sessions/${encodeURIComponent(sessionId)}/messages`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      "Idempotency-Key": newReviewKey(),
    },
    body: JSON.stringify({ person_id: personId, text, kind: "import-review", subject_kind: "batch" }),
  });
  if (!response.ok) return null;
  const body = await response.json();
  return { ...body, message: body.reply ?? body.message ?? "" };
}

/** Queue one import-review decision and return the projected person/receipt/pending count. */
export async function decideRemoteReview(sessionId, personId, decision, basis, fetchImpl = fetchDefault) {
  const body =
    basis === null || basis === undefined
      ? { person_id: personId, decision }
      : { person_id: personId, decision, basis };
  const response = await fetchImpl(`/api/review-sessions/${encodeURIComponent(sessionId)}/decisions`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      "Idempotency-Key": newReviewKey(),
    },
    body: JSON.stringify(body),
  });
  if (!response.ok) return null;
  return await response.json();
}

export { newReviewKey };
