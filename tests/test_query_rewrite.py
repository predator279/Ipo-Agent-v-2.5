"""R-013 / Slice 5c: retrieval query rewrite (D-038).

Pinned behaviour:
* `QUERY_REWRITE` is on by default (kept after Run 8, D-040); `false` turns it off; anything else is refused.
* The search query drops the IPO's own name (built from `ipo_name`, "Limited"
  dropped, possessive and "(India)" forms tolerated) and expands `FYxx` to the
  RHP's year wordings. A peer's name is kept.
* Only the retrieval query changes: the answer model gets the original question.
* With the flag off the query reaches the retriever unchanged.

In-memory Qdrant, deterministic embeddings, real bm25 (cached); no LLM.
"""

import importlib.util
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from qdrant_client import QdrantClient

from tests.test_hybrid_retrieval import HashEmbeddings, _hybrid_collection, _use

ROOT = Path(__file__).resolve().parents[1]
RETRIEVAL_PATH = ROOT / "api" / "retrieval.py"


@pytest.fixture(scope="module")
def retrieval():
    spec = importlib.util.spec_from_file_location("api_retrieval_rewrite", RETRIEVAL_PATH)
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


# --- flag -----------------------------------------------------------------------

def test_query_rewrite_flag_is_on_by_default_and_strict(retrieval, monkeypatch):
    monkeypatch.delenv("QUERY_REWRITE", raising=False)
    assert retrieval._query_rewrite_enabled() is True
    for value, expected in (("true", True), ("1", True), ("", True), ("false", False), ("0", False), ("no", False)):
        monkeypatch.setenv("QUERY_REWRITE", value)
        assert retrieval._query_rewrite_enabled() is expected
    monkeypatch.setenv("QUERY_REWRITE", "sometimes")
    with pytest.raises(ValueError, match="QUERY_REWRITE"):
        retrieval._query_rewrite_enabled()


# --- own-name removal --------------------------------------------------------------

@pytest.mark.parametrize("ipo_name, question, gone", [
    ("BLS Polymers Limited", "What was BLS Polymers' revenue from operations in FY26?", ["BLS", "Polymers"]),
    ("Bombay Coated and Special Steels Limited",
     "What profit after tax did Bombay Coated and Special Steels report for FY26?", ["Bombay", "Steels"]),
    ("Crystal Crop Protection Limited", "What was Crystal Crop Protection's EBITDA for FY26?", ["Crystal", "Crop"]),
    ("HGS India Limited", "What was HGS (India)'s EBITDA for FY26?", ["HGS", "India"]),
    ("Mahanadi Coalfields Limited", "What was Mahanadi Coalfields' EBITDA margin for FY26?", ["Mahanadi"]),
    ("Mahanadi Coalfields Limited", "Who are the promoters of Mahanadi Coalfields Limited?", ["Mahanadi", "Limited"]),
])
def test_rewrite_drops_the_ipos_own_name(retrieval, ipo_name, question, gone):
    out = retrieval.rewrite_query(question, ipo_name)
    for word in gone:
        assert word.lower() not in out.lower(), out
    assert "the company" in out
    assert "'s'" not in out and "  " not in out


def test_rewrite_keeps_a_peers_name(retrieval):
    out = retrieval.rewrite_query(
        "How does Crystal Crop Protection's EBITDA margin compare with Bayer CropScience?",
        "Crystal Crop Protection Limited")
    assert "Bayer CropScience" in out
    assert "Crystal" not in out


def test_rewrite_is_case_insensitive_and_keeps_the_rest(retrieval):
    out = retrieval.rewrite_query("who is the registrar to the bls polymers issue?", "BLS Polymers Limited")
    assert out == "who is the registrar to the the company issue?"


# --- FY expansion -------------------------------------------------------------------

def test_rewrite_expands_fy_to_the_rhp_year_wordings(retrieval):
    out = retrieval.rewrite_query("What was HGS (India)'s EBITDA for FY26?", "HGS India Limited")
    for phrase in ("FY26", "Fiscal 2026", "2025-26", "March 31, 2026"):
        assert phrase in out, out


def test_rewrite_expands_every_fy_in_a_range(retrieval):
    out = retrieval.rewrite_query("What was the revenue CAGR from FY24 to FY26?", "BLS Polymers Limited")
    for phrase in ("Fiscal 2024", "2023-24", "March 31, 2024", "Fiscal 2026", "2025-26"):
        assert phrase in out, out


def test_rewrite_leaves_other_text_alone(retrieval):
    q = "What share of revenue came from the top ten customers in the six months ended September 30, 2026?"
    assert retrieval.rewrite_query(q, "Mahanadi Coalfields Limited") == q


# --- wired into retrieval ------------------------------------------------------------

class SpyEmbeddings(HashEmbeddings):
    def __init__(self):
        self.queries = []

    def embed_query(self, text):
        self.queries.append(text)
        return super().embed_query(text)


def test_flag_on_rewrites_the_dense_and_sparse_queries(retrieval, monkeypatch, client, sparse):
    emb = SpyEmbeddings()
    _hybrid_collection(client, "exp_hyb_HGS India Limited", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")
    monkeypatch.setenv("QUERY_REWRITE", "true")
    sparse_seen = []
    real_sparse = sparse.embed_query
    monkeypatch.setattr(sparse, "embed_query", lambda t: sparse_seen.append(t) or real_sparse(t))

    retrieval.search("HGS India Limited", "What was HGS (India)'s EBITDA for FY26?",
                     collection="exp_hyb_HGS India Limited")
    for q in (emb.queries[-1], sparse_seen[-1]):
        assert "HGS" not in q and "India" not in q
        assert "Fiscal 2026" in q and "2025-26" in q and "March 31, 2026" in q


def test_flag_off_leaves_the_query_unchanged(retrieval, monkeypatch, client, sparse):
    emb = SpyEmbeddings()
    _hybrid_collection(client, "exp_hyb_HGS India Limited", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")
    monkeypatch.setenv("QUERY_REWRITE", "false")
    q = "What was HGS (India)'s EBITDA for FY26?"
    retrieval.search("HGS India Limited", q, collection="exp_hyb_HGS India Limited")
    assert emb.queries[-1] == q


def test_answer_model_gets_the_original_question(retrieval, monkeypatch, client, sparse):
    emb = SpyEmbeddings()
    _hybrid_collection(client, "exp_hyb_HGS India Limited", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")
    monkeypatch.setenv("QUERY_REWRITE", "true")
    prompts = []

    def fake_llm(prompt):
        prompts.append(prompt.to_string())
        return AIMessage(content="ok")

    monkeypatch.setattr(retrieval, "_get_llm", lambda: RunnableLambda(fake_llm))
    q = "What was HGS (India)'s EBITDA for FY26?"
    result = retrieval.get_rag_chain("HGS India Limited", collection="exp_hyb_HGS India Limited").invoke(
        {"input": q, "chat_history": []})
    assert result["context"]                       # retrieval ran
    assert "HGS" not in emb.queries[-1]            # ...with the rewritten query
    assert q in prompts[-1]                        # answer prompt has the original question
    assert "Fiscal 2026 financial year" not in prompts[-1].split("Human:")[-1]
