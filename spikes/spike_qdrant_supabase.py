"""
Spike 2: Read-only checks against Qdrant, Supabase, local profile caches, and extraction timing.
Tests H2, H3, H5, H6, H7, H8, H9.
NEVER writes to Qdrant or Supabase. NEVER prints secrets.
"""
import os
import sys
import json
import glob
import time
import pickle
import toml
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# Load secrets silently
secrets_path = os.path.join(ROOT, ".streamlit", "secrets.toml")
if os.path.exists(secrets_path):
    with open(secrets_path, "r", encoding="utf-8") as f:
        for k, v in toml.load(f).items():
            os.environ[k] = str(v)

from qdrant_client import QdrantClient
from supabase import create_client
from langchain_qdrant import QdrantVectorStore
from langchain_community.embeddings.fastembed import FastEmbedEmbeddings


def _safe_name(ipo_name: str) -> str:
    return "".join(c for c in ipo_name if c.isalnum() or c in " -_").rstrip()


def main():
    qdrant_url = os.environ.get("QDRANT_URL", "")
    qdrant_key = os.environ.get("QDRANT_API_KEY", "")
    sb_url = os.environ.get("SUPABASE_URL", "")
    sb_key = os.environ.get("SUPABASE_KEY", "")

    print("=== ENV CHECK (presence only) ===")
    print(f"QDRANT={bool(qdrant_url and qdrant_key)}, SUPABASE={bool(sb_url and sb_key)}, "
          f"GROQ={bool(os.environ.get('GROQ_API_KEY'))}, GEMINI={bool(os.environ.get('GEMINI_API_KEY'))}, "
          f"MISTRAL={bool(os.environ.get('MISTRAL_API_KEY'))}")

    qc = QdrantClient(url=qdrant_url, api_key=qdrant_key, timeout=30)
    sb = create_client(sb_url, sb_key)

    # ── H5 & H6: Qdrant collections vs Supabase registry vs local pkl ────────
    print("\n=== H5 & H6: QDRANT COLLECTIONS VS SUPABASE REGISTRY ===")
    cols = [c.name for c in qc.get_collections().collections]
    print(f"Total Qdrant collections: {len(cols)}")
    col_counts = {}
    for c in sorted(cols):
        info = qc.get_collection(c)
        col_counts[c] = info.points_count
        pkl_path = os.path.join(ROOT, "parsed_chunks_cache", f"{c}.pkl")
        pkl_len = None
        if os.path.exists(pkl_path):
            with open(pkl_path, "rb") as f:
                pkl_len = len(pickle.load(f))
        print(f"  Qdrant '{c}': points={info.points_count}, local_pkl_chunks={pkl_len}")

    reg_rows = sb.table("ipo_cache_registry").select("ipo_name, status, protected, qdrant_collection").execute().data or []
    print(f"\nSupabase ipo_cache_registry rows: {len(reg_rows)}")
    for r in reg_rows:
        name = r["ipo_name"]
        sname = _safe_name(name)
        qcol = r.get("qdrant_collection")
        in_q = sname in col_counts or (qcol in col_counts if qcol else False)
        print(f"  [{r.get('status')}] ipo_name='{name}' | safe='{sname}' | db_qcol='{qcol}' | in_qdrant={in_q} "
              f"(pts={col_counts.get(sname) or col_counts.get(qcol)})")

    # ── H3: Supabase ipo_profiles & local cache empty financials check ───────
    print("\n=== H3: SUPABASE PROFILES & LOCAL CACHE FINANCIALS CHECK ===")
    prof_rows = sb.table("ipo_profiles").select("*").execute().data or []
    print(f"Supabase ipo_profiles rows: {len(prof_rows)}")
    for r in prof_rows:
        name = r.get("ipo_name")
        pdata = r.get("profile_json") or r.get("profile") or r.get("data") or r.get("profile_data") or {}
        if isinstance(pdata, str):
            pdata = json.loads(pdata)
        fin = pdata.get("financial_summary") or {}
        yf = fin.get("yearly_financials") or []
        km = fin.get("key_metrics") or {}
        bs = km.get("balance_sheet") or []
        print(f"  [SB Profile] '{name}': yearly_financials={len(yf)}, balance_sheet={len(bs)}")

    local_profs = sorted(glob.glob(os.path.join(ROOT, "ipo_analysis_cache", "*_profile.json")))
    empty_local = []
    for p in local_profs:
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            yf = (d.get("financial_summary") or {}).get("yearly_financials") or []
            if len(yf) == 0:
                empty_local.append(os.path.basename(p))
        except Exception:
            empty_local.append(os.path.basename(p) + " (ERR)")
    print(f"Local ipo_analysis_cache profiles: {len(local_profs)}, empty yearly_financials: {len(empty_local)}")
    if empty_local:
        print(f"  Sample empty local profiles: {empty_local[:10]}")

    # ── H2 & H9: Retrieval test on existing Qdrant collections ───────────────
    print("\n=== H2 & H9: QDRANT RETRIEVAL SANITY & MMR TEST ===")
    embeddings = FastEmbedEmbeddings(model_name="BAAI/bge-small-en-v1.5")
    test_cols = [c for c in cols if col_counts.get(c, 0) > 0][:5]
    query = "What is the Revenue from Operations and Profit After Tax PAT for the last 3 financial years?"

    for c in test_cols:
        vs = QdrantVectorStore(client=qc, collection_name=c, embedding=embeddings)
        docs = vs.max_marginal_relevance_search(query, k=8, fetch_k=24, lambda_mult=0.6)
        tables = sum(1 for d in docs if d.metadata.get("type") == "table")
        fin_hits = sum(
            1 for d in docs
            if any(w in d.page_content.lower() for w in ["revenue from operations", "profit for the", "profit after tax", "restated"])
        )
        print(f"  Collection '{c}' (pts={col_counts[c]}): MMR k=8 returned {len(docs)} docs, "
              f"tables={tables}, fin_keyword_hits={fin_hits}")
        if docs:
            print(f"    Top-1 page={docs[0].metadata.get('page')} type={docs[0].metadata.get('type')}: "
                  f"{docs[0].page_content[:140].replace(chr(10), ' ')!r}")

    # ── H8: Trace extraction timing on A J Packaging Limited (read-only) ─────
    aj_name = "A J Packaging Limited"
    if aj_name in col_counts:
        print(f"\n=== H8: TRACE EXTRACTION STEPS ON '{aj_name}' (TIMEOUT 25s/step) ===")
        vs_aj = QdrantVectorStore(client=qc, collection_name=aj_name, embedding=embeddings)
        from agents.tools import get_llm
        from ipo_extractor import (
            _extract_offer_and_basic,
            _extract_financials_and_metrics,
            _extract_business_overview,
            _extract_management_and_promoters,
        )
        import ipo_extractor
        ipo_extractor._current_vs = vs_aj
        ipo_extractor._current_ipo_name = aj_name
        llm = get_llm(purpose="extraction", temperature=0)
        print(f"  LLM initialized: {type(llm).__name__}")

        for label, fn in [
            ("offer_and_basic", _extract_offer_and_basic),
            ("financials_and_metrics", _extract_financials_and_metrics),
            ("business_overview", _extract_business_overview),
            ("management_and_promoters", _extract_management_and_promoters),
        ]:
            t0 = time.time()
            with ThreadPoolExecutor(max_workers=1) as ex:
                fut = ex.submit(fn, llm, aj_name)
                try:
                    res = fut.result(timeout=25)
                    dt = time.time() - t0
                    keys = list(res.keys()) if isinstance(res, dict) else type(res).__name__
                    print(f"  [{label}] OK in {dt:.2f}s -> keys={keys}")
                    if label == "financials_and_metrics":
                        yf = (res.get("financial_summary") or {}).get("yearly_financials") or []
                        print(f"    yearly_financials count={len(yf)}")
                except FuturesTimeout:
                    print(f"  [{label}] TIMEOUT after 25s!")
                except Exception as e:
                    print(f"  [{label}] ERROR in {time.time()-t0:.2f}s: {e}")


if __name__ == "__main__":
    main()
