// @vitest-environment node
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import {
  ArcRun,
  CachingRun,
  EXHAUSTED_UNCERTAINTY_FLOW,
  WRONG_PERSON_CONTRADICTION_FLOW,
  ReviewRun,
} from "../evals/eval_review";
import { saveRun } from "../evals/save_run";
import { Contradiction, Finding, ReviewVerdict, TraceStep, renderHistory, reviewPrompt } from "../src/review";

function wrongPersonVerdict(): ReviewVerdict {
  return new ReviewVerdict({
    relevant: "true",
    contradiction: new Contradiction("false", ""),
    confidence: "think_so",
    note: "You recall a living Walter, but the war record says Walter died in 1917.",
    findings: [new Finding("The war record says: 'Walter Whitlock died on 2 April 1917, aged 21.'", "item-war-record")],
    question: "Which Walter do you remember as alive — the one who died in 1917, or the younger Walter?",
  });
}

describe("the review eval conditions", () => {
  it("carries the whole verdict when a contradiction condition fails", () => {
    const error = new ReviewRun(WRONG_PERSON_CONTRADICTION_FLOW, wrongPersonVerdict()).contradiction();
    expect(error).not.toBeNull();
    expect(error).toContain("expected true, got false");
    expect(error).toContain("Which Walter do you remember as alive");
    expect(error).toContain("item-war-record");
    expect(error).toContain("think_so");
    expect(error).toContain("You recall a living Walter");
  });

  it("carries relevance and confidence failures too", () => {
    const offTopic = new ReviewVerdict({ relevant: "false", confidence: "definitely" });
    const relevanceError = new ReviewRun(WRONG_PERSON_CONTRADICTION_FLOW, offTopic).relevant();
    expect(relevanceError).not.toBeNull();
    expect(relevanceError).toContain("relevant='false'");
    expect(relevanceError).toContain("confidence='definitely'");

    const wrongCertainty = new ReviewVerdict({ relevant: "true", confidence: "definitely" });
    const certaintyError = new ReviewRun(EXHAUSTED_UNCERTAINTY_FLOW, wrongCertainty).confidence();
    expect(certaintyError).not.toBeNull();
    expect(certaintyError).toContain("confidence: expected one of ('dont_know',)");
    expect(certaintyError).toContain("confidence='definitely'");
  });

  function contradictionVerdict(detail: string): ReviewVerdict {
    return new ReviewVerdict({
      relevant: "true",
      contradiction: new Contradiction("true", detail),
      confidence: "think_so",
      findings: [
        new Finding("The war record says: 'Walter Whitlock died on 2 April 1917, aged 21.'", "item-war-record"),
      ],
    });
  }

  it("requires a contradiction to be about someone the statement names", () => {
    for (const detail of [
      "Walter Whitlock died on 2 April 1917, so Nora cannot have.",
      "Walter Whitlock died in the war, so Nora cannot have.",
      "Nora Whitlock had a child in 1921, so she could not have died in the war.",
    ]) {
      expect(new ReviewRun(WRONG_PERSON_CONTRADICTION_FLOW, contradictionVerdict(detail)).contradiction()).toBeNull();
    }
    const thirdPerson = new ReviewRun(
      WRONG_PERSON_CONTRADICTION_FLOW,
      contradictionVerdict("Pearl Whitlock was never married, so that memory cannot be right."),
    ).contradiction();
    expect(thirdPerson).not.toBeNull();
    expect(thirdPerson).toContain("about no one the statement names (Nora, Walter)");
    const anonymous = new ReviewRun(
      WRONG_PERSON_CONTRADICTION_FLOW,
      contradictionVerdict("The records contradict that in 1917."),
    ).contradiction();
    expect(anonymous).not.toBeNull();
    expect(anonymous).toContain("about no one the statement names");
  });

  it("does not treat a lookalike name as the name", () => {
    const error = new ReviewRun(
      WRONG_PERSON_CONTRADICTION_FLOW,
      contradictionVerdict("Honora was never married, so that memory cannot be right."),
    ).contradiction();
    expect(error).not.toBeNull();
    expect(error).toContain("about no one the statement names");
  });
});

const REVIEWER_TEXT = "I'm not sure who it was — but we visited an older relative in Mallowfield.";
const REVIEWER_MESSAGE = { role: "user" as const, text: REVIEWER_TEXT, when: "" };

function evidenceVerdict(): ReviewVerdict {
  return new ReviewVerdict({
    relevant: "true",
    confidence: "think_so",
    note: "the Mallowfield lead",
    question: "Is the Mallowfield visit the same one?",
    raw: '{"question": "Is the Mallowfield visit the same one?"}',
    prompt: `Reviewer: Alex\n\n${renderHistory([REVIEWER_MESSAGE])}`,
    finalPrompt: `Reviewer: Alex\n\n${renderHistory([REVIEWER_MESSAGE])}\n\nTool result (search_items): {}`,
    trace: [
      new TraceStep('{"tool": "search_items"}', "The reviewer named Mallowfield — look it up."),
      new TraceStep(
        '{"question": "Is the Mallowfield visit the same one?"}',
        "The visit matches the recorded story.",
        "search_items",
        { query: "Mallowfield" },
        { note: "1 item: the Mallowfield visit" },
      ),
    ],
  });
}

describe("the failing eval's evidence", () => {
  it("carries the prompt, the answer and every step", () => {
    const text = evidenceVerdict().evidence(reviewPrompt().system);
    expect(text).toContain("You are the family's genealogist");
    expect(text).toContain("Tool result (search_items)");
    expect(text).toContain("The reviewer named Mallowfield — look it up.");
    expect(text).toContain("The visit matches the recorded story.");
    expect(text).toContain("1 item: the Mallowfield visit");
    expect(text).toContain("[assistant] Is the Mallowfield visit the same one?");
  });

  it("renders the reviewer's words once", () => {
    expect(evidenceVerdict().evidence().split(REVIEWER_TEXT).length - 1).toBe(1);
  });

  it("says so when a turn stated no reasoning", () => {
    const verdict = new ReviewVerdict({ raw: "{}", trace: [new TraceStep("an answer", "")] });
    expect(verdict.evidence()).toContain("[assistant reasoning] ");
  });

  it("gives the arc and caching runs their own shape", () => {
    const arc = new ArcRun(evidenceVerdict(), evidenceVerdict());
    const text = arc.transcript();
    expect(text.indexOf("turn 1:")).toBeLessThan(text.indexOf("turn 2:"));
    const caching = new CachingRun(["first prompt", "first prompt + second"]);
    expect(caching.transcript().split("\n")[0]).toBe("turn 1:");
  });

  it("writes a run whole for the artefact", () => {
    const directory = mkdtempSync(join(tmpdir(), "loft-eval-run-"));
    try {
      const verdict = evidenceVerdict();
      saveRun("the flow", { flow: "the flow", verdict: verdict.toDict() }, verdict.evidence(), directory);
      const written = JSON.parse(readFileSync(join(directory, "the-flow.json"), "utf8")) as Record<string, any>;
      expect(written.flow).toBe("the flow");
      expect(written.verdict.question).toBe("Is the Mallowfield visit the same one?");
      expect(written.conversation).toContain("The visit matches the recorded story.");
    } finally {
      rmSync(directory, { recursive: true, force: true });
    }
  });
});
