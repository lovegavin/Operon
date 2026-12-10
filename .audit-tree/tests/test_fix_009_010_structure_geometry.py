"""Regression tests for structure geometry defects (fingerprint coords, lDDT keys)."""

from __future__ import annotations

import numpy as np
import pytest

from src.core import Form
from src.core.encoding import LabelEncoder
from src.task.step.steps import structure_lddt as lddt_module
from src.task.step.steps.structure_lddt import StructureLddtStep
from src.task.step.steps.structure_ligand_interaction_fingerprint import (
    StructureLigandInteractionFingerprintStep,
)

COLUMNS = [
    "x", "y", "z", "residue_number", "chain", "resname", "atom_name",
    "element", "occupancy", "bfactor",
]
TEXT_COLUMNS = {"chain", "resname", "atom_name", "element"}


class Ctx(dict):
    def __init__(self, **params):
        super().__init__()
        self.step_params = params


def _form(rows):
    arrays = []
    encoders = {}
    for name in COLUMNS:
        position = COLUMNS.index(name)
        values = [row[position] for row in rows]
        if name in TEXT_COLUMNS:
            encoder = LabelEncoder()
            arrays.append(np.asarray(encoder.fit_transform(values), dtype=np.float64))
            encoders[name] = encoder
        else:
            arrays.append(np.asarray(values, dtype=np.float64))
    return Form(
        data=np.column_stack(arrays).astype(np.float32),
        dims=["atom", "field"],
        labels={
            "atom": {f"atom:{index}": index for index in range(len(rows))},
            "field": {name: index for index, name in enumerate(COLUMNS)},
        },
        info={"missing_code": np.nan, "encoders": {"field": encoders}},
    )


def _fingerprint_rows():
    # Protein around the origin, one ligand atom exactly 3.0 A away.  Occupancy
    # and bfactor carry large values so that reading every numeric column as a
    # coordinate would push the distance far beyond the cutoff.
    rows = []
    protein = [
        ("ALA", 1, "CA", (-3.0, 0.0, 0.0)),
        ("GLY", 2, "CA", (0.0, 3.5, 0.0)),
        ("SER", 3, "CA", (0.0, 0.0, 3.5)),
    ]
    for resname, number, atom, xyz in protein:
        rows.append((xyz[0], xyz[1], xyz[2], number, "A", resname, atom, "C", 20.0, 30.0))
    rows.append((0.0, 0.0, 0.0, 1, "L", "LIG", "C1", "C", 20.0, 30.0))
    rows.append((9.0, 9.0, 9.0, 1, "L", "LIG", "C2", "C", 20.0, 30.0))
    return rows


def test_fingerprint_uses_only_xyz_columns():
    form = _form(_fingerprint_rows())
    step = StructureLigandInteractionFingerprintStep()
    ctx = Ctx(atom_dim="atom", field_dim="field", ligand_resnames="LIG", cutoff=4.0, output="fp")
    step.run(ctx, [form])
    out = ctx["fp"]
    assert out.data.shape == (2, 6), out.data.shape
    contacts = out.data[:, 0]
    min_distance = out.data[:, 5]
    # The C1 atom sits 3.0 A from a C-alpha, so it must have a contact and the
    # recorded distance must be the geometric one, not a norm over 10 columns.
    assert contacts[0] >= 1, contacts
    assert min_distance[0] == pytest.approx(3.0, abs=1e-5)
    # An atom with no neighbour inside the cutoff reports an infinite distance.
    assert contacts[1] == 0 and not np.isfinite(min_distance[1])


def _lddt_rows():
    rows = []
    for chain in ("A", "B"):
        for residue in range(1, 7):
            offset = 0.0 if chain == "A" else 10.0
            rows.append(
                (float(residue) + offset, 0.0, 0.0, residue, chain, "ALA", "CA", "C", 1.0, 10.0)
            )
    # A ligand carrying an atom named C1 must not be scored as a residue.
    rows.append((0.0, 5.0, 0.0, 1, "L", "LIG", "C1", "C", 1.0, 10.0))
    return rows


def test_lddt_keeps_chains_distinct_and_skips_ligand(tmp_path, monkeypatch):
    reference = _form(_lddt_rows())
    model = _form(_lddt_rows())
    reference_path = tmp_path / "reference.pdb"
    reference_path.write_text("HEADER    test\n", encoding="utf-8")
    monkeypatch.setattr(lddt_module, "read_source", lambda *args, **kwargs: reference)

    step = StructureLddtStep()
    ctx = Ctx(
        field_dim="field",
        reference_path=str(reference_path),
        inclusion_cutoff=15.0,
        residue_dim="residue",
        output="lddt_out",
    )
    step.run(ctx, [model])
    out = ctx["lddt_out"]
    residues = list(out.labels["residue"])
    assert len(residues) == 12, residues
    assert all(label.startswith(("A:", "B:")) for label in residues), residues
    assert not any("LIG" in label for label in residues), residues
    scores = out.data[:, 0]
    assert np.isfinite(scores).all(), scores
    assert np.allclose(scores, 1.0, atol=1e-5), scores
