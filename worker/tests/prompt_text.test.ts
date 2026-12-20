// @vitest-environment node
import { describe, expect, it } from "vitest";

import identifyRaw from "../src/identify/identifier_prompt.json";
import { Identifier } from "../src/identify";
import { PROMPT_TEXTS, fillPrompt, loadPromptTexts } from "../src/prompt_text";
import { Investigation, reviewPrompt } from "../src/review";
import reviewRaw from "../src/review/prompt_text.json";

function withoutField(record: Record<string, string>, field: string): Record<string, string> {
  const out = { ...record };
  delete out[field];
  return out;
}

describe("the shared prompt texts", () => {
  it("loads review and identify prompts from the shared JSON files", () => {
    const prompt = reviewPrompt();
    expect(prompt.system).toBe(PROMPT_TEXTS.review.system);
    expect(prompt.verdict).toBe(PROMPT_TEXTS.review.verdict);
    expect(PROMPT_TEXTS.review.decisions).toBe(Investigation.DECISIONS);
    expect(PROMPT_TEXTS.review.tools).toBe(Investigation.TOOLS_DESC);
    expect(Identifier.SYSTEM).toBe(PROMPT_TEXTS.identify.system);
    expect(PROMPT_TEXTS.review.system).toBeTruthy();
    expect(PROMPT_TEXTS.review.verdict).toBeTruthy();
    expect(PROMPT_TEXTS.review.decisions).toBeTruthy();
    expect(PROMPT_TEXTS.review.tools).toBeTruthy();
    expect(PROMPT_TEXTS.identify.system).toBeTruthy();
    expect(PROMPT_TEXTS.identify.document_line).toBeTruthy();
  });

  it("fails loudly on a missing prompt field", () => {
    expect(() => loadPromptTexts(withoutField(PROMPT_TEXTS.review, "tools"), PROMPT_TEXTS.identify)).toThrow(/tools/);
    expect(() => loadPromptTexts(PROMPT_TEXTS.review, withoutField(PROMPT_TEXTS.identify, "system"))).toThrow(/system/);
  });

  it("fails loudly on a missing decisions field", () => {
    expect(() => loadPromptTexts(withoutField(PROMPT_TEXTS.review, "decisions"), PROMPT_TEXTS.identify)).toThrow(
      /decisions/,
    );
  });

  it.each(["", 7, null])("requires a prompt field to be a nonempty string (%j)", (badValue) => {
    expect(() => loadPromptTexts({ ...PROMPT_TEXTS.review, tools: badValue }, PROMPT_TEXTS.identify)).toThrow(/tools/);
    expect(() => loadPromptTexts({ ...PROMPT_TEXTS.review, decisions: badValue }, PROMPT_TEXTS.identify)).toThrow(
      /decisions/,
    );
    expect(() => loadPromptTexts(PROMPT_TEXTS.review, { ...PROMPT_TEXTS.identify, system: badValue })).toThrow(
      /system/,
    );
  });

  it("fails loudly on a non-object prompt file", () => {
    expect(() => loadPromptTexts([], PROMPT_TEXTS.identify)).toThrow(/JSON object/);
    expect(() => loadPromptTexts(PROMPT_TEXTS.review, [])).toThrow(/JSON object/);
  });

  it("loads and requires every field in both shared JSON files", () => {
    expect(Object.keys(PROMPT_TEXTS.review).sort()).toEqual(Object.keys(reviewRaw).sort());
    expect(Object.keys(PROMPT_TEXTS.identify).sort()).toEqual(Object.keys(identifyRaw).sort());
    for (const key of Object.keys(reviewRaw)) {
      expect(() => loadPromptTexts(withoutField(PROMPT_TEXTS.review, key), PROMPT_TEXTS.identify)).toThrow(
        new RegExp(key),
      );
      expect(() => loadPromptTexts({ ...PROMPT_TEXTS.review, [key]: 7 }, PROMPT_TEXTS.identify)).toThrow(
        new RegExp(key),
      );
    }
    for (const key of Object.keys(identifyRaw)) {
      expect(() => loadPromptTexts(PROMPT_TEXTS.review, withoutField(PROMPT_TEXTS.identify, key))).toThrow(
        new RegExp(key),
      );
      expect(() => loadPromptTexts(PROMPT_TEXTS.review, { ...PROMPT_TEXTS.identify, [key]: 7 })).toThrow(
        new RegExp(key),
      );
    }
  });

  it("fails loudly on a missing placeholder", () => {
    expect(fillPrompt("Hello {name}", { name: "Alex" })).toBe("Hello Alex");
    expect(() => fillPrompt("Hello {name}", { who: "Alex" })).toThrow(/missing prompt placeholder 'name'/);
  });

  it("inserts values verbatim without re-expanding placeholder-looking text", () => {
    const text = fillPrompt("Reviewer: {who} — {note}", { who: "Bob {name}", note: "Alex {note}" });
    expect(text).toBe("Reviewer: Bob {name} — Alex {note}");
  });
});
