# Evaluation side chat — 2026-12-12

A record of the side chat that designed the evaluation layer and built Slice 7-eval-a.
The decisions are in DECISIONS.md (D-043, D-044, D-045), the requirements in SPEC.md
(R-014, R-015), the slices in PLAN.md (7-eval-a, 7-eval-b) and the numbers in RESULTS.md.
This file holds the reasoning and the findings behind them.

## 1. The question we started with

After the golden-set audit (Slice 7-pre), the question was whether retrieval recall,
retrieval precision and faithfulness can be measured when the golden set only has page
numbers and no chunk IDs. Tables are chunked separately with no overlap. Several audit
findings looked like a problem for chunk-level metrics:

1. a figure's label sits in the table heading or in the text above or below the table;
2. a figure is on one page and its label on the next page (tables and paragraphs that
   cross pages);
3. one page holds several chunks;
4. table wording is unclear without the surrounding context;
5. the question and the RHP use different terms (profit / PAT / net profit / profit ratio).

There were also unanswerable items, derived answers (CAGR, computed EBITDA, totals) and
multi-part answers (fresh issue + offer for sale, CIN + address).

## 2. What we concluded

- **No chunk IDs needed.** Hand-labelled chunk IDs break on every re-chunk (`exp_tbl_`,
  `exp_ing_`, `exp_hdr_`, `exp_hyb_` so far). Page labels survive re-chunking.
- **LLM-judged metrics do not use pages at all.** Context recall checks the retrieved text
  against `expected_answer`; faithfulness checks the answer against the retrieved text;
  context precision asks the judge whether each chunk is useful. So the page-level
  imperfections of the golden set do not affect them. Only the page metrics (hit rate,
  MRR, citation correctness) read `page_ref`.
- **Concerns 1, 4, 5 are not label problems.** The figure really is on that page; whether
  the system understands the table is what we measure. Removing such pages would raise
  the score while the system stays the same.
- **Classic Recall@K is misleading here.** The same figure is printed on 5-8 pages, and
  retrieving one copy is enough, so "relevant retrieved / all relevant" would look poor
  while the system is fine. Hit rate and context recall avoid that.
- **What can still affect RAGAS:** wrong or awkward `expected_answer` wording, derived
  figures that are never printed (they can score ~0.5-0.7 on context recall), and
  unanswerable items (context metrics are meaningless there, so they are skipped).
  Results are therefore reported per group: numeric, derived, qualitative, unanswerable.
- **Order of work:** build the evaluation first, record a baseline, then fix parsing and
  let the metrics show the gain (measure → change one thing → measure again, D-041).
  The parsing fixes need a full re-ingest of all 5 RHPs into a new prefix, not patched
  pages, because they change every table and the frozen-collection rule (D-008) needs a
  clean before/after.

## 3. How chunking works today (checked in `document_processor.py`)

- Text: 1,000-char chunks, 120-char overlap within a page; each page starts with the last
  200 chars of the previous page (`CROSS_PAGE_OVERLAP`). Paragraphs across pages are not
  joined.
- Tables: no overlap by design; every part repeats the header and the caption; rows are
  never cut. A table that reaches the bottom 25% of page N and continues in the top 30%
  of page N+1 with about the same column count is merged into one table.
- Caption: the last 2 text lines above the table on the same page, max 300 chars
  (`_caption_above`).

## 4. Edge-case spike (`spikes/edge_case_count.py`)

Read-only, `exp_hyb_*`, 51 numeric tuning items. Run with `--match exact` (the figure as
printed, at the expected decimals); the first run used the evaluator's 1% tolerance and
overcounted heavily. Output in `spikes/edge_cases/`. Note: it ran at 13:35, before the
7-pre audit commit at 13:49, so reference-page counts may be slightly off; a re-run takes
about 7 minutes.

| Edge case | 1% tolerance | Exact |
|---|---|---|
| Figure on a reference page | 47 | 46 |
| #5 merged table labelled with its first page (items) | 18 | 3 (BLSPOLY-17 p406, BCSSL-15 p445, HGSINDIALT-01 p153) |
| #5 cases that cause a hit-rate miss | 0 | 0 |
| Off-page chunk hits | 504 | 72 (13 items, excluding tiny figures) |
| Lakh/million unit variants (items) | 27 | 6 |
| Table captions on reference pages empty / cut / capped | 57% | 57% (242 empty, 92 cut, 15 capped of 593) |
| Figure never printed (derived/total) | — | 4: BCSSL-11, BCSSL-16, CRYSTALCP-15, HGSINDIALT-16 |

