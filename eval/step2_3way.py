r"""Slice 4b: 3-way D-027 step 2 check (retrieval only, no LLM; D-034, D-035).

For every `tuning` golden item, retrieve the top 8 with three setups and record
whether a retrieved chunk carries the expected figure (step 2, numeric items)
and whether a retrieved chunk comes from a `page_ref` page (page hit, all items):

  A  dense + MMR (k=8, fetch_k=24, lambda 0.6) on exp_hdr_*   — today's retriever
  B  dense plain top-8 (no MMR)               on exp_hdr_*
  C  hybrid: dense top-24 + bm25 top-24, RRF, plain top-8, on exp_hyb_*
  A2 dense + MMR on exp_hyb_* (named `dense` vector) — sanity: must equal A

A vs B = MMR effect, B vs C = hybrid effect. Holdout stays sealed.
Retrieval is what run_eval's chain does with an empty chat history (the
history-aware retriever passes the question straight through).

    .venv\Scripts\python -m eval.step2_3way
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


SETUPS = {
    "A": ("exp_hdr_", lambda c: _dense(c, mmr=True)),
    "B": ("exp_hdr_", lambda c: _dense(c, mmr=False)),
    "C": ("exp_hyb_", retrieval._hybrid_retriever),
    "A2": ("exp_hyb_", lambda c: _dense(c, mmr=True)),
    # diagnostic: today's retriever on the Run 6 index (exp_ing_), vs A on exp_hdr_
    "I": ("exp_ing_", lambda c: _dense(c, mmr=True)),
}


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

    comparisons = {}
    if {"A", "B"} <= set(setups):
        comparisons["A_to_B_mmr_effect"] = flips("A", "B")
    if {"B", "C"} <= set(setups):
        comparisons["B_to_C_hybrid_effect"] = flips("B", "C")
    if {"A", "C"} <= set(setups):
        comparisons["A_to_C_total"] = flips("A", "C")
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
