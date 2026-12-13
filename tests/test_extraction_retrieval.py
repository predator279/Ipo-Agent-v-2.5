"""R-016 (D-053, D-054): parameter extraction on the shared RAG pipeline.

Shared hybrid search with no reranker and no query rewrite; Gemini-only model
routing. No Qdrant or LLM contact: fakes only.
"""

import importlib.util
from pathlib import Path

import pytest
from langchain_core.documents import Document

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def retrieval():
    spec = importlib.util.spec_from_file_location("api_retrieval_r016", ROOT / "api" / "retrieval.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def extractor():
    import ipo_extractor
    return ipo_extractor


@pytest.fixture(scope="module")
def tools():
    import agents.tools
    return agents.tools


# ── api/retrieval.hybrid_search ──────────────────────────────────────────────

def test_hybrid_search_has_no_reranker_and_no_rewrite(retrieval, monkeypatch):
    seen = {}

    class FakeRetriever:
        k = None

        def invoke(self, query):
            seen["query"], seen["k"] = query, self.k
            return ["doc"]

    def fake_hybrid(collection, rerank=False):
        seen["collection"], seen["rerank"] = collection, rerank
        return FakeRetriever()

    monkeypatch.setattr(retrieval, "_hybrid_retriever", fake_hybrid)
    monkeypatch.setenv("QUERY_REWRITE", "true")      # must not matter here
    monkeypatch.setenv("ENABLE_RERANKER", "true")    # must not matter here
    q = "Restated Summary Statement of Profit and Loss FY26 BLS Polymers Limited"
    assert retrieval.hybrid_search("v2_BLS Polymers Limited", q, k=6) == ["doc"]
    assert seen == {"collection": "v2_BLS Polymers Limited", "rerank": False, "query": q, "k": 6}


# ── ipo_extractor search routing ─────────────────────────────────────────────

class FakeStore:
    collection_name = "v2_Alpha Ltd"

    def __init__(self):
        self.calls = []

    def similarity_search(self, query, k):
        self.calls.append((query, k))
        return [Document(page_content=f"dense:{query}")]


def _docs(*items):
    return [Document(page_content=t, metadata={"type": ty}) for t, ty in items]


def test_context_uses_hybrid_search_with_stage_k_dedup_and_tables_first(extractor, monkeypatch):
    store, calls = FakeStore(), []
    results = {
        "q1": _docs(("text A", "text"), ("table B", "table")),
        "q2": _docs(("table B", "table"), ("text C", "text")),
    }

    def fake_hybrid(collection, query, k):
        calls.append((collection, query, k))
        return results[query]

    monkeypatch.setattr(extractor, "_current_vs", store)
    monkeypatch.setattr(extractor, "_is_hybrid_collection", lambda name: True)
    monkeypatch.setattr(extractor, "_hybrid_search", fake_hybrid)
    ctx = extractor._get_context_for_queries(["q1", "q2"], k_per_query=6)
    assert calls == [("v2_Alpha Ltd", "q1", 6), ("v2_Alpha Ltd", "q2", 6)]
    assert store.calls == []                      # no langchain similarity_search
    assert ctx.split("\n\n---\n\n") == ["table B", "text A", "text C"]


def test_vectorstore_search_tool_uses_hybrid_k8(extractor, monkeypatch):
    calls = []
    monkeypatch.setattr(extractor, "_current_vs", FakeStore())
    monkeypatch.setattr(extractor, "_is_hybrid_collection", lambda name: True)
    monkeypatch.setattr(extractor, "_hybrid_search",
                        lambda c, q, k: calls.append((c, q, k)) or _docs(("x", "text")))
    assert extractor.vectorstore_search.invoke({"query": "lot size"}) == "x"
    assert calls == [("v2_Alpha Ltd", "lot size", extractor.EXTRACTION_K)]


def test_dense_only_collection_is_searched_dense_with_a_log_line(extractor, monkeypatch, capsys):
    store = FakeStore()
    monkeypatch.setattr(extractor, "_current_vs", store)
    monkeypatch.setattr(extractor, "_is_hybrid_collection", lambda name: False)
    monkeypatch.setattr(extractor, "_hybrid_search",
                        lambda *a: pytest.fail("hybrid search on a dense-only collection"))
    extractor._get_context_for_queries(["q1"], k_per_query=5)
    assert store.calls == [("q1", 5)]
    assert "dense-only" in capsys.readouterr().out


# ── get_llm routing (D-053) ──────────────────────────────────────────────────

class FakeGemini:
    keys = []

    def __init__(self, model=None, google_api_key=None, **kw):
        self.model = model
        FakeGemini.keys.append(google_api_key)

    def with_fallbacks(self, fallbacks):
        return ("gemini", self.model, [f.model for f in fallbacks])


class FakeGroq:
    def __init__(self, model=None, **kw):
        self.model = model


@pytest.fixture
def routed(tools, monkeypatch):
    monkeypatch.setattr(tools, "ChatGoogleGenerativeAI", FakeGemini)
    monkeypatch.setattr(tools, "ChatGroq", FakeGroq)
    monkeypatch.setattr(tools, "ChatOpenAI", lambda **kw: pytest.fail("Mistral/OpenRouter used"))
    monkeypatch.setenv("GEMINI_API_KEY", "g" * 39)
    monkeypatch.setenv("GEMINI_API_KEY2", "x" * 39)
    monkeypatch.setattr(FakeGemini, "keys", [])
    monkeypatch.setenv("GROQ_API_KEY", "groq-key-for-tests")
    monkeypatch.setenv("MISTRAL_API_KEY", "mistral-key-for-tests")
    return tools


def test_extraction_is_35_then_31_only(routed):
    assert routed.get_llm(purpose="extraction", temperature=0) == (
        "gemini", "gemini-3.5-flash-lite", ["gemini-3.1-flash-lite"])


def test_chat_is_31_then_35_only(routed):
    assert routed.get_llm(purpose="chat", temperature=0.1) == (
        "gemini", "gemini-3.1-flash-lite", ["gemini-3.5-flash-lite"])


def test_sentiment_keeps_groq_gpt_oss(routed):
    llm = routed.get_llm(purpose="sentiment", temperature=0)
    assert isinstance(llm, FakeGroq) and llm.model == "openai/gpt-oss-120b"


def test_extraction_uses_key2_for_both_models(routed):
    # D-060: extraction runs on GEMINI_API_KEY2 so it never spends the live chat key's quota.
    routed.get_llm(purpose="extraction", temperature=0)
    assert FakeGemini.keys == ["x" * 39, "x" * 39]


def test_chat_keeps_key1(routed):
    routed.get_llm(purpose="chat", temperature=0.1)
    assert FakeGemini.keys == ["g" * 39, "g" * 39]


def test_extraction_without_key2_falls_back_to_key1_with_a_warning(routed, monkeypatch, caplog):
    monkeypatch.delenv("GEMINI_API_KEY2")
    with caplog.at_level("WARNING"):
        routed.get_llm(purpose="extraction", temperature=0)
    assert FakeGemini.keys == ["g" * 39, "g" * 39]
    assert "GEMINI_API_KEY2" in caplog.text


def test_extraction_without_gemini_key_fails_loudly(routed, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.delenv("GEMINI_API_KEY2")
    with pytest.raises(RuntimeError):
        routed.get_llm(purpose="extraction")


# ── before/after check helpers (eval/extraction_field_recall.py) ─────────────

def test_field_recall_figure_and_match_ignore_grouping():
    from eval.extraction_field_recall import figure_of, found_in, merged_context
    assert figure_of("Rs 1,06,981.20 million") == "106981.20"
    assert figure_of("13.33%") == "13.33%"
    assert figure_of("Not disclosed") is None
    assert found_in("106981.20", "PAT 106,981.20 (₹ million)")
    assert not found_in("13.33%", "EBITDA margin 13.42%")
    docs = {"q1": [Document(page_content="a"), Document(page_content="b")],
            "q2": [Document(page_content="b"), Document(page_content="c")]}
    assert merged_context(lambda q, k: docs[q], ["q1", "q2"]) == "a\nb\nc"


# ── D-055: targeted stage queries, 8 chunks per query ────────────────────────

class _StopAfterContext(Exception):
    pass


def _stage_call(extractor, monkeypatch, stage):
    seen = {}

    def fake_ctx(queries, k_per_query=6):
        seen["queries"], seen["k"] = list(queries), k_per_query
        raise _StopAfterContext

    monkeypatch.setattr(extractor, "_get_context_for_queries", fake_ctx)
    with pytest.raises(_StopAfterContext):
        stage(object(), "Alpha Ltd")
    return seen


def test_financials_stage_uses_short_one_field_queries_at_k8(extractor, monkeypatch):
    seen = _stage_call(extractor, monkeypatch, extractor._extract_financials_and_metrics)
    assert seen == {"queries": list(extractor.FINANCIAL_QUERIES), "k": 8}
    assert len(seen["queries"]) == 10
    assert all(len(q.split()) <= 10 for q in seen["queries"])  # the old ones were 14-17 words
    assert "Total Borrowings" in seen["queries"] and "Revenue from Operations" in seen["queries"]


def test_offer_stage_keeps_its_queries_at_k8(extractor, monkeypatch):
    seen = _stage_call(extractor, monkeypatch, extractor._extract_offer_and_basic)
    assert seen["k"] == 8 and seen["queries"] == list(extractor.OFFER_QUERIES)
    assert seen["queries"][1] == "Objects of the Offer Requirements of Funds Net Proceeds"


def test_management_stage_uses_short_queries_at_k8(extractor, monkeypatch):
    seen = _stage_call(extractor, monkeypatch, extractor._extract_management_and_promoters)
    assert seen == {"queries": list(extractor.MANAGEMENT_QUERIES), "k": 8}
    assert "Our Promoters" in seen["queries"] and "Key Managerial Personnel" in seen["queries"]
    assert len(seen["queries"]) == 7 and all(len(q.split()) <= 10 for q in seen["queries"])


def test_risk_stage_uses_short_queries_at_k8(extractor, monkeypatch):
    # R-018 (D-062): set (c) of the no-LLM coverage check
    from eval.risk_coverage import SHORT_QUERIES
    seen = _stage_call(extractor, monkeypatch, extractor._extract_risks)
    assert seen == {"queries": list(extractor.RISK_QUERIES), "k": 8}
    assert list(extractor.RISK_QUERIES) == SHORT_QUERIES


def test_risk_stage_returns_a_list_even_on_bad_replies(extractor, monkeypatch):
    monkeypatch.setattr(extractor, "_get_context_for_queries", lambda q, k_per_query=6: "ctx")

    class LLM:
        def __init__(self, reply):
            self.reply = reply

        def invoke(self, m):
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply
    assert extractor._extract_risks(LLM('[{"category": "Financial Risks", "description": "x"}]'), "A") == [
        {"category": "Financial Risks", "description": "x"}]
    assert extractor._extract_risks(LLM('{"a": 1}'), "A") == []
    assert extractor._extract_risks(LLM(RuntimeError("429")), "A") == []


def test_strengths_stage_uses_topic_queries_at_k8(extractor, monkeypatch):
    # R-019 (D-063): set (d) of the no-LLM strengths coverage check
    from eval.risk_coverage import STRENGTH_TOPIC_QUERIES
    seen = _stage_call(extractor, monkeypatch, extractor._extract_strengths)
    assert seen == {"queries": list(extractor.STRENGTH_QUERIES), "k": 8}
    assert list(extractor.STRENGTH_QUERIES) == STRENGTH_TOPIC_QUERIES


def test_strengths_stage_returns_a_list_even_on_bad_replies(extractor, monkeypatch):
    monkeypatch.setattr(extractor, "_get_context_for_queries", lambda q, k_per_query=6: "ctx")

    class LLM:
        def __init__(self, reply):
            self.reply = reply

        def invoke(self, m):
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply
    ok = '[{"category": "Financial Strengths", "description": "x"}]'
    assert extractor._extract_strengths(LLM(ok), "A") == [{"category": "Financial Strengths", "description": "x"}]
    assert extractor._extract_strengths(LLM('{"a": 1}'), "A") == []
    assert extractor._extract_strengths(LLM(RuntimeError("429")), "A") == []


def test_risk_and_strength_prompts_require_third_person():
    # D-064: the RHP is written as "we"; the profile must say "The company"
    import ipo_extractor as ex
    for prompt in (ex.RISK_FACTORS_PROMPT, ex.STRENGTHS_PROMPT):
        assert "third person" in prompt
        assert "The company" in prompt
        assert '"we"' in prompt and '"our"' in prompt and '"us"' in prompt


def test_promoter_names_from_golden_answers():
    from eval.extraction_field_recall import promoter_names
    assert promoter_names("Vijaykumar Himatrai Gupta, Nitin Vijaykumar Gupta and Bhawna Gupta. They hold 70%") == [
        "Vijaykumar Himatrai Gupta", "Nitin Vijaykumar Gupta", "Bhawna Gupta"]
    assert promoter_names("The President of India, acting through the Ministry of Coal") == ["President of India"]
