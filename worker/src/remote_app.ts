/** The remote backend app: OAuth routes, the session gate and the internal account API. */

import { Account, AccountRole } from "./account";
import { AccountStore } from "./account_store";
import { CommandStore } from "./command_store";
import { WorkerConfig } from "./config";
import { deleteCookieHeader, readCookie, serializeCookie } from "./cookies";
import { isoAt, randomToken } from "./encoding";
import { escapeHtml, jsonResponse, parseJsonBody, problemResponse } from "./http";
import { Logger } from "./logger";
import { MessageStore } from "./message_store";
import { ModelChatClient, ModelClient, ModelVisionClient } from "./model_client";
import { GoogleOAuth, OAuthError } from "./oauth";
import { OAuthRequest, OAuthStateCodec } from "./oauth_state";
import { ReadApi } from "./read_api";
import { ReleaseStore } from "./release_store";
import { RereadApi } from "./reread_api";
import { ReviewApi } from "./review_api";
import { SESSION_TTL_SECONDS, SessionStore } from "./session_store";
import { WriteApi } from "./write_api";

export type { Logger } from "./logger";

export interface RemoteAppDeps {
  fetchImpl?: typeof fetch;
  modelFetchImpl?: typeof fetch;
  modelClient?: ModelChatClient;
  visionClient?: ModelVisionClient;
  nowMs?: () => number;
  logger?: Logger;
}

function isVisionClient(value: ModelChatClient | null): value is ModelChatClient & ModelVisionClient {
  return value !== null && typeof (value as Partial<ModelVisionClient>).vision === "function";
}

const OAUTH_STATE_COOKIE = "loft_oauth";
const SESSION_COOKIE = "session";
const OAUTH_STATE_TTL_SECONDS = 10 * 60;
const ACCOUNT_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{1,63}$/;
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const PERSON_ID_RE = /^[a-z][a-z0-9-]*$/;

function constantTimeEqual(left: string, right: string): boolean {
  let difference = left.length ^ right.length;
  const length = Math.max(left.length, right.length);
  for (let index = 0; index < length; index += 1) {
    difference |= (left.charCodeAt(index) || 0) ^ (right.charCodeAt(index) || 0);
  }
  return difference === 0;
}

function bearerAuthorizes(header: string | null, expected: string): boolean {
  if (!header) {
    return false;
  }
  const space = header.indexOf(" ");
  if (space <= 0) {
    return false;
  }
  const scheme = header.slice(0, space).toLowerCase();
  if (scheme !== "bearer") {
    return false;
  }
  return constantTimeEqual(header.slice(space + 1).trim(), expected);
}

export class RemoteApp {
  private readonly accounts: AccountStore;
  private readonly sessions: SessionStore;
  private readonly releases: ReleaseStore;
  private readonly commands: CommandStore;
  private readonly messages: MessageStore;
  private readonly reads: ReadApi;
  private readonly writes: WriteApi;
  private readonly reviewApi: ReviewApi;
  private readonly rereadApi: RereadApi;
  private readonly oauth: GoogleOAuth;
  private readonly stateCodec: OAuthStateCodec;
  private readonly fetchImpl: typeof fetch;
  private readonly nowMs: () => number;
  private readonly logger: Logger;

