r"""Own RAG metrics, scored offline on a saved run file (R-014, Slice 7-eval-a).

Page metrics (0 tokens), against `page_ref` from the CURRENT golden set (D-045):
  * hit_rate          - any retrieved chunk on a `page_ref` page (k = all retrieved)
  * mrr               - 1 / rank of the first such chunk (0 when none)
  * citation_correct  - share of the answer's cited pages that are `page_ref` pages
                        (None when the answer cites nothing)

LLM-judged (one call per item per metric; judge per D-044):
  * context_recall    - facts of the reference answer supported by the chunks
  * context_precision - chunks marked useful, rank-weighted (average precision)
  * faithfulness      - claims of the answer supported by the chunks (a refusal
                        with no claims is faithful)
Context metrics skip `unanswerable` items. Diagnostic only: `manual_judge`
stays the keep/drop metric (D-023, D-043).

    .venv\Scripts\python -m eval.rag_metrics --run eval/runs/rerank12-20261209T234644.json
    .venv\Scripts\python -m eval.rag_metrics --run <file> --no-judge      # page metrics only
"""

import argparse
import json
import os
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    from eval import evaluators as ev
except ImportError:  # run as a script from eval/
    import evaluators as ev

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_SET = ROOT / "eval" / "golden_set.json"
RUNS_DIR = ROOT / "eval" / "runs"
RESULTS_MD = ROOT / "docs" / "RESULTS.md"

JUDGE_MODEL = "gemini-3.5-flash-lite"
JUDGE_KEY_VARS = ("GEMINI_API_KEY2", "GEMINI_API_KEY3")  # key 1 stays with the answer model
QUOTA_HINTS = ("429", "resource_exhausted", "quota", "rate limit", "overloaded", "503", "unavailable")
METRICS = ("hit_rate", "mrr", "citation_correct", "context_recall", "context_precision", "faithfulness")
JUDGED = ("context_recall", "context_precision", "faithfulness")


class JudgeError(ValueError):
    """The judge's reply could not be read as the expected JSON."""


# ── page metrics ─────────────────────────────────────────────────────────────

def _pages(page_ref):
    return {int(p) for p in page_ref or []}


def first_hit_rank(chunks, page_ref):
    ref = _pages(page_ref)
    for rank, c in enumerate(chunks or [], start=1):
        page = c.get("page")
        if isinstance(page, (int, float)) and int(page) in ref:
            return rank
    return None


def hit_rate(chunks, page_ref, k=None):
    rank = first_hit_rank((chunks or [])[:k] if k else chunks, page_ref)
    return int(rank is not None)


def reciprocal_rank(chunks, page_ref):
    rank = first_hit_rank(chunks, page_ref)
    return 1.0 / rank if rank else 0.0


def citation_correct(answer, page_ref):
    cited = ev.cited_pages(answer)
    if not cited:
        return None
    ref = _pages(page_ref)
    return sum(p in ref for p in cited) / len(cited)


def group_of(item):
    kind = item.get("type")
    if kind in ("unanswerable", "qualitative"):
        return kind
    if "computed" in (item.get("expected_answer") or "").lower() or \
            "cagr" in (item.get("question") or "").lower():
        return "derived"
    return "numeric"


def average_precision(useful):
    hits, total = 0, 0.0
    for rank, flag in enumerate(useful, start=1):
        if flag:
            hits += 1
            total += hits / rank
    return total / hits if hits else 0.0


# ── judge ────────────────────────────────────────────────────────────────────

def judge_keys():
    keys = []
    for name in JUDGE_KEY_VARS:
        value = os.environ.get(name)
        if value and value not in keys:
            keys.append(value)
    return keys


def _gemini_factory(model):
    def factory(key):
        from langchain_google_genai import ChatGoogleGenerativeAI
        llm = ChatGoogleGenerativeAI(model=model, temperature=0, api_key=key)

        def invoke(prompt):
            content = llm.invoke(prompt).content
            if isinstance(content, list):  # content blocks
                content = "".join(b.get("text", "") if isinstance(b, dict) else str(b)
                                  for b in content)
            return content
        return invoke
    return factory


