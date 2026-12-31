"""Generic HDF5 2D dataset reader."""
from __future__ import annotations

from pathlib import Path

import h5py
import numpy as np

from src.core import Form, ReaderError
from src.reader.base import Reader
from src.reader.readers._array_values import numeric_matrix, require_axes


class H5Reader(Reader):
    provider = 'operonsi-readers'
    """Read a 2D numeric dataset from an .hdf5 file."""
    parameters_file = 'h5_reader.H5Reader.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'H5Reader',
     'version': '1.0.0',
     'kind': 'reader',
     'title': 'Read a 2D numeric dataset from an .hdf5 file',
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
     'description': 'Read a 2D numeric dataset from an .hdf5 file.',
     'extensions': ['.hdf5'],
     'requires_siblings': [],
     'excludes_siblings': [],
     'handles_compression': False,
     'file_input': {'dims': ['sample', 'feature'], 'labels': {'sample': 'auto', 'feature': 'auto'}}}


    def read(self, path: Path, dims: list, labels: dict, **args) -> Form:
        require_axes(dims, "HDF5")
        sample_dim, feature_dim = dims
        wanted = args.get("dataset")
        if wanted is not None and not isinstance(wanted, str):
            raise ReaderError("HDF5 reader: dataset must be a string")
        try:
            with h5py.File(path, "r") as fh:
                if not wanted:
                    candidates = []

                    def visit(name, obj):
                        if isinstance(obj, h5py.Dataset) and obj.ndim == 2 and obj.dtype.kind in "fiu":
                            candidates.append((obj.size, name))

                    fh.visititems(visit)
                    if not candidates:
                        raise ReaderError("HDF5 reader: no 2D numeric dataset found")
                    _, wanted = max(candidates, key=lambda item: item[0])
                if wanted not in fh:
                    raise ReaderError(f"HDF5 reader: dataset {wanted!r} not found")
                ds = fh[wanted]
                if not isinstance(ds, h5py.Dataset) or ds.ndim != 2:
                    raise ReaderError(f"HDF5 reader: {wanted!r} is not a 2D dataset")
                data = numeric_matrix(np.asarray(ds), "HDF5")
                dataset_name = ds.name
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ReaderError(f"HDF5 reader: cannot read dataset: {exc}") from exc
        n_samples, n_features = data.shape
        return Form(
            data=data,
            dims=[sample_dim, feature_dim],
            labels={
                sample_dim: {str(i): i for i in range(n_samples)},
                feature_dim: {str(i): i for i in range(n_features)},
            },
            info={"missing_code": np.nan, "dataset": dataset_name},
        )
