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

Run: .venv\Scripts\python -m eval.risk_coverage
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


def main():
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
        rng = risk_page_range(pages)
        heads = headings_by_page(pages, rng)
        legacy = QdrantVectorStore(client=client, collection_name=ipo, embedding=emb, vector_name="")
        v2 = "v2_" + r._safe_name(ipo)
        sets = {
            "a_legacy_dense_today": _pages_of(lambda q, k: legacy.similarity_search(q, k=k), TODAY_QUERY, 6),
            "b_v2_hybrid_today": _pages_of(lambda q, k: r.hybrid_search(v2, q, k), TODAY_QUERY, 6),
            "c_v2_hybrid_short": _pages_of(lambda q, k: r.hybrid_search(v2, q, k), SHORT_QUERIES, 8),
        }
        rows[sym] = {"range": rng, **{name: coverage(p, rng, heads) for name, p in sets.items()}}
        print(sym, json.dumps(rows[sym]), flush=True)
    out = ROOT / "eval" / "runs" / "risk_coverage.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(f"written {out}")


if __name__ == "__main__":
    main()
