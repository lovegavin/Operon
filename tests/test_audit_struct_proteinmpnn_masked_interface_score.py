"""Audit fix: the interface score must use leave-one-out conditional NLL.

The audited T82/T50 build reported a mean-field style interface NLL (1.888)
while the true conditional p(s_i | backbone, s_-i) gives 1.829.  The operator
already requests ``--conditional_probs_only``; these tests pin the semantics
so a score-only/one-shot archive can never be silently scored as if it were
conditional.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from src.core.errors import StepError
from src.reader.readers.pdb_reader import PdbReader
import src.task.step.steps.proteinmpnn_masked_interface_score as module
from src.task.step.steps.proteinmpnn_masked_interface_score import (
    ProteinmpnnMaskedInterfaceScoreStep,
)

PDB = """\
ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 20.00           N
ATOM      2  CA  ALA A   1       1.000   0.000   0.000  1.00 20.00           C
ATOM      3  N   ALA A   2       0.000   3.800   0.000  1.00 20.00           N
ATOM      4  CA  ALA A   2       1.000   3.800   0.000  1.00 20.00           C
ATOM      5  N   ALA B   1       0.000   0.000   4.000  1.00 20.00           N
ATOM      6  CA  ALA B   1       1.000   0.000   4.000  1.00 20.00           C
ATOM      7  N   ALA B   2      30.000   0.000   0.000  1.00 20.00           N
ATOM      8  CA  ALA B   2      31.000   0.000   0.000  1.00 20.00           C
"""

# Per-position true conditional probabilities: A1/B1 are interface residue
# candidates (p=0.5, NLL ln2), A2/B2 stay far apart (p=0.25, NLL ln4).
NATIVE_PROB = [0.5, 0.25, 0.5, 0.25]


def _archive(path: Path, probabilities: list[float]) -> None:
    length = len(probabilities)
    log_p = np.empty((1, length, 21), dtype=np.float64)
    for index, probability in enumerate(probabilities):
        others = (1.0 - probability) / 20.0
        log_p[0, index, :] = np.log(others)
        log_p[0, index, index] = np.log(probability)
    np.savez(
        path,
        log_p=log_p,
        S=np.arange(length, dtype=np.int64),
        mask=np.ones(length, dtype=np.int64),
        design_mask=np.ones(length, dtype=np.int64),
    )


def _params(tmp_path: Path, structure: Path) -> dict:
    repo = tmp_path / "proteinmpnn"
    repo.mkdir(exist_ok=True)
    (repo / "protein_mpnn_run.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    weights = repo / "vanilla_model_weights"
    weights.mkdir(exist_ok=True)
    (weights / "v_48_020.pt").write_bytes(b"stub")
    return {
        "structure_path": str(structure),
        "proteinmpnn_path": str(repo),
        "model_name": "v_48_020",
        "binder_chains": "A",
        "target_chains": "B",
        "chains": "",
        "cutoff": 4.5,
        "device": "cpu",
        "output": "iface",
    }


def _fake_runner(tmp_path: Path, captured: dict, *, log_p: bool = True):
    def fake_run(command, **kwargs):  # noqa: ANN001
        captured.setdefault("commands", []).append(list(command))
        out = Path(command[command.index("--out_folder") + 1]) / "conditional_probs_only"
        out.mkdir(parents=True, exist_ok=True)
        pdb = Path(command[command.index("--pdb_path") + 1])
        if log_p:
            _archive(out / f"{pdb.stem}.npz", NATIVE_PROB)
        else:
            np.savez(
                out / f"{pdb.stem}.npz",
                score=np.asarray([-12.0]),
                global_score=np.asarray([-12.0]),
                S=np.arange(4, dtype=np.int64),
            )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    return fake_run


def _structure_form(path: Path):
    return PdbReader().read(path, dims=["atom", "field"], labels={}, encoders={})


class _Ctx(dict):
    def __init__(self, params):
        super().__init__()
        self.step_params = params
        self.name = "proteinmpnn_masked_interface_score"


def _run(tmp_path: Path, structure: Path):
    ctx = _Ctx(_params(tmp_path, structure))
    ProteinmpnnMaskedInterfaceScoreStep().run(ctx, [_structure_form(structure)])
    return ctx


def test_conditional_probability_command_and_scores(tmp_path, monkeypatch):
    structure = tmp_path / "complex.pdb"
    structure.write_text(PDB, encoding="utf-8")
    captured: dict = {}
    monkeypatch.setattr(subprocess, "run", _fake_runner(tmp_path, captured))

    ctx = _run(tmp_path, structure)

    command = captured["commands"][0]
    assert "--conditional_probs_only" in command
    assert command[command.index("--conditional_probs_only") + 1] == "1"
    assert "--score_only" not in command

    result = ctx["iface"]
    assert result.info["scoring_mode"] == "conditional_leave_one_out"
    assert result.info["n_interface_residues"] == 2
    interface, other = result.data[0], result.data[1]
    assert interface[0] == pytest.approx(np.log(2.0), rel=1e-6)
    assert other[0] == pytest.approx(np.log(4.0), rel=1e-6)
    assert interface[3] == 2.0 and other[3] == 2.0


def test_score_only_archive_is_rejected(tmp_path, monkeypatch):
    structure = tmp_path / "complex.pdb"
    structure.write_text(PDB, encoding="utf-8")
    captured: dict = {}
    monkeypatch.setattr(subprocess, "run", _fake_runner(tmp_path, captured, log_p=False))

    with pytest.raises(StepError, match="carries no log_p/S arrays"):
        _run(tmp_path, structure)
