"""FIX-045: communication paths must be residue-level, not atom-coordinate level."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "library" / "seed" / "src"))

from src.core.errors import StepError  # noqa: E402
from src.task.step.steps import structure_md_communication_path as comm  # noqa: E402


def _topology(path: Path, n_residues: int, remark: bool = True) -> None:
    lines = []
    if remark:
        lines += ["REMARK   1 synthetic topology for FIX-045", "HEADER    SYNTHETIC"]
    for index in range(n_residues):
        # serials stay 1..N: two REMARK lines precede them, so a reader that
        # used line numbers instead of atom serials would be off by two.
        serial = index + 1
        lines.append(
            f"ATOM  {serial:5d}  CA  ALA A{index + 1:4d}    "
            f"{0.0:8.3f}{0.0:8.3f}{float(index):8.3f}  1.00  0.00           C"
        )
    path.write_text("\n".join(lines) + "\nEND\n", encoding="utf-8")


def _trajectory(n_frames: int, n_residues: int, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    frames = np.zeros((n_frames, n_residues, 3), dtype=float)
    for frame in range(n_frames):
        frames[frame, :, 0] = rng.normal(scale=0.05, size=n_residues)
        frames[frame, :, 1] = rng.normal(scale=0.05, size=n_residues)
        frames[frame, :, 2] = np.arange(n_residues) + 0.05
    # residues 0 and 1 move together, the rest move independently
    frames[:, 1, 0] = frames[:, 0, 0]
    frames[:, 1, 1] = frames[:, 0, 1]
    return frames


def test_dccm_is_residue_level():
    frames = _trajectory(40, 12)
    aligned = comm.kabsch(frames)
    deviations = aligned - aligned.mean(axis=0)
    matrix = np.einsum("tia,tja->ij", deviations, deviations) / (len(aligned) - 1)
    correlation = comm.dccm(matrix)
    assert correlation.shape == (12, 12)
    assert correlation[0, 1] > 0.95


def test_shortest_path_nodes_are_residue_indices(tmp_path):
    topology = tmp_path / "top.pdb"
    trajectory = tmp_path / "traj.npy"
    _topology(topology, 12)
    np.save(trajectory, _trajectory(40, 12, seed=11))

    class _Ctx(dict):
        step_params: dict

        def __init__(self, params):
            super().__init__()
            self.step_params = params

    step = comm.StructureMdCommunicationPathStep()
    step.name = "structure_md_communication_path"
    ctx = _Ctx(
        {
            "trajectory_path": str(trajectory),
            "topology_path": str(topology),
            "source": 1,
            "target": 2,
            "min_correlation": 0.05,
            "output": "path",
        }
    )
    step.run(ctx, [])
    form = ctx["path"]
    info = form.info
    assert info["n_residues"] == 12
    assert info["n_atoms"] == 12
    residues = info["path_residues"]
    assert all(1 <= value <= 12 for value in residues)
    assert residues[0] == 1 and residues[-1] == 2
    data = np.asarray(form.data)
    assert data.shape == (len(residues), 3)
    assert data[:, 0].tolist() == [float(value) for value in residues]


def test_source_target_bounds_follow_residue_count(tmp_path):
    topology = tmp_path / "top.pdb"
    trajectory = tmp_path / "traj.npy"
    _topology(topology, 6)
    np.save(trajectory, _trajectory(30, 6))

    class _Ctx(dict):
        step_params: dict

        def __init__(self, params):
            super().__init__()
            self.step_params = params

    step = comm.StructureMdCommunicationPathStep()
    step.name = "structure_md_communication_path"
    ctx = _Ctx(
        {
            "trajectory_path": str(trajectory),
            "topology_path": str(topology),
            "source": 1,
            "target": 7,
            "min_correlation": 0.05,
            "output": "path",
        }
    )
    with pytest.raises(StepError, match="between 1 and 6"):
        step.run(ctx, [])