class Judge:
    """Callable prompt -> text. On a quota/busy error it moves to the next key;
    when every key is busy it waits `backoff` seconds and tries again."""

    def __init__(self, keys, factory=None, model=JUDGE_MODEL, backoff=30.0, rounds=4):
        if not keys:
            raise SystemExit("GEMINI_API_KEY2 / GEMINI_API_KEY3 not set in .env (judge keys, D-044).")
        self.keys, self.model = list(keys), model
        self.factory = factory or _gemini_factory(model)
        self.backoff, self.rounds = backoff, rounds
        self._index = 0
        self._clients = {}

    def _client(self, index):
        if index not in self._clients:
            self._clients[index] = self.factory(self.keys[index])
        return self._clients[index]

    def __call__(self, prompt):
        last = None
        for round_ in range(self.rounds):
            for step in range(len(self.keys)):
                index = (self._index + step) % len(self.keys)
                try:
                    reply = self._client(index)(prompt)
                    self._index = index
                    return reply
                except Exception as exc:  # noqa: BLE001
                    text = f"{type(exc).__name__}: {exc}".lower()
                    if not any(h in text for h in QUOTA_HINTS):
                        raise
                    last = exc
            if round_ < self.rounds - 1 and self.backoff:
                time.sleep(self.backoff)
        raise last


