# # agents/tools.py
# """
# Shared utilities for the IPO analysis agents:
#  - LangChain @tool wrappers for cross-agent use
#  - LLM factory for dynamic model switching (Groq, OpenRouter, HuggingFace)
#  - Simple invoke_model() helper
#  - check_models() sanity checker
# """
#
# import os
# import logging
# from typing import List, Dict, Any, Optional
#
# # Only import other agents **after** get_llm and invoke_model definitions
#
#
# # --- LangChain tool decorator ---
# from langchain.tools import tool
#
# # --- Agent logic imports ---
# from .ipo_details_agent import fetch_ipo_details
# from .sentiment_agent import analyze_sentiment as analyze_sentiment_logic
# from .rhp_agent import analyze_rhp as analyze_rhp_logic
# from .peer_agent import analyze_peers as analyze_peers_logic
#
# # --- Optional LLM providers ---
# try:
#     from langchain_groq import ChatGroq
# except Exception:
#     ChatGroq = None
# try:
#     from langchain_openai import ChatOpenAI
# except Exception:
#     ChatOpenAI = None
# try:
#     # from langchain_hub import HuggingFaceHub
#     from langchain_community.llms import HuggingFaceHub
# except Exception:
#     HuggingFaceHub = None
#
#
# # =============================================================================
# # 💬 LLM FACTORY
# # =============================================================================
# def get_llm(
#     model_name: Optional[str] = None,
#     provider: Optional[str] = None,
#     temperature: float = 0.25,
#     **kwargs,
# ):
#     """
#     Returns a LangChain-compatible chat LLM based on environment variables.
#     Supported providers: groq | openrouter | hf (huggingface)
#     Env vars:
#       LLM_PROVIDER, LLM_MODEL, LLM_TEMPERATURE
#       GROQ_API_KEY / OPENROUTER_API_KEY / HUGGINGFACEHUB_API_TOKEN
#     """
#     provider = (provider or os.getenv("LLM_PROVIDER", "groq")).lower()
#     model_name = model_name or os.getenv("LLM_MODEL", "llama-3.3-70b")
#     temperature = float(os.getenv("LLM_TEMPERATURE", temperature))
#     logging.info(f"[tools.get_llm] provider={provider}, model={model_name}")
#
#     if provider in ("groq", "groq.ai"):
#         if ChatGroq is None:
#             raise RuntimeError("langchain-groq not installed (pip install langchain-groq)")
#         api_key = os.getenv("GROQ_API_KEY")
#         if not api_key:
#             raise RuntimeError("Missing GROQ_API_KEY in environment")
#         return ChatGroq(model=model_name, api_key=api_key, temperature=temperature, **kwargs)
#
#     if provider in ("openrouter", "or"):
#         if ChatOpenAI is None:
#             raise RuntimeError("langchain-openai not installed (pip install langchain-openai)")
#         os.environ.setdefault("OPENAI_API_BASE", "https://openrouter.ai/api/v1")
#         api_key = os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENAI_API_KEY")
#         if not api_key:
#             raise RuntimeError("Missing OPENROUTER_API_KEY or OPENAI_API_KEY")
#         return ChatOpenAI(model=model_name, temperature=temperature, openai_api_key=api_key, **kwargs)
#
#     if provider in ("hf", "huggingface", "huggingfacehub"):
#         if HuggingFaceHub is None:
#             raise RuntimeError("langchain-hub not installed (pip install langchain-hub)")
#         token = os.getenv("HUGGINGFACEHUB_API_TOKEN")
#         if not token:
#             raise RuntimeError("Missing HUGGINGFACEHUB_API_TOKEN")
#         return HuggingFaceHub(repo_id=model_name, huggingfacehub_api_token=token, temperature=temperature, **kwargs)
#
#     raise RuntimeError(f"Unknown LLM provider: {provider}")
#
#
# def check_models() -> Dict[str, bool]:
#     """Returns a dict showing which libraries and keys are available."""
#     return {
#         "langchain_groq": ChatGroq is not None,
#         "langchain_openai": ChatOpenAI is not None,
#         "langchain_hub": HuggingFaceHub is not None,
#         "GROQ_API_KEY": bool(os.getenv("GROQ_API_KEY")),
#         "OPENROUTER_API_KEY": bool(os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENAI_API_KEY")),
#         "HUGGINGFACEHUB_API_TOKEN": bool(os.getenv("HUGGINGFACEHUB_API_TOKEN")),
#     }
#
#
# def invoke_model(llm, prompt_chain, **invoke_kwargs) -> str:
#     """
#     Unified way to call any LLM/chain. Works with prompt | llm pipelines.
#     """
#     try:
#         if hasattr(prompt_chain, "invoke"):
#             res = prompt_chain.invoke(invoke_kwargs)
#             if hasattr(res, "content"):
#                 return res.content
#             return str(res)
#         if hasattr(llm, "predict"):
#             return llm.predict(prompt_chain)
#         if hasattr(llm, "generate"):
#             gen = llm.generate([prompt_chain])
#             return gen.generations[0][0].text
#         return str(prompt_chain)
#     except Exception as e:
#         raise RuntimeError(f"invoke_model() failed: {e}")
#
#
# # =============================================================================
# # 🔧 LangChain @tools wrappers (your original content)
# # =============================================================================
#
# @tool
# def get_ipo_details_tool(ipo_name: str) -> dict:
#     """Fetches key IPO details such as GMP, price band, lot size, and dates."""
#     return fetch_ipo_details(ipo_name)
#
#
# @tool
# def analyze_sentiment_tool(ipo_names: List[str]) -> dict:
#     """Analyzes market sentiment for one or more IPOs."""
#     results = {}
#     for name in ipo_names:
#         results[name] = analyze_sentiment_logic(name)
#     return results
#
#
# @tool
# def query_rhp_tool(ipo_name: str) -> dict:
#     """Performs a deep analysis of the official Red Herring Prospectus (RHP)."""
#     return analyze_rhp_logic(ipo_name)
#
#
# @tool
# def compare_peers_tool(ipo_name: str, peer_names: List[str] = None) -> dict:
#     """Compares an IPO against peer companies."""
#     peers_to_analyze = peer_names or []
#     if not peers_to_analyze:
#         if "groww" in ipo_name.lower():
#             peers_to_analyze = ["ZEE Entertainment Enterprises"]
#         elif "tata" in ipo_name.lower():
#             peers_to_analyze = ["Bajaj Finance"]
#     if not peers_to_analyze:
#         return {"status": f"Could not automatically determine peers for {ipo_name}."}
#     return analyze_peers_logic(peers_to_analyze)
#

