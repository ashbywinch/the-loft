/** The review investigation loop. */

import { jsonObject } from "../json_object";
import { ModelChatClient } from "../model_client";
import { ItemSearch } from "./item_search";
import { renderHistory, ReviewMessage } from "./message";
import { ReviewContext, ReviewPerson } from "./review_context";
import { fillPrompt } from "../prompt_text";
import { Investigation, ReviewPrompt, claimFor, reviewPrompt, reviewUser, steerMessage } from "./review_prompt";
import { REVIEW_TEXTS } from "./prompt_text";
import { factsLedger, runTool, ToolResult } from "./review_tools";
import { ReviewVerdict } from "./review_verdict";
import { TraceStep } from "./trace_step";

export class ReviewError extends Error {}

function pythonRepr(value: unknown): string {
  if (value === null || value === undefined) return "None";
  if (typeof value === "boolean") return value ? "True" : "False";
  if (typeof value === "number") return String(value);
  if (typeof value === "string") {
    const escaped = value
      .replace(/\\/g, "\\\\")
      .replace(/'/g, "\\'")
      .replace(/\n/g, "\\n")
      .replace(/\r/g, "\\r")
      .replace(/\t/g, "\\t");
    return `'${escaped}'`;
  }
  if (Array.isArray(value)) {
    return `[${value.map((entry) => pythonRepr(entry)).join(", ")}]`;
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).map(
      ([key, entry]) => `${pythonRepr(key)}: ${pythonRepr(entry)}`,
    );
    return `{${entries.join(", ")}}`;
  }
  return String(value);
}

async function deliberated(
  client: ModelChatClient,
  system: string,
  user: string,
  warn: (message: string) => void,
): Promise<string> {
  let raw = await client.chat(system, user, { reasoning: true });
  const deliberation = client.lastReasoning;
  if (deliberation === undefined || deliberation === null) {
    warn("review: this client reports no deliberation — a surface answer cannot be told apart");
  } else if (deliberation === "") {
    warn("review: the model answered without its deliberation — drawing again");
    raw = await client.chat(system, user, { reasoning: true });
  }
  return raw;
}

export class ReviewInvestigation {
  static investigate(
    client: ModelChatClient,
    input: {
      text: string;
      person: ReviewPerson;
      who: string;
      facts: ReviewContext;
      history?: readonly ReviewMessage[];
      warn?: (message: string) => void;
    },
  ): Promise<ReviewVerdict> {
    return investigate(client, input);
  }
}

export async function investigate(
  client: ModelChatClient,
  input: {
    text: string;
    person: ReviewPerson;
    who: string;
    facts: ReviewContext;
    history?: readonly ReviewMessage[];
    warn?: (message: string) => void;
  },
): Promise<ReviewVerdict> {
  const text = String(input.text ?? "").trim();
  if (!text) {
    throw new ReviewError("no answer given");
  }
  const warn = input.warn ?? ((message: string) => console.warn(message));
  const claim = claimFor(input.person);
  const history = input.history ?? [];
  const conversation = renderHistory([...history, { role: "user", text, when: "" }]);
  let user = reviewUser({ who: input.who, claim, facts: input.facts, conversation });
  const prompt: ReviewPrompt = reviewPrompt();
  let toolCalls = 0;
  const trace: TraceStep[] = [];
  const search = new ItemSearch(input.facts.items);
  const basePrompt = user;
  const turns = Investigation.MAX_STEPS + Investigation.VERDICT_AND_CORRECTION_TURNS;
  for (let turn = 0; turn < turns; turn += 1) {
    let raw: string;
    let parsed: Record<string, unknown>;
    try {
      raw = await deliberated(client, prompt.system, user, warn);
      parsed = jsonObject(raw);
    } catch (error) {
      throw new ReviewError(`investigation failed: ${error instanceof Error ? error.message : String(error)}`);
    }
    const tool = String(parsed.tool ?? "").trim();
    const reasoning = client.lastReasoning ?? "";
    if (tool) {
      toolCalls += 1;
      if (toolCalls > Investigation.MAX_TOOL_CALLS) {
        trace.push(new TraceStep(raw, reasoning));
        user += fillPrompt(REVIEW_TEXTS.previous_answer, { answer: raw }) + REVIEW_TEXTS.over_budget;
        continue;
      }
      const rawArgs =
        parsed.args !== null && typeof parsed.args === "object" && !Array.isArray(parsed.args)
          ? (parsed.args as Record<string, unknown>)
          : {};
      const wireArgs: Record<string, unknown> = { ...rawArgs };
      const wire: ToolResult = runTool(tool, wireArgs, input.facts, search);
      trace.push(new TraceStep(raw, reasoning, tool, wireArgs, wire));
      user += fillPrompt(REVIEW_TEXTS.tool_result, { tool, result: pythonRepr(wire) });
      user += fillPrompt(REVIEW_TEXTS.facts_ledger, { ledger: factsLedger(trace) });
      continue;
    }
    trace.push(new TraceStep(raw, reasoning));
    const verdict = ReviewVerdict.fromDict(parsed);
    if (verdict.complete) {
      return verdict.withRun(raw, trace, basePrompt, user);
    }
    user +=
      fillPrompt(REVIEW_TEXTS.previous_answer, { answer: raw }) +
      fillPrompt(REVIEW_TEXTS.correction, { verdict: prompt.verdict });
  }
  throw new ReviewError("investigation did not conclude");
}

export function reviewMessage(result: ReviewVerdict, person: ReviewPerson): string {
  if (result.contradiction.found === "true") {
    return fillPrompt(REVIEW_TEXTS.contradiction_reply, { detail: result.contradiction.detail });
  }
  if (result.relevant === "false") {
    return steerMessage(person, result.note);
  }
  return result.rendered().trim() || REVIEW_TEXTS.reply_fallback;
}
