/**
 * The reorientation intents an older build stored — delivered once, at boot.
 *
 * The rows screen posts a rotation when the reviewer asks for one; the
 * transcript surface never rotates a page. A build before that stored each
 * owed intent under `loft-review-orientations` and delivered it on the next
 * batch open, and it left spent `loft-review-rotates` entries behind. Both
 * stores are read here and nowhere else: an owed rotation is posted once, its
 * entry is deleted, and the key goes when nothing is owed. A delivery that
 * fails keeps its entry for the next boot.
 */

import { withCsrf } from "./csrf.js";

const ORIENT_KEY = "loft-review-orientations";
const OBSOLETE_KEYS = ["loft-review-rotates"];

function storedIntents() {
  try {
    const stored = JSON.parse(localStorage.getItem(ORIENT_KEY) || "{}");
    return stored && typeof stored === "object" ? stored : {};
  } catch (error) {
    console.error("orientation migration: the stored intents are unreadable", error);
    return {};
  }
}

function forget(intents) {
  try {
    if (Object.keys(intents).length) localStorage.setItem(ORIENT_KEY, JSON.stringify(intents));
    else localStorage.removeItem(ORIENT_KEY);
  } catch (error) {
    console.error("orientation migration: the drained intents could not be saved", error);
  }
}

/**
 * Post every owed rotation and drop it; `fetchImpl` is the transport (a test
 * passes a fake). Returns how many intents were delivered.
 */
export async function migrateOwedRotations(fetchImpl = (...args) => fetch(...args)) {
  for (const key of OBSOLETE_KEYS) {
    try {
      localStorage.removeItem(key);
    } catch (error) {
      console.error(`orientation migration: could not remove ${key}`, error);
    }
  }
  const intents = storedIntents();
  let delivered = 0;
  for (const [key, intent] of Object.entries(intents)) {
    const owed = intent && intent.desired != null && intent.desired !== intent.acked;
    const separator = key.indexOf("|");
    if (!owed || separator < 0) {
      delete intents[key]; // nothing owed, or a record no page can be named from
      continue;
    }
    const batchId = key.slice(0, separator);
    const page = key.slice(separator + 1);
    try {
      const res = await fetchImpl(
        `/api/sync/batch/${encodeURIComponent(batchId)}/page/${encodeURIComponent(page)}/rotate`,
        withCsrf({
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ quarters: intent.desired }),
        }),
      );
      if (!res.ok) throw new Error(`rotate rejected (${res.status})`);
      delete intents[key];
      delivered += 1;
    } catch (error) {
      console.error(
        `orientation migration: ${batchId}/${page} was not delivered — it stays owed for the next boot`,
        error,
      );
    }
  }
  forget(intents);
  return delivered;
}
