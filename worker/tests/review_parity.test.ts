// @vitest-environment node
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import { IdentificationError, Identifier, Knowledge } from "../src/identify";
import { ChatOptions, ModelChatClient } from "../src/model_client";
import {
  Contradiction,
  Finding,
  Investigation,
  ReviewContext,
  ReviewItem,
  ReviewPerson,
  ReviewVerdict,
  investigate,
  renderHistory,
  reviewMessage,
  reviewPrompt,
  reviewUser,
  claimFor,
} from "../src/review";

class FakeClient implements ModelChatClient {
  calls: Array<{ system: string; user: string; reasoning: boolean }> = [];
  private readonly replies: Array<{ content: string; reasoning?: string }>;
  lastReasoning = "";

  constructor(replies: Array<{ content: string; reasoning?: string }>) {
    this.replies = replies;
  }

  async chat(system: string, user: string, options: ChatOptions = {}): Promise<string> {
    this.calls.push({ system, user, reasoning: Boolean(options.reasoning) });
    const reply = this.replies.shift();
    if (!reply) {
      throw new Error("fake model has no reply left");
    }
    this.lastReasoning = reply.reasoning ?? "deliberated";
    return reply.content;
  }
}

function facts(): ReviewContext {
  return new ReviewContext({
    people: [
      new ReviewPerson({ id: "p-pearl", name: "Pearl Whitlock" }),
      new ReviewPerson({ id: "p-nora", name: "Nora Whitlock" }),
      new ReviewPerson({
        id: "p-walter",
        name: "Walter Whitlock",
        dod: { date: "1917-04-02", precision: "exact" },
      }),
      new ReviewPerson({
        id: "p-walter-jr",
        name: "Walter Ellery Whitlock",
        dob: { date: "1921-08-17", precision: "exact" },
      }),
    ],
    items: [
      new ReviewItem({
        id: "item-war-record",
        title: "The war record",
        story: "Walter Whitlock died on 2 April 1917, aged 21 — the Commonwealth war record.",
      }),
      new ReviewItem({
        id: "item-seascale",
        title: "The Mallowfield visit",
        story: "We visited Walter in Mallowfield once when the children were young; he has died since.",
      }),
    ],
    relationships: [{ a: "p-walter", b: "p-nora", kind: "sibling", label_a: "sibling", label_b: "sibling" }],
  });
}

interface PromptSnapshot {
  system: string;
  verdict: string;
  tools_desc: string;
  identifier_system: string;
  max_steps: number;
  max_tool_calls: number;
  max_people: number;
  max_places: number;
  who: string;
  text: string;
  facts: {
    people: Array<Record<string, unknown>>;
    items: Array<Record<string, unknown>>;
    relationships: Array<Record<string, unknown>>;
  };
  user_prompt: string;
}

function pythonPromptSnapshot(): PromptSnapshot {
  const root = resolve(fileURLToPath(new URL("../..", import.meta.url)));
  // The prompt contract crosses languages: run the project's pinned Python
  // (created by setup, which make test depends on) against the live source so
  // the Worker test needs no duplicated snapshot fixture.
  const python = resolve(root, ".venv/bin/python");
  const script = `
import json
from pipeline.identify.identifier import Identifier
from tools.records import Person, ReviewContext
from tools.review import Investigation, investigate, review_prompt

class CaptureClient:
    last_reasoning = "read"

    def chat(self, system, user, *, reasoning=False):
        return json.dumps({
            "relevant": "true",
            "contradiction": {"found": "false", "detail": ""},
            "confidence": "think_so",
            "note": "",
            "findings": [],
            "question": "",
        })

prompt = review_prompt()
people = [
    {
        "id": "p-walter",
        "name": "Walter Whitlock",
        "relation": "sibling of Nora Whitlock",
        "status": "proposed",
        "dod": {"date": "1917-04-02", "precision": "exact"},
    }
]
items = [
    {
        "id": "item-war-record",
        "title": "The war record",
        "story": "Walter Whitlock died on 2 April 1917.",
    },
    {
        "id": "item-draft",
        "title": "A draft letter",
        "story": "A transcription still being checked.",
        "transcription_status": "draft",
    },
]
facts = ReviewContext(
    people=tuple(Person.from_dict(person) for person in people),
    items=tuple(items),
    relationships=(),
)
who = "Alex"
text = "Grandma said so."
verdict = investigate(
    CaptureClient(),
    text=text,
    person=Person.from_dict(people[0]),
    who=who,
    facts=facts,
)
print(json.dumps({
    "system": prompt.system,
    "verdict": prompt.verdict,
    "tools_desc": Investigation.TOOLS_DESC,
    "identifier_system": Identifier.system,
    "max_steps": Investigation.MAX_STEPS,
    "max_tool_calls": Investigation.MAX_TOOL_CALLS,
    "max_people": Identifier.max_people,
    "max_places": Identifier.max_places,
    "who": who,
    "text": text,
    "facts": {"people": people, "items": items, "relationships": []},
    "user_prompt": verdict.prompt,
}))
`;
  const output = execFileSync(python, ["-c", script], {
    cwd: root,
    encoding: "utf8",
    env: { ...process.env, PYTHONPATH: root },
  });
  return JSON.parse(output) as PromptSnapshot;
}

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

