"""R-006 / Slice 5: FlashRank reranker and probe cleanup (D-005, D-034, D-036).

Outcome (D-037): the reranker is dropped (latency over budget); the code stays
behind the flag, off by default.

Pinned behaviour:
* `ENABLE_RERANKER` is off by default; `true` turns on FlashRank
  `ms-marco-MiniLM-L-12-v2` (max_length 512); anything else is refused.
* The ranker is a module-level singleton (loaded once per process).
* With the reranker on, hybrid fetches the RRF top 24 and the reranker keeps
  the best 8 (D-036). The reranker only runs after hybrid: `ENABLE_RERANKER=true`
  with `RETRIEVAL_MODE=dense` is refused (no silent dense path, D-005).
* Peak RSS of a fresh process on the default query path (dense + bm25,
  reranker off, D-037) stays < 1,500 MB.
* `/diag` and `/bench` are no longer registered in `api/function_app.py`
  (Azure Functions answers an unregistered route with 404).

The real ranker is used where ordering is tested (model cached in
FLASHRANK_CACHE_PATH, default /tmp/flashrank_cache); those tests skip if the
model is not cached. No Qdrant Cloud, no LLM.
"""

import ast
import importlib.util
import os
from pathlib import Path

import pytest
from langchain_core.documents import Document
from qdrant_client import QdrantClient

from tests.test_hybrid_retrieval import HashEmbeddings, _hybrid_collection, _use

ROOT = Path(__file__).resolve().parents[1]
RETRIEVAL_PATH = ROOT / "api" / "retrieval.py"
FUNCTION_APP_PATH = ROOT / "api" / "function_app.py"


@pytest.fixture(scope="module")
def retrieval():
    spec = importlib.util.spec_from_file_location("api_retrieval_rerank", RETRIEVAL_PATH)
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


def _model_cached(retrieval):
    return (Path(retrieval._flashrank_cache_dir()) / retrieval.RERANK_MODEL).is_dir()


@pytest.fixture()
def real_ranker(retrieval):
    if not _model_cached(retrieval):
        pytest.skip("FlashRank model not cached; run scratch/fetch_flashrank.py once")
    return retrieval._get_ranker()


class KeywordRanker:
    """Deterministic stand-in: score = how many query words the passage contains."""

    def __init__(self):
        self.calls = []

    def rerank(self, request):
        self.calls.append(request)
        words = request.query.lower().split()
        out = []
        for p in request.passages:
            out.append({**p, "score": float(sum(w in p["text"].lower() for w in words))})
        return sorted(out, key=lambda p: p["score"], reverse=True)


# --- flag and constants --------------------------------------------------------

def test_reranker_flag_is_off_by_default_and_strict(retrieval, monkeypatch):
    monkeypatch.delenv("ENABLE_RERANKER", raising=False)
    assert retrieval._reranker_enabled() is False
    for value, expected in (("true", True), ("TRUE", True), ("1", True),
                            ("false", False), ("0", False), ("", False)):
        monkeypatch.setenv("ENABLE_RERANKER", value)
        assert retrieval._reranker_enabled() is expected, value
    monkeypatch.setenv("ENABLE_RERANKER", "maybe")
    with pytest.raises(ValueError, match="ENABLE_RERANKER"):
        retrieval._reranker_enabled()


def test_reranker_default_is_on_for_hybrid_and_off_for_dense(retrieval, monkeypatch):
    # D-042: kept after Run 9/9b. Unset = on for hybrid; dense has no reranker path
    # (D-005), so unset stays off there; an explicit value always wins.
    monkeypatch.delenv("ENABLE_RERANKER", raising=False)
    assert retrieval._reranker_for_mode("hybrid") is True
    assert retrieval._reranker_for_mode("dense") is False
    monkeypatch.setenv("ENABLE_RERANKER", "false")
    assert retrieval._reranker_for_mode("hybrid") is False
    monkeypatch.setenv("ENABLE_RERANKER", "true")
    assert retrieval._reranker_for_mode("hybrid") is True
    assert retrieval._reranker_for_mode("dense") is True  # explicit true; get_retriever refuses it


