/** One document's open claims — the identity-first review queue. */

import { surfacingQuote } from "./surfacing";
import type { RecordMap } from "./knowledge";

export type EntityKind = "person" | "place" | "org" | "item" | "event";
export type ClaimPhase = "identity" | "disposition" | "population" | "closed";
export type IdentificationKind = "resolved" | "described" | "unresolved";
export type DispositionDecision = "attested" | "estimated" | "pending" | "excluded";

export interface EntityRef {
  kind: EntityKind;
  id: string;
  name: string;
}

export interface Evidence {
  kind: "document" | "family";
  item_id: string | null;
  quote: string;
}

export interface Assertion {
  kind: "existence" | "fact" | "relation" | "event" | "story";
  subject: EntityRef | null;
  predicate: string | null;
  objects: EntityRef[];
}

export interface ClaimIdentification {
  kind: IdentificationKind;
  record_id?: string | null;
  description?: string | null;
}

export interface ClaimDisposition {
  decision: DispositionDecision;
  basis?: { text: string; by?: string; when?: string } | null;
}

export interface ClaimDetail {
  text: string;
  by: string;
  when: string;
}

export interface ClaimQuestions {
  identity: string;
  disposition: string;
  population: string;
}

export interface DocumentRecord {
  id: string;
  name?: string;
  aliases?: readonly string[];
  basis?: { text?: string } | null;
}

function isEntityKind(kind: string): kind is EntityKind {
  return kind === "person" || kind === "place" || kind === "org" || kind === "item" || kind === "event";
}

export class Claim {
  readonly id: string;
  readonly assertion: Assertion;
  readonly source: Evidence;
  readonly identification: ClaimIdentification | null;
  readonly disposition: ClaimDisposition | null;
  readonly details: readonly ClaimDetail[] | null;

  constructor(init: {
    id: string;
    assertion: Assertion;
    source: Evidence;
    identification?: ClaimIdentification | null;
    disposition?: ClaimDisposition | null;
    details?: readonly ClaimDetail[] | null;
  }) {
    if (!init.id.trim()) {
      throw new Error("a claim needs an id");
    }
    if (init.disposition !== undefined && init.disposition !== null && !init.identification) {
      throw new Error("a claim's disposition needs its identity answer");
    }
    if (init.details !== undefined && init.details !== null && !init.disposition) {
      throw new Error("a claim's details need its disposition");
    }
    this.id = init.id;
    this.assertion = init.assertion;
    this.source = init.source;
    this.identification = init.identification ?? null;
    this.disposition = init.disposition ?? null;
    this.details = init.details ?? null;
  }

  get phase(): ClaimPhase {
    if (!this.identification) return "identity";
    if (!this.disposition) return "disposition";
    if (!this.details) return "population";
    return "closed";
  }

  get subjectName(): string {
    return this.assertion.subject?.name ?? "this";
  }

  nextQuestion(): string | null {
    const questions = this.questions();
    if (this.phase === "identity") return questions.identity;
    if (this.phase === "disposition") return questions.disposition;
    if (this.phase === "population") return questions.population;
    return null;
  }

  questions(): ClaimQuestions {
    return {
      identity: this.identityQuestion(),
      disposition: this.dispositionQuestion(),
      population: this.populationQuestion(),
    };
  }

  answered(identification: ClaimIdentification): Claim {
    if (this.phase !== "identity") {
      throw new Error(`claim ${this.id} is not at its identity question`);
    }
    return new Claim({
      id: this.id,
      assertion: this.assertion,
      source: this.source,
      identification,
      disposition: this.disposition,
      details: this.details,
    });
  }

  decided(disposition: ClaimDisposition): Claim {
    if (this.phase !== "disposition") {
      throw new Error(`claim ${this.id} is not at its disposition question`);
    }
    return new Claim({
      id: this.id,
      assertion: this.assertion,
      source: this.source,
      identification: this.identification,
      disposition,
      details: disposition.decision === "attested" || disposition.decision === "estimated" ? this.details : [],
    });
  }

  populated(details: readonly ClaimDetail[]): Claim {
    if (this.phase !== "population") {
      throw new Error(`claim ${this.id} is not at its population question`);
    }
    return new Claim({
      id: this.id,
      assertion: this.assertion,
      source: this.source,
      identification: this.identification,
      disposition: this.disposition,
      details,
    });
  }

