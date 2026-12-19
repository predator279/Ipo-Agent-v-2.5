import sys
import os
import toml
import json
import re
import shutil
from pathlib import Path

if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

def _load_secrets():
    try:
        # Load from streamlit secrets if available
        secrets_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".streamlit", "secrets.toml")
        if os.path.exists(secrets_path):
            with open(secrets_path, "r") as f:
                secrets = toml.load(f)
                for k, v in secrets.items():
                    os.environ[k] = str(v)
            print("Loaded API keys from secrets.toml")
    except Exception as e:
        print(f"Could not load secrets.toml: {e}")

_load_secrets()

# Slice 7b-3 (D-008): the API reads v2_ hybrid collections, so new IPOs are indexed
# there too. Set before chatbot_agent is imported (it reads the prefix at import);
# an explicit environment value still wins.
os.environ.setdefault("COLLECTION_PREFIX", "v2_")
os.environ.setdefault("INDEX_MODE", "hybrid")

# Adjust path to import root modules
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ipo_fetcher import fetch_all_ipo_data_separated
from supabase_client import get_supabase, register_ipo_cached, save_profile
from chatbot_agent import process_and_store_document
from rhp_agent import analyze_rhp
import nse_offer
import time
import pandas as pd


def refresh_offer_from_nse(ipo_name, symbol, nse_status, row, profile):
    """R-017b (D-057): NSE-only refresh of a stored profile's offer fields.
    No LLM, no re-indexing; RHP and web fields are kept. For a Past IPO the
    past-issues row already in hand gives the listing date and issue price."""
    past = nse_offer.past_row_from_list_row(dict(row)) if nse_status == "Past" else None
    nse = nse_offer.fetch_nse_offer(symbol, fetch_past_row=lambda s: past)
    changed = nse_offer.refresh_profile_nse(profile, nse)
    print(f"[{ipo_name}] NSE offer refresh: {', '.join(changed) if changed else 'no change'}")
    return changed

