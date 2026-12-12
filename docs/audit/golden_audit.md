# Golden set audit — `page_ref` and expected answers (tuning items)

Slice: 7-pre. Date: 2026-12-10. Decision: D-039.
Scope: the 80 `tuning` items in `eval/golden_set.json`. The 20 `holdout` items are **not** in this audit.
Source of truth for page text: `scratch/pdf_text/<SYMBOL>.json`. Page numbers are physical PDF pages counted from 1 (D-026).
`eval/golden_set.json` was **not** edited at audit time. The fixes were applied on 2026-12-11 (see "Applied" at the end). No eval was run. Nothing was committed.

## Method

1. For each numeric item I took every number in `expected_answer` (commas removed) and found every page that contains it.
2. For each page in `page_ref` I read a ±2 line window around the hit and named the row label, the company and the period.
3. I also listed pages that carry the figure but are **not** in `page_ref` (incomplete lists).
4. For qualitative and unanswerable items I searched the answer's names/phrases and read the ref pages and their context.

## Rule I used for "correct `page_ref`" (my choice — please confirm)

I used **option (a): a page belongs in `page_ref` if it carries the answer's figure or statement with the same metric, the same company and the same period**. This matches D-009 ("a list of 1-based pages, an answer may sit on several pages") and D-022 ("lists every page carrying the figure").

Option (b) would be a minimal list: only the primary table that answers the question. Many refs below are long because of (a). If you prefer (b), most "OK" items would shrink; the FIX verdicts would stay the same.

A page **fails** only when the number/name is absent, or belongs to another metric, another company (subsidiary, LLP, peer row) or another period.

## Result summary

| Verdict | Count | Items |
|---|---|---|
| OK | 58 | see per-symbol sections |
| FIX PAGE_REF | 21 | BLSPOLY-05, -12, -16; BCSSL-05, -07, -13; CRYSTALCP-07, -09, -13, -15, -17; HGSINDIALT-01, -02, -11, -16, -17; MAHACOAL-01, -02, -06, -15, -16 |
| FIX EXPECTED | 1 | HGSINDIALT-15 |

**BCSSL-16 is not fixed.** The user decided on 2026-12-11 to keep the answer at **29.50%**, computed from the two revenue figures, because that is the arithmetic on the RHP numbers. The RHP Table 15 on p241 prints 29.51%; the audit reads the item as **OK** (user decision).

One expected answer is contradicted by the RHP:

- **HGSINDIALT-15**: at **31 March 2026 borrowings are Nil**. The Rs 0.01 lakh figure is the **31 March 2025** column. D-039 records this item as fixed with "Rs 0.01 lakhs"; that record is wrong and must be corrected.

Nine items have an **incomplete** `page_ref` (pages that carry the figure are missing): BLSPOLY-16, BCSSL-16, CRYSTALCP-15, HGSINDIALT-01, -02, -11, -16, MAHACOAL-01, -02.

---

## BLS Polymers Limited (`BLSPOLY`, 538 pages)

### BLSPOLY-01 — revenue from operations FY26, Rs 34,942.83 lakhs — **OK**
All 24 ref pages carry 34,942.83 as revenue from operations for FY26, and no page outside the list carries it.
- p147: "Revenue From operations (₹ in lakhs) | 10,702.55 | **34,942.83** | 32,843.59 | 29,635.83" (Q1 FY27, FY26, FY25, FY24).
- p410: "The Company's revenue from operations in the financial year 2025-26 is ₹ 34,942.83 lakhs."
- p369/p370 segment tables sum to 34,942.83 for FY26. p145 is the basis-for-price page and uses the same FY26 figure.

### BLSPOLY-02 — profit FY26, Rs 2,700.94 lakhs — **OK**
- p147: "Profit after tax (₹ in lakhs) | 1,022.97 | **2,700.94** | 2,113.60 | 752.20".
- p333: "Profit for the year | – | **2,700.94** | –" (statement of changes in equity).
- p411: "the financial year 2025-26 reached ₹ 2,700.94 lakhs". All 14 refs are FY26 PAT; no page missed.

### BLSPOLY-04 — profit for Q1 FY27, Rs 1,022.98 lakhs — **OK**
- p89: "Profit for the year (V-VI) | **1,022.98** | 2,700.94 | 2,113.60".
- p410: "Profit after Tax amounted to ₹ 1,022.98 lakhs ... for the period ended June 30, 2026".
All 10 refs are the June 30, 2026 column; no page missed.

### BLSPOLY-05 — top ten customers, Q1 FY27, 61.34% — **FIX PAGE_REF**
Two refs carry 61.34% for a **different metric and a different period**:
- p238: "customers who have been associated with for more than five years contributed 39.52%, 45.67.% and **61.34%** to the revenues from sale of products" ("As of March 31, 2026, 2025 and 2024") → 61.34% is **FY24**, metric is **>5-year customers**.
- p269: "contributed 64.01%%, 39.52%, 45.67% and **61.34%** ... in the said period" → 61.34% is the **FY24** column of the same different metric.
Correct pages (same metric, same period):
- p31: "customers | 6,564.68 | **61.34%** | 23,346.87 | 66.81%".
- p425: "Top 10 | **61.34%** | 66.81% | 64.44%".
- p27/p30 risk factor: "...contributed 61.34%, 66.81%, 64.44% and 50.52% in the three months period ended June 30, 2026 and for the Fiscals 2026, 2025 and 2024."
- p274/p275: same sentence with "top 10 customers accounted for 61.34%% ...".
Proposed `page_ref`: **[27, 30, 31, 274, 275, 425]** (remove 238, 269).

### BLSPOLY-06 — promoters — **OK**
- p7 (definitions): "Promoter(s) ... Promoters of our Company namely, Vinod Aggarwal, Sushil Aggarwal," (all five names on the page).
- p313: "Our Promoters | Vinod Aggarwal, Sushil Aggarwal, Madhukar Aggarwal, Diwakar Aggarwal and Karan Aggarwal are the Promoters of our Company."

### BLSPOLY-07 — book running lead manager — **OK**
- p96: "Book Running Lead Manager | Unistone Capital Private Limited".
- p101: "Unistone Capital Private Limited, being the sole Book Running Lead Manager ...".
All 7 refs name the same firm. Weak refs (keep or drop, your call): p456, p457 — past-issue price information "handled by Unistone Capital Private Limited", not the BRLM appointment.

