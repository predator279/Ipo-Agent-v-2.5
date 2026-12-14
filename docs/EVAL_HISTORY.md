# Eval history: how the numbers were earned

A start-to-now account of the evaluation work on the IPO RAG chatbot and the
extraction pipeline. Every figure below comes from `docs/RESULTS.md` (cited by
section or run name) or from `docs/DECISIONS.md` (cited by D-ID). Nothing here
is new data. Where RESULTS.md is unclear, it is listed at the end under
"Open questions / inconsistencies".

Related file: `docs/RESUME_NOTES.md` (which resume claim maps to which result).

## 1. Summary

- Chatbot accuracy, `manual_judge` on the 80-item tuning set: **34/80 (42.5%)**
  in Run 1 (widened) to **73/80 (91.25%)** in Run 9b (RESULTS: "Run 1 (widened)",
  "Run 9 / 9b").
- Hold-out, 20 sealed items: **19/20 (95.0%)** (Slice 7a). The answers came from
  the fallback model `gemini-3.1-flash-lite`, not the tuning model (D-052).
- Retrieval and answer-quality diagnostics on Run 9b (R-014, own metrics): hit
  rate 0.912, MRR 0.690, context recall 0.909, context precision 0.505,
  faithfulness 0.981.
- RAGAS on the same file (R-015): context recall 0.917, context precision 0.505,
  faithfulness 0.688. RAGAS faithfulness is not trusted here (D-051).
