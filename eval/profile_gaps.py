r"""R-020a (D-065): profile gap report. No LLM calls, no writes to Supabase.

For each IPO in the Supabase registry (what the dashboard lists) it reads the
stored profile (Supabase `ipo_profiles`, else the local `ipo_analysis_cache`)
and lists every empty field. Each empty financial figure gets a cause from the
IPO's parsed RHP chunks (`parsed_chunks_cache_v2/<name>.pkl`):

  in_rhp_not_extracted  the label is in the RHP with a figure next to it
  not_in_rhp            no such label-plus-figure in the parsed RHP
  not_checked           no parsed RHP on disk

Other empty fields are `missing`, or `expected_empty` when they are meant to be
empty: issue price and listing date of a Current/Upcoming IPO (D-059), and
promoters of a trust (name has Trust, InvIT or REIT).

    .venv\Scripts\python -m eval.profile_gaps            # print + save eval/runs/profile_gaps-<time>.json
    .venv\Scripts\python -m eval.profile_gaps --local    # local cache only, no Supabase
"""

import argparse
import json
import pickle
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

FIN_FIELDS = ("revenue", "ebitda", "ebitda_margin_pct", "pat", "pat_margin_pct", "eps", "cfo")
OFFER_FIELDS = ("issue_size", "price_band", "market_cap", "lot_size", "face_value", "fresh_issue",
                "offer_for_sale", "promoter_holding_pre_pct", "promoter_holding_post_pct",
                "bid_open_date", "bid_close_date", "listing_date", "issue_price")
UPCOMING_EXPECTED_EMPTY = {"issue_price", "listing_date"}          # NSE only, after listing (D-059)
TRUST_RX = re.compile(r"\b(trust|invit|reit)\b", re.I)

# A label, then (on the same line, within a few words) a figure with decimals.
_NUM = r"[\s|:—–-]+\(?-?\d[\d,]*\.\d{1,2}"
_GAP = r"[^\n|]{0,60}?"
FIN_PATTERNS = {
    "revenue": r"revenue from operations",
    "ebitda": r"\bEBITDA\b(?!\s*margin)",
    "ebitda_margin_pct": r"\bEBITDA\s*margin",
    "pat": r"(profit after tax|profit for the (period|year)|restated profit)",
    "pat_margin_pct": r"(PAT\s*margin|profit after tax\s*margin|net profit\s*margin)",
    "eps": r"(earnings per (equity )?share|\bEPS\b)",
    # "Net cash from/(used in)", "Net Cash Flow from/(used)", "Cash flow from", "Net cash flows used in", "generated from"
    "cfo": r"cash\s+(flows?\s+)?(generated\s+)?(from|used\s+in|\(used\s+in\))[^\n|]{0,25}?operating\s+activities",
}
FIN_RX = {f: re.compile(p + _GAP + _NUM, re.I) for f, p in FIN_PATTERNS.items()}


def _empty(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip().upper() in ("", "NA", "N/A", "NULL")) \
        or (isinstance(v, (list, dict)) and not v)


def figure_in_rhp(field: str, chunks) -> str:
    if chunks is None:
        return "not_checked"
    rx = FIN_RX[field]
    return "in_rhp_not_extracted" if any(rx.search(t) for t in chunks) else "not_in_rhp"


def report_ipo(ipo_name: str, status: str, profile, chunks, source: str = "") -> dict:
    """Gaps of one profile. `chunks` is a list of RHP chunk texts, or None when not parsed."""
    gaps = []
    if not profile:
        return {"ipo_name": ipo_name, "status": status, "source": source or "none",
                "gaps": [{"field": "profile", "cause": "missing"}]}

    years = (profile.get("financial_summary") or {}).get("yearly_financials") or []
    if not years:
        gaps.append({"field": "yearly_financials", "cause": figure_in_rhp("revenue", chunks)})
    for y in years:
        for f in FIN_FIELDS:
            if _empty(y.get(f)):
                gaps.append({"field": f"{y.get('year') or '?'}.{f}", "cause": figure_in_rhp(f, chunks)})

    upcoming = (status or "").lower() in ("current", "upcoming")
    basic = profile.get("basic_info") or {}
    for f in OFFER_FIELDS:
        if f in basic and _empty(basic.get(f)):
            cause = "expected_empty" if upcoming and f in UPCOMING_EXPECTED_EMPTY else "missing"
            gaps.append({"field": f"basic_info.{f}", "cause": cause})

    mgmt = profile.get("management")
    promoters = mgmt.get("promoters") if isinstance(mgmt, dict) else mgmt
    if _empty(promoters):
        gaps.append({"field": "promoters",
                     "cause": "expected_empty" if TRUST_RX.search(ipo_name) else "missing"})
    for key in ("peer_comparison", "risk_factors", "strengths", "objects_of_issue"):
        if _empty(profile.get(key)):
            gaps.append({"field": key, "cause": "missing"})
    return {"ipo_name": ipo_name, "status": status, "source": source, "gaps": gaps}


