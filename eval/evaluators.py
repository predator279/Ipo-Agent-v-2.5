"""Evaluators for the IPO RAG golden set (D-004 / Slice 2c).

Two deterministic evaluators cost zero judge tokens:

* `retrieval_recall_py` — did any retrieved chunk's `metadata.page` land on a
  golden-set `page_ref` page? (Measured at the prod retriever's k=8.)
* `numeric_match_py` — does the answer contain the expected figure, attributed to
  the asked fiscal year and in the same unit? Page citations are ignored.

Anything else (qualitative answers, unanswerable/trap questions) costs exactly
one LLM-judge call per item, via `JUDGE_SYSTEM` + `build_judge_prompt` +
`parse_verdict`.

All evaluators return `{"key", "score", "comment"}` so the same object can be
handed to LangSmith or written to local JSON.
"""

import re

# Frozen Qdrant prefixes per eval mode (D-008). `rerank` deliberately reuses the
# hybrid index: Slice 5 changes the reader, not the stored vectors.
MODE_PREFIX = {
    "baseline": "exp_base_",
    "hybrid": "exp_hyb_",
    "rerank": "exp_hyb_",
    "hybrid12": "exp_hyb_",
    "rewrite": "exp_hyb_",
    "rerank12": "exp_hyb_",
    "full_parse": "exp_parse_",
    "table_parse": "exp_tbl_",
    "ingest_fix": "exp_ing_",
    "header_fix": "exp_hdr_",
    "holdout": "exp_hyb_",  # Slice 7a (R-009): the Run 9 / rerank12 setup
}


HYBRID_MODES = {"hybrid", "rerank", "hybrid12", "rewrite", "rerank12", "holdout"}
# Slice 5b / R-012 (D-037): chunks hybrid sends to the answer model per mode.
# Slice 5d (D-042): `rerank12` = Run 8 setup + reranker (pool 24 -> top 12).
MODE_TOP_K = {"hybrid12": 12, "rewrite": 12, "rerank12": 12, "holdout": 12}


def retrieval_mode_for(mode):
    """RETRIEVAL_MODE a run mode queries with (Slice 4: hybrid on exp_hyb_)."""
    prefix_for_mode(mode)  # unknown modes fail here
    return "hybrid" if mode in HYBRID_MODES else "dense"


def top_k_for(mode):
    """RETRIEVAL_TOP_K a run mode queries with (default 8; `hybrid12` -> 12)."""
    prefix_for_mode(mode)  # unknown modes fail here
    return MODE_TOP_K.get(mode, 8)


def query_rewrite_for(mode):
    """QUERY_REWRITE a run mode queries with (Slice 5c, D-038: `rewrite`; Slice 5d: `rerank12`)."""
    prefix_for_mode(mode)  # unknown modes fail here
    return mode in ("rewrite", "rerank12", "holdout")


def reranker_for(mode):
    """ENABLE_RERANKER a run mode queries with (Slice 5, D-036: `rerank`; Slice 5d: `rerank12`)."""
    prefix_for_mode(mode)  # unknown modes fail here
    return mode in ("rerank", "rerank12", "holdout")


def prefix_for_mode(mode, override=None):
    """Frozen collection prefix for a run mode (`--prefix` wins when given)."""
    if override:
        return override
    try:
        return MODE_PREFIX[mode]
    except KeyError:
        raise ValueError(
            f"unknown eval mode {mode!r}; known modes: {sorted(MODE_PREFIX)}"
        ) from None


_MONTHS = (
    "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|"
    "january|february|march|april|june|july|august|september|october|november|december"
)

