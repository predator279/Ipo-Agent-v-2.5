"""Slice 7b-1 (R-005, D-005, D-008): code for the blue-green `v2_` cutover.

No Qdrant, Supabase or LLM contact: fakes only.
"""

import ast
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RETRIEVAL_PATH = ROOT / "api" / "retrieval.py"
FUNCTION_APP_PATH = ROOT / "api" / "function_app.py"
REINDEX_PATH = ROOT / "scripts" / "reindex_v2.py"
NIGHTLY_PATH = ROOT / "scripts" / "nightly_precache.py"
API_REQS = ROOT / "api" / "requirements.txt"


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def retrieval():
    return _load(RETRIEVAL_PATH, "api_retrieval_v2")


@pytest.fixture(scope="module")
def reindex():
    assert REINDEX_PATH.exists(), "Slice 7b-1 must add scripts/reindex_v2.py"
    return _load(REINDEX_PATH, "reindex_v2")


# ── the API honours COLLECTION_PREFIX (the cutover switch) ───────────────────

def test_api_collection_name_unprefixed_by_default(retrieval, monkeypatch):
    monkeypatch.delenv("COLLECTION_PREFIX", raising=False)
    assert retrieval.collection_name("BLS Polymers Limited") == "BLS Polymers Limited"


def test_api_collection_name_reads_prefix_at_call_time(retrieval, monkeypatch):
    monkeypatch.setenv("COLLECTION_PREFIX", "v2_")
    assert retrieval.collection_name("A/B:C Ltd.") == "v2_ABC Ltd"
    monkeypatch.setenv("COLLECTION_PREFIX", "")
    assert retrieval.collection_name("A/B:C Ltd.") == "ABC Ltd"


def test_api_explicit_collection_wins_over_prefix(retrieval, monkeypatch):
    # eval passes frozen exp_* collections; the prefix must never rewrite them
    monkeypatch.setenv("COLLECTION_PREFIX", "v2_")
    assert retrieval.collection_name("X", "exp_hyb_X") == "exp_hyb_X"


# ── scripts/reindex_v2.py ─────────────────────────────────────────────────────

def test_reindex_targets_v2_safe_name(reindex):
    assert reindex.PREFIX == "v2_"
    assert reindex.target_collection("A/B:C Ltd.") == "v2_ABC Ltd"


def test_reindex_env_is_v2_hybrid_and_not_exp_mode(reindex):
    env = {"COLLECTION_PREFIX": "exp_hyb_", "EXP_MODE": "true", "INDEX_MODE": "dense"}
    reindex.configure_env(env)
    assert env["COLLECTION_PREFIX"] == "v2_"
    assert env["INDEX_MODE"] == "hybrid"
    assert env["EXP_MODE"] == "false"
    assert env["USE_QDRANT"] == "true"
    assert env["STRICT_QDRANT"] == "true"


def test_reindex_plan_skips_filled_and_indexes_missing_or_empty(reindex):
    rows = [{"ipo_name": "Alpha Ltd", "symbol": "ALPHA", "status": "Past"},
            {"ipo_name": "Beta Ltd", "symbol": "BETA", "status": "Current"},
            {"ipo_name": "Gamma Ltd", "symbol": "GAMMA", "status": "Upcoming"}]
    counts = {"v2_Alpha Ltd": 1200, "v2_Beta Ltd": 0}
    plan = reindex.build_plan(rows, counts.get)
    assert [(p["ipo_name"], p["collection"], p["action"]) for p in plan] == [
        ("Alpha Ltd", "v2_Alpha Ltd", "skip"),
        ("Beta Ltd", "v2_Beta Ltd", "index"),
        ("Gamma Ltd", "v2_Gamma Ltd", "index"),
    ]
    assert plan[0]["points"] == 1200


def test_reindex_plan_only_filter(reindex):
    rows = [{"ipo_name": "Alpha Ltd", "symbol": "ALPHA", "status": "Past"},
            {"ipo_name": "Beta Ltd", "symbol": "BETA", "status": "Past"}]
    plan = reindex.build_plan(rows, lambda c: None, only={"BETA"})
    assert [p["ipo_name"] for p in plan] == ["Beta Ltd"]


def test_reindex_dry_run_by_default_indexes_nothing(reindex):
    rows = [{"ipo_name": "Alpha Ltd", "symbol": "ALPHA", "status": "Past"}]
    calls = []
    result = reindex.run(rows, count=lambda c: None, indexer=lambda *a, **k: calls.append(a), apply=False)
    assert calls == []
    assert result["indexed"] == [] and result["planned"] == ["Alpha Ltd"]


def test_reindex_apply_indexes_then_verifies_points(reindex):
    rows = [{"ipo_name": "Alpha Ltd", "symbol": "ALPHA", "status": "Past"},
            {"ipo_name": "Beta Ltd", "symbol": "BETA", "status": "Past"}]
    counts = {}

    def indexer(ipo_name, symbol=""):
        counts[reindex.target_collection(ipo_name)] = 0 if ipo_name == "Beta Ltd" else 900
        return object()

    result = reindex.run(rows, count=counts.get, indexer=indexer, apply=True)
    assert result["indexed"] == ["Alpha Ltd", "Beta Ltd"]
    assert result["verified"] == {"v2_Alpha Ltd": 900}
    assert result["failed"] == {"v2_Beta Ltd": "0 points after indexing"}


