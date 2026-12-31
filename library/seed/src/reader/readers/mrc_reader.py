"""MRC/CCP4 electron microscopy volume reader."""
from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

from src.core import Form, ReaderError
from src.reader.base import Reader
from src.reader.readers._array_values import numeric_matrix, require_axes

_MODES = {0: ("i1", "int8"), 1: ("i2", "int16"), 2: ("f4", "float32"),
          6: ("u2", "uint16"), 12: ("f2", "float16")}

_LAYOUTS = {
    "ccp4": {"origin": 196, "machst": 212, "rms": 216, "nlabl": 220,
             "label": 224, "exttyp": 104, "nversion": 108},
    "mrc2014": {"origin": 124, "machst": 140, "rms": 144, "nlabl": 148,
                "label": 152, "exttyp": 116, "nversion": 120},
}


def _layout(raw: bytes) -> str:
    if raw[208:212] == b"MAP ":
        return "ccp4"
    if raw[136:140] == b"MAP ":
        return "mrc2014"
    raise ReaderError("MRC reader: missing MAP identifier")


def _plausible(order: str, raw: bytes):
    try:
        nx, ny, nz, mode = struct.unpack(order + "4i", raw[:16])
    except struct.error:
        return None
    if not (1 <= nx <= 2 ** 20 and 1 <= ny <= 2 ** 20 and 1 <= nz <= 2 ** 20):
        return None
    if mode not in _MODES:
        return None
    nsymbt = struct.unpack(order + "i", raw[92:96])[0]
    if nsymbt < 0:
        return None
    return nx, ny, nz, mode


def _detect_order(raw: bytes, layout: str):
    stamp = raw[_LAYOUTS[layout]["machst"]:_LAYOUTS[layout]["machst"] + 4]
    if stamp[:2] in (b"DD", b"DA"):
        return "<"
    if stamp[:2] == bytes((0x11, 0x11)):
        return ">"
    raise ReaderError("MRC reader: invalid machine stamp")


def _integer(args, key, default):
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ReaderError(f"MRC reader: {key} must be an integer")
    return int(value)


