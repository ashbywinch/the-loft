/// <reference types="node" />
/** The Node bridge the laptop's Python service uses to run the shared TS engine. */

import { createInterface } from "node:readline";

import { IdentificationError, Identifier, Knowledge } from "./identify";
import { ChatOptions, ModelChatClient } from "./model_client";
import {
  Investigation,
  ItemSearch,
  ReviewContext,
  ReviewError,
  ReviewItem,
  ReviewPerson,
  ReviewVerdict,
  investigate,
  reviewMessage,
  JsonObjectError,
  confirmationMessage,
  reviewPrompt,
  steerMessage,
} from "./review";
import type { ReviewMessage } from "./review/message";
import { renderHistory } from "./review/message";
import { factsLedger, runTool } from "./review/review_tools";
import { TraceStep } from "./review/trace_step";

type JsonObject = Record<string, unknown>;

function isObject(value: unknown): value is JsonObject {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function asObject(value: unknown): JsonObject {
  return isObject(value) ? value : {};
}

function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function asString(value: unknown, fallback = ""): string {
  return value === null || value === undefined ? fallback : String(value);
}

function factsFromRaw(value: unknown): ReviewContext {
  const raw = asObject(value);
  return ReviewContext.fromRaw({
    people: asArray(raw.people).map(asObject),
    items: asArray(raw.items).map(asObject),
    relationships: asArray(raw.relationships).map(asObject),
  });
}

function historyFromRaw(value: unknown): ReviewMessage[] {
  return asArray(value).map((entry) => {
    const raw = asObject(entry);
    const role = raw.role === "user" ? "user" : raw.role === "system" ? "system" : "assistant";
    return {
      role,
      text: asString(raw.text),
      when: asString(raw.when),
      thinking: raw.thinking === null || raw.thinking === undefined ? null : asString(raw.thinking),
    } as ReviewMessage;
  });
}

function identificationFromResult(raw: Record<string, unknown>): Record<string, unknown> {
  return raw;
}

const rl = createInterface({ input: process.stdin, crlfDelay: Infinity });
const queuedLines: string[] = [];
const waiters: Array<(line: string | null) => void> = [];
let stdinClosed = false;
rl.on("line", (line) => {
  const waiter = waiters.shift();
  if (waiter) waiter(line);
  else queuedLines.push(line);
});
rl.on("close", () => {
  stdinClosed = true;
  while (waiters.length) {
    const waiter = waiters.shift();
    if (waiter) waiter(null);
  }
});

function nextLine(): Promise<string | null> {
  if (queuedLines.length) return Promise.resolve(queuedLines.shift() ?? null);
  if (stdinClosed) return Promise.resolve(null);
  return new Promise((resolve) => {
    waiters.push(resolve);
  });
}

function writeLine(message: unknown): Promise<void> {
  return new Promise((resolve, reject) => {
    process.stdout.write(`${JSON.stringify(message)}\n`, (error) => {
      if (error) reject(error);
      else resolve();
    });
  });
}

class CallbackChatError extends Error {}

class CallbackChatClient implements ModelChatClient {
  private reasoning = "";

  get lastReasoning(): string {
    return this.reasoning;
  }

  async chat(system: string, user: string, options?: ChatOptions): Promise<string> {
    await writeLine({
      type: "chat",
      system,
      user,
      with_options: options !== undefined,
      reasoning: Boolean(options?.reasoning),
    });
    const line = await nextLine();
    if (line === null) {
      throw new CallbackChatError("the Python model transport closed the bridge");
    }
    const reply = asObject(JSON.parse(line));
    if (reply.type === "error") {
      throw new CallbackChatError(asString(reply.message, "the model call failed"));
    }
    this.reasoning = asString(reply.reasoning);
    return asString(reply.content);
  }
}

async function modelClient(transport: string): Promise<ModelChatClient> {
  if (transport !== "callback") {
    throw new CallbackChatError("this bridge operation needs the Python model transport");
  }
  return new CallbackChatClient();
}

async function runOperation(op: string, input: JsonObject, transport: string): Promise<unknown> {
  switch (op) {
    case "review_prompt": {
      const prompt = reviewPrompt();
      return { system: prompt.system, verdict: prompt.verdict, tools: Investigation.TOOLS_DESC };
    }
    case "investigate": {
      const client = await modelClient(transport);
      const verdict = await investigate(client, {
        text: asString(input.text),
        person: ReviewPerson.fromRaw(asObject(input.person)),
        who: asString(input.who),
        facts: factsFromRaw(input.facts),
        history: historyFromRaw(input.history),
      });
      return verdict.toDict();
    }
    case "identify": {
      const client = await modelClient(transport);
      const itemRaw = asObject(input.item);
      const knowledgeRaw = asObject(input.knowledge);
      const identification = await new Identifier({
        item: {
          id: asString(itemRaw.id),
          title: asString(itemRaw.title),
          date: asString(itemRaw.date),
        },
        text: asString(input.text),
        knowledge: new Knowledge({
          people: asArray(knowledgeRaw.people).map(asObject),
          places: asArray(knowledgeRaw.places).map(asObject),
        }),
      }).read(client);
      return identificationFromResult(identification.toDict());
    }
    case "search_review_items": {
      const items = asArray(input.items).map((entry) => ReviewItem.fromRaw(asObject(entry)));
      const limit = typeof input.limit === "number" ? input.limit : 5;
      return new ItemSearch(items).search(asString(input.query), limit);
    }
    case "run_tool": {
      const args = input.args === null || input.args === undefined ? null : asObject(input.args);
      return runTool(asString(input.tool), args, factsFromRaw(input.facts));
    }
    case "facts_ledger": {
      const trace = asArray(input.trace).map((step) => TraceStep.fromDict(asObject(step)));
      return factsLedger(trace, typeof input.limit === "number" ? input.limit : 400);
    }
    case "render_history": {
      return renderHistory(historyFromRaw(input.messages));
    }
    case "steer_message": {
      return steerMessage(ReviewPerson.fromRaw(asObject(input.person)), asString(input.note));
    }
    case "confirmation_message": {
      const basis = input.basis === null || input.basis === undefined ? null : asObject(input.basis);
      return confirmationMessage(asString(input.name), asString(input.decision), basis);
    }
    case "review_message": {
      return reviewMessage(
        ReviewVerdict.fromDict(asObject(input.verdict)),
        ReviewPerson.fromRaw(asObject(input.person)),
      );
    }
    case "verdict_rendered": {
      return ReviewVerdict.fromDict(asObject(input.verdict)).rendered();
    }
    case "verdict_evidence": {
      return ReviewVerdict.fromDict(asObject(input.verdict)).evidence(asString(input.system));
    }
    case "verdict_message": {
      const verdict = ReviewVerdict.fromDict(asObject(input.verdict));
      return verdict.toMessage(asString(input.text));
    }
    default:
      throw new CallbackChatError(`unknown bridge operation: ${op}`);
  }
}

async function main(): Promise<void> {
  const first = await nextLine();
  if (first === null) return;
  let request: JsonObject;
  try {
    request = asObject(JSON.parse(first));
  } catch (error) {
    await writeLine({ type: "error", kind: "bridge", message: `invalid bridge request: ${String(error)}` });
    process.exit(0);
    return;
  }
  const op = asString(request.op);
  const input = asObject(request.input);
  const transport = asString(request.transport);
  try {
    const result = await runOperation(op, input, transport);
    await writeLine({ type: "result", result });
  } catch (error) {
    let kind = "bridge";
    if (error instanceof ReviewError) kind = "review";
    else if (error instanceof IdentificationError) kind = "identification";
    else if (error instanceof JsonObjectError) kind = "json";
    const message = error instanceof Error ? error.message : String(error);
    await writeLine({ type: "error", kind, message });
  }
  process.exit(0);
}

void main();
