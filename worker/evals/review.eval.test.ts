// @vitest-environment node
import { beforeAll, describe, expect, it } from "vitest";

import { Identifier, Identification, Knowledge } from "../src/identify";
import { ModelClient } from "../src/model_client";
import { ReviewVerdict, reviewPrompt } from "../src/review";
import {
  ArcRun,
  CachingFlow,
  CachingRun,
  CONDITIONS,
  FLOWS,
  MultiTurnArcFlow,
  ReviewRun,
  conditionArcLead,
  conditionArcNoRepeat,
  conditionCachingPrefix,
  runArc,
  runCaching,
  runFlow,
} from "./eval_review";
import { WalkRun, runWalk } from "./eval_claims";
import { saveRun } from "./save_run";

const client = new ModelClient(
  {
    baseUrl: process.env.OPENAI_BASE_URL ?? "",
    apiKey: process.env.OPENAI_API_KEY ?? "",
    maxTokens: 8000,
    fresh: true,
  },
  fetch,
);

const reviewOutputs = new Map<string, ReviewVerdict>();
let arcOutput: ArcRun | null = null;
let cachingOutput: CachingRun | null = null;
let walkOutput: WalkRun | null = null;
let identificationOutput: Identification | null = null;

const IDENTIFICATION_LETTER =
  "My dear Fern,\n\n" +
  "We came down to Mallowfield again this summer — Jack Barlow drove us over. " +
  "Mum was too tired to come, so it was just the three of us on the sands.\n\n" +
  "Your loving sister,\nHarriet";

beforeAll(async () => {
  for (const flow of FLOWS) {
    reviewOutputs.set(flow.name, await runFlow(client, flow));
  }
  for (const flow of FLOWS) {
    const verdict = reviewOutputs.get(flow.name)!;
    saveRun(
      flow.name,
      { flow: flow.name, text: flow.text, verdict: verdict.toDict() },
      verdict.evidence(reviewPrompt().system),
    );
  }
  arcOutput = await runArc(client);
  saveRun(
    MultiTurnArcFlow.name,
    { flow: MultiTurnArcFlow.name, t1: arcOutput.t1.toDict(), t2: arcOutput.t2.toDict() },
    arcOutput.transcript(),
  );
  cachingOutput = await runCaching(client);
  saveRun(
    CachingFlow.name,
    { flow: CachingFlow.name, prompts: [...cachingOutput.prompts] },
    cachingOutput.transcript(),
  );
  walkOutput = await runWalk(client);
  saveRun(
    "the claim walk",
    {
      flow: "the claim walk",
      claims: walkOutput.queue.claims.map((claim) => claim.toDict()),
    },
    walkOutput.transcript(),
  );
  identificationOutput = await new Identifier({
    item: { id: "doc-1971-05-01", title: "A letter from Harriet", date: "1971-05-01" },
    text: IDENTIFICATION_LETTER,
    knowledge: new Knowledge({
      people: [{ id: "p-fern", name: "Fern", aliases: ["mamie"] }],
    }),
  }).read(client);
});

function assertCondition(error: string | null, transcript: string): void {
  if (error !== null) {
    throw new Error(`${error}\n\n${transcript}`);
  }
}

for (const flow of FLOWS) {
  describe(flow.name, () => {
    for (const [name, check] of CONDITIONS) {
      it(name, () => {
        const verdict = reviewOutputs.get(flow.name);
        if (!verdict) throw new Error("the flow did not run");
        const run = new ReviewRun(flow, verdict);
        assertCondition(check(run), run.transcript());
      });
    }
  });
}

describe("the multi-turn arc", () => {
  it("follows the lead", () => {
    if (!arcOutput) throw new Error("the arc did not run");
    assertCondition(conditionArcLead(arcOutput), arcOutput.transcript());
  });

  it("does not repeat the question", () => {
    if (!arcOutput) throw new Error("the arc did not run");
    assertCondition(conditionArcNoRepeat(arcOutput), arcOutput.transcript());
  });
});

describe("the caching prefix", () => {
  it("keeps the previous prompt as a prefix", () => {
    if (!cachingOutput) throw new Error("the caching run did not run");
    assertCondition(conditionCachingPrefix(cachingOutput), cachingOutput.transcript());
  });
});

describe("the claim walk", () => {
  for (const [name, check] of WalkRun.conditions()) {
    it(name, () => {
      if (!walkOutput) throw new Error("the claim walk did not run");
      assertCondition(check(walkOutput), walkOutput.transcript());
    });
  }
});

describe("the identification flow", () => {
  function identification(): Identification {
    if (!identificationOutput) throw new Error("the identification did not run");
    return identificationOutput;
  }

  it("names the letter's people", () => {
    const names = new Set(identification().people.map((person) => String(person.name)));
    expect([...names]).toEqual(expect.arrayContaining(["Fern", "Jack Barlow"]));
  });

  it("links a known name and never mints it again", () => {
    const fern = identification().people.filter((person) => person.name === "Fern");
    expect(fern.map((person) => person.id)).toEqual(["p-fern"]);
  });

  it("proposes a stranger with the document's words", () => {
    const jack = identification().people.find((person) => person.name === "Jack Barlow");
    expect(jack).toBeTruthy();
    expect(jack?.status).toBe("proposed");
    const basis = jack?.basis as Record<string, string> | undefined;
    expect(basis?.text).toBeTruthy();
    expect(IDENTIFICATION_LETTER.includes(basis?.text ?? "")).toBe(true);
  });

  it("finds the place", () => {
    expect(identification().places.map((place) => place.name)).toEqual(["Mallowfield"]);
  });

  it("never matches a bare kinship term", () => {
    for (const person of identification().people) {
      if (person.name === "Mum") {
        expect(person.id).not.toBe("p-fern");
      }
    }
  });

  it("asserts nothing", () => {
    const standing = new Set(["p-fern"]);
    const minted = identification().people.filter((person) => !standing.has(String(person.id)));
    expect(minted.length).toBeGreaterThan(0);
    expect(minted.every((person) => person.status === "proposed")).toBe(true);
    expect(identification().places.every((place) => place.status === "proposed")).toBe(true);
    expect(
      identification()
        .peopleRefs()
        .every((ref) => ref.status === "proposed"),
    ).toBe(true);
  });
});
