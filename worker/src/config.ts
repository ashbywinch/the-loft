/** The Worker's environment bindings and validated configuration. */

import { D1Database } from "./d1";

export interface Env {
  DB: D1Database;
  GOOGLE_CLIENT_ID?: string;
  GOOGLE_CLIENT_SECRET?: string;
  SESSION_SECRET?: string;
  PUBLIC_URL?: string;
  WORKER_SERVICE_TOKEN?: string;
}

export class ConfigError extends Error {}

export class WorkerConfig {
  readonly db: D1Database;
  readonly googleClientId: string;
  readonly googleClientSecret: string;
  readonly sessionSecret: string;
  readonly publicUrl: string;
  readonly workerServiceToken: string;

  constructor(env: Env) {
    const missing: string[] = [];
    if (!env.DB) missing.push("DB");
    if (!env.GOOGLE_CLIENT_ID?.trim()) missing.push("GOOGLE_CLIENT_ID");
    if (!env.GOOGLE_CLIENT_SECRET?.trim()) missing.push("GOOGLE_CLIENT_SECRET");
    if (!env.SESSION_SECRET?.trim()) missing.push("SESSION_SECRET");
    if (!env.PUBLIC_URL?.trim()) missing.push("PUBLIC_URL");
    if (!env.WORKER_SERVICE_TOKEN?.trim()) missing.push("WORKER_SERVICE_TOKEN");
    if (missing.length > 0) {
      throw new ConfigError(`worker configuration is missing: ${missing.join(", ")}`);
    }
    const publicUrl = env.PUBLIC_URL!.trim().replace(/\/+$/, "");
    let parsed: URL;
    try {
      parsed = new URL(publicUrl);
    } catch {
      throw new ConfigError(`PUBLIC_URL is not a valid URL: ${publicUrl}`);
    }
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
      throw new ConfigError(`PUBLIC_URL must be an http(s) URL: ${publicUrl}`);
    }
    this.db = env.DB;
    this.googleClientId = env.GOOGLE_CLIENT_ID!.trim();
    this.googleClientSecret = env.GOOGLE_CLIENT_SECRET!.trim();
    this.sessionSecret = env.SESSION_SECRET!.trim();
    this.publicUrl = publicUrl;
    this.workerServiceToken = env.WORKER_SERVICE_TOKEN!.trim();
  }
}
