"""Run N of the IPO RAG golden set (Slice 2c, R-002 / R-003).

Usage:
    .venv\\Scripts\\python -m eval.run_eval --mode baseline --local

What a run does, per item:
1. `api.retrieval.get_rag_chain` retrieves from the frozen `exp_*` collection and
   answers — the exact code prod `/chat` uses (Slice 2b), only the LLM is pinned.
2. `retrieval_recall_py` scores the retrieved chunk pages against `page_ref`.
3. `numeric_match_py` scores the figure — or one judge call for qualitative and
   unanswerable items.
Results go to `eval/runs/<mode>-<timestamp>.json`; the summary is printed and
becomes the `docs/RESULTS.md` row.

Model policy (user decision 2026-12-03):
    SOU AI chatbot   -> gemini-3.1-flash-lite   (prod chat)
    IPO extraction   -> gemini-3.5-flash-lite   (Slice 3)
    eval generation  -> gemini-3.5-flash-lite primary, gemini-3.1-flash-lite fallback
    eval judge       -> gemini-3.5-flash-lite
The eval starts on 3.5 because 3.1 was returning sustained 503s on 2026-12-03;
if 3.5 fails, the run switches to 3.1 mid-flight and records which model answered.

`_get_llm()` prefers Groq whenever `GROQ_API_KEY` is set, and its Groq free tier
is 8K TPM / 200K TPD — far too small for ~189 calls — so this harness removes
that key from its own process and pins the model explicitly. `api/retrieval.py`
itself is untouched (it is outside this slice's file list).

Rate limits (both Flash-Lite models): 15 RPM, 500 RPD, 250K TPM per API key. A
chain invoke spends two model calls (question rewrite + answer) and a judged item
adds one, so the default pacer is 6 invokes/minute ≈ 12-14 calls/minute. When a
key returns 429 RESOURCE_EXHAUSTED the run moves to `GEMINI_API_KEY2` on the same
model, and only then to the fallback model.

`--no-judge` skips LLM grading entirely: numeric items are still scored by
`numeric_match_py`, and the qualitative / unanswerable answers are left with
`judge: null` so the assistant can grade them against the reference answers.
"""

import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOLDEN_SET = ROOT / "eval" / "golden_set.json"
RUNS_DIR = ROOT / "eval" / "runs"

PRIMARY_MODEL = "gemini-3.5-flash-lite"
FALLBACK_MODEL = "gemini-3.1-flash-lite"
GEN_MODEL = PRIMARY_MODEL  # the model a run starts on (and the RESULTS row default)
JUDGE_MODEL = "gemini-3.5-flash-lite"

DEFAULT_RPM = 6
MAX_CONSECUTIVE_FAILURES = 5


class UnverifiedGoldenSet(RuntimeError):
    """Raised when any golden-set item is not VERIFIED (D-010)."""


# --- golden set ------------------------------------------------------------


def load_items(path=GOLDEN_SET):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def select_items(items, mode, limit=None):
    """Verified items for this run: `tuning` unless the mode is `holdout`."""
    unverified = [item["id"] for item in items if item.get("status") != "VERIFIED"]
    if unverified:
        raise UnverifiedGoldenSet(
            f"{len(unverified)} golden-set item(s) are not VERIFIED: "
            f"{', '.join(unverified[:10])}{' …' if len(unverified) > 10 else ''}. "
            "Verify them first (D-010); the harness refuses to score unverified items."
        )

    split = "holdout" if mode == "holdout" else "tuning"
    selected = [item for item in items if item.get("split") == split]
    if limit:
        selected = selected[:limit]
    return selected


# --- backend + models ------------------------------------------------------


def resolve_backend(local=False):
    """`--local` always wins; a missing key falls back to local instead of failing."""
    if local:
        return "local"
    return "langsmith" if os.environ.get("LANGSMITH_API_KEY") else "local"


# Ordered Gemini keys. When the first key runs out (429 RESOURCE_EXHAUSTED) the
# run rebuilds the model on the next key before it considers a model fallback.
KEY_ENV_VARS = ("GEMINI_API_KEY", "GEMINI_API_KEY2")


def api_keys():
    """Every configured Gemini key, in priority order (no duplicates)."""
    keys = []
    for index, name in enumerate(KEY_ENV_VARS):
        value = os.environ.get(name)
        if not value and index == 0:
            value = os.environ.get("GOOGLE_API_KEY")
        if value and value not in keys:
            keys.append(value)
    return keys


