"""FIX-043: alignment readers must declare and expose sequence-level info."""

from pathlib import Path

import numpy as np

from src.reader.readers.clustal_reader import ClustalReader

ALN = """CLUSTAL W (1.83) multiple sequence alignment

seq1    MKTAYIAKQR
seq2    MKTAYIAKQR
seq3    MKSAYIAKQ-
       *** ********

"""


def _write(path: Path) -> Path:
    path.write_text(ALN, encoding="utf-8")
    return path


def test_clustal_info_declares_representation():
    declared = ClustalReader.definition["contracts"]["output"]["info"]
    assert declared["representation"]["const"] == "sequence_codes"
    assert "sequences" in declared
    assert ClustalReader.definition["contracts"]["output"]["info_open"] is True


def test_clustal_exposes_sequences_for_downstream(tmp_path):
    reader = ClustalReader()
    form = reader.read(_write(tmp_path / "x.aln"), ["sequence", "position"],
                       {"sequence": "auto", "position": "auto"})
    assert form.info["representation"] == "sequence_codes"
    assert form.info["sequences"] == ["MKTAYIAKQR", "MKTAYIAKQR", "MKSAYIAKQ-"]
    assert np.isnan(form.data[2, -1])
