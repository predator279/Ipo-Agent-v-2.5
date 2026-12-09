# Spec

## 1. Goal & Users
- **Goal:** Fix systemic RHP acquisition, extraction caching, and RAG table/numeric retrieval failures, and establish a reproducible evaluation harness (`docs/RESULTS.md`) to measure every change against a verified baseline using a clean 3-stage flow (bug-fixes & verified golden set -> measure 3 retrieval/parsing levers on `exp_*` -> one clean `v2_` prod rebuild & deploy).
- **Users:**
  1. Retail/IPO web users of `ipo.supreme.codes` (viewing 45 extracted parameters and querying SOU AI).
  2. Project owner/developer (running ingestion, evaluation, and retrieval experiments).
- **Non-Goals:** Frontend UI redesign; replacing `BAAI/bge-small-en-v1.5` embeddings; high-concurrency infrastructure scaling; blind Docling migration without eval proof.

## 2. Requirements
| ID | Description | Tag | Decision |
|---|---|---|---|
| **R-001** | PDF acquisition isolates each IPO in `IPO_Documents/RHP_<symbol>/`, accepts only `RHP.pdf`/`DRHP.pdf` (including zip extraction), and rejects `BAD_PAT` (`gid`, `corrigendum`, `addendum`, `annexure`, `notice`, `errata`). Ingest 5 golden-set IPOs into frozen `exp_base_*` collections with `EXP_MODE=true` guard blocking non-`exp_` writes. | Must | D-002, D-008 |
| **R-002** | `eval/golden_set.json` holds ~100 items across 5 IPOs (20 per IPO: 16 tuning + 4 hold-out, so ~80 tuning and ~20 hold-out): numeric/table, qualitative, and unanswerable/trap questions. Candidate values include RHP `page_ref` (one or more 1-based PDF page numbers), are tagged `UNVERIFIED` until user-verified, and all eval runs refuse `UNVERIFIED` items. | Must | D-004, D-008 |
| **R-003** | Shared `api/retrieval.py` serves both `api/function_app.py` and `eval/run_eval.py`. Eval harness runs RAG/Chat **baseline** on `exp_base_*` before retrieval/parsing changes, supports LangSmith Offline Experiments **or** `--local` fallback, computes `retrieval_recall_py`, `numeric_match_py`, and 1-call LLM-judge, and logs `(metric, before, after, latency, memory)` in `docs/RESULTS.md`. | Must | D-004, D-008 |
| **R-004** | Extraction resilience: never cache/upsert incomplete profiles when mandatory sections (`financial_summary`, `basic_info`) fail; use verified Gemini Flash-Lite primary; 30s timeout + retries; record diagnostic `meta` (`financial_chunks_found`, `tables_found`, `llm_error`). Run extraction baseline on the 5 golden-set IPOs after LLM routing fix. **Keep rule:** 0 partial cache writes on mocked 402/timeout and 5/5 golden-set IPOs complete mandatory sections with `meta.llm_error == null`. | Must | D-003, D-008 |
| **R-005** | Hybrid retrieval in `api/retrieval.py`: Qdrant dense (`BAAI/bge-small-en-v1.5`) + sparse (`Qdrant/bm25`, `Fusion.RRF`, `Modifier.IDF`) behind `RETRIEVAL_MODE` flag (`dense` handles both legacy unnamed and `exp_*` named dense vectors). Test on frozen `exp_hyb_*` collections. **Keep rule (D-023, D-029):** `manual_judge` overall improves by >= +10 pp over the Run 6/6b average (items scorable in every run), with p95 latency delta <= +500 ms; `unanswerable` stays 1.000; `retrieval_recall@8` and D-027 step 2 are diagnostics. Hybrid returns plain top-k after `Fusion.RRF`, with no MMR (D-034). In Slice 7b, rebuild ~16 prod IPOs into `v2_*`, deploy `api/`, smoke-test, and promote flags with instant rollback. | Must | D-005, D-008 |
| **R-006** | Reranker & probe cleanup in `api/retrieval.py` / `api/function_app.py`: FlashRank (`ms-marco-MiniLM-L-12-v2`) + module-level singletons behind `ENABLE_RERANKER` flag; remove `/diag` and `/bench` routes. **Keep rule:** `numeric_match_py`, `retrieval_recall_py`, or judge pass rate improves by >= +5 pp over `hybrid`, while Peak RSS < 1,500 MB and p95 latency delta <= +1,000 ms; otherwise drop (`false`). | Must | D-005, D-008 |
| **R-007** | Parsing upgrade: every page is parsed in Pass 1 (TOC page selection removed, D-019), pdfplumber Pass 2 with table-structure chunking (D-014..D-016, D-025), measured on frozen `exp_*` collections. **Keep rule:** no regression > -2 pp on `manual_judge` vs the previous parsing run (D-023); borderless tables are handled in Slice 6k (`R-011` Docling only via that spike). | Must | D-006, D-008, D-019, D-025 |
| **R-008** | Local & experiment cleanup via `scripts/cleanup_local.py`: defaults to `--dry-run` (lists files, `exp_*` collections, and MB to free); with `--apply` and user OK, deletes `BAD_PAT` junk, stale `parsed_chunks_cache/*.pkl`, `exp_*` collections, and (after `v2_` prod is verified healthy) legacy unprefixed collections; keeps `.venv` and verifies `.gitignore`. | Must | D-007, D-008 |
| **R-009** | Run one final evaluation pass on the ~10 `VERIFIED` hold-out items with the winning config and log in `docs/RESULTS.md`. | Should | D-004 |
| **R-010** | Align or deprecate `create_rag_chain()` in `chatbot_agent.py` to match `api/retrieval.py`. | Should | D-005 |
| **R-011** | Docling Pass 2 upgrade (triggered only if table Recall@k < 85% after R-007). | Later | D-006 |

