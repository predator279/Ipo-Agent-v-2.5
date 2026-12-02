"""
Spike 1: Test H1 (table/text parsing) & H4 (TOC-based page selection)
Read-only against local RHP PDFs and parsed_chunks_cache/*.pkl.
"""
import os
import sys
import pickle
import fitz
import pdfplumber

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from document_processor import (
    _detect_toc_sections,
    _get_pages_to_process,
    _is_skip_page,
    _page_likely_has_table,
)

TARGETS = [
    ("Shree Siddhivinayak Greentech Industries Limited", os.path.join(ROOT, "IPO_Documents", "Corrigendum to RHP.pdf")),
    ("A J Packaging Limited", os.path.join(ROOT, "IPO_Documents", "RHP.pdf")),
    ("Mahanadi Coalfields Limited", os.path.join(ROOT, "IPO_Documents", "Mahanadi Coalfields Ltd - (RHP).pdf")),
    ("BLS Polymers Limited", os.path.join(ROOT, "IPO_Documents", "BLS Polymers Limited_RHP.pdf")),
    ("Bonfiglioli Transmissions Limited", os.path.join(ROOT, "IPO_Documents", "Bonfiglioli Transmissions Limited  - Red Herring Prospectus.pdf")),
]


def inspect_pkl(ipo_name: str):
    pkl_path = os.path.join(ROOT, "parsed_chunks_cache", f"{ipo_name}.pkl")
    if not os.path.exists(pkl_path):
        print(f"  [PKL] Not found: {pkl_path}")
        return
    with open(pkl_path, "rb") as f:
        docs = pickle.load(f)
    tables = [d for d in docs if d.metadata.get("type") == "table"]
    texts = [d for d in docs if d.metadata.get("type") == "text"]
    pages = sorted({d.metadata.get("page") for d in docs if d.metadata.get("page")})
    sources = sorted({d.metadata.get("source_file") or d.metadata.get("source") for d in docs})
    fin_hits = [
        d for d in docs
        if any(kw in d.page_content.lower() for kw in ["profit for the", "revenue from operations", "restated"])
    ]
    print(f"  [PKL] total_chunks={len(docs)} (tables={len(tables)}, text={len(texts)}), "
          f"page_range={pages[0] if pages else None}..{pages[-1] if pages else None}, "
          f"sources={sources}, fin_keyword_chunks={len(fin_hits)}")
    if fin_hits:
        sample = fin_hits[0]
        print(f"  [PKL sample fin chunk] page={sample.metadata.get('page')} type={sample.metadata.get('type')}: "
              f"{sample.page_content[:200].replace(chr(10), ' ')!r}")


def inspect_pdf(ipo_name: str, pdf_path: str):
    print(f"\n{'='*70}")
    print(f"IPO: {ipo_name}")
    inspect_pkl(ipo_name)

    if not os.path.exists(pdf_path):
        print(f"  [PDF] Not found: {pdf_path}")
        return

    size_mb = os.path.getsize(pdf_path) / 1_048_576
    doc = fitz.open(pdf_path)
    total_pages = len(doc)
    print(f"  [PDF] {os.path.basename(pdf_path)} ({size_mb:.1f} MB, {total_pages} pages)")

    # H4: TOC detection
    toc_sections = _detect_toc_sections(doc)
    pages_to_process = _get_pages_to_process(doc, toc_sections)
    pages_capped = {p for p in pages_to_process if p < 900}
    print(f"  [H4 TOC] detected={toc_sections}")
    print(f"  [H4 Pages] selected={len(pages_to_process)}/{total_pages}, after max_pages=900: {len(pages_capped)}")

    # Scan ALL pages in raw PyMuPDF for financial statement pages
    raw_fin_pages = []
    empty_text_pages = 0
    for p in range(total_pages):
        txt = doc[p].get_text("text") or ""
        if len(txt.strip()) < 30:
            empty_text_pages += 1
        low = txt.lower()
        if ("restated" in low and ("profit" in low or "balance sheet" in low)) or "statement of profit and loss" in low:
            raw_fin_pages.append(p)

    print(f"  [Raw PyMuPDF] empty_text_pages={empty_text_pages}/{total_pages}, "
          f"raw_fin_pages={len(raw_fin_pages)} (first 10 1-idx: {[p+1 for p in raw_fin_pages[:10]]}, "
          f"last 5 1-idx: {[p+1 for p in raw_fin_pages[-5:]]})")

    outside_toc = [p + 1 for p in raw_fin_pages if p not in pages_to_process]
    outside_cap = [p + 1 for p in raw_fin_pages if p in pages_to_process and p >= 900]
    skipped_by_hint = []
    no_table_flag = []
    for p in raw_fin_pages[:15]:
        txt = doc[p].get_text("text") or ""
        if _is_skip_page(txt):
            skipped_by_hint.append(p + 1)
        if not _page_likely_has_table(txt):
            no_table_flag.append(p + 1)

    print(f"  [H4 Skipped by TOC] count={len(outside_toc)}, sample={outside_toc[:10]}")
    print(f"  [H1/H4 Cut by max_pages=900] count={len(outside_cap)}, sample={outside_cap[:10]}")
    print(f"  [H1 Skipped by _is_skip_page (of first 15 fin)]={skipped_by_hint}")
    print(f"  [H1 Missed by _page_likely_has_table (of first 15 fin)]={no_table_flag}")

    if raw_fin_pages:
        sample_pages = raw_fin_pages[:3]
        with pdfplumber.open(pdf_path) as plumber_pdf:
            for p in sample_pages:
                try:
                    tbls = plumber_pdf.pages[p].extract_tables() or []
                    lens = [len(t) for t in tbls]
                    print(f"  [H1 pdfplumber p.{p+1}] tables_extracted={len(tbls)}, row_counts={lens}")
                    if not tbls:
                        raw_snippet = (doc[p].get_text("text") or "")[:220].replace("\n", " ")
                        print(f"    raw_text_snippet: {raw_snippet!r}")
                except Exception as e:
                    print(f"  [H1 pdfplumber p.{p+1}] ERROR: {e}")
    doc.close()


if __name__ == "__main__":
    for name, path in TARGETS:
        inspect_pdf(name, path)
