"""R-016b (D-053..D-060): re-extract the older profiles with today's extractor.

Dry run by default; --extract writes local previews only; --save writes Supabase.
No network: Supabase, Qdrant and the extractor are faked.
"""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def rx():
    spec = importlib.util.spec_from_file_location("reextract_profiles", ROOT / "scripts" / "reextract_profiles.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OLD = {"basic_info": {"lot_size": 100}, "sentiment": {"score": 7}, "issue_size": "junk",
       "financial_summary": {"yearly_financials": [1, 2]}}
REGISTRY = [
    {"ipo_name": "HGS (India) Limited", "symbol": "HGSINDIALT", "status": "Past"},
    {"ipo_name": "Dasra Healthcare Limited", "symbol": "DASRA", "status": "Upcoming"},
    {"ipo_name": "No Profile Limited", "symbol": "NOPRO", "status": "Past"},
]
PROFILES = {
    "HGS (India) Limited": OLD,
    "Dasra Healthcare Limited": {"basic_info": {}, "offer_sources": {f: "nse" for f in (
        "issue_size", "price_band", "market_cap", "lot_size", "face_value", "fresh_issue",
        "offer_for_sale", "promoter_holding_pre_pct", "promoter_holding_post_pct",
        "bid_open_date", "bid_close_date", "listing_date", "issue_price", "exchange")}},
}


class _Q:
    def __init__(self, table, sb):
        self.table, self.sb = table, sb

    def select(self, *a):
        return self

    def execute(self):
        class R:
            pass
        r = R()
        if self.table == "ipo_cache_registry":
            r.data = REGISTRY
        else:
            r.data = [{"ipo_name": k, "profile_json": v} for k, v in PROFILES.items()]
        return r

    def upsert(self, *a, **k):
        self.sb.writes.append(("upsert", a))
        return self

    def update(self, *a, **k):
        self.sb.writes.append(("update", a))
        return self


class FakeSB:
    def __init__(self):
        self.writes = []

    def table(self, name):
        return _Q(name, self)


class FakeQdrant:
    def count(self, collection):
        class C:
            count = 3138
        return C()


class FakeExtract:
    def __init__(self):
        self.calls = []

    def __call__(self, vs, name, **kw):
        self.calls.append((vs.collection_name, name, kw))
        return {"basic_info": {"lot_size": 1200}, "offer_sources": {"lot_size": "nse"},
                "sentiment": {}, "financial_summary": {"yearly_financials": [1, 2, 3]}}


def _run(rx, tmp_path, *argv, extract=None):
    sb, saved = FakeSB(), []
    extract = extract or FakeExtract()
    code = rx.main(list(argv), sb=sb, qdrant=FakeQdrant(), extract=extract,
                   save=lambda n, s, p: saved.append((n, s, p)), out_dir=tmp_path)
    return code, sb, saved, extract


def test_selects_profiles_without_offer_sources(rx):
    t = rx.select_targets(REGISTRY, PROFILES)
    assert [x["ipo_name"] for x in t] == ["HGS (India) Limited"]
    assert t[0]["symbol"] == "HGSINDIALT"


def test_selects_old_profiles_that_only_got_a_partial_nse_refresh(rx):
    # MAHACOAL/WATRANA: the nightly NSE refresh added a few nse sources to an old profile.
    reg = [{"ipo_name": "Watrana Rentals Limited", "symbol": "WATRANA"}]
    prof = {"Watrana Rentals Limited": {"offer_sources": {"issue_price": "nse", "listing_date": "nse"}}}
    assert [x["ipo_name"] for x in rx.select_targets(reg, prof)] == ["Watrana Rentals Limited"]


def test_collection_is_v2_with_the_sanitised_name(rx):
    assert rx.collection_for("HGS (India) Limited") == "v2_HGS India Limited"
    assert rx.collection_for("M. K. Sons Fine Jewels Limited") == "v2_M K Sons Fine Jewels Limited"


def test_dry_run_makes_no_writes_and_no_llm_calls(rx, tmp_path, capsys):
    code, sb, saved, extract = _run(rx, tmp_path)
    assert code == 0 and sb.writes == [] and saved == [] and extract.calls == []
    assert list(tmp_path.iterdir()) == []
    out = capsys.readouterr().out
    assert "HGS (India) Limited" in out and "v2_HGS India Limited" in out and "3138" in out
    assert "Dasra" not in out


