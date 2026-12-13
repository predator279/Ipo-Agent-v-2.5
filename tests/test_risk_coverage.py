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
