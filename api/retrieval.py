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

try:  # prod runs with api/ as the import root (see function_app.py)
    from rag_prompt import DOCUMENT_PROMPT, QA_SYSTEM_PROMPT, USER_QUERY_TEMPLATE, label_documents, page_label  # noqa: F401
except ImportError:
    from api.rag_prompt import DOCUMENT_PROMPT, QA_SYSTEM_PROMPT, USER_QUERY_TEMPLATE, label_documents, page_label  # noqa: F401

DEFAULT_K = 8
DEFAULT_FETCH_K = 24
DEFAULT_LAMBDA_MULT = 0.6

# Hybrid layout and search (R-005, D-034, D-035): named vectors, bm25 with
# server-side IDF, dense top-24 + bm25 top-24 fused by RRF, plain top 8.
DENSE_VECTOR_NAME = "dense"
SPARSE_VECTOR_NAME = "sparse"
SPARSE_MODEL = "Qdrant/bm25"
HYBRID_PREFETCH_K = 24
# Chunks hybrid sends to the answer model: 12 since Run 3 (R-012 kept, D-037).
HYBRID_TOP_K = 12
RETRIEVAL_MODES = ("dense", "hybrid")
# Slice 5 reranker (R-006, D-036): hybrid RRF top 24 -> FlashRank -> best 8.
RERANK_MODEL = "ms-marco-MiniLM-L-12-v2"
RERANK_POOL_K = 24
RERANK_MAX_LENGTH = 512
RERANK_BATCH_SIZE = 4  # D-042: length-sorted batches (memory); scores merged across batches

# Lazy module-level singletons for embeddings & Qdrant client
_EMBEDDINGS = None
_SPARSE_EMBEDDINGS = None
_QDRANT_CLIENT = None
_RANKER = None


def _safe_name(ipo_name: str) -> str:
    return "".join(c for c in ipo_name if c.isalnum() or c in " -_").rstrip()


def collection_name(ipo_name: str, collection: str = None) -> str:
    """Prod: `COLLECTION_PREFIX` + sanitised IPO name (prefix read per call, default
    "", so the `v2_` cutover and its rollback are one App Setting, D-008).
    Eval passes a frozen `exp_*` collection, which the prefix never rewrites."""
    if collection:
        return collection
    return os.environ.get("COLLECTION_PREFIX", "") + _safe_name(ipo_name)


def health_info() -> dict:
    """Body for `GET /api/health`: liveness plus the cutover flags. No Qdrant,
    LLM or Supabase contact, and no secret values."""
    info = {"status": "ok", "collection_prefix": os.environ.get("COLLECTION_PREFIX", "")}
    try:
        mode = _retrieval_mode()
        info.update(retrieval_mode=mode, reranker=_reranker_for_mode(mode),
                    query_rewrite=_query_rewrite_enabled())
    except ValueError as exc:
        info.update(status="misconfigured", error=str(exc))
    return info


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


def _get_sparse_embeddings():
    global _SPARSE_EMBEDDINGS
    if _SPARSE_EMBEDDINGS is None:
        import time
        from langchain_qdrant import FastEmbedSparse
        rss_before = _get_rss_mb()
        t0 = time.perf_counter()
        _SPARSE_EMBEDDINGS = FastEmbedSparse(model_name=SPARSE_MODEL)
        elapsed = round(time.perf_counter() - t0, 3)
        logging.info(
            f"[singleton] Loaded FastEmbedSparse({SPARSE_MODEL}) in {elapsed}s | "
            f"RSS: {rss_before} MB -> {_get_rss_mb()} MB"
        )
    return _SPARSE_EMBEDDINGS


def hybrid_store_kwargs(sparse_embedding) -> dict:
    """QdrantVectorStore kwargs for the hybrid layout (ingest and tests)."""
    from langchain_qdrant import RetrievalMode
    from qdrant_client import models
    return {
        "retrieval_mode": RetrievalMode.HYBRID,
        "sparse_embedding": sparse_embedding,
        "vector_name": DENSE_VECTOR_NAME,
        "sparse_vector_name": SPARSE_VECTOR_NAME,
        "sparse_vector_params": {"modifier": models.Modifier.IDF},
    }


_LAYOUT_CACHE = {}


def _vector_layout(client, collection: str):
    """(dense vector name, has sparse vector) read from the collection config.

    Cached per (client, collection) so each chat request does not pay an extra
    get_collection round trip.
    """
    key = (id(client), collection)
    cached = _LAYOUT_CACHE.get(key)
    if cached is None or cached[0] is not client:  # the entry holds the client, so its id is not reused
        cached = _LAYOUT_CACHE[key] = (client, _read_vector_layout(client, collection))
    return cached[1]