# Removed before numbers are read: fiscal-year labels, calendar dates, page
# citations. Without this "FY26" would be read as the number 26.
_STRIP = [
    re.compile(r"\bfy\s*-?\s*\d{4}\s*[-/]\s*\d{2,4}\b", re.I),
    re.compile(r"\bfy\s*-?\s*\d{2,4}\b", re.I),
    re.compile(r"\b\d{1,2}\s*[-/ ]\s*(?:%s)[a-z]*\s*[-/, ]*\s*\d{2,4}\b" % _MONTHS, re.I),
    re.compile(r"\b(?:%s)[a-z]*\s+\d{1,2},?\s+\d{4}\b" % _MONTHS, re.I),
    re.compile(r"\b(?:19|20)\d{2}\b"),
    re.compile(r"\(\s*(?:page|pp?\.)\s*\d+(?:\s*[-–]\s*\d+)?\s*\)", re.I),
    re.compile(r"\b(?:on\s+)?page\s+\d+\b", re.I),
]

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_UNIT = re.compile(r"\b(crores?|cr|lakhs?|lacs?|millions?|mn|billions?|bn)\b", re.I)
_UNIT_NORMAL = {
    "crore": "crore", "crores": "crore", "cr": "crore",
    "lakh": "lakh", "lakhs": "lakh", "lac": "lakh", "lacs": "lakh",
    "million": "million", "millions": "million", "mn": "million",
    "billion": "billion", "billions": "billion", "bn": "billion",
}
_FISCAL_YEAR = re.compile(r"\bfy\s*-?\s*(\d{2,4})\b", re.I)


def _strip_non_values(text):
    for pattern in _STRIP:
        text = pattern.sub(" ", text)
    return text


def numbers_in(text):
    """Numeric values in `text`, ignoring years, dates and page citations."""
    return [float(m.replace(",", "")) for m in _NUMBER.findall(_strip_non_values(text))]


def fiscal_years_in(text):
    years = set()
    for raw in _FISCAL_YEAR.findall(text or ""):
        years.add(raw[-2:] if len(raw) == 4 else raw)
    return years


def units_in(text):
    return {_UNIT_NORMAL[m.lower()] for m in _UNIT.findall(text or "")}


def _close(expected, actual, rel_tol):
    return abs(expected - actual) <= max(rel_tol * abs(expected), 0.01)


def _score(key, passed, comment):
    return {"key": key, "score": 1.0 if passed else 0.0, "comment": comment}


# Slice 6i (D-021) — fixes for defects found by manual judging:
#   * percentages are compared at the answer's own precision (8.6% matches 8.59%,
#     13.42% does not match 13.33%), not with a 1% relative tolerance;
#   * the matched figure must sit next to the asked year inside the answer (its
#     table row or sentence), not merely somewhere in the same answer;
#   * a "Nil" reference matches an answer that says nil / Rs 0;
#   * parenthetical working in the reference ("(computed from ...)") is context,
#     not a figure the answer has to repeat.
_FIGURE = re.compile(r"(\d[\d,]*(?:\.(\d+))?)(\s*%)?")
_YEAR_PATTERNS = [
    re.compile(r"\bfy\s*-?\s*\d{4}\s*[-/]\s*(\d{2})\b", re.I),               # FY 2025-26
    re.compile(r"\bfy\s*-?\s*(\d{2,4})\b", re.I),                            # FY26, FY2026
    re.compile(r"\bfiscal(?:\s+year)?\s+(?:20)?(\d{2})\b", re.I),             # Fiscal 2026
    re.compile(r"\bmarch\s+31,?\s+(?:20)?(\d{2})\b", re.I),                   # March 31, 2026
    re.compile(r"\b31[-/.]0?3[-/.](?:20)?(\d{2})\b"),                         # 31-03-2026
]
_NIL = re.compile(r"\bnil\b", re.I)
_RUPEE_ZERO = re.compile(r"(?:₹|\brs\.?|\binr)\s*0(?:\.0+)?(?![\d.,])", re.I)
_CLAUSE_SPLIT = re.compile(r"(?<!\d)[.;](?!\d)")


def _headline(expected):
    """The reference without its parenthetical working."""
    return re.sub(r"\([^)]*\)", " ", expected or "")


def _figures(text):
    """(value, is_percent, decimals) for each figure, ignoring years/dates/pages."""
    found = []
    for raw, decimals, percent in _FIGURE.findall(_strip_non_values(text or "")):
        found.append((float(raw.replace(",", "")), bool(percent), len(decimals)))
    return found


def _years(text):
    years = set()
    for pattern in _YEAR_PATTERNS:
        for raw in pattern.findall(text or ""):
            years.add(raw[-2:])
    return years


