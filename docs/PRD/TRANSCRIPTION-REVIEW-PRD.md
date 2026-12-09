# Transcription Validation — Feature PRD (the review surface)

- **Status:** draft for agreement
- **Epic:** 6.11.3 Transcription Validation (Notion)
- **Inputs:** `research/OCR Correction UX & Tools Guide.pdf`; the capture pipeline's requirements `MULTI-DOC-IMPORT-PRD.md` R7/R10/R12/R13/R14; the sync contract (`docs/TECHSPEC/04-live-system.md` §17.5)
- **Requirements only.** How the screen is built — the viewer, the alignment, the confidence signals, the layout — is the TECHSPEC's job, and the new tech (bounding-box alignment, per-word confidence) is **spiked before the spec** to see what the pipeline can produce. This PRD says what the reviewer experiences, not what the UI is made of.

## 1. Purpose

The family's reviewer corrects and accepts the machine's transcription drafts
in a screen built for that work. The pipeline produces a genuine draft the
reviewer fixes word-by-word — never OCR garbage they would re-type from
scratch (MULTI-DOC-IMPORT-PRD.md R10, acceptance criterion 7). This PRD
defines the review experience on the cheap always-on front end (R14): the
reviewer knows what they're reading, fixes what is wrong without ambiguity,
moves through the work quickly — and never sacrifices accuracy for speed.
Only what they confirm ever reaches the archive (R7).

The reviewer is a family member, not a technologist. The work must be
obvious: what to check, what is doubtful, what happened before.

## 2. Requirements

### The kinds of writing

Every line of writing is exactly one of four kinds. The kind is a judgement of
what the writing is for, never of where it sits.

| Kind | What it is |
|---|---|
| **body** | The letter's running text. |
| **interjection** | Writing meant to be read inside the body at a specific word, wherever it sits on the page. |
| **marginalia** | Writing in the margin that is not an interjection. |
| **note** | Writing conceptually disconnected from the body that is neither in the margin nor an interjection — a heading, a date, an address block. |

Intent comes first: an interjection is an interjection wherever it is drawn,
including in the margin. Only writing that is not an interjection can be
marginalia or a note. The reviewer sees each line's kind and can change it. A
rule or flourish is not writing and carries no kind.

### The interjection's point

An interjection is read at a point in the body: the gap after a specific word
of a specific line. The pipeline proposes the point from the page's own
evidence — a caret, an arrow, the writing's position — wherever it can, and
leaves it unset when it cannot. The reviewer confirms the proposal, moves it to
the right gap, or reclassifies the line as body, marginalia or note. The point
is shown on the page: a caret at the gap and a thin arrow from the interjection's
own writing to it. Confirming the point is the reviewer's act; there is no
separate confirmation of the assembled text. A page is never confirmed with an
interjection whose point is unset presented as settled (VR21).

**VR1 — The reviewer never hunts.** Every word of the proposed
transcription is tied to the place on the page it came from, visibly and
unambiguously. When the reviewer reads a word, they see where it is on the
page; when they look at the page, they know which words it produced.
Finding the right part of the image or of the proposed text is never a
struggle. (What makes this possible — line/region alignment — is a
pipeline capability to be spiked; the requirement is the reviewer's
experience, not the mechanism.)

**VR2 — Fixing is precise and effortless.** The reviewer changes exactly
what is wrong — a word, a line, a passage — and nothing else. There is
never ambiguity about what a correction will change, and what is already
right is never re-typed.

**VR3 — Fast and fluid, never at accuracy's expense.** The review feels
simple and quick; the work flows without friction. But speed is never
bought by making it easier to miss a mistake — a design that lets the
reviewer skim past a wrong word is a failure. The drafts exist to be
corrected; the surface makes correcting the natural, easy act.

