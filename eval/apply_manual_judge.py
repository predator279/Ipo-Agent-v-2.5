r"""Write manual-judge verdicts into an eval run artifact (Slice 6i, D-021).

Manual judging is the primary answer-quality metric for now (D-021, D-023), so
the verdicts must live in the run JSON next to the answers they grade, not only
in docs/RESULTS.md. The verdicts file maps every scorable item id to
`[0 or 1, "one-line reason"]`; errored items are excluded from scoring.

    .venv\Scripts\python -m eval.apply_manual_judge eval/runs/<run>.json verdicts.json
"""

import argparse
import json
from pathlib import Path

try:
    from eval.run_eval import manual_aggregate, three_step_aggregate
except ImportError:  # run as a script from eval/
    from run_eval import manual_aggregate, three_step_aggregate


def apply(run_path, verdicts_path):
    run_path, verdicts_path = Path(run_path), Path(verdicts_path)
    run = json.loads(run_path.read_text(encoding="utf-8"))
    verdicts = json.loads(verdicts_path.read_text(encoding="utf-8"))
    rows = {r["id"]: r for r in run["items"]}

    unknown = sorted(set(verdicts) - set(rows))
    if unknown:
        raise ValueError(f"unknown item ids in verdicts: {unknown}")
    errored = sorted(i for i in verdicts if rows[i].get("error"))
    if errored:
        raise ValueError(f"errored items cannot be judged (excluded from scoring): {errored}")
    scorable = {i for i, r in rows.items() if not r.get("error")}
    missing = sorted(scorable - set(verdicts))
    if missing:
        raise ValueError(f"verdicts missing for scorable items: {missing}")
    for item_id, verdict in verdicts.items():
        score = verdict[0] if isinstance(verdict, (list, tuple)) else verdict
        if score not in (0, 1) or isinstance(score, bool):
            raise ValueError(f"{item_id}: verdict must be 0 or 1, got {score!r}")

    for item_id, verdict in verdicts.items():
        score, comment = (verdict[0], verdict[1] if len(verdict) > 1 else "") \
            if isinstance(verdict, (list, tuple)) else (verdict, "")
        rows[item_id]["manual_judge"] = score
        rows[item_id]["manual_judge_comment"] = comment
    run["aggregate"].update(manual_aggregate(run["items"]))
    run["aggregate"]["three_step"] = three_step_aggregate(run["items"])
    run_path.write_text(json.dumps(run, indent=2, ensure_ascii=False), encoding="utf-8")
    return run["aggregate"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", help="eval/runs/<mode>-<timestamp>.json")
    parser.add_argument("verdicts", help='JSON: {"ITEM-01": [1, "reason"], ...}')
    args = parser.parse_args(argv)
    agg = apply(args.run, args.verdicts)
    print(f"manual_judge: {agg['manual_judge_pass']}/{agg['manual_judge_total']} "
          f"= {agg['manual_judge_rate']}  by type {agg['manual_judge_by_type']}")


if __name__ == "__main__":
    main()
