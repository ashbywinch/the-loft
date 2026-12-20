/** The import-review overlay: the published people/sessions plus the caller's
 * pending item.identify and review.decide commands.
 *
 * The Worker serves the same projected people and session state the laptop's
 * live store will hold after the queued commands apply, without deriving new
 * review policy here.
 */

import type { PendingCommand } from "../command_store";

type JsonObject = Record<string, unknown>;

function isJsonObject(value: unknown): value is JsonObject {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function asObject(value: unknown): JsonObject {
  return isJsonObject(value) ? value : {};
}

function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function asObjects(value: unknown): JsonObject[] {
  return asArray(value).filter(isJsonObject);
}

function clone(value: unknown): unknown {
  return JSON.parse(JSON.stringify(value ?? null)) as unknown;
}

function cloneObject(value: JsonObject): JsonObject {
  return clone(value) as JsonObject;
}

export interface ImportReviewViewInput {
  people: readonly JsonObject[];
  sessions: readonly JsonObject[];
  pending: readonly PendingCommand[];
}

export class ImportReviewView {
  readonly people: JsonObject[];
  readonly sessions: JsonObject[];
  private readonly personMap: Map<string, JsonObject>;
  private readonly personOrder: string[];
  private readonly sessionMap: Map<string, JsonObject>;
  private readonly sessionOrder: string[];

  constructor(input: ImportReviewViewInput) {
    this.personMap = new Map();
    this.personOrder = [];
    for (const raw of input.people) {
      const id = typeof raw.id === "string" ? raw.id : "";
      if (!id || this.personMap.has(id)) {
        continue;
      }
      this.personMap.set(id, cloneObject(raw));
      this.personOrder.push(id);
    }
    this.sessionMap = new Map();
    this.sessionOrder = [];
    for (const raw of input.sessions) {
      const id = typeof raw.id === "string" ? raw.id : "";
      if (!id || this.sessionMap.has(id)) {
        continue;
      }
      this.sessionMap.set(id, cloneObject(raw));
      this.sessionOrder.push(id);
    }
    for (const command of input.pending) {
      if (command.kind === "item.identify") {
        this.applyIdentify(command.payload);
      } else if (command.kind === "review.decide") {
        this.applyDecision(command.payload, command.target_id);
      }
    }
    this.people = this.personOrder
      .filter((id) => this.personMap.has(id))
      .map((id) => cloneObject(this.personMap.get(id) as JsonObject));
    this.sessions = this.sessionOrder.map((id) => cloneObject(this.sessionMap.get(id) as JsonObject));
  }

  person(id: string): JsonObject | undefined {
    const person = this.personMap.get(id);
    return person ? cloneObject(person) : undefined;
  }

  session(id: string): JsonObject | undefined {
    const session = this.sessionMap.get(id);
    return session ? cloneObject(session) : undefined;
  }

  pendingPeople(): number {
    return [...this.personMap.values()].filter((person) => person.status === "proposed").length;
  }

  private applyIdentify(payload: JsonObject): void {
    for (const record of asObjects(payload.people)) {
      const id = typeof record.id === "string" ? record.id : "";
      if (!id || this.personMap.has(id)) {
        continue;
      }
      this.personMap.set(id, cloneObject(record));
      this.personOrder.push(id);
    }
  }

  private applyDecision(payload: JsonObject, fallbackPersonId: string): void {
    const personId =
      typeof payload.person_id === "string" && payload.person_id.trim() ? payload.person_id.trim() : fallbackPersonId;
    const decision = typeof payload.decision === "string" ? payload.decision : "";
    if (!personId || !decision) {
      return;
    }
    const basis = isJsonObject(payload.basis) ? cloneObject(payload.basis) : undefined;
    const when = typeof payload.when === "string" ? payload.when : "";
    const record = this.personMap.get(personId);
    if (decision === "delete") {
      this.personMap.delete(personId);
    } else if (decision === "attested") {
      if (record) {
        delete record.status;
      }
    } else if (decision === "estimated") {
      if (record) {
        record.status = "estimated";
        if (basis) {
          record.basis = basis;
        }
      }
    }
    const pendingAfter = this.pendingPeople();
    const last = pendingAfter === 0;
    const sessionId = typeof payload.session_id === "string" ? payload.session_id : "";
    const session = this.sessionMap.get(sessionId);
    if (!session) {
      return;
    }
    const attempts = asObjects(session.attempts).map((attempt) => cloneObject(attempt));
    if (!attempts.length) {
      attempts.push({ started: "", messages: [], decisions: [] });
    }
    const latest = attempts[attempts.length - 1];
    const decisions = asObjects(latest.decisions);
    const entry: JsonObject = {
      person_id: personId,
      decision,
      when,
    };
    if (basis) {
      entry.basis = basis;
    }
    if (last) {
      entry.last = true;
      session.status = "reviewed";
      session.current = null;
    } else {
      session.current = personId;
    }
    latest.decisions = [...decisions, entry];
    attempts[attempts.length - 1] = latest;
    session.attempts = attempts;
  }
}

export { asObject };