# agents/tools.py
"""
Shared LLM utilities for the IPO Analyzer agents.
Keys come from environment only — never from user input.
This file should NOT import any other agent modules (to avoid circular imports).

MODEL SELECTION — change GEMINI_MODEL / GROQ_MODEL at the bottom of the
import block to migrate all callers at once.
"""

import os
import logging
from typing import Any, Dict, Optional

# --- Optional LLM providers ---
try:
    from langchain_google_genai import ChatGoogleGenerativeAI
except Exception:
    ChatGoogleGenerativeAI = None

try:
    from langchain_groq import ChatGroq
except Exception:
    ChatGroq = None

try:
    from langchain_openai import ChatOpenAI
except Exception:
    ChatOpenAI = None

try:
    from langchain_community.llms import HuggingFaceHub
except Exception:
    HuggingFaceHub = None


# ── Model config ───────────────────────────────────────────────────────────────────
# Gemini Models:
# gemini-3.1-flash-lite has 15 RPM / 250k TPM / 500 RPD. Ideal for chatbot and fallback extraction.
# D-053: extraction 3.5-flash-lite -> 3.1 fallback; chatbot 3.1-flash-lite -> 3.5 fallback; nothing else.
GEMINI_EXTRACTION_MODEL  = "gemini-3.5-flash-lite"
GEMINI_CHAT_MODEL        = "gemini-3.1-flash-lite"

# Groq Model:
# openai/gpt-oss-120b is recommended for sentiment analysis on Groq.
GROQ_SENTIMENT_MODEL     = "openai/gpt-oss-120b"

