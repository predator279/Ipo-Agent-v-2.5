# Results

Every eval run appends one row. The keep/drop rules in `docs/PLAN.md` are applied
to the deltas in this file, never to a single run's absolute numbers.

Harness: `eval/run_eval.py` (`--mode`, `--local`), evaluators in `eval/evaluators.py`.
Raw per-item output: `eval/runs/<mode>-<timestamp>.json`.

## Metrics

| Metric | What it counts | Judge tokens |
|---|---|---|
| `retrieval_recall@8` | any of the 8 retrieved chunks carries `metadata.page` ∈ the item's `page_ref` | 0 |
| `numeric_match` | the expected figure appears in the answer, in the same unit and fiscal year (page citations ignored) | 0 |
| `judge_pass` | one LLM-judge call on qualitative + unanswerable/trap items | 1 per item |

## Runs

### Run 1 — `baseline` on `exp_base_*` (2026-12-03)

| Field | Value |
|---|---|
| Mode / split | `baseline` / `tuning` (80 items: 51 numeric, 19 qualitative, 10 unanswerable) |
| Collection | `exp_base_<ipo_name>` (5 golden-set IPOs) |
| Generation model | `gemini-3.5-flash-lite` (provisional — see note below) |
| Judge model | `gemini-3.5-flash-lite` |
| Retrieval | prod dense MMR, `k=8`, `fetch_k=24`, `lambda_mult=0.6` (Slice 2b code, unchanged) |
| Pacing | 6 invokes/min (~12–14 model calls/min) |
| Backend | `local` (no LangSmith) |
| Items scored | 80 / 80, 0 errors |
| **`retrieval_recall@8`** | **0.100** (8/80) |
| **`numeric_match`** | **0.372** (19/51) |
| **`judge_pass`** | **0.517** (15/29) |
| Latency (mean / p50 / max) | 12,362 / 11,699 / 32,956 ms |
| Wall clock | 1,239 s (20.7 min) |
| Artifact | `eval/runs/baseline-20261203T203717.json` |

Breakdown by item type:

| Type | n | `retrieval_recall@8` | `numeric_match` | `judge_pass` |
|---|---|---|---|---|
| numeric | 51 | 0.059 | 0.373 | — |
| qualitative | 19 | 0.105 | — | 0.263 |
| unanswerable / trap | 10 | 0.300 | — | 1.000 |

`retrieval_recall@8` by IPO: HGS India 0.25 · Mahanadi 0.12 · BLS Polymers 0.06 ·
Bombay Coated 0.06 · Crystal Crop 0.00.

**Provisional-model note (D-013).** D-011 pinned `gemini-3.1-flash-lite` for
answers, but on 2026-12-03 it returned sustained `503 UNAVAILABLE` (Google-side
capacity) for 15+ minutes while `gemini-3.5-flash-lite` answered in 0.5–4 s. With
the user's approval the baseline runs on 3.5 with 3.1 as an automatic fallback.
Cross-slice deltas stay valid as long as later runs use the same model; the run
JSON records the model that actually answered. A canonical 3.1 baseline is still
owed once 3.1 is reliably available.

## Observations

- **Recall is the weak lever, not the answer model.** Only 8 of 80 items retrieved
  a chunk from a referenced page, and the numeric subset is 3/51. This matches
  D-001's diagnosis: dense MMR `k=8` under-retrieves `[TABLE]` chunks. Slices 4
  (hybrid) and 5 (reranker) target exactly this number, and the keep rule
  (`>= +10 pp`) is measured on it.
- **Correct answers still happen without a recall hit.** `BLSPOLY-01` returned
  `₹34,942.83 lakhs` correctly from page 362, while `page_ref` is `[89]`. RHPs
  repeat the same tables in the summary and the notes, so `retrieval_recall@8`
  measures "found *the* verified page", not "found the fact anywhere". Treat it as
  a lower bound on retrieval quality — it never overstates.
- **Numeric accuracy (0.373) is below the qualitative judge pass rate.** Typical
  misses are the wrong fiscal-year column and a stated refusal when the table was
  present but not retrieved.
- **Unanswerable items are 10/10.** The traps (blank price bands, `Rs [●]` offer
  sizes) are refused correctly today, so this metric has no headroom to improve
  and is mainly a regression guard: it must stay at 1.000.
- **Latency headroom.** Mean 12.4 s is dominated by two sequential model calls
  (question rewrite + answer) plus retrieval, not by Qdrant.

## Caveats

- The judge is a single call per item with a fixed prompt, not human-labelled
  ground truth. Judge verdicts are reproducible only for the same model.
- `numeric_match` accepts the expected figure anywhere in the answer with a 1%
  tolerance; it does not check that the answer's surrounding reasoning is right.
- `numeric_match` only strips `FY` labels, calendar dates and page citations
  before comparing. A figure quoted in a different but equivalent unit (crore vs
  lakh) counts as a miss by design.
- The 20 `holdout` items have not been run at all; they stay sealed for Slice 7a.

### Run 1 (widened) — `page_ref` widened to every page carrying the exact figure (2026-12-04)

The original Run 1 (above) kept a single authoritative page per item. Following
the verified widening pass, `page_ref` now lists every page that carries the
exact expected figure (numeric items) or the exact expected phrase (qualitative
items); unanswerable items keep their original verified page. Run 1 LLM calls
were not rerun; only `page_ref` and `recall` were recomputed.

| Field | Value |
|---|---|
| Items scored | 80 / 80 |
| **`retrieval_recall@8`** | **0.425** (34/80) — was 0.100 (8/80) |
| **`numeric_match`** | **0.372** (19/51) — unchanged |
| **`judge_pass` (LLM, qualitative + unanswerable)** | **0.517** (15/29) — unchanged |
| **`manual_judge` (all 80, assistant-reviewed)** | **0.425** (34/80) |
| Artifact | `eval/runs/baseline-20261203T203717.json` (updated in place) |

Breakdown by item type (widened):

| Type | n | `retrieval_recall@8` | `numeric_match` | `manual_judge` |
|---|---|---|---|---|
| numeric | 51 | 0.490 | 0.373 | 0.373 |
| qualitative | 19 | 0.316 | — | 0.263 |
| unanswerable / trap | 10 | 0.300 | — | 1.000 |

Note: widening `page_ref` makes recall a fairer measure of "did we find the
fact anywhere" rather than "did we find the one verified page". The keep/drop
rules in `docs/PLAN.md` still apply to deltas against this widened baseline.

### Run 4 — `full_parse` on `exp_parse_*` (2026-12-04)

`DROP_TOC_FILTER=true` (every page in Pass 1 + 200-char cross-page overlap) was
used to build five fresh `exp_parse_*` collections from the same RHPs. No LLM
judge ran (`--no-judge`); all 80 answers were graded by the assistant against the
reference answers and `page_ref`.

| Field | Value |
|---|---|
| Mode / split | `full_parse` / `tuning` (80 items: 51 numeric, 19 qualitative, 10 unanswerable) |
| Collection | `exp_parse_<ipo_name>` (5 golden-set IPOs) |
| Chunks indexed | 16,669 vs 13,557 in `exp_base_*` (+23%) — BLS 3,280 vs 2,669, BCSSL 3,446 vs 2,775, Crystal 3,784 vs 3,056, HGS 2,057 vs 1,672, Mahanadi 4,102 vs 3,385 |
| Page coverage | BLS now indexes pages 1..538 including pages 1 and 7, which the TOC-filtered cache lacked |
| Generation model | `gemini-3.5-flash-lite` (no fallback needed; 2 keys configured) |
| Judge | none — manual review of all 80 |
| Retrieval | prod dense MMR, `k=8`, `fetch_k=24`, `lambda_mult=0.6` (unchanged) |
| Pacing | 6 invokes/min |
| Items scored | 80 / 80, 0 errors |
| **`retrieval_recall@8`** | **0.438** (35/80) — baseline 0.425 (34/80) |
| **`numeric_match`** | **0.314** (16/51) — baseline 0.373 (19/51) |
| **`manual_judge` (all 80)** | **0.413** (33/80) — baseline 0.425 (34/80) |
| Latency (mean / p50 / max) | 10,178 / 10,201 / 20,375 ms |
| Wall clock | 821 s (13.7 min) |
| Artifact | `eval/runs/full_parse-20261204T225235.json` |

Breakdown by item type (manual judging):

| Type | n | `retrieval_recall@8` | manual pass |
|---|---|---|---|
| numeric | 51 | 0.412 (21/51) | 0.314 (16/51) — baseline 0.373 |
| qualitative | 19 | 0.474 (9/19) | 0.368 (7/19) — baseline 0.263 |
| unanswerable / trap | 10 | 0.500 (5/10) | 1.000 (10/10) |

Delta vs the widened baseline: recall **+1.25 pp**, manual judging **−1.25 pp**,
numeric **−5.9 pp**, qualitative **+10.5 pp**, unanswerable unchanged. Mean
latency fell 2,184 ms.

