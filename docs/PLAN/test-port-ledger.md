# The test port ledger

Every test that covers a user requirement survives the rewrite. This ledger
maps each existing suite to its new home and the increment that ports it. The
rule is `REWRITE-PLAN.md` "Test first, port first".

## Dispositions

| Disposition | Meaning |
|---|---|
| **keep** | The suite stays where it is. It is the oracle the rewrite must not break; it moves only when its package moves (E1). |
| **port** | Every scenario in the suite moves to the new home in the named increment. The old copy stays green until then. |
| **replace** | The mechanism disappears; every scenario is covered by a named new test. The old copy is deleted only when the new one passes. |

A `replace` row must name the covering test. A `port` row cannot close while a
scenario has no new home. A suite is never deleted for being inconvenient.

## The ledger

| Area | Existing suites | Disposition | Ports in | New home |
|---|---|---|---|---|
| The archive facade and the file store | `tests/test_archive.py`, `tests/test_store.py`, `tests/pipeline/test_store.py` | port | A1–A2, A4, B1–B3 (B1: the identity verbs and the live-bound identification, in `tests/live/test_identity_writes.py` and `tests/test_archive.py`; B2: the item save/delete/agreement and the item exporter, in `tests/live/test_item_writes.py`; B3a: the review sessions/transcript/decisions, in `tests/live/test_review_writes.py`; B3b: the proposed queue's propose/promote/reject and its exporter, in `tests/live/test_identity_writes.py`, `tests/live/test_compat_export.py` and `tests/test_archive.py`; B4a: the drawn row correction and its exporter, in `tests/live/test_page_writes.py` and `tests/pipeline/test_server.py`; B4b-i: the rotation and its exporter, in `tests/live/test_page_writes.py` and `tests/pipeline/test_server.py`; B4b-ii: the re-read's job state, its restart demotion and its exporter, in `tests/live/test_page_jobs.py` and `tests/test_sync.py`; B5: the memory capture's assess + draft/confirmed save walk and its exported story, in `tests/pipeline/test_server.py` and `tests/test_memory.py`; B6a-i: the adoption's batch, scans and pages, in `tests/live/test_adopt_writes.py`; B6a-ii: the classification and rotation writes and their exported file, in `tests/live/test_stage_writes.py` and `tests/pipeline/test_chain_stages.py`; B6b: the read's blob, rows and its three work files, in the same two suites; B6d: the grouping's documents, their page links and the tombstone, in `tests/live/test_document_writes.py` and `tests/pipeline/test_chain_stages.py`; B6e: the review's confirmed/rejected document and its registry export, in the same `tests/live/test_document_writes.py`; the old copies stay green) | `tests/live/`, `tests/archive/` |
| The live database | `tests/live/test_*.py` | keep (the new home; it grows into the contract suite) | A1–A2, A4–A7, C8 (`tests/live/test_lock_hold.py`), D2 (`tests/live/test_read_model.py`), D6 (`tests/live/test_remote_review.py`) | `tests/live/` |
| The domain records | `tests/test_records.py`, `tests/test_document_facts.py` | keep | E1 move | same |
| The review's claims | `tests/claims/*.py`, `tests/test_fold.py` | keep (the new home; the walk's model and evidence) | — | same |
| The CLI surface | `tests/test_cli.py`, `tests/test_cutover.py` | port (the path moves in A0; the commands port with their surfaces) | A0, A7–A8, then B1–B6 (B1: `serve --db`), B7-ii (`cutover`) | `tests/cli/` |
| The live service API | `tests/pipeline/test_server.py`, `tests/pipeline/test_answer_records.py`, `tests/pipeline/test_sync.py`, `tests/test_sync.py`, `tests/test_approval.py`, `tests/test_review_scoring.py`, `tests/pipeline/test_command_service.py`, `tests/pipeline/test_outbox_sync.py` | port | B1–B3 (the review-decide, save/delete and review-session live paths, tested in place until the move), B4, B7, D5 (the command apply seam and the sync agent), D7 (the D1 transcript mirror), the review-parity increments (the restored LAN `/api/identify/document/{item_id}` scenarios in `tests/pipeline/test_server.py`, the remote identification resource in `worker/tests/review_chat.test.ts`, the estimated outbox apply in `tests/live/test_command_apply.py`, and the remote identify walk in `app/tests/views/identify.test.js`; the restored LAN `/api/review/text` scenarios in `tests/pipeline/test_server.py`, the `review.decide` outbox apply in `tests/live/test_command_apply.py`, the remote import-review session resources in `worker/tests/review_chat.test.ts`, and the remote import walk in `app/tests/views/import.test.js`; the Python facade suites are restored in the row below while the eval-condition suites remain ported to `worker/tests/identify_engine.test.ts` and `worker/tests/review_engine.test.ts`) | `tests/app/api/` |
| The projection and publish | `tests/test_publish.py` | port | B7 | `tests/archive/` |
| The pipeline stages and the scanner | `tests/pipeline/test_adopt.py`, `tests/pipeline/test_classify.py`, `tests/pipeline/test_orient.py`, `tests/pipeline/test_chain.py`, `tests/pipeline/test_chain_stages.py`, `tests/pipeline/test_grouping.py`, `tests/pipeline/test_worker.py`, `tests/pipeline/test_reconcile_plan.py`, `tests/pipeline/test_artefacts.py`, `tests/test_scan.py` | port | B6, B8, C2 | `tests/pipeline/` (same names, DB-backed fixtures) |
| The reading, rows and document model | `tests/pipeline/test_reader.py`, `tests/pipeline/test_rows.py`, `tests/pipeline/test_ruler.py`, `tests/pipeline/test_layout.py`, `tests/pipeline/test_render.py`, `tests/pipeline/test_transcripts.py`, `tests/pipeline/test_row_texts.py`, `tests/pipeline/test_printed_stage.py`, `tests/pipeline/test_mention.py`, `tests/document/*` | keep (pure domain; no storage) | E1 move | same |
| The model client and its spikes | `tests/pipeline/test_ai_client.py`, `tests/pipeline/test_spike_vlm_contract.py`, `tests/test_vlm.py` | keep | — | same |
| The CI review-post check | `tests/pipeline/test_check_review_posted.py` | keep | — | same |
| Memory and the evals | `tests/test_memory.py`, `tests/test_eval_memory.py`, `tests/test_evals.py`, `tests/test_eval_postcard.py`, `tests/test_eval_scoring.py`, `tests/pipeline/test_eval_geometry.py`, `tests/pipeline/test_eval_crop_grid.py` | port the memory scenarios; the Worker review/identify evals live in `worker/evals/*.eval.test.ts` | B5, D7 | `tests/records/`, `tests/evals/`, `worker/evals/` |
| Auth | `tests/pipeline/test_auth.py`, `tests/pipeline/test_family.py`, `tests/pipeline/test_rate_limiter.py`, `tests/pipeline/test_service_token.py`, `tests/pipeline/test_remote_accounts.py` | port | C6, D1 | `tests/app/auth/` |
| The LAN review/identify passes | `tests/pipeline/test_identify.py`, `tests/pipeline/test_surfacing.py`, `tests/pipeline/test_document_claims.py`, `tests/pipeline/test_review.py`, `tests/test_prompt_text.py` | keep (restored from the old Python review/identify suites at `69c4ef24`, ported to the `loft.pipeline.identify`/`loft.pipeline.review` facades and exercised against the shared TS engine through the Node bridge) | — | same |
| The remote backend (Worker + D1) | `worker/tests/*.test.ts` | keep (the new home; D7 ported the deleted Python review/identify suites — `tests/test_review.py`, `tests/test_prompt_text.py`, `tests/pipeline/test_identify.py`, `tests/pipeline/test_surfacing.py`, `tests/pipeline/test_document_claims.py`, `tests/pipeline/test_eval_review.py`, `tests/test_eval_evidence.py` — into `worker/tests/review_engine.test.ts`, `identify_engine.test.ts`, `prompt_text.test.ts`, `review_eval.test.ts`; the real-model evals live in `worker/evals/*.eval.test.ts`; the Python unit suites are restored for the LAN facades over the shared engine, while the eval-condition suites remain here in `review_engine.test.ts` and `review_eval.test.ts`) | D1, D6, D7 (the one Worker review/identify engine, the D1 session log and the ported tests/evals) | `worker/tests/`, `worker/evals/` |
| Archive quality | `tests/test_2060.py`, `tests/test_completeness.py`, `tests/test_attested_edges.py`, `tests/test_content_language.py`, `tests/test_descriptions.py`, `tests/test_place_notes.py`, `tests/test_story_dates.py`, `tests/test_gedcom_document.py`, `tests/test_no_pii_in_repo.py`, `tests/test_pii_markers.py` | port | A8, C7, E3 | `tests/archive/`, `tests/verify/` |
| Boundaries and meta | `tests/test_architecture.py`, `tests/test_architecture_layers.py`, `tests/test_docs_links.py`, `tests/test_standards.py`, `tests/test_prompt_hygiene.py`, `tests/test_placeholders.py`, `tests/test_scaffold.py`, `tests/test_word_numbering.py`, `tests/test_port_ledger.py`, `tests/test_check_symlinks.py`, `tests/test_fiction.py`, `tests/test_review_architecture.py`, `tests/test_deploy_workflow.py` | keep (extend the architecture rules) | A1, E1, B1 (new: the house fiction's fictionality and integrity) | same |
| The app | `app/tests/**/*.test.js` | keep; extend for the API and the remote | D3, D6, D10 | `app/tests/` |
| The walk | `tests/test_review_serve_walk.py` | keep (the product-works check every increment) | — | same |

## The gate

- `make test` runs the old and the new suites until E2.
- An increment's PR updates the rows for the surface it moved; a `port` row
  that is still open means the increment is not done.
- E2 retires an old home only when every row for it is `port`ed or
  `replace`d with a passing covering test.
- The review at each milestone checks the ledger against the suite; a suite
  missing from the ledger is a finding.
