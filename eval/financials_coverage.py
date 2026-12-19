r"""R-020b step 1 (D-065): no-LLM coverage check of the financials stage.

For 13 IPOs (5 golden + the 8 with revenue/EBITDA/PAT empty but in the RHP per
the R-020a gap report) it builds the financials-stage context with each
candidate set and reports:

  rows   for revenue, EBITDA, PAT and CFO: is a multi-year row in the context
         (a label line with >= 3 figures, or >= 3 long-form "label — year: figure" lines)
  golden golden numeric figures found in offer + financials context (golden IPOs)
  chars  financials context size

Sets:
  b_today      today's FINANCIAL_QUERIES, k=8
  c_short      b + statement / cash-flow short queries, k=8
  d_siblings   c + every other table chunk of each retrieved table page
  f_table_sib  c + the other chunks of each retrieved table (same `table_id`, which
               the parser already stores on every table chunk), not the whole page
  g_nbr2       c + neighbour parts: same `table_id`, parts within +-2 of each
               retrieved part (a long table is not pulled in whole)
  e_stmt_sib   c + siblings only of retrieved statement tables (P&L, cash flow,
               summary financial information), by the chunk's own heading

The golden IPOs BLS, BCSSL and HGS no longer have v2_ collections (evicted,
D-030); their frozen exp_hyb_ collections (same hybrid layout, D-035) are used.

    .venv\Scripts\python -m eval.financials_coverage
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
K = 8
NBR = 2   # g_nbr2: sibling parts within +-2 of a retrieved part

NEW_QUERIES = (
    "Restated Consolidated Statement of Profit and Loss",
    "Revenue from operations Other income Total income",
    "Summary of Financial Information",
    "Restated Statement of Cash Flows",
    "Net cash from operating activities",
    "EBITDA reconciliation Profit before tax Finance costs Depreciation",
)

GOLDEN = {  # symbol -> (name, collection)
    "BLSPOLY": ("BLS Polymers Limited", "exp_hyb_BLS Polymers Limited"),
    "BCSSL": ("Bombay Coated and Special Steels Limited", "exp_hyb_Bombay Coated and Special Steels Limited"),
    "CRYSTALCP": ("Crystal Crop Protection Limited", "v2_Crystal Crop Protection Limited"),
    "HGSINDIALT": ("HGS India Limited", "exp_hyb_HGS India Limited"),
    "MAHACOAL": ("Mahanadi Coalfields Limited", "v2_Mahanadi Coalfields Limited"),
}
GAP_IPOS = ("Anjali Labtech Limited", "Oravel Stays Limited", "APPL Containers Limited",
            "Lalbaba Engineering Limited", "Carlsberg India Limited", "Ujin Pharma Limited",
            "Harit Industries Limited", "Eco Fuel Systems (India) Limited")

LABELS = {
    "revenue": r"revenue from operations",
    "ebitda": r"\bEBITDA\b(?!\s*margin)",
    "pat": r"(profit after tax|profit for the (period|year)|restated profit)",
    "cfo": r"cash\s+(flows?\s+)?(generated\s+)?(from|used\s+in|\(used\s+in\))[^\n|]{0,25}?operating\s+activities",
}
_FIG = re.compile(r"\(?-?\d[\d,]*\.\d{1,2}\)?")
STATEMENT_RX = re.compile(r"statement of (consolidated )?(profit and loss|cash flows?)|summary (of )?(restated )?"
                          r"(consolidated )?(statement of )?(financial information|profit and loss)|cash flow statement",
                          re.I)
_NOT_A_ROW = re.compile(r"percentage|%|customer|top \d|as a share", re.I)


def has_row(field: str, context: str) -> bool:
    """A multi-year row for the field: one label line with >= 3 figures, or
    >= 3 long-form lines 'label — period: figure'."""
    rx = re.compile(LABELS[field], re.I)
    long_form = 0
    for line in context.split("\n"):
        if not rx.search(line) or _NOT_A_ROW.search(line):
            continue
        figs = _FIG.findall(line.split("—")[-1] if "—" in line else line)
        if "—" in line and len(figs) >= 1:
            long_form += 1
        if len(_FIG.findall(line)) >= 3:
            return True
    return long_form >= 3


def figure_of(expected):
    m = re.search(r"\d[\d,]*\.\d+%?|\d{1,3}(?:,\d{2,3})+%?", expected or "")
    return m.group(0).replace(",", "") if m else None


def _retry(fn, *a, tries=3, **k):
    """Qdrant Cloud read/handshake timeouts happen on long runs: retry, then raise."""
    import time
    for i in range(tries):
        try:
            return fn(*a, **k)
        except Exception as e:
            if i == tries - 1:
                raise
            print(f"  retry {i + 1} after: {str(e)[:80]}")
            time.sleep(5 * (i + 1))


def _search_fns(collection):
    from api import retrieval as r
    from qdrant_client import models
    client = r._get_qdrant_client()

    def search(q, k):
        return _retry(r.hybrid_search, collection, q, k)

    by_page = None   # Qdrant Cloud refuses a metadata.page filter without a payload index: read once, group here

    def siblings(page):
        nonlocal by_page
        if by_page is None:
            by_page, offset = {}, None
            while True:
                pts, offset = _retry(client.scroll, collection, limit=256, offset=offset,
                                     with_payload=True, with_vectors=False)
                for p in pts:
                    md = p.payload.get("metadata") or {}
                    if md.get("type") == "table":
                        text = p.payload.get("page_content", "")
                        by_page.setdefault(("page", md.get("page")), []).append(text)
                        by_page.setdefault(("table", md.get("table_id")), []).append(text)
                        by_page.setdefault(("tpart", md.get("table_id")), []).append((md.get("part") or 0, text))
                if offset is None:
                    break
        if page[0] == "nbr":             # ("nbr", table_id, part): parts within NBR of that part
            _, tid, part = page
            return [txt for pt, txt in by_page.get(("tpart", tid), []) if abs(pt - part) <= NBR]
        return by_page.get(page, [])     # page is a ("page", n) or ("table", id) key
    return search, siblings


def build_context(search, queries, k=K, siblings=None, only_statements=False, by="page"):
    seen, chunks, table_pages = set(), [], []
    for q in queries:
        docs = search(q, k)
        docs = sorted(docs, key=lambda d: 0 if d.metadata.get("type") == "table" or "[TABLE" in d.page_content else 1)
        for d in docs:
            t = d.page_content.strip()
            if t not in seen:
                seen.add(t)
                chunks.append(t)
            head = d.page_content[:300]
            if by == "nbr":
                key = ("nbr", d.metadata.get("table_id"), d.metadata.get("part") or 0)
            else:
                key = (by, d.metadata.get("page") if by == "page" else d.metadata.get("table_id"))
            if siblings and d.metadata.get("type") == "table" and key not in table_pages \
                    and (not only_statements or STATEMENT_RX.search(head)):
                table_pages.append(key)
    added = 0
    if siblings:
        for page in table_pages:
            for t in siblings(page):
                t = t.strip()
                if t and t not in seen:
                    seen.add(t)
                    chunks.append(t)
                    added += 1
    return "\n\n---\n\n".join(chunks), added


def main():
    if sys.stdout.encoding != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    sys.path.insert(0, str(ROOT))
    import ipo_extractor as ex

    today = tuple(ex.FINANCIAL_QUERIES)
    sets = {"b_today": (today, False), "c_short": (today + NEW_QUERIES, False),
            "d_siblings": (today + NEW_QUERIES, True), "e_stmt_sib": (today + NEW_QUERIES, "stmt"),
            "f_table_sib": (today + NEW_QUERIES, "table"), "g_nbr2": (today + NEW_QUERIES, "nbr")}
    only = [a.split("=", 1)[1].split(",") for a in sys.argv[1:] if a.startswith("--sets=")]
    if only:
        sets = {k: v for k, v in sets.items() if k in only[0]}
    golden = json.loads((ROOT / "eval" / "golden_set.json").read_text(encoding="utf-8"))
    items = [g for g in golden if g["type"] in ("numeric", "derived") and figure_of(g["expected_answer"])]

    targets = [(sym, name, col) for sym, (name, col) in GOLDEN.items()] + \
              [(None, name, "v2_" + name.replace("(", "").replace(")", "")) for name in GAP_IPOS]
    out = {"sets": list(sets), "ipos": []}
    for sym, name, col in targets:
        search, sib = _search_fns(col)
        offer_ctx, _ = build_context(search, tuple(ex.OFFER_QUERIES))
        row = {"ipo": name, "collection": col, "sets": {}}
        for sname, (queries, use_sib) in sets.items():
            ctx, added = build_context(search, queries, siblings=sib if use_sib else None,
                                       only_statements=use_sib == "stmt",
                                       by=use_sib if use_sib in ("table", "nbr") else "page")
            res = {"chars": len(ctx), "siblings_added": added,
                   "rows": {f: has_row(f, ctx) for f in LABELS}}
            if sym:
                gi = [g for g in items if g["id"].startswith(sym + "-")]
                both = (offer_ctx + "\n" + ctx).replace(",", "")
                hits = [g["id"] for g in gi if figure_of(g["expected_answer"]) in both]
                res["golden"] = [len(hits), len(gi)]
                res["golden_hits"] = hits
            row["sets"][sname] = res
        out["ipos"].append(row)
        print(f"{name[:34]:<34} " + " | ".join(
            f"{s}: {''.join(f[0].upper() if v else '.' for f, v in r['rows'].items())}"
            f" {r['chars'] // 1000}k" + (f" g{r['golden'][0]}/{r['golden'][1]}" if 'golden' in r else "")
            for s, r in row["sets"].items()))

    print("\nRows found (of 13 IPOs) and total context:")
    for s in sets:
        rs = [i["sets"][s] for i in out["ipos"]]
        counts = {f: sum(r["rows"][f] for r in rs) for f in LABELS}
        g = [sum(r["golden"][0] for r in rs if "golden" in r), sum(r["golden"][1] for r in rs if "golden" in r)]
        print(f"  {s:<11} " + ", ".join(f"{f} {n}/13" for f, n in counts.items())
              + f", golden {g[0]}/{g[1]}, avg chars {sum(r['chars'] for r in rs) // len(rs):,}")
    ref = "b_today" if "b_today" in sets else next(iter(sets))
    base = {i["ipo"]: set(i["sets"][ref].get("golden_hits", [])) for i in out["ipos"]}
    for s in [x for x in sets if x != "b_today"]:
        lost = sorted(x for i in out["ipos"] for x in base[i["ipo"]] - set(i["sets"][s].get("golden_hits", [])))
        print(f"  golden figures lost by {s} vs {ref}: {lost or 'none'}")
    path = ROOT / "eval" / "runs" / ("financials_coverage.json" if not only else
                                     f"financials_coverage_{'_'.join(sets)}.json")
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"rows: {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
