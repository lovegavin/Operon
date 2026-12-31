"""Audit FIX-19: helix detection must use the alpha-helix H-bond registry.

Real data: ``T48-structure-geometry/input/1UBQ.pdb`` from the coverage
workspace (the same file audit-523 measured).  Synthetic ideal helices are used
only for the criterion unit tests, so the measured numbers are not fitted.

The old implementation called any two consecutive ~3.9 A CA steps a helix; that
test is true for every trans peptide bond, so 1UBQ produced six pseudo-helices
(four with negative rise).  The operator now seeds a run on four consecutive
~3.8 A steps *and* CA(i)->CA(i+4) ~6.2 A (the C=O(i)...H-N(i+4) registry).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "library" / "seed" / "src"))

from src.reader.readers.pdb_reader import PdbReader  # noqa: E402
from src.task.step.steps import structure_helix_geometry as geom  # noqa: E402

UBQ = Path("D:/OperonSI Studio/OperonSI/workspace/T48-structure-geometry/input/1UBQ.pdb")


class _Ctx(dict):
    step_params: dict

    def __init__(self, params):
        super().__init__()
        self.step_params = params


def _form(path: Path):
    return PdbReader().read(path, dims=["atom", "field"], labels={}, encoders={})


def _ideal_helix(n: int = 20, rise: float = 1.5, radius: float = 2.3, twist: float = 100.0) -> np.ndarray:
    angle = np.radians(twist) * np.arange(n)
    return np.column_stack([radius * np.cos(angle), radius * np.sin(angle), rise * np.arange(n)])


def _run_geometry(path: Path, **params):
    ctx = _Ctx({"atom_dim": "atom", "field_dim": "field", **params})
    geom.StructureHelixGeometryStep().run(ctx, [_form(path)])
    return ctx[params.get("output", "helices")]


@pytest.mark.skipif(not UBQ.exists(), reason="T48 coverage workspace data is not present")
def test_1ubq_has_exactly_the_two_reference_helices():
    out = _run_geometry(UBQ)
    info = out.info
    assert info["n_helices"] == 2
    assert info["n_residues"] == 76
    assert info["residues_in_helices"] == 26
    helices = info["helices"]
    starts = [int(item["start"].split(":")[2]) for item in helices]
    ends = [int(item["end"].split(":")[2]) for item in helices]
    assert starts == [21, 54]
    assert ends == [34, 65]


@pytest.mark.skipif(not UBQ.exists(), reason="T48 coverage workspace data is not present")
def test_1ubq_geometry_is_physical():
    out = _run_geometry(UBQ)
    data = np.asarray(out.data, dtype=float)
    assert data.shape == (2, 5)
    rise = data[:, 1]
    twist = data[:, 3]
    radius = data[:, 2]
    residues = data[:, 0]
    assert np.all(rise > 0.0), f"negative rise after the fix: {rise.tolist()}"
    assert np.all((rise > 0.8) & (rise < 2.2)), rise.tolist()
    assert np.all((twist > 40.0) & (twist < 140.0)), twist.tolist()
    assert np.all((radius > 1.0) & (radius < 4.0)), radius.tolist()
    assert residues.tolist() == [14.0, 12.0]


def test_ideal_alpha_helix_is_detected_as_one_run():
    runs = geom.helix_runs(_ideal_helix(20), min_length=4)
    assert runs == [(0, 20)]


def test_ideal_alpha_helix_metrics_are_recovered():
    # An ideal 100 deg / 1.5 A helix; the SVD axis of a discretely sampled
    # helical trace tilts slightly, so the analytic values are recovered to 1%.
    helix = geom.helix_geometry(_ideal_helix(40))
    assert helix["rise"] == pytest.approx(1.5, rel=0.01)
    assert helix["twist_deg"] == pytest.approx(100.0, rel=0.01)
    assert helix["radius"] == pytest.approx(2.3, rel=0.01)
    assert helix["residues_per_turn"] == pytest.approx(3.6, rel=0.01)


def test_extended_strand_is_not_a_helix():
    strand = np.column_stack([np.arange(20, dtype=float) * 3.8, np.zeros(20), np.zeros(20)])
    assert geom.helix_runs(strand) == []


def test_3_10_helix_is_not_an_alpha_helix():
    # 3_10: 2.0 A rise, 1.9 A radius, 120 deg per residue -> i->i+4 ~8.6 A.
    helix_310 = _ideal_helix(16, rise=2.0, radius=1.9, twist=120.0)
    assert geom.helix_runs(helix_310) == []


def test_short_run_respects_min_length():
    runs = geom.helix_runs(_ideal_helix(12), min_length=14)
    assert runs == []
