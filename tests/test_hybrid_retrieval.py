"""R-005 / Slice 4: hybrid retrieval (D-005, D-034, D-035).

Runs against an in-memory Qdrant (`QdrantClient(":memory:")`) with a small
deterministic dense embedder and the real `Qdrant/bm25` sparse model (cached in
FASTEMBED_CACHE_PATH; no network once cached). No Qdrant Cloud, no LLM.

Pinned behaviour:
* RETRIEVAL_MODE=dense works on legacy unnamed-vector collections and on the
  named `dense` vector of `exp_hyb_*`, with prod's MMR settings unchanged.
* RETRIEVAL_MODE=hybrid prefetches dense top-24 and bm25 top-24, fuses with
  Fusion.RRF and returns a plain top 8 (no MMR); it refuses a collection
  without the `sparse` vector (no silent dense fallback).
* Ingest in hybrid layout writes named `dense` + `sparse` (Modifier.IDF).
"""

import hashlib
import importlib.util
import math
import os
from pathlib import Path

import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from qdrant_client import QdrantClient, models

ROOT = Path(__file__).resolve().parents[1]
RETRIEVAL_PATH = ROOT / "api" / "retrieval.py"

DIM = 32


class HashEmbeddings(Embeddings):
    """Deterministic bag-of-words embedding: same words -> close vectors."""

    def _vec(self, text):
        v = [0.0] * DIM
        for word in text.lower().split():
            h = int(hashlib.md5(word.encode()).hexdigest(), 16)
            v[h % DIM] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)


def _docs(n=30):
    docs = [
        Document(page_content=f"Narrative paragraph {i} about the company business and risk factors.",
                 metadata={"page": i + 1, "type": "text"})
        for i in range(n)
    ]
    # One rare-token chunk that bm25 should find even though dense ranks it low.
    docs.append(Document(page_content="EBITDA FY26 2,090.61 million KPI table",
                         metadata={"page": 147, "type": "table"}))
    return docs