def test_extract_writes_previews_only(rx, tmp_path):
    code, sb, saved, extract = _run(rx, tmp_path, "--extract")
    assert code == 0 and sb.writes == [] and saved == []
    (col, name, kw), = extract.calls
    assert col == "v2_HGS India Limited" and name == "HGS (India) Limited"
    assert kw == {"symbol": "HGSINDIALT", "run_sentiment": False, "use_cache": False}
    prof = json.loads((tmp_path / "HGS__India__Limited.json").read_text(encoding="utf-8"))
    assert prof["sentiment"] == {"score": 7}                 # stored sentiment kept
    assert prof["basic_info"]["lot_size"] == 1200 and "issue_size" not in prof
    assert (tmp_path / "summary.json").exists()


def test_save_writes_only_reviewed_previews(rx, tmp_path):
    _run(rx, tmp_path, "--extract")
    code, sb, saved, extract = _run(rx, tmp_path, "--save", "--ipo", "HGS (India) Limited")
    assert code == 0 and extract.calls == []                 # no re-extraction on save
    (name, sym, prof), = saved
    assert name == "HGS (India) Limited" and sym == "HGSINDIALT" and prof["sentiment"] == {"score": 7}


def test_save_keep_copies_sections_from_the_stored_profile(rx, tmp_path):
    # D-061: the risk stage regressed, so the save keeps the stored risks and strengths.
    PROFILES["HGS (India) Limited"] = dict(OLD, risk_factors=["r1", "r2"], strengths=["s1"])
    try:
        _run(rx, tmp_path, "--extract")
        code, _, saved, _ = _run(rx, tmp_path, "--save", "--all", "--keep", "risk_factors,strengths")
    finally:
        PROFILES["HGS (India) Limited"] = OLD
    (_, _, prof), = saved
    assert code == 0 and prof["risk_factors"] == ["r1", "r2"] and prof["strengths"] == ["s1"]
    assert prof["basic_info"]["lot_size"] == 1200                      # the rest is the new extraction


def test_save_keep_refuses_unknown_sections(rx, tmp_path):
    _run(rx, tmp_path, "--extract")
    code, _, saved, _ = _run(rx, tmp_path, "--save", "--all", "--keep", "basic_info")
    assert code != 0 and saved == []


def test_save_without_a_preview_writes_nothing(rx, tmp_path):
    code, sb, saved, _ = _run(rx, tmp_path, "--save", "--all")
    assert saved == [] and code != 0


def test_save_needs_ipo_or_all(rx, tmp_path):
    _run(rx, tmp_path, "--extract")
    code, _, saved, _ = _run(rx, tmp_path, "--save")
    assert saved == [] and code != 0


def test_summary_counts(rx):
    s = rx.summarize(OLD, {"basic_info": {"lot_size": 1, "price_band": None},
                           "offer_sources": {"lot_size": "nse"},
                           "financial_summary": {"yearly_financials": [1, 2, 3]},
                           "management": {"promoters": [1]}, "risk_factors": [1, 2]})
    assert s["old"]["years"] == 2 and s["new"]["years"] == 3
    assert s["new"]["offer_filled"] == 1 and s["new"]["sources"] == {"nse": 1}
    assert s["new"]["promoters"] == 1 and s["new"]["risks"] == 2


# ── R-018: risk-only re-run (--stage risks) ──────────────────────────────────

class FakeRisks:
    def __init__(self):
        self.calls = []

    def __call__(self, vs, name):
        self.calls.append((vs.collection_name, name))
        return [{"category": "Financial Risks", "description": f"new {i}"} for i in range(12)]


def _run_risks(rx, tmp_path, *argv):
    sb, saved, risks, extract = FakeSB(), [], FakeRisks(), FakeExtract()
    code = rx.main(["--stage", "risks", *argv], sb=sb, qdrant=FakeQdrant(), extract=extract,
                   extract_risks=risks, save=lambda n, s, p: saved.append((n, s, p)), out_dir=tmp_path)
    return code, sb, saved, risks, extract


def test_risk_stage_dry_run_lists_every_profile_without_calls(rx, tmp_path, capsys):
    code, sb, saved, risks, extract = _run_risks(rx, tmp_path)
    out = capsys.readouterr().out
    assert code == 0 and sb.writes == [] and saved == [] and risks.calls == [] and extract.calls == []
    assert "HGS (India) Limited" in out and "Dasra Healthcare Limited" in out
    assert "No Profile Limited" not in out