### BLSPOLY-09 — no offer for sale; 1,70,00,000 shares — **OK**
All 6 refs carry 1,70,00,000.
- p85: "THE ISSUE | Up to 1,70,00,000 Equity Shares of face value of ₹ 10 each ... The Issue comprises: A) QIB Portion ..." (no Offer for Sale portion in the composition).
- p466: "ISSUE STRUCTURE | Initial Public Issue of up to 1,70,00,000 Equity Shares of face value of ₹ 10 each".
- p1/p3 cover: "INITIAL PUBLIC OFFERING OF UP TO 1,70,00,000 EQUITY SHARES OF FACE VALUE OF ₹ 10 EACH", issue price ₹ [●].
Note: the words "no offer for sale" are not printed as a sentence; the issue structure has no OFS component. The expected answer is a fair summary.

### BLSPOLY-10 — price band — **OK**
- p3: "FOR CASH AT A PRICE OF ₹ [●] PER EQUITY SHARE ... AGGREGATING UP TO ₹ [•] LAKHS" and "THE PRICE BAND ... WILL BE DECIDED BY OUR COMPANY".

### BLSPOLY-11 — EBITDA FY26, Rs 4,659.55 lakhs — **OK**
- p147: "EBITDA (₹ in lakhs) | 1,621.19 | **4,659.55** | 3,966.31 | 2,104.91".
- p426: "EBITDA3 (in ₹ lakhs) | 1,621.19 | **4,659.55** | ...". All 4 refs correct, no page missed.

### BLSPOLY-12 — EBITDA margin FY26, 13.33% — **FIX PAGE_REF** (user found this on 2026-12-11)
- p147: "EBITDA Margin (%) | 15.15% | **13.33%** | 12.08% | 7.10%" (BLS FY26 column). Correct.
- p256 and p405 carry the same KPI row. Correct.
- p242: the 13.33% belongs to **Shakun Polymers Pvt Ltd** in a peer PAT-margin table: "PAT Margin % | 12.75% | 9.53% | **13.33%** | 13.60%". Wrong company and wrong metric.
- p248: the same Shakun Polymers row in the listed-peer table. Wrong company.
Proposed `page_ref`: **[147, 149, 256, 405]** (remove 242, 248). p149 is the peer KPI table, where BLS is the first company.

### BLSPOLY-13 — PAT margin FY26, 7.73% — **OK**
- p147: "PAT Margin (%) | 9.56% | **7.73%** | 6.44% | 2.54%".
- p411: "The company achieved a PAT margin of 7.73% in FY 2026 compared to 6.44% in FY 2025".
- p248 peer table: "2.54% | 6.44% | **7.73%** | 9.56% | Kkalpana Industries India Ltd" (BLS row). OK.

### BLSPOLY-15 — total borrowings at 31 March 2026, Rs 5,171.89 lakhs — **OK**
- p88: "(i) Borrowings | 531.97 | **284.49**" (non-current) and "(i) Borrowings | 5,759.43 | **4,887.40**" (current).
- p422: "Total | Borrowings | **5,171.89** | **4,887.40** | **284.49**".
- p374 same total. 284.49 + 4,887.40 = 5,171.89. All 5 refs carry the FY26 column.

### BLSPOLY-16 — revenue CAGR FY24→FY26, 8.59% — **FIX PAGE_REF**
The RHP does not state a revenue CAGR for the company; the answer is computed, and 8.59% does not appear as a CAGR anywhere. Five refs came from a text search for "8.59" and do not carry the revenue figures:
- p51 / p137: "... 17,488.35 | 15,562.80 | **14,428.59**" (a number that ends in 8.59; balance-sheet row).
- p346: "... 0.10 | 388.59 | 1,097.71 | 77.61" (fixed-asset note).
- p355: "carries interest which varies from **8.59%** to 8.78% p.a" (loan interest rate).
- p407: "34,942.8 | 3 | **98.59%** | 32,843.5 | 9" (a percentage, not a CAGR).
The arithmetic is right: (34,942.83 / 29,635.83)^(1/2) − 1 = 8.59%.
Pages that carry both revenue figures with their years:
- p89: "Revenue From Operations (Net) | 10,702.55 | **34,942.83** | 32,843.59 | **29,635.83**".
- p147: "Revenue From operations (₹ in lakhs) | 10,702.55 | 34,942.83 | 32,843.59 | 29,635.83".
- p256 and p405 carry the same KPI row.
Proposed `page_ref`: **[89, 147, 256, 405]**.

### BLSPOLY-17 — RoNW FY26, 28.45% — **OK**
- p147: "Return on Net Worth | 9.73% | **28.45%** | 31.11% | 16.06%".
- p145 (basis for price): "Weight | Fiscal 2026 | **28.45%** | 3 | Fiscal 2025".
- p150: "Net Worth | 9.73% | **28.45** | % | 31.11". All 7 refs carry FY26 RoNW.

### BLSPOLY-18 — registrar — **OK**
- p2: "KFin Technologies Limited | Williams R"; p97: "Registrar to the Issue | KFin Technologies Limited". All 4 refs name KFin (p15 is the definitions page that lists the Registrar).

### BLSPOLY-20 — P/E at the cap price — **OK**
- p144: "Price / Earning (P/E) Ratio in relation to Price band of ₹ [●] to ₹ [●] per Equity Share | ... P/E at the higher end of the price band (no. of times) *" — price band blank, so the P/E is not disclosed. The ref supports the answer.

---

## Bombay Coated and Special Steels Limited (`BCSSL`, 599 pages)

### BCSSL-01 — revenue from operations FY26, Rs 12,668.18 million — **OK**
All 23 refs carry 12,668.18 as FY26 revenue; no page missed.
- p70: "Revenue from Operations | 3,970.80 | **12,668.18** | 10,557.07 | 7,552.59".
- p91: "a) Revenue from operations | 3,970.80 | **12,668.18** | ...".
- p141: "Financial Metrics | Revenue From operations (₹ in millions) (1) | **12,668.18** | 6,640.74 | 8,844.64" (BCSSL column of the peer table).

### BCSSL-02 — PAT FY26, Rs 305.39 million — **OK**
- p91: "Profit for the period/year E=(C-D) | 150.75 | **305.39** | 286.72 | 211.38".
- p452: "Our profit after tax increased by 6.51% from ₹286.72 million for Fiscal 2025 to ₹305.39 million for Fiscal 2026".
- p327 (equity statement): "Profit for the year | **305.39**". All 16 refs correct.

