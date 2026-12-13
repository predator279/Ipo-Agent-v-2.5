"""R-018 (D-062): no-LLM risk coverage check helpers. No network."""

from eval import risk_coverage as rc


def _pages():
    p = ["cover"] * 12
    p[4] = "TABLE OF CONTENTS SECTION II – RISK FACTORS ..... 29"   # TOC line, before page 11
    p += ["SECTION II – RISK FACTORS\nAn investment involves risk.\nINTERNAL RISK FACTORS\n1. We depend on few customers.\n2. Our plant is in one place.",
          "3. Raw material prices may rise.\nsome text 4. not a heading",
          "EXTERNAL RISK FACTORS\n4. Changes in Indian law could hurt us.",
          "SECTION III – INTRODUCTION\nTHE OFFER"]
    return p


def test_risk_page_range_skips_the_table_of_contents():
    assert rc.risk_page_range(_pages()) == (13, 15)      # 1-based, inclusive


def test_risk_page_range_none_without_a_section_heading():
    assert rc.risk_page_range(["a", "b"]) is None


def test_headings_by_page_counts_numbered_line_starts_only():
    h = rc.headings_by_page(_pages(), (13, 15))
    assert h == {13: {1, 2}, 14: {3}, 15: {4}}


def test_coverage_counts_risk_pages_and_their_headings():
    h = rc.headings_by_page(_pages(), (13, 15))
    cov = rc.coverage([13, 13, 15, 2, 40], (13, 15), h)
    assert cov == {"pages": 2, "pages_total": 3, "headings": 3, "headings_total": 4}


def test_candidate_sets_shape():
    assert rc.TODAY_QUERY == ["risk factors key risks litigation regulatory principal risks"]
    assert len(rc.SHORT_QUERIES) >= 6 and all(len(q.split()) <= 8 for q in rc.SHORT_QUERIES)


# ── R-019 (D-063): strengths section ─────────────────────────────────────────

def _biz_pages():
    p = ["cover"] * 12
    p[3] = "Our Strengths ..... 120"                     # table of contents, before page 11
    p += ["OUR BUSINESS\nOverview of the company.",
          "Our Competitive Strengths\n1. Long customer relationships.",
          "2. Experienced promoters.\n3. Integrated plant.",
          "more strengths text\nOur Strategies\n1. Expand capacity.",
          "Grow exports."]
    return p


def test_strength_page_range_runs_heading_to_strategies_page():
    assert rc.strength_page_range(_biz_pages()) == (14, 16)   # 1-based, inclusive


def test_strength_page_range_none_without_a_heading():
    assert rc.strength_page_range(["a", "b"]) is None


def test_strength_page_range_capped_when_no_strategies_heading():
    p = ["x"] * 12 + ["Key Strengths"] + ["text"] * 30
    first, last = rc.strength_page_range(p)
    assert first == 13 and last - first <= 10


def test_strength_query_sets_shape():
    assert rc.STRENGTH_TODAY_QUERY == ["competitive strengths business advantages key strengths competitive moat"]
    assert 3 <= len(rc.STRENGTH_SHORT_QUERIES) <= 5
    assert all(len(q.split()) <= 6 for q in rc.STRENGTH_SHORT_QUERIES)
    # set (d), kept (D-063): section headings + qualitative factors + common strength topics
    assert len(rc.STRENGTH_TOPIC_QUERIES) == 8 and all(len(q.split()) <= 6 for q in rc.STRENGTH_TOPIC_QUERIES)
    assert "Qualitative factors basis for offer price" in rc.STRENGTH_TOPIC_QUERIES
