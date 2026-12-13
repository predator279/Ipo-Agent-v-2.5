r"""R-016 before/after check (0 LLM calls): is each golden figure in the context
the extractor would build?

For the 5 golden IPOs it runs the extractor's own stage queries (offer stage and
financials stage, k=6 each, merged and de-duplicated as in `ipo_extractor`) in
three setups and checks whether each numeric golden figure appears:

  a_legacy_dense   unprefixed prod collection, dense similarity_search (old path)
  b_v2_langchain   v2_ collection, langchain-qdrant HYBRID similarity_search
                   (what the nightly extractor got before R-016)
  c_v2_shared      v2_ collection, api.retrieval.hybrid_search, old queries k=6
  d_v2_shared_D055 same search with the extractor's D-055 queries, 8 per query (R-016)

    .venv\Scripts\python -m eval.extraction_field_recall
"""

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAGE_QUERIES = {  # the pre-D-055 queries of ipo_extractor's pipelines 1 and 2 (k_per_query=6), the "before"
    "offer": [
        "The Offer Summary Issue Size Price Band Fresh Issue Offer for Sale Lot Size Face Value",
        "Objects of the Offer Requirements of Funds Net Proceeds",
        "Shareholding Pattern Promoters Pre-Issue Post-Issue Shareholding percentage",
    ],
    "financials": [
        "Restated Consolidated Summary Statement of Profit and Loss Revenue from Operations EBITDA Profit for the year PAT",
        "Key Performance Indicators Return on Net Worth RoNW RoCE Net Asset Value Total Borrowings Net Worth",
        "Basis for Issue Price Comparison with Listed Industry Peers Peer Group Net Asset Value PE Ratio",
    ],
}
K = 6
IPOS = {
    "BLSPOLY": "BLS Polymers Limited",
    "BCSSL": "Bombay Coated and Special Steels Limited",
    "CRYSTALCP": "Crystal Crop Protection Limited",
    "HGSINDIALT": "HGS India Limited",
    "MAHACOAL": "Mahanadi Coalfields Limited",
}
_FIGURE = re.compile(r"\d[\d,]*\.\d+%?|\d{1,3}(?:,\d{2,3})+%?")


def figure_of(expected):
    """The first decimal or grouped figure in a golden answer, commas removed."""
    m = _FIGURE.search(expected or "")
    return m.group(0).replace(",", "") if m else None


OLD_MANAGEMENT_QUERIES = [  # pre-D-056 management stage, k=5
    "Our Management Board of Directors Key Managerial Personnel Executive Directors Managing Director",
    "Our Promoters Individual Promoters Corporate Promoters Outstanding Litigation Material Litigations",
]


def promoter_names(answer):
    """Promoter names from a golden 'Who are the promoters' answer."""
    first = re.split(r"[.;]", answer or "")[0]
    if "President of India" in first:
        return ["President of India"]
    return [n.strip() for n in re.split(r",| and ", first) if len(n.strip().split()) >= 2]


def found_in(figure, context):
    return figure is not None and figure in context.replace(",", "")


def merged_context(search, queries, k=K):
    seen, chunks = set(), []
    for q in queries:
        for d in search(q, k):
            text = d.page_content.strip()
            if text not in seen:
                seen.add(text)
                chunks.append(text)
    return "\n".join(chunks)


def main():
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    sys.path.insert(0, str(ROOT))
    from langchain_qdrant import QdrantVectorStore
    from api import retrieval as r

    client, emb = r._get_qdrant_client(), r._get_embeddings()
    golden = json.loads((ROOT / "eval" / "golden_set.json").read_text(encoding="utf-8"))
    items = [g for g in golden if g["type"] in ("numeric", "derived") and figure_of(g["expected_answer"])]

    def setups(ipo):
        legacy = QdrantVectorStore(client=client, collection_name=ipo, embedding=emb, vector_name="")
        v2 = "v2_" + ipo
        lc_hybrid = QdrantVectorStore(client=client, collection_name=v2, embedding=emb,
                                      **{k: v for k, v in r.hybrid_store_kwargs(r._get_sparse_embeddings()).items()
                                         if k != "sparse_vector_params"})
        return {
            "a_legacy_dense": lambda q, k: legacy.similarity_search(q, k=k),
            "b_v2_langchain": lambda q, k: lc_hybrid.similarity_search(q, k=k),
            "c_v2_shared": lambda q, k: r.hybrid_search(v2, q, k),
        }

    import ipo_extractor as ex  # D-055: the extractor's current stage queries and k
    after_stages = (ex.OFFER_QUERIES, ex.FINANCIAL_QUERIES)

    totals, rows = {}, []
    for sym, ipo in IPOS.items():
        ctx = {}
        searches = setups(ipo)
        for name, search in searches.items():
            ctx[name] = "\n".join(merged_context(search, qs) for qs in STAGE_QUERIES.values())
        stage_ctx = [merged_context(searches["c_v2_shared"], qs, ex.STAGE_K) for qs in after_stages]
        ctx["d_v2_shared_D055"] = "\n".join(stage_ctx)
        print(f"  {sym}: D-055 stage context chars offer={len(stage_ctx[0]):,} financials={len(stage_ctx[1]):,}")
        for g in (g for g in items if g["id"].startswith(sym + "-")):
            fig = figure_of(g["expected_answer"])
            hits = {name: found_in(fig, c) for name, c in ctx.items()}
            rows.append({"id": g["id"], "split": g.get("split"), "figure": fig, **hits})
            for name, hit in hits.items():
                totals[name] = totals.get(name, 0) + hit
    promoters = {"old_k5": [0, 0], "D056_k8": [0, 0]}
    for sym, ipo in IPOS.items():
        g = next((x for x in golden if x["id"].startswith(sym + "-") and "promoters" in x["question"].lower()), None)
        if not g:
            continue
        search = lambda q, k, v2="v2_" + ipo: r.hybrid_search(v2, q, k)
        ctxs = {"old_k5": merged_context(search, OLD_MANAGEMENT_QUERIES, 5),
                "D056_k8": merged_context(search, ex.MANAGEMENT_QUERIES, ex.STAGE_K)}
        for name in promoter_names(g["expected_answer"]):
            for key, c in ctxs.items():
                promoters[key][0] += name.lower() in c.lower()
                promoters[key][1] += 1
    print("promoter names in the management context: " + ", ".join(f"{k} {a}/{b}" for k, (a, b) in promoters.items()))
    n = len(rows)
    print(f"items with a figure: {n}")
    for name, hit in totals.items():
        print(f"  {name:<16} {hit}/{n}")
    for split in ("tuning", "holdout"):
        sub = [r_ for r_ in rows if r_["split"] == split]
        print(f"  {split}: " + ", ".join(f"{name} {sum(r_[name] for r_ in sub)}/{len(sub)}" for name in totals))
    lost = [r_["id"] for r_ in rows if (r_["a_legacy_dense"] or r_["b_v2_langchain"]) and not r_["d_v2_shared_D055"]]
    print(f"found by a or b but not by d (D-055): {lost or 'none'}")
    out = ROOT / "eval" / "runs" / "extraction_field_recall.json"
    out.write_text(json.dumps({"totals": totals, "n": n, "lost_by_d_D055": lost, "promoter_names": promoters, "rows": rows}, indent=1), encoding="utf-8")
    print(f"rows: {out}")
    return 1 if lost else 0


if __name__ == "__main__":
    sys.exit(main())
