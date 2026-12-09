r"""Slice 4b: 3-way D-027 step 2 check (retrieval only, no LLM; D-034, D-035).

For every `tuning` golden item, retrieve the top 8 with three setups and record
whether a retrieved chunk carries the expected figure (step 2, numeric items)
and whether a retrieved chunk comes from a `page_ref` page (page hit, all items):

  A  dense + MMR (k=8, fetch_k=24, lambda 0.6) on exp_hdr_*   — today's retriever
  B  dense plain top-8 (no MMR)               on exp_hdr_*
  C  hybrid: dense top-24 + bm25 top-24, RRF, plain top-8, on exp_hyb_*
  A2 dense + MMR on exp_hyb_* (named `dense` vector) — sanity: must equal A
  P24 hybrid RRF top 24, no rerank (Slice 5: the pool the reranker sees; ceiling)
  R  hybrid RRF top 24 -> FlashRank MiniLM-L-12 -> top 8 (Slice 5, D-036)

A vs B = MMR effect, B vs C = hybrid effect, C vs R = reranker effect. Holdout stays sealed.
Retrieval is what run_eval's chain does with an empty chat history (the
history-aware retriever passes the question straight through).

    .venv\Scripts\python -m eval.step2_3way
    .venv\Scripts\python -m eval.step2_3way --setups C,P24,R   (Slice 5)
"""

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("FASTEMBED_CACHE_PATH", "/tmp/fastembed_cache")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from api import retrieval  # noqa: E402
from eval import evaluators as ev  # noqa: E402

GOLDEN = ROOT / "eval" / "golden_set.json"
RUNS_DIR = ROOT / "eval" / "runs"


def _dense(collection, mmr):
    store = retrieval._vectorstore(collection, retrieval._get_embeddings(), retrieval._get_qdrant_client())
    if mmr:
        return store.as_retriever(search_type="mmr", search_kwargs={
            "k": retrieval.DEFAULT_K, "fetch_k": retrieval.DEFAULT_FETCH_K,
            "lambda_mult": retrieval.DEFAULT_LAMBDA_MULT})
    return store.as_retriever(search_type="similarity", search_kwargs={"k": retrieval.DEFAULT_K})


def _hybrid_pool(collection):
    r = retrieval._hybrid_retriever(collection)
    r.k = retrieval.RERANK_POOL_K
    return r


SETUPS = {
    "A": ("exp_hdr_", lambda c: _dense(c, mmr=True)),
    "B": ("exp_hdr_", lambda c: _dense(c, mmr=False)),
    "C": ("exp_hyb_", retrieval._hybrid_retriever),
    "A2": ("exp_hyb_", lambda c: _dense(c, mmr=True)),
    # diagnostic: today's retriever on the Run 6 index (exp_ing_), vs A on exp_hdr_
    "I": ("exp_ing_", lambda c: _dense(c, mmr=True)),
    "P24": ("exp_hyb_", _hybrid_pool),
    "R": ("exp_hyb_", lambda c: retrieval._hybrid_retriever(c, rerank=True)),
    # Slice 5d (D-042): today's path (rewrite, top 12) without / with the reranker
    "W": ("exp_hyb_", lambda c: retrieval._with_rewrite(
        retrieval._hybrid_retriever(c), c[len("exp_hyb_"):])),
    "WR": ("exp_hyb_", lambda c: retrieval._with_rewrite(
        retrieval._hybrid_retriever(c, rerank=True), c[len("exp_hyb_"):])),
}


def _rerank_tokens(question, docs):
    """Tokens FlashRank sees per (query, chunk) pair, before its 512 cap."""
    tok = retrieval._get_ranker().tokenizer
    tok.no_truncation()
    try:
        return [len(tok.encode(question, d.page_content).ids) for d in docs]
    finally:
        tok.enable_truncation(max_length=retrieval.RERANK_MAX_LENGTH)


