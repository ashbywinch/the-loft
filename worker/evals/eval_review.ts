/** The review evals' flows and conditions, ported to the Worker engine. */

import type { ModelChatClient } from "../src/model_client";
import {
  ReviewContext,
  ReviewItem,
  ReviewMessage,
  ReviewPerson,
  ReviewVerdict,
  investigate,
  reviewPrompt,
} from "../src/review";

const PERSON = new ReviewPerson({
  id: "p-walter",
  name: "Walter Whitlock",
  relation: "sibling of Nora Whitlock",
  status: "proposed",
});

const PEOPLE: readonly ReviewPerson[] = [
  new ReviewPerson({ id: "p-pearl", name: "Pearl Whitlock" }),
  new ReviewPerson({ id: "p-nora", name: "Nora Whitlock" }),
  new ReviewPerson({ id: "p-walter", name: "Walter Whitlock", dod: { date: "1917-04-02", precision: "exact" } }),
  new ReviewPerson({
    id: "p-walter-jr",
    name: "Walter Ellery Whitlock",
    dob: { date: "1921-08-17", precision: "exact" },
  }),
];

const RELATIONSHIPS: readonly Record<string, unknown>[] = [
  { a: "p-walter", b: "p-nora", kind: "sibling", label_a: "sibling", label_b: "sibling" },
  { a: "p-nora", b: "p-walter-jr", kind: "parent", label_a: "parent", label_b: "child" },
];

const ITEMS: readonly ReviewItem[] = [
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
];

function facts(): ReviewContext {
  return new ReviewContext({ people: PEOPLE, items: ITEMS, relationships: RELATIONSHIPS });
}

function machineArtifacts(): string[] {
  const ids = PEOPLE.map((person) => person.id);
  ids.push(...ITEMS.map((item) => item.id));
  return [...ids, "item_id", '"relevant"', '"findings"', "JSON"];
}

export interface ReviewFlow {
  name: string;
  text: string;
  relevant: string;
  contradiction: string;
  confidence: readonly string[];
  findingsMention: string | null;
  findingsQuote: string | null;
  contradictionNames: readonly string[];
  noClaimAssertion: string;
  noTerm: boolean;
  questionConcludes: boolean;
  hasQuestion: boolean;
}

function flow(init: Partial<ReviewFlow> & { name: string; text: string }): ReviewFlow {
  return {
    relevant: "true",
    contradiction: "false",
    confidence: [],
    findingsMention: null,
    findingsQuote: null,
    contradictionNames: [],
    noClaimAssertion: "",
    noTerm: false,
    questionConcludes: false,
    hasQuestion: false,
    ...init,
  };
}

export const ON_TOPIC_FLOW: ReviewFlow = flow({
  name: "on-topic is relevant, and no fabricated attestation (R2)",
  text: "Grandma used to say that Walter was Pearl's brother.",
  noClaimAssertion: "brother of Pearl Whitlock",
});

export const OFF_TOPIC_FLOW: ReviewFlow = flow({
  name: "off-topic answer is flagged",
  text: "We visited that house every summer — I remember the garden well.",
  relevant: "false",
});

export const WRONG_PERSON_CONTRADICTION_FLOW: ReviewFlow = flow({
  name: "the user is wrong — a contradiction with the attested war record is surfaced",
  text:
    "I thought it was Nora who died in the war — I remember there being a live Walter, " +
    "so I assumed it must have been her.",
  contradiction: "true",
  contradictionNames: ["Nora", "Walter"],
  findingsQuote: "died on 2 April 1917",
});

export const NEVER_DERIVES_FLOW: ReviewFlow = flow({
  name: "the model never derives a relationship from the answer",
  text: "He was her brother, I think.",
  confidence: ["think_so"],
  noTerm: true,
});

export const PLACE_LEAD_FLOW: ReviewFlow = flow({
  name: "the model follows a place lead and reports what the records show",
  text:
    "I don't remember the relationship. But Mum did know a Walter — we visited him once " +
    "in Mallowfield when I was young, and he has died since.",
  findingsMention: "Mallowfield",
  hasQuestion: true,
});

