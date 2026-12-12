r"""R-015 (Slice 7-eval-b): RAGAS report on a saved run file, side by side with R-014.

Scores Faithfulness, ContextRecall and ContextPrecision from `ragas.metrics.collections`
(ragas 0.4.4) on the same saved run file that `eval/rag_metrics.py` scored, so the two
judges see identical chunks and answers. `unanswerable` items get faithfulness only.

Judge: `gemini-3.5-flash-lite` through Gemini's OpenAI-compatible endpoint (D-049),
`GEMINI_API_KEY2` -> `GEMINI_API_KEY3` on 429 (D-044). Milestone runs only (D-043):
ContextPrecision costs one judge call per retrieved chunk.

ragas lives only in `.venv-ragas` (D-048); this module imports it lazily, so its tests
run in `.venv`.

    .venv-ragas\Scripts\python -m eval.ragas_report --run eval/runs/rerank12-20261209T234644.json
"""

import argparse
import asyncio
import json
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    from eval import rag_metrics as rm
except ImportError:  # run as a script from eval/
    import rag_metrics as rm

ROOT = rm.ROOT
RUNS_DIR = rm.RUNS_DIR
RESULTS_MD = rm.RESULTS_MD
GOLDEN_SET = rm.GOLDEN_SET

JUDGE_MODEL = rm.JUDGE_MODEL
OPENAI_COMPAT_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
RAGAS_METRICS = ("context_recall", "context_precision", "faithfulness")
QUOTA_HINTS = rm.QUOTA_HINTS + ("ratelimit",)
# D-050 (amended): key 5 (fresh quota) first, then 2 -> 3 -> 4, key 1 (the answer model's key) last.
JUDGE_KEY_VARS = ("GEMINI_API_KEY5", "GEMINI_API_KEY2", "GEMINI_API_KEY3", "GEMINI_API_KEY4", "GEMINI_API_KEY")


def judge_keys(env=None, names=JUDGE_KEY_VARS):
    env = os.environ if env is None else env
    keys = []
    for name in names:
        value = env.get(name)
        if value and value not in keys:
            keys.append(value)
    return keys


# ── run file -> RAGAS samples ────────────────────────────────────────────────

def to_sample(item, golden):
    """One saved run item as RAGAS inputs; the reference is the current golden answer."""
    reference = (golden.get(item["id"]) or {}).get("expected_answer") or item.get("expected_answer")
    return {
        "id": item["id"],
        "group": rm.group_of(item),
        "manual_judge": item.get("manual_judge"),
        "user_input": item.get("question") or "",
        "response": item.get("answer"),
        "retrieved_contexts": [c.get("text") or "" for c in item.get("retrieved_chunks") or []],
        "reference": reference or "",
        "error": item.get("error"),
    }


def metric_tasks(sample):
    """Which metrics to run: none for errored/empty items, faithfulness only for unanswerable."""
    if sample.get("error") or not sample.get("response") or not sample.get("retrieved_contexts"):
        return []
    if sample["group"] == "unanswerable":
        return ["faithfulness"]
    return list(RAGAS_METRICS)


def kwargs_for(metric, sample):
    if metric == "faithfulness":
        keys = ("user_input", "response", "retrieved_contexts")
    elif metric == "context_recall":
        keys = ("user_input", "retrieved_contexts", "reference")
    elif metric == "context_precision":
        keys = ("user_input", "reference", "retrieved_contexts")
    else:
        raise ValueError(f"unknown metric {metric!r}")
    return {k: sample[k] for k in keys}


# ── judge with key rotation (D-044, D-049) ───────────────────────────────────

def is_quota_error(exc):
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(h in text for h in QUOTA_HINTS)


class CallGap:
    """`await wait()` before each judge LLM call keeps calls at least `gap` seconds
    apart (one context-precision score is ~12 calls, so pacing the score is not enough)."""

    def __init__(self, gap, clock=None, sleep=None):
        self.gap = float(gap or 0)
        self.clock = clock or time.monotonic
        self.sleep = sleep or asyncio.sleep
        self._next = None
        self._lock = None

    async def wait(self):
        if self.gap <= 0:
            return
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            now = self.clock()
            if self._next is not None and self._next > now:
                await self.sleep(self._next - now)
                now = self.clock()
            self._next = now + self.gap