def _read_vector_layout(client, collection: str):
    params = client.get_collection(collection).config.params
    vectors = params.vectors
    if isinstance(vectors, dict):
        if DENSE_VECTOR_NAME in vectors:
            dense_name = DENSE_VECTOR_NAME
        elif "" in vectors:  # the unnamed vector, reported in dict form
            dense_name = ""
        else:
            raise ValueError(
                f"collection {collection!r} has named vectors {sorted(vectors)} "
                f"but no {DENSE_VECTOR_NAME!r} dense vector"
            )
    else:
        dense_name = ""  # legacy / prod / exp_* before Slice 4: one unnamed vector
    sparse = params.sparse_vectors or {}
    return dense_name, SPARSE_VECTOR_NAME in sparse


def _vectorstore(collection: str, embeddings, client):
    """Seam for tests: the only place that builds a dense QdrantVectorStore.

    Uses the unnamed vector on legacy collections and `dense` on named ones.
    """
    from langchain_qdrant import QdrantVectorStore
    dense_name, _ = _vector_layout(client, collection)
    return QdrantVectorStore(
        client=client,
        collection_name=collection,
        embedding=embeddings,
        vector_name=dense_name,
    )


def _flashrank_cache_dir() -> str:
    return os.environ.get("FLASHRANK_CACHE_PATH", "/tmp/flashrank_cache")


def _reranker_enabled() -> bool:
    """`ENABLE_RERANKER`: off unless true/1/yes; anything unknown is refused."""
    value = os.environ.get("ENABLE_RERANKER", "").strip().lower()
    if value in ("", "false", "0", "no"):
        return False
    if value in ("true", "1", "yes"):
        return True
    raise ValueError(f"ENABLE_RERANKER={value!r} is not supported; use true or false.")


def _reranker_for_mode(mode: str) -> bool:
    """Reranker switch for a retrieval mode (D-042): unset means on for hybrid
    (kept after Run 9/9b) and off for dense, which has no reranker path (D-005);
    an explicit true/false always wins, so `true` with dense is still refused."""
    if not os.environ.get("ENABLE_RERANKER", "").strip():
        return mode == "hybrid"
    return _reranker_enabled()


def _get_ranker():
    """FlashRank ranker, loaded once per process (R-006)."""
    global _RANKER
    if _RANKER is None:
        import flashrank
        cache = _flashrank_cache_dir()
        os.makedirs(cache, exist_ok=True)
        _RANKER = flashrank.Ranker(
            model_name=RERANK_MODEL, cache_dir=cache, max_length=RERANK_MAX_LENGTH,
        )
    return _RANKER


def rerank_docs(query: str, docs, k: int = DEFAULT_K):
    """Reorder docs by FlashRank score and keep the best k (adds `rerank_score`)."""
    if not docs:
        return []
    from flashrank import RerankRequest
    from langchain_core.documents import Document

    # Length-sorted batches of RERANK_BATCH_SIZE (D-042): one 24-chunk batch pads
    # every chunk to the longest and peaked ~2,000 MB; batches of 4 peak ~900 MB.
    passages = [{"id": i, "text": d.page_content} for i, d in enumerate(docs)]
    passages.sort(key=lambda p: len(p["text"]))
    ranker = _get_ranker()
    scores = {}
    for j in range(0, len(passages), RERANK_BATCH_SIZE):
        batch = passages[j:j + RERANK_BATCH_SIZE]
        for r in ranker.rerank(RerankRequest(query=query, passages=batch)):
            scores[r["id"]] = float(r["score"])
    order = sorted(scores, key=lambda i: -scores[i])  # stable: ties keep batch order
    return [
        Document(
            page_content=docs[i].page_content,
            metadata={**docs[i].metadata, "rerank_score": scores[i]},
        )
        for i in order[:k]
    ]


def _top_k() -> int:
    """`RETRIEVAL_TOP_K`: chunks hybrid sends to the answer model (R-012, D-037).

    Default 12 (HYBRID_TOP_K); must be a whole number from 1 to the prefetch depth (24).
    Dense mode keeps prod's MMR k=8 and does not read it.
    """
    raw = os.environ.get("RETRIEVAL_TOP_K", "").strip()
    if not raw:
        return HYBRID_TOP_K
    if not raw.isdigit() or not 1 <= int(raw) <= HYBRID_PREFETCH_K:
        raise ValueError(
            f"RETRIEVAL_TOP_K={raw!r} is not supported; use a whole number from 1 to {HYBRID_PREFETCH_K}."
        )
    return int(raw)


