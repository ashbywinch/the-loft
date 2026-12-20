// @vitest-environment node
import { describe, expect, it } from "vitest";

import {
  Claim,
  ClaimQueue,
  DocumentClaims,
  DocumentRecords,
  IdentificationError,
  Identifier,
  Knowledge,
  Mention,
  identify,
  surfacingQuote,
} from "../src/identify";
import type { ChatOptions, ModelChatClient } from "../src/model_client";

class FakeChat implements ModelChatClient {
  lastReasoning = "";
  calls: Array<{ system: string; user: string }> = [];
  private readonly answer: unknown;

  constructor(answer: unknown) {
    this.answer = answer;
  }

  async chat(system: string, user: string, _options: ChatOptions = {}): Promise<string> {
    this.calls.push({ system, user });
    return typeof this.answer === "string" ? this.answer : JSON.stringify(this.answer);
  }
}

function item(overrides: Record<string, unknown> = {}) {
  return {
    id: "doc-1971-05-01",
    type: "document",
    title: "A letter from Fern",
    date: "1971-05-01",
    date_precision: "exact",
    status: "catalogued",
    assets: [],
    people: [],
    places: [],
    themes: [],
    ...overrides,
  };
}

function knowledge(
  people: Array<Record<string, unknown>> = [],
  places: Array<Record<string, unknown>> = [],
): Knowledge {
  return new Knowledge({ people, places });
}

const FERN = { id: "p-fern", name: "Fern", aliases: ["mamie"] };
const MARLOCK = { id: "pl-marlock", name: "Marlock" };

describe("the identification engine", () => {
  it("links a known name to its record and mints nothing", async () => {
    const client = new FakeChat({ people: [{ name: "Fern", match: "p-fern", quote: "Dear Fern" }] });
    const identification = await identify(client, {
      item: item(),
      text: "Dear Fern",
      knowledge: knowledge([FERN]),
    });
    expect(identification.people.map((person) => person.id)).toEqual(["p-fern"]);
    expect(identification.people[0]).toBe(FERN);
    expect(identification.peopleRefs()[0].status).toBe("proposed");
  });

  it("proposes an unknown name with the document's words", async () => {
    const client = new FakeChat({
      people: [{ name: "Owen", match: null, quote: "tell Owen I saw the boat" }],
      places: [{ name: "Mallowfield", match: null, quote: "we swam at Mallowfield" }],
    });
    const identification = await identify(client, {
      item: item(),
      text: "tell Owen I saw the boat\n\nwe swam at Mallowfield",
      knowledge: knowledge(),
    });
    expect(identification.people.map((person) => [person.id, person.status])).toEqual([["p-owen", "proposed"]]);
    expect(identification.people[0].basis).toEqual({
      text: "tell Owen I saw the boat",
      by: "the document",
      when: "1971-05-01",
    });
    expect(identification.places.map((place) => [place.id, place.status])).toEqual([["pl-mallowfield", "proposed"]]);
    expect((identification.places[0].basis as Record<string, string>).text).toBe("we swam at Mallowfield");
  });

  it("never matches a kinship term to a record", async () => {
    const mum = { id: "p-mum", name: "Mum" };
    const client = new FakeChat({ people: [{ name: "Mum", match: "p-mum", quote: "Mum said" }] });
    const identification = await identify(client, { item: item(), text: "Mum said", knowledge: knowledge([mum]) });
    expect(identification.people[0].id).toBe("p-mum-2");
    expect(identification.people[0].status).toBe("proposed");
  });

  it("falls back to the name when a matched id is not held", async () => {
    const client = new FakeChat({ people: [{ name: "Fern", match: "p-ghost", quote: "Fern" }] });
    const identification = await identify(client, {
      item: item(),
      text: "Fern",
      knowledge: knowledge([FERN]),
    });
    expect(identification.people.map((person) => person.id)).toEqual(["p-fern"]);
  });

  it("shares one proposed record across documents naming one place", async () => {
    const proposed = { id: "pl-mallowfield", name: "Mallowfield", status: "proposed" };
    const client = new FakeChat({ places: [{ name: "Mallowfield", match: null, quote: "Mallowfield" }] });
    const identification = await identify(client, {
      item: item(),
      text: "Mallowfield",
      knowledge: knowledge([], [proposed]),
    });
    expect(identification.places.map((place) => place.id)).toEqual(["pl-mallowfield"]);
  });

  it("does not propose a name the text does not contain", async () => {
    const client = new FakeChat({ people: [{ name: "Ghost", match: null, quote: "Ghost was here" }] });
    const identification = await identify(client, {
      item: item(),
      text: "Dear Fern,",
      knowledge: knowledge(),
    });
    expect(identification.people).toEqual([]);
  });

  it("uses the document's sentence, not the model's note, as proposal evidence", async () => {
    const client = new FakeChat({
      people: [{ name: "Fern", match: null, quote: "the writer greets her warmly" }],
    });
    const identification = await identify(client, {
      item: item(),
      text: "DEAR FERN, we swam at Mallowfield.",
      knowledge: knowledge(),
    });
    expect((identification.people[0].basis as Record<string, string>).text).toBe("DEAR FERN, we swam at Mallowfield.");
  });

  it("fails loudly on a malformed answer", async () => {
    const failure = identify(new FakeChat("[]"), { item: item(), text: "x", knowledge: knowledge() });
    await expect(failure).rejects.toBeInstanceOf(IdentificationError);
    await expect(failure).rejects.toThrow("identification failed:");
  });

  it("names the document and standing knowledge in the prompt", async () => {
    const client = new FakeChat({ people: [], places: [] });
    await identify(client, { item: item(), text: "Dear Fern,", knowledge: knowledge([FERN]) });
    expect(client.calls[0].system).toContain("Do not list a name the document does not contain.");
    expect(client.calls[0].user).toContain("A letter from Fern (1971-05-01)");
    expect(client.calls[0].user).toContain("p-fern — Fern");
    expect(client.calls[0].user).toContain("Dear Fern,");
  });

  it("drops an unusable mention entry and keeps a valid one", () => {
    const mentions = Mention.fromList(
      [
        { name: "", kind: "person" },
        { name: "Fern", kind: "person" },
        { name: "fern", kind: "person" },
        { name: "Mallowfield", kind: "place" },
      ],
      undefined,
    );
    expect(mentions.map((mention) => [mention.kind, mention.name])).toEqual([
      ["person", "Fern"],
      ["place", "Mallowfield"],
    ]);
  });
});

