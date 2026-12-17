/** The D1 review session log: sessions, messages and their idempotent appends. */

import { D1Database } from "./d1";

export interface SessionRow {
  session_id: string;
  kind: string;
  subject_kind: string;
  subject_id: string | null;
  actor_account_id: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface MessageRow {
  session_id: string;
  ordinal: number;
  request_key: string | null;
  role: string;
  actor_account_id: string | null;
  text: string;
  thinking: string | null;
  created_at: string;
}

export interface InternalMessageRow extends MessageRow {
  seq: number;
  session_kind: string | null;
}

export interface AppendMessageInput {
  session_id: string;
  role: "user" | "assistant" | "system";
  actor_account_id: string | null;
  text: string;
  thinking?: string | null;
  request_key?: string | null;
  created_at: string;
}

const MESSAGE_COLUMNS = "session_id, ordinal, request_key, role, actor_account_id, text, thinking, created_at";
const SESSION_COLUMNS = "session_id, kind, subject_kind, subject_id, actor_account_id, status, created_at, updated_at";

export class MessageStore {
  constructor(private readonly db: D1Database) {}

  async session(sessionId: string): Promise<SessionRow | null> {
    return this.db
      .prepare(`SELECT ${SESSION_COLUMNS} FROM review_sessions WHERE session_id = ?`)
      .bind(sessionId)
      .first<SessionRow>();
  }

  async ensureSession(
    sessionId: string,
    accountId: string,
    nowIso: string,
    options: { kind?: string; subject_kind?: string; subject_id?: string | null } = {},
  ): Promise<SessionRow> {
    const existing = await this.session(sessionId);
    if (existing) {
      return existing;
    }
    const kind = options.kind?.trim() || "chat";
    const subjectKind = options.subject_kind?.trim() || "session";
    const subjectId = options.subject_id?.trim() || null;
    await this.db
      .prepare(
        "INSERT INTO review_sessions (session_id, kind, subject_kind, subject_id, actor_account_id, status, " +
          "created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'open', ?, ?) ON CONFLICT(session_id) DO NOTHING",
      )
      .bind(sessionId, kind, subjectKind, subjectId, accountId, nowIso, nowIso)
      .run();
    const stored = await this.session(sessionId);
    if (!stored) {
      throw new Error(`review session ${sessionId} vanished after insert`);
    }
    return stored;
  }

  async messages(sessionId: string, after = 0): Promise<MessageRow[]> {
    const result = await this.db
      .prepare(`SELECT ${MESSAGE_COLUMNS} FROM messages WHERE session_id = ? AND ordinal > ? ORDER BY ordinal`)
      .bind(sessionId, after)
      .all<MessageRow>();
    return result.results;
  }

  async findByRequestKey(accountId: string, requestKey: string): Promise<MessageRow | null> {
    return this.db
      .prepare(`SELECT ${MESSAGE_COLUMNS} FROM messages WHERE actor_account_id = ? AND request_key = ?`)
      .bind(accountId, requestKey)
      .first<MessageRow>();
  }

  async appendMessage(input: AppendMessageInput): Promise<MessageRow> {
    const next = await this.db
      .prepare("SELECT COALESCE(MAX(ordinal), 0) + 1 AS ordinal FROM messages WHERE session_id = ?")
      .bind(input.session_id)
      .first<{ ordinal: number }>();
    const ordinal = Number(next?.ordinal ?? 1);
    await this.db
      .prepare(
        "INSERT INTO messages (session_id, ordinal, request_key, role, actor_account_id, text, thinking, created_at) " +
          "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
      )
      .bind(
        input.session_id,
        ordinal,
        input.request_key ?? null,
        input.role,
        input.actor_account_id,
        input.text,
        input.thinking ?? null,
        input.created_at,
      )
      .run();
    const row = await this.db
      .prepare(`SELECT ${MESSAGE_COLUMNS} FROM messages WHERE session_id = ? AND ordinal = ?`)
      .bind(input.session_id, ordinal)
      .first<MessageRow>();
    if (!row) {
      throw new Error(`message ${input.session_id}/${ordinal} vanished after insert`);
    }
    return row;
  }

  async touchSession(sessionId: string, at: string): Promise<void> {
    await this.db.prepare("UPDATE review_sessions SET updated_at = ? WHERE session_id = ?").bind(at, sessionId).run();
  }

  async listSince(since: number): Promise<{ messages: InternalMessageRow[]; next: number }> {
    const result = await this.db
      .prepare(
        "SELECT m.rowid AS seq, m.session_id, m.ordinal, m.request_key, m.role, m.actor_account_id, " +
          "m.text, m.thinking, m.created_at, s.kind AS session_kind " +
          "FROM messages m LEFT JOIN review_sessions s ON s.session_id = m.session_id " +
          "WHERE m.rowid > ? ORDER BY m.rowid",
      )
      .bind(since)
      .all<InternalMessageRow>();
    const messages = result.results;
    const next = messages.length ? Number(messages[messages.length - 1].seq) : since;
    return { messages, next };
  }
}
