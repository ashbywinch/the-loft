// @vitest-environment node
import { describe, expect, it } from "vitest";

import { PlaceLeadFlow, ReviewRun, WrongPersonContradictionFlow } from "../evals/eval_review";
import { ChatOptions, ModelChatClient } from "../src/model_client";
import {
  Contradiction,
  Finding,
  Investigation,
  ItemSearch,
  ReviewContext,
  ReviewError,
  ReviewItem,
  ReviewPerson,
  ReviewVerdict,
  TraceStep,
  claimFor,
  factsLedger,
  investigate,
  renderHistory,
  reviewMessage,
  reviewPrompt,
  reviewUser,
  runTool,
  steerMessage,
} from "../src/review";

const PEOPLE = [
  new ReviewPerson({ id: "p-quentin", name: "Quentin Whitlock", relation: "brother of Pearl Whitlock" }),
  new ReviewPerson({ id: "p-pearl", name: "Pearl Whitlock" }),
  new ReviewPerson({ id: "p-nora", name: "Nora Whitlock" }),
  new ReviewPerson({ id: "p-walter", name: "Walter Whitlock", dod: { date: "1916-09-15", precision: "exact" } }),
];

const ITEMS = [
  new ReviewItem({
    id: "item-war-record",
    title: "The war record",
    story: "Walter Whitlock died on 15 September 1916, aged 21 — the Commonwealth war record.",
  }),
];

const RELATIONSHIPS = [{ a: "p-walter", b: "p-nora", kind: "sibling", label_a: "sibling", label_b: "sibling" }];

function makeFacts(): ReviewContext {
  return new ReviewContext({ people: PEOPLE, items: ITEMS, relationships: RELATIONSHIPS });
}

function person(): ReviewPerson {
  return new ReviewPerson({ id: "p-quentin", name: "Quentin Whitlock", relation: "brother of Pearl Whitlock" });
}

function itemHits(result: unknown): Array<Record<string, unknown>> {
  expect(Array.isArray(result), `the tool did not answer with hits: ${JSON.stringify(result)}`).toBe(true);
  return result as Array<Record<string, unknown>>;
}

class FakeClient implements ModelChatClient {
  lastReasoning = "scripted deliberation";
  calls: Array<{ system: string; user: string; reasoning: boolean }> = [];
  protected readonly responses: string[];

  constructor(responses: string[]) {
    this.responses = [...responses];
  }

  async chat(system: string, user: string, options: ChatOptions = {}): Promise<string> {
    this.calls.push({ system, user, reasoning: Boolean(options.reasoning) });
    const next = this.responses.shift();
    if (next === undefined) throw new Error("fake model has no reply left");
    return next;
  }
}

class DeliberatingClient extends FakeClient {
  private readonly deliberations: string[];

  constructor(responses: string[], deliberations: string[]) {
    super(responses);
    this.deliberations = [...deliberations];
    this.lastReasoning = "";
  }

  override async chat(system: string, user: string, options: ChatOptions = {}): Promise<string> {
    const answer = await super.chat(system, user, options);
    this.lastReasoning = this.deliberations.shift() ?? "";
    return answer;
  }
}

const VERDICT = {
  relevant: "true",
  contradiction: { found: "false", detail: "" },
  confidence: "think_so",
  note: "Grandma used to say so.",
};

function verdictReply(overrides: Record<string, unknown> = {}): string {
  return JSON.stringify({
    relevant: "true",
    contradiction: { found: "false", detail: "" },
    confidence: "think_so",
    note: "",
    findings: [],
    question: "",
    ...overrides,
  });
}

