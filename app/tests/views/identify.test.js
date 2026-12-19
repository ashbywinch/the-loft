import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render } from "../../views/identify.js";
import { documentsToIdentify } from "../../data.js";

const ITEM = {
  id: "doc-1971-05-01",
  type: "document",
  title: "A letter from Fern",
  date: "1971-05-01",
  transcription: "Dear Fern, we swam at Mallowfield.",
  people: [],
  places: [],
};

const IDENTIFIED_ITEM = {
  ...ITEM,
  identified: true,
  people: [{ id: "p-fern", status: "proposed" }],
  places: [{ id: "pl-mallowfield", status: "proposed" }],
};

const FERN = { id: "p-fern", name: "Fern", aliases: ["mamie"] };
const MALLOWFIELD = {
  id: "pl-mallowfield",
  name: "Mallowfield",
  status: "proposed",
  note: "Mentioned in A letter from Fern — location unknown.",
  basis: { text: "Dear Fern, we swam at Mallowfield.", by: "the document", when: "1971-05-01" },
};

const QUOTE = "Dear Fern, we swam at Mallowfield.";

/** The claims the identify route answers — one per open mention, identity
 *  first, the document's own sentence as the evidence. */
const CLAIMS = [
  {
    id: "doc-1971-05-01:person:p-fern",
    assertion: {
      kind: "existence",
      subject: { kind: "person", id: "p-fern", name: "Fern" },
      predicate: null,
      objects: [],
    },
    source: { kind: "document", item_id: "doc-1971-05-01", quote: QUOTE },
    identification: null,
    disposition: null,
    details: null,
    questions: {
      identity: "Who is Fern?",
      disposition: `Should Fern be recorded? The document says: “${QUOTE}”`,
      population: "What do you remember about Fern?",
    },
  },
  {
    id: "doc-1971-05-01:place:pl-mallowfield",
    assertion: {
      kind: "existence",
      subject: { kind: "place", id: "pl-mallowfield", name: "Mallowfield" },
      predicate: null,
      objects: [],
    },
    source: { kind: "document", item_id: "doc-1971-05-01", quote: QUOTE },
    identification: null,
    disposition: null,
    details: null,
    questions: {
      identity: "What is Mallowfield?",
      disposition: `Should Mallowfield be recorded? The document says: “${QUOTE}”`,
      population: "What do you remember about Mallowfield?",
    },
  },
];

const STATE = {
  items: [ITEM],
  people: [FERN],
  places: [],
  byId: new Map(),
};

beforeEach(() => {
  vi.unstubAllGlobals();
  vi.useFakeTimers();
});

afterEach(async () => {
  // the view's identify call is fire-and-forget: drain until a full
  // macrotask passes with no new fetch call (condition-based, never a tick
  // count) so a chain cannot land on the next test's mock
  try {
    for (let i = 0; i < 20; i++) {
      const before = fetch?.mock?.calls?.length ?? 0;
      await vi.advanceTimersByTimeAsync(0);
      if ((fetch?.mock?.calls?.length ?? 0) === before) return;
    }
    throw new Error("the identification view did not settle — a fetch chain is still in flight");
  } finally {
    vi.useRealTimers();
  }
});

const tick = async () => {
  await vi.advanceTimersByTimeAsync(0);
  await vi.advanceTimersByTimeAsync(0);
};
// each test gets its own copy: the view mutates the loaded state (a decision
// updates the mention), so a shared fixture would leak decisions forward
const copy = (value) => JSON.parse(JSON.stringify(value));
const freshState = () => {
  const state = copy(STATE);
  state.byId = new Map(state.items.map((item) => [item.id, item]));
  return state;
};

const assistantText = (main) =>
  [...main.querySelectorAll(".chat-msgs .bubble-ai .bubble-text")].map((n) => n.textContent);
const userText = (main) => [...main.querySelectorAll(".chat-msgs .bubble-user")].map((n) => n.textContent);
const chips = (main) => [...main.querySelectorAll(".chat-quick .chip")];
const chip = (main, label) => chips(main).find((node) => node.textContent === label);
const decideCall = () => fetch.mock.calls.find(([url]) => url === "/api/identify/decide");
const type = (main, text) => {
  const input = main.querySelector(".chat-bar textarea");
  input.value = text;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  main.querySelector(".chat-bar .btn-primary").click();
};

/** The identify route answers the document's claims; the decide route echoes
 *  the entity back with the decision's status and the server's receipt. */
