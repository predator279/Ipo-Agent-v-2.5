# STATE

Phase: Design Review Complete (ready for Slice 0)
Last updated: 2026-12-02

## Decided (one line each, with ID)
- D-001: Systemic root causes verified — corrigendum PDF filtering (rhp_agent), Mistral 402 + silent empty extraction caching (ipo_extractor), and dense-only MMR k=8 table recall (api/function_app); TOC selection, Qdrant partial uploads, collection naming, and embeddings ruled out.
- D-002: PDF acquisition — per-IPO subfolders + RHP/DRHP allowlist + BAD_PAT regex blacklist (rhp_agent.py).
- D-003: Extraction resilience — never cache incomplete profiles, Gemini 3.5 Flash-Lite primary, 30s timeout/retries, diagnostic meta.
- D-004: Evaluation — eval/golden_set.json (5x10) + LangSmith Tracing & Offline Experiments (Python evaluators + 1-call LLM-judge).
- D-005: Prod chat retrieval — Qdrant Hybrid (dense + Qdrant/bm25 RRF) + FlashRank MiniLM-L-12-v2 + singletons; re-index all ~16 prod collections before cutover (no dense-only fallback).
- D-006: Parsing — drop TOC filter now (100% PyMuPDF Pass 1), gate Docling Pass 2 on eval table Recall@k < 85%.
- D-007: Local cleanup — remove non-RHP junk & stale pickles, prune past RHPs after Qdrant hybrid re-indexing.
- D-008: Review hardening (Path 1 3-Stage Flow) — frozen `exp_base_`/`exp_hyb_`/`exp_parse_` prefixes, verified golden set before baseline, shared `api/retrieval.py`, `v2_` blue-green prod cutover + rollback, Freebuff-sized slices (`2a/2b/2c`, `7a/7b/7c`), `EXP_MODE` guard + `--dry-run` cleanup, numeric keep/drop rules.

## Open questions
- Confirm 5 golden-set IPOs & verify UNVERIFIED candidate values in Slice 1/2a; verify gemini-3.5-flash-lite model ID & Qdrant Cloud collection quota in Slice 0.

## Next step
Start Slice 0 with `build-slice` (verify `.venv`, `gemini-3.5-flash-lite`, Qdrant quota, and `tests/test_env_smoke.py`).

## Current slice

## Commands (run / test / lint, filled in during slice 0)

## Handoff note
- Branch `rag-rebuild` created from `main` with 3 clean commits (`d0fb87a`, `6219738`, `73f5eed`); ready for Slice 0.
