/** The identification view: a release document plus the caller's pending identify/decide commands.
 *
 * One projection serves the Worker's identification resource, the item resource
 * overlay, and the decision receipt. It replays the same pending commands the
 * laptop will apply, then builds the claims with the one shared DocumentClaims.
 */

import type { PendingCommand } from "../command_store";
import { fillPrompt } from "../prompt_text";
import { IDENTIFIER_TEXTS } from "./identifier_prompt";
import { Claim, DocumentClaims, DocumentRecords } from "./document_claims";
import type { DocumentRecord } from "./document_claims";

type JsonObject = Record<string, unknown>;

const REF_KEYS = ["people", "places", "orgs", "themes", "items"] as const;
const EVIDENCE_KEYS = ["text", "by", "when", "note"] as const;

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

function refsOf(item: JsonObject, key: (typeof REF_KEYS)[number]): JsonObject[] {
  const direct = asObjects(item[key]);
  if (direct.length > 0) {
    return direct.map((ref) => ({ ...ref }));
  }
  return asObjects(asObject(item.refs)[key]).map((ref) => ({ ...ref }));
}

function refId(ref: JsonObject): string {
  return typeof ref.id === "string" ? ref.id : "";
}

function isConfirmed(record: JsonObject | undefined): boolean {
  if (!record) {
    return false;
  }
  const status = record.status;
  return status === undefined || status === "confirmed";
}

function isProposed(record: JsonObject | undefined): boolean {
  return record?.status === "proposed";
}

function basisWords(raw: unknown): Record<string, string> | undefined {
  if (!isJsonObject(raw)) {
    return undefined;
  }
  const out: Record<string, string> = {};
  for (const key of EVIDENCE_KEYS) {
    const value = raw[key];
    if (typeof value === "string" && value) {
      out[key] = value;
    }
  }
  if (!out.text) {
    return undefined;
  }
  return out;
}

function claimRecord(raw: JsonObject): DocumentRecord {
  const id = String(raw.id ?? "");
  const name = typeof raw.name === "string" && raw.name ? raw.name : id;
  const aliases = asArray(raw.aliases).map(String);
  const basisText = isJsonObject(raw.basis) && typeof raw.basis.text === "string" ? raw.basis.text : "";
  return { id, name, aliases, basis: basisText ? { text: basisText } : null };
}

export interface IdentificationViewInput {
  itemId: string;
  item: JsonObject;
  items?: readonly JsonObject[];
  people: readonly JsonObject[];
  places: readonly JsonObject[];
  text: string;
  pending: readonly PendingCommand[];
  buildClaims?: boolean;
}

export class IdentificationView {
  readonly itemId: string;
  readonly item: JsonObject;
  readonly allPeople: JsonObject[];
  readonly allPlaces: JsonObject[];
  readonly people: JsonObject[];
  readonly places: JsonObject[];
  readonly claims: Claim[];
  readonly pending: number;

  private readonly peopleById: Map<string, JsonObject>;
  private readonly placesById: Map<string, JsonObject>;
  private readonly refKinds: Map<string, "person" | "place">;

  constructor(input: IdentificationViewInput) {
    this.itemId = input.itemId;
    this.peopleById = new Map(
      input.people.filter((entry) => typeof entry.id === "string").map((entry) => [String(entry.id), { ...entry }]),
    );
    this.placesById = new Map(
      input.places.filter((entry) => typeof entry.id === "string").map((entry) => [String(entry.id), { ...entry }]),
    );
    this.refKinds = new Map();
    const refs: Record<(typeof REF_KEYS)[number], JsonObject[]> = {
      people: refsOf(input.item, "people"),
      places: refsOf(input.item, "places"),
      orgs: refsOf(input.item, "orgs"),
      themes: refsOf(input.item, "themes"),
      items: refsOf(input.item, "items"),
    };
    for (const ref of refs.people) {
      if (refId(ref)) this.refKinds.set(refId(ref), "person");
    }
    for (const ref of refs.places) {
      if (refId(ref)) this.refKinds.set(refId(ref), "place");
    }
    let identified = input.item.identified === true;
    const commands = input.pending.filter(
      (command) =>
        (command.kind === "item.identify" || command.kind === "identity.decide") && command.target_id === this.itemId,
    );
    for (const command of commands) {
      if (command.kind === "item.identify") {
        identified = this.applyIdentify(command.payload, refs);
      } else {
        this.applyDecision(command.payload, refs, input.items ?? []);
      }
    }
    const modified = commands.some((command) => command.kind === "item.identify" || command.kind === "identity.decide");
    this.item = {
      ...input.item,
      people: refs.people,
      places: refs.places,
      refs: Object.fromEntries(REF_KEYS.map((key) => [key, refs[key]])),
      ...(identified || modified ? { identified: true } : {}),
    };

    this.allPeople = input.people.map((entry) => ({ ...entry }));
    this.allPlaces = input.places.map((entry) => ({ ...entry }));
    this.people = this.referenced(refs.people, this.peopleById, "person");
    this.places = this.referenced(refs.places, this.placesById, "place");
    this.pending = [...refs.people, ...refs.places].filter((ref) => ref.status === "proposed").length;

    if (input.buildClaims === false) {
      this.claims = [];
    } else {
      const itemForClaims = {
        id: this.itemId,
        people: refs.people.map((ref) => ({
          id: refId(ref),
          status: typeof ref.status === "string" ? ref.status : undefined,
        })),
        places: refs.places.map((ref) => ({
          id: refId(ref),
          status: typeof ref.status === "string" ? ref.status : undefined,
        })),
      };
      const records = new DocumentRecords({
        people: this.people.map(claimRecord),
        places: this.places.map(claimRecord),
      });
      this.claims = [...new DocumentClaims({ item: itemForClaims, records, text: input.text }).read().claims];
    }
  }

