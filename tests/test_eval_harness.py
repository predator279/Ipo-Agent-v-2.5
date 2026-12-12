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


def test_mode_to_retrieval_mode_map():
    # Slice 4: `--mode hybrid` must query with RETRIEVAL_MODE=hybrid; dense now
    # also works on exp_hyb_'s named vector, so a missing switch would silently
    # measure dense on the hybrid index.
    assert ev.retrieval_mode_for("hybrid") == "hybrid"
    assert ev.retrieval_mode_for("rerank") == "hybrid"
    for mode in ("baseline", "full_parse", "table_parse", "ingest_fix", "header_fix"):
        assert ev.retrieval_mode_for(mode) == "dense"


def test_build_payload_records_retrieval_mode(monkeypatch):
    monkeypatch.setenv("RETRIEVAL_MODE", "hybrid")
    payload = run_eval.build_payload("hybrid", "exp_hyb_", "local", [], 1.0)
    assert payload["retrieval_mode"] == "hybrid"


def test_mode_to_reranker_map():
    # Slice 5 (D-036): only `--mode rerank` turns FlashRank on; `hybrid` stays plain RRF.
    assert ev.reranker_for("rerank") is True
    for mode in ("hybrid", "baseline", "full_parse", "table_parse", "ingest_fix", "header_fix"):
        assert ev.reranker_for(mode) is False
    with pytest.raises(ValueError):
        ev.reranker_for("dense_only")


def test_build_payload_records_reranker(monkeypatch):
    monkeypatch.setenv("ENABLE_RERANKER", "true")
    payload = run_eval.build_payload("rerank", "exp_hyb_", "local", [], 1.0)
    assert payload["reranker"] is True
    monkeypatch.setenv("ENABLE_RERANKER", "false")
    assert run_eval.build_payload("hybrid", "exp_hyb_", "local", [], 1.0)["reranker"] is False


def test_hybrid12_mode_maps_to_hybrid_top_12():
    # Slice 5b / R-012 (D-037): Run 3 = hybrid RRF top 12 on exp_hyb_, no reranker.
    assert ev.prefix_for_mode("hybrid12") == "exp_hyb_"
    assert ev.retrieval_mode_for("hybrid12") == "hybrid"
    assert ev.reranker_for("hybrid12") is False
    assert ev.top_k_for("hybrid12") == 12
    for mode in ("hybrid", "rerank", "baseline", "ingest_fix", "header_fix"):
        assert ev.top_k_for(mode) == 8
    with pytest.raises(ValueError):
        ev.top_k_for("dense_only")


def test_build_payload_records_retrieval_k(monkeypatch):
    monkeypatch.setenv("RETRIEVAL_TOP_K", "12")
    assert run_eval.build_payload("hybrid12", "exp_hyb_", "local", [], 1.0)["retrieval_k"] == 12
    monkeypatch.delenv("RETRIEVAL_TOP_K")
    # unset: record what the retriever really uses (hybrid default 12, dense 8)
    monkeypatch.setenv("RETRIEVAL_MODE", "hybrid")
    assert run_eval.build_payload("hybrid", "exp_hyb_", "local", [], 1.0)["retrieval_k"] == 12
    monkeypatch.setenv("RETRIEVAL_MODE", "dense")
    assert run_eval.build_payload("header_fix", "exp_hdr_", "local", [], 1.0)["retrieval_k"] == 8


def test_recall_at_8_stays_comparable_when_12_chunks_are_retrieved():
    # recall@8 reads the first 8 chunks; recall over everything sent is stored apart.
    from langchain_core.documents import Document
    docs = [Document(page_content="x", metadata={"page": 500 + i}) for i in range(12)]
    docs[10].metadata["page"] = 42
    row = {}
    run_eval.score_recall(row, {"page_ref": [42]}, docs)
    assert row["recall"] == 0
    assert row["recall_all"] == 1
    agg = run_eval.build_payload("hybrid12", "exp_hyb_", "local",
                                 [{"id": "X", "recall": 0, "recall_all": 1, "latency_ms": 1.0}], 1.0)["aggregate"]
    assert agg["retrieval_recall@8"] == 0
    assert agg["retrieval_recall@k"] == 1


def test_rewrite_mode_maps_to_hybrid_top_12_with_query_rewrite():
    # Slice 5c / R-013 (D-038): Run 8 = Run 3's setup + QUERY_REWRITE.
    assert ev.prefix_for_mode("rewrite") == "exp_hyb_"
    assert ev.retrieval_mode_for("rewrite") == "hybrid"
    assert ev.top_k_for("rewrite") == 12
    assert ev.reranker_for("rewrite") is False
    assert ev.query_rewrite_for("rewrite") is True
    for mode in ("hybrid", "hybrid12", "rerank", "baseline", "header_fix"):
        assert ev.query_rewrite_for(mode) is False
    with pytest.raises(ValueError):
        ev.query_rewrite_for("dense_only")