# Mistral Models:
# mistral-small-latest is highly responsive (~2.1s) and has high free-tier rate limits.
MISTRAL_EXTRACTION_MODEL = "mistral-small-latest"
MISTRAL_CHAT_MODEL       = "mistral-small-latest"

# Legacy/General constants (backwards compatibility)
GEMINI_MODEL = "gemini-3.1-flash-lite"
GROQ_MODEL   = "openai/gpt-oss-120b"
# ─────────────────────────────────────────────────────────────────────────────


def classify_llm_error(exc: Exception) -> str:
    """
    Parses exception messages to return a user-friendly error classification.
    """
    msg = str(exc).lower()
    if "429" in msg or "resource_exhausted" in msg or "rate_limit" in msg or "rate limit" in msg:
        if "daily" in msg or "per day" in msg or "rpd" in msg:
            return "RATE_LIMIT_DAILY"
        return "RATE_LIMIT_RPM"
    if "401" in msg or "auth" in msg or "invalid api key" in msg or "api key not valid" in msg:
        return "AUTH_ERROR"
    if "404" in msg or "not_found" in msg or "model not found" in msg or "no longer available" in msg:
        return "MODEL_NOT_FOUND"
    if "timeout" in msg or "deadline" in msg:
        return "TIMEOUT"
    return "API_ERROR"


def extract_llm_content(result) -> str:
    """
    Normalise an LLM response to a plain string regardless of provider/format.
    """
    content = getattr(result, "content", None)
    if content is None:
        return str(result)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(block.get("text", ""))
            else:
                parts.append(str(block))
        return " ".join(p for p in parts if p).strip()
    return str(content)


def _validate_gemini_key(key: str) -> str:
    """
    Validates Gemini API key format.
    """
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. "
            "Get a free key at https://aistudio.google.com/apikey"
        )
    key_lower = key.lower()
    if "your_" in key_lower or "placeholder" in key_lower or len(key) < 20:
        raise RuntimeError(
            "GEMINI_API_KEY looks like a placeholder. "
            "Get a real key at https://aistudio.google.com/apikey"
        )
    if key.startswith("ya29."):
        raise RuntimeError(
            "GEMINI_API_KEY is a short-lived OAuth token (ya29.), not an API key. "
            "Get a persistent API key at https://aistudio.google.com/apikey"
        )
    return key