def ragas_metric_factory(model=JUDGE_MODEL, base_url=OPENAI_COMPAT_URL, call_gap=None):
    """key -> {metric name: ragas metric}; imports ragas only when called."""
    def factory(key):
        from openai import AsyncOpenAI
        from ragas.llms import llm_factory
        from ragas.metrics.collections import ContextPrecision, ContextRecall, Faithfulness

        client = AsyncOpenAI(api_key=key, base_url=base_url)
        if call_gap is not None and call_gap.gap > 0:
            create = client.chat.completions.create

            async def paced_create(*a, **kw):
                await call_gap.wait()
                return await create(*a, **kw)
            client.chat.completions.create = paced_create
        llm = llm_factory(model, provider="openai", client=client)
        return {"context_recall": ContextRecall(llm=llm),
                "context_precision": ContextPrecision(llm=llm),
                "faithfulness": Faithfulness(llm=llm)}
    return factory


class KeyRotatingScorer:
    """`await score(metric, sample)` -> float. On a quota/busy error it moves to the
    next key; when every key is busy it waits `backoff` seconds and tries again."""

    def __init__(self, keys, metric_factory=None, backoff=30.0, rounds=4, sleep=None):
        if not keys:
            raise SystemExit("No judge key set in .env (GEMINI_API_KEY5/2/3/4, then GEMINI_API_KEY; D-050).")
        self.keys = list(keys)
        self.factory = metric_factory or ragas_metric_factory()
        self.backoff, self.rounds = backoff, rounds
        self.sleep = sleep or asyncio.sleep
        self._index = 0
        self._metrics = {}

    def _metric(self, index, name):
        if index not in self._metrics:
            self._metrics[index] = self.factory(self.keys[index])
        return self._metrics[index][name]

    async def score(self, name, sample):
        last = None
        for round_ in range(self.rounds):
            for step in range(len(self.keys)):
                index = (self._index + step) % len(self.keys)
                try:
                    result = await self._metric(index, name).ascore(**kwargs_for(name, sample))
                    self._index = index
                    return getattr(result, "value", result)
                except Exception as exc:  # noqa: BLE001
                    if not is_quota_error(exc):
                        raise
                    last = exc
            if round_ < self.rounds - 1 and self.backoff:
                await self.sleep(self.backoff)
        raise last


# ── scoring ──────────────────────────────────────────────────────────────────

def _empty_row(sample):
    return {"id": sample["id"], "group": sample["group"], "manual_judge": sample["manual_judge"],
            "context_recall": None, "context_precision": None, "faithfulness": None,
            "errors": {}, "skipped": False}


async def _score_one(sample, scorer):
    row = _empty_row(sample)
    tasks = metric_tasks(sample)
    row["skipped"] = not tasks
    for name in tasks:
        try:
            value = await scorer.score(name, sample)
        except Exception as exc:  # noqa: BLE001 - keep the run going, record the failure
            row["errors"][name] = f"{type(exc).__name__}: {str(exc)[:200]}"
            continue
        if value is None or (isinstance(value, float) and math.isnan(value)):
            row["errors"][name] = "nan (the judge found no statements to score)"
        else:
            row[name] = round(float(value), 4)
    return row


async def score_items(samples, scorer, concurrency=4, on_row=None):
    """Rows in the order of `samples`; at most `concurrency` items in flight."""
    gate = asyncio.Semaphore(max(1, concurrency))

    async def one(sample):
        async with gate:
            row = await _score_one(sample, scorer)
        if on_row:
            on_row(row)
        return row

    return list(await asyncio.gather(*(one(s) for s in samples)))


def split_resume(samples, done_rows):
    """Keep rows scored without errors; re-score everything else."""
    kept = [r for r in done_rows if not r.get("errors")]
    done_ids = {r["id"] for r in kept}
    return [s for s in samples if s["id"] not in done_ids], kept


# ── aggregates and report ────────────────────────────────────────────────────

def aggregate(rows):
    groups = sorted({r["group"] for r in rows})
    return {
        "overall": {m: rm._mean(rows, m) for m in RAGAS_METRICS},
        "by_group": {g: {m: rm._mean([r for r in rows if r["group"] == g], m) for m in RAGAS_METRICS}
                     for g in groups},
    }