def run_nightly():
    print("Starting Nightly Pre-cacher...")
    os.environ["STRICT_QDRANT"] = "true"
    sb = get_supabase()
    if not sb:
        print("ERROR: Supabase not configured. Cannot run nightly cache.")
        sys.exit(1)
        
    # Bulk load registry to avoid 500+ individual DB lookups
    print("Pre-loading IPO cache registry...")
    res = sb.table("ipo_cache_registry").select("ipo_name").execute()
    cached_ipo_names = {r["ipo_name"] for r in res.data} if res.data else set()

        
    ipo_dict = fetch_all_ipo_data_separated()
    if not ipo_dict:
        print("No data fetched from NSE. Exiting.")
        return

    # Process ALL IPOs from NSE
    for nse_status in ["Upcoming", "Current", "Past"]:
        df = ipo_dict.get(nse_status)
        if df is None or df.empty:
            continue
            
        print(f"--- Processing {nse_status} IPOs ---")
        for _, row in df.iterrows():
            ipo_name = row.get("_UI_Company_Name") or row.get("Company Name", "Unknown")
            symbol = row.get("_UI_Symbol") or row.get("Symbol", "")
            
            # Fast local check for Past IPOs before hitting DB
            if nse_status == "Past" and ipo_name not in cached_ipo_names:
                # We don't even need to query Supabase
                continue

            try:
                res = sb.table("ipo_cache_registry").select("*").eq("ipo_name", ipo_name).execute()
                if res.data:
                    cached_record = res.data[0]
                    db_status = cached_record.get("status")
                    protected = cached_record.get("protected", False)
                    q_col = cached_record.get("qdrant_collection", "")
                    db_meta = cached_record.get("nse_metadata")
                    
                    if db_status == "Past" and nse_status in ["Current", "Upcoming"]:
                        print(f"[{ipo_name}] ANOMALY: DB says Past, but NSE says {nse_status}. Skipping auto-reopen.")
                        continue

                    # IPO has transitioned from active → Past: unprotect so eviction can clean it up
                    if db_status in ["Current", "Upcoming"] and nse_status == "Past":
                        print(f"[{ipo_name}] Transitioned to Past. Unprotecting for eviction eligibility.")
                        nse_meta = row.fillna("").to_dict()
                        register_ipo_cached(ipo_name, symbol, "Past", protected=False, qdrant_collection=q_col, nse_metadata=nse_meta)
                        try:
                            from supabase_client import get_cached_profile
                            profile = get_cached_profile(ipo_name)
                            if profile and refresh_offer_from_nse(ipo_name, symbol, "Past", nse_meta, profile):
                                save_profile(ipo_name, symbol, profile)
                        except Exception as e:
                            print(f"[{ipo_name}] Failed NSE refresh on move to Past: {e}")
                        continue

                    if db_status == "Past" and nse_status == "Past":
                        if not db_meta:
                            print(f"[{ipo_name}] Backfilling missing nse_metadata for Past IPO.")
                            nse_meta = row.fillna("").to_dict()
                            register_ipo_cached(ipo_name, symbol, nse_status, protected=protected, qdrant_collection=q_col, nse_metadata=nse_meta)
                        else:
                            print(f"[{ipo_name}] Already finalized (Past). Skipping entirely.")
                        continue
                    
                    # Always update registry for Current/Upcoming to catch status changes OR live metric updates
                    print(f"[{ipo_name}] Syncing latest NSE metadata to registry...")
                    nse_meta = row.fillna("").to_dict()
                    register_ipo_cached(ipo_name, symbol, nse_status, protected=protected, qdrant_collection=q_col, nse_metadata=nse_meta)
                        
                    if nse_status in ["Current", "Upcoming"]:
                        print(f"[{ipo_name}] Refreshing sentiment analysis for active IPO...")
                        try:
                            from sentiment_agent import analyze_sentiment
                            from supabase_client import get_cached_profile
                            from ipo_extractor import format_sentiment_data
                            new_sentiment_raw = analyze_sentiment(ipo_name)
                            new_sentiment_formatted = format_sentiment_data(new_sentiment_raw)
                            profile = get_cached_profile(ipo_name)
                            if profile:
                                profile["sentiment"] = new_sentiment_formatted
                                refresh_offer_from_nse(ipo_name, symbol, nse_status, nse_meta, profile)
                                save_profile(ipo_name, symbol, profile)
                                print(f"[{ipo_name}] Sentiment and metrics refreshed successfully.")
                        except Exception as e:
                            print(f"[{ipo_name}] Failed to refresh sentiment: {e}")
                            
                    continue
            except Exception as e:
                print(f"Error checking registry for {ipo_name}: {e}")
                continue
                
            if nse_status == "Past":
                continue
                
            print(f"[{ipo_name}] Not found in cache. Starting full load processing...")
            
            # 1. Download RHP and Embed into Qdrant Cloud
            vectorstore = None
            try:
                print(f"[{ipo_name}] Embedding into Qdrant...")
                vectorstore = process_and_store_document(ipo_name, symbol=symbol)
            except Exception as e:
                print(f"[{ipo_name}] Failed to embed document: {e}")
                
            if not vectorstore:
                print(f"[{ipo_name}] Embedding failed or returned None. Skipping Supabase caching so it can be retried later.")
                continue
                
            # 2. Extract Document Profile
            try:
                print(f"[{ipo_name}] Extracting Document Profile...")
                from ipo_extractor import extract_ipo_profile
                profile_dict = extract_ipo_profile(vectorstore, ipo_name, symbol=symbol)
            except Exception as e:
                print(f"[{ipo_name}] Failed to analyze RHP: {e}")
                profile_dict = None
                
            # Sentiment already runs inside extract_ipo_profile (pipeline 6); a second run
            # here cost 1 Groq + 3 Tavily calls per new IPO.

            # 3. Save to Supabase
            if profile_dict:
                save_profile(ipo_name, symbol, profile_dict)
                nse_meta = row.fillna("").to_dict()
                register_ipo_cached(ipo_name, symbol, nse_status, protected=False, nse_metadata=nse_meta)
                print(f"[{ipo_name}] Processing and caching successful.")
            else:
                print(f"[{ipo_name}] Extraction failed, did not save to Supabase.")
                
            # Rate limit the LLM calls slightly to be safe
            time.sleep(2)
            
    print("Running eviction check for Past IPOs...")
    evict_old_ipos(sb, limit=10)
    gap_report(sb)
    print("Nightly Pre-cacher completed successfully.")

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def gap_report(sb):
    """R-020a (D-065): print and save the profile gap report. Report only: a
    failure here never fails the nightly."""
    try:
        from eval.profile_gaps import run_report
        run_report(sb)
    except Exception as e:
        print(f"Profile gap report skipped: {e}")