function stubFetch({ identified = IDENTIFIED_ITEM, claims = CLAIMS } = {}) {
  const state = freshState();
  let pending = 2;
  vi.stubGlobal(
    "fetch",
    vi.fn((url, init) => {
      if (url.startsWith("/api/identify/document/")) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            ok: true,
            item: copy(identified),
            people: copy(state.people),
            places: copy([MALLOWFIELD]),
            claims: copy(claims),
            pending: 2,
          }),
        });
      }
      const body = JSON.parse(init?.body ?? "{}");
      if (body.decision === "delete") {
        pending -= 1;
        return Promise.resolve({
          ok: true,
          json: async () => ({
            ok: true,
            kind: body.kind,
            entity: { id: body.entity_id, gone: true },
            message: `${body.entity_id === "p-fern" ? "Fern" : "Mallowfield"} is not recorded after all.`,
            pending,
          }),
        });
      }
      const record = body.kind === "place" ? copy(MALLOWFIELD) : copy(FERN);
      if (body.decision === "attested") {
        delete record.status;
        pending -= 1;
      }
      if (body.decision === "estimated") {
        record.status = "estimated";
        record.basis = body.basis;
        pending -= 1;
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({
          ok: true,
          kind: body.kind,
          entity: record,
          message: `Done — ${record.name}.`,
          pending,
        }),
      });
    }),
  );
}

function load(main = document.createElement("main")) {
  render(main, { arg: "doc-1971-05-01" }, freshState());
  return main;
}

