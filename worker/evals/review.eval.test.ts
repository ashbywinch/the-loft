// @vitest-environment node
import { beforeAll, describe, it } from "vitest";

import { Identification, Identifier, Knowledge } from "../src/identify";
import { ModelClient } from "../src/model_client";
import { reviewPrompt } from "../src/review";
import {
  ArcRun,
  CachingFlow,
  CachingRun,
  CONDITIONS,
  FLOWS,
  MultiTurnArcFlow,
  ReviewFlow,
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

const EVAL_HOOK_TIMEOUT = 1800000;

const client = new ModelClient(
  {
    baseUrl: process.env.OPENAI_BASE_URL ?? "",
    apiKey: process.env.OPENAI_API_KEY ?? "",
    maxTokens: 8000,
    fresh: true,
  },
  fetch,
);

function assertCondition(error: string | null, transcript: string): void {
  if (error !== null) {
    throw new Error(`${error}\n\n${transcript}`);
  }
}

function flowSuite(flow: ReviewFlow): void {
  let reviewRun: ReviewRun | null = null;

  beforeAll(async () => {
    const verdict = await runFlow(client, flow);
    saveRun(
      flow.name,
      { flow: flow.name, text: flow.text, verdict: verdict.toDict() },
      verdict.evidence(reviewPrompt().system),
    );
    reviewRun = new ReviewRun(flow, verdict);
  }, EVAL_HOOK_TIMEOUT);

  for (const [name, check] of CONDITIONS) {
    it(name, () => {
      if (!reviewRun) throw new Error("the flow did not run");
      assertCondition(check(reviewRun), reviewRun.transcript());
    });
  }
}

for (const flow of FLOWS) {
  describe(flow.name, () => flowSuite(flow));
}

describe("the multi-turn arc", () => {
  let arcOutput: ArcRun | null = null;

  beforeAll(async () => {
    arcOutput = await runArc(client);
    saveRun(
      MultiTurnArcFlow.name,
      { flow: MultiTurnArcFlow.name, t1: arcOutput.t1.toDict(), t2: arcOutput.t2.toDict() },
      arcOutput.transcript(),
    );
  }, EVAL_HOOK_TIMEOUT);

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
  let cachingOutput: CachingRun | null = null;

  beforeAll(async () => {
    cachingOutput = await runCaching(client);
    saveRun(
      CachingFlow.name,
      { flow: CachingFlow.name, prompts: [...cachingOutput.prompts] },
      cachingOutput.transcript(),
    );
  }, EVAL_HOOK_TIMEOUT);

  it("keeps the previous prompt as a prefix", () => {
    if (!cachingOutput) throw new Error("the caching run did not run");
    assertCondition(conditionCachingPrefix(cachingOutput), cachingOutput.transcript());
  });
});

describe("the claim walk", () => {
  let walkOutput: WalkRun | null = null;

  beforeAll(async () => {
    walkOutput = await runWalk(client);
    saveRun(
      "the claim walk",
      {
        flow: "the claim walk",
        claims: walkOutput.queue.claims.map((claim) => claim.toDict()),
      },
      walkOutput.transcript(),
    );
  }, EVAL_HOOK_TIMEOUT);

  for (const [name, check] of WalkRun.conditions()) {
    it(name, () => {
      if (!walkOutput) throw new Error("the claim walk did not run");
      assertCondition(check(walkOutput), walkOutput.transcript());
    });
  }
});

const IDENTIFICATION_LETTER =
  "My dear Fern,\n\n" +
  "We came down to Mallowfield again this summer — Jack Barlow drove us over. " +
  "Mum was too tired to come, so it was just the three of us on the sands.\n\n" +
  "Your loving sister,\nHarriet";

describe("the identification flow", () => {
  let identificationOutput: Identification | null = null;

  beforeAll(async () => {
    identificationOutput = await new Identifier({
      item: { id: "doc-1971-05-01", title: "A letter from Harriet", date: "1971-05-01" },
      text: IDENTIFICATION_LETTER,
      knowledge: new Knowledge({
        people: [{ id: "p-fern", name: "Fern", aliases: ["mamie"] }],
      }),
    }).read(client);
    saveRun(
      "the identification flow",
      { flow: "the identification flow", identification: identificationOutput.toDict() },
      IDENTIFICATION_LETTER,
    );
  }, EVAL_HOOK_TIMEOUT);

  function identification(): Identification {
    if (!identificationOutput) throw new Error("the identification did not run");
    return identificationOutput;
  }

  it("names the letter's people", () => {
    const names = new Set(identification().people.map((person) => String(person.name)));
    for (const expected of ["Fern", "Jack Barlow"]) {
      if (!names.has(expected)) throw new Error(`people read: ${[...names].sort().join(", ")}`);
    }
  });

  it("links a known name and never mints it again", () => {
    const fern = identification().people.filter((person) => person.name === "Fern");
    const id = fern.map((person) => person.id).join(",");
    if (id !== "p-fern") {
      throw new Error(`Fern linked as: ${id || "(none)"}`);
    }
  });

  it("proposes a stranger with the document's words", () => {
    const jack = identification().people.find((person) => person.name === "Jack Barlow");
    if (!jack)
      throw new Error(
        `people: ${identification()
          .people.map((person) => person.name)
          .join(", ")}`,
      );
    if (jack.status !== "proposed") throw new Error(`Jack status: ${String(jack.status)}`);
    const basis = jack.basis as Record<string, string> | undefined;
    if (!basis?.text || !IDENTIFICATION_LETTER.includes(basis.text)) {
      throw new Error(`Jack evidence is not the document's words: ${String(basis?.text)}`);
    }
  });

  it("finds the place", () => {
    const names = identification().places.map((place) => String(place.name));
    if (names.join(",") !== "Mallowfield") throw new Error(`places read: ${names.join(", ")}`);
  });

  it("never matches a bare kinship term", () => {
    for (const person of identification().people) {
      if (person.name === "Mum" && person.id === "p-fern") {
        throw new Error("a kinship term resolved to the standing record");
      }
    }
  });

  it("asserts nothing", () => {
    const standing = new Set(["p-fern"]);
    const minted = identification().people.filter((person) => !standing.has(String(person.id)));
    if (!minted.length) throw new Error("no freshly proposed person");
    if (!minted.every((person) => person.status === "proposed")) {
      throw new Error("a freshly proposed person was not status proposed");
    }
    if (!identification().places.every((place) => place.status === "proposed")) {
      throw new Error("a proposed place was not status proposed");
    }
    if (
      !identification()
        .peopleRefs()
        .every((ref) => ref.status === "proposed")
    ) {
      throw new Error("an identified ref was not proposed");
    }
  });
});
