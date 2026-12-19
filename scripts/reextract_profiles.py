"""R-016b (D-053..D-060): re-extract profiles saved before R-016a/R-017.

Targets: registry IPOs whose stored profile is not a full extraction of today's extractor
(its `offer_sources` lacks one of the 14 offer fields; a nightly NSE refresh adds only a few).
  (default)            dry run: list targets, symbol, v2_ collection, points; no writes, no LLM
  --extract            run the extractor (key 2, no sentiment, no cache) and write previews to
                       scratch/reextract/<name>.json + summary.json; Supabase untouched
  --save --ipo NAME    write the reviewed preview(s) to Supabase (repeat --ipo), or
  --save --all         every target that has a preview
  --keep a,b           with --save: copy these sections from the stored profile (D-061:
                       risk_factors,strengths while the risk stage is fixed)
The stored sentiment is copied into the new profile (D-060).

--stage risks (R-018, D-062): risk-only re-run for every stored profile. Same flags;
previews go to scratch/reextract/risks/ and hold only `risk_factors`; --save replaces
only `risk_factors` on the profile as stored at save time.

--stage strengths (R-019, D-063): the same for `strengths` (previews in
scratch/reextract/strengths/).

--stage financials (R-020b, D-067): the same for `financial_summary` and
`peer_comparison` together (previews in scratch/reextract/financials/).
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

V2_PREFIX = "v2_"
KEEPABLE = {"risk_factors", "strengths"}
OFFER_FIELDS = ("issue_size", "price_band", "market_cap", "lot_size", "face_value", "fresh_issue",
                "offer_for_sale", "promoter_holding_pre_pct", "promoter_holding_post_pct",
                "bid_open_date", "bid_close_date", "listing_date", "issue_price")


def _safe_name(name: str) -> str:  # same rule as api/retrieval._safe_name
    return "".join(c for c in name if c.isalnum() or c in " -_").rstrip()


def collection_for(ipo_name: str) -> str:
    return V2_PREFIX + _safe_name(ipo_name)


def preview_file(out_dir: Path, ipo_name: str) -> Path:
    return Path(out_dir) / (re.sub(r"[^a-zA-Z0-9_-]", "_", ipo_name) + ".json")


def select_targets(registry: list, profiles: dict) -> list:
    out = []
    for r in registry:
        prof = profiles.get(r["ipo_name"])
        if prof and not set(OFFER_FIELDS + ("exchange",)) <= set(prof.get("offer_sources") or {}):
            out.append({"ipo_name": r["ipo_name"], "symbol": r.get("symbol"), "old": prof})
    return out


def _empty(v) -> bool:
    return v is None or (isinstance(v, str) and (not v.strip() or "●" in v)) or v == [] or v == {}


def _stats(p: dict) -> dict:
    b = p.get("basic_info") or {}
    src = [v for v in (p.get("offer_sources") or {}).values() if v]
    return {
        "offer_filled": sum(not _empty(b.get(f)) for f in OFFER_FIELDS),
        "sources": {k: src.count(k) for k in sorted(set(src))},
        "years": len((p.get("financial_summary") or {}).get("yearly_financials") or []),
        "promoters": len(((p.get("management") or {}).get("promoters")) or []),
        "risks": len(p.get("risk_factors") or []),
    }


def summarize(old: dict, new: dict) -> dict:
    return {"old": _stats(old), "new": _stats(new)}


class _V2Store:
    """The extractor only needs the collection name to run the shared hybrid search."""
    def __init__(self, collection):
        self.collection_name = collection


def _load_secrets():
    import toml
    path = ROOT / ".streamlit" / "secrets.toml"
    if path.exists():
        for k, v in toml.load(path).items():
            os.environ[k] = str(v)


def _risk_stats(risks: list, label: str = "risks") -> dict:
    risks = risks if isinstance(risks, list) else []
    return {label: len(risks),
            "categories": len({r.get("category") for r in risks if isinstance(r, dict)})}


def _fin_stats(data: dict, label: str = "financials") -> dict:
    """Years and filled revenue / EBITDA / PAT / CFO cells, peer count (R-020b)."""
    data = data if isinstance(data, dict) else {}
    years = (data.get("financial_summary") or {}).get("yearly_financials") or []
    years = [y for y in years if isinstance(y, dict)]
    out = {"years": len(years)}
    for f in ("revenue", "ebitda", "pat", "cfo"):
        out[f] = sum(1 for y in years if not _empty(y.get(f)))
    out["peers"] = len(data.get("peer_comparison") or [])
    return out


# stage -> (profile fields, preview folder / summary label)
SECTION_STAGES = {"risks": (("risk_factors",), "risks"), "strengths": (("strengths",), "strengths"),
                  "financials": (("financial_summary", "peer_comparison"), "financials")}


def _main_section(args, registry, profiles, symbols, qdrant, extract_one, save, out_dir) -> int:
    """One-section re-run (R-018 risks, R-019 strengths, R-020b financials): only those fields change."""
    fields, label = SECTION_STAGES[args.stage]
    multi = len(fields) > 1
    out_dir = Path(out_dir) / label
    targets = [r["ipo_name"] for r in registry if profiles.get(r["ipo_name"])]
    if args.ipo:
        targets = [n for n in targets if n in args.ipo]

    if args.save:
        if not (args.ipo or args.all):
            print("--save needs --ipo NAME or --all")
            return 2
        missing = [n for n in targets if not preview_file(out_dir, n).exists()]
        if missing or not targets:
            print(f"No {label} preview for: {missing or 'any target'}; run --stage {args.stage} --extract first. Nothing saved.")
            return 1
        if save is None:
            from supabase_client import save_profile as save
        for n in targets:
            prof = dict(profiles[n])
            preview = json.loads(preview_file(out_dir, n).read_text(encoding="utf-8"))
            for field in fields:
                prof[field] = preview[field]
            save(n, symbols.get(n), prof)
            print(f"saved {label} for {n}")
        return 0

    if not args.extract:
        if qdrant is None:
            from qdrant_client import QdrantClient
            qdrant = QdrantClient(url=os.environ["QDRANT_URL"], api_key=os.environ["QDRANT_API_KEY"])
        print(f"{len(targets)} profile(s) for a {label}-only re-run (dry run: nothing written, no LLM calls)")
        for n in targets:
            col = collection_for(n)
            try:
                pts = qdrant.count(col).count
            except Exception:
                pts = "MISSING"
            stored = _fin_stats(profiles[n]) if multi else len(profiles[n].get(fields[0]) or [])
            print(f"  {n} | {col} | points {pts} | stored {label} {stored}")
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {}
    for i, n in enumerate(targets, 1):
        print(f"[{i}/{len(targets)}] {label} for {n} on {collection_for(n)}", flush=True)
        try:
            items = extract_one(_V2Store(collection_for(n)), n)
        except Exception as e:
            print(f"  failed: {e}")
            continue
        if multi:
            items = items if isinstance(items, dict) else {}
            if not all(f in items for f in fields):
                print(f"  failed: stage returned no {', '.join(f for f in fields if f not in items)}; no preview")
                continue
            data = {f: items[f] for f in fields}
            summary[n] = {"old": _fin_stats(profiles[n]), "new": _fin_stats(data)}
        else:
            data = {fields[0]: items}
            summary[n] = {"old": _risk_stats(profiles[n].get(fields[0]), label), "new": _risk_stats(items, label)}
        preview_file(out_dir, n).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  {json.dumps(summary[n])}", flush=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def main(argv=None, sb=None, qdrant=None, extract=None, save=None, out_dir=None, extract_risks=None,
         extract_strengths=None, extract_financials=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--extract", action="store_true")
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--ipo", action="append", default=[])
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--keep", default="")
    ap.add_argument("--stage", choices=["all", "risks", "strengths", "financials"], default="all")
    args = ap.parse_args(argv)

    if sb is None:
        _load_secrets()
        os.environ.setdefault("COLLECTION_PREFIX", V2_PREFIX)
        from supabase_client import get_supabase
        sb = get_supabase()
    out_dir = Path(out_dir or ROOT / "scratch" / "reextract")

    registry = sb.table("ipo_cache_registry").select("*").execute().data or []
    profiles = {r["ipo_name"]: r["profile_json"] or {}
                for r in sb.table("ipo_profiles").select("ipo_name,profile_json").execute().data or []}
    targets = select_targets(registry, profiles)
    symbols = {r["ipo_name"]: r.get("symbol") for r in registry}
    if args.stage in SECTION_STAGES:
        one = {"risks": extract_risks, "strengths": extract_strengths, "financials": extract_financials}[args.stage]
        if one is None and (args.extract and not args.save):
            import ipo_extractor
            one = {"risks": ipo_extractor.extract_risks_only, "strengths": ipo_extractor.extract_strengths_only,
                   "financials": ipo_extractor.extract_financials_only}[args.stage]
        return _main_section(args, registry, profiles, symbols, qdrant, one, save, out_dir)

    if args.save:
        if not (args.ipo or args.all):
            print("--save needs --ipo NAME or --all")
            return 2
        keep = [k for k in args.keep.split(",") if k]
        if set(keep) - KEEPABLE:
            print(f"--keep allows only {sorted(KEEPABLE)}")
            return 2
        names = args.ipo or [t["ipo_name"] for t in targets]
        if save is None:
            from supabase_client import save_profile as save
        missing = [n for n in names if not preview_file(out_dir, n).exists()]
        if missing or not names:
            print(f"No preview for: {missing or 'any target'}; run --extract first. Nothing saved.")
            return 1
        for n in names:
            prof = json.loads(preview_file(out_dir, n).read_text(encoding="utf-8"))
            for k in keep:
                if k in profiles.get(n, {}):
                    prof[k] = profiles[n][k]
            save(n, symbols.get(n), prof)
            print(f"saved {n}")
        return 0

    if not args.extract:
        if qdrant is None:
            from qdrant_client import QdrantClient
            qdrant = QdrantClient(url=os.environ["QDRANT_URL"], api_key=os.environ["QDRANT_API_KEY"])
        print(f"{len(targets)} profile(s) not from today's extractor (dry run: nothing written, no LLM calls)")
        for t in targets:
            col = collection_for(t["ipo_name"])
            try:
                pts = qdrant.count(col).count
            except Exception:
                pts = "MISSING"
            print(f"  {t['ipo_name']} | {t['symbol']} | {col} | points {pts}")
        return 0

    if extract is None:
        from ipo_extractor import extract_ipo_profile as extract
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {}
    for i, t in enumerate(targets, 1):
        name = t["ipo_name"]
        print(f"[{i}/{len(targets)}] extracting {name} ({t['symbol']}) on {collection_for(name)}", flush=True)
        try:
            new = dict(extract(_V2Store(collection_for(name)), name, symbol=t["symbol"],
                               run_sentiment=False, use_cache=False))
        except Exception as e:
            print(f"  failed: {e}")
            continue
        new["sentiment"] = t["old"].get("sentiment") or new.get("sentiment") or {}
        preview_file(out_dir, name).write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")
        summary[name] = summarize(t["old"], new)
        print(f"  {json.dumps(summary[name])}", flush=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    if sys.stdout.encoding != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