**Keep/drop reading (R-007).** Overall answer quality moved by one item, inside
the `>= -2 pp` tolerance, so the parse change is neither clearly kept nor clearly
dropped: recall improved marginally while numeric answers regressed by three
items. Indexing 23% more chunks also means every one of the k=8 slots now
competes with more noise, which matches the answers' dominant failure mode —
32 of the 51 numeric answers contain refusal language ("not present in the
provided excerpts"), several of them for figures that are indexed. Recommendation: leave `DROP_TOC_FILTER`
default `false` for prod and do not promote it on this evidence; the parse change
is available behind the flag if a later rerank/hybrid run benefits from the
wider index.

**Docling gate (R-007 / R-011).** The rule triggers a Docling spike when table
recall is below 85%. Page-level `retrieval_recall@8` is 0.438, but it is not a
table-specific measure, and the run artifact stores retrieved pages without
document types, so the 85% table gate cannot be evaluated from this run. It needs
a retrieval-only pass that records `metadata.type` for each retrieved chunk.

## Evaluator defects found by manual judging

**Fixed in Slice 6i (D-021); see "Slice 6i — evaluator fixes and re-score" below.**

Manual review caught two places where the deterministic numeric evaluator
overstates or understates correctness. Both are recorded here rather than fixed
silently:

- **1% relative tolerance is too wide for percentages.** `BLSPOLY-12` answered
  `13.42%` against a reference of `13.33%` and `numeric_match_py` scored it 1.0,
  because the tolerance is `max(1% of expected, 0.01)` = 0.13. For a rupee figure
  that is harmless; for a margin it accepts a wrong answer.
- **Year context is not enforced inside an answer.** `CRYSTALCP-12` quoted
  `14.47%` against FY25 and `11.72%` against FY26; the reference is 14.47% for
  FY26. The evaluator saw both 14.47 and the string `FY26` and scored 1.0.

`HGSINDIALT-15` is the mirror case: the reference is "Nil", the answer says
"₹0 (Nil)", and the evaluator scores 0 because there is no figure to compare.

## Run 5 — `table_parse` on `exp_tbl_*` (2026-12-05)

`_repair_table` (D-016) fixed the table-chunking pipeline before this run: the
root cause of header pollution was that `_clean_cell` collapsed newlines with
`re.sub(r"\s+", " ", ...)` BEFORE header detection, so a merged cell like
`"1,399.76\n-\n-"` became `"1,399.76 - -"` and `_is_header_row` saw a figure →
figures folded into column names (31.1% pollution, HGS 62%). The fix keeps
newlines through header detection (each cell LINE is tested), then unrolls a body
row whose cells carry N newline-separated lines into N logical rows. `_is_numeric_cell`
also strips internal spaces so pdfplumber artefacts (`"1 ,399.76"`, `"9 69.33"`)
are recognised.

The 5 `exp_tbl_*` collections were rebuilt with `--recreate` (DROP_TOC_FILTER=true,
EXP_MODE=true, TABLE_CHUNK_CHARS=1800, TABLE_MAX_MARKDOWN_COLUMNS=8). Rendering:
markdown when the table fits ≤8 columns, else long-form `Row label — Column: value (unit)`
per cell. MAHACOAL was the last to rebuild (after the Qdrant API-key rotation);
the other 4 were rebuilt earlier and verify clean (0 bad payloads, 0 broken part
sequences, vector dim=384, COSINE). Qdrant-direct pollution audit (scroll, table
chunks only, `metadata.columns` figure scan): BLS 0/25 (0.0%), BCSSL 16/303 (5.3% —
legacy year columns "2024/2025/2026" flagged, not merged-cell pollution),
CRYSTALCP 5/352 (1.4%), HGS 1/129 (0.8%), MAHACOAL 56/487 (11.5% — mostly year/
date columns; the real merged-cell pollution is ~0%). Total: 78/1296 (6.0%) vs
Run 4's pre-fix 504/1618 (31.1%); the residual is overwhelmingly false positives
from legitimate year and date columns.

No LLM judge ran (`--no-judge`); all 80 answers were graded by the assistant against
the reference answers and `page_ref`.

| Field | Value |
|---|---|
| Mode / split | `table_parse` / `tuning` (80 items: 51 numeric, 19 qualitative, 10 unanswerable) |
| Collection | `exp_tbl_<ipo_name>` (5 golden-set IPOs) |
| Chunks indexed | BLS 2,728 / BCSSL 4,275 / CRYSTALCP 5,451 / HGS 2,084 / MAHACOAL 3,972 = 18,510 (vs Run 4's 16,669 `exp_parse_*` and Run 1's 13,557 `exp_base_*`) |
| Table chunks (metadata.type=table) | BLS 25 / BCSSL 303 / CRYSTALCP 352 / HGS 129 / MAHACOAL 487 = 1,296 |
| Generation model | `gemini-3.5-flash-lite` (no fallback needed; 2 keys configured) |
| Judge | none — manual review of all 80 |
| Retrieval | prod dense MMR, `k=8`, `fetch_k=24`, `lambda_mult=0.6` (unchanged) |
| Pacing | 6 invokes/min |
| Items scored | 80 / 80, 3 errors (MAHACOAL-01, -04, -11: Gemini SSL handshake/read timeouts, transport only) |
| **`retrieval_recall@8`** | **0.5844** (45/77; 3 MAHACOAL errors excluded from recall) — Run 4 0.438 (35/80) |
| **`numeric_match`** | **0.2708** (13/48) — Run 4 0.314 (16/51) |
| **`manual_judge` (all 80)** | **0.4545** (35/77) — numeric 14/48=0.2917, qualitative 11/19=0.5789, unanswerable 10/10=1.0000; 3 MAHACOAL transport errors (MAHACOAL-01/-04/-11, Gemini SSL timeouts) excluded from the 77 scorable items |
| Per-IPO `manual_judge` | BLS 6/16=0.3750, BCSSL 6/16=0.3750, CRYSTALCP 5/16=0.3125, HGS 11/16=0.6875, MAHACOAL 7/13=0.5385 |
| Per-type (manual judging) | numeric 14/48=0.2917 — Run 4 0.314 (16/51); qualitative 11/19=0.5789 — Run 4 0.368 (7/19); unanswerable 10/10=1.0000 unchanged |
| Latency (mean / p50 / max) | 9,896 / 9,993 / 14,848 ms — Run 4 10,178 / 10,201 / 20,375 |
| Wall clock | 799 s (13.3 min) — Run 4 821 s |
| Artifact | `eval/runs/table_parse-20261205T174553.json` (the authoritative Run 5 run; 3 earlier partial runs with `--limit` were abandoned mid-build and are not the Run 5 result) |

Breakdown by item type (77 scorable items; recall and `numeric_match` recomputed
from the artifact on 2026-12-06, manual judging from the manual pass):

| Type | n | `retrieval_recall@8` | `numeric_match` | `manual_judge` |
|---|---|---|---|---|
| numeric | 48 | 0.5833 (28/48) | 0.2708 (13/48) | 0.2917 (14/48) |
| qualitative | 19 | 0.6316 (12/19) | — | 0.5789 (11/19) |
| unanswerable / trap | 10 | 0.5000 (5/10) | — | 1.0000 (10/10) |

The artifact stores recall and `numeric_match` per item but not the per-item
`manual_judge` verdicts; only the aggregates above exist (D-021 requires them in
the artifact from the next run on).

Per-IPO `retrieval_recall@8` (items with recall scored):

| IPO | n | recall mean |
|---|---|---|
| BLS Polymers Limited | 16 | 0.5000 |
| Bombay Coated and Special Steels Limited | 16 | 0.6875 |
| Crystal Crop Protection Limited | 16 | 0.5000 |
| HGS India Limited | 16 | 0.7500 |
| Mahanadi Coalfields Limited | 13 | 0.4615 |

**Deltas on the same 77 items (D-023).** The 3 errored MAHACOAL items
(-01/-04/-11) are excluded from both sides; Run 1 and Run 4 were recomputed from
their artifacts on those 77 items.

| Metric (77 items) | Run 1 baseline | Run 4 full_parse | Run 5 table_parse | Δ vs Run 4 | Δ vs Run 1 |
|---|---|---|---|---|---|
| **`manual_judge` (primary)** | 0.4286 (33) | 0.4156 (32) | **0.4545 (35)** | **+3.9 pp** | **+2.6 pp** |
| `retrieval_recall@8` (diagnostic) | 0.4286 (33) | 0.4286 (33) | 0.5844 (45) | +15.6 pp | +15.6 pp |
| numeric `manual_judge` (48) | 0.3750 (18) | 0.3125 (15) | 0.2917 (14) | −2.1 pp | −8.3 pp |
| unanswerable (guard) | 1.000 | 1.000 | 1.000 | 0 | 0 |

Latency −282 ms mean, −5,527 ms max vs Run 4. The 3 MAHACOAL errors are Gemini
SSL timeouts (transport), not data problems.

**Keep/drop reading (R-007, D-016, D-023).** The parsing rule is `>= -2 pp` on
`manual_judge` overall. Run 5 is +3.9 pp vs Run 4 and +2.6 pp vs the baseline, and
the unanswerable guard holds at 1.000, so the `_repair_table` fix is **kept**. The
hybrid `>= +10 pp` rule does not apply to a parsing slice; the +15.6 pp recall gain
is a diagnostic, not the keep criterion. The gains are small in absolute terms
(2–3 items) and come from qualitative answers (11/19 vs 7/19 in Run 4). Numeric
answers did **not** improve: 14/48 vs 15/48 in Run 4 and 18/48 in the baseline, so
finding the right page more often has not yet turned into reading the right
figure. That numeric gap is the open problem for the next slices (Slice 6j, D-024/D-025).

**MAHACOAL caveat.** The MAHACOAL re-ingest that produced Run 5 was run with
`--recreate` AFTER the Qdrant API-key rotation. It deleted the stale collection
(2,950 points — a transient duplicate from a lost previous PID) and rebuilt from a 4,058-chunk parsed-cache hit, uploading 4,058 and exiting `OK exp_tbl_Mahanadi
Coalfields Limited: 5166 points (chunks 4058)`. The on-disk pkl
`parsed_chunks_cache_exp_tbl/Mahanadi Coalfields Limited.pkl` was deleted before
this rebuild (the only MAHACOAL pkl deletion in this thread), so the Qdrant upload
was a FIRST-TIME parse — `_repair_table` was actually run on MAHACOAL's PDF here.
The 4 other exp_tbl pkls on disk were the post-fix parses used for Run 5 (mtimes
2026-12-05 01:14–01:40; their Qdrant collections carry the fixed-code results).
`get_collection` now reads MAHACOAL back at 3,385 points, which disagrees with the
5,166 in the rebuild log — scroll confirms 4,058 actual MAHACOAL records are
present (the points did land), so the discrepancy is Qdrant `get_collection` lag on
win32, not a lost upload. The 3 MAHACOAL errors (SSL
timeouts) and its lowest per-IPO recall (0.4615) are transport/quality issues
regardless. Bottom line: the Run 5 answers for MAHACOAL were answered against the
Qdrant collection that existed at run time, and the manual judge pass below judges
those answers directly; the pkl/cache inconsistency is a reproducibility nicety
not a results integrity problem. If a fully clean reproducible state is wanted,
delete `parsed_chunks_cache_exp_tbl/Mahanadi Coalfields Limited.pkl`, delete the
Qdrant collection, and re-run `--only MAHACOAL --recreate` so both the pkl and
Qdrant are rebuilt from the fixed code in one fresh pass.

## Slice 6i — evaluator fixes and re-score (2026-12-06)

`numeric_match_py` now (1) compares percentages at the answer's own precision and
never against a plain amount, (2) requires the matched figure to be tied to the
asked year — nearest year label in its table row or sentence, else the heading
line above, else (no year anywhere) only when it is the single distinct figure of
its kind, (3) matches a `Nil` reference to an answer saying nil / Rs 0, and
(4) ignores parenthetical working in the reference. Run artifacts now carry
per-item `manual_judge` / `manual_judge_comment` and a `manual_judge_*`
aggregate; `eval/apply_manual_judge.py` writes hand verdicts into a run.

Existing artifacts re-scored read-only with the fixed evaluator (numeric items,
errored items excluded):

| Run | old evaluator | fixed evaluator | agreement with hand verdicts |
|---|---|---|---|
| Run 1 baseline | 19/51 | 16/51 | 48/51 — the 3 disagreements (BLSPOLY-12, CRYSTALCP-12, MAHACOAL-02) are numeric verdicts that were copied from the old evaluator, not set by hand; left unchanged pending a user decision |
| Run 4 full_parse | 16/51 | 16/51 | **51/51** (old evaluator 47/51) |
| Run 5 table_parse | 13/48 | 15/48 | n/a — no per-item hand verdicts exist; hand total 14/48 |

Run 5's per-item manual verdicts were never recorded (the working file
`scratch/judge_run5_work.txt` is blank), so its 35/77 and 14/48 cannot be checked
item by item; from Run 6 on, verdicts go into the artifact (D-021).

## Run 6 / 6b — `ingest_fix` on `exp_ing_*` (2026-12-08, Slice 6j)

