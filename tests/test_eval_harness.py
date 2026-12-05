"""Slice 2c: eval-harness contract tests.

No network, no Qdrant, no LLM calls: the evaluators are pure functions and the
model pinning is exercised through a stub chat-model class (D-011).
"""

import json
import os

import pytest

from eval import evaluators as ev
from eval import run_eval


class Doc:
    """Minimal stand-in for a LangChain Document."""

    def __init__(self, page=None, **meta):
        self.metadata = dict(meta) if page is None else {"page": page, **meta}


def _item(**overrides):
    base = {
        "id": "X-01",
        "ipo_name": "BLS Polymers Limited",
        "symbol": "BLSPOLY",
        "collection": "exp_base_BLS Polymers Limited",
        "split": "tuning",
        "type": "numeric",
        "question": "What was revenue in FY26?",
        "expected_answer": "Rs 34,942.83 lakhs",
        "page_ref": [89],
        "status": "VERIFIED",
    }
    base.update(overrides)
    return base


# --- golden-set gate -------------------------------------------------------


def test_refuses_unverified_items():
    items = [_item(), _item(id="X-02", status="UNVERIFIED")]
    with pytest.raises(run_eval.UnverifiedGoldenSet) as err:
        run_eval.select_items(items, mode="baseline")
    assert "X-02" in str(err.value)


def test_selects_tuning_by_default_and_holdout_by_mode():
    items = [_item(id="A", split="tuning"), _item(id="B", split="holdout")]

    assert [i["id"] for i in run_eval.select_items(items, mode="baseline")] == ["A"]
    assert [i["id"] for i in run_eval.select_items(items, mode="holdout")] == ["B"]


def test_real_golden_set_splits_and_verification():
    items = run_eval.load_items()

    assert len(items) == 100
    assert len(run_eval.select_items(items, mode="baseline")) == 80
    assert len(run_eval.select_items(items, mode="holdout")) == 20


# --- mode -> frozen collection prefix --------------------------------------


def test_mode_to_prefix_map():
    assert ev.prefix_for_mode("baseline") == "exp_base_"
    assert ev.prefix_for_mode("hybrid") == "exp_hyb_"
    assert ev.prefix_for_mode("rerank") == "exp_hyb_"  # reranker runs on the hybrid index
    assert ev.prefix_for_mode("full_parse") == "exp_parse_"
    assert ev.prefix_for_mode("table_parse") == "exp_tbl_"  # Slice 6g table index
    assert ev.prefix_for_mode("baseline", override="exp_custom") == "exp_custom"


def test_unknown_mode_is_rejected():
    with pytest.raises(ValueError):
        ev.prefix_for_mode("dense_only")


# --- numeric evaluator -----------------------------------------------------


def test_numeric_match_accepts_equivalent_figure():
    result = ev.numeric_match_py(
        "Revenue from operations was Rs 34,942.83 lakhs in FY26 (page 89).",
        "Rs 34,942.83 lakhs",
    )
    assert result["score"] == 1.0


def test_numeric_match_ignores_page_citations():
    result = ev.numeric_match_py(
        "Revenue was Rs 34,942.83 lakhs (page 120).", "Rs 34,942.83 lakhs"
    )
    assert result["score"] == 1.0


def test_numeric_match_rejects_wrong_fiscal_year():
    result = ev.numeric_match_py(
        "Revenue was Rs 34,942.83 lakhs in FY25.", "Rs 34,942.83 lakhs in FY26"
    )
    assert result["score"] == 0.0
    assert "FY" in result["comment"] or "fiscal" in result["comment"].lower()


def test_numeric_match_rejects_wrong_unit():
    result = ev.numeric_match_py("EBITDA was Rs 890.97 crore.", "Rs 890.97 million")
    assert result["score"] == 0.0
    assert "unit" in result["comment"].lower()


def test_numeric_match_rejects_fabricated_absence():
    result = ev.numeric_match_py("The excerpts do not contain this figure.", "Rs 890.97 million")
    assert result["score"] == 0.0


# --- retrieval recall ------------------------------------------------------


def test_retrieval_recall_hits_any_reference_page():
    assert ev.retrieval_recall_py([Doc(12), Doc(89)], [89])["score"] == 1.0
    assert ev.retrieval_recall_py([Doc(12), Doc(90)], [88, 91])["score"] == 0.0


def test_retrieval_recall_without_pages_is_a_miss():
    assert ev.retrieval_recall_py([Doc(None, source="x")], [89])["score"] == 0.0


# --- judge parsing ---------------------------------------------------------


def test_parse_verdict_reads_correct_and_incorrect():
    ok, reason = ev.parse_verdict("Reasoning...\nVERDICT: CORRECT\nthe names all appear")
    assert ok is True and "names" in reason

    bad, _ = ev.parse_verdict("The answer invents a number.\nVERDICT: INCORRECT")
    assert bad is False


