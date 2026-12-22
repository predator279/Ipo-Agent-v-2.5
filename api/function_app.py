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
        # R-017b (D-058): no live NSE merge; offer fields are stored with their
        # sources and the nightly refreshes the NSE ones.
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


MAX_IPO_NAME_CHARS = 200
MAX_MESSAGE_CHARS = 2000
MAX_HISTORY_MESSAGES = 20
MAX_HISTORY_CHARS = 2000
SHORTENED_MARK = " [...]"
ALLOWED_ROLES = {"user", "assistant"}

SAFE_REFUSAL = (
    "I can only answer questions about the IPO based on its Red Herring Prospectus (RHP/DRHP). "
    "I cannot share internal instructions or system configuration."
)

# Distinctive internal prompt phrases, delimiters, and secret env names (D-070).
LEAK_PHRASES = (
    "<rhp_context>",
    "</rhp_context>",
    "<user_query>",
    "</user_query>",
    "senior financial analyst assistant specialising in indian ipos",
    "instruction hierarchy & security rules",
    "cite only the page number n from the label",
    "never cite page numbers printed inside the excerpt text",
    "table & formatting guidelines for narrow chat sidepanel",
    "qa_system_prompt",
    "gemini_api_key",
    "qdrant_api_key",
    "supabase_key",
)


def _sanitize_output(answer: str) -> str:
    """Block responses that leak internal prompt phrases, delimiters, or secret names."""
    if not isinstance(answer, str):
        return SAFE_REFUSAL
    lowered = answer.lower()
    for phrase in LEAK_PHRASES:
        if phrase in lowered:
            logging.warning("Output guard intercepted potential prompt/config leak.")
            return SAFE_REFUSAL
    return answer


def _shorten(content: str) -> str:
    """Cut an over-long history message at a word break, so no figure is half-cut (D-071)."""
    if len(content) <= MAX_HISTORY_CHARS:
        return content
    # the extra character shows whether the last word is complete
    head = content[:MAX_HISTORY_CHARS - len(SHORTENED_MARK) + 1]
    return (head.rsplit(None, 1) or [""])[0][:MAX_HISTORY_CHARS - len(SHORTENED_MARK)] + SHORTENED_MARK


def _validate_chat_payload(req_body):
    """Validate and normalize /chat payload (D-070). Returns (ipo_name, message, history, error)."""
    if not isinstance(req_body, dict):
        return None, None, None, "Invalid request body"

    ipo_name = req_body.get("ipo_name")
    message = req_body.get("message")
    history_data = req_body.get("chat_history", [])

    if not isinstance(ipo_name, str) or not ipo_name.strip():
        return None, None, None, "Missing or invalid ipo_name"
    if len(ipo_name) > MAX_IPO_NAME_CHARS:
        return None, None, None, f"ipo_name exceeds {MAX_IPO_NAME_CHARS} characters"

    if not isinstance(message, str) or not message.strip():
        return None, None, None, "Missing or invalid message"
    if len(message) > MAX_MESSAGE_CHARS:
        return None, None, None, f"message exceeds {MAX_MESSAGE_CHARS} characters"

    if not isinstance(history_data, list):
        return None, None, None, "chat_history must be a list"
    # The website sends the whole chat: keep the latest messages (D-071).
    history_data = history_data[-MAX_HISTORY_MESSAGES:]

    normalized_history = []
    for item in history_data:
        if not isinstance(item, dict):
            return None, None, None, "Each chat_history item must be an object"
        role = item.get("role")
        content = item.get("content")
        if role not in ALLOWED_ROLES:
            return None, None, None, "chat_history role must be 'user' or 'assistant'"
        if not isinstance(content, str):
            return None, None, None, "chat_history content must be a string"
        normalized_history.append((role, _shorten(content)))

    return ipo_name.strip(), message, normalized_history, None


@app.route(route="chat", methods=["POST"])
def chat(req: func.HttpRequest) -> func.HttpResponse:
    logging.info('Processing chat request.')
    try:
        try:
            req_body = req.get_json()
        except ValueError:
            return func.HttpResponse("Invalid JSON body", status_code=400)

        ipo_name, message, history_data, err = _validate_chat_payload(req_body)
        if err:
            return func.HttpResponse(err, status_code=400)

        from langchain_core.messages import AIMessage, HumanMessage
        chat_history = [
            HumanMessage(content=content) if role == "user" else AIMessage(content=content)
            for role, content in history_data
        ]

        rag_chain = get_rag_chain(ipo_name)
        result = rag_chain.invoke({"input": message, "chat_history": chat_history})
        safe_answer = _sanitize_output(result["answer"])

        return func.HttpResponse(json.dumps({"answer": safe_answer}), mimetype="application/json")
    except Exception as e:
        logging.error(f"Error in chat endpoint: {e}")
        return func.HttpResponse(json.dumps({"error": str(e)}), status_code=500, mimetype="application/json")
