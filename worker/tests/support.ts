/** Shared deterministic harness for the Worker tests: real D1 SQL over node:sqlite and a fake Google. */

import { generateKeyPairSync, sign } from "node:crypto";
import type { KeyObject } from "node:crypto";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";

import { Env, WorkerConfig } from "../src/config";
import { D1Database, D1PreparedStatement } from "../src/d1";
import { ModelChatClient, ModelVisionClient } from "../src/model_client";
import { R2Bucket, R2ListOptions, R2ListResult, R2ObjectBody } from "../src/r2";
import { RemoteApp } from "../src/remote_app";

const SCHEMA = readFileSync(new URL("../../schema/d1.sql", import.meta.url), "utf8");

class SqliteStatement implements D1PreparedStatement {
  constructor(
    private readonly db: DatabaseSync,
    private readonly sql: string,
    private readonly values: unknown[] = [],
  ) {}

  bind(...values: unknown[]): D1PreparedStatement {
    return new SqliteStatement(this.db, this.sql, values);
  }

  async first<T = Record<string, unknown>>(columnName?: string): Promise<T | null> {
    const statement = this.db.prepare(this.sql);
    const row = statement.get(...this.values) as Record<string, unknown> | undefined;
    if (!row) {
      return null;
    }
    if (columnName !== undefined) {
      return (row[columnName] ?? null) as T | null;
    }
    return row as T;
  }

  async all<T = Record<string, unknown>>(): Promise<{ results: T[] }> {
    const statement = this.db.prepare(this.sql);
    const results = statement.all(...this.values) as T[];
    return { results };
  }

  async run(): Promise<{ success: boolean }> {
    const statement = this.db.prepare(this.sql);
    statement.run(...this.values);
    return { success: true };
  }
}

export class SqliteD1 implements D1Database {
  private readonly db: DatabaseSync;

  constructor() {
    this.db = new DatabaseSync(":memory:");
    this.db.exec(SCHEMA);
  }

  prepare(query: string): D1PreparedStatement {
    return new SqliteStatement(this.db, query);
  }

  close(): void {
    this.db.close();
  }
}

export interface Identity {
  email: string;
  sub: string;
}

export class GoogleFixture {
  private readonly privateKey: KeyObject;
  tokenToReturn: string | null = null;
  tokenRequests: URLSearchParams[] = [];
  jwksRequests = 0;
  private readonly jwk: Record<string, unknown>;
  private readonly kid = "test-key-1";
  private readonly fetchHandler: typeof fetch;

  constructor() {
    const pair = generateKeyPairSync("rsa", { modulusLength: 2048 });
    this.privateKey = pair.privateKey;
    const exported = pair.publicKey.export({ format: "jwk" }) as Record<string, unknown>;
    this.jwk = { ...exported, kid: this.kid, alg: "RS256", use: "sig" };
    this.fetchHandler = async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("oauth2.googleapis.com/token")) {
        const body = new URLSearchParams(String(init?.body ?? ""));
        this.tokenRequests.push(body);
        if (!this.tokenToReturn) {
          return new Response("{}", { status: 500 });
        }
        return new Response(JSON.stringify({ id_token: this.tokenToReturn }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("googleapis.com/oauth2/v3/certs")) {
        this.jwksRequests += 1;
        return new Response(JSON.stringify({ keys: [this.jwk] }), {
          status: 200,
          headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=3600" },
        });
      }
      throw new Error(`unexpected outbound fetch in test: ${url}`);
    };
  }

  get fetchImpl(): typeof fetch {
    return this.fetchHandler;
  }

  signIdToken(claims: Record<string, unknown>, header: Record<string, unknown> = {}): string {
    const encodedHeader = Buffer.from(JSON.stringify({ alg: "RS256", kid: this.kid, ...header })).toString("base64url");
    const encodedPayload = Buffer.from(JSON.stringify(claims)).toString("base64url");
    const signature = sign("sha256", Buffer.from(`${encodedHeader}.${encodedPayload}`), this.privateKey).toString(
      "base64url",
    );
    return `${encodedHeader}.${encodedPayload}.${signature}`;
  }
}

