"""Slice 1 (a) — R-001 acquisition isolation, allowlist, BAD_PAT and EXP_MODE guard.

Offline only: no network, no Qdrant. The 5-collection ingest is run separately.
"""

import os
import zipfile

import pytest

import chatbot_agent
import rhp_agent

MIN = rhp_agent.MIN_REAL_DOC_BYTES


def _pdf_bytes(size: int) -> bytes:
    """A fake but correctly sized PDF payload."""
    return b"%PDF-1.4\n" + b"0" * max(size - 9, 0)


def _make_zip(path: str, entries: dict) -> str:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path


# ── BAD_PAT blacklist ────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "filename",
    [
        "Acme Limited_GID.pdf",
        "Acme_Corrigendum_1.pdf",
        "Addendum_to_RHP.pdf",
        "Annexure_A.pdf",
        "Notice_of_extraordinary_general_meeting.pdf",
        "Errata_sheet.pdf",
    ],
)
def test_bad_pat_rejects_non_prospectus(filename):
    assert rhp_agent.BAD_PAT.search(filename), f"{filename} should be rejected"


@pytest.mark.parametrize("filename", ["RHP.pdf", "DRHP.pdf", "Acme_RHP.pdf"])
def test_bad_pat_accepts_prospectus_names(filename):
    assert not rhp_agent.BAD_PAT.search(filename)


# ── allowlist ────────────────────────────────────────────────────────────────
def test_allowlist_accepts_only_canonical_names():
    assert rhp_agent._doc_type("RHP.pdf") == "rhp"
    assert rhp_agent._doc_type("DRHP.PDF") == "drhp"


@pytest.mark.parametrize(
    "filename", ["RHP_BLSPOLY.pdf", "Acme_RHP.pdf", "prospectus.pdf", "RHP.pdf.tmp"]
)
def test_allowlist_rejects_non_canonical_names(filename):
    assert rhp_agent._doc_type(filename) is None


def test_canonical_doc_path():
    assert rhp_agent._canonical_doc_path("out") == os.path.join("out", "RHP.pdf")
    assert rhp_agent._canonical_doc_path("out", "drhp") == os.path.join("out", "DRHP.pdf")


# ── per-IPO folder isolation ─────────────────────────────────────────────────
def test_ipo_folder_is_symbol_scoped(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert rhp_agent._ipo_folder("BLSPOLY") == os.path.join("IPO_Documents", "RHP_BLSPOLY")
    assert rhp_agent._ipo_folder("BLS Polymers/../x") == os.path.join(
        "IPO_Documents", "RHP_BLS_Polymers_.._x"
    )


def test_promote_primary_normalises_to_canonical_name(tmp_path):
    src = tmp_path / "Acme_RHP_final.pdf"
    src.write_bytes(_pdf_bytes(MIN + 10))

    out = rhp_agent._promote_primary(str(src), str(tmp_path))

    assert os.path.basename(out) == "RHP.pdf"
    assert os.path.exists(out)
    assert os.path.getsize(out) == os.path.getsize(src)


def test_promote_primary_drhp_keeps_drhp_name(tmp_path):
    src = tmp_path / "Acme_DRHP.pdf"
    src.write_bytes(_pdf_bytes(MIN + 10))

    out = rhp_agent._promote_primary(str(src), str(tmp_path))

    assert os.path.basename(out) == "DRHP.pdf"


# ── zip extraction ───────────────────────────────────────────────────────────
def test_zip_extracts_canonical_rhp_and_skips_bad_pat(tmp_path):
    zip_path = _make_zip(
        str(tmp_path / "RHP_ACME.zip"),
        {
            "RHP_ACME.pdf": _pdf_bytes(MIN + 5000),
            "ACME_GID.pdf": _pdf_bytes(MIN + 5000),
            "ACME_Addendum.pdf": _pdf_bytes(MIN + 5000),
            "RHP_ACME_small.pdf": _pdf_bytes(1024),
        },
    )
    dest = tmp_path / "RHP_ACME"
    dest.mkdir()

    out = rhp_agent._extract_zip_pdfs(zip_path, str(dest))

    names = [os.path.basename(p["local_path"]) for p in out]
    assert names == ["RHP.pdf"]
    assert os.path.getsize(out[0]["local_path"]) >= MIN
    # The extracted folder only yields allowlisted PDF names.
    assert [f for f in os.listdir(dest) if f.lower().endswith(".pdf")] == ["RHP.pdf"]


def test_zip_with_only_junk_returns_nothing(tmp_path):
    zip_path = _make_zip(
        str(tmp_path / "RHP_ACME.zip"),
        {"ACME_GID.pdf": _pdf_bytes(MIN + 100), "ACME_Notice.pdf": _pdf_bytes(MIN + 100)},
    )
    dest = tmp_path / "RHP_ACME"
    dest.mkdir()

    assert rhp_agent._extract_zip_pdfs(zip_path, str(dest)) == []


# ── EXP_MODE / COLLECTION_PREFIX guard ───────────────────────────────────────
def test_exp_mode_rejects_non_exp_prefix(monkeypatch):
    monkeypatch.setattr(chatbot_agent, "EXP_MODE", True)
    monkeypatch.setattr(chatbot_agent, "COLLECTION_PREFIX", "v2_")

    with pytest.raises(ValueError, match="exp_"):
        chatbot_agent._collection_name("BLS Polymers")


def test_exp_mode_rejects_empty_prefix(monkeypatch):
    monkeypatch.setattr(chatbot_agent, "EXP_MODE", True)
    monkeypatch.setattr(chatbot_agent, "COLLECTION_PREFIX", "")

    with pytest.raises(ValueError):
        chatbot_agent._collection_name("BLS Polymers")


def test_exp_mode_prefixes_allowed_collection(monkeypatch):
    monkeypatch.setattr(chatbot_agent, "EXP_MODE", True)
    monkeypatch.setattr(chatbot_agent, "COLLECTION_PREFIX", "exp_base_")

    assert chatbot_agent._collection_name("BLS Polymers") == "exp_base_BLS Polymers"


def test_exp_mode_off_keeps_prod_naming(monkeypatch):
    monkeypatch.setattr(chatbot_agent, "EXP_MODE", False)
    monkeypatch.setattr(chatbot_agent, "COLLECTION_PREFIX", "")

    assert chatbot_agent._collection_name("BLS Polymers") == "BLS Polymers"


def test_guard_raises_before_any_qdrant_contact(monkeypatch):
    """_ipo_is_cached must fail on the prefix guard, not reach Qdrant."""
    monkeypatch.setattr(chatbot_agent, "EXP_MODE", True)
    monkeypatch.setattr(chatbot_agent, "COLLECTION_PREFIX", "prod_")
    # Force the Qdrant branch so an unguarded call would actually reach the network.
    monkeypatch.setattr(chatbot_agent, "USE_QDRANT", True)
    monkeypatch.setattr(chatbot_agent, "QDRANT_URL", "http://127.0.0.1:1")

    with pytest.raises(ValueError):
        chatbot_agent._ipo_is_cached("BLS Polymers")
