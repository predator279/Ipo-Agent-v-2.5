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


# --- Slice 6i (D-021): evaluator defects found by manual judging -------------


def test_percentage_needs_more_than_one_percent_relative_closeness():
    # BLSPOLY-12: 13.42% passed under the old 1% relative tolerance.
    result = ev.numeric_match_py("EBITDA margin for FY26 was 13.42%.", "13.33%",
                                 question="What was the EBITDA margin for FY26?")
    assert result["score"] == 0.0


def test_percentage_rounded_to_the_answers_precision_still_matches():
    # BLSPOLY-16 (8.6% for 8.59%) and BCSSL-16 (29.51% for 29.50%) were judged correct.
    assert ev.numeric_match_py("overall growth of 8.6%", "8.59%")["score"] == 1.0
    assert ev.numeric_match_py("Revenue CAGR: 29.51%", "29.50%")["score"] == 1.0


def test_figure_attributed_to_the_wrong_year_in_the_answer_is_a_miss():
    # CRYSTALCP-12 (Run 4): the expected 14.47% appears, but only on the FY25 row.
    answer = (
        "Crystal Crop's EBITDA margin for FY26 was **11.72%**.\n"
        "| Fiscal Period | EBITDA Margin (%) |\n"
        "|---|---|\n"
        "| FY26 | 11.72% |\n"
        "| FY25 | 14.47% |\n"
    )
    result = ev.numeric_match_py(answer, "14.47%",
                                 question="What was Crystal Crop Protection's EBITDA margin for FY26?")
    assert result["score"] == 0.0
    assert "year" in result["comment"]


def test_figure_on_the_right_year_row_matches():
    answer = (
        "EBITDA margin for **FY26** was **14.47%**.\n"
        "| FY25 | 11.72% |\n"
        "| FY26 | 14.47% |\n"
    )
    result = ev.numeric_match_py(answer, "14.47%",
                                 question="What was Crystal Crop Protection's EBITDA margin for FY26?")
    assert result["score"] == 1.0


def test_unattributed_figure_without_the_question_year_is_a_miss():
    # Baseline CRYSTALCP-12 listed all four margins with no year labels at all.
    answer = "EBITDA Margin:\n* 20.20%\n* 14.47%\n* 11.72%\n* 9.38%"
    result = ev.numeric_match_py(answer, "14.47%",
                                 question="What was the EBITDA margin for FY26?")
    assert result["score"] == 0.0


def test_nil_reference_matches_a_nil_answer():
    expected = "Nil; the company had no long-term or short-term borrowings as at March 31, 2026"
    assert ev.numeric_match_py("As at March 31, 2026: ₹0 (Nil)", expected)["score"] == 1.0
    assert ev.numeric_match_py("Total borrowings were nil.", expected)["score"] == 1.0


def test_nil_reference_rejects_a_refusal_or_a_figure():
    expected = "Nil; the company had no borrowings as at March 31, 2026"
    assert ev.numeric_match_py("The total borrowings figure is not stated.", expected)["score"] == 0.0
    assert ev.numeric_match_py("Total borrowings were ₹0.01 lakhs.", expected)["score"] == 0.0


def test_parenthetical_working_in_the_reference_is_not_required():
    # BLSPOLY-16 (Run 4): correct 8.6% answer failed because the lakh inputs in
    # the reference's "(computed from ...)" note were not repeated.
    expected = ("8.59% (computed from revenue from operations of Rs 29,635.83 lakhs "
                "in FY24 and Rs 34,942.83 lakhs in FY26)")
    answer = "Revenue grew from INR 2,963.58 million in FY24 to INR 3,494.28 million in FY26, an overall growth of 8.6%."
    result = ev.numeric_match_py(answer, expected,
                                 question="What was BLS Polymers' revenue CAGR from FY24 to FY26?")
    assert result["score"] == 1.0


def test_rupee_figures_keep_the_one_percent_tolerance():
    assert ev.numeric_match_py("Revenue was Rs 34,942 lakhs in FY26.", "Rs 34,942.83 lakhs",
                               question="What was revenue in FY26?")["score"] == 1.0


# --- Slice 6i (D-021): manual-judge storage ----------------------------------


def _rows():
    return [
        {"id": "A-01", "type": "numeric", "recall": 1.0, "numeric": 1.0, "judge": None,
         "latency_ms": 1000.0, "error": None, "manual_judge": None, "manual_judge_comment": None},
        {"id": "A-02", "type": "qualitative", "recall": 0.0, "numeric": None, "judge": None,
         "latency_ms": 1000.0, "error": None, "manual_judge": None, "manual_judge_comment": None},
        {"id": "A-03", "type": "numeric", "recall": None, "numeric": None, "judge": None,
         "latency_ms": None, "error": "SSL timeout", "manual_judge": None, "manual_judge_comment": None},
    ]


