"""Slices 6 (f)/(g)/(h) — parsing (R-007): every page is scanned, and table structure.

Offline only: builds small synthetic PDFs in a temp dir and checks that Pass 1
always scans every page (the TOC page selection was removed in Slice 6h,
D-019), then the table pipeline (header repair, per-cell long-form rendering, page-break merge,
and the narrative de-duplication of table pages). No Qdrant, no network.
"""

import os

import fitz
import pytest

import document_processor as dp


def _make_sample_pdf(path: str, pages: int = 30) -> str:
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"Page {i + 1} revenue profit EBITDA " + ("financial details " * 10))
    # A minimal TOC on the cover page so _detect_toc_sections finds >= 3 sections.
    cover = doc[0]
    cover.insert_text((72, 200), "Risk Factors ................ 10")
    cover.insert_text((72, 220), "Financial Statements ........ 18")
    cover.insert_text((72, 240), "Objects of the Issue ........ 26")
    doc.save(path)
    doc.close()
    return path


def test_every_page_is_scanned_even_when_the_pdf_has_a_toc(tmp_path):
    # The sample has a TOC that the old selection used to narrow Pass 1 to a
    # subset (skipping page 1). Slice 6h: every page is parsed, no flag needed.
    pdf_path = _make_sample_pdf(str(tmp_path / "sample.pdf"))

    docs = dp.process_pdf_with_pdfplumber(pdf_path)

    pages = {d.metadata["page"] for d in docs}
    assert pages == set(range(1, 31)), f"expected all 30 pages, got {sorted(pages)[:5]}...{sorted(pages)[-3:]}"


def test_toc_page_selection_and_its_flag_are_gone():
    for name in ("DROP_TOC_FILTER", "TARGET_SECTIONS",
                 "_detect_toc_sections", "_get_pages_to_process"):
        assert not hasattr(dp, name), f"{name} should be removed (D-019)"


def test_drop_toc_filter_env_var_has_no_effect(tmp_path, monkeypatch):
    import importlib
    monkeypatch.setenv("DROP_TOC_FILTER", "false")
    importlib.reload(dp)
    try:
        pdf_path = _make_sample_pdf(str(tmp_path / "sample.pdf"))
        pages = {d.metadata["page"] for d in dp.process_pdf_with_pdfplumber(pdf_path)}
        assert pages == set(range(1, 31))
    finally:
        monkeypatch.delenv("DROP_TOC_FILTER")
        importlib.reload(dp)


def test_max_pages_still_caps_the_scan(tmp_path):
    pdf_path = _make_sample_pdf(str(tmp_path / "sample.pdf"))

    docs = dp.process_pdf_with_pdfplumber(pdf_path, max_pages=10)

    assert {d.metadata["page"] for d in docs} == set(range(1, 11))


def test_cross_page_overlap_carries_previous_page_context(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "CROSS_PAGE_OVERLAP", 12)
    pdf_path = _make_sample_pdf(str(tmp_path / "sample.pdf"))

    docs = dp.process_pdf_with_pdfplumber(pdf_path)

    # At least one text chunk should contain the cross-page context marker.
    assert any("[Context from previous page]" in d.page_content for d in docs)


# --- Slice 6 (g) — table structure, option (c) rendering -------------------


def _table(columns, rows, **overrides):
    table = {
        "table_id": 1,
        "page": 7,
        "columns": columns,
        "rows": rows,
        "caption": "",
        "unit": None,
        "important": True,
    }
    table.update(overrides)
    return table


def test_repair_table_joins_multirow_header_and_names_padding_column():
    repaired = dp._repair_table([
        ["", "FY26", "FY25"],
        ["", "Rs. million", "Rs. million"],
        ["EBITDA", "2,090.61", "1,800.00"],
    ])

    assert repaired["columns"] == ["col1", "FY26 Rs. million", "FY25 Rs. million"]
    assert repaired["rows"] == [["EBITDA", "2,090.61", "1,800.00"]]


def test_repair_table_drops_merged_cell_padding_columns():
    repaired = dp._repair_table([
        ["", "", "Particulars", "FY26"],
        ["", "", "EBITDA", "2,090.61"],
    ])

    assert repaired["columns"] == ["Particulars", "FY26"]
    assert repaired["rows"] == [["EBITDA", "2,090.61"]]


