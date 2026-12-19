"""R-017b (D-057, D-058): the nightly refreshes NSE offer fields of stored profiles.

Only NSE-sourced or empty fields change; RHP and web fields stay; no LLM, no
Qdrant; refresh also runs once when an IPO moves to Past; no hard-coded exchange.
The API no longer merges NSE data live. No network: everything is faked.
"""

import ast
import importlib.util
import sys
import types
from pathlib import Path

import pandas as pd
import pytest

import nse_offer

ROOT = Path(__file__).resolve().parents[1]
NIGHTLY_PATH = ROOT / "scripts" / "nightly_precache.py"
FUNCTION_APP_PATH = ROOT / "api" / "function_app.py"

NSE = {"price_band": "₹142 to ₹150", "lot_size": 100, "face_value": "₹10",
       "bid_open_date": "2026-10-27", "bid_close_date": "2026-10-29",
       "issue_size": "1,70,00,000 equity shares", "fresh_issue": "1,70,00,000 equity shares",
       "offer_for_sale": "Nil"}


def _profile():
    return {
        "meta": {"company_name": "BLS Polymers Limited", "exchange": "NSE, BSE"},
        "basic_info": {"price_band": "₹140 to ₹148", "lot_size": None, "market_cap": "₹930 Cr",
                       "face_value": "₹10", "promoter_holding_pre_pct": 66.65,
                       "listing_date": None, "issue_price": None,
                       "fresh_issue": "Up to 1,70,00,000 Equity Shares"},
        "offer_sources": {"price_band": "nse", "lot_size": None, "market_cap": "web",
                          "face_value": "nse", "promoter_holding_pre_pct": "rhp",
                          "listing_date": None, "issue_price": None, "fresh_issue": "rhp"},
    }


# ── nse_offer.refresh_profile_nse ────────────────────────────────────────────

def test_refresh_sets_every_field_nse_gives_over_rhp_and_web():
    p = _profile()
    changed = nse_offer.refresh_profile_nse(p, dict(NSE, listing_date="2026-11-03", issue_price="₹150"))
    b, s = p["basic_info"], p["offer_sources"]
    assert b["price_band"] == "₹142 to ₹150" and s["price_band"] == "nse"      # nse-sourced: updated
    assert b["lot_size"] == 100 and s["lot_size"] == "nse"                     # empty: filled
    assert b["issue_price"] == "₹150" and b["listing_date"] == "2026-11-03"
    assert b["fresh_issue"] == "1,70,00,000 equity shares" and s["fresh_issue"] == "nse"  # NSE beats RHP
    assert b["market_cap"] == "₹930 Cr" and s["market_cap"] == "web"          # not an NSE field
    assert b["promoter_holding_pre_pct"] == 66.65 and s["promoter_holding_pre_pct"] == "rhp"
    assert set(changed) == {"price_band", "lot_size", "listing_date", "issue_price", "fresh_issue",
                            "bid_open_date", "bid_close_date", "issue_size", "offer_for_sale"}
    assert "face_value" not in changed                                         # same value


def test_refresh_with_empty_nse_changes_nothing():
    p = _profile()
    assert nse_offer.refresh_profile_nse(p, {}) == []
    assert p == _profile()


def test_refresh_on_legacy_profile_without_sources_sets_nse_values():
    p = {"basic_info": {"price_band": "₹[●] to ₹[●]", "lot_size": 90}}
    changed = nse_offer.refresh_profile_nse(p, {"price_band": "₹142 to ₹150", "lot_size": 100})
    assert changed == ["price_band", "lot_size"]
    assert p["basic_info"]["lot_size"] == 100
    assert p["offer_sources"] == {"price_band": "nse", "lot_size": "nse"}


def test_refresh_replaces_web_issue_price_and_listing_date_once_nse_has_them():
    # Regression (2026-12-13 nightly): web values were stuck because only nse/empty fields refreshed.
    p = {"basic_info": {"issue_price": "₹184 to ₹194", "listing_date": "2026-12-22"},
         "offer_sources": {"issue_price": "web", "listing_date": "web"}}
    changed = nse_offer.refresh_profile_nse(p, {"issue_price": "₹194", "listing_date": "2026-12-23"})
    assert p["basic_info"] == {"issue_price": "₹194", "listing_date": "2026-12-23"}
    assert p["offer_sources"] == {"issue_price": "nse", "listing_date": "nse"}
    assert changed == ["listing_date", "issue_price"]


