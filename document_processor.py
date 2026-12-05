# document_processor.py  (v3 — smart TOC-based chunking, dual-pass, detailed progress)
#
# Key improvements over v2:
#   1. TOC detection: scans first 30 pages for section page numbers → skips 80% of useless pages
#   2. Dual-pass: Pass 1 = PyMuPDF (fast, 10s) on selected pages, detects table pages
#                 Pass 2 = pdfplumber ONLY on table-detected pages (~20-30% of selected pages)
#   3. Embedding batch size 256 (was 64) for faster ingest
#   4. Detailed progress bar with section names, page counts, pass labels
#   5. Still falls back to full-doc scan if TOC not found (≥3 sections)

import os
import re
import pdfplumber
import fitz  # PyMuPDF — fast text extraction
from typing import List, Optional
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter


# ── tunables ─────────────────────────────────────────────────────────────────
# When True, Pass 1 scans every PDF page instead of only the TOC-selected subset.
# Controlled by the DROP_TOC_FILTER env var ("true"/"1"/"yes"); tests may also
# flip the module attribute directly.
DROP_TOC_FILTER = os.getenv("DROP_TOC_FILTER", "false").strip().lower() in ("1", "true", "yes")
# Characters of the previous page carried into the next page's chunks so that a
# sentence or table row split across a page boundary keeps its context.
CROSS_PAGE_OVERLAP = 200
NARRATIVE_CHUNK_SIZE    = 1000   # characters per narrative chunk
NARRATIVE_CHUNK_OVERLAP = 120

# Table chunking (Slice 6g). Tables never go through the text splitter: rows are
# kept whole, the repaired header is re-emitted in every part, and a part is
# bounded by characters rather than rows.
TABLE_CHUNK_CHARS         = 1800  # max characters per table chunk (incl. header)
TABLE_CAPTION_MAX_CHARS   = 300   # heading text carried from above the table
TABLE_HEADER_MAX_ROWS     = 6     # multi-row headers are joined up to this many rows
TABLE_CONTINUATION_TOP    = 0.30  # next page's table must start in the top 30 % …
TABLE_CONTINUATION_BOTTOM = 0.75  # … and the previous table must reach the bottom 25 %
# A table with more columns than this renders one `Row — Column: value` line per
# cell instead of a markdown grid: a wide grid loses its header when the dense
# embedder splits it, so each figure keeps its own label (option (c)).
TABLE_MAX_MARKDOWN_COLUMNS = 8

# Sections we want to prioritise (case-insensitive substring match on page text).
# Pages whose first 400 chars contain ANY of these are flagged as "important".
IMPORTANT_SECTION_HINTS = [
    "financial statements", "revenue", "profit", "ebitda", "balance sheet",
    "cash flow", "objects of the issue", "risk factors", "business overview",
    "industry overview", "key performance", "restated", "consolidated",
    "standalone", "utilisation of proceeds", "basis of allotment",
    "promoter", "management discussion", "litigation",
]

# Pages whose content is almost entirely boilerplate are SKIPPED.
SKIP_PAGE_HINTS = [
    "table of contents", "contents", "index", "this page is intentionally left blank",
    "disclaimer clause", "definition of technical", "abbreviations",
]

# TOC keywords → section tag mapping for smart page selection
TARGET_SECTIONS = {
    "business overview":       "business",
    "industry overview":       "industry",
    "our business":            "business",
    "risk factors":            "risks",
    "financial statements":    "financials",
    "restated financial":      "financials",
    "objects of the issue":    "objects",
    "utilisation of proceeds": "objects",
    "management discussion":   "mgmt",
    "basis of allotment":      "allotment",
    "promoters":               "promoters",
    "litigation":              "legal",
    "key performance":         "kpis",
}
# ─────────────────────────────────────────────────────────────────────────────


def _is_skip_page(text: str) -> bool:
    snippet = text[:600].lower()
    return any(hint in snippet for hint in SKIP_PAGE_HINTS)


def _is_important_page(text: str) -> bool:
    snippet = text[:400].lower()
    return any(hint in snippet for hint in IMPORTANT_SECTION_HINTS)


# ── table structure (Slice 6g) ───────────────────────────────────────────────

