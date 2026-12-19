# chatbot_agent.py  (v3 — Gemini/Groq waterfall, Qdrant Cloud support, batch-256)
#
# Changes vs v2:
#   1. LLM waterfall: Gemini 2.0 Flash → Groq gpt-oss-120b (uses agents/tools.py get_llm)
#   2. Qdrant Cloud vectorstore support (env flag USE_QDRANT=true)
#   3. Embedding batch size: 64 → 256 (4× faster embedding)
#   4. _ipo_is_cached() helper for nightly pre-cacher

import os
import shutil
from typing import Optional

# Vector store & embeddings
from langchain_chroma import Chroma
from langchain_community.embeddings.fastembed import FastEmbedEmbeddings

# BM25 sparse retriever
try:
    from langchain_community.retrievers import BM25Retriever
    BM25_AVAILABLE = True
except ImportError:
    BM25_AVAILABLE = False
    print("⚠️  langchain-community BM25Retriever not available — falling back to dense-only retrieval.")

# Ensemble (hybrid) retriever
try:
    from langchain.retrievers import EnsembleRetriever
    ENSEMBLE_AVAILABLE = True
except ImportError:
    ENSEMBLE_AVAILABLE = False

# LangChain chains & prompts
from langchain_classic.chains import create_history_aware_retriever, create_retrieval_chain
from langchain_classic.chains.combine_documents import create_stuff_documents_chain
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.messages import AIMessage, HumanMessage

# Shared QA prompt + page labels (Slice 6j, D-026); no import side effects.
from api.rag_prompt import DOCUMENT_PROMPT, QA_SYSTEM_PROMPT, label_documents

# LLM waterfall (Gemini → Groq → OpenRouter)
from agents.tools import get_llm

# Our upgraded document processor
from document_processor import process_pdf_with_pdfplumber

# RHP downloader (unchanged)
from rhp_agent import find_and_download_all_pdfs



# ── configuration ────────────────────────────────────────────────────────────
EMBEDDING_MODEL       = "all-MiniLM-L6-v2"
VECTORSTORE_BASE_PATH = "ipo_vectorstores"

# Retrieval settings
DENSE_K  = 10   # top-k from ChromaDB/Qdrant (MMR)
SPARSE_K = 10   # top-k from BM25
FINAL_K  = 8    # docs passed to the LLM after ensemble merge

# Qdrant Cloud support
USE_QDRANT    = os.getenv("USE_QDRANT", "false").lower() == "true"
QDRANT_URL    = os.getenv("QDRANT_URL", "")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY", "")

# Experiment isolation (D-008): every collection name is COLLECTION_PREFIX + ipo.
# "" = legacy/prod naming, "v2_" = prod rebuild, "exp_base_" / "exp_hyb_" /
# "exp_parse_" = frozen eval variants.
COLLECTION_PREFIX = os.getenv("COLLECTION_PREFIX", "")
EXP_MODE = os.getenv("EXP_MODE", "false").lower() == "true"
# ─────────────────────────────────────────────────────────────────────────────


def chunk_ids(collection_name: str, start: int, n: int) -> list:
    """Deterministic point ids (uuid5 of collection + chunk position).

    A batch retried after a disconnect that had in fact landed overwrites the
    same points instead of adding duplicates (Slice 4b, exp_hyb_BLS +25).
    """
    import uuid
    return [str(uuid.uuid5(uuid.NAMESPACE_URL, f"{collection_name}#{start + i}")) for i in range(n)]


def _index_kwargs() -> dict:
    """Extra QdrantVectorStore kwargs for the index layout (R-005, D-035).

    INDEX_MODE=dense (default) keeps the legacy single unnamed vector;
    INDEX_MODE=hybrid writes named `dense` + bm25 `sparse` (Modifier.IDF).
    Read at call time so an ingest runner can set it before ingesting.
    """
    mode = os.getenv("INDEX_MODE", "dense").strip().lower() or "dense"
    if mode == "dense":
        return {}
    if mode == "hybrid":
        from api.retrieval import _get_sparse_embeddings, hybrid_store_kwargs
        return hybrid_store_kwargs(_get_sparse_embeddings())
    raise ValueError(f"INDEX_MODE={mode!r} is not supported; use 'dense' or 'hybrid'")


def _safe_name(ipo_name: str) -> str:
    return "".join(c for c in ipo_name if c.isalnum() or c in " -_").rstrip()


def collection_candidates(ipo_name: str, registry_col: str = None) -> list:
    """Every name an IPO's Qdrant collection may have, for eviction: the registry
    column, legacy unprefixed, the `v2_` cutover name (Slice 7b), and two old
    formats. Ordered, no duplicates."""
    safe = _safe_name(ipo_name)
    names = [registry_col, safe, f"v2_{safe}", ipo_name.replace(" ", "_"), ipo_name]
    return list(dict.fromkeys(n for n in names if n))


