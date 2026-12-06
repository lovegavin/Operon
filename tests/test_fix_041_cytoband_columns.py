from pathlib import Path

import numpy as np
import pytest

from src.core import Form
from src.reader.readers.cytoband_reader import CytobandReader

FIXTURE = (
    "chr1\t0\t2300000\tp36.33\tgneg\n"
    "chr1\t2300000\t5300000\tp36.32\tgpos25\n"
    "chrUn_KI270442v1\t0\t17600\t\tgvar\n"
    "chrUn_KI270442v1\t17600\t39249\t\tgneg\n"
)


def _read(tmp_path: Path, text: str) -> Form:
    path = tmp_path / "sample.cytoband"
    path.write_text(text, encoding="utf-8")
    return CytobandReader().read(path, ["region", "field"], {"region": "auto", "field": "builtin"})


def test_empty_band_names_do_not_shift_stain(tmp_path):
    form = _read(tmp_path, FIXTURE)
    data = np.asarray(form.data)
    assert data.shape[0] == 4
    names = form.labels["region"] if "region" in form.labels else {}
    encoder = form.info.get("encoders", {}).get("field", {}).get("stain")
    assert encoder is not None
    mapping = encoder.mapping
    assert sorted(mapping) == ["gneg", "gpos25", "gvar"]
    stain_col = data[:, 4]
    assert stain_col[0] == mapping["gneg"]
    assert stain_col[1] == mapping["gpos25"]
    assert stain_col[2] == mapping["gvar"]
    assert stain_col[3] == mapping["gneg"]


def test_crlf_and_four_column_fallback(tmp_path):
    text = FIXTURE.replace("\n", "\r\n")
    form = _read(tmp_path, text)
    assert np.asarray(form.data).shape[0] == 4
    assert np.asarray(form.data)[:, 1].tolist() == [0, 2300000, 0, 17600]