**VR4 — What needs checking is visible.** The reviewer can tell where the
machine was unsure without re-reading everything — their attention is
guided to the doubtful places. (The confidence signal is a pipeline
capability to be spiked; the requirement is that the reviewer's effort
goes where it's needed.)

**VR5 — Confirmation is the only gate.** Each document is confirmed,
corrected-then-confirmed, or rejected — nothing else. The confirmed text
is the document's words; a rejection is recorded and nothing is silently
dropped. Only confirmed text reaches the archive (R7; the confirmations
contract, `docs/TECHSPEC/04-live-system.md` §17.5).

**VR6 — The grouping is part of the review.** The reviewer sees which
pages make up each document and confirms the grouping with the text
(R13) — a multi-page letter is one review unit, and a wrong grouping can
be corrected.

**VR7 — Varied layouts survive the review.** Marginal notes, corner text
boxes, and filled-in forms appear in the transcription in their place —
the review never loses the layout content the pipeline transcribed (R12;
sharpened into VR19).

**VR8 — The review works from the always-on home.** The reviewer can
review the machine's drafts from the family home's always-on device, and
their work is never lost — even if the connection goes down. The
reviewer's tablet is the primary surface — **landscape is the natural
reviewing posture** (the page and its words side by side, per the
product's tablet-first platform, PRD §1). The same review works on a
phone: the handwriting is big enough to read and the words are usable on
the smaller screen (user).

**VR9 — The work is bounded and resumable.** The reviewer can see what
remains in a batch, leave partway, and come back without re-reading what
they already handled. Progress is visible.

**VR10 — Reorientation is the reviewer's act, immediate and reliable.**
The pipeline sets a page's initial rotation; from then on a page's
orientation changes only because the reviewer changed it — never on its own,
even after a reload or a return visit. When the reviewer does change it: (i)
the page shows the corrected way round instantly and stays that way on every
look thereafter, whatever else is happening — what the reviewer set is what
they see, and it never reverts; and (ii) the corrected transcription reliably
arrives, and when it arrives late it updates the text, never the orientation
the reviewer set (user requirement).

**VR11 — The review proceeds page by page, in any order, at the reviewer's
pace.** Each page is finished on its own; a document is finished only when
every one of its pages is finished. The reviewer moves through the pile in
whatever order suits them — leaving a page or a document and coming back
later — and the reviewer never loses their place or confuses their
progress. The reviewer moves at their own speed: nothing in the app ever
slows them down or asks for more than they choose to do (user
requirement: power readers blast through without the app
getting in their way).

**VR12 — Fully reviewed work leaves the pending pile.** A document whose
pages are all finished is done: it disappears from the list of work still
to be reviewed (user requirement).

**VR13 — Completed work is visibly marked, so nothing is redone.** Lines
and pages the reviewer has already handled stay clearly marked; returning
to the batch shows exactly what remains, so no finished work is re-checked
(user requirement).

**VR14 — Every page arrives fully processed by the pipeline.** For every
page, the pipeline identifies the text, produces its bounding boxes, and
provisionally transcribes it. The pipeline cannot know what it failed
to see. Where it knows its output is unacceptably wrong it refuses
the page (VR23); where it cannot know, no failure fires — the miss
surfaces through the reviewer, who may supply what is missing (VR20),
the miss recorded and feeding the loop (VR23) (user requirement).

**VR15 — Text in any direction is captured.** A page whose text runs in
more than one direction — a postcard with a rotated message — still has
every word identified, boxed, and provisionally transcribed: nothing is
missed because of its orientation (user requirement).

**VR16 — The app runs lightly on this laptop.** The review app and the
processing pipeline keep their memory use steady no matter how long they
run or how much they process, leave a CPU core free for other work, and
the heavy analysis tools load only while a piece of work is being
processed and free themselves afterwards (user requirement).

**VR17 — The reviewer can look at the document in any order and never
lose their place.** Checking the machine's transcription means going
back and forth between the words on the page and the machine's reading
of them. The reviewer needs to look at any part of the document closely,
find the corresponding word in the transcription, and return to where
they were reading without searching. The reviewer never gets stuck in a
correction — they can always keep or abandon a change. The reviewer can
mark a word as verified and change their mind later (user requirement,
walkthrough finding).

**VR18 — Rotated text can be read upright for validation.** The reviewer
validates a segment's transcription by reading it, so a segment the
pipeline captured in a rotated direction (VR15) can be shown in its
correct orientation — turned upright for reading — without losing its
place on the page and without changing the page's own orientation (user
requirement). (What makes this possible — each segment's
orientation stored as data, the fidelity ruling — is pipeline capability;
the requirement is the reviewer's experience.)

**VR19 — Segments are faithful, and a box shows what it claims.** The
transcription decomposes the page into segments — each a logically
consecutive run of writing (a line, several lines of one paragraph, a
margin annotation, an interjection) — each carrying its own text, box,
and orientation. A segment never mixes writing whose positions are
meaningful and different — a paragraph and the sign-off after it, a
body line and a margin note caught up in its box. A box's purpose is
to show the reviewer exactly what text they are being asked to
validate and where it sits on the page; several lines of one paragraph
may share a box when the engine produces it that way. An interjection is
a relationship — *this line is read at this word of that line* — never
merged into the target's text, never flattened into reading order. The
transcription reconstructs into a table where every
segment sits at its original position and orientation — anything the
table loses, the transcription has destroyed (user ruling;
the fidelity ruling; sharpens VR7).

**VR20 — The reviewer can correct the structure.** When the pipeline's
proposed segmentation or relationships are wrong, the reviewer fixes
them as directly as words: split a segment (dividing its text between
the pieces), merge segments, extract wrongly-caught text into its own
segment, add a segment the pipeline missed by drawing its extent on
the page, attach or detach an interjection, and place or move its point.
No structural act is irrevocable, and restructuring a segment the
reviewer had validated un-validates its pieces honestly. A structural
edit never silently destroys what the pipeline knew about a segment —
its grouping and classification evidence survives the edit or is
visibly cleared, never lost without a trace (user ruling;
extends VR2, VR17, AC30).

**VR21 — An interjection's point is never disguised.** An interjection's
point is visibly one of proposed (never treated as validated), unset,
or confirmed. Correcting a target's words never silently moves or
drops the point; restructuring a target visibly relocates any point it
contained. A page is never confirmed with an unset point presented as
settled — the surface says so plainly and offers to place it or
reclassify the line (L5 ruling; the AC14 plainness
pattern).

**VR22 — Human work supersedes the machine.** Once the reviewer has
validated a segment's text or its structure, no pipeline re-run, new
model, or rescue pass overwrites it; machine reads fill only segments
the reviewer has not touched (L12 ruling).

**VR23 — Problem detection is the gate; the reviewer fixes a few,
never many.** The pipeline detects every problem it can with its own
boxes and transcriptions — units merged that don't belong together,
text missed, boxes on the wrong ink, doubtful reads — and shows what
it found; nothing is papered over. The gate exists to drive the
process: a page reaches review only when its structure is nearly
completely correct, so the reviewer's structural work is a couple of
fixes, never a rebuild — a page of wrong lines bearing no resemblance
to the writing is a pipeline failure, never a review surface.
Detection is never complete — the pipeline cannot flag what it
cannot see — so a page with nothing flagged is never presented as
problem-free: the reviewer's own reading is part of the gate, and
anything they find, flagged or not, is fixed with the VR20 tools;
what the reviewer supplies where the machine saw nothing is recorded
as a miss and feeds the same loop (user ruling; sharpens
L9).

**VR24 — The reviewer always knows what they are checking.** At every
moment the reviewer can see what part of the document a segment is and
whether it is body, an interjection, marginalia or a note — and where
the pipeline doesn't know, it says so rather than guessing silently
(user).

**VR25 — Every act is legible and reversible.** The reviewer can
always see what the action they just took changed, and undo and redo
their actions at will. No sequence of actions can produce a state they
cannot get back from, and no action destroys work they have done:
deletions are recoverable, and restructured text returns to
unconfirmed rather than being discarded (user; extends
VR17, AC30).

## 3. Acceptance criteria

1. A reviewer opening a batch knows at a glance what each document is and
   how many pages it spans.
2. Reading any word of the proposed text, the reviewer can see where it is
   on the page without searching; looking at the page, they know which
   words it produced (VR1).
3. Correcting a word changes that word and nothing else; the confirmed
   text is exactly what the reviewer reviewed (VR2, VR5).
4. The review moves without waiting, hunting, or ambiguity — and the
   reviewer's speed never comes from skipping a check (VR3).
5. The doubtful places in the text are visible without a full re-read
   (VR4).
6. Confirming a document publishes its text; rejecting records the
   rejection; the archive contains nothing unconfirmed (VR5, R7).
7. A three-page letter reviews as one document whose pages the reviewer
   sees and confirms; a wrong grouping can be corrected (VR6, R13).
8. A page with a marginal note or a corner text box shows that content in
   its place, and the reviewer can correct it without losing it (VR7,
   R12).
9. The whole flow works on the always-on home; a failed sync loses nothing
   confirmed (VR8, R14).
10. Leaving a batch and returning resumes where the reviewer stopped,
    with progress visible (VR9).
11. Turning a page shows it the corrected way round immediately, and it
    stays that way on every subsequent visit, whatever else is happening
    (VR10).
12. The corrected transcription for a reoriented page reliably arrives;
    when it arrives late it updates the text, never the orientation
    (VR10).
13. A page's orientation changes only because the reviewer changed it —
    never on its own, even after a reload or a return visit (VR10).
14. When the corrected transcription can't arrive, the surface says so
    plainly — it never implies the text is fine, and never blames a change
    the reviewer didn't make (VR10, VR8).
15. A fast reader can move through the batch at full speed, with nothing
    in the app making them do extra steps (VR11).
16. Finishing a page moves the reviewer on; a page or document they left
    unfinished is exactly where they left it when they return, in any
    order (VR11, VR9).
17. A document whose pages are all finished is no longer listed as pending
    work (VR12).
18. Lines and pages already handled are visibly marked on return, so none
    are redone (VR13).
19. Leaving and returning restores the exact document and page the
    reviewer was on, with their handled work marked (VR9, VR13).
20. The transcription presents the text in a coherent order that feels
    sensible — lines from the same block of writing (a paragraph, a
    callout box, a marginal note) are kept together, and lines from
    different blocks are not mixed even if they happen to be at the
    same height on the page. The page initially shows the way the
    pipeline determined is right-way-up — the printed writing upright
    (VR15, user).
21. A two-sided item such as a postcard is one document — its picture side
    the first page, its text side the second — identified by the pipeline,
    never corrected by hand (VR6, VR14).
22. The review app's memory use stays flat however long it runs and
    whatever it processes — it never grows with use (VR16).
23. While the pipeline processes a batch, the rest of the laptop keeps
    running smoothly: a core stays free, and the heavy analysis tools
    release their memory when their stage is done (VR16).
24. The reviewer can look at a different part of the document without
    losing their place in the transcription (VR17).
25. The reviewer can tell whether a line has been checked and can change
    their mind (VR17, walkthrough finding).
26. The reviewer can work through the document in whatever order makes
    sense to them (VR17, user).
27. The reviewer can review and confirm the later parts of a document
    even when the earlier parts are not checked (VR17, user).
28. The reviewer can mark a document complete even when some lines are
    not checked (VR17, user).
29. The reviewer can move to the next document without confirming the
    current one (VR17, user).
30. No action is irrevocable — the reviewer can change their mind,
    including bringing a rejected document back from the bin (VR17, user).
31. A segment captured in a rotated direction can be viewed upright for
    validation while staying in its place on the page; the page's own
    orientation is untouched by the view (VR18, user).
32. For every segment the reviewer sees the exact ink its box claims
    while reading its text — several lines sharing one box never leave
    the reviewer validating a jumble blind (VR19, VR1).
33. The reviewer can split and merge segments; the text divides or
    joins with the boxes, and the result reviews like any segment
    (VR20).
34. Text caught in the wrong box — a margin note inside a body line's
    box — can be extracted into its own segment at its own position
    and attached as an interjection at a point (VR20).
35. An interjection's point is visibly proposed, unset, or confirmed; the
    reviewer places unset points and confirms or moves proposed ones
    (VR21).
36. Correcting or restructuring a target never silently moves or drops
    an interjection's point inside it — the point's relocation is visible
    (VR21).
37. A page with an unset interjection point never confirms silently — the
    surface names it and offers to place it or reclassify the line
    (VR21).
38. A pipeline re-run leaves reviewer-validated text and structure
    untouched (VR22).
39. Restructuring a previously validated segment returns its pieces to
    unvalidated — what was ticked is never silently claimed as still
    valid (VR20, VR5).
40. The pipeline's problem list for a page is visible to the reviewer
    — every detected problem, of every kind (VR23).
41. A page whose structure is grossly wrong never presents itself as
    reviewable — the problems are the pipeline's to fix first (VR23).
42. A problem that slips through is visible as a problem and fixable
    with the structural tools (VR23, VR20).
43. The reviewer can always tell what part of the document they are
    checking and whether it is body, an interjection, marginalia or a
    note; the pipeline's not-knowing is visible, never a silent guess
    (VR24).
44. After any action, the surface shows what it changed — the
    affected segments are identifiable and the act is undoable
    (VR25).
45. Undo and redo are always available for the reviewer's actions on
    a page (VR25).
46. Nothing the reviewer has done is lost by a later action: deleted
    material is recoverable, and text unconfirmed by a restructure is
    recoverable with it (VR25).

## 4. Non-goals

- Producing the alignment (bounding-box) data or the per-word confidence
  signal — pipeline-side capabilities, to be **spiked** for feasibility
  before the TECHSPEC; their absence must not block the review
  experience (VR1/VR4 stand as requirements).
- The visual mechanics (viewer layout, highlight interactions, cue
  styling) — the TECHSPEC + UX wireframe's job, in service of VR1–VR4.
- The import identification review (to/from, people, places, dates) —
  `IMPORT-PRD.md`.
- The ingest review conversation — `INGEST-PRD.md`.
- Correction on the capture backend itself — the reviewer's home is the
  always-on front end (R14).
