# STATE

Phase: Slice 1 (a) complete (acquisition fixed, `exp_base_*` frozen) — ready for Slice 2a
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
- Verify UNVERIFIED candidate values in `eval/golden_set.json` (Slice 2a).

## Golden set — the 5 IPOs (decided 2026-12-02)
Chosen from the 10 current prod collections, all with local material already on disk.
**Symbol rule (2026-12-02):** the symbol is always NSE's `symbol` field from
`/api/public-past-issues` (or the current/upcoming endpoints), never `htmSym`
(lower-case web slug) and never derived from the company name.
| IPO | symbol (NSE `symbol`) | NSE `htmSym` | local source |
|---|---|---|---|
| BLS Polymers Limited | `BLSPOLY` | `blspoly` | `RHP_BLSPOLY.zip` / `BLS Polymers Limited_RHP.pdf` |
| Bombay Coated and Special Steels Limited | `BCSSL` | `bcssl` | `Bombay Coated and Special Steels Limited_RHP.pdf` |
| Crystal Crop Protection Limited | `CRYSTALCP` | `crystalcp` | `RHP_CRYSTALCP.zip` / `..._RHP.pdf` |
| HGS (India) Limited | `HGSINDIALT` (VERIFIED against NSE `symbol`, 2026-12-02; SME) | — | `RHP_HGSINDIALT.zip` / `HGSINDIALIMITED RHP FINAL.pdf` |
| Mahanadi Coalfields Limited | `MAHACOAL` (VERIFIED against NSE `symbol`, 2026-12-02) | `mahacoal` | `RHP_MAHACOAL.zip` |

Used by: Slice 1 (a) `exp_base_*` ingest, Slice 2a golden set, Slice 3 extraction baseline.

## Resolved after Slice 0 (user decisions, 2026-12-02)
- **Collection count:** 10 is the real current prod count (`ipo_cache_registry`: 8 Past + 2 Current), not ~16. Slice 7b re-indexes whatever active prod IPOs exist in `ipo_cache_registry` at cutover time; testing/eval uses the 5 golden-set `exp_*` collections. PLAN.md's "~16" wording is superseded by this.
- **fastembed 0.2.7 → 0.9.1:** deferred to Slice 4, not a Slice 0 chore. Slice 4 must (i) bump `fastembed==0.9.1` (needs Python ≥3.10; `.venv` is 3.11.9), (ii) verify `BAAI/bge-small-en-v1.5` dense-output parity against the current 0.2.7 index (same vectors, or re-index justification), and (iii) confirm peak RSS stays under the 1,500 MB deployment constraint.
- **Test deps:** `pytest` stays in `requirements.txt` (dev section); `api/requirements.txt` remains prod-only. No `ruff`/lint tooling for now — pytest only.

## Resolved in Slice 0
- `gemini-3.5-flash-lite` exists for this account (listed among 65 models, exact name match) — D-003 model ID confirmed.
- Qdrant Cloud reachable; 10 collections, 21 free under the ~31 budget.
- `.venv` (Python 3.11.9) imports qdrant_client 1.18.0, fastembed 0.2.7, FlashRank 0.2.10, pytest 9.2.0; `qdrant_client.models` has SparseVector/SparseVectorParams/SparseIndexParams/Modifier.IDF/Fusion.RRF.

## Next step
Start Slice 2a: draft `eval/golden_set.json` (~40 `tuning` + ~10 `holdout`, `page_ref`, ≥1 trap/unanswerable per IPO, `status: "UNVERIFIED"`) with `tests/test_golden_set_schema.py`, then pause for user verification.

## Current slice
Slice 1 (a) — done. Files: `rhp_agent.py`, `chatbot_agent.py`, `tests/test_acquisition.py`; ingest runner in `scratch/ingest_exp_base.py` (gitignored).

## Resolved in Slice 1 (a) — symbol correction
- Mahanadi's symbol is **`MAHACOAL`** (NSE `symbol`), not the earlier inferred `MAHANADI`. The inferred value never matched NSE and would have pointed `RHP_<symbol>/` and the NSE zip URL at a non-existent symbol.
- All five checked against the live NSE API on 2026-12-02: `BLSPOLY`, `BCSSL`, `CRYSTALCP`, `MAHACOAL` match exactly. HGS India is listed as **"HGS (India) Limited"** with `symbol: "HGSINDIALT"` (SME segment) — the earlier `HGSI` was wrong and is replaced by `HGSINDIALT` (its zip was already `RHP_HGSINDIALT.zip`).
- Rule recorded: symbol = NSE `symbol`, never `htmSym` and never derived from the company name. Any existing per-IPO folder keyed on an old symbol must be renamed to `RHP_<NSE symbol>/` before reuse.

## Resolved in Slice 1 (a)
- 5 `exp_base_*` collections populated, point counts exactly equal to their prod counterparts (2669 / 2775 / 3056 / 1672 / 3385). Prod's 10 collections unchanged; Qdrant total 15 of the ~31 budget.
- `EXP_MODE=true` + `COLLECTION_PREFIX=exp_base_` enforced the guard on every write; ingest would have raised before any Qdrant contact had the prefix been wrong.

## Slice 1 (a) notes
- `BAD_PAT` was silently broken in prod: `\b(gid|…)\b` never matched `Company Limited_GID.pdf` because `_` is a word character. Now boundary-based (`[\s._-]`), and `_extract_zip_pdfs` no longer swallows its own print exceptions.
- Allowlist is enforced by normalising the primary document to `RHP.pdf`/`DRHP.pdf` in `IPO_Documents/RHP_<symbol>/` (`_promote_primary`). Zip extraction deletes duplicate non-canonical extractions.
- Pre-existing legacy-named files in a per-IPO folder are still accepted as cache hits, so existing caches are not invalidated.

## Live acquisition proof (2026-12-02)
- `scratch/live_acquisition_check.py` ran `find_and_download_all_pdfs("Mahanadi Coalfields Limited", symbol="MAHACOAL")` with cwd set to a temp folder, so the real `IPO_Documents/` was untouched. NSE zip (`RHP_MAHACOAL.zip`, 12.5 MB) downloaded; entries `Annexure A.pdf`, `Mahanadi Coalfields Ltd - Corrigendum Filing Letter NSE.pdf`, `Mahanadi Coalfields_GID.pdf` skipped by `BAD_PAT`/allowlist; `RHP.pdf` (12.6 MB, sha256 `d9b2e2dd6628…`) promoted. Temp folder deleted afterwards (`exists=False`).

## Commands (run / test / lint, filled in during slice 0)
- Run (Windows, from repo root): `.venv\Scripts\python <script>`
- Test: `.venv\Scripts\python -m pytest tests/test_env_smoke.py -v` (full suite later: `.venv\Scripts\python -m pytest -v`)
- Lint: none configured yet (no ruff/flake8/black installed, no config file)
- Model ID check: `.venv\Scripts\python scratch/check_gemini_models.py` (names only, exit 0 = found)
- Qdrant quota check: `.venv\Scripts\python scratch/check_qdrant_quota.py` (read-only)

## Handoff note
- Branch `rag-rebuild` created from `main` with 3 clean commits (`d0fb87a`, `6219738`, `73f5eed`); ready for Slice 0.
