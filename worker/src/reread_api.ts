/** The remote re-read route: TS row adjustment, the published view image, the VLM and the outbox command. */

import { Account } from "./account";
import { CommandStore, OperationRecord } from "./command_store";
import { base64Encode } from "./encoding";
import { jsonResponse, parseIfMatch, parseJsonBody, problemResponse } from "./http";
import { Logger } from "./logger";
import { ModelError, ModelVisionClient } from "./model_client";
import { R2Bucket } from "./r2";
import { RereadAnswerError, RereadEngine, RereadInputError } from "./reread";
import { RowAdjustments } from "./rows";
import { PublishedRelease, ReleaseStore } from "./release_store";

type JsonObject = Record<string, unknown>;

const MAX_REREAD_BODY = 1024 * 1024;
const VIEW_IMAGE_SHA = /^[a-f0-9]{64}$/;

function isJsonObject(value: unknown): value is JsonObject {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function asObject(value: unknown): JsonObject {
  return isJsonObject(value) ? value : {};
}

function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function decodeSegment(encoded: string): string | null {
  try {
    const value = decodeURIComponent(encoded);
    return value && !value.includes("\0") ? value : null;
  } catch {
    return null;
  }
}

interface PublishedPage {
  pageId: string;
  revision: number;
  reading: unknown;
}

export class RereadApi {
  private readonly engine: RereadEngine | null;

  constructor(
    private readonly releases: ReleaseStore,
    private readonly commands: CommandStore,
    private readonly archive: R2Bucket,
    model: ModelVisionClient | null,
    private readonly logger: Logger,
    private readonly nowIso: () => string,
  ) {
    this.engine = model ? new RereadEngine(model) : null;
  }

  async handle(request: Request, url: URL, account: Account): Promise<Response | null> {
    if (request.method.toUpperCase() !== "POST") {
      return null;
    }
    const match = /^\/api\/pages\/([^/]+)\/reread-requests$/.exec(url.pathname);
    if (!match) {
      return null;
    }
    try {
      return await this.postReread(request, account, match[1]);
    } catch (error) {
      this.logger.error(`reread: ${String(error)}`);
      return problemResponse(502, "Bad Gateway", "the remote re-read could not be handled");
    }
  }

  private accepted(record: OperationRecord): Response {
    const headers = new Headers();
    headers.set("Location", `/api/operations/${encodeURIComponent(record.command_id)}`);
    headers.set("Cache-Control", "no-store");
    return jsonResponse(
      {
        operation: record.command_id,
        status: record.outcome,
        reason: record.reason,
        received_at: record.received_at,
        applied_at: record.applied_at,
      },
      202,
      headers,
    );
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

  private async findPage(release: PublishedRelease, pageId: string): Promise<PublishedPage | null> {
    const batches = asObject(await this.readJson(release, "batches.json"));
    for (const batch of asArray(batches.batches).filter(isJsonObject)) {
      const batchId = String(batch.batch_id ?? "");
      let pageName = "";
      let pageIdFound = "";
      let entry: JsonObject | null = null;
      for (const [name, value] of Object.entries(asObject(batch.pages))) {
        const candidateEntry = asObject(value);
        const state = isJsonObject(candidateEntry.page) ? candidateEntry.page : {};
        const scan = asObject(candidateEntry.scan);
        const candidateId =
          typeof state.page_id === "string"
            ? state.page_id
            : typeof scan.page_id === "string"
              ? scan.page_id
              : `${batchId}/${name}`;
        if (candidateId === pageId || `${batchId}/${name}` === pageId) {
          pageName = name;
          pageIdFound = candidateId;
          entry = candidateEntry;
          break;
        }
      }
      if (!entry) {
        continue;
      }
      const state = isJsonObject(entry.page) ? entry.page : {};
      const revision = typeof state.revision === "number" && Number.isInteger(state.revision) ? state.revision : 0;
      let documentId = typeof entry.document_id === "string" ? entry.document_id : "";
      if (!documentId) {
        for (const document of asArray(batch.documents).filter(isJsonObject)) {
          if (asArray(document.pages).map(String).includes(pageName)) {
            documentId = typeof document.document_id === "string" ? document.document_id : "";
            break;
          }
        }
      }
      let reading: unknown = null;
      if (documentId) {
        const review = await this.readJson(release, `review/${documentId}.json`);
        if (isJsonObject(review)) {
          const reviewPage = asArray(review.pages)
            .filter(isJsonObject)
            .find((candidate) => asObject(candidate.page).page_id === pageIdFound);
          if (reviewPage) {
            reading = reviewPage.reading ?? null;
          }
        }
      }
      return { pageId: pageIdFound, revision, reading };
    }
    return null;
  }

  private async viewImageDataUrl(release: PublishedRelease, pageId: string): Promise<{ dataUrl: string } | Response> {
    const media = asObject(await this.readJson(release, "media.json"));
    const entry = asObject(asObject(media.pages)[pageId]);
    const sha = typeof entry.sha256 === "string" ? entry.sha256 : "";
    if (!VIEW_IMAGE_SHA.test(sha)) {
      return problemResponse(422, "Unprocessable Entity", "the page has no published view image to read");
    }
    const object = await this.archive.get(`media/${sha}`);
    if (!object) {
      return problemResponse(502, "Bad Gateway", "the published view image could not be read");
    }
    const bytes = new Uint8Array(await object.arrayBuffer());
    const contentType =
      typeof entry.content_type === "string" && entry.content_type
        ? entry.content_type
        : (object.httpMetadata?.contentType ?? "image/webp");
    return { dataUrl: `data:${contentType};base64,${base64Encode(bytes)}` };
  }

  private async postReread(request: Request, account: Account, encodedPage: string): Promise<Response> {
    const pageId = decodeSegment(encodedPage);
    if (!pageId) {
      return problemResponse(400, "Bad Request", "invalid page id");
    }
    const key = (request.headers.get("Idempotency-Key") ?? "").trim();
    if (!key || key.length > 200) {
      return problemResponse(400, "Bad Request", "Idempotency-Key header is required");
    }
    const replay = await this.commands.findByIdempotencyKey(account.account_id, key);
    if (replay) {
      return this.accepted(replay);
    }
    const parsed = await parseJsonBody(request, MAX_REREAD_BODY);
    if (!parsed.ok) {
      return problemResponse(parsed.status, parsed.status === 413 ? "Payload Too Large" : "Bad Request", parsed.detail);
    }
    if (!Array.isArray(parsed.value.lines)) {
      return problemResponse(400, "Bad Request", "lines must be a list of drawn row polylines");
    }
    let adjustments: RowAdjustments;
    try {
      adjustments = RowAdjustments.fromDict(parsed.value);
    } catch (error) {
      return problemResponse(
        422,
        "Unprocessable Entity",
        error instanceof Error ? error.message : "lines are not a valid row adjustment",
      );
    }
    if (!adjustments.lines.length) {
      return problemResponse(422, "Unprocessable Entity", "a remote re-read needs at least one drawn row line");
    }
    const rawIfMatch = request.headers.get("If-Match");
    if (!rawIfMatch) {
      return problemResponse(400, "Bad Request", "If-Match header is required for a remote re-read");
    }
    const version = parseIfMatch(rawIfMatch);
    if (version === null) {
      return problemResponse(400, "Bad Request", 'If-Match must be a quoted version, e.g. "3"');
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const page = await this.findPage(release, pageId);
    if (!page) {
      return problemResponse(404, "Not Found", "no such page");
    }
    if (version !== page.revision) {
      return problemResponse(412, "Precondition Failed", `the published version is ${page.revision}, not ${version}`);
    }
    if (!this.engine) {
      return problemResponse(
        503,
        "Service Unavailable",
        "the remote re-read needs the AI — no model client is configured",
      );
    }
    if (!isJsonObject(page.reading) || !Array.isArray(page.reading.words) || page.reading.words.length === 0) {
      return problemResponse(422, "Unprocessable Entity", "the page has no published words to re-read");
    }
    const image = await this.viewImageDataUrl(release, page.pageId);
    if (image instanceof Response) {
      return image;
    }
    let result;
    try {
      result = await this.engine.read(page.reading, adjustments, image.dataUrl);
    } catch (error) {
      if (error instanceof RereadInputError) {
        return problemResponse(422, "Unprocessable Entity", error.message);
      }
      if (error instanceof RereadAnswerError || error instanceof ModelError) {
        return problemResponse(502, "Bad Gateway", error.message);
      }
      throw error;
    }
    const record = await this.commands.create({
      actor_account_id: account.account_id,
      idempotency_key: key,
      kind: "page.reread",
      target_kind: "page",
      target_id: page.pageId,
      payload: { lines: adjustments.toDict().lines, texts: result.texts },
      base_version: page.revision,
      received_at: this.nowIso(),
    });
    return this.accepted(record);
  }
}