def parse_judge_json(reply):
    text = (reply or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        text = text[start:end + 1] if start != -1 and end > start else text
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise JudgeError(f"not JSON: {(reply or '')[:120]!r}") from exc
    if not isinstance(data, dict):
        raise JudgeError("JSON is not an object")
    return data


def _chunks_block(chunks):
    return "\n\n".join(f"[chunk {i} | page {c.get('page')}]\n{c.get('text', '')}"
                       for i, c in enumerate(chunks, start=1))


_COMMON = """You check a retrieval-augmented chatbot that answers questions about one
Indian IPO prospectus (RHP). Figures may use Indian grouping (28,80,000), lakhs or
millions, and synonyms (PAT = profit after tax = net profit; "Fiscal 2026" = FY26
= year ended March 31, 2026). A fact is supported only if the chunks state it, or
state the inputs it is directly computed from. Reply with JSON only, no prose."""

PROMPT_RECALL = _COMMON + """

TASK: CONTEXT_RECALL
Split the REFERENCE ANSWER into its separate facts (each figure, name or claim is
one fact). For each, say whether the CHUNKS support it.
Reply: {{"statements": [{{"statement": "...", "supported": true, "chunk": 3}}]}}

QUESTION: {question}
REFERENCE ANSWER: {reference}

CHUNKS:
{chunks}"""

PROMPT_PRECISION = _COMMON + """

TASK: CONTEXT_PRECISION
For each of the {n} CHUNKS, in order, say whether it is useful for answering the
QUESTION with the REFERENCE ANSWER (it carries a needed fact or input figure).
Reply: {{"useful": [true, false, ...]}} with exactly {n} booleans.

QUESTION: {question}
REFERENCE ANSWER: {reference}

CHUNKS:
{chunks}"""

PROMPT_FAITH = _COMMON + """

TASK: FAITHFULNESS
Split the CHATBOT ANSWER into its factual claims (figures, names, dates, yes/no
statements). Ignore page citations and wording like "the prospectus does not state
this" (a refusal makes no claim). For each claim, say whether the CHUNKS support it.
Reply: {{"claims": [{{"claim": "...", "supported": true}}]}} ([] when there are none).

QUESTION: {question}
CHATBOT ANSWER: {answer}

CHUNKS:
{chunks}"""


def _share(entries, key):
    if not isinstance(entries, list):
        raise JudgeError(f"`{key}` is not a list")
    flags = [bool(e.get("supported")) for e in entries if isinstance(e, dict)]
    if len(flags) != len(entries):
        raise JudgeError(f"`{key}` entries are not objects")
    return flags


def judge_context_recall(judge, item, chunks):
    reply = judge(PROMPT_RECALL.format(question=item["question"],
                                       reference=item["expected_answer"],
                                       chunks=_chunks_block(chunks)))
    data = parse_judge_json(reply)
    flags = _share(data.get("statements"), "statements")
    if not flags:
        raise JudgeError("no statements")
    return sum(flags) / len(flags), data


def judge_context_precision(judge, item, chunks):
    reply = judge(PROMPT_PRECISION.format(question=item["question"], n=len(chunks),
                                          reference=item["expected_answer"],
                                          chunks=_chunks_block(chunks)))
    data = parse_judge_json(reply)
    useful = data.get("useful")
    if not isinstance(useful, list) or len(useful) != len(chunks):
        raise JudgeError(f"`useful` must list {len(chunks)} booleans")
    return average_precision([bool(u) for u in useful]), data


def judge_faithfulness(judge, item, chunks):
    reply = judge(PROMPT_FAITH.format(question=item["question"], answer=item.get("answer") or "",
                                      chunks=_chunks_block(chunks)))
    data = parse_judge_json(reply)
    flags = _share(data.get("claims"), "claims")
    return (sum(flags) / len(flags) if flags else 1.0), data


# ── per item, aggregate, agreement ───────────────────────────────────────────

def score_item(item, golden, judge=None):
    page_ref = (golden.get(item["id"]) or {}).get("page_ref") or item.get("page_ref") or []
    chunks = item.get("retrieved_chunks") or []
    group = group_of(item)
    row = {
        "id": item["id"], "group": group, "page_ref": sorted(_pages(page_ref)),
        "manual_judge": item.get("manual_judge"),
        "hit_rate": hit_rate(chunks, page_ref),
        "mrr": reciprocal_rank(chunks, page_ref),
        "citation_correct": citation_correct(item.get("answer"), page_ref),
        "context_recall": None, "context_precision": None, "faithfulness": None,
        "verdicts": {}, "judge_errors": {},
    }
    if judge is None or item.get("error"):
        return row
    tasks = [("faithfulness", judge_faithfulness)]
    if group != "unanswerable":
        tasks = [("context_recall", judge_context_recall),
                 ("context_precision", judge_context_precision)] + tasks
    for name, fn in tasks:
        try:
            row[name], row["verdicts"][name] = fn(judge, item, chunks)
        except JudgeError as exc:
            row["judge_errors"][name] = str(exc)
        except Exception as exc:  # noqa: BLE001 - quota exhausted etc.; keep the run going
            row["judge_errors"][name] = f"{type(exc).__name__}: {str(exc)[:160]}"
    return row


def _mean(rows, metric):
    values = [r[metric] for r in rows if r.get(metric) is not None]
    return {"mean": round(sum(values) / len(values), 4) if values else None, "n": len(values)}


def aggregate(rows):
    groups = sorted({r["group"] for r in rows})
    return {
        "overall": {m: _mean(rows, m) for m in METRICS},
        "by_group": {g: {m: _mean([r for r in rows if r["group"] == g], m) for m in METRICS}
                     for g in groups},
    }


def agreement(rows, metric, threshold=0.5):
    """Metric >= threshold counts as a pass; compared with `manual_judge`."""
    pairs = [(r[metric], r["manual_judge"]) for r in rows
             if r.get(metric) is not None and r.get("manual_judge") in (0, 1)]
    if not pairs:
        return {"n": 0, "agree_rate": None, "mean_when_manual_1": None, "mean_when_manual_0": None}
    agree = sum((value >= threshold) == bool(manual) for value, manual in pairs)

    def mean_for(flag):
        vals = [v for v, m in pairs if m == flag]
        return round(sum(vals) / len(vals), 4) if vals else None

    return {"n": len(pairs), "agree_rate": round(agree / len(pairs), 4),
            "mean_when_manual_1": mean_for(1), "mean_when_manual_0": mean_for(0)}


def spot_check_sample(rows, n=20, seed=14):
    judged = [r for r in rows if any(r.get(m) is not None for m in JUDGED)]
    return random.Random(seed).sample(judged, min(n, len(judged)))


# ── report ───────────────────────────────────────────────────────────────────

def _fmt(cell):
    return "—" if cell["mean"] is None else f"{cell['mean']:.3f} (n={cell['n']})"


def markdown_report(run_name, agg, agreements, errors):
    lines = [f"### R-014 own RAG metrics — `{run_name}` ({datetime.now():%Y-%m-%d})", "",
             "| Group | " + " | ".join(METRICS) + " |",
             "|---|" + "---|" * len(METRICS),
             "| **overall** | " + " | ".join(_fmt(agg["overall"][m]) for m in METRICS) + " |"]
    for group, cells in agg["by_group"].items():
        lines.append(f"| {group} | " + " | ".join(_fmt(cells[m]) for m in METRICS) + " |")
    lines += ["", "Judge agreement with `manual_judge` (metric >= 0.5 = pass):", "",
              "| Metric | n | agree | mean when manual=1 | mean when manual=0 |", "|---|---|---|---|---|"]
    for metric, a in agreements.items():
        lines.append(f"| {metric} | {a['n']} | {a['agree_rate']} | {a['mean_when_manual_1']} | "
                     f"{a['mean_when_manual_0']} |")
    lines += ["", f"Judge errors: {errors}. Judge `{JUDGE_MODEL}` (D-044); diagnostic only (D-043).", ""]
    return "\n".join(lines)


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="R-014 own RAG metrics on a saved run file.")
    ap.add_argument("--run", required=True, help="saved run file, e.g. eval/runs/rerank12-....json")
    ap.add_argument("--no-judge", action="store_true", help="page metrics only (0 tokens)")
    ap.add_argument("--limit", type=int, help="score only the first N items (smoke test)")
    ap.add_argument("--spot-check", type=int, default=20)
    ap.add_argument("--no-results-md", action="store_true", help="do not append to docs/RESULTS.md")
    args = ap.parse_args(argv)

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")

    run_path = Path(args.run)
    run = json.loads(run_path.read_text(encoding="utf-8"))
    golden = {g["id"]: g for g in json.loads(GOLDEN_SET.read_text(encoding="utf-8"))}
    items = run["items"][: args.limit] if args.limit else run["items"]
    judge = None if args.no_judge else Judge(judge_keys())

    rows = []
    for n, item in enumerate(items, start=1):
        rows.append(score_item(item, golden, judge))
        errs = rows[-1]["judge_errors"]
        print(f"[{n}/{len(items)}] {item['id']}" + (f"  judge errors: {list(errs)}" if errs else ""),
              flush=True)

    agg = aggregate(rows)
    agreements = {m: agreement(rows, m) for m in JUDGED} if judge else {}
    errors = sum(len(r["judge_errors"]) for r in rows)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    out = RUNS_DIR / f"rag_metrics-{run_path.stem}-{stamp}.json"
    out.write_text(json.dumps({"run": str(run_path), "judge_model": None if args.no_judge else JUDGE_MODEL,
                               "aggregate": agg, "agreement": agreements, "judge_errors": errors,
                               "items": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    report = markdown_report(run_path.name, agg, agreements, errors)
    print("\n" + report)
    print(f"results: {out}")
    if judge:
        spot = RUNS_DIR / f"rag_spotcheck-{run_path.stem}-{stamp}.json"
        sample = spot_check_sample(rows, n=args.spot_check)
        by_id = {i["id"]: i for i in items}
        spot.write_text(json.dumps([{**r, "question": by_id[r["id"]]["question"],
                                     "expected_answer": by_id[r["id"]]["expected_answer"],
                                     "answer": by_id[r["id"]].get("answer")} for r in sample],
                                   indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"spot-check sample: {spot}")
    if not args.no_results_md and not args.limit:
        with open(RESULTS_MD, "a", encoding="utf-8", newline="\r\n") as handle:
            handle.write("\n" + report)
        print(f"appended to {RESULTS_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
