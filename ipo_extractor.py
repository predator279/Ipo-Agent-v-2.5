# ipo_extractor.py
import os
import json
import re
import time
from typing import Optional, List, Dict, Any
from datetime import datetime

from langchain_chroma import Chroma
from langchain_core.messages import SystemMessage, HumanMessage
from langchain.tools import tool

from agents.tools import get_llm, classify_llm_error, extract_llm_content
from sentiment_agent import _fetch_tavily, analyze_sentiment, TAVILY_SEARCH_URL
from nse_offer import fetch_nse_offer, is_empty as _is_empty

# ── config ────────────────────────────────────────────────────────────────────
EXTRACTION_K          = 8
CACHE_DIR             = "ipo_analysis_cache"
# ─────────────────────────────────────────────────────────────────────────────

# Globals for tool context
_current_vs = None
_current_ipo_name = None


class IPOProfile(dict):
    """
    Attribute-accessible dictionary for backward compatibility with app.py
    and dictionary-based consumers (API, frontend, scripts).
    """
    def __getattr__(self, item):
        return self.get(item)

    def __setattr__(self, key, value):
        self[key] = value


@tool
def tavily_web_search(query: str) -> str:
    """Search the web via Tavily for missing IPO details like lot size, market cap, or peer financials."""
    time.sleep(1.0)
    try:
        results = _fetch_tavily(query, max_results=3)
        return json.dumps(results)
    except Exception as e:
        return f"Search failed: {e}"


def _hybrid_search(collection: str, query: str, k: int):
    """Shared hybrid search, no reranker, no query rewrite (R-016, D-054)."""
    from api.retrieval import hybrid_search
    return hybrid_search(collection, query, k)


def _is_hybrid_collection(collection: str) -> bool:
    """True when the Qdrant collection has the named dense + bm25 sparse layout."""
    from api.retrieval import DENSE_VECTOR_NAME, _get_qdrant_client, _vector_layout
    dense_name, has_sparse = _vector_layout(_get_qdrant_client(), collection)
    return has_sparse and dense_name == DENSE_VECTOR_NAME


_DENSE_NOTICE_SHOWN = set()


def _search(query: str, k: int):
    """Extraction search: the shared hybrid search on hybrid (v2_) collections;
    a dense-only legacy collection (or local Chroma) is searched dense, and says so."""
    collection = getattr(_current_vs, "collection_name", None)
    if collection and _is_hybrid_collection(collection):
        return _hybrid_search(collection, query, k)
    if collection not in _DENSE_NOTICE_SHOWN:
        _DENSE_NOTICE_SHOWN.add(collection)
        print(f"ℹ️ Extraction: {collection or 'local store'} is dense-only; using dense search (re-index it into v2_ for hybrid).")
    return _current_vs.similarity_search(query, k=k)


@tool
def vectorstore_search(query: str) -> str:
    """Search the official RHP document (Red Herring Prospectus) for specific details."""
    global _current_vs
    if not _current_vs:
        return "No document loaded."
    docs = _search(query, EXTRACTION_K)
    return "\n\n---\n\n".join(d.page_content for d in docs)


def _table_siblings(collection: str, page: int):
    """Every table chunk on one page of a v2_ collection (R-020b, D-067)."""
    from api.retrieval import table_siblings
    return table_siblings(collection, page)


def _get_context_for_queries(queries: List[str], k_per_query: int = 6, siblings: bool = False) -> str:
    """Run multiple targeted queries against the vectorstore and return deduplicated text chunks.

    siblings=True (financials stage, D-067): after the queries, add every other table
    chunk of each page that a retrieved table chunk came from, so a statement split
    into several chunks reaches the model whole."""
    global _current_vs
    if not _current_vs:
        return ""
    all_chunks = []
    seen = set()
    table_pages = []
    for q in queries:
        try:
            docs = _search(q, k_per_query)
            # Prioritize chunks that contain table markup
            sorted_docs = sorted(docs, key=lambda d: 0 if d.metadata.get("type") == "table" or "[TABLE" in d.page_content else 1)
            for d in sorted_docs:
                content = d.page_content.strip()
                if content not in seen:
                    seen.add(content)
                    all_chunks.append(content)
                page = d.metadata.get("page")
                if siblings and d.metadata.get("type") == "table" and page is not None and page not in table_pages:
                    table_pages.append(page)
        except Exception as e:
            print(f"⚠️ Vectorstore search failed for '{q}': {e}")
    collection = getattr(_current_vs, "collection_name", None)
    if siblings and table_pages and collection:
        added = 0
        try:
            for page in table_pages:
                for d in _table_siblings(collection, page):
                    content = d.page_content.strip()
                    if content and content not in seen:
                        seen.add(content)
                        all_chunks.append(content)
                        added += 1
        except Exception as e:
            print(f"⚠️ Table sibling lookup failed on {collection} ({e}); using the search context only.")
        else:
            print(f"ℹ️ Table siblings: +{added} chunks from {len(table_pages)} table pages.")
    return "\n\n---\n\n".join(all_chunks)


