"""THROWAWAY spike (Slice 6j): build a human-labelled table-page ground truth.

Picks a stratified sample of pages from the 5 golden-set RHPs, renders each page
to PNG and writes `labeler.html`, a local page for labelling them by keyboard.

Run from the repo root:
    .venv\\Scripts\\python spikes\\table_gt\\make_sample.py

Outputs (in spikes/table_gt/):
    pages/<RHP>_p<NNN>.png   page images (do not commit: ~20-30 MB)
    sample.json              page list + cheap-check features + stratum sizes
    labeler.html             open in a browser and label

The labeller never sees the check values or strata, so labels are blind.
"""
import json
import os
import random
import re
import sys

import fitz

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
import document_processor as dp  # noqa: E402

PDFS = {
    "BLS": "IPO_Documents/BLS Polymers Limited_RHP.pdf",
    "BCSSL": "IPO_Documents/Bombay Coated and Special Steels Limited_RHP.pdf",
    "CRYSTALCP": "IPO_Documents/Crystal Crop Protection Ltd_RHP.pdf",
    "HGS": "IPO_Documents/HGSINDIALIMITED RHP FINAL.pdf",
    "MAHACOAL": "IPO_Documents/Mahanadi Coalfields Ltd - (RHP).pdf",
}
NUM = re.compile(r"^\(?-?[\d,]*\d(\.\d+)?%?\)?#?$")
DPI = 110
SEED = 2026_12_06

# Per RHP: 30 pages. Strata are disjoint, assigned in this order.
STRATA = [
    ("numbers_and_lines", 6, lambda f: f["nums"] >= 15 and f["segs"] >= 10),
    ("numbers_no_lines", 8, lambda f: f["nums"] >= 15 and f["segs"] < 10),
    ("lines_few_numbers", 6, lambda f: f["nums"] < 15 and f["segs"] >= 10),
    ("neither", 10, lambda f: True),  # recall check: tables every cheap check misses
]


def features(page):
    words = page.get_text("words")
    nums = [w for w in words if NUM.match(w[4]) and any(c.isdigit() for c in w[4])]
    rows = {}
    for w in nums:
        rows.setdefault(round(w[3] / 3), []).append(w)
    segs = sum(1 for d in page.get_drawings() for it in d["items"] if it[0] in ("l", "re"))
    return {
        "nums": len(nums),
        "aligned_rows": sum(1 for v in rows.values() if len(v) >= 3),
        "segs": segs,
        "current_gate": dp._page_likely_has_table(page.get_text("text")),
    }


def main():
    rnd = random.Random(SEED)
    out_pages = os.path.join(HERE, "pages")
    os.makedirs(out_pages, exist_ok=True)
    sample, strata_sizes = [], {}
    for rhp, path in PDFS.items():
        doc = fitz.open(path)
        feats = []
        for i in range(len(doc)):
            f = {"rhp": rhp, "page": i + 1, **features(doc[i])}
            for name, _, cond in STRATA:
                if cond(f):
                    f["stratum"] = name
                    break
            feats.append(f)
        strata_sizes[rhp] = {"total_pages": len(doc)}
        for name, k, _ in STRATA:
            pool = [f for f in feats if f["stratum"] == name]
            strata_sizes[rhp][name] = len(pool)
            for f in rnd.sample(pool, min(k, len(pool))):
                f["png"] = f"pages/{rhp}_p{f['page']:03d}.png"
                doc[f["page"] - 1].get_pixmap(dpi=DPI).save(os.path.join(HERE, f["png"]))
                sample.append(f)
        print(rhp, strata_sizes[rhp], flush=True)
    rnd.shuffle(sample)  # blind order: no grouping by RHP or stratum
    for n, f in enumerate(sample, 1):
        f["id"] = n
    json.dump({"seed": SEED, "dpi": DPI, "strata_sizes": strata_sizes, "pages": sample},
              open(os.path.join(HERE, "sample.json"), "w"), indent=1)
    items = [{"id": f["id"], "key": f"{f['rhp']}_p{f['page']:03d}", "png": f["png"]} for f in sample]
    tpl = open(os.path.join(HERE, "labeler_template.html"), encoding="utf-8").read()
    open(os.path.join(HERE, "labeler.html"), "w", encoding="utf-8").write(
        tpl.replace("/*__ITEMS__*/[]", json.dumps(items)))
    print(f"{len(sample)} pages -> {os.path.join(HERE, 'labeler.html')}")


if __name__ == "__main__":
    main()
