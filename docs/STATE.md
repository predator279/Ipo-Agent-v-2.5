# STATE

Phase: Stage 2 — Slice 7-eval-a done (R-014 baseline on Run 9b: context recall 0.909, faithfulness 0.981, precision 0.505, hit rate 0.912; judge agrees with manual_judge 97% on context recall); Slice 7-eval-b done (RAGAS on Run 9b: context recall 0.917, precision 0.505, faithfulness 0.688; spot-check shows RAGAS faithfulness gives 0.0 to 18 correct answers, so it is not reliable with this judge; use R-014 faithfulness); Slice 7a done (hold-out 19/20 = 95.0% on fallback gemini-3.1-flash-lite, D-052; R-014 scoring pending the key reset); Slice 7b-1 done (v2_ cutover code, chat API on gemini-3.1-flash-lite, D-053); Slice 7b done (v2_ built for 10 IPOs; prod on v2_/hybrid/reranker since 2026-12-13, rollback drill passed; nightly script defaults to v2_ hybrid, run by hand because the GitHub Action is blocked); Slice R-016a done (extraction on shared hybrid with targeted queries, D-055/D-056: golden figures in context 31->45/62, promoter names 9->17/17; Gemini-only routing D-053; BLS smoke: 7 financial figures and 5/5 promoters right). Slice R-017 done (R-017a: NSE > RHP > web offer fields, `offer_sources`, `issue_price`, D-058, 5 golden IPOs 0-5 -> 14/14 offer fields, 10 from NSE; R-017b: nightly NSE-only refresh, dead API NSE merge removed; D-059 fix: no web issue price/listing date, NSE overwrites NSE fields). Nightly run by hand 2026-12-13: 5 of 6 new IPOs indexed into v2_ and saved, MAHACOAL and WATRANA moved to Past, nothing evicted; 5 web-filled issue price/listing date values cleared in Supabase; rerun loaded Alps Digital Devices (first run failed on a HuggingFace model download): 16 IPOs in the registry, 16 v2_ collections. Slice R-016b done: 10 older profiles re-extracted on key 2 and saved with their stored risks and strengths (D-061); all 16 profiles now from today's extractor. Slice R-018 done (D-062): risk stage on 10 short queries at k=8 (no-LLM coverage 13-26 Risk Factors pages vs 1-3), risk-only re-run saved for all 16 profiles (golden 15-23 risks, 6-8 categories). Nightly no longer runs sentiment twice for a new IPO (step 2b removed, regression test). Slice R-019 done (D-063): strengths stage on 8 queries at k=8 (set d; reaches "Our Strengths" on 5/5 golden IPOs vs 2/5), strengths-only re-run saved for 15 of 16 profiles (Watrana kept its stored strengths). D-064 fix: risk and strengths prompts require third person ("The company", never we/our/us); full risk and strengths re-run saved (risks 16, strengths 15, Watrana kept); 0 first-person items in Supabase. R-020 planned 2026-12-19 (D-065): gap report + financials-stage fix. Slice R-020a done 2026-12-19: `eval/profile_gaps.py` (no LLM, read only) on 23 registry IPOs: 121 figures empty but in the RHP (CFO empty in all, revenue missing for 6), map in RESULTS.md; runs at the end of each nightly. Slice R-020b done 2026-12-19 (D-067 same-page table siblings via a `metadata.page` Qdrant index on all 23 v2_ collections, D-068 no grounding guard, D-069 bracket-to-minus): financials re-run saved for 19 of 23 (Mahanadi, Sillverton, Dasra, NDR InvIT kept); gap report 121 -> 16 figures in the RHP but empty, no revenue/PAT gaps left. Next: then 7c cleanup (OK for each deletion). Pushing `rag-rebuild` to GitHub is backup only (no deploy); merging to `main` redeploys the API (only a no-output-change cleanup in `api/`) and is not needed for the local nightly or the Supabase data. Side-chat record: docs/audit/eval_side_chat_2026-12-12.md
Last updated: 2026-12-19