Defects found (not fixed; candidates for a parsing slice):

1. **Captions:** only the last 2 lines above a table are kept, so a 3-line lead-in loses
   its start ("…breakdown of our revenue from operations…"); a lead-in on the previous
   page (HGS p27→28, p153→154) is lost; footnotes below a table never reach it.
2. **% leaks onto Amount columns:** BCSSL p449 chunks read `Amount: 12,668.18%` and
   `Amount: 305.39%` (the unit of the "% of total income" column).
3. **Figures absent from the index:** MAHACOAL p334 and p444 (31.60) and BLS p361
   (34,942.83) are visible in the PDF but in no chunk of those pages. Possible causes:
   merged-table page label, first row of a continuation page eaten as a header, missed
   table. Needs a PDF check.
4. **Merged tables carry only their first page** (`"page": page` at table start), which
   conflicts with D-026; small impact (3 items, 0 misses).

Golden-set candidates seen during the chat (for a later audit pass):
off-page pages that carry the exact figure — BCSSL-13 p343/422/423/447, BCSSL-05 p401/402,
BCSSL-12 (8 pages), MAHACOAL-16 (7 pages); CRYSTALCP-18 p19 names MUFG as share escrow
agent, not registrar; HGSINDIALT-09 p1 carries both offer parts. Check whether the 7-pre
commit already covered these.

## 5. Slice 7-eval-a — built and scored (R-014)

`eval/rag_metrics.py` scores a saved run file offline (run files store the 12 retrieved
chunks, the answer and cited pages per item). Judge `gemini-3.5-flash-lite` on
`GEMINI_API_KEY2` → `GEMINI_API_KEY3`. Tests: `tests/test_rag_metrics.py` (26 pass; full
suite 245 pass). Baseline on Run 9b (`eval/runs/rerank12-20261209T234644.json`), 0 judge
errors:

| Group | Hit rate | MRR | Correct citations | Context recall | Context precision | Faithfulness |
|---|---|---|---|---|---|---|
| Overall | 0.912 | 0.690 | 0.738 | 0.909 | 0.505 | 0.981 |

Findings:
- Context recall agrees with `manual_judge` 97% (0.99 on right answers, 0.21 on wrong).
- Faithfulness stays high on wrong answers (0.90): the model rarely invents; it repeats
  incomplete context.
- Of the 7 wrong answers, 6 are retrieval failures (context recall 0 or 0.5: CRYSTALCP-05,
  CRYSTALCP-09, HGSINDIALT-04/-11/-15, MAHACOAL-02) and 1 is a generation failure
  (MAHACOAL-15: recall 1.0, faithfulness 0.33).
- CRYSTALCP-05 and MAHACOAL-02 are page hits with context recall 0: a chunk from the right
  page without the fact. Page-based recall overstates; the judge metric catches it.
- BCSSL-17 is right per `manual_judge` but scores faithfulness 0.17: check it in the
  spot-check.
- Not done: attaching scores to LangSmith (a Should). Run 9b was scored locally, so there
  are no LangSmith run IDs; it can come with the next live run.

## 6. What is next (for the main chat)

1. **Slice 7-eval-b (R-015):** check the `ragas` version on PyPI (a third-party scanner
   listed 0.4.4 and an unfixed medium SSRF issue — low risk for offline scoring, pin the
   version), ask before installing, run Faithfulness / ContextRecall / ContextPrecision on
   Run 9b with the Gemini judge, side by side with R-014. RAGAS context precision costs
   ~12 judge calls per item, so milestone runs only. Claude spot-checks the 20 verdicts in
   `eval/runs/rag_spotcheck-rerank12-20261209T234644-20261212T162730.json`.
2. **Slice 7a (hold-out)** as planned, now also reporting R-014.
3. **Later, a parsing slice:** the caption, % leak, missing-figure and page-label defects
   above, re-ingested into a new prefix and measured with R-014.