def _query_rewrite_enabled() -> bool:
    """`QUERY_REWRITE` (R-013): on by default since Run 8 (D-040); false/0/no
    turns it off; unknown values refused."""
    value = os.environ.get("QUERY_REWRITE", "").strip().lower()
    if value in ("false", "0", "no"):
        return False
    if value in ("", "true", "1", "yes"):
        return True
    raise ValueError(f"QUERY_REWRITE={value!r} is not supported; use true or false.")


def _own_name_pattern(ipo_name: str):
    """Regex for the IPO's own name: "Limited"/"Ltd" optional, possessive and
    "(India)"-style parentheses tolerated, case-insensitive."""
    import re
    words = [w for w in re.split(r"[\s()]+", ipo_name)
             if w and w.lower().rstrip(".") not in ("limited", "ltd")]
    body = r"[\s()&,.-]*".join(r"\(?" + re.escape(w) + r"\)?" for w in words)
    return re.compile(
        r"\b" + body + r"(?:\s+(?:limited|ltd\.?))?(?P<poss>'s|’s|'|’)?(?!\w)",
        re.IGNORECASE,
    )


def _expand_fy(match) -> str:
    yy = int(match.group(1))
    return (f"FY{yy:02d} Fiscal 20{yy:02d} financial year 20{yy - 1:02d}-{yy:02d} "
            f"year ended March 31, 20{yy:02d}")


def rewrite_query(query: str, ipo_name: str) -> str:
    """Retrieval query only (R-013): drop the IPO's own name (each collection is
    one company, so it only pulls in name-only chunks) and expand `FYxx` to the
    RHP's year wordings. The answer model still gets the original question."""
    import re
    out = _own_name_pattern(ipo_name).sub(
        lambda m: "the company's" if m.group("poss") else "the company", query)
    out = re.sub(r"\bFY\s?(\d{2})\b", _expand_fy, out)
    return re.sub(r"\s{2,}", " ", out).strip()


def _with_rewrite(retriever, ipo_name: str):
    if not _query_rewrite_enabled():
        return retriever
    from langchain_core.runnables import RunnableLambda
    return RunnableLambda(lambda q: rewrite_query(q, ipo_name)) | retriever


def _retrieval_mode() -> str:
    """`dense` (default) or `hybrid`. Never fall back to dense silently (D-005)."""
    mode = os.environ.get("RETRIEVAL_MODE", "dense").strip().lower() or "dense"
    if mode not in RETRIEVAL_MODES:
        raise ValueError(
            f"RETRIEVAL_MODE={mode!r} is not supported; use one of {RETRIEVAL_MODES} or unset it."
        )
    return mode


def _hybrid_retriever(collection: str, rerank: bool = False):
    from langchain_core.retrievers import BaseRetriever
    from langchain_qdrant import QdrantVectorStore
    from qdrant_client import models

    client = _get_qdrant_client()
    dense_name, has_sparse = _vector_layout(client, collection)
    if not has_sparse or dense_name != DENSE_VECTOR_NAME:
        raise ValueError(
            f"RETRIEVAL_MODE=hybrid needs named {DENSE_VECTOR_NAME!r} and {SPARSE_VECTOR_NAME!r} "
            f"vectors; collection {collection!r} has no {SPARSE_VECTOR_NAME!r} vector "
            "(re-index it in the hybrid layout; no dense fallback, D-005)"
        )
    embeddings = _get_embeddings()
    sparse = _get_sparse_embeddings()

    class HybridRetriever(BaseRetriever):
        """Dense top-24 + bm25 top-24, Fusion.RRF, plain top-k (D-034, D-035, D-037)."""

        k: int = DEFAULT_K
        prefetch_k: int = HYBRID_PREFETCH_K
        rerank: bool = False
        pool_k: int = RERANK_POOL_K

        def _get_relevant_documents(self, query, *, run_manager=None):
            dense_q = embeddings.embed_query(query)
            sparse_q = sparse.embed_query(query)
            points = client.query_points(
                collection_name=collection,
                prefetch=[
                    models.Prefetch(using=DENSE_VECTOR_NAME, query=dense_q, limit=self.prefetch_k),
                    models.Prefetch(
                        using=SPARSE_VECTOR_NAME,
                        query=models.SparseVector(indices=sparse_q.indices, values=sparse_q.values),
                        limit=self.prefetch_k,
                    ),
                ],
                query=models.FusionQuery(fusion=models.Fusion.RRF),
                limit=self.pool_k if self.rerank else self.k,
                with_payload=True,
            ).points
            # Same Document shape as the dense path (metadata incl. _id, _collection_name).
            docs = [
                QdrantVectorStore._document_from_point(
                    p, collection,
                    QdrantVectorStore.CONTENT_KEY, QdrantVectorStore.METADATA_KEY,
                )
                for p in points
            ]
            return rerank_docs(query, docs, self.k) if self.rerank else docs

    return HybridRetriever(k=_top_k(), rerank=rerank)


