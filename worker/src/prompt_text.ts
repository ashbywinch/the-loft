/** The shared review and identify prompt text, validated before use. */

import reviewRaw from "./review/prompt_text.json";
import identifyRaw from "./identify/identifier_prompt.json";

export class PromptError extends Error {}

export interface PromptTexts {
  reviewSystem: string;
  reviewVerdict: string;
  reviewTools: string;
  identifierSystem: string;
}

function promptField(raw: unknown, fileName: string, key: string): string {
  if (raw === null || typeof raw !== "object" || Array.isArray(raw)) {
    throw new PromptError(`${fileName} must hold a JSON object`);
  }
  const value = (raw as Record<string, unknown>)[key];
  if (typeof value !== "string" || !value) {
    throw new PromptError(`${fileName} is missing the prompt field '${key}'`);
  }
  return value;
}

export function loadPromptTexts(review: unknown, identify: unknown): PromptTexts {
  return {
    reviewSystem: promptField(review, "prompt_text.json", "system"),
    reviewVerdict: promptField(review, "prompt_text.json", "verdict"),
    reviewTools: promptField(review, "prompt_text.json", "tools"),
    identifierSystem: promptField(identify, "identifier_prompt.json", "system"),
  };
}

export const PROMPT_TEXTS: PromptTexts = loadPromptTexts(reviewRaw, identifyRaw);
