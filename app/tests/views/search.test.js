import { describe, expect, it } from "vitest";
import { render } from "../../views/search.js";

const ITEMS = [
  {
    id: "letter-1",
    type: "letter",
    title: "A letter from the clock shop",
    description: "The Mallowfield shop.",
    date: "1960",
    date_precision: "year",
    status: "catalogued",
    assets: [],
    people: [{ id: "p-aria", status: "confirmed" }],
    places: [{ id: "pl-mallowfield", status: "confirmed" }],
    themes: [],
  },
  {
    id: "story-1",
    type: "story",
    title: "The boatyard summer",
    story: "Dad built the dinghies; Mum brought the picnic.",
    date: "1971",
    date_precision: "year",
    status: "catalogued",
    assets: [],
    people: [{ id: "p-meg", status: "confirmed" }],
    places: [{ id: "pl-riverfield", status: "confirmed" }],
    themes: [],
  },
  {
    id: "story-draft",
    type: "story",
    title: "A private draft",
    story: "Never published.",
    date: "1972",
    date_precision: "year",
    status: "draft",
    assets: [],
    people: [],
    places: [],
    themes: [],
  },
  {
    id: "story-fragment",
    type: "story",
    title: "A clarification fragment",
    story: "It attests a person.",
    date: "1973",
    date_precision: "year",
    status: "catalogued",
    clarification: true,
    assets: [],
    people: [{ id: "p-aria", status: "confirmed" }],
    places: [],
    themes: [],
  },
];

const PEOPLE = [
  { id: "p-aria", name: "Aria Barlow" },
  { id: "p-meg", name: "Meg Barlow" },
];
const PLACES = [
  { id: "pl-mallowfield", name: "Mallowfield" },
  { id: "pl-riverfield", name: "Riverfield" },
];
const TRANSCRIPTS = { "letter-1": "We visited Walter in the shop." };

const QUERIES = ["walter", "mallowfield", "clock shop", "picnic", "aria", "riverfield", "grand", "nothing"];

function state(extra = {}) {
  return {
    items: ITEMS,
    people: PEOPLE,
    places: PLACES,
    themes: [],
    transcripts: TRANSCRIPTS,
    byId: new Map(ITEMS.map((item) => [item.id, item])),
    ...extra,
  };
}

function haystack(item, s) {
  return [
    item.title,
    item.description,
    item.story,
    s.transcripts[item.id] ?? "",
    item.people?.map((p) => s.people.find((x) => x.id === p.id)?.name ?? "").join(" "),
    item.places?.map((p) => s.places.find((x) => x.id === p.id)?.name ?? "").join(" "),
    item.themes?.map((t) => s.themes.find((x) => x.id === t.id)?.title ?? "").join(" "),
  ]
    .join(" ")
    .toLowerCase();
}

/** The published search index, built the way publish builds it: only the
 *  items the discovery surfaces publish, in the index's order. */
function searchIndex(s) {
  const documents = s.items
    .filter((item) => item.status !== "draft" && !item.clarification && !item.reflection && !item.evidence)
    .map((item) => ({ id: item.id, kind: "item", title: item.title, text: haystack(item, s) }));
  return { generated: "2026-12-05", documents };
}

function hrefs(view) {
  const main = document.createElement("main");
  view(main);
  return [...main.querySelectorAll("a.card.item-card")].map((a) => a.getAttribute("href"));
}

describe("the published search index answers like the old matcher", () => {
  it.each(QUERIES)("returns the same items for %s", (q) => {
    const expected = hrefs((main) => render(main, { query: new URLSearchParams(`q=${q}`) }, state({ search: null })));
    const actual = hrefs((main) =>
      render(main, { query: new URLSearchParams(`q=${q}`) }, state({ search: searchIndex(state()) })),
    );
    expect(actual).toEqual(expected);
  });

  it("never returns a draft or a clarification fragment", () => {
    const s = state({ search: searchIndex(state()) });
    const found = hrefs((main) => render(main, { query: new URLSearchParams("q=person") }, s));
    expect(found).not.toContain("#/item/story-draft");
    expect(found).not.toContain("#/item/story-fragment");
  });

  it("falls back to the in-memory matcher when the index is missing", () => {
    const s = state({ search: null });
    const found = hrefs((main) => render(main, { query: new URLSearchParams("q=dinghies") }, s));
    expect(found).toEqual(["#/item/story-1"]);
  });
});