  toDict(): Record<string, unknown> {
    return {
      id: this.id,
      assertion: {
        kind: this.assertion.kind,
        subject: this.assertion.subject ? { ...this.assertion.subject } : null,
        predicate: this.assertion.predicate,
        objects: this.assertion.objects.map((entry) => ({ ...entry })),
      },
      source: { ...this.source },
      identification: this.identification ? { ...this.identification } : null,
      disposition: this.disposition ? { ...this.disposition } : null,
      details: this.details ? this.details.map((entry) => ({ ...entry })) : null,
      questions: this.questions(),
    };
  }

  private identityQuestion(): string {
    const subject = this.assertion.subject;
    if (!subject) {
      return this.assertion.kind === "event" ? "What happened?" : "What is this?";
    }
    if (subject.kind === "place") return `What is ${subject.name}?`;
    if (subject.kind === "event") return "What happened?";
    return `Who is ${subject.name}?`;
  }

  private dispositionQuestion(): string {
    const quote = this.source.quote.trim();
    if (!quote) {
      return `Should ${this.subjectName} be recorded?`;
    }
    const source = this.source.kind === "document" ? "The document says" : "You said";
    return `Should ${this.subjectName} be recorded? ${source}: “${quote}”`;
  }

  private populationQuestion(): string {
    return `What do you remember about ${this.subjectName}?`;
  }
}

export class ClaimQueue {
  readonly claims: readonly Claim[];

  constructor(claims: readonly Claim[] = []) {
    this.claims = claims;
  }

  get current(): Claim | null {
    return this.claims[0] ?? null;
  }

  seeded(claims: readonly Claim[]): ClaimQueue {
    return new ClaimQueue([...this.claims, ...claims]);
  }

  discovered(claims: readonly Claim[]): ClaimQueue {
    return new ClaimQueue([...claims, ...this.claims]);
  }

  advanced(): ClaimQueue {
    return new ClaimQueue(this.claims.slice(1));
  }

  closed(): boolean {
    return this.claims.length === 0;
  }
}

export class DocumentRecords {
  readonly people: readonly DocumentRecord[];
  readonly places: readonly DocumentRecord[];

  constructor(init: { people?: readonly DocumentRecord[]; places?: readonly DocumentRecord[] } = {}) {
    this.people = init.people ?? [];
    this.places = init.places ?? [];
  }
}

export interface DocumentClaimsItem {
  id: string;
  people?: readonly { id: string; status?: string }[];
  places?: readonly { id: string; status?: string }[];
}

export class DocumentClaims {
  private readonly item: DocumentClaimsItem;
  private readonly records: DocumentRecords;
  private readonly text: string;

  constructor(input: { item: DocumentClaimsItem; records: DocumentRecords; text: string }) {
    this.item = input.item;
    this.records = input.records;
    this.text = input.text;
  }

  read(): ClaimQueue {
    return new ClaimQueue().seeded([
      ...this.claims("person", this.item.people ?? [], this.records.people),
      ...this.claims("place", this.item.places ?? [], this.records.places),
    ]);
  }

  private claims(
    kind: "person" | "place",
    refs: readonly { id: string; status?: string }[],
    records: readonly DocumentRecord[],
  ): Claim[] {
    return refs
      .filter((ref) => ref.status === "proposed")
      .map((ref) => {
        const record = records.find((entry) => entry.id === ref.id);
        return this.claim(kind, ref.id, record);
      });
  }

  private claim(kind: "person" | "place", recordId: string, record: DocumentRecord | undefined): Claim {
    const name = record?.name ?? recordId;
    const aliases = record?.aliases ?? [];
    const names = record ? [name, ...aliases] : [recordId];
    const hint = String(record?.basis?.text ?? "");
    return new Claim({
      id: `${this.item.id}:${kind}:${recordId}`,
      assertion: {
        kind: "existence",
        subject: { kind, id: recordId, name },
        predicate: null,
        objects: [],
      },
      source: {
        kind: "document",
        item_id: this.item.id,
        quote: surfacingQuote(this.text, names, hint),
      },
    });
  }
}

export { isEntityKind };
export type { RecordMap };