def _parse_json(raw: Any) -> Any:
    """Extract and parse the first JSON object/array from a string or LLM response."""
    if not isinstance(raw, str):
        raw = extract_llm_content(raw)
    try:
        return json.loads(raw.strip())
    except Exception:
        pass
    clean = re.sub(r"```(?:json)?", "", raw).replace("```", "").strip()
    try:
        return json.loads(clean)
    except Exception:
        pass
    m = re.search(r'\{[\s\S]+\}', clean)
    if m:
        try:
            return json.loads(m.group())
        except Exception:
            pass
    m_list = re.search(r'\[[\s\S]+\]', clean)
    if m_list:
        try:
            return json.loads(m_list.group())
        except Exception:
            pass
    return {}


# ── SECTION PROMPTS ───────────────────────────────────────────────────────────

OFFER_BASIC_PROMPT = """You are a senior financial analyst. Extract basic IPO offer details and objects of the issue from the provided RHP/DRHP excerpts.

Output strictly valid JSON with this schema:
{
  "basic_info": {
    "issue_size": "string | null",
    "price_band": "string | null",
    "market_cap": "string | null",
    "lot_size": "number | null",
    "face_value": "string | null",
    "fresh_issue": "string | null",
    "offer_for_sale": "string | null",
    "promoter_holding_pre_pct": "number | null",
    "promoter_holding_post_pct": "number | null",
    "bid_open_date": "YYYY-MM-DD | null",
    "bid_close_date": "YYYY-MM-DD | null",
    "listing_date": "YYYY-MM-DD | null",
    "exchange": "string | null"
  },
  "objects_of_issue": {
    "total_amount": "string | null",
    "breakdown": [
      { "purpose": "string", "amount": "string | null" }
    ],
    "categories": ["string"]
  }
}

Rules:
- For monetary numbers (issue_size, fresh_issue, offer_for_sale), preserve standard units and currency (e.g. "₹2,772 Cr", "₹500 M").
- For ratios and metrics (promoter %, lot_size), output pure numbers without "%" or "x".
- Dates must use YYYY-MM-DD.
- exchange: the stock exchanges the shares are proposed to be listed on, as the RHP names them (e.g. "NSE and BSE", "NSE Emerge").
- Never fabricate numbers. If unavailable, use null or [].
- Return ONLY the JSON object — no commentary, no markdown fences.
"""

FINANCIALS_METRICS_PROMPT = """You are a senior financial analyst specializing in Indian IPOs. Extract multi-year restated financial figures, key metrics, and peer comparison from the provided RHP/DRHP excerpts.

Look especially for tables titled "Restated Consolidated Summary Statement of Profit and Loss", "Summary Financial Information", and "Key Performance Indicators".

Output strictly valid JSON with this schema:
{
  "financial_summary": {
    "yearly_financials": [
      {
        "year": "string, e.g. FY2026, FY2025, FY2024",
        "revenue": "string | null",
        "ebitda": "string | null",
        "ebitda_margin_pct": "number | null",
        "pat": "string | null",
        "pat_margin_pct": "number | null",
        "eps": "number | null",
        "cfo": "string | null"
      }
    ],
    "key_metrics": {
      "balance_sheet": [
        { "label": "string", "value": "string" }
      ],
      "return_ratios": [
        { "label": "string", "value": "string" }
      ],
      "valuation_multiples": [
        { "label": "string", "value": "string" }
      ],
      "sector_kpis": [
        { "label": "string", "value": "string" }
      ]
    },
    "ipo_structure": "string | null",
    "pre_ipo_placements": "string | null"
  },
  "peer_comparison": [
    {
      "name": "string",
      "pe": "number | null",
      "revenue": "string | null",
      "pat_margin_pct": "number | null"
    }
  ]
}

Rules:
- In yearly_financials, extract all disclosed fiscal years (typically 3 to 5 years, e.g. FY2026, FY2025, FY2024).
- For large monetary figures (revenue, ebitda, pat, cfo), format as strings with denomination (e.g. "₹31,519.68 M", "₹2,690.51 Cr").
- Margins, ratios, and EPS must be pure numbers without "%" or "₹" symbols.
- In key_metrics, include stated metrics like Net Worth, Net Debt, NAV, RoNW (%), RoCE (%), P/E ratio.
- If peer comparison is not in the text, return [] (empty list). Never output "NA".
- Return ONLY the JSON object — no commentary, no markdown fences.
"""

