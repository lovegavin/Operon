"""XYZ Cartesian coordinate reader."""
from __future__ import annotations

from math import isfinite
from pathlib import Path

import pandas as pd

from src.core import Form, ReaderError, ValidationError
from src.reader.base import Reader
from src.reader.readers._table_common import table_form


# (atomic number, standard or conventional atomic weight). Meija et al.,
# doi:10.1515/pac-2015-0305, tables 1 and 3. XYZ gives no isotope abundance.
_ELEMENTS = {
    "H": (1, 1.008), "He": (2, 4.002602), "Li": (3, 6.94), "Be": (4, 9.0121831),
    "B": (5, 10.81), "C": (6, 12.011), "N": (7, 14.007), "O": (8, 15.999),
    "F": (9, 18.998403163), "Ne": (10, 20.1797), "Na": (11, 22.98976928), "Mg": (12, 24.305),
    "Al": (13, 26.9815385), "Si": (14, 28.085), "P": (15, 30.973761998), "S": (16, 32.06),
    "Cl": (17, 35.45), "Ar": (18, 39.948), "K": (19, 39.0983), "Ca": (20, 40.078),
    "Sc": (21, 44.955908), "Ti": (22, 47.867), "V": (23, 50.9415), "Cr": (24, 51.9961),
    "Mn": (25, 54.938044), "Fe": (26, 55.845), "Co": (27, 58.933194), "Ni": (28, 58.6934),
    "Cu": (29, 63.546), "Zn": (30, 65.38), "Ga": (31, 69.723), "Ge": (32, 72.630),
    "As": (33, 74.921595), "Se": (34, 78.971), "Br": (35, 79.904), "Kr": (36, 83.798),
    "Rb": (37, 85.4678), "Sr": (38, 87.62), "Y": (39, 88.90584), "Zr": (40, 91.224),
    "Nb": (41, 92.90637), "Mo": (42, 95.95), "Ru": (44, 101.07), "Rh": (45, 102.90550),
    "Pd": (46, 106.42), "Ag": (47, 107.8682), "Cd": (48, 112.414), "In": (49, 114.818),
    "Sn": (50, 118.710), "Sb": (51, 121.760), "Te": (52, 127.60), "I": (53, 126.90447),
    "Xe": (54, 131.293), "Cs": (55, 132.90545196), "Ba": (56, 137.327), "La": (57, 138.90547),
    "Ce": (58, 140.116), "Pr": (59, 140.90766), "Nd": (60, 144.242), "Sm": (62, 150.36),
    "Eu": (63, 151.964), "Gd": (64, 157.25), "Tb": (65, 158.92535), "Dy": (66, 162.500),
    "Ho": (67, 164.93033), "Er": (68, 167.259), "Tm": (69, 168.93422), "Yb": (70, 173.054),
    "Lu": (71, 174.9668), "Hf": (72, 178.49), "Ta": (73, 180.94788), "W": (74, 183.84),
    "Re": (75, 186.207), "Os": (76, 190.23), "Ir": (77, 192.217), "Pt": (78, 195.084),
    "Au": (79, 196.966569), "Hg": (80, 200.592), "Tl": (81, 204.38), "Pb": (82, 207.2),
    "Bi": (83, 208.98040), "Th": (90, 232.0377), "Pa": (91, 231.03588), "U": (92, 238.02891),
}


class XyzReader(Reader):
    provider = 'operonsi-readers'
    """XYZ reader, one row per atom."""
    parameters_file = 'xyz_reader.XyzReader.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'XyzReader',
     'version': '1.0.0',
     'kind': 'reader',
     'title': 'XYZ reader, one row per atom',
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
     'description': 'XYZ reader, one row per atom.',
     'extensions': ['.xyz'],
     'requires_siblings': [],
     'excludes_siblings': [],
     'handles_compression': False,
     'file_input': {'dims': ['atom', 'feature'], 'labels': {'atom': 'auto', 'feature': 'builtin'}}}


    def read(self, path: Path, dims: list, labels: dict, **args) -> Form:
        if (not isinstance(dims, (list, tuple)) or not all(isinstance(k, str) for k in dims)
                or not isinstance(labels, dict)):
            raise ReaderError("XYZ reader: invalid dimension or label declaration")
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError) as exc:
            raise ReaderError(f"XYZ reader: cannot read {path}: {exc}") from exc
        if len(lines) < 2:
            raise ReaderError("XYZ reader: missing atom count or comment")
        try:
            n_atoms = int(lines[0].strip())
        except ValueError as exc:
            raise ReaderError("XYZ reader: invalid atom count") from exc
        if n_atoms <= 0 or len(lines) < 2 + n_atoms:
            raise ReaderError("XYZ reader: truncated atom block")
        if any(line.strip() for line in lines[2 + n_atoms:]):
            raise ReaderError("XYZ reader: unexpected records after the static coordinate set")
        rows = []
        for i, line in enumerate(lines[2:2 + n_atoms], start=1):
            parts = line.split()
            if len(parts) < 4:
                raise ReaderError(f"XYZ reader: malformed atom line {i}")
            symbol = parts[0].capitalize()
            if symbol not in _ELEMENTS:
                raise ReaderError(f"XYZ reader: no standard weight for {parts[0]!r} on atom line {i}")
            try:
                x, y, z = (float(v) for v in parts[1:4])
            except ValueError as exc:
                raise ReaderError(f"XYZ reader: invalid coordinate on atom line {i}") from exc
            if not all(map(isfinite, (x, y, z))):
                raise ReaderError(f"XYZ reader: nonfinite coordinate on atom line {i}")
            rows.append([x, y, z, *_ELEMENTS[symbol]])
        df = pd.DataFrame(rows, columns=["x", "y", "z", "atomic_number", "atomic_mass"])
        form = table_form(
            df, dims, labels, "XYZ",
            encoders_cfg=args.get("encoders", {}),
            row_labels=[f"atom{i}" for i in range(1, n_atoms + 1)],
            info_extra={"format": "XYZ", "comment": lines[1].strip(), "n_atoms": n_atoms},
        )
        try:
            form.validate()
        except ValidationError as exc:
            raise ReaderError(f"XYZ reader: {exc}") from exc
        return form