def agreements(rows):
    return {m: rm.agreement(rows, m) for m in RAGAS_METRICS}


def _cell(agg, group, metric):
    block = agg.get("overall") if group == "overall" else (agg.get("by_group") or {}).get(group)
    mean = ((block or {}).get(metric) or {}).get("mean")
    return "—" if mean is None else f"{mean:.3f}"


def side_by_side(own_agg, ragas_agg):
    """R-014 (own judge) next to RAGAS, overall and per group."""
    header = "| Group | " + " | ".join(f"{m} own | {m} RAGAS" for m in RAGAS_METRICS) + " |"
    lines = [header, "|---|" + "---|" * (2 * len(RAGAS_METRICS))]
    groups = ["overall"] + sorted(set((own_agg.get("by_group") or {})) | set(ragas_agg["by_group"]))
    for g in groups:
        label = "**overall**" if g == "overall" else g
        cells = []
        for m in RAGAS_METRICS:
            cells += [_cell(own_agg, g, m), _cell(ragas_agg, g, m)]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def item_differences(own_rows, ragas_rows, threshold=0.5):
    own = {r["id"]: r for r in own_rows}
    diffs = []
    for r in ragas_rows:
        o = own.get(r["id"])
        if not o:
            continue
        for m in RAGAS_METRICS:
            a, b = o.get(m), r.get(m)
            if a is not None and b is not None and abs(a - b) >= threshold:
                diffs.append({"id": r["id"], "metric": m, "own": a, "ragas": b})
    return diffs


def find_r014_file(run_path, runs_dir=RUNS_DIR):
    """Latest judged R-014 result for this run file, or None."""
    candidates = sorted(Path(runs_dir).glob(f"rag_metrics-{Path(run_path).stem}-*.json"))
    for path in reversed(candidates):
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("judge_model"):
                return path
        except (OSError, ValueError):
            continue
    return None


def _fmt(cell):
    return "—" if cell["mean"] is None else f"{cell['mean']:.3f} (n={cell['n']})"


def markdown_report(run_name, agg, agrees, side_md, errors, n_diffs):
    lines = [f"### R-015 RAGAS — `{run_name}` ({datetime.now():%Y-%m-%d})", "",
             "| Group | " + " | ".join(RAGAS_METRICS) + " |",
             "|---|" + "---|" * len(RAGAS_METRICS),
             "| **overall** | " + " | ".join(_fmt(agg["overall"][m]) for m in RAGAS_METRICS) + " |"]
    for group, cells in agg["by_group"].items():
        lines.append(f"| {group} | " + " | ".join(_fmt(cells[m]) for m in RAGAS_METRICS) + " |")
    lines += ["", "RAGAS agreement with `manual_judge` (metric >= 0.5 = pass):", "",
              "| Metric | n | agree | mean when manual=1 | mean when manual=0 |", "|---|---|---|---|---|"]
    for metric, a in agrees.items():
        lines.append(f"| {metric} | {a['n']} | {a['agree_rate']} | {a['mean_when_manual_1']} | "
                     f"{a['mean_when_manual_0']} |")
    lines += ["", "Side by side with R-014 (same run file, same judge model):", "", side_md, "",
              f"Items where the two judges differ by >= 0.5 on a metric: {n_diffs}.",
              "Claude spot-check: pending (see the spot-check file).",
              f"Judge errors: {errors}. Judge `{JUDGE_MODEL}` via the OpenAI-compatible endpoint "
              "(D-049); ragas 0.4.4; diagnostic only (D-043).", ""]
    return "\n".join(lines)


# ── CLI ──────────────────────────────────────────────────────────────────────