export class FakeR2Bucket implements R2Bucket {
  readonly objects: Map<string, Uint8Array> = new Map();
  readonly gets: string[] = [];
  private readonly contentTypes: Map<string, string> = new Map();
  private readonly decoder = new TextDecoder();

  private body(key: string, bytes: Uint8Array): R2ObjectBody {
    const contentType = this.contentTypes.get(key);
    return {
      text: async () => this.decoder.decode(bytes),
      json: async <T>() => JSON.parse(this.decoder.decode(bytes)) as T,
      arrayBuffer: async () => new Uint8Array(bytes).buffer,
      httpMetadata: contentType ? { contentType } : undefined,
    };
  }

  async get(key: string): Promise<R2ObjectBody | null> {
    this.gets.push(key);
    const bytes = this.objects.get(key);
    return bytes ? this.body(key, bytes) : null;
  }

  async put(
    key: string,
    value: string | ArrayBuffer | Uint8Array,
    options?: { httpMetadata?: { contentType?: string } },
  ): Promise<void> {
    if (typeof value === "string") {
      this.objects.set(key, new TextEncoder().encode(value));
    } else if (value instanceof Uint8Array) {
      this.objects.set(key, new Uint8Array(value));
    } else {
      this.objects.set(key, new Uint8Array(value));
    }
    if (options?.httpMetadata?.contentType) {
      this.contentTypes.set(key, options.httpMetadata.contentType);
    }
  }

  async delete(keys: string | string[]): Promise<void> {
    for (const key of Array.isArray(keys) ? keys : [keys]) {
      this.objects.delete(key);
      this.contentTypes.delete(key);
    }
  }

  async list(options: R2ListOptions = {}): Promise<R2ListResult> {
    const prefix = options.prefix ?? "";
    const delimiter = options.delimiter;
    const objects = [];
    const prefixes = new Set<string>();
    for (const key of [...this.objects.keys()].sort()) {
      if (!key.startsWith(prefix)) {
        continue;
      }
      const rest = key.slice(prefix.length);
      if (delimiter && rest.includes(delimiter)) {
        const index = rest.indexOf(delimiter);
        prefixes.add(prefix + rest.slice(0, index + delimiter.length));
      } else {
        objects.push({ key });
      }
    }
    return { objects, truncated: false, delimitedPrefixes: [...prefixes] };
  }

  seed(key: string, text: string, contentType?: string): void {
    this.objects.set(key, new TextEncoder().encode(text));
    if (contentType) {
      this.contentTypes.set(key, contentType);
    }
  }

  seedBytes(key: string, bytes: Uint8Array, contentType?: string): void {
    this.objects.set(key, new Uint8Array(bytes));
    if (contentType) {
      this.contentTypes.set(key, contentType);
    }
  }
}

export class TestLogger {
  infos: string[] = [];
  warnings: string[] = [];
  errors: string[] = [];

  info(message: string): void {
    this.infos.push(message);
  }

  warn(message: string): void {
    this.warnings.push(message);
  }

  error(message: string): void {
    this.errors.push(message);
  }
}

export interface Harness {
  app: RemoteApp;
  db: SqliteD1;
  bucket: FakeR2Bucket;
  google: GoogleFixture;
  logger: TestLogger;
  now: number;
  advance(seconds: number): void;
  close(): void;
}

export interface HarnessOptions {
  env?: Partial<Env>;
  modelFetchImpl?: typeof fetch;
  modelClient?: ModelChatClient;
  visionClient?: ModelVisionClient;
}

export function createHarness(options: HarnessOptions = {}): Harness {
  const db = new SqliteD1();
  const bucket = new FakeR2Bucket();
  const logger = new TestLogger();
  const nowRef = { value: Date.parse("2026-12-15T12:00:00.000Z") };
  const google = new GoogleFixture();
  const config = new WorkerConfig({
    DB: db,
    ARCHIVE: bucket,
    GOOGLE_CLIENT_ID: "client-id",
    GOOGLE_CLIENT_SECRET: "client-secret",
    SESSION_SECRET: "session-secret",
    PUBLIC_URL: "https://loft.example",
    WORKER_SERVICE_TOKEN: "service-token",
    ...options.env,
  });
  const app = new RemoteApp(config, {
    fetchImpl: google.fetchImpl,
    modelFetchImpl: options.modelFetchImpl,
    modelClient: options.modelClient,
    visionClient: options.visionClient,
    nowMs: () => nowRef.value,
    logger,
  });
  return {
    app,
    db,
    bucket,
    google,
    logger,
    get now() {
      return nowRef.value;
    },
    set now(value: number) {
      nowRef.value = value;
    },
    advance(seconds: number) {
      nowRef.value += seconds * 1000;
    },
    close() {
      db.close();
    },
  };
}