def test_table_parts_repeat_the_header_and_never_cut_a_row():
    columns = ["Particulars", "FY26"]
    rows = [[f"item {i}", f"{i},000.00"] for i in range(200)]

    parts = dp._table_parts(columns, rows)

    assert len(parts) > 1
    assert [row for part in parts for row in part] == rows
    assert all(len(row) == len(columns) for part in parts for row in part)


def test_longform_lines_keep_the_row_label_column_and_unit():
    lines = dp._longform_lines(
        ["Particulars", "FY26", "FY25"],
        [["EBITDA", "2,090.61", "1,800.00"]],
        "₹ million",
    )

    assert lines == [
        "EBITDA — FY26: 2,090.61 (₹ million)",
        "EBITDA — FY25: 1,800.00 (₹ million)",
    ]


def test_longform_keeps_percent_cells_readable_and_skips_empty_cells():
    percent = dp._longform_lines(
        ["Particulars", "FY26"], [["EBITDA margin", "12.3"]], "%"
    )
    empty = dp._longform_lines(["a", "b"], [["x", ""]], None)

    assert percent == ["EBITDA margin — FY26: 12.3%"]
    assert empty == []


def test_detect_unit_prefers_the_tables_own_header():
    assert dp._detect_unit("FY26 Rs. million FY25", "") == "₹ million"
    assert dp._detect_unit("EBITDA margin (%)", "") == "%"
    assert dp._detect_unit("Particulars", "") is None


def test_narrow_table_that_fits_stays_markdown():
    docs = dp._table_documents(
        [_table(["Particulars", "FY26"], [["EBITDA", "2,090.61"]],
                table_id=3, caption="Statement of profit", unit="₹ million")],
        "RHP.pdf",
    )

    assert len(docs) == 1
    assert docs[0].page_content.startswith("[TABLE — page 7]")
    assert "| Particulars | FY26 |" in docs[0].page_content
    assert docs[0].metadata == {
        "page": 7,
        "type": "table",
        "important": True,
        "source": "RHP.pdf",
        "table_id": 3,
        "part": 1,
        "n_parts": 1,
        "unit": "₹ million",
        "columns": ["Particulars", "FY26"],
    }


def test_wide_table_renders_one_self_contained_line_per_cell():
    columns = ["Particulars"] + [f"FY{20 + i}" for i in range(10)]
    rows = [["EBITDA"] + [f"{i},000.00" for i in range(10)]]

    docs = dp._table_documents([_table(columns, rows, unit="₹ million")], "RHP.pdf")

    assert docs
    for doc in docs:
        assert doc.metadata["n_parts"] == len(docs)
        assert "| Particulars |" not in doc.page_content  # no markdown grid
        for line in doc.page_content.split("\n")[1:]:
            assert " — " in line and ": " in line and "(₹ million)" in line


def test_split_table_repeats_table_id_and_numbers_every_part():
    columns = ["Particulars", "FY26", "FY25"]
    rows = [
        [f"line item number {i}", f"{i},000.00", f"{i + 500},000.00"]
        for i in range(80)
    ]

    docs = dp._table_documents([_table(columns, rows, table_id=9)], "RHP.pdf")

    assert len(docs) > 1
    assert [doc.metadata["part"] for doc in docs] == list(range(1, len(docs) + 1))
    assert {doc.metadata["table_id"] for doc in docs} == {9}
    assert all(doc.metadata["n_parts"] == len(docs) for doc in docs)
    # every figure keeps its own row label, even in the last part
    for doc in docs:
        for line in doc.page_content.split("\n")[1:]:
            assert "line item number" in line


def test_table_continuation_merges_a_page_break_only():
    pending = {
        "columns": ["Particulars", "FY26", "FY25"],
        "last_page": 4,
        "last_bottom": 800.0,
        "page_height": 842.0,
    }
    continued = [["EBITDA", "2,090.61", "1,800.00"]]
    bbox = (72, 40, 500, 200)

    assert dp._is_table_continuation(pending, continued, bbox, 842.0, 5)

    repeated_header = [["Particulars", "FY26", "FY25"], ["PAT", "450.10", "390.55"]]
    assert not dp._is_table_continuation(pending, repeated_header, bbox, 842.0, 5)
    # a table that starts mid-page is a new table, not a continuation
    assert not dp._is_table_continuation(pending, continued, (72, 400, 500, 600), 842.0, 5)
    # a gap page ends the table
    assert not dp._is_table_continuation(pending, continued, bbox, 842.0, 6)