def get_llm(
    model_name: Optional[str] = None,
    provider: Optional[str] = None,
    temperature: float = 0.25,
    purpose: Optional[str] = None,
    **kwargs,
):
    """
    LLM factory with dynamic routing based on purpose and key availability.
    
    Workload Splits:
      - extraction: gemini-3.5-flash-lite -> gemini-3.1-flash-lite only (D-053)
      - chat:       gemini-3.1-flash-lite -> gemini-3.5-flash-lite only (D-053)
      - sentiment:  Groq gpt-oss-120b (primary) -> Gemini Flash-Lite
    """
    # ── Check keys ───────────────────────────────────────────────────────────
    gemini_key  = os.getenv("GEMINI_API_KEY", "")
    groq_key    = os.getenv("GROQ_API_KEY", "")
    mistral_key = os.getenv("MISTRAL_API_KEY", "")

    # ── Resolve Provider Explicit Requests ───────────────────────────────────
    model_lower         = (model_name or "").lower()
    is_gemini_explicit  = "gemini" in model_lower
    is_groq_implicit    = "llama" in model_lower or "qwen" in model_lower or "gpt-oss" in model_lower
    is_groq_explicit    = provider == "groq"
    is_mistral_explicit = provider == "mistral" or "mistral" in model_lower

    # ── D-053: extraction and chat are Gemini-only, each model the other's fallback ──
    if purpose in ("extraction", "chat") and not (model_name or provider):
        if ChatGoogleGenerativeAI is None:
            raise RuntimeError("langchain-google-genai is not installed (needed for extraction/chat, D-053)")
        key = gemini_key
        if purpose == "extraction":
            # D-060: extraction runs on GEMINI_API_KEY2, keeping key 1's quota for the live chat.
            key = os.getenv("GEMINI_API_KEY2", "")
            if not key:
                logging.warning("[tools.get_llm] GEMINI_API_KEY2 not set: extraction falls back to GEMINI_API_KEY (D-060)")
                key = gemini_key
        validated_key = _validate_gemini_key(key)  # raises when missing: no other provider (D-053)
        primary, fallback = ((GEMINI_EXTRACTION_MODEL, GEMINI_CHAT_MODEL) if purpose == "extraction"
                             else (GEMINI_CHAT_MODEL, GEMINI_EXTRACTION_MODEL))

        def _gemini(model):
            return ChatGoogleGenerativeAI(model=model, google_api_key=validated_key,
                                          temperature=temperature, max_retries=2, **kwargs)
        logging.info(f"[tools.get_llm] {purpose}: Gemini {primary} -> {fallback} (D-053)")
        return _gemini(primary).with_fallbacks([_gemini(fallback)])

    # ── Resolve Purpose Routing ──
    resolved_provider = None
    resolved_model = None

    if is_gemini_explicit:
        resolved_provider = "gemini"
        resolved_model = model_name
    elif is_groq_implicit or is_groq_explicit:
        resolved_provider = "groq"
        resolved_model = model_name or GROQ_SENTIMENT_MODEL
    elif is_mistral_explicit:
        resolved_provider = "mistral"
        resolved_model = model_name or MISTRAL_EXTRACTION_MODEL
    elif purpose == "extraction":
        if mistral_key and ChatOpenAI is not None:
            resolved_provider = "mistral"
            resolved_model = MISTRAL_EXTRACTION_MODEL
        elif gemini_key and ChatGoogleGenerativeAI is not None:
            resolved_provider = "gemini"
            resolved_model = GEMINI_EXTRACTION_MODEL
        elif groq_key and ChatGroq is not None:
            resolved_provider = "groq"
            resolved_model = GROQ_SENTIMENT_MODEL
    elif purpose == "sentiment":
        if groq_key and ChatGroq is not None:
            resolved_provider = "groq"
            resolved_model = GROQ_SENTIMENT_MODEL
        elif gemini_key and ChatGoogleGenerativeAI is not None:
            resolved_provider = "gemini"
            resolved_model = GEMINI_CHAT_MODEL  # sentiment fallback stays 3.1 (D-053 does not cover sentiment)
    elif purpose == "chat":
        if gemini_key and ChatGoogleGenerativeAI is not None:
            resolved_provider = "gemini"
            resolved_model = GEMINI_CHAT_MODEL
        elif mistral_key and ChatOpenAI is not None:
            resolved_provider = "mistral"
            resolved_model = MISTRAL_CHAT_MODEL

    # ── Default Fallback Chain ────────────────────────────────────────────────
    if resolved_provider is None:
        if gemini_key and ChatGoogleGenerativeAI is not None:
            resolved_provider = "gemini"
            resolved_model = GEMINI_CHAT_MODEL
        elif groq_key and ChatGroq is not None:
            resolved_provider = "groq"
            resolved_model = GROQ_SENTIMENT_MODEL
        elif mistral_key and ChatOpenAI is not None:
            resolved_provider = "mistral"
            resolved_model = MISTRAL_CHAT_MODEL

    # ── Instantiate selected model ──────────────────────────────────────────
    if resolved_provider == "gemini" and ChatGoogleGenerativeAI is not None:
        try:
            validated_key = _validate_gemini_key(gemini_key)
            logging.info(f"[tools.get_llm] Routing to Gemini ({resolved_model})")
            return ChatGoogleGenerativeAI(
                model=resolved_model,
                google_api_key=validated_key,
                temperature=temperature,
                **kwargs
            )
        except Exception as e:
            logging.warning(f"[tools.get_llm] Gemini init failed, trying fallbacks: {e}")

    if resolved_provider == "groq" or (groq_key and ChatGroq is not None and resolved_provider is None):
        logging.info(f"[tools.get_llm] Routing to Groq ({resolved_model or GROQ_SENTIMENT_MODEL})")
        return ChatGroq(
            model=resolved_model or GROQ_SENTIMENT_MODEL,
            api_key=groq_key,
            temperature=temperature,
            **kwargs
        )

    if resolved_provider == "mistral" and ChatOpenAI is not None:
        logging.info(f"[tools.get_llm] Routing to Mistral ({resolved_model})")
        mistral_inst = ChatOpenAI(
            base_url="https://api.mistral.ai/v1",
            api_key=mistral_key,
            model=resolved_model,
            temperature=temperature,
            **kwargs
        )
        if gemini_key and ChatGoogleGenerativeAI is not None:
            try:
                validated_gemini = _validate_gemini_key(gemini_key)
                gemini_fallback = ChatGoogleGenerativeAI(
                    model=GEMINI_EXTRACTION_MODEL,
                    google_api_key=validated_gemini,
                    temperature=temperature,
                    **kwargs
                )
                logging.info(f"[tools.get_llm] Attached Gemini ({GEMINI_EXTRACTION_MODEL}) as fallback for Mistral")
                return mistral_inst.with_fallbacks([gemini_fallback])
            except Exception as e:
                logging.warning(f"[tools.get_llm] Could not attach Gemini fallback: {e}")
        return mistral_inst

    # ── Final Resort Fallbacks ──
    openrouter_key = os.getenv("OPENROUTER_API_KEY")
    if openrouter_key and ChatOpenAI is not None:
        logging.info("[tools.get_llm] Routing to OpenRouter")
        return ChatOpenAI(
            model="meta-llama/llama-3.3-70b-instruct",
            openai_api_key=openrouter_key,
            openai_api_base="https://openrouter.ai/api/v1",
            temperature=temperature,
            **kwargs
        )

    raise RuntimeError(
        "No LLM available. Please check that your API keys are correctly configured in .streamlit/secrets.toml"
    )