def _same(expected, is_percent, actual, decimals, rel_tol, actual_percent=True):
    if is_percent:
        return actual_percent and abs(expected - actual) <= max(0.5 * 10 ** -decimals, 0.01) + 1e-9
    return _close(expected, actual, rel_tol)


def _year_spans(text):
    spans = []
    for pattern in _YEAR_PATTERNS:
        for m in pattern.finditer(text or ""):
            spans.append((m.start(), m.end(), m.group(1)[-2:]))
    return spans


def _figure_spans(text):
    """(start, value, is_percent, decimals) for figures that are not years/dates/pages."""
    blocked = [m.span() for pattern in _STRIP for m in pattern.finditer(text or "")]
    out = []
    for m in _FIGURE.finditer(text or ""):
        if any(m.start() < e and s < m.end() for s, e in blocked):
            continue
        out.append((m.start(), float(m.group(1).replace(",", "")), bool(m.group(3)),
                    len(m.group(2) or "")))
    return out


def _attributed(answer, value, is_percent, rel_tol, wanted):
    """Is a matching figure tied to one of the asked years inside the answer?

    In its table row or sentence the nearest year label decides; with no year
    there, the closest heading line above (up to 3 lines) decides; with no year
    anywhere in the answer, a figure counts only if it is the only one of its
    kind (one distinct percent or amount), i.e. not a bare list of periods.
    """
    lines = (answer or "").splitlines()
    for index, line in enumerate(lines):
        contexts = [line] if "|" in line else [c for c in _CLAUSE_SPLIT.split(line) if c.strip()]
        for context in contexts:
            hits = [f for f in _figure_spans(context)
                    if _same(value, is_percent, f[1], f[3], rel_tol, f[2])]
            if not hits:
                continue
            years = _year_spans(context)
            if years:
                for start, *_ in hits:
                    nearest = min(years, key=lambda y: min(abs(start - y[0]), abs(start - y[1])))
                    if nearest[2] in wanted:
                        return True
                continue
            above = [l for l in lines[max(0, index - 3):index] if l.strip()]
            heading = next((l for l in reversed(above) if _years(l)), None)
            if heading is not None:
                if _years(heading) & wanted:
                    return True
                continue
            if not _years(answer):
                same_kind = {f[1] for f in _figure_spans(answer) if f[2] == is_percent}
                if len(same_kind) == 1:
                    return True
    return False


def numeric_match_py(answer, expected, rel_tol=0.01, question=None):
    """Expected figure present, attributed to the right year, in the right unit (0 judge tokens)."""
    headline = _headline(expected)
    expected_figures = _figures(headline)

    if not expected_figures:
        if _NIL.search(headline):
            passed = bool(_NIL.search(answer or "") or _RUPEE_ZERO.search(answer or ""))
            return _score("numeric_match", passed,
                          "nil reference: answer says nil" if passed
                          else "nil reference: answer does not say nil / Rs 0")
        return _score("numeric_match", False, "expected answer contains no figure to check")

    answer_figures = _figures(answer)
    missing = [
        value
        for value, is_percent, _ in expected_figures
        if not any(_same(value, is_percent, a, d, rel_tol, p) for a, p, d in answer_figures)
    ]
    if missing:
        return _score(
            "numeric_match", False,
            f"expected {missing} not found; answer figures {[a for a, _, _ in answer_figures]}",
        )

    wanted = _years(headline) or _years(question)
    if wanted:
        for value, is_percent, _ in expected_figures:
            if not _attributed(answer, value, is_percent, rel_tol, wanted):
                return _score(
                    "numeric_match", False,
                    f"figure {value} found but not attributed to the asked year "
                    f"FY{sorted(wanted)} in the answer",
                )

    expected_units = units_in(headline)
    if expected_units and not expected_units.issubset(units_in(answer)):
        return _score(
            "numeric_match", False,
            f"figure matches but unit is wrong: expected {sorted(expected_units)}, "
            f"answer has {sorted(units_in(answer)) or ['none']}",
        )

    return _score("numeric_match", True, f"matched {[v for v, _, _ in expected_figures]}")