def test_strip_table_lines_drops_the_numeric_dump_only():
    text = (
        "The restated financial statements are set out below.\n"
        "EBITDA\n2,090.61\n1,800.00\n"
    )

    stripped = dp._strip_table_lines(text)

    assert "restated financial statements" in stripped
    assert "2,090.61" not in stripped
    assert "1,800.00" not in stripped


def _make_table_pdf(path: str) -> str:
    """One page with a drawn 3-column grid plus PyMuPDF numeric rows."""
    doc = fitz.open()
    page = doc.new_page()
    xs = [72, 220, 340, 460]
    ys = [150, 175, 200, 225, 250]
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), color=(0, 0, 0), width=0.5)
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), color=(0, 0, 0), width=0.5)
    cells = [
        ["", "", ""],
        ["", "FY26", "FY25"],
        ["", "Rs. million", "Rs. million"],
        ["EBITDA", "2,090.61", "1,800.00"],
        ["PAT", "450.10", "390.55"],
    ]
    for row_index, row in enumerate(cells):
        for col_index, text in enumerate(row):
            if text:
                page.insert_text(
                    (xs[col_index] + 3, ys[row_index] + 17), text, fontsize=8
                )
    # PyMuPDF emits one line per text object, so Pass 1's "3+ numbers on one
    # line" heuristic needs explicit numeric rows (real RHP tables have them).
    for offset, line in enumerate([
        "EBITDA 2,090.61 1,800.00 12.3 45.6",
        "PAT 450.10 390.55 8.1 9.4",
        "Revenue 3,120.40 2,880.10 11.2 12.5",
    ]):
        page.insert_text((72, 300 + offset * 14), line, fontsize=8)
    doc.save(path)
    doc.close()
    return path


def test_table_page_yields_one_table_chunk_and_no_duplicate_narrative(
    tmp_path, monkeypatch
):
    pdf_path = _make_table_pdf(str(tmp_path / "table.pdf"))

    docs = dp.process_pdf_with_pdfplumber(pdf_path)

    tables = [d for d in docs if d.metadata["type"] == "table"]
    assert len(tables) == 1
    assert tables[0].metadata["table_id"] == 1
    assert tables[0].metadata["part"] == 1
    assert tables[0].metadata["n_parts"] == 1
    assert tables[0].metadata["unit"] == "₹ million"
    assert "2,090.61" in tables[0].page_content
    # the same figures must not come back as a second, headerless text chunk
    assert not any(
        d.metadata["type"] == "text" and "2,090.61" in d.page_content for d in docs
    )


# --- D-016: header-pollution fix regression ----------------------------------

# The defect: on unruled tables pdfplumber merges several logical rows into one
# physical row, so a cell like "1,399.76\n-\n-" was collapsed to "1,399.76 - -"
# by _clean_cell BEFORE header detection. _is_header_row then saw figures and
# called the row a data row, folding the figures into the column names. The raw
# shapes below are taken verbatim from the pdfplumber dumps of BLS Polymers
# p333 (table 2) and p335 (cash-flow table); see scratch/dump_raw_tables.py.


def test_repair_table_does_not_fold_merged_figures_into_header_p333():
    # BLS p333, table 2 (Reserve & Surplus). The buggy output was:
    #   columns[1] == 'Reserve & Surplus General Reserve (Note 12) 1 ,399.76 - -'
    # i.e. the figures from the merged data row were folded into the header.
    raw = [
        ["Particulars", "Reserve & Surplus", "", "Other comprehensive income", "Total"],
        ["", "General Reserve\n(Note 12)", "Retained Earning\n(Note 12)", "Remeasurement of net\ndefined benefit liability", ""],
        ["Balance as on April 1, 2023\nProfit for the year\nRe-measureme",
         "1 ,399.76\n-\n-",
         "1 ,563.85\n752.20\n-",
         "1 .97\n-\n4 .77",
         "2,965.58\n752.20\n4.77"],
        ["Total", "1 ,399.76", "2 ,316.05", "6 .74", "3,722.55"],
    ]
    repaired = dp._repair_table(raw)

    # Column names are labels only — no figure appears in a column name.
    for col in repaired["columns"]:
        assert not dp._is_numeric_cell(col), f"figure folded into header column: {col!r}"
    assert repaired["columns"] == [
        "Particulars",
        "Reserve & Surplus General Reserve (Note 12)",
        "Retained Earning (Note 12)",
        "Other comprehensive income Remeasurement of net defined benefit liability",
        "Total",
    ]
    # The merged data row (row 2) unrolls into three logical rows, each carrying its
    # own label line from column 0 and its own figure from the other columns.
    assert len(repaired["rows"]) == 4
    assert repaired["rows"][0] == ["Balance as on April 1, 2023", "1 ,399.76", "1 ,563.85", "1 .97", "2,965.58"]
    assert repaired["rows"][1] == ["Profit for the year", "-", "752.20", "-", "752.20"]
    assert repaired["rows"][2] == ["Re-measureme", "-", "-", "4 .77", "4.77"]
    assert repaired["rows"][3] == ["Total", "1 ,399.76", "2 ,316.05", "6 .74", "3,722.55"]
    # The figures are in the BODY, not the header.
    body_text = "\n".join(" ".join(row) for row in repaired["rows"])
    assert "1 ,399.76" in body_text
    assert "2,965.58" in body_text
    assert "3,722.55" in body_text