Re-ingest with the Slice 6j fixes (new table-page check, skip pages with tables
kept, `_repair_table` crash fix, printed page numbers stripped, 1-based pages,
D-025/D-026/D-028), page labels in the prompt (D-026), and the three-step check
(D-027). Same generation model (`gemini-3.5-flash-lite`), retrieval unchanged
(prod dense MMR, k=8). No LLM judge; all answers graded by hand, verdicts stored
in the artifacts (D-021). Run twice because Run 6 missed the keep line by
0.7 pp; retrieval is deterministic (a retrieval-only replay returned identical
chunk ids for all 77 Run 6 items), so 6 vs 6b differs only in the answers.

| Field | Value |
|---|---|
| Ingest | 5/5 RHPs OK, 0 extraction warnings; 23,168 chunks (BLS 5,505, BCSSL 4,584, Crystal 5,598, HGS 3,130, Mahanadi 5,351) |
| Page check recall on `spikes/table_gt/` labels | financial tables 36/36, any table 61/63; 3 of 81 no-table pages sent |
| Table pages missed by the page check (5 RHPs) | 18 (was 1,104); `_repair_table` crashes 0 (was 70) |
| Artifacts | `eval/runs/ingest_fix-20261208T184519.json` (Run 6), `eval/runs/ingest_fix-20261208T194929.json` (Run 6b), verdicts `eval/runs/manual_verdicts-ingest_fix-*.json`, step 1 `eval/runs/check_index-exp_ing_-20261208T182338.json` (Run 5: `check_index-exp_tbl_-20261208T170320.json`) |
| Errors | Run 6: 3 Qdrant read timeouts (BLSPOLY-09, BCSSL-07, CRYSTALCP-04); Run 6b: 1 (HGSINDIALT-16) |

Process (D-027 three-step check, numeric tuning items):

| Step | Run 5 `exp_tbl_` | Run 6 / 6b `exp_ing_` |
|---|---|---|
| 1 indexed (figure in a `page_ref` chunk) | 46/51 | 46/51 |
| 1 readable (row label + asked year beside it) | 24/51 | **41/51** |
| The 17 Run 5 misread items readable | — | 14/17 (not: BCSSL-12, HGSINDIALT-05, HGSINDIALT-15) |
| 2 page recall, retrieval-only replay | 45/80 | **50/80** |
| 2 figure in a retrieved chunk, replay | 16/51 | **19/51** |
| Citation accuracy (cited pages among retrieved) | 36/78 (46%) | **95/95 (100%)** both runs |

Run 6 failure stages of the 37 wrong numeric answers: retrieval 26 (figure
readable in the index but not in the top 8), parsing 8 (3 true misreads —
HGSINDIALT-05 EPS column shift, HGSINDIALT-06 wrong row, BCSSL-12; 5 figures that
exist only as computations or "Nil"), generation 3 (BLSPOLY-02, -05, -12).
Retrieval is now the main bottleneck (Slice 4). The recall gain is mostly the
parsing change (figure in a table chunk on the right page 43 vs 31), not the page
fix; the page fix shows in citation accuracy.

Output (`manual_judge`, D-023 primary metric):

| | Run 5 | Run 6 | Run 6b |
|---|---|---|---|
| All scorable | 35/77 (0.4545) | 33/77 (0.4286) | 36/79 (0.4557) |
| **73 items scorable in all three** | **35 (0.4795)** | **33 (0.4521), −2.7 pp** | **34 (0.4658), −1.4 pp** |
| Numeric / qualitative / unanswerable (all scorable) | 14/48, 11/19, 10/10 | 13/50, 10/17, 10/10 | 14/50, 12/19, 10/10 |

Run 5's answers to the items that errored in Run 6/6b (BLSPOLY-09, BCSSL-07,
CRYSTALCP-04, HGSINDIALT-16) were read and are all misses, so Run 5 keeps 35 on
the common set. Borderline hand verdicts, scored 0 in both runs: BLSPOLY-16
(quotes 8.6% but calls it overall growth, not CAGR) and BCSSL-06 (right three
names, given as directors, says no promoter section). BLSPOLY-12 is scored 0
against the 13.33% reference, which is still one of the three undecided baseline
items.

**Decision (D-029): keep.** Average of the two runs is −2.05 pp against the
−2 pp line, a miss smaller than the ~1-item run-to-run spread; the process steps
improved on every measure and the fixes remove real defects.

## Slice 6k (small) — `header_fix` on `exp_hdr_*` (2026-12-09, D-031, D-032)

Re-ingest with three fixes in `document_processor.py`: (1) a figure column with
no header takes the header pdfplumber put 1–2 grid columns away, and a top-row
group header ("April 30, 2026") covers its merged span; (2) a leading serial
column ("1", "(a)") is folded into the row label; (3) no money unit on %, EPS,
per-share or "(₹)" values, and no "%" added when the table writes its own.
The 18 table pages the page check skips were inspected: all boxed prose with
0 figures, no change. BCSSL-12 is a derived figure (open question), not parsing.

| Table chunks (5 RHPs) | Run 6 `exp_ing_` | `exp_hdr_` |
|---|---|---|
| Table chunks | 9,681 | 9,673 |
| With a `colN` column name | 2,049 (21%) | 1,525 (16%) |
| % value stamped with ₹ unit or `%%` | 339 | 3 |
| Row label is only a serial number | 533 | 193 |

| D-027 step 1 (51 numeric items) | Run 6 | `exp_hdr_` |
|---|---|---|
| Indexed | 46 | 46 |
| Readable | 41 | 42 (HGSINDIALT-05 now readable; no item lost) |

Remaining `colN` chunks are mostly tables with no header row at all (nothing
to borrow). Artifacts: `eval/runs/check_index-exp_hdr_-20261209T005903.json`.
**Run 7 not run yet** — step 1 changed (+1), so per D-031 Run 7 is due, held
for the user's OK.

## Slice 4a — fastembed 0.2.7 → 0.9.1 (2026-12-09)

`scratch/fastembed_parity.py` embeds 200 `exp_hdr_` chunks (40 per RHP, evenly
spaced) and the 80 tuning questions with `BAAI/bge-small-en-v1.5`, on 0.2.7 and
then 0.9.1 (`onnxruntime` 1.23.2 unchanged; only `py_rust_stemmers` added).

| Check | 0.2.7 | 0.9.1 | Rule |
|---|---|---|---|
| Dense cosine vs 0.2.7 (min, docs and queries) | — | 1.000000, max \|diff\| 0.00e+00 | ≥ 0.9999 ✅ |
| Peak RSS, query path (one query at a time) | 312.5 MB | 325 MB; 354 MB with `Qdrant/bm25` loaded | < 1,500 MB ✅ |
| Peak RSS, ingest path (batches of 25, local only) | 1,442 MB | 1,488 MB | info |

