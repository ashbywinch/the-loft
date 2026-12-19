/**
 * Data access — loads the published projection (app/data/*.json) once.
 * The archive itself lives elsewhere (TECH-SPEC §3–5); this is the projection.
 */

let state = null;

function dataUrl(name) {
  return `${state?.dataBase ?? "data/"}${name}`;
}

async function fetchJson(url) {
  // revalidate every load — the projection regenerates, so a cached copy
  // goes stale between loads
  const res = await fetch(url, { cache: "no-cache" });
  if (!res.ok) {
    throw new Error(`loadData: ${url} -> ${res.status}`);
  }
  return res.json();
}

async function fetchOptionalJson(url, fallback) {
  try {
    return await fetchJson(url);
  } catch (error) {
    if (String(error.message).includes("-> 404")) return fallback;
    throw error;
  }
}

async function problemDetail(response, fallback) {
  let detail = "";
  try {
    const body = await response.json();
    detail = String(body.detail || body.error || "");
  } catch {
    // a non-JSON failure still falls back to the status line
  }
  return detail || fallback;
}

async function fetchCollection(path) {
  const items = [];
  let relationships = null;
  let cursor = null;
  do {
    const query = `limit=500${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`;
    const page = await fetchJson(`${path}?${query}`);
    items.push(...(Array.isArray(page.items) ? page.items : []));
    if (Array.isArray(page.relationships)) relationships = page.relationships;
    cursor = typeof page.next === "string" && page.next ? page.next : null;
  } while (cursor);
  return { items, relationships };
}

async function loadRemoteRelease() {
  const meRes = await fetch("/api/auth/me", { cache: "no-cache", headers: { Accept: "application/json" } });
  if (meRes.status === 404 || meRes.status === 410) return { noApi: true };
  if (!meRes.ok) {
    throw new Error(await problemDetail(meRes, `loadData: /api/auth/me -> ${meRes.status}`));
  }
  const me = await meRes.json();
  if (!me.authenticated) return { signedIn: false };
  const releaseRes = await fetch("/api/release", { cache: "no-cache", headers: { Accept: "application/json" } });
  if (!releaseRes.ok) {
    throw new Error(await problemDetail(releaseRes, `loadData: /api/release -> ${releaseRes.status}`));
  }
  const release = await releaseRes.json();
  const [itemPage, peoplePage, placesPage, themesPage, importsRes] = await Promise.all([
    fetchCollection("/api/items"),
    fetchCollection("/api/people"),
    fetchCollection("/api/places"),
    fetchCollection("/api/themes"),
    fetch("/api/release/imports.json", { cache: "no-cache", headers: { Accept: "application/json" } }),
  ]);
  const imports = importsRes.ok ? ((await importsRes.json()).imports ?? []) : [];
  const items = itemPage.items;
  const transcripts = {};
  for (const item of items) {
    if (item && typeof item.transcription === "string") transcripts[item.id] = item.transcription;
  }
  state = {
    items,
    people: peoplePage.items,
    places: placesPage.items,
    themes: themesPage.items,
    relationships: peoplePage.relationships ?? [],
    imports,
    transcripts,
    continuity: release.continuity ?? null,
    byId: new Map(items.map((item) => [item.id, item])),
    me,
    remote: true,
  };
  return { signedIn: true, state };
}

export async function loadData() {
  if (state) return state;
  // The file-based fallback (a static host with no API) reads every file,
  // transcriptions included; the server boot uses `loadBootstrap` instead.
  const [index, people, places, themes, transcripts, imports, continuity] = await Promise.all([
    fetchJson("data/index.json"),
    fetchJson("data/people.json"),
    fetchJson("data/places.json"),
    fetchJson("data/themes.json"),
    fetchJson("data/transcripts.json"),
    fetchJson("data/imports.json"),
    loadContinuity(),
  ]);
  state = {
    items: index.items,
    people: people.people,
    places: places.places,
    themes: themes.themes,
    relationships: people.relationships ?? [],
    imports: imports.imports ?? [],
    transcripts,
    continuity,
    byId: new Map(index.items.map((item) => [item.id, item])),
  };
  return state;
}