def _collection_name(ipo_name: str) -> str:
    """Qdrant collection name, guarded so experiments can never touch prod.

    Called before any Qdrant client is built, so a misconfigured experiment run
    fails fast instead of writing into (or reading from) a prod collection.
    """
    if EXP_MODE and not COLLECTION_PREFIX.startswith("exp_"):
        raise ValueError(
            "EXP_MODE=true requires COLLECTION_PREFIX to start with 'exp_' "
            f"(got {COLLECTION_PREFIX!r})"
        )
    return f"{COLLECTION_PREFIX}{_safe_name(ipo_name)}"


# ── Qdrant/ChromaDB unified vectorstore helper ──────────────────────────────

def _get_vectorstore(collection_name: str, embeddings, create: bool = False, docs=None, ids=None):
    """
    Returns either a ChromaDB (local dev) or Qdrant Cloud (production) vectorstore.
    Controlled by the USE_QDRANT environment flag.
    """
    if USE_QDRANT and QDRANT_URL:
        try:
            from langchain_qdrant import QdrantVectorStore
            from qdrant_client import QdrantClient
            client = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY, timeout=60)
            layout = _index_kwargs()
            if create and docs:
                store = QdrantVectorStore.from_documents(
                    docs, embeddings,
                    url=QDRANT_URL, api_key=QDRANT_API_KEY,
                    collection_name=collection_name,
                    timeout=60,
                    ids=ids,
                    **layout,
                )
                # R-020b (D-067): page index, so extraction can fetch a table page's other chunks
                # A failure here must not reach the Chroma fallback below: the upload succeeded.
                try:
                    from api.retrieval import ensure_page_index
                    ensure_page_index(client, collection_name)
                except Exception as e:
                    print(f"⚠️  Page index not created on {collection_name} ({e}); "
                          "run scripts/add_page_index.py --apply.")
                return store
            else:
                return QdrantVectorStore(
                    client=client,
                    collection_name=collection_name,
                    embedding=embeddings,
                    **{k: v for k, v in layout.items() if k != "sparse_vector_params"},
                )
        except Exception as e:
            if os.getenv("STRICT_QDRANT", "false").lower() == "true":
                print(f"❌ Qdrant init failed ({e}) and STRICT_QDRANT is true. Aborting.")
                raise
            print(f"⚠️  Qdrant init failed ({e}), falling back to ChromaDB.")

    # Local ChromaDB (dev default)
    persist_dir = os.path.join(VECTORSTORE_BASE_PATH, collection_name)
    if create and docs:
        return Chroma.from_documents(docs, embeddings, persist_directory=persist_dir)
    return Chroma(persist_directory=persist_dir, embedding_function=embeddings)


def _ipo_is_cached(ipo_name: str) -> bool:
    """Check if IPO is already in Qdrant (or local ChromaDB)."""
    cname = _collection_name(ipo_name)
    if USE_QDRANT and QDRANT_URL:
        try:
            from qdrant_client import QdrantClient
            client = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY)
            info = client.get_collection(cname)
            return info.points_count > 0
        except Exception:
            return False
    else:
        return os.path.exists(os.path.join(VECTORSTORE_BASE_PATH, cname))


