"""Cytogenetic band reader.

Reads the five-column UCSC cytoband table:
chrom, start, end, band name and stain."""
from __future__ import annotations

from pathlib import Path


from src.core import Form, ReaderError
from src.reader.base import Reader
import pandas as pd

from src.reader.readers._table_common import table_form

_FIELDS = ["chrom", "start", "end", "name", "stain"]


def _read_rows(path: Path) -> pd.DataFrame:
    """Parse the UCSC cytoband table without collapsing empty fields.

    UCSC files are tab separated and alternate/fix contig bands carry an empty
    band name, so splitting on whitespace shifts the stain column into the name
    column.  Tabs are preferred; plain whitespace is only a fallback for files
    that contain no tab at all.
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    if not lines:
        raise ReaderError(f"cytoband reader: {path} has no data rows")
    use_tabs = "\t" in lines[0]
    rows = []
    for line in lines:
        parts = line.split("\t") if use_tabs else line.split()
        if len(parts) < 5:
            parts = parts + [""] * (5 - len(parts))
        rows.append([p.strip() for p in parts[:5]])
    df = pd.DataFrame(rows, columns=_FIELDS)
    df["start"] = pd.to_numeric(df["start"], errors="coerce")
    df["end"] = pd.to_numeric(df["end"], errors="coerce")
    if df[["start", "end"]].isna().any().any():
        raise ReaderError(f"cytoband reader: non-numeric coordinates in {path}")
    df["name"] = df["name"].fillna("").astype(str)
    df["stain"] = df["stain"].fillna("").astype(str)
    return df


class CytobandReader(Reader):
    provider = 'operonsi-readers'
    """Cytogenetic band reader."""
    parameters_file = 'cytoband_reader.CytobandReader.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'CytobandReader',
     'version': '1.0.1',
     'kind': 'reader',
     'title': 'Cytogenetic band reader',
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
     'description': 'Cytogenetic band reader.',
     'extensions': ['.cytoband'],
     'requires_siblings': [],
     'excludes_siblings': [],
     'handles_compression': False,
     'file_input': {'dims': ['region', 'field'], 'labels': {'region': 'auto', 'field': 'builtin'}}}


    def read(self, path: Path, dims: list, labels: dict, **args) -> Form:
        if len(dims) != 2:
            raise ReaderError(f"cytoband reader requires exactly two dims, got {dims}")
        df = _read_rows(path)
        return table_form(
            df, dims, labels, "cytoband",
            encoders_cfg=args.get("encoders") or {},
        )
