"""FIX-044: LigandMPNN side-chain packing must keep the input sequence.

The upstream packer redesigns the sequence before packing; without
``--fixed_residues`` the packed structure has a different sequence from the
input (T80 reported identity 0.507/0.493).  The operator now derives the native
residue list and passes it to ``run.py``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import subprocess

import pytest

from src.task.step.steps.ligandmpnn_side_chain_packing import (
    LigandmpnnSideChainPackingStep,
    _native_residue_tokens,
)

PDB = """\
ATOM      1  N   MET A   1      10.000  10.000  10.000  1.00 20.00           N
ATOM      2  CA  MET A   1      11.000  10.000  10.000  1.00 20.00           C
HETATM    3  O   HOH A 101      12.000  10.000  10.000  1.00 20.00           O
ATOM      4  CA  GLY A   2      12.000  10.000  10.000  1.00 20.00           C
ATOM      5  CA  SER A   2A     13.000  10.000  10.000  1.00 20.00           C
ATOM      6  CA  LYS B   1      14.000  10.000  10.000  1.00 20.00           C
HETATM    7  C1  LIG B 900      15.000  10.000  10.000  1.00 20.00           C
"""


def test_native_residue_tokens_skip_water_and_ligand(tmp_path):
    pdb = tmp_path / "complex.pdb"
    pdb.write_text(PDB, encoding="utf-8")

    tokens = _native_residue_tokens(pdb, "")
    assert tokens.split() == ["A1", "A2", "A2A", "B1"]


def test_native_residue_tokens_respect_chain_filter(tmp_path):
    pdb = tmp_path / "complex.pdb"
    pdb.write_text(PDB, encoding="utf-8")

    assert _native_residue_tokens(pdb, "B").split() == ["B1"]
    assert _native_residue_tokens(pdb, "A,B").split() == [
        "A1",
        "A2",
        "A2A",
        "B1",
    ]


def test_run_passes_fixed_residues(tmp_path, monkeypatch):
    pdb = tmp_path / "complex.pdb"
    pdb.write_text(PDB, encoding="utf-8")
    repo = tmp_path / "ligandmpnn"
    repo.mkdir()
    (repo / "run.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    weights = tmp_path / "model_params"
    weights.mkdir()
    for name in ("ligandmpnn_v_32_010_25.pt", "ligandmpnn_sc_v_32_002_16.pt"):
        (weights / name).write_bytes(b"stub")

    captured: dict[str, list[str]] = {}

    class _Done:
        returncode = 1
        stdout = ""
        stderr = "stopped by test"

    def fake_run(command, **kwargs):  # noqa: ANN001
        captured["command"] = command
        return _Done()

    monkeypatch.setattr(subprocess, "run", fake_run)

    class _Ctx(dict):
        step_params = {
            "structure_path": str(pdb),
            "ligandmpnn_path": str(repo),
            "weights_path": str(weights),
            "python_executable": sys.executable,
            "device": "cpu",
        }
        name = "packing"

    try:
        LigandmpnnSideChainPackingStep().run(_Ctx(), [])
    except Exception:  # noqa: BLE001 - the stub packer always fails
        pass

    command = captured["command"]
    assert "--fixed_residues" in command
    tokens = command[command.index("--fixed_residues") + 1]
    assert tokens.split() == ["A1", "A2", "A2A", "B1"]
    assert command[command.index("--repack_everything") + 1] == "1"