describe("the review port", () => {
  it("keeps every prompt and the user turn verbatim with the Python source", () => {
    const expected = pythonPromptSnapshot();
    expect(reviewPrompt().system).toBe(expected.system);
    expect(reviewPrompt().verdict).toBe(expected.verdict);
    expect(Investigation.TOOLS_DESC).toBe(expected.tools_desc);
    expect(Identifier.SYSTEM).toBe(expected.identifier_system);
    expect(Investigation.MAX_STEPS).toBe(expected.max_steps);
    expect(Investigation.MAX_TOOL_CALLS).toBe(expected.max_tool_calls);
    expect(Identifier.MAX_PEOPLE).toBe(expected.max_people);
    expect(Identifier.MAX_PLACES).toBe(expected.max_places);
    const person = ReviewPerson.fromRaw(expected.facts.people[0]);
    const user = reviewUser({
      who: expected.who,
      claim: claimFor(person),
      facts: ReviewContext.fromRaw(expected.facts),
      conversation: renderHistory([{ role: "user", text: expected.text, when: "" }]),
    });
    expect(user).toBe(expected.user_prompt);
  });

  it("runs the read-only tool loop and feeds results and the ledger into the prompt", async () => {
    const client = new FakeClient([
      { content: JSON.stringify({ tool: "search_items", args: { query: "Walter" } }), reasoning: "look" },
      {
        content: verdictReply({
          findings: [
            {
              text: "The war record says Walter Whitlock died on 2 April 1917.",
              item_id: "item-war-record",
            },
          ],
          question: "Was this the Walter you remember?",
        }),
        reasoning: "decide",
      },
    ]);
    const result = await investigate(client, {
      text: "I think Walter died in the war.",
      person: new ReviewPerson({ id: "p-walter", name: "Walter Whitlock", status: "proposed" }),
      who: "Alex",
      facts: facts(),
    });
    expect(client.calls).toHaveLength(2);
    expect(client.calls.every((call) => call.reasoning)).toBe(true);
    expect(client.calls[0].system).toBe(reviewPrompt().system);
    expect(client.calls[0].user).toContain(
      "The claim under review: whether Walter Whitlock was related to the family.",
    );
    expect(client.calls[0].user).toContain("Known family (the archive's attested facts):");
    expect(client.calls[0].user).toContain("[family] I think Walter died in the war.");
    expect(client.calls[1].user).toContain("Tool result (search_items): [");
    expect(client.calls[1].user).toContain("'id': 'item-war-record', 'title': 'The war record', 'draft': False");
    expect(client.calls[1].user).toContain("Facts already gathered");
    expect(client.calls[1].user).toContain('- search_items({"query": "Walter"}) -> [');
    expect(result.complete).toBe(true);
    expect(result.trace).toHaveLength(2);
    expect(result.trace[0].tool).toBe("search_items");
    const toolResults = result.trace[0].result as Array<Record<string, unknown>>;
    const warRecord = toolResults.find((entry) => entry.id === "item-war-record");
    expect(warRecord).toMatchObject({ id: "item-war-record", title: "The war record", draft: false });
    const quotes = warRecord?.quotes as string[];
    expect(quotes[0]).toContain("died on 2 April 1917");
    expect(result.findings[0].text).toContain("2 April 1917");
    expect(result.finalPrompt).toContain("Facts already gathered");
    expect(result.rendered()).toContain("The documents show:");
    expect(reviewMessage(result, new ReviewPerson({ id: "p-walter", name: "Walter Whitlock" }))).toContain(
      "The documents show:",
    );
  });

  it("corrects an incomplete verdict in the same loop and keeps both raw turns", async () => {
    const firstRaw = JSON.stringify({ relevant: "true" });
    const client = new FakeClient([
      { content: firstRaw, reasoning: "one" },
      { content: verdictReply({ question: "Does that sound right?" }), reasoning: "two" },
    ]);
    const result = await investigate(client, {
      text: "Grandma said so.",
      person: new ReviewPerson({ id: "p-walter", name: "Walter Whitlock" }),
      who: "Alex",
      facts: facts(),
    });
    expect(client.calls).toHaveLength(2);
    expect(client.calls[1].user).toContain(`[your previous answer] ${firstRaw}`);
    expect(client.calls[1].user).toContain("That was neither a tool call nor the complete verdict");
    expect(result.raw).toContain('"question":"Does that sound right?"');
    expect(result.trace.map((step) => step.model)).toEqual([firstRaw, result.raw]);
  });

  it("draws again when a reasoning reply carries no deliberation", async () => {
    const client = new FakeClient([
      { content: verdictReply(), reasoning: "" },
      { content: verdictReply({ question: "What else do you remember?" }), reasoning: "thought" },
    ]);
    const result = await investigate(client, {
      text: "I think so.",
      person: new ReviewPerson({ id: "p-walter", name: "Walter Whitlock" }),
      who: "Alex",
      facts: facts(),
    });
    expect(client.calls).toHaveLength(2);
    expect(client.calls[0].user).toBe(client.calls[1].user);
    expect(result.question).toBe("What else do you remember?");
  });

  it("keeps the previous turn's prompt as the next turn's prefix", async () => {
    const client = new FakeClient([
      { content: verdictReply({ question: "Who told you that?" }), reasoning: "one" },
      { content: verdictReply({ question: "What else do you remember?" }), reasoning: "two" },
    ]);
    const person = new ReviewPerson({ id: "p-walter", name: "Walter Whitlock" });
    const research = await investigate(client, {
      text: "Mum said he was a cousin.",
      person,
      who: "Alex",
      facts: facts(),
    });
    const history = [
      { role: "user" as const, text: "Mum said he was a cousin.", when: "" },
      research.toMessage(research.rendered()),
    ];
    const second = await investigate(client, {
      text: "I don't remember more.",
      person,
      who: "Alex",
      facts: facts(),
      history,
    });
    expect(second.prompt.startsWith(research.prompt)).toBe(true);
    expect(second.finalPrompt).toContain("[assistant] Who told you that?");
    expect(second.finalPrompt).toContain("[family] I don't remember more.");
  });

  it("renders the contradiction first, the off-topic steer second, else the verdict's words", () => {
    const person = new ReviewPerson({ id: "p-walter", name: "Walter Whitlock" });
    const contradiction = new ReviewVerdict({
      relevant: "false",
      contradiction: new Contradiction("true", "the war record says Walter died in 1917"),
      note: "the garden",
    });
    expect(reviewMessage(contradiction, person)).toBe(
      "That doesn't match the records — the war record says Walter died in 1917. Which is right?",
    );
    const offTopic = new ReviewVerdict({ relevant: "false", note: "the garden" });
    expect(reviewMessage(offTopic, person)).toBe(
      "That's about the garden — let's come back to Walter Whitlock: does that fit what you remember?",
    );
    const rendered = new ReviewVerdict({
      relevant: "true",
      findings: [new Finding("Walter's war record names him.")],
      question: "Does that fit?",
    });
    expect(reviewMessage(rendered, person)).toBe("The documents show: Walter's war record names him. Does that fit?");
    expect(reviewMessage(new ReviewVerdict({ relevant: "true" }), person)).toBe("Thank you — that's noted.");
  });

  it("builds the user prompt and history with the exact family/assistant labels", () => {
    const person = new ReviewPerson({ id: "p-walter", name: "Walter Whitlock", relation: "sibling of Nora Whitlock" });
    expect(claimFor(person)).toBe(
      "whether Walter Whitlock was related to the family — the record under review says: sibling of Nora Whitlock",
    );
    expect(
      renderHistory([
        { role: "user", text: "I think so", when: "" },
        { role: "assistant", text: "Why?", thinking: "raw", when: "" },
      ]),
    ).toBe("[family] I think so\n[assistant reasoning] raw\n[assistant] Why?");
    const user = reviewUser({ who: "Alex", claim: "whether Walter was", facts: facts(), conversation: "[family] hi" });
    expect(user.endsWith("The answer under review is the LAST [family] line:\n[family] hi")).toBe(true);
  });
});

