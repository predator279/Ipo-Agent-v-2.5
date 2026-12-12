# Golden set review viewer (Slice 7-pre follow-up)

Reads `eval/golden_set.json` (tuning items) and `docs/audit/golden_audit.md`, then shows
each item with its real PDF page clipped from the RHP. The answer's number/name is
highlighted on the page, so a page ref can be checked by eye in one click.

## Run

```bash
python spikes/golden_review/server.py --port 8777
```

Open <http://127.0.0.1:8777/>.

## What you see

- **Left:** the PDF page as printed (PyMuPDF render, no OCR), with the expected value
  highlighted in yellow. Values split over two table lines are found too.
- **Right:** question, expected answer, the values being searched, the ref-page chips,
  the quoted audit line for the current page, and the full audit text for the item.

## Controls

| Key | Action |
|---|---|
| `N` / `P` | next / previous item |
| `←` / `→` | previous / next ref page |
| `1`–`9` | jump to that ref page |
| `H` | next match on the page |
| `+` / `−` / `0` | zoom in / out / fit |
| `F` | show only FIX items |

Chips:
- a number badge = how many times the expected value appears on that page
- struck (red) = ref the audit says to remove
- `+nnn` (green) = ref the audit says to add; click it to open that page
- `•` = the audit quotes this page

The app opens each item on the ref page the audit quotes, else the page with the most
matches. `⚠ No ref page carries the expected number` means the expected answer is not
printed on any ref page.

## Notes

- Page numbers are physical PDF pages from 1 (D-026); the printed page number differs,
  it shows at the bottom of the page.
- Page images are cached in `%TEMP%/golden_review_png`. Delete that folder to re-render.
- Read only: the app never writes to the golden set or the audit.