def test_risk_stage_extract_previews_only_risks(rx, tmp_path):
    code, sb, saved, risks, extract = _run_risks(rx, tmp_path, "--extract", "--ipo", "HGS (India) Limited")
    assert code == 0 and saved == [] and extract.calls == []
    assert risks.calls == [("v2_HGS India Limited", "HGS (India) Limited")]
    prev = json.loads((tmp_path / "risks" / "HGS__India__Limited.json").read_text(encoding="utf-8"))
    assert set(prev) == {"risk_factors"}
    assert len(prev["risk_factors"]) == 12
    summ = json.loads((tmp_path / "risks" / "summary.json").read_text(encoding="utf-8"))
    assert summ["HGS (India) Limited"]["new"] == {"risks": 12, "categories": 1}


def test_risk_stage_save_replaces_only_risk_factors_on_the_stored_profile(rx, tmp_path):
    _run_risks(rx, tmp_path, "--extract", "--ipo", "HGS (India) Limited")
    code, _, saved, risks, _ = _run_risks(rx, tmp_path, "--save", "--ipo", "HGS (India) Limited")
    assert code == 0 and risks.calls == []
    (name, sym, prof), = saved
    assert name == "HGS (India) Limited" and sym == "HGSINDIALT"
    assert len(prof["risk_factors"]) == 12
    assert {k: v for k, v in prof.items() if k != "risk_factors"} == OLD   # everything else as stored


# ── R-019: strengths-only re-run (--stage strengths) ─────────────────────────

class FakeStrengths(FakeRisks):
    def __call__(self, vs, name):
        self.calls.append((vs.collection_name, name))
        return [{"category": c, "description": f"s {i}"}
                for i, c in enumerate(["Financial Strengths", "Market & Competitive Strengths"] * 3)]


def _run_strengths(rx, tmp_path, *argv):
    sb, saved, risks, st, extract = FakeSB(), [], FakeRisks(), FakeStrengths(), FakeExtract()
    code = rx.main(["--stage", "strengths", *argv], sb=sb, qdrant=FakeQdrant(), extract=extract,
                   extract_risks=risks, extract_strengths=st,
                   save=lambda n, s, p: saved.append((n, s, p)), out_dir=tmp_path)
    return code, sb, saved, (risks, st), extract


def test_strengths_stage_dry_run_lists_every_profile_without_calls(rx, tmp_path, capsys):
    code, sb, saved, (risks, st), extract = _run_strengths(rx, tmp_path)
    out = capsys.readouterr().out
    assert code == 0 and sb.writes == [] and saved == []
    assert risks.calls == [] and st.calls == [] and extract.calls == []
    assert "HGS (India) Limited" in out and "Dasra Healthcare Limited" in out


def test_strengths_stage_extract_previews_only_strengths(rx, tmp_path):
    code, _, saved, (risks, st), extract = _run_strengths(rx, tmp_path, "--extract", "--ipo", "HGS (India) Limited")
    assert code == 0 and saved == [] and extract.calls == [] and risks.calls == []
    assert st.calls == [("v2_HGS India Limited", "HGS (India) Limited")]
    prev = json.loads((tmp_path / "strengths" / "HGS__India__Limited.json").read_text(encoding="utf-8"))
    assert set(prev) == {"strengths"} and len(prev["strengths"]) == 6
    summ = json.loads((tmp_path / "strengths" / "summary.json").read_text(encoding="utf-8"))
    assert summ["HGS (India) Limited"]["new"] == {"strengths": 6, "categories": 2}


def test_strengths_stage_save_replaces_only_strengths_on_the_stored_profile(rx, tmp_path):
    _run_strengths(rx, tmp_path, "--extract", "--ipo", "HGS (India) Limited")
    code, _, saved, (risks, st), _ = _run_strengths(rx, tmp_path, "--save", "--ipo", "HGS (India) Limited")
    assert code == 0 and st.calls == []
    (name, sym, prof), = saved
    assert name == "HGS (India) Limited" and sym == "HGSINDIALT"
    assert len(prof["strengths"]) == 6
    assert {k: v for k, v in prof.items() if k != "strengths"} == OLD   # everything else as stored


def test_strengths_save_refuses_without_previews(rx, tmp_path):
    code, _, saved, _, _ = _run_strengths(rx, tmp_path, "--save", "--all")
    assert code == 1 and saved == []


# ── extractor options ────────────────────────────────────────────────────────

