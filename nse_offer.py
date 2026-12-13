"""R-017 (D-057, D-058): offer fields that NSE gives, parsed from its IPO endpoints.

`ipo-detail` (title/value `dataList`) gives price range, lot, face value, issue
period and the Issue Size sentence; `metaInfo.listingDate` and the past-issues
row give the listing date and final issue price. Issue size units are kept as
NSE states them (shares or Rs million): no rupee total is computed (D-058).
Market cap and exchange are not in any NSE IPO response (D-057).
"""

import re
from datetime import datetime
from typing import Callable, Optional

import requests

NSE_FIELDS = (
    "price_band", "lot_size", "face_value", "bid_open_date", "bid_close_date",
    "issue_size", "fresh_issue", "offer_for_sale", "listing_date", "issue_price",
)

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Accept": "application/json",
    "Referer": "https://www.nseindia.com/",
}
PAST_URL = "https://www.nseindia.com/api/public-past-issues"

_NUM = r"\d[\d,]*(?:\.\d+)?"
_AMOUNT = rf"(?:Rs\.?|INR|₹)\s*(?P<rs>{_NUM})\s*(?P<unit>million|crore|lakh)s?|(?P<sh>{_NUM})\s*equity\s+shares"
_FRESH_RE = re.compile(rf"fresh\s+issue\s+(?:aggregating\s+|of\s+)?(?:up\s*to\s+)?(?:{_AMOUNT})", re.I)
_OFS_RE = re.compile(rf"offer\s+for\s+sale\s+(?:aggregating\s+|of\s+)?(?:up\s*to\s+)?(?:{_AMOUNT})", re.I)


def is_empty(v) -> bool:
    """None, blank, a "[●]" placeholder or an empty list/dict."""
    if v is None:
        return True
    if isinstance(v, str):
        t = v.strip()
        return not t or "●" in t or "[?]" in t or t.lower() in ("null", "none", "n/a", "na")
    if isinstance(v, (list, dict)):
        return not v
    return False


def refresh_profile_nse(profile: dict, nse: dict) -> list:
    """Nightly NSE-only refresh (R-017b): every NSE field NSE gives replaces the stored
    value, whatever its source (D-057: these fields come from NSE only). Fields NSE
    does not give are kept. Returns the fields whose value or source changed."""
    if not nse:
        return []
    basic = profile.setdefault("basic_info", {})
    sources = profile.get("offer_sources") or {}
    changed = []
    for f in NSE_FIELDS:
        v = nse.get(f)
        if is_empty(v):
            continue
        if basic.get(f) != v or sources.get(f) != "nse":
            changed.append(f)
        basic[f], sources[f] = v, "nse"
    if changed:
        profile["offer_sources"] = sources
    return changed


def past_row_from_list_row(row: dict) -> dict:
    """The past-issues fields parse_offer reads, from a raw or a renamed (ipo_fetcher) row."""
    keys = {"issuePrice": "Issue Price", "listingDate": "Listing Date",
            "ipoStartDate": "IPO START DATE", "ipoEndDate": "IPO END DATE"}
    return {raw: row.get(raw, row.get(renamed)) for raw, renamed in keys.items()}


