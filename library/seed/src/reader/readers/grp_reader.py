"""GSEA .grp phenotype reader."""
from __future__ import annotations

from pathlib import Path

from src.core import Form
from src.reader.base import Reader
import pandas as pd

from src.reader.readers._gsea_common import parse_phenotype, phenotype_form
from src.reader.readers._table_common import table_form


class GrpReader(Reader):
    provider = 'operonsi-readers'
    """Reader for GSEA .grp gene-set files.

    The official layout is one gene-set name on the first line followed by
    one gene identifier per line.  GSEA also ships CLS-style phenotype
    ``.grp`` files; those keep working through the CLS parser.  Output is
    ``[gene, feature]`` with a single membership column.
    """
    parameters_file = 'grp_reader.GrpReader.parameters.json'
    definition = {
        'protocol_revision': '1.0',
        'required_assets': [],
        'data_formats': {'inputs': [],
         'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]},
        'protocol_version': 1,
     'id': 'GrpReader',
     'version': '1.0.1',
     'kind': 'reader',
     'title': 'Reader for GSEA .grp gene-set files',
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
     'description': 'Reader for GSEA .grp files: a gene-set list (first line is the set name, remaining lines are gene symbols) or a CLS-style phenotype file (first line "<n> <k>").\n'
                    '\n'
                    '    The layout is the same as CLS: counts, a ``#`` class-name line, then\n'
                    '    one class index per sample. Output is ``[sample, feature]`` with one\n'
                    '    encoded phenotype column.',
     'extensions': ['.grp'],
     'requires_siblings': [],
     'excludes_siblings': [],
     'handles_compression': False,
     'file_input': {'dims': ['gene', 'feature'],
                    'labels': {'gene': 'auto', 'feature': 'builtin'}}}


    @staticmethod
    def _looks_like_phenotype(path: Path) -> bool:
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            parts = stripped.split()
            return len(parts) == 2 and all(part.isdigit() for part in parts)
        return False

    @staticmethod
    def _parse_gene_set(path: Path):
        from src.core import ReaderError

        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ReaderError(f"GRP reader: cannot read {path}: {exc}") from exc
        lines = [line.strip() for line in text.splitlines()]
        lines = [line for line in lines if line and not line.startswith("#")]
        if not lines:
            raise ReaderError(f"GRP reader: no gene set name in {path}")
        name = lines[0].split()[0]
        genes = []
        seen = set()
        for line in lines[1:]:
            gene = line.split()[0]
            if gene in seen:
                continue
            seen.add(gene)
            genes.append(gene)
        if not genes:
            raise ReaderError(f"GRP reader: gene set {name!r} in {path} has no genes")
        return name, genes

    def probe(self, path, **args):
        if not self._looks_like_phenotype(path):
            name, genes = self._parse_gene_set(path)
            return {
                "file_bytes": Path(path).stat().st_size,
                "shape": (len(genes), 1),
                "dtype": "float32",
                "dense_bytes": len(genes) * 4,
                "set_name": name,
            }
        samples, classes, _ = parse_phenotype(path, "GRP")
        return {
            "file_bytes": Path(path).stat().st_size,
            "shape": (len(samples), 1),
            "dtype": "float32",
            "dense_bytes": len(samples) * 4,
        }

    def read(self, path: Path, dims: list, labels: dict, **args) -> Form:
        if self._looks_like_phenotype(path):
            return phenotype_form(path, dims, labels, args, "GRP")
        name, genes = self._parse_gene_set(path)
        frame = pd.DataFrame({"membership": [1.0] * len(genes)}, index=genes)
        form = table_form(frame, dims, labels, "GRP", args.get("encoders", {}))
        try:
            form.info["set_name"] = name
            form.info["n_genes"] = len(genes)
        except Exception:
            pass
        return form
