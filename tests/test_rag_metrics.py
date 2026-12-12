"""R-014 (Slice 7-eval-a): own RAG metrics scored offline on a saved run file.

No real LLM calls: the judge is a fake that returns canned JSON replies.
"""

import json

import pytest

from eval import rag_metrics as rm


def chunk(page, text="x", rank=None):
    return {"page": page, "text": text, "type": "text"}


# ── deterministic metrics ────────────────────────────────────────────────────

def test_hit_rate_and_mrr_first_hit_at_rank_3():
    chunks = [chunk(10), chunk(11), chunk(45), chunk(48)]
    assert rm.first_hit_rank(chunks, [45, 48]) == 3
    assert rm.hit_rate(chunks, [45, 48]) == 1
    assert rm.reciprocal_rank(chunks, [45, 48]) == pytest.approx(1 / 3)


def test_no_hit_scores_zero():
    chunks = [chunk(1), chunk(2)]
    assert rm.first_hit_rank(chunks, [99]) is None
    assert rm.hit_rate(chunks, [99]) == 0
    assert rm.reciprocal_rank(chunks, [99]) == 0.0


def test_hit_rate_respects_k():
    chunks = [chunk(1), chunk(2), chunk(3), chunk(45)]
    assert rm.hit_rate(chunks, [45], k=3) == 0
    assert rm.hit_rate(chunks, [45], k=4) == 1


def test_citation_correct_share_of_cited_pages_in_page_ref():
    answer = "Revenue was Rs 34,942.83 lakhs [page 45] (see also page 410)."
    score = rm.citation_correct(answer, [45, 48])
    assert score == pytest.approx(0.5)


def test_citation_correct_none_without_citations():
    assert rm.citation_correct("Revenue was Rs 34,942.83 lakhs.", [45]) is None


def test_page_ref_comes_from_golden_set_not_run_file():
    run_item = {"id": "X-01", "page_ref": [1], "retrieved_chunks": [chunk(45)],
                "type": "numeric", "question": "q", "expected_answer": "Rs 1.00",
                "answer": "a", "manual_judge": 1}
    golden = {"X-01": {"page_ref": [45]}}
    row = rm.score_item(run_item, golden, judge=None)
    assert row["page_ref"] == [45]
    assert row["hit_rate"] == 1


# ── groups ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("item,group", [
    ({"type": "unanswerable", "question": "q", "expected_answer": "Not in the RHP"}, "unanswerable"),
    ({"type": "qualitative", "question": "Who are the promoters?", "expected_answer": "A and B"}, "qualitative"),
    ({"type": "numeric", "question": "What was revenue CAGR from FY24 to FY26?", "expected_answer": "8.59%"}, "derived"),
    ({"type": "numeric", "question": "EBITDA?", "expected_answer": "Rs 5 (computed from PBT + ...)"}, "derived"),
    ({"type": "numeric", "question": "Revenue FY26?", "expected_answer": "Rs 34,942.83 lakhs"}, "numeric"),
])
def test_group_of(item, group):
    assert rm.group_of(item) == group


# ── judge parsing and scoring ────────────────────────────────────────────────

def test_parse_judge_json_strips_code_fences():
    reply = '```json\n{"useful": [true, false]}\n```'
    assert rm.parse_judge_json(reply) == {"useful": [True, False]}


def test_parse_judge_json_malformed_raises():
    with pytest.raises(rm.JudgeError):
        rm.parse_judge_json("I think chunk 1 is useful.")


def test_context_precision_is_rank_weighted_average_precision():
    # relevant at ranks 1 and 3: (1/1 + 2/3) / 2
    assert rm.average_precision([True, False, True]) == pytest.approx((1 + 2 / 3) / 2)
    assert rm.average_precision([False, False]) == 0.0
    # same count of useful chunks ranked earlier scores higher
    assert rm.average_precision([True, True, False]) > rm.average_precision([False, True, True])


class FakeJudge:
    """Returns a canned reply per metric, keyed by a marker in the prompt."""

    def __init__(self, replies):
        self.replies = replies
        self.calls = []

    def __call__(self, prompt):
        for marker, reply in self.replies.items():
            if marker in prompt:
                self.calls.append(marker)
                return reply
        raise AssertionError("unexpected prompt")


REPLIES = {
    "TASK: CONTEXT_RECALL": json.dumps({"statements": [
        {"statement": "revenue FY24 7,552.59", "supported": True},
        {"statement": "revenue FY26 12,668.18", "supported": True},
        {"statement": "CAGR 29.50%", "supported": False}]}),
    "TASK: CONTEXT_PRECISION": json.dumps({"useful": [True, False, True]}),
    "TASK: FAITHFULNESS": json.dumps({"claims": [
        {"claim": "a", "supported": True}, {"claim": "b", "supported": False}]}),
}


def numeric_item(**over):
    item = {"id": "X-01", "type": "numeric", "question": "Revenue FY26?",
            "expected_answer": "Rs 12,668.18 million", "answer": "Rs 12,668.18 million [page 45]",
            "retrieved_chunks": [chunk(45), chunk(2), chunk(48)], "manual_judge": 1}
    item.update(over)
    return item