## Decided (one line each, with ID)
- D-001: Systemic root causes verified — corrigendum PDF filtering (rhp_agent), Mistral 402 + silent empty extraction caching (ipo_extractor), and dense-only MMR k=8 table recall (api/function_app); TOC selection, Qdrant partial uploads, collection naming, and embeddings ruled out.
- D-002: PDF acquisition — per-IPO subfolders + RHP/DRHP allowlist + BAD_PAT regex blacklist (rhp_agent.py).
- D-003: Extraction resilience — never cache incomplete profiles, Gemini 3.5 Flash-Lite primary, 30s timeout/retries, diagnostic meta.
- D-004: Evaluation — eval/golden_set.json (5x10) + LangSmith Tracing & Offline Experiments (Python evaluators + 1-call LLM-judge).
- D-005: Prod chat retrieval — Qdrant Hybrid (dense + Qdrant/bm25 RRF) + FlashRank MiniLM-L-12-v2 + singletons; re-index all ~16 prod collections before cutover (no dense-only fallback).
- D-006: Parsing — drop TOC filter now (100% PyMuPDF Pass 1), gate Docling Pass 2 on eval table Recall@k < 85%.
- D-007: Local cleanup — remove non-RHP junk & stale pickles, prune past RHPs after Qdrant hybrid re-indexing.
- D-008: Review hardening (Path 1 3-Stage Flow) — frozen `exp_base_`/`exp_hyb_`/`exp_parse_` prefixes, verified golden set before baseline, shared `api/retrieval.py`, `v2_` blue-green prod cutover + rollback, Freebuff-sized slices (`2a/2b/2c`, `7a/7b/7c`), `EXP_MODE` guard + `--dry-run` cleanup, numeric keep/drop rules.
- D-009: golden-set `page_ref` is always a list of 1-based PDF pages (an answer may sit on several pages).
- D-010: golden set grows to ~100 items, 20 per IPO (16 tuning + 4 holdout), with a wave-2 of EBITDA / margins / net worth / borrowings / revenue CAGR / RoNW / registrar / offer size / P/E trap.
- D-011/D-012/D-013: eval runs `--local`, generate with `gemini-3.5-flash-lite` (3.1 fallback), record the answering model per run; holdout sealed until Slice 7a.
- D-014/D-015: table chunking in frozen `exp_tbl_*` (`table_parse` mode); markdown ≤ 8 columns, else one long-form line per cell.
- D-016/D-017/D-018: fix `_repair_table` header pollution in place; docling parked as a spike; GPU embedding parked.
- D-019: TOC-based page selection removed permanently (Slice 6h); justified on coverage/simplicity, not eval evidence.
- D-020: chain is baseline → full parse → table fix → borderless tables → hybrid → rerank; hybrid indexes the final parsed chunks.
- D-021: manual judge is the primary quality metric for now; artifacts must store it; evaluator defects fixed in Slice 6i.
- D-022: `page_ref` lists every page carrying the figure; widened Run 1 (0.425) is the baseline.
- D-023: keep/drop rules read on `manual_judge` overall; recall is diagnostic; unanswerable must stay 1.000.
- D-024: parsing before retrieval — fix table parsing before Slice 4.
- D-025: split into Slice 6j (page check `aligned rows >= 3 OR drawn lines >= 10`, skip-page and repair-crash fixes, Run 6) and Slice 6k (borderless extractor, Run 7).
- D-026: "page" always means the physical PDF page counted from 1 (chunk metadata, labels, `page_ref`, citations); built in Slice 6j.
- D-027: automatic three-step check on numeric items (indexed and readable → retrieved → answered); first failing step gives the failure stage; built in Slice 6j.
- D-028: Slice 6j runs in mode `ingest_fix` on frozen `exp_ing_*`; `exp_tbl_*` untouched.
- D-029: 6j kept; −2 pp rule read on the average of two runs, a miss inside run-to-run noise is a tie, then process steps decide.
- D-030: in production keep at most 10 past-IPO collections (current/upcoming not capped); not applied while testing.
- D-031: Slice 6k cut to small cheap fixes measured on step 1; full borderless extractor parked in SPEC Later.
- D-032: Slice 6k runs in mode `header_fix` on frozen `exp_hdr_*`; `exp_ing_*` untouched.
- D-033: Run 7 skipped (1-item step 1 gain is inside run-to-run noise); 6k fixes kept; Slice 6k closed.
- D-034: pipeline is hybrid → reranker → diversity step; hybrid returns plain top-k after RRF, no MMR; dense keeps its MMR.
- D-035: hybrid = dense top-24 + bm25 top-24, RRF, top-8 (own `query_points`); `exp_hyb_` (and `v2_`) use named `dense` + `sparse` (IDF) vectors.
- D-036/D-037: reranker tried and dropped (latency); hybrid returns top 12, no MMR.
- D-038: retrieval query rewrite (own name dropped, FYxx expanded; the answer model keeps the original question).
- D-039: golden fix BCSSL-12 (6.80%); HGSINDIALT-15 corrected 2026-12-11 to Nil at 31 March 2026 (0.01 lakh is the 31 March 2025 column); BCSSL-12 re-scored in Runs 2 and 3; page_ref audit applied 2026-12-11 (23 tuning items), BCSSL-16 kept at 29.50%.
- D-040: rewrite kept, `QUERY_REWRITE` defaults to on; p95 +1.2 s accepted as answer-model noise.
- D-042: reranker re-enabled on rewrite + top 12 (pool 24, rewritten query, length-sorted batches of 4); `ENABLE_RERANKER` unset = on for hybrid, off for dense; Run 9/9b 73/73 vs 71/71, step 2 39 -> 43; rerank p95 ~190 ms over the gate accepted.
- D-041: fix the Run 3 failures one change at a time, each measured on all 80 items with regressions listed before keep/drop (renumbered from a duplicate D-038).
- D-043/D-044/D-045: own RAG metrics every run + RAGAS on milestones, manual_judge stays primary; judge gemini-3.5-flash-lite on keys 2→3 with a Claude spot-check; offline scoring of saved runs, page_ref from the current golden set.
- D-046: golden fix CRYSTALCP-18 (drop p19), HGSINDIALT-09 (add p1); all 22 7-pre audit page_refs confirmed applied; Run 9b page metrics unchanged.
- D-047: 7 Run 9b failures kept as known, no golden change (5 retrieval: 3 reranker cut-off at top 12, 2 never in the 24-pool; 2 generation: MAHACOAL-02, MAHACOAL-15); corrects the 6+1 split; R-014 judge missed MAHACOAL-02 (figure was retrieved).
- D-048: ragas 0.4.4 in its own `.venv-ragas` (`requirements-ragas.txt`); `.venv` untouched (ragas would move huggingface-hub 0.20.3 -> 2.7.0).
- D-051: RAGAS faithfulness is diagnostic only with the flash-lite judge; use R-014 faithfulness.
- D-052: hold-out result is the single 3.1-flash-lite pass, 19/20; holdout mode uses the Run 9 setup.
- D-053: extraction 3.5-flash-lite → 3.1 fallback; chatbot 3.1-flash-lite → 3.5 fallback; no other models (sentiment keeps Groq gpt-oss-120b).
- D-054: extraction uses shared hybrid on v2_, rewrite off, reranker off (reranker test parked in SPEC Later).
- D-055: extraction financials use short one-field queries; offer and financials take 8 chunks per query (31->45/62 golden figures in context, none lost).
- D-056: management stage uses 7 short queries at k=8 (promoter names 9->17/17); offer queries unchanged.
- D-057: offer fields from NSE where NSE gives them; the rest RHP, then Tavily gap-fill via one small LLM call; per-field source recorded; nightly refreshes NSE fields. NSE has no market cap or exchange.
- D-062: risk stage uses 10 short queries at k=8 chosen by a no-LLM coverage check; strengths unchanged (SPEC Later).
- D-063: strengths stage uses 8 short queries at k=8 (section headings, Qualitative Factors, common strength topics), chosen by a no-LLM coverage check; strengths-only re-run saved for 15 of 16.
- D-064: risk and strengths descriptions in the third person (prompt rule), full re-run of both stages.
- D-065: R-020 — no-LLM profile gap report (report only, causes labelled) + financials stage on short P&L/summary/cash-flow queries with same-page table siblings, then a financials-only re-run.
- D-066: nightly eviction also deletes the evicted past IPO's local RHP folder, `parsed_chunks_cache_v2` pkl and local profile JSON; the 5 golden-set IPOs keep their local files (cloud eviction unchanged). Tests: `tests/test_nightly_eviction.py`.
- D-067: financials stage = 16 queries at k=8 + every other table chunk of each retrieved table page (Qdrant `metadata.page` index; new collections get it at indexing).
- D-068: no grounding guard on financials values (user accepted the risk of wrong values; previews are reviewed before saving).
- D-069: financials stage writes negatives with a minus sign (brackets converted, no LLM); R-020b saved 19 of 23.
- D-061: R-016b kept the stored risks/strengths (new risk stage finds fewer); risk stage gets its own fix slice.
- D-060: extraction on `GEMINI_API_KEY2` (falls back to key 1 with a warning), chat on key 1; R-016b skips sentiment and keeps stored sentiment.
- D-059: issue price and listing date from NSE only (never web); nightly NSE refresh overwrites RHP/web values of NSE fields.
- D-058: issue size keeps NSE units, no rupee total; `basic_info.issue_price` + top-level `offer_sources`; dead live NSE merge in `api/function_app.py` removed (R-017b).
- D-070: chatbot prompt-injection safeguards — hardened `QA_SYSTEM_PROMPT` with `<rhp_context>`/`<user_query>` delimiters, Simple input/history bounds, and runtime phrase-leak output guard + adversarial tests.

