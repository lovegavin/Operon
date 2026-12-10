"""Audit FIX-19: the main perplexity must be exp(mean NLL) of the native sequence.

The pre-fix operator reported ``2**H`` (positional uncertainty, 6.908 on 1UBQ)
while the reference native-sequence perplexity is 3.6717.  This test drives the
real operator through a stub ProteinMPNN runner that writes a conditional
probability payload with a known native probability per position, so no GPU or
model weights are needed.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "library" / "seed" / "src"))

from src.core.errors import StepError  # noqa: E402
from src.task.step.steps.proteinmpnn_perplexity import (  # noqa: E402
    ProteinmpnnPerplexityStep,
    native_nll,
    _STATISTICS,
)

FAKE_RUNNER = r'''import json, sys
from pathlib import Path
import numpy as np

args = sys.argv[1:]


def value(flag):
    return args[args.index(flag) + 1]


pdb = Path(value("--pdb_path"))
out = Path(value("--out_folder"))
lines = [line for line in pdb.read_text().splitlines() if line.startswith("ATOM") and line[12:16].strip() == "CA"]
length = len(lines)
tokens = np.arange(length, dtype=np.int64)
log_p = np.zeros((1, length, 21), dtype=np.float64)
for index in range(length):
    log_p[0, index, :20] = np.log(0.5 / 19.0)
    log_p[0, index, tokens[index] % 20] = np.log(0.5)
folder = out / "conditional_probs_only"
folder.mkdir(parents=True, exist_ok=True)
np.savez(folder / (pdb.stem + ".npz"), log_p=log_p, S=tokens.reshape(1, -1))
Path(pdb.parent / "argv.json").write_text(json.dumps(args))
'''


class _Ctx(dict):
    def __init__(self, params):
        super().__init__()
        self.step_params = params


def _repo(tmp_path: Path, length: int = 4):
    repo = tmp_path / "ProteinMPNN"
    repo.mkdir(parents=True)
    (repo / "protein_mpnn_run.py").write_text(FAKE_RUNNER, encoding="utf-8")
    lines = []
    for index in range(length):
        lines.append(
            f"ATOM  {index + 1:5d}  CA  ALA A{index + 1:4d}    "
            f"{index * 3.8:8.3f}{0.0:8.3f}{0.0:8.3f}  1.00  0.00           C"
        )
    structure = tmp_path / "native.pdb"
    structure.write_text("\n".join(lines) + "\nEND\n", encoding="utf-8")
    return repo, structure


def _params(repo, structure, **overrides):
    params = {
        "structure_path": str(structure),
        "proteinmpnn_path": str(repo),
        "python_executable": sys.executable,
        "num_seq_per_target": 1,
        "seed": 1,
        "device": "cpu",
        "timeout": 120,
    }
    params.update(overrides)
    return params


def test_native_nll_uses_the_native_token():
    probabilities = np.full((2, 20), 0.025)
    probabilities[0, 0] = 0.5  # native A at position 0
    nll = native_nll(probabilities, np.asarray([0, 3]))
    assert nll[0] == pytest.approx(math.log(2.0), rel=1e-12)
    assert nll[1] == pytest.approx(-math.log(0.025), rel=1e-12)


def test_native_nll_rejects_non_standard_tokens_and_zero_probability():
    probabilities = np.full((1, 20), 0.05)
    with pytest.raises(StepError, match="non-standard"):
        native_nll(probabilities, np.asarray([20]))
    zero = probabilities.copy()
    zero[0, 0] = 0.0
    with pytest.raises(StepError, match="zero probability"):
        native_nll(zero, np.asarray([0]))


def test_main_metric_is_exp_mean_nll_not_positional_uncertainty(tmp_path):
    repo, structure = _repo(tmp_path)
    step = ProteinmpnnPerplexityStep()
    ctx = _Ctx(_params(repo, structure))
    step.run(ctx, [])
    out = ctx["perplexity"]
    data = np.asarray(out.data, dtype=np.float64)
    assert data.shape == (4, 4)
    assert [int(out.labels["statistic"][name]) for name in _STATISTICS] == [0, 1, 2, 3]
    native_probability = 0.5
    assert data[:, 0] == pytest.approx(1.0 / native_probability, rel=2e-7)
    entropy = -native_probability * math.log(native_probability) - 19 * (0.5 / 19.0) * math.log(0.5 / 19.0)
    positional = math.exp(entropy)
    assert data[:, 1] == pytest.approx(positional, rel=2e-7)
    assert data[:, 2] == pytest.approx(entropy / math.log(2.0), rel=2e-7)
    assert data[:, 3] == pytest.approx(native_probability, rel=2e-7)
    info = out.info
    assert info["mean_perplexity"] == pytest.approx(2.0, rel=1e-9)
    assert info["mean_nll_per_residue"] == pytest.approx(math.log(2.0), rel=1e-9)
    assert info["mean_positional_perplexity"] == pytest.approx(positional, rel=1e-9)
    assert info["native_sequence"] == "ACDE"
    assert info["mean_perplexity"] != pytest.approx(info["mean_positional_perplexity"], rel=0.05)
    assert step._export_data["mean_perplexity"] == pytest.approx(2.0, rel=1e-9)
    argv = json.loads((tmp_path / "argv.json").read_text())
    assert argv[argv.index("--conditional_probs_only") + 1] == "1"


def test_missing_weights_are_optional(tmp_path):
    repo, structure = _repo(tmp_path, length=2)
    step = ProteinmpnnPerplexityStep()
    step.run(_Ctx(_params(repo, structure)), [])
    assert step._export_data["num_positions"] == 2