@pytest.fixture(scope="module")
def retrieval():
    spec = importlib.util.spec_from_file_location("api_retrieval_hybrid", RETRIEVAL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def sparse(retrieval):
    from langchain_qdrant import FastEmbedSparse
    return FastEmbedSparse(model_name=retrieval.SPARSE_MODEL)


@pytest.fixture()
def client():
    return QdrantClient(":memory:")


def _unnamed_collection(client, name, emb):
    """Legacy/prod/exp_hdr_ layout: one unnamed dense vector."""
    from langchain_qdrant import QdrantVectorStore
    client.create_collection(name, vectors_config=models.VectorParams(
        size=DIM, distance=models.Distance.COSINE))
    store = QdrantVectorStore(client=client, collection_name=name, embedding=emb)
    store.add_documents(_docs())
    return store


def _hybrid_collection(client, name, emb, sparse, retrieval):
    """exp_hyb_ layout via the shared ingest helper."""
    from langchain_qdrant import QdrantVectorStore
    kwargs = retrieval.hybrid_store_kwargs(sparse)
    client.create_collection(
        name,
        vectors_config={retrieval.DENSE_VECTOR_NAME: models.VectorParams(
            size=DIM, distance=models.Distance.COSINE)},
        sparse_vectors_config={retrieval.SPARSE_VECTOR_NAME: models.SparseVectorParams(
            modifier=models.Modifier.IDF)},
    )
    # sparse_vector_params only applies when the store creates the collection
    kwargs.pop("sparse_vector_params")
    store = QdrantVectorStore(client=client, collection_name=name, embedding=emb, **kwargs)
    store.add_documents(_docs())
    return store


def _use(retrieval, monkeypatch, client, emb, sparse=None, mode=None):
    monkeypatch.setattr(retrieval, "_get_qdrant_client", lambda: client)
    monkeypatch.setattr(retrieval, "_get_embeddings", lambda: emb)
    if sparse is not None:
        monkeypatch.setattr(retrieval, "_get_sparse_embeddings", lambda: sparse)
    monkeypatch.delenv("RETRIEVAL_TOP_K", raising=False)
    monkeypatch.setenv("ENABLE_RERANKER", "false")  # raw hybrid; the reranker default (D-042) has its own tests
    monkeypatch.setenv("QUERY_REWRITE", "false")  # these tests pin the raw retriever; rewrite has its own tests
    if mode is None:
        monkeypatch.delenv("RETRIEVAL_MODE", raising=False)
    else:
        monkeypatch.setenv("RETRIEVAL_MODE", mode)


# --- mode flag -----------------------------------------------------------------

def test_mode_flag_accepts_dense_and_hybrid_and_refuses_others(retrieval, monkeypatch):
    monkeypatch.delenv("RETRIEVAL_MODE", raising=False)
    assert retrieval._retrieval_mode() == "dense"
    monkeypatch.setenv("RETRIEVAL_MODE", "Hybrid ")
    assert retrieval._retrieval_mode() == "hybrid"
    monkeypatch.setenv("RETRIEVAL_MODE", "sparse")
    with pytest.raises(ValueError, match="sparse"):
        retrieval._retrieval_mode()


def test_hybrid_constants_match_d035(retrieval):
    assert retrieval.DENSE_VECTOR_NAME == "dense"
    assert retrieval.SPARSE_VECTOR_NAME == "sparse"
    assert retrieval.SPARSE_MODEL == "Qdrant/bm25"
    assert retrieval.HYBRID_PREFETCH_K == 24
    assert retrieval.DEFAULT_K == 8          # dense MMR k (prod, unchanged)
    assert retrieval.HYBRID_TOP_K == 12      # R-012 kept (Run 3, D-037)


# --- dense on unnamed and named vectors ------------------------------------------

def test_dense_works_on_unnamed_vector_collection(retrieval, monkeypatch, client):
    emb = HashEmbeddings()
    _unnamed_collection(client, "exp_hdr_Test", emb)
    _use(retrieval, monkeypatch, client, emb)

    retriever = retrieval.get_retriever("Test", collection="exp_hdr_Test")
    assert retriever.search_type == "mmr"
    assert retriever.search_kwargs == {"k": 8, "fetch_k": 24, "lambda_mult": 0.6}
    assert retriever.vectorstore.vector_name == ""
    docs = retriever.invoke("company business risk factors")
    assert len(docs) == 8


def test_dense_works_on_named_vector_collection(retrieval, monkeypatch, client, sparse):
    emb = HashEmbeddings()
    _hybrid_collection(client, "exp_hyb_Test", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb)

    retriever = retrieval.get_retriever("Test", collection="exp_hyb_Test")
    assert retriever.search_type == "mmr"
    assert retriever.vectorstore.vector_name == "dense"
    docs = retriever.invoke("company business risk factors")
    assert len(docs) == 8


# --- hybrid ----------------------------------------------------------------------

def test_hybrid_prefetches_24_each_fuses_rrf_returns_plain_top_8(
        retrieval, monkeypatch, client, sparse):
    emb = HashEmbeddings()
    _hybrid_collection(client, "exp_hyb_Test", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")
    monkeypatch.setenv("RETRIEVAL_TOP_K", "8")  # the Run 2 setting (D-035)

    calls = []
    real = client.query_points

    def spy(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(client, "query_points", spy)

    docs = retrieval.search("Test", "EBITDA FY26", collection="exp_hyb_Test")

    assert len(calls) == 1
    call = calls[0]
    assert call["limit"] == 8
    assert isinstance(call["query"], models.FusionQuery)
    assert call["query"].fusion == models.Fusion.RRF
    branches = {p.using: p for p in call["prefetch"]}
    assert set(branches) == {"dense", "sparse"}
    assert all(p.limit == 24 for p in branches.values())
    assert isinstance(branches["sparse"].query, models.SparseVector)
    # plain top-k: both branches are plain nearest queries, no MMR (NearestQuery(mmr=...))
    assert isinstance(branches["dense"].query, list)
    assert not any(isinstance(p.query, models.NearestQuery) for p in call["prefetch"])

    assert len(docs) == 8
    assert all(isinstance(d, Document) for d in docs)
    # metadata shape matches the dense path (eval reads _id, page, type)
    assert all("_id" in d.metadata and "page" in d.metadata for d in docs)
    # the rare-token table chunk comes back through the bm25 branch
    assert any(d.metadata["page"] == 147 for d in docs)


class _Cfg:
    def __init__(self, vectors, sparse=None):
        self.config = type("C", (), {"params": type("P", (), {
            "vectors": vectors, "sparse_vectors": sparse})()})()


class _CfgClient:
    def __init__(self, cfg):
        self.cfg = cfg

    def get_collection(self, name):
        return self.cfg


# --- R-012: RETRIEVAL_TOP_K (D-037) ------------------------------------------------

def _spy(monkeypatch, client):
    calls = []
    real = client.query_points
    monkeypatch.setattr(client, "query_points", lambda *a, **kw: calls.append(kw) or real(*a, **kw))
    return calls


def test_retrieval_top_k_sets_the_hybrid_limit_not_the_prefetch(retrieval, monkeypatch, client, sparse):
    emb = HashEmbeddings()
    _hybrid_collection(client, "exp_hyb_Test", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")
    monkeypatch.setenv("RETRIEVAL_TOP_K", "12")
    calls = _spy(monkeypatch, client)
    docs = retrieval.search("Test", "EBITDA FY26", collection="exp_hyb_Test")
    assert calls[0]["limit"] == 12
    assert all(p.limit == 24 for p in calls[0]["prefetch"])
    assert len(docs) == 12


def test_retrieval_top_k_defaults_to_12(retrieval, monkeypatch):
    # R-012 keep rule passed in Run 3 (+8.8 pp), so hybrid's default is 12.
    monkeypatch.delenv("RETRIEVAL_TOP_K", raising=False)
    assert retrieval._top_k() == 12
    monkeypatch.setenv("RETRIEVAL_TOP_K", " 8 ")
    assert retrieval._top_k() == 8


@pytest.mark.parametrize("value", ["0", "-1", "25", "abc", "12.5"])
def test_retrieval_top_k_refuses_invalid_values(retrieval, monkeypatch, value):
    monkeypatch.setenv("RETRIEVAL_TOP_K", value)
    with pytest.raises(ValueError, match="RETRIEVAL_TOP_K"):
        retrieval._top_k()


def test_dense_mode_ignores_retrieval_top_k(retrieval, monkeypatch, client):
    emb = HashEmbeddings()
    _unnamed_collection(client, "exp_hdr_Test", emb)
    _use(retrieval, monkeypatch, client, emb, mode="dense")
    monkeypatch.setenv("RETRIEVAL_TOP_K", "12")
    docs = retrieval.search("Test", "EBITDA FY26", collection="exp_hdr_Test")
    assert len(docs) == 8  # prod's dense MMR k=8 is unchanged (R-012)


@pytest.mark.parametrize("vectors, sparse, expected", [
    (models.VectorParams(size=DIM, distance=models.Distance.COSINE), None, ("", False)),
    ({"": models.VectorParams(size=DIM, distance=models.Distance.COSINE)}, None, ("", False)),
    ({"dense": models.VectorParams(size=DIM, distance=models.Distance.COSINE)},
     {"sparse": models.SparseVectorParams(modifier=models.Modifier.IDF)}, ("dense", True)),
])
def test_vector_layout_reads_unnamed_and_named_configs(retrieval, vectors, sparse, expected):
    assert retrieval._vector_layout(_CfgClient(_Cfg(vectors, sparse)), "c") == expected


def test_vector_layout_is_read_once_per_collection(retrieval):
    calls = []

    class Counting(_CfgClient):
        def get_collection(self, name):
            calls.append(name)
            return self.cfg

    client = Counting(_Cfg(models.VectorParams(size=DIM, distance=models.Distance.COSINE)))
    for _ in range(3):
        retrieval._vector_layout(client, "exp_hdr_X")
    assert calls == ["exp_hdr_X"]


def test_vector_layout_refuses_named_vectors_without_dense(retrieval):
    cfg = _Cfg({"other": models.VectorParams(size=DIM, distance=models.Distance.COSINE)})
    with pytest.raises(ValueError, match="no 'dense'"):
        retrieval._vector_layout(_CfgClient(cfg), "c")


def test_hybrid_refuses_collection_without_sparse_vector(retrieval, monkeypatch, client, sparse):
    emb = HashEmbeddings()
    _unnamed_collection(client, "exp_hdr_Test", emb)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")

    with pytest.raises(ValueError, match="sparse"):
        retrieval.search("Test", "EBITDA FY26", collection="exp_hdr_Test")


def test_hybrid_retriever_works_inside_the_rag_chain(retrieval, monkeypatch, client, sparse):
    from langchain_core.messages import AIMessage
    from langchain_core.runnables import RunnableLambda

    emb = HashEmbeddings()
    _hybrid_collection(client, "exp_hyb_Test", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")
    monkeypatch.setattr(retrieval, "_get_llm",
                        lambda: RunnableLambda(lambda p: AIMessage(content="ok")))

    result = retrieval.get_rag_chain("Test", collection="exp_hyb_Test").invoke(
        {"input": "EBITDA FY26", "chat_history": []})
    assert len(result["context"]) == 12  # hybrid default top 12 (R-012)


# --- sparse vectors and the ingest layout -------------------------------------------

def test_bm25_makes_sparse_vectors(sparse):
    vec = sparse.embed_query("EBITDA FY26 revenue")
    assert len(vec.indices) == len(vec.values) > 0
    docs = sparse.embed_documents(["EBITDA FY26 revenue", "registrar to the offer"])
    assert all(len(d.indices) > 0 for d in docs)


def test_ingest_layout_writes_named_dense_and_idf_sparse(retrieval, client, sparse):
    from langchain_qdrant import QdrantVectorStore

    emb = HashEmbeddings()
    store = QdrantVectorStore.from_documents(
        _docs(5), emb, location=":memory:", collection_name="exp_hyb_Ingest",
        **retrieval.hybrid_store_kwargs(sparse))
    info = store.client.get_collection("exp_hyb_Ingest").config.params

    assert set(info.vectors) == {"dense"}
    assert info.vectors["dense"].distance == models.Distance.COSINE
    assert set(info.sparse_vectors) == {"sparse"}
    assert info.sparse_vectors["sparse"].modifier == models.Modifier.IDF

    point = store.client.scroll("exp_hyb_Ingest", limit=1, with_vectors=True)[0][0]
    assert set(point.vector) == {"dense", "sparse"}
    assert len(point.vector["sparse"].indices) > 0


def test_chunk_ids_are_deterministic_uuids():
    import uuid
    import chatbot_agent

    ids = chatbot_agent.chunk_ids("exp_hyb_BLS Polymers Limited", 25, 3)
    assert ids == chatbot_agent.chunk_ids("exp_hyb_BLS Polymers Limited", 25, 3)
    assert len(set(ids)) == 3 and all(uuid.UUID(i) for i in ids)
    assert ids[0] == chatbot_agent.chunk_ids("exp_hyb_BLS Polymers Limited", 25, 1)[0]
    assert ids[0] != chatbot_agent.chunk_ids("exp_hyb_Other", 25, 1)[0]
    assert ids[0] != chatbot_agent.chunk_ids("exp_hyb_BLS Polymers Limited", 26, 1)[0]


def test_retried_batch_with_chunk_ids_does_not_duplicate_points():
    # Regression (Slice 4b): an upload that landed but reported a disconnect was
    # retried with fresh random ids, leaving 25 duplicate points in exp_hyb_BLS.
    import chatbot_agent
    from langchain_qdrant import QdrantVectorStore

    docs = _docs(5)
    ids = chatbot_agent.chunk_ids("exp_hyb_Retry", 0, len(docs))
    store = QdrantVectorStore.from_documents(
        docs, HashEmbeddings(), location=":memory:", collection_name="exp_hyb_Retry", ids=ids)
    store.add_documents(docs, ids=ids)  # the retry
    assert store.client.count("exp_hyb_Retry", exact=True).count == len(docs)


def test_chatbot_agent_uses_hybrid_layout_when_index_mode_is_hybrid(monkeypatch):
    import chatbot_agent

    monkeypatch.setenv("INDEX_MODE", "hybrid")
    kwargs = chatbot_agent._index_kwargs()
    assert kwargs["vector_name"] == "dense"
    assert kwargs["sparse_vector_name"] == "sparse"
    assert kwargs["sparse_vector_params"] == {"modifier": models.Modifier.IDF}

    monkeypatch.setenv("INDEX_MODE", "dense")
    assert chatbot_agent._index_kwargs() == {}

    monkeypatch.setenv("INDEX_MODE", "bogus")
    with pytest.raises(ValueError, match="bogus"):
        chatbot_agent._index_kwargs()


def test_new_qdrant_collection_gets_the_page_index(monkeypatch):
    """R-020b (D-067): a collection created by indexing gets the metadata.page index."""
    import chatbot_agent
    import langchain_qdrant
    import qdrant_client
    from api import retrieval

    created, indexed = [], []

    class FakeStore:
        @classmethod
        def from_documents(cls, docs, emb, **kw):
            created.append(kw["collection_name"])
            return "store"

    class FakeClient:
        def __init__(self, *a, **k):
            pass

    monkeypatch.setattr(chatbot_agent, "USE_QDRANT", True)
    monkeypatch.setattr(chatbot_agent, "QDRANT_URL", "https://example.invalid")
    monkeypatch.setattr(chatbot_agent, "_index_kwargs", lambda: {})
    monkeypatch.setattr(langchain_qdrant, "QdrantVectorStore", FakeStore)
    monkeypatch.setattr(qdrant_client, "QdrantClient", FakeClient)
    monkeypatch.setattr(retrieval, "ensure_page_index", lambda client, col: indexed.append((type(client), col)))
    out = chatbot_agent._get_vectorstore("v2_Alpha Ltd", object(), create=True, docs=["d"], ids=["i"])
    assert out == "store" and created == ["v2_Alpha Ltd"]
    assert indexed == [(FakeClient, "v2_Alpha Ltd")]


def test_page_index_failure_keeps_the_new_qdrant_store(monkeypatch, capsys):
    import chatbot_agent
    import langchain_qdrant
    import qdrant_client
    from api import retrieval

    class FakeStore:
        @classmethod
        def from_documents(cls, docs, emb, **kw):
            return "store"

    def boom(client, col):
        raise RuntimeError("timeout")

    monkeypatch.setattr(chatbot_agent, "USE_QDRANT", True)
    monkeypatch.setattr(chatbot_agent, "QDRANT_URL", "https://example.invalid")
    monkeypatch.setattr(chatbot_agent, "_index_kwargs", lambda: {})
    monkeypatch.setattr(langchain_qdrant, "QdrantVectorStore", FakeStore)
    monkeypatch.setattr(qdrant_client, "QdrantClient", lambda *a, **k: object())
    monkeypatch.setattr(retrieval, "ensure_page_index", boom)
    assert chatbot_agent._get_vectorstore("v2_Alpha Ltd", object(), create=True, docs=["d"]) == "store"
    assert "add_page_index.py" in capsys.readouterr().out