  /** The projected record for one ref id, if the table holds it. */
  recordFor(kind: "person" | "place", id: string): JsonObject | undefined {
    const record = kind === "person" ? this.peopleById.get(id) : this.placesById.get(id);
    return record ? { ...record } : undefined;
  }

  /** Whether the projected document still names this ref. */
  hasRef(id: string): boolean {
    const refs = asObjects(this.item.people);
    const places = asObjects(this.item.places);
    return [...refs, ...places].some((ref) => refId(ref) === id);
  }

  /** The identification resource's answer — the LAN route's wire shape. */
  toAnswer(): JsonObject {
    return {
      ok: true,
      item: this.item,
      people: this.people,
      places: this.places,
      claims: this.claims.map((claim) => claim.toDict()),
      message: "",
      pending: this.pending,
    };
  }

  private referenced(
    refs: readonly JsonObject[],
    records: Map<string, JsonObject>,
    _kind: "person" | "place",
  ): JsonObject[] {
    const out: JsonObject[] = [];
    for (const ref of refs) {
      const record = records.get(refId(ref));
      if (record) {
        out.push({ ...record });
      }
    }
    return out;
  }

  private applyIdentify(payload: JsonObject, refs: Record<(typeof REF_KEYS)[number], JsonObject[]>): boolean {
    const listedPeople = asObjects(payload.people);
    const listedPlaces = asObjects(payload.places);
    for (const record of listedPeople) {
      const id = typeof record.id === "string" ? record.id : "";
      if (id && !this.peopleById.has(id)) {
        this.peopleById.set(id, { ...record });
      }
    }
    for (const record of listedPlaces) {
      const id = typeof record.id === "string" ? record.id : "";
      if (id && !this.placesById.has(id)) {
        this.placesById.set(id, { ...record });
      }
    }
    const merge = (current: JsonObject[], listed: JsonObject[], kind: "person" | "place"): JsonObject[] => {
      const byId = new Map<string, JsonObject>();
      for (const ref of current) {
        if (refId(ref)) byId.set(refId(ref), ref);
      }
      for (const record of listed) {
        const id = typeof record.id === "string" ? record.id : "";
        if (!id) continue;
        if (!byId.has(id)) {
          byId.set(id, { id, status: "proposed" });
        }
        this.refKinds.set(id, kind);
      }
      return [...byId.values()];
    };
    refs.people = merge(refs.people, listedPeople, "person");
    refs.places = merge(refs.places, listedPlaces, "place");
    return true;
  }

  private applyDecision(
    payload: JsonObject,
    refs: Record<(typeof REF_KEYS)[number], JsonObject[]>,
    items: readonly JsonObject[],
  ): void {
    const id = typeof payload.ref_id === "string" ? payload.ref_id : "";
    const decision = typeof payload.decision === "string" ? payload.decision : "";
    if (!id || !decision) {
      return;
    }
    const ref = refs.people.find((entry) => refId(entry) === id) ?? refs.places.find((entry) => refId(entry) === id);
    if (!ref) {
      return;
    }
    const kind = refs.people.some((entry) => refId(entry) === id) ? "person" : "place";
    if (decision === "pending") {
      return;
    }
    if (decision === "delete") {
      refs.people = refs.people.filter((entry) => refId(entry) !== id);
      refs.places = refs.places.filter((entry) => refId(entry) !== id);
      const records = kind === "person" ? this.peopleById : this.placesById;
      const record = records.get(id);
      if (isProposed(record) && !this.referencedElsewhere(id, kind === "person" ? "people" : "places", items)) {
        records.delete(id);
      }
      return;
    }
    const records = kind === "person" ? this.peopleById : this.placesById;
    const record = records.get(id);
    if (decision === "attested") {
      ref.status = "confirmed";
      if (record && !isConfirmed(record)) {
        delete record.status;
      }
      return;
    }
    if (decision === "estimated") {
      if (isConfirmed(record)) {
        ref.status = "confirmed";
        return;
      }
      ref.status = "estimated";
      if (record) {
        record.status = "estimated";
        const words = basisWords(payload.basis);
        if (words) {
          record.basis = { ...words };
        }
      }
    }
  }

  private referencedElsewhere(id: string, key: "people" | "places", items: readonly JsonObject[]): boolean {
    return items.some((other) => {
      const otherId = typeof other.id === "string" ? other.id : "";
      if (!otherId || otherId === this.itemId) {
        return false;
      }
      return refsOf(other, key).some((ref) => refId(ref) === id);
    });
  }
}

export function decisionReceipt(
  name: string,
  decision: string,
  basis: Record<string, string> | undefined,
  confirmed: boolean,
): string {
  if ((decision === "attested" || decision === "estimated") && confirmed) {
    return fillPrompt(IDENTIFIER_TEXTS.receipt_already, { name });
  }
  if (decision === "attested") {
    return fillPrompt(IDENTIFIER_TEXTS.receipt_attested, { name });
  }
  if (decision === "estimated") {
    const text = basis?.text || IDENTIFIER_TEXTS.default_guess;
    return fillPrompt(IDENTIFIER_TEXTS.receipt_estimated, { name, text });
  }
  if (decision === "delete") {
    return fillPrompt(IDENTIFIER_TEXTS.receipt_delete, { name });
  }
  return fillPrompt(IDENTIFIER_TEXTS.receipt_pending, { name });
}