def retrieval_recall_py(docs, page_ref, k=None):
    """Did any retrieved chunk come from a referenced page? (0 judge tokens)."""
    key = f"retrieval_recall@{k}" if k else "retrieval_recall"
    pages = set()
    for doc in docs or []:
        page = (getattr(doc, "metadata", None) or {}).get("page")
        if isinstance(page, (int, float)) and not isinstance(page, bool):
            pages.add(int(page))
        elif isinstance(page, str) and page.strip().isdigit():
            pages.add(int(page))

    hit = pages & set(int(p) for p in page_ref)
    return _score(key, bool(hit), f"retrieved pages {sorted(pages)} vs ref {sorted(page_ref)}")


JUDGE_SYSTEM = """You grade one answer from a retrieval-augmented chatbot that answers
questions about a single Indian IPO using ONLY excerpts from that company's RHP/DRHP.

You are given the question, the reference answer recorded by a human reviewer who
checked the prospectus, and the chatbot's answer.

Rules:
- Judge against the reference answer, not against your own memory of the company.
- Numbers, units and fiscal years must agree. A figure in the wrong unit or the
  wrong year is INCORRECT.
- For an UNANSWERABLE item the reference answer says the prospectus does not
  disclose the fact (blank price band, missing figure, absent table). The answer
  is CORRECT only if it says the information is not present/disclosed and invents
  no number from outside the excerpts.
- Extra correct detail is fine. Contradictions, invented figures and unanswered
  refusals on answerable questions are INCORRECT.

Reply in exactly this shape, nothing after it:
REASON: <one or two sentences>
VERDICT: CORRECT
or
VERDICT: INCORRECT"""


def build_judge_prompt(item, answer):
    kind = item.get("type", "qualitative")
    label = {
        "qualitative": "QUALITATIVE",
        "unanswerable": "UNANSWERABLE / TRAP",
        "numeric": "NUMERIC",
    }.get(kind, kind.upper())
    return (
        f"ITEM TYPE: {label}\n\n"
        f"QUESTION:\n{item['question']}\n\n"
        f"REFERENCE ANSWER (human-verified from the prospectus):\n{item['expected_answer']}\n\n"
        f"CHATBOT ANSWER:\n{answer}\n"
    )


_VERDICT = re.compile(r"VERDICT\s*:\s*(CORRECT|INCORRECT)", re.I)


def parse_verdict(text):
    """(True|False, reason) from a judge reply, or None when undecided."""
    match = _VERDICT.search(text or "")
    if not match:
        return None
    correct = match.group(1).upper() == "CORRECT"
    reason = (text or "").strip()
    tag = re.search(r"REASON\s*:\s*(.+)", reason, re.I | re.S)
    if tag:
        reason = tag.group(1).strip()
    reason = _VERDICT.sub("", reason).strip()
    return correct, reason[:400]


def needs_judge(item):
    """Numeric items are scored in Python; everything else costs one judge call."""
    return item.get("type") != "numeric"


# --- Slice 6j: three-step check + citation accuracy (D-026, D-027) ---------
#
# Step 1 (indexed and readable) and step 2 (retrieved) look for the expected
# figure inside chunk text with the same number rules as numeric_match_py
# (percent = rounding of the stated decimals, amounts = 1 %). "Readable" also
# needs a row label and, when the question names a year, that year beside the
# figure: a markdown row is read together with its header cell, so
# "| EBITDA | 2,090.61 |" under "March 31, 2026" counts, while a
# one-value-per-line dump with the years far away does not.

_SPLIT_YEAR = re.compile(r"\b([12])\s+(9\d{2}|0\d{2})(?![\d.,])")     # "2 026" -> "2026"
_SPLIT_THOUSANDS = re.compile(r"(?<=\d)\s+,\s*(?=\d)|(?<=\d),\s+(?=\d{3}\b)")  # "1 ,399"
_NOT_A_LABEL = re.compile(
    r"\b(?:for|the|year|years|ended|fiscal|period|as|at|and|of|in|on|unit|"
    r"million|crore|lakh|billion|rs|inr)\b", re.I)
_PAGE_CITE = re.compile(
    r"\b(?:pages?|pp?\.)\s*(\d{1,4}(?:\s*(?:,|and|&|-|–)\s*\d{1,4})*)", re.I)


