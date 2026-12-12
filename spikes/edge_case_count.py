r"""Spike (throwaway, read-only): size the chunking/labelling edge cases that
would bias page-based retrieval metrics, before we define new eval metrics.

Reads only the frozen Qdrant collections (default `exp_hyb_*`) and
eval/golden_set.json. `tuning` items only - the holdout stays sealed.
Writes nothing to Qdrant; output goes to spikes/edge_cases/.

Counts (edge-case numbers from the evaluation discussion):

  #5  merged-table page label: the figure sits in a table chunk labelled page
      P-1/P-2 while `page_ref` has P but not that page. A figure on P is then
      scored as a miss by page recall.
  #1/#2/#3 captions of table chunks on `page_ref` pages: empty, cut at the
      start (begins lower-case / mid-sentence), hit the 300-char cap.
  #13-15 figure matching for numeric items: chunks with the figure on vs off
      `page_ref` pages, strict (all expected figures, `figure_in_text`) and
      readable (row label + asked year), plus lakh<->million unit variants.
      Off-page hits are either missing `page_ref` pages or the same number
      meaning something else - listed per item for a manual look.
  ref pages that carry no chunk at all, and ref pages where no chunk has
      the figure.

Not covered: #7 (first data row of a continuation page eaten as header) and
#6/#8 (missed / false merges) need the PDFs, not the index.

    .venv\Scripts\python spikes\edge_case_count.py
    .venv\Scripts\python spikes\edge_case_count.py --prefix exp_hdr_
"""

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eval import evaluators as ev  # noqa: E402

GOLDEN_SET = ROOT / "eval" / "golden_set.json"
OUT_DIR = ROOT / "spikes" / "edge_cases"
CAPTION_CAP = 300  # TABLE_CAPTION_MAX_CHARS in document_processor.py
LONGFORM = re.compile(r" — .+: ")


def scroll(client, collection):
    """Every chunk's metadata + text."""
    out, offset = [], None
    while True:
        points, offset = client.scroll(collection_name=collection, limit=1000, offset=offset,
                                       with_payload=True, with_vectors=False, timeout=120)
        for p in points:
            payload = p.payload or {}
            meta = payload.get("metadata") or {}
            page = meta.get("page")
            if isinstance(page, (int, float)) and not isinstance(page, bool):
                out.append({"page": int(page), "type": meta.get("type", ""),
                            "table_id": meta.get("table_id"), "part": meta.get("part"),
                            "text": payload.get("page_content", "")})
        if offset is None:
            return out


def caption_of(text):
    """Caption line of a rendered table chunk, '' when there is none."""
    lines = text.splitlines()
    if len(lines) < 2 or not lines[0].startswith("[TABLE"):
        return ""
    second = lines[1].strip()
    if second.startswith("|") or second.startswith("Unit:") or LONGFORM.search(second):
        return ""
    return second


def caption_class(caption):
    if not caption:
        return "empty"
    if len(caption) >= CAPTION_CAP - 1:
        return "capped"
    first = caption[0]
    if first.islower() or first in ",;)":
        return "cut_start"
    return "ok"


MATCH = "exact"  # set from --match in main()


def _exact_hit(value, is_percent, decimals, span):
    """Chunk figure equals the expected one as printed: same value at the
    expected decimals (a percent may be printed without its % sign)."""
    _, actual, actual_percent, actual_decimals = span
    if not is_percent and actual_percent:
        return False
    if actual_decimals != decimals:
        return False
    return abs(actual - value) < 0.5 * 10 ** -decimals + 1e-9


def figures_in(text, expected, need_all=True):
    """Expected figures in a chunk: exact (default) or the evaluator's 1% rule."""
    if MATCH == "tolerant":
        if need_all:
            return ev.figure_in_text(text, expected)
        return any_figure(text, expected)
    figures = ev._figures(ev._headline(expected))
    if not figures:
        return ev.figure_in_text(text, expected)  # Nil items
    spans = ev._figure_spans(ev._normalise_chunk(text))
    found = [any(_exact_hit(v, p, d, s) for s in spans) for v, p, d in figures]
    return all(found) if need_all else any(found)


