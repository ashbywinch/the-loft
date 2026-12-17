/** One finding: the sentence and the document that attests it. */

export interface FindingDict {
  text: string;
  item_id: string | null;
}

export class Finding {
  readonly text: string;
  readonly itemId: string | null;

  constructor(text: string, itemId: string | null = null) {
    this.text = text;
    this.itemId = itemId;
  }

  static fromValue(raw: unknown): Finding {
    if (typeof raw === "string") {
      return new Finding(raw.trim());
    }
    const value =
      raw !== null && typeof raw === "object" && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {};
    const itemId = typeof value.item_id === "string" && value.item_id.trim() ? value.item_id.trim() : null;
    return new Finding(String(value.text ?? "").trim(), itemId);
  }

  toDict(): FindingDict {
    return { text: this.text, item_id: this.itemId };
  }
}
