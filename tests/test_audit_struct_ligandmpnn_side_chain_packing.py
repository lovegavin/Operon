"""Audit fix: side-chain packing must not change residue identities.

LigandMPNN's packer redesigns the sequence unless ``--fixed_residues`` is
passed.  The audited T82 run changed 43/121 identities, so the packer is now
fed the native residue tokens and, as a second line of defence, refuses a
packed structure whose residue identities differ from the input.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.core.errors import StepError
from src.reader.readers.pdb_reader import PdbReader

import src.task.step.steps.ligandmpnn_side_chain_packing as module

PDB = """\
ATOM      1  N   ALA A   1      10.000  10.000  10.000  1.00 20.00           N
ATOM      2  CA  ALA A   1      11.000  10.000  10.000  1.00 20.00           C
ATOM      3  C   ALA A   1      11.500  11.000  10.000  1.00 20.00           C
ATOM      4  N   GLY A   2      12.000  10.000  10.000  1.00 20.00           N
ATOM      5  CA  GLY A   2      13.000  10.000  10.000  1.00 20.00           C
ATOM      6  C   GLY A   2      13.500  11.000  10.000  1.00 20.00           C
"""

MUTATED = PDB.replace("GLY A   2", "SER A   2")


def _structure_form(path: Path):
    return PdbReader().read(path, dims=["atom", "field"], labels={}, encoders={})


class _Ctx(dict):
    def __init__(self, params):
        super().__init__()
        self.step_params = params
        self.name = "ligandmpnn_side_chain_packing"


def _params(tmp_path: Path, pdb: Path) -> dict:
    repo = tmp_path / "ligandmpnn"
    repo.mkdir(exist_ok=True)
    (repo / "run.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    weights = tmp_path / "model_params"
    weights.mkdir(exist_ok=True)
    for name in ("ligandmpnn_v_32_010_25.pt", "ligandmpnn_sc_v_32_002_16.pt"):
        (weights / name).write_bytes(b"stub")
    return {
        "structure_path": str(pdb),
        "ligandmpnn_path": str(repo),
        "weights_path": str(weights),
        "python_executable": sys.executable,
        "device": "cpu",
        "seed": 42,
        "output": "packing",
    }


def _fake_packer(packed_text: str, captured: dict):
    class _Done:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(command, **kwargs):  # noqa: ANN001
        captured["command"] = command
        out = Path(command[command.index("--out_folder") + 1])
        stem = Path(command[command.index("--pdb_path") + 1]).stem
        packed = out / "packed"
        packed.mkdir(parents=True, exist_ok=True)
        (packed / f"{stem}_packed.pdb").write_text(packed_text, encoding="utf-8")
        return _Done()

    return fake_run


def test_run_passes_the_native_residues_as_fixed_positions(tmp_path, monkeypatch):
    pdb = tmp_path / "complex.pdb"
    pdb.write_text(PDB, encoding="utf-8")
    captured: dict = {}
    monkeypatch.setattr(subprocess, "run", _fake_packer(PDB, captured))
    monkeypatch.setattr(module, "read_source", lambda path, *args, **kwargs: _structure_form(Path(path)))

    ctx = _Ctx(_params(tmp_path, pdb))
    module.LigandmpnnSideChainPackingStep().run(ctx, [])

    command = captured["command"]
    fixed = command[command.index("--fixed_residues") + 1]
    assert fixed.split() == ["A1", "A2"]


def test_packed_structure_keeps_every_identity(tmp_path, monkeypatch):
    pdb = tmp_path / "complex.pdb"
    pdb.write_text(PDB, encoding="utf-8")
    captured: dict = {}
    monkeypatch.setattr(subprocess, "run", _fake_packer(PDB, captured))
    monkeypatch.setattr(module, "read_source", lambda path, *args, **kwargs: _structure_form(Path(path)))

    ctx = _Ctx(_params(tmp_path, pdb))
    step = module.LigandmpnnSideChainPackingStep()
    step.run(ctx, [])

    assert ctx["packing"].data.size > 0
    assert step._export_data["model_type"] == "ligand_mpnn"
    assert step._export_data["n_atoms"] > 0


def test_identity_change_is_rejected(tmp_path, monkeypatch):
    pdb = tmp_path / "complex.pdb"
    pdb.write_text(PDB, encoding="utf-8")
    captured: dict = {}
    monkeypatch.setattr(subprocess, "run", _fake_packer(MUTATED, captured))
    monkeypatch.setattr(module, "read_source", lambda path, *args, **kwargs: _structure_form(Path(path)))

    with pytest.raises(StepError, match="changed 1 residue identit"):
        module.LigandmpnnSideChainPackingStep().run(_Ctx(_params(tmp_path, pdb)), [])


def test_missing_residue_is_rejected(tmp_path, monkeypatch):
    pdb = tmp_path / "complex.pdb"
    pdb.write_text(PDB, encoding="utf-8")
    truncated = "\n".join(line for line in PDB.splitlines() if " A   2" not in line) + "\n"
    captured: dict = {}
    monkeypatch.setattr(subprocess, "run", _fake_packer(truncated, captured))
    monkeypatch.setattr(module, "read_source", lambda path, *args, **kwargs: _structure_form(Path(path)))

    with pytest.raises(StepError, match="missing from the packed structure"):
        module.LigandmpnnSideChainPackingStep().run(_Ctx(_params(tmp_path, pdb)), [])
