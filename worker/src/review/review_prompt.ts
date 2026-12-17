/** The review prompt and context builder. */

import { REVIEW_SYSTEM_PROMPT, REVIEW_TOOLS_DESC, REVIEW_VERDICT_SCHEMA } from "./prompt_text";
import { ReviewContext, ReviewPerson } from "./review_context";

export class Investigation {
  static readonly MAX_STEPS = 6;
  static readonly VERDICT_AND_CORRECTION_TURNS = 3;
  static readonly MAX_TOOL_CALLS = 4;
  static readonly TOOLS_DESC = REVIEW_TOOLS_DESC;
}

export class ReviewPrompt {
  readonly system: string;
  readonly verdict: string;

  constructor(system: string, verdict: string) {
    this.system = system;
    this.verdict = verdict;
  }
}

export function reviewPrompt(): ReviewPrompt {
  return new ReviewPrompt(REVIEW_SYSTEM_PROMPT, REVIEW_VERDICT_SCHEMA);
}

export function claimFor(person: ReviewPerson): string {
  let claim = `whether ${person.name} was related to the family`;
  if (person.relation) {
    claim += ` — the record under review says: ${person.relation}`;
  }
  return claim;
}

export function knownFacts(facts: ReviewContext): string {
  const lines = ["People:"];
  for (const person of facts.people) {
    const bits = [`  ${person.id} — ${person.name}`];
    if (person.status !== "confirmed") {
      bits.push(`(status: ${person.status})`);
    }
    if (person.dob?.date) {
      bits.push(`(born ${person.dob.date})`);
    }
    if (person.dod?.date) {
      bits.push(`(died ${person.dod.date})`);
    }
    if (person.relation) {
      bits.push(`(relation: ${person.relation})`);
    }
    lines.push(bits.join(" "));
  }
  lines.push("Recorded items:");
  for (const item of facts.items) {
    const story = item.text().trim();
    if (story) {
      const draft = item.transcriptionStatus === "draft" ? " (DRAFT TRANSCRIPTION — machine-read, unverified)" : "";
      lines.push(`  ${item.id} — ${item.title}${draft}: ${story.slice(0, 200)}`);
    }
  }
  return lines.join("\n");
}

export function reviewUser(input: { who: string; claim: string; facts: ReviewContext; conversation: string }): string {
  return [
    `Reviewer: ${input.who || "unknown"} — the family member answering; every line of theirs in the conversation is labelled [family].`,
    "The family have uploaded a document to the archive; the app has read it and is asking them to confirm what it says against what they know.",
    `The claim under review: ${input.claim}.`,
    "Known family (the archive's attested facts):\n" + knownFacts(input.facts),
    "Decide these four things, in this order, once each. Then answer.\n" +
      "1. LEADS. What the statement names: a person, a place, an event, a death, a marriage, a kinship claim. A vague memory names nothing.\n" +
      "2. SEARCH. Search every lead before judging anything: search_items for places and events, person/relationships/attested for people. A lead is answered in a finding — the document's own words — even when the answer is that it is not the one they mean.\n" +
      "3. RELEVANCE. The claim is about people and what befell them, so a statement bears on it when it names a person — the claim's person, any family member — or an event, a death, a marriage, a kinship, or an uncertainty about any of them. A place is only ever where something happened: on its own it settles nothing about who anyone was, so a statement that names nothing but a place, or a thing ('that house', 'the garden'), is about something else, however well a search matches it.\n" +
      "4. CONTRADICTION. This flag is the reviewer's statement measured against the records — never the claim under review: a statement can leave the kinship itself untouched and still assert what the records forbid ('it was Nora who died in the war' says nothing about who is whose sibling, and is still a contradiction because the war record's death is Walter's). Ask whether the records could make the statement true of someone they hold — another person of that name, another sibling, a date their own evidence allows. A same-name person can explain who is meant; it never moves an attested event onto someone else. If the records could accommodate the statement, it is not a contradiction: ask which one they mean, report what the records say in a finding, and leave the flag off. Flag it when nothing in the records can accommodate it — the statement puts an attested event on someone who cannot be the person it happened to. A missing record is not a contradiction, and a detail worth keeping goes in a finding. The records are partial: a person can have several siblings, parents, or partners, so a relationship the records do not list — or a different relationship from the one recorded — is a gap, not a conflict; never flag a statement merely because the archive names another sibling or relation. A hedge about their own memory ('I thought it was Nora') does not soften the flag: the hedge qualifies the reviewer's certainty, not the proposition their words place ('Nora died in the war'). Measure that proposition against the records, then set the confidence from the hedge. A belief about the event carries the event's content; it is not exempt from the records.",
    "Your question asks for what only the reviewer can supply: one thing, about what you still need. Once they have said they cannot recall, nothing they can supply remains — state what you will do with the claim, keep it as it stands or record what they remember, and end. A lead you noticed then is a finding, never a new question. The conclusion is a statement, not a question, and nothing follows it.",
    "When the reviewer has already spoken, treat their latest line as a new statement: follow its leads, and never repeat an earlier question in substance or in words.",
    Investigation.TOOLS_DESC,
    "The conversation (verbatim — the family's words and your own previous reasoning and replies; the family's latest line may be re-answering an EARLIER question of yours that misunderstood them, so consider the whole arc). The answer under review is the LAST [family] line:\n" +
      input.conversation,
  ].join("\n\n");
}

export function confirmationMessage(name: string, decision: string, basis?: { text?: string } | null): string {
  if (decision === "attested") {
    return `Done — ${name} joins the tree as a fact.`;
  }
  if (decision === "estimated") {
    const text = basis?.text || "a guess";
    return `Done — I've recorded ${name} as a guess: '${text}'.`;
  }
  if (decision === "delete") {
    return `Done — ${name} is not recorded after all.`;
  }
  return `${name} stays out of the tree for now — we can pick it up later.`;
}

export function steerMessage(person: ReviewPerson, note: string): string {
  return `That's about ${note || "something else"} — let's come back to ${person.name}: does that fit what you remember?`;
}