describe("the review engine", () => {
  it("builds the user turn from the published facts around the shared prompts", () => {
    const prompt = reviewPrompt();
    expect(prompt.system).toContain("You are the family's genealogist");
    expect(prompt.system).toContain('"confidence":');
    expect(prompt.verdict).toContain('"relevant": true|false');
    expect(Investigation.TOOLS_DESC).toContain("search_items");
    expect(Investigation.MAX_STEPS).toBe(6);
    expect(Investigation.MAX_TOOL_CALLS).toBe(4);
    const walter = new ReviewPerson({
      id: "p-walter",
      name: "Walter Whitlock",
      relation: "sibling of Nora Whitlock",
      status: "proposed",
    });
    const user = reviewUser({
      who: "Alex",
      claim: claimFor(walter),
      facts: makeFacts(),
      conversation: "[family] Grandma said so.",
    });
    expect(user).toContain("Reviewer: Alex — the family member answering");
    expect(user).toContain(
      "The claim under review: whether Walter Whitlock was related to the family — the record under review says: sibling of Nora Whitlock.",
    );
    expect(user).toContain("  p-walter — Walter Whitlock (died 1916-09-15)");
    expect(user).toContain("  item-war-record — The war record:");
    expect(user).toContain(
      "a relationship the records do not list — or a different relationship from the one recorded — is a gap, not a conflict",
    );
    expect(user).toContain(Investigation.TOOLS_DESC);
    expect(user.endsWith("The answer under review is the LAST [family] line:\n[family] Grandma said so.")).toBe(true);
  });

  it("renders the optional fact suffixes and the draft marker", () => {
    const facts = new ReviewContext({
      people: [
        new ReviewPerson({
          id: "p-walter",
          name: "Walter Whitlock",
          status: "proposed",
          relation: "brother of Pearl",
          dob: { date: "1895-01-02", precision: "exact" },
          dod: { date: "1916-09-15", precision: "exact" },
        }),
      ],
      items: [
        new ReviewItem({
          id: "item-draft",
          title: "A draft letter",
          story: "A machine-read sentence still being checked.",
          transcriptionStatus: "draft",
        }),
      ],
    });
    const user = reviewUser({
      who: "Alex",
      claim: "whether Walter Whitlock was related to the family",
      facts,
      conversation: "[family] Grandma said so.",
    });
    expect(user).toContain("(status: proposed)");
    expect(user).toContain("(born 1895-01-02)");
    expect(user).toContain("(died 1916-09-15)");
    expect(user).toContain("(relation: brother of Pearl)");
    expect(user).toContain("A draft letter (DRAFT TRANSCRIPTION — machine-read, unverified): A machine-read sentence");
  });

  it("draws a verdict without deliberation again", async () => {
    const warnings: string[] = [];
    const client = new DeliberatingClient(
      [
        '{"relevant": false, "contradiction": {"found": false, "detail": ""}, "confidence": "dont_know"}',
        '{"relevant": true, "contradiction": {"found": false, "detail": ""}, "confidence": "think_so", "note": "Grandma used to say so.", "findings": []}',
      ],
      ["", "the war record says he died"],
    );
    const result = await investigate(client, {
      text: "Grandma used to say so.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
      warn: (message) => warnings.push(message),
    });
    expect(result.relevant).toBe("true");
    expect(client.calls).toHaveLength(2);
    expect(warnings).toContain("review: the model answered without its deliberation — drawing again");
  });

  it("reports a client that exposes no deliberation", async () => {
    const warnings: string[] = [];
    const client = new FakeClient([
      '{"relevant": true, "contradiction": {"found": false, "detail": ""}, "confidence": "think_so", "note": "Grandma used to say so.", "findings": []}',
    ]);
    Object.defineProperty(client, "lastReasoning", { get: () => undefined });
    await investigate(client, {
      text: "Grandma used to say so.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
      warn: (message) => warnings.push(message),
    });
    expect(warnings).toContain("review: this client reports no deliberation — a surface answer cannot be told apart");
  });

  it("reads an on-topic answer as relevant with the exact claim and attested facts", async () => {
    const client = new FakeClient([
      '{"relevant": true, "contradiction": {"found": false, "detail": ""}, "confidence": "think_so", "note": "Grandma used to say so.", "findings": []}',
    ]);
    const result = await investigate(client, {
      text: "Grandma used to say so.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    expect(result.relevant).toBe("true");
    expect(result.contradiction.found).toBe("false");
    expect(client.calls).toHaveLength(1);
    expect(client.calls[0].user).toContain("Quentin Whitlock");
    expect(client.calls[0].user).toContain("brother of Pearl");
    expect(client.calls[0].user).toContain("Walter Whitlock");
  });

  it("flags an off-topic answer without recording it", async () => {
    const client = new FakeClient([
      '{"relevant": false, "contradiction": {"found": false, "detail": ""}, "confidence": "unclear", "note": "the house on Victoria Avenue", "findings": []}',
    ]);
    const result = await investigate(client, {
      text: "Quentin was definitely in that house at the time.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    expect(result.relevant).toBe("false");
    expect(result.note).toContain("house");
  });

  it("deduplicates the facts ledger and appends it last", async () => {
    const client = new FakeClient([
      '{"tool": "relationships", "args": {"id": "p-quentin"}}',
      '{"tool": "relationships", "args": {"id": "p-quentin"}}',
      '{"relevant": true, "contradiction": {"found": false, "detail": ""}, "confidence": "think_so", "note": "The visit.", "findings": [], "question": "Did she tell you personally?"}',
    ]);
    const result = await investigate(client, {
      text: "I think we visited him once.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    expect(result.relevant).toBe("true");
    const finalUser = client.calls[2].user;
    expect(finalUser.split("Facts already gathered (deduplicated").length - 1).toBe(2);
    const ledger = finalUser.slice(finalUser.lastIndexOf("Facts already gathered (deduplicated"));
    expect(ledger.split('relationships({"id": "p-quentin"})').length - 1).toBe(1);
    expect(finalUser).not.toContain("No more tool calls");
    const userFlat = client.calls[0].user.replace(/\s+/g, " ");
    expect(userFlat).toContain("only an INDEX of the tool results");
    expect(userFlat).toContain(
      "a document the tools surfaced is STILL a finding to report even when the ledger lists it",
    );
    expect(userFlat).toContain("relationship/person lines in it are not evidence");
  });

  it("keeps the ledger alive for unserializable tool results", () => {
    class Exotic {
      name = "not-json";
    }
    const ledger = factsLedger([new TraceStep("", "", "attested", { id: "p-x" }, new Exotic())]);
    expect(ledger).toContain('attested({"id": "p-x"})');
    expect(ledger).toContain("Exotic");
  });

  it("keeps the prompt in the family's voice rather than the system's", async () => {
    const client = new FakeClient([
      '{"relevant": false, "contradiction": {"found": false, "detail": ""}, "confidence": "unclear", "note": "the garden", "findings": [], "question": "Fine."}',
    ]);
    await investigate(client, {
      text: "We visited that house every summer.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    const system = client.calls[0].system;
    expect(system).toContain("never meet the system behind the answer");
    expect(system).toContain("use theirs back");
  });

  it("flags a contradiction with the attested facts", async () => {
    const client = new FakeClient([
      '{"relevant": true, "contradiction": {"found": true, "detail": "the war record attests Walter Whitlock died on 15 September 1916"}, "confidence": "definitely", "note": "the reviewer said it was someone else", "findings": []}',
    ]);
    const result = await investigate(client, {
      text: "It was Nora who died in the war, I remember that clearly.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    expect(result.relevant).toBe("true");
    expect(result.contradiction.found).toBe("true");
    expect(result.contradiction.detail).toContain("Walter Whitlock");
  });

  it("reports a typoed question key loudly with the whole output", () => {
    const raw = '{"relevant": true, "findings": [], "quetion": "Did you ever meet him?"}';
    const error = new ReviewRun(PlaceLeadFlow, ReviewVerdict.fromDict({ question: "", raw })).question();
    expect(error).not.toBeNull();
    expect(error).toContain("lacks the 'question' key");
    expect(error).toContain(raw);
  });

  it("runs the read-only tool loop and reports findings", async () => {
    const client = new FakeClient([
      '{"tool": "search_items", "args": {"query": "Walter"}}',
      verdictReply({
        note: "the reviewer is half-remembering the right thing",
        findings: [{ text: "one of Nora's siblings, Walter, died in the war — the archive has his record" }],
      }),
    ]);
    const result = await investigate(client, {
      text: "Not sure. One of Nora's siblings died in the war, I think.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    expect(client.calls).toHaveLength(2);
    expect(client.calls.every((call) => call.reasoning)).toBe(true);
    expect(client.calls[1].user).toContain("Tool result (search_items)");
    expect(client.calls[1].user).toContain("'id': 'item-war-record'");
    expect(client.calls[1].user).toContain("Facts already gathered");
    expect(result.findings).toEqual([
      new Finding("one of Nora's siblings, Walter, died in the war — the archive has his record"),
    ]);
    expect(result.trace).toHaveLength(2);
    expect(result.trace[0].tool).toBe("search_items");
    expect(result.complete).toBe(true);
  });

  it("keeps the read-only tools read-only", async () => {
    const client = new FakeClient([
      '{"tool": "delete_person", "args": {"id": "p-walter"}}',
      verdictReply({ note: "fine" }),
    ]);
    await investigate(client, { text: "I think so.", person: person(), who: "Alex", facts: makeFacts() });
    expect(client.calls[1].user).toContain("unknown tool");
  });

  it("never derives a relationship", async () => {
    const client = new FakeClient([verdictReply({ note: "the reviewer words are recorded verbatim" })]);
    const result = await investigate(client, {
      text: "He was her brother, I think.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    expect("term" in result.extra).toBe(false);
    expect(result.relevant).toBe("true");
  });

  it("fails loudly when the model never concludes", async () => {
    const client = new FakeClient([
      '{"tool": "search_people", "args": {"query": "x"}}',
      '{"tool": "search_people", "args": {"query": "y"}}',
      '{"tool": "search_people", "args": {"query": "z"}}',
      '{"tool": "search_people", "args": {"query": "w"}}',
      '{"verdict": "no_contradiction", "reasoning": "wrong shape"}',
      '{"verdict": "no_contradiction", "reasoning": "wrong shape"}',
      '{"verdict": "no_contradiction", "reasoning": "wrong shape"}',
      '{"verdict": "no_contradiction", "reasoning": "wrong shape"}',
      '{"verdict": "no_contradiction", "reasoning": "wrong shape"}',
    ]);
    await expect(
      investigate(client, { text: "I think so.", person: person(), who: "Alex", facts: makeFacts() }),
    ).rejects.toThrow("investigation did not conclude");
    expect(client.calls).toHaveLength(9);
  });

  it("fails loudly on empty text", async () => {
    await expect(
      investigate(new FakeClient([]), { text: "  ", person: person(), who: "Alex", facts: makeFacts() }),
    ).rejects.toThrow("no answer given");
  });

  it("wraps a client failure with the shared investigation prefix", async () => {
    class FailingClient implements ModelChatClient {
      lastReasoning = "";
      async chat(): Promise<string> {
        throw new Error("boom");
      }
    }
    await expect(
      investigate(new FailingClient(), { text: "I think so.", person: person(), who: "Alex", facts: makeFacts() }),
    ).rejects.toBeInstanceOf(ReviewError);
    await expect(
      investigate(new FailingClient(), { text: "I think so.", person: person(), who: "Alex", facts: makeFacts() }),
    ).rejects.toThrow("investigation failed: boom");
  });

  it("sees the whole conversation including its own reasoning", async () => {
    const client = new FakeClient([
      '{"relevant": true, "contradiction": {"found": false, "detail": ""}, "confidence": "dont_know", "note": "the reviewer is re-answering the earlier question", "findings": [], "question": ""}',
    ]);
    const history = [
      {
        role: "assistant" as const,
        text: "Did Mum tell you that personally?",
        when: "2026-08-09",
        thinking: '{"relevant": true, "confidence": "think_so"}',
      },
      { role: "user" as const, text: "No, I don't remember.", when: "2026-08-09" },
    ];
    const result = await investigate(client, {
      text: "I've no idea whether she is or not",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
      history,
    });
    expect(result.relevant).toBe("true");
    const prompt = client.calls[0].user;
    expect(prompt).toContain("Did Mum tell you that personally?");
    expect(prompt).toContain('"relevant": true, "confidence": "think_so"');
    expect(prompt).toContain("I've no idea whether she is or not");
    expect(prompt).toContain("re-answering an EARLIER question");
  });

  it("names the reviewer once and marks the answer under review", async () => {
    const client = new FakeClient([
      '{"relevant": true, "contradiction": {"found": false, "detail": ""}, "confidence": "dont_know", "note": "fine", "findings": [], "question": ""}',
    ]);
    await investigate(client, {
      text: "they were cousins, I think",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    const prompt = client.calls[0].user;
    expect(prompt).toContain(
      "Reviewer: Alex — the family member answering; every line of theirs in the conversation is labelled [family].",
    );
    expect(prompt).toContain("The answer under review is the LAST [family] line");
    expect(prompt).toContain("[family] they were cousins, I think");
  });

  it("sends history back verbatim byte for byte", async () => {
    const history = [
      {
        role: "user" as const,
        text: "I said: \"hello\" — it's exact, with 'quotes' and a café.",
        when: "2026-08-09",
      },
      {
        role: "assistant" as const,
        text: "Did Mum tell you?",
        when: "2026-08-09",
        thinking: '{"relevant": true, "note": "exact & verbatim \\"quotes\\""}',
      },
    ];
    const rendered = renderHistory(history);
    expect(rendered).toContain("[family] I said: \"hello\" — it's exact, with 'quotes' and a café.");
    expect(rendered).toContain('[assistant reasoning] {"relevant": true, "note": "exact & verbatim \\"quotes\\""}');
    expect(rendered).toContain("[assistant] Did Mum tell you?");
    const client = new FakeClient([
      '{"relevant": true, "contradiction": {"found": false, "detail": ""}, "confidence": "dont_know", "note": "fine", "findings": [], "question": ""}',
    ]);
    await investigate(client, { text: "next", person: person(), who: "Alex", facts: makeFacts(), history });
    expect(client.calls[0].user).toContain("[family] I said: \"hello\" — it's exact, with 'quotes' and a café.");
    expect(client.calls[0].user).toContain(
      '[assistant reasoning] {"relevant": true, "note": "exact & verbatim \\"quotes\\""}',
    );
  });

  it("states the persona aim rather than forbidding words", () => {
    const system = reviewPrompt().system;
    expect(system).toContain("use theirs back");
    expect(system).toContain("never meet the system behind the answer");
    expect(system).not.toContain('no "the import"');
  });

  it("keeps the previous prompt as the next prompt's prefix", async () => {
    const client = new FakeClient([
      verdictReply({ note: "first", question: "" }),
      verdictReply({ note: "second", question: "" }),
    ]);
    await investigate(client, { text: "first", person: person(), who: "Alex", facts: makeFacts(), history: [] });
    const firstPrompt = client.calls[0].user;
    const history = [
      { role: "user" as const, text: "first", when: "" },
      { role: "assistant" as const, text: "Did Mum tell you?", when: "", thinking: client.calls[0].system },
    ];
    await investigate(client, { text: "second", person: person(), who: "Alex", facts: makeFacts(), history });
    expect(client.calls[1].user.startsWith(firstPrompt)).toBe(true);
  });

  it("logs tool calls in the trace and feeds them back on the next turn", async () => {
    const client = new FakeClient([
      '{"tool": "search_people", "args": {"query": "Walter"}}',
      verdictReply({ note: "fine", question: "" }),
    ]);
    const result = await investigate(client, {
      text: "Walter died in the war",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    expect(result.trace).toHaveLength(2);
    expect(result.trace[0].tool).toBe("search_people");
    expect(result.trace[0].result).toBeTruthy();
    expect(result.trace[1].model).toBeTruthy();
    const history = [
      { role: "user" as const, text: "Walter died in the war", when: "" },
      {
        role: "assistant" as const,
        text: "The documents show: ...",
        when: "",
        thinking: JSON.stringify(result.trace.map((step) => step.toDict())),
      },
    ];
    const client2 = new FakeClient([verdictReply({ note: "fine", question: "" })]);
    await investigate(client2, { text: "next", person: person(), who: "Alex", facts: makeFacts(), history });
    expect(client2.calls[0].user).toContain("search_people");
  });

  it("corrects an incomplete verdict in the same loop and keeps both raw turns", async () => {
    const firstRaw = JSON.stringify({ relevant: "true" });
    const client = new FakeClient([firstRaw, verdictReply({ question: "Does that sound right?" })]);
    const result = await investigate(client, {
      text: "Grandma said so.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    expect(client.calls).toHaveLength(2);
    expect(client.calls[1].user).toContain(`[your previous answer] ${firstRaw}`);
    expect(client.calls[1].user).toContain("That was neither a tool call nor the complete verdict");
    expect(result.raw).toContain('"question":"Does that sound right?"');
    expect(result.trace.map((step) => step.model)).toEqual([firstRaw, result.raw]);
  });

  it("keeps the previous turn's prompt as the next turn's prefix", async () => {
    const client = new FakeClient([
      verdictReply({ question: "Who told you that?" }),
      verdictReply({ question: "What else do you remember?" }),
    ]);
    const research = await investigate(client, {
      text: "Mum said he was a cousin.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    const history = [
      { role: "user" as const, text: "Mum said he was a cousin.", when: "" },
      research.toMessage(research.rendered()),
    ];
    const second = await investigate(client, {
      text: "I don't remember more.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
      history,
    });
    expect(second.prompt.startsWith(research.prompt)).toBe(true);
    expect(second.finalPrompt).toContain("[assistant] Who told you that?");
    expect(second.finalPrompt).toContain("[family] I don't remember more.");
  });

  it("renders the contradiction first, the off-topic steer second, else the verdict's words", () => {
    const who = new ReviewPerson({ id: "p-walter", name: "Walter Whitlock" });
    const contradiction = new ReviewVerdict({
      relevant: "false",
      contradiction: new Contradiction("true", "the war record says Walter died in 1917"),
      note: "the garden",
    });
    expect(reviewMessage(contradiction, who)).toBe(
      "That doesn't match the records — the war record says Walter died in 1917. Which is right?",
    );
    const offTopic = new ReviewVerdict({ relevant: "false", note: "the garden" });
    expect(reviewMessage(offTopic, who)).toBe(
      "That's about the garden — let's come back to Walter Whitlock: does that fit what you remember?",
    );
    const rendered = new ReviewVerdict({
      relevant: "true",
      findings: [new Finding("Walter's war record names him.")],
      question: "Does that fit?",
    });
    expect(reviewMessage(rendered, who)).toBe("The documents show: Walter's war record names him. Does that fit?");
    expect(reviewMessage(new ReviewVerdict({ relevant: "true" }), who)).toBe("Thank you — that's noted.");
  });

  it("names the off-topic steer's topic and never its reasoning", () => {
    const who = new ReviewPerson({
      id: "p-pearl",
      name: "Pearl Whitlock",
      relation: "cousin of Quentin Whitlock",
    });
    const steer = steerMessage(who, "the house on Victoria Avenue");
    expect(steer).toContain("That's about the house on Victoria Avenue");
    expect(steer).toContain("Pearl Whitlock");
    expect(steer).toContain("does that fit what you remember");
    const fallback = steerMessage(who, "");
    expect(fallback).toContain("something else");
    expect(fallback).not.toContain("reviewer");
  });

  it("returns the attested sentence that mentions the person, not the opening", () => {
    const longItem = new ReviewItem({
      id: "doc-1916-letter",
      title: "Walter Whitlock's letter, Sep 1916",
      story:
        "The battalion rested at the camp all week and the weather has been fine. " +
        "The mail caught up with us on Tuesday. " +
        "I must tell you that Walter Whitlock was killed in the bombardment on the fifteenth.",
    });
    const reviewFacts = new ReviewContext({
      people: PEOPLE,
      items: [...ITEMS, longItem],
      relationships: RELATIONSHIPS,
    });
    const hits = itemHits(runTool("attested", { id: "p-walter" }, reviewFacts));
    const letter = hits.find((hit) => hit.id === "doc-1916-letter");
    expect(letter?.quotes).toEqual([
      "I must tell you that Walter Whitlock was killed in the bombardment on the fifteenth.",
    ]);
    expect((letter?.quotes as string[]).some((quote) => quote.includes("rested at the camp"))).toBe(false);
  });

  it("feeds a partial answer back verbatim on the correction", async () => {
    const partial =
      '{"verdict": "uncertain", "reasoning": "The reviewer has no knowledge of Pearl and ' +
      'cannot confirm or deny the relationship."}';
    const verdict =
      '{"relevant": true, "contradiction": {"found": false, "detail": ""}, ' +
      '"confidence": "dont_know", "note": "no knowledge", "findings": [], ' +
      '"question": "I\'ll leave her as she stands unless you\'d like to record what you remember as an estimate."}';
    const client = new FakeClient([partial, verdict]);
    const result = await investigate(client, {
      text: "I've no idea whether Pearl was Quentin's sister — I never met her.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    expect(client.calls[1].user).toContain(partial);
    expect(result.relevant).toBe("true");
    expect(result.confidence).toBe("dont_know");
    expect(result.trace.some((step) => step.model.includes("verdict"))).toBe(true);
  });

  it("matches attested mentions case-insensitively", () => {
    const lowerItem = new ReviewItem({
      id: "doc-ocr-letter",
      title: "An OCR'd letter",
      story: "the notes my aunt left say pearl was the one who kept the photographs.",
    });
    const reviewFacts = new ReviewContext({
      people: PEOPLE,
      items: [...ITEMS, lowerItem],
      relationships: RELATIONSHIPS,
    });
    const hits = itemHits(runTool("attested", { id: "p-pearl" }, reviewFacts));
    const letter = hits.find((hit) => hit.id === "doc-ocr-letter");
    expect(letter).toBeTruthy();
    expect(letter?.quotes).toEqual(["the notes my aunt left say pearl was the one who kept the photographs."]);
  });

  it("marks proposed statuses as guesses, never attested facts", async () => {
    const proposed = new ReviewPerson({
      id: "p-nova",
      name: "Nova Whitlock",
      relation: "cousin of Pearl",
      status: "proposed",
    });
    const reviewFacts = new ReviewContext({
      people: [...PEOPLE, proposed],
      items: ITEMS,
      relationships: RELATIONSHIPS,
    });
    const client = new FakeClient([verdictReply({ note: "Grandma used to say so.", question: "" })]);
    await investigate(client, { text: "Grandma used to say so.", person: person(), who: "Alex", facts: reviewFacts });
    expect(client.calls[0].user).toContain("Nova Whitlock");
    expect(client.calls[0].user).toContain("(status: proposed)");
  });

  it("logs and feeds back over-budget tool calls", async () => {
    const tool = '{"tool": "search_people", "args": {"query": "Walter"}}';
    const over = '{"tool": "search_people", "args": {"query": "Nora"}}';
    const verdict = verdictReply({ note: "fine" });
    const client = new FakeClient([tool, tool, tool, tool, over, verdict]);
    const result = await investigate(client, {
      text: "Not sure about the brother link.",
      person: person(),
      who: "Alex",
      facts: makeFacts(),
    });
    expect(client.calls).toHaveLength(6);
    expect(result.trace.some((step) => step.model.includes(over))).toBe(true);
    expect(client.calls[5].user).toContain(over);
  });

  it("lets the answer follow the family's words, never forbidding vocabulary", () => {
    const answer = ReviewVerdict.fromDict({
      relevant: "true",
      note: "You cannot confirm the relationship, so I have kept your words as you said them.",
      question: "You mentioned the import — does that ring true of Uncle Walter himself?",
    });
    expect(new ReviewRun(WrongPersonContradictionFlow, answer).artifacts()).toBeNull();
  });

  it("never shows the machine's shapes in the answer", () => {
    const question =
      "I found the note from Nora — the id is item-war-record, and the entry reads " +
      '"relevant": true — so please tell me whether the visit was the same one.';
    const errors = new ReviewRun(
      WrongPersonContradictionFlow,
      ReviewVerdict.fromDict({ relevant: "true", question }),
    ).artifacts();
    expect(errors).not.toBeNull();
    expect(errors).toContain("item-war-record");
    expect(errors).toContain('"relevant"');
    expect(errors).toContain(question);
  });
});

function searchFacts(): ReviewContext {
  return new ReviewContext({
    people: [],
    items: [
      new ReviewItem({
        id: "item-war",
        title: "The war record",
        story: "Walter Whitlock died on 15 September 1916, aged 21.",
      }),
      new ReviewItem({
        id: "item-visit",
        title: "A visit",
        story: "We visited Walter in Mallowfield once, when the children were young.",
      }),
      new ReviewItem({
        id: "item-boats",
        title: "The boats at Mallowfield",
        story: "Dad built the boats at Iron Wharf.",
      }),
      new ReviewItem({
        id: "item-apostrophe",
        title: "The letter",
        story: "The letter from O'Brien arrived in May.",
      }),
    ],
    relationships: [],
  });
}

describe("the review search tools", () => {
  it("matches every word in any order", () => {
    const hits = itemHits(runTool("search_items", { query: "walter 1916" }, searchFacts()));
    expect(hits.map((hit) => hit.id)).toEqual(["item-war"]);
  });

  it("matches words that are not adjacent", () => {
    const hits = itemHits(runTool("search_items", { query: "walter mallowfield" }, searchFacts()));
    expect(hits.map((hit) => hit.id)).toEqual(["item-visit"]);
  });

  it("ignores quotes and operators", () => {
    const reviewFacts = searchFacts();
    for (const query of ['"walter whitlock" died', "walter AND died", "walter or mallowfield"]) {
      expect(itemHits(runTool("search_items", { query }, reviewFacts)).length).toBeGreaterThan(0);
    }
  });

  it("searches the title", () => {
    const hits = itemHits(runTool("search_items", { query: "mallowfield" }, searchFacts()));
    expect(new Set(hits.map((hit) => hit.id))).toEqual(new Set(["item-visit", "item-boats"]));
  });

  it("handles an apostrophe", () => {
    const hits = itemHits(runTool("search_items", { query: "o'brien" }, searchFacts()));
    expect(hits.map((hit) => hit.id)).toEqual(["item-apostrophe"]);
  });

  it("names the words a miss searched", () => {
    const result = runTool("search_items", { query: "walter nowhere" }, searchFacts()) as { note?: string };
    expect(result.note).toContain("walter, nowhere");
    expect(result.note).toContain("try fewer words");
  });

  it("rejects a query with no words", () => {
    const result = runTool("search_items", { query: "and or not near" }, searchFacts()) as { error?: string };
    expect(result.error).toContain("no searchable words");
  });

  it("ranks the richer document first", () => {
    const index = new ItemSearch([
      new ReviewItem({ id: "short", title: "note", story: "Walter died." }),
      new ReviewItem({
        id: "long",
        title: "note",
        story: "The battalion rested all week and the mail arrived late. Walter died on the fifteenth.",
      }),
      new ReviewItem({ id: "mentions", title: "note", story: "Walter died. Walter died. Walter died." }),
    ]);
    expect(index.search("walter died")[0]).toBe("mentions");
    expect(index.search("walter died")[1]).toBe("long");
  });

  it("requires every word", () => {
    expect(new ItemSearch(searchFacts().items).search("walter 1917")).toEqual([]);
  });

  it("matches accented names", () => {
    const index = new ItemSearch([new ReviewItem({ id: "jose", title: "José's letter", story: "A note from José." })]);
    expect(index.search("josé")).toEqual(["jose"]);
    expect(index.search("JOSÉ")).toEqual(["jose"]);
    expect(index.search("jose")).toEqual(["jose"]);
    const plain = new ItemSearch([new ReviewItem({ id: "plain", title: "Jose's letter", story: "A note from Jose." })]);
    expect(plain.search("josé")).toEqual(["plain"]);
  });

  it("answers every dead end from the shared texts", () => {
    const facts = searchFacts();
    const result = (value: unknown): Record<string, string> => value as Record<string, string>;
    expect(result(runTool("delete_person", null, facts))).toEqual({ error: "unknown tool delete_person" });
    expect(result(runTool("search_people", { query: "" }, facts))).toEqual({ error: "query required" });
    expect(result(runTool("search_people", { query: "nowhere" }, facts))).toEqual({ note: "no matches" });
    expect(result(runTool("person", { id: "p-ghost" }, facts))).toEqual({ error: "no person p-ghost" });
    expect(result(runTool("relationships", { id: "p-ghost" }, facts))).toEqual({ note: "no recorded relationships" });
    expect(result(runTool("attested", { id: "p-ghost" }, facts))).toEqual({
      note: "no recorded items mention this person",
    });
    expect(result(runTool("search_items", { query: "" }, facts))).toEqual({ error: "query required" });
  });
});