def api_key():
    keys = api_keys()
    if not keys:
        raise SystemExit(
            "GEMINI_API_KEY is not set. Add it to the gitignored .env (see .env.example) — "
            f"runs need {PRIMARY_MODEL} (or {FALLBACK_MODEL}) for answers and "
            f"{JUDGE_MODEL} for the judge."
        )
    return keys[0]


def make_llm(model, key=None):
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(model=model, temperature=0, api_key=key or api_key())


def pin_models(gen_model=GEN_MODEL, judge_model=JUDGE_MODEL):
    """Build the generation + judge models and pin `api.retrieval._get_llm`."""
    # D-011: Groq's 8K TPM / 200K TPD cannot carry a run; drop it from this process.
    os.environ.pop("GROQ_API_KEY", None)

    gen = make_llm(gen_model)
    judge = make_llm(judge_model)

    import api.retrieval as retrieval

    # Eval-only seam: the chain asks `_get_llm()` for its model, so this pins the
    # model without editing prod code. Every other retrieval setting is untouched.
    retrieval._get_llm = lambda: gen
    return gen, judge


_QUOTA_HINTS = ("429", "resource_exhausted", "quota", "rate limit", "overloaded", "503", "unavailable")


def preflight_one(name, llm, attempts=4, backoff=20.0):
    """True if the model answers; False only when retryable failures run out.

    A 503 "high demand" / 429 means the id is valid but the model is busy, so those
    are retried and reported as unavailable; a 404 (bad id) is fatal immediately.
    """
    for attempt in range(1, attempts + 1):
        try:
            llm.invoke("Reply with the single word OK.")
            return True
        except Exception as exc:  # noqa: BLE001 - surfaced verbatim to the user
            text = f"{type(exc).__name__}: {exc}".lower()
            retryable = any(hint in text for hint in _QUOTA_HINTS)
            if not retryable:
                raise SystemExit(
                    f"Preflight failed for {name} ({type(exc).__name__}): {exc}"
                ) from exc
            if attempt == attempts:
                print(f"  preflight {name}: unavailable after {attempts} attempts", flush=True)
                return False
            print(
                f"  preflight {name}: transient failure {attempt}/{attempts} "
                f"({str(exc)[:90]}) — retrying in {backoff:.0f}s",
                flush=True,
            )
            time.sleep(backoff)
    return False


def activate_models(
    primary=PRIMARY_MODEL,
    fallback=FALLBACK_MODEL,
    judge_model=JUDGE_MODEL,
    use_judge=True,
):
    """Pick a generation model that answers on some key, then pin it.

    Order tried: primary on each configured key, then fallback on each key.
    Returns `(gen, judge, model_name, judge_name, key_index)`; `judge` is None
    when `use_judge=False` (answers are graded by the assistant afterwards).
    """
    keys = api_keys()
    gen = name = None
    key_index = 0
    for model in (primary, fallback):
        for index in range(len(keys)):
            label = model if len(keys) == 1 else f"{model} (key #{index + 1})"
            candidate = make_llm(model, key=keys[index])
            if preflight_one(label, candidate):
                gen, name, key_index = candidate, model, index
                break
        if gen is not None:
            break

    if gen is None:
        raise SystemExit(
            f"Neither {primary} nor {fallback} answers on any configured key "
            f"({len(keys)} key(s)). Both are 15 RPM / 500 RPD / 250K TPM; retry when "
            "Google's capacity returns or add another key as GEMINI_API_KEY2."
        )

    import api.retrieval as retrieval

    retrieval._get_llm = lambda: gen

    judge = None
    judge_name = "manual"
    if use_judge:
        judge = make_llm(judge_model, key=keys[key_index])
        judge_name = judge_model
        if not preflight_one(f"judge {judge_model}", judge):
            # The judge shares the 3.5 pool, so a 3.5 outage takes out both roles.
            judge_name = fallback
            judge = make_llm(fallback, key=keys[key_index])
            print(f"  judge unavailable — using fallback {fallback}", flush=True)
            if not preflight_one(f"judge fallback {fallback}", judge):
                raise SystemExit(
                    f"Neither {judge_model} nor {fallback} can judge; "
                    "rerun with --no-judge to grade the answers manually."
                )

    return gen, judge, name, judge_name, key_index


# --- pacing + retries ------------------------------------------------------


