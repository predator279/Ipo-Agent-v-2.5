# Build Plan (Path 1: Clean 3-Stage Flow)

## Stage 1 — Bug-Fixes, Shared Retriever & Verified Golden Set

### Slice 0 — Environment & Verification Setup — ✅ done
- **Goal:** Verify `.venv` packages, API model IDs (`gemini-3.5-flash-lite`), Qdrant Cloud collection quota (~31 collections), `pytest` runner, and record run/test/lint commands in `docs/STATE.md`.
- **Req IDs:** Cross-cutting (`D-003`, `D-005`, `D-008`).
- **Files:** `requirements.txt`, `api/requirements.txt`, `docs/STATE.md`, `tests/__init__.py`.
- **Tests first:** `tests/test_env_smoke.py` (imports `qdrant_client`, `fastembed`, `flashrank`, `pytest`, checks `QdrantClient` sparse API availability).
- **Command:** `.venv\Scripts\python -m pytest tests/test_env_smoke.py -v`
- **Done gate:** `test_env_smoke.py` passes; `gemini-3.5-flash-lite` & Qdrant quota verified; commands recorded in `docs/STATE.md`.

### Slice 1 (a) — PDF Acquisition Fix & `exp_base_` Ingest — ✅ done
- **Goal:** Isolate per-IPO folders, enforce `RHP.pdf`/`DRHP.pdf` allowlist + `BAD_PAT` blacklist, add `EXP_MODE=true` prefix guard (`exp_` required), and ingest the 5 golden-set IPOs into frozen `exp_base_*` collections.
- **Req IDs:** `R-001` (`D-002`, `D-008`).
- **Files:** `rhp_agent.py`, `chatbot_agent.py`, `tests/test_acquisition.py`.
- **Tests first:** `tests/test_acquisition.py` — test `BAD_PAT` rejection, allowlist acceptance, zip extraction to `IPO_Documents/RHP_<symbol>/`, and `EXP_MODE=true` rejecting non-`exp_` prefix.
- **Command:** `.venv\Scripts\python -m pytest tests/test_acquisition.py -v`
- **Done gate:** `test_acquisition.py` passes and 5 `exp_base_*` collections are populated in Qdrant (`points_count > 0`, prod untouched).

### Slice 2a — Golden Set Draft & User Verification — ✅ done
- **Goal:** Draft `eval/golden_set.json` (100 items: 80 `tuning` + 20 `holdout`, 20 per IPO, with `page_ref` as a list of pages, >= 1 trap/unanswerable per IPO, tagged `status: "UNVERIFIED"`), then **pause for user verification** against RHP PDFs (`D-009`, `D-010`, `D-022`).
- **Req IDs:** `R-002` (`D-004`, `D-008`).
- **Files:** `eval/golden_set.json`, `tests/test_golden_set_schema.py`.
- **Tests first:** `tests/test_golden_set_schema.py` — validate counts, `holdout` split, `page_ref`, and unanswerable items.
- **Command:** `.venv\Scripts\python -m pytest tests/test_golden_set_schema.py -v`
- **Done gate:** Schema tests pass AND user marks evaluated items `status: "VERIFIED"` before Slice 2c runs.

### Slice 2b — Shared `api/retrieval.py` Extraction — ✅ done
- **Goal:** Extract retrieval, singletons, and QA chain from `api/function_app.py` into `api/retrieval.py` (preserving exact current dense MMR behavior) so prod and eval execute identical code.
- **Req IDs:** `R-003` (`D-008`).
- **Files:** `api/retrieval.py`, `api/function_app.py`, `tests/test_retrieval_contract.py`.
- **Tests first:** `tests/test_retrieval_contract.py` — assert `api/function_app.py` delegates `/api/chat` retrieval to `api/retrieval.py` and `RETRIEVAL_MODE=dense` returns expected top-k chunks.
- **Command:** `.venv\Scripts\python -m pytest tests/test_retrieval_contract.py -v`
- **Done gate:** `test_retrieval_contract.py` passes with zero behavior change to prod chat.

### Slice 2c — Eval Harness & RAG Baseline Run — ✅ done (Run 1; `page_ref` widened per `D-022`)
- **Goal:** Build `eval/evaluators.py` & `eval/run_eval.py` (LangSmith + `--local` fallback, refuses `UNVERIFIED` items, maps modes to frozen prefixes) and run **Run 1 (`baseline`)** on `exp_base_*`.
- **Req IDs:** `R-002`, `R-003` (`D-004`, `D-008`).
- **Files:** `eval/evaluators.py`, `eval/run_eval.py`, `docs/RESULTS.md`, `tests/test_eval_harness.py`.
- **Tests first:** `tests/test_eval_harness.py` — test `UNVERIFIED` refusal, `retrieval_recall_py`, `numeric_match_py` (exact + FY/unit mismatch negative test), and `--local` fallback.
- **Command:** `.venv\Scripts\python -m pytest tests/test_eval_harness.py -v` then `.venv\Scripts\python -m eval.run_eval --mode baseline --local`
- **Done gate:** Tests pass and verified `baseline` row is logged in `docs/RESULTS.md`.

