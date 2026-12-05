"""Evaluators for the IPO RAG golden set (D-004 / Slice 2c).

Two deterministic evaluators cost zero judge tokens:

* `retrieval_recall_py` — did any retrieved chunk's `metadata.page` land on a
  golden-set `page_ref` page? (Measured at the prod retriever's k=8.)
* `numeric_match_py` — does the answer contain the expected figure, in the same
  unit and the same fiscal year? Page citations are ignored before comparison.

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
    "full_parse": "exp_parse_",
    "table_parse": "exp_tbl_",
    "holdout": "exp_base_",
}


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


def numeric_match_py(answer, expected, rel_tol=0.01):
    """Expected figure present, with matching unit and fiscal year (0 judge tokens)."""
    expected_numbers = numbers_in(expected)
    if not expected_numbers:
        return _score("numeric_match", False, "expected answer contains no figure to check")

    answer_numbers = numbers_in(answer)
    missing = [
        value
        for value in expected_numbers
        if not any(_close(value, found, rel_tol) for found in answer_numbers)
    ]
    if missing:
        return _score(
            "numeric_match", False,
            f"expected {missing} not found; answer figures {answer_numbers}",
        )

    expected_years = fiscal_years_in(expected)
    if expected_years and not (expected_years & fiscal_years_in(answer)):
        return _score(
            "numeric_match", False,
            f"figure matches but fiscal year is wrong: expected FY{sorted(expected_years)}, "
            f"answer has FY{sorted(fiscal_years_in(answer)) or 'none'}",
        )

    expected_units = units_in(expected)
    if expected_units and not expected_units.issubset(units_in(answer)):
        return _score(
            "numeric_match", False,
            f"figure matches but unit is wrong: expected {sorted(expected_units)}, "
            f"answer has {sorted(units_in(answer)) or ['none']}",
        )

    return _score("numeric_match", True, f"matched {expected_numbers}")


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
