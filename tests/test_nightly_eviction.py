"""D-066: nightly eviction also removes an evicted past IPO's local files
(RHP folder, parsed-chunks pkl, local profile JSON), except for the 5 golden-set
IPOs. Cloud eviction is unchanged. No network, no real project files: every
path lives under pytest's tmp_path.
"""

import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NIGHTLY_PATH = ROOT / "scripts" / "nightly_precache.py"


@pytest.fixture
def nightly(monkeypatch, tmp_path):
    fakes = {
        "supabase_client": {"get_supabase": None, "register_ipo_cached": None, "save_profile": None},
        "chatbot_agent": {"process_and_store_document": None, "collection_candidates": lambda *a, **k: []},
        "rhp_agent": {"analyze_rhp": None},
        "ipo_fetcher": {"fetch_all_ipo_data_separated": None},
    }
    for name, attrs in fakes.items():
        mod = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(mod, k, v)
        monkeypatch.setitem(sys.modules, name, mod)
    import toml
    monkeypatch.setattr(toml, "load", lambda f: {})
    monkeypatch.setenv("COLLECTION_PREFIX", "v2_")
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.delenv("QDRANT_API_KEY", raising=False)
    spec = importlib.util.spec_from_file_location("nightly_d066", NIGHTLY_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "PROJECT_ROOT", tmp_path)

    (tmp_path / "eval").mkdir()
    (tmp_path / "eval" / "golden_set.json").write_text(json.dumps([
        {"ipo_name": "Crystal Crop Protection Limited", "symbol": "CRYSTALCP"},
        {"ipo_name": "Mahanadi Coalfields Limited", "symbol": "MAHACOAL"},
    ]), encoding="utf-8")
    return module, tmp_path


def _make_local(root, name, symbol):
    """The three local items an indexed and extracted IPO leaves behind."""
    rhp = root / "IPO_Documents" / f"RHP_{symbol}"
    rhp.mkdir(parents=True)
    (rhp / "RHP.pdf").write_bytes(b"%PDF")
    pkl = root / "parsed_chunks_cache_v2" / f"{name}.pkl"
    pkl.parent.mkdir(exist_ok=True)
    pkl.write_bytes(b"x")
    safe = "".join(c if c.isalnum() or c in "_-" else "_" for c in name)
    prof = root / "ipo_analysis_cache" / f"{safe}_profile.json"
    prof.parent.mkdir(exist_ok=True)
    prof.write_text("{}", encoding="utf-8")
    return [rhp, pkl, prof]


# ── remove_local_files ───────────────────────────────────────────────────────

def test_removes_all_three_local_items(nightly):
    module, root = nightly
    items = _make_local(root, "Anjali Labtech Limited", "ANJALILAB")
    module.remove_local_files("Anjali Labtech Limited", "ANJALILAB")
    assert not any(p.exists() for p in items)


def test_golden_symbol_keeps_local_files(nightly):
    module, root = nightly
    items = _make_local(root, "Crystal Crop Protection Limited", "CRYSTALCP")
    module.remove_local_files("Crystal Crop Protection Limited", "CRYSTALCP")
    assert all(p.exists() for p in items)


def test_golden_name_without_symbol_keeps_local_files(nightly):
    module, root = nightly
    items = _make_local(root, "Mahanadi Coalfields Limited", "MAHACOAL")
    module.remove_local_files("Mahanadi Coalfields Limited", "")
    assert all(p.exists() for p in items)


def test_missing_files_are_not_an_error(nightly):
    module, _ = nightly
    module.remove_local_files("Never Indexed Limited", "NEVER")   # nothing on disk


def test_no_symbol_still_removes_pkl_and_profile(nightly):
    module, root = nightly
    rhp, pkl, prof = _make_local(root, "Harit Industries Limited", "HARIT")
    module.remove_local_files("Harit Industries Limited", "")
    assert rhp.exists()                                          # folder is named by symbol
    assert not pkl.exists() and not prof.exists()


# ── evict_old_ipos ───────────────────────────────────────────────────────────

class _Q:
    def __init__(self, sb, table):
        self.sb, self.table, self.op = sb, table, "select"

    def select(self, *a):
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, col, val):
        self.val = val
        return self

    def execute(self):
        if self.op == "delete":
            self.sb.deleted.append((self.table, self.val))
            return types.SimpleNamespace(data=[])
        return types.SimpleNamespace(data=self.sb.registry)


class _SB:
    def __init__(self, registry):
        self.registry, self.deleted = registry, []

    def table(self, name):
        return _Q(self, name)


def test_eviction_removes_local_files_of_evicted_only(nightly):
    module, root = nightly
    reg = [{"ipo_name": f"Past {i} Limited", "symbol": f"P{i}", "status": "Past",
            "protected": False, "updated_at": f"2026-12-{i + 1:02d}"} for i in range(11)]
    reg.append({"ipo_name": "Crystal Crop Protection Limited", "symbol": "CRYSTALCP", "status": "Past",
                "protected": False, "updated_at": "2026-11-01"})          # oldest: evicted, golden
    reg.append({"ipo_name": "Current One Limited", "symbol": "CUR", "status": "Current",
                "protected": False, "updated_at": "2026-01-01"})
    local = {r["ipo_name"]: _make_local(root, r["ipo_name"], r["symbol"]) for r in reg}
    sb = _SB(reg)

    module.evict_old_ipos(sb, limit=10)

    evicted = {v for t, v in sb.deleted if t == "ipo_cache_registry"}
    assert evicted == {"Crystal Crop Protection Limited", "Past 0 Limited"}     # 12 past, keep 10
    assert not any(p.exists() for p in local["Past 0 Limited"])
    assert all(p.exists() for p in local["Crystal Crop Protection Limited"])   # golden: cloud gone, local kept
    for name in [f"Past {i} Limited" for i in range(1, 11)] + ["Current One Limited"]:
        assert all(p.exists() for p in local[name])
