/** The identification pass: one document's people and places. */

import { jsonObject } from "../json_object";
import { ModelChatClient } from "../model_client";
import { fillPrompt } from "../prompt_text";
import { surfacingQuote } from "./surfacing";
import { IDENTIFIER_SYSTEM_PROMPT, IDENTIFIER_TEXTS } from "./identifier_prompt";
import { Knowledge, RecordMap } from "./knowledge";

export class IdentificationError extends Error {}

const KINSHIP_TERMS = new Set([
  "dad",
  "daddy",
  "father",
  "mum",
  "mummy",
  "mom",
  "mother",
  "mam",
  "grandma",
  "granny",
  "gran",
  "nana",
  "nanny",
  "grandad",
  "granddad",
  "grandpa",
  "grandfather",
  "grandmother",
  "aunt",
  "aunty",
  "auntie",
  "uncle",
  "sister",
  "brother",
  "cousin",
]);

const NAME_LIMIT = 80;

export interface MentionInit {
  kind: "person" | "place";
  name: string;
  match?: string | null;
  quote?: string;
}

export class Mention {
  readonly kind: "person" | "place";
  readonly name: string;
  readonly match: string | null;
  readonly quote: string;

  constructor(init: MentionInit) {
    this.kind = init.kind;
    this.name = init.name;
    this.match = init.match ?? null;
    this.quote = init.quote ?? "";
  }

  static fromRaw(raw: Record<string, unknown>): Mention {
    const kind = raw.kind;
    const name = raw.name;
    if ((kind !== "person" && kind !== "place") || typeof name !== "string" || !name.trim()) {
      throw new Error(`mention needs a known kind and a name: ${JSON.stringify(raw)}`);
    }
    if (name.trim().length > NAME_LIMIT) {
      throw new Error(`mention name is longer than ${NAME_LIMIT} characters: ${JSON.stringify(name)}`);
    }
    const match = typeof raw.match === "string" && raw.match.trim() ? raw.match.trim() : null;
    return new Mention({
      kind,
      name: name.trim(),
      match,
      quote: typeof raw.quote === "string" ? raw.quote.trim() : "",
    });
  }

  static fromList(raw: unknown, kind?: "person" | "place"): Mention[] {
    if (!Array.isArray(raw)) return [];
    const seen = new Set<string>();
    const out: Mention[] = [];
    for (const entry of raw) {
      if (entry === null || typeof entry !== "object" || Array.isArray(entry)) continue;
      const rawEntry = entry as Record<string, unknown>;
      try {
        const mention = kind !== undefined ? Mention.fromRaw({ ...rawEntry, kind }) : Mention.fromRaw(rawEntry);
        const key = `${mention.kind}\u0000${mention.name.toLowerCase()}`;
        if (seen.has(key)) continue;
        seen.add(key);
        out.push(mention);
      } catch {
        continue;
      }
    }
    return out;
  }

  isKinshipTerm(): boolean {
    return this.kind === "person" && KINSHIP_TERMS.has(this.name.trim().toLowerCase());
  }
}

export class Identification {
  readonly itemId: string;
  readonly people: readonly RecordMap[];
  readonly places: readonly RecordMap[];

  constructor(itemId: string, people: readonly RecordMap[] = [], places: readonly RecordMap[] = []) {
    this.itemId = itemId;
    this.people = people;
    this.places = places;
  }

  peopleRefs(): Array<{ id: string; status: string }> {
    return this.people.map((person) => ({ id: String(person.id ?? ""), status: "proposed" }));
  }

  placeRefs(): Array<{ id: string; status: string }> {
    return this.places.map((place) => ({ id: String(place.id ?? ""), status: "proposed" }));
  }

  toDict(): Record<string, unknown> {
    return {
      item_id: this.itemId,
      people: this.people.map((person) => ({ ...person })),
      places: this.places.map((place) => ({ ...place })),
    };
  }
}

export interface IdentifyItem {
  id: string;
  title?: string;
  date?: string;
}

function slug(name: string): string {
  const value = name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40);
  return value || "new";
}

export class Identifier {
  static readonly MAX_PEOPLE = 40;
  static readonly MAX_PLACES = 25;
  static readonly SYSTEM = IDENTIFIER_SYSTEM_PROMPT;

  private readonly item: IdentifyItem;
  private readonly text: string;
  private readonly knowledge: Knowledge;
  private readonly used: Set<string>;

