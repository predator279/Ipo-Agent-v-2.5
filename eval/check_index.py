r"""Step 1 of the three-step check (Slice 6j, D-027): indexed and readable.

For every numeric `tuning` golden item, scan the frozen collection for chunks
from the item's `page_ref` pages and record

* indexed  - the expected figure is in one of those chunks;
* readable - it sits there with its row label and the asked year beside it.

No LLM and no retriever: a parsing/chunking change is measured on its own.
The holdout split stays sealed. Output: eval/runs/check_index-<prefix>-<ts>.json,
which `eval/run_eval.py` merges into the next run on the same prefix.

    .venv\Scripts\python -m eval.check_index --prefix exp_ing_
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from eval import evaluators as ev
    from eval.run_eval import GOLDEN_SET, ROOT, RUNS_DIR, load_items
except ImportError:  # run as a script from eval/
    import evaluators as ev
    from run_eval import GOLDEN_SET, ROOT, RUNS_DIR, load_items


def numeric_tuning_items(items):
    return [i for i in items if i.get("type") == "numeric" and i.get("split") == "tuning"]


def check_items(items, chunks_by_ipo):
    """`chunks_by_ipo[ipo_name]` is a list of {"page", "text"}; returns per-item results."""
    results = {}
    for item in items:
        pages = {int(p) for p in item.get("page_ref") or []}
        chunks = [c for c in chunks_by_ipo.get(item["ipo_name"], []) if c.get("page") in pages]
        indexed = any(ev.figure_in_text(c["text"], item["expected_answer"]) for c in chunks)
        readable = indexed and any(
            ev.readable_in_text(c["text"], item["expected_answer"], item.get("question"))
            for c in chunks
        )
        results[item["id"]] = {
            "indexed": indexed,
            "readable": readable,
            "pages_scanned": sorted(pages),
            "chunks_scanned": len(chunks),
        }
    return results


def summarise(results):
    return {
        "numeric_n": len(results),
        "indexed": sum(r["indexed"] for r in results.values()),
        "readable": sum(r["readable"] for r in results.values()),
    }


def scroll_chunks(client, collection):
    """Every chunk's page + text in a collection (langchain_qdrant payload layout)."""
    chunks, offset = [], None
    while True:
        points, offset = client.scroll(collection_name=collection, limit=1000, offset=offset,
                                       with_payload=True, with_vectors=False, timeout=120)
        for point in points:
            payload = point.payload or {}
            page = (payload.get("metadata") or {}).get("page")
            if isinstance(page, (int, float)) and not isinstance(page, bool):
                chunks.append({"page": int(page), "text": payload.get("page_content", "")})
        if offset is None:
            return chunks


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    parser = argparse.ArgumentParser(description="Step 1: indexed and readable (D-027).")
    parser.add_argument("--prefix", required=True, help="frozen collection prefix, e.g. exp_ing_")
    parser.add_argument("--out-dir", default=str(RUNS_DIR))
    args = parser.parse_args(argv)

    from dotenv import load_dotenv
    from qdrant_client import QdrantClient

    load_dotenv(ROOT / ".env")
    client = QdrantClient(url=os.environ["QDRANT_URL"], api_key=os.environ["QDRANT_API_KEY"])

    items = numeric_tuning_items(load_items(GOLDEN_SET))
    chunks_by_ipo = {}
    for ipo in sorted({i["ipo_name"] for i in items}):
        collection = args.prefix + ipo
        chunks_by_ipo[ipo] = scroll_chunks(client, collection)
        print(f"scanned {collection}: {len(chunks_by_ipo[ipo])} chunks", flush=True)

    results = check_items(items, chunks_by_ipo)
    payload = {
        "prefix": args.prefix,
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "aggregate": summarise(results),
        "items": results,
    }
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"check_index-{args.prefix}-{datetime.now().strftime('%Y%m%dT%H%M%S')}.json"
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"step 1: {payload['aggregate']}")
    print(f"results: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
