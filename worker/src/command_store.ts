/** The D1 command outbox: idempotent writes, the internal pull and operation status. */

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

export interface CommandRecord extends OperationRecord {
  seq: number;
  actor_account_id: string;
  actor_person_id: string | null;
  kind: string;
  target_kind: string;
  target_id: string;
  payload: Record<string, unknown>;
  base_version: number | null;
  idempotency_key: string;
}

export interface CreateCommandInput {
  actor_account_id: string;
  idempotency_key: string;
  kind: string;
  target_kind: string;
  target_id: string;
  payload: Record<string, unknown>;
  base_version: number | null;
  received_at: string;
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

interface CommandRow extends OperationRow {
  seq: number;
  actor_account_id: string;
  actor_person_id: string | null;
  kind: string;
  target_kind: string;
  target_id: string;
  payload_json: string;
  base_version: number | null;
  idempotency_key: string;
}

const COMMAND_COLUMNS =
  "c.seq, c.command_id, c.actor_account_id, a.person_id AS actor_person_id, c.kind, " +
  "c.target_kind, c.target_id, c.payload_json, c.base_version, c.idempotency_key, " +
  "c.outcome, c.reason, c.received_at, c.applied_at";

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

  private commandFromRow(row: CommandRow): CommandRecord {
    return {
      seq: row.seq,
      command_id: row.command_id,
      actor_account_id: row.actor_account_id,
      actor_person_id: row.actor_person_id,
      kind: row.kind,
      target_kind: row.target_kind,
      target_id: row.target_id,
      payload: this.parsePayload(row.command_id, row.payload_json),
      base_version: row.base_version,
      idempotency_key: row.idempotency_key,
      outcome: row.outcome,
      reason: row.reason,
      received_at: row.received_at,
      applied_at: row.applied_at,
    };
  }

  private operationFromRow(row: OperationRow): OperationRecord {
    return {
      command_id: row.command_id,
      outcome: row.outcome,
      reason: row.reason,
      received_at: row.received_at,
      applied_at: row.applied_at,
    };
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
    return row ? this.operationFromRow(row) : null;
  }

  async findByIdempotencyKey(accountId: string, key: string): Promise<CommandRecord | null> {
    const row = await this.db
      .prepare(
        `SELECT ${COMMAND_COLUMNS} FROM commands c LEFT JOIN accounts a ON a.account_id = c.actor_account_id ` +
          "WHERE c.actor_account_id = ? AND c.idempotency_key = ?",
      )
      .bind(accountId, key)
      .first<CommandRow>();
    return row ? this.commandFromRow(row) : null;
  }

  async findById(commandId: string): Promise<CommandRecord | null> {
    const row = await this.db
      .prepare(
        `SELECT ${COMMAND_COLUMNS} FROM commands c LEFT JOIN accounts a ON a.account_id = c.actor_account_id ` +
          "WHERE c.command_id = ?",
      )
      .bind(commandId)
      .first<CommandRow>();
    return row ? this.commandFromRow(row) : null;
  }

  async create(input: CreateCommandInput): Promise<OperationRecord> {
    const fresh: OperationRecord = {
      command_id: crypto.randomUUID(),
      outcome: "pending",
      reason: null,
      received_at: input.received_at,
      applied_at: null,
    };
    await this.db
      .prepare(
        "INSERT INTO commands (command_id, actor_account_id, kind, target_kind, target_id, payload_json, " +
          "base_version, idempotency_key, outcome, reason, received_at, applied_at) " +
          "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?, NULL) " +
          "ON CONFLICT(actor_account_id, idempotency_key) DO NOTHING",
      )
      .bind(
        fresh.command_id,
        input.actor_account_id,
        input.kind,
        input.target_kind,
        input.target_id,
        JSON.stringify(input.payload),
        input.base_version,
        input.idempotency_key,
        input.received_at,
      )
      .run();
    const stored = await this.findByIdempotencyKey(input.actor_account_id, input.idempotency_key);
    if (!stored) {
      throw new Error(`command ${fresh.command_id} vanished after insert`);
    }
    return this.operationFromRow(stored);
  }

  async outboxSince(since: number): Promise<CommandRecord[]> {
    const result = await this.db
      .prepare(
        `SELECT ${COMMAND_COLUMNS} FROM commands c LEFT JOIN accounts a ON a.account_id = c.actor_account_id ` +
          "WHERE c.seq > ? ORDER BY c.seq",
      )
      .bind(since)
      .all<CommandRow>();
    return result.results.map((row) => this.commandFromRow(row));
  }

  async recordResult(
    commandId: string,
    outcome: string,
    reason: string,
    appliedAt: string,
  ): Promise<OperationRecord | null> {
    if (!["applied", "parked", "rejected"].includes(outcome)) {
      throw new Error(`unknown command outcome: ${outcome}`);
    }
    const existing = await this.findCommandOperation(commandId);
    if (!existing) {
      return null;
    }
    if (existing.outcome !== "pending") {
      return existing;
    }
    await this.db
      .prepare("UPDATE commands SET outcome = ?, reason = ?, applied_at = ? WHERE command_id = ?")
      .bind(outcome, reason || null, outcome === "applied" ? appliedAt : null, commandId)
      .run();
    return this.findCommandOperation(commandId);
  }

  private async findCommandOperation(commandId: string): Promise<OperationRecord | null> {
    const row = await this.db
      .prepare("SELECT command_id, outcome, reason, received_at, applied_at FROM commands WHERE command_id = ?")
      .bind(commandId)
      .first<OperationRow>();
    return row ? this.operationFromRow(row) : null;
  }
}