### BCSSL-04 — PAT Q1 FY27, Rs 150.75 million — **OK**
- p91: "Profit for the period/year E=(C-D) | **150.75** | 305.39 | 286.72 ...".
- p450: "For the period ended June 30, 2026, our Company's profit after tax amounted to ₹150.75 million".
- p140 peer table: "PAT (₹ in millions) (3) | **150.75** | 192.44 | 141.62". All 17 refs are the June 30, 2026 column.

### BCSSL-05 — largest customer Q1 FY27, Amber 19.97% — **FIX PAGE_REF**
Three refs carry 19.97 in a different meaning:
- p128: "Total* | **219.97** | 157.70" (certified costs; 19.97 is a substring).
- p401: "7.73 | (20.85) | **19.97** | 7.61 | 3,970.80" (ratio row, not the customer share).
- p402: same ratio block "7.73 | (20.85) | **19.97** | 7.61 | Trade Receivables turnover ratio".
Correct pages:
- p41: "Amber Enterprises India Limited | 792.88 | **19.97%** | Western Refrigeration Pvt. Ltd | 552.99".
- p466: same customer table; p272: "Customer | 792.88 | **19.97** | 2,584.60 | 20.40".
Proposed `page_ref`: **[41, 272, 466]** (remove 128, 401, 402).

### BCSSL-06 — promoters — **OK**
- p1: "THE PROMOTERS OF OUR COMPANY VIJAYKUMAR HIMATRAI GUPTA, NITIN VIJAYKUMAR GUPTA AND BHAWNA NITIN GUPTA".
- p312: "The Promoters of our Company are Vijaykumar Himatrai Gupta, Nitin Vijaykumar Gupta and Bhawna Nitin Gupta."
- p255: "Our Promoters, Vijaykumar Himatrai Gupta, Nitin Vijaykumar Gupta and Bhawna Nitin Gupta are well versed ...".
Weak refs (keep or drop): p8 (names them as the IPO committee) and p308 (names them as Managing Director / Whole-time Directors, i.e. KMP).

### BCSSL-07 — CIN and registered office — **FIX PAGE_REF**
Four refs do not carry the CIN or the registered office:
- p8 "CareEdge" and p9 "Manufacturing Facilities" are definitions pages; p61 is a "Nature" table; p277 is the CSR paragraph. None contains "Shah Industrial Estate" or the CIN.
Correct pages:
- p1: "CORPORATE IDENTITY NUMBER: U27209MH2019PLC335077 ... 2602, Parinee I, 7-A Shah Industrial Estate, Andheri (West), Mumbai - 400053".
- p3: "Registered Office and Corporate Office: 2602, Parinee I, 7-A Shah Industrial Estate ...".
- p319: "CIN: U27209MH2019PLC335077 | 2602, Parinee I, 7-A Shah Industrial Estate".
- p97, p98, p146, p287, p328 also carry the address.
User decision (2026-12-11): keep p277, which carries the registered office address; keep 3, 98, 146 for the same reason; remove 8, 9, 61. p8 and p9 are definitions pages and p61 is a property-lease table.
Proposed `page_ref`: **[1, 3, 97, 98, 146, 277, 287, 319, 328]** (remove 8, 9, 61).

### BCSSL-09 — fresh issue Rs 1,830.57 million, no offer for sale — **OK**
- p1: "each | aggregating up to | **₹1,830.57 million** | Not Applicable | Up to [●] Equity Shares" (OFS column "Not Applicable").
- p87: "Equity Shares, aggregating up to **₹1,830.57 million**".
- p123: "The Issue comprises a Fresh Issue ... aggregating up to ₹1,830.57 million."
All 7 refs carry the amount; p123 and p504 also confirm the fresh-issue-only structure.

### BCSSL-10 — price band — **OK**
- p3: "FOR CASH AT A PRICE OF ₹[●] PER EQUITY SHARE ... AGGREGATING UP TO **₹1,830.57 MILLION**".

### BCSSL-11 — EBITDA (PBT + finance costs + D&A) FY26, Rs 890.97 million — **OK**
Single ref p91 carries all three inputs: "d) Finance costs | 86.25 | **357.08** | 312.35"; "expense | 33.69 | **126.01** | 86.29"; PBT 407.88 on the same page. 407.88 + 357.08 + 126.01 = 890.97. The RHP does not report 890.97 as EBITDA; the expected answer states the formula, so this is correct.

### BCSSL-12 — EBITDA margin FY26, 6.80% — **OK**
The RHP does report it, and all 5 refs carry both lines:
- p137: "Adjusted EBITDA (₹ in millions) (6) | 321.74 | **860.90** | 740.92" and "Adjusted EBITDA Margin (in %) (7) | 8.10% | **6.80%**".
- p141: "Adjusted EBITDA Margin (in %) (7) | **6.80%** | 24.93%".
- p419: "Adjusted EBITDA (C) | 321.74 | 860.90" with revenue from operations 12,668.18. 860.90 / 12,668.18 = 6.80%.
The pages outside the list that contain "6.80" are cash-flow items "(6.80)" and RBI rates, correctly excluded.

### BCSSL-13 — PAT margin FY26, 2.41% — **FIX PAGE_REF**
Four refs carry 2.41 in another meaning:
- p343: "**2.41** CSR Expenses / 2.42" (employee-benefit note).
- p447: "**2.41** CSR Expenses ..." (CSR note).
- p422: "- | (1.20) | **2.41** | (1.66)" (ratio row).
- p423: "The Net Fixed Asset Turnover Ratio increased by **2.41** points to 8.92 times" (turnover ratio).
Correct pages:
- p402: "Net profit ratio | 3.80% | **2.41%** | 2.72% | 2.80%".
- p420: "Profit After tax Margin (B/D) (%) | 3.80% | **2.41%** | 2.72%".
- p452: "The Company's profit margin decreased ... to 2.41% in Fiscal 2026".
- p137/p248 KPI tables (PAT 305.39 and revenue 12,668.18); p91, p401, p417, p449.
Proposed `page_ref`: **[91, 137, 141, 242, 248, 401, 402, 417, 420, 449, 452]** (remove 343, 422, 423, 447).

### BCSSL-15 — total borrowings at 31 March 2026, Rs 3,384.54 million — **OK**
- p90: "Borrowings | 641.68 | **522.89**" (non-current) and "i) Borrowings | 2,095.22 | **2,861.65**" (current).
- p422: "Long Term Borrowing (A) | 641.68 | **522.89**"; "Short Term Borrowing (B) | 2,095.22 | **2,861.65**".
- p397: "Total | **3,384.54** | 15.52" (interest-rate sensitivity table, total borrowings).
- p342/p446/p461 carry the same split. 522.89 + 2,861.65 = 3,384.54.

