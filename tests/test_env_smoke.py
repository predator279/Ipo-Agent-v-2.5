"""Slice 0 - environment smoke test.

Proves the .venv behind this project can import every library the later
slices depend on, and that qdrant-client exposes the sparse-vector and RRF
fusion API that RETRIEVAL_MODE=hybrid needs (D-005).

Run: .venv\\Scripts\\python -m pytest tests/test_env_smoke.py -v
"""

import importlib

import pytest


# Libraries needed by Slices 4, 5 and the eval harness.
REQUIRED_PACKAGES = [
    "qdrant_client",
    "fastembed",
    "flashrank",
    "pytest",
]


@pytest.mark.parametrize("module_name", REQUIRED_PACKAGES)
def test_required_package_imports(module_name):
    """Each required package must be importable from the active interpreter."""
    module = importlib.import_module(module_name)
    assert module is not None


def test_qdrant_client_sparse_api_available():
    """qdrant-client must expose sparse vectors + RRF fusion (D-005)."""
    from qdrant_client import models

    for name in ("SparseVector", "SparseVectorParams", "SparseIndexParams", "Fusion"):
        assert hasattr(models, name), f"qdrant_client.models has no {name}"

    # Modifier.IDF is required for the Qdrant/bm25 sparse index.
    assert hasattr(models, "Modifier")
    assert hasattr(models.Modifier, "IDF")
    assert hasattr(models.Fusion, "RRF")


def test_qdrant_client_constructible_offline():
    """A local in-memory client must work without touching Qdrant Cloud."""
    from qdrant_client import QdrantClient

    client = QdrantClient(location=":memory:")
    assert client.get_collections().collections == []
