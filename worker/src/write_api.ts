/** The remote write API: resource writes become idempotent D1 outbox commands. */

import { Account } from "./account";
import { CommandStore } from "./command_store";
import { PublishedRelease, ReleaseStore } from "./release_store";
import { decodeSegment, jsonResponse, parseIfMatch, parseJsonBody, problemResponse } from "./http";
import { IdentificationView, decisionReceipt } from "./identify/identification_view";
import type { PendingCommand } from "./command_store";

type JsonObject = Record<string, unknown>;

const ROTATIONS = new Set([0, 90, 180, 270]);
const DECISIONS = new Set(["attested", "estimated", "pending", "delete"]);
const BASIS_KINDS = new Set(["document", "knowledge", "recollection", "inference"]);
const CONFIDENCES = new Set(["certain", "probable", "possible"]);
const REVIEW_OUTCOMES = new Set(["confirmed", "rejected", "deferred"]);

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

function basisObject(raw: unknown): Record<string, string> | Response {
  if (!isJsonObject(raw) || typeof raw.text !== "string" || !raw.text.trim()) {
    return problemResponse(422, "Unprocessable Entity", "estimated needs a basis with the family's words");
  }
  const out: Record<string, string> = { text: raw.text };
  for (const key of ["by", "when", "note"]) {
    const value = raw[key];
    if (value === undefined) {
      continue;
    }
    if (typeof value !== "string") {
      return problemResponse(400, "Bad Request", `basis.${key} must be a string`);
    }
    if (value) {
      out[key] = value;
    }
  }
  return out;
}

interface PageTarget {
  pageId: string;
  revision: number;
}

interface WriteTarget {
  kind: string;
  targetKind: string;
  targetId: string;
  payload: JsonObject;
  baseVersion: number | null;
  stateWrite: boolean;
  pageRevision?: number;
}

export class WriteApi {
  constructor(
    private readonly releases: ReleaseStore,
    private readonly commands: CommandStore,
    private readonly nowIso: () => string,
  ) {}

  async handle(request: Request, url: URL, account: Account): Promise<Response | null> {
    const path = url.pathname;
    const method = request.method.toUpperCase();
    const page = /^\/api\/pages\/([^/]+)\/(rotation|row-texts|correction|ticks)$/.exec(path);
    if (page && method === "PUT") {
      return this.pageWrite(request, account, page[1], page[2]);
    }
    const document = /^\/api\/documents\/([^/]+)\/review$/.exec(path);
    if (document && method === "PUT") {
      return this.documentReview(request, account, document[1], false);
    }
    if (document && method === "DELETE") {
      return this.documentReview(request, account, document[1], true);
    }
    const ref = /^\/api\/items\/([^/]+)\/refs\/([^/]+)$/.exec(path);
    if (ref && method === "PATCH") {
      return this.identityDecide(request, account, ref[1], ref[2]);
    }
    const story = /^\/api\/items\/([^/]+)\/story$/.exec(path);
    if (story && method === "PUT") {
      return this.story(request, account, story[1]);
    }
    return null;
  }

  private async operationResponse(account: Account, commandId: string): Promise<Response> {
    const record = await this.commands.operation(account.account_id, commandId);
    if (!record) {
      return problemResponse(404, "Not Found", "no such operation");
    }
    return this.accepted(record.command_id, {
      operation: record.command_id,
      status: record.outcome,
      reason: record.reason,
      received_at: record.received_at,
      applied_at: record.applied_at,
    });
  }

  private accepted(commandId: string, body: JsonObject): Response {
    const headers = new Headers();
    headers.set("Location", `/api/operations/${encodeURIComponent(commandId)}`);
    headers.set("Cache-Control", "no-store");
    return jsonResponse(body, 202, headers);
  }

  private async retry(account: Account, key: string): Promise<Response | null> {
    const existing = await this.commands.findByIdempotencyKey(account.account_id, key);
    return existing ? this.operationResponse(account, existing.command_id) : null;
  }

  private async replayExisting(account: Account, request: Request): Promise<Response | null> {
    const key = (request.headers.get("Idempotency-Key") ?? "").trim();
    if (!key || key.length > 200) {
      return null;
    }
    return this.retry(account, key);
  }