### BCSSL-16 — revenue CAGR FY24→FY26 — **OK** (user decision, 2026-12-11)
The RHP table prints **29.51%**, not 29.50%. The user keeps the answer at **29.50%**, because the CAGR computed from the two revenue figures that the answer states is 29.50% when rounded half-up. The audit proposed 29.51%; the user did not accept it. The `page_ref` fix below is applied.
- p241 (Table 15, peer revenue): "Bombay Coated & Special Steel Limited | 7,552.59 | 10,557.07 | 12,668.18 | 3,970.80 | 20.00% | **29.51%**" (CAGR FY24-FY26 column).
The unrounded result: (12,668.18 / 7,552.59)^(1/2) − 1 = 29.5116%, which prints as 29.51%. The user's rounded answer is 29.50%.
Ref p344 is a false hit: "312.17 | 706.88 | **29.50** | 84.38 | 34.51" (a fixed-asset/CWIP note, not a CAGR).
Answer kept: **"29.50% (computed from revenue from operations of Rs 7,552.59 million in FY24 and Rs 12,668.18 million in FY26)"**.
Proposed `page_ref`: **[70, 91, 137, 241, 248, 417, 420]** — p241 states the CAGR; the others carry both years' revenue. Remove 344.

### BCSSL-17 — RoNW FY26, 25.12% — **OK**
- p135 (basis for price): "Weight | March 31, 2026 | **25.12** | 3 | March 31, 2025".
- p136: "30.41 | [●]* | **25.12** | Listed peers**".
- p411: "Return on Net Worth(4) (%) | 11.03% | **25.12%** | 34.54% | 38.84%".

### BCSSL-18 — registrar — **OK**
- p4: "KFin Technologies Limited | Selenium, Tower B"; p99: "Registrar to the Issue | KFin Technologies Limited". p1 (cover, caps) and p16 (definitions) also name it.

### BCSSL-20 — P/E at the cap price — **OK**
- p135: "Price/Earning ("P/E") ratio in relation to the Price Band of ₹ [●] to ₹ [●] per Equity Share | ... P/E at the Cap Price (no. of times) *". Price band blank, so the P/E is not disclosed. The ref supports the answer.

---

## Crystal Crop Protection Limited (`CRYSTALCP`, 634 pages)

### CRYSTALCP-01 — revenue from operations FY26, Rs 31,519.68 million — **OK**
- p191: "₹ in million | 11,971.49# | **31,519.68#** | 26,905.10# | 22,299.27#".
- p472: "... increased by 17.15% from ₹26,905.10 million in Financial Year 2025 to **₹31,519.68 million** in Financial Year 2026".
- p196: "Revenue from Operations1 | ₹ in million | **31,519.68#** | 13,947.63 | 32,383.15" (Crystal column of the peer table). All 12 refs correct.

### CRYSTALCP-02 — profit FY26, Rs 1,449.14 million — **OK**
- p106: "Profit for the period/ year | 1,357.83 | **1,449.14** | 1,183.92 | 872.37".
- p506: "... we reported a profit for the year of ₹1,449.14 million for the Financial Year 2026".
- p196: "PAT9 | ₹ in million | **1,449.14** | 2,958.33 | 5,429.75" (Crystal column). All 9 refs correct.

### CRYSTALCP-04 — profit Q1 FY27, Rs 1,357.83 million — **OK**
- p106: "Profit for the period/ year | **1,357.83** | 1,449.14 | 1,183.92".
- p502: "... profit for the period of ₹1,357.83 million in the three months ended June 30, 2026".
- p195 peer table: "PAT9 | **1,357.83** | 2,798.37 | 2,145.14". All 9 refs are the Q1 column.

### CRYSTALCP-05 — revenue FY25, Rs 26,905.10 million — **OK**
- p106: "11,971.49 | 31,519.68 | **26,905.10** | 22,299.27".
- p506: "... 20.65% to ₹26,905.10 million for the Financial Year 2025".
- p197: "Revenue from Operations1 | **26,905.10#** | 12,049.70 | 31,485.24". All 13 refs correct; no page missed.

### CRYSTALCP-06 — promoters — **OK**
- p443: "OUR PROMOTERS AND PROMOTER GROUP | Nand Kishore Aggarwal, Ankur Aggarwal, Komal Aggarwal and Ankur Aggarwal KNK Family Trust are the Promoters of our Company."
Weak ref: p1 names only "Ankur Aggarwal | Promoter Selling Shareholder" (one of the four). Keep or drop.

### CRYSTALCP-07 — CIN and registered office — **FIX PAGE_REF**
p536 is "GOVERNMENT AND OTHER APPROVALS" and contains neither the CIN nor the registered office (no keyword hit). Correct pages:
- p3: "Corporate Identity Number: U72100GJ1994PLC097033 | Registered Office: 206, 2nd Floor, Span Trade Centre ... Ellisbridge, / Ahmedabad 380 006".
- p118: "Crystal Crop Protection Limited | 206, 2nd Floor, Span Trade Centre | Opp. Kochrab Gandhi Ashram".
- p1: the address in the cover block ("... Ashram Road | Ellisbridge,").
Proposed `page_ref`: **[1, 3, 118]** (remove 536).

### CRYSTALCP-09 — fresh issue Rs 3,550.03 million, OFS 3,702,694 shares — **FIX PAGE_REF**
p133 is the capital-structure allotment history ("Date of allotment ... Number of equity shares allotted ... NIL") and carries neither figure. Correct pages:
- p102: "Fresh Issue(1) | [●] Equity Shares of face value ₹10 each aggregating up to **₹3,550.03 million** | Offer for Sale(2) | **Up to 3,702,694 Equity Shares**".
- p164: "The Offer comprises a Fresh Issue of [●] Equity Shares, aggregating up to **₹ 3,550.03 million** ... and an Offer for Sale of up to **3,702,694 Equity Shares**".
- p569: "... **₹ 3,550.03 million** by our Company and an Offer for Sale of up to **3,702,694 Equity Shares**".
- p1, p3, p15, p16, p17, p128, p165, p166 also carry one or both figures.
Proposed `page_ref`: **[1, 2, 3, 15, 16, 17, 102, 128, 164, 165, 166, 569]** (remove 133).

### CRYSTALCP-10 — price band — **OK**
- p3: "INITIAL PUBLIC OFFERING OF [●] EQUITY SHARES OF FACE VALUE OF ₹ 10 EACH ... AT A PRICE OF ₹ [●] PER EQUITY SHARE ... AGGREGATING UP TO ₹ [●] MILLION". Price band left blank, as expected.

