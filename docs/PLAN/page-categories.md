# Page categories and document types

Status: **PROPOSED** (user's rulings 2026-11-02 and 2026-12-03). The
categorisation is a pipeline stage (`loft/document/stages.py`: `classify`, artefact
`classify.json`); this note fixes what it names and what each name implies for
reading.

## Two vocabularies

- **Page category** — what one scan is. The classifier's answer, per page.
- **Document type** — what a group of pages is: `letter`, `postcard`, `form`,
  `record`… The grouping's answer, derived from the categories of the pages it
  joined. A *postcard* is a `postcard_face` page (the picture) plus a
  `handwriting` page (the message and address); a letter is `printed` or
  `handwriting` pages; a form is `form` pages.

The category is not a status: a page's status stays its stage progress
(`new → classified → oriented → words → rows_draft → rows_pending →
rows_adjusted → transcripts_proposed`).

## The page categories

| category | what it is | reading route |
|---|---|---|
| `photograph` | a picture — snapshot, the picture side of a postcard | none; the image is the evidence |
| `printed` | printing is writing too: type, print or typescript — a letter, a page of print, a list | one direct VLM transcription, line for line |
| `handwriting` | writing in pen or pencil, however neat | the row pipeline: auto rows → the human row check → the transcription review |
| `postcard_face` | a postcard's picture side: a photograph or illustration. The message and address are on the reverse, which is `handwriting` | none; the image is the evidence |
| `form` | a page shape: printed fields and filled values (a medal card, a statement) | one structured read: labels and their values, not prose |
| `drawing` | an illustration or sketch (no maps for now) | none; captions/labels only if the page carries them |

`map` is deliberately not a category yet (user, 2026-11-02).

The category is the whole classification record — the routing decision, and
nothing else. A confidence and a per-shape medium were carried once; neither
decided anything a reader uses (user, 2026-12-03: take them out).

## What the read keeps

The document's transcription is **markdown and keeps every structure the page
has, within reason** — markdown carries horizontal text only, so an
orientation is named in a heading rather than drawn:

```markdown
## Message (rotated 90°)

Dear Mum, …

## Address (upright)

Aria Barlow
1 Riverfield Road
Mallowfield
```

A form is a markdown table (label | value), the shape the medal card already
uses. A printed page keeps its printed lines one per line. A photograph has no
text.

## What this changes in the pipeline (built 2026-11-02)

1. The classifier's answer is the six categories above; the record is the
   category alone (`loft/pipeline/page_classifier.py`, `PageClassification`).
2. The read stage is a route table keyed on the page category — none / direct /
   rows / structured (`read_route`): `process` sends printed pages to
   `printed_pages`, forms to `structured_pages`, handwriting down the row chain,
   and photographs, drawings and postcard picture sides nowhere.
   the removed OCR path (`loft/pipeline/ocr.py`, the tesseract arbiter and the density route) and the
   guess stage are gone; orientation is the vision model's own call
   (`loft/pipeline/orient.py`), and a page's text is its read's text.
3. A two-direction page (a postcard's message and address) wants per-region
   detection or the human's own lines; the reviewer's drawn lines already
   express "these words are one row", so the human path needs no new machinery.
   Not built yet.
4. Document types are derived by the grouping scorer
   (`loft/pipeline/grouping.py`): the model judges boundaries over the pages'
   readings (it never re-reads text), and the scorer weighs that against the
   physical evidence — duplex sides, paper size, page numbers. The category of
   each page feeds it (a photo page joins its document).

## Open

- How good the structured form read is (labels vs fills, tables, ticks) — a
  small trial on the medal card, whose transcription is already a table.
- Whether a two-direction page's regions are detected per orientation
  automatically or the reviewer always draws the lines first (the user's "skip
  the auto detection if it's particularly bad").
