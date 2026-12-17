/** The contradiction a review turn found between the reviewer's words and the archive's attested facts. */

export class Contradiction {
  readonly found: string;
  readonly detail: string;

  constructor(found = "", detail = "") {
    this.found = found;
    this.detail = detail;
  }

  static fromDict(raw: Record<string, unknown>): Contradiction {
    return new Contradiction(
      String(raw.found ?? "")
        .trim()
        .toLowerCase(),
      String(raw.detail ?? ""),
    );
  }

  toDict(): { found: string; detail: string } {
    return { found: this.found, detail: this.detail };
  }
}