_VALUE_CELL = re.compile(
    # Accept a number that may carry pdfplumber's extraction artefacts: a space
    # after a comma ("1 ,399.76") or a space used as a thousands separator ("9 69.33").
    # The digit run may contain digits, commas and internal whitespace; the decimal
    # part is separate so a trailing "." with no following digits still captures the
    # integer (e.g. "17." → 17). Dashes and pure-label cells never match because they
    # have no digit, and bare years 1900-2099 are excluded downstream.
    r"^[\s₹$€]*(?:\()?\s*(-?[\d,\s]+(?:\.\d+)?)\s*(?:\))?\s*%?$"
)
_UNIT_RE = re.compile(
    r"(?:₹|rs\.?|inr)\s*(?:in\s+)?(million|mn|billion|bn|crore|cr|lakh|lac|thousand)",
    re.IGNORECASE,
)
_UNIT_PLAIN_RE = re.compile(
    r"\bin\s+(million|mn|billion|bn|crore|cr|lakh|lac|thousand)\b", re.IGNORECASE
)
_UNIT_NORMAL = {"mn": "million", "bn": "billion", "cr": "crore", "lac": "lakh"}
_NUM_TOKEN = re.compile(r"\d[\d,.]*")


def _clean_cell(cell) -> str:
    """One table cell, kept with its internal newlines intact until header
    detection and body unrolling are done (see D-016). pdfplumber often merges
    several logical rows into one physical row on unruled tables, so a cell may
    carry several newline-separated values; collapsing them to one space-separated
    string BEFORE we decide whether the row is a header is what folded figures into
    column names (the 31% header-pollution defect).
    """
    if cell is None:
        return ""
    return str(cell).strip()


def _cell_lines(cell: str) -> list:
    """Split a cell into its logical lines, dropping blank/only-whitespace lines."""
    return [line.strip() for line in str(cell).splitlines() if line.strip()]


def _is_numeric_cell(cell: str) -> bool:
    """True for a figure cell; bare years (1900–2099) count as labels, not data.

    The captured digit run may carry pdfplumber artefacts — a space after a comma
    ("1 ,399.76") or a space used as a thousands separator ("9 69.33") — so we
    strip both commas and internal whitespace before calling float().
    """
    match = _VALUE_CELL.match(cell)
    if not match:
        return False
    digits = match.group(1).replace(",", "").replace(" ", "")
    try:
        float(digits)
    except ValueError:
        return False
    return not re.fullmatch(r"(?:19|20)\d{2}", digits)


def _is_header_row(row: list) -> bool:
    """True when no line inside any cell on this row looks like a figure.

    A physical row whose cells each hold several newline-separated lines is a
    merged pdfplumber row. We test every line, not the collapsed cell string, so
    a header label row like ["(Note 12)", ""] stays a header, but a row that also
    carries a data value like "1,399.76\n-\n-" is treated as data (and later
    unrolled by _repair_table).
    """
    return not any(
        _is_numeric_cell(line)
        for cell in row
        for line in _cell_lines(cell)
    )