/** The app's one boot read: identity + projection in one request. */
export async function loadBootstrap() {
  const res = await fetch("/api/bootstrap", { headers: { Accept: "application/json" } });
  if (res.status === 404 || res.status === 410) return loadRemoteRelease();
  if (res.status === 401) return { signedIn: false };
  // signed in, but not on the family list: the app says so plainly instead of
  // reporting a failed load (the private layer is the household's). Both facts
  // are true — the session exists, and it is not family — and boot reads the
  // pair in that order.
  if (res.status === 403) return { signedIn: true, notAMember: true };
  if (!res.ok) {
    // Surface the operator's remedy, not an internal status code.
    throw new Error(await problemDetail(res, `bootstrap -> ${res.status}`));
  }
  const payload = await res.json();
  const items = payload.index?.items ?? [];
  state = {
    items,
    people: payload.people?.people ?? [],
    places: payload.places?.places ?? [],
    themes: payload.themes?.themes ?? [],
    relationships: payload.people?.relationships ?? [],
    imports: payload.imports?.imports ?? [],
    transcripts: {},
    continuity: payload.continuity ?? null,
    byId: new Map(items.map((item) => [item.id, item])),
    me: payload.me?.authenticated ? payload.me : null,
    dataBase: typeof payload.data_base === "string" && payload.data_base ? payload.data_base : "data/",
  };
  return { signedIn: Boolean(payload.me?.authenticated), state };
}

/** The letter texts — one copy, fetched only by the Item/Search/Identify
 *  routes. The home, timeline and cast never pay for it. */
export async function loadTranscripts() {
  if (state?.remote) return state.transcripts ?? {};
  return fetchJson(dataUrl("transcripts.json"));
}

/** The published search index — the documents the app searches, derived from
 *  the database by publish. Missing means an older projection; the Search view
 *  keeps its in-memory matcher as the fallback. */
export async function loadSearch() {
  if (state?.remote) {
    const { items } = await fetchCollection("/api/search");
    return { documents: items };
  }
  return fetchOptionalJson(dataUrl("search.json"), null);
}

/** The last verified export, for the static app. Missing means an older
 *  projection; the banner simply does not render. */
export async function loadContinuity() {
  if (state?.remote) return state.continuity ?? null;
  return fetchOptionalJson(dataUrl("continuity.json"), null);
}

export function assetUrl(itemId, file) {
  const item = state?.byId?.get(itemId);
  const asset = (item?.assets ?? []).find((entry) => entry.file === file);
  if (asset?.url) return asset.url;
  return `data/assets/${itemId}/${file}`;
}

export function typeLabel(type) {
  // story = testimonies and interview answers — a first-class artifact type
  // (PRD §19.5); it displays as a Memory so it never reads as a scanned
  // document. The DATA type stays "story".
  return { letter: "Letter", photo: "Photo", object: "Object", document: "Document", story: "Memory" }[type] ?? type;
}

/** A draft is for the person who claimed it — never an archival reader:
 *  the owner is the logged-in person once logins exist;
 *  until then, the person who said they were writing it. The archival views
 *  read through ``catalogued()``; only the drafts surface reads ``drafts()``.
 *  This is the one seam — a view that filters statuses itself is a finding. */
export function catalogued(items) {
  return items.filter((item) => item.status !== "draft");
}

/** What a reader meets on the discovery surfaces — catalogued minus
 *  clarification fragments, reflections and evidence records. None of them
 *  are family happenings: a fragment attests identity, a reflection is
 *  perspective, an evidence record (a web capture, a directory page) is
 *  found material ABOUT the family — each renders only on the pages it
 *  attests. */