export interface CallOptions {
  method?: string;
  cookie?: string;
  bearer?: string;
  json?: unknown;
  headers?: Record<string, string>;
}

export function call(app: RemoteApp, path: string, options: CallOptions = {}): Promise<Response> {
  const headers = new Headers(options.headers);
  if (options.cookie) {
    headers.set("Cookie", options.cookie);
  }
  if (options.bearer) {
    headers.set("Authorization", `Bearer ${options.bearer}`);
  }
  let body: string | undefined;
  if (options.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.json);
  }
  const method = options.method ?? (options.json !== undefined ? "POST" : "GET");
  return app.handle(new Request(`https://loft.example${path}`, { method, headers, body }));
}

export function setCookies(response: Response): string[] {
  const withGetSetCookie = response.headers as Headers & { getSetCookie?: () => string[] };
  if (typeof withGetSetCookie.getSetCookie === "function") {
    return withGetSetCookie.getSetCookie();
  }
  const raw = response.headers.get("set-cookie");
  return raw ? [raw] : [];
}

export function cookieValue(cookies: string[], name: string): string | null {
  for (const cookie of cookies) {
    const first = cookie.split(";")[0];
    const index = first.indexOf("=");
    if (index > 0 && first.slice(0, index).trim() === name) {
      return first.slice(index + 1).trim();
    }
  }
  return null;
}

export function cookieHeader(name: string, value: string): string {
  return `${name}=${value}`;
}

export function decodeOAuthState(signed: string): {
  state: string;
  verifier: string;
  nonce: string;
  expires_at: number;
} {
  const payload = signed.slice(0, signed.lastIndexOf("."));
  return JSON.parse(Buffer.from(payload, "base64url").toString("utf8"));
}

export interface LoginAttempt {
  response: Response;
  setCookieHeaders: string[];
  state: string;
  nonce: string;
  verifier: string;
  stateCookieValue: string;
  authorizationUrl: URL;
}

export async function startLogin(harness: Harness): Promise<LoginAttempt> {
  const response = await call(harness.app, "/auth/google");
  const headers = setCookies(response);
  const stateCookie = cookieValue(headers, "loft_oauth");
  if (!stateCookie) {
    throw new Error("no OAuth state cookie was set");
  }
  const stateRequest = decodeOAuthState(stateCookie);
  const authorizationUrl = new URL(response.headers.get("location") ?? "");
  return {
    response,
    setCookieHeaders: headers,
    state: stateRequest.state,
    nonce: stateRequest.nonce,
    verifier: stateRequest.verifier,
    stateCookieValue: stateCookie,
    authorizationUrl,
  };
}

export async function completeLogin(
  harness: Harness,
  attempt: LoginAttempt,
  identity: Identity,
  overrides: Record<string, unknown> = {},
): Promise<Response> {
  const nowSeconds = Math.floor(harness.now / 1000);
  harness.google.tokenToReturn = harness.google.signIdToken({
    iss: "https://accounts.google.com",
    aud: "client-id",
    sub: identity.sub,
    email: identity.email,
    email_verified: true,
    nonce: attempt.nonce,
    iat: nowSeconds,
    exp: nowSeconds + 600,
    ...overrides,
  });
  return call(harness.app, `/auth/callback?code=test-code&state=${encodeURIComponent(attempt.state)}`, {
    cookie: cookieHeader("loft_oauth", attempt.stateCookieValue),
  });
}

export async function invite(
  harness: Harness,
  email: string,
  options: { role?: string; account_id?: string } = {},
): Promise<Response> {
  return call(harness.app, "/internal/accounts", {
    bearer: "service-token",
    json: { email, ...options },
  });
}