# ── data access (read only) ──────────────────────────────────────────────────

def _profile_path(ipo_name: str) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9_-]", "_", ipo_name)                      # ipo_extractor cache name
    return PROJECT_ROOT / "ipo_analysis_cache" / f"{safe}_profile.json"


def _pkl_path(ipo_name: str) -> Path:
    safe = "".join(c for c in ipo_name if c.isalnum() or c in " -_").rstrip()   # chatbot_agent._safe_name
    return PROJECT_ROOT / "parsed_chunks_cache_v2" / f"{safe}.pkl"


def load_chunks(ipo_name: str):
    p = _pkl_path(ipo_name)
    if not p.is_file():
        return None
    try:
        with open(p, "rb") as f:
            docs = pickle.load(f)
        return [getattr(d, "page_content", d) for d in docs if isinstance(getattr(d, "page_content", d), str)]
    except Exception as e:
        print(f"  [profile_gaps] could not read {p.name}: {e}")
        return None


def _supabase_profile(sb, ipo_name: str):
    try:
        res = sb.table("ipo_profiles").select("profile_json").eq("ipo_name", ipo_name).execute()
        return res.data[0]["profile_json"] if res.data else None
    except Exception as e:
        print(f"  [profile_gaps] Supabase read failed for {ipo_name}: {e}")
        return None


def _local_profile(ipo_name: str):
    p = _profile_path(ipo_name)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  [profile_gaps] could not read {p.name}: {e}")
        return None


def _registry(sb):
    """(name, status) rows: the Supabase registry, or every local profile when sb is None."""
    if sb is not None:
        rows = sb.table("ipo_cache_registry").select("*").execute().data or []
        return [(r["ipo_name"], r.get("status") or "") for r in rows]
    out = []
    for p in sorted((PROJECT_ROOT / "ipo_analysis_cache").glob("*_profile.json")):
        try:
            name = (json.loads(p.read_text(encoding="utf-8")).get("meta") or {}).get("company_name")
        except Exception:
            name = None
        out.append((name or p.name[: -len("_profile.json")].replace("_", " "), ""))
    return out


def build_report(sb) -> list:
    reports = []
    for name, status in _registry(sb):
        profile, source = (_supabase_profile(sb, name), "supabase") if sb is not None else (None, "")
        if not profile:
            profile, source = _local_profile(name), "local"
        reports.append(report_ipo(name, status, profile, load_chunks(name), source=source if profile else "none"))
    return reports


# ── output ───────────────────────────────────────────────────────────────────

def print_report(reports) -> None:
    real = [r for r in reports if any(g["cause"] != "expected_empty" for g in r["gaps"])]
    print(f"\nProfile gap report: {len(reports)} IPOs, {len(real)} with gaps")
    for r in reports:
        shown = [g for g in r["gaps"] if g["cause"] != "expected_empty"]
        if not shown:
            continue
        by_cause = {}
        for g in shown:
            by_cause.setdefault(g["cause"], []).append(g["field"])
        parts = "; ".join(f"{c}: {', '.join(fs)}" for c, fs in sorted(by_cause.items()))
        print(f"- {r['ipo_name']} [{r['status'] or '?'}, {r['source']}] {parts}")
    totals = {}
    for r in reports:
        for g in r["gaps"]:
            totals[g["cause"]] = totals.get(g["cause"], 0) + 1
    print("Totals by cause: " + (", ".join(f"{c} {n}" for c, n in sorted(totals.items())) or "none"))


def run_report(sb=None, save=True):
    """Build, print and save the report. Never raises (the nightly calls it last)."""
    try:
        reports = build_report(sb)
        print_report(reports)
        if save:
            out = PROJECT_ROOT / "eval" / "runs" / f"profile_gaps-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(reports, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"Saved {out.relative_to(PROJECT_ROOT)}")
        return reports
    except Exception as e:
        print(f"[profile_gaps] report failed: {e}")
        return None


def main(argv=None):
    if sys.stdout.encoding != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="R-020a profile gap report (no LLM, read only).")
    ap.add_argument("--local", action="store_true", help="local cache only, no Supabase")
    ap.add_argument("--no-save", action="store_true")
    args = ap.parse_args(argv)
    sb = None
    if not args.local:
        sys.path.insert(0, str(PROJECT_ROOT))
        from dotenv import load_dotenv
        load_dotenv(PROJECT_ROOT / ".env")
        from supabase_client import get_supabase
        sb = get_supabase()
        if sb is None:
            print("Supabase not configured: using the local cache.")
    run_report(sb, save=not args.no_save)


if __name__ == "__main__":
    main()