- Extraction field recall (does the golden figure reach the LLM's context):
  **31/62 to 45/62** (R-016a), no LLM calls.
- The 42.5% to 91.25% gain comes from the whole rebuild (parsing, ingest fixes,
  hybrid search, top-12, query rewrite, reranker). It is not one change.

## 2. How we evaluate

### Golden set

- 5 IPOs: BLS Polymers, Bombay Coated and Special Steels (BCSSL), Crystal Crop
  Protection, HGS India, Mahanadi Coalfields.
- 80 `tuning` items: 51 numeric, 19 qualitative, 10 unanswerable (Run 1).
- 20 sealed `holdout` items, run once in Slice 7a: 11 numeric, 5 qualitative,
  4 unanswerable (Slice 7a table).
- Item types: numeric, qualitative, derived (a computed figure, for example
  BCSSL-12; R-014 reports 5 of these), unanswerable (traps such as blank price
  bands).
- `page_ref` lists the RHP pages that carry the answer. It was widened on
  2026-12-04 to every page with the exact figure or phrase ("Run 1 (widened)").
- Two references were corrected later (D-039): BCSSL-12 and HGSINDIALT-15. Runs
  from Run 8 on use the corrected set; older runs were re-scored on those two
  items for `manual_judge` only.

### Metrics

| Metric | What it is | Role |
|---|---|---|
| `manual_judge` | Every answer read by hand (drafted by Claude, checked by the user) against the reference and `page_ref` | **Primary** (D-021, D-023) |
| `retrieval_recall@8` | Any of the retrieved chunks is from a `page_ref` page (RESULTS "Metrics") | Diagnostic, a lower bound |
| `numeric_match` | Expected figure appears in the answer, same unit and fiscal year | Diagnostic, has known misses |
| `judge_pass` | One LLM-judge call on qualitative and unanswerable items | Run 1 only |
| D-027 three-step check | Numeric items only: step 1 figure indexed and readable, step 2 figure in a retrieved chunk, step 3 answer correct. Gives the failure stage (retrieval, parsing, generation) | Diagnostic, 0 LLM tokens for steps 1-2 |
| R-014 own RAG metrics | hit rate, MRR, citation correctness (from `page_ref`); context recall, context precision, faithfulness (LLM judge) | Diagnostic (D-043) |
| R-015 RAGAS | RAGAS 0.4.4 context recall, precision, faithfulness | Diagnostic only (D-043, D-051) |

`unanswerable` must stay at 1.000 in every run. It is a regression guard.

### Keep/drop rules

Applied to deltas, never to one run's absolute number (RESULTS header, D-023).

| Change type | Rule |
|---|---|
| Parsing | `manual_judge` >= -2 pp (a parse change must not hurt) |
| Hybrid retrieval (R-005) | `manual_judge` >= +10 pp, p95 latency delta <= +500 ms |
| Top-k (R-012) | `manual_judge` >= +5 pp, p95 latency delta <= +1,000 ms |
| Reranker, first trial (R-006) | +5 pp and latency <= +1,000 ms (D-023); D-037 dropped it on latency |
| Reranker, re-trial (D-042) | `manual_judge` >= +3 pp vs Run 8/8b average, read with D-029 |
| All | `unanswerable` 1.000; errored items excluded from both sides (D-023) |

D-029 reads a miss smaller than the run-to-run spread (about 1 item) as a tie
and uses D-027 steps 2 and 3 to break it.

### Models

- Answer model for eval runs: `gemini-3.5-flash-lite`, fallback
  `gemini-3.1-flash-lite` (D-013). D-011 had pinned 3.1, but 3.1 returned
  sustained 503 errors on 2026-12-03.
- Judge for Run 1 `judge_pass`: `gemini-3.5-flash-lite`. R-014/R-015 judge:
  `gemini-3.5-flash-lite` on key 2, key 3 on 429 (D-044, D-049).
- Claude spot-checks 15-20 judge verdicts per milestone (D-044).
- The hold-out used the fallback `gemini-3.1-flash-lite` (D-052). D-053 sets the
  later model policy (extraction 3.5 primary; chatbot 3.1 primary).

### Why hand grading became primary

Manual review of Runs 4 and 5 found the automatic evaluator wrong in both
directions ("Evaluator defects found by manual judging"):

- 1% tolerance accepted `13.42%` for a `13.33%` reference (BLSPOLY-12).
- Year was not tied to the figure: CRYSTALCP-12 quoted 14.47% for FY25 and
  11.72% for FY26, and scored 1.0 for an FY26 reference of 14.47%.
- A "Nil" reference scored 0 when the answer said "₹0 (Nil)" (HGSINDIALT-15).

D-021 made manual judging primary and required per-item verdicts in every run
artifact. Slice 6i fixed the evaluator. Re-scored read-only, the fixed
evaluator agreed with hand verdicts on 51/51 for Run 4 (old evaluator 47/51) and
48/51 for Run 1 (Slice 6i table).

## 3. Timeline

`manual_judge` is correct items over scorable items. Run 2 onward is on all 80.
Dates are from the RESULTS headings.

| Run / slice | Date | What changed | `manual_judge` | Recall or other key metric | Decision |
|---|---|---|---|---|---|
| Run 1 `baseline` | 2026-12-03 | Dense MMR k=8, `exp_base_*`, 13,557 chunks | `judge_pass` 15/29 (0.517); `numeric_match` 19/51 (0.372) | `retrieval_recall@8` 8/80 (0.100), original single `page_ref` | Baseline. Model note D-013 |
| Run 1 (widened) | 2026-12-04 | `page_ref` widened; no LLM re-run | **34/80 (0.425)** | recall 34/80 (0.425) | New baseline |
| Run 4 `full_parse` | 2026-12-04 | `DROP_TOC_FILTER=true`, 200-char overlap, 16,669 chunks | 33/80 (0.413) | recall 35/80 (0.438); numeric 16/51 | Not promoted; flag stays off |
| Run 5 `table_parse` | 2026-12-05 | `_repair_table` fix (D-016), 18,510 chunks | 35/77 (0.4545); 3 transport errors excluded | recall 45/77 (0.5844) | Keep (+3.9 pp vs Run 4, D-023) |
| Slice 6i | 2026-12-06 | Evaluator fixes, per-item verdicts in artifacts (D-021) | no new run | Re-scored numeric: Run 1 19 to 16/51; Run 5 13 to 15/48 | Done |
| Run 6 `ingest_fix` | 2026-12-08 | Slice 6j ingest fixes, page labels (D-025/26/28), 23,168 chunks | 33/77 (0.4286) | recall 0.6104; step 2: 19/51 | See 6b |
| Run 6b | 2026-12-08 | Same, second run | 36/79 (0.4557) | recall 0.6329 | Keep (D-029): avg -2.05 pp inside spread |
| Slice 6k `header_fix` | 2026-12-09 | Header and unit fixes, `exp_hdr_*` (D-031/32) | no answer run | Step 1 readable 41 to 42/51 | Kept; Run 7 held for user OK |
| Slice 4a | 2026-12-09 | fastembed 0.2.7 to 0.9.1 | n/a | Dense cosine 1.000000 vs old; RSS 325 MB | Pass |
| Slice 4b | 2026-12-09 | `exp_hyb_*` (dense + BM25); retrieval-only 3-way (D-034/35) | n/a | Step 2: dense+MMR 15, dense 13, **hybrid 24** /51; page hit 48 to 61/80 | Hybrid wins on retrieval |
| Run 2 / 2b `hybrid` | 2026-12-09 | Hybrid RRF top 8 | **47/80, 47/80 (0.5875)** | recall 0.7625; step 2 24/51 | Keep (+15.1 pp, R-005) |
| Slice 5a | 2026-12-09 | Reranker variants, MMR, top-k screen | n/a | Reranker step 2 top 8: 25-28 vs hybrid 24; hybrid top 12: 30 | Reranker dropped (D-037) |
| Run 3 / 3b `hybrid12` | 2026-12-09 | Hybrid top 12 | **55/80, 53/80 (0.6875 / 0.6625)** | recall@12 0.80; step 2 30/51 | Keep (+8.8 pp, R-012, D-037) |
| Run 8 / 8b `rewrite` | 2026-12-09 | Query rewrite on (name dropped, `FYxx` expanded); golden fix D-039 | **71/80, 71/80 (88.75%)** | Step 2 30 to 39/51; page hit 64 to 67/80 | Keep (D-038, D-040) |
| Slice 5d screen | 2026-12-09 | Reranker on today's path, retrieval only | n/a | Step 2 40 to 43/51 (pool holds 45) | Led to Run 9 |
| Run 9 / 9b `rerank12` | 2026-12-09 | Reranker re-trial: pool 24, MiniLM-L-12, keep 12 | **73/80, 73/80 (91.25%)** | Step 2 43/51; step 3 45 and 41 | Keep (D-042; user, 2026-12-10) |
| R-014 | 2026-12-12 | Own RAG metrics on Run 9b file | n/a | context recall 0.909, precision 0.505, faithfulness 0.981, hit rate 0.912, MRR 0.690 | Diagnostic (D-043) |
| R-015 | 2026-12-12 | RAGAS on same file | n/a | context recall 0.917, precision 0.505, faithfulness 0.688 | Faithfulness not reliable (D-051) |
| Slice 7a hold-out | 2026-12-12 | One pass, 20 sealed items, Run 9 setup | **19/20 (95.0%)** | recall@k 0.60; citations 43/43 | Recorded (D-052) |
| R-016a | 2026-12-13 | Extraction on shared hybrid search, D-055 queries | n/a (no LLM) | Field recall 31 to **45**/62 | Keep rule met |
| R-016 management | 2026-12-13 | 7 short queries, k=8 (D-056) | n/a (no LLM) | Golden promoters 9/17 to 17/17 | Kept (D-056) |
| R-016b smoke | 2026-12-13 | One IPO (BLS) end to end, twice | n/a | 7 of 14 golden figures in profile (first); promoters 0 to 5/5 (rerun) | Informational |
| R-017a | 2026-12-13 | NSE-first offer fields (D-057/58) | n/a | 14 offer fields filled on all 5 IPOs | Applied; web values unverified |
| R-016b re-extraction | 2026-12-13 | Re-extract 10 older profiles | n/a | Offer fields rise on all 10 | Risks kept old at that point (D-061) |
| R-018 | 2026-12-13 | Risk stage: 10 short queries, k=8 (D-062) | n/a (no LLM check) | Risk pages 13-26 vs 1-3 per IPO | Kept |
| R-019 | 2026-12-13 | Strengths stage: 8 queries, k=8 (D-063) | n/a | Section reached 5/5 vs 2/5 | Kept; saved for 15 of 16 |
| D-064 re-run | 2026-12-13 | Third-person rule in risk and strength prompts | n/a | First-person risks 278/296 to 0/285 | Saved |

## 4. Narrative by phase

### 4.1 Baseline and the recall problem (Run 1)

The first run was weak: `retrieval_recall@8` 8/80 and `numeric_match` 19/51.
Widening `page_ref` (RHPs repeat tables in several places) showed the real
recall was 34/80, and `manual_judge` 34/80 (42.5%). Observations from Run 1:
recall, not the answer model, was the weak lever; unanswerable was already
10/10; mean latency was 12.4 s. This is the number all later gains are measured
from.

### 4.2 Parsing (Runs 4 and 5)

- Run 4 indexed every page (no TOC filter): 23% more chunks, recall +1.25 pp,
  `manual_judge` -1.25 pp, numeric answers down 3 items. Not promoted.
- A table audit then found 31.1% of table chunks had figures folded into column
  names (HGS 62%). Cause: newlines were collapsed before header detection
  (D-016). The `_repair_table` fix cut flagged chunks to 78/1,296 (6.0%), mostly
  false positives from year columns.
- Run 5: recall 0.438 to 0.5844, `manual_judge` 35/77, qualitative 11/19 vs 7/19.
  Numeric did not improve (14/48), so finding the page more often had not yet
  turned into reading the right figure.

### 4.3 Evaluator fixes (Slice 6i)

Covered in section 2. Result: evaluator now agrees with hand verdicts on Run 4
(51/51). Run 5 per-item hand verdicts were never saved, so it cannot be
re-checked item by item.

### 4.4 Ingestion fixes (Runs 6/6b, Slice 6k)

Slice 6j fixed the table-page check (missed table pages 1,104 to 18), the
`_repair_table` crash (70 to 0), page numbering and printed page numbers, and
put page labels into the prompt. Process measures improved: step 1 readable
24 to 41/51, recall replay 45 to 50/80, citation accuracy 46% to 100%.
Answer quality did not rise: 33/77 and 36/79 vs Run 5's 35. D-029 kept it as
the average (-2.05 pp) is inside the ~1-item spread. The failure stages of the
37 wrong numeric answers were retrieval 26, parsing 8, generation 3, so
retrieval became the main bottleneck. Slice 6k then fixed header assignment and
unit stamping (339 wrong `%` units to 3).

### 4.5 Hybrid retrieval (Slices 4a, 4b, Runs 2/2b)

- Slice 4a upgraded fastembed so `Qdrant/bm25` is available. Dense embeddings
  were bit-identical (cosine 1.000000).
- Slice 4b compared retrieval only. Hybrid (24 dense + 24 BM25, RRF, top 8)
  found the figure on 24/51 numeric items vs 15 for dense+MMR. MMR itself was
  net -2.
- Runs 2/2b: 47/80 twice (D-029 average +15.1 pp over Run 6/6b). Kept.
- Loss to note: 5 items that were right before went wrong (for example
  BLSPOLY-06, HGSINDIALT-01).

### 4.6 Reranker trial, dropped (Slice 5a, D-037)

FlashRank MiniLM-L-12 on a 24-chunk pool raised step 2 from 24 to 28/51 but cost
+1.5 to +2.6 s per query and up to ~2,300 MB of memory. Smaller or faster
variants lost the gain (TinyBERT +60 ms but 26; 256-token cap 25). Classic MMR
on the hybrid pool hurt (14-19). So the reranker was dropped, code left behind
`ENABLE_RERANKER`. The same screen showed hybrid top 12 gave step 2 of 30.

### 4.7 Top-k 12 (Runs 3/3b)

Sending 12 chunks instead of 8: 55 and 53 of 80 (average +8.8 pp), latency
lower. Kept under R-012.

### 4.8 Query rewrite (Runs 8/8b)

The search query drops the IPO's own name and expands `FYxx`. Step 2 rose
30 to 39/51. `manual_judge` 56/54 to 71/71 (88.75%) on the corrected golden
set. Costs: entity confusion on CRYSTALCP-02/-05 (subsidiary or LLP figures rank
higher once the name is dropped; parked). p95 latency 14.2 s in 8b missed the
+1 s gate by 0.2 s because of three one-off slow model calls; user kept the
rewrite (D-040).

### 4.9 Reranker re-trial, kept (Slice 5d, Runs 9/9b, D-042)

On the new path the reranker used the rewritten query, length-sorted batches of
4, pool 24 keep 12. Step 2 went 39 to 43; `manual_judge` 71 to 73 (+2.5 pp).
That is 0.4 item short of the +3 pp line, so D-029 steps 2 and 3 decided.
Rerank time was 863 ms mean and p95 1,193 ms on a quiet dev PC: a marginal miss
of the +1,000 ms p95 limit, accepted by the user on 2026-12-10. Azure CPU
latency is not yet verified.

### 4.10 RAG metrics and RAGAS (R-014, R-015)

Own metrics on the Run 9b file show context recall 0.909 and faithfulness
0.981. Agreement with `manual_judge` (metric >= 0.5 counts as pass): own context
recall 0.9714, RAGAS context recall 0.9429, own faithfulness 0.9125, RAGAS
faithfulness 0.6375. Context precision agreed only 0.5571 (own) and 0.5286
(RAGAS), and was not hand-checked. RAGAS faithfulness gave 0.0 to 18 answers
that pass by hand. Claude's spot-check of 20 items: context recall 20/20
plausible, faithfulness 14/20 agree. RAGAS faithfulness is therefore diagnostic
only (D-051); R-014 faithfulness is used.

### 4.11 Hold-out (Slice 7a)

One pass on 20 sealed items: 19/20 (numeric 10/11, qualitative 5/5,
unanswerable 4/4). The tuning set was not overfit (hold-out not below Run 9b),
but each item is 5 pp. The one miss, BLSPOLY-14 (total equity), is a retrieval
failure: the expected 9,493.40 lakhs was not in the 12 retrieved chunks. The
extraction smoke later got that figure right.

### 4.12 Extraction pipeline (R-016 to R-019, D-064)

The chat metrics do not cover profile extraction, so a no-LLM check was used:
does the golden figure reach the stage's context?

- R-016a: setups a (legacy dense) 31, b (`v2_` langchain-qdrant hybrid, old
  queries) 12, c (shared hybrid, old queries) 14, d (shared hybrid, D-055 short
  queries, 8 per query) **45** of 62. Setup b scoring below a is a real
  regression of the pre-R-016 code after the cutover. Nothing found by a or b
  was missed by d.
- Management (D-056): golden promoter names in context 9/17 to 17/17. First
  smoke run: promoters 0; rerun after D-056: 5/5.
- R-017a: NSE-first offer fields reached 14/14 on all five golden IPOs.
- R-018: risk stage reads 13-26 Risk Factors pages vs 1-3, so risks rose to
  15-23 per golden IPO (bar 10).
- R-019: strengths section reached on 5/5 IPOs vs 2/5.
- D-064: first-person phrasing removed (278/296 risks and 64/103 strengths to 0).

## 5. Caveats

- **Golden set corrected mid-way (D-039).** BCSSL-12 and HGSINDIALT-15 were
  fixed. Run 8/8b, 9/9b and the hold-out use the corrected set. Runs 2 and 3 were
  re-scored on BCSSL-12 (Run 2: 47 to 48; Run 3: 55/53 to 56/54), and
  HGSINDIALT-15's effect on earlier runs is not stated. Automatic metrics in older
  run files still use the old references. A full `page_ref` audit was planned
  before Slice 7a.
- **Sets are small.** 80 tuning items, 20 hold-out items. One item is 1.25 pp
  on tuning and 5 pp on hold-out. Run-to-run spread is about 1 item (D-029),
  and was 0 in Runs 2/2b but 2 in Runs 3/3b.
- **Different denominators.** Run 5 and Run 6 had errored items, so they are
  scored on 77 or 79. D-023/D-029 compare on the items scorable in all runs.
- **Hand grading is by one reviewer.** Claude drafted verdicts and the user
  checked them. Borderline calls exist (BLSPOLY-16, MAHACOAL-15, HGSINDIALT-02).
- **RAGAS faithfulness disagrees with hand grading.** 0.688 RAGAS vs 0.981 own;
  spot-check 14/20; 18 manual passes scored 0.0 (D-051).
- **Judge is the answer model family.** Self-grading bias is possible (D-044),
  which is why Claude spot-checks.
- **Hold-out ran on the fallback model** `gemini-3.1-flash-lite` (D-052), while
  Run 9b used `gemini-3.5-flash-lite`. It is not like-for-like, though 3.1 is the
  prod chat model. The hold-out R-014 judged metrics were pending when it was
  written.
- **Latency is from a loaded dev PC.** Rerank p95 and end-to-end p95 (24 / 47 s)
  are not clean reads; Azure CPU is NEEDS VERIFICATION.
- **Extraction recall measures context, not final values.** 45/62 means the
  figure reached the LLM, not that the profile is right. The R-016b smoke on one
  IPO found 7 of 14 golden figures in the profile.
- **D-055 queries were chosen with all 62 items in view**, so the 11 hold-out
  items are not fully unseen (hold-out 7 to 8).
- **The 42.5% to 91.25% gain is the whole rebuild**, not any single change. The
  largest single-step moves in the table are hybrid (+15.1 pp) and rewrite
  (+20 pp), but these depend on the earlier parsing and ingest work.
- **Web-filled offer fields are not verified** (R-017a: BLSPOLY promoter holding
  71.53 vs RHP 66.65 cannot both be right).

## 6. Reproduce

- Commands: the "Reproduce" section of `docs/RESULTS.md` (baseline through
  `rewrite`). Add `--limit N` for a smoke run.
- Run artifacts: `eval/runs/<mode>-<timestamp>.json` with hand verdicts in
  `eval/runs/manual_verdicts-*.json`.
- Key files: `baseline-20261203T203717.json` (Run 1),
  `hybrid-20261209T125609.json` (Run 2), `hybrid12-20261209T151532.json` (Run 3),
  `rewrite-20261209T164535.json` (Run 8),
  `rerank12-20261209T234644.json` (Run 9b; used for R-014/R-015),
  `holdout-20261212T225655.json` (Slice 7a).
- Own metrics: `.venv\Scripts\python -m eval.rag_metrics --run <file>` (command
  shown in the Slice 7a section).
- Extraction: `.venv\Scripts\python -m eval.extraction_field_recall` (R-016a);
  `eval.risk_coverage` (R-018; add `--section strengths` for R-019); outputs in
  `eval/runs/extraction_field_recall.json`, `risk_coverage.json`,
  `strength_coverage.json`.

## 7. Open questions / inconsistencies

1. **Reproduce section is incomplete.** It stops at `--mode rewrite`. There is
   no command for `rerank12` or `holdout`, and none for R-014/R-015
   (`eval.rag_metrics` appears only in a Slice 7a note; no RAGAS command is
   written down).
2. **Run 9 verdicts "not yet checked by the user"** (Run 9 section), while the
   decision paragraph says the user kept it on 2026-12-10. It is unclear whether
   the 73/80 verdicts were fully user-checked.
3. **Run 7 does not appear.** Slice 6k says Run 7 is due per D-031, "held for
   the user's OK". RESULTS has no Run 7 section. Whether it was run or skipped is
   not stated.
4. **Run 1 `manual_judge` 34/80 equals recall 34/80.** The numeric hand verdicts
   for Run 1 (BLSPOLY-12, CRYSTALCP-12, MAHACOAL-02) were copied from the old
   evaluator and are left undecided (Slice 6i). Run 1 is 19 on `numeric_match`
   but 16/51 with the fixed evaluator; the baseline `manual_judge` may move
   by up to 3 items. On the 77-item common set Run 1 is 33 (0.4286).
5. **Rule thresholds vary.** The reranker rule is +5 pp in D-023, but D-042 uses
   +3 pp for the re-trial. Run 9's +2.5 pp is a pass only through the D-029 tie
   band and steps 2/3.
6. **Golden-set correction dates.** Run 8 (2026-12-09) says the user found the
   wrong references while checking Run 8, but the D-039 paragraph says the audit
   corrected the item on 2026-12-11, "after Runs 2-9 were scored". Run 8 is
   labelled "corrected golden set" and Run 3/3b show two numbers (55/53 in the
   Run 3 section, 56/54 in the Run 8 comparison). Both are in RESULTS.
7. **Numeric counts differ between tables.** The 80-item set has 51 numeric
   items in Runs 1-9, but R-014/R-015 show numeric n=46 plus derived n=5.
   Presumably derived items are split out; RESULTS does not say so.
8. **Hold-out `retrieval_recall@k` 0.60** reads low for a 19/20 result; RESULTS
   explains it as single-page `page_ref` on the hold-out, so it is not a quality
   signal.
9. **R-017a check bug.** HGS was checked against a collection name that does not
   exist, so its RHP column is 0. The "14 fields on all five" result holds, but
   the "RHP only" baseline for HGS is not meaningful.
10. **R-016b first smoke**: which of 3.5 or 3.1 answered was not logged.
11. **Docling gate (R-007/R-011)** needs table-specific recall. Run 4 could not
    evaluate it, and no later section says it was evaluated.
12. **D-033 revisit trigger** (Slice 4b: `exp_hdr_` lost items vs `exp_ing_` with
    the dense retriever, 19 to 15) is marked "open for the user". Its resolution
    is not recorded in RESULTS.
13. **Not verified by me:** D-038 and D-040 (rewrite), D-053, D-061 and D-058
    are cited by ID from RESULTS headings; I did not quote their text here.
