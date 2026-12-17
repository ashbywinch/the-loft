// @vitest-environment node
import { describe, expect, it } from "vitest";

import { Identifier } from "../src/identify";
import { PROMPT_TEXTS, loadPromptTexts } from "../src/prompt_text";
import { Investigation, reviewPrompt } from "../src/review";

describe("the shared prompt texts", () => {
  it("loads review and identify prompts from the shared JSON files", () => {
    const prompt = reviewPrompt();
    expect(prompt.system).toBe(PROMPT_TEXTS.reviewSystem);
    expect(prompt.verdict).toBe(PROMPT_TEXTS.reviewVerdict);
    expect(PROMPT_TEXTS.reviewTools).toBe(Investigation.TOOLS_DESC);
    expect(Identifier.SYSTEM).toBe(PROMPT_TEXTS.identifierSystem);
    expect(PROMPT_TEXTS.reviewSystem).toBeTruthy();
    expect(PROMPT_TEXTS.reviewVerdict).toBeTruthy();
    expect(PROMPT_TEXTS.reviewTools).toBeTruthy();
    expect(PROMPT_TEXTS.identifierSystem).toBeTruthy();
  });

  it("fails loudly on a missing prompt field", () => {
    expect(() =>
      loadPromptTexts({ system: "review system", verdict: "review verdict" }, { system: "identifier system" }),
    ).toThrow(/tools/);
  });

  it.each(["", 7, null])("requires a prompt field to be a nonempty string (%j)", (badValue) => {
    expect(() =>
      loadPromptTexts(
        { system: "review system", verdict: "review verdict", tools: badValue },
        { system: "identifier system" },
      ),
    ).toThrow(/tools/);
  });

  it("fails loudly on a non-object prompt file", () => {
    expect(() => loadPromptTexts([], { system: "identifier system" })).toThrow(/JSON object/);
  });
});
