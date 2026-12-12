"""R-015 (Slice 7-eval-b): RAGAS report on a saved run file.

No real LLM calls and no `ragas` import: the metrics are fakes with an async
`ascore`, so these tests run in `.venv` where ragas is not installed (D-048).
"""

import asyncio
import json
import math
import sys

import pytest

from eval import ragas_report as rr


def item(id_="X-01", type_="numeric", answer="Rs 10 million (page 5)", chunks=None, **kw):
    base = {
        "id": id_, "type": type_, "question": f"question {id_}?",
        "expected_answer": "stored answer", "answer": answer, "manual_judge": 1,
        "retrieved_chunks": chunks if chunks is not None else [
            {"page": 5, "text": "chunk one", "type": "table"},
            {"page": 9, "text": "chunk two", "type": "text"},
        ],
        "error": None,
    }
    base.update(kw)
    return base


class Value:
    def __init__(self, value):
        self.value = value


class FakeMetric:
    def __init__(self, value=0.5, exc=None, calls=None):
        self.value, self.exc, self.calls = value, exc, calls if calls is not None else []

    async def ascore(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc:
            raise self.exc
        return Value(self.value)


def run(coro):
    return asyncio.run(coro)


async def _no_sleep(_seconds):
    return None


# ── module boundary ──────────────────────────────────────────────────────────

def test_import_does_not_load_ragas():
    # the module must import in `.venv`, where ragas is absent (D-048): ragas is
    # imported only inside the metric factory that the real run builds.
    import subprocess
    code = "import sys; import eval.ragas_report; print('ragas' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=str(rr.ROOT), timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "False"


# ── run file -> RAGAS samples ────────────────────────────────────────────────

def test_to_sample_uses_question_chunks_answer_and_current_golden_reference():
    golden = {"X-01": {"expected_answer": "golden answer"}}
    s = rr.to_sample(item(), golden)
    assert s["id"] == "X-01"
    assert s["user_input"] == "question X-01?"
    assert s["response"] == "Rs 10 million (page 5)"
    assert s["retrieved_contexts"] == ["chunk one", "chunk two"]
    assert s["reference"] == "golden answer"
    assert s["group"] == "numeric"
    assert s["manual_judge"] == 1


def test_to_sample_falls_back_to_stored_answer_when_item_not_in_golden():
    assert rr.to_sample(item(), {})["reference"] == "stored answer"


def test_metric_tasks_skip_context_metrics_for_unanswerable():
    assert rr.metric_tasks(rr.to_sample(item(type_="unanswerable"), {})) == ["faithfulness"]
    assert rr.metric_tasks(rr.to_sample(item(), {})) == list(rr.RAGAS_METRICS)


def test_metric_tasks_empty_for_errored_or_contextless_items():
    assert rr.metric_tasks(rr.to_sample(item(error="timeout"), {})) == []
    assert rr.metric_tasks(rr.to_sample(item(chunks=[]), {})) == []
    assert rr.metric_tasks(rr.to_sample(item(answer=None), {})) == []


def test_kwargs_for_each_metric_match_ragas_signatures():
    s = rr.to_sample(item(), {"X-01": {"expected_answer": "g"}})
    assert set(rr.kwargs_for("faithfulness", s)) == {"user_input", "response", "retrieved_contexts"}
    assert set(rr.kwargs_for("context_recall", s)) == {"user_input", "retrieved_contexts", "reference"}
    assert set(rr.kwargs_for("context_precision", s)) == {"user_input", "reference", "retrieved_contexts"}


# ── key rotation (D-044) ─────────────────────────────────────────────────────

def test_scorer_moves_to_next_key_on_429_and_stays_there():
    calls = {"A": [], "B": []}
    metrics = {
        "A": {"faithfulness": FakeMetric(exc=RuntimeError("Error code: 429 RESOURCE_EXHAUSTED"),
                                         calls=calls["A"])},
        "B": {"faithfulness": FakeMetric(value=0.8, calls=calls["B"])},
    }
    scorer = rr.KeyRotatingScorer(["A", "B"], metric_factory=lambda key: metrics[key], sleep=_no_sleep)
    s = rr.to_sample(item(), {})
    assert run(scorer.score("faithfulness", s)) == 0.8
    assert run(scorer.score("faithfulness", s)) == 0.8
    assert len(calls["A"]) == 1 and len(calls["B"]) == 2


def test_scorer_raises_non_quota_errors_at_once():
    metrics = {"A": {"faithfulness": FakeMetric(exc=ValueError("bad schema"))},
               "B": {"faithfulness": FakeMetric(value=1.0)}}
    scorer = rr.KeyRotatingScorer(["A", "B"], metric_factory=lambda key: metrics[key], sleep=_no_sleep)
    with pytest.raises(ValueError):
        run(scorer.score("faithfulness", rr.to_sample(item(), {})))


def test_scorer_gives_up_after_all_rounds_busy():
    busy = RuntimeError("429 quota exceeded")
    metrics = {k: {"faithfulness": FakeMetric(exc=busy)} for k in ("A", "B")}
    scorer = rr.KeyRotatingScorer(["A", "B"], metric_factory=lambda key: metrics[key],
                                  sleep=_no_sleep, rounds=2)
    with pytest.raises(RuntimeError):
        run(scorer.score("faithfulness", rr.to_sample(item(), {})))


def test_judge_keys_order_puts_key_1_last_and_skips_missing_or_duplicate():
    env = {"GEMINI_API_KEY": "k1", "GEMINI_API_KEY2": "k2", "GEMINI_API_KEY4": "k4",
           "GEMINI_API_KEY3": "", "GEMINI_API_KEY5": "k5"}
    assert rr.judge_keys(env) == ["k5", "k2", "k4", "k1"]
    assert rr.judge_keys({"GEMINI_API_KEY2": "same", "GEMINI_API_KEY": "same"}) == ["same"]


def test_scorer_needs_a_key():
    with pytest.raises(SystemExit):
        rr.KeyRotatingScorer([], metric_factory=lambda key: {})


# ── scoring rows ─────────────────────────────────────────────────────────────

class FakeScorer:
    def __init__(self, values):
        self.values = values  # (id, metric) -> value or Exception

    async def score(self, name, sample):
        v = self.values.get((sample["id"], name), 0.5)
        if isinstance(v, Exception):
            raise v
        return v


def test_score_items_keeps_order_records_errors_and_nan():
    samples = [rr.to_sample(item("A-01"), {}), rr.to_sample(item("B-01", type_="unanswerable"), {}),
               rr.to_sample(item("C-01", error="boom"), {})]
    scorer = FakeScorer({("A-01", "context_recall"): RuntimeError("judge failed"),
                         ("A-01", "faithfulness"): 1.0,
                         ("B-01", "faithfulness"): float("nan")})
    seen = []
    rows = run(rr.score_items(samples, scorer, concurrency=2, on_row=seen.append))
    assert [r["id"] for r in rows] == ["A-01", "B-01", "C-01"]
    a, b, c = rows
    assert a["context_recall"] is None and "judge failed" in a["errors"]["context_recall"]
    assert a["context_precision"] == 0.5 and a["faithfulness"] == 1.0
    assert b["context_recall"] is None and b["context_precision"] is None
    assert b["faithfulness"] is None and "nan" in b["errors"]["faithfulness"]
    assert c["faithfulness"] is None and c["errors"] == {} and c["skipped"] is True
    assert len(seen) == 3


def test_resume_skips_rows_already_scored_without_errors():
    done = [{"id": "A-01", "group": "numeric", "manual_judge": 1, "context_recall": 1.0,
             "context_precision": 1.0, "faithfulness": 1.0, "errors": {}, "skipped": False},
            {"id": "B-01", "group": "numeric", "manual_judge": 1, "context_recall": None,
             "context_precision": 1.0, "faithfulness": 1.0, "errors": {"context_recall": "429"},
             "skipped": False}]
    samples = [rr.to_sample(item(i), {}) for i in ("A-01", "B-01", "C-01")]
    todo, kept = rr.split_resume(samples, done)
    assert [s["id"] for s in todo] == ["B-01", "C-01"]
    assert [r["id"] for r in kept] == ["A-01"]


# ── aggregates and side-by-side ──────────────────────────────────────────────

def rows_fixture():
    return [
        {"id": "A", "group": "numeric", "manual_judge": 1, "context_recall": 1.0,
         "context_precision": 0.5, "faithfulness": 1.0},
        {"id": "B", "group": "numeric", "manual_judge": 0, "context_recall": 0.0,
         "context_precision": 0.0, "faithfulness": 1.0},
        {"id": "C", "group": "unanswerable", "manual_judge": 1, "context_recall": None,
         "context_precision": None, "faithfulness": 1.0},
    ]


def test_aggregate_overall_and_by_group():
    agg = rr.aggregate(rows_fixture())
    assert agg["overall"]["context_recall"] == {"mean": 0.5, "n": 2}
    assert agg["overall"]["faithfulness"] == {"mean": 1.0, "n": 3}
    assert agg["by_group"]["unanswerable"]["context_recall"] == {"mean": None, "n": 0}


def test_agreement_with_manual_judge():
    a = rr.agreements(rows_fixture())
    assert a["context_recall"]["agree_rate"] == 1.0
    assert a["faithfulness"]["agree_rate"] == pytest.approx(2 / 3, abs=1e-4)


def test_side_by_side_table_lists_both_sources_per_group():
    ragas_agg = rr.aggregate(rows_fixture())
    own_agg = {"overall": {"context_recall": {"mean": 0.9, "n": 2},
                           "context_precision": {"mean": 0.4, "n": 2},
                           "faithfulness": {"mean": 0.95, "n": 3}},
               "by_group": {"numeric": {"context_recall": {"mean": 0.9, "n": 2},
                                        "context_precision": {"mean": 0.4, "n": 2},
                                        "faithfulness": {"mean": 0.9, "n": 2}}}}
    md = rr.side_by_side(own_agg, ragas_agg)
    assert "| **overall** | 0.900 | 0.500 |" in md
    assert "| unanswerable | — | — |" in md  # group missing from R-014 file
    assert md.count("\n") >= 4


def test_item_differences_flag_big_gaps():
    own_rows = [{"id": "A", "context_recall": 0.0, "context_precision": 0.5, "faithfulness": 1.0}]
    ragas_rows = [{"id": "A", "context_recall": 1.0, "context_precision": 0.45, "faithfulness": None}]
    diffs = rr.item_differences(own_rows, ragas_rows, threshold=0.5)
    assert diffs == [{"id": "A", "metric": "context_recall", "own": 0.0, "ragas": 1.0}]


def test_find_r014_file_picks_latest_judged_result(tmp_path):
    run_path = tmp_path / "rerank12-X.json"
    (tmp_path / "rag_metrics-rerank12-X-20260101T000000.json").write_text(
        json.dumps({"judge_model": "g", "aggregate": {}}), encoding="utf-8")
    (tmp_path / "rag_metrics-rerank12-X-20260102T000000.json").write_text(
        json.dumps({"judge_model": "g", "aggregate": {}}), encoding="utf-8")
    (tmp_path / "rag_metrics-rerank12-X-20260103T000000.json").write_text(
        json.dumps({"judge_model": None, "aggregate": {}}), encoding="utf-8")  # page-only run
    found = rr.find_r014_file(run_path, runs_dir=tmp_path)
    assert found.name == "rag_metrics-rerank12-X-20260102T000000.json"
    assert rr.find_r014_file(tmp_path / "other.json", runs_dir=tmp_path) is None


def test_markdown_report_has_ragas_table_side_by_side_and_spot_check_line():
    rows = rows_fixture()
    md = rr.markdown_report("run.json", rr.aggregate(rows), rr.agreements(rows),
                            side_md="SIDE-TABLE", errors=1, n_diffs=2)
    assert "R-015 RAGAS" in md and "SIDE-TABLE" in md
    assert "Claude spot-check" in md
    assert "Judge errors: 1" in md
    assert not math.isnan(rr.aggregate(rows)["overall"]["faithfulness"]["mean"])


def test_cli_backoff_defaults_to_30_and_can_be_raised():
    assert rr.build_parser().parse_args(["--run", "x.json"]).backoff == 30.0
    assert rr.build_parser().parse_args(["--run", "x.json", "--backoff", "60"]).backoff == 60.0


def test_judge_keys_can_be_limited_to_named_vars_in_given_order():
    env = {"GEMINI_API_KEY": "k1", "GEMINI_API_KEY2": "k2", "GEMINI_API_KEY5": "k5"}
    assert rr.judge_keys(env, names=("GEMINI_API_KEY2", "GEMINI_API_KEY5")) == ["k2", "k5"]


def test_cli_keys_and_call_gap():
    a = rr.build_parser().parse_args(["--run", "x.json"])
    assert a.keys is None and a.call_gap == 0.0
    a = rr.build_parser().parse_args(["--run", "x.json", "--keys", "GEMINI_API_KEY2,GEMINI_API_KEY5",
                                      "--call-gap", "4.5"])
    assert a.keys == "GEMINI_API_KEY2,GEMINI_API_KEY5" and a.call_gap == 4.5


def test_call_gap_spaces_calls_apart():
    clock = {"t": 100.0}
    slept = []

    async def fake_sleep(s):
        slept.append(s)
        clock["t"] += s

    gap = rr.CallGap(4.0, clock=lambda: clock["t"], sleep=fake_sleep)

    async def three():
        await gap.wait()          # first call goes at once
        clock["t"] += 1.0         # the call itself takes 1 s
        await gap.wait()          # waits the remaining 3 s
        clock["t"] += 10.0        # long pause: no wait needed
        await gap.wait()
    run(three())
    assert slept == [3.0]


def test_call_gap_zero_never_sleeps():
    async def boom(s):
        raise AssertionError("slept")
    gap = rr.CallGap(0, clock=lambda: 0.0, sleep=boom)
    run(gap.wait()); run(gap.wait())
