"""FIX-074: PLINK .tped files that store nucleotide alleles must be readable."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.reader.readers.tped_reader import TpedReader


def _write(tmp_path, tped_lines, tfam_lines):
    tped = tmp_path / "cohort.tped.gz"
    import gzip

    with gzip.open(tped, "wt", encoding="utf-8") as stream:
        stream.write("\n".join(tped_lines) + "\n")
    (tmp_path / "cohort.tfam").write_text("\n".join(tfam_lines) + "\n", encoding="utf-8")
    return tped


def test_nucleotide_alleles_are_counted(tmp_path):
    tped = _write(
        tmp_path,
        ["10 rs1 0 100 A A A G G G", "10 rs2 0 200 C C 0 0 C T"],
        ["F1 s1 0 0 1 -9", "F1 s2 0 0 2 -9", "F1 s3 0 0 1 -9"],
    )
    form = TpedReader().read(tped, ["variant", "sample"], {"variant": "builtin", "sample": "builtin"})
    assert form.data.shape == (2, 3)
    np.testing.assert_allclose(form.data[0], [2.0, 1.0, 0.0])
    np.testing.assert_allclose(form.data[1], [2.0, np.nan, 1.0])
    assert form.info["coding"].startswith("nucleotide")
    assert form.labels["sample"] == {"s1": 0, "s2": 1, "s3": 2}


def test_numeric_codes_still_supported(tmp_path):
    tped = _write(tmp_path, ["10 rs1 0 100 1 2 2 2"], ["F1 s1 0 0 1 -9", "F1 s2 0 0 2 -9"])
    form = TpedReader().read(tped, ["variant", "sample"], {"variant": "builtin", "sample": "builtin"})
    np.testing.assert_allclose(form.data[0], [1.0, 0.0])
    assert form.info["coding"].startswith("numeric")


def test_triallelic_nucleotide_variant_is_refused(tmp_path):
    tped = _write(tmp_path, ["10 rs1 0 100 A A A C G T"], ["F1 s1 0 0 1 -9", "F1 s2 0 0 2 -9", "F1 s3 0 0 1 -9"])
    import pytest

    with pytest.raises(Exception, match="only biallelic"):
        TpedReader().read(tped, ["variant", "sample"], {"variant": "builtin", "sample": "builtin"})
