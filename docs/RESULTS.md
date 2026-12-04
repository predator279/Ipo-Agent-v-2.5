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

## Reproduce

```bash
.venv/Scripts/python -m eval.run_eval --mode baseline --local
```

Add `--limit N` for a smoke run, `--rpm` to change pacing (each invoke spends
~2 model calls), and drop `--local` to trace in LangSmith (needs
`LANGSMITH_API_KEY`; D-012 defers that to Run 2).