describe("the identification port", () => {
  it("matches a known name, mints strangers, never matches a kinship term and quotes the document", async () => {
    const letter =
      "My dear Fern,\n\nWe came down to Mallowfield again this summer — Jack Barlow drove us over. " +
      "Mum was too tired to come, so it was just the three of us on the sands.\n\nYour loving sister,\nHarriet";
    const client = new FakeClient([
      {
        content: JSON.stringify({
          people: [
            { name: "Fern", match: "p-fern", quote: "My dear Fern" },
            { name: "Jack Barlow", match: null, quote: "Jack Barlow drove us over" },
            { name: "Mum", match: "p-fern", quote: "Mum was too tired" },
          ],
          places: [{ name: "Mallowfield", match: null, quote: "Mallowfield" }],
        }),
        reasoning: "read",
      },
    ]);
    const identification = await new Identifier({
      item: { id: "doc-1971-05-01", title: "A letter from Harriet", date: "1971-05-01" },
      text: letter,
      knowledge: new Knowledge({ people: [{ id: "p-fern", name: "Fern", aliases: ["mamie"] }] }),
    }).read(client);
    expect(client.calls[0].system).toBe(Identifier.SYSTEM);
    expect(client.calls[0].user).toContain("The document: A letter from Harriet (1971-05-01).");
    expect(client.calls[0].user).toContain("  p-fern — Fern (aliases: mamie)");
    expect(client.calls[0].user).toContain("The document's text, verbatim:\n" + letter);
    expect(identification.people.map((person) => person.id)).toEqual(["p-fern", "p-jack-barlow", "p-mum"]);
    const fern = identification.people[0];
    expect(fern).toEqual({ id: "p-fern", name: "Fern", aliases: ["mamie"] });
    const jack = identification.people.find((person) => person.id === "p-jack-barlow");
    expect(jack).toMatchObject({
      id: "p-jack-barlow",
      name: "Jack Barlow",
      status: "proposed",
      relation: "Mentioned in A letter from Harriet",
    });
    expect((jack?.basis as Record<string, string>).text).toContain("Jack Barlow drove us over");
    expect((jack?.basis as Record<string, string>).text).toContain("Mallowfield");
    expect((jack?.basis as Record<string, string>).by).toBe("the document");
    expect((jack?.basis as Record<string, string>).when).toBe("1971-05-01");
    const mum = identification.people.find((person) => person.id === "p-mum");
    expect(mum).toMatchObject({ id: "p-mum", name: "Mum", status: "proposed" });
    expect(identification.places).toEqual([
      {
        id: "pl-mallowfield",
        name: "Mallowfield",
        note: "Mentioned in A letter from Harriet — location unknown.",
        precision: "",
        lat: null,
        lng: null,
        x: null,
        y: null,
        status: "proposed",
        basis: {
          text: "We came down to Mallowfield again this summer — Jack Barlow drove us over. Mum was too tired to come, so it was just the three of us on the sands.",
          by: "the document",
          when: "1971-05-01",
        },
      },
    ]);
    expect(identification.peopleRefs()).toEqual([
      { id: "p-fern", status: "proposed" },
      { id: "p-jack-barlow", status: "proposed" },
      { id: "p-mum", status: "proposed" },
    ]);
    expect(identification.toDict()).toMatchObject({ item_id: "doc-1971-05-01" });
  });

  it("drops a mention the document does not name and fails loudly on malformed output", async () => {
    const client = new FakeClient([
      {
        content: JSON.stringify({
          people: [{ name: "Ghost Person", match: null, quote: "not here" }],
          places: [],
        }),
        reasoning: "read",
      },
      { content: "not json", reasoning: "read" },
    ]);
    const identification = await new Identifier({
      item: { id: "doc-1", title: "A letter", date: "1960" },
      text: "Only Aria is named here.",
      knowledge: new Knowledge(),
    }).read(client);
    expect(identification.people).toEqual([]);
    await expect(
      new Identifier({
        item: { id: "doc-1", title: "A letter", date: "1960" },
        text: "Only Aria is named here.",
        knowledge: new Knowledge(),
      }).read(client),
    ).rejects.toBeInstanceOf(IdentificationError);
  });
});
