"""Heteromer folding: one binder chain plus a partner FASTA folded as a complex."""

from __future__ import annotations

import json

import numpy as np
import pytest

from src.core.errors import StepError
from src.core.forms.form import Form
from src.task.step.steps import colabfold_predict as mod

PDB = (
    "ATOM      1  N   ALA A   1      11.104   6.134  -6.504  1.00  0.00           N\n"
    "ATOM      2  CA  ALA A   1      11.639   6.071  -5.147  1.00  0.00           C\n"
)


class _Ctx:
    def __init__(self, params, out_dir):
        self.step_params = params
        self.out_dir = out_dir
        self.values = {}

    def __setitem__(self, key, value):
        self.values[key] = value


def _design_form(*sequences: str) -> Form:
    return Form(
        data=np.zeros((len(sequences), 3), dtype=np.float32),
        dims=["design", "statistic"],
        labels={
            "design": {f"design_{i}": i for i in range(len(sequences))},
            "statistic": {"score": 0, "global_score": 1, "seq_recovery": 2},
        },
        info={"sequences": list(sequences)},
    )


def _fake_binary(tmp_path) -> str:
    binary = tmp_path / "colabfold_batch_fake"
    binary.write_text("#!/bin/sh\nexit 0\n")
    binary.chmod(0o755)
    return str(binary)


def _install_fake_predict(monkeypatch, tmp_path, seen):
    def fake_predict(sequence, **kwargs):
        seen["sequence"] = sequence
        seen["model_type"] = kwargs.get("model_type", "")
        structure = tmp_path / "prediction.pdb"
        structure.write_text(PDB)
        scores = tmp_path / "scores.json"
        scores.write_text(json.dumps({"plddt": [90.0, 80.0], "ptm": 0.5, "pae": [[0.0, 1.0], [1.0, 0.0]]}))
        return structure, scores

    monkeypatch.setattr(mod, "predict", fake_predict)


def test_partner_sequence_is_joined_with_a_colon(monkeypatch, tmp_path):
    seen: dict[str, str] = {}
    _install_fake_predict(monkeypatch, tmp_path, seen)
    partner = tmp_path / "target.fasta"
    partner.write_text(">target chain B\nbbb\n")

    ctx = _Ctx(
        {
            "output": "structure",
            "partner_fasta": str(partner),
            "colabfold_path": _fake_binary(tmp_path),
            "device": "cpu",
        },
        tmp_path,
    )
    mod.ColabfoldPredictStep().run(ctx, (_design_form("AAA"),))

    assert seen["sequence"] == "AAA:BBB"
    assert seen["model_type"] == "alphafold2_multimer_v3"
    assert ctx.values["structure"].info["partner_fasta"] == str(partner)


def test_explicit_model_type_is_kept(monkeypatch, tmp_path):
    seen: dict[str, str] = {}
    _install_fake_predict(monkeypatch, tmp_path, seen)
    partner = tmp_path / "target.fasta"
    partner.write_text(">target\nBBB\n")

    ctx = _Ctx(
        {
            "output": "structure",
            "partner_fasta": str(partner),
            "model_type": "alphafold2_multimer_v2",
            "colabfold_path": _fake_binary(tmp_path),
            "device": "cpu",
        },
        tmp_path,
    )
    mod.ColabfoldPredictStep().run(ctx, (_design_form("AAA"),))

    assert seen["model_type"] == "alphafold2_multimer_v2"


def test_alignment_and_partner_together_are_rejected(tmp_path):
    partner = tmp_path / "target.fasta"
    partner.write_text(">target\nBBB\n")
    alignment = tmp_path / "design.a3m"
    alignment.write_text(">query\nAAA\n")

    ctx = _Ctx(
        {"output": "structure", "partner_fasta": str(partner), "msa_a3m": str(alignment), "device": "cpu"},
        tmp_path,
    )
    with pytest.raises(StepError, match="one alignment per chain"):
        mod.ColabfoldPredictStep().run(ctx, (_design_form("AAA"),))


def test_missing_partner_file_fails_the_step(tmp_path):
    ctx = _Ctx({"output": "structure", "partner_fasta": str(tmp_path / "missing.fasta"), "device": "cpu"}, tmp_path)
    with pytest.raises(StepError, match="does not exist"):
        mod.ColabfoldPredictStep().run(ctx, (_design_form("AAA"),))


def test_first_fasta_sequence_reads_only_the_first_record(tmp_path):
    path = tmp_path / "multi.fasta"
    path.write_text(">one\nacg\n>two\nTTT\n")
    assert mod.first_fasta_sequence(path) == "ACG"


def test_predict_forwards_the_model_type(tmp_path):
    argv_file = tmp_path / "argv.txt"
    binary = tmp_path / "colabfold_batch"
    binary.write_text(
        "#!/usr/bin/env python3\n"
        "import pathlib, sys\n"
        "pathlib.Path('argv.txt').write_text(' '.join(sys.argv[1:]))\n"
        "out = pathlib.Path(sys.argv[2])\n"
        "out.mkdir(parents=True, exist_ok=True)\n"
        "(out / 'q_unrelaxed_rank_001_model.pdb').write_text('ATOM\\n')\n"
    )
    binary.chmod(0o755)

    mod.predict("AAA:BBB", binary=str(binary), workdir=tmp_path, model_type="alphafold2_multimer_v3")

    argv = (tmp_path / "argv.txt").read_text()
    assert "--model-type alphafold2_multimer_v3" in argv