`Qdrant/bm25` does not exist in 0.2.7, so the bump was required for hybrid.
Embedding 200 chunks in one call (LangChain's default batch 256) peaked at
4,254 MB on 0.2.7 — keep ingest batches at 25.

## Slice 4b — `exp_hyb_*` and the 3-way D-027 step 2 check (2026-12-09, D-034, D-035)

`exp_hyb_*` holds the `exp_hdr_` chunks (D-020, D-033) with named vectors
`dense` (same vectors as `exp_hdr_`) and `sparse` (`Qdrant/bm25`, `Modifier.IDF`).
Point counts equal `exp_hdr_` for all 5 RHPs (5,408 / 4,656 / 5,612 / 3,138 /
5,346). The first BLS build had 25 duplicate points (an upload that landed but
reported a disconnect was retried with new random ids); fixed with
deterministic `uuid5` point ids (`chatbot_agent.chunk_ids`, regression test) and
BLS rebuilt.

Retrieval only, no answer model (`eval/step2_3way.py`), 80 tuning items, top 8:

| Setup | Index | Step 2: figure retrieved (51 numeric) | Page hit (80) | Latency mean / p95 |
|---|---|---|---|---|
| A dense + MMR (today) | `exp_hdr_` | 15 | 48 | 565 / 571 ms |
| B dense plain top-8 | `exp_hdr_` | 13 | 44 | 280 / 285 ms |
| **C hybrid (24+24, RRF, top-8)** | `exp_hyb_` | **24** | **61** | 282 / 286 ms |
| A2 dense + MMR | `exp_hyb_` (named `dense`) | 15 | 48 | 562 / 576 ms |
| I dense + MMR (diagnostic) | `exp_ing_` (Run 6) | 19 | 50 | — |

- **MMR effect (A → B):** −2 net (gained BLSPOLY-02, BCSSL-05, BCSSL-12,
  CRYSTALCP-12; lost BLSPOLY-05, BLSPOLY-15, BCSSL-13, HGSINDIALT-01,
  HGSINDIALT-13, MAHACOAL-17).
- **Hybrid effect (B → C):** +11 net (gained 12, lost BLSPOLY-02).
- **Total (A → C):** +9 net, 15 → 24/51 (gained 12, lost BLSPOLY-15,
  HGSINDIALT-01, HGSINDIALT-13); page hit 48 → 61/80; latency −283 ms mean
  (MMR's extra fetch and re-ranking gone).
- **A2 = A** on 78/80 items (2 qualitative items differ by one chunk: HNSW is
  approximate and each collection builds its own graph). Named-vector dense
  works on a real collection.
- **`exp_hdr_` vs `exp_ing_` with today's retriever: step 2 19 → 15** (lost
  BLSPOLY-02, -04, -12, BCSSL-12, HGSINDIALT-05, -15; gained BCSSL-04,
  MAHACOAL-17). Setup I reproduces Run 6's replay value (19/51) exactly. Hybrid
  on `exp_hdr_` recovers BLSPOLY-04 and BCSSL-12; BLSPOLY-02, BLSPOLY-12,
  HGSINDIALT-05, HGSINDIALT-15 stay unretrieved. This is D-033's revisit
  trigger (a Slice 4 finding traced to the `exp_hdr_` changes) — open for the
  user.

Artifacts: `eval/runs/step2_3way-20261209T062923Z.json` (A, B, C, A2),
`eval/runs/step2_3way-20261209T063123Z.json` (I, A).

## Run 2 / 2b — `hybrid` on `exp_hyb_*` (2026-12-09, Slice 4, R-005)

`--mode hybrid --local --no-judge`, `gemini-3.5-flash-lite`, 80 tuning items,
0 errors in both runs. `run_eval` now sets `RETRIEVAL_MODE` from the run mode
(before this fix `--mode hybrid` would have queried dense on `exp_hyb_`) and
records it in the artifact (`retrieval_mode: hybrid`). Manual verdicts drafted
by Claude, checked and accepted by the user.

| Metric | Run 6 | Run 6b | Run 2 | Run 2b |
|---|---|---|---|---|
| `manual_judge` (all scorable) | 33/77 | 36/79 | **47/80 (0.5875)** | **47/80** |
| — numeric | 13/50 | 14/50 | 24/51 | 24/51 |
| — qualitative | 10/17 | 12/19 | 13/19 | 13/19 |
| — unanswerable | 10/10 | 10/10 | **10/10** | **10/10** |
| `retrieval_recall@8` | 0.6104 | 0.6329 | 0.7625 | 0.7625 |
| `numeric_match` | 0.28 | 0.28 | 0.4314 | 0.4510 |
| D-027 step 2 retrieved / step 3 answered (51) | 19 / 13 | 19 / 14 | 24 / 22 | 24 / 23 |
| Citation accuracy | 100% | 100% | 100% (114) | 100% (125) |
| Latency mean / p95 | 15.8 / 36.7 s | 12.0 / 21.2 s | 10.4 / 18.7 s | 10.2 / 16.1 s |

**D-029 reading** (76 items scorable in all four runs): Run 6 33, Run 6b 34
(average 33.5 = 44.08%); Run 2 45, Run 2b 45 (59.21%) → **+15.1 pp**. Numeric
13/14 → 24 of 49; qualitative 10 → 11 of 17; unanswerable 10/10 kept. Run 2 and
2b scored identically (run-to-run spread 0 items this time).

**Keep rule (R-005):** `manual_judge` ≥ +10 pp ✅ (+15.1); p95 latency delta
≤ +500 ms ✅ (lower: retrieval 282 ms vs 565 ms for dense+MMR, the rest is the
answer model); `unanswerable` 1.000 ✅. **Decision: keep hybrid** (user-accepted
verdicts, 2026-12-09).

- 17 items wrong in both Run 6 and 6b are now right (e.g. MAHACOAL-07/-12/-13/
  -15/-17, CRYSTALCP-09/-12/-15/-17, BCSSL-04/-05, BLSPOLY-05/-13/-16).
- 5 items right in both Run 6 and 6b are now wrong: BLSPOLY-06 (2 of 5
  promoters), BLSPOLY-15 and HGSINDIALT-13 ("not present"), HGSINDIALT-01 (total
  revenue "not stated"), BCSSL-18 (registrar "not named").
- Failure stages (51 numeric): retrieval 26 → 21, parsing 10/9 → 9,
  generation 3 → 3. Retrieval is still the largest stage.
- Evaluator misses seen (no change made): `numeric_match` scored CRYSTALCP-15
  (Run 2, ₹8,200.39 million) and HGSINDIALT-17 (both runs, "13.04% for FY
  2025-26") as wrong.

Artifacts: `eval/runs/hybrid-20261209T125609.json`,
`eval/runs/hybrid-20261209T131008.json`, their `manual_verdicts-*` files,
`eval/runs/check_index-exp_hyb_-20261209T124040.json`.

## Slice 5a — reranker trial, MMR screen, top-k (2026-12-09, R-006, D-036, D-037)

All checks are D-027 step 2 only (figure in a chunk sent to the answer model,
51 numeric tuning items), no answer model. Pool = hybrid RRF top 24 on
`exp_hyb_*` (dense 24 + bm25 24 prefetch, D-035). Latency = added time per
query on the dev PC (Azure CPU NEEDS VERIFICATION).

| Candidate | Step 2 top 8 | Step 2 top 12 | Added latency mean / p95 | Peak memory |
|---|---|---|---|---|
| Hybrid RRF order (Run 2 setup) | 24 | **30** | — | ~510 MB (query path) |
| FlashRank MiniLM-L-12, pool 24, one batch (as specified) | 28 | — | +2,620 / 2,736 ms | ~2,300 MB |
| MiniLM-L-12, pool 24, length-sorted batches of 4 | 26 | — | +1,491 / 1,939 ms | ~900 MB |
| MiniLM-L-12, pool 24, one chunk at a time | 26 | — | +1,563 / 1,950 ms | ~700 MB |
| MiniLM-L-12, pool 24, max 256 tokens | 25 | — | +948 / 1,064 ms | ~720 MB |
| MiniLM-L-12, pool 12 | 25 | — | +763 / 1,034 ms | ~890 MB |
| TinyBERT-L-2, pool 24 | 26 | — | +60 / 103 ms | ~670 MB |
| MultiBERT-L-12, pool 24 | 20 | — | +1,929 / 2,479 ms | ~1,090 MB |
| Classic MMR on the pool (dense-cosine relevance), lambda 0.5–0.9 | 14–19 | 20–25 | — | — |
| Rank-aware MMR (RRF rank as relevance), lambda 0.3–0.9 | 24–25 | 30–32 | — | — |
| Exact-duplicate removal, then RRF order | 24 | 31 | — | — |
| Hybrid top 16 / top 24 | — | 32 / 40 | — | — |

- Reranker as built (one 24-chunk batch) peaks 2,013 MB in a fresh process
  (models 563 MB; the batch adds ~730 MB per call, twice). Real chunks: median 224
  tokens, p95 593, 11.6% over the 512 cap. Batching cuts memory but changes the
  chosen top 8 in ~5 of 20 pools (quantized model, batch-dependent scales).
- `eval.step2_3way --setups C,P24,R` (80 items): C 24, P24 40, R 28; R gained
  BLSPOLY-02, CRYSTALCP-01/-05/-16, HGSINDIALT-01/-05/-13, MAHACOAL-04 and lost
  BLSPOLY-04/-11, HGSINDIALT-17, MAHACOAL-12; page hit C 61 / P24 70 / R 55.
- Crowding in the hybrid top 8: most queries have a chunk pair above 0.95
  cosine (mean max 0.947); 13 exact duplicates, all header-only table fragments
  (e.g. `| Crystal Crop Protection | Limited |`) → Later list.
- Run 2 wrong numeric answers by stage x pool position: retrieval 21 (15 with the
  figure at pool ranks 9–24, 6 not in the top 24), parsing 7 (mostly derived or
  "Nil" figures), generation 2 (BLSPOLY-11, CRYSTALCP-11: wrong EBITDA basis).

**Decision (D-037):** reranker dropped by R-006's own rule (latency over the
+1,000 ms budget); code stays behind `ENABLE_RERANKER` (default off). No MMR in
hybrid. Run 3 tests hybrid top 12 (`--mode hybrid12`, `RETRIEVAL_TOP_K=12`, R-012).
`/diag` and `/bench` removed from `api/function_app.py`.

Artifacts: `eval/runs/step2_3way-20261209T081421Z.json` (C, P24, R).
The variant, MMR and top-k screens ran from gitignored `scratch/` scripts
(`dump_pools80.py`, `step2_variants.py`, `mmr_screen.py`, `topk_step2.py`).

## Run 3 / 3b — `hybrid12` on `exp_hyb_*` (2026-12-09, Slice 5b, R-012, D-037)

`--mode hybrid12 --local --no-judge` (hybrid RRF, dense 24 + bm25 24 prefetch,
**top 12** to the answer model, reranker off), `gemini-3.5-flash-lite`, 80
tuning items, 0 errors in both runs. Manual verdicts drafted by Claude, checked
and accepted by the user.

| Metric | Run 2 | Run 2b | Run 3 | Run 3b |
|---|---|---|---|---|
| `manual_judge` | 47/80 | 47/80 | **55/80 (0.6875)** | **53/80 (0.6625)** |
| — numeric | 24/51 | 24/51 | 29/51 | 27/51 |
| — qualitative | 13/19 | 13/19 | 16/19 | 16/19 |
| — unanswerable | 10/10 | 10/10 | **10/10** | **10/10** |
| `retrieval_recall@8` / `@k` (k=12) | 0.7625 | 0.7625 | 0.7625 / 0.80 | 0.7625 / 0.80 |
| `numeric_match` | 0.4314 | 0.4510 | 0.5098 | 0.5098 |
| D-027 step 2 retrieved / step 3 answered (51) | 24 / 22 | 24 / 23 | 30 / 26 | 30 / 26 |
| Failure stages pass / retrieval / parsing / generation | 18/21/9/3 | 18/21/9/3 | 23/15/9/4 | 22/15/9/5 |
| Citation accuracy | 100% | 100% | 99.1% (115/116) | 100% (123) |
| Latency mean / p95 | 10.4 / 18.7 s | 10.2 / 16.1 s | 9.9 / 11.9 s | 9.9 / 12.3 s |

**D-029 reading** (80 items scorable in all four runs): Run 2/2b average 47
(58.75%); Run 3 55, Run 3b 53 (average 67.50%) → **+8.8 pp**.

**Keep rule (R-012):** `manual_judge` >= +5 pp ✅ (+8.8); p95 latency delta
<= +1,000 ms ✅ (lower); `unanswerable` 1.000 ✅. **Decision: keep top 12**
(user-accepted verdicts, 2026-12-09).

- Wrong in both Run 2 runs, now right: BCSSL-15 (Run 3 only), BCSSL-17, BCSSL-18,
  BLSPOLY-06, HGSINDIALT-01, HGSINDIALT-05, HGSINDIALT-13, MAHACOAL-04, MAHACOAL-18.
- Right in both Run 2 runs, now wrong: BLSPOLY-16 (gives FY24/FY26 revenue but no
  CAGR), BCSSL-13 (Run 3b only: says PAT margin "NA").
- Run 3 vs 3b differ on 2 items (BCSSL-13, BCSSL-15).
- `numeric_match` misses (no change made; Debug later). Not caused by `**` bold
  markup (stripping it changes no score): (1) the year check does not tie
  "as at March 31, 2026", "Fiscal Year 2026" or "FY 2025-26" to FY26 —
  MAHACOAL-15 (both runs), HGSINDIALT-17 (Run 3), CRYSTALCP-15 (Run 2);
  (2) the expected figure for HGSINDIALT-05 is read as 10 (face value) instead of 13.64.

Artifacts: `eval/runs/hybrid12-20261209T151532.json`,
`eval/runs/hybrid12-20261209T152902.json` and their `manual_verdicts-*` files.

## Run 8 / 8b — `rewrite` on `exp_hyb_*` (2026-12-09, Slice 5c, R-013, D-038, D-039, D-040)

Setup: Run 3's setup (hybrid, top 12, reranker off) plus `QUERY_REWRITE=true`.
The search query drops the IPO's own name and expands `FYxx`; the answer
model still gets the original question. Run files:
`eval/runs/rewrite-20261209T164535.json` and `rewrite-20261209T170036.json`.
Manual verdicts: drafted by Claude, checked by the user.

Step 2 (figure in the retrieved chunks, no answer model): 30 -> **39 / 51**
numeric (+11, -2: BCSSL-16, BLSPOLY-02). Page hit 64 -> 67 / 80.

| Metric | Run 3 / 3b | Run 8 / 8b |
|---|---|---|
| manual_judge (80, corrected golden set) | 56 / 54 (68.75%) | **71 / 71 (88.75%)** |
| unanswerable | 10 / 10 | 10 / 10 |
| numeric_match (automatic) | — | 82.4% / 76.5% |
| p50 latency | ~10 s | 10.0 / 9.9 s |
| p95 latency | 11.9 / 12.3 s | 12.4 / 14.2 s |

**Golden set fix (D-039):** while checking Run 8, the user found two wrong
references. BCSSL-12 is now 6.80% (Adjusted EBITDA 860.90 / revenue 12,668.18)
and HGSINDIALT-15 is now "Nil" at 31 March 2026 (p229 Note 6 shows "–"; the
0.01 lakh Canara Bank cash credit is the 31 March 2025 column). The audit
corrected this item on 2026-12-11, after Runs 2-9 were scored. BCSSL-12 was re-scored to 1 in
Runs 2/2b and 3/3b, which all answered 6.80% (Run 2: 47 -> 48 / 48;
Run 3: 55 / 53 -> 56 / 54). The automatic metrics in older run files still use
the old references. A full page_ref audit is planned before Slice 7a.

**Right in Run 3, wrong in Run 8:**
- CRYSTALCP-09 (both runs): gives the OFS size as [●] instead of 3,702,694 shares.
- MAHACOAL-15 (both runs): lists 31.60 and 8.10 but states no total.
- HGSINDIALT-09 (Run 8 only): total 2,88,000 shares, ten times too small.
- CRYSTALCP-15 (Run 8b only): takes the FY24 current borrowings (2,356.92).

The last two are answer-model slips; the other run got them right.

**Still wrong in both runs:**
- Entity confusion, parked on the SPEC Later list: CRYSTALCP-02 and -05 report
  a subsidiary's or LLP's figures. With the name dropped from the query, Saffire
  LLP chunks rank higher.
- HGSINDIALT-04, -11, -16 and BLSPOLY-02: "not present", or the subsidiary's
  revenue.

**Latency:** the rewrite costs 27 µs per question, and retrieval p95 is the same
with it on or off. The p95 rise comes from three one-off 33–49 s answer-model
calls in 8b. It misses the +1 s gate by 0.2 s; the user approved keeping the
rewrite anyway (D-040).

**Decision:** kept. `QUERY_REWRITE` now defaults to on (D-040).

## Slice 5d — reranker screen on today's path (2026-12-09, retrieval only, R-006)

Slice 5d screen (retrieval only, tuning 80): on hybrid + rewrite top 12, FlashRank
on a 24-chunk pool scored step 2 at 43/51 when it saw the rewritten query (BASE 40,
+3, no losses; gained BLSPOLY-02, CRYSTALCP-02, MAHACOAL-15) and 42/51 when it saw
the original question (+3/−1). Keeping only 8 chunks fell to 39. The pool itself
holds 45. Rerank time was about 0.7–0.8 s mean on CPU.

## Run 9 / 9b — `rerank12` on `exp_hyb_*` (2026-12-09, Slice 5d, R-006, D-042)

Setup: Run 8's setup (hybrid, `QUERY_REWRITE` on, top 12) plus the reranker: RRF
pool 24, FlashRank MiniLM-L-12 with the rewritten query, length-sorted batches
of 4, keep 12. `--mode rerank12 --local --no-judge`, `gemini-3.5-flash-lite`,
80 tuning items, 0 errors. Run files: `eval/runs/rerank12-20261209T231816.json`
and `rerank12-20261209T234644.json`. Manual verdicts drafted by Claude,
**not yet checked by the user**.

| Metric | Run 8 / 8b | Run 9 / 9b |
|---|---|---|
| manual_judge | 71 / 71 (88.75%) | **73 / 73 (91.25%)** |
| unanswerable | 10 / 10 | 10 / 10 |
| Step 2 retrieved (51) | 39 / 39 | **43 / 43** |
| Step 3 answered (51) | 42 / 39 | 45 / 41 |
| p50 latency | 10.0 / 9.9 s | 10.4 / 10.1 s |
| p95 latency (end to end) | 12.4 / 14.2 s | 24.1 / 47.5 s |
| max latency | 47 / 49 s | 64 / 173 s |

**Rule A (D-042):**
- `manual_judge`: average 73 vs 71 = +2.5 pp; the +3 pp line is 73.4/80, a miss
  by 0.4 item, inside the +/-1 item tie band (D-029), so step 2/3 decide: step 2
  +4 (39 -> 43), step 3 +2.5 (40.5 -> 43). Pass on that reading.
- `unanswerable` 1.000: pass.
- Peak RSS: 813 MB in the test probe (< 1,500 MB): pass.
- Latency, retrieval only (80 saved pools, dev PC): rerank 863 ms mean, p95
  1,193 ms on a quiet pass (limit +1,000 ms p95): **marginal fail**. Passes under
  load were 1.8 s mean / 5.2 s p95; the PC has load bursts. Azure CPU NEEDS
  VERIFICATION. End-to-end p95 (24 / 47 s) is dominated by answer-model
  outliers (one 173 s call in 9b) and was run on a loaded PC; not a clean read.

**Per-item changes vs Run 8/8b** (both runs agree):
- Wrong -> right: BLSPOLY-02, CRYSTALCP-02, HGSINDIALT-16 (and HGSINDIALT-09,
  CRYSTALCP-15 where one Run 8 run was wrong).
- Right -> wrong: MAHACOAL-02 ("FY26 PAT not mentioned"), HGSINDIALT-15
  (0.01 lakhs only as interest expense, no total).
- Unchanged wrong: CRYSTALCP-05, CRYSTALCP-09, HGSINDIALT-04, HGSINDIALT-11,
  MAHACOAL-15.
- Borderline calls for user check: HGSINDIALT-02 (leads with 1,164.03 but lists
  conflicting figures, scored 1), MAHACOAL-15 (scored 0).

**Decision (user, 2026-12-10): kept, default on.** Quality passes on the D-029
reading; the rerank p95 miss (~190 ms on a quiet dev PC) is accepted. Azure CPU
latency and the FlashRank model cache at cold start NEED VERIFICATION before the
Slice 7b cutover. `ENABLE_RERANKER` unset = on for hybrid, off for dense; D-042 final.

## Run 10 — D-070 prompt check on the Run 9 setup (2026-12-22)

Question: does the prompt-injection prompt (D-070) hurt normal answers? Same setup as
Run 9b (`rerank12`, `exp_hyb_`, `gemini-3.5-flash-lite`, 80 tuning items, 0 errors), one
pass. Run file: `eval/runs/rerank12-d070-20261222.json`. Manual verdicts drafted by
Claude, **not yet checked by the user**.

| Metric | Run 9b (old prompt) | Run 10 (D-070 prompt) |
|---|---|---|
| manual_judge | 73/80 (91.25%) | **72/80 (90.00%)** |
| numeric | 45/51 | 44/51 |
| qualitative | 18/19 | 18/19 |
| unanswerable | 10/10 | 10/10 |
| Step 2 retrieved (51) | 43 | 43 |

- The 7 Run 9b failures still fail. One new failure, BLSPOLY-16: right inputs, CAGR
  worked out as 8.64% instead of 8.59%. -1 item is inside the +/-1 noise band (D-029).
- No new refusals, and the D-070 output filter blocks none of the 80 answers.
- HGSINDIALT-04 is wrong in both, but now gives EBITDA (157.82 lakhs) as the profit
  instead of saying the profit is not there.
- Run as two parallel halves, so latency is not comparable. Not tested: follow-up
  questions (every item has an empty chat history), prod's `gemini-3.1-flash-lite`,
  and real injection attacks.

## Reproduce

```bash
.venv/Scripts/python -m eval.run_eval --mode baseline --local
.venv/Scripts/python -m eval.run_eval --mode full_parse --local --no-judge
.venv/Scripts/python -m eval.run_eval --mode table_parse --local --no-judge
.venv/Scripts/python -m eval.check_index --prefix exp_ing_
.venv/Scripts/python -m eval.run_eval --mode ingest_fix --local --no-judge
.venv/Scripts/python -m eval.check_index --prefix exp_hdr_
.venv/Scripts/python scratch/fastembed_parity.py --compare scratch/parity_0.2.7.npz --with-bm25
.venv/Scripts/python -m eval.step2_3way
.venv/Scripts/python -m eval.step2_3way --setups C,P24,R
.venv/Scripts/python -m eval.check_index --prefix exp_hyb_
.venv/Scripts/python -m eval.run_eval --mode hybrid --local --no-judge
.venv/Scripts/python -m eval.run_eval --mode hybrid12 --local --no-judge
.venv/Scripts/python scratch/rewrite_screen.py
.venv/Scripts/python -m eval.run_eval --mode rewrite --local --no-judge
```

Add `--limit N` for a smoke run, `--rpm` to change pacing (each invoke spends
~2 model calls), and drop `--local` to trace in LangSmith (needs
`LANGSMITH_API_KEY`; D-012 defers that to Run 2).

### R-014 own RAG metrics — `rerank12-20261209T234644.json` (2026-12-12)

| Group | hit_rate | mrr | citation_correct | context_recall | context_precision | faithfulness |
|---|---|---|---|---|---|---|
| **overall** | 0.912 (n=80) | 0.690 (n=80) | 0.738 (n=80) | 0.909 (n=70) | 0.505 (n=70) | 0.981 (n=80) |
| derived | 0.800 (n=5) | 0.447 (n=5) | 0.600 (n=5) | 0.933 (n=5) | 0.452 (n=5) | 1.000 (n=5) |
| numeric | 0.913 (n=46) | 0.743 (n=46) | 0.819 (n=46) | 0.880 (n=46) | 0.447 (n=46) | 0.967 (n=46) |
| qualitative | 0.947 (n=19) | 0.736 (n=19) | 0.767 (n=19) | 0.974 (n=19) | 0.661 (n=19) | 1.000 (n=19) |
| unanswerable | 0.900 (n=10) | 0.481 (n=10) | 0.375 (n=10) | — | — | 1.000 (n=10) |

Judge agreement with `manual_judge` (metric >= 0.5 = pass):

| Metric | n | agree | mean when manual=1 | mean when manual=0 |
|---|---|---|---|---|
| context_recall | 70 | 0.9714 | 0.9868 | 0.2143 |
| context_precision | 70 | 0.5571 | 0.5463 | 0.1373 |
| faithfulness | 80 | 0.9125 | 0.9886 | 0.9048 |

Judge errors: 0. Judge `gemini-3.5-flash-lite` (D-044); diagnostic only (D-043).

### R-015 RAGAS — `rerank12-20261209T234644.json` (2026-12-12)

| Group | context_recall | context_precision | faithfulness |
|---|---|---|---|
| **overall** | 0.917 (n=70) | 0.505 (n=70) | 0.688 (n=80) |
| derived | 0.800 (n=5) | 0.412 (n=5) | 0.817 (n=5) |
| numeric | 0.906 (n=46) | 0.464 (n=46) | 0.681 (n=46) |
| qualitative | 0.974 (n=19) | 0.627 (n=19) | 0.553 (n=19) |
| unanswerable | — | — | 0.914 (n=10) |

RAGAS agreement with `manual_judge` (metric >= 0.5 = pass):

| Metric | n | agree | mean when manual=1 | mean when manual=0 |
|---|---|---|---|---|
| context_recall | 70 | 0.9429 | 0.9841 | 0.3095 |
| context_precision | 70 | 0.5286 | 0.5372 | 0.2109 |
| faithfulness | 80 | 0.6375 | 0.6648 | 0.9333 |

Side by side with R-014 (same run file, same judge model):

| Group | context_recall own | context_recall RAGAS | context_precision own | context_precision RAGAS | faithfulness own | faithfulness RAGAS |
|---|---|---|---|---|---|---|
| **overall** | 0.909 | 0.917 | 0.505 | 0.505 | 0.981 | 0.688 |
| derived | 0.933 | 0.800 | 0.452 | 0.412 | 1.000 | 0.817 |
| numeric | 0.880 | 0.906 | 0.447 | 0.464 | 0.967 | 0.681 |
| qualitative | 0.974 | 0.974 | 0.661 | 0.627 | 1.000 | 0.553 |
| unanswerable | — | — | — | — | 1.000 | 0.914 |

Items where the two judges differ by >= 0.5 on a metric: 31.
Claude spot-check (20 items in `ragas_spotcheck-rerank12-20261209T234644-20261212T192604.json`, checked against the retrieved chunk text): context_recall 20/20 plausible; faithfulness 14/20 agree. The 6 misses are all RAGAS faithfulness = 0.0 on correct, short answers whose figure is verbatim in a retrieved chunk (MAHACOAL-18, CRYSTALCP-04, BLSPOLY-12, HGSINDIALT-12, CRYSTALCP-02, BCSSL-01); re-scoring 3 of them with the page citations stripped still gave 0.0, so it is not the page numbers. Across all 80 items, 18 manual passes get faithfulness 0.0, which is why RAGAS faithfulness (0.688) sits far below R-014 (0.981) and is higher for manual fails (0.93) than for passes (0.66). Known items: MAHACOAL-02 gets RAGAS context_recall 0.0 although the figure is in chunks 3 and 7 (D-047), and MAHACOAL-15's arithmetic error gets faithfulness 1.0. Reading: RAGAS context_recall agrees with R-014 and the manual verdicts; RAGAS faithfulness from this judge is not reliable here and is diagnostic only (D-051); use R-014 faithfulness. context_precision was not hand-checked (rank-weighted).
Judge errors: 0. Judge `gemini-3.5-flash-lite` via the OpenAI-compatible endpoint (D-049); ragas 0.4.4; diagnostic only (D-043).

## Slice 7a — hold-out run (2026-12-12, R-009, D-052)

One pass on the 20 sealed `holdout` items with the Run 9 setup (`exp_hyb_`, hybrid,
reranker on, top 12, query rewrite on), `--local --no-judge`. File
`eval/runs/holdout-20261212T225655.json`; verdicts in
`eval/runs/manual_verdicts-holdout-20261212T225655.json` (drafted by Claude,
confirmed by the user).

**Model deviation (D-052):** `gemini-3.5-flash-lite` was out of quota on keys 1 and 2,
so all 20 answers came from the fallback `gemini-3.1-flash-lite` (the prod chat model).
Run 9b used 3.5-flash-lite, so this is not a like-for-like model comparison.

| | Run 9b (80 tuning) | **Hold-out (20)** |
|---|---|---|
| manual_judge | 73 / 80 (91.25%) | **19 / 20 (95.0%)** |
| numeric | — | 10 / 11 |
| qualitative | — | 5 / 5 |
| unanswerable | 10 / 10 | 4 / 4 |
| citations in retrieved pages | — | 43 / 43 |
| latency p50 / max (end to end) | 10.1 s / 172.5 s | 9.8 s / 14.7 s |

- No sign of overfitting to the tuning set: the hold-out is not below Run 9b.
  With 20 items each answer moves the rate by 5 pp, so this is a coarse check.
- Only miss, BLSPOLY-14 (total equity at 31 March 2026): answered 10,677.51 lakhs,
  an unlabelled subtotal from p88; the expected 9,493.40 lakhs is in none of the 12
  retrieved chunks (three-step check: `retrieval`).
- `retrieval_recall@k` 0.60 reads low because most hold-out `page_ref`s list one
  page while the figure also sits on other pages (the answers cite p147/252/449/457/500/512 etc.).
- R-014 judged metrics on this file: pending (judge keys 2 and 3 out of quota on
  2026-12-12); run `.venv\Scripts\python -m eval.rag_metrics --run eval/runs/holdout-20261212T225655.json` after the reset.

## Slice R-016a — extraction on the shared hybrid search (no-LLM per-field check, 2026-12-13)

`eval/extraction_field_recall.py`, 0 LLM calls. For the 5 golden IPOs it builds the context the extractor's offer and financials stages would send to the LLM and checks whether each golden figure (62 numeric/derived items with a figure) is in it. Rows: `eval/runs/extraction_field_recall.json`.

| Setup | All 62 | Tuning 51 | Hold-out 11 |
|---|---|---|---|
| a) legacy dense collection, old long queries, k=6 (extraction before the cutover) | 31 | 24 | 7 |
| b) `v2_`, langchain-qdrant hybrid, old queries, k=6 (a nightly run after the cutover, before R-016) | 12 | 9 | 3 |
| c) `v2_`, shared hybrid, old queries, k=6 | 14 | 11 | 3 |
| **d) `v2_`, shared hybrid, D-055 queries, 8 per query (R-016)** | **45** | **37** | **8** |