def process_and_store_document(
    ipo_name: str,
    st_progress_bar=None,
    symbol: str = "",
    rhp_url: str = "",   # pre-fetched direct RHP URL (e.g. from Upstox unified schema)
) -> Optional[Chroma]:
    """
    Downloads ALL RHP/DRHP PDFs for the IPO (main prospectus + any supplementary
    docs above 2 MB), parses each with the dual-pass processor, and embeds
    everything into a single vectorstore (ChromaDB locally, Qdrant Cloud in prod).

    - symbol and rhp_url are passed through to the downloader waterfall so that
      a pre-fetched Upstox link can skip all the slower fallback sources.
    - Skips addenda / cover pages (< 2 MB).
    - Processes files from largest to smallest so the main RHP is indexed first.
    - Progress bar covers: download → parse (60%) → embed (40%).
    """
    # ── EXP_MODE guard fires before any Qdrant contact ─────────────────────────
    collection_name = _collection_name(ipo_name)

    # ── load from cache (Qdrant or ChromaDB) ───────────────────────────────────
    if _ipo_is_cached(ipo_name):
        print(f"✅ Vector store for '{ipo_name}' found in cache. Loading…")
        if st_progress_bar:
            st_progress_bar.progress(0.65, text="Generating embeddings...")
        embeddings = FastEmbedEmbeddings(model_name="BAAI/bge-small-en-v1.5")
        return _get_vectorstore(collection_name, embeddings)

    print(f"🚧 No cache for '{ipo_name}'. Starting full pipeline.")

    import pickle
    # Parsed chunks are cached per experiment variant, so a new chunking mode
    # can never silently reuse chunks another one built (D-014).
    cache_dir = "parsed_chunks_cache" + (
        f"_{COLLECTION_PREFIX.rstrip('_')}" if COLLECTION_PREFIX else ""
    )
    os.makedirs(cache_dir, exist_ok=True)
    cache_file = os.path.join(cache_dir, f"{_safe_name(ipo_name)}.pkl")

    all_docs = []
    pdf_paths = []

    if os.path.exists(cache_file):
        print(f"✅ Found local parsed chunks cache. Skipping download/parse.")
        try:
            with open(cache_file, "rb") as f:
                all_docs = pickle.load(f)
        except Exception as e:
            print(f"⚠️ Failed to load pickle cache: {e}")
            all_docs = []

    if not all_docs:
        # ── download all PDFs ─────────────────────────────────────────────────────
        if st_progress_bar:
            st_progress_bar.progress(0.02, text="Searching for RHP/DRHP documents…")

        pdf_paths = find_and_download_all_pdfs(ipo_name, symbol=symbol, rhp_url=rhp_url)
        if not pdf_paths:
            print(f"❌ No documents found for {ipo_name}.")
            return None

        print(f"📚 Processing {len(pdf_paths)} document(s).")

        # ── parse every PDF ───────────────────────────────────────────────────────
    for doc_idx, pdf_path in enumerate(pdf_paths):
        doc_label = os.path.basename(pdf_path)
        size_mb   = os.path.getsize(pdf_path) / 1_048_576

        print(f"\n[{doc_idx+1}/{len(pdf_paths)}] Parsing: {doc_label} ({size_mb:.1f} MB)")

        # Progress bar: parsing phase covers 0.05 → 0.60
        parse_start = 0.05 + doc_idx * (0.55 / len(pdf_paths))
        parse_end   = 0.05 + (doc_idx + 1) * (0.55 / len(pdf_paths))

        def _progress(fraction: float, msg: str, _s=parse_start, _e=parse_end):
            if st_progress_bar:
                overall = _s + fraction * (_e - _s)
                st_progress_bar.progress(overall, text=f"[Doc {doc_idx+1}/{len(pdf_paths)}] {msg}")
            print(f"   [{int(fraction*100):3d}%] {msg}")

        docs = process_pdf_with_pdfplumber(
            pdf_path,
            progress_callback=_progress,
            max_pages=900,
        )

        if docs:
            # Tag each chunk with which source file it came from
            for d in docs:
                d.metadata["source_file"] = doc_label
            all_docs.extend(docs)
            tables = sum(1 for d in docs if d.metadata.get("type") == "table")
            print(f"   → {len(docs)} chunks ({tables} tables) from {doc_label}")
        else:
            print(f"   ⚠️  No content extracted from {doc_label}.")

    if not all_docs:
        print(f"❌ No content extracted from any document for {ipo_name}.")
        return None

    if pdf_paths:
        try:
            with open(cache_file, "wb") as f:
                pickle.dump(all_docs, f)
            print(f"✅ Saved parsed chunks to local cache.")
        except Exception as e:
            print(f"⚠️ Failed to save pickle cache: {e}")

    total_chunks  = len(all_docs)
    total_tables  = sum(1 for d in all_docs if d.metadata.get("type") == "table")
    print(f"\n✅ Total: {total_chunks} chunks ({total_tables} tables) across {len(pdf_paths) if pdf_paths else 'cache'} file(s).")

    if st_progress_bar:
        st_progress_bar.progress(0.60, text=f"Embedding {total_chunks} chunks into vectorstore…")

    # ── embed in batches ──────────────────────────────────────────────────────
    import time
    embeddings = FastEmbedEmbeddings(model_name="BAAI/bge-small-en-v1.5")
    batch_size  = 25
    vectorstore = None

    for i in range(0, total_chunks, batch_size):
        batch = all_docs[i : i + batch_size]
        batch_ids = chunk_ids(collection_name, i, len(batch))
        success = False
        last_err = None
        for attempt in range(3):
            try:
                if vectorstore is None:
                    vectorstore = _get_vectorstore(
                        collection_name, embeddings, create=True, docs=batch, ids=batch_ids
                    )
                else:
                    vectorstore.add_documents(documents=batch, ids=batch_ids)
                success = True
                break
            except Exception as e:
                last_err = e
                print(f"⚠️ Vectorstore upload attempt {attempt+1}/3 failed ({e}). Retrying in 2s...")
                time.sleep(2)
        if not success:
            raise RuntimeError(f"Vectorstore batch upload failed after 3 attempts: {last_err}")
            
        time.sleep(0.5)

        if st_progress_bar:
            embed_frac = min((i + batch_size) / total_chunks, 1.0)
            overall    = 0.60 + embed_frac * 0.38
            st_progress_bar.progress(
                min(overall, 0.98),
                text=f"Embedding {min(i + batch_size, total_chunks)}/{total_chunks} chunks…",
            )

    print(f"✅ Vector store created for: {ipo_name}")
    return vectorstore