## Open questions
- From R-020b (2026-12-19): CFO still empty for Mahanadi, Sillverton, NDR InvIT (previews not saved) and Svatantra; Oravel EBITDA; Dasra FY24 EPS. NDR InvIT PAT: stored 1,759.05 (RHP p66) vs new 1,134.43 (p58), which entity the dashboard should show is open. Golden BLS, BCSSL and HGS have no v2_ collections (evicted); checks use exp_hyb_.
- From the R-020a gap report (2026-12-19): 6 Past IPOs (Dasra, Alps, Atomberg, Oravel, Social Worth, Lalbaba) have no `issue_price`/`listing_date`; the nightly NSE refresh (R-017b) should fill these after listing. Outside R-020; needs a Debug task.
- Financials gaps (2026-12-19): 8 of 23 v2_ profiles miss revenue/EBITDA/PAT although the figures are in the parsed RHP (search miss: e.g. Anjali's P&L revenue chunk not in the top 8 per query); CFO empty for all (no cash-flow query). Fixed by R-020 (D-065); R-020a map (from Supabase, 23 IPOs) in RESULTS.md.
- M. K. Sons has no listing date/issue price (NSE past-issues lookup empty for `MKSONS`). `scripts/reextract_active_ipos.py` is replaced by `scripts/reextract_profiles.py`; delete it with your OK.
- From the 2026-12-13 nightly: Reddit returns 401 for every IPO (sentiment runs without it); Atomberg profile lists 30 promoters (likely the promoter group); Lalbaba financials search timed out once (financials may be incomplete); registry `qdrant_collection` stores names without `v2_` (chat and eviction unaffected); Watrana keeps old top-level `issue_size`/`price_band`/`exchange` keys (R-016b).
- BLSPOLY promoter holding: web post-issue 71.53% is above RHP pre-issue 66.65% (D-057 revisit trigger).
- Reranker latency on Azure (D-042): answered at cutover, cold 17-18 s, warm 3.7-7.6 s.
- Not pushed: 54feedd, ff60aeb, ea39f11, 3fb7991, the D-057/STATE commit, R-017a (acccb90), R-017b (860bf69) and the D-059 fix, D-060 key change, R-016b, R-018, the sentiment fix, R-019 and the D-064 fix; pushing to `main` redeploys the API (`api/retrieval.py` gained `hybrid_search`).
- Eval scripts share prod Gemini key 1 (same key as Azure); decision needed.
- Monitoring list and `docs/RUNBOOK.md`: proposal pending (deploy skill steps 7-8).
- R-014 scoring of the hold-out run: waiting on judge quota.
- `exp_hdr_` step 2 drop (D-033 revisit trigger): today's dense+MMR retrieves 19/51 on `exp_ing_` but 15/51 on `exp_hdr_`; hybrid recovers 2 of the 6 lost, BLSPOLY-02, BLSPOLY-12, HGSINDIALT-05, HGSINDIALT-15 stay unretrieved. Does not change the Slice 4 keep decision.
- `numeric_match` misses: CRYSTALCP-15 (Run 2, ₹8,200.39 million) and HGSINDIALT-17 ("13.04% for FY 2025-26") scored wrong; also HGSINDIALT-05 (face-value 10 read as the EPS) and MAHACOAL-16 8b ("(1.73)%"); year wording ("March 31, 2026", "FY 2025-26") not linked to FY26; small Debug task.
- Qdrant capacity (checked by user on the dashboard, 2026-12-08, before `exp_hdr_*` added 5 more, now ~35): 30 of 1,000 collections, 517 MiB of 4 GiB disk, 189 MiB of 1 GiB RAM. The earlier "~31 collections" budget was wrong; no frozen set needs retiring. RAM is the limit to watch (~30–45 MiB per 5-collection set, estimate).
- 18 table pages the page check misses: inspected, all boxed prose with 0 figures (no fix). HGSINDIALT-05 fixed in 6k; HGSINDIALT-06 still not readable.
- Entity confusion (CRYSTALCP-02/-05, BCSSL-13): SPEC Later.
- Run 1 baseline: 3 numeric `manual_judge` verdicts (BLSPOLY-12, CRYSTALCP-12, MAHACOAL-02) were copied from the old evaluator, not set by hand, and look wrong; baseline left at 34/80 until the user decides whether to correct them.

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
- **fastembed 0.2.7 → 0.9.1:** ✅ done in Slice 4a (dense vectors bit-identical, query-path peak 354 MB with `Qdrant/bm25`; commit e1c5358). Was deferred to Slice 4, not a Slice 0 chore. Slice 4 must (i) bump `fastembed==0.9.1` (needs Python ≥3.10; `.venv` is 3.11.9), (ii) verify `BAAI/bge-small-en-v1.5` dense-output parity against the current 0.2.7 index (same vectors, or re-index justification), and (iii) confirm peak RSS stays under the 1,500 MB deployment constraint.
- **Test deps:** `pytest` stays in `requirements.txt` (dev section); `api/requirements.txt` remains prod-only. No `ruff`/lint tooling for now — pytest only.

## Resolved in Slice 0
- `gemini-3.5-flash-lite` exists for this account (listed among 65 models, exact name match) — D-003 model ID confirmed.
- Qdrant Cloud reachable; 10 collections at Slice 0. The "~31" was a prod retention rule, not a Qdrant limit (that is 1,000 collections): in production, at most 10 past-IPO collections are kept. It does not apply while testing (frozen `exp_*` sets are not counted).
- `.venv` (Python 3.11.9) imports qdrant_client 1.18.0, fastembed 0.2.7, FlashRank 0.2.10, pytest 9.2.0; `qdrant_client.models` has SparseVector/SparseVectorParams/SparseIndexParams/Modifier.IDF/Fusion.RRF.

## GPU embedding (characterised 2026-12-05, parked)
- Hardware: NVIDIA RTX 3050 (4096 MB) visible to the OS (`nvidia-smi` works).
- Current `.venv` stack is CPU-only: `fastembed 0.2.7`, `onnxruntime 1.23.2` exposes only `['AzureExecutionProvider', 'CPUExecutionProvider']` (no `CUDAExecutionProvider`); `torch 2.10.0+cpu`, `torch.cuda.is_available()` is False. Asking fastembed for `providers=["CUDAExecutionProvider"]` fails because ORT has no CUDA build here.
- Conclusion: local GPU embedding is NOT a config toggle in the current `.venv`. It needs either (a) a CUDA-capable ORT/fastembed build installed here (install/build question, win32 failure modes possible), or (b) a torch-native embedder (e.g. `sentence-transformers` / torch load of `BAAI/bge-small-en-v1.5`) verified to see this GPU. Both need verification on this machine before commitment.
- Benefit is real-but-bounded for this workload: `BAAI/bge-small-en-v1.5` is a small ~139 MB / 384-dim model; the ingest volume ( ~16.4k table points + narrative across 5 RHPs, batched at 25) is already fast on CPU; the GPU win is throughput/parallelism, mostly a one-time cost per re-index. Not the bottleneck the D-016 header defect is.
- Recommendation: keep the CPU embedding path for now; pursue GPU embedding only as a separate, measured follow-up if you want it. Do not mix it into the `exp_tbl_` re-ingest.

## Next step
- Prompt-injection safeguards slice (D-070) done (hardened prompt + `<rhp_context>`/`<user_query>` delimiters, `/chat` bounds & role validation, runtime phrase-leak output guard, 23 tests in `tests/test_prompt_injection.py`; targeted 34/34 passed, full suite 424 passed with network/model tests blocked offline).
- Next: 7b-2: read-only Qdrant capacity check, then `scripts/reindex_v2.py --apply` for the 10 registry IPOs (dry run lists 10 to index), then local smoke questions on `v2_*`. Remove `GROQ_API_KEY` from Azure App Settings during 7b-3 (the API no longer uses it). Slice 7b-1 done 2026-12-12 (commit 6ede6f1). Pending: R-014 on the hold-out file after the key reset.
- Then: Slice 7c (dry-run and cleanup). Run 9/9b leaves 7 wrong: CRYSTALCP-05/-09, HGSINDIALT-04/-11/-15, MAHACOAL-02/-15 (D-047).
- Slice 6j spike done (D-025): the Run 5 misreads come from ingest, not the table engine — the Pass 2 page check skips ~70% of table pages (all 15 KPI target pages), HGS p119 is dropped as a skip page, `_repair_table` crashes are swallowed. Human-labelled page benchmark in `spikes/table_gt/` (uncommitted); spike script `spikes/borderless_tables.py` (uncommitted).
- Manual judge pass on all 80 Run 5 answers: **done** — `manual_judge` row in RESULTS.md filled (35/77 = 0.4545; 3 MAHACOAL transport errors excluded from the 77 scorable items). Qualitative 11/19 = 0.5789, unanswerable 10/10 = 1.0000, numeric 14/48 = 0.2917.
- MAHACOAL pkl/cache consistency (optional): the Run 5 MAHACOAL re-ingest ran with `--recreate` after the Qdrant key rotation, deleted a stale 2,950-point duplicate, then parsed MAHACOAL fresh — the on-disk pkl was deleted before this rebuild (the only MAHACOAL pkl deletion in this thread), so `_repair_table` actually ran on MAHACOAL's PDF here and the Qdrant upload was a first-time parse. The 4 other exp_tbl pkls on disk (BLS/BCSSL/CRYSTALCP/HGS, mtimes 2026-12-05 01:14–01:40) are the post-fix parses used for Run 5 and their Qdrant collections carry the fixed-code results. Qdrant currently reads MAHACOAL back at 3,385 points on `get_collection`, which disagrees with the 5,166 in the rebuild log — scroll confirms 4,058 actual MAHACOAL records are present (the points did land), so the discrepancy is `get_collection` lag on win32, not a lost upload. If a fully clean reproducible state is wanted: re-run `--only MAHACOAL --recreate` fresh so both pkl + Qdrant are rebuilt from the fixed code in one pass.
- GPU embedding follow-up (characterised, parked): see below.

## Current slice
Slice 4 (d) — 4a: fastembed 0.9.1 (dense vectors bit-identical, peak 354 MB). 4b: hybrid in `api/retrieval.py` + `INDEX_MODE` ingest, `exp_hyb_*` built from `exp_hdr_` chunks, retry-safe `uuid5` point ids, 3-way step 2 check 15 -> 24/51. Run 2/2b: 47/80 each, +15.1 pp vs Run 6/6b on 76 common items, p95 lower, unanswerable 10/10 -> keep. See RESULTS.md "Slice 4a", "Slice 4b", "Run 2 / 2b". Commits e1c5358, 688d242, 36f624e. Full suite 166/166.

Previous: Slice 6k (small, D-031..D-033) — `_repair_table` borrows headers 1-2 grid columns away and spans top-row group headers, folds serial columns into row labels, no money unit on %/EPS/per-share values; ingested `exp_hdr_*`; step 1 readable 41 -> 42; Run 7 skipped. See RESULTS.md "Slice 6k (small)". Full suite 147/147.

Previous: Slice 6j — ingest fixes, page standard (D-026), three-step check (D-027), Run 6/6b kept (D-029); see RESULTS.md "Run 6 / 6b". Commits bb724c1 (step 1), 4dcca79 (step 2), plus the step 3 commit. Full suite 139/139.

Previous: Slice 6i — evaluator fixes (D-021): `numeric_match_py` compares percentages at the answer's precision (never against plain amounts), ties the figure to the asked year (nearest label in row/sentence, heading above, or single distinct figure), matches `Nil`, ignores parenthetical working; `run_eval.py` passes the question and stores per-item `manual_judge` + aggregate; new `eval/apply_manual_judge.py`. Fixed evaluator agrees 51/51 with Run 4 hand verdicts (old 47/51). Baseline artifact unchanged (34/80); see open questions. Full suite 109/109.

Previous: Slice 6h — TOC path removed (D-019): `document_processor.py` drops `DROP_TOC_FILTER`, `TARGET_SECTIONS`, `_detect_toc_sections`, `_get_pages_to_process`; Pass 1 always scans every page (`max_pages` still caps). `tests/test_parsing.py`: 3 flag tests replaced by 4 (full scan with a TOC present, symbols gone, env var has no effect, `max_pages` cap). Full suite 91/91. SPEC.md R-007 and DESIGN.md updated. No re-ingest needed (`exp_tbl_*` was built with every page). Note: untracked `scratch/ingest_exp_parse.py` / `scratch/ingest_exp_tbl.py` still reference `DROP_TOC_FILTER` and must be fixed before the Slice 6j re-ingest.

Previous: Slice 6g — table-structure chunking: `_repair_table` header-pollution defect fixed, regression-tested (23 parsing tests pass, full suite 90/90), re-ingested, audited, Run 5 complete, and manually judged. Run 5 result: `retrieval_recall@8` 0.5844 (vs Run 4's 0.438, +14.6 pp), `numeric_match` 0.2708 (vs 0.314, -4.3 pp), `manual_judge` 35/77 = 0.4545 (3 MAHACOAL transport errors excluded from the 77 scorable items), latency 9,896 ms mean, 799 s wall. Fix is in `document_processor.py`; RESULTS.md updated; STATE.md updated. Commit `db66c95` records the Run 5 result JSON + manual judge pass. Files touched this thread: `document_processor.py`, `tests/test_parsing.py`, `docs/DECISIONS.md` (D-016, D-017, D-018), `docs/STATE.md`, `docs/RESULTS.md`, `eval/run_eval.py` (offset/limit for chunked runs, reverted).

## Slice 2b notes
- `api/retrieval.py` now owns `_safe_name`, the lazy `_get_embeddings` / `_get_qdrant_client` singletons, `_vectorstore`, `get_retriever` (dense MMR `k=8`/`fetch_k=24`/`lambda_mult=0.6`), `search(ipo_name, query, collection=None)`, `_get_llm` and `get_rag_chain`. `api/function_app.py` only imports `get_rag_chain`, `_get_embeddings`, `_get_rss_mb` and keeps the HTTP routes (`/chat` body unchanged).
- `collection_name(ipo_name, collection=None)` lets `eval/run_eval.py` pass a frozen `exp_*` collection; prod keeps the sanitised IPO name. Note the golden set's prod collections are genuinely named `exp_base_<ipo_name>` with the unsanitised name, which `_safe_name` passes through unchanged.
- The import uses `from retrieval import …` with an `api.retrieval` fallback, because Azure Functions loads `function_app.py` as a top-level module while tests import `api/` as a namespace package (no `api/__init__.py`).
- `RETRIEVAL_MODE` is read in `_retrieval_mode()` and raises `ValueError` for anything other than `dense` (D-005: no silent dense-only fallback). Slice 4 adds `hybrid`.
- Zero-behaviour-change check: the 1,434-char QA prompt, MMR settings and model ids (`openai/gpt-oss-120b`, `gemini-2.0-flash`, `BAAI/bge-small-en-v1.5`) are textually identical to `HEAD`.
- `tests/test_retrieval_contract.py` (6 tests, no Qdrant/embedding/LLM contact): exported surface, `_safe_name`/`collection_name`, MMR kwargs, `search` top-k passthrough, unknown-mode refusal, and an AST check that `function_app.py` no longer defines the moved helpers and still exposes `/chat`.
- Slice 2b committed as `fd86df0` and pushed to `origin/rag-rebuild` (10 commits ahead of `main`, which stays at `03dbff6`); no deploy ran, because both deploy workflows only trigger on pushes to `main` under `api/**` or `static/**`.

## Resolved in Slice 1 (a) — symbol correction
- Mahanadi's symbol is **`MAHACOAL`** (NSE `symbol`), not the earlier inferred `MAHANADI`. The inferred value never matched NSE and would have pointed `RHP_<symbol>/` and the NSE zip URL at a non-existent symbol.
- All five checked against the live NSE API on 2026-12-02: `BLSPOLY`, `BCSSL`, `CRYSTALCP`, `MAHACOAL` match exactly. HGS India is listed as **"HGS (India) Limited"** with `symbol: "HGSINDIALT"` (SME segment) — the earlier `HGSI` was wrong and is replaced by `HGSINDIALT` (its zip was already `RHP_HGSINDIALT.zip`).
- Rule recorded: symbol = NSE `symbol`, never `htmSym` and never derived from the company name. Any existing per-IPO folder keyed on an old symbol must be renamed to `RHP_<NSE symbol>/` before reuse.

## Resolved in Slice 1 (a)
- 5 `exp_base_*` collections populated, point counts exactly equal to their prod counterparts (2669 / 2775 / 3056 / 1672 / 3385). Prod's 10 collections unchanged; Qdrant total 15 of the ~31 budget.
- `EXP_MODE=true` + `COLLECTION_PREFIX=exp_base_` enforced the guard on every write; ingest would have raised before any Qdrant contact had the prefix been wrong.

## Slice 2a notes
- Golden set: 100 items, 20 per IPO, 16 `tuning` + 4 `holdout` per IPO (80 / 20 overall), `page_ref` always a non-empty list of 1-based PDF pages (D-009).
- Wave 1 (`-01`..`-10`) is user-verified and frozen; wave 2 (`-11`..`-20`) was user-verified on 2026-12-03, so all 100 items are `VERIFIED` and the schema test now requires every item to be `VERIFIED`.
- `BLSPOLY-14` page ref widened to `[88, 91]` during that verification.
- Wave 2 metrics (approved): EBITDA FY26, EBITDA margin FY26, PAT margin FY26, total equity/net worth at 31-Mar-2026, total borrowings at 31-Mar-2026, revenue CAGR FY24→FY26, RoNW FY26, registrar to the offer, total offer size in rupees, P/E at the upper end of the price band (trap).
- Wave 2 values are taken from each RHP's own KPI table (BLSPOLY p147, CRYSTALCP p191, HGS p119, MAHACOAL p128), the basis-for-price RoNW/P/E tables (BLSPOLY p144-145, BCSSL p135, CRYSTALCP p188-189, HGS p118, MAHACOAL p126-128) and the restated balance sheets (BLSPOLY p88, BCSSL p90, CRYSTALCP p104-105, HGS p62, MAHACOAL p90-91).
- Bombay Coated and Special Steels publishes no headline EBITDA, so its EBITDA item states the formula in the question (PBT + finance costs + D&A = Rs 890.97 million) and its margins are derived from the restated P&L (p91); CRYSTALCP and MAHACOAL PAT/EBITDA margins are defined against total income in their RHPs.
- Offer size in rupees is a deliberate second trap for four IPOs: the price band is `Rs [●]`/`Rs [?]`, so only BCSSL (fresh issue up to Rs 1,830.57 million) has a rupee figure.
- Corrected during verification: `MAHACOAL-02` FY26 PAT is Rs 106,981.20 million (the earlier draft transcribed the FY24 column).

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
- Resume claims and their sources/math live in docs/RESUME_NOTES.md (field recall +45% relative, chatbot 42.5% -> 91.25%, hold-out 95%, RAGAS context recall 0.917).