class Pacer:
    """Spaces calls to stay under the per-minute quota (15 RPM on Flash-Lite)."""

    def __init__(self, rpm=DEFAULT_RPM):
        self.interval = 60.0 / rpm if rpm else 0.0
        self._last = 0.0

    def wait(self):
        if not self.interval:
            return
        delay = self.interval - (time.monotonic() - self._last)
        if delay > 0:
            time.sleep(delay)
        self._last = time.monotonic()


def call_with_retry(fn, pacer, attempts=3, backoff=20.0):
    for attempt in range(1, attempts + 1):
        pacer.wait()
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            text = f"{type(exc).__name__}: {exc}".lower()
            retryable = any(hint in text for hint in _QUOTA_HINTS)
            if attempt == attempts or not retryable:
                raise
            time.sleep(backoff * attempt)
    raise RuntimeError("unreachable")


def _text(response):
    content = getattr(response, "content", response)
    if isinstance(content, list):
        return " ".join(
            part if isinstance(part, str) else str(part.get("text", part))
            for part in content
        )
    return str(content)


def judge_item(judge, item, answer, pacer):
    from langchain_core.messages import HumanMessage, SystemMessage

    from eval import evaluators as ev

    response = call_with_retry(
        lambda: judge.invoke(
            [
                SystemMessage(content=ev.JUDGE_SYSTEM),
                HumanMessage(content=ev.build_judge_prompt(item, answer)),
            ]
        ),
        pacer,
    )
    parsed = ev.parse_verdict(_text(response))
    if parsed is None:
        return None, f"judge reply had no verdict: {_text(response)[:200]}"
    correct, reason = parsed
    return (1.0 if correct else 0.0), reason


# --- payload ---------------------------------------------------------------


def manual_aggregate(rows):
    """manual_judge totals over judged, non-errored rows (D-021). Counts, not means."""
    judged = [r for r in rows if r.get("manual_judge") is not None and not r.get("error")]
    by_type = {}
    for r in judged:
        t = by_type.setdefault(r.get("type"), {"pass": 0, "n": 0, "rate": None})
        t["pass"] += int(r["manual_judge"])
        t["n"] += 1
    for t in by_type.values():
        t["rate"] = round(t["pass"] / t["n"], 4)
    passed = sum(int(r["manual_judge"]) for r in judged)
    return {
        "manual_judge_pass": passed if judged else None,
        "manual_judge_total": len(judged),
        "manual_judge_rate": round(passed / len(judged), 4) if judged else None,
        "manual_judge_by_type": by_type,
    }


def record_retrieval(row, item, docs):
    """Store what was retrieved (chunk ids + text) and step 2 of the D-027 check."""
    from eval import evaluators as ev

    chunks = []
    for doc in docs:
        metadata = doc.metadata or {}
        page = metadata.get("page")
        chunks.append({
            "id": metadata.get("_id"),
            "page": int(page) if isinstance(page, (int, float)) and not isinstance(page, bool) else page,
            "type": metadata.get("type"),
            "text": doc.page_content,
        })
    row["retrieved_chunks"] = chunks
    row["retrieved_pages"] = sorted({c["page"] for c in chunks if isinstance(c["page"], int)})
    row["step_retrieved"] = (
        any(ev.figure_in_text(c["text"], item["expected_answer"]) for c in chunks)
        if item["type"] == "numeric" else None
    )
    row["cited_pages"] = ev.cited_pages(row.get("answer"))
    return row


def merge_index_check(rows, check_path):
    """Copy step 1 (indexed, readable) from an eval/check_index.py file into rows."""
    check = json.loads(Path(check_path).read_text(encoding="utf-8"))
    results = check.get("items", {})
    for row in rows:
        found = results.get(row.get("id"))
        if found:
            row["step_indexed"] = found.get("indexed")
            row["step_readable"] = found.get("readable")
    return rows


def latest_index_check(prefix, runs_dir=RUNS_DIR):
    matches = sorted(Path(runs_dir).glob(f"check_index-{prefix}*.json"))
    return matches[-1] if matches else None


def three_step_aggregate(rows):
    """D-027 funnel over numeric, non-errored rows; sets each row's failure_stage.

    "Answered" is the manual verdict when there is one (D-021), else numeric_match.
    """
    from eval import evaluators as ev

    numeric = [r for r in rows if r.get("type") == "numeric" and not r.get("error")]
    stages = {}
    counts = {"indexed": 0, "readable": 0, "retrieved": 0, "answered": 0}
    for row in numeric:
        answered = (row["manual_judge"] == 1 if row.get("manual_judge") is not None
                    else (row.get("numeric") == 1.0 if row.get("numeric") is not None else None))
        steps = {"indexed": row.get("step_indexed"), "readable": row.get("step_readable"),
                 "retrieved": row.get("step_retrieved"), "answered": answered}
        for key, value in steps.items():
            counts[key] += value is True
        row["failure_stage"] = ev.failure_stage(**steps)
        stages[row["failure_stage"]] = stages.get(row["failure_stage"], 0) + 1
    return {
        "numeric_n": len(numeric),
        "index_check_n": sum(1 for r in numeric if r.get("step_indexed") is not None),
        **counts,
        "stages": stages,
    }


