"""Shared retrieval + QA chain for prod chat and the eval harness.

Everything that touches Qdrant, the embeddings model or the LLM lives here so
`api/function_app.py` (prod) and `eval/run_eval.py` (Slice 2c) run identical
code. Slice 2b moves this across from `api/function_app.py` with no behaviour
change: dense MMR, k=8, fetch_k=24, lambda_mult=0.6, same prompts.
"""

import logging
import os

# Must be set before fastembed is imported (it reads the cache path at import).
# `setdefault` keeps an explicitly configured value (prod sets it in
# function_app.py before importing this module).
os.environ.setdefault("FASTEMBED_CACHE_PATH", "/tmp/fastembed_cache")

DEFAULT_K = 8
DEFAULT_FETCH_K = 24
DEFAULT_LAMBDA_MULT = 0.6

# Lazy module-level singletons for embeddings & Qdrant client
_EMBEDDINGS = None
_QDRANT_CLIENT = None


def _safe_name(ipo_name: str) -> str:
    return "".join(c for c in ipo_name if c.isalnum() or c in " -_").rstrip()


def collection_name(ipo_name: str, collection: str = None) -> str:
    """Prod uses the sanitised IPO name; eval passes a frozen `exp_*` collection."""
    return collection or _safe_name(ipo_name)


def _get_rss_mb() -> float:
    import psutil
    return round(psutil.Process().memory_info().rss / 1e6, 1)


def _get_embeddings():
    global _EMBEDDINGS
    if _EMBEDDINGS is None:
        import time
        from langchain_community.embeddings.fastembed import FastEmbedEmbeddings
        rss_before = _get_rss_mb()
        t0 = time.perf_counter()
        _EMBEDDINGS = FastEmbedEmbeddings(model_name="BAAI/bge-small-en-v1.5")
        elapsed = round(time.perf_counter() - t0, 3)
        rss_after = _get_rss_mb()
        logging.info(
            f"[singleton] Loaded FastEmbedEmbeddings in {elapsed}s | RSS: {rss_before} MB -> {rss_after} MB"
        )
    return _EMBEDDINGS


def _get_qdrant_client():
    global _QDRANT_CLIENT
    if _QDRANT_CLIENT is None:
        import time
        from qdrant_client import QdrantClient
        qdrant_url = os.environ.get("QDRANT_URL")
        qdrant_api_key = os.environ.get("QDRANT_API_KEY")
        rss_before = _get_rss_mb()
        t0 = time.perf_counter()
        _QDRANT_CLIENT = QdrantClient(url=qdrant_url, api_key=qdrant_api_key)
        elapsed = round(time.perf_counter() - t0, 3)
        rss_after = _get_rss_mb()
        logging.info(
            f"[singleton] Initialized QdrantClient in {elapsed}s | RSS: {rss_before} MB -> {rss_after} MB"
        )
    return _QDRANT_CLIENT


def _vectorstore(collection: str, embeddings, client):
    """Seam for tests: the only place that builds a QdrantVectorStore."""
    from langchain_qdrant import QdrantVectorStore
    return QdrantVectorStore(
        client=client,
        collection_name=collection,
        embedding=embeddings,
    )


def _retrieval_mode() -> str:
    """Dense today; Slice 4 adds `hybrid`. Never fall back to dense silently."""
    mode = os.environ.get("RETRIEVAL_MODE", "dense").strip().lower() or "dense"
    if mode != "dense":
        raise ValueError(
            f"RETRIEVAL_MODE={mode!r} is not implemented yet (Slice 4 adds 'hybrid'); "
            "use RETRIEVAL_MODE=dense or unset it."
        )
    return mode


def get_retriever(ipo_name: str, collection: str = None):
    """Dense MMR retriever with prod's exact settings."""
    _retrieval_mode()
    store = _vectorstore(
        collection_name(ipo_name, collection),
        _get_embeddings(),
        _get_qdrant_client(),
    )
    return store.as_retriever(
        search_type="mmr",
        search_kwargs={"k": DEFAULT_K, "fetch_k": DEFAULT_FETCH_K, "lambda_mult": DEFAULT_LAMBDA_MULT},
    )


def search(ipo_name: str, query: str, collection: str = None):
    """Top-k chunks for a query; the eval harness' recall@k entry point."""
    return get_retriever(ipo_name, collection).invoke(query)


def _get_llm():
    # Init LLM (Try Groq, fallback to Gemini)
    groq_key = os.environ.get("GROQ_API_KEY")
    if groq_key:
        from langchain_groq import ChatGroq
        return ChatGroq(temperature=0, model_name="openai/gpt-oss-120b", groq_api_key=groq_key)

    from langchain_google_genai import ChatGoogleGenerativeAI
    gemini_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not gemini_key:
        raise ValueError("Missing LLM API Key: Please set GROQ_API_KEY or GEMINI_API_KEY in Azure App Settings (Environment Variables).")
    return ChatGoogleGenerativeAI(model="gemini-2.0-flash", temperature=0, api_key=gemini_key)


def get_rag_chain(ipo_name: str, collection: str = None):
    from langchain_classic.chains import create_history_aware_retriever, create_retrieval_chain
    from langchain_classic.chains.combine_documents import create_stuff_documents_chain
    from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

    llm = _get_llm()
    retriever = get_retriever(ipo_name, collection)

    contextualize_q_prompt = ChatPromptTemplate.from_messages([
        ("system", "Given the conversation history and a follow-up question, rewrite the question as a fully self-contained standalone question. Do NOT answer it. If the question is already standalone, return it unchanged."),
        MessagesPlaceholder("chat_history"),
        ("human", "{input}"),
    ])

    history_aware_retriever = create_history_aware_retriever(llm, retriever, contextualize_q_prompt)

    qa_system_prompt = """You are a senior financial analyst assistant specialising in Indian IPOs.
You answer questions using ONLY the excerpts from the company's Red Herring Prospectus (RHP) or DRHP provided below.

Guidelines:
- If a chunk is labelled [TABLE — page N], treat it as a markdown table and extract exact numbers.
- Cite the page number when quoting a figure (e.g. "Revenue was ₹120 Cr (page 312)").
- If multiple chunks contain conflicting numbers, state the discrepancy and cite both pages.
- If the information is genuinely not present in the provided excerpts, say so clearly.
  Do NOT invent numbers or draw on external knowledge.
- For financial metrics (revenue, PAT, EBITDA, margins), always include the fiscal year / period.
- Respond in clear, structured prose. Use bullet points for lists of risks or objects of issue.

Table & Formatting Guidelines for Narrow Chat Sidepanel:
- Keep tables compact with at most 3 to 4 columns (e.g. `Fiscal Year | Revenue | YoY Growth`).
- Every markdown table row MUST be strictly on a single line. NEVER put raw unescaped newlines or bullet points inside table cells `| ... |`.
- If explaining calculations, derivations, or adjustments, place them as bullet points BELOW the table under a "Notes & Derivations" subheading.
- If comparing several metrics across periods, prefer a clean key-value card or bullet format if a table would be too crowded for a narrow window.

CONTEXT FROM RHP:
{context}"""

    qa_prompt = ChatPromptTemplate.from_messages([
        ("system", qa_system_prompt),
        MessagesPlaceholder("chat_history"),
        ("human", "{input}"),
    ])

    question_answer_chain = create_stuff_documents_chain(llm, qa_prompt)
    return create_retrieval_chain(history_aware_retriever, question_answer_chain)
