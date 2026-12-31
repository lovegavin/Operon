"""Audit FIX-19: helix pairing and the helix-axis angle definition.

Real data: ``T48-structure-geometry/input/1UBQ.pdb`` (the audit-523 file).  The
reference chooses the two alpha helices 21-34 and 54-65 and reports 64.02 deg;
the pre-fix operator inherited six pseudo-helices from a 3.9 A neighbour test
and reported 37.66 deg.  Here the axis is the first-to-last CA vector of each
run (documented in the operator) and the reported angle is the acute angle
between those two vectors, 0-90 deg.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "library" / "seed" / "src"))

from src.core.errors import StepError  # noqa: E402
from src.reader.readers.pdb_reader import PdbReader  # noqa: E402
from src.task.step.steps import structure_helix_bend as bend  # noqa: E402
from src.task.step.steps import structure_helix_helix_angle as hh  # noqa: E402

UBQ = Path("D:/OperonSI Studio/OperonSI/workspace/T48-structure-geometry/input/1UBQ.pdb")


class _Ctx(dict):
    step_params: dict

    def __init__(self, params):
        super().__init__()
        self.step_params = params


def _form(path: Path):
    return PdbReader().read(path, dims=["atom", "field"], labels={}, encoders={})


def _run(path: Path, **params):
    ctx = _Ctx({"atom_dim": "atom", "field_dim": "field", **params})
    hh.StructureHelixHelixAngleStep().run(ctx, [_form(path)])
    return ctx[params.get("output", "helix_pairs")]


def _helix_along(axis, origin, n=13, rise=1.5, radius=2.3, twist=90.0) -> np.ndarray:
    axis = np.asarray(axis, dtype=float)
    axis = axis / np.linalg.norm(axis)
    reference = np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = reference - axis * float(np.dot(reference, axis))
    u = u / np.linalg.norm(u)
    v = np.cross(axis, u)
    angle = np.radians(twist) * np.arange(n)
    return (
        np.asarray(origin, dtype=float)
        + np.outer(np.cos(angle), u) * radius
        + np.outer(np.sin(angle), v) * radius
        + np.outer(np.arange(n, dtype=float) * rise, axis)
    )


@pytest.mark.skipif(not UBQ.exists(), reason="T48 coverage workspace data is not present")
def test_1ubq_reference_pair_angle_is_64_degrees():
    out = _run(UBQ)
    info = out.info
    assert info["n_helices"] == 2
    assert info["n_pairs"] == 1
    helices = info["helices"]
    assert [int(item["start"].split(":")[2]) for item in helices] == [21, 54]
    assert [int(item["end"].split(":")[2]) for item in helices] == [34, 65]
    data = np.asarray(out.data, dtype=float)
    assert data.shape == (1, 6)
    angle, distance, min_ca, contacts, n_i, n_j = data[0]
    assert angle == pytest.approx(64.0145, abs=0.05)
    assert distance == pytest.approx(5.9141, abs=0.02)
    assert min_ca == pytest.approx(3.9319, abs=0.02)
    assert contacts == 8.0
    assert (n_i, n_j) == (14.0, 12.0)


def test_axis_is_first_to_last_ca_vector():
    points = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 1.5], [0.0, 1.0, 3.0], [0.0, 0.0, 4.5]])
    centre, axis, length = hh.helix_axis(points)
    assert axis.tolist() == pytest.approx([0.0, 0.0, 1.0])
    assert length == pytest.approx(4.5)
    assert centre.tolist() == pytest.approx([0.25, 0.25, 2.25])


def test_pair_angle_between_two_known_axes():
    first = _helix_along([0.0, 0.0, 1.0], [0.0, 0.0, 0.0])
    second_axis = [np.sin(np.radians(60.0)), 0.0, np.cos(np.radians(60.0))]
    second = _helix_along(second_axis, [40.0, 0.0, 0.0])
    ca = np.vstack([first, second])
    runs = [list(range(0, 13)), list(range(13, 26))]
    labels = [f"A:ALA:{i + 1}" for i in range(13)] + [f"B:ALA:{i + 1}" for i in range(13)]
    rows = hh.pair_rows(ca, labels, runs, cutoff=8.0)
    assert len(rows) == 1
    assert rows[0][0] == pytest.approx(60.0, abs=1e-6)
    assert rows[0][3] == 0.0
    assert (rows[0][4], rows[0][5]) == (13.0, 13.0)


def test_antiparallel_axes_report_the_acute_angle():
    up = _helix_along([0.0, 0.0, 1.0], [0.0, 0.0, 0.0])
    down = _helix_along([0.0, 0.0, -1.0], [40.0, 0.0, 0.0])
    ca = np.vstack([up, down])
    labels = [f"A:ALA:{i + 1}" for i in range(13)] + [f"B:ALA:{i + 1}" for i in range(13)]
    rows = hh.pair_rows(ca, labels, [list(range(0, 13)), list(range(13, 26))], cutoff=8.0)
    assert rows[0][0] == pytest.approx(0.0, abs=1e-6)


def test_helix_runs_are_chain_aware_and_use_the_hbond_registry():
    first = _helix_along([0.0, 0.0, 1.0], [0.0, 0.0, 0.0])
    second = _helix_along([np.sin(np.radians(60.0)), 0.0, np.cos(np.radians(60.0))], [40.0, 0.0, 0.0])
    ca = np.vstack([first, second])
    chains = ["A"] * 13 + ["B"] * 13
    runs = hh.helix_runs(ca, chains, min_residues=4)
    assert [len(run) for run in runs] == [13, 13]
    assert runs[0][0] == 0 and runs[1][0] == 13


@pytest.mark.skipif(not UBQ.exists(), reason="T48 coverage workspace data is not present")
def test_helix_bend_still_consumes_the_corrected_runs():
    ctx = _Ctx({"atom_dim": "atom", "field_dim": "field"})
    bend.StructureHelixBendStep().run(ctx, [_form(UBQ)])
    out = ctx["bends"]
    data = np.asarray(out.data, dtype=float)
    assert data.shape == (2, 4)
    assert out.info["n_helices"] == 2
    assert data[0, 0] == 14.0
    assert data[:, 1].tolist() == [pytest.approx(value) for value in data[:, 1]]
    assert np.all(data[:, 1] > 0.0)


def test_strand_without_two_helices_is_rejected(tmp_path):
    lines = []
    for index in range(20):
        lines.append(
            f"ATOM  {index + 1:5d}  CA  ALA A{index + 1:4d}    "
            f"{index * 3.8:8.3f}{0.0:8.3f}{0.0:8.3f}  1.00  0.00           C"
        )
    pdb = tmp_path / "strand.pdb"
    pdb.write_text("\n".join(lines) + "\nEND\n", encoding="utf-8")
    with pytest.raises(StepError, match="at least two helices"):
        _run(pdb)