def is_ambiguous(expected):
    """Figures with < 3 significant digits match by coincidence (0.01, 8.1, 25%)."""
    figures = ev._figures(ev._headline(expected))
    return any(len(f"{v:.{d}f}".replace(".", "").lstrip("0")) < 3 for v, _, d in figures)


def unit_variants(expected):
    """Expected answer with each figure rescaled lakh<->million (x0.1 and x10)."""
    figures = ev._figures(ev._headline(expected))
    if not figures or any(p for _, p, _ in figures):
        return []
    out = []
    for factor in (0.1, 10):
        out.append(" ".join(f"{v * factor:,.2f}" for v, _, _ in figures))
    return out


def any_figure(text, expected):
    """Loose: at least one expected figure appears (multi-part answers)."""
    figures = ev._figures(ev._headline(expected))
    if not figures:
        return False
    spans = ev._figure_spans(ev._normalise_chunk(text))
    return any(any(ev._hit(v, p, f, 0.01, d) for f in spans) for v, p, d in figures)


def analyse_item(item, chunks):
    ref = {int(p) for p in item.get("page_ref") or []}
    exp = item["expected_answer"]
    by_page = defaultdict(list)
    for c in chunks:
        by_page[c["page"]].append(c)

    strict = [c for c in chunks if figures_in(c["text"], exp)]
    loose = [c for c in chunks if figures_in(c["text"], exp, need_all=False)]
    readable = [c for c in strict if ev.readable_in_text(c["text"], exp, item.get("question"))]
    variants = unit_variants(exp)
    unit_hits = [c for c in chunks if any(figures_in(c["text"], v) for v in variants)]

    strict_pages = {c["page"] for c in strict}
    # #5: figure in a table chunk labelled just before a ref page that is not itself a ref page
    merge_suspects = sorted({
        c["page"] for c in strict
        if c["type"] == "table" and c["page"] not in ref
        and any((c["page"] + k) in ref for k in (1, 2))
    })

    return {
        "id": item["id"],
        "page_ref": sorted(ref),
        "ref_pages_without_chunks": sorted(p for p in ref if not by_page.get(p)),
        "ref_pages_without_figure": sorted(p for p in ref if p not in strict_pages),
        "strict_on_ref": sum(c["page"] in ref for c in strict),
        "strict_off_ref": sum(c["page"] not in ref for c in strict),
        "strict_off_ref_pages": sorted({c["page"] for c in strict if c["page"] not in ref}),
        "loose_only_on_ref": sum(c["page"] in ref for c in loose) - sum(c["page"] in ref for c in strict),
        "readable_on_ref": sum(c["page"] in ref for c in readable),
        "unit_variant_pages": sorted({c["page"] for c in unit_hits}),
        "merge_label_suspect_pages": merge_suspects,
        "ambiguous_figure": is_ambiguous(exp),
        "found_anywhere": bool(strict),
        "found_on_ref": any(c["page"] in ref for c in strict),
    }