PAGE_FIELD = "metadata.page"
SIBLING_LIMIT = 64   # table chunks on one page; the largest seen is ~7


def ensure_page_index(client, collection: str) -> None:
    """R-020b (D-067): integer payload index on `metadata.page`, which Qdrant Cloud
    needs before it filters by page. Safe to call on a collection that has it."""
    from qdrant_client import models
    try:
        client.create_payload_index(collection_name=collection, field_name=PAGE_FIELD,
                                    field_schema=models.PayloadSchemaType.INTEGER, wait=True)
    except Exception as e:
        if "exist" not in str(e).lower():
            raise


def table_siblings(collection: str, page: int):
    """R-020b (D-067): every table chunk on one physical page (needs the page index)."""
    from langchain_core.documents import Document
    from qdrant_client import models
    flt = models.Filter(must=[models.FieldCondition(key=PAGE_FIELD, match=models.MatchValue(value=page))])
    points, _ = _get_qdrant_client().scroll(collection_name=collection, scroll_filter=flt,
                                            limit=SIBLING_LIMIT, with_payload=True)
    docs = []
    for p in points:
        md = p.payload.get("metadata") or {}
        if md.get("type") == "table":
            docs.append(Document(page_content=p.payload.get("page_content", ""), metadata=md))
    return docs


def hybrid_search(collection: str, query: str, k: int):
    """Shared hybrid search for parameter extraction (R-016, D-054): dense 24 +
    bm25 24, Fusion.RRF, top k. Never reranks and never rewrites the query,
    whatever ENABLE_RERANKER / QUERY_REWRITE say (those are the chatbot's)."""
    retriever = _hybrid_retriever(collection, rerank=False)
    retriever.k = k
    return retriever.invoke(query)


def get_retriever(ipo_name: str, collection: str = None):
    """Dense MMR (prod's exact settings) or hybrid RRF, by RETRIEVAL_MODE."""
    mode = _retrieval_mode()
    rerank = _reranker_for_mode(mode)
    name = collection_name(ipo_name, collection)
    if mode == "hybrid":
        return _with_rewrite(_hybrid_retriever(name, rerank=rerank), ipo_name)
    if rerank:
        raise ValueError(
            "ENABLE_RERANKER=true needs RETRIEVAL_MODE=hybrid (the reranker runs after "
            "hybrid, D-034/D-036; no silent dense path, D-005)"
        )
    store = _vectorstore(name, _get_embeddings(), _get_qdrant_client())
    return _with_rewrite(store.as_retriever(
        search_type="mmr",
        search_kwargs={"k": DEFAULT_K, "fetch_k": DEFAULT_FETCH_K, "lambda_mult": DEFAULT_LAMBDA_MULT},
    ), ipo_name)


def search(ipo_name: str, query: str, collection: str = None):
    """Top-k chunks for a query; the eval harness' recall@k entry point."""
    return get_retriever(ipo_name, collection).invoke(query)


CHAT_MODEL = "gemini-3.1-flash-lite"           # D-053: chatbot primary
CHAT_FALLBACK_MODEL = "gemini-3.5-flash-lite"  # D-053: the extraction model, as fallback


def _get_llm():
    """Chat model (D-053): gemini-3.1-flash-lite, falling back to 3.5-flash-lite.
    No Groq or other providers for the chatbot."""
    from langchain_google_genai import ChatGoogleGenerativeAI
    gemini_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not gemini_key:
        raise ValueError("Missing LLM API Key: set GEMINI_API_KEY in Azure App Settings (Environment Variables).")

    def make(model):
        # few retries per model, so a 429 moves to the fallback instead of waiting
        return ChatGoogleGenerativeAI(model=model, temperature=0, api_key=gemini_key, max_retries=2)

    return make(CHAT_MODEL).with_fallbacks([make(CHAT_FALLBACK_MODEL)])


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
    labelled_retriever = label_documents(history_aware_retriever)

    qa_prompt = ChatPromptTemplate.from_messages([
        ("system", QA_SYSTEM_PROMPT),
        MessagesPlaceholder("chat_history"),
        ("human", USER_QUERY_TEMPLATE),
    ])

    question_answer_chain = create_stuff_documents_chain(
        llm, qa_prompt, document_prompt=DOCUMENT_PROMPT)
    return create_retrieval_chain(labelled_retriever, question_answer_chain)