def test_repair_table_does_not_fold_merged_figures_into_header_p335():
    # BLS p335, cash-flow table. Every data cell here holds ~6-10 newline-
    # separated figures; the old code collapsed each header cell into a blob of
    # figures ('For the Year ended March 31, 2026 3 ,598.55 773.08 ...').
    raw = [
        ["Particulars", "For the Period ended\nJune 30, 2026", "For the Year ended\nMarch 31, 2026",
         "For the Year ended\nMarch 31, 2025", "For the Year ended\nMarch 31, 2024"],
        ["CASH FLOW FROM OPERATING ACTIVITIES:\nProfit before tax\nAdjus",
         "1 ,368.33\n176.45\n76.41\n( 19.00)\n(0.02)\n-\n( 55.02)\n11.05\n2.52",
         "3 ,598.55\n773.08\n287.92\n(1.06)\n(100.15)\n-\n(279.82)\n20.95\n17.",
         "2,827.05\n8 31.80\n3 07.46\n( 11.90)\n( 414.39)\n24.60\n( 252.03)\n",
         "9 69.33\n8 64.76\n2 70.82\n(1.32)\n( 279.80)\n-\n( 145.01)\n2 7.98\n"],
        ["Operating profit before working capital changes\n(Increase) /",
         "1,644.58\n( 52.31)\n(2,257.48)\n353.42\n30.39\n(376.76)\n247.74\n10",
         "4 ,283.64\n( 1,801.54)\n6 3.99\n(508.04)\n5 .34\n273.50\n2,273.92\n",
         "3,374.47\n7 28.25\n(1,106.41)\n( 954.05)\n4.77\n1 17.09\n7 49.06\n1",
         "1,708.11\n215.57\n( 112.42)\n( 214.12)\n(1.44)\n( 497.39)\n( 623.6"],
    ]
    repaired = dp._repair_table(raw)

    for col in repaired["columns"]:
        assert not dp._is_numeric_cell(col), f"figure folded into header column: {col!r}"
    # Each header column names the period; the figures live in the body.
    assert repaired["columns"] == [
        "Particulars",
        "For the Period ended June 30, 2026",
        "For the Year ended March 31, 2026",
        "For the Year ended March 31, 2025",
        "For the Year ended March 31, 2024",
    ]
    # The two merged data rows unroll into one logical row per label line.
    assert len(repaired["rows"]) == 17
    assert repaired["rows"][0] == ["CASH FLOW FROM OPERATING ACTIVITIES:", "1 ,368.33", "3 ,598.55", "2,827.05", "9 69.33"]
    assert repaired["rows"][9] == ["Operating profit before working capital changes", "1,644.58", "4 ,283.64", "3,374.47", "1,708.11"]
    # The figures are in the BODY, not the header.
    body_text = "\n".join(" ".join(row) for row in repaired["rows"])
    assert "1 ,368.33" in body_text
    assert "3 ,598.55" in body_text
    assert "1,644.58" in body_text
    assert "4 ,283.64" in body_text
    assert "9 69.33" in body_text  # space-as-thousands-separator still recognised


