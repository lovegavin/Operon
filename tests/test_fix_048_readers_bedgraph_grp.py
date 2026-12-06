"""FIX-048: bedGraph header lines and the official GSEA .grp gene-set layout."""
from pathlib import Path

from src.reader.readers.bedgraph_reader import BedGraphReader
from src.reader.readers.grp_reader import GrpReader


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_bedgraph_skips_track_and_browser_lines(tmp_path):
    path = _write(
        tmp_path, "x.bedgraph",
        'track type=bedGraph name="demo"\n'
        "browser position chr1:1-20\n"
        "chr1\t0\t10\t1.5\n"
        "chr1\t10\t20\t2.5\n",
    )
    form = BedGraphReader().read(
        path, ["region", "field"], {"region": "auto", "field": "builtin"})
    assert list(form.dims) == ["region", "field"]
    assert (len(form.data), len(form.data[0])) == (2, 4)


def test_bedgraph_rejects_a_wrong_column_count(tmp_path):
    path = _write(tmp_path, "bad.bedgraph", "chr1\t0\t10\t1.5\textra\n")
    try:
        BedGraphReader().read(
            path, ["region", "field"], {"region": "auto", "field": "builtin"})
    except Exception as exc:  # ReaderError
        assert "expected 4 columns" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("four-plus columns must be rejected")


def test_grp_reads_a_gene_set_file(tmp_path):
    path = _write(tmp_path, "KEGG_APOPTOSIS.grp",
                  "KEGG_APOPTOSIS\nBID\nBAX\nCASP9\nBID\n")
    reader = GrpReader()
    probe = reader.probe(path)
    assert probe["shape"] == (3, 1)
    assert probe["set_name"] == "KEGG_APOPTOSIS"
    form = reader.read(
        path, ["gene", "feature"], {"gene": "auto", "feature": "builtin"})
    assert list(form.dims) == ["gene", "feature"]
    assert (len(form.data), len(form.data[0])) == (3, 1)
    assert form.info["set_name"] == "KEGG_APOPTOSIS"


def test_grp_keeps_cls_style_phenotype_files(tmp_path):
    path = _write(tmp_path, "pheno.grp", "3 2\n# A B\n0 0 1\n")
    probe = GrpReader().probe(path)
    assert probe["shape"] == (3, 1)
