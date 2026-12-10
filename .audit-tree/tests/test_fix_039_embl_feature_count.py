"""FIX-039: EmblReader counted every FT line as a feature.

EMBL feature tables put the feature key in columns 6-21 and qualifiers or
continuations in the following lines with that column blank. The reader
incremented its counter for each "FT   " line, so qualifier lines inflated
the count (on the real J01749 record: 273 instead of 50).
"""
from __future__ import annotations

from pathlib import Path

from src.reader.readers.embl_reader import EmblReader

EMBL = """\
ID   TEST; SV 1; circular; DNA; STD; UNC; 20 BP.
AC   TEST0001;
DE   Test record;
OS   synthetic construct
FT   source          1..20
FT                   /organism="synthetic construct"
FT                   /mol_type="other DNA"
FT   gene            3..12
FT                   /gene="abc"
FT                   /note="first line
FT                   second line"
SQ   Sequence 20 BP; 5 A; 5 C; 5 G; 5 T; 0 other;
     ACGTACGTAC GTACGTACGT                                                 20
//
"""


def _read(tmp_path: Path):
    path = tmp_path / "record.embl"
    path.write_text(EMBL, encoding="utf-8")
    reader = EmblReader()
    return reader.read(path, ["record", "field"], {"record": "auto", "field": "builtin"})


def test_feature_count_ignores_qualifiers_and_continuations(tmp_path: Path):
    out = _read(tmp_path)
    out.validate()
    labels = out.labels["field"]
    row = dict(zip(labels, out.data[0]))
    assert row["features"] == 2, row
    assert row["length"] == 20


def test_sequence_based_fields_still_computed(tmp_path: Path):
    out = _read(tmp_path)
    row = dict(zip(out.labels["field"], out.data[0]))
    assert abs(row["gc"] - 0.5) < 1e-12
