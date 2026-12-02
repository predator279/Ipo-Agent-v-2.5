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

### Slice 2a — Golden Set Draft & User Verification
- **Goal:** Draft `eval/golden_set.json` (~40 `tuning` + ~10 `holdout`, with `page_ref`, >= 1 trap/unanswerable per IPO, tagged `status: "UNVERIFIED"`), then **pause for user verification** against RHP PDFs.
- **Req IDs:** `R-002` (`D-004`, `D-008`).
- **Files:** `eval/golden_set.json`, `tests/test_golden_set_schema.py`.
- **Tests first:** `tests/test_golden_set_schema.py` — validate counts, `holdout` split, `page_ref`, and unanswerable items.
- **Command:** `.venv\Scripts\python -m pytest tests/test_golden_set_schema.py -v`
- **Done gate:** Schema tests pass AND user marks evaluated items `status: "VERIFIED"` before Slice 2c runs.

### Slice 2b — Shared `api/retrieval.py` Extraction
- **Goal:** Extract retrieval, singletons, and QA chain from `api/function_app.py` into `api/retrieval.py` (preserving exact current dense MMR behavior) so prod and eval execute identical code.
- **Req IDs:** `R-003` (`D-008`).
- **Files:** `api/retrieval.py`, `api/function_app.py`, `tests/test_retrieval_contract.py`.
- **Tests first:** `tests/test_retrieval_contract.py` — assert `api/function_app.py` delegates `/api/chat` retrieval to `api/retrieval.py` and `RETRIEVAL_MODE=dense` returns expected top-k chunks.
- **Command:** `.venv\Scripts\python -m pytest tests/test_retrieval_contract.py -v`
- **Done gate:** `test_retrieval_contract.py` passes with zero behavior change to prod chat.

### Slice 2c — Eval Harness & RAG Baseline Run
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

## Stage 2 — Measure the 3 Levers on `exp_*`

### Slice 4 (d) — Hybrid Retrieval (`exp_hyb_`)
- **Goal:** Index dense + `Qdrant/bm25` sparse vectors (`Modifier.IDF`) into frozen `exp_hyb_*` collections, support `RETRIEVAL_MODE=dense|hybrid` (`Fusion.RRF`) in `api/retrieval.py` (handling both unnamed and named dense vectors), and run **Run 2 (`--mode hybrid`)**.
- **Req IDs:** `R-005` (`D-005`, `D-008`).
- **Files:** `chatbot_agent.py`, `api/retrieval.py`, `tests/test_hybrid_retrieval.py`, `docs/RESULTS.md`.
- **Tests first:** `tests/test_hybrid_retrieval.py` — test `RETRIEVAL_MODE=dense` (unnamed & named) vs `hybrid` (`Fusion.RRF`), sparse vector creation with `Qdrant/bm25`.
- **Command:** `.venv\Scripts\python -m pytest tests/test_hybrid_retrieval.py -v` then `.venv\Scripts\python -m eval.run_eval --mode hybrid --local`
- **Done gate:** Tests pass; `docs/RESULTS.md` logs `hybrid` delta and keep/drop decision (`>= +10 pp`, `<= +500 ms`).

### Slice 5 (e) — FlashRank Reranker & Probe Cleanup
- **Goal:** Add `ENABLE_RERANKER` flag using FlashRank `ms-marco-MiniLM-L-12-v2` + singletons in `api/retrieval.py`, remove `/diag` & `/bench` from `api/function_app.py`, and run **Run 3 (`--mode rerank`)** on `exp_hyb_*`.
- **Req IDs:** `R-006` (`D-005`, `D-008`).
- **Files:** `api/retrieval.py`, `api/function_app.py`, `tests/test_reranker.py`, `docs/RESULTS.md`.
- **Tests first:** `tests/test_reranker.py` — test singleton reuse, `ENABLE_RERANKER=true` rerank ordering, RSS < 1,500 MB, and `/diag` & `/bench` 404.
- **Command:** `.venv\Scripts\python -m pytest tests/test_reranker.py -v` then `.venv\Scripts\python -m eval.run_eval --mode rerank --local`
- **Done gate:** Tests pass, `/diag` & `/bench` removed, `docs/RESULTS.md` logs `rerank` delta and keep/drop decision (`>= +5 pp`, `< 1,500 MB` RSS, `<= +1,000 ms`).

### Slice 6 (f) — Parsing Upgrade (`DROP_TOC_FILTER` on `exp_parse_`)
- **Goal:** Add `DROP_TOC_FILTER` flag in `document_processor.py` for 100% PyMuPDF Pass 1 scan + pdfplumber Pass 2, ingest into frozen `exp_parse_*`, and run **Run 4 (`--mode full_parse`)**.
- **Req IDs:** `R-007` (`D-006`, `D-008`).
- **Files:** `document_processor.py`, `tests/test_parsing.py`, `docs/RESULTS.md`.
- **Tests first:** `tests/test_parsing.py` — test `DROP_TOC_FILTER=true` scans all pages vs `false` TOC subset on a sample multi-section PDF.
- **Command:** `.venv\Scripts\python -m pytest tests/test_parsing.py -v` then `.venv\Scripts\python -m eval.run_eval --mode full_parse --local`
- **Done gate:** Tests pass; `docs/RESULTS.md` logs `full_parse` delta and keep/drop decision (`>= -2 pp`, `< 85%` table recall triggers `R-011` Docling spike).

### Slice 7a — Hold-Out Eval
- **Goal:** Run one final evaluation pass on the ~10 `VERIFIED` `holdout` items using the winning flag combination and log in `docs/RESULTS.md`.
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
| **R-002** | ~50 items, ~10 `holdout`, `page_ref`, traps, `VERIFIED`-only gate | `tests/test_golden_set_schema.py`, `tests/test_eval_harness.py` | Slice 2a, 2c |
| **R-003** | Shared `api/retrieval.py`, baseline on `exp_base_*`, LangSmith + `--local`, `RESULTS.md` | `tests/test_retrieval_contract.py`, `tests/test_eval_harness.py` | Slice 2b, 2c |
| **R-004** | No partial cache/Supabase write, 30s timeout, `meta`, Gemini baseline | `tests/test_extraction_resilience.py` | Slice 3 (c) |
| **R-005** | `RETRIEVAL_MODE` (`dense`/`hybrid`) on `exp_hyb_*`, keep rule, `v2_` rebuild/deploy | `tests/test_hybrid_retrieval.py`, `tests/test_v2_cutover.py` | Slice 4 (d), 7b |
| **R-006** | `ENABLE_RERANKER` FlashRank + singletons, RSS < 1,500 MB, no `/diag`/`/bench`, keep rule | `tests/test_reranker.py` | Slice 5 (e) |
| **R-007** | `DROP_TOC_FILTER=true` on `exp_parse_*`, keep/Docling gate logged | `tests/test_parsing.py` | Slice 6 (f) |
| **R-008** | `--dry-run` default, junk/`*.pkl`/`exp_*` removed, `.venv` kept, `.gitignore` | `tests/test_cleanup.py` | Slice 7c |
| **R-009** | Single-pass `holdout` eval logged in `docs/RESULTS.md` | `eval/run_eval.py --mode holdout` | Slice 7a |
