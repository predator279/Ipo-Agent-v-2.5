"""Golden-set review app: PDF page on the left, question / answer / refs on the right.

Run:  python spikes/golden_review/server.py [--port 8777]
Open: http://127.0.0.1:8777/

Pages are rendered from the real RHP PDFs with PyMuPDF. Answer values found on the
page get a yellow highlight. Nothing is written into the project; the PNG cache
goes to the system temp folder.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import threading
import unicodedata
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fitz  # PyMuPDF

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
GOLDEN = os.path.join(ROOT, "eval", "golden_set.json")
AUDIT = os.path.join(ROOT, "docs", "audit", "golden_audit.md")
TEXTDIR = os.path.join(ROOT, "scratch", "pdf_text")
CACHE = os.path.join(os.environ.get("TEMP", "/tmp"), "golden_review_png")

# ---------------------------------------------------------------- data loading


def load_pdfs() -> dict[str, str]:
    """symbol -> absolute PDF path, taken from the parsed page-text files."""
    out = {}
    for fn in sorted(os.listdir(TEXTDIR)):
        if not fn.endswith(".json"):
            continue
        with open(os.path.join(TEXTDIR, fn), encoding="utf-8") as fh:
            data = json.load(fh)
        sym = fn[:-5]
        path = data.get("path") or ""
        full = path if os.path.isabs(path) else os.path.join(ROOT, path)
        out[sym] = os.path.normpath(full)
    return out


VERDICTS = ("OK", "FIX PAGE_REF", "FIX EXPECTED")


def parse_audit() -> dict[str, dict]:
    """item id -> {verdict, body, page_notes, proposed_ref}"""
    if not os.path.exists(AUDIT):
        return {}
    text = open(AUDIT, encoding="utf-8").read()
    chunks = re.split(r"^### ", text, flags=re.M)[1:]
    out = {}
    for chunk in chunks:
        head, _, body = chunk.partition("\n")
        m = re.match(r"(\S+)\s+—", head)
        if not m:
            continue
        item_id = m.group(1).strip()
        if "FIX EXPECTED" in head:
            verdict = "FIX EXPECTED"
        elif "FIX PAGE_REF" in head:
            verdict = "FIX PAGE_REF"
        else:
            verdict = "OK"
        notes: dict[int, list[str]] = {}
        for line in body.splitlines():
            s = line.strip()
            if not s.startswith("- p"):
                continue
            head_part = s[2:].split(":", 1)[0]
            nums = re.findall(r"\bp(\d+)\b", head_part)
            for n in nums:
                notes.setdefault(int(n), []).append(s[2:].strip())
        prop = re.search(r"Proposed `page_ref`:\s*\*\*\[([^\]]*)\]\*\*", body)
        proposed = None
        if prop:
            proposed = [int(x) for x in re.findall(r"\d+", prop.group(1))]
        out[item_id] = {
            "verdict": verdict,
            "body": body.strip(),
            "page_notes": {str(k): v for k, v in sorted(notes.items())},
            "proposed_ref": proposed,
        }
    return out


NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?%?")
YEAR_RE = re.compile(r"^(?:19|20)\d\d$")


def answer_tokens(expected: str, max_n: int = 8) -> list[str]:
    """Numbers (with , . %) plus quoted names from the expected answer."""
    toks: list[str] = []
    for raw in NUM_RE.findall(expected):
        t = raw.strip(",.")
        digits = t.replace(",", "").replace(".", "").rstrip("%")
        plain_int = "," not in t and "." not in t and "%" not in t
        if len(digits) < 2 or YEAR_RE.match(t):
            continue
        if plain_int and len(digits) < 4:
            continue
        if t not in toks:
            toks.append(t)
    for q in re.findall(r"[“\"']([^”\"']{4,80})[”\"']", expected):
        if q not in toks:
            toks.append(q)
    if not toks:
        clean = re.sub(r"^(Rs\.?|INR|₹)\s*", "", expected).strip()
        clean = clean.strip(" .")
        if len(clean) >= 3:
            toks.append(clean)
            for part in re.split(r"[,;/]", clean):
                part = part.strip(" .()")
                if len(part) >= 4 and part not in toks:
                    toks.append(part)
    return toks[:max_n]


def load_items() -> list[dict]:
    raw = json.load(open(GOLDEN, encoding="utf-8"))
    audit = parse_audit()
    pdfs = load_pdfs()
    items = []
    for it in raw:
        if it.get("split") != "tuning":
            continue
        a = audit.get(it["id"], {})
        items.append(
            {
                "id": it["id"],
                "symbol": it["symbol"],
                "ipo_name": it.get("ipo_name", ""),
                "type": it.get("type", ""),
                "question": it["question"],
                "expected": it["expected_answer"],
                "page_ref": it.get("page_ref", []),
                "verdict": a.get("verdict", "UNAUDITED"),
                "body": a.get("body", ""),
                "page_notes": a.get("page_notes", {}),
                "proposed_ref": a.get("proposed_ref"),
                "tokens": answer_tokens(it["expected_answer"]),
                "has_pdf": it["symbol"] in pdfs and os.path.exists(pdfs.get(it["symbol"], "")),
            }
        )
    return items


ITEMS = load_items()
BY_ID = {i["id"]: i for i in ITEMS}
PDFS = load_pdfs()

# ---------------------------------------------------------------- rendering

DOCS: dict[str, fitz.Document] = {}
LOCK = threading.Lock()
HITS: dict[str, dict[int, int]] = {}


def doc_for(sym: str) -> fitz.Document:
    if sym not in DOCS:
        DOCS[sym] = fitz.open(PDFS[sym])
    return DOCS[sym]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    return s.replace("\u00a0", " ")


def page_lines(page: fitz.Page) -> list[dict]:
    """Text lines with per-character boxes, so a value split over two lines can be found."""
    lines = []
    for b in page.get_text("rawdict")["blocks"]:
        if b.get("type") != 0:
            continue
        for ln in b["lines"]:
            chars = []
            for sp in ln["spans"]:
                for c in sp["chars"]:
                    if c["c"].isspace():
                        continue
                    chars.append((c["c"], fitz.Rect(c["bbox"])))
            txt = "".join(c for c, _ in chars)
            if txt.strip():
                lines.append({"chars": chars, "text": txt, "rect": fitz.Rect(ln["bbox"])})
    return lines


def _overlaps_x(a: fitz.Rect, b: fitz.Rect) -> bool:
    ov = min(a.x1, b.x1) - max(a.x0, b.x0)
    narrow = max(1.0, min(a.width, b.width))
    return ov > 0.5 * narrow


def _join_match(lines: list[dict], idx: int, tok: str) -> list[fitz.Rect]:
    """Find tok starting in line idx, continuing on the next 1-2 lines of the same column."""
    txt, boxes = "", []
    for j in range(idx, min(idx + 3, len(lines))):
        if j > idx and not _overlaps_x(lines[idx].get("rect"), lines[j]["rect"]):
            break
        txt += lines[j]["text"]
        boxes += [r for _, r in lines[j]["chars"]]
        pos = txt.find(tok)
        if pos >= 0:
            rs = boxes[pos:pos + len(tok)]
            r = rs[0]
            for x in rs[1:]:
                r = r | x
            return [r]
    return []


def find_rects(page: fitz.Page, tok: str, lines: list[dict] | None = None) -> list[fitz.Rect]:
    """Search a token, tolerating spacing, percent signs and values split over two lines."""
    cands = [tok]
    if tok.endswith("%"):
        cands.append(tok.rstrip("%"))
    if "," in tok:
        cands.append(tok.replace(",", ""))
    for c in cands:
        try:
            rects = page.search_for(c)
        except Exception:
            rects = []
        if rects:
            return rects
    lines = lines if lines is not None else page_lines(page)
    out: list[fitz.Rect] = []
    for i in range(len(lines)):
        for c in cands:
            out += _join_match(lines, i, c)
        if out:
            break
    return out


def render(sym: str, pno: int, tokens: list[str], dpi: int) -> tuple[bytes, list[dict]]:
    key = hashlib.sha1(
        f"{sym}|{pno}|{dpi}|{'|'.join(tokens)}|v3".encode()
    ).hexdigest()[:20]
    png_path = os.path.join(CACHE, key + ".png")
    meta_path = os.path.join(CACHE, key + ".json")
    if os.path.exists(png_path) and os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as fh:
            return open(png_path, "rb").read(), json.load(fh)

    doc = doc_for(sym)
    page = doc[pno - 1]
    scale = dpi / 72.0
    lines = page_lines(page)
    hits = []
    seen = set()
    for tok in tokens:
        for r in find_rects(page, tok, lines):
            k = (round(r.x0), round(r.y0), round(r.x1), round(r.y1))
            if k in seen:
                continue
            seen.add(k)
            hits.append({"tok": tok, "x": r.x0 * scale, "y": r.y0 * scale,
                         "w": (r.x1 - r.x0) * scale, "h": (r.y1 - r.y0) * scale})
    for h in hits:
        rect = fitz.Rect(h["x"] / scale, h["y"] / scale,
                         (h["x"] + h["w"]) / scale, (h["y"] + h["h"]) / scale)
        page.draw_rect(rect, color=(0.85, 0.25, 0.10), fill=(1.0, 0.90, 0.15),
                       width=0.9, fill_opacity=0.45, overlay=True)
    pix = page.get_pixmap(dpi=dpi, annots=True)
    png = pix.tobytes("png")
    os.makedirs(CACHE, exist_ok=True)
    with open(png_path, "wb") as fh:
        fh.write(png)
    with open(meta_path, "w", encoding="utf-8") as fh:
        json.dump(hits, fh)
    return png, hits


def page_hit_counts(item: dict) -> dict[int, int]:
    iid = item["id"]
    with LOCK:
        if iid in HITS:
            return HITS[iid]
    sym = item["symbol"]
    if sym not in PDFS:
        return {}
    out = {}
    doc = doc_for(sym)
    for p in item["page_ref"]:
        if p < 1 or p > doc.page_count:
            out[p] = 0
            continue
        page = doc[p - 1]
        lines = page_lines(page)
        n = 0
        for tok in item["tokens"]:
            n += len(find_rects(page, tok, lines))
        out[p] = n
    with LOCK:
        HITS[iid] = out
    return out


# ---------------------------------------------------------------- http


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # quieter console
        if "--verbose" in os.sys.argv:
            super().log_message(fmt, *args)

    def send_bytes(self, data: bytes, ctype: str, code: int = 200, cache: bool = True):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=3600" if cache else "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj, code: int = 200, cache: bool = False):
        self.send_bytes(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8", code, cache=cache)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        path = urllib.parse.unquote(u.path)

        if path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as fh:
                return self.send_bytes(fh.read(), "text/html; charset=utf-8", cache=False)

        if path == "/api/items":
            return self.send_json([
                {k: v for k, v in it.items() if k != "body"} | {"body": it["body"]}
                for it in ITEMS
            ])

        m = re.match(r"^/api/hits/(.+)$", path)
        if m:
            it = BY_ID.get(m.group(1))
            if not it:
                return self.send_json({"error": "unknown item"}, 404)
            return self.send_json(page_hit_counts(it))

        m = re.match(r"^/api/page/([A-Z0-9]+)/(\d+)\.json$", path)
        if m:
            sym, pno = m.group(1), int(m.group(2))
            if sym not in PDFS:
                return self.send_json({"error": "unknown symbol"}, 404)
            doc = doc_for(sym)
            if not (1 <= pno <= doc.page_count):
                return self.send_json({"error": "page out of range",
                                       "pages": doc.page_count}, 404)
            tokens = [t for t in (q.get("t", [""])[0]).split("\n") if t]
            dpi = max(60, min(260, int(q.get("dpi", ["120"])[0])))
            qs = urllib.parse.urlencode({
                "t": "\n".join(tokens), "dpi": dpi,
            })
            url = f"/page/{sym}/{pno}.png?{qs}"
            try:
                _, hits = render(sym, pno, tokens, dpi)
            except Exception as exc:  # noqa: BLE001
                return self.send_json({"error": f"render failed: {exc}"}, 500)
            return self.send_json({
                "url": url, "hits": hits, "count": len(hits),
                "pages": doc.page_count, "width": doc[pno - 1].rect.width,
                "height": doc[pno - 1].rect.height, "dpi": dpi,
                "text": norm(doc[pno - 1].get_text())[:6000],
            })

        m = re.match(r"^/page/([A-Z0-9]+)/(\d+)\.png$", path)
        if m:
            sym, pno = m.group(1), int(m.group(2))
            if sym not in PDFS:
                return self.send_json({"error": "unknown symbol"}, 404)
            doc = doc_for(sym)
            if not (1 <= pno <= doc.page_count):
                return self.send_json({"error": "page out of range"}, 404)
            tokens = [t for t in (q.get("t", [""])[0]).split("\n") if t]
            dpi = max(60, min(260, int(q.get("dpi", ["120"])[0])))
            png, _ = render(sym, pno, tokens, dpi)
            return self.send_bytes(png, "image/png")

        return self.send_json({"error": "not found"}, 404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8777)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Golden review: http://{args.host}:{args.port}/  ({len(ITEMS)} tuning items)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
