# The review backlog — the whole-repo review's findings

A whole-repo review (`skill://review-loop`) ran on 2026-11-14: eight read-only
passes, one per area (`loft/live` + schema, the pipeline's orchestration, the
reading/rows domain, `tools/`, `app/`, CI + evals, the docs, and the B4a
diff). Every finding it raised is now fixed or dismissed; this file records the
review and its fixes. The plan for remaining work is `WORK-PLAN.md`.

A row names the defect and where it lived. The fixes are grouped by theme, not
one PR per line.

## Fixed after the review

| Finding | PR |
|---|---|
| the five loft/pipeline/API guards: the confirmation's page names, the unknown page in an approval, the unknown batch's 404, the stroke's segments, and the two row-claim rules | #128 |
| the four app truths: only http(s) sources are links; the item map follows identification; part-checked documents count on the front door; the places map has no hardcoded route | #129 |
| the classify/orient key seam: the calls take the key, so the coverage gate needs no secret | #130 |
| the family gate: the private layer requires a family account, not any signed-in session | #131 |

## Fixed in the review's round

| Finding | PR |
|---|---|
| the gate accepted a cancelled run's guide and the incremental skip; the check run never published (config, permissions, a required check) | #117, and the live `pr-agent-config` branch |
| the review bot judged a PR against the standards in the PR's own head; the gateway token reached checkout and tag-pinned actions; main's run was cancellable; `make lucidlint` absorbed a scanner crash | #119 |
| a drawn line could crash (`_replaced` KeyError); a correction was never read back (`read_gap`); a finished pass kept its stamp | #118 |
| `save_item` was not serialized; `atomic_write` never flushed the directory | #120 |
| a transcript segment spanning rows was duplicated onto every row; a re-read deleted the drawn correction; a right-to-left stroke was a 180° line; confirm/promote lost updates; two private atomic writers | #123 |
| a page mid re-read could be approved; the review stage's redactions were lost on close; the SANE config env var was misnamed; an unknown placeholder hue raised a bare `KeyError` | #124 |
| the review prompt read a hedge as doubt about the record (the confidence eval) | #122 |
| README's committed-archive claim and the three "CI runs exactly" lists; the PRD version | #121 |
| the live store: a status-only page save no longer erases the reading/rows; a status-only batch save no longer erases the scans; `rebuild_all` and the backup are one transaction under the lock; a locked database is `Busy`, a nested change `Conflict`; the orient call gets room to think | #126 |
