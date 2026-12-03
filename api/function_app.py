import azure.functions as func
import logging
import json
import os
os.environ["FASTEMBED_CACHE_PATH"] = "/tmp/fastembed_cache"
from supabase import create_client, Client

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)

def get_supabase() -> Client:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    return create_client(url, key)

@app.route(route="ipos")
def get_ipos(req: func.HttpRequest) -> func.HttpResponse:
    logging.info('Python HTTP trigger function processed a request for IPOs.')
    try:
        sb = get_supabase()
        
        registry_res = sb.table("ipo_cache_registry").select("ipo_name, symbol, status, nse_metadata").execute()
        profiles_res = sb.table("ipo_profiles").select("ipo_name, updated_at").execute()
        
        profiles_dict = {row["ipo_name"]: row.get("updated_at") for row in profiles_res.data}
        
        merged_data = []
        for row in registry_res.data:
            row["updated_at"] = profiles_dict.get(row["ipo_name"])
            merged_data.append(row)
            
        return func.HttpResponse(json.dumps(merged_data), mimetype="application/json")
    except Exception as e:
        logging.error(f"Error fetching IPOs: {e}")
        return func.HttpResponse("Error fetching IPOs", status_code=500)

@app.route(route="ipos/{ipo_name}")
def get_ipo_profile(req: func.HttpRequest) -> func.HttpResponse:
    ipo_name = req.route_params.get('ipo_name')
    logging.info(f'Fetching profile for {ipo_name}')
    try:
        sb = get_supabase()
        
        # Get the profile from the database
        response = sb.table("ipo_profiles").select("profile_json").eq("ipo_name", ipo_name).execute()
        if not response.data:
            return func.HttpResponse("Not Found", status_code=404)
            
        profile_json = response.data[0]['profile_json']
        
        # Sanitize peer_comparison
        raw_peers = profile_json.get("peer_comparison")
        if raw_peers == "NA" or not isinstance(raw_peers, list):
            profile_json["peer_comparison"] = []
        else:
            profile_json["peer_comparison"] = [
                p for p in raw_peers
                if isinstance(p, dict) and p.get("name") and p.get("name") != "NA"
            ]
        registry_res = sb.table("ipo_cache_registry").select("symbol").eq("ipo_name", ipo_name).execute()
        symbol = None
        if registry_res.data and registry_res.data[0].get("symbol"):
            symbol = registry_res.data[0]["symbol"]
            
        if symbol:
            try:
                import sys
                import os
                # Add root folder to sys.path to import ipo_fetcher
                root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
                if root_dir not in sys.path:
                    sys.path.insert(0, root_dir)
                
                from ipo_fetcher import fetch_nse_ipo_detail
                nse_data = fetch_nse_ipo_detail(symbol)
                
                # Merge NSE hard facts if present
                if nse_data and "issueInfo" in nse_data:
                    info = nse_data["issueInfo"]
                    if "basic_info" not in profile_json:
                        profile_json["basic_info"] = {}
                    
                    if info.get("issueSize"):
                        profile_json["basic_info"]["issue_size"] = f"₹{info['issueSize']} Cr"
                    if info.get("priceBand"):
                        profile_json["basic_info"]["price_band"] = info["priceBand"]
                    if info.get("lotSize"):
                        profile_json["basic_info"]["lot_size"] = info["lotSize"]
                    if info.get("faceValue"):
                        profile_json["basic_info"]["face_value"] = f"₹{info['faceValue']}"
            except Exception as e:
                logging.warning(f"Failed to inject live NSE data for {symbol}: {e}")

        return func.HttpResponse(json.dumps(profile_json), mimetype="application/json")
    except Exception as e:
        logging.error(f"Error fetching IPO profile: {e}")
        return func.HttpResponse("Error", status_code=500)


# Retrieval, the embeddings/Qdrant singletons and the QA chain live in the shared
# module so prod chat and the eval harness run identical code (Slice 2b).
try:
    from retrieval import get_rag_chain, _get_embeddings, _get_rss_mb
except ImportError:  # when api/ is imported as a package (tests, scripts)
    from api.retrieval import get_rag_chain, _get_embeddings, _get_rss_mb


@app.route(route="chat", methods=["POST"])
def chat(req: func.HttpRequest) -> func.HttpResponse:
    logging.info('Processing chat request.')
    try:
        req_body = req.get_json()
        ipo_name = req_body.get('ipo_name')
        message = req_body.get('message')
        history_data = req_body.get('chat_history', [])
        
        if not ipo_name or not message:
            return func.HttpResponse("Missing ipo_name or message", status_code=400)
            
        from langchain_core.messages import AIMessage, HumanMessage
        chat_history = []
        for h in history_data:
            if h.get('role') == 'user':
                chat_history.append(HumanMessage(content=h.get('content')))
            else:
                chat_history.append(AIMessage(content=h.get('content')))
                
        rag_chain = get_rag_chain(ipo_name)
        result = rag_chain.invoke({"input": message, "chat_history": chat_history})
        
        return func.HttpResponse(json.dumps({"answer": result["answer"]}), mimetype="application/json")
    except Exception as e:
        logging.error(f"Error in chat endpoint: {e}")
        return func.HttpResponse(json.dumps({"error": str(e)}), status_code=500, mimetype="application/json")