def test_rerank12_mode_maps_to_hybrid_top_12_rewrite_and_reranker():
    # Slice 5d / R-006 (D-042): Run 9 = Run 8's setup + the reranker.
    assert ev.prefix_for_mode("rerank12") == "exp_hyb_"
    assert ev.retrieval_mode_for("rerank12") == "hybrid"
    assert ev.top_k_for("rerank12") == 12
    assert ev.query_rewrite_for("rerank12") is True
    assert ev.reranker_for("rerank12") is True
    # the older modes are unchanged
    assert ev.reranker_for("rewrite") is False
    assert ev.reranker_for("rerank") is True
    assert ev.query_rewrite_for("rerank") is False
    assert ev.top_k_for("rerank") == 8


def test_build_payload_records_rerank12_setup(monkeypatch):
    monkeypatch.setenv("RETRIEVAL_MODE", "hybrid")
    monkeypatch.setenv("ENABLE_RERANKER", "true")
    monkeypatch.setenv("QUERY_REWRITE", "true")
    monkeypatch.setenv("RETRIEVAL_TOP_K", "12")
    payload = run_eval.build_payload("rerank12", "exp_hyb_", "local", [], 1.0)
    assert payload["mode"] == "rerank12"
    assert payload["reranker"] is True and payload["query_rewrite"] is True
    assert payload["retrieval_k"] == 12 and payload["retrieval_mode"] == "hybrid"


def test_build_payload_records_query_rewrite(monkeypatch):
    monkeypatch.setenv("QUERY_REWRITE", "true")
    assert run_eval.build_payload("rewrite", "exp_hyb_", "local", [], 1.0)["query_rewrite"] is True
    monkeypatch.setenv("QUERY_REWRITE", "false")
    assert run_eval.build_payload("hybrid12", "exp_hyb_", "local", [], 1.0)["query_rewrite"] is False
    monkeypatch.delenv("QUERY_REWRITE")  # unset = the app default (on, D-040)
    assert run_eval.build_payload("rewrite", "exp_hyb_", "local", [], 1.0)["query_rewrite"] is True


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


# --- Slice 6j step 3: three-step check + citation accuracy (D-026, D-027) ----

MD_TABLE = """[TABLE — page 147]
Key performance indicators
Unit: ₹ million
| Particulars | For the Year ended March 31, 2026 | For the Year ended March 31, 2025 |
|---|---|---|
| EBITDA | 2,090.61 | 1,800.00 |
| EBITDA Margin (%) | 13.42 | 12.10 |"""

LONGFORM = """[TABLE — page 405]
Revenue from operations — Fiscal 2026: 15,575.43 (₹ million)
Revenue from operations — Fiscal 2025: 13,010.20 (₹ million)"""

KPI_DUMP = """Revenue from operations
15,575.43
13,010.20
Fiscal 2026
Fiscal 2025"""


def test_figure_in_text_uses_the_6i_number_rules():
    assert ev.figure_in_text(MD_TABLE, "₹2,090.61 million")
    assert ev.figure_in_text(MD_TABLE, "13.42%")        # a % column value without the sign
    assert not ev.figure_in_text(MD_TABLE, "13.33%")    # percent: rounding, not 1 %
    assert ev.figure_in_text("total 1 ,399.76 lakh", "1,399.76")  # pdfplumber spacing
    assert ev.figure_in_text("Borrowings: Nil", "Nil")
    assert not ev.figure_in_text(MD_TABLE, "₹9,999.00 million")


def test_readable_needs_the_row_label_and_the_asked_year_beside_the_figure():
    q = "What was EBITDA for FY2026?"
    assert ev.readable_in_text(MD_TABLE, "₹2,090.61 million", q)   # header column year
    assert not ev.readable_in_text(MD_TABLE, "₹1,800.00 million", q)  # FY25 column
    assert ev.readable_in_text(LONGFORM, "₹15,575.43 million",
                               "What was revenue from operations in Fiscal 2026?")
    # the one-value-per-line dump: figure present, year far away -> not readable
    assert ev.figure_in_text(KPI_DUMP, "15,575.43")
    assert not ev.readable_in_text(KPI_DUMP, "15,575.43",
                                   "What was revenue from operations in Fiscal 2026?")


