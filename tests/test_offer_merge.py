"""R-017 (D-057, D-058): offer fields merged NSE > RHP > web, with per-field sources.

No network and no real LLM: search and model are fakes.
"""

import json

import pytest

import ipo_extractor as ex


class FakeLLM:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def invoke(self, messages):
        self.calls.append(messages)
        return self.reply if isinstance(self.reply, str) else json.dumps(self.reply)


class FakeSearch:
    def __init__(self, results):
        self.results = results
        self.queries = []

    def __call__(self, query, max_results=5):
        self.queries.append(query)
        return self.results


NSE = {"price_band": "₹142 to ₹150", "lot_size": 100, "face_value": "₹10",
       "bid_open_date": "2026-10-27", "bid_close_date": "2026-10-29",
       "issue_size": "1,70,00,000 equity shares", "fresh_issue": "1,70,00,000 equity shares",
       "offer_for_sale": "Nil", "listing_date": "2026-11-03", "issue_price": "₹150"}

RHP = {"issue_size": "₹[●]", "price_band": "₹[●] to ₹[●]", "market_cap": None, "lot_size": 90,
       "face_value": "₹10", "fresh_issue": "Up to 17,000,000 Equity Shares", "offer_for_sale": None,
       "promoter_holding_pre_pct": 99.9, "promoter_holding_post_pct": 70.2,
       "bid_open_date": None, "bid_close_date": None, "listing_date": None,
       "exchange": "NSE and BSE"}


def test_offer_fields_constant_covers_schema_plus_issue_price_and_exchange():
    assert set(ex.OFFER_FIELDS) == {
        "issue_size", "price_band", "market_cap", "lot_size", "face_value", "fresh_issue",
        "offer_for_sale", "promoter_holding_pre_pct", "promoter_holding_post_pct",
        "bid_open_date", "bid_close_date", "listing_date", "issue_price", "exchange"}


def test_nse_wins_over_a_different_rhp_value():
    merged, src = ex.merge_offer_fields(NSE, RHP)
    assert merged["lot_size"] == 100 and src["lot_size"] == "nse"
    assert merged["fresh_issue"] == "1,70,00,000 equity shares" and src["fresh_issue"] == "nse"


def test_rhp_fills_fields_nse_does_not_give():
    merged, src = ex.merge_offer_fields(NSE, RHP)
    assert merged["promoter_holding_post_pct"] == 70.2 and src["promoter_holding_post_pct"] == "rhp"
    assert merged["exchange"] == "NSE and BSE" and src["exchange"] == "rhp"


def test_placeholders_and_nulls_count_as_empty():
    merged, src = ex.merge_offer_fields({}, RHP)
    assert merged["issue_size"] is None and src["issue_size"] is None      # "₹[●]"
    assert merged["price_band"] is None and src["price_band"] is None      # "₹[●] to ₹[●]"
    assert merged["market_cap"] is None and src["market_cap"] is None
    assert merged["lot_size"] == 90 and src["lot_size"] == "rhp"           # NSE down -> RHP


def test_missing_fields_lists_only_empty_ones():
    merged, _ = ex.merge_offer_fields(NSE, RHP)
    assert ex.missing_offer_fields(merged) == ["market_cap"]


def test_no_gaps_means_no_search_and_no_llm_call():
    merged, src = ex.merge_offer_fields(NSE, dict(RHP, market_cap="₹1,000 Cr"))
    llm, search = FakeLLM({}), FakeSearch([{"content": "x"}])
    ex.fill_offer_gaps(llm, "BLS Polymers Limited", merged, src, search=search)
    assert search.queries == [] and llm.calls == []


def test_gaps_use_one_search_and_one_llm_call_and_fill_only_gaps():
    merged, src = ex.merge_offer_fields(NSE, RHP)
    llm = FakeLLM({"market_cap": "₹1,020 Cr", "lot_size": 5, "price_band": "₹1 to ₹2"})
    search = FakeSearch([{"url": "u", "content": "market cap ₹1,020 Cr"}])
    merged, src = ex.fill_offer_gaps(llm, "BLS Polymers Limited", merged, src, search=search)
    assert len(search.queries) == 1 and len(llm.calls) == 1
    assert "BLS Polymers Limited" in search.queries[0] and "market cap" in search.queries[0].lower()
    assert merged["market_cap"] == "₹1,020 Cr" and src["market_cap"] == "web"
    assert merged["lot_size"] == 100 and src["lot_size"] == "nse"          # not a gap: untouched
    assert merged["price_band"] == "₹142 to ₹150"
    prompt = " ".join(m.content for m in llm.calls[0])
    assert "market_cap" in prompt and "lot_size" not in prompt              # asks only for gaps


def test_gap_fill_never_takes_issue_price_or_listing_date_from_the_web():
    # Regression (2026-12-13 nightly): before listing NSE has neither, and the web fill
    # stored the price band as issue_price and an expected date as listing_date.
    merged, src = ex.merge_offer_fields({k: v for k, v in NSE.items()
                                         if k not in ("issue_price", "listing_date")}, RHP)
    llm = FakeLLM({"market_cap": "₹1 Cr", "issue_price": "₹142 to ₹150", "listing_date": "2026-11-03"})
    search = FakeSearch([{"content": "c"}])
    merged, src = ex.fill_offer_gaps(llm, "X", merged, src, search=search)
    assert merged["issue_price"] is None and src["issue_price"] is None
    assert merged["listing_date"] is None and src["listing_date"] is None
    prompt = " ".join(m.content for m in llm.calls[0])
    assert "issue_price" not in prompt and "listing_date" not in prompt
    assert "listing" not in search.queries[0].lower()


