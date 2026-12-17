/** The standing archive the identification pass resolves mentions against. */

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
    const lines = ["People:"];
    for (const person of this.people) {
      const info = [`  ${String(person.id ?? "")} — ${String(person.name ?? "")}`];
      const aliases = Array.isArray(person.aliases) ? person.aliases.map(String) : [];
      if (aliases.length) {
        info.push(`(aliases: ${aliases.join(", ")})`);
      }
      const dob =
        person.dob !== null && typeof person.dob === "object" && !Array.isArray(person.dob)
          ? (person.dob as Record<string, unknown>).date
          : null;
      if (dob) {
        info.push(`(born ${String(dob)})`);
      }
      lines.push(info.join(" "));
    }
    lines.push("Places:");
    lines.push(...this.places.map((place) => `  ${String(place.id ?? "")} — ${String(place.name ?? "")}`));
    lines.push("Themes:");
    lines.push(...this.themes.map((theme) => `  ${String(theme.id ?? "")} — ${String(theme.title ?? "")}`));
    lines.push("Artifacts:");
    lines.push(
      ...this.items.map(
        (item) => `  ${String(item.id ?? "")} — ${String(item.title ?? "")} (${String(item.type ?? "")})`,
      ),
    );
    return lines.join("\n");
  }
}
