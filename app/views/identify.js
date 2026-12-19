/** The identification review (stage 8) — one agreed document's people and
 *  places, walked as a conversation. Each claim asks identity first ("Who is
 *  {name}?" with the document's own line beside it), then the disposition,
 *  with consequence-named choices (PRD §9 R1/R2/R4/R5). The machine's proposal
 *  is never asserted: every claim waits for the family's word.
 *
 *  The walk is the claims queue the server built — one mention at a time, the
 *  next claim only after the current one is answered. A decision lands in the
 *  identity table and on the document's own mention, so the next visit shows
 *  the settled state; the document is read once, never re-read. Population
 *  (what the family remembers about the person) is the later phase and is not
 *  asked here.
 */

import { el, header } from "../ui.js";
import { csrfFetch } from "../csrf.js";
import { canGoBackInApp } from "../router.js";
import { chatBox } from "../chat.js";
import { gateScreen } from "../gate.js";
import { loadRemoteIdentify, newReviewKey, queueRemoteIdentityDecision } from "../remote_review.js";

function today() {
  return new Date().toISOString().slice(0, 10);
}

/** The document as the loaded state now holds it (a server answer replaces
 *  the entry, so the boot copy is never the one rendered). */
function itemOf(state, itemId, fallback) {
  return (state.items ?? []).find((entry) => entry.id === itemId) ?? fallback;
}

/** How many of the document's mentions still wait for the family. */
function waitingCount(item) {
  return [...(item.people ?? []), ...(item.places ?? [])].filter((ref) => ref.status === "proposed").length;
}

function waitingNote(item) {
  if (!item.identified) return "Reading the document for the people and places it names…";
  if (!(item.people ?? []).length && !(item.places ?? []).length) {
    return "The document names no people or places the archive can identify.";
  }
  const waiting = waitingCount(item);
  if (!waiting) return "Every entity is settled — nothing more to identify here.";
  return `${waiting} ${waiting === 1 ? "entity" : "entities"} waiting for your word.`;
}

/** The server's answer merged into the loaded state: the document as it now
 *  stands, and the identity records the mentions name. */
function mergeAnswer(state, body) {
  if (body?.item) {
    const index = (state.items ?? []).findIndex((item) => item.id === body.item.id);
    if (index >= 0) state.items[index] = body.item;
    else state.items = [...(state.items ?? []), body.item];
    // the list and the map are two views of one collection: the item page
    // reads `byId`, so updating the list alone shows the pre-identify
    // mentions until a reload
    state.byId.set(body.item.id, body.item);
  }
  mergeRecords(state, "people", body?.people);
  mergeRecords(state, "places", body?.places);
}

function mergeRecords(state, key, records) {
  for (const record of records ?? []) {
    const list = state[key] ?? [];
    const index = list.findIndex((entry) => entry.id === record.id);
    if (index >= 0) list[index] = record;
    else list.push(record);
    state[key] = list;
  }
}

