"""Regression tests for FIX-016..018: HETATM records, amide residue ids, contact-order precision."""

from __future__ import annotations

import numpy as np

from src.core import Form
from src.core.encoding import LabelEncoder
from src.reader.readers.pdb_reader import PdbReader
from src.task.step.steps import structure_trim as trim_module
from src.task.step.steps._ring_geometry import amide_groups
from src.task.step.steps.structure_contact_order import StructureContactOrderStep, contact_order
from src.task.step.steps.structure_convert_format import hetero_rows
from src.task.step.steps.structure_trim import StructureTrimStep


class Ctx(dict):
    def __init__(self, task_dir=None, **params):
        super().__init__()
        self.step_params = params
        if task_dir is not None:
            self.task_dir = str(task_dir)


COLUMNS = ["x", "y", "z", "residue_number", "chain", "resname", "atom_name", "element", "record"]
TEXT_COLUMNS = {"chain", "resname", "atom_name", "element", "record"}


def _form(rows):
    arrays, encoders = [], {}
    for position, name in enumerate(COLUMNS):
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


def _pdb_line(record, serial, name, resname, chain, number, x, y, z, element):
    return (
        f"{record:<6}{serial:>5} {name:<4} {resname:>3} {chain}{number:>4}    "
        f"{x:8.3f}{y:8.3f}{z:8.3f}{1.0:6.2f}{20.0:6.2f}          {element:>2}"
    )


def test_pdb_reader_exposes_record_type(tmp_path):
    path = tmp_path / "mini.pdb"
    path.write_text(
        "\n".join(
            [
                _pdb_line("ATOM", 1, "N", "MET", "A", 1, 11.104, 13.207, 10.0, "N"),
                _pdb_line("ATOM", 2, "CA", "MET", "A", 1, 12.560, 13.240, 9.900, "C"),
                _pdb_line("HETATM", 3, "C1", "STI", "A", 201, 10.0, 10.0, 10.0, "C"),
                "END",
            ]
        )
        + "\n",
        encoding="ascii",
    )
    form = PdbReader().read(path, ["atom", "field"], {"atom": "auto", "field": "builtin"})
    labels = {str(k).lower(): int(v) for k, v in form.labels["field"].items()}
    assert "record" in labels, labels
    column = form.data[:, labels["record"]]
    encoder = form.info["encoders"]["field"]["record"]
    values = [str(v) for v in encoder.inverse_transform(column.astype(int))]
    assert values == ["ATOM", "ATOM", "HETATM"]


def _trim_rows():
    return [
        (0.0, 0.0, 0.0, 1, "A", "GLY", "CA", "C", "ATOM"),
        (3.8, 0.0, 0.0, 2, "A", "ALA", "CA", "C", "ATOM"),
        (10.0, 10.0, 10.0, 201, "A", "STI", "C1", "C", "HETATM"),
    ]


def test_trim_writes_hetatm_only_when_requested(tmp_path, monkeypatch):
    form = _form(_trim_rows())
    monkeypatch.setattr(trim_module, "read_source", lambda *args, **kwargs: form)
    assert list(hetero_rows(form, "field", {"record": COLUMNS.index("record")}, 3)) == [
        False,
        False,
        True,
    ]
    outputs = {}
    for flag in (False, True):
        ctx = Ctx(task_dir=tmp_path, segments="A:1-999", include_hetatm=flag, output="trim")
        StructureTrimStep().run(ctx, [form])
        written = next(tmp_path.rglob("trimmed.pdb"))
        outputs[flag] = (
            int(ctx["trim"].info["n_atoms"]),
            written.read_text(encoding="ascii"),
        )
        written.unlink()
    assert "HETATM" not in outputs[False][1]
    assert outputs[True][1].count("HETATM") == 1
    assert outputs[False][0] == 2
    assert outputs[True][0] == 3


def test_amide_groups_carry_residue_identity():
    coordinates = np.asarray(
        [[0.0, 0.0, 0.0], [1.2, 0.0, 0.0], [2.4, 1.0, 0.0]], dtype=np.float64
    )
    resnames = np.asarray(["PHE", "PHE", "GLY"])
    atom_names = np.asarray(["C", "O", "N"])
    labels = np.asarray(["A:PHE:1", "A:PHE:1", "A:GLY:2"])
    chains = np.asarray(["A", "A", "A"])
    numbers = np.asarray([1, 1, 2])
    groups = amide_groups(coordinates, resnames, atom_names, labels, chains, numbers)
    assert len(groups) == 1
    assert groups[0]["residue"] == "A:PHE:1"
    assert groups[0]["residue"] != "A:GLY:2"


def _ca_rows():
    positions = [0.0, 3.8, 7.6, 11.9, 15.2]
    return [(x, 0.0, 0.0 + 0.1 * index, index + 1, "A", "ALA", "CA", "C", "ATOM")
            for index, x in enumerate(positions)]


def test_contact_order_exports_full_precision():
    form = _form(_ca_rows())
    ctx = Ctx(cutoff=6.0, min_separation=1, output="co")
    step = StructureContactOrderStep()
    step.run(ctx, [form])
    exported = step.export(ctx)
    ca = np.asarray([[x, y, z] for x, y, z, *_ in _ca_rows()], dtype=np.float64)
    _, absolute, relative, _ = contact_order(ca, 6.0, 1)
    assert abs(exported["absolute_contact_order"] - absolute) < 1e-12
    assert abs(exported["relative_contact_order"] - relative) < 1e-12
