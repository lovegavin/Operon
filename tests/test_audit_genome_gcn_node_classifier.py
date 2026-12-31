import csv
import os
from pathlib import Path

import numpy as np
import pytest

from src.core import Form
from src.task.step.steps.gcn_node_classifier import GcnNodeClassifierStep


WORKSPACE = Path(os.environ.get("OPERONSI_WORKSPACE", r"D:/OperonSI Studio/OperonSI/workspace"))
NODES = WORKSPACE / "T47-ml-anomaly-attribution/input/derived/wine_gcn_nodes.csv"
EDGES = WORKSPACE / "T47-ml-anomaly-attribution/input/derived/wine_gcn_edges.csv"


class Ctx(dict):
    @property
    def step_params(self):
        return self


def _load():
    if not NODES.exists() or not EDGES.exists():
        pytest.skip(f"T47 real graph data not found at {NODES} / {EDGES}")
    with NODES.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader)[1:]
        rows = [[float(value) for value in row[1:]] for row in reader]
    nodes = np.asarray(rows, dtype=float)
    with EDGES.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        next(reader)
        edges = np.asarray([[int(row[0]), int(row[1])] for row in reader], dtype=int)
    return header, nodes, edges


def _node_form(header, nodes):
    return Form(
        data=nodes,
        dims=["node", "feature"],
        labels={
            "node": {f"wine{index + 1:03d}": index for index in range(nodes.shape[0])},
            "feature": {name: index for index, name in enumerate(header)},
        },
    )


def _edge_form(edges):
    return Form(
        data=edges.astype(float),
        dims=["edge", "endpoint"],
        labels={
            "edge": {str(i): i for i in range(edges.shape[0])},
            "endpoint": {"src": 0, "dst": 1},
        },
    )


def _run(header, nodes, edges, **overrides):
    params = dict(
        output="gcn",
        row_dim="node",
        field_dim="feature",
        label_column="label",
        hidden=8,
        epochs=300,
        learning_rate=0.05,
        seed=0,
    )
    params.update(overrides)
    ctx = Ctx(**params)
    GcnNodeClassifierStep().run(ctx, [_node_form(header, nodes), _edge_form(edges)])
    return ctx["gcn"]


def _knn_accuracy(features, labels, k=5):
    z = (features - features.mean(axis=0)) / np.where(features.std(axis=0) == 0, 1.0, features.std(axis=0))
    distances = np.linalg.norm(z[:, None, :] - z[None, :, :], axis=-1)
    np.fill_diagonal(distances, np.inf)
    correct = 0
    for node in range(z.shape[0]):
        nearest = np.argsort(distances[node])[:k]
        values, counts = np.unique(labels[nearest], return_counts=True)
        correct += int(values[int(np.argmax(counts))] == labels[node])
    return correct / z.shape[0]


def test_gcn_fits_t47_training_graph():
    header, nodes, edges = _load()
    out = _run(header, nodes, edges)
    accuracy = float(out.data[0, 0])
    assert accuracy >= 0.9, f"train accuracy {accuracy} below the 0.9 contract"
    assert int(out.data[0, 4]) == 3
    assert int(out.data[0, 2]) == nodes.shape[0]
    assert int(out.data[0, 3]) == edges.shape[0]
    assert out.info["feature_preprocessing"] == "zscore"
    labels = nodes[:, -1].astype(int)
    baseline = _knn_accuracy(nodes[:, :-1], labels)
    assert baseline >= 0.9
    assert accuracy >= baseline - 0.02, f"GCN {accuracy} far below kNN baseline {baseline}"


def test_label_column_need_not_be_last():
    header, nodes, edges = _load()
    label_index = header.index("label")
    order = [label_index] + [i for i in range(len(header)) if i != label_index]
    permuted = nodes[:, order]
    permuted_header = [header[i] for i in order]
    out = _run(permuted_header, permuted, edges)
    assert float(out.data[0, 0]) >= 0.9
    assert int(out.data[0, 4]) == 3


def test_non_contiguous_labels_are_remapped():
    header, nodes, edges = _load()
    shifted = nodes.copy()
    mapping = {0: 7, 1: 9, 2: 11}
    shifted[:, -1] = [mapping[int(value)] for value in nodes[:, -1]]
    out = _run(header, shifted, edges)
    assert float(out.data[0, 0]) >= 0.9
    assert int(out.data[0, 4]) == 3
    assert out.info["classes"] == [7, 9, 11]