  private async commandBody(
    request: Request,
    account: Account,
    target: WriteTarget,
    extra: JsonObject = {},
  ): Promise<Response> {
    const key = (request.headers.get("Idempotency-Key") ?? "").trim();
    if (!key || key.length > 200) {
      return problemResponse(400, "Bad Request", "Idempotency-Key header is required");
    }
    const replay = await this.retry(account, key);
    if (replay) {
      return replay;
    }
    if (target.stateWrite) {
      const ifMatch = request.headers.get("If-Match");
      if (!ifMatch) {
        return problemResponse(400, "Bad Request", "If-Match header is required for a state write");
      }
      const version = parseIfMatch(ifMatch);
      if (version === null) {
        return problemResponse(400, "Bad Request", 'If-Match must be a quoted version, e.g. "3"');
      }
      if (target.pageRevision !== undefined && version !== target.pageRevision) {
        return problemResponse(
          412,
          "Precondition Failed",
          `the published version is ${target.pageRevision}, not ${version}`,
        );
      }
      target.baseVersion = version;
    }
    const record = await this.commands.create({
      actor_account_id: account.account_id,
      idempotency_key: key,
      kind: target.kind,
      target_kind: target.targetKind,
      target_id: target.targetId,
      payload: target.payload,
      base_version: target.baseVersion,
      received_at: this.nowIso(),
    });
    return this.accepted(record.command_id, {
      operation: record.command_id,
      status: record.outcome,
      reason: record.reason,
      received_at: record.received_at,
      applied_at: record.applied_at,
      ...extra,
    });
  }

  private async currentRelease(): Promise<PublishedRelease | Response> {
    const release = await this.releases.current();
    if (!release) {
      return problemResponse(404, "Not Found", "no read-model release has been published");
    }
    return release;
  }

  private async readJson(release: PublishedRelease, path: string): Promise<unknown> {
    const body = await release.read(path);
    return body === null ? null : (JSON.parse(body) as unknown);
  }

  private async findPage(release: PublishedRelease, pageId: string): Promise<PageTarget | null> {
    const batches = asObject(await this.readJson(release, "batches.json"));
    for (const batch of asArray(batches.batches).filter(isJsonObject)) {
      const pages = asObject(batch.pages);
      for (const [name, value] of Object.entries(pages)) {
        const entry = asObject(value);
        const state = isJsonObject(entry.page) ? entry.page : {};
        const scan = asObject(entry.scan);
        const candidate =
          typeof state.page_id === "string"
            ? state.page_id
            : typeof scan.page_id === "string"
              ? scan.page_id
              : `${String(batch.batch_id)}/${name}`;
        if (candidate === pageId || `${String(batch.batch_id)}/${name}` === pageId) {
          const revision = typeof state.revision === "number" ? state.revision : 0;
          return { pageId: candidate, revision };
        }
      }
    }
    return null;
  }

