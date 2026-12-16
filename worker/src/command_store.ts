/** The D1 command outbox read side: pending commands and operation status. */

import { D1Database } from "./d1";

export interface PendingCommand {
  command_id: string;
  kind: string;
  target_kind: string;
  target_id: string;
  payload: Record<string, unknown>;
}

export interface OperationRecord {
  command_id: string;
  outcome: string;
  reason: string | null;
  received_at: string;
  applied_at: string | null;
}

interface PendingRow {
  command_id: string;
  kind: string;
  target_kind: string;
  target_id: string;
  payload_json: string;
}

interface OperationRow {
  command_id: string;
  outcome: string;
  reason: string | null;
  received_at: string;
  applied_at: string | null;
}

function parsePayload(raw: string): Record<string, unknown> {
  try {
    const parsed: unknown = JSON.parse(raw);
    if (parsed !== null && typeof parsed === "object" && !Array.isArray(parsed)) {
      return parsed as Record<string, unknown>;
    }
  } catch {
    // A malformed payload cannot overlay a read; leave the resource unedited.
  }
  return {};
}

export class CommandStore {
  constructor(private readonly db: D1Database) {}

  async pendingForAccount(accountId: string): Promise<PendingCommand[]> {
    const result = await this.db
      .prepare(
        "SELECT command_id, kind, target_kind, target_id, payload_json FROM commands " +
          "WHERE actor_account_id = ? AND outcome = 'pending' ORDER BY seq",
      )
      .bind(accountId)
      .all<PendingRow>();
    return result.results.map((row) => ({
      command_id: row.command_id,
      kind: row.kind,
      target_kind: row.target_kind,
      target_id: row.target_id,
      payload: parsePayload(row.payload_json),
    }));
  }

  async operation(accountId: string, commandId: string): Promise<OperationRecord | null> {
    const row = await this.db
      .prepare(
        "SELECT command_id, outcome, reason, received_at, applied_at FROM commands " +
          "WHERE command_id = ? AND actor_account_id = ?",
      )
      .bind(commandId, accountId)
      .first<OperationRow>();
    if (!row) {
      return null;
    }
    return {
      command_id: row.command_id,
      outcome: row.outcome,
      reason: row.reason,
      received_at: row.received_at,
      applied_at: row.applied_at,
    };
  }
}