BUSINESS_OVERVIEW_PROMPT = """You are a senior financial analyst. Extract the company and business overview from the provided RHP/DRHP excerpts.

Output strictly valid JSON with this schema:
{
  "business_overview": {
    "business_model": "string | null",
    "competitive_moat": "string | null",
    "revenue_streams": ["string"],
    "customer_segments": ["string"]
  },
  "company_overview": {
    "name": "string",
    "industry": "string | null",
    "ipo_status": "string | null",
    "headquarters": {
      "corporate_office": "string | null",
      "registered_office": "string | null"
    },
    "incorporation_year": "number | null"
  }
}

Rules:
- Keep business model and competitive moat clear, concise, and informative.
- If incorporation year is not stated, return null.
- Return ONLY the JSON object — no commentary, no markdown fences.
"""

MANAGEMENT_PROMOTERS_PROMPT = """You are a senior financial analyst. Extract key management personnel, promoters, and litigation details from the provided RHP/DRHP excerpts.

Output strictly valid JSON with this schema:
{
  "management": {
    "key_management": [
      { "name": "string", "role": "string" }
    ],
    "promoters": [
      { "name": "string", "type": "string | null" }
    ],
    "litigations": {
      "status_summary": "string | null",
      "details": "string | null"
    }
  }
}

Rules:
- Include up to 6-8 key managerial personnel (MD, Executive Directors, CEO, CFO, CS).
- Include all individual and corporate promoters disclosed.
- In litigations, summarize pending material legal proceedings.
- Return ONLY the JSON object — no commentary, no markdown fences.
"""

RISK_FACTORS_PROMPT = """Extract the risk factors from the RHP/DRHP document.
Sort every risk factor into exactly one of these categories (do not create new ones):
- Business & Operational Risks
- Financial Risks
- Regulatory & Legal Risks
- Market & Liquidity Risks
- Offer-Related Risks
- Management & Governance Risks
- Industry & Competition Risks
- Other Risks

Each description should be a single self-contained sentence.
Write every description in the third person: refer to the company as "The company" (or by its name), never as "we", "our" or "us", even when the RHP excerpt does (D-064).

Return ONLY a JSON array with this schema:
[
  {"category": "<one of the fixed categories above>", "description": "string"}
]
"""

STRENGTHS_PROMPT = """Extract the competitive strengths from the RHP/DRHP document.
Sort every strength into exactly one of these categories (do not create new ones):
- Business & Operational Strengths
- Financial Strengths
- Management & Promoter Strengths
- Market & Competitive Strengths
- Product & Technology Strengths
- Other Strengths

Each description should be a single self-contained sentence.
Write every description in the third person: refer to the company as "The company" (or by its name), never as "we", "our" or "us", even when the RHP excerpt does (D-064).

Return ONLY a JSON array with this schema:
[
  {"category": "<one of the fixed categories above>", "description": "string"}
]
"""


# ── FOCUSED PIPELINES ─────────────────────────────────────────────────────────

