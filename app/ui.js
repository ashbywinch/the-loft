import { identityElement } from "./identity.js";
import { assetUrl, isImageAsset, typeLabel } from "./data.js";
import { dateLabel } from "./date.js";
import { decadeBands } from "./connections.js";
import { goBack } from "./router.js";

/**
 * UI primitives — small DOM helpers and shared components.
 * Scrapbook-warm, not archival-clean (PRD §10): rounded cards, warm paper tones.
 */

const SVG_TAGS = new Set(["svg", "g", "path", "circle", "text", "line", "rect", "polyline", "title"]);

export function el(tag, attrs = {}, children = []) {
  const isSvgAnchor = tag === "svg:a";
  const node = isSvgAnchor
    ? document.createElementNS("http://www.w3.org/2000/svg", "a")
    : SVG_TAGS.has(tag)
      ? document.createElementNS("http://www.w3.org/2000/svg", tag)
      : document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.setAttribute("class", value);
    else if (key === "onclick") node.addEventListener("click", value);
    else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2), value);
    } else if (key === "checked" || key === "disabled" || key === "selected") {
      // boolean form attrs are properties — setAttribute("checked", "false")
      // would leave a truthy attribute and render a checked box
      node[key] = Boolean(value);
    } else if (value !== null && value !== undefined) {
      node.setAttribute(key, String(value));
    }
  }
  for (const child of Array.isArray(children) ? children : [children]) {
    if (child === null || child === undefined) continue;
    node.append(child instanceof Node ? child : document.createTextNode(child));
  }
  return node;
}

export function esc(text) {
  const div = document.createElement("div");
  div.textContent = String(text);
  return div.innerHTML;
}

export function header(title, state = null, back = false) {
  // The title + the identity; a back arrow when the page is a drilled-in
  // detail (item, import session, person, place, theme, story). Per the
  // research (PRD §8): the arrow names its
  // destination when the back goes UP on a deep link ("← Family Tree"),
  // and stays a plain "←" when it undoes the previous action (the
  // destination is wherever the user came from, which they know).
  const bar = el("header", { class: "topbar" }, []);
  if (back) {
    bar.append(
      el(
        "button",
        { class: "topbar-back", onclick: () => goBack(), "aria-label": "Back" },
        back === true ? "←" : `← ${back}`,
      ),
    );
  }
  bar.append(el("h1", { class: "topbar-title" }, title));
  if (state) bar.append(identityElement(state));
  return bar;
}

export function continuityBanner(state = null) {
  // The nightly job's view: a banner only when the last verified export is
  // older than the threshold (1 missed night). A missing marker means the
  // archive has never been backed up, which is louder, not quieter.
  const continuity = state?.continuity;
  if (!continuity) return null;
  const missed = continuity.missed_nights;
  const threshold = continuity.threshold_nights ?? 1;
  const never = missed === null || missed === undefined;
  if (!never && missed < threshold) return null;
  const last = continuity.last_verified_export_at;
  const text =
    never || !last
      ? "The archive has not been backed up yet. Run the nightly job and check its result."
      : `The archive's last verified backup was ${missed} night${missed === 1 ? "" : "s"} ago (${last.slice(0, 10)}). Check the nightly job.`;
  return el("div", { class: "continuity-banner", role: "status" }, text);
}

export function chip(text, href = null) {
  // A real anchor when it has an href: focusable, keyboard-activatable,
  // exposed to screen readers (WCAG AA) — a plain span otherwise.
  if (href) return el("a", { class: "chip", href }, text);
  return el("span", { class: "chip" }, text);
}

export function sectionTitle(text) {
  return el("h2", { class: "section-title" }, text);
}

export function itemCard(item, subtitle = null) {
  // the card's thumbnail is a page image; a PDF-only item has none
  const first = (item.assets ?? []).find((asset) => isImageAsset(asset.file));
  // a told memory is stamped as such — its events date and its telling date
  // both appear, so it never reads as a scanned document (user)
  const told =
    item.type === "story" && item.recorded
      ? ` · told ${dateLabel({ date: item.recorded, date_precision: "exact" })}`
      : "";
  return el("a", { class: "card item-card", href: `#/item/${item.id}` }, [
    first
      ? el("div", { class: "card-thumb" }, [
          el("img", { src: assetUrl(item.id, first.file), alt: first.caption ?? item.title, loading: "lazy" }),
        ])
      : null,
    el("div", { class: "card-body" }, [
      el("div", { class: "card-title" }, item.title),
      el(
        "div",
        { class: "card-meta" },
        `${dateLabel(item)} · ${typeLabel(item.type)}${told}${subtitle ? ` · ${subtitle}` : ""}`,
      ),
      // the description is what tells a letter apart from the rest of its
      // correspondence — it renders on the cards, truncated, and in full on
      // the item page
      item.description ? el("p", { class: "card-desc" }, item.description) : null,
    ]),
  ]);
}

export function emptyState(text) {
  return el("div", { class: "empty" }, text);
}

/** Items grouped into decade bands, capped at 8 cards per band, with a
 *  "see all on the timeline" path. The scale story: no raw walls of cards. */
export function decadeList(items, moreHref) {
  const bands = decadeBands(items);
  return el(
    "div",
    { class: "decades" },
    bands.map((band) => {
      const visible = band.items.slice(0, 8);
      const rest = band.items.length - visible.length;
      const more =
        rest > 0 ? el("a", { class: "band-more", href: moreHref }, `+${rest} more — see all on the timeline`) : null;
      return el("details", { class: "year", open: bands.length === 1 ? true : undefined }, [
        el("summary", { class: "year-summary" }, [
          el("span", { class: "year-number" }, `${band.decade}s`),
          el("span", { class: "year-count" }, `${band.items.length} item${band.items.length === 1 ? "" : "s"}`),
        ]),
        el("div", { class: "year-items" }, [...visible.map((item) => itemCard(item)), more]),
      ]);
    }),
  );
}
