"""Shared fixtures for the audit-523 regression tests.

The tables used here are the real task inputs of the audit workspace
(``D:/OperonSI Studio/OperonSI/workspace``): T51-microbiome-diversity and
T71-microbiome-phylo-network.  When that workspace is not mounted the tests
skip; nothing is synthesised in its place.
"""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

from src.core import Form
from src.core.encoding import LabelEncoder

WORKSPACE = Path("D:/OperonSI Studio/OperonSI/workspace")
T51 = WORKSPACE / "T51-microbiome-diversity" / "input"
T71 = WORKSPACE / "T71-microbiome-phylo-network" / "input"


def require_input(directory) -> Path:
    """Return ``directory`` or skip the test when the audit data is absent."""
    import pytest

    path = Path(directory)
    if not path.is_dir():
        pytest.skip(f"audit workspace not mounted: {path}")
    return path


def read_rows(path) -> list[dict[str, str]]:
    with open(Path(path), newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_matrix(path, id_column: str = "sample"):
    """Return ``(sample labels, feature labels, float64 matrix)``."""
    rows = read_rows(path)
    header = list(rows[0])
    features = [name for name in header if name != id_column]
    samples = [row[id_column] for row in rows]
    data = np.array(
        [[float(row[name]) for name in features] for row in rows], dtype=np.float64
    )
    return samples, features, data


def column_map(path, id_column: str, value_column: str) -> dict[str, str]:
    return {row[id_column]: row[value_column] for row in read_rows(path)}


def table_form(samples, features, data) -> Form:
    return Form(
        np.asarray(data, dtype=np.float64),
        ["sample", "taxon"],
        {
            "sample": {name: index for index, name in enumerate(samples)},
            "taxon": {name: index for index, name in enumerate(features)},
        },
        {"missing_code": np.nan},
    )


def meta_form(samples, values, feature: str = "group") -> Form:
    """Sample metadata as a single object column labelled ``feature``."""
    data = np.asarray(list(values), dtype=object).reshape(len(samples), 1)
    return Form(
        data,
        ["sample", "feature"],
        {
            "sample": {name: index for index, name in enumerate(samples)},
            "feature": {feature: 0},
        },
        {"missing_code": np.nan},
    )


class Ctx(dict):
    """Minimal step context: parameter bundle plus a metadata scratch pad."""

    def __init__(self, params):
        super().__init__()
        self.step_params = dict(params)
        self.metadata = {}


def run_step(step, params, inputs):
    """Run one step directly and return ``(output form, exported dict)``."""
    ctx = Ctx(params)
    step.run(ctx, list(inputs))
    output = ctx[params["output"]]
    return output, step.export(ctx)


def edge_rows(path):
    return [
        (row["node_a"], row["node_b"], float(row["weight"]))
        for row in read_rows(Path(path))
    ]


def edge_form(edges) -> Form:
    encoder_a, encoder_b = LabelEncoder(), LabelEncoder()
    codes_a = encoder_a.fit_transform([edge[0] for edge in edges])
    codes_b = encoder_b.fit_transform([edge[1] for edge in edges])
    values = np.column_stack(
        [
            np.asarray(codes_a, dtype=np.float64),
            np.asarray(codes_b, dtype=np.float64),
            [float(edge[2]) for edge in edges],
        ]
    )
    return Form(
        values,
        ["edge", "field"],
        {
            "edge": {str(index): index for index in range(len(edges))},
            "field": {"node_a": 0, "node_b": 1, "weight": 2},
        },
        {"encoders": {"field": {"node_a": encoder_a, "node_b": encoder_b}}},
    )


def tree_form(path) -> Form:
    rows = read_rows(Path(path))
    encoder = LabelEncoder()
    codes = encoder.fit_transform([row["parent"] for row in rows])
    values = np.column_stack(
        [
            np.asarray(codes, dtype=np.float64),
            [float(row["branch_length"]) for row in rows],
            [float(row["is_leaf"]) for row in rows],
        ]
    )
    return Form(
        values,
        ["node", "field"],
        {
            "node": {row["node"]: index for index, row in enumerate(rows)},
            "field": {"parent": 0, "branch_length": 1, "is_leaf": 2},
        },
        {"missing_code": np.nan, "encoders": {"field": {"parent": encoder}}},
    )


def tree_arrays(path):
    """Independent parent/length/children arrays of a ``tree_table.csv``."""
    rows = read_rows(Path(path))
    names = [row["node"] for row in rows]
    position = {name: index for index, name in enumerate(names)}
    parent = [-1] * len(rows)
    length = np.zeros(len(rows), dtype=np.float64)
    for index, row in enumerate(rows):
        if row["parent"]:
            parent[index] = position[row["parent"]]
        length[index] = float(row["branch_length"])
    children = [[] for _ in rows]
    for index, value in enumerate(parent):
        if value >= 0:
            children[value].append(index)
    return names, position, parent, length, children


def newick_tree_form(text: str, tmp_path) -> Form:
    """Build a tree Form from a Newick string via the repository reader."""
    from src.reader.readers.newick_reader import NewickReader

    path = Path(tmp_path) / "tree.nwk"
    path.write_text(text, encoding="utf-8")
    return NewickReader().read(
        path, ["node", "field"], {"node": "builtin", "field": "builtin"}
    )