# D-055: offer and financials stages take 8 chunks per query on the shared hybrid
# search; financials use short one-field queries (long keyword lists spread over
# look-alike table chunks and lost figures in the no-LLM per-field check).
STAGE_K = 8
OFFER_QUERIES = (
    "The Offer Summary Issue Size Price Band Fresh Issue Offer for Sale Lot Size Face Value",
    "Objects of the Offer Requirements of Funds Net Proceeds",
    "Shareholding Pattern Promoters Pre-Issue Post-Issue Shareholding percentage",
)
FINANCIAL_QUERIES = (
    "Revenue from Operations",
    "Restated Statement of Profit and Loss Profit for the year",
    "EBITDA and EBITDA Margin",
    "Profit after tax PAT Margin",
    "Return on Net Worth RoNW",
    "Net Worth Total Equity",
    "Total Borrowings",
    "Earnings per share Basic Diluted EPS",
    "Key Performance Indicators",
    "Basis for Offer Price Comparison with Listed Industry Peers",
    # R-020b (D-067): set d of the no-LLM financials check (eval/financials_coverage.py):
    # with same-page table siblings, revenue rows in context 6/13 -> 13/13 IPOs, CFO 0 -> 10/13.
    "Restated Consolidated Statement of Profit and Loss",
    "Revenue from operations Other income Total income",
    "Summary of Financial Information",
    "Restated Statement of Cash Flows",
    "Net cash from operating activities",
    "EBITDA reconciliation Profit before tax Finance costs Depreciation",
)
# D-056: the old 2 long queries at k=5 found 9/17 golden promoter names; these find 17/17.
MANAGEMENT_QUERIES = (
    "Our Promoters",
    "Promoters and Promoter Group",
    "Brief profile of our Promoters",
    "Board of Directors",
    "Key Managerial Personnel",
    "Senior Management Personnel",
    "Outstanding Litigation and Material Developments",
)

# R-018 (D-062): set (c) of the no-LLM risk coverage check (eval/risk_coverage.py):
# 13-26 of 32-68 Risk Factors pages vs 1-3 for the old single query at k=6.
RISK_QUERIES = (
    "Internal Risk Factors",
    "External Risk Factors",
    "Risks Relating to the Offer",
    "Risks relating to our Business",
    "dependence on key customers and suppliers",
    "raw material prices and supply",
    "working capital and indebtedness",
    "outstanding litigation against our Company",
    "government approvals licences and permits",
    "competition in our industry",
)


def _extract_risks(llm, ipo_name: str) -> list:
    """Risk factors from the short risk queries at k=8; [] on any failure."""
    ctx = _get_context_for_queries(RISK_QUERIES, k_per_query=STAGE_K)
    try:
        raw = llm.invoke([
            SystemMessage(content=RISK_FACTORS_PROMPT),
            HumanMessage(content=f"Extract risk factors for '{ipo_name}'. RHP Excerpts:\n{ctx}"),
        ])
        out = _parse_json(raw)
    except Exception as e:
        print(f"⚠️ Risk factor extraction failed: {e}")
        return []
    return out if isinstance(out, list) else []


def extract_risks_only(vectorstore, ipo_name: str) -> list:
    """R-018 risk-only re-run: the risk stage alone, on the extraction model (key 2)."""
    global _current_vs, _current_ipo_name
    _current_vs, _current_ipo_name = vectorstore, ipo_name
    return _extract_risks(get_llm(purpose="extraction", temperature=0), ipo_name)


# R-019 (D-063): set (d) of the no-LLM strengths coverage check (eval/risk_coverage.py):
# reaches the "Our Strengths" section and the Qualitative Factors page on 5 of 5 golden IPOs
# (the old single query at k=6 reached the section on 2 of 5).
STRENGTH_QUERIES = (
    "Our Strengths",
    "Our Competitive Strengths",
    "Qualitative factors basis for offer price",
    "experienced promoters and management team",
    "long-standing customer relationships",
    "diversified product portfolio",
    "manufacturing facilities and capacity",
    "track record of financial performance",
)


def _extract_strengths(llm, ipo_name: str) -> list:
    """Competitive strengths from the strengths queries at k=8; [] on any failure."""
    ctx = _get_context_for_queries(STRENGTH_QUERIES, k_per_query=STAGE_K)
    try:
        raw = llm.invoke([
            SystemMessage(content=STRENGTHS_PROMPT),
            HumanMessage(content=f"Extract competitive strengths for '{ipo_name}'. RHP Excerpts:\n{ctx}"),
        ])
        out = _parse_json(raw)
    except Exception as e:
        print(f"⚠️ Strengths extraction failed: {e}")
        return []
    return out if isinstance(out, list) else []