def _repair_table(table: list) -> Optional[dict]:
    """Rebuild a pdfplumber table: keep newlines through header detection, then
    unroll merged physical rows into logical rows.

    Returns `{columns, rows, header_text}` or None when there is nothing left.
    Multi-row headers (merged cells, a title row, unit rows) are joined into one
    name per column, and columns that are empty in both header and body — the
    padding pdfplumber emits for merged cells — are dropped.

    The header-pollution defect (D-016) happened because the old code collapsed
    every cell to a single space-separated string BEFORE deciding which rows were
    headers, so a merged row like ["1,399.76\n-\n-", ...] became a data row and
    its figures were folded into the column names. The fix below:
      (1) keeps each cell's newlines intact through header detection, using
          _is_header_row(line-aware) so a row is a header only when no LINE in any
          cell looks like a figure;
      (2) after the header is known, unrolls any body row whose cells carry more
          than one line into that many logical rows, so ["1,399.76\n-\n-", ...] on
          a data row becomes three logical rows.
    """
    raw_rows: list = []
    for row in (table or []):
        kept = [_clean_cell(cell) for cell in row]
        if any(kept):
            raw_rows.append(kept)
    if not raw_rows:
        return None

    width = max(len(row) for row in raw_rows)
    raw_rows = [row + [""] * (width - len(row)) for row in raw_rows]

    header_rows = 0
    limit = min(len(raw_rows) - 1, TABLE_HEADER_MAX_ROWS)
    while header_rows < limit and _is_header_row(raw_rows[header_rows]):
        header_rows += 1

    header_lines: list = []  # logical lines taken from the header rows
    for row in raw_rows[:header_rows]:
        for cell in row:
            header_lines.extend(_cell_lines(cell))
    header_text = " ".join(header_lines)

    body_raw = raw_rows[header_rows:]

    # Unroll body rows. A body row is one logical row when every cell has at most
    # one line, and several logical rows when the cells are multi-line (the merged-
    # row case pdfplumber produces on unruled tables). We take the line count from
    # the widest cell and slice every cell into that many lines, blank-padding where
    # a cell was shorter (column alignment is preserved by the width padding above).
    unrolled: list = []
    for row in body_raw:
        line_counts = [_len_lines(cell) for cell in row]
        n = max(line_counts) if line_counts else 0
        if n <= 1:
            unrolled.append([_first_line(cell) for cell in row])
            continue
        lines_per_cell = [_cell_lines(cell) for cell in row]
        for i in range(n):
            unrolled.append([lines_per_cell[c][i] if i < len(lines_per_cell[c]) else ""
                             for c in range(width)])

    body = unrolled

    if header_rows:
        columns = []
        for col in range(width):
            pieces = []
            for row in raw_rows[:header_rows]:
                cell = row[col]
                for line in _cell_lines(cell):
                    if line and (not pieces or pieces[-1] != line):
                        pieces.append(line)
            columns.append(" ".join(pieces))
        keep = [
            col for col in range(width)
            if columns[col] or any(row[col] for row in body)
        ]
    else:
        keep = [col for col in range(width) if any(row[col] for row in body)]
        columns = [f"col{col + 1}" for col in keep]

    columns = [columns[col] or f"col{col + 1}" for col in keep]
    seen = {}
    for index, name in enumerate(columns):
        seen[name] = seen.get(name, 0) + 1
        if seen[name] > 1:
            columns[index] = f"{name} #{seen[name]}"

    rows = [[row[col] for col in keep] for row in body]
    if not rows and not columns:
        return None
    return {"columns": columns, "rows": rows, "header_text": header_text}


def _len_lines(cell: str) -> int:
    """Number of non-blank logical lines in a (possibly multi-line) cell."""
    return len(_cell_lines(cell))


def _first_line(cell: str) -> str:
    """First non-blank line of a cell, or empty."""
    lines = _cell_lines(cell)
    return lines[0] if lines else ""


def _detect_unit(*texts) -> Optional[str]:
    """Normalised unit for a table (`₹ million`, `₹ crore`, `%`), else None."""
    blob = " ".join(text for text in texts if text)
    if not blob:
        return None
    match = _UNIT_RE.search(blob)
    if match:
        word = match.group(1).lower()
        return "₹ " + _UNIT_NORMAL.get(word, word)
    match = _UNIT_PLAIN_RE.search(blob)
    if match:
        word = match.group(1).lower()
        return "₹ " + _UNIT_NORMAL.get(word, word)
    if "%" in blob or re.search(r"per\s*cent", blob, re.IGNORECASE):
        return "%"
    return None


def _render_table_chunk(columns: list, rows: list, page: int,
                        caption: Optional[str] = None,
                        unit: Optional[str] = None) -> str:
    lines = [f"[TABLE — page {page}]"]
    if caption:
        lines.append(caption)
    if unit:
        lines.append(f"Unit: {unit}")
    lines.append("| " + " | ".join(columns) + " |")
    lines.append("|" + "|".join(["---"] * len(columns)) + "|")
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return "\n".join(lines)


def _pack(items: list, lengths: list, budget: int) -> list:
    """Group whole items so each group stays within `budget` characters."""
    budget = max(budget, 1)
    groups, current, current_len = [], [], 0
    for item, length in zip(items, lengths):
        if current and current_len + length > budget:
            groups.append(current)
            current, current_len = [], 0
        current.append(item)
        current_len += length
    if current or not groups:
        groups.append(current)
    return groups


def _table_parts(columns: list, rows: list, budget: int = TABLE_CHUNK_CHARS) -> list:
    """Split rows into chunks that each repeat the header; rows are never cut."""
    header_len = len("| " + " | ".join(columns) + " |") + len(columns) * 4 + 4
    row_lengths = [len("| " + " | ".join(row) + " |") + 1 for row in rows]
    return _pack(rows, row_lengths, budget - header_len)


