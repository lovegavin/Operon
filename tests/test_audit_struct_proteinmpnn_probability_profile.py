"""Audit FIX-19: every probability-profile row must sum to one.

ProteinMPNN emits 21 classes; the old operator sliced the first 20 and never
renormalised, so rows summed to ~0.99589 whenever mass sat on the 21st (X)
class.  The fixed operator conditions on a standard residue:
``p(a_i | a_i != X)`` and stores float64 probabilities summing to 1 within
1e-12 (the audit tolerance was 1e-9).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "library" / "seed" / "src"))

from src.core.errors import StepError  # noqa: E402
from src.task.step.steps.proteinmpnn_probability_profile import (  # noqa: E402
    ProteinmpnnProbabilityProfileStep,
    probabilities,
)

FAKE_RUNNER = r'''import json, sys
from pathlib import Path
import numpy as np

args = sys.argv[1:]
argv = dict(zip(args[0::2], args[1::2]))
pdb = Path(argv["--pdb_path"])
out = Path(argv["--out_folder"])
folder = out / "conditional_probs_only"
folder.mkdir(parents=True, exist_ok=True)
length = 4
log_p = np.full((1, length, 21), np.log(0.8 / 20.0), dtype=np.float64)
log_p[:, :, 20] = np.log(0.2)  # 20 % of the mass on the unknown class
tokens = np.array([0, 1, 2, 3], dtype=np.int64)
mask = np.array([1.0, 1.0, 1.0, 0.0], dtype=np.float64)
design = np.array([1.0, 1.0, 0.0, 0.0], dtype=np.float64)
np.savez(folder / (pdb.stem + ".npz"), log_p=log_p, S=tokens, mask=mask, design_mask=design)
Path(pdb.parent / "argv.json").write_text(json.dumps(args))
'''


class _Ctx(dict):
    def __init__(self, params):
        super().__init__()
        self.step_params = params


def _repo(tmp_path: Path):
    repo = tmp_path / "ProteinMPNN"
    repo.mkdir(parents=True)
    (repo / "protein_mpnn_run.py").write_text(FAKE_RUNNER, encoding="utf-8")
    weights = repo / "vanilla_model_weights"
    weights.mkdir()
    (weights / "v_48_020.pt").write_bytes(b"stub")
    structure = tmp_path / "native.pdb"
    structure.write_text(
        "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00           C\n"
        "ATOM      2  CA  ALA A   2       3.800   0.000   0.000  1.00  0.00           C\n"
        "ATOM      3  CA  ALA A   3       7.600   0.000   0.000  1.00  0.00           C\n"
        "ATOM      4  CA  ALA A   4      11.400   0.000   0.000  1.00  0.00           C\n"
        "END\n",
        encoding="utf-8",
    )
    return repo, structure


def _params(repo, structure, **overrides):
    params = {
        "structure_path": str(structure),
        "proteinmpnn_path": str(repo),
        "python_executable": sys.executable,
        "device": "cpu",
        "seed": 1,
        "output": "profile",
    }
    params.update(overrides)
    return params


def test_probabilities_renormalise_the_20_standard_classes(tmp_path):
    path = tmp_path / "payload.npz"
    log_p = np.full((2, 3, 21), np.log(0.8 / 20.0), dtype=np.float64)
    log_p[:, :, 20] = np.log(0.2)
    np.savez(path, log_p=log_p, S=np.array([0, 1, 2]), mask=np.ones(3), design_mask=np.ones(3))
    mean, native, mask, design = probabilities(path)
    assert mean.shape == (3, 20)
    assert np.allclose(mean.sum(axis=1), 1.0, atol=1e-15)
    assert np.allclose(mean, 1.0 / 20.0, atol=1e-15)


def test_probabilities_redistribute_a_small_unknown_fraction(tmp_path):
    path = tmp_path / "payload.npz"
    log_p = np.full((1, 2, 21), np.log(0.99589 / 20.0), dtype=np.float64)
    log_p[:, :, 20] = np.log(0.00411)
    np.savez(path, log_p=log_p, S=np.array([0, 1]), mask=np.ones(2), design_mask=np.ones(2))
    mean, *_ = probabilities(path)
    assert np.allclose(mean.sum(axis=1), 1.0, atol=1e-12)
    assert np.allclose(mean, 1.0 / 20.0, atol=1e-9)


def test_probabilities_reject_an_empty_row(tmp_path):
    path = tmp_path / "empty.npz"
    log_p = np.full((1, 2, 21), -np.inf)
    np.savez(path, log_p=log_p, S=np.array([0, 1]), mask=np.ones(2), design_mask=np.ones(2))
    with pytest.raises(StepError, match="empty or invalid row"):
        probabilities(path)


def test_step_output_rows_sum_to_one(tmp_path):
    repo, structure = _repo(tmp_path)
    step = ProteinmpnnProbabilityProfileStep()
    ctx = _Ctx(_params(repo, structure))
    step.run(ctx, [])
    out = ctx["profile"]
    data = np.asarray(out.data, dtype=np.float64)
    assert data.dtype == np.float64
    assert data.shape == (3, 20)
    assert list(out.dims) == ["position", "amino_acid"]
    assert len(out.labels["amino_acid"]) == 20 and "X" not in out.labels["amino_acid"]
    assert np.allclose(data.sum(axis=1), 1.0, atol=1e-12)
    assert np.allclose(data, 1.0 / 20.0, atol=1e-12)
    assert out.info["profile_normalised"] is True
    assert out.info["metric"] == "conditional_probability"
    argv = json.loads((tmp_path / "argv.json").read_text())
    assert argv[argv.index("--conditional_probs_only") + 1] == "1"