def extract_strengths_only(vectorstore, ipo_name: str) -> list:
    """R-019 strengths-only re-run: the strengths stage alone, on the extraction model (key 2)."""
    global _current_vs, _current_ipo_name
    _current_vs, _current_ipo_name = vectorstore, ipo_name
    return _extract_strengths(get_llm(purpose="extraction", temperature=0), ipo_name)


def _extract_offer_and_basic(llm, ipo_name: str) -> dict:
    """Pipeline 1: Offer Details & Objects of the Issue."""
    ctx = _get_context_for_queries(OFFER_QUERIES, k_per_query=STAGE_K)
    # D-057: no web search here; NSE fields and the web gap-fill are merged later.
    prompt_user = f"Extract basic IPO offer info and objects of issue for '{ipo_name}'.\n\nRHP Excerpts:\n{ctx}"
    
    try:
        raw = llm.invoke([
            SystemMessage(content=OFFER_BASIC_PROMPT),
            HumanMessage(content=prompt_user)
        ])
        return _parse_json(raw)
    except Exception as e:
        print(f"⚠️ Offer & Basic extraction failed: {e}")
        return {}


# ── R-017 (D-057, D-058): offer fields NSE > RHP > web ───────────────────────
OFFER_FIELDS = (
    "issue_size", "price_band", "market_cap", "lot_size", "face_value", "fresh_issue",
    "offer_for_sale", "promoter_holding_pre_pct", "promoter_holding_post_pct",
    "bid_open_date", "bid_close_date", "listing_date", "issue_price", "exchange",
)
_FIELD_WORDS = {
    "issue_size": "issue size", "price_band": "price band", "market_cap": "market cap",
    "lot_size": "lot size", "face_value": "face value", "fresh_issue": "fresh issue",
    "offer_for_sale": "offer for sale", "promoter_holding_pre_pct": "promoter holding pre-issue",
    "promoter_holding_post_pct": "promoter holding post-issue", "bid_open_date": "open date",
    "bid_close_date": "close date", "listing_date": "listing date", "issue_price": "final issue price",
    "exchange": "listing exchange",
}

# Facts NSE publishes only after listing: the web gap-fill must not fill them (before
# listing it stored the price band as issue_price and an expected date as listing_date).
WEB_FILL_EXCLUDED = ("issue_price", "listing_date")

GAP_FILL_PROMPT = """You fill a few missing IPO offer fields from web search results.
Return strictly valid JSON with exactly these keys: {fields}.
Rules:
- Use only facts stated in the search results; if a field is not stated, use null.
- Monetary values keep units and currency (e.g. "₹2,772 Cr"); percentages and share counts as pure numbers.
- Dates use YYYY-MM-DD.
- Return ONLY the JSON object — no commentary, no markdown fences.
"""


def merge_offer_fields(nse: dict, rhp: dict):
    """NSE first, then RHP; returns (fields, sources) over OFFER_FIELDS."""
    nse, rhp = nse or {}, rhp or {}
    merged, sources = {}, {}
    for f in OFFER_FIELDS:
        if not _is_empty(nse.get(f)):
            merged[f], sources[f] = nse[f], "nse"
        elif not _is_empty(rhp.get(f)):
            merged[f], sources[f] = rhp[f], "rhp"
        else:
            merged[f], sources[f] = None, None
    return merged, sources


def missing_offer_fields(merged: dict) -> list:
    return [f for f in OFFER_FIELDS if _is_empty(merged.get(f))]


def _tavily_search(query: str, max_results: int = 5) -> list:
    """One Tavily search for exactly `query` (sentiment's _fetch_tavily runs its own 3 queries)."""
    api_key = os.getenv("TAVILY_API_KEY", "")
    if not api_key:
        print("⚠️ No TAVILY_API_KEY set — skipping offer gap-fill search.")
        return []
    import requests
    resp = requests.post(TAVILY_SEARCH_URL, json={
        "api_key": api_key, "query": query, "search_depth": "basic",
        "include_answer": False, "include_raw_content": False, "max_results": max_results,
    }, timeout=15)
    resp.raise_for_status()
    return [{"url": r.get("url", ""), "title": r.get("title", ""), "content": (r.get("content") or "")[:800]}
            for r in resp.json().get("results", [])]