def _longform_lines(columns: list, rows: list, unit: Optional[str]) -> list:
    """One self-contained line per figure: `Row label — Column: value (unit)`."""
    lines = []
    labelled = len(columns) > 1
    for row in rows:
        label = row[0] if labelled and row else ""
        names = columns[1:] if labelled else columns
        values = row[1:] if labelled else row
        for name, value in zip(names, values):
            if not value:
                continue
            if unit == "%":
                text = f"{value}%"
            elif unit:
                text = f"{value} ({unit})"
            else:
                text = value
            lines.append(f"{label} — {name}: {text}" if label else f"{name}: {text}")
    return lines


def _render_table_longform(lines: list, page: int,
                           caption: Optional[str] = None) -> str:
    """Option (c): a self-contained line per figure rather than a markdown grid."""
    out = [f"[TABLE — page {page}]"]
    if caption:
        out.append(caption)
    out.extend(lines)
    return "\n".join(out)


def _table_documents(tables: list, source: str) -> List[Document]:
    """Render repaired tables into chunks (option (c): markdown when it fits).

    A table that fits in a single markdown chunk narrower than
    TABLE_MAX_MARKDOWN_COLUMNS stays markdown. A wider table, and any table the
    budget splits, renders one line per cell, so a split never separates a figure
    from its row label or its unit. Every chunk carries `page`, `table_id`,
    `part`, `n_parts`, `unit` and `columns`.
    """
    documents: List[Document] = []
    for table in tables:
        columns, rows = table["columns"], table["rows"]
        page, caption, unit = table["page"], table["caption"], table["unit"]
        markdown_parts = _table_parts(columns, rows)
        if len(markdown_parts) == 1 and len(columns) <= TABLE_MAX_MARKDOWN_COLUMNS:
            contents = [
                _render_table_chunk(columns, markdown_parts[0], page, caption, unit)
            ]
        else:
            lines = _longform_lines(columns, rows, unit)
            header_len = len(f"[TABLE — page {page}]") + 1
            if caption:
                header_len += len(caption) + 1
            contents = [
                _render_table_longform(group, page, caption)
                for group in _pack(
                    lines, [len(line) + 1 for line in lines],
                    TABLE_CHUNK_CHARS - header_len,
                )
            ]
        for part, content in enumerate(contents, 1):
            documents.append(Document(
                page_content=content,
                metadata={
                    "page":      page,
                    "type":      "table",
                    "important": table["important"],
                    "source":    source,
                    "table_id":  table["table_id"],
                    "part":      part,
                    "n_parts":   len(contents),
                    "unit":      unit or "",
                    "columns":   columns,
                },
            ))
    return documents


def _caption_above(page, top: float, floor: float = 0.0,
                   max_chars: int = TABLE_CAPTION_MAX_CHARS) -> str:
    """Nearest text lines above a table, bounded by the previous table's bottom."""
    try:
        region = page.crop((0, max(0.0, floor), page.width, max(top, 1.0)))
        text = region.extract_text() or ""
    except Exception:
        return ""
    lines = []
    for line in text.split("\n"):
        line = re.sub(r"\s+", " ", line).strip()
        if not line or re.fullmatch(r"[\d\s./,-]{1,10}", line):
            continue
        lines.append(line)
    return " ".join(lines[-2:])[:max_chars]


def _is_table_continuation(pending: Optional[dict], raw: list, bbox: tuple,
                           page_height: float, page_num: int) -> bool:
    """True when a page-top table continues the table that ended the page before."""
    if not pending or not page_height:
        return False
    if page_num != pending["last_page"] + 1:
        return False
    if pending["last_bottom"] < TABLE_CONTINUATION_BOTTOM * pending["page_height"]:
        return False
    if bbox[1] > TABLE_CONTINUATION_TOP * page_height:
        return False

    first = next(
        ([_cell_lines(c) for c in row] for row in raw if any(_cell_lines(c) for c in row)),
        None,
    )
    if not first:
        return False
    # A merged physical row may carry several lines across several cells; treat the
    # row as a data row (and thus a continuation) when ANY line in ANY cell looks like
    # a figure, and as a repeated header (which starts a new table) when no cell does.
    if not any(_is_numeric_cell(line) for cell in first for line in cell):
        return False  # a repeated header starts a new table, not a continuation
    # Lead-line sanity check: the first non-blank line of the first non-blank cell.
    lead = next((lines[0] for lines in first if lines), "")
    if not lead or len(lead) > 60:
        return False
    # Column-count sanity: the first physical row should have about as many cells as
    # the pending table's columns (merged/split cells may differ by one).
    return abs(len(first) - len(pending["columns"])) <= 1


