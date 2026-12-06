"""FIX-072: HapMap reader must take the reference from the ``alleles`` column."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.reader.readers.hapmap_reader import HapmapReader


def _write(tmp_path, text):
    path = tmp_path / "t.txt"
    path.write_text(text, encoding="ascii")
    return path


def test_phase3_alleles_column_sets_reference_and_sample_start(tmp_path):
    text = (
        "rs# alleles chrom pos strand assembly# center protLSID assayLSID panelLSID QCcode s1 s2\n"
        "rs1 A/C chr10 88481 + ncbi_b36 bbs urn:p urn:a panel QC+ AA AC\n"
        "rs2 C/T chr10 94427 + ncbi_b36 bbs urn:p urn:a panel QC+ TT CT\n"
    )
    form = HapmapReader().read(_write(tmp_path, text), ["variant", "sample"],
                               {"variant": "auto", "sample": "auto"})
    assert form.data.shape == (2, 2)
    assert list(form.labels["sample"]) == ["s1", "s2"]
    assert form.data.tolist() == [[0.0, 1.0], [2.0, 1.0]]
    assert form.info["reference_source"] == "alleles"


def test_legacy_file_without_alleles_keeps_first_genotype_reference(tmp_path):
    text = (
        "rs# chrom pos strand assembly# center protLSID assayLSID panelLSID QCcode s1 s2\n"
        "rs1 chr1 100 + b36 bbs urn:p urn:a panel QC+ AA AG\n"
    )
    form = HapmapReader().read(_write(tmp_path, text), ["variant", "sample"],
                               {"variant": "auto", "sample": "auto"})
    assert list(form.labels["sample"]) == ["s1", "s2"]
    assert form.data.tolist() == [[0.0, 1.0]]
    assert form.info["reference_source"] == "first_genotype"


def test_explicit_first_sample_column_still_wins(tmp_path):
    text = (
        "rs# alleles chrom pos s1 s2\n"
        "rs1 A/C chr10 1 AA AC\n"
    )
    form = HapmapReader().read(_write(tmp_path, text), ["variant", "sample"],
                               {"variant": "auto", "sample": "auto"},
                               first_sample_column=4)
    assert list(form.labels["sample"]) == ["s1", "s2"]
    assert form.data.tolist() == [[0.0, 1.0]]