def test_readable_without_an_asked_year_needs_only_a_label():
    assert ev.readable_in_text("Total offer size: 1,250.00 million", "₹1,250.00 million",
                               "What is the total offer size?")
    assert not ev.readable_in_text("1,250.00", "1,250.00", "What is the total offer size?")


def test_split_year_header_counts_as_the_year():
    table = """[TABLE — page 407]
| Particulars | For the Year ended March 31, 2 026 |
|---|---|
| Revenue | 1,000.00 |"""
    assert ev.readable_in_text(table, "1,000.00", "Revenue in FY26?")


def test_cited_pages_reads_page_citations_only():
    answer = ("EBITDA was ₹2,090.61 million in FY26 (page 147). Margin was 13.42% "
              "(pages 147, 405). See also p. 12 and Page 9.")
    assert ev.cited_pages(answer) == [9, 12, 147, 405]
    assert ev.cited_pages("Revenue grew to 1,234 in FY26.") == []


def test_citation_accuracy_counts_cited_pages_among_the_retrieved():
    rows = [
        {"answer": "x (page 147) y (page 401)", "retrieved_pages": [147, 405], "error": None},
        {"answer": "no citation", "retrieved_pages": [3], "error": None},
        {"answer": "(page 5)", "retrieved_pages": [], "error": "timeout"},  # errored: skipped
    ]
    assert ev.citation_accuracy(rows) == {"cited": 2, "cited_in_retrieved": 1, "rate": 0.5,
                                          "answers_with_citations": 1}


def test_failure_stage_is_the_first_failing_step():
    assert ev.failure_stage(indexed=False, readable=False, retrieved=False, answered=False) == "parsing"
    assert ev.failure_stage(indexed=True, readable=False, retrieved=True, answered=False) == "parsing"
    assert ev.failure_stage(indexed=True, readable=True, retrieved=False, answered=False) == "retrieval"
    assert ev.failure_stage(indexed=True, readable=True, retrieved=True, answered=False) == "generation"
    assert ev.failure_stage(indexed=True, readable=True, retrieved=True, answered=True) == "pass"
    # step 1 not computed (no index check file): stage starts at retrieval
    assert ev.failure_stage(indexed=None, readable=None, retrieved=False, answered=False) == "retrieval"


def test_ingest_fix_mode_maps_to_exp_ing():
    assert ev.prefix_for_mode("ingest_fix") == "exp_ing_"


def test_header_fix_mode_maps_to_exp_hdr():
    assert ev.prefix_for_mode("header_fix") == "exp_hdr_"


class _LCDoc:
    def __init__(self, text, page, kind="text", _id="id-1"):
        self.page_content = text
        self.metadata = {"page": page, "type": kind, "_id": _id, "page_label": "[TEXT — page 1]\n"}


def test_row_records_retrieved_chunks_and_steps():
    item = _item(type="numeric", question="What was EBITDA for FY2026?",
                 expected_answer="₹2,090.61 million", page_ref=[147])
    docs = [_LCDoc("Our business grew.", 12, _id="a"), _LCDoc(MD_TABLE, 147, "table", _id="b")]
    row = {"answer": "EBITDA was ₹2,090.61 million in FY2026 (page 147).", "error": None}

    run_eval.record_retrieval(row, item, docs)

    assert row["retrieved_chunks"] == [
        {"id": "a", "page": 12, "type": "text", "text": "Our business grew."},
        {"id": "b", "page": 147, "type": "table", "text": MD_TABLE},
    ]
    assert row["step_retrieved"] is True
    assert row["cited_pages"] == [147]


def test_payload_reports_the_three_steps_and_citation_accuracy():
    rows = [
        {"id": "N-1", "type": "numeric", "numeric": 1.0, "manual_judge": None, "error": None,
         "step_indexed": True, "step_readable": True, "step_retrieved": True,
         "answer": "(page 147)", "retrieved_pages": [147]},
        {"id": "N-2", "type": "numeric", "numeric": 0.0, "manual_judge": 1, "error": None,
         "step_indexed": True, "step_readable": True, "step_retrieved": True,
         "answer": "", "retrieved_pages": []},
        {"id": "N-3", "type": "numeric", "numeric": 0.0, "manual_judge": None, "error": None,
         "step_indexed": True, "step_readable": False, "step_retrieved": False,
         "answer": "", "retrieved_pages": []},
        {"id": "Q-1", "type": "qualitative", "numeric": None, "manual_judge": None, "error": None,
         "answer": "", "retrieved_pages": []},
    ]
    agg = run_eval.build_payload("ingest_fix", "exp_ing_", "local", rows, 1.0)["aggregate"]
    steps = agg["three_step"]
    assert steps["numeric_n"] == 3
    assert (steps["indexed"], steps["readable"], steps["retrieved"], steps["answered"]) == (3, 2, 2, 2)
    assert steps["stages"] == {"pass": 2, "parsing": 1}
    assert agg["citation_accuracy"]["cited"] == 1
    payload_items = run_eval.build_payload("ingest_fix", "exp_ing_", "local", rows, 1.0)["items"]
    assert [r.get("failure_stage") for r in payload_items] == ["pass", "pass", "parsing", None]


