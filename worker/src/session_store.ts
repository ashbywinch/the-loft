/** The D1 auth sessions: server-side, short-lived and revocable. */

import { D1Database } from "./d1";
import { isoAt, randomToken } from "./encoding";

export const SESSION_TTL_SECONDS = 12 * 60 * 60;

export interface SessionRow {
  session_id: string;
  account_id: string;
  created_at: string;
  expires_at: string;
  revoked_at: string | null;
}

export class SessionStore {
  constructor(private readonly db: D1Database) {}

  async start(accountId: string, nowMs: number): Promise<SessionRow> {
    const session: SessionRow = {
      session_id: randomToken(32),
      account_id: accountId,
      created_at: isoAt(nowMs),
      expires_at: isoAt(nowMs + SESSION_TTL_SECONDS * 1000),
      revoked_at: null,
    };
    await this.db
      .prepare(
        "INSERT INTO auth_sessions (session_id, account_id, created_at, expires_at, revoked_at) VALUES (?, ?, ?, ?, ?)",
      )
      .bind(session.session_id, session.account_id, session.created_at, session.expires_at, session.revoked_at)
      .run();
    return session;
  }

  async active(sessionId: string, nowMs: number): Promise<SessionRow | null> {
    return this.db
      .prepare(
        "SELECT session_id, account_id, created_at, expires_at, revoked_at FROM auth_sessions " +
          "WHERE session_id = ? AND revoked_at IS NULL AND expires_at > ?",
      )
      .bind(sessionId, isoAt(nowMs))
      .first<SessionRow>();
  }

  async revoke(sessionId: string, nowMs: number): Promise<void> {
    await this.db
      .prepare("UPDATE auth_sessions SET revoked_at = ? WHERE session_id = ? AND revoked_at IS NULL")
      .bind(isoAt(nowMs), sessionId)
      .run();
  }

  async revokeAll(accountId: string, nowMs: number): Promise<void> {
    await this.db
      .prepare("UPDATE auth_sessions SET revoked_at = ? WHERE account_id = ? AND revoked_at IS NULL")
      .bind(isoAt(nowMs), accountId)
      .run();
  }
}