def test_extractor_skips_sentiment_and_cache_when_asked(monkeypatch, tmp_path):
    import ipo_extractor as ex
    monkeypatch.setattr(ex, "CACHE_DIR", str(tmp_path))
    (tmp_path / "Alpha_Ltd_profile.json").write_text('{"cached": true}', encoding="utf-8")
    monkeypatch.setattr(ex, "get_llm", lambda **k: object())
    for stage in ("_extract_offer_and_basic", "_extract_financials_and_metrics",
                  "_extract_business_overview", "_extract_management_and_promoters"):
        monkeypatch.setattr(ex, stage, lambda llm, name: {})
    monkeypatch.setattr(ex, "_get_context_for_queries", lambda q, k_per_query=6: "")
    monkeypatch.setattr(ex, "fill_offer_gaps", lambda llm, n, m, s, search=None: (m, s))

    class LLM:
        def invoke(self, m):
            return "[]"
    monkeypatch.setattr(ex, "get_llm", lambda **k: LLM())
    monkeypatch.setattr(ex, "analyze_sentiment", lambda name: pytest.fail("sentiment must be skipped"))
    monkeypatch.setattr(ex.time, "sleep", lambda s: None)
    p = ex.extract_ipo_profile(object(), "Alpha Ltd", run_sentiment=False, use_cache=False)
    assert "cached" not in p and p["sentiment"] == {}


# ── R-020b (D-067): financials-only re-run (--stage financials) ─────────────

NEW_FIN = {"financial_summary": {"yearly_financials": [
               {"year": "FY2026", "revenue": "₹6,155.13 M", "ebitda": None, "pat": "₹2,009.23 M", "cfo": "₹1.00 M"},
               {"year": "FY2025", "revenue": "₹4,725.00 M", "ebitda": "₹1.00 M", "pat": None, "cfo": None}]},
           "peer_comparison": [{"name": "Peer A"}]}


class FakeFinancials(FakeRisks):
    def __call__(self, vs, name):
        self.calls.append((vs.collection_name, name))
        return json.loads(json.dumps(NEW_FIN))


def _run_fin(rx, tmp_path, *argv):
    sb, saved, fin, extract = FakeSB(), [], FakeFinancials(), FakeExtract()
    code = rx.main(["--stage", "financials", *argv], sb=sb, qdrant=FakeQdrant(), extract=extract,
                   extract_financials=fin, save=lambda n, s, p: saved.append((n, s, p)), out_dir=tmp_path)
    return code, sb, saved, fin, extract


def test_financials_stage_dry_run_lists_every_profile_without_calls(rx, tmp_path, capsys):
    code, sb, saved, fin, extract = _run_fin(rx, tmp_path)
    out = capsys.readouterr().out
    assert code == 0 and sb.writes == [] and saved == [] and fin.calls == [] and extract.calls == []
    assert "HGS (India) Limited" in out and "Dasra Healthcare Limited" in out


def test_financials_stage_extract_previews_only_financial_fields(rx, tmp_path):
    code, sb, saved, fin, extract = _run_fin(rx, tmp_path, "--extract", "--ipo", "HGS (India) Limited")
    assert code == 0 and saved == [] and extract.calls == []
    assert fin.calls == [("v2_HGS India Limited", "HGS (India) Limited")]
    prev = json.loads((tmp_path / "financials" / "HGS__India__Limited.json").read_text(encoding="utf-8"))
    assert prev == NEW_FIN
    summ = json.loads((tmp_path / "financials" / "summary.json").read_text(encoding="utf-8"))
    assert summ["HGS (India) Limited"]["new"] == {"years": 2, "revenue": 2, "ebitda": 1, "pat": 1, "cfo": 1, "peers": 1}


def test_financials_stage_save_replaces_only_financial_fields(rx, tmp_path):
    _run_fin(rx, tmp_path, "--extract", "--ipo", "HGS (India) Limited")
    code, _, saved, fin, _ = _run_fin(rx, tmp_path, "--save", "--ipo", "HGS (India) Limited")
    assert code == 0 and fin.calls == []
    (name, sym, prof), = saved
    assert name == "HGS (India) Limited" and sym == "HGSINDIALT"
    assert prof["financial_summary"] == NEW_FIN["financial_summary"]
    assert prof["peer_comparison"] == NEW_FIN["peer_comparison"]
    assert {k: v for k, v in prof.items() if k not in ("financial_summary", "peer_comparison")} == \
        {k: v for k, v in OLD.items() if k != "financial_summary"}


def test_financials_stage_save_refuses_without_previews(rx, tmp_path):
    code, _, saved, _, _ = _run_fin(rx, tmp_path, "--save", "--all")
    assert code == 1 and saved == []