### CRYSTALCP-11 — EBITDA FY26, Rs 4,562.29 million — **OK**
- p191: "₹ in million | 2,417.76 | **4,562.29** | 3,152.76 | 2,090.61".
- p466: "EBITDA (H = E+F+G) | 2,417.76 | **4,562.29** | ...". All 6 refs correct; no page missed.

### CRYSTALCP-12 — EBITDA margin FY26, 14.47% — **OK**
- p191: "% | 20.20 | **14.47** | 11.72 | 9.38".
- p196: "EBITDA Margin6 | % | **14.47** | 24.15 | 20.72".
- p466: "EBITDA Margin (%) (K = H/A*100) | 20.20 | **14.47** | 11.72". All 5 refs are the FY26 column.

### CRYSTALCP-13 — PAT margin FY26, 4.56% — **FIX PAGE_REF**
Eight refs hold 4.56 only as part of a longer number or another metric:
- p40 / p87 / p311 / p470: "... 22,024.**56** ..." (segment revenue common-size table; "4.56" comes from "22,024.56").
- p104: "Right-of-use asset | 1,588.41 | 1,614.**56**" (1,614.56).
- p106: "(4.70) | 134.**56** | 42.83" (other comprehensive income).
- p505: "miscellaneous expenses to ₹144.**56** million for the Financial Year 2025" (expense note).
- p509: "... to ₹144.**56** million ..." (same note).
Correct pages:
- p191: "% | 11.23 | **4.56** | 4.33 | 3.84".
- p196: "PAT Margin10 | % | **4.56** | 20.77 | 16.04".
- p467: "Profit for the year Margin (%) (C = B/A*100) | 11.23 | **4.56** | 4.33 | 3.84".
- p303 peer table: "3.84% | 4.33% | **4.56%** | 11.23% | Sumitomo"; p315; p500 ("1,357.83 | 11.23 | 1,449.14 | **4.56** | 1,183.92").
Proposed `page_ref`: **[191, 196, 303, 315, 467, 500]** (remove 40, 87, 104, 106, 311, 470, 505, 509).

### CRYSTALCP-15 — total borrowings at 31 March 2026, Rs 8,200.39 million — **FIX PAGE_REF (incomplete)**
The answer is derived and correct: 2,642.18 + 5,558.21 = 8,200.39. The RHP nowhere prints 8,200.39 (0 hits).
- p104: "i) Borrowings | 2,623.78 | **2,642.18** | 6,274.81 | 3,416.01" (non-current, FY26 column).
- p105: "i) Borrowings | 6,896.45 | **5,558.21** | 3,195.42 | 2,356.92" (current, FY26 column).
Both figures also appear on p467 and p468 (restated balance-sheet notes), which are missing from the list.
Proposed `page_ref`: **[104, 105, 467, 468]**.

### CRYSTALCP-16 — revenue CAGR FY24→FY26, 18.89% — **OK**
- p300: "Crystal Crop | **22,299.27** | 26,905.10 | **31,519.68**" and "22,299.27 | 26,905.10 | 31,519.68 | 11,971.49 | **18.89%**".
- p191: FY26 and FY24 revenue rows. The arithmetic agrees: (31,519.68 / 22,299.27)^(1/2) − 1 = 18.89%.

### CRYSTALCP-17 — RoNW FY26, 7.14% — **FIX PAGE_REF**
Five refs hold 7.14 in another meaning:
- p55 / p109 / p511 / p512: "... ₹2,29**7.14** million in the three months ended June 30, 2026 ..." (cash-flow narrative; 2,297.14 split across a line break).
- p72: "Senior Management (in %) | **7.14** | 26.67 | 26.67" (shareholding, not RoNW).
Correct pages:
- p189 (basis for offer price): "Weight | March 31, 2026 | **7.14** | 3 | March 31, 2025".
- p465: "Return on Net Worth (RoNW) (in %)(3) | 6.25 | **7.14** | 7.46 | 5.99".
- p190: "11.06 | 160.03 | **7.14** | Listed Peers**".
Proposed `page_ref`: **[189, 190, 465]** (remove 55, 72, 109, 511, 512).

### CRYSTALCP-18 — registrar — **OK**
- p121: "Registrar to the Offer | MUFG Intime India Private Limited (Formerly Link Intime India Private Limited)".
- p2, p3, p18, p19 name the same registrar. The expected answer matches the RHP wording.

### CRYSTALCP-20 — P/E at the cap price — **OK**
- p188: "PRICE/EARNING ("P/E") RATIO IN RELATION TO THE PRICE BAND OF ₹[●] TO ₹[●] PER EQUITY SHARE: | Particulars | P/E at Floor Price (number of times) * | P/E at Cap Price (number of times) *". Price band blank. The ref supports the answer.

---

## HGS (India) Limited (`HGSINDIALT`, 392 pages)

### HGSINDIALT-01 — revenue from operations FY26, Rs 4,516.41 lakhs — **FIX PAGE_REF (incomplete)**
All 11 refs are correct, but four pages that carry the FY26 figure are missing:
- p119: "Revenue from operations (1) | 310.59 | **4516.41** | 4907.98 | 3547.74" (KPI table).
- p149: the peer-comparison version of the same table.
- p270: "310.59 | 82.04% | **4516.41** | 92.33% | 4907.98" (common-size statement).
- p273: "... sales decrease from ... 4907.98 Lakhs in FY25 to Rs. **4516.41** Lakhs in FY 26".
Proposed `page_ref`: **[28, 31, 63, 119, 149, 150, 151, 154, 161, 215, 244, 251, 269, 270, 273]** (add 119, 149, 270, 273).

### HGSINDIALT-02 — profit FY26, Rs 1,164.03 lakhs — **FIX PAGE_REF (incomplete)**
All 8 refs are correct, but five pages that carry the FY26 figure are missing:
- p119: "PAT (4) | 111.2 | **1164.03** | 1050.55 | 399.77".
- p149: peer table, same row.
- p265: "Profit After Tax (Rs. In Lakhs) | 111.20 | **1164.03** | 1,050.55".
- p270: "111.20 | 29.37% | **1164.03** | 23.80% | 1050.55".
- p275: "Profit after tax for the financial year 2025-26 increased to **₹1164.03 Lakhs**".
Proposed `page_ref`: **[63, 119, 149, 215, 226, 252, 253, 263, 264, 265, 269, 270, 275]** (add 119, 149, 265, 270, 275).