def test_only_nse_only_gaps_means_no_search():
    merged, src = ex.merge_offer_fields({k: v for k, v in NSE.items()
                                         if k not in ("issue_price", "listing_date")},
                                        dict(RHP, market_cap="₹1 Cr"))
    llm, search = FakeLLM({}), FakeSearch([{"content": "c"}])
    ex.fill_offer_gaps(llm, "X", merged, src, search=search)
    assert search.queries == [] and llm.calls == []


def test_web_null_or_placeholder_leaves_gap_empty():
    merged, src = ex.merge_offer_fields(NSE, RHP)
    llm = FakeLLM({"market_cap": "[●]"})
    merged, src = ex.fill_offer_gaps(llm, "X", merged, src, search=FakeSearch([{"content": "c"}]))
    assert merged["market_cap"] is None and src["market_cap"] is None


def test_no_search_results_means_no_llm_call():
    merged, src = ex.merge_offer_fields(NSE, RHP)
    llm = FakeLLM({"market_cap": "₹9 Cr"})
    ex.fill_offer_gaps(llm, "X", merged, src, search=FakeSearch([]))
    assert llm.calls == [] and merged["market_cap"] is None


def test_gap_fill_failure_never_raises():
    merged, src = ex.merge_offer_fields(NSE, RHP)

    class Boom:
        def invoke(self, m):
            raise RuntimeError("429")

    merged, src = ex.fill_offer_gaps(Boom(), "X", merged, src, search=FakeSearch([{"content": "c"}]))
    assert merged["market_cap"] is None


def test_offer_stage_has_no_always_on_tavily(monkeypatch):
    called = []
    monkeypatch.setattr(ex, "_get_context_for_queries", lambda q, k_per_query=6: "ctx")
    monkeypatch.setattr(ex, "_fetch_tavily", lambda *a, **k: called.append(1) or [])
    monkeypatch.setattr(ex, "_tavily_search", lambda *a, **k: called.append(2) or [])
    out = ex._extract_offer_and_basic(FakeLLM({"basic_info": {"lot_size": 1}}), "X")
    assert called == [] and out["basic_info"]["lot_size"] == 1


def test_offer_prompt_asks_for_exchange():
    assert '"exchange"' in ex.OFFER_BASIC_PROMPT


def test_profile_carries_sources_issue_price_and_exchange(monkeypatch, tmp_path):
    monkeypatch.setattr(ex, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(ex, "get_llm", lambda **k: FakeLLM({}))
    monkeypatch.setattr(ex, "_extract_offer_and_basic",
                        lambda llm, name: {"basic_info": dict(RHP, market_cap="₹1,000 Cr"), "objects_of_issue": None})
    for stage in ("_extract_financials_and_metrics", "_extract_business_overview",
                  "_extract_management_and_promoters"):
        monkeypatch.setattr(ex, stage, lambda llm, name: {})
    monkeypatch.setattr(ex, "_get_context_for_queries", lambda q, k_per_query=6: "")
    monkeypatch.setattr(ex, "analyze_sentiment", lambda name: {})
    monkeypatch.setattr(ex, "format_sentiment_data", lambda d: {})
    monkeypatch.setattr(ex.time, "sleep", lambda s: None)
    seen = []
    monkeypatch.setattr(ex, "fetch_nse_offer", lambda sym: seen.append(sym) or dict(NSE))
    monkeypatch.setattr(ex, "_tavily_search", lambda *a, **k: pytest.fail("no gaps, no search"))

    p = ex.extract_ipo_profile(object(), "BLS Polymers Limited", symbol="BLSPOLY")
    assert seen == ["BLSPOLY"]
    assert p["basic_info"]["issue_price"] == "₹150" and p["basic_info"]["lot_size"] == 100
    assert "exchange" not in p["basic_info"] and p["meta"]["exchange"] == "NSE and BSE"
    assert p["offer_sources"]["price_band"] == "nse" and p["offer_sources"]["market_cap"] == "rhp"
    assert p["offer_sources"]["exchange"] == "rhp"


def test_profile_without_symbol_skips_nse(monkeypatch, tmp_path):
    monkeypatch.setattr(ex, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(ex, "get_llm", lambda **k: FakeLLM({}))
    monkeypatch.setattr(ex, "_extract_offer_and_basic", lambda llm, name: {"basic_info": dict(RHP, market_cap="₹1 Cr", price_band="₹1 to ₹2", issue_size="₹5 Cr", offer_for_sale="Nil", bid_open_date="2026-01-01", bid_close_date="2026-01-03", listing_date="2026-01-08", issue_price="₹2")})
    for stage in ("_extract_financials_and_metrics", "_extract_business_overview",
                  "_extract_management_and_promoters"):
        monkeypatch.setattr(ex, stage, lambda llm, name: {})
    monkeypatch.setattr(ex, "_get_context_for_queries", lambda q, k_per_query=6: "")
    monkeypatch.setattr(ex, "analyze_sentiment", lambda name: {})
    monkeypatch.setattr(ex, "format_sentiment_data", lambda d: {})
    monkeypatch.setattr(ex.time, "sleep", lambda s: None)
    monkeypatch.setattr(ex, "fetch_nse_offer", lambda sym: pytest.fail("no symbol, no NSE call"))
    p = ex.extract_ipo_profile(object(), "Alpha Ltd")
    assert set(p["offer_sources"].values()) == {"rhp"}
