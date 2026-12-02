# Design Review

**Date:** 2026-12-02
**Reviewed:** `docs/SPEC.md`, `docs/DESIGN.md`, `docs/PLAN.md`, `docs/DECISIONS.md`, `docs/BRIEF.md`
**Verdict:** Fixed before Slice 0 (recorded in `D-008`).

## Suspicions Tested & Resolved

1. **Frozen variant prefixes (CONFIRMED -> Fixed):** Single `exp_` prefix would overwrite baseline (Slice 1) and hybrid (Slice 4) collections. Fixed with `exp_base_`, `exp_hyb_`, and `exp_parse_`.
2. **Baseline on `UNVERIFIED` golden set (CONFIRMED -> Fixed):** Slice 2 ran baseline before user verification. Split into Slice 2a (draft + pause for verification) and Slice 2c (eval harness + baseline gated on `status == "VERIFIED"`).
3. **Eval vs. prod retrieval code drift (CONFIRMED -> Fixed):** `eval/run_eval.py` was not bound to `api/function_app.py`. Added Slice 2b to extract shared `api/retrieval.py` used by both `api/function_app.py` and `eval/run_eval.py`, with `RETRIEVAL_MODE=dense` supporting both unnamed legacy and named `exp_*` dense vectors.
4. **Extraction baseline on Mistral 402 (CONFIRMED -> Fixed):** Decoupled baselines: RAG/Chat baseline runs in Slice 2c; Extraction baseline runs in Slice 3 using verified Gemini Flash-Lite.
5. **Prod corrigendum bug & 3-stage flow (CONFIRMED -> Resolved):** Adopted Path 1 (Clean 3-Stage Flow): fix acquisition + extraction resilience & verify golden set -> measure 3 levers (`+hybrid`, `+reranker`, `+full_parse`) on `exp_*` -> one clean prod rebuild in Slice 7b.
6. **Missing deploy, flag-promotion, rollback & in-place prod re-index (CONFIRMED -> Fixed):** Added `v2_` blue-green prod cutover, `deploy-backend.yml` deploy, smoke test, Azure App Settings / `nightly_precache.yml` flag promotion, and instant rollback to legacy collections in Slice 7b.
7. **Slices 2 and 7 too large for Freebuff (CONFIRMED -> Fixed):** Split Slice 2 into `2a`/`2b`/`2c` and Slice 7 into `7a`/`7b`/`7c`.
8. **Missing prod-write guard & dry-run cleanup (CONFIRMED -> Fixed):** Added `EXP_MODE=true` guard requiring `COLLECTION_PREFIX` to start with `exp_`, and `scripts/cleanup_local.py` defaulting to `--dry-run` (`--apply` only after user OK).
9. **Numeric keep/drop rules & Must traceability (GAP CONFIRMED / TRACEABILITY REJECTED -> Fixed):** All 8 Must requirements (`R-001`–`R-008`) already had criteria, tests, and slices. Added numeric keep/drop thresholds for `R-004`–`R-007`.
