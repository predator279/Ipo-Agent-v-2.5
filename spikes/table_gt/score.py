"""THROWAWAY spike (Slice 6j): score table-page detectors against the human labels.

Run from the repo root:
    .venv\\Scripts\\python spikes\\table_gt\\score.py

Ground truth: spikes/table_gt/table_gt_labels.json (human, 150 pages, blind).
Sampling was stratified per RHP (see sample.json strata_sizes), so every sampled
page carries weight = stratum population / pages sampled from that stratum, and
recall / precision / pages-selected are population estimates for the 5 RHPs.
`unsure` pages are excluded from scoring.
"""
import json
import os
import re
import sys
import time
from collections import defaultdict

import fitz
import pdfplumber

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
import document_processor as dp  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
PDFS = {
    "BLS": "IPO_Documents/BLS Polymers Limited_RHP.pdf",
    "BCSSL": "IPO_Documents/Bombay Coated and Special Steels Limited_RHP.pdf",
    "CRYSTALCP": "IPO_Documents/Crystal Crop Protection Ltd_RHP.pdf",
    "HGS": "IPO_Documents/HGSINDIALIMITED RHP FINAL.pdf",
    "MAHACOAL": "IPO_Documents/Mahanadi Coalfields Ltd - (RHP).pdf",
}
NUM = re.compile(r"^\(?-?[\d,]*\d(\.\d+)?%?\)?#?$")


def numeric_cells(tables):
    return sum(1 for t in tables for row in t for c in row for ln in (c or "").split("\n")
               if NUM.match(ln.strip().replace(" ", "")) and any(ch.isdigit() for ch in ln))


def repaired_count(tables):
    n = 0
    for t in tables:
        try:
            n += bool(dp._repair_table(t))
        except Exception:
            pass
    return n


def main():
    S = json.load(open(os.path.join(HERE, "sample.json")))
    L = json.load(open(os.path.join(HERE, "table_gt_labels.json"), encoding="utf-8"))
    sampled = defaultdict(int)
    for p in S["pages"]:
        sampled[(p["rhp"], p["stratum"])] += 1

    timing = defaultdict(float)
    docs = {k: (fitz.open(v), pdfplumber.open(v)) for k, v in PDFS.items()}
    rows = []
    for p in S["pages"]:
        key = f"{p['rhp']}_p{p['page']:03d}"
        lab = L[key]
        m, pl = docs[p["rhp"]]
        i = p["page"] - 1
        t0 = time.perf_counter()
        try:
            lines_t = [f.extract() for f in (pl.pages[i].find_tables() or [])]
        except Exception:
            lines_t = []
        timing["pdfplumber lines"] += time.perf_counter() - t0
        t0 = time.perf_counter()
        try:
            text_t = [f.extract() for f in (pl.pages[i].find_tables(
                {"vertical_strategy": "text", "horizontal_strategy": "text"}) or [])]
        except Exception:
            text_t = []
        timing["pdfplumber text"] += time.perf_counter() - t0
        t0 = time.perf_counter()
        try:
            fz_t = [t.extract() for t in m[i].find_tables().tables]
        except Exception:
            fz_t = []
        timing["pymupdf find_tables"] += time.perf_counter() - t0
        rows.append({
            "key": key, "rhp": p["rhp"], "stratum": p["stratum"],
            "w": S["strata_sizes"][p["rhp"]][p["stratum"]] / sampled[(p["rhp"], p["stratum"])],
            "label": lab["label"], "ruled": lab.get("ruled"),
            "nums": p["nums"], "aligned": p["aligned_rows"], "segs": p["segs"], "gate": p["current_gate"],
            "pl_lines": repaired_count(lines_t) > 0,
            "pl_lines_fin": numeric_cells(lines_t) >= 6,
            "pl_text": len(text_t) > 0,
            "fz": len(fz_t) > 0,
        })
    json.dump(rows, open(os.path.join(HERE, "scored_pages.json"), "w"), indent=1)

    det = {
        "current gate (3+ numbers on a line)": lambda r: r["gate"],
        "numbers >= 15": lambda r: r["nums"] >= 15,
        "numbers >= 25": lambda r: r["nums"] >= 25,
        "aligned rows >= 3": lambda r: r["aligned"] >= 3,
        "drawn lines >= 10": lambda r: r["segs"] >= 10,
        "numbers >= 15 OR lines >= 10": lambda r: r["nums"] >= 15 or r["segs"] >= 10,
        "aligned >= 3 OR lines >= 10": lambda r: r["aligned"] >= 3 or r["segs"] >= 10,
        "pdfplumber lines (any table)": lambda r: r["pl_lines"],
        "pdfplumber lines (>= 6 numeric cells)": lambda r: r["pl_lines_fin"],
        "pdfplumber text strategy": lambda r: r["pl_text"],
        "pymupdf find_tables": lambda r: r["fz"],
        "every page": lambda r: True,
    }
    scored = [r for r in rows if r["label"] != "unsure"]
    total_w = sum(r["w"] for r in rows)
    targets = {
        "financial table": lambda r: r["label"] == "financial_table",
        "any table": lambda r: r["label"] in ("financial_table", "text_table"),
        "borderless/mixed financial": lambda r: r["label"] == "financial_table" and r["ruled"] in ("borderless", "mixed"),
    }
    print(f"pages scored {len(scored)} (unsure excluded {len(rows) - len(scored)}); "
          f"population {total_w:.0f} pages")
    for tname, tf in targets.items():
        pos_w = sum(r["w"] for r in scored if tf(r))
        npos = sum(1 for r in scored if tf(r))
        print(f"\n=== target: {tname}  (sample n={npos}, est. {pos_w:.0f} pages = {pos_w / total_w:.0%} of all pages)")
        print(f"{'detector':40} {'recall':>7} {'precision':>9} {'pages sent':>10}  missed (sample)")
        for dname, df in det.items():
            tp = sum(r["w"] for r in scored if tf(r) and df(r))
            sel = sum(r["w"] for r in scored if df(r))
            missed = [r["key"] for r in scored if tf(r) and not df(r)]
            print(f"{dname:40} {tp / pos_w:7.0%} {tp / max(sel, 1e-9):9.0%} {sel / total_w:10.0%}  "
                  f"{len(missed)}: {', '.join(missed[:6])}{' ...' if len(missed) > 6 else ''}")
    print("\nTime on these 150 pages:")
    for k, v in timing.items():
        print(f"   {k:22} {v:6.1f}s  ({v / len(rows) * 1000:.0f} ms/page)")


if __name__ == "__main__":
    main()