def score_recall(row, item, docs):
    """recall@8 on the first 8 chunks (comparable across runs) + recall over all sent."""
    from eval import evaluators as ev

    recall = ev.retrieval_recall_py(docs[:8], item["page_ref"], k=len(docs[:8]) or None)
    row["recall"] = recall["score"]
    row["recall_comment"] = recall["comment"]
    row["recall_all"] = ev.retrieval_recall_py(docs, item["page_ref"], k=len(docs) or None)["score"]


def build_payload(mode, prefix, backend, rows, elapsed_s, models=None):
    from eval import evaluators as ev

    models = models or {"generation": GEN_MODEL, "judge": JUDGE_MODEL}
    recalled = [r["recall"] for r in rows if r.get("recall") is not None]
    recalled_all = [r.get("recall_all", r["recall"]) for r in rows if r.get("recall") is not None]
    numeric = [r["numeric"] for r in rows if r.get("numeric") is not None]
    judged = [r["judge"] for r in rows if r.get("judge") is not None]
    latencies = [r["latency_ms"] for r in rows if r.get("latency_ms")]
    errors = [r["id"] for r in rows if r.get("error")]

    def mean(values):
        return round(sum(values) / len(values), 4) if values else None

    return {
        "mode": mode,
        "split": "holdout" if mode == "holdout" else "tuning",
        "collection_prefix": prefix,
        "retrieval_mode": os.environ.get("RETRIEVAL_MODE", "dense"),
        "reranker": os.environ.get("ENABLE_RERANKER", "").strip().lower() in ("true", "1", "yes"),
        "query_rewrite": os.environ.get("QUERY_REWRITE", "").strip().lower() not in ("false", "0", "no"),
        # unset: what the retriever really uses (hybrid default 12, dense MMR 8)
        "retrieval_k": int(os.environ.get("RETRIEVAL_TOP_K", "").strip()
                           or (12 if os.environ.get("RETRIEVAL_MODE", "dense") == "hybrid" else 8)),
        "backend": backend,
        "models": models,
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "elapsed_s": round(elapsed_s, 1),
        "aggregate": {
            "items": len(rows),
            "errors": len(errors),
            "error_ids": errors,
            "retrieval_recall@8": mean(recalled),
            # over every chunk sent to the answer model (= @8 unless RETRIEVAL_TOP_K differs)
            "retrieval_recall@k": mean(recalled_all),
            "recall_n": len(recalled),
            "numeric_pass": mean(numeric),
            "numeric_n": len(numeric),
            "judge_pass": mean(judged),
            "judge_n": len(judged),
            "latency_ms": {
                "mean": round(statistics.fmean(latencies), 1) if latencies else None,
                "p50": round(statistics.median(latencies), 1) if latencies else None,
                "max": round(max(latencies), 1) if latencies else None,
            },
            **manual_aggregate(rows),
            "three_step": three_step_aggregate(rows),
            "citation_accuracy": ev.citation_accuracy(rows),
        },
        "items": rows,
    }


# --- main loop -------------------------------------------------------------