def caption_stats(items, chunks_by_ipo):
    """Per table (not per part) on any ref page of a tuning item."""
    ref_pages = defaultdict(set)
    for it in items:
        ref_pages[it["ipo_name"]].update(int(p) for p in it.get("page_ref") or [])
    counts, examples = Counter(), defaultdict(list)
    for ipo, chunks in chunks_by_ipo.items():
        seen = set()
        for c in chunks:
            if c["type"] != "table" or c["page"] not in ref_pages[ipo]:
                continue
            key = (c["page"], c["table_id"])
            if key in seen:
                continue
            seen.add(key)
            cls = caption_class(caption_of(c["text"]))
            counts[cls] += 1
            if cls != "ok" and len(examples[cls]) < 8:
                examples[cls].append({"ipo": ipo, "page": c["page"],
                                      "caption": caption_of(c["text"])[:120]})
    return dict(counts), dict(examples)


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--prefix", default="exp_hyb_")
    ap.add_argument("--match", choices=["exact", "tolerant"], default="exact",
                    help="exact = printed figure at the expected decimals; tolerant = evaluator's 1%%")
    args = ap.parse_args(argv)
    global MATCH
    MATCH = args.match

    from dotenv import load_dotenv
    from qdrant_client import QdrantClient

    load_dotenv(ROOT / ".env")
    client = QdrantClient(url=os.environ["QDRANT_URL"], api_key=os.environ["QDRANT_API_KEY"])

    items = [i for i in json.loads(GOLDEN_SET.read_text(encoding="utf-8"))
             if i.get("split") == "tuning"]
    chunks_by_ipo = {}
    for ipo in sorted({i["ipo_name"] for i in items}):
        chunks_by_ipo[ipo] = scroll(client, args.prefix + ipo)
        print(f"scanned {args.prefix}{ipo}: {len(chunks_by_ipo[ipo])} chunks", flush=True)

    numeric = [i for i in items if i.get("type") == "numeric"]
    rows = [analyse_item(i, chunks_by_ipo[i["ipo_name"]]) for i in numeric]
    captions, caption_examples = caption_stats(items, chunks_by_ipo)

    summary = {
        "prefix": args.prefix,
        "match": args.match,
        "tuning_items": len(items),
        "numeric_tuning_items": len(rows),
        "figure_found_anywhere": sum(r["found_anywhere"] for r in rows),
        "figure_found_on_ref_page": sum(r["found_on_ref"] for r in rows),
        "#5_items_with_merge_label_suspect": sum(bool(r["merge_label_suspect_pages"]) for r in rows),
        "#5_items_where_only_suspect_holds_figure": sum(
            bool(r["merge_label_suspect_pages"]) and not r["found_on_ref"] for r in rows),
        "items_with_ref_page_lacking_figure": sum(bool(r["ref_pages_without_figure"]) for r in rows),
        "ref_pages_lacking_figure_total": sum(len(r["ref_pages_without_figure"]) for r in rows),
        "ref_pages_with_no_chunk_total": sum(len(r["ref_pages_without_chunks"]) for r in rows),
        "#15_items_with_off_ref_hits": sum(r["strict_off_ref"] > 0 for r in rows),
        "#15_off_ref_chunk_hits_total": sum(r["strict_off_ref"] for r in rows),
        "#15_off_ref_hits_from_ambiguous_figures": sum(
            r["strict_off_ref"] for r in rows if r["ambiguous_figure"]),
        "#15_items_with_off_ref_hits_unambiguous": sum(
            r["strict_off_ref"] > 0 for r in rows if not r["ambiguous_figure"]),
        "#13_items_needing_loose_match_on_ref": sum(r["loose_only_on_ref"] > 0 for r in rows),
        "#14_items_with_unit_variant_hits": sum(bool(r["unit_variant_pages"]) for r in rows),
        "readable_items_on_ref": sum(r["readable_on_ref"] > 0 for r in rows),
        "#1-3_table_captions_on_ref_pages": captions,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"edge_cases-{args.prefix}-{args.match}-{datetime.now().strftime('%Y%m%dT%H%M%S')}.json"
    path.write_text(json.dumps({"summary": summary, "caption_examples": caption_examples,
                                "items": rows}, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n== summary ==")
    for k, v in summary.items():
        print(f"{k:50s} {v}")
    print("\n== items with something to look at ==")
    for r in rows:
        flags = []
        if r["merge_label_suspect_pages"]:
            flags.append(f"#5 merge-label p{r['merge_label_suspect_pages']}")
        if r["ref_pages_without_figure"]:
            flags.append(f"ref w/o figure p{r['ref_pages_without_figure']}")
        if r["strict_off_ref_pages"]:
            flags.append(f"off-ref p{r['strict_off_ref_pages'][:8]}")
        if r["unit_variant_pages"]:
            flags.append(f"unit-variant p{r['unit_variant_pages'][:6]}")
        if not r["found_anywhere"]:
            flags.append("NOT INDEXED ANYWHERE")
        if flags:
            tag = " (ambiguous)" if r["ambiguous_figure"] else ""
            print(f"{r['id']:16s}{tag} " + " | ".join(flags))
    print(f"\nresults: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
