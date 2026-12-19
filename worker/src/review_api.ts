/** The remote review model work: import-review chat and identify on the Worker, logged in D1. */

import { Account } from "./account";
import { CommandStore, PendingCommand } from "./command_store";
import { Identifier, Knowledge, IdentificationError } from "./identify";
import { jsonResponse, parseJsonBody, problemResponse } from "./http";
import { Logger } from "./logger";
import { MessageStore, MessageRow } from "./message_store";
import { ModelChatClient, ModelError } from "./model_client";
import { PublishedRelease, ReleaseStore } from "./release_store";
import {
  ReviewContext,
  ReviewError,
  ReviewItem,
  ReviewMessage,
  ReviewPerson,
  ReviewVerdict,
  confirmationMessage,
  investigate,
  JsonObjectError,
  reviewMessage,
} from "./review";
import { ImportReviewView } from "./review/import_review_view";

type JsonObject = Record<string, unknown>;

const IMPORT_DECISIONS = new Set(["attested", "estimated", "pending", "delete"]);

function decodeSegment(encoded: string): string | null {
  try {
    const value = decodeURIComponent(encoded);
    return value && !value.includes("\0") ? value : null;
  } catch {
    return null;
  }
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

export class ReviewApi {
  constructor(
    private readonly releases: ReleaseStore,
    private readonly commands: CommandStore,
    private readonly messages: MessageStore,
    private readonly model: ModelChatClient | null,
    private readonly logger: Logger,
    private readonly nowIso: () => string,
  ) {}

  async handle(request: Request, url: URL, account: Account): Promise<Response | null> {
    const path = url.pathname;
    const method = request.method.toUpperCase();
    if (method !== "POST") {
      return null;
    }
    const sessionMatch = /^\/api\/review-sessions\/([^/]+)\/messages$/.exec(path);
    if (sessionMatch) {
      try {
        return await this.postMessage(request, account, sessionMatch[1]);
      } catch (error) {
        this.logger.error(`review chat: ${String(error)}`);
        return problemResponse(502, "Bad Gateway", "the review message could not be handled");
      }
    }
    const startMatch = /^\/api\/review-sessions\/([^/]+)\/start$/.exec(path);
    if (startMatch) {
      try {
        return await this.startReview(account, startMatch[1]);
      } catch (error) {
        this.logger.error(`review start: ${String(error)}`);
        return problemResponse(502, "Bad Gateway", "the review walk could not be started");
      }
    }
    const decisionMatch = /^\/api\/review-sessions\/([^/]+)\/decisions$/.exec(path);
    if (decisionMatch) {
      try {
        return await this.decideReview(request, account, decisionMatch[1]);
      } catch (error) {
        this.logger.error(`review decision: ${String(error)}`);
        return problemResponse(502, "Bad Gateway", "the review decision could not be handled");
      }
    }
    const identifyMatch = /^\/api\/items\/([^/]+)\/identify-requests$/.exec(path);
    if (identifyMatch) {
      try {
        return await this.identifyRequest(request, account, identifyMatch[1]);
      } catch (error) {
        this.logger.error(`identify: ${String(error)}`);
        return problemResponse(502, "Bad Gateway", "the identification request could not be handled");
      }
    }
    return null;
  }

  private publicRow(row: MessageRow): JsonObject {
    return {
      session_id: row.session_id,
      ordinal: row.ordinal,
      request_key: row.request_key,
      role: row.role,
      actor_account_id: row.actor_account_id,
      text: row.text,
      created_at: row.created_at,
    };
  }

  private async responseFor(
    sessionId: string,
    userRow: MessageRow,
    assistantRow: MessageRow | null,
    verdict?: ReviewVerdict,
  ): Promise<Response> {
    const body: JsonObject = {
      ok: true,
      session_id: sessionId,
      message: this.publicRow(userRow),
      assistant: assistantRow ? this.publicRow(assistantRow) : null,
      reply: assistantRow?.text ?? null,
    };
    if (verdict) {
      body.relevant = verdict.relevant;
      body.contradiction = verdict.contradiction.toDict();
      body.confidence = verdict.confidence;
      body.note = verdict.note;
      body.findings = verdict.findings.map((finding) => finding.toDict());
      body.question = verdict.question;
    }
    return jsonResponse(body, 200);
  }

  private async existingReply(sessionId: string, existing: MessageRow): Promise<MessageRow | null> {
    if (existing.session_id !== sessionId) {
      return null;
    }
    const later = await this.messages.messages(sessionId, existing.ordinal);
    return later.length && later[0].ordinal === existing.ordinal + 1 && later[0].role === "assistant" ? later[0] : null;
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

  private async postMessage(request: Request, account: Account, encodedSession: string): Promise<Response> {
    const sessionId = decodeSegment(encodedSession);
    if (!sessionId) {
      return problemResponse(400, "Bad Request", "invalid review session id");
    }
    const key = (request.headers.get("Idempotency-Key") ?? "").trim();
    if (!key || key.length > 200) {
      return problemResponse(400, "Bad Request", "Idempotency-Key header is required");
    }
    const parsed = await parseJsonBody(request);
    if (!parsed.ok) {
      return problemResponse(parsed.status, parsed.status === 413 ? "Payload Too Large" : "Bad Request", parsed.detail);
    }
    const text = parsed.value.text;
    if (typeof text !== "string" || !text.trim()) {
      return problemResponse(400, "Bad Request", "text is required");
    }
    const stagedRole = parsed.value.role;
    if (stagedRole !== undefined && stagedRole !== "user" && stagedRole !== "assistant") {
      return problemResponse(400, "Bad Request", "role must be user or assistant");
    }
    const existing = await this.messages.findByRequestKey(account.account_id, key);
    if (existing) {
      const assistant = await this.existingReply(sessionId, existing);
      return this.responseFor(sessionId, existing, assistant);
    }
    const now = this.nowIso();
    const session = await this.messages.ensureSession(sessionId, account.account_id, now, {
      kind: typeof parsed.value.kind === "string" ? parsed.value.kind : undefined,
      subject_kind: typeof parsed.value.subject_kind === "string" ? parsed.value.subject_kind : undefined,
      subject_id: typeof parsed.value.subject_id === "string" ? parsed.value.subject_id : null,
    });
    if (stagedRole === "user" || stagedRole === "assistant") {
      const row = await this.messages.appendMessage({
        session_id: sessionId,
        role: stagedRole,
        actor_account_id: stagedRole === "assistant" ? null : account.account_id,
        text,
        request_key: key,
        created_at: now,
      });
      await this.messages.touchSession(sessionId, now);
      return jsonResponse(
        { ok: true, session_id: sessionId, message: this.publicRow(row), assistant: null, reply: null },
        200,
      );
    }
    const personId =
      typeof parsed.value.person_id === "string" && parsed.value.person_id.trim()
        ? parsed.value.person_id.trim()
        : session.subject_kind === "person" && session.subject_id
          ? session.subject_id
          : null;
    if (!personId) {
      const userRow = await this.messages.appendMessage({
        session_id: sessionId,
        role: "user",
        actor_account_id: account.account_id,
        text,
        request_key: key,
        created_at: now,
      });
      await this.messages.touchSession(sessionId, now);
      return this.responseFor(sessionId, userRow, null);
    }
    if (!this.model) {
      return problemResponse(503, "Service Unavailable", "the AI isn't configured on this server");
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const context = await this.reviewContext(release, personId);
    if (context instanceof Response) {
      return context;
    }
    const history = await this.messages.messages(sessionId, 0);
    const userRow = await this.messages.appendMessage({
      session_id: sessionId,
      role: "user",
      actor_account_id: account.account_id,
      text,
      request_key: key,
      created_at: now,
    });
    await this.messages.touchSession(sessionId, now);
    const historyMessages: ReviewMessage[] = history.map((row) => ({
      role: row.role === "user" ? "user" : row.role === "system" ? "system" : "assistant",
      text: row.text,
      when: row.created_at,
      thinking: row.thinking,
    }));
    let verdict: ReviewVerdict;
    try {
      verdict = await investigate(this.model, {
        text,
        person: context.person,
        who: account.email.split("@", 1)[0],
        facts: context.facts,
        history: historyMessages,
        warn: (message) => this.logger.warn(message),
      });
    } catch (error) {
      if (error instanceof ReviewError || error instanceof ModelError || error instanceof JsonObjectError) {
        return problemResponse(422, "Unprocessable Entity", error.message);
      }
      throw error;
    }
    const assistantText = reviewMessage(verdict, context.person);
    const assistantRow = await this.messages.appendMessage({
      session_id: sessionId,
      role: "assistant",
      actor_account_id: null,
      text: assistantText,
      thinking: JSON.stringify(verdict.trace.map((step) => step.toDict())),
      request_key: null,
      created_at: this.nowIso(),
    });
    await this.messages.touchSession(sessionId, this.nowIso());
    return this.responseFor(sessionId, userRow, assistantRow, verdict);
  }

  private async startReview(account: Account, encodedSession: string): Promise<Response> {
    const sessionId = decodeSegment(encodedSession);
    if (!sessionId) {
      return problemResponse(400, "Bad Request", "invalid review session id");
    }
    const release = await this.currentRelease();
    const imports = release instanceof Response ? {} : asObject(await this.readJson(release, "imports.json"));
    const releaseSession = asArray(imports.imports)
      .filter(isJsonObject)
      .find((session) => session.id === sessionId);
    const d1Session = await this.messages.session(sessionId);
    if (!releaseSession && !d1Session) {
      return problemResponse(404, "Not Found", `no import session ${sessionId}`);
    }
    if (release instanceof Response) {
      return release;
    }
    const d1Rows = await this.messages.messages(sessionId, 0);
    const attempts = asArray(releaseSession?.attempts).filter(isJsonObject);
    const latest = attempts.length ? attempts[attempts.length - 1] : null;
    const releaseMessages = attempts.flatMap((attempt) => asArray(attempt.messages).filter(isJsonObject));
    const pendingRows = d1Rows.filter((row) => row.ordinal > releaseMessages.length);
    const latestFinished = latest
      ? asArray(latest.decisions)
          .filter(isJsonObject)
          .some((decision) => decision.last === true)
      : false;
    const baseLines = latestFinished
      ? []
      : asArray(latest?.messages ?? latest?.transcript)
          .filter(isJsonObject)
          .map((message) => String(message.text ?? ""));
    return jsonResponse(
      {
        ok: true,
        messages: [...baseLines, ...pendingRows.map((row) => row.text)],
      },
      200,
    );
  }

  private async decideReview(request: Request, account: Account, encodedSession: string): Promise<Response> {
    const sessionId = decodeSegment(encodedSession);
    if (!sessionId) {
      return problemResponse(400, "Bad Request", "invalid review session id");
    }
    const key = (request.headers.get("Idempotency-Key") ?? "").trim();
    if (!key || key.length > 200) {
      return problemResponse(400, "Bad Request", "Idempotency-Key header is required");
    }
    const parsed = await parseJsonBody(request);
    if (!parsed.ok) {
      return problemResponse(parsed.status, parsed.status === 413 ? "Payload Too Large" : "Bad Request", parsed.detail);
    }
    const personId = parsed.value.person_id;
    if (typeof personId !== "string" || !personId.trim()) {
      return problemResponse(400, "Bad Request", "person_id is required");
    }
    const decision = parsed.value.decision;
    if (typeof decision !== "string" || !IMPORT_DECISIONS.has(decision)) {
      return problemResponse(422, "Unprocessable Entity", "decision must be attested, estimated, pending or delete");
    }
    const basis = parsed.value.basis;
    if (basis !== undefined && basis !== null && !isJsonObject(basis)) {
      return problemResponse(422, "Unprocessable Entity", "basis must be an object");
    }
    if (decision === "estimated") {
      if (!isJsonObject(basis) || typeof basis.text !== "string" || !basis.text.trim()) {
        return problemResponse(422, "Unprocessable Entity", "estimated needs a basis with the family's words");
      }
    }
    const normalizedBasis = isJsonObject(basis) ? (JSON.parse(JSON.stringify(basis)) as JsonObject) : null;
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const imports = asObject(await this.readJson(release, "imports.json"));
    const sessions = asArray(imports.imports).filter(isJsonObject);
    const releaseSession = sessions.find((session) => session.id === sessionId);
    const d1Session = await this.messages.session(sessionId);
    if (!releaseSession && !d1Session) {
      return problemResponse(404, "Not Found", `no import session ${sessionId}`);
    }
    const peopleFile = asObject(await this.readJson(release, "people.json"));
    const rawPeople = asArray(peopleFile.people).filter(isJsonObject);
    const now = this.nowIso();
    const when = now.slice(0, 10);
    const existing = await this.commands.findByIdempotencyKey(account.account_id, key);
    const pending = await this.commands.pendingForAccount(account.account_id);
    const usablePending = existing ? pending.filter((command) => command.command_id !== existing.command_id) : pending;
    const payload: JsonObject = {
      session_id: sessionId,
      person_id: personId.trim(),
      decision,
      when,
    };
    if (normalizedBasis) {
      payload.basis = normalizedBasis;
    }
    const commandPayload = existing ? existing.payload : payload;
    const projection = (commands: typeof pending): ImportReviewView =>
      new ImportReviewView({ people: rawPeople, sessions, pending: commands });
    const pre = projection(usablePending);
    const synthetic: PendingCommand = {
      command_id: existing?.command_id ?? "pending-review-decision",
      kind: "review.decide",
      target_kind: "person",
      target_id: personId.trim(),
      payload: commandPayload,
    };
    const post = projection([...usablePending, synthetic]);
    const prePerson = pre.person(personId.trim());
    const postPerson = post.person(personId.trim());
    const entity =
      decision === "delete" ? (prePerson ? { id: personId.trim(), gone: true } : null) : (postPerson ?? null);
    const name = typeof prePerson?.name === "string" && prePerson.name ? prePerson.name : personId.trim();
    const basisForMessage =
      isJsonObject(commandPayload.basis) && typeof commandPayload.basis.text === "string"
        ? { text: commandPayload.basis.text }
        : null;
    const message = confirmationMessage(name, decision, basisForMessage);
    const responseExtra = { person: entity, message, pending: post.pendingPeople() };
    if (existing) {
      return this.accepted(existing.command_id, {
        operation: existing.command_id,
        status: existing.outcome,
        reason: existing.reason,
        received_at: existing.received_at,
        applied_at: existing.applied_at,
        ...responseExtra,
      });
    }
    const record = await this.commands.create({
      actor_account_id: account.account_id,
      idempotency_key: key,
      kind: "review.decide",
      target_kind: "person",
      target_id: personId.trim(),
      payload: commandPayload,
      base_version: null,
      received_at: now,
    });
    await this.messages.ensureSession(sessionId, account.account_id, now, {
      kind: "import-review",
      subject_kind: "batch",
      subject_id: null,
    });
    await this.messages.appendMessage({
      session_id: sessionId,
      role: "assistant",
      actor_account_id: null,
      text: message,
      request_key: null,
      created_at: now,
    });
    await this.messages.touchSession(sessionId, now);
    return this.accepted(record.command_id, {
      operation: record.command_id,
      status: record.outcome,
      reason: record.reason,
      received_at: record.received_at,
      applied_at: record.applied_at,
      ...responseExtra,
    });
  }

  private async reviewContext(
    release: PublishedRelease,
    personId: string,
  ): Promise<{ person: ReviewPerson; facts: ReviewContext } | Response> {
    const peopleFile = asObject(await this.readJson(release, "people.json"));
    const rawPeople = asArray(peopleFile.people).filter(isJsonObject);
    const rawPerson = rawPeople.find((person) => person.id === personId);
    if (!rawPerson) {
      return problemResponse(404, "Not Found", `no person ${personId}`);
    }
    const person = ReviewPerson.fromRaw(rawPerson);
    const index = asObject(await this.readJson(release, "index.json"));
    const transcripts = asObject(await this.readJson(release, "transcripts.json"));
    const needles = [person.name.toLowerCase(), person.firstName().toLowerCase()];
    const items: ReviewItem[] = [];
    for (const rawItem of asArray(index.items).filter(isJsonObject)) {
      if (rawItem.status !== "catalogued") {
        continue;
      }
      const itemId = String(rawItem.id ?? "");
      const story = String(rawItem.story ?? "").trim();
      const transcript = String(transcripts[itemId] ?? rawItem.transcription ?? "");
      const refs = asArray(rawItem.people)
        .filter(isJsonObject)
        .map((ref) => String(ref.id ?? ""));
      const involved = refs.includes(personId);
      let itemText = "";
      if (involved || needles.some((needle) => story.toLowerCase().includes(needle))) {
        itemText = transcript || story;
      } else if (needles.some((needle) => transcript.toLowerCase().includes(needle))) {
        itemText = transcript;
      }
      if (!itemText) {
        continue;
      }
      items.push(
        new ReviewItem({
          id: itemId,
          title: String(rawItem.title ?? ""),
          story: itemText,
          transcriptionStatus: typeof rawItem.transcription_status === "string" ? rawItem.transcription_status : null,
          people: refs,
        }),
      );
    }
    return {
      person,
      facts: new ReviewContext({
        people: rawPeople.map((raw) => ReviewPerson.fromRaw(raw)),
        items,
        relationships: asArray(peopleFile.relationships).filter(isJsonObject),
      }),
    };
  }

  private async identifyRequest(request: Request, account: Account, encodedItem: string): Promise<Response> {
    const itemId = decodeSegment(encodedItem);
    if (!itemId) {
      return problemResponse(400, "Bad Request", "invalid item id");
    }
    const key = (request.headers.get("Idempotency-Key") ?? "").trim();
    if (!key || key.length > 200) {
      return problemResponse(400, "Bad Request", "Idempotency-Key header is required");
    }
    const replay = await this.commands.findByIdempotencyKey(account.account_id, key);
    if (replay) {
      return this.accepted(replay.command_id, {
        operation: replay.command_id,
        status: replay.outcome,
        reason: replay.reason,
        received_at: replay.received_at,
        applied_at: replay.applied_at,
      });
    }
    const rawBody = await request.text();
    if (rawBody.trim()) {
      let body: unknown;
      try {
        body = JSON.parse(rawBody);
      } catch {
        return problemResponse(400, "Bad Request", "request body must be valid JSON");
      }
      if (!isJsonObject(body)) {
        return problemResponse(400, "Bad Request", "request body must be a JSON object");
      }
    }
    const release = await this.currentRelease();
    if (release instanceof Response) {
      return release;
    }
    const index = asObject(await this.readJson(release, "index.json"));
    const item = asArray(index.items)
      .filter(isJsonObject)
      .find((entry) => entry.id === itemId);
    if (!item || item.type !== "document") {
      return problemResponse(404, "Not Found", "no such document");
    }
    if (item.identified === true) {
      return jsonResponse({ ok: true, item_id: itemId, already_identified: true }, 200);
    }
    const pending = await this.commands.pendingForAccount(account.account_id);
    const existingIdentify = pending.find(
      (command) => command.kind === "item.identify" && command.target_id === itemId,
    );
    if (existingIdentify) {
      const record = await this.commands.findById(existingIdentify.command_id);
      if (record) {
        return this.accepted(record.command_id, {
          operation: record.command_id,
          status: record.outcome,
          reason: record.reason,
          received_at: record.received_at,
          applied_at: record.applied_at,
        });
      }
    }
    if (!this.model) {
      return problemResponse(
        503,
        "Service Unavailable",
        "the identification needs the AI — no model client is configured",
      );
    }
    const transcripts = asObject(await this.readJson(release, "transcripts.json"));
    const text = String(transcripts[itemId] ?? item.transcription ?? "");
    if (!text.trim()) {
      return problemResponse(422, "Unprocessable Entity", `${itemId} has no transcription to identify`);
    }
    const peopleFile = asObject(await this.readJson(release, "people.json"));
    const placesFile = asObject(await this.readJson(release, "places.json"));
    const knowledge = new Knowledge({
      people: asArray(peopleFile.people).filter(isJsonObject),
      places: asArray(placesFile.places).filter(isJsonObject),
    });
    let identification;
    try {
      identification = await new Identifier({
        item: { id: itemId, title: String(item.title ?? ""), date: String(item.date ?? "") },
        text,
        knowledge,
      }).read(this.model);
    } catch (error) {
      if (error instanceof IdentificationError || error instanceof ModelError || error instanceof JsonObjectError) {
        return problemResponse(502, "Bad Gateway", error.message);
      }
      throw error;
    }
    const record = await this.commands.create({
      actor_account_id: account.account_id,
      idempotency_key: key,
      kind: "item.identify",
      target_kind: "item",
      target_id: itemId,
      payload: identification.toDict(),
      base_version: null,
      received_at: this.nowIso(),
    });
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
}
