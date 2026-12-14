# Resume claims — where each number comes from

Every figure on the resume must trace to a measured result in `docs/RESULTS.md`.
Use this file to answer "how did you measure that?" in an interview.
For the full start-to-now evaluation story (every run, what changed, keep/drop decisions), see `docs/EVAL_HISTORY.md`.

## Bullet 1 — "increasing field recall by 45%"

- **Source:** `docs/RESULTS.md`, section "Slice R-016a — extraction on the shared hybrid search" (2026-12-13). Script: `eval/extraction_field_recall.py`; rows in `eval/runs/extraction_field_recall.json`. 0 LLM calls.
- **What "field recall" means:** for the 5 golden IPOs, the script builds the exact context the extractor's offer and financials stages send to the LLM, and checks whether each golden figure is present in it. 62 numeric/derived golden items with a figure.
- **Before:** setup (a) — legacy dense collection, old long queries, k=6 (extraction before the cutover): **31/62 = 50.0%**.
- **After:** setup (d) — `v2_` shared hybrid search, D-055 queries, 8 chunks per query (R-016): **45/62 = 72.6%**.
- **The math:** 45 / 31 = 1.4516 → **+45% relative**. Absolute gain: 72.6% − 50.0% = **+22.6 pp (~23 pp)**.
- **What changed between before and after:** hybrid retrieval (dense BGE-small + BM25 via RRF) for extraction, short per-field queries (D-055), more chunks per query, plus the parsing fixes already in the `v2_` index (table-aware chunking, header fixes).
- **Honest caveats (say them if asked):**
  - It is a *relative* increase. Do not round to 50%.
  - It measures whether the figure reaches the LLM's context, not the final extracted value's accuracy.
  - Small set: 5 IPOs, 62 figures. The D-055 queries were chosen with all 62 items in view, so the 11 hold-out items are not fully unseen (hold-out: 7 → 8).
  - Found by the old setups but missed by the new one: none.

## Bullet 2 — chatbot accuracy and RAGAS

- **Accuracy 42.5% → 91.25%:** `manual_judge` on the 80-item tuning set. Baseline: Run 1 (widened), 34/80. Final: Run 9b `rerank12`, 73/80. Source: `docs/RESULTS.md` Run 1 (widened) and Run 9 / 9b.
- **95% on held-out set:** Slice 7a hold-out run, 19/20 sealed items, same setup as Run 9. Caveat: answers came from fallback `gemini-3.1-flash-lite` (D-052), not like-for-like.
- **0.917 RAGAS context recall:** R-015, on `rerank12-20261209T234644.json`, n=70, ragas 0.4.4, judge `gemini-3.5-flash-lite`. Diagnostic metric (D-043).
- **Caveat:** the 42.5% → 91% gain came from the whole rebuild (parsing fixes, hybrid retrieval, top-12, query rewriting, reranker), not retrieval alone.

## Claims deliberately NOT used

- "Skipping ~80% of boilerplate" via TOC filtering — no longer true (D-006 dropped TOC page filtering).
- "Zero-downtime" — never measured.