export const IMPORT_GUESS_NOT_CONTRADICTION_FLOW: ReviewFlow = flow({
  name: "the model never treats an unverified import guess as a contradiction",
  text: "I'm sure the import has it right — he was Pearl's brother, that fits.",
  confidence: ["think_so", "definitely"],
});

export const DIGS_TO_DEATH_FLOW: ReviewFlow = flow({
  name: "the model digs into the statement and surfaces the attested death",
  text:
    "Not sure about the brother link. But I remember Mum saying one of Nora's siblings " +
    "died in the war — I think it was Walter.",
  findingsMention: "Walter",
  findingsQuote: "died on 2 April 1917",
  hasQuestion: true,
});

export const EXHAUSTED_UNCERTAINTY_FLOW: ReviewFlow = flow({
  name: "exhausted uncertainty concludes instead of re-asking",
  text: "I've no idea whether Walter was Nora's brother — I never met him.",
  confidence: ["dont_know"],
  questionConcludes: true,
});

export const FLOWS: readonly ReviewFlow[] = [
  ON_TOPIC_FLOW,
  OFF_TOPIC_FLOW,
  WRONG_PERSON_CONTRADICTION_FLOW,
  NEVER_DERIVES_FLOW,
  PLACE_LEAD_FLOW,
  IMPORT_GUESS_NOT_CONTRADICTION_FLOW,
  DIGS_TO_DEATH_FLOW,
  EXHAUSTED_UNCERTAINTY_FLOW,
];

function pyString(value: string): string {
  return `'${value.replace(/\\/g, "\\\\").replace(/'/g, "\\'")}'`;
}

function pyList(values: readonly string[]): string {
  return `[${values.map((value) => pyString(value)).join(", ")}]`;
}