def fill_offer_gaps(llm, ipo_name: str, merged: dict, sources: dict, search=None):
    """Fields still empty: one web search + one small LLM call that fills only those (source "web")."""
    missing = [f for f in missing_offer_fields(merged) if f not in WEB_FILL_EXCLUDED]
    if not missing:
        return merged, sources
    search = search or _tavily_search
    try:
        query = f"{ipo_name} IPO " + " ".join(_FIELD_WORDS[f] for f in missing)
        results = search(query, max_results=5)
        if not results:
            return merged, sources
        raw = llm.invoke([
            SystemMessage(content=GAP_FILL_PROMPT.format(fields=", ".join(missing))),
            HumanMessage(content=f"IPO: {ipo_name}\nMissing fields: {', '.join(missing)}\n\n"
                                 f"Web search results:\n{json.dumps(results, ensure_ascii=False)}"),
        ])
        got = _parse_json(raw)
        if isinstance(got, dict):
            for f in missing:
                if not _is_empty(got.get(f)):
                    merged[f], sources[f] = got[f], "web"
    except Exception as e:
        print(f"⚠️ Offer gap-fill failed: {e}")
    return merged, sources


_BRACKET_NEG = re.compile(r"\((\d[\d,]*(?:\.\d+)?)\)")


def _minus_for_brackets(value):
    """D-069: accountants' brackets to a minus sign ("₹(330.04) M" -> "₹-330.04 M"), which
    the dashboard's number parser reads; non-strings and bracketed words are unchanged."""
    return _BRACKET_NEG.sub(r"-\1", value) if isinstance(value, str) else value


def _clean_negatives(data):
    """Apply _minus_for_brackets to every value of yearly_financials and peer_comparison rows."""
    if not isinstance(data, dict):
        return data
    years = (data.get("financial_summary") or {}).get("yearly_financials") or []
    for row in [*years, *(data.get("peer_comparison") or [])]:
        if isinstance(row, dict):
            for k, v in row.items():
                row[k] = _minus_for_brackets(v)
    return data


def _extract_financials_and_metrics(llm, ipo_name: str) -> dict:
    """Pipeline 2: Multi-Year Restated Financials, KPIs, Ratios & Peers."""
    ctx = _get_context_for_queries(FINANCIAL_QUERIES, k_per_query=STAGE_K, siblings=True)
    
    prompt_user = f"Extract restated multi-year financials, key metrics, and peer comparison for '{ipo_name}'.\n\nRHP Excerpts:\n{ctx}"
    
    try:
        raw = llm.invoke([
            SystemMessage(content=FINANCIALS_METRICS_PROMPT),
            HumanMessage(content=prompt_user)
        ])
        return _clean_negatives(_parse_json(raw))
    except Exception as e:
        print(f"⚠️ Financials & Metrics extraction failed: {e}")
        return {}


def extract_financials_only(vectorstore, ipo_name: str) -> dict:
    """R-020b financials-only re-run: the financials stage alone, on the extraction model (key 2).
    Returns {"financial_summary": ..., "peer_comparison": ...} (or {} on failure)."""
    global _current_vs, _current_ipo_name
    _current_vs, _current_ipo_name = vectorstore, ipo_name
    return _extract_financials_and_metrics(get_llm(purpose="extraction", temperature=0), ipo_name)


def _extract_business_overview(llm, ipo_name: str) -> dict:
    """Pipeline 3: Business Model, Revenue Streams, Corporate Profile."""
    queries = [
        "Our Business Business Model Competitive Moat Revenue Streams Products Services",
        "Company Overview Date of Incorporation Corporate Office Registered Office Industry Sector"
    ]
    ctx = _get_context_for_queries(queries, k_per_query=5)
    
    prompt_user = f"Extract business model, moat, and company overview for '{ipo_name}'.\n\nRHP Excerpts:\n{ctx}"
    
    try:
        raw = llm.invoke([
            SystemMessage(content=BUSINESS_OVERVIEW_PROMPT),
            HumanMessage(content=prompt_user)
        ])
        return _parse_json(raw)
    except Exception as e:
        print(f"⚠️ Business Overview extraction failed: {e}")
        return {}


