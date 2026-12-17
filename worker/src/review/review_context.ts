/** The archive's attested facts the review investigation reads. */

export interface DatedValue {
  date?: string;
  precision?: string;
}

export interface ReviewPersonInit {
  id: string;
  name: string;
  aliases?: readonly string[];
  status?: string;
  relation?: string;
  dob?: DatedValue | null;
  dod?: DatedValue | null;
}

export class ReviewPerson {
  readonly id: string;
  readonly name: string;
  readonly aliases: readonly string[];
  readonly status: string;
  readonly relation: string;
  readonly dob: DatedValue | null;
  readonly dod: DatedValue | null;

  constructor(init: ReviewPersonInit) {
    this.id = init.id;
    this.name = init.name;
    this.aliases = init.aliases ?? [];
    this.status = init.status ?? "confirmed";
    this.relation = init.relation ?? "";
    this.dob = init.dob ?? null;
    this.dod = init.dod ?? null;
  }

  static fromRaw(raw: Record<string, unknown>): ReviewPerson {
    const dob =
      raw.dob !== null && typeof raw.dob === "object" && !Array.isArray(raw.dob) ? (raw.dob as DatedValue) : null;
    const dod =
      raw.dod !== null && typeof raw.dod === "object" && !Array.isArray(raw.dod) ? (raw.dod as DatedValue) : null;
    const aliases = Array.isArray(raw.aliases) ? raw.aliases.map(String) : [];
    return new ReviewPerson({
      id: String(raw.id ?? ""),
      name: String(raw.name ?? ""),
      aliases,
      status: typeof raw.status === "string" && raw.status ? raw.status : "confirmed",
      relation: String(raw.relation ?? ""),
      dob,
      dod,
    });
  }

  firstName(): string {
    return this.name.split(/\s+/)[0] || this.name;
  }

  toDict(): Record<string, unknown> {
    const out: Record<string, unknown> = {
      id: this.id,
      name: this.name,
      aliases: [...this.aliases],
      relation: this.relation,
      status: this.status,
    };
    if (this.dob) {
      out.dob = { ...this.dob };
    }
    if (this.dod) {
      out.dod = { ...this.dod };
    }
    return out;
  }
}

export interface ReviewItemInit {
  id: string;
  title: string;
  story?: string;
  transcription?: string;
  transcriptionStatus?: string | null;
  people?: readonly string[];
}

export class ReviewItem {
  readonly id: string;
  readonly title: string;
  readonly story: string;
  readonly transcription: string;
  readonly transcriptionStatus: string | null;
  readonly people: readonly string[];

  constructor(init: ReviewItemInit) {
    this.id = init.id;
    this.title = init.title;
    this.story = init.story ?? "";
    this.transcription = init.transcription ?? "";
    this.transcriptionStatus = init.transcriptionStatus ?? null;
    this.people = init.people ?? [];
  }

  static fromRaw(raw: Record<string, unknown>): ReviewItem {
    const rawPeople = Array.isArray(raw.people) ? raw.people : [];
    const people = rawPeople
      .map((entry) => {
        if (typeof entry === "string") return entry;
        if (entry !== null && typeof entry === "object" && !Array.isArray(entry)) {
          const id = (entry as Record<string, unknown>).id;
          return typeof id === "string" ? id : "";
        }
        return "";
      })
      .filter(Boolean);
    return new ReviewItem({
      id: String(raw.id ?? ""),
      title: String(raw.title ?? ""),
      story: String(raw.story ?? ""),
      transcription: String(raw.transcription ?? ""),
      transcriptionStatus:
        typeof raw.transcription_status === "string"
          ? raw.transcription_status
          : raw.transcriptionStatus !== undefined && raw.transcriptionStatus !== null
            ? String(raw.transcriptionStatus)
            : null,
      people,
    });
  }

  text(): string {
    return this.story || this.transcription;
  }

  toDict(): Record<string, unknown> {
    return {
      id: this.id,
      title: this.title,
      story: this.story,
      transcription_status: this.transcriptionStatus,
      people: [...this.people],
    };
  }
}

export class ReviewContext {
  readonly people: readonly ReviewPerson[];
  readonly items: readonly ReviewItem[];
  readonly relationships: readonly Record<string, unknown>[];

  constructor(
    init: {
      people?: readonly ReviewPerson[];
      items?: readonly ReviewItem[];
      relationships?: readonly Record<string, unknown>[];
    } = {},
  ) {
    this.people = init.people ?? [];
    this.items = init.items ?? [];
    this.relationships = init.relationships ?? [];
  }

  static fromRaw(raw: {
    people?: readonly Record<string, unknown>[];
    items?: readonly Record<string, unknown>[];
    relationships?: readonly Record<string, unknown>[];
  }): ReviewContext {
    return new ReviewContext({
      people: (raw.people ?? []).map((person) => ReviewPerson.fromRaw(person)),
      items: (raw.items ?? []).map((item) => ReviewItem.fromRaw(item)),
      relationships: raw.relationships ?? [],
    });
  }

  person(personId: string): ReviewPerson | undefined {
    return this.people.find((person) => person.id === personId);
  }
}
