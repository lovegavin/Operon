"""FIX-040: structure_md_* selected atoms by PDB line number, not serial.

REMARK lines before the coordinate section shifted every line number, so the
CA selection picked the wrong atoms (ADK trajectory: PCA top fraction 0.8633
instead of 0.9045). The same enumerate() bug hit chi1 atom lookup.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from src.core import StepError
from src.task.step.steps.structure_md_pca import ca_entries, ca_indices
from src.task.step.steps.structure_md_rotamer_states import chi1_atoms

PDB = """\
REMARK   1 padding line
REMARK   2 padding line
REMARK   3 padding line
ATOM      1  N   MET A   1      10.000  10.000  10.000  1.00 0.00           N
ATOM      2  CA  MET A   1      11.000  10.000  10.000  1.00 0.00           C
ATOM      3  C   MET A   1      12.000  10.000  10.000  1.00 0.00           C
ATOM      4  CB  THR A   2      13.000  10.000  10.000  1.00 0.00           C
ATOM      5  CA  THR A   2      14.000  10.000  10.000  1.00 0.00           C
ATOM      6  N   THR A   2      15.000  10.000  10.000  1.00 0.00           N
ATOM      7  OG1 THR A   2      16.000  10.000  10.000  1.00 0.00           C
TER
END
"""


def _write(tmp_path: Path) -> Path:
    path = tmp_path / "topology.pdb"
    path.write_text(PDB, encoding="utf-8")
    return path


def test_ca_indices_use_serial_not_line_number(tmp_path: Path):
    path = _write(tmp_path)
    indices, numbers, chains = ca_entries(path, atom_count=7)
    assert list(indices) == [1, 4]
    assert numbers == [1, 2]
    assert chains == ["A", "A"]
    assert list(ca_indices(path, atom_count=7)) == [1, 4]


def test_ca_indices_reject_serial_beyond_trajectory(tmp_path: Path):
    path = _write(tmp_path)
    with pytest.raises(StepError, match="indexes atom"):
        ca_indices(path, atom_count=4)


def test_chi1_atoms_use_serial_not_line_number(tmp_path: Path):
    path = _write(tmp_path)
    records = chi1_atoms(path)
    assert len(records) == 1
    assert records[0]["label"] == "A:THR:2"
    assert records[0]["indices"] == (5, 4, 3, 6)