def test_index_check_results_are_merged_into_rows(tmp_path):
    check = tmp_path / "check_index-exp_ing_-x.json"
    check.write_text(json.dumps({"prefix": "exp_ing_", "items": {
        "N-1": {"indexed": True, "readable": False, "pages_scanned": [147]}}}), encoding="utf-8")
    rows = [{"id": "N-1", "type": "numeric"}, {"id": "N-2", "type": "numeric"}]
    run_eval.merge_index_check(rows, check)
    assert (rows[0]["step_indexed"], rows[0]["step_readable"]) == (True, False)
    assert rows[1].get("step_indexed") is None


def test_apply_manual_judge_refreshes_the_three_step_totals(tmp_path):
    from eval import apply_manual_judge as amj
    rows = [{"id": "N-1", "type": "numeric", "numeric": 0.0, "manual_judge": None,
             "manual_judge_comment": None, "error": None, "step_indexed": True,
             "step_readable": True, "step_retrieved": True, "answer": "", "retrieved_pages": []}]
    run = tmp_path / "run.json"
    run.write_text(json.dumps(run_eval.build_payload("ingest_fix", "exp_ing_", "local", rows, 1.0)),
                   encoding="utf-8")
    verdicts = tmp_path / "v.json"
    verdicts.write_text(json.dumps({"N-1": [1, "right figure, right year"]}), encoding="utf-8")
    agg = amj.apply(run, verdicts)
    assert agg["three_step"]["answered"] == 1 and agg["three_step"]["stages"] == {"pass": 1}


def test_check_index_scans_only_page_ref_pages_and_skips_holdout():
    from eval import check_index as ci
    items = [
        _item(id="N-1", type="numeric", split="tuning", question="EBITDA for FY2026?",
              expected_answer="₹2,090.61 million", page_ref=[147]),
        _item(id="N-2", type="numeric", split="tuning", question="Revenue in Fiscal 2026?",
              expected_answer="15,575.43", page_ref=[405]),
        _item(id="H-1", type="numeric", split="holdout", expected_answer="1", page_ref=[1]),
        _item(id="Q-1", type="qualitative", split="tuning", expected_answer="x", page_ref=[1]),
    ]
    picked = ci.numeric_tuning_items(items)
    assert [i["id"] for i in picked] == ["N-1", "N-2"]
    chunks = {"BLS Polymers Limited": [
        {"page": 147, "text": MD_TABLE},
        {"page": 405, "text": KPI_DUMP},
        {"page": 12, "text": LONGFORM},  # readable, but not a page_ref page of N-2
    ]}
    results = ci.check_items(picked, chunks)
    assert (results["N-1"]["indexed"], results["N-1"]["readable"]) == (True, True)
    assert (results["N-2"]["indexed"], results["N-2"]["readable"]) == (True, False)
    assert ci.summarise(results) == {"numeric_n": 2, "indexed": 2, "readable": 1}


def test_chunk_percent_match_needs_the_stated_decimals():
    # CRYSTALCP-12 on exp_tbl_: a bare "14" in a polluted table row matched 14.47%
    assert not ev.figure_in_text("branded formulation business — 26,905.10#: 14 (₹ million)", "14.47%")
    assert ev.figure_in_text("EBITDA Margin 14.47", "14.47%")
    assert ev.figure_in_text("EBITDA Margin 14%", "14%")
    # answers keep the 6i rounding rule
    assert ev.numeric_match_py("EBITDA margin was 13.4% in FY26.", "13.42%")["score"] == 1.0


def test_holdout_mode_uses_the_winning_rerank12_setup():
    # Slice 7a (R-009): the sealed hold-out runs on the Run 9 setup, not exp_base_ + dense.
    for f in (ev.prefix_for_mode, ev.retrieval_mode_for, ev.top_k_for,
              ev.query_rewrite_for, ev.reranker_for):
        assert f("holdout") == f("rerank12")
    assert ev.prefix_for_mode("holdout") == "exp_hyb_"
    assert ev.retrieval_mode_for("holdout") == "hybrid"
    assert ev.top_k_for("holdout") == 12
    assert ev.query_rewrite_for("holdout") is True
    assert ev.reranker_for("holdout") is True