## 3. Acceptance Criteria (Musts)
- **R-001:** *Given* a download candidate matching `BAD_PAT` or outside `RHP.pdf`/`DRHP.pdf`, *When* `find_and_download_all_pdfs()` runs, *Then* it is skipped; valid zips extract `RHP.pdf` into `IPO_Documents/RHP_<symbol>/`; `EXP_MODE=true` raises `ValueError` if `COLLECTION_PREFIX` does not start with `exp_`; 5 `exp_base_*` collections are populated with prod untouched.
- **R-002:** *Given* `eval/golden_set.json`, *When* validated by schema check, *Then* it has ~100 items across 5 IPOs (~20 `split: "holdout"`, 16 tuning + 4 hold-out per IPO), >= 1 unanswerable/trap item per IPO, and a non-empty `page_ref` list (1-based PDF pages) on every item; `eval/run_eval.py` rejects any `UNVERIFIED` item in the active split.
- **R-003:** *Given* shared `api/retrieval.py` and `VERIFIED` tuning items, *When* `eval/run_eval.py --mode baseline --local` runs against `exp_base_*`, *Then* it evaluates only `split: "tuning"`, outputs `retrieval_recall_py`, `numeric_match_py`, judge pass rate, p50/p95 latency, and peak RSS MB, and appends a row to `docs/RESULTS.md`.
- **R-004:** *Given* a mocked 402/timeout error during `financial_summary` extraction, *When* `extract_ipo_profile()` runs, *Then* it retries with timeout=30s, sets `meta.llm_error`, and does **not** write to `ipo_analysis_cache/` or Supabase `ipo_profiles`; on success, it caches, sets `meta.financial_chunks_found` & `tables_found`, and passes the 5-IPO extraction baseline on Gemini Flash-Lite.
- **R-005:** *Given* `RETRIEVAL_MODE=dense|hybrid`, *When* querying `exp_hyb_*`, *Then* `dense` works on both unnamed and named dense vectors and `hybrid` uses `Fusion.RRF` + `Modifier.IDF`; `docs/RESULTS.md` records the `manual_judge` delta against the Run 6/6b average, D-027 step 2 against `exp_hdr_*`, and the keep/drop decision; in Slice 7b all ~16 prod IPOs are rebuilt into `v2_*`, `api/` is deployed, flags are promoted after smoke tests, and rollback to unprefixed collections remains intact.
- **R-006:** *Given* `ENABLE_RERANKER=true`, *When* `api/retrieval.py` handles a query, *Then* FlashRank `ms-marco-MiniLM-L-12-v2` reranks using module-level singletons, process RSS < 1,500 MB, `/diag` and `/bench` return 404, and `docs/RESULTS.md` records the delta and keep/drop decision.
- **R-007:** *Given* any RHP, *When* `process_pdf_with_pdfplumber()` parses it, *Then* every page (up to `max_pages`) is scanned in Pass 1 regardless of any TOC or environment variable, and `docs/RESULTS.md` records each parsing run's delta and keep/drop decision.
- **R-008:** *Given* `scripts/cleanup_local.py`, *When* run without `--apply`, *Then* it performs a read-only `--dry-run`; *When* run with `--apply` after user confirmation, *Then* `BAD_PAT` junk, stale `*.pkl`, and `exp_*` collections are deleted, `.venv` remains intact, `.gitignore` blocks `.env`, `*.pkl`, and `IPO_Documents/`, and all tests pass.

