/** The Worker read API: published-release resources, conditional reads and the caller's pending overlay. */

import { Account } from "./account";
import { CommandStore, PendingCommand } from "./command_store";
import { WorkerConfig } from "./config";
import { base64UrlDecode, base64UrlEncode, sha256Hex } from "./encoding";
import { jsonResponse, problemResponse } from "./http";
import { IdentificationView } from "./identify/identification_view";
import { Logger } from "./logger";
import { PublishedRelease, ReleaseStore } from "./release_store";
import { PageSize, RowAdjustments, Rows, Word } from "./rows";
import { ImportReviewView } from "./review/import_review_view";

type JsonObject = Record<string, unknown>;

const DOCUMENT_REVIEW_OUTCOMES = new Set(["confirmed", "rejected", "deferred"]);

interface SessionRow {
  session_id: string;
  kind: string;
  subject_kind: string;
  subject_id: string | null;
  actor_account_id: string;
  status: string;
  created_at: string;
  updated_at: string;
}

interface MessageRow {
  ordinal: number;
  request_key: string | null;
  role: string;
  actor_account_id: string | null;
  text: string;
  created_at: string;
}

function isJsonObject(value: unknown): value is JsonObject {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function asObject(value: unknown): JsonObject {
  return isJsonObject(value) ? value : {};
}

function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function asObjects(value: unknown): JsonObject[] {
  return asArray(value).filter(isJsonObject);
}

function decodeSegment(encoded: string): string | null {
  try {
    const value = decodeURIComponent(encoded);
    return value && !value.includes("\0") ? value : null;
  } catch {
    return null;
  }
}

function encodeCursor(offset: number): string {
  return base64UrlEncode(new TextEncoder().encode(JSON.stringify({ offset })));
}

function hsvRgb(hue: number, saturation: number, value: number): [number, number, number] {
  const h = ((hue % 1) + 1) % 1;
  const sector = h * 6;
  const index = Math.floor(sector);
  const fraction = sector - index;
  const p = value * (1 - saturation);
  const q = value * (1 - saturation * fraction);
  const t = value * (1 - saturation * (1 - fraction));
  const table: Array<[number, number, number]> = [
    [value, t, p],
    [q, value, p],
    [p, value, t],
    [p, q, value],
    [t, p, value],
    [value, p, q],
  ];
  return table[index % 6];
}

function pageTints(readingRaw: unknown, drawnRaw: unknown): Array<Record<string, unknown>> {
  if (!isJsonObject(readingRaw)) return [];
  const rawWords = readingRaw.words;
  if (!Array.isArray(rawWords) || rawWords.length === 0) return [];
  try {
    const pageSize = PageSize.fromDict(readingRaw);
    const words = rawWords.map((record) => Word.fromDict(record));
    const lines = Array.isArray(drawnRaw)
      ? drawnRaw
      : isJsonObject(drawnRaw) && Array.isArray(drawnRaw.lines)
        ? drawnRaw.lines
        : [];
    const rows = Rows.fromWords(words, pageSize).adjust(new RowAdjustments(lines));
    return rows.map((row, index) => {
      const [r, g, b] = hsvRgb((index * 0.618) % 1.0, 0.62, 0.95);
      return {
        colour: [Math.trunc(r * 255), Math.trunc(g * 255), Math.trunc(b * 255), 55],
        rects: row.tintRects().map((rect) => rect.toDict()),
      };
    });
  } catch {
    return [];
  }
}

export class ReadApi {
  constructor(
    private readonly config: WorkerConfig,
    private readonly releases: ReleaseStore,
    private readonly commands: CommandStore,
    private readonly logger: Logger,
  ) {}

  async handle(request: Request, url: URL, account: Account): Promise<Response | null> {
    try {
      return await this.route(request, url, account);
    } catch (error) {
      this.logger.error(`read model: ${String(error)}`);
      return problemResponse(502, "Bad Gateway", "the read model could not be served");
    }
  }

  private async route(request: Request, url: URL, account: Account): Promise<Response | null> {
    const path = url.pathname;
    if (path === "/api/release") {
      return this.releaseMetadata(request);
    }
    if (path.startsWith("/api/release/")) {
      return this.releaseFile(request, path.slice("/api/release/".length));
    }
    if (path === "/api/review") {
      return this.reviewResource(request, account);
    }
    if (path === "/api/me") {
      return this.me(account);
    }
    if (path.startsWith("/api/operations/")) {
      return this.operation(account, path.slice("/api/operations/".length));
    }
    const sessionMatch = /^\/api\/review-sessions\/([^/]+)(\/messages)?$/.exec(path);
    if (sessionMatch) {
      return this.reviewSession(url, sessionMatch[1], Boolean(sessionMatch[2]));
    }
    if (path === "/api/search") {
      return this.search(request, url);
    }
    if (path === "/api/items") {
      return this.itemsCollection(request, url, account);
    }
    const identification = /^\/api\/items\/([^/]+)\/identification$/.exec(path);
    if (identification) {
      return this.identificationResource(request, identification[1], account);
    }
    if (path.startsWith("/api/items/")) {
      return this.itemResource(request, path.slice("/api/items/".length), account);
    }
    if (path === "/api/people") {
      return this.peopleCollection(request, url, account);
    }
    if (path.startsWith("/api/people/")) {
      return this.peopleResource(request, path.slice("/api/people/".length), account);
    }
    if (path === "/api/places") {
      return this.identityCollection(request, url, "places.json", "places");
    }
    if (path.startsWith("/api/places/")) {
      return this.identityResource(request, "places.json", "places", path.slice("/api/places/".length));
    }
    if (path === "/api/themes") {
      return this.identityCollection(request, url, "themes.json", "themes");
    }
    if (path.startsWith("/api/themes/")) {
      return this.identityResource(request, "themes.json", "themes", path.slice("/api/themes/".length));
    }
    if (path === "/api/imports") {
      return this.importsCollection(request, account);
    }
    if (path.startsWith("/api/imports/")) {
      return this.importsResource(request, path.slice("/api/imports/".length), account);
    }
    if (path === "/api/batches") {
      return this.batchesCollection(request, url);
    }
    if (path.startsWith("/api/batches/")) {
      return this.batchResource(request, path.slice("/api/batches/".length));
    }
    if (path.startsWith("/api/documents/")) {
      return this.documentResource(request, path.slice("/api/documents/".length), account);
    }
    if (path.startsWith("/api/pages/")) {
      return this.pageResource(request, path.slice("/api/pages/".length), account);
    }
    return null;
  }

  private async currentRelease(): Promise<PublishedRelease | Response> {
    let release: PublishedRelease | null;
    try {
      release = await this.releases.current();
    } catch (error) {
      this.logger.error(`read model: ${String(error)}`);
      return problemResponse(502, "Bad Gateway", "the read-model release could not be read");
    }
    if (!release) {
      return problemResponse(404, "Not Found", "no read-model release has been published");
    }
    return release;
  }

  private async readJson<T>(release: PublishedRelease, path: string): Promise<T | null> {
    const body = await release.read(path);
    if (body === null) {
      return null;
    }
    return JSON.parse(body) as T;
  }

  private releaseMeta(release: PublishedRelease): JsonObject {
    return {
      release: release.manifest.release,
      seq: release.manifest.seq,
      published_at: release.manifest.published_at,
    };
  }

  private etagMatches(header: string | null, etag: string): boolean {
    if (!header) {
      return false;
    }
    return header.split(",").some((raw) => {
      const tag = raw.trim();
      const normalized = tag.startsWith("W/") ? tag.slice(2) : tag;
      return normalized === "*" || normalized === etag;
    });
  }

  private async cachedJson(
    request: Request,
    release: PublishedRelease,
    payload: unknown,
    extraHeaders: Record<string, string> = {},
  ): Promise<Response> {
    const body = JSON.stringify(payload);
    const etag = `"${release.manifest.seq}-${(await sha256Hex(body)).slice(0, 32)}"`;
    const headers = new Headers();
    headers.set("Content-Type", "application/json; charset=utf-8");
    headers.set("Cache-Control", "private, no-cache");
    headers.set("ETag", etag);
    headers.set("X-Published-At", release.manifest.published_at);
    for (const [name, value] of Object.entries(extraHeaders)) {
      headers.set(name, value);
    }
    if (this.etagMatches(request.headers.get("If-None-Match"), etag)) {
      return new Response(null, { status: 304, headers });
    }
    return new Response(body, { status: 200, headers });
  }

  private noStoreJson(payload: unknown): Response {
    const headers = new Headers();
    headers.set("Cache-Control", "no-store");
    return jsonResponse(payload, 200, headers);
  }

  private paginate<T>(items: T[], url: URL): { page: T[]; next: string | null; total: number } | Response {
    const rawLimit = url.searchParams.get("limit");
    let limit = 50;
    if (rawLimit !== null) {
      if (!/^\d+$/.test(rawLimit) || Number(rawLimit) < 1) {
        return problemResponse(400, "Bad Request", "limit must be a positive integer");
      }
      limit = Math.min(Number(rawLimit), 500);
    }
    let offset = 0;
    const cursor = url.searchParams.get("cursor");
    if (cursor) {
      try {
        const parsed: unknown = JSON.parse(new TextDecoder().decode(base64UrlDecode(cursor)));
        if (!isJsonObject(parsed) || typeof parsed.offset !== "number" || !Number.isInteger(parsed.offset)) {
          return problemResponse(400, "Bad Request", "invalid cursor");
        }
        if (parsed.offset < 0) {
          return problemResponse(400, "Bad Request", "invalid cursor");
        }
        offset = parsed.offset;
      } catch {
        return problemResponse(400, "Bad Request", "invalid cursor");
      }
    }
    const page = items.slice(offset, offset + limit);
    const next = offset + limit < items.length ? encodeCursor(offset + limit) : null;
    return { page, next, total: items.length };
  }

  private collectionBody(
    release: PublishedRelease,
    paged: { page: unknown[]; next: string | null; total: number },
    extra: JsonObject = {},
  ): JsonObject {
    return { ...this.releaseMeta(release), ...extra, items: paged.page, next: paged.next, total: paged.total };
  }

  private async releaseMetadata(request: Request): Promise<Response> {
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const continuity = await this.readJson<unknown>(release, "continuity.json");
    return this.cachedJson(request, release, {
      release: release.manifest.release,
      seq: release.manifest.seq,
      published_at: release.manifest.published_at,
      manifest_url: "/api/release/manifest.json",
      continuity: continuity ?? null,
    });
  }

  private async releaseFile(request: Request, encodedPath: string): Promise<Response> {
    let path: string;
    try {
      path = decodeURIComponent(encodedPath);
    } catch {
      return problemResponse(400, "Bad Request", "invalid release path");
    }
    if (
      !path ||
      path.startsWith("/") ||
      path.includes("\\") ||
      path.split("/").some((segment) => !segment || segment === "." || segment === "..")
    ) {
      return problemResponse(400, "Bad Request", "invalid release path");
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const body = await release.read(path);
    if (body === null) {
      return problemResponse(404, "Not Found", "no such release file");
    }
    const etag = `"${release.manifest.seq}-${(await sha256Hex(body)).slice(0, 32)}"`;
    const headers = new Headers();
    headers.set("Content-Type", "application/json; charset=utf-8");
    headers.set("Cache-Control", "private, no-cache");
    headers.set("X-Published-At", release.manifest.published_at);
    headers.set("ETag", etag);
    if (this.etagMatches(request.headers.get("If-None-Match"), etag)) {
      return new Response(null, { status: 304, headers });
    }
    return new Response(body, { status: 200, headers });
  }

  private me(account: Account): Response {
    return this.noStoreJson({
      authenticated: true,
      email: account.email,
      name: account.email.split("@", 1)[0],
      picture: "",
      person: account.person_id,
      role: account.role,
      is_family: true,
    });
  }

  private async operation(account: Account, encodedId: string): Promise<Response> {
    const commandId = decodeSegment(encodedId);
    if (!commandId) {
      return problemResponse(400, "Bad Request", "invalid operation id");
    }
    const record = await this.commands.operation(account.account_id, commandId);
    if (!record) {
      return problemResponse(404, "Not Found", "no such operation");
    }
    return this.noStoreJson({
      operation: record.command_id,
      status: record.outcome,
      reason: record.reason,
      received_at: record.received_at,
      applied_at: record.applied_at,
    });
  }

  private async reviewSession(url: URL, encodedId: string, messagesOnly: boolean): Promise<Response> {
    const sessionId = decodeSegment(encodedId);
    if (!sessionId) {
      return problemResponse(400, "Bad Request", "invalid review session id");
    }
    const session = await this.config.db
      .prepare(
        "SELECT session_id, kind, subject_kind, subject_id, actor_account_id, status, created_at, updated_at " +
          "FROM review_sessions WHERE session_id = ?",
      )
      .bind(sessionId)
      .first<SessionRow>();
    if (!session) {
      return problemResponse(404, "Not Found", "no such review session");
    }
    if (!messagesOnly) {
      return this.noStoreJson({ ...session });
    }
    const rawAfter = url.searchParams.get("after");
    let after = 0;
    if (rawAfter !== null) {
      if (!/^\d+$/.test(rawAfter)) {
        return problemResponse(400, "Bad Request", "after must be a non-negative integer");
      }
      after = Number(rawAfter);
    }
    const result = await this.config.db
      .prepare(
        "SELECT ordinal, request_key, role, actor_account_id, text, created_at FROM messages " +
          "WHERE session_id = ? AND ordinal > ? ORDER BY ordinal",
      )
      .bind(sessionId, after)
      .all<MessageRow>();
    const messages = result.results;
    const next = messages.length ? messages[messages.length - 1].ordinal : null;
    return this.noStoreJson({ session_id: session.session_id, messages, next });
  }

  async image(request: Request, url: URL): Promise<Response> {
    try {
      return await this.serveImage(request, url);
    } catch (error) {
      this.logger.error(`media: ${String(error)}`);
      return problemResponse(502, "Bad Gateway", "the image could not be served");
    }
  }

  private edgeCache(): {
    match(request: Request): Promise<Response | undefined>;
    put(request: Request, response: Response): Promise<void>;
  } | null {
    const store = (
      globalThis as {
        caches?: {
          default?: {
            match(request: Request): Promise<Response | undefined>;
            put(request: Request, response: Response): Promise<void>;
          };
        };
      }
    ).caches;
    return store?.default ?? null;
  }

  private async serveImage(request: Request, url: URL): Promise<Response> {
    const match = /^\/img\/([a-f0-9]{64})$/.exec(url.pathname);
    if (!match) {
      return problemResponse(400, "Bad Request", "invalid image sha");
    }
    const sha = match[1];
    const cache = this.edgeCache();
    if (cache) {
      const hit = await cache.match(request);
      if (hit) {
        return hit;
      }
    }
    const object = await this.config.archive.get(`media/${sha}`);
    if (!object) {
      return problemResponse(404, "Not Found", "no such image");
    }
    const body = await object.arrayBuffer();
    const headers = new Headers();
    headers.set("Content-Type", object.httpMetadata?.contentType ?? "image/webp");
    headers.set("Cache-Control", "public, max-age=31536000, immutable");
    headers.set("ETag", `"${sha}"`);
    headers.set("Content-Length", String(body.byteLength));
    const response = new Response(body, { status: 200, headers });
    if (cache) {
      await cache.put(request, response.clone());
    }
    return response;
  }

  private async mediaMap(release: PublishedRelease): Promise<JsonObject> {
    return asObject(await this.readJson<unknown>(release, "media.json"));
  }

  private itemWire(
    raw: JsonObject,
    transcripts: JsonObject,
    pending: PendingCommand[],
    media: JsonObject,
    records: { people: JsonObject[]; places: JsonObject[] } = { people: [], places: [] },
    items: readonly JsonObject[] = [],
  ): JsonObject {
    const id = typeof raw.id === "string" ? raw.id : "";
    const transcription = typeof transcripts[id] === "string" ? (transcripts[id] as string) : "";
    const view = new IdentificationView({
      itemId: id,
      item: raw,
      items,
      people: records.people,
      places: records.places,
      text: typeof raw.transcription === "string" ? raw.transcription : transcription,
      pending,
      buildClaims: false,
    });
    let item: JsonObject = {
      ...view.item,
      transcription: typeof raw.transcription === "string" ? raw.transcription : transcription,
      content: { ...asObject(raw.content), transcription },
      assets: asArray(raw.assets),
    };
    for (const command of pending) {
      if (command.target_id !== id) {
        continue;
      }
      if (command.kind === "item.story" && typeof command.payload.text === "string") {
        item = { ...item, story: command.payload.text };
      }
    }
    const mediaAssets = asObject(media.assets);
    const assets = asArray(item.assets).map((asset) => {
      if (!isJsonObject(asset) || typeof asset.file !== "string") {
        return asset;
      }
      const mapped = asObject(mediaAssets[`${id}/${asset.file}`]);
      const sha = typeof mapped.sha256 === "string" ? mapped.sha256 : "";
      if (!sha) {
        return asset;
      }
      return {
        ...asset,
        sha256: sha,
        url: `/img/${sha}`,
        content_type: typeof mapped.content_type === "string" ? mapped.content_type : "image/webp",
      };
    });
    return {
      ...item,
      assets,
      refs: {
        people: asArray(item.people),
        places: asArray(item.places),
        orgs: asArray(item.orgs),
        themes: asArray(item.themes),
        items: asArray(item.items),
      },
    };
  }

  private async identityRecords(
    release: PublishedRelease,
    pending: PendingCommand[],
  ): Promise<{ people: JsonObject[]; places: JsonObject[] }> {
    const identityPending = pending.some(
      (command) => command.kind === "item.identify" || command.kind === "identity.decide",
    );
    if (!identityPending) {
      return { people: [], places: [] };
    }
    const peopleFile = asObject(await this.readJson<unknown>(release, "people.json"));
    const placesFile = asObject(await this.readJson<unknown>(release, "places.json"));
    return { people: asObjects(peopleFile.people), places: asObjects(placesFile.places) };
  }

  private async itemsCollection(request: Request, url: URL, account: Account): Promise<Response> {
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const index = asObject(await this.readJson<unknown>(release, "index.json"));
    const transcripts = asObject(await this.readJson<unknown>(release, "transcripts.json"));
    const media = await this.mediaMap(release);
    const pending = await this.commands.pendingForAccount(account.account_id);
    const records = await this.identityRecords(release, pending);
    const rawItems = asObjects(index.items);
    const items = rawItems.map((item) => this.itemWire(item, transcripts, pending, media, records, rawItems));
    const paged = this.paginate(items, url);
    if (paged instanceof Response) {
      return paged;
    }
    return this.cachedJson(request, release, this.collectionBody(release, paged));
  }

  private async itemResource(request: Request, encodedId: string, account: Account): Promise<Response> {
    const id = decodeSegment(encodedId);
    if (!id) {
      return problemResponse(400, "Bad Request", "invalid item id");
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const index = asObject(await this.readJson<unknown>(release, "index.json"));
    const rawItems = asObjects(index.items);
    const raw = rawItems.find((item) => item.id === id);
    if (!raw) {
      return problemResponse(404, "Not Found", "no such item");
    }
    const transcripts = asObject(await this.readJson<unknown>(release, "transcripts.json"));
    const media = await this.mediaMap(release);
    const pending = await this.commands.pendingForAccount(account.account_id);
    const records = await this.identityRecords(release, pending);
    const item = this.itemWire(raw, transcripts, pending, media, records, rawItems);
    return this.cachedJson(request, release, { ...this.releaseMeta(release), ...item });
  }

  private async identificationResource(request: Request, encodedId: string, account: Account): Promise<Response> {
    const itemId = decodeSegment(encodedId);
    if (!itemId) {
      return problemResponse(400, "Bad Request", "invalid item id");
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const index = asObject(await this.readJson<unknown>(release, "index.json"));
    const rawItems = asObjects(index.items);
    const item = rawItems.find((entry) => entry.id === itemId);
    if (!item || item.type !== "document") {
      return problemResponse(404, "Not Found", "no such document");
    }
    const transcripts = asObject(await this.readJson<unknown>(release, "transcripts.json"));
    const peopleFile = asObject(await this.readJson<unknown>(release, "people.json"));
    const placesFile = asObject(await this.readJson<unknown>(release, "places.json"));
    const pending = await this.commands.pendingForAccount(account.account_id);
    const text =
      typeof transcripts[itemId] === "string"
        ? (transcripts[itemId] as string)
        : typeof item.transcription === "string"
          ? item.transcription
          : "";
    const view = new IdentificationView({
      itemId,
      item,
      items: rawItems,
      people: asObjects(peopleFile.people),
      places: asObjects(placesFile.places),
      text,
      pending,
    });
    return this.cachedJson(request, release, { ...this.releaseMeta(release), ...view.toAnswer() });
  }

  private async peopleCollection(request: Request, url: URL, account: Account): Promise<Response> {
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const raw = asObject(await this.readJson<unknown>(release, "people.json"));
    const view = await this.reviewView(release, account, asObjects(raw.people));
    const paged = this.paginate(view.people, url);
    if (paged instanceof Response) {
      return paged;
    }
    return this.cachedJson(
      request,
      release,
      this.collectionBody(release, paged, { relationships: asArray(raw.relationships) }),
    );
  }

  private async peopleResource(request: Request, encodedId: string, account: Account): Promise<Response> {
    const id = decodeSegment(encodedId);
    if (!id) {
      return problemResponse(400, "Bad Request", "invalid id");
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const raw = asObject(await this.readJson<unknown>(release, "people.json"));
    const view = await this.reviewView(release, account, asObjects(raw.people));
    const record = view.person(id);
    if (!record) {
      return problemResponse(404, "Not Found", "no such person");
    }
    return this.cachedJson(request, release, { ...this.releaseMeta(release), ...record });
  }

  private async reviewView(
    release: PublishedRelease,
    account: Account,
    people: JsonObject[],
  ): Promise<ImportReviewView> {
    const imports = asObject(await this.readJson<unknown>(release, "imports.json"));
    const pending = await this.commands.pendingForAccount(account.account_id);
    return new ImportReviewView({
      people,
      sessions: asObjects(imports.imports),
      pending,
    });
  }

  private async importsCollection(request: Request, account: Account): Promise<Response> {
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const raw = asObject(await this.readJson<unknown>(release, "people.json"));
    const view = await this.reviewView(release, account, asObjects(raw.people));
    return this.cachedJson(request, release, { ...this.releaseMeta(release), imports: view.sessions });
  }

  private async importsResource(request: Request, encodedId: string, account: Account): Promise<Response> {
    const id = decodeSegment(encodedId);
    if (!id) {
      return problemResponse(400, "Bad Request", "invalid import session id");
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const raw = asObject(await this.readJson<unknown>(release, "people.json"));
    const view = await this.reviewView(release, account, asObjects(raw.people));
    const session = view.session(id);
    if (!session) {
      return problemResponse(404, "Not Found", "no such import session");
    }
    return this.cachedJson(request, release, { ...this.releaseMeta(release), ...session });
  }

  private async identityCollection(request: Request, url: URL, path: string, key: string): Promise<Response> {
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const raw = asObject(await this.readJson<unknown>(release, path));
    const paged = this.paginate(asObjects(raw[key]), url);
    if (paged instanceof Response) {
      return paged;
    }
    const extra: JsonObject = key === "people" ? { relationships: asArray(raw.relationships) } : {};
    return this.cachedJson(request, release, this.collectionBody(release, paged, extra));
  }

  private async identityResource(request: Request, path: string, key: string, encodedId: string): Promise<Response> {
    const id = decodeSegment(encodedId);
    if (!id) {
      return problemResponse(400, "Bad Request", "invalid id");
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const raw = asObject(await this.readJson<unknown>(release, path));
    const record = asObjects(raw[key]).find((entry) => entry.id === id);
    if (!record) {
      return problemResponse(404, "Not Found", `no such ${key.slice(0, -1)}`);
    }
    return this.cachedJson(request, release, { ...this.releaseMeta(release), ...record });
  }

  private async search(request: Request, url: URL): Promise<Response> {
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const raw = asObject(await this.readJson<unknown>(release, "search.json"));
    const query = (url.searchParams.get("q") ?? "").trim().toLowerCase();
    const documents = asObjects(raw.documents).filter((document) => {
      if (!query) {
        return true;
      }
      const title = typeof document.title === "string" ? document.title.toLowerCase() : "";
      const text = typeof document.text === "string" ? document.text.toLowerCase() : "";
      return title.includes(query) || text.includes(query);
    });
    const paged = this.paginate(documents, url);
    if (paged instanceof Response) {
      return paged;
    }
    return this.cachedJson(request, release, this.collectionBody(release, paged));
  }

  private async batches(release: PublishedRelease): Promise<JsonObject[]> {
    const raw = asObject(await this.readJson<unknown>(release, "batches.json"));
    return asObjects(raw.batches);
  }

  private async batchesCollection(request: Request, url: URL): Promise<Response> {
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const paged = this.paginate(await this.batches(release), url);
    if (paged instanceof Response) {
      return paged;
    }
    return this.cachedJson(request, release, this.collectionBody(release, paged));
  }

  private async batchResource(request: Request, encodedId: string): Promise<Response> {
    const id = decodeSegment(encodedId);
    if (!id) {
      return problemResponse(400, "Bad Request", "invalid batch id");
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const batch = (await this.batches(release)).find((entry) => entry.batch_id === id);
    if (!batch) {
      return problemResponse(404, "Not Found", "no such batch");
    }
    return this.cachedJson(request, release, { ...this.releaseMeta(release), ...batch });
  }

  private async reviewResource(request: Request, account: Account): Promise<Response> {
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const raw = asObject(await this.readJson<unknown>(release, "review/index.json"));
    let claims: JsonObject[] = asObjects(raw.claims);
    let documents: JsonObject[] = asObjects(raw.documents);
    let batches: JsonObject[] = asObjects(raw.batches).map((batch) => ({
      ...batch,
      documents: asArray(batch.documents).map(String),
    }));
    const pending = await this.commands.pendingForAccount(account.account_id);
    const documentCommands = pending.filter(
      (command) => command.kind === "document.review" || command.kind === "document.reopen",
    );
    const batchesFile =
      documentCommands.some((command) => command.kind === "document.reopen") && documentCommands.length > 0
        ? asObject(await this.readJson<unknown>(release, "batches.json"))
        : {};
    for (const command of documentCommands) {
      const documentId = command.target_id;
      const entry = this.pendingEntry(command);
      const existingIndex = documents.findIndex((document) => document.document_id === documentId);
      if (command.kind === "document.review") {
        const outcome = this.reviewOutcome(command);
        if (outcome === "confirmed" || outcome === "rejected") {
          claims = claims.filter((claim) => !this.documentClaimMatches(claim, documentId));
        }
        if (existingIndex >= 0) {
          documents = documents.map((document, index) =>
            index === existingIndex
              ? this.withPending(outcome === "deferred" ? document : { ...document, status: outcome }, {
                  ...entry,
                  outcome,
                })
              : document,
          );
        }
        continue;
      }
      let updated: JsonObject;
      if (existingIndex >= 0) {
        updated = documents[existingIndex];
      } else {
        const summary = this.documentSummary(batchesFile, documentId);
        if (summary) {
          updated = summary.summary;
          batches = summary.batchEntry(batches);
        } else {
          updated = {
            document_id: documentId,
            batch_id: documentId.split("/", 1)[0] ?? "",
            doc_index: 0,
            title: null,
            status: "review",
          };
        }
        documents = [...documents, updated];
      }
      const reopened = this.withPending({ ...updated, status: "review" }, entry);
      documents = documents.map((document) => (document.document_id === documentId ? reopened : document));
      if (!this.hasOpenDocumentClaim(claims, documentId)) {
        claims = [
          ...claims,
          {
            claim_id: `pending-${command.command_id}`,
            origin_kind: "document",
            origin_id: documentId,
            subject_kind: "document",
            subject_id: documentId,
            phase: "disposition",
            state: "open",
            evidence_sha: "",
            pending: true,
          },
        ];
      }
    }
    const counts: JsonObject = { import: 0, document: 0, memory: 0, integrity: 0 };
    for (const claim of claims) {
      const origin = typeof claim.origin_kind === "string" ? claim.origin_kind : "";
      if (origin) {
        counts[origin] = Number(counts[origin] ?? 0) + 1;
      }
    }
    return this.cachedJson(request, release, {
      ...this.releaseMeta(release),
      counts,
      claims,
      batches,
      documents,
    });
  }

  private pendingEntry(command: PendingCommand): JsonObject {
    return { operation: command.command_id, kind: command.kind };
  }

  private reviewOutcome(command: PendingCommand): string {
    const outcome = command.payload.outcome;
    if (typeof outcome !== "string" || !DOCUMENT_REVIEW_OUTCOMES.has(outcome)) {
      throw new Error(`command ${command.command_id} has an invalid document review outcome`);
    }
    return outcome;
  }

  private withPending(document: JsonObject, entry: JsonObject): JsonObject {
    const existing = Array.isArray(document.pending) ? asObjects(document.pending) : [];
    return { ...document, pending: [...existing, entry] };
  }

  private documentClaimMatches(claim: JsonObject, documentId: string): boolean {
    return (
      (claim.origin_kind === "document" && claim.origin_id === documentId) ||
      (claim.subject_kind === "document" && claim.subject_id === documentId)
    );
  }

  private hasOpenDocumentClaim(claims: JsonObject[], documentId: string): boolean {
    return claims.some((claim) => claim.state === "open" && this.documentClaimMatches(claim, documentId));
  }

  private documentSummary(
    batchesFile: JsonObject,
    documentId: string,
  ): { summary: JsonObject; batchEntry: (batches: JsonObject[]) => JsonObject[] } | null {
    for (const batch of asObjects(batchesFile.batches)) {
      const document = asObjects(batch.documents).find((entry) => entry.document_id === documentId);
      if (!document) {
        continue;
      }
      const batchId = typeof document.batch_id === "string" ? document.batch_id : String(batch.batch_id ?? "");
      const label = typeof batch.label === "string" ? batch.label : batchId;
      const summary: JsonObject = {
        document_id: documentId,
        batch_id: batchId,
        doc_index: typeof document.doc_index === "number" ? document.doc_index : 0,
        title: typeof document.title === "string" ? document.title : null,
        status: "review",
      };
      return {
        summary,
        batchEntry: (existing) => {
          if (!existing.some((entry) => entry.batch_id === batchId)) {
            return [...existing, { batch_id: batchId, label, documents: [documentId] }];
          }
          return existing.map((entry) =>
            entry.batch_id === batchId && !asArray(entry.documents).map(String).includes(documentId)
              ? { ...entry, documents: [...asArray(entry.documents).map(String), documentId] }
              : entry,
          );
        },
      };
    }
    return null;
  }

  private async findDocument(
    release: PublishedRelease,
    id: string,
  ): Promise<{ batch: JsonObject; document: JsonObject } | null> {
    for (const batch of await this.batches(release)) {
      const document = asObjects(batch.documents).find((entry) => entry.document_id === id);
      if (document) {
        return { batch, document };
      }
    }
    return null;
  }

  private pageImageUrl(pageId: string, mediaPages: JsonObject): string | null {
    const mapped = asObject(mediaPages[pageId]);
    return typeof mapped.sha256 === "string" ? `/img/${mapped.sha256}` : null;
  }

  private withPageImage(entry: JsonObject, pageId: string, mediaPages: JsonObject): JsonObject {
    const imageUrl = this.pageImageUrl(pageId, mediaPages);
    return imageUrl ? { ...entry, image_url: imageUrl } : entry;
  }

  private async documentResource(request: Request, encodedId: string, account: Account): Promise<Response> {
    const id = decodeSegment(encodedId);
    if (!id) {
      return problemResponse(400, "Bad Request", "invalid document id");
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const found = await this.findDocument(release, id);
    if (!found) {
      return problemResponse(404, "Not Found", "no such document");
    }
    let document: JsonObject = { ...found.document };
    let pages: unknown[] = [];
    let claims: JsonObject[] = [];
    const mediaPages = asObject((await this.mediaMap(release)).pages);
    const review = await this.readJson<unknown>(release, `review/${id}.json`);
    if (isJsonObject(review)) {
      document = { ...document, ...asObject(review.document) };
      pages = asArray(review.pages).map((raw) => {
        if (!isJsonObject(raw)) {
          return raw;
        }
        const state = asObject(raw.page);
        const pageId = typeof state.page_id === "string" ? state.page_id : "";
        return pageId ? this.withPageImage(raw, pageId, mediaPages) : raw;
      });
      claims = asObjects(review.claims);
    } else {
      const batchPages = asObject(found.batch.pages);
      pages = asArray(found.document.pages).map((name) => {
        const pageName = String(name);
        const entry = asObject(batchPages[pageName]);
        const state = isJsonObject(entry.page) ? entry.page : isJsonObject(entry.scan) ? entry.scan : {};
        const pageId =
          typeof state.page_id === "string" ? state.page_id : `${String(found.batch.batch_id)}/${pageName}`;
        const wrapped = {
          page: { ...state, page_id: pageId },
          reading_state: null,
          reading: null,
          rows: [],
          adjustment: null,
          checks: [],
          links: [],
        };
        return this.withPageImage(wrapped, pageId, mediaPages);
      });
    }
    const pending = await this.commands.pendingForAccount(account.account_id);
    const overlay = this.applyDocumentPending(document, claims, pending, id);
    document = overlay.document;
    claims = overlay.claims;
    if (overlay.pending.length) {
      document = { ...document, pending: overlay.pending };
    }
    const openClaim = claims.find((claim) => claim.state === "open") ?? claims[0] ?? null;
    return this.cachedJson(request, release, {
      ...this.releaseMeta(release),
      document,
      pages,
      claims,
      open_claim: openClaim,
    });
  }

  private applyDocumentPending(
    document: JsonObject,
    claims: JsonObject[],
    pending: PendingCommand[],
    documentId: string,
  ): { document: JsonObject; claims: JsonObject[]; pending: JsonObject[] } {
    let next = { ...document };
    let nextClaims = claims.map((claim) => ({ ...claim }));
    const pendingEntries: JsonObject[] = [];
    for (const command of pending) {
      if (command.target_kind !== "document" || command.target_id !== documentId) {
        continue;
      }
      if (command.kind === "document.review") {
        const outcome = this.reviewOutcome(command);
        if (outcome === "confirmed" || outcome === "rejected") {
          next = { ...next, status: outcome };
          nextClaims = nextClaims.filter((claim) => !this.documentClaimMatches(claim, documentId));
        }
        pendingEntries.push({ ...this.pendingEntry(command), outcome });
        continue;
      }
      if (command.kind === "document.reopen") {
        next = { ...next, status: "review" };
        if (!this.hasOpenDocumentClaim(nextClaims, documentId)) {
          nextClaims = [
            ...nextClaims,
            {
              claim_id: `pending-${command.command_id}`,
              origin_kind: "document",
              origin_id: documentId,
              subject_kind: "document",
              subject_id: documentId,
              phase: "disposition",
              state: "open",
              evidence_sha: "",
              pending: true,
            },
          ];
        }
        pendingEntries.push(this.pendingEntry(command));
      }
    }
    return { document: next, claims: nextClaims, pending: pendingEntries };
  }

  private async findPage(
    release: PublishedRelease,
    id: string,
  ): Promise<{ batch: JsonObject; name: string; entry: JsonObject; pageId: string } | null> {
    for (const batch of await this.batches(release)) {
      const pages = asObject(batch.pages);
      for (const [name, value] of Object.entries(pages)) {
        const entry = asObject(value);
        const state = isJsonObject(entry.page) ? entry.page : {};
        const scan = asObject(entry.scan);
        const pageId =
          typeof state.page_id === "string"
            ? state.page_id
            : typeof scan.page_id === "string"
              ? scan.page_id
              : `${String(batch.batch_id)}/${name}`;
        if (pageId === id || `${String(batch.batch_id)}/${name}` === id) {
          return { batch, name, entry, pageId };
        }
      }
    }
    return null;
  }

  private async pageResource(request: Request, encodedId: string, account: Account): Promise<Response> {
    const id = decodeSegment(encodedId);
    if (!id) {
      return problemResponse(400, "Bad Request", "invalid page id");
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const found = await this.findPage(release, id);
    if (!found) {
      return problemResponse(404, "Not Found", "no such page");
    }
    const scan = asObject(found.entry.scan);
    const pageState = isJsonObject(found.entry.page) ? found.entry.page : {};
    let resource: JsonObject = {
      page: { ...scan, ...pageState, page_id: found.pageId },
      reading_state: null,
      reading: null,
      rows: [],
      adjustment: null,
      checks: [],
      links: [],
    };
    const documentId = typeof found.entry.document_id === "string" ? found.entry.document_id : "";
    if (documentId) {
      const review = await this.readJson<unknown>(release, `review/${documentId}.json`);
      if (isJsonObject(review)) {
        const reviewPage = asObjects(review.pages).find((entry) => {
          const state = asObject(entry.page);
          return state.page_id === found.pageId;
        });
        if (reviewPage) {
          resource = {
            ...resource,
            page: { ...asObject(resource.page), ...asObject(reviewPage.page) },
            reading_state: reviewPage.reading_state ?? null,
            reading: reviewPage.reading ?? null,
            rows: asArray(reviewPage.rows),
            adjustment: reviewPage.adjustment ?? null,
            checks: asArray(reviewPage.checks),
            links: asArray(reviewPage.links),
          };
        }
      }
    }
    const pending = await this.commands.pendingForAccount(account.account_id);
    resource = this.applyPagePending(resource, pending, account, found.pageId);
    const adjustment = asObject(resource.adjustment);
    resource = { ...resource, tints: pageTints(resource.reading, adjustment.drawn) };
    const page = asObject(resource.page);
    const media = await this.mediaMap(release);
    const pageMedia = asObject(asObject(media.pages)[found.pageId]);
    const imageUrl = typeof pageMedia.sha256 === "string" ? `/img/${pageMedia.sha256}` : null;
    return this.cachedJson(request, release, {
      ...this.releaseMeta(release),
      ...resource,
      image_url: imageUrl,
    });
  }

  private applyPagePending(
    resource: JsonObject,
    pending: PendingCommand[],
    account: Account,
    pageId: string,
  ): JsonObject {
    let next: JsonObject = {
      ...resource,
      page: { ...asObject(resource.page) },
      rows: asObjects(resource.rows).map((row) => ({ ...row })),
      checks: asObjects(resource.checks).map((check) => ({ ...check })),
    };
    const reviewer = account.person_id ?? account.account_id;
    for (const command of pending) {
      if (command.target_id !== pageId) {
        continue;
      }
      if (command.kind === "page.rotation" && typeof command.payload.rotation === "number") {
        next = { ...next, page: { ...asObject(next.page), rotation: command.payload.rotation } };
      }
      if (command.kind === "page.row_texts" && isJsonObject(command.payload.texts)) {
        const texts = command.payload.texts;
        next = {
          ...next,
          rows: asObjects(next.rows).map((row) => {
            const text = texts[String(row.ordinal)];
            return typeof text === "string" ? { ...row, text } : row;
          }),
        };
      }
      if (command.kind === "page.correction" && Array.isArray(command.payload.lines)) {
        next = {
          ...next,
          adjustment: { ...asObject(next.adjustment), drawn: command.payload.lines },
        };
      }
      if (command.kind === "page.ticks" && Array.isArray(command.payload.ticks)) {
        let checks = asObjects(next.checks);
        for (const tick of asArray(command.payload.ticks).filter(isJsonObject)) {
          const ordinal = Number(tick.ordinal);
          if (!Number.isInteger(ordinal)) {
            continue;
          }
          const state = tick.checked === false || tick.state === "unchecked" ? "unchecked" : "checked";
          checks = checks.filter(
            (check) => !(check.reviewer_person_id === reviewer && Number(check.ordinal) === ordinal),
          );
          checks = [...checks, { ordinal, reviewer_person_id: reviewer, state, at: "" }];
        }
        next = { ...next, checks };
      }
    }
    return next;
  }
}
