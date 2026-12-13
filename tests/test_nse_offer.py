"""R-017 (D-057, D-058): offer fields parsed from NSE `ipo-detail` + the past-issues row.

Fixtures are trimmed real NSE responses saved 2026-12-13 (tests/fixtures/nse/).
No network: fetchers are faked.
"""

import json
from pathlib import Path

import pytest

import nse_offer

FIX = Path(__file__).resolve().parent / "fixtures" / "nse"


def _load(sym):
    return json.loads((FIX / f"{sym}.json").read_text(encoding="utf-8"))


def _parse(sym):
    d = _load(sym)
    return nse_offer.parse_offer(d["detail"], d["past_row"])


def test_blspoly_all_fields():
    assert _parse("BLSPOLY") == {
        "price_band": "₹142 to ₹150",
        "lot_size": 100,
        "face_value": "₹10",
        "bid_open_date": "2026-10-27",
        "bid_close_date": "2026-10-29",
        "issue_size": "1,70,00,000 equity shares",
        "fresh_issue": "1,70,00,000 equity shares",
        "offer_for_sale": "Nil",
        "listing_date": "2026-11-03",
        "issue_price": "₹150",
    }


def test_bcssl_rupee_fresh_issue_kept_in_million():
    f = _parse("BCSSL")
    assert f["fresh_issue"] == "₹1,830.57 million"
    assert f["issue_size"] == "₹1,830.57 million"
    assert f["offer_for_sale"] == "Nil"
    assert f["lot_size"] == 182 and f["price_band"] == "₹78 to ₹82"
    assert f["bid_open_date"] == "2026-10-29" and f["bid_close_date"] == "2026-11-02"


def test_crystalcp_fresh_in_rupees_and_ofs_in_shares():
    f = _parse("CRYSTALCP")
    assert f["fresh_issue"] == "₹3,550.03 million"
    assert f["offer_for_sale"] == "3,702,694 equity shares"
    assert f["issue_size"] == "₹3,550.03 million fresh issue + 3,702,694 equity shares offer for sale"
    assert f["price_band"] == "₹259 to ₹272" and f["lot_size"] == 55
    assert f["issue_price"] == "₹272" and f["listing_date"] == "2026-11-26"


def test_mahacoal_pure_ofs_and_face_value_2():
    f = _parse("MAHACOAL")
    assert f["fresh_issue"] == "Nil"
    assert f["offer_for_sale"] == "661,836,300 equity shares"
    assert f["issue_size"] == "661,836,300 equity shares"
    assert f["face_value"] == "₹2" and f["lot_size"] == 110
    assert f["issue_price"] == "₹136"


def test_hgs_sme_lot_size_title():
    f = _parse("HGSINDIALT")
    assert f["lot_size"] == 1200
    assert f["fresh_issue"] == "23,26,000 equity shares"
    assert f["offer_for_sale"] == "5,54,000 equity shares"
    assert f["price_band"] == "₹114 to ₹120"
    assert f["issue_price"] == "₹120" and f["listing_date"] == "2026-11-06"


def test_without_past_row_dates_and_listing_come_from_detail():
    d = _load("BLSPOLY")
    f = nse_offer.parse_offer(d["detail"], None)
    assert "issue_price" not in f
    assert f["listing_date"] == "2026-11-03"  # metaInfo.listingDate
    assert f["bid_open_date"] == "2026-10-27"


def test_not_yet_listed_has_no_listing_date_or_issue_price():
    d = _load("BLSPOLY")
    d["detail"]["metaInfo"]["listingDate"] = None
    f = nse_offer.parse_offer(d["detail"], None)
    assert "listing_date" not in f and "issue_price" not in f


def test_unparseable_issue_size_leaves_all_three_out():
    d = _load("BLSPOLY")
    for r in d["detail"]["issueInfo"]["dataList"]:
        if r["title"] == "Issue Size":
            r["value"] = "To be announced"
    f = nse_offer.parse_offer(d["detail"], None)
    assert not {"issue_size", "fresh_issue", "offer_for_sale"} & set(f)


def test_empty_detail_gives_empty_dict():
    assert nse_offer.parse_offer({}, None) == {}
    assert nse_offer.parse_offer({"issueInfo": {}}, None) == {}


def test_fetch_tries_sme_when_eq_issue_info_is_empty():
    d = _load("HGSINDIALT")
    calls = []

    def fake_detail(symbol, series="EQ"):
        calls.append(series)
        return d["detail"] if series == "SME" else {"issueInfo": {}, "metaInfo": {}}

    f = nse_offer.fetch_nse_offer("HGSINDIALT", fetch_detail=fake_detail,
                                  fetch_past_row=lambda s: d["past_row"])
    assert calls == ["EQ", "SME"]
    assert f["lot_size"] == 1200 and f["issue_price"] == "₹120"


def test_fetch_never_raises_on_nse_failure():
    def boom(*a, **k):
        raise RuntimeError("blocked")

    assert nse_offer.fetch_nse_offer("BLSPOLY", fetch_detail=boom, fetch_past_row=boom) == {}
    assert nse_offer.fetch_nse_offer("", fetch_detail=boom, fetch_past_row=boom) == {}


def test_nse_fields_constant():
    assert set(nse_offer.NSE_FIELDS) == {
        "price_band", "lot_size", "face_value", "bid_open_date", "bid_close_date",
        "issue_size", "fresh_issue", "offer_for_sale", "listing_date", "issue_price"}
