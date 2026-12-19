r"""R-020b (D-067): AI check of the financials stage with three sibling rules.

Same 13 IPOs as `eval/financials_coverage.py`. For each IPO the stage queries are
searched ONCE and the three contexts are built from those same results, so only
the sibling rule differs:

  c_short     today's 16 queries, no siblings
  d_siblings  + every other table chunk of each retrieved table page
  f_table_sib + every other chunk of each retrieved table (same table_id)

Each context goes through the production financials stage
(`ipo_extractor.extract_financials_only`: prompt, model routing on key 2, JSON
parsing). Siblings are grouped from one read of the collection, as in the coverage
check, so no Qdrant index or other change is needed. 39 Gemini calls; nothing is
written to Supabase or the profile cache.

Scores per IPO and set:
  filled    revenue / EBITDA / PAT / CFO cells filled in yearly_financials
  grounded  filled money cells whose number appears in that set's context
            (a number not in the context was made up or computed)
  golden    golden numeric figures (golden IPOs) present in the stage output

    .venv\Scripts\python -m eval.financials_ai_check
"""

import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eval import financials_coverage as cov  # noqa: E402

SETS = {"c_short": None, "d_siblings": "page", "f_table_sib": "table"}
MONEY = ("revenue", "ebitda", "pat", "cfo")
_NUM = re.compile(r"-?\d[\d,]*\.?\d*")


class _Store:
    """The extractor only needs the collection name."""
    def __init__(self, collection):
        self.collection_name = collection


def _load_keys():
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    import toml
    path = ROOT / ".streamlit" / "secrets.toml"
    if path.exists():
        for k, v in toml.load(path).items():
            os.environ.setdefault(k, str(v))


def number_of(value):
    """'₹6,155.13 M' -> '6155.13' (first number, commas removed)."""
    m = _NUM.search(str(value or ""))
    return m.group(0).replace(",", "") if m else None


def score(out: dict, ctx: str, golden_items) -> dict:
    years = ((out or {}).get("financial_summary") or {}).get("yearly_financials") or []
    years = [y for y in years if isinstance(y, dict)]
    flat_ctx = ctx.replace(",", "")
    filled, grounded, cells = 0, 0, {}
    for y in years:
        for f in MONEY:
            v = y.get(f)
            if v in (None, "", "NA"):
                continue
            filled += 1
            n = number_of(v)
            ok = bool(n) and n in flat_ctx
            grounded += ok
            cells[f"{y.get('year')}.{f}"] = {"value": v, "in_context": ok}
    res = {"years": len(years), "filled": filled, "grounded": grounded, "cells": cells}
    if golden_items is not None:
        flat_out = json.dumps(out, ensure_ascii=False).replace(",", "")
        hits = [g["id"] for g in golden_items if cov.figure_of(g["expected_answer"]) in flat_out]
        res["golden"] = [len(hits), len(golden_items)]
        res["golden_hits"] = hits
    return res


def main():
    if sys.stdout.encoding != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    _load_keys()
    import ipo_extractor as ex

    only = [a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--ipo=")]
    golden = json.loads((ROOT / "eval" / "golden_set.json").read_text(encoding="utf-8"))
    items = [g for g in golden if g["type"] in ("numeric", "derived") and cov.figure_of(g["expected_answer"])]
    targets = [(sym, name, col) for sym, (name, col) in cov.GOLDEN.items()] + \
              [(None, name, "v2_" + name.replace("(", "").replace(")", "")) for name in cov.GAP_IPOS]
    if only:
        targets = [t for t in targets if t[1] in only]

    results = []
    for sym, name, col in targets:
        search, sib = cov._search_fns(col)
        memo = {}

        def once(q, k, _s=search, _m=memo):          # every set sees the same search results
            if (q, k) not in _m:
                _m[(q, k)] = _s(q, k)
            return _m[(q, k)]

        gi = [g for g in items if g["id"].startswith(sym + "-")] if sym else None
        row = {"ipo": name, "collection": col, "sets": {}}
        for sname, by in SETS.items():
            ctx, added = cov.build_context(once, tuple(ex.FINANCIAL_QUERIES),
                                           siblings=sib if by else None, by=by or "page")
            ex._get_context_for_queries = lambda queries, k_per_query=6, siblings=False, _c=ctx: _c
            t0 = time.time()
            try:
                out = ex.extract_financials_only(_Store(col), name)
                err = None
            except Exception as e:
                out, err = {}, str(e)[:200]
            secs = round(time.time() - t0, 1)
            res = score(out, ctx, gi)
            res.update(chars=len(ctx), siblings_added=added, seconds=secs, error=err,
                       empty_output=not out, output=out)
            row["sets"][sname] = res
            g = f" golden {res['golden'][0]}/{res['golden'][1]}" if "golden" in res else ""
            print(f"{name[:30]:<30} {sname:<11} {len(ctx) // 1000}k  filled {res['filled']} "
                  f"grounded {res['grounded']}{g}  {secs}s{'  ERROR ' + err if err else ''}", flush=True)
            time.sleep(2)
        results.append(row)

    print("\nTotals:")
    for sname in SETS:
        rs = [r["sets"][sname] for r in results]
        g = [sum(x["golden"][0] for x in rs if "golden" in x), sum(x["golden"][1] for x in rs if "golden" in x)]
        print(f"  {sname:<11} filled {sum(x['filled'] for x in rs)}, grounded {sum(x['grounded'] for x in rs)}, "
              f"golden {g[0]}/{g[1]}, errors {sum(1 for x in rs if x['error'] or x['empty_output'])}, "
              f"avg {sum(x['seconds'] for x in rs) / max(len(rs), 1):.1f}s, avg chars {sum(x['chars'] for x in rs) // max(len(rs), 1):,}")
    out = ROOT / "eval" / "runs" / f"financials_ai_check-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"rows: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
