"""R-003 contract for the shared `api/retrieval.py` (Slice 2b).

The slice moves retrieval, the singletons and the QA chain out of
`api/function_app.py` without changing behaviour, so these tests pin the parts
that must stay identical: dense MMR (k=8, fetch_k=24, lambda_mult=0.6), the
sanitised collection name, and the fact that prod chat now delegates here.
No Qdrant, embeddings model or LLM is touched.
"""

import ast
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RETRIEVAL_PATH = ROOT / "api" / "retrieval.py"
FUNCTION_APP_PATH = ROOT / "api" / "function_app.py"


@pytest.fixture(scope="module")
def retrieval():
    assert RETRIEVAL_PATH.exists(), "Slice 2b must add api/retrieval.py"
    spec = importlib.util.spec_from_file_location("api_retrieval", RETRIEVAL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _RecordingRetriever:
    def __init__(self, docs=None):
        self.docs = docs if docs is not None else [{"page_content": f"chunk {i}"} for i in range(8)]
        self.queries = []

    def invoke(self, query):
        self.queries.append(query)
        return self.docs


class _RecordingStore:
    def __init__(self, retriever=None):
        self.calls = []
        self.retriever = retriever or _RecordingRetriever()

    def as_retriever(self, **kwargs):
        self.calls.append(kwargs)
        return self.retriever


def _stub_backend(retrieval, monkeypatch, store):
    """Replace the Qdrant/embedding singletons and the vectorstore seam."""
    seen = {}

    def fake_vectorstore(collection, embeddings, client):
        seen.update(collection=collection, embeddings=embeddings, client=client)
        return store

    monkeypatch.setattr(retrieval, "_get_embeddings", lambda: "embeddings")
    monkeypatch.setattr(retrieval, "_get_qdrant_client", lambda: "client")
    monkeypatch.setattr(retrieval, "_vectorstore", fake_vectorstore)
    monkeypatch.delenv("RETRIEVAL_MODE", raising=False)
    return seen


def test_module_exposes_the_shared_surface(retrieval):
    for name in (
        "get_rag_chain",
        "get_retriever",
        "search",
        "collection_name",
        "_safe_name",
        "_get_embeddings",
        "_get_qdrant_client",
    ):
        assert callable(getattr(retrieval, name, None)), f"missing retrieval.{name}"
    assert (retrieval.DEFAULT_K, retrieval.DEFAULT_FETCH_K, retrieval.DEFAULT_LAMBDA_MULT) == (8, 24, 0.6)


def test_collection_name_matches_prod_safe_name(retrieval):
    assert retrieval._safe_name("BLS Polymers Limited") == "BLS Polymers Limited"
    assert retrieval._safe_name("A/B:C Ltd.") == "ABC Ltd"
    assert retrieval.collection_name("BLS Polymers Limited") == "BLS Polymers Limited"
    # eval passes a frozen collection through untouched
    assert (
        retrieval.collection_name("BLS Polymers Limited", "exp_base_BLS Polymers Limited")
        == "exp_base_BLS Polymers Limited"
    )


def test_dense_retriever_keeps_prod_mmr_settings(retrieval, monkeypatch):
    store = _RecordingStore()
    seen = _stub_backend(retrieval, monkeypatch, store)

    retrieval.get_retriever("BLS Polymers Limited")

    assert seen == {
        "collection": "BLS Polymers Limited",
        "embeddings": "embeddings",
        "client": "client",
    }
    assert store.calls == [
        {"search_type": "mmr", "search_kwargs": {"k": 8, "fetch_k": 24, "lambda_mult": 0.6}}
    ]


def test_search_returns_top_k_chunks_for_the_query(retrieval, monkeypatch):
    retriever = _RecordingRetriever(docs=[{"page_content": "p88"}] * 8)
    captured = {}

    def fake_get_retriever(ipo_name, collection=None):
        captured.update(ipo_name=ipo_name, collection=collection)
        return retriever

    monkeypatch.setattr(retrieval, "get_retriever", fake_get_retriever)

    docs = retrieval.search(
        "Crystal Crop Protection Limited",
        "What was EBITDA for FY26?",
        "exp_base_Crystal Crop Protection Limited",
    )

    assert docs == retriever.docs
    assert len(docs) == 8
    assert retriever.queries == ["What was EBITDA for FY26?"]
    assert captured == {
        "ipo_name": "Crystal Crop Protection Limited",
        "collection": "exp_base_Crystal Crop Protection Limited",
    }


def test_unknown_retrieval_mode_fails_loudly(retrieval, monkeypatch):
    # D-005: no silent dense-only fallback. 'hybrid' arrives in Slice 4.
    monkeypatch.setenv("RETRIEVAL_MODE", "hybrid")
    with pytest.raises(ValueError, match="hybrid"):
        retrieval.get_retriever("BLS Polymers Limited")


def test_function_app_delegates_retrieval_to_shared_module():
    tree = ast.parse(FUNCTION_APP_PATH.read_text(encoding="utf-8"))

    definitions = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    for moved in ("get_rag_chain", "_safe_name", "_get_qdrant_client", "_get_embeddings"):
        assert moved not in definitions, f"api/function_app.py must not define {moved}"

    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.endswith("retrieval"):
            imported.update(alias.name for alias in node.names)
    assert "get_rag_chain" in imported, "api/function_app.py must import the shared chain"

    routes = {
        kw.value.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for kw in node.keywords
        if kw.arg == "route" and isinstance(kw.value, ast.Constant)
    }
    assert "chat" in routes, "/api/chat route must survive the extraction"
