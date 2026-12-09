# Table-page detector benchmark (Slice 6j spike, 2026-12-06)

Ground truth: 150 pages (30 per RHP × 5 golden-set RHPs), labelled blind by the user with
`labeler.html` (`table_gt_labels.json`). Stratified sample, weighted by stratum size
(`sample.json`), so the numbers below estimate all 2,810 pages. 6 `unsure` pages excluded.
Reproduce: `.venv\Scripts\python spikes\table_gt\score.py` (per-page output: `scored_pages.json`).

Labels: 36 financial tables (23 ruled, 9 mixed, 4 borderless), 27 text tables, 81 no table, 6 unsure.
Estimated share of all pages: financial table 38%, any table 57%.

## Results (weighted)

| Detector | Financial: recall | Financial: precision | Borderless/mixed financial: recall | Any table: recall | Pages sent to pdfplumber | Cost |
|---|---|---|---|---|---|---|
| Current gate (3+ numbers on a line) | 61% | 68% | 93% | 51% | 35% | ~5 ms/page |
| numbers ≥ 15 | 91% | 75% | 95% | 70% | 46% | ~5 ms/page |
| aligned rows ≥ 3 | 75% | 99% | 88% | 51% | 29% | ~5 ms/page |
| drawn lines ≥ 10 | 97% | 66% | 89% | 97% | 56% | ~5 ms/page |
| numbers ≥ 15 OR lines ≥ 10 | 100% | 60% | 100% | 99% | 64% | ~10 ms/page |
| **aligned ≥ 3 OR lines ≥ 10** | **100%** | 67% | **100%** | **99%** | **58%** | ~10 ms/page |
| pdfplumber `lines` (finds a table) | 83% | 65% | **47%** | 86% | 50% | 403 ms/page |
| pdfplumber `text` strategy | 100% | 41% | 100% | 100% | 93% | 281 ms/page |
| PyMuPDF `find_tables` | 83% | 65% | 45% | 85% | 49% | 757 ms/page |

(Precision for the borderless target is not meaningful — other tables count as false positives — so it is omitted.)

## Findings
1. **The current gate is the main defect:** it misses ~39% of financial-table pages.
2. **Best cheap gate: `aligned rows ≥ 3 OR drawn lines ≥ 10`** — no financial or borderless
   table missed in the sample, 99% of all tables, and it sends 58% of pages to pdfplumber
   (≈40% less pdfplumber time than every page).
3. **pdfplumber's default `lines` engine itself misses borderless tables:** it finds only ~47% of
   borderless/mixed financial pages (PyMuPDF, a port of the same algorithm, 45%). Fixing the gate
   alone will not index those; they need a whitespace-based extractor.
4. pdfplumber `text` strategy finds every table but also "finds" tables on prose (precision 41%),
   and the earlier spike showed it jumbles headers — detection is fine, extraction quality is the
   open question.
5. PyMuPDF `find_tables` is slower and no better than pdfplumber → not a candidate.

## Caveats
- Small sample: 36 financial and 13 borderless/mixed pages. "100%" means no miss in the sample,
  not a guarantee; one labeller, not double-checked.
- Page-level detection only. Whether each figure keeps its row label and year column is a separate
  test (the 17 Run 5 misread items).
- Timings: one run on this laptop.