def check_models() -> Dict[str, bool]:
    """Returns a dict showing which libraries, keys, and models are configured."""
    return {
        "active_gemini_model":      GEMINI_CHAT_MODEL,
        "active_groq_model":        GROQ_SENTIMENT_MODEL,
        "active_mistral_model":     MISTRAL_CHAT_MODEL,
        "langchain_google_genai":   ChatGoogleGenerativeAI is not None,
        "langchain_groq":           ChatGroq is not None,
        "langchain_openai":         ChatOpenAI is not None,
        "GEMINI_API_KEY":           bool(os.getenv("GEMINI_API_KEY")),
        "GROQ_API_KEY":             bool(os.getenv("GROQ_API_KEY")),
        "MISTRAL_API_KEY":          bool(os.getenv("MISTRAL_API_KEY")),
    }




def invoke_model(llm, prompt_chain, **invoke_kwargs) -> str:
    """
    Unified wrapper to invoke any LangChain LLM or chain.
    Supports direct prompt, ChatPromptTemplate, or (system,user) tuples.
    """
    try:
        def _get_str(res):
            val = getattr(res, "content", str(res))
            if isinstance(val, list):
                return " ".join(str(x.get("text", x) if isinstance(x, dict) else x) for x in val)
            return str(val)

        # Case 1: If it's a list of tuples -> treat as chat messages
        if isinstance(prompt_chain, (list, tuple)) and all(isinstance(x, (list, tuple)) for x in prompt_chain):
            messages = [{"role": role, "content": content} for role, content in prompt_chain]
            res = llm.invoke(messages)
            return _get_str(res)

        # Case 2: If it's a LangChain chain (like prompt | llm)
        if hasattr(prompt_chain, "invoke"):
            res = prompt_chain.invoke(invoke_kwargs)
            return _get_str(res)

        # Case 3: If it’s a plain text prompt
        if isinstance(prompt_chain, str):
            if hasattr(llm, "invoke"):
                res = llm.invoke(prompt_chain)
                return _get_str(res)
            if hasattr(llm, "predict"):
                return llm.predict(prompt_chain)
            if hasattr(llm, "generate"):
                gen = llm.generate([prompt_chain])
                return gen.generations[0][0].text

        # Fallback
        return str(prompt_chain)

    except Exception as e:
        raise RuntimeError(f"invoke_model() failed: {e}")