def test_repair_table_unrolls_a_merged_data_row_into_several_logical_rows():
    # A body row whose cells each hold two label+figure lines unrolls into two
    # logical rows, one per label line (the realistic pdfplumber merged-row case).
    raw = [
        ["Particulars", "FY26", "FY25"],
        ["EBITDA (reported)\nEBITDA (adjusted)", "2,090.61\n1,900.00", "1,800.00\n1,700.00"],
        ["PAT (reported)\nPAT (adjusted)", "450.10\n400.00", "390.55\n350.00"],
    ]
    repaired = dp._repair_table(raw)

    assert repaired["columns"] == ["Particulars", "FY26", "FY25"]
    assert repaired["rows"] == [
        ["EBITDA (reported)", "2,090.61", "1,800.00"],
        ["EBITDA (adjusted)", "1,900.00", "1,700.00"],
        ["PAT (reported)", "450.10", "390.55"],
        ["PAT (adjusted)", "400.00", "350.00"],
    ]


def test_repair_table_keeps_single_line_rows_intact():
    raw = [
        ["Particulars", "FY26"],
        ["EBITDA", "2,090.61"],
    ]
    repaired = dp._repair_table(raw)

    assert repaired["rows"] == [["EBITDA", "2,090.61"]]


def test_repair_table_header_row_with_a_parenthetical_note_stays_a_header():
    # A header row whose only non-blank cells are labels like '(Note 12)' must
    # stay a header — the bug fix is line-aware, not 'any number anywhere'.
    raw = [
        ["Particulars", "Reserve & Surplus", ""],
        ["", "General Reserve\n(Note 12)", ""],
        ["EBITDA", "2,090.61", "1,800.00"],
    ]
    repaired = dp._repair_table(raw)

    assert repaired["columns"] == ["Particulars", "Reserve & Surplus General Reserve (Note 12)", "col3"]
    assert repaired["rows"] == [["EBITDA", "2,090.61", "1,800.00"]]


def test_is_header_row_is_line_aware():
    # A merged physical row that carries a figure in one of its lines is data.
    assert not dp._is_header_row(["Balance as on April 1, 2023\nProfit for the year",
                                   "1 ,399.76\n-\n-", ""])
    # A header row with only labels stays a header.
    assert dp._is_header_row(["Particulars", "Reserve & Surplus", ""])
    assert dp._is_header_row(["", "General Reserve\n(Note 12)", ""])
    # A row whose cells are blank is not a header (no lines to judge) — it falls
    # through to body, same as before.
    # An all-blank row has no numeric lines, so _is_header_row calls it a header
    # (same as the old code). In _repair_table such rows are filtered out before
    # header detection, so this branch is never exercised in practice.
    assert dp._is_header_row(["", "", ""])
    # pdfplumber's space-after-comma artefact ("1 ,399.76") and space-as-thousands-
    # separator artefact ("9 69.33") are both recognised as figures now.
    assert not dp._is_header_row(["Particulars", "1 ,399.76", "9 69.33"])
    assert dp._is_numeric_cell("1 ,399.76")
    assert dp._is_numeric_cell("9 69.33")
    assert dp._is_numeric_cell("( 19.00)")
    assert dp._is_numeric_cell("(2,257.48)")
    # bare years are still labels, not data.
    assert not dp._is_numeric_cell("2023")
    assert not dp._is_numeric_cell("1999")


def test_table_continuation_uses_any_numeric_line_to_recognise_a_data_row():
    pending = {
        "columns": ["Particulars", "FY26", "FY25"],
        "last_page": 4,
        "last_bottom": 800.0,
        "page_height": 842.0,
    }
    bbox = (72, 40, 500, 200)

    # A merged data row on the next page continues the table even though its first
    # cell's lead line is a label, because a later cell carries figures.
    # raw must be a list of rows (each row a list of cells), as found.extract()
    # returns; a single merged data row is one row with three cells.
    merged_data_row = [
        ["Operating profit\n(Increase) / decrease in working capital",
         "1,644.58\n( 52.31)\n(2,257.48)",
         "4 ,283.64\n( 1,801.54)\n6 3.99"],
    ]
    assert dp._is_table_continuation(pending, merged_data_row, bbox, 842.0, 5)

    # A simple data row (one line per cell) also continues.
    assert dp._is_table_continuation(pending, [["EBITDA", "2,090.61", "1,800.00"]], bbox, 842.0, 5)

    # A repeated header row (no numeric lines anywhere) starts a new table.
    repeated_header = [["Particulars", "FY26", "FY25"], ["PAT", "450.10", "390.55"]]
    assert not dp._is_table_continuation(pending, repeated_header, bbox, 842.0, 5)


# --- Slice 6j step 1: ingest fixes and page standard (D-024, D-025, D-026) ----

import logging


