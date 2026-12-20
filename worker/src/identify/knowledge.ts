/** The standing archive the identification pass resolves mentions against. */

import { fillPrompt } from "../prompt_text";
import { IDENTIFIER_TEXTS } from "./identifier_prompt";

export interface RecordMap {
  [key: string]: unknown;
}

export class Knowledge {
  readonly people: readonly RecordMap[];
  readonly places: readonly RecordMap[];
  readonly themes: readonly RecordMap[];
  readonly items: readonly RecordMap[];

  constructor(
    init: {
      people?: readonly RecordMap[];
      places?: readonly RecordMap[];
      themes?: readonly RecordMap[];
      items?: readonly RecordMap[];
    } = {},
  ) {
    this.people = init.people ?? [];
    this.places = init.places ?? [];
    this.themes = init.themes ?? [];
    this.items = init.items ?? [];
  }

  person(personId: string): RecordMap | undefined {
    return this.people.find((person) => person.id === personId);
  }

  place(placeId: string): RecordMap | undefined {
    return this.places.find((place) => place.id === placeId);
  }

  personNamed(name: string): RecordMap | undefined {
    const wanted = name.trim().toLowerCase();
    if (!wanted) return undefined;
    return this.people.find((person) => {
      const aliases = Array.isArray(person.aliases) ? person.aliases.map(String) : [];
      return (
        String(person.name ?? "")
          .trim()
          .toLowerCase() === wanted || aliases.some((alias) => alias.trim().toLowerCase() === wanted)
      );
    });
  }

  placeNamed(name: string): RecordMap | undefined {
    const wanted = name.trim().toLowerCase();
    if (!wanted) return undefined;
    return this.places.find(
      (place) =>
        String(place.name ?? "")
          .trim()
          .toLowerCase() === wanted,
    );
  }

  render(): string {
    const lines = [IDENTIFIER_TEXTS.knowledge_people];
    for (const person of this.people) {
      let line = fillPrompt(IDENTIFIER_TEXTS.knowledge_person, {
        id: String(person.id ?? ""),
        name: String(person.name ?? ""),
      });
      const aliases = Array.isArray(person.aliases) ? person.aliases.map(String) : [];
      if (aliases.length) {
        line += fillPrompt(IDENTIFIER_TEXTS.knowledge_aliases, { aliases: aliases.join(", ") });
      }
      const dob =
        person.dob !== null && typeof person.dob === "object" && !Array.isArray(person.dob)
          ? (person.dob as Record<string, unknown>).date
          : null;
      if (dob) {
        line += fillPrompt(IDENTIFIER_TEXTS.knowledge_born, { date: String(dob) });
      }
      lines.push(line);
    }
    lines.push(IDENTIFIER_TEXTS.knowledge_places);
    lines.push(
      ...this.places.map((place) =>
        fillPrompt(IDENTIFIER_TEXTS.knowledge_place, {
          id: String(place.id ?? ""),
          name: String(place.name ?? ""),
        }),
      ),
    );
    lines.push(IDENTIFIER_TEXTS.knowledge_themes);
    lines.push(
      ...this.themes.map((theme) =>
        fillPrompt(IDENTIFIER_TEXTS.knowledge_theme, {
          id: String(theme.id ?? ""),
          title: String(theme.title ?? ""),
        }),
      ),
    );
    lines.push(IDENTIFIER_TEXTS.knowledge_artifacts);
    lines.push(
      ...this.items.map((item) =>
        fillPrompt(IDENTIFIER_TEXTS.knowledge_artifact, {
          id: String(item.id ?? ""),
          title: String(item.title ?? ""),
          type: String(item.type ?? ""),
        }),
      ),
    );
    return lines.join("\n");
  }
}