  constructor(
    private readonly config: WorkerConfig,
    deps: RemoteAppDeps = {},
  ) {
    this.fetchImpl = deps.fetchImpl ?? ((input, init) => fetch(input, init));
    this.nowMs = deps.nowMs ?? (() => Date.now());
    this.logger = deps.logger ?? console;
    this.accounts = new AccountStore(config.db);
    this.sessions = new SessionStore(config.db);
    this.releases = new ReleaseStore(config.archive);
    this.commands = new CommandStore(config.db);
    this.messages = new MessageStore(config.db);
    this.reads = new ReadApi(config, this.releases, this.commands, this.logger);
    this.writes = new WriteApi(this.releases, this.commands, () => isoAt(this.nowMs()));
    const modelClient =
      deps.modelClient ??
      (config.aiConfigured
        ? new ModelClient(
            { baseUrl: config.openaiBaseUrl, apiKey: config.openaiApiKey },
            deps.modelFetchImpl ?? this.fetchImpl,
            undefined,
            (message) => this.logger.warn(message),
          )
        : null);
    this.reviewApi = new ReviewApi(this.releases, this.commands, this.messages, modelClient, this.logger, () =>
      isoAt(this.nowMs()),
    );
    const visionClient = deps.visionClient ?? (isVisionClient(modelClient) ? modelClient : null);
    this.rereadApi = new RereadApi(this.releases, this.commands, this.config.archive, visionClient, this.logger, () =>
      isoAt(this.nowMs()),
    );
    this.oauth = new GoogleOAuth({
      clientId: config.googleClientId,
      clientSecret: config.googleClientSecret,
      publicUrl: config.publicUrl,
      fetchImpl: this.fetchImpl,
      nowMs: () => this.nowMs(),
    });
    this.stateCodec = new OAuthStateCodec(config.sessionSecret);
  }

