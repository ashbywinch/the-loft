/** The review prompt and context builder. */

import { fillPrompt } from "../prompt_text";
import { REVIEW_SYSTEM_PROMPT, REVIEW_TEXTS, REVIEW_TOOLS_DESC, REVIEW_VERDICT_SCHEMA } from "./prompt_text";
import { ReviewContext, ReviewPerson } from "./review_context";

export class Investigation {
  static readonly MAX_STEPS = 6;
  static readonly VERDICT_AND_CORRECTION_TURNS = 3;
  static readonly MAX_TOOL_CALLS = 4;
  static readonly DECISIONS = REVIEW_TEXTS.decisions;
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
  let claim = fillPrompt(REVIEW_TEXTS.claim_base, { name: person.name });
  if (person.relation) {
    claim += fillPrompt(REVIEW_TEXTS.claim_relation, { relation: person.relation });
  }
  return claim;
}

export function knownFacts(facts: ReviewContext): string {
  const lines = [REVIEW_TEXTS.facts_people];
  for (const person of facts.people) {
    let bits = fillPrompt(REVIEW_TEXTS.facts_person, { id: person.id, name: person.name });
    if (person.status !== "confirmed") {
      bits += fillPrompt(REVIEW_TEXTS.facts_status, { status: person.status });
    }
    if (person.dob?.date) {
      bits += fillPrompt(REVIEW_TEXTS.facts_born, { date: person.dob.date });
    }
    if (person.dod?.date) {
      bits += fillPrompt(REVIEW_TEXTS.facts_died, { date: person.dod.date });
    }
    if (person.relation) {
      bits += fillPrompt(REVIEW_TEXTS.facts_relation, { relation: person.relation });
    }
    lines.push(bits);
  }
  lines.push(REVIEW_TEXTS.facts_items);
  for (const item of facts.items) {
    const story = item.text().trim();
    if (story) {
      const draft = item.transcriptionStatus === "draft" ? REVIEW_TEXTS.facts_draft : "";
      lines.push(
        fillPrompt(REVIEW_TEXTS.facts_item, {
          id: item.id,
          title: item.title,
          draft,
          story: story.slice(0, 200),
        }),
      );
    }
  }
  return lines.join("\n");
}

export function reviewUser(input: { who: string; claim: string; facts: ReviewContext; conversation: string }): string {
  return [
    fillPrompt(REVIEW_TEXTS.reviewer, { who: input.who || "unknown" }),
    REVIEW_TEXTS.uploaded_document,
    fillPrompt(REVIEW_TEXTS.claim_line, { claim: input.claim }),
    fillPrompt(REVIEW_TEXTS.known_family, { facts: knownFacts(input.facts) }),
    REVIEW_TEXTS.decisions,
    REVIEW_TEXTS.question_rule,
    REVIEW_TEXTS.new_statement_rule,
    Investigation.TOOLS_DESC,
    fillPrompt(REVIEW_TEXTS.conversation, { conversation: input.conversation }),
  ].join("\n\n");
}

export function confirmationMessage(name: string, decision: string, basis?: { text?: string } | null): string {
  if (decision === "attested") {
    return fillPrompt(REVIEW_TEXTS.confirmation_attested, { name });
  }
  if (decision === "estimated") {
    const text = basis?.text || REVIEW_TEXTS.default_guess;
    return fillPrompt(REVIEW_TEXTS.confirmation_estimated, { name, text });
  }
  if (decision === "delete") {
    return fillPrompt(REVIEW_TEXTS.confirmation_delete, { name });
  }
  return fillPrompt(REVIEW_TEXTS.confirmation_pending, { name });
}

export function steerMessage(person: ReviewPerson, note: string): string {
  return fillPrompt(REVIEW_TEXTS.steer, {
    note: note || REVIEW_TEXTS.steer_topic,
    name: person.name,
  });
}
