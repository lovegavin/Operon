"""Regression tests for the FIX-011..014 structure operator batch."""

from __future__ import annotations

import numpy as np
import pytest

from src.core import Form
from src.core.encoding import LabelEncoder
from src.task.step.steps import structure_trim as trim_module
from src.task.step.steps.structure_amide_pi_bonds import amide_pi_bonds
from src.task.step.steps.structure_cation_pi import StructureCationPiStep
from src.task.step.steps.structure_contact_order import StructureContactOrderStep
from src.task.step.steps.structure_disulfide_bonds import StructureDisulfideBondsStep

COLUMNS = ["x", "y", "z", "residue_number", "chain", "resname", "atom_name", "element"]
TEXT_COLUMNS = {"chain", "resname", "atom_name", "element"}


class Ctx(dict):
    def __init__(self, task_dir=None, **params):
        super().__init__()
        self.step_params = params
        if task_dir is not None:
            self.task_dir = str(task_dir)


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


def _histidine_row(number, x, y, z):
    return (x, y, z, number, "A", "HIS", "CG", "C")


def _ring_rows(number, centre):
    """Five ring atoms of one imidazole, in a plane at z = centre[2]."""
    cx, cy, cz = centre
    names = ["CG", "ND1", "CD2", "CE1", "NE2"]
    rows = []
    for index, name in enumerate(names):
        angle = 2.0 * np.pi * index / len(names)
        rows.append(
            (cx + 1.4 * np.cos(angle), cy + 1.4 * np.sin(angle), cz, number, "A", "HIS", name, "C")
        )
    return rows


def test_trim_reads_residue_number_column_instead_of_numpy_truth_test(tmp_path, monkeypatch):
    rows = []
    for number in (1, 2, 3):
        rows.append((float(number), 0.0, 0.0, number, "A", "ALA", "CA", "C"))
    form = _form(rows)

    def _identity(form_):
        return form_

    monkeypatch.setattr(trim_module, "read_source", lambda *args, **kwargs: form)
    step = trim_module.StructureTrimStep()
    ctx = Ctx(task_dir=tmp_path, atom_dim="atom", field_dim="field", segments="A:1-2", output="trimmed")
    step.run(ctx, [form])
    out = ctx["trimmed"]
    assert out.info["n_residues"] == 2, out.info
    assert out.info["n_atoms"] == 2, out.info


def test_contact_order_applies_heavy_mask_to_labels():
    rows = []
    for number in range(1, 5):
        base = float(number) * 3.8
        rows.append((base, 0.0, 0.0, number, "A", "ALA", "CA", "C"))
        rows.append((base, 1.0, 0.0, number, "A", "ALA", "HA", "H"))
    form = _form(rows)
    step = StructureContactOrderStep()
    ctx = Ctx(atom_dim="atom", field_dim="field", cutoff=8.0, min_separation=1, output="co")
    step.run(ctx, [form])
    out = ctx["co"]
    assert out.info["n_residues"] == 4, out.info
    assert out.info["n_contacts"] >= 1


def test_cation_pi_skips_histidine_self_pair_and_keeps_labels_unique():
    rows = _ring_rows(68, (0.0, 0.0, 0.0))
    # A lysine side-chain nitrogen 3.5 A above the ring plane is a real partner.
    rows.append((0.0, 0.0, 1.5, 90, "A", "LYS", "NZ", "N"))
    form = _form(rows)
    step = StructureCationPiStep()
    ctx = Ctx(atom_dim="atom", field_dim="field", max_distance=6.0, max_offset=2.0, output="cp")
    step.run(ctx, [form])
    out = ctx["cp"]
    bonds = [str(label) for label in out.labels["bond"]]
    assert bonds, bonds
    assert not any(label.split("-")[0] == label.split("-")[1] for label in bonds), bonds
    assert len(bonds) == len(set(bonds)), bonds
    assert any("LYS" in label for label in bonds), bonds


def test_disulfide_without_cysteine_returns_empty_table():
    rows = [(0.0, 0.0, 0.0, 1, "A", "ALA", "CA", "C")]
    form = _form(rows)
    step = StructureDisulfideBondsStep()
    ctx = Ctx(atom_dim="atom", field_dim="field", output="ss")
    step.run(ctx, [form])
    out = ctx["ss"]
    assert out.info["n_bonds"] == 0
    assert out.data.shape[0] == 0


def test_amide_pi_scores_only_other_residues_and_unique_labels():
    ring = {
        "label": "A:TRP:5",
        "residue": "A:TRP:5",
        "ring_index": 0,
        "centroid": np.zeros(3),
        "normal": np.array([0.0, 0.0, 1.0]),
    }
    other_ring = dict(ring, ring_index=1)
    amides = [
        {
            "label": "A:TRP:5",
            "residue": "A:TRP:5",
            "carbon": np.array([1.2, 0.0, 0.6]),
            "n_bond": np.array([1.0, 0.0, 0.0]),
        },
        {
            "label": "A:ALA:9",
            "residue": "A:ALA:9",
            "carbon": np.array([2.0, 0.0, 1.0]),
            "n_bond": np.array([0.0, 1.0, 0.0]),
        },
    ]
    rows = amide_pi_bonds([ring, other_ring], amides, max_distance=4.5, max_offset=2.5, min_angle=90.0)
    labels = [row["bond"] for row in rows]
    assert labels, labels
    assert all(row["donor"].split(":")[2] != row["ring"].split(":")[2] for row in rows), rows
    assert len(labels) == len(set(labels)), labels
