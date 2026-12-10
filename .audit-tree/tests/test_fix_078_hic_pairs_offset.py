"""FIX-078: ``_hic_utils.iter_pairs`` must honour the pairs column layout.

The 4DN pairs format interleaves the two loci
(``readID chrom1 pos1 chrom2 pos2 strand1 strand2 ...``), while Juicebox-style
files put ``strand1`` right after ``pos1``.  The parser used to unpack the
trailing six columns, so real 4DN records were mis-read and
``hic_pair_stats`` failed with ``no pairs found`` or a non-integer position.
"""

from __future__ import annotations

import gzip

import pytest

from src.core import StepError
from src.task.step.steps import _hic_utils as hic


def _write(tmp_path, text, name="pairs.txt"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_four_dn_rows_use_the_columns_header(tmp_path):
    path = _write(
        tmp_path,
        "## pairs format v1.0.0\n"
        "#columns: readID chrom1 pos1 chrom2 pos2 strand1 strand2 pair_type mapq1 mapq2\n"
        "275725\tchr1\t618317\tchr1\t10432996\t+\t-\tUU\t21\t60\n"
        "211881\tchr1\t634055\tchr1\t109762561\t-\t+\tUU\t10\t60\n",
    )
    assert list(hic.iter_pairs(path)) == [
        ("chr1", 618317, "chr1", 10432996),
        ("chr1", 634055, "chr1", 109762561),
    ]


def test_four_dn_rows_without_header_are_inferred(tmp_path):
    path = _write(
        tmp_path,
        "read1\tchr1\t100\tchr1\t200\t+\t-\tUU\t21\t60\n"
        "read2\tchr1\t150\tchr1\t900\t-\t+\tUU\t3\t60\n",
    )
    assert list(hic.iter_pairs(path)) == [
        ("chr1", 100, "chr1", 200),
        ("chr1", 150, "chr1", 900),
    ]


def test_juicebox_six_column_rows_still_parse(tmp_path):
    path = _write(tmp_path, "chr2\t5\t+\tchr2\t40\t-\n")
    assert list(hic.iter_pairs(path)) == [("chr2", 5, "chr2", 40)]


def test_gzipped_four_dn_file(tmp_path):
    path = tmp_path / "pairs.pairs.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("#columns: readID chrom1 pos1 chrom2 pos2 strand1 strand2\n")
        handle.write("r1\tchr3\t7\tchr3\t11\t+\t-\n")
    assert list(hic.iter_pairs(path)) == [("chr3", 7, "chr3", 11)]


def test_malformed_position_reports_line_number(tmp_path):
    path = _write(tmp_path, "## pairs format v1.0.0\nr1\tchr1\tNaN\tchr1\t9\t+\t-\n")
    with pytest.raises(StepError) as excinfo:
        list(hic.iter_pairs(path))
    assert "line 2" in str(excinfo.value)