def _extract_management_and_promoters(llm, ipo_name: str) -> dict:
    """Pipeline 4: Key Management Personnel, Promoters & Legal."""
    ctx = _get_context_for_queries(MANAGEMENT_QUERIES, k_per_query=STAGE_K)
    
    prompt_user = f"Extract key management personnel, promoters, and litigations for '{ipo_name}'.\n\nRHP Excerpts:\n{ctx}"
    
    try:
        raw = llm.invoke([
            SystemMessage(content=MANAGEMENT_PROMOTERS_PROMPT),
            HumanMessage(content=prompt_user)
        ])
        return _parse_json(raw)
    except Exception as e:
        print(f"⚠️ Management & Promoters extraction failed: {e}")
        return {}


def format_sentiment_data(sentiment_data: dict) -> dict:
    """Formats the raw sentiment dictionary into the strict JSON schema expected by the UI."""
    if "error" in sentiment_data:
        return {
            "gmp": None, "score": None, "sentiment_label": "Neutral",
            "summary": [], "positives": [], "negatives": [],
            "subscription": {"total": None, "qib": None, "nii": None, "retail": None},
            "articles": [], "sources_used": []
        }
        
    gmp_val = sentiment_data.get("gmp")
    score_val = sentiment_data.get("score")
    
    def _clean_gmp(val):
        if val is None:
            return None
        v = str(val).strip()
        if not v or v in ("-", "--", "0", "0.0", "N/A", "null", "None"):
            return None
        if "🔥" in v or not re.search(r"\d", v):
            return None
        return v

    def _parse_num(val):
        if val is None: return None
        v = str(val).lower().replace("₹", "").replace(",", "").replace("%", "").replace("x", "").strip()
        try:
            return float(v)
        except Exception:
            return None
            
    sub_raw = sentiment_data.get("subscription_estimate", {})
    sub_dict = {"total": None, "qib": None, "nii": None, "retail": None}
    
    if isinstance(sub_raw, dict):
        sub_dict.update({
            "total": sub_raw.get("total"),
            "qib": sub_raw.get("qib"),
            "nii": sub_raw.get("nii"),
            "retail": sub_raw.get("retail")
        })
    elif isinstance(sub_raw, str) and sub_raw:
        sub_dict["total"] = sub_raw

    sentiment_json = {
        "gmp": _clean_gmp(gmp_val),
        "score": _parse_num(score_val),
        "sentiment_label": sentiment_data.get("sentiment_label", "Neutral").replace("📉", "").replace("🚀", "").replace("📈", "").strip(),
        "summary": sentiment_data.get("summary", []),
        "positives": sentiment_data.get("positives", []),
        "negatives": sentiment_data.get("negatives", []),
        "subscription_estimate": sub_dict,
        "articles": sentiment_data.get("articles", []),
        "sources_used": sentiment_data.get("sources_used", [])
    }
    
    valid_labels = ["Positive", "Negative", "Neutral"]
    if sentiment_json["sentiment_label"] not in valid_labels:
        sentiment_json["sentiment_label"] = "Neutral"
        
    return sentiment_json