def test_past_row_from_renamed_list_row():
    row = {"Issue Price": "   150", "Listing Date": "03-NOV-2026",
           "IPO START DATE": "27-OCT-2026", "IPO END DATE": "29-OCT-2026"}
    assert nse_offer.past_row_from_list_row(row) == {
        "issuePrice": "   150", "listingDate": "03-NOV-2026",
        "ipoStartDate": "27-OCT-2026", "ipoEndDate": "29-OCT-2026"}


# ── run_nightly with fakes ───────────────────────────────────────────────────

class _Res:
    def __init__(self, data):
        self.data = data


class _Table:
    def __init__(self, sb, name):
        self.sb, self.name = sb, name

    def select(self, *a):
        return self

    def eq(self, col, val):
        self.val = val
        return self

    def execute(self):
        rows = self.sb.registry
        if hasattr(self, "val"):
            rows = [r for r in rows if r["ipo_name"] == self.val]
        return _Res(rows)


class _SB:
    def __init__(self, registry):
        self.registry = registry

    def table(self, name):
        return _Table(self, name)


@pytest.fixture
def nightly(monkeypatch):
    calls = {"saved": [], "registered": [], "nse": [], "llm": 0}
    profiles = {}

    def fail(*a, **k):
        calls["llm"] += 1
        raise AssertionError("no LLM, extraction or indexing in an NSE refresh")

    supa = types.ModuleType("supabase_client")
    supa.get_supabase = lambda: calls["sb"]
    supa.register_ipo_cached = lambda *a, **k: calls["registered"].append((a, k))
    supa.save_profile = lambda name, sym, prof: calls["saved"].append((name, sym, prof))
    supa.get_cached_profile = lambda name: profiles.get(name)
    chat = types.ModuleType("chatbot_agent")
    chat.process_and_store_document = fail
    chat.collection_candidates = lambda *a, **k: []
    rhp = types.ModuleType("rhp_agent")
    rhp.analyze_rhp = fail
    fetcher = types.ModuleType("ipo_fetcher")
    fetcher.fetch_all_ipo_data_separated = lambda: calls["lists"]
    senti = types.ModuleType("sentiment_agent")
    senti.analyze_sentiment = lambda name: {}
    extractor = types.ModuleType("ipo_extractor")
    extractor.format_sentiment_data = lambda d: {"score": 1}
    extractor.extract_ipo_profile = fail
    for name, mod in [("supabase_client", supa), ("chatbot_agent", chat), ("rhp_agent", rhp),
                      ("ipo_fetcher", fetcher), ("sentiment_agent", senti), ("ipo_extractor", extractor)]:
        monkeypatch.setitem(sys.modules, name, mod)

    import toml
    monkeypatch.setattr(toml, "load", lambda f: {})
    monkeypatch.setenv("COLLECTION_PREFIX", "v2_")
    monkeypatch.setenv("INDEX_MODE", "hybrid")
    monkeypatch.setenv("STRICT_QDRANT", "true")

    def fake_fetch(symbol, fetch_detail=None, fetch_past_row=None):
        past = fetch_past_row(symbol) if fetch_past_row else None
        calls["nse"].append((symbol, past))
        out = dict(NSE)
        if past:
            out.update(nse_offer.parse_offer({}, past))
        return out

    monkeypatch.setattr(nse_offer, "fetch_nse_offer", fake_fetch)
    spec = importlib.util.spec_from_file_location("nightly_r017b", NIGHTLY_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "evict_old_ipos", lambda sb, limit=10: None)
    calls["gap_report"] = []
    monkeypatch.setattr(module, "gap_report", lambda sb: calls["gap_report"].append(sb))
    monkeypatch.setattr(module.time, "sleep", lambda s: None)
    return module, calls, profiles


def _lists(current=(), past=()):
    cur = pd.DataFrame([{"Company Name": n, "Symbol": s, "_UI_Company_Name": n, "_UI_Symbol": s}
                        for n, s in current])
    pst = pd.DataFrame([{"Company Name": n, "Symbol": s, "_UI_Company_Name": n, "_UI_Symbol": s,
                         "Issue Price": "   150", "Listing Date": "03-NOV-2026",
                         "IPO START DATE": "27-OCT-2026", "IPO END DATE": "29-OCT-2026"}
                        for n, s in past])
    return {"Current": cur, "Upcoming": pd.DataFrame(), "Past": pst}