def _page_with(draw=None, text_at=()):
    """A one-page in-memory PDF; returns (doc, page)."""
    doc = fitz.open()
    page = doc.new_page()
    for point, text in text_at:
        page.insert_text(point, text, fontsize=8)
    if draw:
        draw(page)
    return doc, page


def test_page_check_accepts_a_one_value_per_line_kpi_page():
    # BLS p147/p405 shape: label + one value per text object, but the values
    # of a row sit on the same baseline (aligned rows), and no ruling.
    items = []
    for r, label in enumerate(["Revenue", "EBITDA", "PAT", "RoCE"]):
        y = 150 + r * 20
        items.append(((72, y), label))
        for c, value in enumerate(["1,234.50", "1,100.20", "980.75"]):
            items.append(((300 + c * 80, y), value))
    doc, page = _page_with(text_at=items)
    assert page.get_text("text").count("\n") >= 12  # one value per line in text
    assert dp._page_has_table(page)


def test_page_check_accepts_a_ruled_page_without_numbers():
    def grid(page):
        for x in (72, 200, 330, 460):
            page.draw_line((x, 150), (x, 300))
        for y in (150, 180, 210, 240, 270, 300):
            page.draw_line((72, y), (460, y))
    doc, page = _page_with(grid, [((80, 170), "Name of the director")])
    assert dp._page_has_table(page)


def test_page_check_rejects_plain_prose():
    lines = [((72, 100 + i * 14), "Our Company was incorporated in 2026 and its "
              "revenue grew 12.5% over the year to March 31, 2026.") for i in range(30)]
    doc, page = _page_with(text_at=lines)
    assert not dp._page_has_table(page)


def test_old_text_only_page_check_is_gone():
    assert not hasattr(dp, "_page_likely_has_table")


