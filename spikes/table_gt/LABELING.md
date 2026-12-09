# Table-page labelling guide (Slice 6j ground truth)

You label **150 pages** (30 per RHP × 5 RHPs), shown in shuffled order.
Each page gets two answers. Expect ~30–45 min.

## How to run
1. Open `spikes/table_gt/labeler.html` in a browser (double-click it).
2. Press keys: a label, then (for tables) how it is drawn. It moves to the next page by itself.
3. Labels auto-save in that browser. When done, click **Export JSON** and **Export CSV**,
   and move both files into `spikes/table_gt/`.
   If you switch browser or machine, Export JSON first, then **Import JSON** on the other side.

| Key | Action |
|---|---|
| `F` | Financial table |
| `T` | Text table |
| `N` | No table (moves on) |
| `U` | Unsure (moves on — add a note) |
| `L` / `B` / `M` | Ruled / Borderless / Mixed (moves on) |
| `←` `→` | Previous / next page |
| `J` | Jump to next unlabelled page |
| `Z` or click | Zoom the page |
| `/` | Type a note (`Esc` to leave) |

## Question 1 — what is on the page?
Judge the **whole page**. If it has several things, the highest wins:
**Financial table > Text table > No table.**

**A table** = at least **2 columns and 3 rows** of values aligned in a grid, where
reading across a row and down a column both make sense. A table cut off at the top
or bottom of the page still counts.

- **F — Financial table:** a table where **most cells are figures** — amounts (₹, lakh,
  million), percentages, ratios, counts, share numbers, years-as-columns.
  Examples: balance sheet, P&L, cash flow, KPI table, RoNW/EPS table, capital structure,
  shareholding pattern, borrowings schedule, objects-of-the-issue cost table,
  litigation table that is mostly counts and amounts.
- **T — Text table:** a real grid where **most cells are words**.
  Examples: glossary (Term | Description), list of directors (Name | Designation),
  approvals/licences list, key managerial personnel, dates/procedures table.
- **N — No table:**
  - prose, even if full of numbers inside sentences;
  - bullet or numbered lists;
  - a box/border around a paragraph or heading (looks ruled, but is not a grid);
  - charts, graphs, infographics, timelines, logos, signatures, blank pages;
  - a 2-item "label: value" pair or a single line of figures.
- **U — Unsure:** genuinely ambiguous; write one line why. Use sparingly.

Edge cases:
- **Two-column key–value list with ≥ 3 rows** (e.g. "Issue size | ₹ X", "Face value | ₹ 10")
  → table. Financial if most values are figures, otherwise text.
- **Table of contents / index with page numbers** → **T** (the numbers are page refs, not data).
- **Mostly words but one column of amounts** (e.g. Name | Relationship | Amount) →
  **F** if the amounts are the point of the table, else **T**. When torn, pick F and note it.

## Question 2 — how is the table drawn? (only for F / T)
- **L — Ruled:** visible lines separate the rows and/or columns (full grid or horizontal rules
  between rows).
- **B — Borderless:** columns are aligned only by white space; at most a line under the header
  or above a total.
- **M — Mixed:** the page has both a ruled and a borderless table, or one table is partly ruled.

## Why these labels
- Q1 measures **which pages a detector must send to table extraction** (financial tables matter
  most for numeric answers; text tables matter less; no-table pages are wasted time).
- Q2 tells us **which engine can work**: line-based detection only sees ruled tables, so the
  borderless share decides whether we need a whitespace/layout method.

## What not to do
- Don't look at the parser output or the check values — the tool hides them on purpose.
- Don't skip pages; use `U` + a note instead.
