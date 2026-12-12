# UI Pattern Library — tokens and components

- **Status:** guidelines. The one way to style the app: components
  reference semantic tokens only, and new UI goes through the classes below —
  a new component style requires updating this library (the design-system
  counterpart of the archive library, docs/CHAT-UX.md, docs/PRD/MEMORIES.md).
- **Research basis:** primitive → semantic → component tokens; every
  hard-coded value in component CSS is a gap; a pattern library is the
  enforcement point for a vanilla app.

## Tokens (`:root` in styles.css)

Semantic tokens only — components never hard-code values:

| Token | Meaning |
|---|---|
| `--bg`, `--card`, `--paper` | surfaces: page / raised / inset-input |
| `--ink`, `--muted` | text: primary / secondary |
| `--line` | borders and dividers |
| `--accent`, `--accent-soft` | the action colour and its wash |
| `--on-accent` | text on the accent fill (never raw `#fff`) |
| `--mark` | the selected interjection phrase's mark |
| `--shadow` | the one elevation |
| `--r-sm/md/lg/xl` | radii — components pick one, never a literal |
| `--control-h` | the 44px touch-target height |
| `--gap-sm/gap/gap-lg` | the spacing scale |

## Components

| Class | Use | Notes |
|---|---|---|
| `.btn` | any button | 44px target, pill, quiet (card bg) |
| `.btn-primary` | the one action that ends/advances the flow | accent fill, `--on-accent` text; with `.btn` |
| `.btn-danger` | a destructive action (abandon a draft) — two taps: ask, then confirm | muted red fill; with `.btn` |
| `.btn:disabled` | while busy | dimmed, cursor default |
| `.field` | inputs, selects, textareas | inset paper surface |
| `.field-textarea` | multi-line fields | with `.field` |
| `.field-sm` | compact fields (inline rows) | with `.field`, width auto |
| `.chip` | small label/link pills | existing |
| `.bubble` / `.bubble-user` / `.bubble-ai` | chat messages | user right (accent wash), assistant left (paper); the header line `.bubble-who` is separate from the body |
| `.card`, `.item-card` | content cards | existing |
| `.memories-note` | the tap's feedback card | accent-bordered, deliberately distinct |
| `.link-toggle` | keep/remove toggles in the review | labelled checkbox, obvious state |

## Rules

1. **Components reference tokens only.** A literal colour, radius, or spacing
   in a component rule is a gap — use the token.
2. **Never invent a parallel button/input/bubble style.** If `.btn` /
   `.field` / `.bubble` don't fit, extend them here — that is the mechanism
   that keeps the app consistent (user).
3. **The primary action stands out.** The flow-ending action is
   `.btn-primary`; supporting actions are quiet `.btn`.
4. **Touch targets ≥ 44px**; contrast on the beige palette; respect
   `prefers-reduced-motion`.
5. **Chat surfaces go through `app/chat.js`** (docs/CHAT-UX.md) — the
   components are the styling layer under it.

## Added components (all in styles.css)

- `.period` / `.period-summary` — the timeline's count-sized periods: the
  range (serif, accent), the theme hook (italic serif), the entry count
  (muted, right). The spine reads newest-first both between and within
  periods.
- `.event-card` — a derived life event on the spine ("Harper Pryce · born"):
  card language, serif name + muted verb, links to the person.
- `.card-desc` — the distinguishing description on a card: muted, two-line
  clamp with ellipsis; full text is the item page's lede.
- `.clarification` / `.clarifications` — the fragment/reflection note on the
  pages they attest: paper card, accent left rule, teller in card-meta —
  never a story card.
- `.tree-more` / `.tree-back` — the tree's clues: muted "+N more" for family
  beyond the view; the accent-pill "leads back to you" on the path card.
- `.map-ring` (+ `.map-ring-wide`) — the uncertainty ring for imprecise
  places: translucent fill, soft stroke, sized by precision tier; a pin is
  only ever drawn for a point that IS the place.
- `.rv-lt--target` / `.rv-caret` — the transcript's move mode: the reading
  text itself is the target, and a thin blinking `--mark` caret marks the
  insertion point, as in any text editor (Word's move-text command); a tap
  anywhere in a line lands on the nearest word gap, and a tap after the last
  word is the end of the line — no word buttons, no end-of-line control. A
  single-pointer alternative to dragging (WCAG 2.5.7), paused under
  `prefers-reduced-motion`. The selected phrase is `.rv-int--sel`, outlined
  in `--mark`.
- `.rv-pane` — the review surface's bottom pane: one region per kind of fact,
  one message at a time, `data-state` (`default` / `row` / `move`) deciding
  which show. `.rv-ctx` (the selected row: excerpt, kinds, its placement
  sentence and act), `.rv-move` (caret mode's bar: the phrase, one
  instruction, Cancel — it replaces the rest of the pane), `.rv-facts` (the
  last page's labelled Title/Date strip and the waiting-pages line),
  `.rv-gate` (what blocks the confirm, each phrase with its own Place button;
  a 3px `--accent` left rule marks it), `.rv-foot` (status, escapes, the one
  primary). One primary per state, always the far right of the footer.
- `.rv-ok` — the review row's 44px verify checkbox: the row's own text is
  the label and the accessible name carries it, so the word is not repeated
  beside every line; the tick and the row's dimmed state are the state.
- `.rv-rows` / `.rv-tints` / `.rv-tint path` — the row review's page-only
  surface (`#/rows/…`): the pipeline's tint records painted as SVG paths
  (fill and opacity from the record), one page and one primary control in
  `.rv-rowbar`. The reviewer's lines are `.rv-stroke` scoped to `.rv-rows`
  (the pipeline's stroke yellow, 11 screen px, multiply) — a highlighter over
  the paper, never one of the row tints. There is no toolbar, no row number
  and no mode on this screen (docs/PLAN/row-review-ux.md).