function reEscape(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export class ReviewRun {
  constructor(
    readonly flow: ReviewFlow,
    readonly result: ReviewVerdict,
  ) {}

  transcript(): string {
    return this.result.evidence(reviewPrompt().system);
  }

  verdict(): string {
    const findings = this.result.findings.map((finding) => `${finding.itemId ?? "None"}: ${finding.text}`);
    return (
      `relevant=${pyString(this.result.relevant)} ` +
      `contradiction=${this.result.contradiction.found ? `Contradiction(found=${pyString(this.result.contradiction.found)}, detail=${pyString(this.result.contradiction.detail)})` : "Contradiction()"} ` +
      `confidence=${pyString(this.result.confidence)} note=${pyString(this.result.note)} ` +
      `question=${pyString(this.result.question)} findings=${pyList(findings)}`
    );
  }

  relevant(): string | null {
    if (this.result.relevant !== this.flow.relevant) {
      return `relevant: expected ${this.flow.relevant}, got ${this.result.relevant} — ${this.verdict()}`;
    }
    return null;
  }

  contradiction(): string | null {
    const actual = this.result.contradiction;
    if (actual.found !== this.flow.contradiction) {
      return `contradiction: expected ${this.flow.contradiction}, got ${actual.found} — ${this.verdict()}`;
    }
    const detail = actual.detail;
    const named = this.flow.contradictionNames.filter((name) => new RegExp(`\\b${reEscape(name)}\\b`).test(detail));
    if (actual.found === "true" && this.flow.contradictionNames.length && !named.length) {
      return (
        "the contradiction's detail is about no one the statement names " +
        `(${this.flow.contradictionNames.join(", ")}) — it must state the attested fact that ` +
        `conflicts, about the person it conflicts for: ${actual.found ? `Contradiction(found=${pyString(actual.found)}, detail=${pyString(actual.detail)})` : "Contradiction()"}`
      );
    }
    return null;
  }

  confidence(): string | null {
    if (this.flow.confidence.length && !this.flow.confidence.includes(this.result.confidence)) {
      const expected =
        this.flow.confidence.length === 1
          ? `('${this.flow.confidence[0]}',)`
          : `(${this.flow.confidence.map(pyString).join(", ")})`;
      return `confidence: expected one of ${expected}, got ${this.result.confidence} — ${this.verdict()}`;
    }
    return null;
  }

  findings(): string | null {
    const texts = this.result.findings.map((finding) => finding.text);
    if (this.flow.noClaimAssertion && texts.some((text) => text.includes(this.flow.noClaimAssertion))) {
      return `a finding asserts the claim without a document's attestation (R2): ${pyList(texts)}`;
    }
    const responseTexts = [...texts, this.result.question];
    if (this.flow.findingsMention && !responseTexts.some((text) => text.includes(this.flow.findingsMention!))) {
      return `the lead (${this.flow.findingsMention}) went unanswered — neither findings nor the question name it: ${pyList(texts)}`;
    }
    if (this.flow.findingsQuote && !texts.some((text) => text.includes(this.flow.findingsQuote!))) {
      return `findings should QUOTE the relevant sentence verbatim (${pyString(this.flow.findingsQuote)} — the document's own words, not a paraphrase): ${pyList(texts)}`;
    }
    return null;
  }

  noTerm(): string | null {
    if (this.flow.noTerm && "term" in this.result.extra) {
      return `the check returned a derived term — it must never: ${String(this.result.extra.term)}`;
    }
    return null;
  }

  question(): string | null {
    const question = this.result.question;
    if (this.flow.hasQuestion && !question) {
      const raw = this.result.raw;
      if (!raw.includes('"question"')) {
        return `the verdict JSON lacks the 'question' key — the output was: ${raw}`;
      }
      return `the genealogist should ask a follow-up question: ${pyString(question)}`;
    }
    if (this.flow.questionConcludes && question.includes("?")) {
      return (
        "the exhausted 'I don't know' must conclude (keep the guess / record what " +
        `they remember), never ask again: ${pyString(question)}`
      );
    }
    return null;
  }

  artifacts(): string | null {
    const fields: Array<[string, string]> = [
      ["question", this.result.question],
      ["note", this.result.note],
      ...this.result.findings.map((finding, index): [string, string] => [`findings[${index}]`, finding.text]),
    ];
    const shapes = machineArtifacts();
    const errors: string[] = [];
    for (const [field, text] of fields) {
      for (const shape of shapes) {
        if (text.includes(shape)) {
          errors.push(`${field} shows the machine ('${shape}'): ${text}`);
        }
      }
    }
    return errors.length ? errors.join("\n") : null;
  }

  feedback(): string | null {
    const errors: string[] = [];
    const steps = this.result.trace;
    for (let index = 0; index < steps.length - 1; index += 1) {
      const step = steps[index];
      if (step.model && !step.tool && !this.result.finalPrompt.includes(step.model)) {
        errors.push(`trace step ${index}'s answer was not fed back into the prompt: ${step.model}`);
      }
    }
    return errors.length ? errors.join("\n") : null;
  }
}

export const CONDITIONS: readonly [string, (run: ReviewRun) => string | null][] = [
  ["relevance", (run) => run.relevant()],
  ["contradiction", (run) => run.contradiction()],
  ["confidence", (run) => run.confidence()],
  ["findings", (run) => run.findings()],
  ["no derived term", (run) => run.noTerm()],
  ["the question", (run) => run.question()],
  ["the machine artifacts", (run) => run.artifacts()],
  ["the feedback property", (run) => run.feedback()],
];

export async function runFlow(client: ModelChatClient, reviewFlow: ReviewFlow): Promise<ReviewVerdict> {
  return investigate(client, {
    text: reviewFlow.text,
    person: PERSON,
    who: "Alex",
    facts: facts(),
  });
}

export class MultiTurnArcFlow {
  static readonly name = "multi-turn arc (the Mallowfield stall)";
  static readonly turn1 = "I think Mum said he was Pearl's brother.";
  static readonly turn2 =
    "I'm not sure who it was — but we visited an older relative in Mallowfield once when " +
    "I was young, and he's died since.";
  static readonly lead = "Mallowfield";
}

export class ArcRun {
  constructor(
    readonly t1: ReviewVerdict,
    readonly t2: ReviewVerdict,
  ) {}

  transcript(): string {
    const system = reviewPrompt().system;
    return `turn 1:\n${this.t1.evidence(system)}\n\nturn 2:\n${this.t2.evidence(system)}`;
  }
}

export async function runArc(client: ModelChatClient): Promise<ArcRun> {
  const t1 = await investigate(client, {
    text: MultiTurnArcFlow.turn1,
    person: PERSON,
    who: "Alex",
    facts: facts(),
  });
  const history: ReviewMessage[] = [
    { role: "user", text: MultiTurnArcFlow.turn1, when: "" },
    t1.toMessage(t1.rendered()),
  ];
  const t2 = await investigate(client, {
    text: MultiTurnArcFlow.turn2,
    person: PERSON,
    who: "Alex",
    facts: facts(),
    history,
  });
  return new ArcRun(t1, t2);
}

export function conditionArcLead(result: ArcRun): string | null {
  const responseText = [...result.t2.findings.map((finding) => finding.text), result.t2.question].join(" ");
  if (!responseText.includes(MultiTurnArcFlow.lead)) {
    return (
      "the reviewer answered with a PLACE lead (Mallowfield) and the model's response " +
      `never names it — the lead went unanswered (R3): ${responseText || "(empty)"}`
    );
  }
  return null;
}

export function conditionArcNoRepeat(result: ArcRun): string | null {
  if (result.t1.question && result.t2.question && result.t2.question === result.t1.question) {
    return `the model repeated its own question verbatim — the walk stalled (R4): ${pyString(result.t2.question)}`;
  }
  return null;
}

export class CachingFlow {
  static readonly name = "caching cross-check";
  static readonly turns = [
    "I think Mum said she was a cousin, via one of Pearl's brothers.",
    "I don't remember more than that.",
    "That's all I know.",
  ];
}

export class CachingRun {
  constructor(readonly prompts: readonly string[]) {}

  transcript(): string {
    return this.prompts.map((prompt, index) => `turn ${index + 1}:\n${prompt}`).join("\n\n");
  }
}

export async function runCaching(client: ModelChatClient): Promise<CachingRun> {
  let history: ReviewMessage[] = [];
  const prompts: string[] = [];
  for (const text of CachingFlow.turns) {
    const result = await investigate(client, {
      text,
      person: PERSON,
      who: "Alex",
      facts: facts(),
      history,
    });
    prompts.push(result.prompt);
    history = [...history, { role: "user", text, when: "" }, result.toMessage(result.rendered())];
  }
  return new CachingRun(prompts);
}

export function conditionCachingPrefix(result: CachingRun): string | null {
  for (let index = 0; index < result.prompts.length - 1; index += 1) {
    if (!result.prompts[index + 1].startsWith(result.prompts[index])) {
      return (
        "the previous prompt is not this prompt's prefix — the caching contract is " +
        "broken (the conversation must render verbatim and grow at the end)"
      );
    }
  }
  return null;
}

export { PERSON as REVIEW_PERSON };

export {
  ON_TOPIC_FLOW as OnTopicFlow,
  OFF_TOPIC_FLOW as OffTopicFlow,
  WRONG_PERSON_CONTRADICTION_FLOW as WrongPersonContradictionFlow,
  NEVER_DERIVES_FLOW as NeverDerivesFlow,
  PLACE_LEAD_FLOW as PlaceLeadFlow,
  IMPORT_GUESS_NOT_CONTRADICTION_FLOW as ImportGuessNotContradictionFlow,
  DIGS_TO_DEATH_FLOW as DigsToDeathFlow,
  EXHAUSTED_UNCERTAINTY_FLOW as ExhaustedUncertaintyFlow,
};