# ── RAG chain factory ────────────────────────────────────────────────────────

def create_rag_chain(vectorstore, llm_provider: str = "auto"):
    """
    Builds a conversational RAG chain with:
      • Hybrid BM25 + semantic dense retriever
      • MMR diversity in the dense leg
      • History-aware question contextualisation
      • Financial / table-aware system prompt
      • LLM: get_llm() waterfall (Gemini 2.0 Flash → Groq → OpenRouter)
    """
    # ── LLM: server-side waterfall ────────────────────────────────────────────
    try:
        llm = get_llm(purpose="chat", temperature=0.1)
        print(f"✅ RAG chain LLM: {type(llm).__name__}")
    except RuntimeError as exc:
        print(f"⚠️  get_llm() failed ({exc}). Trying Groq directly...")
        from langchain_groq import ChatGroq
        llm = ChatGroq(temperature=0, model_name="openai/gpt-oss-120b")

    # ── dense retriever with MMR ─────────────────────────────────────────────
    dense_retriever = vectorstore.as_retriever(
        search_type="mmr",
        search_kwargs={"k": DENSE_K, "fetch_k": DENSE_K * 3, "lambda_mult": 0.6},
    )

    # ── BM25 sparse retriever ────────────────────────────────────────────────
    # We need all stored documents to initialise BM25.
    if BM25_AVAILABLE and ENSEMBLE_AVAILABLE:
        try:
            all_docs_result = vectorstore.get(include=["documents", "metadatas"])
            bm25_docs = [
                __import__("langchain_core.documents", fromlist=["Document"]).Document(
                    page_content=pc, metadata=md
                )
                for pc, md in zip(
                    all_docs_result.get("documents", []),
                    all_docs_result.get("metadatas", []),
                )
            ]
            bm25_retriever = BM25Retriever.from_documents(bm25_docs)
            bm25_retriever.k = SPARSE_K

            retriever = EnsembleRetriever(
                retrievers=[bm25_retriever, dense_retriever],
                weights=[0.4, 0.6],   # lean toward semantic but keep keyword signal
            )
            print("✅ Using hybrid BM25 + semantic retriever.")
        except Exception as e:
            print(f"⚠️  Could not build BM25 retriever ({e}). Falling back to dense only.")
            retriever = dense_retriever
    else:
        retriever = dense_retriever
        print("ℹ️  Using dense-only retriever (BM25 libraries not installed).")

    # ── contextualise-question prompt (history-aware) ────────────────────────
    contextualize_q_prompt = ChatPromptTemplate.from_messages([
        ("system",
         "Given the conversation history and a follow-up question, "
         "rewrite the question as a fully self-contained standalone question. "
         "Do NOT answer it. If the question is already standalone, return it unchanged."),
        MessagesPlaceholder("chat_history"),
        ("human", "{input}"),
    ])

    history_aware_retriever = create_history_aware_retriever(
        llm, retriever, contextualize_q_prompt
    )

    # ── answer-generation prompt (shared with api/retrieval.py) ──────────────
    qa_prompt = ChatPromptTemplate.from_messages([
        ("system", QA_SYSTEM_PROMPT),
        MessagesPlaceholder("chat_history"),
        ("human", "{input}"),
    ])

    question_answer_chain = create_stuff_documents_chain(
        llm, qa_prompt, document_prompt=DOCUMENT_PROMPT)
    rag_chain = create_retrieval_chain(
        label_documents(history_aware_retriever), question_answer_chain)

    return rag_chain


# ── CLI entry point ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("--- IPO Analysis Chatbot (v2) ---")
    ipo_to_analyze = input("Enter IPO name (e.g. 'Tata Technologies'): ").strip()

    vectorstore = process_and_store_document(ipo_to_analyze)
    if not vectorstore:
        print("Failed to load document. Exiting.")
        exit(1)

    qa_chain = create_rag_chain(vectorstore)
    chat_history = []

    print("\n✅ Chatbot ready. Type 'exit' to quit.\n")
    while True:
        question = input("Your Question: ").strip()
        if question.lower() == "exit":
            break
        result = qa_chain.invoke({"input": question, "chat_history": chat_history})
        answer = result["answer"]
        print(f"\n--- Answer ---\n{answer}\n--------------\n")
        chat_history.append(HumanMessage(content=question))
        chat_history.append(AIMessage(content=answer))