def _make_skip_page_table_pdf(path: str) -> str:
    """HGS p119 shape: 'abbreviations' in the opening text, plus a ruled table."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 60), "Key performance indicators and their abbreviations", fontsize=9)
    xs, ys = [72, 220, 340, 460], [150, 175, 200, 225, 250, 275]  # 10 ruling lines
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]))
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y))
    for r, row in enumerate([["", "FY26", "FY25"], ["RoCE", "18.40", "16.20"],
                             ["Net Worth", "7,770.31", "6,120.00"],
                             ["EBITDA", "2,090.61", "1,800.00"],
                             ["PAT", "450.10", "390.55"]]):
        for c, text in enumerate(row):
            if text:
                page.insert_text((xs[c] + 3, ys[r] + 17), text, fontsize=8)
    doc.save(path)
    doc.close()
    return path


def test_skip_classified_page_that_holds_a_table_is_still_table_parsed(tmp_path):
    pdf_path = _make_skip_page_table_pdf(str(tmp_path / "skip.pdf"))
    page_text = fitz.open(pdf_path)[0].get_text("text")
    assert dp._is_skip_page(page_text)  # the hint still fires …

    docs = dp.process_pdf_with_pdfplumber(pdf_path)

    tables = [d for d in docs if d.metadata["type"] == "table"]
    assert tables, "a skip-hint page with a table must reach pdfplumber"
    assert "7,770.31" in tables[0].page_content
    assert tables[0].metadata["page"] == 1


def test_repair_table_with_padding_columns_and_no_header_does_not_raise():
    # BLS p407 / CRYSTALCP p467 shape: no header row is detected, and an empty
    # padding column is dropped -> the old code indexed the reduced list by the
    # original column number (IndexError, swallowed 70 times in Run 5).
    raw = [
        ["Revenue", "1,000.00", "", "12.5"],
        ["EBITDA", "250.00", None, "3.1"],
    ]
    repaired = dp._repair_table(raw)
    assert repaired["rows"] == [["Revenue", "1,000.00", "12.5"],
                                ["EBITDA", "250.00", "3.1"]]
    assert len(repaired["columns"]) == 3


def test_repair_table_keeps_a_split_year_header_as_a_header():
    # BLS p407: pdfplumber reads "March 31, 2026" as "31, 2 026"; that line is a
    # date, not a figure, so the row stays the header and figures keep their year.
    raw = [
        ["Particulars", "For the Year\nended March\n31, 2 026", "", "For the Year\nended March\n31, 2 025"],
        ["Revenue", "1,000.00", "", "900.00"],
    ]
    repaired = dp._repair_table(raw)
    assert repaired["rows"] == [["Revenue", "1,000.00", "900.00"]]
    assert "2 026" in repaired["columns"][1] and "2 025" in repaired["columns"][2]


def test_per_table_extraction_error_is_logged_not_swallowed(tmp_path, monkeypatch, caplog):
    pdf_path = _make_table_pdf(str(tmp_path / "table.pdf"))

    def boom(raw):
        raise RuntimeError("synthetic repair failure")

    monkeypatch.setattr(dp, "_repair_table", boom)
    with caplog.at_level(logging.WARNING, logger="document_processor"):
        docs = dp.process_pdf_with_pdfplumber(pdf_path)

    messages = [r.getMessage() for r in caplog.records]
    assert any("page 1" in m and "synthetic repair failure" in m for m in messages)
    assert any(d.metadata["type"] == "text" for d in docs)  # the page is not lost


def _make_page_number_pdf(path: str) -> str:
    doc = fitz.open()
    for i in range(3):
        page = doc.new_page()  # 595 x 842
        page.insert_text((72, 80), f"MARKER{i}START", fontsize=9)
        for k in range(20):
            page.insert_text((72, 110 + k * 14),
                             "The Company reported total income for the year. " * 2, fontsize=8)
        page.insert_text((72, 420), "88", fontsize=8)          # a lone figure mid-page
        page.insert_text((72, 440), "4,321.09", fontsize=8)
        page.insert_text((290, 810), str(301 + i), fontsize=8)  # printed page number
    doc.save(path)
    doc.close()
    return path


def test_printed_page_number_line_is_stripped_and_figures_stay(tmp_path):
    docs = dp.process_pdf_with_pdfplumber(_make_page_number_pdf(str(tmp_path / "pn.pdf")))
    text = "\n".join(d.page_content for d in docs)
    for printed in ("301", "302", "303"):
        assert printed not in text
    assert "\n88\n" in f"\n{text}\n" and "4,321.09" in text


def test_every_chunk_page_is_the_pdf_index_plus_one(tmp_path):
    docs = dp.process_pdf_with_pdfplumber(_make_page_number_pdf(str(tmp_path / "pn.pdf")))
    for i in range(3):
        own = [d for d in docs if f"MARKER{i}START" in d.page_content]
        assert own and all(d.metadata["page"] == i + 1 for d in own)


def test_table_chunk_page_is_one_based(tmp_path):
    docs = dp.process_pdf_with_pdfplumber(_make_table_pdf(str(tmp_path / "t.pdf")))
    assert [d.metadata["page"] for d in docs if d.metadata["type"] == "table"] == [1]


# --- Slice 6k (small, D-031): headers one grid column away, serial labels, units ---

HGS_P63_RAW = [
    ['PARTICULARS', None, '', 'For the Period', '', '', 'For the Year', '', '', 'For the Year', '', '', 'For the Year', ''],
    [None, None, None, 'ended', None, None, 'ended', None, None, 'ended', None, None, 'ended', None],
    [None, None, '', '30-04-2026', '', '', '31-03-2026', '', '', '31-03-2025', '', '', '31-03-2024', ''],
    ['1', 'Revenue From Operations', '310.59', None, None, '4,516.41', None, None, '4,907.98', None, None, '3,547.74', None, None],
    ['2', 'Other Income', '68.01', None, None, '375.05', None, None, '437.24', None, None, '244.93', None, None],
    ['(a)', 'Cost of Material Consumed', '56.15', None, None, '897.32', None, None, '1,495.07', None, None, '639.23', None, None],
    ['', 'Goods and WIP', '', None, None, '', None, None, '', None, None, '', None, None],
    ['3', 'Total Income (1+2)', '378.60', None, None, '4,891.46', None, None, '5,345.22', None, None, '3,792.67', None, None],
    ['Notes to Financial Statement', '', '', None, None, '', None, None, '', None, None, '', None, None],
]

HGS_P28_RAW = [
    ['Particulars', '', 'April 30, 2026', None, None, None, '', '', 'FY 25-26', None, None, None, '', '', 'FY 24-25', None, None, None, '', '', 'FY 23-24', None, None, None, ''],
    [None, '', 'Revenue', '', '', '% of', '', '', 'Revenue', '', '', '% of', '', '', 'Revenue', '', '', '% of', '', '', 'Revenue', '', '', '% of', ''],
    [None, None, '', None, None, 'Revenue', None, None, '', None, None, 'Revenue', None, None, '', None, None, 'Revenue', None, None, '', None, None, 'Revenue', None],
    ['Top 1 customer', '73.77', None, None, '23.75%', None, None, '984.03', None, None, '21.79%', None, None, '489.07', None, None, '9.96%', None, None, '421.91', None, None, '11.89%', None, None],
    ['Total', '310.59', None, None, '100.00%', None, None, '4,516.41', None, None, '100.00%', None, None, '4907.98', None, None, '100.00%', None, None, '3547.74', None, None, '100.00%', None, None],
]


def test_values_take_the_year_header_one_grid_column_away_p63():
    repaired = dp._repair_table(HGS_P63_RAW)

    assert repaired["columns"] == [
        "PARTICULARS",
        "For the Period ended 30-04-2026",
        "For the Year ended 31-03-2026",
        "For the Year ended 31-03-2025",
        "For the Year ended 31-03-2024",
    ]
    assert repaired["rows"][0] == [
        "1 Revenue From Operations", "310.59", "4,516.41", "4,907.98", "3,547.74",
    ]
    assert repaired["rows"][2][0] == "(a) Cost of Material Consumed"
    assert repaired["rows"][3][0] == "Goods and WIP"
    assert repaired["rows"][5][0] == "Notes to Financial Statement"
    assert not any(name.startswith("col") for name in repaired["columns"])


def test_group_header_spans_its_merged_columns_p28():
    repaired = dp._repair_table(HGS_P28_RAW)

    assert repaired["columns"] == [
        "Particulars",
        "April 30, 2026 Revenue", "April 30, 2026 % of Revenue",
        "FY 25-26 Revenue", "FY 25-26 % of Revenue",
        "FY 24-25 Revenue", "FY 24-25 % of Revenue",
        "FY 23-24 Revenue", "FY 23-24 % of Revenue",
    ]
    assert repaired["rows"][0] == [
        "Top 1 customer", "73.77", "23.75%", "984.03", "21.79%",
        "489.07", "9.96%", "421.91", "11.89%",
    ]


def test_longform_line_carries_row_label_and_year_p63():
    repaired = dp._repair_table(HGS_P63_RAW)
    lines = dp._longform_lines(repaired["columns"], repaired["rows"], "₹ lakh")

    assert "1 Revenue From Operations — For the Year ended 31-03-2026: 4,516.41 (₹ lakh)" in lines
    assert not any("col" in line.split("—")[-1].split(":")[0] for line in lines)


def test_table_that_writes_its_own_percent_signs_gets_no_percent_unit():
    lines = dp._longform_lines(
        ["Particulars", "FY26 Revenue", "FY26 % of Revenue"],
        [["Top 1 customer", "984.03", "21.79%"]],
        "%",
    )

    assert lines == [
        "Top 1 customer — FY26 Revenue: 984.03",
        "Top 1 customer — FY26 % of Revenue: 21.79%",
    ]


def test_money_unit_is_not_stamped_on_percent_or_per_share_values():
    lines = dp._longform_lines(
        ["Particulars", "FY26"],
        [
            ["EBITDA", "2,090.61"],
            ["Basic EPS (₹)", "13.64"],
            ["Earnings per equity share", "4.10"],
            ["EBITDA Margin (%)", "12.50"],
            ["Share of revenue", "72.58%"],
        ],
        "₹ lakh",
    )

    assert lines == [
        "EBITDA — FY26: 2,090.61 (₹ lakh)",
        "Basic EPS (₹) — FY26: 13.64",
        "Earnings per equity share — FY26: 4.10",
        "EBITDA Margin (%) — FY26: 12.50",
        "Share of revenue — FY26: 72.58%",
    ]


def test_ruled_table_with_aligned_headers_is_unchanged():
    repaired = dp._repair_table([
        ["Particulars", "FY26", "FY25"],
        ["EBITDA", "2,090.61", "1,800.00"],
        ["PAT", "900.00", "800.00"],
    ])

    assert repaired["columns"] == ["Particulars", "FY26", "FY25"]
    assert repaired["rows"] == [["EBITDA", "2,090.61", "1,800.00"], ["PAT", "900.00", "800.00"]]


def test_a_two_digit_value_column_is_not_merged_into_the_label():
    repaired = dp._repair_table([
        ["Particulars", "FY26", "FY25"],
        ["Number of branches", "12", "10"],
        ["Number of employees", "45", "40"],
    ])

    assert repaired["columns"] == ["Particulars", "FY26", "FY25"]
    assert repaired["rows"][0] == ["Number of branches", "12", "10"]