def test_reindex_records_indexer_errors_and_continues(reindex):
    rows = [{"ipo_name": "Alpha Ltd", "symbol": "ALPHA", "status": "Past"},
            {"ipo_name": "Beta Ltd", "symbol": "BETA", "status": "Past"}]
    counts = {}

    def indexer(ipo_name, symbol=""):
        if ipo_name == "Alpha Ltd":
            raise RuntimeError("no RHP found")
        counts["v2_Beta Ltd"] = 10

    result = reindex.run(rows, count=counts.get, indexer=indexer, apply=True)
    assert "no RHP found" in result["failed"]["v2_Alpha Ltd"]
    assert result["verified"] == {"v2_Beta Ltd": 10}


def test_reindex_never_deletes_or_touches_the_registry():
    tree = ast.parse(REINDEX_PATH.read_text(encoding="utf-8"))
    called = {
        node.func.attr for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and ast.unparse(node.func.value) != "sys.path"  # sys.path.insert is not a DB write
    }
    for forbidden in ("delete_collection", "delete", "recreate_collection",
                      "upsert", "update", "insert"):
        assert forbidden not in called, f"reindex_v2.py must not call .{forbidden}()"


def test_reindex_import_has_no_side_effects():
    code = ("import importlib.util, sys; "
            f"s = importlib.util.spec_from_file_location('r', r'{REINDEX_PATH}'); "
            "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
            "print('chatbot_agent' in sys.modules, 'supabase' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=ROOT, check=True).stdout.split()
    assert out == ["False", "False"]


# ── nightly eviction also removes v2_ collections ────────────────────────────

def test_eviction_candidates_include_v2_and_legacy():
    import chatbot_agent
    names = chatbot_agent.collection_candidates("A/B Ltd.", registry_col="old col")
    assert names[0] == "old col"
    assert "AB Ltd" in names and "v2_AB Ltd" in names
    assert len(names) == len(set(names))


def test_nightly_eviction_uses_collection_candidates():
    src = NIGHTLY_PATH.read_text(encoding="utf-8")
    assert "collection_candidates(" in src


# ── deploy checklist: pinned API deps, /health route ─────────────────────────

def test_api_requirements_are_pinned():
    lines = [l.split("#")[0].strip() for l in API_REQS.read_text(encoding="utf-8").splitlines()]
    reqs = [l for l in lines if l]
    unpinned = [r for r in reqs if "==" not in r and r != "azure-functions"]
    assert unpinned == [], f"unpinned API requirements: {unpinned}"


def _routes():
    tree = ast.parse(FUNCTION_APP_PATH.read_text(encoding="utf-8"))
    return {
        kw.value.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "route"
        for kw in node.keywords if kw.arg == "route"
    }


def test_function_app_has_health_route():
    assert "health" in _routes()


def test_health_body_reports_flags_without_secrets(retrieval, monkeypatch):
    monkeypatch.setenv("COLLECTION_PREFIX", "v2_")
    monkeypatch.setenv("RETRIEVAL_MODE", "hybrid")
    monkeypatch.setenv("GEMINI_API_KEY", "secret-value")
    body = retrieval.health_info()
    assert body["status"] == "ok"
    assert body["collection_prefix"] == "v2_"
    assert body["retrieval_mode"] == "hybrid"
    assert body["reranker"] is True
    assert "secret-value" not in repr(body)


# ── chat model policy (D-053): 3.1-flash-lite primary, 3.5-flash-lite fallback ─

class _FakeChat:
    made = []

    def __init__(self, model=None, **kw):
        self.model, self.kw = model, kw
        _FakeChat.made.append(model)

    def with_fallbacks(self, fallbacks):
        return ("with_fallbacks", self.model, [f.model for f in fallbacks])


def test_chat_api_uses_31_then_35_and_never_groq(retrieval, monkeypatch):
    import langchain_google_genai
    monkeypatch.setattr(langchain_google_genai, "ChatGoogleGenerativeAI", _FakeChat)
    monkeypatch.setenv("GROQ_API_KEY", "set-but-unused")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    _FakeChat.made.clear()
    llm = retrieval._get_llm()
    assert llm == ("with_fallbacks", "gemini-3.1-flash-lite", ["gemini-3.5-flash-lite"])
    assert "gemini-2.0-flash" not in _FakeChat.made


def test_chat_api_needs_a_gemini_key(retrieval, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(ValueError):
        retrieval._get_llm()


# ── manual nightly run indexes into v2_ hybrid (Slice 7b-3) ───────────────────

def test_nightly_defaults_to_v2_hybrid_before_importing_the_indexer():
    tree = ast.parse(NIGHTLY_PATH.read_text(encoding="utf-8"))
    defaults, import_line = {}, None
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            if ast.unparse(call.func) == "os.environ.setdefault":
                key, value = (a.value for a in call.args)
                defaults[key] = (value, node.lineno)
        if isinstance(node, ast.ImportFrom) and node.module == "chatbot_agent" and import_line is None:
            import_line = node.lineno
    assert defaults.get("COLLECTION_PREFIX", (None,))[0] == "v2_"
    assert defaults.get("INDEX_MODE", (None,))[0] == "hybrid"
    assert import_line is not None
    assert all(line < import_line for _, line in defaults.values()), \
        "the defaults must be set before chatbot_agent is imported (it reads the prefix at import)"