# TEMPORARY DIAGNOSTIC ENDPOINTS (delete after capacity measurement)
@app.route(route="diag", auth_level=func.AuthLevel.FUNCTION)
def diag(req: func.HttpRequest) -> func.HttpResponse:
    import os, json, shutil, time, psutil, sys
    p = psutil.Process()
    du = shutil.disk_usage("/tmp")
    cg = None
    for f in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        if os.path.exists(f):
            cg = open(f).read().strip()
    tmp_cache = 0
    for root, _, files in os.walk("/tmp"):
        for fn in files:
            try:
                tmp_cache += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    data = {
        "rss_mb": round(p.memory_info().rss / 1e6),
        "vms_mb": round(p.memory_info().vms / 1e6),
        "cgroup_limit_bytes": cg,
        "tmp_total_mb": round(du.total / 1e6),
        "tmp_free_mb": round(du.free / 1e6),
        "tmp_used_by_files_mb": round(tmp_cache / 1e6),
        "process_uptime_s": round(time.time() - p.create_time()),
        "cpu_count": os.cpu_count(),
        "python": sys.version.split()[0],
    }
    return func.HttpResponse(json.dumps(data), mimetype="application/json")


@app.route(route="bench", auth_level=func.AuthLevel.FUNCTION)
def bench(req: func.HttpRequest) -> func.HttpResponse:
    import os, json, shutil, time, psutil
    try:
        import resource
    except ImportError:
        resource = None

    fastembed_cache = os.environ.get("FASTEMBED_CACHE_PATH", "/tmp/fastembed_cache")
    flashrank_cache = "/tmp/flashrank_cache"
    os.makedirs(fastembed_cache, exist_ok=True)
    os.makedirs(flashrank_cache, exist_ok=True)

    def _dir_size_mb(path: str) -> float:
        total = 0
        for root, _, files in os.walk(path):
            for fn in files:
                try:
                    total += os.path.getsize(os.path.join(root, fn))
                except OSError:
                    pass
        return round(total / 1e6, 2)

    stages = {}
    rss_start = _get_rss_mb()
    fe_before_mb = _dir_size_mb(fastembed_cache)
    fr_before_mb = _dir_size_mb(flashrank_cache)

    # 1. Dense embedder (reuse singleton)
    t0 = time.perf_counter()
    emb = _get_embeddings()
    t1 = time.perf_counter()
    _ = emb.embed_query("What is the FY24 profit after tax?")
    t2 = time.perf_counter()
    stages["dense_embedder"] = {
        "load_s": round(t1 - t0, 3),
        "dummy_infer_s": round(t2 - t1, 3),
        "rss_after_mb": _get_rss_mb(),
    }

    # 2. Sparse BM25 model
    from fastembed import SparseTextEmbedding
    t0 = time.perf_counter()
    sparse_model = SparseTextEmbedding(model_name="Qdrant/bm25", cache_dir=fastembed_cache)
    t1 = time.perf_counter()
    _ = list(sparse_model.embed(["What is the FY24 profit after tax?"]))
    t2 = time.perf_counter()
    stages["sparse_bm25"] = {
        "load_s": round(t1 - t0, 3),
        "dummy_infer_s": round(t2 - t1, 3),
        "rss_after_mb": _get_rss_mb(),
    }

    # 3. FlashRank rankers (TinyBERT then MiniLM-L-12-v2)
    from flashrank import Ranker, RerankRequest
    passages = [
        {"id": i, "text": f"[TABLE — page {100 + i}] Restated profit after tax FY24 was Rs {100 + i} Cr."}
        for i in range(30)
    ]
    for model_name in ("ms-marco-TinyBERT-L-2-v2", "ms-marco-MiniLM-L-12-v2"):
        t0 = time.perf_counter()
        ranker = Ranker(model_name=model_name, cache_dir=flashrank_cache)
        t1 = time.perf_counter()
        _ = ranker.rerank(RerankRequest(query="FY24 profit after tax", passages=passages))
        t2 = time.perf_counter()
        stages[f"flashrank_{model_name}"] = {
            "load_s": round(t1 - t0, 3),
            "rerank_30_s": round(t2 - t1, 3),
            "rss_after_mb": _get_rss_mb(),
        }

    du = shutil.disk_usage("/tmp")
    peak_rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1) if resource else None

    result = {
        "rss_start_mb": rss_start,
        "rss_end_mb": _get_rss_mb(),
        "peak_rss_ru_maxrss_mb": peak_rss_mb,
        "stages": stages,
        "cache_paths": {
            "fastembed_cache": fastembed_cache,
            "fastembed_before_mb": fe_before_mb,
            "fastembed_after_mb": _dir_size_mb(fastembed_cache),
            "flashrank_cache": flashrank_cache,
            "flashrank_before_mb": fr_before_mb,
            "flashrank_after_mb": _dir_size_mb(flashrank_cache),
        },
        "downloaded_at_runtime": (
            _dir_size_mb(fastembed_cache) > fe_before_mb
            or _dir_size_mb(flashrank_cache) > fr_before_mb
        ),
        "tmp_free_mb": round(du.free / 1e6, 1),
        "tmp_total_mb": round(du.total / 1e6, 1),
    }
    return func.HttpResponse(json.dumps(result), mimetype="application/json")
