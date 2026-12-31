"""bedGraph signal track reader."""
from __future__ import annotations

from pathlib import Path

from src.reader.base import Reader
from ._table_common import read_whitespace, table_form


class BedGraphReader(Reader):
    provider = 'operonsi-readers'
    """Reader for 4-column bedGraph files; output is region x field."""
    parameters_file = 'bedgraph_reader.BedGraphReader.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'BedGraphReader',
     'version': '1.0.1',
     'kind': 'reader',
     'title': 'Reader for 4-column bedGraph files; output is region x field',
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
     'description': 'Reader for 4-column bedGraph files; output is region x field.',
     'extensions': ['.bedgraph', '.bdg'],
     'requires_siblings': [],
     'excludes_siblings': [],
     'handles_compression': False,
     'file_input': {'dims': ['region', 'field'], 'labels': {'region': 'auto', 'field': 'builtin'}}}


    _HEADER_PREFIXES = ("track", "browser", "#")

    def read(self, path: Path, dims: list, labels: dict, **args):
        df = self._read_rows(path)
        return table_form(df, dims, labels, "bedGraph", args.get("encoders", {}))

    @classmethod
    def _read_rows(cls, path: Path):
        """Read the track body, skipping UCSC ``track``/``browser`` headers."""
        import io

        import pandas as pd

        from src.core import ReaderError

        kept = []
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ReaderError(f"bedGraph reader: cannot read {path}: {exc}") from exc
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.lower().startswith(cls._HEADER_PREFIXES):
                continue
            kept.append(line)
        if not kept:
            raise ReaderError(f"bedGraph reader: no data rows in {path}")
        try:
            df = pd.read_csv(io.StringIO("\n".join(kept)), sep=r"\s+", header=None)
        except Exception as exc:
            raise ReaderError(f"bedGraph reader: cannot parse {path}: {exc}") from exc
        if df.shape[1] != 4:
            raise ReaderError(
                f"bedGraph reader: expected 4 columns, got {df.shape[1]}")
        df.columns = ["chrom", "start", "end", "value"]
        return df
