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

@app.route(route="health", methods=["GET"])
def health(req: func.HttpRequest) -> func.HttpResponse:
    """Liveness + cutover flags (Slice 7b); touches no Qdrant, LLM or Supabase."""
    try:
        from retrieval import health_info
    except ImportError:  # tests import api/ as a namespace package
        from api.retrieval import health_info
    info = health_info()
    return func.HttpResponse(json.dumps(info), mimetype="application/json",
                             status_code=200 if info["status"] == "ok" else 500)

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
    from retrieval import get_rag_chain
except ImportError:  # when api/ is imported as a package (tests, scripts)
    from api.retrieval import get_rag_chain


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