Found by a or b but not by d: none (R-016 keep rule met). D-055 stage context: offer 20-47k characters, financials 47-75k characters per IPO. The D-055 queries are generic field names but were chosen with all 62 items in view, so the hold-out column is not fully unseen. A figure in the context is not an extracted field: the R-016b one-IPO LLM smoke checks that.

### R-016b smoke — one IPO end to end (2026-12-13)

`extract_ipo_profile` on `v2_BLS Polymers Limited` with the R-016a code: 45 s, 19 shared hybrid searches (all on `v2_`), 6 Gemini calls on the production key (`GEMINI_API_KEY`; which of 3.5/3.1 answered was not logged). Sentiment was stubbed out and the profile cache pointed at a scratch folder, so nothing was written to the project or Supabase. One Tavily call still ran: the offer stage's existing web lookup for price band, lot size and dates (`ipo_extractor.py`, offer pipeline).

Against the 14 BLSPOLY golden figures: 10 were in the stage context, 7 are in the profile (FY26 revenue 34,942.83, PAT 2,700.94, EBITDA 4,659.55, EBITDA margin 13.33, PAT margin 7.73, net worth 9,493.40, RoNW 28.45%). Of the 3 in context but not in the profile, 2 are Q1 FY27 figures the profile has no field for, and 1 is March 2026 borrowings (5,171.89), where the profile kept the June 2026 figure (6,291.40) instead. Net worth (BLSPOLY-14) is right here, although the chatbot missed it in the 7a hold-out. Weak spots outside D-055's scope: issue size, price band and dates likely come from the web lookup (the RHP gives no issue size, BLSPOLY-19), the offer for sale is null, and management lists 1 KMP and no promoters (business/management queries unchanged).

