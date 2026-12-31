"""PNG raster image reader."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from src.core import Form, ReaderError
from src.core.numeric import compact_numeric
from src.reader.base import Reader
from src.reader.readers._labels import unique_labels


class PngReader(Reader):
    """Read a PNG image as a rows by columns numeric matrix."""
    provider = 'operonsi-readers'
    parameters_file = 'png_reader.PngReader.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
        'id': 'PngReader',
        'version': '1.0.0',
        'kind': 'reader',
        'title': 'Reader for PNG raster images',
        'category': 'Data',
        'contracts': {'version': 1,
                      'inputs': [],
                      'output': {'version': 1,
                                 'numeric': True,
                                 'info': {'missing_code': {'type': ['number', 'null']},
                                          'format': {'type': 'string', 'optional': True},
                                          'mode': {'type': 'string', 'optional': True}},
                                 'dims': [],
                                 'labels': [],
                                 'parallel': [],
                                 'ndim': 2,
                                 'axis_fields': [],
                                 'info_open': False}},
        'resources': {'memory_modes': ['full'], 'supports_cuda': False},
        'dependencies': ['Pillow'],
        'description': ('Read a PNG image as a rows by columns matrix of pixel '
                        'intensities. Colour images are converted to 8-bit '
                        'luminance; 8-bit and 16-bit greyscale values are kept.'),
        'extensions': ['.png'],
        'requires_siblings': [],
        'excludes_siblings': [],
        'handles_compression': False,
        'file_input': {'dims': ['row', 'column'], 'labels': {'row': 'auto', 'column': 'auto'}},
    }

    def read(self, path: Path, dims: list, labels: dict, **args):
        if len(dims) != 2:
            raise ReaderError(f"PNG reader requires exactly two dims, got {dims}")
        try:
            from PIL import Image
        except ImportError as exc:
            raise ReaderError("PNG reader: Pillow is not installed in this environment") from exc
        path = Path(path)
        try:
            with Image.open(path) as image:
                image.load()
                mode = image.mode
                if mode in ("L", "I", "I;16", "I;16B", "I;16L", "F"):
                    array = np.asarray(image, dtype=np.float64)
                elif mode in ("1",):
                    array = np.asarray(image.convert("L"), dtype=np.float64)
                else:
                    array = np.asarray(image.convert("L"), dtype=np.float64)
                size = image.size
                fmt = image.format or "PNG"
        except (OSError, ValueError) as exc:
            raise ReaderError(f"PNG reader: cannot read {path}: {exc}") from exc
        if array.ndim != 2:
            raise ReaderError(f"PNG reader: expected a 2D raster, got ndim={array.ndim}")
        rows, columns = array.shape
        if rows < 1 or columns < 1:
            raise ReaderError(f"PNG reader: empty raster {rows}x{columns}")
        data = compact_numeric(array)
        final = {
            dims[0]: unique_labels([str(i + 1) for i in range(data.shape[0])], dims[0], "png"),
            dims[1]: unique_labels([str(i + 1) for i in range(data.shape[1])], dims[1], "png"),
        }
        return Form(data=data, dims=list(dims), labels=final,
                    info={"missing_code": np.nan, "format": str(fmt), "mode": str(mode),
                          "width": int(size[0]), "height": int(size[1])})