def test_current_ipo_gets_nse_refresh_without_llm(nightly):
    module, calls, profiles = nightly
    name = "BLS Polymers Limited"
    profiles[name] = _profile()
    calls["sb"] = _SB([{"ipo_name": name, "status": "Current", "protected": False,
                        "qdrant_collection": "v2_x", "nse_metadata": {}}])
    calls["lists"] = _lists(current=[(name, "BLSPOLY")])
    module.run_nightly()
    assert calls["nse"] == [("BLSPOLY", None)]           # no past-issues lookup for a Current IPO
    assert calls["llm"] == 0
    (_, sym, prof), = calls["saved"]
    assert sym == "BLSPOLY"
    assert prof["basic_info"]["price_band"] == "₹142 to ₹150"
    assert prof["basic_info"]["fresh_issue"] == "1,70,00,000 equity shares"   # NSE beats RHP
    assert prof["basic_info"]["market_cap"] == "₹930 Cr"                     # not an NSE field
    assert prof["sentiment"] == {"score": 1}
    assert prof["meta"]["exchange"] == "NSE, BSE"         # not overwritten
    assert "exchange" not in prof and "issue_size" not in prof and "price_band" not in prof


def test_move_to_past_refreshes_once_with_listing_and_issue_price(nightly):
    module, calls, profiles = nightly
    name = "BLS Polymers Limited"
    profiles[name] = _profile()
    calls["sb"] = _SB([{"ipo_name": name, "status": "Current", "protected": True,
                        "qdrant_collection": "v2_x", "nse_metadata": {}}])
    calls["lists"] = _lists(past=[(name, "BLSPOLY")])
    module.run_nightly()
    assert len(calls["nse"]) == 1 and calls["nse"][0][1]["issuePrice"] == "   150"
    (_, _, prof), = calls["saved"]
    assert prof["basic_info"]["issue_price"] == "₹150"
    assert prof["basic_info"]["listing_date"] == "2026-11-03"
    assert calls["registered"][0][0][2] == "Past"


def test_finalised_past_ipo_is_not_refreshed(nightly):
    module, calls, profiles = nightly
    name = "BLS Polymers Limited"
    profiles[name] = _profile()
    calls["sb"] = _SB([{"ipo_name": name, "status": "Past", "protected": False,
                        "qdrant_collection": "v2_x", "nse_metadata": {"x": 1}}])
    calls["lists"] = _lists(past=[(name, "BLSPOLY")])
    module.run_nightly()
    assert calls["nse"] == [] and calls["saved"] == []


# ── source checks ────────────────────────────────────────────────────────────

def test_nightly_has_no_inject_metrics_and_no_hard_coded_exchange():
    src = NIGHTLY_PATH.read_text(encoding="utf-8")
    assert "_inject_metrics" not in src
    assert '"exchange"' not in src and "'exchange'" not in src


def test_nightly_new_ipo_extraction_passes_symbol():
    tree = ast.parse(NIGHTLY_PATH.read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and ast.unparse(n.func) == "extract_ipo_profile"]
    assert calls and all(any(k.arg == "symbol" for k in c.keywords) for c in calls)


def test_api_profile_route_has_no_live_nse_merge():
    src = FUNCTION_APP_PATH.read_text(encoding="utf-8")
    assert "fetch_nse_ipo_detail" not in src
    assert "ipo_fetcher" not in src


def test_new_ipo_runs_sentiment_once(nightly, monkeypatch):
    # Regression (2026-12-13): extract_ipo_profile already runs sentiment; the nightly's
    # own step 2b ran it a second time (1 Groq + 3 Tavily calls wasted per new IPO).
    module, calls, profiles = nightly
    senti_calls = []
    sys.modules["sentiment_agent"].analyze_sentiment = lambda name: senti_calls.append(name) or {}
    monkeypatch.setattr(module, "process_and_store_document", lambda name, symbol=None: object())
    extracted = []

    def fake_extract(vs, name, symbol=None, **kw):
        extracted.append((name, symbol))
        return {"basic_info": {}, "sentiment": {"from": "extractor"}}

    sys.modules["ipo_extractor"].extract_ipo_profile = fake_extract
    calls["sb"] = _SB([])
    calls["lists"] = _lists(current=[("New IPO Limited", "NEWIPO")])
    module.run_nightly()
    assert extracted == [("New IPO Limited", "NEWIPO")]
    assert senti_calls == []                                  # the nightly adds no second run
    (_, _, prof), = calls["saved"]
    assert prof["sentiment"] == {"from": "extractor"}


def test_nightly_runs_gap_report_last_once(nightly):
    """R-020a (D-065): the gap report runs once at the end, on the same Supabase client."""
    module, calls, _ = nightly
    calls["sb"] = _SB([])
    calls["lists"] = _lists()
    module.run_nightly()
    assert calls["gap_report"] == [calls["sb"]]