const LETTER =
  "From: Aria & Jack Barlow\n" +
  "To: Meg Barlow\n" +
  "\n" +
  "My dear Meg,\n" +
  "\n" +
  "We came down to Mallowfield again this summer — Jack has been mending\n" +
  "the clock in the village hall. Nora drove us over, and Mrs Quinn asked\n" +
  "after Lily.\n" +
  "\n" +
  "Your loving mother,\n" +
  "Aria";

describe("the surfacing quote", () => {
  it("quotes the line that names the subject", () => {
    expect(surfacingQuote(LETTER, ["Nora"])).toBe(
      "the clock in the village hall. Nora drove us over, and Mrs Quinn asked",
    );
  });

  it("counts a routing header when the subject is named only there", () => {
    expect(surfacingQuote(LETTER, ["Aria"])).toBe("From: Aria & Jack Barlow");
  });

  it("finds the single name of a full name", () => {
    expect(surfacingQuote(LETTER, ["Aria Barlow"])).toBe("From: Aria & Jack Barlow");
  });

  it("quotes the document's own line, never a rejoined sentence", () => {
    const text = "We came down to Mallowfield,\nJack drove us over.";
    expect(surfacingQuote(text, ["Mallowfield"])).toBe("We came down to Mallowfield,");
    expect(surfacingQuote(text, ["Jack"])).toBe("Jack drove us over.");
  });

  it("drops page markers and never quotes them", () => {
    const text = "The first page names nobody.\n— page 2 —\nMallowfield is where they lived.";
    expect(surfacingQuote(text, ["Mallowfield"])).toBe("Mallowfield is where they lived.");
  });

  it("never lets an inline page marker reach the quote", () => {
    expect(surfacingQuote("We swam at — page 2 — Mallowfield.", ["Mallowfield"])).toBe("We swam at Mallowfield.");
  });

  it("uses a verified hint to choose the line", () => {
    expect(surfacingQuote("Jack was here.\nLater, Jack went home.", ["Jack"], "later, JACK went home")).toBe(
      "Later, Jack went home.",
    );
  });

  it("takes the first naming line without a hint", () => {
    expect(surfacingQuote("Jack was here.\nLater, Jack went home.", ["Jack"])).toBe("Jack was here.");
  });

  it("discards a paraphrased hint for the document's own line", () => {
    expect(surfacingQuote("DEAR FERN, we swam at Mallowfield.", ["Fern"], "the writer greets Fern warmly")).toBe(
      "DEAR FERN, we swam at Mallowfield.",
    );
  });

  it("discards a hint for another subject", () => {
    expect(surfacingQuote("Dear Fern.\nWe swam at Mallowfield.", ["Mallowfield"], "Dear Fern")).toBe(
      "We swam at Mallowfield.",
    );
  });

  it("returns no quote when the name is absent", () => {
    expect(surfacingQuote(LETTER, ["Ghost"])).toBe("");
    expect(surfacingQuote("", ["Fern"])).toBe("");
  });

  it("matches whole words only", () => {
    expect(surfacingQuote("Arietta wrote to us.", ["Aria"])).toBe("");
    expect(surfacingQuote("Arietta wrote to us.", ["Arietta"])).toBe("Arietta wrote to us.");
  });

  it("does not match a title alone", () => {
    expect(surfacingQuote("Mrs Hale called.", ["Mrs Quinn"])).toBe("");
    expect(surfacingQuote("Mrs Quinn called.", ["Mrs Quinn"])).toBe("Mrs Quinn called.");
  });

  it("searches a two-letter name", () => {
    expect(surfacingQuote("Ed drove us over.", ["Ed Barlow"])).toBe("Ed drove us over.");
  });

  it("does not search a single-letter initial alone", () => {
    expect(surfacingQuote("E was here.", ["E Barlow"])).toBe("");
    expect(surfacingQuote("E Barlow was here.", ["E Barlow"])).toBe("E Barlow was here.");
  });

  it("matches names without diacritics", () => {
    expect(surfacingQuote("Ária wrote to us.", ["Aria"])).toBe("Ária wrote to us.");
    expect(surfacingQuote("Aria wrote to us.", ["Ária"])).toBe("Aria wrote to us.");
  });

  it("matches a hyphenated name as a whole name", () => {
    expect(surfacingQuote("Nora-Quinn wrote to us.", ["Nora-Quinn"])).toBe("Nora-Quinn wrote to us.");
  });

  it("takes the first line naming any name", () => {
    expect(surfacingQuote("Jack was here.\nAria was there.", ["Aria", "Jack"])).toBe("Jack was here.");
  });

  it("does not treat a suffix as the subject", () => {
    expect(surfacingQuote("Jr was here.", ["Jack Barlow Jr"])).toBe("");
    expect(surfacingQuote("Jack was here.", ["Jack Barlow Jr"])).toBe("Jack was here.");
  });
});

