# Run 6 — where the wrong answers failed (hand-judged, 2026-12-08)

Source: Run 6 artifact `eval/runs/ingest_fix-20261208T184519.json`, hand verdicts
`eval/runs/manual_verdicts-ingest_fix-20261208T184519.json`, step 1
`eval/runs/check_index-exp_ing_-20261208T182338.json`. Collections `exp_ing_*`,
dense MMR k=8, answer model `gemini-3.5-flash-lite`. Summary and decision: RESULTS.md
"Run 6 / 6b" and D-029. Method: D-027 three-step check.

## How the stage is assigned (D-027)
1. **Indexed / readable** — the expected figure is in a chunk from a `page_ref` page
   (`idx`), with its row label and the asked year beside it (`read`). Collection scan, no LLM.
2. **Retrieved** — at least one of the 8 retrieved chunks contains the figure (`ret`).
3. **Answered** — the hand verdict (`manual_judge`).

Stage = first failing step: step 1 fails → parsing, step 2 → retrieval, step 3 → generation.
Retrieval is deterministic (a replay returned identical chunk ids), so Run 6 vs 6b
differences are answer-model noise only.

## Totals (numeric tuning items; 50 scorable in Run 6)
37 wrong numeric answers: **retrieval 26** · parsing 8 (3 true misreads — HGSINDIALT-05,
HGSINDIALT-06, BCSSL-12 — and 5 derived or "Nil" figures) · generation 3. (The tool's raw
stage count shows parsing 10 because 2 items failed step 1 but were still answered right.)
Retrieval is the main bottleneck → Slice 4 (hybrid), Slice 5 (rerank).

## Per item (wrong answers only)
| Item | Stage | idx | read | ret | What the answer did |
|---|---|---|---|---|---|
| BLSPOLY-02 | generation | Y | Y | Y | says FY26 PAT not in excerpts; gives EPS and revenue only |
| BLSPOLY-05 | generation | Y | Y | Y | gives top five 43.17%; says top ten not present |
| BLSPOLY-11 | retrieval | Y | Y | N | says EBITDA not stated |
| BLSPOLY-12 | generation | Y | Y | Y | 13.42% vs reference 13.33% (reference is one of 3 undecided baseline verdicts) |
| BLSPOLY-13 | retrieval | Y | Y | N | says PAT margin not available |
| BLSPOLY-16 | parsing | Y | N | N | BORDERLINE: quotes 8.6% but calls it overall growth, not CAGR (derived figure) |
| BCSSL-02 | retrieval | Y | Y | N | says FY26 PAT not present |
| BCSSL-04 | retrieval | Y | Y | N | gives PBT 206.46; says PAT not present |
| BCSSL-05 | retrieval | Y | Y | N | says largest customer not present; gives top-10 share |
| BCSSL-11 | parsing | N | N | N | EBITDA by formula; PBT/finance cost/D&A not found (derived figure) |
| BCSSL-12 | parsing | Y | N | Y | EBITDA margin is derived (7.03%), not printed; gives FY25 7.02% |
| BCSSL-15 | retrieval | Y | Y | N | says borrowings figures not present |
| BCSSL-17 | retrieval | Y | Y | N | gives RoE 29.92% instead of RoNW 25.12% |
| CRYSTALCP-01 | retrieval | Y | Y | N | says revenue figure not present |
| CRYSTALCP-02 | retrieval | Y | Y | N | says profit not present |
| CRYSTALCP-05 | retrieval | Y | Y | N | says FY25 revenue not present |
| CRYSTALCP-11 | retrieval | Y | Y | N | says EBITDA not reported |
| CRYSTALCP-12 | retrieval | Y | Y | N | gives adjusted 20.20% for FY26; reference 14.47% |
| CRYSTALCP-13 | retrieval | Y | Y | N | says PAT margin not present |
| CRYSTALCP-15 | parsing | N | N | N | says borrowings not present |
| CRYSTALCP-16 | retrieval | Y | Y | N | 28.49% vs 18.89% (wrong figure) |
| CRYSTALCP-17 | retrieval | Y | Y | N | says RoNW not present |
| HGSINDIALT-02 | retrieval | Y | Y | N | gives FY25 PBT; says FY26 PAT not present |
| HGSINDIALT-04 | retrieval | Y | Y | N | says April 2026 profit not present |
| HGSINDIALT-05 | parsing | Y | N | Y | EPS column shift: 10.61 for FY26, 13.64 given to FY25 — **fixed in Slice 6k** (readable in `exp_hdr_*`) |
| HGSINDIALT-06 | parsing | Y | N | Y | 56.24% vs 72.58% (wrong row) — still not readable after 6k |
| HGSINDIALT-11 | retrieval | Y | Y | N | says EBITDA not present |
| HGSINDIALT-15 | parsing | N | N | Y | says borrowings not mentioned (reference: Nil) |
| HGSINDIALT-16 | parsing | N | N | N | says CAGR not present (derived figure) |
| MAHACOAL-01 | retrieval | Y | Y | N | says revenue not present |
| MAHACOAL-04 | retrieval | Y | Y | N | gives PBT and tax (difference is the answer), no profit figure |
| MAHACOAL-11 | retrieval | Y | Y | N | says EBITDA not present |
| MAHACOAL-12 | retrieval | Y | Y | N | says not present |
| MAHACOAL-13 | retrieval | Y | Y | N | says not present |
| MAHACOAL-15 | retrieval | Y | Y | N | says not present |
| MAHACOAL-16 | retrieval | Y | Y | N | says revenue not present |
| MAHACOAL-17 | retrieval | Y | Y | N | says RoNW NA; reference 53.77% |

Errored in Run 6 (Qdrant read timeouts, excluded): BLSPOLY-09, BCSSL-07, CRYSTALCP-04.

## Patterns worth knowing
- Most retrieval misses are headline figures (revenue, PAT, EBITDA, margins, RoNW,
  borrowings): the figure is readable in the index, but the top 8 dense MMR chunks miss
  the KPI / restated-statement table → hybrid (BM25 on exact terms like "EBITDA",
  "RoNW") is the expected fix.
- Two retrieval misses picked a nearby wrong metric (BCSSL-17 RoE for RoNW,
  CRYSTALCP-12 adjusted margin).
- Derived figures (CAGR, EBITDA by formula, margins not printed) and "Nil" answers fail
  at step 1 by design; the answer-layer approach is an open question in STATE.md.
- Generation misses (3) had the figure in the retrieved chunks and still said
  "not present" or gave a nearby figure.
