"""Audit regression tests: the ESM projection operator must not claim to be UMAP.

The registered operator ``esm_embedding_umap_projection`` computes a
normalised-Laplacian spectral embedding of a kNN graph.  It has no fuzzy-set
graph and no SGD layout, so the audit classified calling it "UMAP" as a
downgrade defect.  ``umap-learn`` is not installed in the runtime and is not a
declared dependency, so the fix is an honest rename: the operator documents
itself as ``esm_embedding_graph_embedding`` (alias), records
``is_umap: false`` in its output, and keeps the old ID only for saved routes.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from src.core.forms import Form
from src.task.step.steps.esm_embedding_umap_projection import (
    EsmEmbeddingUmapProjectionStep,
    knn_graph,
)

ROOT = Path(__file__).resolve().parents[1]
STEPS = ROOT / "library" / "seed" / "src" / "task" / "step" / "steps"
PARAMETERS = STEPS / "esm_embedding_umap_projection.EsmEmbeddingUmapProjectionStep.parameters.json"
EMBEDDINGS = Path(
    r"D:/OperonSI Studio/OperonSI/workspace/T68-esm-protein-language-model/data/emb11.npy"
)


class _Context(dict):
    def __init__(self, task_dir, params):
        super().__init__()
        self.task_dir = Path(task_dir)
        self.step_params = params


def _reference_spectral(matrix, neighbours, components):
    """Independent recomputation of the normalised-Laplacian projection."""
    n = matrix.shape[0]
    distances = np.linalg.norm(matrix[:, None, :] - matrix[None, :, :], axis=-1)
    np.fill_diagonal(distances, np.inf)
    nearest = np.argsort(distances, axis=1)[:, :neighbours]
    graph = np.zeros((n, n), dtype=float)
    for source, targets in enumerate(nearest):
        for target in targets:
            graph[source, int(target)] = 1.0
            graph[int(target), source] = 1.0
    degree = graph.sum(axis=1)
    inverse = np.zeros(n, dtype=float)
    positive = degree > 0
    inverse[positive] = 1.0 / np.sqrt(degree[positive])
    laplacian = np.eye(n) - inverse[:, None] * graph * inverse[None, :]
    values, vectors = np.linalg.eigh(laplacian)
    picked = np.argsort(values)[1 : components + 1]
    embedding = vectors[:, picked]
    for column in range(embedding.shape[1]):
        pivot = int(np.argmax(np.abs(embedding[:, column])))
        if embedding[pivot, column] < 0:
            embedding[:, column] = -embedding[:, column]
    return embedding


@pytest.fixture(scope="module")
def embeddings():
    assert EMBEDDINGS.is_file(), f"missing real ESM embeddings: {EMBEDDINGS}"
    matrix = np.load(EMBEDDINGS).astype(np.float64)
    assert matrix.shape == (11, 320)
    return matrix


def _form(matrix):
    sequences = [f"seq{index:02d}" for index in range(matrix.shape[0])]
    return Form(
        data=matrix,
        dims=["sequence", "embedding"],
        labels={
            "sequence": {label: index for index, label in enumerate(sequences)},
            "embedding": {f"e{index}": index for index in range(matrix.shape[1])},
        },
        info={},
    )


def _run(tmp_path, matrix, **overrides):
    params = {"n_neighbors": 3, "n_components": 2, "output": "projection"}
    params.update(overrides)
    step = EsmEmbeddingUmapProjectionStep()
    ctx = _Context(tmp_path, params)
    step.run(ctx, [_form(matrix)])
    return step, ctx["projection"]


def test_output_is_spectral_not_umap(tmp_path, embeddings):
    step, out = _run(tmp_path, embeddings)
    assert out.data.shape == (11, 2)
    assert out.dims == ["sequence", "component"]
    info = out.info
    assert info["is_umap"] is False
    assert info["algorithm"] == "spectral-graph-embedding"
    assert info["method"] == "normalised-laplacian-spectral"
    assert info["operator_alias"] == "esm_embedding_graph_embedding"
    assert info["legacy_operator_id"] == "esm_embedding_umap_projection"
    exported = step.export(None)
    assert exported["is_umap"] is False
    assert exported["algorithm"] == "spectral-graph-embedding"
    # No UMAP dependency is declared or imported anywhere in the module.
    assert all("umap" not in dependency.lower() for dependency in step.definition["dependencies"])
    source = (STEPS / "esm_embedding_umap_projection.py").read_text(encoding="utf-8")
    assert "import umap" not in source


def test_matches_independent_spectral_recomputation(tmp_path, embeddings):
    for neighbours in (2, 3, 5):
        _, out = _run(tmp_path, embeddings, n_neighbors=neighbours)
        expected = _reference_spectral(embeddings, neighbours, 2)
        np.testing.assert_allclose(out.data, expected.astype(np.float32), atol=1e-6, rtol=0)


def test_layout_is_deterministic_and_labelled(tmp_path, embeddings):
    _, first = _run(tmp_path, embeddings, n_components=3)
    _, second = _run(tmp_path, embeddings, n_components=3)
    assert first.data.shape == (11, 3)
    np.testing.assert_array_equal(first.data, second.data)
    expected_sequences = [f"seq{index:02d}" for index in range(11)]
    assert list(first.labels["sequence"]) == expected_sequences
    assert list(first.labels["component"]) == ["axis1", "axis2", "axis3"]


def test_documentation_and_schema_are_honest():
    definition = EsmEmbeddingUmapProjectionStep.definition
    assert "umap" not in definition["title"].lower()
    assert "not umap" in definition["description"].lower()
    schema = json.loads(PARAMETERS.read_text(encoding="utf-8"))
    assert "umap" not in json.dumps(schema).lower() or "not umap" in json.dumps(schema).lower()
    assert "min_dist" not in schema["properties"]
    assert schema["properties"]["n_neighbors"]["default"] == 8
    index = json.loads((ROOT / "library/seed/operator_index.json").read_text(encoding="utf-8"))
    entry, = (item for item in index if item["id"] == definition["id"])
    assert entry["description"] == definition["description"]
    assert "esm_embedding_graph_embedding" in entry["description"]
    assert not any(name.startswith("umap-learn") for name in definition["dependencies"])


def test_knn_graph_is_symmetric_without_self_loops():
    matrix = np.arange(24, dtype=float).reshape(6, 4)
    matrix[0, 0] = 0.0
    graph = knn_graph(matrix, 2)
    assert graph.shape == (6, 6)
    np.testing.assert_array_equal(graph, graph.T)
    assert np.all(np.diag(graph) == 0.0)
    assert set(np.unique(graph)) <= {0.0, 1.0}
