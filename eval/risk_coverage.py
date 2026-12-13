r"""R-018 (D-062): no-LLM risk coverage check (0 LLM calls).

For the 5 golden IPOs it finds the Risk Factors section in the saved page text
(scratch/pdf_text/<SYM>.json, physical pages from 1, D-026), runs each candidate
query set and scores how much of that section the retrieved chunks cover:
  pages     distinct Risk Factors pages among the retrieved chunks
  headings  numbered risk headings ("12. We depend ...") on those pages
Sets:
  a_legacy_dense_today  legacy (unprefixed) collection, dense, today's query, k=6
  b_v2_hybrid_today     v2_ collection, shared hybrid search, today's query, k=6
  c_v2_hybrid_short     v2_ collection, shared hybrid search, short queries, k=8
Legacy page numbers may not follow D-026 (collections built before Slice 6j).

R-019 (D-063): `--section strengths` scores the "Our Strengths" section the same
way (pages only; sets b, c and d), written to eval/runs/strength_coverage.json.

Run: .venv\Scripts\python -m eval.risk_coverage [--section strengths]
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

TODAY_QUERY = ["risk factors key risks litigation regulatory principal risks"]
SHORT_QUERIES = [
    "Internal Risk Factors",
    "External Risk Factors",
    "Risks Relating to the Offer",
    "Risks relating to our Business",
    "dependence on key customers and suppliers",
    "raw material prices and supply",
    "working capital and indebtedness",
    "outstanding litigation against our Company",
    "government approvals licences and permits",
    "competition in our industry",
]

STRENGTH_TODAY_QUERY = ["competitive strengths business advantages key strengths competitive moat"]
STRENGTH_SHORT_QUERIES = [
    "Our Strengths",
    "Our Competitive Strengths",
    "Key Strengths of our Company",
    "competitive advantages and strengths",
]
# set (d), kept for the strengths stage (D-063)
STRENGTH_TOPIC_QUERIES = [
    "Our Strengths",
    "Our Competitive Strengths",
    "Qualitative factors basis for offer price",
    "experienced promoters and management team",
    "long-standing customer relationships",
    "diversified product portfolio",
    "manufacturing facilities and capacity",
    "track record of financial performance",
]

_ST_START = re.compile(r"(?im)^\s*(our\s+)?(key\s+|competitive\s+|core\s+)?(business\s+)?strengths\s*$")
_ST_END = re.compile(r"(?im)^\s*(our\s+)?(key\s+|business\s+|growth\s+)?strateg(y|ies)\s*$|SECTION\s+[IVX]+\s*\W")
_ST_MAX_PAGES = 10

_RF_START = re.compile(r"SECTION\s+[IVX]+\s*\W*\s*RISK FACTORS")
_SECTION = re.compile(r"SECTION\s+[IVX]+\s*\W")
_HEADING = re.compile(r"(?m)^\s*(\d{1,3})\.\s+[A-Z][a-z]")


def risk_page_range(pages):
    """(first, last) 1-based pages of the Risk Factors section; None if not found.
    The table of contents in the first pages also names the section, so it is skipped."""
    start = next((i for i, t in enumerate(pages) if i > 10 and _RF_START.search(t or "")), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(pages)) if _SECTION.search(pages[i] or "")), len(pages))
    return start + 1, end


def strength_page_range(pages):
    """(first, last) 1-based pages of the "Our Strengths" section: from the heading to the
    page with the next strategies heading (inclusive), at most 10 pages; None if not found.
    Headings in the table of contents (first pages) are skipped."""
    start = next((i for i, t in enumerate(pages) if i > 10 and _ST_START.search(t or "")), None)
    if start is None:
        return None
    stop = min(len(pages), start + 1 + _ST_MAX_PAGES)
    end = next((i for i in range(start, stop) if _ST_END.search(pages[i] or "")), stop - 1)
    return start + 1, end + 1


def headings_by_page(pages, rng):
    first, last = rng
    out = {}
    for p in range(first, last + 1):
        nums = {int(n) for n in _HEADING.findall(pages[p - 1] or "")}
        if nums:
            out[p] = nums
    return out


def coverage(chunk_pages, rng, heads):
    first, last = rng
    covered = {p for p in chunk_pages if isinstance(p, int) and first <= p <= last}
    found = set().union(*(heads.get(p, set()) for p in covered)) if covered else set()
    every = set().union(*heads.values()) if heads else set()
    return {"pages": len(covered), "pages_total": last - first + 1,
            "headings": len(found), "headings_total": len(every)}


def _pages_of(search, queries, k):
    pages = []
    for q in queries:
        for d in search(q, k):
            pages.append((d.metadata or {}).get("page"))
    return pages


def main(argv=None):
    section = "strengths" if argv and "--section" in argv and "strengths" in argv else "risks"
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    sys.path.insert(0, str(ROOT))
    from langchain_qdrant import QdrantVectorStore
    from api import retrieval as r
    from eval.extraction_field_recall import IPOS

    client, emb = r._get_qdrant_client(), r._get_embeddings()
    rows = {}
    for sym, ipo in IPOS.items():
        raw = json.loads((ROOT / "scratch" / "pdf_text" / f"{sym}.json").read_text(encoding="utf-8"))["pages"]
        pages = [p if isinstance(p, str) else p.get("text", "") for p in raw]
        v2 = "v2_" + r._safe_name(ipo)
        if section == "strengths":
            rng = strength_page_range(pages)
            sets = {
                "b_v2_hybrid_today": _pages_of(lambda q, k: r.hybrid_search(v2, q, k), STRENGTH_TODAY_QUERY, 6),
                "c_v2_hybrid_short": _pages_of(lambda q, k: r.hybrid_search(v2, q, k), STRENGTH_SHORT_QUERIES, 8),
                "d_v2_hybrid_topics": _pages_of(lambda q, k: r.hybrid_search(v2, q, k), STRENGTH_TOPIC_QUERIES, 8),
            }
            rows[sym] = {"range": rng, **{name: coverage(p, rng, {}) for name, p in sets.items()}}
            print(sym, json.dumps(rows[sym]), flush=True)
            continue
        rng = risk_page_range(pages)
        heads = headings_by_page(pages, rng)
        legacy = QdrantVectorStore(client=client, collection_name=ipo, embedding=emb, vector_name="")
        sets = {
            "a_legacy_dense_today": _pages_of(lambda q, k: legacy.similarity_search(q, k=k), TODAY_QUERY, 6),
            "b_v2_hybrid_today": _pages_of(lambda q, k: r.hybrid_search(v2, q, k), TODAY_QUERY, 6),
            "c_v2_hybrid_short": _pages_of(lambda q, k: r.hybrid_search(v2, q, k), SHORT_QUERIES, 8),
        }
        rows[sym] = {"range": rng, **{name: coverage(p, rng, heads) for name, p in sets.items()}}
        print(sym, json.dumps(rows[sym]), flush=True)
    out = ROOT / "eval" / "runs" / ("strength_coverage.json" if section == "strengths" else "risk_coverage.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(f"written {out}")


if __name__ == "__main__":
    main(sys.argv[1:])
