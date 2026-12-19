"""R-020b (D-067): add the metadata.page index to existing v2_ collections.
Dry run by default; --apply creates it only where it is missing. No network."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("add_page_index", ROOT / "scripts" / "add_page_index.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class FakeClient:
    def __init__(self, cols):
        self.cols, self.created = cols, []

    def get_collections(self):
        return SimpleNamespace(collections=[SimpleNamespace(name=n) for n in self.cols])

    def get_collection(self, name):
        return SimpleNamespace(payload_schema=self.cols[name])

    def create_payload_index(self, collection_name, field_name, field_schema, **kw):
        self.created.append((collection_name, field_name))


COLS = {"v2_A Ltd": {}, "v2_B Ltd": {"metadata.page": "integer"}, "exp_hyb_C Ltd": {}, "D Ltd": {}}


def test_dry_run_lists_v2_collections_and_creates_nothing(capsys):
    m, client = _load(), FakeClient(dict(COLS))
    assert m.main([], client=client) == 0
    out = capsys.readouterr().out
    assert client.created == []
    assert "v2_A Ltd" in out and "missing" in out and "v2_B Ltd" in out
    assert "exp_hyb_C Ltd" not in out and "D Ltd |" not in out


def test_apply_creates_only_missing_v2_indexes():
    m, client = _load(), FakeClient(dict(COLS))
    assert m.main(["--apply"], client=client) == 0
    assert client.created == [("v2_A Ltd", "metadata.page")]