def score(item, docs):
    pages = {int(p) for p in item.get("page_ref") or []}
    got_pages = [d.metadata.get("page") for d in docs]
    return {
        "ids": [d.metadata.get("_id") for d in docs],
        # point ids are random per collection; text identifies a chunk across collections
        "text_keys": [hashlib.sha1(d.page_content.encode("utf-8")).hexdigest()[:12] for d in docs],
        "pages": got_pages,
        "page_hit": any(p in pages for p in got_pages if isinstance(p, int)),
        "step2": (any(ev.figure_in_text(d.page_content, item["expected_answer"]) for d in docs)
                  if item["type"] == "numeric" else None),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--setups", default="A,B,C,A2")
    parser.add_argument("--ipo", default=None, help="only this ipo_name (smoke test)")
    args = parser.parse_args(argv)
    setups = args.setups.split(",")

    items = [i for i in json.loads(GOLDEN.read_text(encoding="utf-8")) if i["split"] == "tuning"]
    if args.ipo:
        items = [i for i in items if i["ipo_name"] == args.ipo]
    retrievers, rows, latency = {}, {}, {s: [] for s in setups}
    for item in items:
        row = rows.setdefault(item["id"], {"type": item["type"], "ipo": item["ipo_name"]})
        for s in setups:
            prefix, build = SETUPS[s]
            collection = prefix + item["ipo_name"]
            if (s, collection) not in retrievers:
                retrievers[(s, collection)] = build(collection)
            t0 = time.perf_counter()
            docs = retrievers[(s, collection)].invoke(item["question"])
            latency[s].append((time.perf_counter() - t0) * 1000)
            row[s] = score(item, docs)
            if s == "P24":
                row[s]["rerank_tokens"] = _rerank_tokens(item["question"], docs)
        print(f"{item['id']:<14} " + " ".join(
            f"{s}:{'S' if row[s]['step2'] else ('-' if row[s]['step2'] is None else '.')}"
            f"{'P' if row[s]['page_hit'] else '.'}" for s in setups), flush=True)

    numeric = [r for r in rows.values() if r["type"] == "numeric"]
    summary = {}
    for s in setups:
        lat = sorted(latency[s])
        summary[s] = {
            "step2_retrieved": sum(r[s]["step2"] for r in numeric),
            "numeric_n": len(numeric),
            "page_hit": sum(r[s]["page_hit"] for r in rows.values()),
            "items_n": len(rows),
            "latency_ms_mean": round(statistics.mean(lat), 1),
            "latency_ms_p95": round(lat[int(0.95 * (len(lat) - 1))], 1),
        }

    def flips(a, b):
        gained = [i for i, r in rows.items() if r["type"] == "numeric" and not r[a]["step2"] and r[b]["step2"]]
        lost = [i for i, r in rows.items() if r["type"] == "numeric" and r[a]["step2"] and not r[b]["step2"]]
        return {"gained": gained, "lost": lost}

    if "P24" in setups:
        toks = sorted(t for r in rows.values() for t in r["P24"]["rerank_tokens"])
        summary["P24"]["rerank_tokens"] = {
            "median": toks[len(toks) // 2], "p95": toks[int(0.95 * (len(toks) - 1))],
            "over_512_share": round(sum(t > retrieval.RERANK_MAX_LENGTH for t in toks) / len(toks), 3)}
    try:
        import psutil
        mi = psutil.Process().memory_info()
        summary["process_peak_mb"] = round(getattr(mi, "peak_wset", mi.rss) / 1e6)
    except ImportError:
        pass

    comparisons = {}
    if {"A", "B"} <= set(setups):
        comparisons["A_to_B_mmr_effect"] = flips("A", "B")
    if {"B", "C"} <= set(setups):
        comparisons["B_to_C_hybrid_effect"] = flips("B", "C")
    if {"A", "C"} <= set(setups):
        comparisons["A_to_C_total"] = flips("A", "C")
    if {"C", "R"} <= set(setups):
        comparisons["C_to_R_reranker_effect"] = flips("C", "R")
    if {"P24", "R"} <= set(setups):
        comparisons["in_pool_but_not_in_R_top8"] = [
            i for i, r in rows.items() if r["type"] == "numeric" and r["P24"]["step2"] and not r["R"]["step2"]]
    if {"A", "A2"} <= set(setups):
        same = sum(rows[i]["A"]["text_keys"] == rows[i]["A2"]["text_keys"] for i in rows)
        comparisons["A_equals_A2_same_chunks"] = f"{same}/{len(rows)}"

    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"step2_3way-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps({"summary": summary, "comparisons": comparisons, "rows": rows},
                              indent=2, default=str), encoding="utf-8")
    print("\nsummary:", json.dumps(summary, indent=2))
    print("comparisons:", json.dumps(comparisons, indent=2))
    print(f"written: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