  constructor(input: { item: IdentifyItem; text: string; knowledge: Knowledge }) {
    this.item = input.item;
    this.text = input.text;
    this.knowledge = input.knowledge;
    this.used = new Set([
      ...this.knowledge.people.map((person) => String(person.id ?? "")),
      ...this.knowledge.places.map((place) => String(place.id ?? "")),
    ]);
  }

  async read(client: ModelChatClient): Promise<Identification> {
    let parsed: Record<string, unknown>;
    try {
      parsed = jsonObject(await client.chat(Identifier.SYSTEM, this.context()));
    } catch (error) {
      throw new IdentificationError(
        fillPrompt(IDENTIFIER_TEXTS.identification_failed, {
          error: error instanceof Error ? error.message : String(error),
        }),
      );
    }
    const mentions = [...Mention.fromList(parsed.people, "person"), ...Mention.fromList(parsed.places, "place")];
    const people = new Map<string, RecordMap>();
    const places = new Map<string, RecordMap>();
    for (const mention of mentions) {
      const quote = surfacingQuote(this.text, [mention.name], mention.quote);
      if (!quote) {
        continue;
      }
      if (mention.kind === "person") {
        const person = this.person(mention, quote);
        if (!people.has(String(person.id ?? ""))) people.set(String(person.id ?? ""), person);
      } else {
        const place = this.place(mention, quote);
        if (!places.has(String(place.id ?? ""))) places.set(String(place.id ?? ""), place);
      }
    }
    return new Identification(
      this.item.id,
      [...people.values()].slice(0, Identifier.MAX_PEOPLE),
      [...places.values()].slice(0, Identifier.MAX_PLACES),
    );
  }

  private context(): string {
    return [
      fillPrompt(IDENTIFIER_TEXTS.document_line, {
        title: this.item.title || this.item.id,
        date: this.item.date ?? "",
      }),
      fillPrompt(IDENTIFIER_TEXTS.standing_knowledge, { knowledge: this.knowledge.render() }),
      fillPrompt(IDENTIFIER_TEXTS.document_text, { text: this.text }),
    ].join("\n\n");
  }

  private person(mention: Mention, quote: string): RecordMap {
    const matched = this.matched(mention);
    if (matched && mention.kind === "person") {
      return matched;
    }
    return {
      id: this.uniqueId("p", slug(mention.name)),
      name: mention.name,
      aliases: [],
      years: "—",
      relation: fillPrompt(IDENTIFIER_TEXTS.relation_mentioned, { title: this.item.title || this.item.id }),
      bio: "",
      status: "proposed",
      basis: this.basis(quote),
    };
  }

  private place(mention: Mention, quote: string): RecordMap {
    const matched = this.matched(mention);
    if (matched && mention.kind === "place") {
      return matched;
    }
    return {
      id: this.uniqueId("pl", slug(mention.name)),
      name: mention.name,
      note: fillPrompt(IDENTIFIER_TEXTS.place_mentioned, { title: this.item.title || this.item.id }),
      precision: "",
      lat: null,
      lng: null,
      x: null,
      y: null,
      status: "proposed",
      basis: this.basis(quote),
    };
  }

  private matched(mention: Mention): RecordMap | undefined {
    if (mention.kind === "person" && mention.isKinshipTerm()) {
      return undefined;
    }
    if (mention.match) {
      const direct =
        mention.kind === "person" ? this.knowledge.person(mention.match) : this.knowledge.place(mention.match);
      if (direct) return direct;
    }
    return mention.kind === "person"
      ? this.knowledge.personNamed(mention.name)
      : this.knowledge.placeNamed(mention.name);
  }

  private basis(quote: string): Record<string, string> {
    return { text: quote, by: IDENTIFIER_TEXTS.basis_by, when: this.item.date ?? "" };
  }

  private uniqueId(prefix: string, name: string): string {
    const candidate = `${prefix}-${name}`;
    if (!this.used.has(candidate)) {
      this.used.add(candidate);
      return candidate;
    }
    let index = 2;
    while (this.used.has(`${candidate}-${index}`)) {
      index += 1;
    }
    const unique = `${candidate}-${index}`;
    this.used.add(unique);
    return unique;
  }
}

export async function identify(
  client: ModelChatClient,
  input: { item: IdentifyItem; text: string; knowledge: Knowledge },
): Promise<Identification> {
  return new Identifier(input).read(client);
}