def test_hybrid_reranks_by_default_when_flag_unset(retrieval, monkeypatch, client, sparse):
    emb = HashEmbeddings()
    _hybrid_collection(client, "exp_hyb_Test", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")
    monkeypatch.delenv("ENABLE_RERANKER", raising=False)
    ranker = KeywordRanker()
    monkeypatch.setattr(retrieval, "_get_ranker", lambda: ranker)
    docs = retrieval.search("Test", "EBITDA FY26", collection="exp_hyb_Test")
    assert ranker.calls and len(docs) == 12
    assert all("rerank_score" in d.metadata for d in docs)


def test_dense_default_is_unchanged_with_flag_unset(retrieval, monkeypatch, client):
    _use(retrieval, monkeypatch, client, HashEmbeddings(), mode="dense")
    monkeypatch.delenv("ENABLE_RERANKER", raising=False)
    monkeypatch.setattr(retrieval, "_get_ranker",
                        lambda: pytest.fail("dense must not load the ranker"))
    class Store:
        def as_retriever(self, **kwargs):
            return kwargs

    monkeypatch.setattr(retrieval, "_vectorstore", lambda *a, **kw: Store())
    out = retrieval.get_retriever("Test", collection="exp_hdr_Test")  # builds, no refusal
    assert out is not None


def test_reranker_constants_match_d036(retrieval):
    assert retrieval.RERANK_MODEL == "ms-marco-MiniLM-L-12-v2"
    assert retrieval.RERANK_POOL_K == 24
    assert retrieval.RERANK_MAX_LENGTH == 512
    assert retrieval.DEFAULT_K == 8


# --- singleton -------------------------------------------------------------------

def test_ranker_is_a_module_level_singleton(retrieval, monkeypatch):
    import flashrank
    built = []

    class FakeRanker:
        def __init__(self, **kwargs):
            built.append(kwargs)

    monkeypatch.setattr(flashrank, "Ranker", FakeRanker)
    monkeypatch.setattr(retrieval, "_RANKER", None)
    first = retrieval._get_ranker()
    second = retrieval._get_ranker()
    assert first is second
    assert len(built) == 1
    assert built[0]["model_name"] == "ms-marco-MiniLM-L-12-v2"
    assert built[0]["max_length"] == 512
    monkeypatch.setattr(retrieval, "_RANKER", None)


# --- ordering ----------------------------------------------------------------------

def test_rerank_docs_orders_by_ranker_score_and_keeps_k(retrieval, monkeypatch):
    monkeypatch.setattr(retrieval, "_get_ranker", lambda: KeywordRanker())
    docs = [Document(page_content=f"filler text {i}", metadata={"page": i}) for i in range(20)]
    docs.insert(13, Document(page_content="EBITDA FY26 table", metadata={"page": 999}))
    out = retrieval.rerank_docs("EBITDA FY26", docs, k=8)
    assert len(out) == 8
    assert out[0].metadata["page"] == 999
    assert out[0].metadata["rerank_score"] == 2.0
    # input documents are not mutated
    assert "rerank_score" not in docs[13].metadata


def test_rerank_docs_handles_fewer_docs_than_k(retrieval, monkeypatch):
    monkeypatch.setattr(retrieval, "_get_ranker", lambda: KeywordRanker())
    docs = [Document(page_content="a", metadata={}), Document(page_content="b", metadata={})]
    assert len(retrieval.rerank_docs("a", docs, k=8)) == 2
    assert retrieval.rerank_docs("a", [], k=8) == []


def test_real_flashrank_puts_the_relevant_passage_first(retrieval, real_ranker):
    docs = [
        Document(page_content="The registrar to the offer is KFin Technologies Limited.", metadata={"page": 1}),
        Document(page_content="Risk factors: our business depends on monsoon rainfall.", metadata={"page": 2}),
        Document(page_content="EBITDA for Fiscal 2026 was Rs 4,659.55 lakhs and EBITDA margin 13.33%.",
                 metadata={"page": 3}),
        Document(page_content="The Book Running Lead Manager is Unistone Capital.", metadata={"page": 4}),
    ]
    out = retrieval.rerank_docs("What was the EBITDA for FY26?", docs, k=2)
    assert out[0].metadata["page"] == 3
    assert out[0].metadata["rerank_score"] >= out[1].metadata["rerank_score"]


# --- wired into hybrid ------------------------------------------------------------------

def test_hybrid_with_reranker_fetches_24_and_returns_reranked_8(
        retrieval, monkeypatch, client, sparse):
    emb = HashEmbeddings()
    _hybrid_collection(client, "exp_hyb_Test", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")
    monkeypatch.setenv("ENABLE_RERANKER", "true")
    monkeypatch.setenv("RETRIEVAL_TOP_K", "8")
    ranker = KeywordRanker()
    monkeypatch.setattr(retrieval, "_get_ranker", lambda: ranker)

    calls = []
    real = client.query_points
    monkeypatch.setattr(client, "query_points", lambda *a, **kw: calls.append(kw) or real(*a, **kw))

    docs = retrieval.search("Test", "EBITDA FY26", collection="exp_hyb_Test")

    assert len(calls) == 1 and calls[0]["limit"] == 24
    # Slice 5d (D-042): scored in length-sorted batches of 4 (24 -> 6 calls)
    assert len(ranker.calls) == 6 and all(len(c.passages) == 4 for c in ranker.calls)
    assert len(docs) == 8
    assert docs[0].metadata["page"] == 147  # the only chunk with both query words
    scores = [d.metadata["rerank_score"] for d in docs]
    assert scores == sorted(scores, reverse=True)
    # same Document shape as the plain hybrid path
    assert all("_id" in d.metadata and "page" in d.metadata for d in docs)


def test_reranker_keeps_retrieval_top_k(retrieval, monkeypatch, client, sparse):
    emb = HashEmbeddings()
    _hybrid_collection(client, "exp_hyb_Test", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")
    monkeypatch.setenv("ENABLE_RERANKER", "true")
    monkeypatch.setenv("RETRIEVAL_TOP_K", "12")
    monkeypatch.setattr(retrieval, "_get_ranker", lambda: KeywordRanker())
    docs = retrieval.search("Test", "EBITDA FY26", collection="exp_hyb_Test")
    assert len(docs) == 12


def test_hybrid_without_reranker_is_unchanged(retrieval, monkeypatch, client, sparse):
    emb = HashEmbeddings()
    _hybrid_collection(client, "exp_hyb_Test", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")
    monkeypatch.setenv("ENABLE_RERANKER", "false")  # explicit off (the default is on, D-042)
    monkeypatch.setattr(retrieval, "_get_ranker",
                        lambda: pytest.fail("ranker must not load when ENABLE_RERANKER is off"))
    calls = []
    real = client.query_points
    monkeypatch.setattr(client, "query_points", lambda *a, **kw: calls.append(kw) or real(*a, **kw))
    docs = retrieval.search("Test", "EBITDA FY26", collection="exp_hyb_Test")
    assert calls[0]["limit"] == 12 and len(docs) == 12  # hybrid default top 12 (R-012)
    assert all("rerank_score" not in d.metadata for d in docs)


def test_reranker_with_dense_mode_is_refused(retrieval, monkeypatch, client):
    _use(retrieval, monkeypatch, client, HashEmbeddings(), mode="dense")
    monkeypatch.setenv("ENABLE_RERANKER", "true")
    with pytest.raises(ValueError, match="RETRIEVAL_MODE=hybrid"):
        retrieval.get_retriever("Test", collection="exp_hdr_Test")


# --- memory ------------------------------------------------------------------------------

RSS_PROBE = r"""
import json, os, sys, psutil
sys.path.insert(0, sys.argv[1])
from api import retrieval
from langchain_core.documents import Document
emb = retrieval._get_embeddings()
sp = retrieval._get_sparse_embeddings()
passage = ("Restated consolidated statement of profit and loss | Fiscal 2026 | Fiscal 2025 | "
           "Revenue from operations 34,942.83 | EBITDA 4,659.55 | PAT 2,701.12 | ") * 12
query = "What was the EBITDA for FY26?"
emb.embed_query(query)
sp.embed_query(query)
for _ in range(3):
    emb.embed_query(query)
    sp.embed_query(query)
assert retrieval._reranker_enabled() is False
mi = psutil.Process().memory_info()
peak = getattr(mi, "peak_wset", None) or mi.rss
print(json.dumps({"rss_mb": mi.rss / 1e6, "peak_mb": peak / 1e6}))
"""


def test_peak_rss_of_default_query_path_is_under_1500_mb(retrieval):
    # Fresh process: the pytest process already holds memory from other tests.
    # Reranker off (D-037): with it on, one 24-chunk batch peaked ~2,000 MB.
    import json
    import subprocess
    import sys
    env = {**os.environ, "ENABLE_RERANKER": "false"}
    out = subprocess.run([sys.executable, "-c", RSS_PROBE, str(ROOT)],
                         capture_output=True, text=True, timeout=300, env=env)
    assert out.returncode == 0, out.stderr[-2000:]
    mem = json.loads(out.stdout.strip().splitlines()[-1])
    assert mem["peak_mb"] < 1500, f"peak {mem['peak_mb']:.0f} MB (RSS {mem['rss_mb']:.0f} MB)"


# --- probe cleanup -------------------------------------------------------------------------

def _function_app_routes_and_defs():
    tree = ast.parse(FUNCTION_APP_PATH.read_text(encoding="utf-8"))
    routes, defs = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            defs.add(node.name)
        if isinstance(node, ast.keyword) and node.arg == "route" and isinstance(node.value, ast.Constant):
            routes.add(node.value.value)
    return routes, defs


def test_diag_and_bench_routes_are_removed():
    routes, defs = _function_app_routes_and_defs()
    assert "diag" not in routes and "bench" not in routes
    assert "diag" not in defs and "bench" not in defs
    # the real routes survive
    assert {"ipos", "ipos/{ipo_name}", "chat"} <= routes


# --- Slice 5d: rewritten query, length-sorted batches of 4 (D-042) ----------------------

def test_rerank_batch_size_is_4(retrieval):
    assert retrieval.RERANK_BATCH_SIZE == 4


def test_rerank_docs_scores_in_length_sorted_batches_of_4(retrieval, monkeypatch):
    ranker = KeywordRanker()
    monkeypatch.setattr(retrieval, "_get_ranker", lambda: ranker)
    # 10 docs of strictly different lengths, shuffled
    lengths = [50, 5, 90, 20, 70, 10, 60, 30, 80, 40]
    docs = [Document(page_content="x" * n + " EBITDA", metadata={"n": n}) for n in lengths]
    retrieval.rerank_docs("EBITDA", docs, k=10)
    sizes = [len(c.passages) for c in ranker.calls]
    assert sizes == [4, 4, 2]
    seen = [len(p["text"]) for c in ranker.calls for p in c.passages]
    assert seen == sorted(seen)  # shortest first, so batches pad little


def test_rerank_docs_merges_batches_into_one_ranking(retrieval, monkeypatch):
    monkeypatch.setattr(retrieval, "_get_ranker", lambda: KeywordRanker())
    docs = [Document(page_content=f"{'filler ' * i}", metadata={"i": i}) for i in range(1, 10)]
    docs.append(Document(page_content="EBITDA FY26 " + "pad " * 30, metadata={"i": 99}))  # longest, last batch
    out = retrieval.rerank_docs("EBITDA FY26", docs, k=3)
    assert out[0].metadata["i"] == 99  # a winner in the last batch still ranks first
    scores = [d.metadata["rerank_score"] for d in out]
    assert scores == sorted(scores, reverse=True)


def test_rerank_docs_sends_ranker_the_query_it_is_given(retrieval, monkeypatch):
    ranker = KeywordRanker()
    monkeypatch.setattr(retrieval, "_get_ranker", lambda: ranker)
    retrieval.rerank_docs("rewritten query", [Document(page_content="a", metadata={})], k=1)
    assert {c.query for c in ranker.calls} == {"rewritten query"}


def test_reranker_scores_the_rewritten_query_and_keeps_top_12(
        retrieval, monkeypatch, client, sparse):
    emb = HashEmbeddings()
    _hybrid_collection(client, "exp_hyb_Test", emb, sparse, retrieval)
    _use(retrieval, monkeypatch, client, emb, sparse, mode="hybrid")
    monkeypatch.setenv("ENABLE_RERANKER", "true")
    monkeypatch.setenv("QUERY_REWRITE", "true")
    monkeypatch.setenv("RETRIEVAL_TOP_K", "12")
    ranker = KeywordRanker()
    monkeypatch.setattr(retrieval, "_get_ranker", lambda: ranker)

    original = "What was Test Limited's EBITDA for FY26?"
    docs = retrieval.search("Test", original, collection="exp_hyb_Test")

    expected = retrieval.rewrite_query(original, "Test")
    assert expected != original and "Test" not in expected
    assert ranker.calls, "reranker did not run"
    assert {c.query for c in ranker.calls} == {expected}  # never the original question
    assert sum(len(c.passages) for c in ranker.calls) == 24  # pool 24
    assert len(docs) == 12  # keep 12


RSS_PROBE_RERANK = r"""
import json, sys, psutil
sys.path.insert(0, sys.argv[1])
from api import retrieval
from langchain_core.documents import Document
emb = retrieval._get_embeddings()
sp = retrieval._get_sparse_embeddings()
passage = ("Restated consolidated statement of profit and loss | Fiscal 2026 | Fiscal 2025 | "
           "Revenue from operations 34,942.83 | EBITDA 4,659.55 | PAT 2,701.12 | ") * 12
query = retrieval.rewrite_query("What was Test Limited's EBITDA for FY26?", "Test")
emb.embed_query(query); sp.embed_query(query)
# 24 long (~600 token) chunks, the worst case for memory: 2 passes
docs = [Document(page_content=passage + str(i), metadata={"i": i}) for i in range(24)]
for _ in range(2):
    retrieval.rerank_docs(query, docs, 12)
mi = psutil.Process().memory_info()
peak = getattr(mi, "peak_wset", None) or mi.rss
print(json.dumps({"rss_mb": mi.rss / 1e6, "peak_mb": peak / 1e6}))
"""


def test_peak_rss_with_reranker_on_is_under_1500_mb(retrieval):
    if not _model_cached(retrieval):
        pytest.skip("FlashRank model not cached; run scratch/fetch_flashrank.py once")
    import json
    import subprocess
    import sys
    env = {**os.environ, "ENABLE_RERANKER": "true"}
    out = subprocess.run([sys.executable, "-c", RSS_PROBE_RERANK, str(ROOT)],
                         capture_output=True, text=True, timeout=600, env=env)
    assert out.returncode == 0, out.stderr[-2000:]
    mem = json.loads(out.stdout.strip().splitlines()[-1])
    assert mem["peak_mb"] < 1500, f"peak {mem['peak_mb']:.0f} MB (RSS {mem['rss_mb']:.0f} MB)"
