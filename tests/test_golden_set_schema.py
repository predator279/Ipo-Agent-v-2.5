"""R-002 schema validation for eval/golden_set.json.

The golden set is the ground truth for every later eval run, so the schema is
checked structurally (counts, split, page refs, traps, status) rather than by
reading the RHPs here. Values themselves are user-verified in Slice 2a.
"""

import json
from collections import Counter
from pathlib import Path

import pytest

GOLDEN_SET_PATH = Path(__file__).resolve().parents[1] / "eval" / "golden_set.json"

REQUIRED_KEYS = {
    "id",
    "ipo_name",
    "symbol",
    "collection",
    "split",
    "type",
    "question",
    "expected_answer",
    "page_ref",
    "status",
}

# The five golden-set IPOs and their NSE `symbol` (never htmSym).
IPO_SYMBOLS = {
    "BLS Polymers Limited": "BLSPOLY",
    "Bombay Coated and Special Steels Limited": "BCSSL",
    "Crystal Crop Protection Limited": "CRYSTALCP",
    "HGS India Limited": "HGSINDIALT",
    "Mahanadi Coalfields Limited": "MAHACOAL",
}

ALLOWED_SPLITS = {"tuning", "holdout"}
ALLOWED_TYPES = {"numeric", "qualitative", "unanswerable"}
ALLOWED_STATUSES = {"UNVERIFIED", "VERIFIED"}


@pytest.fixture(scope="module")
def items():
    assert GOLDEN_SET_PATH.exists(), f"missing {GOLDEN_SET_PATH}"
    data = json.loads(GOLDEN_SET_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, list), "golden set must be a JSON array"
    return data


def test_item_count_is_about_one_hundred(items):
    assert 95 <= len(items) <= 105, f"expected ~100 items, got {len(items)}"


def test_every_item_has_exactly_the_design_schema_keys(items):
    for item in items:
        assert set(item) == REQUIRED_KEYS, f"{item.get('id')}: keys {sorted(item)}"
        for key in REQUIRED_KEYS - {"page_ref"}:
            assert isinstance(item[key], str) and item[key].strip(), (
                f"{item.get('id')}: {key} must be a non-empty string"
            )
        # An answer may appear on several pages (e.g. promoters on the cover and
        # in the promoters section), so page_ref is always a non-empty list.
        assert isinstance(item["page_ref"], list) and item["page_ref"], (
            f"{item['id']}: page_ref must be a non-empty list of PDF pages"
        )
        for page in item["page_ref"]:
            assert isinstance(page, int) and not isinstance(page, bool), (
                f"{item['id']}: page_ref entries must be ints"
            )
            assert page >= 1, f"{item['id']}: page_ref is 1-based"


def test_ids_and_questions_are_unique(items):
    ids = [item["id"] for item in items]
    assert len(ids) == len(set(ids)), f"duplicate ids: {[i for i, n in Counter(ids).items() if n > 1]}"
    questions = [item["question"].strip().lower() for item in items]
    assert len(questions) == len(set(questions)), "duplicate question text"


def test_five_ipos_with_nse_symbols_and_expected_collections(items):
    by_ipo = Counter(item["ipo_name"] for item in items)
    assert set(by_ipo) == set(IPO_SYMBOLS), f"unexpected IPOs: {sorted(by_ipo)}"

    for item in items:
        ipo = item["ipo_name"]
        assert item["symbol"] == IPO_SYMBOLS[ipo], f"{item['id']}: wrong symbol"
        assert item["collection"] == f"exp_base_{ipo}", f"{item['id']}: wrong frozen collection"


def test_twenty_items_per_ipo_with_sixteen_tuning_and_four_holdout(items):
    per_ipo = Counter(item["ipo_name"] for item in items)
    for ipo, count in per_ipo.items():
        assert count == 20, f"{ipo}: expected 20 items, got {count}"

    splits = Counter(item["split"] for item in items)
    assert set(splits) <= ALLOWED_SPLITS, f"bad splits: {sorted(splits)}"
    assert splits["holdout"] == 20, f"expected 20 holdout items, got {splits['holdout']}"
    assert splits["tuning"] == len(items) - splits["holdout"]

    for ipo in per_ipo:
        ipo_splits = Counter(item["split"] for item in items if item["ipo_name"] == ipo)
        assert ipo_splits == Counter({"tuning": 16, "holdout": 4}), f"{ipo}: {ipo_splits}"


def test_types_are_known_and_every_ipo_has_an_unanswerable_trap(items):
    for item in items:
        assert item["type"] in ALLOWED_TYPES, f"{item['id']}: bad type {item['type']}"

    unanswerable = Counter(
        item["ipo_name"] for item in items if item["type"] == "unanswerable"
    )
    for ipo in IPO_SYMBOLS:
        assert unanswerable[ipo] >= 1, f"{ipo}: no unanswerable/trap item"


def test_unanswerable_items_state_the_rhp_does_not_disclose_the_value(items):
    for item in items:
        if item["type"] != "unanswerable":
            continue
        answer = item["expected_answer"].lower()
        assert "not disclosed" in answer or "not available" in answer, (
            f"{item['id']}: trap answer must say the RHP does not disclose it"
        )


def test_status_values_and_verified_gate(items):
    for item in items:
        assert item["status"] in ALLOWED_STATUSES, f"{item['id']}: bad status"
    # The first wave (ids -01..-10) was verified by the user against the RHPs and
    # is frozen: it must stay VERIFIED. Wave-2 items (-11..-20) are drafted
    # UNVERIFIED until the user checks them, and eval/run_eval.py refuses any
    # UNVERIFIED item in the active split.
    frozen = [item for item in items if int(item["id"].rsplit("-", 1)[1]) <= 10]
    assert len(frozen) == 50, f"expected 50 frozen wave-1 items, got {len(frozen)}"
    not_verified = [item["id"] for item in frozen if item["status"] != "VERIFIED"]
    assert not not_verified, f"frozen wave-1 items must stay VERIFIED: {not_verified}"
