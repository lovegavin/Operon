"""FIX-067: HapMap/TPED/MAP/BLAST readers accept gzip-compressed inputs."""
import gzip
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.reader.readers.blast_tabular_reader import BlastTabularReader
from src.reader.readers.hapmap_reader import HapmapReader
from src.reader.readers.map_reader import MapReader
from src.reader.readers.tped_reader import TpedReader
from operonsi.file_formats import compression_extensions
from operonsi.reader_selection import candidates


def _gz(path: Path, text: str) -> Path:
    with gzip.open(path, "wt", encoding="ascii", newline="\n") as handle:
        handle.write(text)
    return path


def test_hapmap_reads_gzip(tmp_path):
    header = "rsid chrom pos strand assembly center protLSID assayLSID panelLSID QCcode s1 s2"
    rows = [
        "rs1 1 100 + asm c p a pan qc AA AB",
        "rs2 1 200 + asm c p a pan qc GG GA",
    ]
    path = _gz(tmp_path / "t.hapmap.gz", "\n".join([header, *rows]) + "\n")
    form = HapmapReader().read(path, ["variant", "sample"], {"variant": "auto", "sample": "auto"})
    assert form.data.shape == (2, 2)
    assert list(form.labels["sample"]) == ["s1", "s2"]


def test_tped_reads_gzip_with_tfam(tmp_path):
    (tmp_path / "t.tfam").write_text("F1 s1 0 0 1 -9\nF2 s2 0 0 1 -9\n", encoding="ascii")
    text = "1 rs1 0 100 1 1 1 2\n1 rs2 0 200 2 2 2 2\n"
    path = _gz(tmp_path / "t.tped.gz", text)
    form = TpedReader().read(path, ["variant", "sample"], {"variant": "auto", "sample": "auto"})
    assert form.data.shape == (2, 2)


def test_map_reads_gzip(tmp_path):
    path = _gz(tmp_path / "t.map.gz", "1 rs1 0 100\n1 rs2 0 200\n")
    form = MapReader().read(path, ["variant", "field"], {"variant": "auto", "field": "builtin"})
    assert form.data.shape == (2, 3)
    assert np.isfinite(form.data).all()


def test_blast_tabular_reads_gzip(tmp_path):
    line = "q1\ts1\t99.0\t100\t1\t0\t1\t100\t5\t104\t1e-50\t200\n"
    path = _gz(tmp_path / "t.tsv.gz", line)
    form = BlastTabularReader().read(path, ["hit", "field"], {"hit": "auto", "field": "builtin"})
    assert form.data.shape == (1, 12)


def _defs():
    return [cls.definition for cls in (HapmapReader, TpedReader, MapReader, BlastTabularReader)]


@pytest.mark.parametrize(
    "name,expected",
    [("g.hapmap.gz", "HapmapReader"), ("g.tped.gz", "TpedReader"),
     ("g.map.gz", "MapReader"), ("g.blast6.gz", "BlastTabularReader")],
)
def test_gzip_routes_to_declaring_reader(tmp_path, name, expected):
    path = tmp_path / name
    path.write_bytes(b"")
    for suffix in (".tfam",):
        (tmp_path / Path(name).name.replace(".tped.gz", "") ).with_suffix(suffix).write_text("")
    selected = candidates(_defs(), path)
    assert [item["id"] for item in selected] == [expected]
    assert compression_extensions(selected[0]) == [".gz", ".bz2", ".xz"]


def test_reader_without_compression_is_rejected(tmp_path):
    plain = {"id": "PlainReader", "extensions": [".map"], "handles_compression": False,
             "file_input": {"dims": ["a", "b"]}}
    path = tmp_path / "g.map.gz"
    path.write_bytes(b"")
    assert compression_extensions(plain) == []
    assert candidates([plain], path) == []