def _golden_ipos():
    """Symbols and names of the golden-set IPOs, whose local files the eval needs (D-066)."""
    try:
        items = json.loads((PROJECT_ROOT / "eval" / "golden_set.json").read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  Could not read golden set ({e}); keeping all local files.")
        return None
    return {i.get("symbol") for i in items} | {i.get("ipo_name") for i in items}


def remove_local_files(ipo_name, symbol):
    """D-066: remove an evicted past IPO's local files (RHP folder, parsed-chunks pkl,
    local profile JSON) so local matches the cloud. Golden-set IPOs keep theirs."""
    symbol = (symbol or "").strip()
    golden = _golden_ipos()
    if golden is None or symbol in golden or ipo_name in golden:
        print(f"  Kept local files of {ipo_name} (golden set).")
        return
    prefix = os.environ.get("COLLECTION_PREFIX", "v2_").rstrip("_")
    safe_pkl = "".join(c for c in ipo_name if c.isalnum() or c in " -_").rstrip()   # chatbot_agent._safe_name
    safe_profile = re.sub(r"[^a-zA-Z0-9_-]", "_", ipo_name)                         # ipo_extractor cache name
    targets = [PROJECT_ROOT / f"parsed_chunks_cache_{prefix}" / f"{safe_pkl}.pkl",
               PROJECT_ROOT / "ipo_analysis_cache" / f"{safe_profile}_profile.json"]
    if symbol:
        targets.insert(0, PROJECT_ROOT / "IPO_Documents" / f"RHP_{symbol}")
    for path in targets:
        try:
            if path.is_dir():
                shutil.rmtree(path)
            elif path.is_file():
                path.unlink()
            else:
                continue
            print(f"  Deleted local: {path.relative_to(PROJECT_ROOT)}")
        except Exception as e:
            print(f"  Could not delete {path}: {e}")


def evict_old_ipos(sb, limit=10):
    try:
        res = sb.table("ipo_cache_registry").select("*").execute()
        if not res.data:
            return
            
        past_ipos = [r for r in res.data if r.get("status") == "Past" and not r.get("protected")]
        if len(past_ipos) <= limit:
            return
            
        print(f"Past IPO count ({len(past_ipos)}) exceeds limit ({limit}). Evicting oldest ones...")
        # Sort by updated_at ascending (oldest first)
        past_ipos.sort(key=lambda x: x.get("updated_at") or "")
        
        num_to_delete = len(past_ipos) - limit
        to_delete = past_ipos[:num_to_delete]
        
        if not to_delete:
            print("No unprotected Past IPOs available to evict.")
            return
            
        from qdrant_client import QdrantClient
        qdrant_url = os.environ.get("QDRANT_URL")
        qdrant_api_key = os.environ.get("QDRANT_API_KEY")
        client = QdrantClient(url=qdrant_url, api_key=qdrant_api_key) if qdrant_url and qdrant_api_key else None
            
        for ipo in to_delete:
            name = ipo["ipo_name"]
            col = ipo.get("qdrant_collection")
            print(f"Evicting [{name}]...")
            if client:
                from chatbot_agent import collection_candidates
                # Every plausible name: DB column, legacy safe_name, v2_ (Slice 7b), old formats
                candidates = collection_candidates(name, registry_col=col)
                for c in candidates:
                    try:
                        client.delete_collection(c)
                        print(f"  Deleted Qdrant collection: {c}")
                    except Exception:
                        pass
            sb.table("ipo_profiles").delete().eq("ipo_name", name).execute()
            sb.table("ipo_cache_registry").delete().eq("ipo_name", name).execute()
            remove_local_files(name, ipo.get("symbol"))
            print(f"  Successfully evicted {name}.")
    except Exception as e:
        print(f"Error during LRU eviction: {e}")

if __name__ == "__main__":
    run_nightly()
