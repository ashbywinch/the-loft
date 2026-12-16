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

export class CommandStore {
  constructor(private readonly db: D1Database) {}

  private parsePayload(commandId: string, raw: string): Record<string, unknown> {
    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch (error) {
      throw new Error(`command ${commandId} has invalid JSON payload: ${String(error)}`);
    }
    if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error(`command ${commandId} payload must be a JSON object`);
    }
    return parsed as Record<string, unknown>;
  }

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
      payload: this.parsePayload(row.command_id, row.payload_json),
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