def test_score_item_with_fake_judge():
    judge = FakeJudge(REPLIES)
    row = rm.score_item(numeric_item(), {"X-01": {"page_ref": [45]}}, judge=judge)
    assert row["context_recall"] == pytest.approx(2 / 3)
    assert row["context_precision"] == pytest.approx((1 + 2 / 3) / 2)
    assert row["faithfulness"] == pytest.approx(0.5)
    assert sorted(judge.calls) == sorted(REPLIES)


def test_unanswerable_skips_context_metrics_but_keeps_faithfulness():
    judge = FakeJudge(REPLIES)
    item = numeric_item(type="unanswerable", expected_answer="The RHP does not state this.")
    row = rm.score_item(item, {"X-01": {"page_ref": [45]}}, judge=judge)
    assert row["context_recall"] is None
    assert row["context_precision"] is None
    assert row["faithfulness"] == pytest.approx(0.5)
    assert judge.calls == ["TASK: FAITHFULNESS"]


def test_refusal_with_no_claims_is_faithful():
    judge = FakeJudge({**REPLIES, "TASK: FAITHFULNESS": json.dumps({"claims": []})})
    row = rm.score_item(numeric_item(answer="The prospectus does not state this."),
                        {"X-01": {"page_ref": [45]}}, judge=judge)
    assert row["faithfulness"] == 1.0


def test_malformed_judge_reply_is_an_error_not_a_score():
    judge = FakeJudge({**REPLIES, "TASK: FAITHFULNESS": "not json"})
    row = rm.score_item(numeric_item(), {"X-01": {"page_ref": [45]}}, judge=judge)
    assert row["faithfulness"] is None
    assert "faithfulness" in row["judge_errors"]


def test_precision_reply_length_mismatch_is_an_error():
    judge = FakeJudge({**REPLIES, "TASK: CONTEXT_PRECISION": json.dumps({"useful": [True]})})
    row = rm.score_item(numeric_item(), {"X-01": {"page_ref": [45]}}, judge=judge)
    assert row["context_precision"] is None
    assert "context_precision" in row["judge_errors"]


def test_no_judge_scores_page_metrics_only():
    row = rm.score_item(numeric_item(), {"X-01": {"page_ref": [45]}}, judge=None)
    assert row["hit_rate"] == 1 and row["mrr"] == 1.0
    assert row["context_recall"] is None and row["faithfulness"] is None


# ── aggregate, agreement, key fallback ───────────────────────────────────────

def test_aggregate_overall_and_by_group_ignores_none():
    rows = [
        {"group": "numeric", "hit_rate": 1, "mrr": 1.0, "citation_correct": None,
         "context_recall": 1.0, "context_precision": 0.5, "faithfulness": 1.0, "manual_judge": 1},
        {"group": "numeric", "hit_rate": 0, "mrr": 0.0, "citation_correct": 1.0,
         "context_recall": None, "context_precision": None, "faithfulness": 0.0, "manual_judge": 0},
    ]
    agg = rm.aggregate(rows)
    assert agg["overall"]["hit_rate"] == {"mean": 0.5, "n": 2}
    assert agg["overall"]["context_recall"] == {"mean": 1.0, "n": 1}
    assert agg["by_group"]["numeric"]["faithfulness"] == {"mean": 0.5, "n": 2}


def test_agreement_with_manual_judge():
    rows = [{"faithfulness": 1.0, "manual_judge": 1}, {"faithfulness": 0.0, "manual_judge": 0},
            {"faithfulness": 1.0, "manual_judge": 0}, {"faithfulness": None, "manual_judge": 1}]
    agr = rm.agreement(rows, "faithfulness")
    assert agr["n"] == 3
    assert agr["agree_rate"] == pytest.approx(2 / 3, abs=1e-4)  # reported to 4 decimals
    assert agr["mean_when_manual_1"] == 1.0
    assert agr["mean_when_manual_0"] == 0.5


def test_judge_falls_back_to_next_key_on_quota():
    calls = []

    def factory(key):
        def invoke(prompt):
            calls.append(key)
            if key == "k2":
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            return "ok"
        return invoke

    judge = rm.Judge(keys=["k2", "k3"], factory=factory, backoff=0)
    assert judge("TASK: X") == "ok"
    assert calls == ["k2", "k3"]
    assert judge("TASK: Y") == "ok"  # stays on the key that works
    assert calls[-1] == "k3"


def test_judge_raises_non_quota_errors():
    def factory(key):
        def invoke(prompt):
            raise ValueError("404 model not found")
        return invoke

    judge = rm.Judge(keys=["k2", "k3"], factory=factory, backoff=0)
    with pytest.raises(ValueError):
        judge("TASK: X")


def test_judge_keys_read_key2_then_key3(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY2", "k2")
    monkeypatch.setenv("GEMINI_API_KEY3", "k3")
    assert rm.judge_keys() == ["k2", "k3"]


def test_spot_check_sample_is_reproducible():
    rows = [{"id": f"X-{i}", "faithfulness": 1.0, "verdicts": {}} for i in range(40)]
    a = rm.spot_check_sample(rows, n=15, seed=7)
    b = rm.spot_check_sample(rows, n=15, seed=7)
    assert [r["id"] for r in a] == [r["id"] for r in b]
    assert len(a) == 15
