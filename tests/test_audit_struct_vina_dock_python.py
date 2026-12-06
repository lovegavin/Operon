"""Audit fix: vina_dock_python must report the ligand torsion count.

The audited run docked a rigid PDBQT (TORSDOF 0), so the pose was meaningless.
The operator now records the torsion tree it received, making a rigid ligand
visible in the result instead of silently accepted.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from src.core.forms import Form
import src.task.step.steps.vina_dock_python as module

LIGAND = """ROOT
ATOM      1  C   LIG A   1       0.000   0.000   0.000  1.00  0.00     0.000 A 
ATOM      2  C   LIG A   1       1.500   0.000   0.000  1.00  0.00     0.000 A 
BRANCH    1    2
ATOM      3  O   LIG A   1       2.000   1.000   0.000  1.00  0.00     0.000 OA
ENDBRANCH
BRANCH    2    3
ATOM      4  O   LIG A   1       2.500   0.000   1.000  1.00  0.00     0.000 OA
ENDBRANCH
ENDROOT
TORSDOF 2
"""

RIGID = """ROOT
ATOM      1  C   LIG A   1       0.000   0.000   0.000  1.00  0.00     0.000 A 
ENDROOT
TORSDOF 0
"""


def test_ligand_torsions_reads_branch_and_torsdof(tmp_path):
    flexible = tmp_path / "flexible.pdbqt"
    flexible.write_text(LIGAND, encoding="utf-8")
    assert module.ligand_torsions(flexible) == {"n_branches": 2, "n_torsions": 2}

    rigid = tmp_path / "rigid.pdbqt"
    rigid.write_text(RIGID, encoding="utf-8")
    assert module.ligand_torsions(rigid) == {"n_branches": 0, "n_torsions": 0}


def test_ligand_torsions_falls_back_to_branches(tmp_path):
    path = tmp_path / "no_torsdof.pdbqt"
    path.write_text(LIGAND.replace("TORSDOF 2\n", ""), encoding="utf-8")
    assert module.ligand_torsions(path)["n_torsions"] == 2


def test_run_reports_the_ligand_torsions(tmp_path, monkeypatch):
    ligand = tmp_path / "ligand.pdbqt"
    ligand.write_text(LIGAND, encoding="utf-8")
    pose = tmp_path / "poses.pdbqt"
    pose.write_text("MODEL 1\nENDMDL\n", encoding="utf-8")

    def fake_dock(receptor, ligand_path, **kwargs):  # noqa: ANN001
        assert ligand_path == ligand
        return {
            "energies": np.asarray([[-7.5, 0.0, 0.0, 0.0, 0.0], [-7.1, 0.0, 0.0, 0.0, 0.0]]),
            "pose_file": str(pose),
            "center": [0.0, 0.0, 0.0],
            "size": [20.0, 20.0, 20.0],
            "receptor_file": "receptor.pdbqt",
        }

    monkeypatch.setattr(module, "dock", fake_dock)
    monkeypatch.setattr(module, "receptor_pdbqt", lambda form, field_dim="field": "RECEPTOR")

    form = Form(
        data=np.zeros((1, 3), dtype=np.float64),
        dims=["atom", "field"],
        labels={"atom": {"A": 0}, "field": {"x": 0, "y": 1, "z": 2}},
    )
    class _Ctx(dict):
        def __init__(self, params):
            super().__init__()
            self.step_params = params
            self.name = "vina_dock_python"

    ctx = _Ctx(
        {
            "output": "docking",
            "ligand_path": str(ligand),
            "num_modes": 2,
            "seed": 7,
        }
    )
    module.VinaDockPythonStep().run(ctx, [form])
    result = ctx["docking"]
    assert result.info["ligand_torsions"] == {"n_branches": 2, "n_torsions": 2}
    assert result.info["best_affinity"] == pytest.approx(-7.5)