def run(mode, local, limit=None, rpm=DEFAULT_RPM, out_dir=RUNS_DIR, models=None, judge_enabled=True):
    from eval import evaluators as ev

    items = select_items(load_items(), mode, limit=limit)
    prefix = ev.prefix_for_mode(mode)
    # The run mode decides how retrieval queries the index (no stale env value).
    os.environ["RETRIEVAL_MODE"] = ev.retrieval_mode_for(mode)
    os.environ["ENABLE_RERANKER"] = "true" if ev.reranker_for(mode) else "false"
    os.environ["RETRIEVAL_TOP_K"] = str(ev.top_k_for(mode))
    os.environ["QUERY_REWRITE"] = "true" if ev.query_rewrite_for(mode) else "false"
    backend = resolve_backend(local)
    if backend == "local":
        os.environ["LANGSMITH_TRACING"] = "false"

    print(f"Run mode        : {mode}")
    print(f"Split           : {'holdout' if mode == 'holdout' else 'tuning'}")
    print(f"Items           : {len(items)}")
    print(f"Collection      : {prefix}<ipo_name>")
    print(f"Retrieval mode  : {os.environ['RETRIEVAL_MODE']}")
    print(f"Reranker        : {os.environ['ENABLE_RERANKER']}")
    print(f"Top k to model  : {os.environ['RETRIEVAL_TOP_K']}")
    print(f"Query rewrite   : {os.environ['QUERY_REWRITE']}")
    print(f"Generation model: {PRIMARY_MODEL} (fallback {FALLBACK_MODEL})")
    print(f"API keys        : {len(api_keys())}")
    print(
        f"Judge model     : {JUDGE_MODEL}"
        if judge_enabled
        else "Judge model     : none (manual review, 0 judge calls)"
    )
    print(f"Pacing          : {rpm} invokes/min (~{rpm * 2}-{rpm * 2 + 1} calls/min)")
    print(f"Backend         : {backend}")
    print("-" * 78, flush=True)

    requested_gen = (models or {}).get("generation", PRIMARY_MODEL)
    requested_judge = (models or {}).get("judge", JUDGE_MODEL)

    gen, judge, active_model, active_judge, key_index = activate_models(
        primary=requested_gen,
        fallback=FALLBACK_MODEL if requested_gen != FALLBACK_MODEL else PRIMARY_MODEL,
        judge_model=requested_judge,
        use_judge=judge_enabled,
    )

    import api.retrieval as retrieval

    pacer = Pacer(rpm)
    chains = {}
    rows = []
    started = time.time()
    consecutive_failures = 0
    state = {"model": active_model, "switched": False, "key": key_index}

    def attempt(item):
        """Answer + score one item. Raises on transport/quota failure."""
        collection = prefix + item["ipo_name"]
        row = {
            "id": item["id"],
            "type": item["type"],
            "ipo_name": item["ipo_name"],
            "collection": collection,
            "model": state["model"],
            "api_key_slot": state["key"] + 1,
            "question": item["question"],
            "expected_answer": item["expected_answer"],
            "page_ref": item["page_ref"],
            "answer": "",
            "retrieved_pages": [],
            "recall": None,
            "recall_comment": None,
            "numeric": None,
            "numeric_comment": None,
            "judge": None,
            "judge_comment": None,
            "manual_judge": None,
            "manual_judge_comment": None,
            "latency_ms": None,
            "error": None,
        }

        chain = chains.get(collection)
        if chain is None:
            chain = retrieval.get_rag_chain(item["ipo_name"], collection=collection)
            chains[collection] = chain

        begin = time.perf_counter()
        result = call_with_retry(
            lambda: chain.invoke(
                {"input": item["question"], "chat_history": []},
                config={"run_name": item["id"]},
            ),
            pacer,
        )
        row["latency_ms"] = round((time.perf_counter() - begin) * 1000, 1)

        docs = result.get("context") or []
        row["answer"] = result.get("answer", "")
        record_retrieval(row, item, docs)

        score_recall(row, item, docs)

        if item["type"] == "numeric":
            numeric = ev.numeric_match_py(row["answer"], item["expected_answer"],
                                             question=item["question"])
            row["numeric"] = numeric["score"]
            row["numeric_comment"] = numeric["comment"]
        elif judge is None:
            row["judge_comment"] = "manual review pending (no LLM judge in this run)"
        else:
            score, reason = judge_item(judge, item, row["answer"], pacer)
            row["judge"] = score
            row["judge_comment"] = reason
        return row

    for index, item in enumerate(items, start=1):
        row = None
        try:
            row = attempt(item)
        except Exception as exc:  # noqa: BLE001 - a single item must not kill the run
            message = f"{type(exc).__name__}: {exc}"
            quota_like = any(hint in message.lower() for hint in _QUOTA_HINTS)
            if quota_like:
                # Key 1 exhausted? Move to key 2 on the same model first.
                keys = api_keys()
                if state["key"] + 1 < len(keys) and not state["switched"]:
                    state["key"] += 1
                    print(
                        f"  switching Gemini key: #{state['key']} -> #{state['key'] + 1}",
                        flush=True,
                    )
                    gen = make_llm(state["model"], key=keys[state["key"]])
                    retrieval._get_llm = lambda: gen
                    chains.clear()
                    try:
                        row = attempt(item)
                    except Exception as retry_exc:  # noqa: BLE001
                        message = f"{type(retry_exc).__name__}: {retry_exc}"

                if row is None and not state["switched"]:
                    other = (
                        FALLBACK_MODEL if state["model"] == PRIMARY_MODEL else PRIMARY_MODEL
                    )
                    print(
                        f"  switching generation model: {state['model']} -> {other}",
                        flush=True,
                    )
                    state["switched"] = True
                    state["model"] = other
                    gen = make_llm(other, key=keys[state["key"]])
                    retrieval._get_llm = lambda: gen
                    chains.clear()
                    try:
                        row = attempt(item)
                    except Exception as retry_exc:  # noqa: BLE001
                        message = f"{type(retry_exc).__name__}: {retry_exc}"

            if row is None:
                row = {"id": item["id"], "type": item["type"], "model": state["model"],
                       "error": message, "recall": None, "numeric": None, "judge": None,
                       "manual_judge": None, "manual_judge_comment": None,
                       "latency_ms": None}
                consecutive_failures += 1
                print(f"[{index:>2}/{len(items)}] {item['id']:<12} ERROR {message}", flush=True)
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    raise SystemExit(
                        f"{consecutive_failures} consecutive failures — stopping before burning "
                        f"more quota. Last error: {message}"
                    )

        if row is not None and row.get("error") is None:
            consecutive_failures = 0
            status = (
                f"numeric={row['numeric']}" if row.get("numeric") is not None
                else f"judge={row['judge']}"
            )
            print(
                f"[{index:>2}/{len(items)}] {item['id']:<12} {item['type']:<12} "
                f"recall={row['recall']:.0f} {status:<14} {row['latency_ms']:.0f} ms",
                flush=True,
            )

        rows.append(row)

    elapsed = time.time() - started
    check_path = latest_index_check(prefix)
    if check_path:
        merge_index_check(rows, check_path)
        print(f"index check     : {check_path.name} (step 1 merged)")
    else:
        print(f"index check     : none for {prefix} (run eval.check_index first for step 1)")
    payload = build_payload(
        mode, prefix, backend, rows, elapsed,
        models={"generation": active_model, "judge": active_judge},
    )

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    path = out_dir / f"{mode}-{stamp}.json"
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)

    aggregate = payload["aggregate"]
    print("-" * 78)
    print(f"generation model: {active_model}")
    print(f"judge model     : {active_judge}")
    print(f"items           : {aggregate['items']}  (errors {aggregate['errors']})")
    print(f"retrieval_recall@8: {aggregate['retrieval_recall@8']}  (n={aggregate['recall_n']})")
    print(f"retrieval_recall@k: {aggregate['retrieval_recall@k']}  (k={payload['retrieval_k']})")
    print(f"numeric_pass    : {aggregate['numeric_pass']}  (n={aggregate['numeric_n']})")
    print(f"judge_pass      : {aggregate['judge_pass']}  (n={aggregate['judge_n']})")
    print(f"three-step      : {aggregate['three_step']}")
    print(f"citations       : {aggregate['citation_accuracy']}")
    print(f"latency ms      : {aggregate['latency_ms']}")
    print(f"elapsed         : {payload['elapsed_s']} s")
    print(f"results         : {path}")
    return payload, path


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - console may already be utf-8
        pass

    from eval import evaluators as ev

    parser = argparse.ArgumentParser(description="Run the IPO RAG golden set.")
    parser.add_argument("--mode", required=True, choices=sorted(ev.MODE_PREFIX))
    parser.add_argument(
        "--local", action="store_true", help="no LangSmith upload or tracing",
    )
    parser.add_argument(
        "--limit", type=int, default=None,
        help="run only the first N items",
    )
    parser.add_argument(
        "--rpm", type=int, default=DEFAULT_RPM,
        help="chain invokes per minute (each spends ~2 model calls; default 6 ≈ 12-14 calls/min)",
    )
    parser.add_argument("--gen-model", default=PRIMARY_MODEL, help="generation model")
    parser.add_argument(
        "--no-judge",
        action="store_true",
        help="skip LLM judging; qualitative/trap answers are graded manually afterwards",
    )
    parser.add_argument("--out-dir", default=str(RUNS_DIR))
    args = parser.parse_args(argv)

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")

    run(
        args.mode, args.local, limit=args.limit, rpm=args.rpm,
        out_dir=args.out_dir,
        models={"generation": args.gen_model, "judge": JUDGE_MODEL},
        judge_enabled=not args.no_judge,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