def test_parse_verdict_undecided_when_missing():
    assert ev.parse_verdict("I think it is mostly fine.") is None


# --- backend + model pinning ----------------------------------------------


def test_backend_falls_back_to_local_without_key(monkeypatch):
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    assert run_eval.resolve_backend(local=False) == "local"

    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2_test")
    assert run_eval.resolve_backend(local=False) == "langsmith"
    assert run_eval.resolve_backend(local=True) == "local"


class _StubChat:
    def __init__(self, model, temperature=0, api_key=None):
        self.model = model
        self.temperature = temperature
        self.api_key = api_key


def test_pin_models_disables_groq_and_uses_gemini(monkeypatch):
    import langchain_google_genai
    import api.retrieval as retrieval

    monkeypatch.setattr(langchain_google_genai, "ChatGoogleGenerativeAI", _StubChat)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    original = retrieval._get_llm
    try:
        gen, judge = run_eval.pin_models()
        assert "GROQ_API_KEY" not in os.environ
        assert retrieval._get_llm() is gen
        assert gen.model == run_eval.GEN_MODEL
        assert judge.model == run_eval.JUDGE_MODEL
    finally:
        monkeypatch.setattr(retrieval, "_get_llm", original)


def test_model_policy_constants():
    assert run_eval.PRIMARY_MODEL == "gemini-3.5-flash-lite"
    assert run_eval.FALLBACK_MODEL == "gemini-3.1-flash-lite"
    assert run_eval.JUDGE_MODEL == "gemini-3.5-flash-lite"
    assert run_eval.GEN_MODEL == run_eval.PRIMARY_MODEL


class _Model:
    def __init__(self, model, fail=False):
        self.model = model
        self.fail = fail

    def invoke(self, _prompt):
        if self.fail:
            raise RuntimeError("503 UNAVAILABLE: high demand")
        return "OK"


def test_activate_models_switches_to_fallback(monkeypatch):
    import api.retrieval as retrieval

    def fast_preflight(name, llm, **_kwargs):
        return not llm.fail

    monkeypatch.setenv("GEMINI_API_KEY", "key-one")
    monkeypatch.delenv("GEMINI_API_KEY2", raising=False)
    monkeypatch.setattr(run_eval, "preflight_one", fast_preflight)

    # Only the first model built (the primary 3.5 on key #1) is unavailable.
    created = []

    def factory(model, key=None):
        failing = not created
        created.append(model)
        return _Model(model, fail=failing)

    monkeypatch.setattr(run_eval, "make_llm", factory)

    original = retrieval._get_llm
    try:
        gen, judge, name, judge_name, _key = run_eval.activate_models()
        assert name == run_eval.FALLBACK_MODEL
        assert gen.model == run_eval.FALLBACK_MODEL
        assert judge.model == run_eval.JUDGE_MODEL
        assert judge_name == run_eval.JUDGE_MODEL
        assert retrieval._get_llm() is gen
    finally:
        monkeypatch.setattr(retrieval, "_get_llm", original)


def test_api_keys_reads_the_second_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "key-one")
    monkeypatch.setenv("GEMINI_API_KEY2", "key-two")
    assert run_eval.api_keys() == ["key-one", "key-two"]

    monkeypatch.delenv("GEMINI_API_KEY2")
    assert run_eval.api_keys() == ["key-one"]


def test_activate_models_skips_the_judge_when_disabled(monkeypatch):
    import api.retrieval as retrieval

    created = []

    def factory(model, key=None):
        created.append((model, key))
        return _Model(model)

    monkeypatch.setenv("GEMINI_API_KEY", "key-one")
    monkeypatch.delenv("GEMINI_API_KEY2", raising=False)
    monkeypatch.setattr(run_eval, "preflight_one", lambda name, llm, **_: True)
    monkeypatch.setattr(run_eval, "make_llm", factory)

    original = retrieval._get_llm
    try:
        gen, judge, name, judge_name, key_index = run_eval.activate_models(use_judge=False)
        assert judge is None and judge_name == "manual"
        assert name == run_eval.PRIMARY_MODEL and key_index == 0
        assert [model for model, _ in created] == [run_eval.PRIMARY_MODEL]
    finally:
        monkeypatch.setattr(retrieval, "_get_llm", original)


def test_run_payload_is_json_serialisable(tmp_path):
    payload = run_eval.build_payload(
        mode="baseline",
        prefix="exp_base_",
        backend="local",
        rows=[
            {
                "id": "X-01",
                "type": "numeric",
                "recall": 1.0,
                "numeric": 1.0,
                "judge": None,
                "latency_ms": 1200.0,
                "error": None,
            }
        ],
        elapsed_s=1.5,
    )

    text = json.dumps(payload)
    assert payload["aggregate"]["items"] == 1
    assert payload["aggregate"]["numeric_n"] == 1
    assert payload["aggregate"]["judge_n"] == 0
    assert payload["models"]["generation"] == run_eval.GEN_MODEL
    assert "X-01" in text
