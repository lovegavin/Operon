"""Audit fix: ligand PDBQT preparation must preserve rotatable bonds.

The audited T82 build emitted a rigid ligand (TORSDOF 0, no BRANCH) for
imatinib, so Vina could not rotate the ligand and pose 1 was wrong.  These
tests pin the AutoDockTools-equivalent torsion tree: every rotatable heavy-atom
single bond becomes a BRANCH/ENDBRANCH pair and ``TORSDOF`` counts them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("rdkit")

from src.task.step.steps.ligand_pdbqt_prepare import (
    LigandPdbqtPrepareStep,
    pdbqt_lines,
    prepare_molecule,
    rotatable_bonds,
)

# Real ligand from the T82 evidence graph (graphs/04_ligand_pdbqt_sti.json).
IMATINIB = "Cc1ccc(cc1Nc2nccc(n2)c3cccnc3)NC(=O)c4ccc(cc4)CN5CCN(CC5)C"


@pytest.mark.parametrize(
    ("smiles", "expected"),
    [
        ("CCO", 0),
        ("CC(=O)OC1=CC=CC=C1C(=O)O", 3),
        ("CC(C)CC1=CC=C(C=C1)C(C)C(=O)O", 4),
        (IMATINIB, 7),
    ],
)
def test_rotatable_bonds_follow_autoDock_convention(smiles, expected):
    from src.task.step.steps.ligand_pdbqt_flexible import rotatable_bonds as library_bonds

    molecule = prepare_molecule(smiles)
    mine = rotatable_bonds(molecule)
    assert len(mine) == expected
    # The library already ships a torsion-tree implementation; both must agree.
    assert {tuple(sorted(pair)) for pair in mine} == {
        tuple(sorted(pair)) for pair in library_bonds(molecule)
    }


def test_imatinib_pdbqt_has_a_balanced_torsion_tree():
    molecule = prepare_molecule(IMATINIB)
    lines = pdbqt_lines(molecule)
    branches = [line for line in lines if line.startswith("BRANCH")]
    ends = [line for line in lines if line.startswith("ENDBRANCH")]

    assert lines[0] == "ROOT"
    assert "ENDROOT" in lines
    assert len(branches) == len(ends) == 7
    assert lines[-1] == "TORSDOF 7"

    serials = {
        int(line[6:11])
        for line in lines
        if line.startswith("ATOM")
    }
    assert len(serials) == molecule.GetNumAtoms()
    for line in branches:
        _, parent, child = line.split()
        assert int(parent) in serials and int(child) in serials

    # Every branch opens and closes in the right order.
    depth = 0
    for line in lines:
        if line.startswith("BRANCH"):
            depth += 1
        elif line.startswith("ENDBRANCH"):
            depth -= 1
            assert depth >= 0
    assert depth == 0


def test_rigid_aromatic_ligand_has_no_torsion():
    lines = pdbqt_lines(prepare_molecule("c1ccccc1"))
    assert not any(line.startswith("BRANCH") for line in lines)
    assert lines[-1] == "TORSDOF 0"


class _Ctx(dict):
    def __init__(self, params):
        super().__init__()
        self.step_params = params
        self.name = "ligand_pdbqt_prepare"


def test_step_reports_the_torsion_count(tmp_path):
    target = tmp_path / "ligand.pdbqt"
    params = {"smiles": IMATINIB, "output": "ligand", "output_path": str(target)}
    ctx = _Ctx(params)
    LigandPdbqtPrepareStep().run(ctx, [])
    result = ctx["ligand"]
    assert result.info["n_torsions"] == 7
    text = Path(result.info["output_path"]).read_text(encoding="utf-8")
    assert text.rstrip().splitlines()[-1] == "TORSDOF 7"
    assert sum(1 for line in text.splitlines() if line.startswith("BRANCH ")) == 7
