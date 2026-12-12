r"""Slice 7b (R-005, D-005, D-008): rebuild every IPO in `ipo_cache_registry` into
a `v2_<safe_name>` Qdrant collection with the hybrid layout (named `dense` +
bm25 `sparse`), parsed fresh by today's pipeline.

Blue-green: legacy unprefixed collections and the registry are never touched,
nothing is deleted, and an existing non-empty `v2_` collection is skipped, so a
stopped run resumes by running it again. Default is a dry run that only prints
the plan; `--apply` indexes.

    .venv\Scripts\python scripts\reindex_v2.py              # dry run
    .venv\Scripts\python scripts\reindex_v2.py --apply      # index
    .venv\Scripts\python scripts\reindex_v2.py --apply --only BLSPOLY
"""

import argparse
import os
import sys

PREFIX = "v2_"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _safe_name(ipo_name):
    # Same rule as chatbot_agent._safe_name / api.retrieval._safe_name.
    return "".join(c for c in ipo_name if c.isalnum() or c in " -_").rstrip()


def target_collection(ipo_name):
    return PREFIX + _safe_name(ipo_name)


def configure_env(env=None):
    """Indexing settings for v2_; must run before chatbot_agent is imported
    (it reads COLLECTION_PREFIX at import)."""
    env = os.environ if env is None else env
    settings = {
        "USE_QDRANT": "true",
        "STRICT_QDRANT": "true",
        "EXP_MODE": "false",
        "COLLECTION_PREFIX": PREFIX,
        "INDEX_MODE": "hybrid",
    }
    for key, value in settings.items():
        env[key] = value
    env.setdefault("FASTEMBED_CACHE_PATH", "/tmp/fastembed_cache")
    return env


def build_plan(rows, count, only=None):
    """One entry per registry row: `skip` when the v2_ collection already holds
    points, else `index`. `count(name)` -> points or None when missing."""
    plan = []
    for row in rows:
        if only and row.get("symbol") not in only and row["ipo_name"] not in only:
            continue
        name = target_collection(row["ipo_name"])
        points = count(name)
        plan.append({
            "ipo_name": row["ipo_name"], "symbol": row.get("symbol") or "",
            "status": row.get("status"), "collection": name, "points": points,
            "action": "skip" if points else "index",
        })
    return plan


def run(rows, count, indexer, apply=False, only=None, log=None):
    log = log or (lambda msg: print(msg, flush=True))
    plan = build_plan(rows, count, only)
    todo = [p for p in plan if p["action"] == "index"]
    for p in plan:
        state = f"{p['points']} points" if p["points"] is not None else "missing"
        log(f"  {p['action']:<5} {p['collection']}  [{p['status']}, {p['symbol'] or '-'}]  ({state})")
    result = {"planned": [p["ipo_name"] for p in todo], "indexed": [],
              "verified": {}, "failed": {},
              "skipped": [p["ipo_name"] for p in plan if p["action"] == "skip"]}
    if not apply:
        log(f"dry run: {len(todo)} to index, {len(result['skipped'])} already filled. "
            "Re-run with --apply to index.")
        return result
    for n, p in enumerate(todo, start=1):
        log(f"[{n}/{len(todo)}] indexing {p['ipo_name']} -> {p['collection']}")
        try:
            indexer(p["ipo_name"], symbol=p["symbol"])
            result["indexed"].append(p["ipo_name"])
        except Exception as exc:  # noqa: BLE001 - report and continue with the next IPO
            result["failed"][p["collection"]] = f"{type(exc).__name__}: {exc}"
            continue
        points = count(p["collection"])
        if points:
            result["verified"][p["collection"]] = points
        else:
            result["failed"][p["collection"]] = f"{points or 0} points after indexing"
    return result


def _qdrant_count(client):
    def count(name):
        try:
            return client.get_collection(name).points_count
        except Exception:  # noqa: BLE001 - missing collection
            return None
    return count


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass
    ap = argparse.ArgumentParser(description="Rebuild registry IPOs into v2_ collections.")
    ap.add_argument("--apply", action="store_true", help="index (default: dry run)")
    ap.add_argument("--only", nargs="+", help="NSE symbols or IPO names to limit the run to")
    args = ap.parse_args(argv)

    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"))
    configure_env()
    sys.path.insert(0, ROOT)

    import chatbot_agent  # reads COLLECTION_PREFIX now
    from qdrant_client import QdrantClient
    from supabase_client import get_supabase

    if chatbot_agent.COLLECTION_PREFIX != PREFIX:
        raise SystemExit(f"chatbot_agent prefix is {chatbot_agent.COLLECTION_PREFIX!r}, expected {PREFIX!r}")
    rows = (get_supabase().table("ipo_cache_registry")
            .select("ipo_name, symbol, status").execute().data) or []
    print(f"registry IPOs: {len(rows)}; target prefix {PREFIX}; INDEX_MODE=hybrid")
    client = QdrantClient(url=chatbot_agent.QDRANT_URL, api_key=chatbot_agent.QDRANT_API_KEY, timeout=120)
    result = run(rows, _qdrant_count(client), chatbot_agent.process_and_store_document,
                 apply=args.apply, only=set(args.only) if args.only else None)
    if args.apply:
        print(f"verified: {len(result['verified'])}  failed: {len(result['failed'])}  "
              f"skipped (already filled): {len(result['skipped'])}")
        for name, points in result["verified"].items():
            print(f"  ok    {name}: {points} points")
        for name, why in result["failed"].items():
            print(f"  FAIL  {name}: {why}")
        return 1 if result["failed"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