### Slice 3 (c) — Extraction Resilience & Extraction Baseline
- **Goal:** Prevent caching incomplete profiles, switch extraction primary to verified Gemini Flash-Lite, add 30s timeout + retries + diagnostic `meta`, and run extraction baseline on the 5 golden-set IPOs (`exp_base_*`).
- **Req IDs:** `R-004` (`D-003`, `D-008`).
- **Files:** `ipo_extractor.py`, `agents/tools.py`, `tests/test_extraction_resilience.py`, `docs/RESULTS.md`.
- **Tests first:** `tests/test_extraction_resilience.py` — mock 402/timeout on `financial_summary` and assert no write to `ipo_analysis_cache/` or Supabase + `meta.llm_error` set; mock success and assert cache write + `meta` counts.
- **Command:** `.venv\Scripts\python -m pytest tests/test_extraction_resilience.py -v`
- **Done gate:** Tests pass, 5/5 golden-set IPOs pass extraction keep rule (`meta.llm_error == null`), and `extraction_baseline` row is logged in `docs/RESULTS.md`.

---

## Stage 2 — Measure the Levers on `exp_*`, One Change at a Time

**Execution order (`D-020`):** parsing was fixed before retrieval, so the measured chain is Run 1 baseline → Slice 6 (f) Run 4 → Slice 6g Run 5 → Slice 6h → Slice 6i → Slice 6j Run 6 → Slice 6k (step 1 only, Run 7 skipped, `D-033`) → Slice 4 (d) Run 2 → Slice 5 (e) Run 3 (hybrid top 12) → Slice 5c Run 8 (query rewrite). Parsing is finished before retrieval (`D-024`, `D-025`); every later slice builds on the final parsed chunks.

**Keep/drop metric (`D-023`):** every keep/drop rule below is read on `manual_judge` overall (scorable items, errored items excluded from both sides of the delta); `retrieval_recall@8` is a diagnostic; `unanswerable` must stay at 1.000.

### Slice 4 (d) — Hybrid Retrieval (`exp_hyb_`) — ✅ done (Run 2/2b, hybrid kept, +15.1 pp)
- **Goal:** Index dense + `Qdrant/bm25` sparse vectors (`Modifier.IDF`) into frozen `exp_hyb_*` collections built from the final parsed chunks of Slice 6k (`parsed_chunks_cache_exp_hdr/`, the `exp_hdr_*` set) (`D-020`, `D-033`), support `RETRIEVAL_MODE=dense|hybrid` (`Fusion.RRF`) in `api/retrieval.py` (handling both unnamed and named dense vectors), and run **Run 2 (`--mode hybrid`)**. Includes the deferred `fastembed==0.9.1` bump with dense-parity and RSS checks (see `docs/STATE.md`).
- **Req IDs:** `R-005` (`D-005`, `D-008`).
- **Files:** `chatbot_agent.py`, `api/retrieval.py`, `tests/test_hybrid_retrieval.py`, `docs/RESULTS.md`.
- **Tests first:** `tests/test_hybrid_retrieval.py` — test `RETRIEVAL_MODE=dense` (unnamed & named) vs `hybrid` (`Fusion.RRF`), sparse vector creation with `Qdrant/bm25`.
- **Command:** `.venv\Scripts\python -m pytest tests/test_hybrid_retrieval.py -v` then `.venv\Scripts\python -m eval.run_eval --mode hybrid --local`
- **Done gate:** Tests pass; `docs/RESULTS.md` logs `hybrid` delta vs the Run 6/6b average (`D-029`; no `manual_judge` run exists on `exp_hdr_*`, `D-033`) plus D-027 step 2 vs `exp_hdr_*`, and keep/drop decision (`>= +10 pp` `manual_judge`, `<= +500 ms`).

### Slice 5 (e) — Reranker Trial, Probe Cleanup & Hybrid Top 12 ✅
- **Goal:** Try FlashRank `ms-marco-MiniLM-L-12-v2` behind `ENABLE_RERANKER`, remove `/diag` & `/bench` from `api/function_app.py`, then run **Run 3 (`--mode hybrid12`)**: hybrid RRF top 12 on `exp_hyb_*` (`D-037`).
- **Req IDs:** `R-006`, `R-012` (`D-005`, `D-008`, `D-035`, `D-037`).
- **Files:** `api/retrieval.py`, `api/function_app.py`, `eval/evaluators.py`, `eval/run_eval.py`, `eval/step2_3way.py`, `tests/test_reranker.py`, `tests/test_hybrid_retrieval.py`, `tests/test_eval_harness.py`, `docs/RESULTS.md`.
- **5a — ✅ done:** reranker built and dropped (latency over budget, `D-037`), probes removed, all candidates screened at step 2 (reranker variants, MMR, top-k).
- **5b — `RETRIEVAL_TOP_K` + Run 3:** tests first (`RETRIEVAL_TOP_K` sets the hybrid limit, invalid refused, dense unchanged, `hybrid12` mode), then Run 3/3b with manual judging.
- **Command:** `.venv\Scripts\python -m pytest tests/test_reranker.py tests/test_hybrid_retrieval.py tests/test_eval_harness.py -v` then `.venv\Scripts\python -m eval.run_eval --mode hybrid12 --local --no-judge`
- **Done gate:** Tests pass, `/diag` & `/bench` removed, `docs/RESULTS.md` logs the reranker drop and the `hybrid12` delta with keep/drop (`>= +5 pp` `manual_judge`, `<= +1,000 ms` p95, `unanswerable` 1.000).
- **Diversity step (`D-034`):** screened in 5a, not added (classic MMR hurts hybrid; rank-aware MMR +1/+2 at most, `D-037`).

