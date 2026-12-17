/** The claim-walk eval: one real identification read through the identity-first walk. */

import type { ModelChatClient } from "../src/model_client";
import { ClaimQueue, DocumentClaims, DocumentRecords, Identification, Identifier, Knowledge } from "../src/identify";

const LETTER =
  "From: Aria & Jack Barlow\n" +
  "To: Meg Barlow\n" +
  "\n" +
  "My dear Meg,\n" +
  "\n" +
  "We came down to Mallowfield again this summer — Nora drove us over. Jack has\n" +
  "been mending the clock in the village hall, and Mrs Quinn asked after Lily.\n" +
  "— page 2 —\n" +
  "Lily starts at the village school in September, and Pip is already there.\n" +
  "\n" +
  "Your loving mother,\n" +
  "Aria";

const ITEM = {
  id: "doc-1971-05-01",
  type: "document",
  title: "A letter from Aria",
  date: "1971-05-01",
  date_precision: "exact",
  status: "catalogued",
  assets: [],
  people: [],
  places: [],
  themes: [],
};

const KNOWLEDGE = new Knowledge();
const NAMES = ["Aria", "Jack", "Mallowfield"];

function named(text: string, name: string): boolean {
  const first = name.split(/\s+/)[0] || name;
  return text.toLowerCase().includes(name.toLowerCase()) || text.toLowerCase().includes(first.toLowerCase());
}

function documentText(text: string): string {
  return text.split(/\s+/).filter(Boolean).join(" ");
}

export class WalkFixtures {
  static readonly LETTER = LETTER;
  static readonly ITEM = ITEM;
  static readonly KNOWLEDGE = KNOWLEDGE;
  static readonly NAMES = NAMES;
}

export class WalkRun {
  constructor(
    readonly identification: Identification,
    readonly queue: ClaimQueue,
  ) {}

  static conditions(): readonly [string, (run: WalkRun) => string | null][] {
    return [
      ["identity first", (run) => run.identityFirst()],
      ["disposition after identity", (run) => run.dispositionAfterIdentity()],
      ["the unresolved path reaches disposition", (run) => run.unresolvedReachesDisposition()],
      ["the evidence is the document's own line", (run) => run.theQuote()],
      ["the AI note is never evidence", (run) => run.theAiNoteDemoted()],
      ["the routing header is the evidence", (run) => run.theHeaderEvidence()],
      ["every mentioned name is claimed", (run) => run.everyNameClaimed()],
    ];
  }

  transcript(): string {
    const claims = this.queue.claims
      .map((claim) => {
        const questions = claim.questions();
        return `- ${claim.subjectName}: identity=${JSON.stringify(questions.identity)}; disposition=${JSON.stringify(questions.disposition)}`;
      })
      .join("\n");
    return `The letter:\n${WalkFixtures.LETTER}\n\nThe claims (${this.queue.claims.length}):\n${claims}`;
  }

  identityFirst(): string | null {
    const first = this.queue.current;
    if (!first) return "the read produced no claims";
    const question = first.nextQuestion() || "";
    if (first.phase !== "identity") {
      return `the first claim starts at ${first.phase}, not identity — ${question}`;
    }
    if (!question.startsWith("Who is ") && !question.startsWith("What is ")) {
      return `the first question is not the identity question: ${question}`;
    }
    if (!question.includes(first.subjectName)) {
      return `the identity question never names its subject (${first.subjectName}): ${question}`;
    }
    return null;
  }

  dispositionAfterIdentity(): string | null {
    for (const claim of this.queue.claims) {
      const answered = claim.answered({ kind: "unresolved" });
      const question = answered.nextQuestion() || "";
      if (!question.startsWith("Should ")) {
        return `${claim.subjectName}: disposition was not offered after identity — ${question}`;
      }
      if (claim.source.quote && !question.includes(claim.source.quote)) {
        return `${claim.subjectName}: the disposition question drops the evidence — ${question}`;
      }
      if (question === claim.questions().identity) {
        return `${claim.subjectName}: the identity question was asked again — ${question}`;
      }
    }
    return null;
  }

  unresolvedReachesDisposition(): string | null {
    const first = this.queue.current;
    if (!first) return "the read produced no claims";
    const answered = first.answered({ kind: "unresolved" });
    if (answered.phase !== "disposition") {
      return `an unresolved identity did not reach disposition: phase is ${answered.phase}`;
    }
    return null;
  }

  theQuote(): string | null {
    const document = documentText(WalkFixtures.LETTER);
    for (const claim of this.queue.claims) {
      const quote = claim.source.quote;
      if (!quote) {
        return `${claim.subjectName} has no evidence — the walk would assert a claim without a quote`;
      }
      if (!document.includes(quote)) {
        return `${claim.subjectName}: the evidence is not the letter's words: ${quote}`;
      }
      if (!named(quote, claim.subjectName)) {
        return `${claim.subjectName}: the evidence does not name the subject: ${quote}`;
      }
    }
    return null;
  }

  theAiNoteDemoted(): string | null {
    const document = documentText(WalkFixtures.LETTER);
    for (const record of [...this.identification.people, ...this.identification.places]) {
      const text = String((record.basis as Record<string, unknown> | undefined)?.text ?? "");
      if (!text) {
        return `${String(record.name ?? "")} was proposed without evidence`;
      }
      if (!document.includes(text)) {
        return `${String(record.name ?? "")}: the proposal's evidence is not the letter's own words: ${text}`;
      }
    }
    return null;
  }

  theHeaderEvidence(): string | null {
    const aria = this.queue.claims.find((claim) => named(claim.subjectName, "Aria"));
    if (!aria) {
      return `the letter's writer is not claimed — subjects: [${this.queue.claims.map((claim) => claim.subjectName).join(", ")}]`;
    }
    if (!aria.source.quote.startsWith("From:")) {
      return `Aria is named only in the routing header; the evidence is ${aria.source.quote}`;
    }
    return null;
  }

  everyNameClaimed(): string | null {
    const subjects = this.queue.claims.map((claim) => claim.subjectName);
    const missing = WalkFixtures.NAMES.filter((name) => !subjects.some((subject) => named(subject, name)));
    if (missing.length) {
      return `the walk lost a mentioned name: [${missing.join(", ")}] — subjects: [${subjects.join(", ")}]`;
    }
    return null;
  }
}

export async function runWalk(client: ModelChatClient): Promise<WalkRun> {
  const identification = await new Identifier({
    item: { id: ITEM.id, title: ITEM.title, date: ITEM.date },
    text: WalkFixtures.LETTER,
    knowledge: WalkFixtures.KNOWLEDGE,
  }).read(client);
  const records = new DocumentRecords({
    people: identification.people.map((record) => ({
      id: String(record.id ?? ""),
      name: String(record.name ?? ""),
      aliases: Array.isArray(record.aliases) ? record.aliases.map(String) : [],
      basis: record.basis as { text?: string } | null | undefined,
    })),
    places: identification.places.map((record) => ({
      id: String(record.id ?? ""),
      name: String(record.name ?? ""),
      aliases: Array.isArray(record.aliases) ? record.aliases.map(String) : [],
      basis: record.basis as { text?: string } | null | undefined,
    })),
  });
  const queue = new DocumentClaims({
    item: {
      id: ITEM.id,
      people: identification.peopleRefs(),
      places: identification.placeRefs(),
    },
    records,
    text: WalkFixtures.LETTER,
  }).read();
  return new WalkRun(identification, queue);
}
