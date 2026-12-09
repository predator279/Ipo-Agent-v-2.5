"""THROWAWAY spike for Slice 6j (D-024). Not imported by the app.

For each Run 5 numeric item where a chunk from the figure's page was retrieved
but the answer was wrong, open the figure's page(s) and check whether a table
engine puts the expected figure in a cell that carries a row label and a
fiscal-year column header.

Engines:
  lines  - pdfplumber find_tables() defaults (what document_processor.py uses now)
  text   - pdfplumber find_tables() with vertical/horizontal_strategy="text"

Usage: .venv\\Scripts\\python spikes\\borderless_tables.py [--engine lines|text|all] [--verbose]
"""
import argparse
import json
import re
import sys

import pdfplumber

sys.stdout.reconfigure(encoding="utf-8")

RUN = "eval/runs/table_parse-20261205T174553.json"
PDFS = {
    "BLS Polymers Limited": "IPO_Documents/BLS Polymers Limited_RHP.pdf",
    "Bombay Coated and Special Steels Limited": "IPO_Documents/Bombay Coated and Special Steels Limited_RHP.pdf",
    "Crystal Crop Protection Limited": "IPO_Documents/Crystal Crop Protection Ltd_RHP.pdf",
    "HGS India Limited": "IPO_Documents/HGSINDIALIMITED RHP FINAL.pdf",
    "Mahanadi Coalfields Limited": "IPO_Documents/Mahanadi Coalfields Ltd - (RHP).pdf",
}
# Run 5 numeric items: chunk from the figure's page retrieved, answer wrong/refused.
TARGETS = [
    "BLSPOLY-02", "BLSPOLY-04", "BLSPOLY-12", "BLSPOLY-13",
    "BCSSL-02", "BCSSL-05", "BCSSL-12", "BCSSL-13", "BCSSL-17",
    "CRYSTALCP-11", "CRYSTALCP-13", "CRYSTALCP-16",
    "HGSINDIALT-02", "HGSINDIALT-04", "HGSINDIALT-05", "HGSINDIALT-11", "HGSINDIALT-15",
]
ENGINES = {
    "lines": {},
    "text": {"vertical_strategy": "text", "horizontal_strategy": "text"},
}
NUM = re.compile(r"^[\(\-]?[\d,]+(\.\d+)?%?\)?#?$")


def norm(s):
    s = re.sub(r"\s*([,.])\s*", r"\1", s or "")
    return s.replace(",", "")


def figure(exp):
    m = re.search(r"\d[\d,]*\.\d+|\d[\d,]{3,}", exp)
    return m.group(0).replace(",", "") if m else None


def wanted_period(question):
    q = question.lower()
    if "three months" in q or "june 30" in q or "quarter" in q:
        return ("2026", "june")
    m = re.search(r"fy\s?(\d{2})|fiscal\s?(20\d{2})|march 31, (20\d{2})", q)
    if m:
        y = m.group(1) and "20" + m.group(1) or m.group(2) or m.group(3)
        return (y, None)
    return ("2026", None)


def header_for(table, r, c):
    """Text above the cell in its column: the rows before the first numeric row."""
    parts = []
    for row in table[:r]:
        cell = row[c] if c < len(row) else None
        if cell and not NUM.match(cell.strip().replace(" ", "")):
            parts.append(cell)
    return " ".join(" ".join(parts).split())


def row_label(row, c):
    for cell in row[:c]:
        if cell and not NUM.match(cell.strip().replace(" ", "")):
            return " ".join(cell.split())
    return ""


def check(table, fig, period):
    for r, row in enumerate(table):
        for c, cell in enumerate(row):
            if not cell:
                continue
            lines = [norm(x) for x in cell.split("\n")]
            if not any(fig == x.strip("()#%₹ ").rstrip("%") or x.startswith(fig) for x in lines):
                continue
            multi = len(cell.split("\n")) > 1
            head = header_for(table, r, c)
            label = row_label(row, c)
            year, month = period
            year_ok = year in head or ("fy" + year[2:]) in head.lower().replace(" ", "")
            month_ok = month is None and "june" not in head.lower() or month and month in head.lower()
            ok = bool(label) and year_ok and month_ok and not multi
            return {"found": True, "ok": ok, "label": label, "header": head[:80], "merged_cell": multi}
    return {"found": False, "ok": False}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="all")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    engines = list(ENGINES) if a.engine == "all" else [a.engine]
    items = {i["id"]: i for i in json.load(open(RUN, encoding="utf-8"))["items"]}
    score = {e: 0 for e in engines}
    pdfs = {}
    for tid in TARGETS:
        it = items[tid]
        fig = figure(it["expected_answer"])
        period = wanted_period(it["question"])
        path = PDFS[it["ipo_name"]]
        pdf = pdfs.setdefault(path, pdfplumber.open(path))
        pages = [p for p in it["page_ref"] if fig and fig in norm(pdf.pages[p - 1].extract_text() or "")]
        print(f"\n{tid}  fig={fig}  period={period}  pages_with_fig={pages}")
        print(f"   Q: {it['question'][:110]}")
        for e in engines:
            best = {"found": False, "ok": False}
            hit_page = None
            for p in pages:
                for t in pdf.pages[p - 1].find_tables(ENGINES[e]) or []:
                    res = check(t.extract(), fig, period)
                    if res["found"] and (not best["found"] or res["ok"] and not best["ok"]):
                        best, hit_page = res, p
                if best["ok"]:
                    break
            score[e] += best["ok"]
            if best["found"]:
                print(f"   [{e:5}] p{hit_page} ok={best['ok']} merged={best['merged_cell']} "
                      f"label='{best['label'][:45]}' header='{best['header']}'")
            else:
                print(f"   [{e:5}] figure not in any detected table cell")
    print("\nCorrectly labelled (row label + right period column, single-value cell):")
    for e in engines:
        print(f"   {e:5}: {score[e]}/{len(TARGETS)}")


if __name__ == "__main__":
    main()