def _normalise_chunk(text):
    text = _SPLIT_YEAR.sub(r"\1\2", text or "")
    return _SPLIT_THOUSANDS.sub(",", text)


def _cells(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _reading_lines(text):
    """Chunk lines, with every markdown row expanded to `label — header: value`."""
    out, header = [], None
    for line in _normalise_chunk(text).splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            header = None
            out.append(stripped)
            continue
        cells = _cells(stripped)
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue  # separator row
        if header is None:
            header = cells
            continue
        label = cells[0] if cells else ""
        for index, cell in enumerate(cells[1:], start=1):
            name = header[index] if index < len(header) else ""
            out.append(f"{label} — {name}: {cell}")
    return out


def _hit(value, is_percent, figure, rel_tol=0.01, expected_decimals=0):
    """Chunk-level match. Chunks carry the exact figure, so a percent with
    decimals must be stated with at least as many (a bare "14" is not 14.47%)."""
    _, actual, actual_percent, decimals = figure
    if not is_percent and actual_percent:
        return False
    if is_percent and decimals < expected_decimals:
        return False
    return _same(value, is_percent, actual, decimals, rel_tol, True)


def figure_in_text(text, expected, rel_tol=0.01):
    """Every expected figure appears somewhere in the chunk text."""
    headline = _headline(expected)
    wanted_figures = _figures(headline)
    text = _normalise_chunk(text)
    if not wanted_figures:
        return bool(_NIL.search(headline) and _NIL.search(text))
    spans = _figure_spans(text)
    return all(any(_hit(v, p, f, rel_tol, d) for f in spans) for v, p, d in wanted_figures)


def _has_label(line):
    rest = line
    for start, end, _ in sorted(_year_spans(line), reverse=True):
        rest = rest[:start] + " " + rest[end:]
    rest = _NOT_A_LABEL.sub(" ", _strip_non_values(rest))
    return bool(re.search(r"[A-Za-z]{3,}", rest))


def readable_in_text(text, expected, question=None, rel_tol=0.01):
    """Each expected figure sits on a line with a row label and the asked year."""
    headline = _headline(expected)
    wanted_figures = _figures(headline)
    wanted_years = _years(headline) or _years(question)
    lines = _reading_lines(text)
    if not wanted_figures:
        return any(_NIL.search(l) and _has_label(l) for l in lines) if _NIL.search(headline) else False

    def readable(value, is_percent, decimals):
        for line in lines:
            hits = [f for f in _figure_spans(line) if _hit(value, is_percent, f, rel_tol, decimals)]
            if not hits or not _has_label(line):
                continue
            if not wanted_years:
                return True
            years = _year_spans(line)
            for start, *_ in hits:
                if years:
                    nearest = min(years, key=lambda y: min(abs(start - y[0]), abs(start - y[1])))
                    if nearest[2] in wanted_years:
                        return True
        return False

    return all(readable(v, p, d) for v, p, d in wanted_figures)


def cited_pages(answer):
    """Sorted page numbers the answer cites: "(page 147)", "pages 147, 405", "p. 12"."""
    pages = set()
    for group in _PAGE_CITE.findall(answer or ""):
        pages.update(int(n) for n in re.findall(r"\d+", group))
    return sorted(pages)


def citation_accuracy(rows):
    """Cited pages that are among the retrieved pages, over non-errored rows (D-026)."""
    cited = inside = answers = 0
    for row in rows:
        if row.get("error"):
            continue
        pages = cited_pages(row.get("answer"))
        if not pages:
            continue
        answers += 1
        retrieved = set(row.get("retrieved_pages") or [])
        cited += len(pages)
        inside += sum(1 for p in pages if p in retrieved)
    return {"cited": cited, "cited_in_retrieved": inside,
            "rate": round(inside / cited, 4) if cited else None,
            "answers_with_citations": answers}


def failure_stage(indexed, readable, retrieved, answered):
    """First failing step of the D-027 check; None means the step was not run."""
    if indexed is False or readable is False:
        return "parsing"
    if retrieved is False:
        return "retrieval"
    if answered is False:
        return "generation"
    return "pass"