export function published(items) {
  return catalogued(items).filter((item) => !item.clarification && !item.reflection && !item.evidence);
}

export function drafts(items) {
  return items.filter((it) => it.status === "draft");
}

/** The import's unconfirmed people — a pending review, never family until
 *  confirmed (user: proposed people are an unfinished import). */
export function proposedPeople(state) {
  return (state.people ?? []).filter((p) => p.status === "proposed");
}

/** The unfinished document import sessions — the front page shows these,
 *  never the pending people list itself (user). */
export function pendingImports(state) {
  return (state.imports ?? []).filter((s) => s.status === "pending");
}

/** The portal's rows item: how many pages of the batches wait on the row
 *  check (`/api/sync/batches` carries the page names, not a count). */
export function pagesToCheck(batches) {
  return (batches ?? []).reduce(
    (count, batch) => count + (batch.status === "confirmed" ? 0 : (batch.pages_pending ?? []).length),
    0,
  );
}

/** The portal's transcripts item: the documents still awaiting the review
 *  gate — a boundary not yet confirmed, in a batch not yet confirmed. */
export function documentsToReview(batches) {
  // the transcription review is the stage AFTER the row check: a batch's
  // `documents_ready` lists the documents whose pages are all checked, and
  // `documents_partial` the ones part-checked — their checked pages are
  // already reviewable, so both are review work (docs/PLAN/row-correction-rule.md;
  // a strip-era batch has none — its pages were never read as rows)
  return (batches ?? [])
    .filter((batch) => batch.status !== "confirmed")
    .reduce((count, batch) => count + (batch.documents_ready ?? []).length + (batch.documents_partial ?? []).length, 0);
}

/** The documents whose people and places still wait on the family (stage 8):
 *  a document with a transcription that the identification pass has not read,
 *  or that has a mention still proposed. The review hub lists them; the
 *  front page only counts them behind its single review door. */
export function documentsToIdentify(state) {
  return (state.items ?? []).filter((item) => {
    const hasText = item.has_transcription ?? Boolean((item.transcription || "").trim());
    if (item.type !== "document" || !hasText) return false;
    const refs = [...(item.people ?? []), ...(item.places ?? [])];
    return !item.identified || refs.some((ref) => ref.status === "proposed");
  });
}

/** The signed-in identity — state.me comes from /api/auth/me at boot (the
 *  capture server mints it from a verified Google account; the static host
 *  has no API, so me is null and the archive stays browsable). The narrator
 *  IS this identity — the localStorage name claim is gone (user: implement
 *  google auth, get rid of the hackery). */
/** Whether a record is shown as estimated: the old estimated status or the
 *  new confirmed-with-recollection rendering (`estimated: true`). */
export function isEstimated(record) {
  return Boolean(record && (record.estimated === true || record.status === "estimated"));
}

/** The estimated display — the record's basis in the family's own words. */
export function estimationNote(record) {
  const basis = record?.basis;
  if (!basis) return "Estimated.";
  const by = basis.by || "the reviewer";
  const when = basis.when ? `, ${basis.when}` : "";
  const text = basis.text ? `: "${basis.text}"` : "";
  return `Estimated — from ${by}'s recollection${when}${text}.`;
}

export function me(state) {
  return state.me ?? null;
}

/** The signed-in narrator's person record, or null. */
export function mePerson(state) {
  const mine = me(state);
  if (!mine?.person) return null;
  return state.people.find((p) => p.id === mine.person) ?? null;
}

/** Is this draft the signed-in narrator's? The server mints told_by from
 *  the verified session — the client never claims a name. */
export function isMine(draft, state) {
  const mine = me(state);
  if (!mine?.person) return false;
  return draft.told_by === mine.person;
}

/** Whether an asset file is a page image the app can render. A PDF is a
 *  source document, not an image — the viewer links it instead. */
export function isImageAsset(file) {
  return /\.(jpe?g|png|webp|gif|svg)$/i.test(String(file ?? ""));
}
