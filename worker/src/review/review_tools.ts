/** The review's read-only tool harness over the published facts. */

import { fillPrompt } from "../prompt_text";
import { ItemSearch } from "./item_search";
import { REVIEW_TEXTS } from "./prompt_text";
import { ReviewContext, ReviewItem, ReviewPerson } from "./review_context";
import { TraceStep } from "./trace_step";

export type ToolResult =
  { error: string } | { note: string } | Record<string, unknown> | Array<Record<string, unknown>>;

const TOOLS = new Set(["search_people", "person", "relationships", "attested", "search_items"]);

export function relevantSentences(text: string, needles: readonly string[], limit = 3): string[] {
  const sentences = text
    .split(/(?<=[.!?])\s+/)
    .map((sentence) => sentence.trim())
    .filter(Boolean);
  const lower = sentences.map((sentence) => sentence.toLowerCase());
  const hits = sentences.filter((_sentence, index) =>
    needles.some((needle) => lower[index].includes(needle.toLowerCase())),
  );
  const pool = hits.length ? hits : sentences;
  return pool.slice(0, limit).map((sentence) => sentence.slice(0, 300));
}

function searchQuery(raw: Record<string, unknown> | null): string {
  return String(raw?.query ?? "")
    .trim()
    .toLowerCase();
}

function personId(raw: Record<string, unknown> | null): string {
  return String(raw?.id ?? "");
}

function itemHit(item: ReviewItem, needles: readonly string[]): Record<string, unknown> {
  return {
    id: item.id,
    title: item.title,
    draft: item.transcriptionStatus === "draft",
    quotes: relevantSentences(item.text(), needles),
  };
}

export class ReviewTools {
  private readonly facts: ReviewContext;
  private readonly search: ItemSearch;

  constructor(facts: ReviewContext, search?: ItemSearch) {
    this.facts = facts;
    this.search = search ?? new ItemSearch(facts.items);
  }

  run(tool: string, args: Record<string, unknown> | null): ToolResult {
    if (!args || !TOOLS.has(tool)) {
      return { error: fillPrompt(REVIEW_TEXTS.tool_unknown, { tool }) };
    }
    switch (tool) {
      case "search_people":
        return this.searchPeople(searchQuery(args));
      case "person":
        return this.person(personId(args));
      case "relationships":
        return this.relationships(personId(args));
      case "attested":
        return this.attested(personId(args));
      case "search_items":
        return this.searchItems(searchQuery(args));
      default:
        return { error: fillPrompt(REVIEW_TEXTS.tool_unknown, { tool }) };
    }
  }

  searchPeople(query: string): ToolResult {
    if (!query) {
      return { error: REVIEW_TEXTS.tool_query_required };
    }
    const hits = this.facts.people
      .filter((person) => person.name.toLowerCase().includes(query) || person.relation.toLowerCase().includes(query))
      .slice(0, 10)
      .map((person) => ({ id: person.id, name: person.name, relation: person.relation }));
    return hits.length ? hits : { note: REVIEW_TEXTS.tool_no_matches };
  }

  person(id: string): ToolResult {
    const person = this.facts.person(id);
    if (!person) {
      return { error: fillPrompt(REVIEW_TEXTS.tool_no_person, { id }) };
    }
    return { id: person.id, name: person.name, relation: person.relation, status: person.status };
  }

  relationships(id: string): ToolResult {
    const edges = this.facts.relationships.filter((edge) => edge.a === id || edge.b === id);
    return edges.length ? edges : { note: REVIEW_TEXTS.tool_no_relationships };
  }

  attested(id: string): ToolResult {
    const person = this.facts.person(id);
    const needles = person ? [person.name, person.firstName()] : [id];
    const lowered = needles.map((needle) => needle.toLowerCase());
    const results: Array<Record<string, unknown>> = [];
    for (const item of this.facts.items) {
      const text = item.text();
      const involved = item.people.includes(id);
      if (involved || lowered.some((needle) => text.toLowerCase().includes(needle))) {
        results.push(itemHit(item, needles));
      }
    }
    return results.length ? results : { note: REVIEW_TEXTS.tool_no_attested };
  }

  searchItems(query: string): ToolResult {
    if (!query) {
      return { error: REVIEW_TEXTS.tool_query_required };
    }
    const terms = ItemSearch.terms(query);
    if (!terms.length) {
      return { error: REVIEW_TEXTS.tool_no_searchable_words };
    }
    const ids = this.search.searchTerms(terms, 5);
    if (!ids.length) {
      return { note: fillPrompt(REVIEW_TEXTS.tool_no_search_hits, { terms: terms.join(", ") }) };
    }
    const byId = new Map(this.facts.items.map((item) => [item.id, item]));
    const hits: Array<Record<string, unknown>> = [];
    for (const itemId of ids) {
      const item = byId.get(itemId);
      if (!item) continue;
      hits.push(itemHit(item, terms));
    }
    return hits;
  }
}

export function runTool(
  tool: string,
  args: Record<string, unknown> | null,
  facts: ReviewContext,
  search?: ItemSearch,
): ToolResult {
  return new ReviewTools(facts, search).run(tool, args);
}

function jsonString(value: string): string {
  return JSON.stringify(value).replace(/[\u007f-\uffff]/g, (char) => {
    return `\\u${char.charCodeAt(0).toString(16).padStart(4, "0")}`;
  });
}

function pythonJson(value: unknown, sortKeys = false): string {
  if (value === null || value === undefined) return "null";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "NaN";
  if (typeof value === "string") return jsonString(value);
  if (Array.isArray(value)) {
    return `[${value.map((entry) => pythonJson(entry, sortKeys)).join(", ")}]`;
  }
  if (typeof value === "object") {
    const prototype = Object.getPrototypeOf(value);
    if (prototype !== Object.prototype && prototype !== null) {
      const name = (value as { constructor?: { name?: string } }).constructor?.name ?? "Object";
      return jsonString(`<${name} object>`);
    }
    const record = value as Record<string, unknown>;
    const keys = sortKeys ? Object.keys(record).sort() : Object.keys(record);
    return `{${keys.map((key) => `${jsonString(key)}: ${pythonJson(record[key], sortKeys)}`).join(", ")}}`;
  }
  return jsonString(String(value));
}

export function factsLedger(trace: readonly TraceStep[], limit = 400): string {
  const lines = new Map<string, string>();
  for (const step of trace) {
    if (!step.tool) continue;
    const args = pythonJson(step.args ?? {}, true);
    let result = pythonJson(step.result);
    if (result.length > limit) {
      result = `${result.slice(0, limit)}…`;
    }
    lines.set(
      `${step.tool}\u0000${args}`,
      fillPrompt(REVIEW_TEXTS.facts_ledger_line, { tool: step.tool, args, result }),
    );
  }
  return [...lines.values()].join("\n");
}
