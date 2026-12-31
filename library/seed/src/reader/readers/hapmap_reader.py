"""HapMap genotype table reader."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from src.core import Form, ReaderError
from src.reader.base import Reader
from src.reader.readers._sequencing import open_text
from src.reader.readers._table_common import table_form


_METADATA_COLUMNS = {
    "rs", "rsid", "alleles", "chrom", "pos", "strand", "assembly",
    "center", "protlsid", "assaylsid", "panellsid", "qccode",
}


class HapmapReader(Reader):
    provider = 'operonsi-readers'
    """HapMap genotype table, returned as variant x sample dosage."""
    parameters_file = 'hapmap_reader.HapmapReader.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'HapmapReader',
     'version': '1.0.2',
     'kind': 'reader',
     'title': 'HapMap genotype table, returned as variant x sample dosage',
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
     'description': 'HapMap genotype table, returned as variant x sample dosage.',
     'extensions': ['.hapmap'],
     'requires_siblings': [],
     'excludes_siblings': [],
     'handles_compression': True,
     'file_input': {'dims': ['variant', 'sample'], 'labels': {'variant': 'auto', 'sample': 'auto'},
                   'compression': ['.gz', '.bz2', '.xz']}}


    def read(self, path: Path, dims: list, labels: dict, **args) -> Form:
        try:
            with open_text(path) as stream:
                frame = pd.read_csv(stream, sep=r"\s+", header=None)
        except Exception as exc:
            raise ReaderError(f"HapMap reader: cannot parse {path}: {exc}") from exc
        if frame.shape[0] == 0:
            raise ReaderError("HapMap reader: empty table")
        has_header = bool(args.get("has_header", True))
        id_col = int(args.get("id_column", 0))
        if has_header:
            header = [str(v).strip() for v in frame.iloc[0].tolist()]
            frame = frame.iloc[1:].reset_index(drop=True)
        else:
            header = [f"c{i}" for i in range(frame.shape[1])]
        allele_col = next((i for i, name in enumerate(header) if name.lower() == "alleles"), None)
        if "first_sample_column" in args:
            first_sample = int(args["first_sample_column"])
        else:
            # Metadata prefixes run to the last known marker (``QCcode`` in both
            # legacy and Phase-3 files); Phase-3 inserts an ``alleles`` column.
            first_sample = id_col + 1
            while (first_sample < len(header)
                   and header[first_sample].strip().lower().rstrip("#").replace(" ", "")
                   in _METADATA_COLUMNS):
                first_sample += 1
        if id_col >= len(header) or first_sample > len(header):
            raise ReaderError("HapMap reader: id_column/first_sample_column out of range")
        sample_ids = header[first_sample:]
        if not sample_ids:
            raise ReaderError("HapMap reader: no sample genotype columns")
        variants = frame.iloc[:, id_col].astype(str).tolist()
        gt = frame.iloc[:, first_sample:].astype(str)
        declared = (frame.iloc[:, allele_col].astype(str).tolist()
                    if allele_col is not None else [None] * len(frame))
        data = np.full((len(frame), len(sample_ids)), np.nan, dtype=np.float64)
        reference_source = "alleles" if allele_col is not None else "first_genotype"
        for i in range(len(frame)):
            row = gt.iloc[i].tolist()
            alleles = []
            ref = None
            if allele_col is not None:
                alleles = [part.strip().upper() for part in str(declared[i]).split("/")
                           if part.strip() and part.strip() != "-"]
                ref = alleles[0] if alleles else None
            if ref is None:
                # Legacy files carry no allele column: infer the reference from
                # the first non-missing genotype, which is what this reader
                # historically did.  UCSC-style files with an ``alleles`` column
                # must not use this inference (see FIX-072).
                for value in row:
                    text = str(value).strip()
                    if len(text) == 2 and "N" not in text.upper() and "-" not in text:
                        ref = text[0].upper()
                        break
            if ref is None:
                continue
            allowed = set(alleles) or None
            for j, value in enumerate(row):
                text = str(value).strip()
                if len(text) != 2 or "N" in text.upper() or "-" in text:
                    continue
                letters = text.upper()
                if allowed is not None and any(letter not in allowed for letter in letters):
                    continue
                data[i, j] = float((letters[0] != ref) + (letters[1] != ref))
        df = pd.DataFrame(data, columns=sample_ids)
        return table_form(
            df, dims, labels, "HapMap",
            encoders_cfg=args.get("encoders") or {},
            row_labels=variants,
            info_extra={"format": "HapMap", "genotype_encoding": "non_reference_allele_count",
                        "reference_source": reference_source},
        )