def _strip_table_lines(text: str) -> str:
    """Drop the numeric rows a table page also yields as plain text.

    Without this the same table is indexed twice (once from pdfplumber, once as
    a PyMuPDF text dump stripped of its column headers), and the headerless dump
    is often the better-matching chunk — the CRYSTALCP-12 failure mode.
    """
    kept = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            kept.append("")
            continue
        tokens = _NUM_TOKEN.findall(stripped)
        words = re.findall(r"[A-Za-z]{4,}", stripped)
        numeric_chars = sum(len(token) for token in tokens)
        if words:
            density = numeric_chars / max(len(stripped.replace(" ", "")), 1)
            if len(tokens) >= 3 and density > 0.6:
                continue
        else:
            if tokens:
                continue  # pure number/label row
        if re.fullmatch(r"\d{1,3}", stripped):
            continue
        kept.append(stripped)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


# ── NEW: TOC detection ───────────────────────────────────────────────────────

def _detect_toc_sections(mupdf_pdf) -> dict:
    """
    Fast pass: scan first 30 pages for TOC-style lines like:
      "Risk Factors .............. 45"
    Returns: {section_tag: start_page_0indexed}
    Falls back to None (→ full scan) if <3 sections detected.
    """
    toc_pattern = re.compile(
        r'([A-Za-z ]{8,60})\s*[.·]{3,}\s*(\d{2,4})', re.IGNORECASE
    )
    section_pages = {}
    for pg_num in range(min(30, len(mupdf_pdf))):
        try:
            text = mupdf_pdf[pg_num].get_text("text")
        except Exception:
            continue
        for match in toc_pattern.finditer(text):
            title = match.group(1).strip().lower()
            try:
                page_num_from_toc = int(match.group(2))
            except ValueError:
                continue
            for keyword, tag in TARGET_SECTIONS.items():
                if keyword in title and tag not in section_pages:
                    section_pages[tag] = max(0, page_num_from_toc - 1)  # 0-indexed

    return section_pages if len(section_pages) >= 3 else None


def _get_pages_to_process(mupdf_pdf, toc_sections: dict) -> set:
    """
    Build set of page indices to process, based on TOC detection.
    Each section gets ±20 page buffer to catch overflow.
    Falls back to all pages if toc_sections is None.
    """
    if not toc_sections:
        return set(range(len(mupdf_pdf)))  # fallback: full document

    pages = set()
    section_starts = sorted(toc_sections.values())
    for i, start in enumerate(section_starts):
        end = section_starts[i + 1] if i + 1 < len(section_starts) else len(mupdf_pdf)
        for p in range(max(0, start - 5), min(len(mupdf_pdf), end + 20)):
            pages.add(p)
    return pages


def _page_likely_has_table(raw_text: str) -> bool:
    """
    Heuristic: does this page likely have a structured financial table?
    Checks for multiple numbers on a line or heavy spacing (column alignment).
    """
    lines = raw_text.split('\n')
    tabular_lines = sum(
        1 for line in lines
        if len(re.findall(r'\b\d[\d,.-]+\b', line)) >= 3   # 3+ numbers on one line
        or line.count('  ') >= 4                             # multiple double-spaces
    )
    return tabular_lines >= 3


# ── Main processing function (v3) ────────────────────────────────────────────

