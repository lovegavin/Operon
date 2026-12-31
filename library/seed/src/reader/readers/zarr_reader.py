"""Zarr array reader (2-D numeric arrays)."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from src.core import Form, ReaderError
from src.reader.base import Reader
from src.reader.readers._array_values import numeric_matrix, require_axes
from src.reader.readers._labels import unique_labels


class ZarrReader(Reader):
    provider = 'operonsi-readers'
    """Read a two-dimensional numeric Zarr array or group member."""
    parameters_file = 'zarr_reader.ZarrReader.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'ZarrReader',
     'version': '1.0.0',
     'kind': 'reader',
     'title': 'Read a two-dimensional numeric Zarr array or group member',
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
     'description': 'Read a two-dimensional numeric Zarr array or group member.',
     'extensions': ['.zarr'],
     'requires_siblings': [],
     'excludes_siblings': [],
     'handles_compression': False,
     'file_input': {'dims': ['sample', 'feature'], 'labels': {'sample': 'auto', 'feature': 'builtin'}}}


    def read(self, path: Path, dims: list, labels: dict, **args) -> Form:
        require_axes(dims, "Zarr")
        key = args.get("array")
        if key is not None and not isinstance(key, str):
            raise ReaderError("Zarr reader: array must be a string")
        try:
            import zarr
        except ImportError as exc:
            raise ReaderError("Zarr reader: zarr is required") from exc
        try:
            obj = zarr.open(str(path), mode="r")
            if hasattr(obj, "shape"):
                if key not in (None, "", "/"):
                    raise ReaderError(f"Zarr reader: array {key!r} not found at root")
                array = obj
            else:
                if key is None:
                    keys = list(obj.array_keys())
                    if len(keys) != 1:
                        raise ReaderError(
                            f"Zarr reader: group has {len(keys)} arrays; pass 'array' to choose one"
                        )
                    key = keys[0]
                try:
                    array = obj[key]
                except KeyError as exc:
                    raise ReaderError(f"Zarr reader: array {key!r} not found") from exc
                if not hasattr(array, "shape"):
                    raise ReaderError(f"Zarr reader: array {key!r} not found")
            data = numeric_matrix(np.asarray(array[:]), "Zarr")
        except ReaderError:
            raise
        except Exception as exc:
            raise ReaderError(f"Zarr reader: cannot read array: {exc}") from exc
        final = {}
        for axis, field, size in zip(dims, ("rows", "columns"), data.shape, strict=True):
            values = array.attrs[field] if field in array.attrs else list(range(size))
            if (not isinstance(values, list) or len(values) != size
                    or any(not isinstance(v, (int, float, str)) or not str(v).strip()
                           or (isinstance(v, float) and not np.isfinite(v)) for v in values)):
                raise ReaderError("Zarr reader: row/column labels do not match the array shape")
            final[axis] = unique_labels(values, axis, "Zarr")
        return Form(
            data=data, dims=list(dims), labels=final,
            info={"format": "Zarr", "missing_code": np.nan, "array": key or "/"},
        )