const CLAIM_TEXT = "From: Aria & Jack Barlow\n\nWe came down to Mallowfield again this summer.";
const ARIA = {
  id: "p-aria",
  name: "Aria Barlow",
  aliases: ["Aria"],
  status: "proposed",
  basis: { text: "From: Aria & Jack Barlow", by: "the document", when: "1971-05-01" },
};
const MALLOWFIELD = {
  id: "pl-mallowfield",
  name: "Mallowfield",
  status: "proposed",
  basis: { text: "We came down to Mallowfield again this summer.", by: "the document", when: "1971-05-01" },
};

function claimItem(refs: Record<string, unknown> = {}) {
  return {
    id: "doc-1971-05-01",
    type: "document",
    title: "A letter from Aria",
    date: "1971-05-01",
    date_precision: "exact",
    status: "catalogued",
    assets: [],
    people: [{ id: "p-aria", status: "proposed" }],
    places: [{ id: "pl-mallowfield", status: "proposed" }],
    themes: [],
    ...refs,
  };
}

function claims(
  document: ReturnType<typeof claimItem>,
  people: Array<Record<string, unknown>> = [ARIA],
  places: Array<Record<string, unknown>> = [MALLOWFIELD],
): ClaimQueue {
  return new DocumentClaims({
    item: document,
    records: new DocumentRecords({ people, places }),
    text: CLAIM_TEXT,
  }).read();
}

describe("document claims", () => {
  it("turns every proposed mention into an identity-first claim", () => {
    const queue = claims(claimItem());
    expect(queue.claims.map((claim) => claim.id)).toEqual([
      "doc-1971-05-01:person:p-aria",
      "doc-1971-05-01:place:pl-mallowfield",
    ]);
    expect(queue.claims.every((claim) => claim.phase === "identity")).toBe(true);
    expect(queue.claims[0].nextQuestion()).toBe("Who is Aria Barlow?");
    expect(queue.claims[1].nextQuestion()).toBe("What is Mallowfield?");
    expect(queue.claims[1] instanceof Claim).toBe(true);
  });

  it("uses the document's own sentence as the claim evidence", () => {
    const queue = claims(claimItem());
    expect(queue.claims[0].source.quote).toBe("From: Aria & Jack Barlow");
    expect(queue.claims[1].source.quote).toBe("We came down to Mallowfield again this summer.");
    expect(queue.claims[0].source.kind).toBe("document");
    expect(queue.claims[0].source.item_id).toBe("doc-1971-05-01");
  });

  it("does not claim a settled mention again", () => {
    const queue = claims(
      claimItem({
        people: [{ id: "p-aria", status: "confirmed" }],
        places: [{ id: "pl-mallowfield", status: "proposed" }],
      }),
    );
    expect(queue.claims.map((claim) => claim.id)).toEqual(["doc-1971-05-01:place:pl-mallowfield"]);
  });

  it("still claims a mention whose record is missing", () => {
    const queue = claims(claimItem(), []);
    expect(queue.claims[0].subjectName).toBe("p-aria");
    expect(queue.claims[0].source.quote).toBe("");
  });

  it("offers disposition after identity with the evidence still present", () => {
    const queue = claims(claimItem());
    const answered = queue.claims[0].answered({ kind: "unresolved" });
    expect(answered.phase).toBe("disposition");
    expect(answered.nextQuestion()).toContain("Should Aria Barlow be recorded?");
    expect(answered.nextQuestion()).toContain("From: Aria & Jack Barlow");
  });
});
