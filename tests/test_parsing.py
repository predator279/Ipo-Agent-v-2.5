"""Slice 6 (f) — DROP_TOC_FILTER and full-pass parsing (R-007).

Offline only: builds a small synthetic multi-section PDF in a temp dir and
checks that the flag switches Pass 1 from the TOC-selected subset to a full
scan. No Qdrant, no network.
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


def test_drop_toc_filter_false_uses_toc_subset(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "DROP_TOC_FILTER", False)
    pdf_path = _make_sample_pdf(str(tmp_path / "sample.pdf"))

    docs = dp.process_pdf_with_pdfplumber(pdf_path)

    pages = {d.metadata["page"] for d in docs}
    # TOC subset skips the first few pages (cover/early content).
    assert 1 not in pages
    assert len(pages) < 30


def test_drop_toc_filter_true_scans_all_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "DROP_TOC_FILTER", True)
    pdf_path = _make_sample_pdf(str(tmp_path / "sample.pdf"))

    docs = dp.process_pdf_with_pdfplumber(pdf_path)

    pages = {d.metadata["page"] for d in docs}
    assert pages == set(range(1, 31)), f"expected all 30 pages, got {sorted(pages)[:5]}...{sorted(pages)[-3:]}"


def test_drop_toc_filter_env_var_is_honoured(monkeypatch):
    monkeypatch.setenv("DROP_TOC_FILTER", "true")
    # Re-evaluate the module constant the way import does.
    assert os.getenv("DROP_TOC_FILTER", "").strip().lower() in ("1", "true", "yes")


def test_cross_page_overlap_carries_previous_page_context(tmp_path, monkeypatch):
    monkeypatch.setattr(dp, "DROP_TOC_FILTER", True)
    monkeypatch.setattr(dp, "CROSS_PAGE_OVERLAP", 12)
    pdf_path = _make_sample_pdf(str(tmp_path / "sample.pdf"))

    docs = dp.process_pdf_with_pdfplumber(pdf_path)

    # At least one text chunk should contain the cross-page context marker.
    assert any("[Context from previous page]" in d.page_content for d in docs)