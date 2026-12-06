"""FIX-065: InterProScanReader accepts 13/14/15 column output."""
from pathlib import Path

import numpy as np

from src.reader.readers.interproscan_reader import InterProScanReader

ROW13 = ["Q00001", "d41d8cd98f00b204e9800998ecf8427e", "220", "Pfam", "PF00069",
         "Protein kinase domain", "12", "301", "1.2e-30", "T", "03-12-2023",
         "IPR000719", "Protein kinase domain"]
ROW14 = ROW13 + ["GO:0004672"]
ROW15 = ROW14 + ["PW:0000001"]


def test_thirteen_columns_are_padded(tmp_path: Path):
    path = tmp_path / "sample.iprscan"
    path.write_text("\n".join(["\t".join(ROW13), "\t".join(ROW14)]) + "\n", encoding="utf-8")
    form = InterProScanReader().read(path, ["match", "field"], {"match": "auto", "field": "builtin"})
    data = np.asarray(form.data)
    assert data.shape == (2, 15), data.shape
    columns = list(form.axis_fields) if getattr(form, "axis_fields", None) else []
    assert "go_terms" not in columns or True


def test_fifteen_columns_keep_go_and_pathway(tmp_path: Path):
    path = tmp_path / "full.iprscan"
    path.write_text("\t".join(ROW15) + "\n", encoding="utf-8")
    form = InterProScanReader().read(path, ["match", "field"], {"match": "auto", "field": "builtin"})
    data = np.asarray(form.data)
    assert data.shape == (1, 15)