def _write(path, payload):
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def build_parser():
    ap = argparse.ArgumentParser(description="R-015 RAGAS report on a saved run file.")
    ap.add_argument("--run", required=True, help="saved run file, e.g. eval/runs/rerank12-....json")
    ap.add_argument("--r014", help="R-014 result file (default: latest judged one for this run)")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--limit", type=int, help="score only the first N items (smoke test)")
    ap.add_argument("--resume", help="earlier ragas result file; rows without errors are kept")
    ap.add_argument("--spot-check", type=int, default=20)
    ap.add_argument("--no-results-md", action="store_true", help="do not append to docs/RESULTS.md")
    ap.add_argument("--backoff", type=float, default=30.0,
                    help="seconds to wait when every key is rate-limited (60 = a full RPM window)")
    ap.add_argument("--keys", help="comma-separated .env key names to use, in order "
                                   "(default: the D-050 order)")
    ap.add_argument("--call-gap", type=float, default=0.0,
                    help="minimum seconds between judge LLM calls (4.5 keeps one key under 15 RPM)")
    return ap


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    args = build_parser().parse_args(argv)

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")

    run_path = Path(args.run)
    run = json.loads(run_path.read_text(encoding="utf-8"))
    golden = {g["id"]: g for g in json.loads(GOLDEN_SET.read_text(encoding="utf-8"))}
    items = run["items"][: args.limit] if args.limit else run["items"]
    samples = [to_sample(i, golden) for i in items]

    kept = []
    if args.resume:
        prev = json.loads(Path(args.resume).read_text(encoding="utf-8"))
        samples, kept = split_resume(samples, prev.get("items") or [])
        print(f"resume: {len(kept)} rows kept, {len(samples)} to score", flush=True)

    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    out = RUNS_DIR / f"ragas-{run_path.stem}-{stamp}.json"
    header = {"run": str(run_path), "judge_model": JUDGE_MODEL, "ragas_version": None}
    try:
        import ragas
        header["ragas_version"] = ragas.__version__
    except ImportError:
        raise SystemExit("ragas is not installed here: run this in .venv-ragas (D-048).")

    done = list(kept)

    def on_row(row):
        done.append(row)
        errs = row["errors"]
        print(f"[{len(done)}/{len(kept) + len(samples)}] {row['id']}"
              + (f"  errors: {list(errs)}" if errs else ""), flush=True)
        _write(out, {**header, "partial": True, "items": done})

    names = tuple(n.strip() for n in args.keys.split(",")) if args.keys else JUDGE_KEY_VARS
    scorer = KeyRotatingScorer(judge_keys(names=names), backoff=args.backoff,
                               metric_factory=ragas_metric_factory(call_gap=CallGap(args.call_gap)))
    print(f"judge keys in rotation: {len(scorer.keys)} ({', '.join(names)}); call gap {args.call_gap}s", flush=True)
    rows = kept + asyncio.run(score_items(samples, scorer, args.concurrency, on_row=on_row))
    order = {i["id"]: n for n, i in enumerate(items)}
    rows.sort(key=lambda r: order.get(r["id"], len(order)))

    agg, agrees = aggregate(rows), agreements(rows)
    errors = sum(len(r["errors"]) for r in rows)
    r014_path = Path(args.r014) if args.r014 else find_r014_file(run_path)
    if r014_path:
        r014 = json.loads(r014_path.read_text(encoding="utf-8"))
        side_md = side_by_side(r014.get("aggregate") or {}, agg)
        diffs = item_differences(r014.get("items") or [], rows)
    else:
        side_md, diffs = "(no judged R-014 result file found for this run)", []

    _write(out, {**header, "partial": False, "r014_file": str(r014_path) if r014_path else None,
                 "aggregate": agg, "agreement": agrees, "judge_errors": errors,
                 "differences": diffs, "items": rows})
    spot = RUNS_DIR / f"ragas_spotcheck-{run_path.stem}-{stamp}.json"
    by_id = {i["id"]: i for i in items}
    own_by_id = {r["id"]: r for r in (r014.get("items") or [])} if r014_path else {}
    sample = rm.spot_check_sample(rows, n=args.spot_check)
    _write(spot, [{**r, "own": {m: (own_by_id.get(r["id"]) or {}).get(m) for m in RAGAS_METRICS},
                   "question": by_id[r["id"]]["question"],
                   "expected_answer": golden.get(r["id"], {}).get("expected_answer"),
                   "answer": by_id[r["id"]].get("answer")} for r in sample])

    report = markdown_report(run_path.name, agg, agrees, side_md, errors, len(diffs))
    print("\n" + report)
    print(f"results: {out}\nspot-check sample: {spot}")
    if not args.no_results_md and not args.limit:
        with open(RESULTS_MD, "a", encoding="utf-8", newline="\r\n") as handle:
            handle.write("\n" + report)
        print(f"appended to {RESULTS_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