## 4. Test List
- **R-001:** `tests/test_acquisition.py` — `BAD_PAT` rejection, allowlist acceptance, zip extraction, `EXP_MODE=true` prefix guard.
- **R-002:** `tests/test_golden_set_schema.py` — schema validator (counts, `holdout` split, `page_ref`, unanswerable items).
- **R-003:** `tests/test_retrieval_contract.py` (shared `api/retrieval.py` parity) + `tests/test_eval_harness.py` (`UNVERIFIED` refusal, `retrieval_recall_py`, `numeric_match_py`, `--local` fallback).
- **R-004:** `tests/test_extraction_resilience.py` — mocked 402/timeout no-cache assertion + `meta` population.
- **R-005:** Slice 4: `tests/test_hybrid_retrieval.py` — `RETRIEVAL_MODE=dense` (unnamed & named) vs `hybrid` (`Fusion.RRF`, `Modifier.IDF`, plain top-k), sparse indexing with `Qdrant/bm25`. Slice 7b: `v2_` smoke/rollback check.
- **R-006:** `tests/test_reranker.py` — singleton reuse, FlashRank ordering, RSS < 1,500 MB, `/diag` & `/bench` 404.
- **R-007:** `tests/test_parsing.py` — full-page scan on a PDF with a TOC, TOC selection and flag removed, `max_pages` cap, table structure.
- **R-008:** `tests/test_cleanup.py` — `--dry-run` makes 0 deletions; `.gitignore` rules, absence of `BAD_PAT`/`*.pkl`, `.venv` intact.
- **Security (cross-cutting):** No API keys in repo/docs/`RESULTS.md`; unanswerable/trap items do not hallucinate figures.

## 5. Later List & Open Questions
- **Later:** Docling Pass 2 (`R-011`, if table Recall@k < 85%), LangSmith Threads & Online Eval, Pydantic + async extraction queue, Full borderless table extraction (figure-level hand labels on borderless/mixed pages, pdfplumber text strategy vs docling spike, Run 7) — optional optimisation, revisit per `D-031`.
- **Open Questions:**
  1. Confirm the 5 golden-set IPOs during Slice 1/2a.
  2. Verify `gemini-3.5-flash-lite` model ID against Google AI API in Slice 0.
  3. User verification of `UNVERIFIED` candidate values in `eval/golden_set.json` after Slice 2a drafts them.