  async handle(request: Request): Promise<Response> {
    const url = new URL(request.url);
    const method = request.method.toUpperCase();
    if (url.pathname === "/" && method === "GET") {
      return this.landing(request);
    }
    if (url.pathname === "/health" && method === "GET") {
      return jsonResponse({ ok: true });
    }
    if (url.pathname === "/auth/google" && method === "GET") {
      return this.login();
    }
    if (url.pathname === "/auth/callback" && method === "GET") {
      return this.callback(request, url);
    }
    if (url.pathname === "/auth/logout" && method === "POST") {
      return this.logout(request);
    }
    if (url.pathname === "/api/auth/login" && method === "GET") {
      return jsonResponse({ auth_url: `${this.config.publicUrl}/auth/google` });
    }
    if (url.pathname === "/api/auth/me" && method === "GET") {
      return this.me(request);
    }
    if (url.pathname === "/api/auth/logout" && method === "POST") {
      return this.logout(request);
    }
    if (url.pathname.startsWith("/internal/")) {
      return this.internal(request, url, method);
    }
    if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/img/")) {
      return this.gated(request, url, method);
    }
    return problemResponse(404, "Not Found", `no route for ${method} ${url.pathname}`);
  }

  private async landing(request: Request): Promise<Response> {
    const cookie = request.headers.get("Cookie");
    const sessionId = readCookie(cookie, SESSION_COOKIE);
    let signedInEmail: string | null = null;
    if (sessionId) {
      const session = await this.sessions.active(sessionId, this.nowMs());
      if (session) {
        const account = await this.accounts.byId(session.account_id);
        if (account && account.status === "active") {
          signedInEmail = account.email;
        }
      }
    }
    const body = signedInEmail
      ? `<p class="signed-in">Signed in as ${escapeHtml(signedInEmail)}.</p>
         <p>The remote app is not published yet.</p>
         <form method="post" action="/auth/logout"><button type="submit">Sign out</button></form>`
      : `<p>The remote app is not published yet.</p>
         <p><a href="/auth/google">Sign in with Google</a></p>`;
    const html = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" href="data:,">
  <title>The Loft</title>
  <style>
    body { font: 16px/1.5 system-ui, sans-serif; max-width: 32rem; margin: 4rem auto; padding: 0 1rem; color: #222; }
    a, button { font: inherit; }
  </style>
</head>
<body>
  <h1>The Loft</h1>
  ${body}
</body>
</html>`;
    const headers = new Headers();
    headers.set("Content-Type", "text/html; charset=utf-8");
    headers.set("Cache-Control", "no-store");
    return new Response(html, { status: 200, headers });
  }

  private async login(): Promise<Response> {
    const state = randomToken(32);
    const verifier = randomToken(32);
    const nonce = randomToken(24);
    const challenge = await this.oauth.pkceChallenge(verifier);
    const request: OAuthRequest = {
      state,
      verifier,
      nonce,
      expires_at: Math.floor(this.nowMs() / 1000) + OAUTH_STATE_TTL_SECONDS,
    };
    const cookieValue = await this.stateCodec.encode(request);
    const headers = new Headers();
    headers.set("Location", this.oauth.authorizationUrl(state, challenge, nonce));
    headers.set("Cache-Control", "no-store");
    headers.append(
      "Set-Cookie",
      serializeCookie(OAUTH_STATE_COOKIE, cookieValue, {
        maxAgeSeconds: OAUTH_STATE_TTL_SECONDS,
        path: "/auth",
        httpOnly: true,
        secure: true,
        sameSite: "Lax",
      }),
    );
    return new Response(null, { status: 302, headers });
  }

  private async callback(request: Request, url: URL): Promise<Response> {
    const headers = new Headers();
    headers.set("Cache-Control", "no-store");
    headers.append("Set-Cookie", deleteCookieHeader(OAUTH_STATE_COOKIE, "/auth"));
    const failure = (status: number, title: string, detail: string): Response =>
      problemResponse(status, title, detail, headers);

    const googleError = url.searchParams.get("error");
    if (googleError) {
      this.logger.warn(`remote auth: Google refused the sign-in: ${googleError}`);
      return failure(400, "Bad Request", `Google sign-in was refused: ${googleError}`);
    }
    const code = url.searchParams.get("code") ?? "";
    const state = url.searchParams.get("state") ?? "";
    const cookie = request.headers.get("Cookie");
    const encodedState = readCookie(cookie, OAUTH_STATE_COOKIE) ?? "";
    const pending = await this.stateCodec.decode(encodedState, this.nowMs());
    if (!pending || !state || !code || !constantTimeEqual(pending.state, state)) {
      this.logger.warn("remote auth: refused callback with a missing or mismatched OAuth state");
      return failure(400, "Bad Request", "the sign-in state is missing or expired");
    }
    let identity: { email: string; subject: string };
    try {
      const idToken = await this.oauth.exchangeCode(code, pending.verifier);
      identity = await this.oauth.verifyIdToken(idToken, pending.nonce);
    } catch (error) {
      if (error instanceof OAuthError) {
        this.logger.warn(`remote auth: Google sign-in could not be verified: ${error.message}`);
        return failure(401, "Unauthorized", error.message);
      }
      this.logger.error(`remote auth: Google sign-in failed: ${String(error)}`);
      return failure(502, "Bad Gateway", "Google sign-in could not be completed");
    }

    const existing = await this.accounts.byEmail(identity.email);
    if (!existing) {
      this.logger.warn(`remote auth: refused sign-in for ${identity.email} — not an invited account`);
      return failure(403, "Forbidden", "this account is not invited to the archive");
    }
    if (existing.status === "disabled") {
      this.logger.warn(`remote auth: refused sign-in for ${identity.email} — the account is disabled`);
      return failure(403, "Forbidden", "this account is disabled");
    }
    if (existing.subject && existing.subject !== identity.subject) {
      this.logger.warn(
        `remote auth: refused sign-in for ${identity.email} — Google identity does not match the bound subject`,
      );
      return failure(403, "Forbidden", "this account is bound to a different Google identity");
    }
    const bound = await this.accounts.bySubject(identity.subject);
    if (bound && bound.account_id !== existing.account_id) {
      this.logger.warn(
        `remote auth: refused sign-in for ${identity.email} — Google identity is already bound to another account`,
      );
      return failure(409, "Conflict", "this Google identity is already bound to another account");
    }

    const nowMs = this.nowMs();
    let account: Account | null;
    try {
      account = await this.accounts.recordSignIn(existing.account_id, identity.subject, isoAt(nowMs));
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      if (detail.includes("UNIQUE")) {
        this.logger.warn(
          `remote auth: refused sign-in for ${identity.email} — Google identity is already bound to another account`,
        );
        return failure(409, "Conflict", "this Google identity is already bound to another account");
      }
      throw error;
    }
    if (!account) {
      this.logger.error(`remote auth: account ${existing.account_id} vanished during sign-in`);
      return failure(500, "Internal Server Error", "the account could not be activated");
    }
    const session = await this.sessions.start(account.account_id, nowMs);
    headers.set("Location", `${this.config.publicUrl}/`);
    headers.append(
      "Set-Cookie",
      serializeCookie(SESSION_COOKIE, session.session_id, {
        maxAgeSeconds: SESSION_TTL_SECONDS,
        path: "/",
        httpOnly: true,
        secure: true,
        sameSite: "Lax",
      }),
    );
    return new Response(null, { status: 302, headers });
  }

  private async logout(request: Request): Promise<Response> {
    const cookie = request.headers.get("Cookie");
    const sessionId = readCookie(cookie, SESSION_COOKIE);
    if (sessionId) {
      await this.sessions.revoke(sessionId, this.nowMs());
    }
    const headers = new Headers();
    headers.set("Cache-Control", "no-store");
    headers.append("Set-Cookie", deleteCookieHeader(SESSION_COOKIE, "/"));
    return jsonResponse({ ok: true }, 200, headers);
  }

  private async me(request: Request): Promise<Response> {
    const headers = new Headers();
    headers.set("Cache-Control", "no-store");
    const sessionId = readCookie(request.headers.get("Cookie"), SESSION_COOKIE);
    if (!sessionId) {
      return jsonResponse({ authenticated: false }, 200, headers);
    }
    const session = await this.sessions.active(sessionId, this.nowMs());
    if (!session) {
      return jsonResponse({ authenticated: false }, 200, headers);
    }
    const account = await this.accounts.byId(session.account_id);
    if (!account || account.status !== "active") {
      return jsonResponse({ authenticated: false }, 200, headers);
    }
    return jsonResponse(this.identityWire(account), 200, headers);
  }

  private identityWire(account: Account): Record<string, unknown> {
    return {
      authenticated: true,
      email: account.email,
      name: account.email.split("@", 1)[0],
      picture: "",
      person: account.person_id,
      is_family: true,
    };
  }

  private async gated(request: Request, url: URL, method: string): Promise<Response> {
    const cookie = request.headers.get("Cookie");
    const sessionId = readCookie(cookie, SESSION_COOKIE);
    if (!sessionId) {
      return problemResponse(401, "Unauthorized", "sign in to use the archive");
    }
    const session = await this.sessions.active(sessionId, this.nowMs());
    if (!session) {
      return problemResponse(401, "Unauthorized", "sign in to use the archive");
    }
    const account = await this.accounts.byId(session.account_id);
    if (!account || account.status !== "active") {
      if (account) {
        this.logger.warn(`remote auth: refused session for ${account.email} — the account is disabled`);
      }
      return problemResponse(403, "Forbidden", "this account is disabled");
    }
    if (method === "GET" && url.pathname.startsWith("/img/")) {
      return this.reads.image(request, url);
    }
    if (method === "GET" && url.pathname.startsWith("/api/")) {
      const response = await this.reads.handle(request, url, account);
      if (response) {
        return response;
      }
    }
    if (method !== "GET" && url.pathname.startsWith("/api/")) {
      try {
        const response = await this.reviewApi.handle(request, url, account);
        if (response) {
          return response;
        }
        const rereadResponse = await this.rereadApi.handle(request, url, account);
        if (rereadResponse) {
          return rereadResponse;
        }
        const writeResponse = await this.writes.handle(request, url, account);
        if (writeResponse) {
          return writeResponse;
        }
      } catch (error) {
        this.logger.error(`write api: ${String(error)}`);
        return problemResponse(502, "Bad Gateway", "the write could not be queued");
      }
    }
    return problemResponse(404, "Not Found", `no route for ${method} ${url.pathname}`);
  }

  private async internal(request: Request, url: URL, method: string): Promise<Response> {
    if (!bearerAuthorizes(request.headers.get("Authorization"), this.config.workerServiceToken)) {
      return problemResponse(401, "Unauthorized", "a valid service token is required");
    }
    if (url.pathname === "/internal/release" && method === "GET") {
      const release = await this.releases.current();
      if (!release) {
        return problemResponse(404, "Not Found", "no read-model release has been published");
      }
      return jsonResponse({
        release: release.manifest.release,
        seq: release.manifest.seq,
        published_at: release.manifest.published_at,
      });
    }
    if (url.pathname === "/internal/outbox" && method === "GET") {
      return this.outboxSince(url);
    }
    if (url.pathname === "/internal/messages" && method === "GET") {
      return this.messagesSince(url);
    }
    const resultMatch = /^\/internal\/outbox\/([^/]+)\/result$/.exec(url.pathname);
    if (resultMatch && method === "POST") {
      return this.commandResult(request, resultMatch[1]);
    }
    if (url.pathname === "/internal/accounts" && method === "GET") {
      const since = url.searchParams.get("since");
      const accounts = await this.accounts.listSince(since && since.trim() ? since.trim() : null);
      return jsonResponse({ accounts: accounts.map((account) => account.toJSON()) });
    }
    if (url.pathname === "/internal/accounts" && method === "POST") {
      return this.invite(request);
    }
    const match = /^\/internal\/accounts\/([^/]+)\/(person|disable|enable)$/.exec(url.pathname);
    if (match && method === "POST") {
      let accountId: string;
      try {
        accountId = decodeURIComponent(match[1]);
      } catch {
        return problemResponse(400, "Bad Request", "invalid account id");
      }
      const action = match[2];
      if (action === "person") {
        return this.linkPerson(request, accountId);
      }
      return this.setEnabled(accountId, action === "enable");
    }
    return problemResponse(404, "Not Found", `no route for ${method} ${url.pathname}`);
  }

  private async outboxSince(url: URL): Promise<Response> {
    const rawSince = url.searchParams.get("since");
    let since = 0;
    if (rawSince !== null) {
      if (!/^\d+$/.test(rawSince)) {
        return problemResponse(400, "Bad Request", "since must be a non-negative integer");
      }
      since = Number(rawSince);
    }
    const commands = await this.commands.outboxSince(since);
    const next = commands.length ? commands[commands.length - 1].seq : since;
    return jsonResponse({
      commands: commands.map((command) => ({
        seq: command.seq,
        command_id: command.command_id,
        actor_account_id: command.actor_account_id,
        actor_person_id: command.actor_person_id,
        kind: command.kind,
        target_kind: command.target_kind,
        target_id: command.target_id,
        payload: command.payload,
        base_version: command.base_version,
        outcome: command.outcome,
        reason: command.reason,
        received_at: command.received_at,
        applied_at: command.applied_at,
      })),
      next,
    });
  }

  private async messagesSince(url: URL): Promise<Response> {
    const rawSince = url.searchParams.get("since");
    let since = 0;
    if (rawSince !== null) {
      if (!/^\d+$/.test(rawSince)) {
        return problemResponse(400, "Bad Request", "since must be a non-negative integer");
      }
      since = Number(rawSince);
    }
    const { messages, next } = await this.messages.listSince(since);
    return jsonResponse({ messages, next });
  }

  private async commandResult(request: Request, encodedId: string): Promise<Response> {
    let commandId: string;
    try {
      commandId = decodeURIComponent(encodedId);
    } catch {
      return problemResponse(400, "Bad Request", "invalid command id");
    }
    const parsed = await parseJsonBody(request);
    if (!parsed.ok) {
      return problemResponse(parsed.status, parsed.status === 413 ? "Payload Too Large" : "Bad Request", parsed.detail);
    }
    const rawOutcome = parsed.value.outcome ?? parsed.value.status;
    if (typeof rawOutcome !== "string" || !["applied", "parked", "rejected"].includes(rawOutcome)) {
      return problemResponse(400, "Bad Request", "outcome must be applied, parked or rejected");
    }
    const reason = parsed.value.reason ?? "";
    if (typeof reason !== "string") {
      return problemResponse(400, "Bad Request", "reason must be a string");
    }
    const appliedAt = typeof parsed.value.applied_at === "string" ? parsed.value.applied_at : isoAt(this.nowMs());
    const record = await this.commands.recordResult(commandId, rawOutcome, reason, appliedAt);
    if (!record) {
      return problemResponse(404, "Not Found", "no such command");
    }
    return jsonResponse({
      operation: record.command_id,
      status: record.outcome,
      reason: record.reason,
      received_at: record.received_at,
      applied_at: record.applied_at,
    });
  }

  private async invite(request: Request): Promise<Response> {
    const parsed = await parseJsonBody(request);
    if (!parsed.ok) {
      return problemResponse(parsed.status, parsed.status === 413 ? "Payload Too Large" : "Bad Request", parsed.detail);
    }
    const rawEmail = parsed.value.email;
    if (typeof rawEmail !== "string" || !EMAIL_RE.test(rawEmail.trim().toLowerCase())) {
      return problemResponse(400, "Bad Request", "email must be a valid address");
    }
    const email = rawEmail.trim().toLowerCase();
    const rawRole = parsed.value.role ?? "curator";
    if (rawRole !== "owner" && rawRole !== "curator" && rawRole !== "viewer") {
      return problemResponse(400, "Bad Request", "role must be owner, curator or viewer");
    }
    const role = rawRole as AccountRole;
    let accountId: string;
    if (parsed.value.account_id !== undefined) {
      if (typeof parsed.value.account_id !== "string" || !ACCOUNT_ID_RE.test(parsed.value.account_id)) {
        return problemResponse(
          400,
          "Bad Request",
          "account_id must be a stable id of letters, digits, hyphens or underscores",
        );
      }
      accountId = parsed.value.account_id;
      if (await this.accounts.byId(accountId)) {
        return problemResponse(409, "Conflict", `account ${accountId} already exists`);
      }
    } else {
      accountId = `acct-${crypto.randomUUID()}`;
    }
    if (await this.accounts.byEmail(email)) {
      return problemResponse(409, "Conflict", `an account already exists for ${email}`);
    }
    const nowIso = isoAt(this.nowMs());
    const account = new Account({
      account_id: accountId,
      email,
      subject: null,
      person_id: null,
      role,
      status: "invited",
      invited_at: nowIso,
      activated_at: null,
      last_seen_at: null,
      updated_at: nowIso,
    });
    try {
      await this.accounts.insert(account);
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      if (detail.includes("UNIQUE")) {
        return problemResponse(409, "Conflict", `an account already exists for ${email}`);
      }
      throw error;
    }
    return jsonResponse(account.toJSON(), 201);
  }

  private async linkPerson(request: Request, accountId: string): Promise<Response> {
    const parsed = await parseJsonBody(request);
    if (!parsed.ok) {
      return problemResponse(parsed.status, parsed.status === 413 ? "Payload Too Large" : "Bad Request", parsed.detail);
    }
    const personId = parsed.value.person_id;
    if (typeof personId !== "string" || !PERSON_ID_RE.test(personId)) {
      return problemResponse(400, "Bad Request", "person_id must be a valid person record id");
    }
    const account = await this.accounts.linkPerson(accountId, personId, isoAt(this.nowMs()));
    if (!account) {
      return problemResponse(404, "Not Found", `no account ${accountId}`);
    }
    return jsonResponse(account.toJSON());
  }

  private async setEnabled(accountId: string, enabled: boolean): Promise<Response> {
    const existing = await this.accounts.byId(accountId);
    if (!existing) {
      return problemResponse(404, "Not Found", `no account ${accountId}`);
    }
    const nowMs = this.nowMs();
    if (!enabled) {
      const disabled = await this.accounts.setStatus(accountId, "disabled", isoAt(nowMs));
      await this.sessions.revokeAll(accountId, nowMs);
      return jsonResponse(disabled!.toJSON());
    }
    const status = existing.subject ? "active" : "invited";
    const enabledAccount = await this.accounts.setStatus(accountId, status, isoAt(nowMs));
    return jsonResponse(enabledAccount!.toJSON());
  }
}