### R-016 management stage (D-056, 2026-12-13, no LLM)

Golden promoter names (17 across 5 IPOs) in the management-stage context on `v2_` shared hybrid: old 2 long queries at k=5 found 9/17 (all 5 BLS promoters, 2 Crystal and Mahanadi's "President of India" missing); D-056's 7 short queries at k=8 find 17/17, largest context 37k characters. Offer stage unchanged: its queries already find 5/5 golden offer sizes. Key managers are not measured (no golden list). Reproduce: `.venv\Scripts\python -m eval.extraction_field_recall`.

### R-016b smoke rerun after D-056 (2026-12-13)

Same setup as the first smoke (BLS, `v2_`, 6 Gemini calls, sentiment stubbed, scratch cache): 44 s, 24 shared hybrid searches. Promoters 5/5 golden names (was 0), key managers 4 (Chairman and MD, a director, CFO, compliance officer; was the CFO only), litigation details now name specific cases. FY24-FY26 revenue and PAT unchanged and correct.

## Slice R-017a — NSE-first offer fields (D-057, D-058, 2026-12-13)

Offer stage only, on the 5 golden IPOs (`v2_` hybrid search, `gemini` extraction routing on `GEMINI_API_KEY`). Before = fields filled by the RHP offer stage alone (the old always-on Tavily lookup is not reproduced). After = NSE > RHP > web with one gap-fill call. 14 offer fields (`basic_info` + `issue_price` + `exchange`). 5 RHP calls + 5 gap-fill calls, 5 Tavily searches; nothing written to Supabase or the profile cache.

| IPO | RHP only | After | from NSE | from RHP | from web |
|---|---|---|---|---|---|
| BLSPOLY | 4 | 14 | 10 | 1 | 3 |
| BCSSL | 5 | 14 | 10 | 2 | 2 |
| CRYSTALCP | 3 | 14 | 10 | 0 | 4 |
| HGSINDIALT | 0 (*) | 14 | 10 | 0 | 4 |
| MAHACOAL | 5 | 14 | 10 | 2 | 2 |

- NSE fields match the saved NSE responses (`tests/test_nse_offer.py`). Where the RHP also gave a value it agreed with NSE; differences were wording only ("Up to ... Equity Shares", "Not Applicable" vs "Nil").
- (*) The check script used `v2_HGS (India) Limited`, which does not exist (the collection uses the sanitised name), so HGS had no RHP context in this check; NSE and web filled it.
- Web values are not verified. BLSPOLY's web `promoter_holding_post_pct` 71.53 is above its RHP pre-issue 66.65, which a fresh issue cannot cause: at least one of the two is wrong (D-057 revisit trigger: "a web-filled field is found wrong").


## Slice R-016b — re-extraction of the 10 older profiles (2026-12-13)

`scripts/reextract_profiles.py --extract` on `v2_` (shared hybrid, D-055/D-056 queries, NSE-first offer fields, `GEMINI_API_KEY2`, no sentiment), then `--save --all --keep risk_factors,strengths` (D-061). About 60-70 Gemini calls on key 2, up to 10 Tavily searches, no Groq, no 429s. Offer fields count the 13 `basic_info` fields filled.

| IPO | Offer fields | Promoters | Fin. years | Risks (new extraction) | New offer sources |
|---|---|---|---|---|---|
| Mahanadi Coalfields Limited | 11 -> 13 | 1 -> 2 | 3 -> 3 | 7 -> 4 (old kept) | nse 10, rhp 2, web 2 |
| Watrana Rentals Limited | 12 -> 13 | 2 -> 3 | 3 -> 3 | 15 -> 11 (old kept) | nse 10, rhp 3, web 1 |
| SFC Environmental Technologies Limited | 8 -> 13 | 0 -> 4 | 3 -> 3 | 9 -> 4 (old kept) | nse 10, rhp 1, web 3 |
| BLS Polymers Limited | 6 -> 13 | 0 -> 5 | 3 -> 3 | 14 -> 3 (old kept) | nse 10, rhp 1, web 3 |
| Crystal Crop Protection Limited | 11 -> 13 | 2 -> 4 | 3 -> 3 | 9 -> 5 (old kept) | nse 10, web 4 |
| M. K. Sons Fine Jewels Limited | 5 -> 11 | 0 -> 3 | 3 -> 3 | 10 -> 6 (old kept) | nse 8, rhp 1, web 3 |
| Bombay Coated and Special Steels Limited | 3 -> 13 | 0 -> 3 | 3 -> 3 | 10 -> 5 (old kept) | nse 10, rhp 2, web 2 |
| Vedant Poly Fabs Limited | 10 -> 13 | 3 -> 3 | 3 -> 3 | 11 -> 3 (old kept) | nse 10, rhp 2, web 2 |
| HGS (India) Limited | 9 -> 13 | 0 -> 4 | 3 -> 3 | 23 -> 14 (old kept) | nse 10, rhp 3, web 1 |
| Maxwell Engineering Solutions Limited | 8 -> 13 | 0 -> 3 | 0 -> 3 | 13 -> 4 (old kept) | nse 10, rhp 2, web 2 |

- After the save the dry run finds 0 profiles not from today's extractor; all 16 profiles have 14 `offer_sources`, sentiment, no leftover top-level keys and no web-filled issue price or listing date.
- Risk factors dropped for all 10 in the new extraction (the risk stage still uses one long query at k=6 on the shared hybrid search), so the stored risks and strengths were kept (D-061). The 6 IPOs added on 2026-12-13 have 4-5 risks each except Alps (13).
- M. K. Sons Fine Jewels: no listing date or issue price (NSE past-issues lookup returned nothing for `MKSONS`).

## Slice R-018 — risk coverage check (no LLM, 2026-12-13)

`eval/risk_coverage.py` on the 5 golden IPOs: distinct Risk Factors pages among the retrieved chunks (pages / section pages) and numbered risk headings on those pages (headings / all). (a) legacy dense, today's one long query, k=6; (b) `v2_` shared hybrid, today's query, k=6 (the current risk stage); (c) `v2_` shared hybrid, 10 short queries, k=8. Output: `eval/runs/risk_coverage.json`.

| IPO | (a) legacy dense | (b) v2_ hybrid, today | (c) v2_ hybrid, short |
|---|---|---|---|
| BLSPOLY | 5/56 p, 7/89 h | 3/56 p, 5/89 h | **22/56 p, 40/89 h** |
| BCSSL | 4/51 p, 5/71 h | 3/51 p, 4/71 h | **19/51 p, 43/71 h** |
| CRYSTALCP | 5/68 p, 8/102 h | 3/68 p, 5/102 h | **26/68 p, 42/102 h** |
| HGSINDIALT | 3/32 p, 7/86 h | 1/32 p, 1/86 h | **19/32 p, 50/86 h** |
| MAHACOAL | 4/63 p, 9/77 h | 2/63 p, 3/77 h | **13/63 p, 26/77 h** |

- (c) covers 4-19x the pages of (b) (R-018 bar: >= 3x) and 13 pages on the weakest IPO (bar: >= 10).
- The R-016a switch to hybrid made the old query slightly worse (a vs b), but both read only 1-5 of 32-68 pages; the single query is the main cause.


### R-018 risk-only re-run (2026-12-13)

`scripts/reextract_profiles.py --stage risks --extract` then `--save --all`: risk stage on the 10 short queries at k=8 (set c), one Gemini call per IPO on key 2 (16 calls, no 429s); only `risk_factors` replaced. Risks / categories (8 fixed categories):

| IPO | Stored | New |
|---|---|---|
| Alps Digital Devices Limited | 13 / 6 | 21 / 8 |
| Dasra Healthcare Limited | 5 / 2 | 24 / 7 |
| Mahanadi Coalfields Limited (golden) | 7 / 2 | 20 / 8 |
| Watrana Rentals Limited | 15 / 6 | 12 / 7 |
| Atomberg Technologies Limited | 4 / 1 | 11 / 5 |
| SFC Environmental Technologies Limited | 9 / 4 | 18 / 7 |
| Oravel Stays Limited | 5 / 3 | 20 / 8 |
| BLS Polymers Limited (golden) | 14 / 5 | 15 / 7 |
| Crystal Crop Protection Limited (golden) | 9 / 4 | 23 / 8 |
| Social Worth Technologies Limited | 5 / 2 | 10 / 6 |
| M. K. Sons Fine Jewels Limited | 10 / 6 | 23 / 8 |
| Lalbaba Engineering Limited | 5 / 2 | 20 / 8 |
| Bombay Coated and Special Steels Limited (golden) | 10 / 3 | 23 / 8 |
| Vedant Poly Fabs Limited | 11 / 4 | 16 / 7 |
| HGS (India) Limited (golden) | 23 / 6 | 21 / 6 |
| Maxwell Engineering Solutions Limited | 13 / 6 | 19 / 8 |

- All 5 golden IPOs pass the R-018 bar (>= 10 risks, >= 4 categories): 15-23 risks, 6-8 categories.
- 14 of 16 gain risks; HGS 23 -> 21 (same 6 categories) and Watrana 15 -> 12 (6 -> 7 categories; one of its 10 searches timed out in Qdrant). Saved for all 16 by user decision.
- After the save every profile's `risk_factors` matches its preview; `offer_sources` (14) and sentiment unchanged.


## Slice R-019 — strengths coverage check (no LLM, 2026-12-13)

`.venv\Scripts\python -m eval.risk_coverage --section strengths` → `eval/runs/strength_coverage.json`. "Our Strengths" section found from its heading to the next strategies heading (max 10 pages after the heading; approximate). Pages of the section among the retrieved chunks:

| IPO | Section (pages) | (b) v2_ hybrid, today's query, k=6 | (c) 4 heading queries, k=8 | (d) 8 queries: headings + qualitative factors + topics, k=8 |
|---|---|---|---|---|
| BLSPOLY | 259-267 (9) | 1 | 2 | 5 |
| BCSSL | 249-255 (7) | 1 | 2 | 3 |
| CRYSTALCP | 316-326 (11, no end heading found) | 0 | 1 | 2 |
| HGSINDIALT | 149-152 (4) | 0 | 3 | 3 |
| MAHACOAL | 234-242 (9) | 0 | 1 | 4 |
| Reaches the section | | 2 / 5 | 5 / 5 | 5 / 5 |

- (d) also reaches the "Basis for Offer Price — Qualitative Factors" page (a compact list of the strengths) on 5 of 5 (BLSPOLY p143, BCSSL p134, CRYSTALCP p188, HGSINDIALT p117, MAHACOAL p125).
- Most (c) hits outside the section were KPI tables and ratio pages (no strengths text).
- Kept: set (d) (user decision 2026-12-13). Context per IPO: 32-46 distinct pages, one LLM call.

### R-019 strengths-only previews (2026-12-13)

`scripts/reextract_profiles.py --stage strengths --extract`: strengths stage on set (d) at k=8, one Gemini call per IPO on key 2 (16 calls: 5 golden, then the other 11; no 429s). Previews only, nothing saved yet. Strengths / categories (6 fixed categories):

| IPO | Stored | New |
|---|---|---|
| Mahanadi Coalfields Limited (golden) | 7 / 4 | 12 / 5 |
| BLS Polymers Limited (golden) | 5 / 3 | 5 / 4 |
| Crystal Crop Protection Limited (golden) | 8 / 4 | 8 / 5 |
| Bombay Coated and Special Steels Limited (golden) | 6 / 4 | 6 / 4 |
| HGS (India) Limited (golden) | 6 / 3 | 6 / 4 |
| Alps Digital Devices Limited | 6 / 4 | 6 / 4 |
| Dasra Healthcare Limited | 2 / 2 | 5 / 4 |
| Watrana Rentals Limited | 5 / 4 | 4 / 2 |
| Atomberg Technologies Limited | 3 / 2 | 7 / 4 |
| SFC Environmental Technologies Limited | 7 / 4 | 5 / 3 |
| Oravel Stays Limited | 6 / 4 | 6 / 4 |
| Social Worth Technologies Limited | 5 / 5 | 5 / 5 |
| M. K. Sons Fine Jewels Limited | 7 / 4 | 5 / 5 |
| Lalbaba Engineering Limited | 6 / 4 | 7 / 5 |
| Vedant Poly Fabs Limited | 9 / 4 | 8 / 5 |
| Maxwell Engineering Solutions Limited | 10 / 5 | 7 / 5 |

- All 5 golden IPOs pass the R-019 bar (>= 4 strengths): 5-12.
- Read side by side, the new lists follow the RHP's own strength headings: BLSPOLY now leads with its government-agency enlistment (old list had "uses ERP software"); BCSSL now has its authorised JSW Steel partnership and OEM customers (old list was ISO certification, ERP systems and debt management); SFC now has its >80% SBR market share (old list repeated backward integration). Lower counts (Maxwell, SFC, M. K. Sons) are mostly generic old items dropped.
- Watrana is weaker: 3 of its 4 new strengths are the same promoter/management point.
- Saved 2026-12-13 for 15 of 16 by user decision (`--stage strengths --save`); Watrana keeps its stored strengths. After the save each of the 15 matches its preview; risks, `offer_sources` (14) and sentiment unchanged on all 16.

### D-064 third-person re-run previews (2026-12-13)

Third-person rule added to the risk and strengths prompts; `--stage risks --extract` and `--stage strengths --extract` for all 16 (32 Gemini calls on key 2, no 429s, no failures). Previews only.

- First-person items (we/our/us): risks 278/296 saved -> 0/285 in previews; strengths 64/103 saved -> 0/102.
- Risks (saved -> new): Alps 21->16, Dasra 24->22, Mahanadi 20->16, Watrana 12->18, Atomberg 11->19, SFC 18->11, Oravel 20->11, BLS 15->20, Crystal 23->15, Social Worth 10->16, M. K. Sons 23->22, Lalbaba 20->25, BCSSL 23->19, Vedant 16->16, HGS 21->22, Maxwell 19->17. Golden IPOs pass the R-018 bar (15-22 risks, 5-8 categories); every IPO >= 11. Changes are run-to-run LLM variation on the same context.
- Strengths (saved -> new): golden 5-10 (R-019 bar >= 4 passes); Watrana 5 -> 2 (weak again; its stored strengths are already third person).
- Saved 2026-12-13 by user decision: risks for all 16, strengths for 15 (Watrana keeps its stored, already third-person strengths). After the save every profile matches its previews, `offer_sources` (14) and sentiment unchanged, 0 first-person risk or strength items in Supabase.

## Slice R-020a — profile gap report (no LLM, 2026-12-19)

`.venv\Scripts\python -m eval.profile_gaps` on the 23 IPOs in the Supabase registry (all profiles read from Supabase), causes from each IPO's `parsed_chunks_cache_v2` pkl. Full list: `eval/runs/profile_gaps-20261219T073849Z.json`. 0 LLM calls, 0 writes.

Totals: `in_rhp_not_extracted` 121, `not_in_rhp` 27, `missing` 21, `expected_empty` 26.

Columns revenue..cfo = number of years where the figure is empty but in the RHP (`in_rhp_not_extracted`).

| IPO | Status | revenue | ebitda | pat | eps | cfo | not in RHP | other missing |
|---|---|---|---|---|---|---|---|---|
| Dasra Healthcare Limited | Past |  |  |  | 1 |  |  | issue_price, listing_date, market_cap |
| Alps Digital Devices Limited | Past |  |  |  |  | 3 |  | issue_price, listing_date, market_cap |
| Anjali Labtech Limited | Current | 3 | 3 |  |  | 3 |  |  |
| Mahanadi Coalfields Limited | Past |  |  |  |  | 3 |  |  |
| Watrana Rentals Limited | Past |  |  |  |  | 3 |  |  |
| Atomberg Technologies Limited | Past |  |  |  |  | 3 |  | issue_price, listing_date, peer_comparison |
| Sillverton Industries Limited | Current |  |  |  |  | 3 |  |  |
| Harit Industries Limited | Current |  | 3 |  |  | 3 |  |  |
| Oravel Stays Limited | Past | 3 | 3 |  |  |  | cfo, ebitda_margin_pct, eps, pat_margin_pct | issue_price, listing_date, peer_comparison, promoter_holding_post_pct |
| Eco Fuel Systems (India) Limited | Upcoming |  | 3 |  | 2 | 3 |  | peer_comparison |
| APPL Containers Limited | Current | 3 | 2 |  |  | 3 |  |  |
| Crystal Crop Protection Limited | Past |  |  |  |  | 3 |  |  |
| Social Worth Technologies Limited | Past |  |  |  |  | 3 | ebitda_margin_pct, pat_margin_pct | issue_price, listing_date, market_cap, promoter_holding_post_pct, promoter_holding_pre_pct |
| Krishna Buildspace Limited | Upcoming |  |  |  |  | 3 |  |  |
| Carlsberg India Limited | Current | 1 | 2 |  |  |  | cfo |  |
| Lalbaba Engineering Limited | Past | 3 |  |  | 1 | 3 |  | issue_price, listing_date |
| Sagar Defence Engineering Limited | Upcoming |  |  |  |  | 4 |  |  |
| Hotel Polo Towers Limited | Current |  |  |  |  | 3 |  |  |
| Supreet Chemicals Limited | Upcoming |  |  |  |  | 3 |  |  |
| Ujin Pharma Limited | Current | 1 | 3 | 3 |  | 3 | pat_margin_pct |  |
| NDR InvIT Trust | Current |  |  |  |  | 3 | ebitda |  |
| Svatantra Microfin Limited | Current |  |  |  |  | 3 |  |  |
| Maxwell Engineering Solutions Limited | Past |  |  |  |  | 3 |  |  |

- Revenue missing though in the RHP: Anjali, Oravel, APPL, Lalbaba (3 years each), Carlsberg, Ujin (1). EBITDA: Anjali, Oravel, Harit, Eco Fuel, APPL, Carlsberg, Ujin. PAT: Ujin (3 years).
- CFO is empty in every profile (no cash-flow query) and found in the RHP for 21 of 23; for Carlsberg and Oravel the pattern finds no CFO line (may be other wording).
- `not_in_rhp` margins (Oravel, Social Worth, Ujin) and NDR InvIT EBITDA: the RHP states no such figure; these stay empty unless derived (SPEC Later).
- First run's CFO pattern missed "from/(used)", "Cash flow from" and "flows used in" wordings (45 `not_in_rhp`); widened with a regression test before this run.
- Outside R-020: 6 Past IPOs (Dasra, Alps, Atomberg, Oravel, Social Worth, Lalbaba) have no `issue_price`/`listing_date`, which the nightly NSE refresh (R-017b) should fill after listing.

## Slice R-020b — financials coverage check (no LLM, 2026-12-19)

`.venv\Scripts\python -m eval.financials_coverage`: financials-stage context per candidate set on 13 IPOs (5 golden + 8 with revenue/EBITDA/PAT `in_rhp_not_extracted` in R-020a), k=8. "Row" = a multi-year label line (>= 3 figures, or >= 3 long-form lines) for that field in the context. Golden = golden numeric figures in offer + financials context. BLS, BCSSL and HGS have no `v2_` collection any more (evicted, D-030); their frozen `exp_hyb_` collections were used. Rows: `eval/runs/financials_coverage.json`.

| Set | Revenue | EBITDA | PAT | CFO | Golden | Avg context chars |
|---|---|---|---|---|---|---|
| b_today (10 queries) | 6/13 | 7/13 | 11/13 | 0/13 | 45/62 | 60,961 |
| c_short (+6 statement / cash-flow queries) | 11/13 | 9/13 | 12/13 | 9/13 | 46/62 | 89,796 (+47%) |
| d_siblings (c + all other table chunks of each retrieved table page) | 13/13 | 10/13 | 13/13 | 10/13 | 48/62 | 200,423 (+229%) |
| e_stmt_sib (c + siblings of statement-titled tables only) | 11/13 | 9/13 | 12/13 | 10/13 | 46/62 | 110,289 (+81%) |

- No golden figure is lost by any set. Only d meets the R-020 bar (revenue 13/13); c misses APPL and Harit revenue.
- New queries: "Restated Consolidated Statement of Profit and Loss", "Revenue from operations Other income Total income", "Summary of Financial Information", "Restated Statement of Cash Flows", "Net cash from operating activities", "EBITDA reconciliation Profit before tax Finance costs Depreciation".
- Hybrid search is not fully repeatable: the same queries gave slightly different context between runs (BLS b_today 59k-61k; Oravel revenue row found in c but not in e, though e adds to c).
- Qdrant Cloud refuses a `metadata.page` filter without a payload index; the check reads each collection once and groups table chunks by page. Two Qdrant read timeouts on the first runs; the check now retries 3 times.

### R-020b same-table siblings (set f, no LLM, 2026-12-19)

Proposal from the side chat: fetch the other chunks of the same table (`table_id`, already on every table chunk in the pkl and in Qdrant, with `part`/`n_parts`) instead of every table chunk on the page. Re-run of `eval.financials_coverage` with set f added. Note: `b_today` now equals c, because the extractor's `FINANCIAL_QUERIES` already hold the 6 new queries (commit 654beb8).

| Set | Revenue | EBITDA | PAT | CFO | Golden | Avg context chars |
|---|---|---|---|---|---|---|
| c_short | 11/13 | 9/13 | 12/13 | 9/13 | 46/62 | 90,354 |
| d_siblings (same page) | 13/13 | 10/13 | 13/13 | 10/13 | 48/62 | 199,995 |
| f_table_sib (same table) | 13/13 | 9/13 | 13/13 | 10/13 | 48/62 | 174,197 (-13% vs d) |

- f keeps revenue and PAT 13/13 and the golden figures, loses one EBITDA row, and saves only 13% of d's context: the large multi-part tables (notes, long schedules) dominate, not the unrelated tables on a page (Carlsberg 225k, Lalbaba 222k under f).
- No table spans two pages in Anjali (0 of 787), although the parser has code to keep one `table_id` across a page break.

### R-020b neighbour parts (set g, no LLM, 2026-12-19)

Set g: same `table_id`, only parts within ±2 of each retrieved part. Run with c and d side by side (`--sets=c_short,d_siblings,g_nbr2`, rows in `eval/runs/financials_coverage_c_short_d_siblings_g_nbr2.json`).

| Set | Revenue | EBITDA | PAT | CFO | Golden | Avg context chars |
|---|---|---|---|---|---|---|
| c_short | 10/13 | 9/13 | 12/13 | 9/13 | 46/62 | 90,437 |
| d_siblings (same page) | 12/13 | 10/13 | 13/13 | 10/13 | 48/62 | 199,253 |
| g_nbr2 (same table, ±2 parts) | 12/13 | 9/13 | 12/13 | 10/13 | 48/62 | 132,630 (-33% vs d) |

- g matches d on revenue, CFO and golden figures with a third less context; it misses Ujin's PAT row (one of the R-020a gaps) and one EBITDA row that d finds.
- Oravel's revenue row was missed by every set in this run (found by c and d in earlier runs): run-to-run variation of the hybrid search, so differences of one IPO are within noise.

### R-020b AI check: c vs d vs f (39 Gemini calls on key 2, 2026-12-19)

`.venv\Scripts\python -m eval.financials_ai_check`: the production financials stage (`extract_financials_only`) on the 13 IPOs; each IPO searched once and the three contexts built from the same results. Siblings grouped from one read of each collection (no Qdrant change). Rows: `eval/runs/financials_ai_check-20261219T135008Z.json`. Nothing written to Supabase or the cache.

| Set | Money cells filled (revenue/EBITDA/PAT/CFO) | In context | Not in context | Golden figures in output | Errors | Avg s | Avg chars |
|---|---|---|---|---|---|---|---|
| c_short | 135 | 126 | 9 | 21/62 | 0 | 6.5 | 89,459 |
| d_siblings | 146 | 140 | 6 | 24/62 | 0 | 6.8 | 198,538 |
| f_table_sib | 135 | 133 | 2 | 19/62 | 0 | 6.4 | 172,969 |

- The ~200k context caused no errors, no empty outputs and +0.3 s per call. d fills the most cells (APPL, Harit, Eco Fuel complete; HGS 12/12) and finds the most golden figures. Golden denominators include offer and other non-financial items, so 62 is not reachable by this stage.
- "Not in context" = the number does not appear in that set's context. Checked by hand for d: Oravel revenue 93,399.84 / 62,572.38 / 54,827.89 M is wrong (RHP p726: 93,579.84 / 62,528.31 / 53,887.89); Ujin PAT 8,687.81 / 7,783.75 M is wrong (also in f); Eco Fuel CFO -1,354.91 is a false alarm (the RHP writes (1,354.91)). c and f left Oravel revenue empty.
- Anjali: all three sets extract revenue 6,155.13 / 4,725.00 / 2,231.87 M and CFO correctly.

### R-020b financials re-run and save (2026-12-19)

Page index (`metadata.page`) created on the 23 live `v2_` collections (`scripts/add_page_index.py --apply`, user OK); a live lookup of Anjali p97 returns all 7 P&L chunks. `--stage financials --extract` for 23 IPOs (23 Gemini calls on key 2, 0 failures, siblings used on all 23).

- Money cells filled (revenue/EBITDA/PAT/CFO): stored 174 -> previews 264. New values not found anywhere in the RHP: 0. Oravel revenue (93,579.84 / 62,528.31 / 53,887.89 M) and Ujin PAT (429.70 / 139.21 / 160.10 M) now match the RHP (both were wrong in the AI check); Sagar FY25 revenue corrected to the RHP's 1,038.77 M.
- Not saved (D-069, user decision): Mahanadi (peers 5 -> 0), Sillverton (EBITDA 3 -> 0), Dasra (no gain, FY24 EBITDA 1,860.54 vs RHP 1,859.28), NDR InvIT (PAT 1,759.05 -> 1,134.43, other RHP figures, entity unclear).
- Atomberg's preview wrote losses as "₹(330.04) M", which the dashboard's `parseNum` cannot read; D-069 adds a no-LLM bracket-to-minus step to the financials stage and the same function was applied to that preview before saving (no new call).
- Saved 19 with `--stage financials --save` (first attempt saved only 1: Windows line endings in the name list; re-run with clean names). Supabase check: 19 of 19 match their previews, the 4 skipped are unchanged, risks and sentiment kept. Anjali live: revenue 6,155.13 / 4,725.00 / 2,231.87 M, CFO 3,069.53 / 496.21 / 1,081.51 M.
- Gap report after the save (`eval/runs/profile_gaps-20261219T143028Z.json`): `in_rhp_not_extracted` 121 -> 16, IPOs with gaps 23 -> 11; no revenue or PAT left `in_rhp_not_extracted`. Left: CFO for Mahanadi, Sillverton, NDR (skipped) and Svatantra; Oravel EBITDA; Dasra FY24 EPS.
- The local `ipo_analysis_cache` copies were not updated (the API reads Supabase).