### HGSINDIALT-04 — profit for the period ended 30 April 2026, Rs 111.20 lakhs — **OK**
- p63: "Profit for the Year (10-12) | **111.20** | 1,164.03 | 1,050.55".
- p273: "For the period ended April 30, 2026, the Company reported a restated profit after tax of ₹111.20 lakhs."
All 11 refs are the 30-04-2026 column. (The question says "month ended"; the RHP says "period ended" — same figure.)

### HGSINDIALT-05 — basic EPS FY26, Rs 13.64 — **OK**
- p63: "Basic (₹) | 1.30 | **13.64** | 10.61 | 3.51".
- p117: "3. | Financial Year 2025-2026 | **13.64**".
- p253: "Restated Basic and Diluted Earnings Per Share (Rs.) (B/D) * | 1.30 | **13.64**". All 5 refs correct.

### HGSINDIALT-06 — top ten customers FY26, 72.58% — **OK**
- p28: "90.05% | 3,278.15 | **72.58%** | 2,760.32 | 56.24%" (top-10 table, FY26 column).
- p277: "... our top 10 ... approximately 90.05%, **72.58%**, 56.24% and 61.24% ... respectively". No page outside the list carries it.

### HGSINDIALT-07 — promoters — **OK**
- p1: "Promoters of the Company | Anil Dass, Shashi Singh, Cecilia Margareta Singh Ramel and Sowar Private Limited".
- p3: "Promoters of our Company: Anil Dass, Shashi Singh, Cecilia Margareta Singh Ramel and Sowar Private Limited".

### HGSINDIALT-09 — offer size, fresh issue vs offer for sale — **OK**
All 7 refs carry the numbers.
- p59: "Offer of up to **28,80,000** Equity Shares ... Consisting of | Fresh Issue | Up to **23,26,000** Equity Shares ... | Offer for Sale | ... of Up to **5,54,000** equity shares".
- p80: "28,80,000 ... 23,26,000 ... 5,54,000" in the offer-structure table.
- p313: "The present Offer is of up to **28,80,000** Equity Shares of ₹10 each". 23,26,000 + 5,54,000 = 28,80,000.

### HGSINDIALT-10 — offer price — **OK**
- p3: "AT AN OFFER PRICE OF ₹ [●] PER EQUITY SHARE ... AGGREGATING UP TO ₹[●] LAKHS". Price not disclosed, as expected.

### HGSINDIALT-11 — EBITDA FY26, Rs 1,689.17 lakhs — **FIX PAGE_REF (incomplete)**
All 4 refs are correct, but two pages are missing:
- p149: "EBITDA (2) | 157.82 | **1689.17** | 1530.85 | 615.88" (peer table).
- p293: "depreciation and tax) | 157.82 | **169** ... 1,530.85 | 615.88" (EBITDA reconciliation).
Proposed `page_ref`: **[119, 149, 253, 265, 269, 293]** (add 149, 293).

### HGSINDIALT-12 — EBITDA margin FY26, 37.40% — **OK**
- p119: "EBITDA Margin (3) | 50.81% | **37.40%** | 31.19% | 17.36%".
- p149 and p269: same row. No other page carries 37.40. 1,689.17 / 4,516.41 = 37.40%.