describe("the identification walk — one mention at a time", () => {
  it("keeps the item map in step, so the page shows the identified mentions", async () => {
    stubFetch();
    const state = freshState();
    render(document.createElement("main"), { arg: "doc-1971-05-01" }, state);
    await tick();

    const stored = state.byId.get("doc-1971-05-01");
    expect(stored.identified).toBe(true);
    expect(stored.places).toEqual([{ id: "pl-mallowfield", status: "proposed" }]);
  });

  it("asks the first mention's identity with the document's own sentence", async () => {
    stubFetch();
    const main = load();
    await tick();

    const said = assistantText(main);
    expect(said[0]).toContain("Let's go through the 2 mentions");
    expect(said[1]).toContain("Who is Fern?");
    expect(said[1]).toContain(QUOTE);
    expect(chips(main).map((node) => node.textContent)).toEqual(["Yes, that's them", "I don't know who that is"]);
  });

  it("never offers the dispositions before the identity is answered", async () => {
    stubFetch();
    const main = load();
    await tick();

    const labels = chips(main).map((node) => node.textContent);
    expect(labels).not.toContain("Record as a fact");
    expect(labels).not.toContain("Record as a guess");
    expect(labels).not.toContain("Leave for later");
    expect(labels).not.toContain("Delete");
  });

  it("offers the consequence-named dispositions after identity, with the quote", async () => {
    stubFetch();
    const main = load();
    await tick();

    chip(main, "I don't know who that is").click();
    await tick();

    expect(userText(main)).toContain("I don't know who that is.");
    const said = assistantText(main).at(-1);
    expect(said).toContain("Should Fern be recorded?");
    expect(said).toContain(QUOTE);
    expect(chips(main).map((node) => node.textContent)).toEqual([
      "Record as a fact",
      "Record as a guess",
      "Leave for later",
      "Delete",
    ]);
  });

  it("records a fact, shows the receipt, and moves to the next mention", async () => {
    stubFetch();
    const main = load();
    await tick();

    chip(main, "Yes, that's them").click();
    await tick();
    chip(main, "Record as a fact").click();
    await tick();

    const body = JSON.parse(decideCall()[1].body);
    expect(body).toMatchObject({
      item_id: "doc-1971-05-01",
      kind: "person",
      entity_id: "p-fern",
      decision: "attested",
      basis: null,
    });
    const said = assistantText(main);
    expect(said).toContain("Done — Fern.");
    expect(said.at(-1)).toContain("What is Mallowfield?"); // the next mention, identity first
    expect(userText(main)).toEqual(["Yes, that's them.", "Record as a fact"]);
    expect(main.textContent).toContain("1 entity waiting for your word.");
  });

  it("records each line once — the transcript is what the family saw", async () => {
    stubFetch();
    const main = load();
    await tick();

    chip(main, "I don't know who that is").click();
    await tick();

    expect(assistantText(main).filter((text) => text.includes("Who is Fern?"))).toHaveLength(1);
    expect(userText(main)).toEqual(["I don't know who that is."]);
  });

  it("asks the guess for the family's own words and records them verbatim", async () => {
    stubFetch();
    const main = load();
    await tick();

    chip(main, "I don't know who that is").click();
    await tick();
    chip(main, "Record as a guess").click();
    await tick();
    expect(assistantText(main).at(-1)).toBe("What do you remember about Fern?");

    type(main, "we spent every summer there");
    await tick();

    const body = JSON.parse(decideCall()[1].body);
    expect(body.decision).toBe("estimated");
    expect(body.basis.text).toBe("we spent every summer there");
    expect(body.basis.by).toBe("the reviewer"); // no signed-in name in this state
    expect(body.basis.when).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(userText(main)).toContain("we spent every summer there");
  });

  it("uses the identity description as the guess's own words", async () => {
    stubFetch();
    const main = load();
    await tick();

    type(main, "my grandmother's sister");
    await tick();
    chip(main, "Record as a guess").click();
    await tick();

    const body = JSON.parse(decideCall()[1].body);
    expect(body.decision).toBe("estimated");
    expect(body.basis.text).toBe("my grandmother's sister");
  });

  it("deletes a mention and its proposal, then moves on", async () => {
    stubFetch();
    const main = load();
    await tick();

    chip(main, "Yes, that's them").click();
    await tick();
    chip(main, "Delete").click();
    await tick();

    expect(JSON.parse(decideCall()[1].body)).toMatchObject({
      kind: "person",
      entity_id: "p-fern",
      decision: "delete",
    });
    expect(assistantText(main).at(-1)).toContain("What is Mallowfield?");
  });

  it("leaves a mention proposed but does not ask it again this visit", async () => {
    stubFetch();
    const main = load();
    await tick();

    chip(main, "I don't know who that is").click();
    await tick();
    chip(main, "Leave for later").click();
    await tick();

    expect(JSON.parse(decideCall()[1].body).decision).toBe("pending");
    expect(assistantText(main).at(-1)).toContain("What is Mallowfield?");
  });

  it("closes with what changed once every mention is answered", async () => {
    stubFetch();
    const main = load();
    await tick();

    for (const label of ["I don't know who that is", "Record as a fact", "I don't know it", "Leave for later"]) {
      chip(main, label).click();
      await tick();
    }

    expect(assistantText(main).at(-1)).toBe(
      "That's everyone this document names — 1 recorded as a fact and 1 left for later.",
    );
    expect(chips(main)).toEqual([]);
  });

  it("says so plainly when the document names no one", async () => {
    stubFetch({ identified: { ...IDENTIFIED_ITEM, people: [], places: [] }, claims: [] });
    const main = load();
    await tick();

    expect(assistantText(main).at(-1)).toContain("names no people or places the archive can identify");
  });

  it("an unknown document is not found", () => {
    const main = document.createElement("main");
    render(main, { arg: "doc-1900-01-01" }, freshState());
    expect(main.textContent).toContain("Not found.");
    expect(fetch?.mock?.calls?.length ?? 0).toBe(0);
  });
});