### Slice 5c — Retrieval Query Rewrite (Run 8) ✅
- **Goal:** `QUERY_REWRITE` (drop own IPO name, expand `FYxx`) for the retrieval query only; run **Run 8 (`--mode rewrite`)** on `exp_hyb_*`, top 12.
- **Req IDs:** `R-013` (`D-038`).
- **Files:** `api/retrieval.py`, `eval/evaluators.py`, `eval/run_eval.py`, `tests/test_query_rewrite.py`, `tests/test_eval_harness.py`, `docs/RESULTS.md`.
- **Tests first**, then a step 2 re-screen with the general rule (no answer model), then Run 8 / 8b with manual judging.
- **Command:** `.venv\Scripts\python -m pytest tests/test_query_rewrite.py tests/test_eval_harness.py -v` then `.venv\Scripts\python -m eval.run_eval --mode rewrite --local --no-judge`
- **Done gate:** tests pass; `docs/RESULTS.md` logs the step 2 screen, the Run 8 delta and keep/drop (`>= +5 pp`, `<= +1,000 ms` p95, `unanswerable` 1.000).

### Slice 5d — Reranker on today's path (Run 9) ✅ kept, default on (D-042)
- **Goal:** re-enable FlashRank on hybrid + `QUERY_REWRITE`, pool 24 -> top 12, rewritten query, length-sorted batches of 4 (`D-042`); run **Run 9 / 9b (`--mode rerank12`)** on `exp_hyb_*` against Run 8/8b.
- **Req IDs:** `R-006` (`D-005`, `D-036`, `D-037`, `D-040`, `D-042`).
- **Files:** `api/retrieval.py`, `eval/evaluators.py`, `eval/run_eval.py`, `tests/test_reranker.py`, `tests/test_eval_harness.py`, `docs/RESULTS.md`.
- **5d-1 (no answer model):** tests first, then batching + `rerank12` mode, then a no-LLM RSS and rerank-latency check.
- **5d-2 (needs the user's OK and a token estimate, ~560k input tokens for the pair):** Run 9/9b, manual judging (Claude drafts, user checks).
- **Command:** `.venv\Scripts\python -m pytest tests/test_reranker.py tests/test_eval_harness.py -v` then `.venv\Scripts\python -m eval.run_eval --mode rerank12 --local --no-judge`
- **Done gate (keep rule, `D-042`):** tests pass; `manual_judge` >= +3 pp vs the Run 8/8b average (>= 73.4/80, D-029 reading), retrieval-only p95 rerank cost <= +1,000 ms (end-to-end p95 reported), `unanswerable` 1.000, peak RSS < 1,500 MB.

### Slice 6 (f) — Parsing Upgrade (`DROP_TOC_FILTER` on `exp_parse_`) — ✅ done (Run 4; flag superseded by `D-019`)
- **Goal:** Add `DROP_TOC_FILTER` flag in `document_processor.py` for 100% PyMuPDF Pass 1 scan + pdfplumber Pass 2, ingest into frozen `exp_parse_*`, and run **Run 4 (`--mode full_parse`)**.
- **Req IDs:** `R-007` (`D-006`, `D-008`).
- **Files:** `document_processor.py`, `tests/test_parsing.py`, `docs/RESULTS.md`.
- **Tests first:** `tests/test_parsing.py` — test `DROP_TOC_FILTER=true` scans all pages vs `false` TOC subset on a sample multi-section PDF.
- **Command:** `.venv\Scripts\python -m pytest tests/test_parsing.py -v` then `.venv\Scripts\python -m eval.run_eval --mode full_parse --local`
- **Done gate:** Tests pass; `docs/RESULTS.md` logs `full_parse` delta and keep/drop decision (`>= -2 pp`, `< 85%` table recall triggers `R-011` Docling spike).

### Slice 6g — Table-Structure Chunking (`exp_tbl_`) — ✅ done (Run 5)
- **Goal:** Render tables as self-contained chunks (markdown when ≤ 8 columns and one chunk, else one `Row label — Column: value (unit)` line per cell), fix the `_repair_table` header-pollution defect, ingest into frozen `exp_tbl_*` (`DROP_TOC_FILTER=true`, per-variant `parsed_chunks_cache_exp_tbl/`), and run **Run 5 (`--mode table_parse`)**.
- **Req IDs:** `R-007` (`D-014`, `D-015`, `D-016`, `D-017`, `D-018`).
- **Files:** `document_processor.py`, `eval/evaluators.py`, `tests/test_parsing.py`, `docs/RESULTS.md`.
- **Tests first:** `tests/test_parsing.py` — table parts repeat the header and never cut a row, long-form keeps row label/column/unit, merged figures are never folded into the header, merged data rows unroll into logical rows.
- **Command:** `.venv\Scripts\python -m pytest tests/test_parsing.py -v` then `.venv\Scripts\python -m eval.run_eval --mode table_parse --local --no-judge`
- **Done gate:** Tests pass; header-pollution audit logged; `docs/RESULTS.md` logs `table_parse` delta and keep/drop decision (`>= -2 pp` `manual_judge`). Result: +3.9 pp vs Run 4 → kept.

### Slice 6h — Remove the TOC Path Permanently — ✅ done
- **Goal:** Delete TOC-based page selection and the `DROP_TOC_FILTER` flag from `document_processor.py`, so every page is always parsed and chunked (`D-019`). No re-ingest: the `exp_tbl_*` collections were already built with every page.
- **Req IDs:** `R-007` (`D-019`).
- **Files:** `document_processor.py`, `tests/test_parsing.py`.
- **Tests first:** `tests/test_parsing.py` — a sample multi-section PDF is fully scanned with no env var set; the `DROP_TOC_FILTER` tests are replaced, not left skipped.
- **Command:** `.venv\Scripts\python -m pytest -v`
- **Done gate:** Full suite passes; no reference to `DROP_TOC_FILTER` or TOC page selection remains in the ingest path.

### Slice 6i — Evaluator Fixes & Manual-Judge Storage — ✅ done
- **Goal:** Fix the three `numeric_match_py` defects (percentage tolerance, year context inside an answer, "Nil" answers) and make every run artifact carry per-item `manual_judge` plus a `manual_judge_*` aggregate (`D-021`).
- **Req IDs:** `R-002` (`D-021`, `D-023`).
- **Files:** `eval/evaluators.py`, `eval/run_eval.py`, `tests/test_eval_harness.py`.
- **Tests first:** `tests/test_eval_harness.py` — `13.42%` vs `13.33%` is a miss, an answer that pairs the expected figure with the wrong year is a miss, `"₹0 (Nil)"` matches a `Nil` reference, and the run payload has `manual_judge` fields.
- **Command:** `.venv\Scripts\python -m pytest tests/test_eval_harness.py -v`
- **Done gate:** Tests pass; the fixed evaluator is re-scored on the Run 5 artifact and its numeric score is compared with the manual 14/48 in `docs/RESULTS.md`.

### Slice 6j — Ingest Fixes, Page Standard & Three-Step Check
- **Goal:** (1) Make every table page reach pdfplumber (`D-024`, `D-025`): replace `_page_likely_has_table` with "aligned rows >= 3 OR drawn lines >= 10", stop `_is_skip_page` from dropping pages that hold tables (e.g. HGS p119), and fix the `_repair_table` IndexError, logging per-page errors instead of swallowing them. Same table engine (pdfplumber lines) and Slice 6g rendering. (2) Page standard (`D-026`): strip the printed page-number line from page text at ingest, make the internal `last_page` counter 1-based, label every chunk the model sees `[TEXT — page N]` / `[TABLE — page N]` and tell it to cite only those labels. (3) Three-step check (`D-027`) for numeric golden items: indexed and readable → retrieved (figure in a retrieved chunk) → answered, plus citation accuracy. Ingest into a new frozen `exp_*` prefix and run **Run 6**. Note: (1)+(2) change answers together in Run 6 (user choice, 2026-12-08); steps 1–2 of the check run without the LLM, so the parsing effect is still measured on its own.
- **Req IDs:** `R-007` (`D-024`, `D-025`, `D-026`), `R-002`/`R-003` (`D-026`, `D-027`).
- **Files:** `document_processor.py`, `api/retrieval.py` (document prompt + citation rule), `eval/evaluators.py` (new mode/prefix, figure-in-chunk check, citation accuracy), `eval/run_eval.py` (store retrieved chunk text/ids, report the three steps), new `eval/check_index.py` (step 1, collection scan), `tests/test_parsing.py`, `tests/test_retrieval_contract.py`, `tests/test_eval_harness.py`, `docs/RESULTS.md`.
- **Tests first:**
  - `tests/test_parsing.py` — the new check accepts a one-value-per-line KPI page (e.g. BLS p147/p405 text) and a ruled page, and rejects plain prose; a skip-classified page that holds a table is still table-parsed; `_repair_table` on the BLS p407 / CRYSTALCP p467 shapes no longer raises; a per-page extraction error is logged, not silently dropped; a bare printed page-number line is stripped while figures stay; every chunk's `page` equals its PDF index + 1 (PyMuPDF counts pages from 0, so the cover is page 0 in code; PDF viewers and people count from 1, so we add 1 when saving: code page 0 is saved as page 1).
  - `tests/test_retrieval_contract.py` — each document reaches the model with a `[TEXT — page N]` / `[TABLE — page N]` label taken from metadata; the QA prompt tells the model to cite only those labels.
  - `tests/test_eval_harness.py` — figure-in-chunk detection (with the 6i percent/rounding rules), the readable check (row label + year beside the figure), citation accuracy, and the run payload carrying retrieved chunk text plus the three step totals.
- **Command:** `.venv\Scripts\python -m pytest -v`, then `.venv\Scripts\python -m eval.check_index --prefix <new prefix>` (step 1), then `.venv\Scripts\python -m eval.run_eval --mode <new mode> --local --no-judge`
- **Done gate:** Tests pass; the page check's recall on `spikes/table_gt/` labels is logged; the 17 Run 5 misread items are re-checked (target: all correctly labelled, minimum 14 of 17); steps 1–3 and citation accuracy logged for Run 5 (where computable) and Run 6; Run 6 keep/drop on `manual_judge` (`>= -2 pp` vs Run 5) logged in `docs/RESULTS.md`, with verdicts stored in the artifact via `eval/apply_manual_judge.py`.
- **Status:** done 2026-12-08 — Run 6/6b kept (D-029); step 1 readable 24→41/51, citations 46%→100%, manual_judge −2.05 pp avg (tie within noise). See RESULTS.md.

### Slice 6k — Small Parsing Fixes (`D-031`)
- **Goal:** Fix the cheap, clear parsing causes left after Run 6: (1) year headers that pdfplumber puts one grid column away from their figures (values stored as `colN`, ~13% of table chunks; HGSINDIALT-05/-06), (2) the money unit stamped on % and per-share values. The 18 table pages the page check skips were inspected: all are boxed prose with no figures, so no change. Re-ingest into a new frozen prefix (`exp_hdr_`, `D-032`) and measure on `D-027` step 1; run **Run 7** only if step 1 changes. The full borderless extractor (hand labels, pdfplumber text strategy vs docling) is parked in SPEC Later.
- **Req IDs:** `R-007` (`D-017`, `D-025`, `D-031`).
- **Files:** `document_processor.py`, `tests/test_parsing.py`, `eval/evaluators.py` (new mode/prefix), `docs/RESULTS.md`.
- **Tests first:** `tests/test_parsing.py` — fixtures from the real HGS p28/p63 rows: each figure gets its year header, not `colN`; % and per-share values carry no money unit; ruled tables keep the Slice 6g/6j behaviour.
- **Command:** `.venv\Scripts\python -m pytest tests/test_parsing.py -v` then `.venv\Scripts\python -m eval.check_index --prefix exp_hdr_`
- **Done gate:** Tests pass; `colN` chunk count and step 1 readable logged before/after; Run 7 keep/drop on `manual_judge` (`D-023`/`D-029`) logged only if step 1 changed.

### Slice 7-pre — Golden page_ref Audit
- **Goal:** Check every golden item's expected answer and `page_ref` against the RHP table that actually answers the question, not pages found by searching for the number (`D-039`). Wrong items are fixed, listed and re-scored in the manual verdicts.
- **Files:** `eval/golden_set.json`, `docs/RESULTS.md`, `docs/DECISIONS.md`.
- **Done gate:** every item checked; fixes listed with the page that answers the question; affected runs re-scored.

### Slice 7-eval-a — Own RAG Metrics (`D-043`, `D-044`, `D-045`)
- **Goal:** Score saved run files offline with hit rate@k, MRR, citation accuracy (from `page_ref`, 0 tokens) and LLM-judged context recall, context precision and faithfulness (~240 judge calls per run). Baseline = Run 9b. Diagnostic only; `manual_judge` stays the keep/drop metric.
- **Req IDs:** `R-014`.
- **Files:** `eval/rag_metrics.py` (new), `tests/test_rag_metrics.py` (new), `docs/RESULTS.md`.
- **Tests first:** see SPEC test list for R-014; fake judge, no real LLM calls.
- **Command:** `.venv\Scripts\python -m pytest tests/test_rag_metrics.py -v` then `.venv\Scripts\python -m eval.rag_metrics --run eval/runs/rerank12-20261209T234644.json`
- **Done gate:** tests pass; Run 9b scored; baseline row (overall + per group, judge agreement with `manual_judge`) in `docs/RESULTS.md`; 15-20 verdicts dumped for the spot-check.

### Slice 7-eval-b — RAGAS Report (`D-043`, `D-044`, `D-048`, `D-049`, `D-050`) — ✅ done (2026-12-12)
- **Goal:** Add `ragas` (version checked on PyPI and pinned, with your OK before install) and run Faithfulness, ContextRecall, ContextPrecision on the Run 9b file with the Gemini judge; side-by-side table with 7-eval-a; Claude spot-checks 15-20 judge verdicts.
- **Req IDs:** `R-015`.
- **Files:** `eval/ragas_report.py` (new), `tests/test_ragas_report.py` (new), `requirements-ragas.txt` (D-048), `docs/RESULTS.md`.
- **Command:** `.venv\Scripts\python -m pytest tests/test_ragas_report.py -v` then `.venv-ragas\Scripts\python -m eval.ragas_report --run eval/runs/rerank12-20261209T234644.json` (ragas only in `.venv-ragas`, D-048)
- **Done gate:** tests pass; RAGAS row and side-by-side table with spot-check agreement in `docs/RESULTS.md`.

### Slice 7a — Hold-Out Eval — ✅ done (2026-12-12, D-052)
- **Goal:** Run one final evaluation pass on the 20 `VERIFIED` `holdout` items using the winning flag combination and log in `docs/RESULTS.md`.
- **Before running:** `holdout` mode still maps to `exp_base_` + dense; move it to the winning setup (`exp_hyb_`, hybrid, top 12, `QUERY_REWRITE` on) and show the change first.
- **Req IDs:** `R-009` (`D-004`).
- **Files:** `docs/RESULTS.md`.
- **Command:** `.venv\Scripts\python -m eval.run_eval --mode holdout --local`
- **Done gate:** `holdout` row appended to `docs/RESULTS.md`.

---

## Stage 3 — One Clean `v2_` Prod Rebuild, Deploy & Cleanup

### Slice 7b — `v2_` Prod Rebuild, Deploy & Flag Promotion
- **Goal:** Re-acquire clean RHPs for all active prod IPOs in `ipo_cache_registry` (currently 10), re-index from scratch into `v2_*` (leaving legacy collections untouched), re-extract broken `ipo_profiles`, deploy `api/` via `deploy-backend.yml`, smoke-test `v2_*`, and promote Azure App Settings (`COLLECTION_PREFIX="v2_"` + winning flags) & `nightly_precache.yml` (with instant rollback ready).
- **Req IDs:** `R-005` (`D-005`, `D-008`).
- **Files:** `scripts/reindex_v2.py`, `.github/workflows/nightly_precache.yml`, `tests/test_v2_cutover.py`.
- **Tests first:** `tests/test_v2_cutover.py` — verify `v2_` collection naming, non-destructive re-index (legacy collections untouched), and smoke query helper.
- **Command:** `.venv\Scripts\python -m pytest tests/test_v2_cutover.py -v`
- **Done gate:** Every active prod IPO's `v2_*` collection verified (`points_count > 0`), `api/` deployed, prod smoke test green, rollback verified.

**Split (approved 2026-12-12):**
- **7b-1 — code, no prod effect — ✅ done (2026-12-12):** `api/retrieval.py` reads `COLLECTION_PREFIX` per call (it ignored it before, so the App Setting switch would not have worked) and gains `health_info()`; `api/function_app.py` adds `GET /api/health`; `scripts/reindex_v2.py` (dry run by default, `--apply` indexes registry IPOs into `v2_*` hybrid, never deletes, skips filled collections, verifies points); `chatbot_agent.collection_candidates()` so nightly eviction also deletes `v2_` names; `api/requirements.txt` pinned. Tests: `tests/test_v2_cutover.py`.
- **7b-2 — build `v2_` in Qdrant (prod cannot see it yet):** read-only Qdrant capacity check, `reindex_v2.py --apply` for the 10 registry IPOs, local smoke questions against `v2_*`.
- **7b-3 — production, each command with the user's OK:** merge `rag-rebuild` into `main` (deploys with old settings), smoke `/chat` + `/health`, switch App Settings (`COLLECTION_PREFIX=v2_`, `RETRIEVAL_MODE=hybrid`) and the nightly workflow (`COLLECTION_PREFIX=v2_`, `INDEX_MODE=hybrid`) together, measure reranker latency and cold start on Azure, test rollback once.
- Re-extracting broken `ipo_profiles` moves out of 7b to its own small slice after 7b-3 (profile pipeline, R-004).

### Slice R-017 — NSE-First Offer Fields (`D-057`, `D-058`) — ✅ done (2026-12-13)
- **Goal:** Offer fields come from NSE where NSE gives them, then the RHP, then one Tavily + small-LLM gap-fill; each field's source is recorded; the nightly keeps NSE fields fresh.
- **Req IDs:** `R-017` (`D-057`, `D-058`).
- **R-017a — extractor, no prod effect:** new `nse_offer.py` (parse `ipo-detail` + past-issues row; `EQ` then `SME`); `ipo_extractor.py` offer stage merges NSE > RHP > web, drops the always-on Tavily, adds `exchange` to the offer prompt, runs the gap-fill only for empty fields, writes `basic_info.issue_price` and top-level `offer_sources`. Fixtures in `tests/fixtures/nse/` (trimmed to the needed fields). Tests: `tests/test_nse_offer.py`, `tests/test_offer_merge.py`. Before/after: offer stage on the 5 golden IPOs (about 5-10 small LLM calls), filled fields per source in `docs/RESULTS.md`, no Supabase writes.
- **R-017b — prod code, runs only with the user's OK:** `scripts/nightly_precache.py` replaces `_inject_metrics` with the NSE-only refresh (Current/Upcoming every night, once on the move to Past); `api/function_app.py` drops the dead live NSE merge (pushing to `main` redeploys the API). Test: `tests/test_nightly_nse_refresh.py`. No Supabase run here (that is R-016b).
- **Command:** `.venv\Scripts\python -m pytest tests/test_nse_offer.py tests/test_offer_merge.py -v`, then the full suite.
- **Done gate:** new tests and the full suite pass; before/after table in `docs/RESULTS.md`.

### Slice R-016b — Re-Extract the Older Profiles (`D-053`..`D-060`) — ✅ done (2026-12-13, D-061)
- **Goal:** Re-extract the Past profiles saved before R-016a/R-017 with today's extractor (shared hybrid on `v2_`, D-055/D-056 queries, NSE-first offer fields with `offer_sources`, `GEMINI_API_KEY2`), keeping their stored sentiment.
- **Req IDs:** `R-016`, `R-017` (`D-053`..`D-060`).
- **Files:** `scripts/reextract_profiles.py` (replaces the outdated `scripts/reextract_active_ipos.py`), `ipo_extractor.py` (`run_sentiment`, `use_cache` options, defaults unchanged), `tests/test_reextract_profiles.py`.
- **Flow:** select registry IPOs whose profile has no `offer_sources`; dry run (default) lists symbol, `v2_` collection and points, 0 writes, 0 LLM calls; `--extract` writes previews to `scratch/reextract/` plus an old-vs-new summary, no Supabase; `--save --ipo <name>` / `--save --all` writes reviewed previews to Supabase, only with the user's OK.
- **Tests first:** selection by missing `offer_sources`; dry run 0 writes / 0 LLM calls; `symbol` and `v2_` collection passed; sentiment kept and `analyze_sentiment` never called; cache skipped; only `--save` writes.
- **Cost:** about 60-70 Gemini calls on key 2, up to 10 Tavily searches, no Groq.
- **Done gate:** new tests and the full suite pass; previews reviewed and saved with the user's OK; every profile has `offer_sources`; before/after table in `docs/RESULTS.md`.

### Slice R-018 — Risk-Stage Fix (`D-061`, `D-062`) — ✅ done (2026-12-13)
- **Goal:** The risk stage finds a useful share of an RHP's 70-100 risk factors (>= 10 risks across >= 4 categories), then all profiles get a risk-only re-run.
- **Req IDs:** `R-018` (`D-061`, `D-062`).
- **Steps:** (1) no-LLM coverage check `eval/risk_coverage.py` on the 5 golden IPOs: sets (a) legacy dense + today's query, (b) `v2_` hybrid + today's query, (c) `v2_` hybrid + short queries at k=8; results in `docs/RESULTS.md`, user picks the set. (2) tests first, then `RISK_QUERIES` in `ipo_extractor.py` and `--stage risks` in `scripts/reextract_profiles.py`. (3) LLM check on the 5 golden IPOs (5 calls, key 2). (4) preview the risk-only re-run for all profiles (16 calls, key 2), user reviews, then save.
- **Tests first:** `tests/test_risk_coverage.py`, `tests/test_reextract_profiles.py` (see SPEC).
- **Cost:** about 21 Gemini calls on key 2; no Tavily, no Groq.
- **Done gate:** new tests and the full suite pass; coverage and LLM-check rows in `docs/RESULTS.md`; previews reviewed and saved with the user's OK.

### Slice R-019 — Strengths-Stage Fix (`D-063`) — ✅ done (2026-12-13)
- **Goal:** The strengths stage reaches the RHP's "Our Strengths" section on every IPO (today 1 of 5 golden IPOs), then all profiles get a strengths-only re-run.
- **Req IDs:** `R-019` (`D-063`).
- **Steps:** (1) extend the no-LLM coverage check `eval/risk_coverage.py` with the strengths section on the 5 golden IPOs: sets (b) `v2_` hybrid + today's query at k=6, (c) `v2_` hybrid + short queries at k=8; results in `docs/RESULTS.md`, user picks the set. (2) tests first, then `STRENGTH_QUERIES` in `ipo_extractor.py` and `--stage strengths` in `scripts/reextract_profiles.py`. (3) LLM check on the 5 golden IPOs (5 calls, key 2). (4) preview the strengths-only re-run for all profiles (16 calls, key 2), user reviews, then save.
- **Tests first:** `tests/test_risk_coverage.py`, `tests/test_reextract_profiles.py` (see SPEC).
- **Cost:** about 21 Gemini calls on key 2; no Tavily, no Groq. Nightly per new IPO: still 1 strengths LLM call, 3-4 Qdrant searches instead of 1.
- **Done gate:** new tests and the full suite pass; coverage and LLM-check rows in `docs/RESULTS.md`; previews reviewed and saved with the user's OK.

### Slice R-020a — Profile Gap Report (`D-065`) — ✅ done (2026-12-19)
- **Goal:** A no-LLM map of every empty profile field and its cause, run by hand and at the end of each nightly.
- **Req IDs:** `R-020` (`D-065`).
- **Steps:** (1) tests first. (2) `eval/profile_gaps.py`: reads Supabase `ipo_profiles` (local cache fallback), lists empty fields, labels each empty financial figure `in_rhp_not_extracted` / `not_in_rhp` / `expected_empty` by searching the parsed RHP chunks. (3) run on all profiles, map in `docs/RESULTS.md`. (4) call it at the end of `scripts/nightly_precache.py` (report only).
- **Tests first:** `tests/test_profile_gaps.py` (see SPEC).
- **Cost:** 0 LLM calls.
- **Done gate:** new tests and the full suite pass; gap map row in `docs/RESULTS.md`.

### Slice R-020b — Financials-Stage Fix (`D-065`) — ✅ done (2026-12-19, D-067..D-069)
- **Goal:** The financials stage finds revenue, EBITDA, PAT and CFO wherever the RHP has them, then all profiles get a financials-only re-run.
- **Req IDs:** `R-020` (`D-065`).
- **Steps:** (1) extend `eval/extraction_field_recall.py` on the 5 golden IPOs + 8 gap profiles: today's queries vs new short queries vs new queries + same-page table siblings; results in `docs/RESULTS.md`, user picks the set. (2) tests first, then `FINANCIAL_QUERIES` and sibling expansion in `ipo_extractor.py`, `--stage financials` in `scripts/reextract_profiles.py`. (3) LLM check on the 5 golden IPOs (5 calls, key 2). (4) preview the financials re-run for all profiles (about 23 calls, key 2), user reviews, then save. (5) re-run the gap report.
- **Tests first:** `tests/test_reextract_profiles.py`, `tests/test_extraction_retrieval.py` (see SPEC).
- **Cost:** about 28 Gemini calls on key 2; no Tavily, no Groq. Context per financials call grows (estimate +20-40%, measured in step 1).
- **Done gate:** new tests and the full suite pass; check rows in `docs/RESULTS.md`; previews reviewed and saved with the user's OK; gap report shows no `in_rhp_not_extracted` revenue or PAT.

### Slice 7c — Dry-Run & Cleanup
- **Goal:** Build `scripts/cleanup_local.py` (default `--dry-run`), preview deletions, and with user OK run `--apply` to remove `BAD_PAT` junk, stale `*.pkl`, `exp_*` collections, and (after `v2_` prod is verified healthy) legacy unprefixed collections; verify `.gitignore` and `.venv`.
- **Req IDs:** `R-008` (`D-007`, `D-008`).
- **Files:** `scripts/cleanup_local.py`, `.gitignore`, `tests/test_cleanup.py`.
- **Tests first:** `tests/test_cleanup.py` — assert `--dry-run` makes 0 deletions; assert `.gitignore` covers `.env`, `*.pkl`, `IPO_Documents/`; assert `.venv` exists and no `BAD_PAT` junk or stale `*.pkl` remain after `--apply`.
- **Command:** `.venv\Scripts\python scripts/cleanup_local.py` (dry-run), then with user OK `--apply`, then `.venv\Scripts\python -m pytest -v`
- **Done gate:** Cleanup verified and full `pytest` suite green.

## Traceability Table
| Req ID | Acceptance Criteria | Test File | Slice |
|---|---|---|---|
| **R-001** | `BAD_PAT` rejected, `RHP_<symbol>/` isolated, `EXP_MODE` guard, 5 `exp_base_*` | `tests/test_acquisition.py` | Slice 1 (a) |
| **R-002** | 100 items (80 `tuning` / 20 `holdout`), `page_ref` list (1-based PDF pages), traps, `VERIFIED`-only gate, fixed evaluators + stored `manual_judge`, three-step check + citation accuracy | `tests/test_golden_set_schema.py`, `tests/test_eval_harness.py` | Slice 2a, 2c, 6i, 6j |
| **R-003** | Shared `api/retrieval.py`, baseline on `exp_base_*`, LangSmith + `--local`, `RESULTS.md` | `tests/test_retrieval_contract.py`, `tests/test_eval_harness.py` | Slice 2b, 2c |
| **R-004** | No partial cache/Supabase write, 30s timeout, `meta`, Gemini baseline | `tests/test_extraction_resilience.py` | Slice 3 (c) |
| **R-005** | `RETRIEVAL_MODE` (`dense`/`hybrid`) on `exp_hyb_*`, keep rule, `v2_` rebuild/deploy | `tests/test_hybrid_retrieval.py`, `tests/test_v2_cutover.py` | Slice 4 (d), 7b |
| **R-006** | `ENABLE_RERANKER` FlashRank + singletons (first trial dropped, `D-037`; re-trial `D-042`), RSS < 1,500 MB, no `/diag`/`/bench` | `tests/test_reranker.py`, `tests/test_eval_harness.py` | Slice 5 (e), 5d |
| **R-012** | `RETRIEVAL_TOP_K` hybrid limit, `hybrid12` Run 3, keep rule | `tests/test_hybrid_retrieval.py`, `tests/test_eval_harness.py` | Slice 5 (e) |
| **R-013** | `QUERY_REWRITE` (own name dropped, `FYxx` expanded, retrieval query only), `rewrite` Run 8, keep rule | `tests/test_query_rewrite.py`, `tests/test_eval_harness.py` | Slice 5c |
| **R-007** | All pages parsed (TOC path removed), table-structure chunks on `exp_tbl_*`, every table page reaches the table engine, borderless tables extracted, keep/Docling gate logged | `tests/test_parsing.py` | Slice 6 (f), 6g, 6h, 6j, 6k |
| **R-008** | `--dry-run` default, junk/`*.pkl`/`exp_*` removed, `.venv` kept, `.gitignore` | `tests/test_cleanup.py` | Slice 7c |
| **R-009** | Single-pass `holdout` eval logged in `docs/RESULTS.md` | `eval/run_eval.py --mode holdout` | Slice 7a |
| **R-014** | Offline own RAG metrics (hit rate, MRR, citation accuracy, judged context recall/precision, faithfulness), Run 9b baseline | `tests/test_rag_metrics.py` | Slice 7-eval-a |
| **R-015** | RAGAS report side by side with R-014, spot-check agreement | `tests/test_ragas_report.py` | Slice 7-eval-b |
| **R-017** | NSE > RHP > web offer fields, `offer_sources`, one gap-fill call, nightly NSE-only refresh | `tests/test_nse_offer.py`, `tests/test_offer_merge.py`, `tests/test_nightly_nse_refresh.py` | Slice R-017 |
| **R-018** | Short risk queries chosen by no-LLM coverage, >= 10 risks / >= 4 categories, risk-only re-run | `tests/test_risk_coverage.py`, `tests/test_reextract_profiles.py` | Slice R-018 |
| **R-019** | Short strengths queries chosen by no-LLM coverage (5/5 IPOs reach "Our Strengths"), >= 4 strengths, strengths-only re-run | `tests/test_risk_coverage.py`, `tests/test_reextract_profiles.py` | Slice R-019 |
| **R-020** | No-LLM gap report with causes; financials queries + same-page table siblings (revenue in context 13/13), financials-only re-run | `tests/test_profile_gaps.py`, `tests/test_reextract_profiles.py`, `tests/test_extraction_retrieval.py` | Slices R-020a, R-020b |