class MrcReader(Reader):
    provider = 'operonsi-readers'
    """Read MRC/CCP4 volumes as a slice by flattened-voxel matrix."""
    parameters_file = 'mrc_reader.MrcReader.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'MrcReader',
     'version': '1.0.0',
     'kind': 'reader',
     'title': 'Read an MRC/CCP4 volume',
     'category': 'Data',
     'contracts': {'version': 1,
                   'inputs': [],
                   'output': {'version': 1,
                              'numeric': True,
                              'info': {'missing_code': {'type': ['number', 'null']}},
                              'dims': [],
                              'labels': [],
                              'parallel': [],
                              'ndim': 2,
                              'axis_fields': [],
                              'info_open': True}},
     'resources': {'memory_modes': ['full'], 'supports_cuda': False},
     'description': ('Read an MRC/CCP4 electron-microscopy volume as a matrix of '
                     'slices by flattened in-plane voxels, preserving the header '
                     'geometry and voxel size.'),
     'extensions': ['.mrc', '.mrcs'],
     'requires_siblings': [],
     'excludes_siblings': [],
     'handles_compression': False,
     'file_input': {'dims': ['slice', 'voxel'],
                    'labels': {'slice': 'auto', 'voxel': 'builtin'}}}

    def read(self, path: Path, dims: list, labels: dict, **args) -> Form:
        require_axes(dims, "MRC")
        try:
            with path.open("rb") as stream:
                return self._read_array(stream, dims, args)
        except OSError as exc:
            raise ReaderError(f"MRC reader: cannot read {path}: {exc}") from exc

    @staticmethod
    def _read_array(stream, dims, args):
        header = stream.read(1024)
        if len(header) < 1024:
            raise ReaderError(
                f"MRC reader: file is {len(header)} bytes, smaller than the 1024-byte header"
            )
        file_size = stream.seek(0, 2)
        layout = _layout(header)
        offsets = _LAYOUTS[layout]
        order = _detect_order(header, layout)
        dims_hdr = _plausible(order, header)
        if dims_hdr is None:
            raise ReaderError("MRC reader: header dimensions or mode are not valid")
        nx, ny, nz, mode = dims_hdr
        nsymbt = struct.unpack(order + "i", header[92:96])[0]
        dtype_code, mode_name = _MODES[mode]
        itemsize = np.dtype(dtype_code).itemsize
        data_offset = 1024 + nsymbt
        slice_bytes = nx * ny * itemsize
        expected = data_offset + slice_bytes * nz
        if expected > file_size:
            raise ReaderError(
                f"MRC reader: header describes {nx}x{ny}x{nz} with mode {mode} "
                f"({expected} bytes) but the file has {file_size} bytes"
            )
        if expected < file_size:
            raise ReaderError("MRC reader: trailing data after the declared frame array")
        start = _integer(args, "slice_start", 0)
        stop = nz if args.get("slice_stop") is None else _integer(args, "slice_stop", nz)
        if start < 0 or stop <= start or stop > nz:
            raise ReaderError(
                f"MRC reader: slice range {start}..{stop} is outside 0..{nz}"
            )
        count = stop - start
        max_cells = _integer(args, "max_cells", 4000000)
        if max_cells < 1:
            raise ReaderError("MRC reader: max_cells must be positive")
        cells = count * ny * nx
        if cells > max_cells:
            raise ReaderError(
                f"MRC reader: {count} slices x {nx} x {ny} is {cells} voxels, above "
                f"max_cells={max_cells}; narrow the slice range or raise max_cells"
            )
        indices = struct.unpack_from(order + "3i", header, 16)
        axes = struct.unpack_from(order + "3i", header, 64)
        ispg = struct.unpack_from(order + "i", header, 88)[0]
        if sorted(axes) != [1, 2, 3]:
            raise ReaderError("MRC reader: invalid axis mapping")
        maxima = struct.unpack(order + "3i", header[28:40])
        cella = struct.unpack(order + "3f", header[40:52])
        cellb = struct.unpack(order + "3f", header[52:64])
        origin = struct.unpack(order + "3f", header[offsets["origin"]:offsets["origin"] + 12])
        machst = header[offsets["machst"]:offsets["machst"] + 4]
        rms = struct.unpack(order + "f", header[offsets["rms"]:offsets["rms"] + 4])[0]
        nlabl = struct.unpack(order + "i", header[offsets["nlabl"]:offsets["nlabl"] + 4])[0]
        if (ispg < 0 or min(maxima) < 0 or min(cella) < 0
                or not np.isfinite((*cella, *cellb, *origin, rms)).all()):
            raise ReaderError("MRC reader: invalid header geometry or statistics")
        if 401 <= ispg <= 630 and (not maxima[2] or nz % maxima[2]):
            raise ReaderError("MRC reader: inconsistent volume stack dimensions")
        label_bytes = header[offsets["label"]:offsets["label"] + 800]
        header_labels = [label_bytes[i:i+80].split(b"\x00")[0].decode("utf-8", "replace").strip()
                         for i in range(0, 800, 80)]
        if not 0 <= nlabl <= 10 or any(bool(text) != (i < nlabl) for i, text in enumerate(header_labels)):
            raise ReaderError("MRC reader: inconsistent label count")
        voxel_size = [float(cella[i] / maxima[i]) if maxima[i] > 0 else float("nan")
                      for i in range(3)]
        stream.seek(data_offset + start * slice_bytes)
        payload = stream.read(count * slice_bytes)
        if len(payload) != count * slice_bytes:
            raise ReaderError("MRC reader: incomplete frame data")
        data = np.frombuffer(payload, dtype=np.dtype(order + dtype_code))
        matrix = numeric_matrix(data.reshape(count, ny * nx), "MRC")
        slice_labels = {str(start + i): i for i in range(count)}
        voxel_labels = {str(i): i for i in range(ny * nx)}
        out = Form(
            data=matrix,
            dims=list(dims),
            labels={dims[0]: slice_labels, dims[1]: voxel_labels},
            info={"missing_code": np.nan, "format": "MRC", "layout": layout,
                  "byte_order": "little" if order == "<" else "big",
                  "nx": nx, "ny": ny, "nz": nz, "mode": mode, "mode_name": mode_name,
                  "voxel_size": voxel_size, "cella": list(cella), "cellb": list(cellb),
                  "origin": list(origin), "ispg": ispg,
                  "nxstart": indices[0], "nystart": indices[1], "nzstart": indices[2],
                  "mx": maxima[0], "my": maxima[1], "mz": maxima[2],
                  "mapc": axes[0], "mapr": axes[1], "maps": axes[2],
                  "machine_stamp": machst.hex(),
                  "nsymbt": nsymbt, "rms": float(rms), "nlabl": nlabl,
                  "label": header_labels[0], "slice_start": start,
                  "slice_stop": stop},
        )
        if nlabl > 1:
            out.info["header_labels"] = header_labels[:nlabl]
        out.validate()
        return out