def test_payload_carries_empty_manual_judge_aggregate_until_judged():
    payload = run_eval.build_payload("table_parse", "exp_tbl_", "local", _rows(), 1.0)
    agg = payload["aggregate"]
    assert agg["manual_judge_pass"] is None
    assert agg["manual_judge_total"] == 0
    assert agg["manual_judge_rate"] is None
    assert all("manual_judge" in r for r in payload["items"])


def test_apply_manual_judge_writes_items_and_aggregate(tmp_path):
    from eval import apply_manual_judge as amj
    run = tmp_path / "run.json"
    run.write_text(json.dumps(run_eval.build_payload("table_parse", "exp_tbl_", "local", _rows(), 1.0)),
                   encoding="utf-8")
    verdicts = tmp_path / "verdicts.json"
    verdicts.write_text(json.dumps({"A-01": [1, "right figure"], "A-02": [0, "wrong promoters"]}),
                        encoding="utf-8")

    amj.apply(run, verdicts)

    data = json.loads(run.read_text(encoding="utf-8"))
    by_id = {r["id"]: r for r in data["items"]}
    assert by_id["A-01"]["manual_judge"] == 1 and by_id["A-01"]["manual_judge_comment"] == "right figure"
    assert by_id["A-03"]["manual_judge"] is None
    agg = data["aggregate"]
    assert (agg["manual_judge_pass"], agg["manual_judge_total"], agg["manual_judge_rate"]) == (1, 2, 0.5)
    assert agg["manual_judge_by_type"]["numeric"] == {"pass": 1, "n": 1, "rate": 1.0}


def test_apply_manual_judge_refuses_bad_verdict_files(tmp_path):
    from eval import apply_manual_judge as amj
    run = tmp_path / "run.json"
    run.write_text(json.dumps(run_eval.build_payload("table_parse", "exp_tbl_", "local", _rows(), 1.0)),
                   encoding="utf-8")

    def verdicts(obj):
        path = tmp_path / "v.json"
        path.write_text(json.dumps(obj), encoding="utf-8")
        return path

    with pytest.raises(ValueError, match="unknown"):
        amj.apply(run, verdicts({"A-01": [1, ""], "A-02": [0, ""], "Z-99": [1, ""]}))
    with pytest.raises(ValueError, match="errored"):
        amj.apply(run, verdicts({"A-01": [1, ""], "A-02": [0, ""], "A-03": [1, ""]}))
    with pytest.raises(ValueError, match="missing"):
        amj.apply(run, verdicts({"A-01": [1, ""]}))
    with pytest.raises(ValueError, match="0 or 1"):
        amj.apply(run, verdicts({"A-01": [2, ""], "A-02": [0, ""]}))


def test_nearest_year_label_decides_inside_a_sentence():
    # BCSSL-12 (Run 4): 7.02% is the FY25 margin; the same sentence mentions FY26.
    answer = ("The adjusted EBITDA margin was **6.80% in FY26** (having moved from "
              "6.51% in FY24 and 7.02% in FY25).")
    result = ev.numeric_match_py(answer, "7.03% (EBITDA of Rs 890.97 million on revenue)",
                                 question="What was the EBITDA margin for FY26?")
    assert result["score"] == 0.0


def test_year_in_the_heading_line_above_a_list_counts():
    answer = "EBITDA margin for FY26:\n* 14.47%"
    assert ev.numeric_match_py(answer, "14.47%", question="EBITDA margin for FY26?")["score"] == 1.0


def test_single_unlabelled_figure_counts_when_the_answer_has_no_years():
    # MAHACOAL-17 (Run 4): the only percentage given, judged correct by hand.
    answer = "RoNW is reported as **53.77%**. Revenue from operations was Rs 305,495.90 million."
    assert ev.numeric_match_py(answer, "53.77%", question="RoNW for FY26?")["score"] == 1.0


def test_percentage_reference_never_matches_a_plain_amount():
    # MAHACOAL-16 (Run 4): "1.73%" matched the face value "Rs 2".
    answer = "The face value is Rs 2 per share; the CAGR cannot be calculated."
    assert ev.numeric_match_py(answer, "(1.73)%, i.e. an annual decline of 1.73%")["score"] == 0.0


def test_single_value_repeated_in_a_summary_table_still_counts():
    answer = "RoNW is **53.77%**.\n| Metric | Value |\n| RoNW (%) | 53.77% |"
    assert ev.numeric_match_py(answer, "53.77%", question="RoNW for FY26?")["score"] == 1.0


def test_bare_list_of_unlabelled_amounts_is_a_miss():
    # MAHACOAL-02 (Run 5): five profit figures, none tied to a year.
    answer = ("Profit for the period/Year:\n* Rs 48,806.60 Million\n* Rs 1,06,981.20 Million\n"
              "* Rs 1,08,251.20 Million")
    assert ev.numeric_match_py(answer, "Rs 106,981.20 million",
                               question="What profit did Mahanadi report for FY26?")["score"] == 0.0
