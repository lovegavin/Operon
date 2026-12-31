"""GROMACS GRO coordinate reader."""
from __future__ import annotations

from math import isfinite
from pathlib import Path

import pandas as pd

from src.core import Form, ReaderError, ValidationError
from src.reader.base import Reader
from src.reader.readers._table_common import table_form


class GroReader(Reader):
    provider = 'operonsi-readers'
    """GROMACS GRO reader, one row per atom."""
    parameters_file = 'gro_reader.GroReader.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'GroReader',
     'version': '1.0.0',
     'kind': 'reader',
     'title': 'GROMACS GRO reader, one row per atom',
     'category': 'Data',
     'contracts': {'version': 1,
                   'inputs': [],
                   'output': {'version': 1,
                              'numeric': True,
                              'info': {'missing_code': {'type': ['number', 'null']},
                                       'encoders': {'type': 'object', 'optional': True}},
                              'dims': [],
                              'labels': [],
                              'parallel': [],
                              'ndim': 2,
                              'axis_fields': [],
                              'info_open': False}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False},
     'description': 'GROMACS GRO reader, one row per atom.',
     'extensions': ['.gro'],
     'requires_siblings': [],
     'excludes_siblings': [],
     'handles_compression': False,
     'file_input': {'dims': ['atom', 'feature'], 'labels': {'atom': 'auto', 'feature': 'builtin'}}}


    def read(self, path: Path, dims: list, labels: dict, **args) -> Form:
        if (not isinstance(dims, (list, tuple)) or not all(isinstance(k, str) for k in dims)
                or not isinstance(labels, dict)):
            raise ReaderError("GRO reader: invalid dimension or label declaration")
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError) as exc:
            raise ReaderError(f"GRO reader: cannot read {path}: {exc}") from exc
        if len(lines) < 3:
            raise ReaderError("GRO reader: file is too short")
        try:
            n_atoms = int(lines[1].strip())
        except ValueError as exc:
            raise ReaderError("GRO reader: invalid atom count") from exc
        if n_atoms <= 0 or len(lines) < 3 + n_atoms:
            raise ReaderError("GRO reader: truncated atom block or missing box")
        box = lines[2 + n_atoms].strip()
        fields = box.split()
        try:
            valid_box = len(fields) in (3, 9) and all(isfinite(float(v)) for v in fields)
        except ValueError:
            valid_box = False
        if not valid_box:
            raise ReaderError("GRO reader: expected three or nine finite box components")
        if any(line.strip() for line in lines[3 + n_atoms:]):
            raise ReaderError("GRO reader: unexpected records after the static coordinate set")
        rows = []
        for i, line in enumerate(lines[2:2 + n_atoms], start=1):
            if len(line) < 44:
                raise ReaderError(f"GRO reader: atom line {i} is too short")
            try:
                residue_number = int(line[0:5])
                atom_number = int(line[15:20])
                x, y, z = float(line[20:28]), float(line[28:36]), float(line[36:44])
            except ValueError as exc:
                raise ReaderError(f"GRO reader: malformed numeric fields on atom line {i}") from exc
            if not all(map(isfinite, (x, y, z))):
                raise ReaderError(f"GRO reader: nonfinite coordinate on atom line {i}")
            rows.append([x, y, z, residue_number, atom_number,
                         line[5:10].strip(), line[10:15].strip()])
        df = pd.DataFrame(rows, columns=["x", "y", "z", "residue_number", "atom_number",
                                         "residue_name", "atom_name"])
        form = table_form(
            df, dims, labels, "GRO",
            encoders_cfg=args.get("encoders", {}),
            row_labels=[f"atom{i}" for i in range(1, n_atoms + 1)],
            info_extra={"format": "GRO", "n_atoms": n_atoms, "box": box},
        )
        try:
            form.validate()
        except ValidationError as exc:
            raise ReaderError(f"GRO reader: {exc}") from exc
        return form