  private async pageWrite(request: Request, account: Account, encodedId: string, action: string): Promise<Response> {
    const pageId = decodeSegment(encodedId);
    if (!pageId) {
      return problemResponse(400, "Bad Request", "invalid page id");
    }
    const replay = await this.replayExisting(account, request);
    if (replay) {
      return replay;
    }
    const parsed = await parseJsonBody(request);
    if (!parsed.ok) {
      return problemResponse(parsed.status, parsed.status === 413 ? "Payload Too Large" : "Bad Request", parsed.detail);
    }
    const shape = this.pageCommandShape(action, parsed.value);
    if (shape instanceof Response) {
      return shape;
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const target = await this.findPage(release, pageId);
    if (!target) {
      return problemResponse(404, "Not Found", "no such page");
    }
    return this.commandBody(request, account, {
      kind: `page.${action.replace("-", "_")}`,
      targetKind: "page",
      targetId: target.pageId,
      payload: shape,
      baseVersion: null,
      stateWrite: true,
      pageRevision: target.revision,
    });
  }

  private pageCommandShape(action: string, body: JsonObject): JsonObject | Response {
    if (action === "rotation") {
      const rotation = body.rotation;
      if (typeof rotation !== "number" || !Number.isInteger(rotation)) {
        return problemResponse(400, "Bad Request", "rotation must be an integer");
      }
      if (!ROTATIONS.has(rotation)) {
        return problemResponse(422, "Unprocessable Entity", "rotation must be 0, 90, 180 or 270");
      }
      return { rotation };
    }
    if (action === "row-texts") {
      const texts = body.texts;
      if (!isJsonObject(texts)) {
        return problemResponse(400, "Bad Request", "texts must be an object");
      }
      const clean: JsonObject = {};
      for (const [ordinal, value] of Object.entries(texts)) {
        if (!/^\d+$/.test(ordinal) || Number(ordinal) < 1) {
          return problemResponse(422, "Unprocessable Entity", "text ordinals must be positive integers");
        }
        if (typeof value !== "string") {
          return problemResponse(422, "Unprocessable Entity", "row texts must be strings");
        }
        clean[ordinal] = value;
      }
      return { texts: clean };
    }
    if (action === "correction") {
      if (!Array.isArray(body.lines)) {
        return problemResponse(400, "Bad Request", "lines must be a list");
      }
      return { lines: body.lines };
    }
    const ticks = body.ticks;
    if (!Array.isArray(ticks)) {
      return problemResponse(400, "Bad Request", "ticks must be a list");
    }
    const clean: JsonObject[] = [];
    for (const entry of ticks) {
      if (!isJsonObject(entry)) {
        return problemResponse(400, "Bad Request", "each tick must be an object");
      }
      const ordinal = entry.ordinal;
      if (typeof ordinal !== "number" || !Number.isInteger(ordinal) || ordinal < 1) {
        return problemResponse(422, "Unprocessable Entity", "a tick must name a row ordinal >= 1");
      }
      if (typeof entry.checked !== "boolean") {
        return problemResponse(422, "Unprocessable Entity", "a tick must say whether it is checked");
      }
      clean.push({ ordinal, checked: entry.checked });
    }
    return { ticks: clean };
  }

  private async findDocument(release: PublishedRelease, documentId: string): Promise<JsonObject | null> {
    const batches = asObject(await this.readJson(release, "batches.json"));
    for (const batch of asArray(batches.batches).filter(isJsonObject)) {
      for (const document of asArray(batch.documents).filter(isJsonObject)) {
        if (document.document_id === documentId) {
          return document;
        }
      }
    }
    return null;
  }

  private async documentReview(
    request: Request,
    account: Account,
    encodedId: string,
    reopen: boolean,
  ): Promise<Response> {
    const documentId = decodeSegment(encodedId);
    if (!documentId) {
      return problemResponse(400, "Bad Request", "invalid document id");
    }
    const replay = await this.replayExisting(account, request);
    if (replay) {
      return replay;
    }
    let payload: JsonObject = {};
    if (!reopen) {
      const parsed = await parseJsonBody(request);
      if (!parsed.ok) {
        return problemResponse(
          parsed.status,
          parsed.status === 413 ? "Payload Too Large" : "Bad Request",
          parsed.detail,
        );
      }
      const outcome = parsed.value.outcome;
      if (typeof outcome !== "string" || !REVIEW_OUTCOMES.has(outcome)) {
        return problemResponse(422, "Unprocessable Entity", "outcome must be confirmed, rejected or deferred");
      }
      const note = parsed.value.note;
      if (note !== undefined && typeof note !== "string") {
        return problemResponse(400, "Bad Request", "note must be a string");
      }
      payload = note === undefined ? { outcome } : { outcome, note };
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    if (!(await this.findDocument(release, documentId))) {
      return problemResponse(404, "Not Found", "no such document");
    }
    return this.commandBody(request, account, {
      kind: reopen ? "document.reopen" : "document.review",
      targetKind: "document",
      targetId: documentId,
      payload,
      baseVersion: null,
      stateWrite: false,
    });
  }

  private async identityDecide(
    request: Request,
    account: Account,
    encodedItemId: string,
    encodedRefId: string,
  ): Promise<Response> {
    const itemId = decodeSegment(encodedItemId);
    const refId = decodeSegment(encodedRefId);
    if (!itemId || !refId) {
      return problemResponse(400, "Bad Request", "invalid item or ref id");
    }
    const replay = await this.replayExisting(account, request);
    if (replay) {
      return replay;
    }
    const parsed = await parseJsonBody(request);
    if (!parsed.ok) {
      return problemResponse(parsed.status, parsed.status === 413 ? "Payload Too Large" : "Bad Request", parsed.detail);
    }
    const decision = parsed.value.decision;
    if (typeof decision !== "string" || !DECISIONS.has(decision)) {
      return problemResponse(422, "Unprocessable Entity", "decision must be attested, estimated, pending or delete");
    }
    const basis = parsed.value.basis;
    const confidence = parsed.value.confidence;
    let words: Record<string, string> | undefined;
    if (decision === "estimated") {
      const parsedBasis = basisObject(basis);
      if (parsedBasis instanceof Response) {
        return parsedBasis;
      }
      words = parsedBasis;
    } else {
      if (basis !== undefined && (typeof basis !== "string" || !BASIS_KINDS.has(basis))) {
        return problemResponse(422, "Unprocessable Entity", "basis is not a known basis kind");
      }
      if (confidence !== undefined && (typeof confidence !== "string" || !CONFIDENCES.has(confidence))) {
        return problemResponse(422, "Unprocessable Entity", "confidence is not a known confidence");
      }
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const index = asObject(await this.readJson(release, "index.json"));
    const items = asObjects(index.items);
    const item = items.find((entry) => entry.id === itemId);
    if (!item) {
      return problemResponse(404, "Not Found", "no such item");
    }
    const pending = await this.commands.pendingForAccount(account.account_id);
    const peopleFile = asObject(await this.readJson(release, "people.json"));
    const placesFile = asObject(await this.readJson(release, "places.json"));
    const transcripts = asObject(await this.readJson(release, "transcripts.json"));
    const text =
      typeof transcripts[itemId] === "string"
        ? (transcripts[itemId] as string)
        : typeof item.transcription === "string"
          ? item.transcription
          : "";
    const projection = (commands: readonly PendingCommand[]): IdentificationView =>
      new IdentificationView({
        itemId,
        item,
        items,
        people: asObjects(peopleFile.people),
        places: asObjects(placesFile.places),
        text,
        pending: commands,
        buildClaims: false,
      });
    const pre = projection(pending);
    if (!pre.hasRef(refId)) {
      const legacyRefs = ["people", "places", "orgs", "themes", "items"].flatMap((key) => asArray(item[key]));
      if (!legacyRefs.some((entry) => isJsonObject(entry) && entry.id === refId)) {
        return problemResponse(404, "Not Found", "no such item ref");
      }
    }
    const kind = asObjects(pre.item.people).some((ref) => ref.id === refId) ? "person" : "place";
    const preRecord = pre.recordFor(kind, refId);
    const payload: JsonObject = { ref_id: refId, decision };
    if (decision === "estimated" && words) {
      payload.basis = words;
    } else {
      if (basis !== undefined) {
        payload.basis = basis;
      }
      if (confidence !== undefined) {
        payload.confidence = confidence;
      }
    }
    const synthetic: PendingCommand = {
      command_id: "pending-decision",
      kind: "identity.decide",
      target_kind: "item",
      target_id: itemId,
      payload,
    };
    const post = projection([...pending, synthetic]);
    const postRecord = post.recordFor(kind, refId);
    const entity = postRecord ?? { id: refId, gone: true };
    const name = typeof preRecord?.name === "string" && preRecord.name ? preRecord.name : refId;
    const confirmed =
      preRecord !== undefined &&
      preRecord.status !== "proposed" &&
      preRecord.status !== "estimated" &&
      preRecord.status !== "rejected";
    const message = decisionReceipt(name, decision, words, confirmed);
    return this.commandBody(
      request,
      account,
      {
        kind: "identity.decide",
        targetKind: "item",
        targetId: itemId,
        payload,
        baseVersion: null,
        stateWrite: false,
      },
      { kind, entity, message, pending: post.pending },
    );
  }

  private async story(request: Request, account: Account, encodedId: string): Promise<Response> {
    const itemId = decodeSegment(encodedId);
    if (!itemId) {
      return problemResponse(400, "Bad Request", "invalid item id");
    }
    const replay = await this.replayExisting(account, request);
    if (replay) {
      return replay;
    }
    const parsed = await parseJsonBody(request);
    if (!parsed.ok) {
      return problemResponse(parsed.status, parsed.status === 413 ? "Payload Too Large" : "Bad Request", parsed.detail);
    }
    if (typeof parsed.value.text !== "string") {
      return problemResponse(400, "Bad Request", "text must be a string");
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const index = asObject(await this.readJson(release, "index.json"));
    const item = asArray(index.items)
      .filter(isJsonObject)
      .find((entry) => entry.id === itemId);
    if (!item) {
      return problemResponse(404, "Not Found", "no such item");
    }
    return this.commandBody(request, account, {
      kind: "item.story",
      targetKind: "item",
      targetId: itemId,
      payload: { text: parsed.value.text },
      baseVersion: null,
      stateWrite: false,
    });
  }
}