async function identify(itemId, state, identified) {
  try {
    if (state?.remote) {
      const result = await loadRemoteIdentify(itemId, { identified });
      if (result.unauthorized) return { unauthorized: true };
      if (!result.answer) {
        if (result.error) console.error("identify: the document could not be read", result.error);
        return null;
      }
      return result.answer;
    }
    const res = await csrfFetch(`/api/identify/document/${encodeURIComponent(itemId)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    if (!res.ok) return null;
    return await res.json();
  } catch (error) {
    console.error("identify: the document could not be read", error);
    return null;
  }
}

async function decide(itemId, kind, entityId, decision, basis, state) {
  try {
    if (state?.remote) {
      const result = await queueRemoteIdentityDecision(itemId, entityId, decision, basis, newReviewKey());
      if (result.unauthorized) return { unauthorized: true };
      if (!result.ok) {
        if (result.detail) console.error("identify: the decision did not save", result.detail);
        return null;
      }
      return result.body;
    }
    const res = await csrfFetch("/api/identify/decide", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ item_id: itemId, kind, entity_id: entityId, decision, basis }),
    });
    if (!res.ok) return null;
    return await res.json();
  } catch (error) {
    console.error("identify: the decision did not save", error);
    return null;
  }
}

/** The decision's local effect — the server's answer is authoritative: the
 *  mention takes the record's status (a person already confirmed stays a
 *  fact), and a delete removes the mention and the proposal. */
function applyDecision(state, itemId, kind, entityId, decision, record) {
  const item = (state.items ?? []).find((entry) => entry.id === itemId);
  if (!item) return;
  const key = kind === "person" ? "people" : "places";
  const refs = item[key] ?? [];
  if (decision === "delete") {
    item[key] = refs.filter((ref) => ref.id !== entityId);
    state[key] = (state[key] ?? []).filter((entry) => entry.id !== entityId);
  } else if (decision !== "pending") {
    const status = record?.status ?? "confirmed";
    item[key] = refs.map((ref) => (ref.id === entityId ? { ...ref, status } : ref));
  }
}

/** The walk's closing words — what changed, in the family's terms. */
function closingLine(tally) {
  const parts = [];
  if (tally.attested) parts.push(`${tally.attested} recorded as ${tally.attested === 1 ? "a fact" : "facts"}`);
  if (tally.estimated) parts.push(`${tally.estimated} recorded as ${tally.estimated === 1 ? "a guess" : "guesses"}`);
  if (tally.pending) parts.push(`${tally.pending} left for later`);
  if (tally.delete) parts.push(`${tally.delete} removed`);
  if (!parts.length) return "That's everyone this document names — nothing needed recording.";
  const summary = parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
  return `That's everyone this document names — ${summary}.`;
}

export function render(main, ctx, state) {
  const itemId = ctx.arg;
  const loaded = (state.items ?? []).find((entry) => entry.id === itemId);
  main.append(header("Identify people/places", state, canGoBackInApp() ? true : "Identify"));
  if (!loaded) {
    main.append(el("p", { class: "empty" }, "Not found."));
    return;
  }

  const note = el("p", { class: "card-meta" }, waitingNote(loaded));
  const chat = chatBox({ placeholder: "Say it as you'd tell a family member…" });
  const section = el("section", { class: "block identify" }, [
    el("h2", { class: "block-title" }, loaded.title || loaded.id),
    note,
    el("div", { class: "identify-walk" }, [chat.node]),
    el("details", { class: "identify-text" }, [
      el("summary", {}, "The document's text"),
      el("pre", {}, state.transcripts?.[loaded.id] ?? loaded.transcription ?? ""),
    ]),
  ]);
  main.append(section);

  let claims = [];
  let index = 0;
  let identity = null; // the family's answer to the current claim's identity question
  let busy = false;
  const tally = { attested: 0, estimated: 0, pending: 0, delete: 0 };

  const current = () => claims[index] ?? null;
  const nameOf = (claim) => claim.assertion.subject.name;
  const kindOf = (claim) => claim.assertion.subject.kind;
  const quoteOf = (claim) => claim.source?.quote ?? "";

  /** A question with the document's own line beside it — the evidence the
   *  family sees, never a paraphrase. */
  const question = (text, quote) =>
    el("div", { class: "identify-question" }, [
      el("p", {}, text),
      quote ? el("p", { class: "response-quote" }, `“${quote}”`) : null,
    ]);

  const askIdentity = (claim) => {
    identity = null;
    chat.addAssistant(question(claim.questions.identity, quoteOf(claim)));
    const place = kindOf(claim) === "place";
    chat.setQuickReplies(
      [
        {
          label: place ? "Yes, that's the place" : "Yes, that's them",
          primary: true,
          onClick: () => answerResolved(claim, place),
        },
        {
          label: place ? "I don't know it" : "I don't know who that is",
          onClick: () => answerUnresolved(claim, place),
        },
      ],
      { placeholder: "Or tell me who this is, in your own words…" },
    );
    chat.onSend((text) => answerIdentityText(claim, text));
  };

  const answerResolved = (claim, place) => {
    chat.addUser(place ? "Yes, that's the place." : "Yes, that's them.");
    // the identity answer is the walk's; persisting it is slice 2
    identity = { kind: "resolved", record_id: claim.assertion.subject.id };
    askDisposition(claim);
  };

  const answerUnresolved = (claim, place) => {
    chat.addUser(place ? "I don't know it." : "I don't know who that is.");
    identity = { kind: "unresolved" };
    askDisposition(claim);
  };

  const answerIdentityText = (claim, text) => {
    chat.addUser(text);
    identity = { kind: "described", description: text };
    askDisposition(claim);
  };

  const askDisposition = (claim) => {
    chat.setQuickReplies([]);
    chat.addAssistant(question(claim.questions.disposition, ""));
    chat.setQuickReplies(
      [
        { label: "Record as a fact", primary: true, onClick: () => choose(claim, "attested", "Record as a fact") },
        { label: "Record as a guess", onClick: () => askGuess(claim) },
        { label: "Leave for later", onClick: () => choose(claim, "pending", "Leave for later") },
        { label: "Delete", onClick: () => choose(claim, "delete", "Delete") },
      ],
      { placeholder: "Or tell me what you remember about them…" },
    );
    chat.onSend((text) => choose(claim, "estimated", text, text));
  };

  /** The guess's reason is the family's own words: the identity description
   *  they already gave, or what they remember now. */
  const askGuess = (claim) => {
    if (identity?.kind === "described") {
      choose(claim, "estimated", "Record as a guess", identity.description);
      return;
    }
    chat.addUser("Record as a guess");
    chat.addAssistant(`What do you remember about ${nameOf(claim)}?`);
    chat.setQuickReplies([
      {
        label: "Nothing more — leave it for later",
        onClick: () => choose(claim, "pending", "Nothing more — leave it for later"),
      },
    ]);
    chat.onSend((text) => choose(claim, "estimated", text, text));
  };

  /** The family's answer is part of the transcript: the chip they pressed,
   *  or the words they typed, shown once before the decision is sent. */
  const choose = (claim, decision, label, basisText = "") => {
    chat.addUser(label);
    decideNow(claim, decision, basisText);
  };

  const advance = () => {
    if (index >= claims.length) {
      note.textContent = waitingNote(itemOf(state, itemId, loaded));
      chat.addAssistant(closingLine(tally));
      chat.setQuickReplies([]);
      chat.onSend(() => {});
      return;
    }
    askIdentity(current());
  };

  const decideNow = async (claim, decision, basisText = "") => {
    if (busy) return;
    busy = true;
    chat.setQuickReplies([]);
    chat.setBusy(true);
    const kind = kindOf(claim);
    const entityId = claim.assertion.subject.id;
    const basis =
      decision === "estimated" ? { text: basisText, by: state.me?.name ?? "the reviewer", when: today() } : null;
    const answer = await decide(itemId, kind, entityId, decision, basis, state);
    chat.setBusy(false);
    busy = false;
    if (answer?.unauthorized) {
      main.replaceChildren(gateScreen());
      return;
    }
    if (!answer) {
      chat.addAssistant("That didn't save — the server said no. Try again?");
      chat.setQuickReplies([{ label: "Try again", onClick: () => decideNow(claim, decision, basisText) }]);
      return;
    }
    if (!answer.entity?.gone) {
      mergeRecords(state, kind === "person" ? "people" : "places", [answer.entity]);
    }
    applyDecision(state, itemId, kind, entityId, decision, answer.entity);
    tally[decision] += 1;
    note.textContent = waitingNote(itemOf(state, itemId, loaded));
    // the confirmation is the server's rendered words — shown verbatim
    chat.addAssistant(answer.message);
    index += 1;
    advance();
  };

  // the loading state, then the walk: the server answers the document once
  note.textContent = waitingNote(loaded);
  identify(itemId, state, Boolean(loaded.identified)).then((body) => {
    if (body?.unauthorized) {
      main.replaceChildren(gateScreen());
      return;
    }
    if (!body) {
      note.textContent = "The document could not be read — try again later.";
      return;
    }
    mergeAnswer(state, body);
    claims = body.claims ?? [];
    const item = itemOf(state, itemId, loaded);
    note.textContent = waitingNote(item);
    if (!claims.length) {
      const mentions = [...(item.people ?? []), ...(item.places ?? [])];
      chat.addAssistant(
        mentions.length
          ? "Every mention is settled — nothing more to identify here."
          : "The document names no people or places the archive can identify.",
      );
      return;
    }
    chat.addAssistant(
      `Let's go through the ${claims.length === 1 ? "mention" : `${claims.length} mentions`} this document makes, one at a time.`,
    );
    askIdentity(current());
  });
}