describe("the remote identification walk", () => {
  const remoteState = () => {
    const state = freshState();
    state.remote = true;
    return state;
  };

  it("reads and decides through the Worker's identify resource, never the LAN routes", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        if (url === "/api/items/doc-1971-05-01/identify-requests" && init.method === "POST") {
          expect(init.headers["Idempotency-Key"]).toBeTruthy();
          return { ok: true, status: 202, json: async () => ({ operation: "op-1", status: "pending" }) };
        }
        if (url === "/api/items/doc-1971-05-01/identification" && (init.method || "GET") === "GET") {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              ok: true,
              item: copy(IDENTIFIED_ITEM),
              people: copy(STATE.people),
              places: copy([MALLOWFIELD]),
              claims: copy(CLAIMS),
              pending: 2,
            }),
          };
        }
        if (url === "/api/items/doc-1971-05-01/refs/p-fern" && init.method === "PATCH") {
          expect(init.headers["Idempotency-Key"]).toBeTruthy();
          return {
            ok: true,
            status: 202,
            json: async () => ({
              operation: "op-2",
              status: "pending",
              kind: "person",
              entity: copy(FERN),
              message: "Done — Fern is recorded as a fact.",
              pending: 1,
            }),
          };
        }
        throw new Error(`unexpected remote identify fetch ${init.method || "GET"} ${url}`);
      }),
    );
    const state = remoteState();
    const main = document.createElement("main");
    render(main, { arg: "doc-1971-05-01" }, state);
    await tick();

    const urls = fetch.mock.calls.map(([url]) => url);
    expect(urls).toEqual(["/api/items/doc-1971-05-01/identify-requests", "/api/items/doc-1971-05-01/identification"]);
    expect(urls.some((url) => String(url).startsWith("/api/identify/"))).toBe(false);
    expect(assistantText(main)[0]).toContain("Let's go through the 2 mentions");
    expect(assistantText(main)[1]).toContain("Who is Fern?");

    chip(main, "Yes, that's them").click();
    await tick();
    chip(main, "Record as a fact").click();
    await tick();

    const patch = fetch.mock.calls.find(([, init]) => init?.method === "PATCH");
    expect(patch[0]).toBe("/api/items/doc-1971-05-01/refs/p-fern");
    expect(JSON.parse(patch[1].body)).toEqual({ decision: "attested" });
    expect(assistantText(main)).toContain("Done — Fern is recorded as a fact.");
    expect(assistantText(main).at(-1)).toContain("What is Mallowfield?");
    expect(state.byId.get("doc-1971-05-01").people[0].status).toBe("confirmed");
  });

  it("queues a guess with the family's own words and skips the read of an identified document", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url, init = {}) => {
        if (url === "/api/items/doc-1971-05-01/identification") {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              ok: true,
              item: copy(IDENTIFIED_ITEM),
              people: copy(STATE.people),
              places: copy([MALLOWFIELD]),
              claims: copy(CLAIMS),
              pending: 2,
            }),
          };
        }
        if (url === "/api/items/doc-1971-05-01/refs/p-fern" && init.method === "PATCH") {
          return {
            ok: true,
            status: 202,
            json: async () => ({
              operation: "op-guess",
              status: "pending",
              kind: "person",
              entity: { ...copy(FERN), status: "estimated", basis: JSON.parse(init.body).basis },
              message: "Done — I've recorded Fern as a guess: 'my grandmother's sister'.",
              pending: 1,
            }),
          };
        }
        throw new Error(`unexpected remote identify fetch ${init.method || "GET"} ${url}`);
      }),
    );
    const state = remoteState();
    state.items = [{ ...copy(IDENTIFIED_ITEM) }];
    state.byId = new Map(state.items.map((item) => [item.id, item]));
    const main = document.createElement("main");
    render(main, { arg: "doc-1971-05-01" }, state);
    await tick();
    expect(fetch.mock.calls.map(([url]) => url)).toEqual(["/api/items/doc-1971-05-01/identification"]);

    type(main, "my grandmother's sister");
    await tick();
    chip(main, "Record as a guess").click();
    await tick();

    const patch = fetch.mock.calls.find(([, init]) => init?.method === "PATCH");
    expect(JSON.parse(patch[1].body)).toEqual({
      decision: "estimated",
      basis: {
        text: "my grandmother's sister",
        by: "the reviewer",
        when: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
      },
    });
    expect(assistantText(main).at(-1)).toContain("What is Mallowfield?");
  });
});

describe("the identification queue (UR2)", () => {
  const documentItem = (fields) => ({
    id: "doc-1971-05-01",
    type: "document",
    transcription: "Dear Fern,",
    people: [],
    places: [],
    ...fields,
  });

  it("lists a document the pass has not read", () => {
    expect(documentsToIdentify({ items: [documentItem({})] }).map((item) => item.id)).toEqual(["doc-1971-05-01"]);
  });

  it("lists a read document whose mentions still wait", () => {
    const waiting = documentsToIdentify({
      items: [documentItem({ identified: true, people: [{ id: "p-fern", status: "proposed" }] })],
    });
    expect(waiting.map((item) => item.id)).toEqual(["doc-1971-05-01"]);
  });

  it("is settled when every mention is decided", () => {
    const waiting = documentsToIdentify({
      items: [
        documentItem({
          identified: true,
          people: [{ id: "p-fern", status: "confirmed" }],
          places: [{ id: "pl-mallowfield", status: "estimated" }],
        }),
      ],
    });
    expect(waiting).toEqual([]);
  });

  it("never lists an item with no agreed transcription", () => {
    expect(documentsToIdentify({ items: [documentItem({ type: "photo", transcription: "" })] })).toEqual([]);
    expect(documentsToIdentify({ items: [] })).toEqual([]);
  });
});