def _clean(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().strip('"').strip()


def _amount(m: re.Match) -> str:
    if m.group("rs"):
        return f"₹{m.group('rs')} {m.group('unit').lower()}"
    return f"{m.group('sh')} equity shares"


def _date(text: str) -> Optional[str]:
    text = _clean(text)
    for fmt in ("%d-%b-%Y", "%Y-%m-%d"):  # "27-Oct-2026", "03-NOV-2026", "2026-11-03"
        try:
            return datetime.strptime(text.title(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _rupee(num: str) -> str:
    n = num.rstrip("0").rstrip(".") if "." in num else num
    return f"₹{n}"


def _issue_size(text: str) -> dict:
    head = text.split("(")[0]  # drop the "(including anchor / reservation ...)" part
    fresh, ofs = _FRESH_RE.search(head), _OFS_RE.search(head)
    if not fresh and not ofs:
        return {}
    f = _amount(fresh) if fresh else "Nil"
    o = _amount(ofs) if ofs else "Nil"
    if fresh and ofs:
        size = f"{f} fresh issue + {o} offer for sale"
    else:
        size = f if fresh else o
    return {"issue_size": size, "fresh_issue": f, "offer_for_sale": o}


def parse_offer(detail: dict, past_row: Optional[dict]) -> dict:
    """Return only the NSE fields found; never raises on odd shapes."""
    out: dict = {}
    try:
        rows = ((detail or {}).get("issueInfo") or {}).get("dataList") or []
        info = {_clean(r.get("title")): _clean(r.get("value")) for r in rows if r.get("title")}

        nums = re.findall(_NUM, info.get("Price Range", "").replace("/-", ""))
        if len(nums) >= 2:
            out["price_band"] = f"{_rupee(nums[0])} to {_rupee(nums[1])}"
        elif len(nums) == 1:
            out["price_band"] = _rupee(nums[0])

        lot = info.get("Bid Lot") or info.get("Lot Size") or ""
        m = re.search(_NUM, lot)
        if m:
            out["lot_size"] = int(m.group().replace(",", "").split(".")[0])

        m = re.search(_NUM, info.get("Face Value", ""))
        if m:
            out["face_value"] = _rupee(m.group())

        period = re.split(r"\s+to\s+", info.get("Issue Period", ""), flags=re.I)
        if len(period) == 2 and _date(period[0]) and _date(period[1]):
            out["bid_open_date"], out["bid_close_date"] = _date(period[0]), _date(period[1])

        out.update(_issue_size(info.get("Issue Size", "")))

        listing = _date(((detail or {}).get("metaInfo") or {}).get("listingDate") or "")
        if past_row:
            listing = listing or _date(past_row.get("listingDate") or "")
            if "bid_open_date" not in out:
                o, c = _date(past_row.get("ipoStartDate") or ""), _date(past_row.get("ipoEndDate") or "")
                if o and c:
                    out["bid_open_date"], out["bid_close_date"] = o, c
            m = re.search(_NUM, _clean(past_row.get("issuePrice")))
            if m:
                out["issue_price"] = _rupee(m.group())
        if listing:
            out["listing_date"] = listing
    except Exception as exc:  # odd NSE shape: keep what was parsed
        print(f"[nse_offer] parse error: {exc}")
    return out


def _session() -> requests.Session:
    s = requests.Session()
    s.get("https://www.nseindia.com", headers=_HEADERS, timeout=10)
    return s


def fetch_past_row(symbol: str) -> Optional[dict]:
    resp = _session().get(PAST_URL, headers=_HEADERS, timeout=15)
    resp.raise_for_status()
    for row in resp.json() or []:
        if isinstance(row, dict) and row.get("symbol") == symbol:
            return row
    return None


def _default_detail(symbol: str, series: str = "EQ") -> dict:
    from ipo_fetcher import fetch_nse_ipo_detail
    return fetch_nse_ipo_detail(symbol, series=series)


def fetch_nse_offer(symbol: str, fetch_detail: Optional[Callable] = None,
                    fetch_past_row: Optional[Callable] = None) -> dict:
    """NSE offer fields for `symbol`; `{}` when NSE is down, blocked or has nothing."""
    if not symbol:
        return {}
    fetch_detail = fetch_detail or _default_detail
    fetch_past_row = fetch_past_row or globals()["fetch_past_row"]
    detail: dict = {}
    for series in ("EQ", "SME"):  # SME IPOs answer only to series=SME (checked 2026-12-13)
        try:
            d = fetch_detail(symbol, series=series) or {}
        except Exception as exc:
            print(f"[nse_offer] ipo-detail {symbol}/{series} failed: {exc}")
            d = {}
        if ((d.get("issueInfo") or {}).get("dataList")):
            detail = d
            break
    try:
        past = fetch_past_row(symbol)
    except Exception as exc:
        print(f"[nse_offer] past-issues lookup for {symbol} failed: {exc}")
        past = None
    return parse_offer(detail, past)
