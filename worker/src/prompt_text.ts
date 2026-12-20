/** The shared review and identify prompt text, validated before use. */

import reviewRaw from "./review/prompt_text.json";
import identifyRaw from "./identify/identifier_prompt.json";

export class PromptError extends Error {}

const REVIEW_FIELDS = [
  "system",
  "verdict",
  "tools",
  "decisions",
  "reviewer",
  "uploaded_document",
  "claim_base",
  "claim_relation",
  "claim_line",
  "known_family",
  "facts_people",
  "facts_person",
  "facts_status",
  "facts_born",
  "facts_died",
  "facts_relation",
  "facts_items",
  "facts_item",
  "facts_draft",
  "question_rule",
  "new_statement_rule",
  "conversation",
  "role_family",
  "role_reasoning",
  "role_assistant",
  "previous_answer",
  "over_budget",
  "tool_result",
  "facts_ledger",
  "correction",
  "confirmation_attested",
  "confirmation_estimated",
  "confirmation_delete",
  "confirmation_pending",
  "default_guess",
  "steer",
  "steer_topic",
  "contradiction_reply",
  "reply_fallback",
  "documents_show",
  "evidence_system",
  "evidence_prompt",
  "evidence_answer",
  "tool_unknown",
  "tool_query_required",
  "tool_no_matches",
  "tool_no_person",
  "tool_no_relationships",
  "tool_no_attested",
  "tool_no_searchable_words",
  "tool_no_search_hits",
  "facts_ledger_line",
  "no_answer",
  "investigation_failed",
  "investigation_inconclusive",
  "warn_no_deliberation",
  "warn_empty_deliberation",
] as const;

const IDENTIFY_FIELDS = [
  "system",
  "document_line",
  "standing_knowledge",
  "document_text",
  "knowledge_people",
  "knowledge_person",
  "knowledge_aliases",
  "knowledge_born",
  "knowledge_places",
  "knowledge_place",
  "knowledge_themes",
  "knowledge_theme",
  "knowledge_artifacts",
  "knowledge_artifact",
  "relation_mentioned",
  "place_mentioned",
  "receipt_already",
  "receipt_attested",
  "receipt_estimated",
  "receipt_delete",
  "receipt_pending",
  "default_guess",
  "identification_failed",
  "basis_by",
] as const;

export type ReviewField = (typeof REVIEW_FIELDS)[number];
export type IdentifyField = (typeof IDENTIFY_FIELDS)[number];
export type ReviewPromptTexts = Record<ReviewField, string>;
export type IdentifyPromptTexts = Record<IdentifyField, string>;

export interface PromptTexts {
  review: ReviewPromptTexts;
  identify: IdentifyPromptTexts;
}

export function fillPrompt(template: string, values: Record<string, string>): string {
  const placeholder = /\{(\w+)\}/g;
  let out = "";
  let cursor = 0;
  let match: RegExpExecArray | null;
  while ((match = placeholder.exec(template)) !== null) {
    out += template.slice(cursor, match.index);
    const key = match[1];
    if (!Object.hasOwn(values, key)) {
      throw new PromptError(`missing prompt placeholder '${key}'`);
    }
    out += values[key];
    cursor = match.index + match[0].length;
  }
  return out + template.slice(cursor);
}

function promptFields(raw: unknown, fileName: string, keys: readonly string[]): Record<string, string> {
  if (raw === null || typeof raw !== "object" || Array.isArray(raw)) {
    throw new PromptError(`${fileName} must hold a JSON object`);
  }
  const out: Record<string, string> = {};
  for (const key of keys) {
    const value = (raw as Record<string, unknown>)[key];
    if (typeof value !== "string" || !value) {
      throw new PromptError(`${fileName} is missing the prompt field '${key}'`);
    }
    out[key] = value;
  }
  return out;
}

export function loadPromptTexts(review: unknown, identify: unknown): PromptTexts {
  return {
    review: promptFields(review, "prompt_text.json", REVIEW_FIELDS) as ReviewPromptTexts,
    identify: promptFields(identify, "identifier_prompt.json", IDENTIFY_FIELDS) as IdentifyPromptTexts,
  };
}

export const PROMPT_TEXTS: PromptTexts = loadPromptTexts(reviewRaw, identifyRaw);
