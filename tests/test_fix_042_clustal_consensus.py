from pathlib import Path

import numpy as np

from src.reader.readers.clustal_reader import ClustalReader

FIXTURE = """CLUSTAL W (1.83) multiple sequence alignment

seq1        ACGTACGT--ACGT
seq2        ACGTACGT--ACGT
seq3        ACGTACGTGGACGT
                  ******..  **

seq1        AAAA
seq2        AAAA
seq3        AAAA
            ****
"""


def _read(tmp_path: Path):
    p = tmp_path / "sample.aln"
    p.write_text(FIXTURE, encoding="utf-8")
    return ClustalReader().read(p, ["sequence", "position"], {"sequence": "builtin", "position": "auto"})


def test_consensus_lines_are_not_records(tmp_path):
    form = _read(tmp_path, )
    data = np.asarray(form.data)
    assert data.shape == (3, 18)
    assert len(form.labels["sequence"]) == 3


def test_columns_and_characters_decode(tmp_path):
    form = _read(tmp_path)
    data = np.asarray(form.data)
    assert data[0, 0] == 0  # A
    assert data[0, 1] == 1  # C
    assert np.isnan(data[0, 8]) and np.isnan(data[0, 9])  # gaps stay missing
    assert data[2, 8] == 2 and data[2, 9] == 2  # G