def process_pdf_with_pdfplumber(
    pdf_path: str,
    progress_callback=None,   # optional callable(fraction, message)
    max_pages: int = 0,       # 0 = no limit
) -> List[Document]:
    """
    Dual-pass approach for fast chunking of large RHP/DRHP PDFs:
      Pass 1: PyMuPDF scans TOC-selected pages (~10 sec), detects table pages
      Pass 2: pdfplumber runs ONLY on table-detected pages (~20-30% of selected)
    Returns a flat list of LangChain Document objects ready for embedding.
    """
    print(f"\n📄 Opening PDF: {pdf_path}")
    docs: List[Document] = []

    try:
        mupdf_pdf = fitz.open(pdf_path)
    except Exception as e:
        print(f"❌ Failed to open PDF with PyMuPDF: {e}")
        return []

    total_pages = len(mupdf_pdf)

    # ── TOC scan ──────────────────────────────────────────────────────────────
    if progress_callback:
        progress_callback(0.02, f"📋 Scanning table of contents ({total_pages} pages)…")

    # DROP_TOC_FILTER=true (Slice 6) scans every page in Pass 1. This removes
    # the TOC edge cases where a section's first/last pages are skipped and
    # keeps the prod behaviour (TOC subset) as the default.
    if DROP_TOC_FILTER:
        toc_sections = None
        pages_to_process = set(range(len(mupdf_pdf)))
    else:
        toc_sections = _detect_toc_sections(mupdf_pdf)
        pages_to_process = _get_pages_to_process(mupdf_pdf, toc_sections)

    # Apply max_pages cap if set
    if max_pages and max_pages < total_pages:
        pages_to_process = {p for p in pages_to_process if p < max_pages}

    if toc_sections:
        section_names = list(toc_sections.keys())
        if progress_callback:
            progress_callback(
                0.05,
                f"✅ Found {len(toc_sections)} sections "
                f"({len(pages_to_process)}/{total_pages} pages selected): "
                f"{', '.join(section_names)}"
            )
        print(f"✅ TOC detected — {len(toc_sections)} sections, "
              f"{len(pages_to_process)}/{total_pages} pages will be processed.")
    else:
        if progress_callback:
            progress_callback(
                0.05,
                f"⚠️ TOC not detected — full scan mode ({total_pages} pages)"
            )
        print(f"⚠️ TOC not detected — processing all {total_pages} pages.")

    # ── Pass 1: PyMuPDF fast text + table detection ───────────────────────────
    page_data = {}  # {page_num: {text: str, has_table: bool, important: bool}}
    sorted_pages = sorted(pages_to_process)
    n = len(sorted_pages)

    for i, page_num in enumerate(sorted_pages):
        if progress_callback and (i % 50 == 0 or i == n - 1):
            frac = 0.05 + (i / max(n, 1)) * 0.25  # 5% → 30%
            progress_callback(
                frac,
                f"🔍 Pass 1/2 — Scanning page {page_num + 1}/{total_pages} "
                f"({i + 1}/{n} selected pages)…"
            )
        try:
            raw_text = mupdf_pdf[page_num].get_text("text")
        except Exception:
            raw_text = ""

        if _is_skip_page(raw_text):
            continue

        page_data[page_num] = {
            "text":      raw_text,
            "has_table": _page_likely_has_table(raw_text),
            "important": _is_important_page(raw_text),
        }

    table_pages = [p for p, d in page_data.items() if d["has_table"]]
    if progress_callback:
        progress_callback(
            0.30,
            f"📊 Pass 1 complete — {len(table_pages)} table pages found "
            f"out of {len(page_data)} text pages"
        )
    print(f"✅ Pass 1 complete — {len(table_pages)} table pages out of {len(page_data)} text pages.")

    # ── Pass 2: pdfplumber on table pages only ────────────────────────────────
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=NARRATIVE_CHUNK_SIZE,
        chunk_overlap=NARRATIVE_CHUNK_OVERLAP,
    )

    tables: list = []          # repaired tables, rendered once the PDF is closed
    tabled_pages: set = set()  # pages where pdfplumber found at least one table
    pending = None             # last table, still open for a page-boundary merge

    if table_pages:
        try:
            plumber_pdf = pdfplumber.open(pdf_path)
            for j, page_num in enumerate(table_pages):
                if progress_callback and (j % 20 == 0 or j == len(table_pages) - 1):
                    frac = 0.30 + (j / max(len(table_pages), 1)) * 0.35  # 30% → 65%
                    progress_callback(
                        frac,
                        f"📋 Pass 2/2 — Extracting tables: page {page_num + 1} "
                        f"({j + 1}/{len(table_pages)} table pages)…"
                    )
                try:
                    pl_page = plumber_pdf.pages[page_num]
                    page_height = pl_page.height
                    floor = 0.0  # a caption never reaches above the previous table
                    for found in pl_page.find_tables() or []:
                        raw = found.extract()
                        repaired = _repair_table(raw)
                        if not repaired:
                            continue
                        bbox = tuple(found.bbox)
                        if _is_table_continuation(pending, raw, bbox,
                                                  page_height, page_num):
                            # One table across a page break: keep one table_id and
                            # one header, and append the continued body rows.
                            pending["rows"].extend(repaired["rows"])
                            pending["last_page"] = page_num
                            pending["last_bottom"] = bbox[3]
                            pending["page_height"] = page_height
                            tabled_pages.add(page_num)
                            floor = bbox[3]
                            continue
                        caption = _caption_above(pl_page, bbox[1], floor)
                        table = {
                            "table_id":    len(tables) + 1,
                            "page":        page_num + 1,
                            "columns":     repaired["columns"],
                            "rows":        repaired["rows"],
                            "caption":     caption,
                            "unit":        _detect_unit(repaired["header_text"],
                                                        caption),
                            "important":   page_data[page_num]["important"],
                            "last_page":   page_num,
                            "last_bottom": bbox[3],
                            "page_height": page_height,
                        }
                        tables.append(table)
                        pending = table
                        tabled_pages.add(page_num)
                        floor = bbox[3]
                except Exception:
                    pass
            plumber_pdf.close()
        except Exception as e:
            print(f"⚠️ pdfplumber pass failed: {e}")

    docs.extend(_table_documents(tables, os.path.basename(pdf_path)))

    # ── Narrative text chunks from all selected pages ─────────────────────────
    # Pages are processed in physical order. Each page carries a short tail of
    # the previous page's text so that a sentence or table row split across a
    # page boundary is not lost (cross-page overlap, Slice 6).
    sorted_page_nums = sorted(page_data)
    total_text_pages = len(sorted_page_nums)
    for k, page_num in enumerate(sorted_page_nums):
        data = page_data[page_num]
        if progress_callback and (k % 50 == 0 or k == total_text_pages - 1):
            frac = 0.65 + (k / max(total_text_pages, 1)) * 0.15  # 65% → 80%
            progress_callback(
                frac,
                f"✍️ Chunking text — page {page_num + 1} ({k + 1}/{total_text_pages})…"
            )
        previous_text = ""
        if k > 0:
            previous_text = page_data[sorted_page_nums[k - 1]]["narrative"]
        narrative = data["text"]
        if page_num in tabled_pages:
            # The same table reaches Pass 1 as a plain text dump, so a table page
            # would be indexed twice; keep only the prose pdfplumber left over.
            narrative = _strip_table_lines(narrative)
        data["narrative"] = narrative
        if previous_text.strip():
            tail = previous_text.strip()[-CROSS_PAGE_OVERLAP:]
            narrative = f"[Context from previous page]\n{tail}\n\n{narrative}"
        narrative = re.sub(r"\n{3,}", "\n\n", narrative).strip()
        if len(narrative) > 80:
            chunks = text_splitter.create_documents(
                [narrative],
                metadatas=[{
                    "page":      page_num + 1,
                    "type":      "text",
                    "important": data["important"],
                    "source":    os.path.basename(pdf_path),
                }]
            )
            docs.extend(chunks)

    mupdf_pdf.close()

    table_count = sum(1 for d in docs if d.metadata.get("type") == "table")
    text_count  = sum(1 for d in docs if d.metadata.get("type") == "text")
    if progress_callback:
        progress_callback(0.80, f"✅ Parsing complete — {len(docs)} total chunks "
                                f"({table_count} tables, {text_count} text)")
    print(f"\n✅ Parsing complete:\n"
          f"   Table chunks: {table_count}\n"
          f"   Text chunks:  {text_count}\n"
          f"   Total docs:   {len(docs)}")
    return docs


# ── Backwards-compatible alias so chatbot_agent.py import doesn't break ──────
def process_pdf_with_unstructured(pdf_path: str) -> List[Document]:
    """
    Drop-in replacement for the old unstructured-based processor.
    chatbot_agent.py calls this name; we just forward to the new implementation.
    """
    return process_pdf_with_pdfplumber(pdf_path)


# ── Optional: on-demand LLM summarisation of a single table chunk ─────────────
def summarize_table_chunk(table_markdown: str, llm) -> str:
    """
    Call this at query time (not ingest time) when you want a richer
    interpretation of a specific table chunk retrieved by the RAG chain.
    """
    from langchain_core.prompts import ChatPromptTemplate
    from langchain_core.output_parsers import StrOutputParser

    prompt = ChatPromptTemplate.from_template(
        "You are an expert financial analyst. "
        "Provide a concise, data-rich summary of the following table. "
        "Extract key figures, trends, and important labels. "
        "Do not merely describe the table — summarise its core insight.\n\n"
        "Table:\n{table_markdown}"
    )
    chain = prompt | llm | StrOutputParser()
    return chain.invoke({"table_markdown": table_markdown})