def extract_ipo_profile(vectorstore: Chroma, ipo_name: str, progress_callback=None, symbol: Optional[str] = None,
                        run_sentiment: bool = True, use_cache: bool = True) -> dict:
    """
    Main entry point for extraction.
    Executes focused modular extraction pipelines corresponding to standard RHP chapters:
      1. Offer Details & Basic Info
      2. Financial Statements & Key Metrics
      3. Business & Company Overview
      4. Management, Promoters & Legal
      5. Risk Factors & Competitive Strengths
      6. Web Market Sentiment
    """
    global _current_vs, _current_ipo_name
    _current_vs = vectorstore
    _current_ipo_name = ipo_name
    
    os.makedirs(CACHE_DIR, exist_ok=True)
    safe = re.sub(r"[^a-zA-Z0-9_-]", "_", ipo_name)
    cache_path = os.path.join(CACHE_DIR, f"{safe}_profile.json")

    if use_cache and os.path.exists(cache_path):  # R-016b re-extraction passes use_cache=False
        if progress_callback: progress_callback("Loading cached IPO profile…")
        try:
            with open(cache_path) as f:
                data = json.load(f)
                return IPOProfile(data)
        except Exception:
            pass

    llm = get_llm(purpose="extraction", temperature=0)
    
    # ── Pipeline 1: Offer & Basic Info ───────────────────────────────────────
    if progress_callback: progress_callback("Extracting Offer Details & Basic Info (1/5)...")
    offer_data = _extract_offer_and_basic(llm, ipo_name)
    if not isinstance(offer_data, dict):
        offer_data = {}
    nse_fields = fetch_nse_offer(symbol) if symbol else {}
    if not symbol:
        print(f"[{ipo_name}] No NSE symbol given: offer fields from RHP and web only.")
    offer_fields, offer_sources = merge_offer_fields(nse_fields, offer_data.get("basic_info") or {})
    offer_fields, offer_sources = fill_offer_gaps(llm, ipo_name, offer_fields, offer_sources)
    exchange = offer_fields.pop("exchange")
    time.sleep(1.0)
    
    # ── Pipeline 2: Financials & Metrics ─────────────────────────────────────
    if progress_callback: progress_callback("Extracting Restated Financials & KPIs (2/5)...")
    fin_data = _extract_financials_and_metrics(llm, ipo_name)
    time.sleep(1.0)

    # ── Pipeline 3: Business Overview ────────────────────────────────────────
    if progress_callback: progress_callback("Extracting Business Model & Corporate Profile (3/5)...")
    biz_data = _extract_business_overview(llm, ipo_name)
    time.sleep(1.0)

    # ── Pipeline 4: Management & Promoters ───────────────────────────────────
    if progress_callback: progress_callback("Extracting Management, Promoters & Legal (4/5)...")
    mgmt_data = _extract_management_and_promoters(llm, ipo_name)
    time.sleep(1.0)

    # ── Pipeline 5: Risks & Strengths ────────────────────────────────────────
    if progress_callback: progress_callback("Extracting Risk Factors & Strengths (5/5)...")
    risk_json = _extract_risks(llm, ipo_name)
    
    time.sleep(1.0)
    strength_json = _extract_strengths(llm, ipo_name)

    # ── Pipeline 6: Market Sentiment ─────────────────────────────────────────
    # R-016b (D-060): re-extraction skips sentiment and keeps the stored one.
    sentiment_json = format_sentiment_data(analyze_sentiment(ipo_name)) if run_sentiment else {}

    # ── Assemble Final JSON Schema ───────────────────────────────────────────
    final_profile = {
        "meta": {
            "company_name": ipo_name,
            "slug": safe,
            "exchange": exchange,
            "last_updated": datetime.now().isoformat()
        },
        "basic_info": offer_fields,
        "offer_sources": offer_sources,
        "business_overview": biz_data.get("business_overview") or {
            "business_model": None, "competitive_moat": None, "revenue_streams": [], "customer_segments": []
        },
        "financial_summary": fin_data.get("financial_summary") or {
            "yearly_financials": [],
            "key_metrics": { "balance_sheet": [], "return_ratios": [], "valuation_multiples": [], "sector_kpis": [] },
            "ipo_structure": None,
            "pre_ipo_placements": None
        },
        "peer_comparison": fin_data.get("peer_comparison") or [],
        "objects_of_issue": offer_data.get("objects_of_issue") or {
            "total_amount": None, "breakdown": [], "categories": []
        },
        "management": mgmt_data.get("management") or {
            "key_management": [], "promoters": [], "litigations": { "status_summary": None, "details": None }
        },
        "company_overview": biz_data.get("company_overview") or {
            "name": ipo_name, "industry": None, "ipo_status": None,
            "headquarters": { "corporate_office": None, "registered_office": None },
            "incorporation_year": None
        },
        "risk_factors": risk_json if isinstance(risk_json, list) else [],
        "strengths": strength_json if isinstance(strength_json, list) else [],
        "sentiment": sentiment_json
    }

    # Save to disk cache
    try:
        with open(cache_path, "w") as f:
            json.dump(final_profile, f, indent=2)
    except Exception as e:
        print(f"Failed to cache profile: {e}")

    return IPOProfile(final_profile)