### HGSINDIALT-13 — PAT margin FY26, 25.77% — **OK**
- p119: "PAT Margin (5) | 35.80% | **25.77%** | 21.40% | 11.27%".
- p254: "(i) Net profit ratio | 25.77% | 21.40% | 20.4%" (the FY24 20.4% disagrees with the KPI table's 11.27%, an RHP inconsistency; the FY26 value is the same). 1,164.03 / 4,516.41 = 25.77%.

### HGSINDIALT-15 — total borrowings at 31 March 2026 — **FIX EXPECTED**
The expected answer is wrong. At 31 March 2026 the company has **nil** borrowings; Rs 0.01 lakh is the **31 March 2025** column.
- p62 (Summary of restated consolidated statement of assets and liabilities): "Short Term Borrowings | – | – | **0.01** | –" for 30-04-2026 | 31-03-2026 | 31-03-2025 | 31-03-2024. "Long Term Borrowings | – | – | – | –".
- p229, Note 6 (Restated statement of short-term borrowings): "Canara Bank | – | – | **0.01** | –" and "Total | – | – | **0.01** | –" for the same four dates.
- p229 note: "Cash Credit Facility of ₹ 10 lakhs with Canara Bank" (the facility limit, not a drawn balance).
- p264: "A negligible overdue balance in the Canara Bank Cash Credit Account has been reclassified ... to 'Short-Term Borrowings'" (the (0.01) adjustment; this is the FY25 amount).
Proposed answer: **"Nil. HGS (India) had no borrowings as at March 31, 2026 (long-term and short-term both nil, p62 and Note 6 on p229). The Rs 0.01 lakh Canara Bank cash credit appears only in the March 31, 2025 column."**
`page_ref`: **[62, 229]** is correct — keep it.
D-039 must be corrected: it records this item as "Rs 0.01 lakhs (short-term cash credit from Canara Bank, p229)" and says p229 "shows 0.01 lakh". That reading took the FY25 column.

### HGSINDIALT-16 — revenue CAGR FY24→FY26, 12.83% — **FIX PAGE_REF (incomplete)**
The RHP does not print 12.83% (0 hits); the answer is computed: (4,516.41 / 3,547.74)^(1/2) − 1 = 12.83%. Only p119 is listed; many pages carry both years:
- p119: "Revenue from operations (1) | 310.59 | **4516.41** | 4907.98 | **3547.74**".
- p63: "Revenue From Operations | 310.59 | 4,516.41 | 4,907.98 | 3,547.74".
- p149, p150, p151, p154, p161, p215, p244, p251, p269, p270, p275 carry the same two figures.
Proposed `page_ref`: **[63, 119, 149, 215, 269]** (minimum that shows both years); add more if you keep rule (a) literally.

### HGSINDIALT-17 — RoNW FY26, 13.04% — **FIX PAGE_REF**
Two refs carry **−13.04%** (negative), a different figure in the shareholding/pledge table:
- p224: "0.00% | 0.00% | **-13.04%** | 0.00% | Cecilia Margareta Singh Ramel2".
- p225: "3,57,819 | 5.03% | **-13.04%** | Major Brijendra Singh (Retd)6".
Correct pages:
- p119: "RoNW(%)(7) | 1.23% | **13.04%** | 12.34% | 4.21%".
- p118 (basis for price): "Financial Year 2025-2026 | **13.04%** | 3".
- p253, p265, p269 carry the same RoNW row; p149 is the peer table version.
Proposed `page_ref`: **[118, 119, 149, 253, 265, 269]** (remove 224, 225).

### HGSINDIALT-18 — registrar — **OK**
- p2: "KFin Technologies Limited | Williams R"; p70: "KFin Technologies Limited | Registered Office: 301, The Centrium". p4 and p16 also name it.

### HGSINDIALT-20 — P/E at the cap price — **OK**
- p118: "2. Price Earning (P/E) Ratio in relation to the Price Band of ₹ [●] to ₹ [●] per Equity Share of Face Value of ₹ 10/-". Price band blank, so the P/E is not disclosed. The ref supports the answer.

---

## Mahanadi Coalfields Limited (`MAHACOAL`, 647 pages)

### MAHACOAL-01 — revenue from operations FY26, Rs 305,495.90 million — **FIX PAGE_REF (incomplete)**
Two pages carry the figure in Indian digit grouping and are missing:
- p325: "1,60,930.40 | 1,47,245.40 | **3,05,495.90** | 3,13,530.20 | 3,16,343.50".
- p410: the same row (common-size statement).
All 16 refs are correct; e.g. p128: "160,930.40 | 147,245.40 | **305,495.90** | 313,530.20 | 316,343.50"; p211: "... moderated to ₹305,495.90 million in Fiscal 2026".
Proposed `page_ref`: **[33, 46, 92, 127, 128, 133, 198, 204, 211, 220, 221, 240, 325, 410, 485, 487, 489, 515]** (add 325, 410).

### MAHACOAL-02 — profit FY26, Rs 106,981.20 million — **FIX PAGE_REF (incomplete)**
- p325: "48,806.60 | 45,737.10 | **1,06,981.20** | 1,08,251.20 | 1,18,415.50".
- p326: the same row (restated statement of profit and loss, lakh grouping).
All 11 refs are correct; e.g. p128: "48,806.60 | 45,737.10 | **106,981.20** | 108,251.20 | 118,415.50"; p213: "... declined to ₹106,981.20 million in Fiscal 2026".
Proposed `page_ref`: **[92, 128, 133, 198, 204, 213, 221, 240, 241, 325, 326, 489, 518]** (add 325, 326).

### MAHACOAL-04 — profit for the six months ended 30 September 2026, Rs 48,806.60 million — **OK**
- p92: "Profit for the period/year | **48,806.60** | 45,737.10 | 106,981.20".
- p515: "... increased by 6.71% to ₹48,806.60 million in the six months period ended September 30, 2026".
- p511: "... the period/year | **48,806.60** | 28.53% 45,737.10". All 10 refs carry the H1 FY27 column; no page missed.

### MAHACOAL-05 — top ten customers, H1 FY27, 51.95% — **OK**
- p30: "... top 10 customers, which accounted for **51.95%**, 58.04%, 55.94%, 55.71% and 53.30% of our revenue from operations in the six months periods ended September 30, 2026 and September 30, 2025 and Fiscals 2026, 2025 and 2024 ...".
- p265: "Total | 83,600.45 | **51.95%**". p239 and p529 repeat the sentence. No page missed.

### MAHACOAL-06 — promoters — **FIX PAGE_REF**
Three refs contain neither promoter nor the answer's entities:
- p288 ("OUR MANAGEMENT | Board of Directors"), p298 (audit-committee terms of reference) and p603 (definitions "Executor"/"Administrator") have no "Promoter" mention at all.
Correct pages:
- p6: "Our Promoters, namely, the President of India, acting through the Ministry of Coal, Government of India and Coal India Limited".
- p114: "All the Equity Shares held by one of our Promoter, Coal India Limited, were fully paid-up".
- p309: "The President of India, acting through the Ministry of Coal, Government of India is the promoter of Coal India Limited".
- p112 (nominee shareholders "jointly with Coal India Limited"), p306 (Coal India shareholding 6,618,363,000).
Weak refs (keep or drop): p46 (employee-reservation exemption; CIL as parent), p294 and p477 (approval from the President/CIL in the borrowing clause).
Proposed `page_ref`: **[6, 112, 114, 306, 309]** (remove 46, 288, 294, 298, 477, 603).

### MAHACOAL-07 — book running lead managers — **OK**
- p2: "SBI Capital Markets Limited | Aradhy Rajyaguru/Raghavendra Bhat" (cover BRLM block; Axis, BOB, IDBI and IIFL are on the same page).
- p101: "Book Running Lead Managers | SBI Capital Markets Limited | 1501, 15th floor ...".
- p557/p564: inter-se allocation table and contact table for all five banks.
Weak refs (keep or drop): p8 and p12 are definitions pages that name one bank each (e.g. "BOBCAPS | BOB Capital Markets Limited").

### MAHACOAL-09 — 661,836,300 shares, offer for sale only — **OK**
All 8 refs carry 661,836,300:
- p87: "Coal India Limited | Up to **661,836,300** Equity Shares of face value of ₹ 2".
- p574: "Initial public offering of up to **661,836,300** equity shares of face value ₹2 each ... comprising an Offer ...".
- p108 (capital structure) and p122 (objects: "to carry out the Offer for Sale of up to 661,836,300 equity shares") also carry it. No fresh issue is described.

### MAHACOAL-10 — price band — **OK**
- p3: "RED HERRING PROSPECTUS | Dated November 13, 2026 ... 100% Book Built Issue". The cover leaves the price as ₹ [●] (p1 and p574 carry the same blank). Price not disclosed, as expected.

### MAHACOAL-11 — EBITDA FY26, Rs 160,849.30 million — **OK**
- p128: "74,639.80 | 70,342.80 | **160,849.30** | 153,311.10 | 166,369.10".
- p212: "MCL reported EBITDA of ₹166,369.10 million in Fiscal 2024, which declined marginally (CAGR -1.67%) to ₹160,849.30 million in Fiscal 2026."
All 7 refs correct; no page missed.

### MAHACOAL-12 — EBITDA margin FY26, 47.45% — **OK**
- p128: "43.63 | 44.60 | **47.45** | 46.42 | 49.53".
- p241: "... we reported the highest EBITDA Margin ... at **47.45%**, 41.69% and 31.56%".
- p198: "... margins remained strong with EBITDA Margin of 47.45%". All 7 refs are FY26.

### MAHACOAL-13 — PAT margin FY26, 31.56% — **OK**
- p128: "28.53 | 29.00 | **31.56** | 32.77 | 35.25".
- p191: "... PAT was ₹106.98 billion, achieving ... margin of **31.56%**".
- p241: "... and PAT Margin ... at 47.45%, 41.69% and **31.56%**". All 10 refs are FY26.

### MAHACOAL-15 — total borrowings at 31 March 2026, Rs 31.60 million — **FIX PAGE_REF** (user found this on 2026-12-11)
- p90: "19.50 | 26.30 | **23.50** | 26.70 | 32.80" (non-current borrowings, FY26 column).
- p91: "Borrowings | **8.10** | 7.70 | 8.10" (current borrowings, FY26 column).
- p199: "... negligible external borrowings of **₹31.60 million** ... as at March 31, 2026".
23.50 + 8.10 = 31.60. p334/p335/p444/p445 carry the same total in the maturity tables.
- p367: wrong. It is a fixed-asset movement table; 31.60 and 8.10 are only parts of other numbers ("(131.60)", "7,588.10"). No borrowing figure on this page.
Proposed `page_ref`: **[90, 91, 199, 334, 335, 444, 445]** (remove 367).

### MAHACOAL-16 — revenue CAGR FY24→FY26, (1.73)% — **FIX PAGE_REF**
Nine refs hold "1.73" in another metric:
- p25: "Washed coal | 2.01 | 1.80% | 1.78 | **1.73%**" (dispatch percentages).
- p176: "... 551.**73** MT (Fiscal 2015) ..." (production volume).
- p222: "SECL | **1.73** | 1.76 | 1.89" (a peer ratio).
- p231 / p260 / p481: "1.80 | 1.78 | **1.73** | Washery rejects" (dispatch table).
- p238: "... 19.53% | 10.59% | **11.73%** ..." (state share; "1.73" is a substring of 11.73).
- p263: "KTL (JV) | 1,177.40 | **1.73%**" (another table).
- p512: "... a **1.73%** increase in average price per tonne" (price, not revenue CAGR).
Correct pages:
- p128: "% | – | **(1.73)** | 3. | EBITDA(3)" (KPI table; the row is revenue CAGR).
- p211: "MCL reported revenue from operations of ₹316,343.50 million in Fiscal 2024, which moderated to ₹305,495.90 million in Fiscal 2026, reflecting a **CAGR of -1.73%**".
- p198: "1,47,245.40 | 1,60,930.40 | **(1.73%)**"; p221: "313,530.20 | 305,495.90 | **(1.73)%**"; p133 and p240 carry the same KPI row.
Proposed `page_ref`: **[128, 133, 198, 211, 221, 240]** (remove 25, 176, 222, 231, 238, 260, 263, 481, 512).

### MAHACOAL-17 — RoNW FY26, 53.77% — **OK**
- p128: "22.29* | 23.87* | **53.77** | 62.81 | 80.56".
- p215: "MCL reported the highest RoNW of **53.77%** in Fiscal 2026".
- p223: "... at 62.81% and **53.77%**, respectively".
All 11 refs carry FY26 RoNW. p127 is the peer table where MCL's own P/E is "NA" and RoNW is 53.77.

### MAHACOAL-18 — registrar — **OK**
- p2: "KFin Technologies Limited | Williams R."; p3: "KFin Technologies Limited | 301, The Centrium, 3rd Floor". p12 (definitions) also names it.

### MAHACOAL-20 — P/E at the cap price — **OK**
- p126: "Price/Earnings (P/E) Ratio in relation to Price Band of ₹[●] to ₹[●] per Equity Share | ... P/E at the lower end of Price Band (no. of times)# | P/E at the higher end of Price band (no. of times)#".
- p127: peer table "P/E | RoNW (%)" with "**NA** 53.77%" for the company's own row. Both refs support the answer.

---

## Things to note before we change anything

1. **One expected answer is wrong** (HGSINDIALT-15). It needs a SPEC-level check: the golden set is the ground truth for R-002, and Runs 2–9 used this reference. BCSSL-16 stays at 29.50% by user decision (to note, not to change).
2. **D-039 is partly wrong.** It records HGSINDIALT-15 as fixed to "Rs 0.01 lakhs" and says p229 shows 0.01 lakh. p229 Note 6 shows 0.01 in the **31-03-2025** column and "–" for 31-03-2026.
3. **21 page_refs are wrong** (different metric, different company, or a longer number that contains the answer as a substring), and **9 are incomplete**. The "search for the number" defect D-039 describes is still present in most of these.
4. **`page_ref` rule.** I used option (a), D-022's "every page carrying the figure". If you prefer option (b), tell me and I will rewrite the proposed lists as a minimal answering page.
5. **What I did not check:** the 20 holdout items, the re-scoring of old runs, and whether a page's printed page number matches the physical page (the audit uses `scratch/pdf_text` index + 1, D-026).
6. **Done on 2026-12-11 (user approved):** the 21 page_ref fixes, the HGSINDIALT-15 expected-answer fix and the BCSSL-16 `page_ref` fix are applied to the 80 tuning items. BCSSL-16 keeps its 29.50% answer (user decision). The 20 holdout items are untouched.

## Applied (2026-12-11)

- `eval/golden_set.json`: 23 tuning items changed (21 FIX items + BLSPOLY-12 and MAHACOAL-15, which the user found after the audit). Every new page was re-checked against `scratch/pdf_text`; the answer number is present on every kept page and the dropped pages were re-read.
- The user found three refs the audit had passed:
  - BLSPOLY-12: p242 and p248 show the **Shakun Polymers** PAT margin, not BLS EBITDA margin.
  - BCSSL-07: user chose the ref set [1, 3, 97, 98, 146, 277, 287, 319, 328] (address pages count, but not the definitions pages 8/9 or the lease table p61).
  - MAHACOAL-15: p367 has no borrowing figure; its 31.60 and 8.10 are parts of other numbers.
- BCSSL-16: `page_ref` = [70, 91, 137, 241, 248, 417, 420]; the answer stays "29.50% ..." (user decision 2026-12-11).
- D-039 corrected (2026-12-11) in `docs/DECISIONS.md`, and the "Golden set fix (D-039)" paragraph in `docs/RESULTS.md` now says HGSINDIALT-15 is "Nil" at 31 March 2026. BCSSL-16 keeps its 29.50% answer, so it needs no re-score. The manual verdict for HGSINDIALT-15 stays 0 because "Nil" against "Nil" gives no figure to compare (RESULTS, Run 4 notes).
- No eval was run. Nothing was committed.
