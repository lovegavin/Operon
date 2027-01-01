"""RNK evidence under docs/protocol/operator.md and form-info.md."""

from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
import logging
import math
import os
from pathlib import Path
import warnings

import pytest

from operonsi.capsules import documentation, interpreter, validation
from scripts import build_ranked_library as lib
from scripts.verify_operator_assets import operators


REVISION = "57faa321fa9ae883e046a1c9cba577b672fe9f0d"
SPEC = "https://docs.gsea-msigdb.org/GSEA/Data_Formats/#rnk-ranked-list-file-format-rnk"
ORIGINALS = {
    "gsea_data.gsea_data.rnk": ("tests/data/edb", 694, "27d2f8fc061c1596a044bd1c7bc7dfd03153839648d54e6c10569b213897553c"),
    "mds.2k.rnk": ("tests/data", 21020, "a9dc1752d020e47975660946a6081ebe6781cde94767e42466ce6c111a758d8d"),
    "temp.rnk": ("tests/data", 22922, "29ef4ff86d3cb494c4ac010e0e397c728330c035355dac68dbfd67ae9747a876"),
    "debug.rnk": ("tests/data", 18965, "40dc6c7b4f021660b956df9efb23c4b96d655db2f0d6515682a7fb95f6332d94"),
}
ATOL = 2e-12


def originals(root):
    for name, (folder, size, pin) in ORIGINALS.items():
        path = Path(root) / name
        body = path.read_bytes()
        assert sha256(body).hexdigest() == pin and len(body.splitlines()) == size
        yield name, body.decode("utf-8"), path


def fixtures():
    for i, scores in enumerate(product(("-1.5", "0", ".5", "2e+1"), repeat=3)):
        rows = [f"{gene}\t{value}" for gene, value in zip(("X3", "A1", "Y2"), scores, strict=True)]
        yield f"order_{i}", "\n".join(rows)+"\n", {}
    yield "ties", "B\t2\nC\t-1\nA\t2\nx\t2\n", {}
    yield "crlf", "S2\t-1.25\r\nS1\t+1.25\r\n", {}
    yield "comment", "# title\nX\t1\n\n# note\nY\t-3\n", {}
    yield "unicode", "乙\t0.25\n甲\t1.5", {"gene_dim": "记录", "feature_dim": "指标", "feature_label": "分数"}
    yield "override", "A\t2\nB\t1\n", {"gene_labels": '["01", "X,2"]', "feature_label": "V,1"}
    yield "precision", "A\t0.123456789012345\nB\t-42.00000000000001\n", {}
    yield "reverse", "B\t1.5\nb\t2.25\nc\t-3.25\n", {}
    yield "axes", "A\t2\nZ\t1\n", {"gene_dim": "sample", "feature_label": "weight"}
    yield "adjacent", "X\t-.125\nY\t1.50E2\nZ\t0.03125\n", {}
    yield "reset", "# file\r\nX2\t5.5\r\n# next\r\nY1\t-1\r\n", {"feature_label": "delta"}
    yield "relabel", "a\t-7\nb\t7\nc\t-7\n", {"gene_labels": '["c","a","b"]', "gene_dim": "row_id"}
    yield "spaces", "west one\t2\nnorth two\t1\n", {"gene_dim": "place", "feature_dim": "metric"}


def extensions():
    yield "single", "A\t3", {}, ["A"], [3.0], 2
    yield "literal", "NA\t2\nnull\t1\n001\t0\n", {}, ["NA", "null", "001"], [2.0, 1.0, 0.0], 2
    yield "disabled", "#tag\t1.5\nB\t0", {"comment": ""}, ["#tag", "B"], [1.5, 0.0], 2
    yield "swapped", "1\tA\n0\tB", {"gene_column": 1, "score_column": 0}, ["A", "B"], [1.0, 0.0], 2
    yield "space", "A  5\nB -8.5\n", {"whitespace": True}, ["A", "B"], [5.0, -8.5], 2
    yield "header", "# note\nID\tS\nA\t1\nB\t2\n", {"header": True}, ["A", "B"], [1.0, 2.0], 2
    yield "custom", "// header\ns\tv\tid\n2\tx\t A \n-3\ty\tB\n", {
        "gene_column": 2, "score_column": 0, "header": True, "comment": "//",
        "gene_labels": '["X1","X2"]'}, ["A", "B"], [2.0, -3.0], 3
    yield "zero", "A\t-0.0\nB\t.0e555\nC\t0.\n", {}, ["A", "B", "C"], [-0.0, 0.0, 0.0], 2
    yield "finite", "A\t1e-300\nB\t1.5e308\n", {}, ["A", "B"], [1e-300, 1.5e308], 2
    yield "comma", "甲,乙\t12\nX # 1\t-7\n", {}, ["甲,乙", "X # 1"], [12.0, -7.0], 2


def invalid():
    sample = "A\t3\nB\t2\n"
    for key, text in [
        ("empty", ""), ("blank", " \t\n"), ("comment", "# x\n"), ("one", "A\n"),
        ("spaces", "A 2\n"), ("duplicate", "A\t1\nA\t2"), ("trim", " A \t1\nA\t3"),
        ("empty_id", "\t2"), ("empty_shift", "\t1\t2\nB\t3\t4"), ("no_score", "A\t"),
        ("widens", "A\t1\nB\t2\t3"), ("narrows", "A\t1\t3\nB\t2"), ("control", "I\x00D\t3"),
        ("bom", "\ufeffA\t2\nB\t3"), ("vertical", "A\t2\vB\t3"), ("break", "A\t2\u2028B\t3"),
    ]:
        yield key, text, {}
    for key, text in [
        ("empty_pair", "A\t1\n\t\nB\t2"), ("blank_pair", "A\t1\n  \t  \nB\t2"),
        ("empty_before_hash", "A\t1\n\t#item\nB\t2"), ("mixed_blank", "A\t1\n \t \t \n"),
    ]:
        yield key, text, {}
    for i, token in enumerate(("NA", "N/A", "null", "NaN", "nan", "Inf", "-Inf", "+Infinity", "1e309",
                               "1e-999", "4e", "1,000", "1_000", "2+1", "0x1", "1.2.3", "２", "1 # extra")):
        yield f"score_{i}", "X\t"+token+"\nY\t3\n", {}
    for key, opts in [
        ("same", {"gene_column": 1}), ("negative", {"score_column": -1}), ("beyond", {"score_column": 2}),
        ("bool_col", {"gene_column": False}), ("real_col", {"score_column": 1.0}),
        ("bad_header", {"header": "true"}), ("mode", {"whitespace": 1}), ("bad_comment", {"comment": 1}),
        ("blank_comment", {"comment": " "}), ("bad_axis", {"gene_dim": ""}), ("one_axis", {"gene_dim": "feature"}),
        ("bad_label", {"feature_label": " "}), ("control_label", {"feature_label": "\rA"}),
        ("raw", {"gene_labels": ["a", "b"]}), ("unknown", {"sort": True}),
    ]:
        yield key, sample, opts
    for i, text in enumerate(("[]", "0", "{}", '["A"]', '["a","b","c"]', '["A","A"]',
                              '["a",2]', '["a",null]', '["", "b"]', '["x","\\n"]', "[")):
        yield f"labels_{i}", sample, {"gene_labels": text}
    yield "only_header", "id\tscore\n", {"header": True}
    yield "same_header", "id\tid\nX\t1", {"header": True}
    yield "missing_title", "id\t\nX\t1", {"header": True}
    yield "shift_in_extension", "\tX\t1\n", {"whitespace": True}


def target(genes, scores, opts, width=2):
    g, f = opts.get("gene_dim", "gene"), opts.get("feature_dim", "feature")
    ids = genes if "gene_labels" not in opts else json.loads(opts["gene_labels"])
    assert len(genes) == len(scores) == len(ids) == len(set(ids))
    info = dict(missing_code=None, format="RNK", n_genes=len(ids))
    axes = {}
    if "gene_labels" in opts:
        info["source_id"] = genes
        axes[g] = ["source_id"]
    return dict(form=dict(dims=[g, f], labels={g: dict(zip(ids, range(len(ids)), strict=True)),
                                             f: {opts.get("feature_label", "score"): 0}},
                          data=[[float(v)] for v in scores], info=info, axis_info=axes),
                summary=dict(rows=len(ids), columns=width, gene_column=opts.get("gene_column", 0),
                             score_column=opts.get("score_column", 1), repeated_scores=len(scores)-len(set(scores)),
                             header=opts.get("header", False), whitespace=opts.get("whitespace", False)))


def direct(path):
    from gseapy.gsea import Prerank

    reader = Prerank(str(path), gene_sets={}, ascending=None, outdir=None, no_plot=True, permutation_num=0)
    notes = []

    class Recorder(logging.Handler):
        def emit(self, record):
            notes.append(record.getMessage())

    capture = Recorder()
    reader._logger.addHandler(capture)
    try:
        with warnings.catch_warnings(record=True) as messages:
            warnings.simplefilter("always")
            ranked = reader.load_ranking()
        notes.extend(str(w.message) for w in messages)
    finally:
        reader._logger.removeHandler(capture)
    return ranked, notes


def compare(actual, expected):
    interpreter._validate_form(actual["form"])
    assert actual["summary"] == expected["summary"]
    for key in ("labels", "dims", "axis_info", "info"):
        assert actual["form"][key] == expected["form"][key]
    left, right = (obj["form"]["data"] for obj in (actual, expected))
    delta = validation._difference(left, right)
    assert delta <= ATOL
    assert all(math.isclose(a[0], b[0], abs_tol=0, rel_tol=2e-12) or abs(a[0]-b[0]) <= 1e-16
               for a, b in zip(left, right, strict=True))
    return delta


def implementation():
    ns = {}
    exec(compile(lib.source(), lib.NAME, "exec"), ns)
    return ns["run"]


def test_parameters_order_and_refusals():
    run = implementation()
    for _, text, opts, genes, scores, width in extensions():
        before = deepcopy(opts)
        got = run({"text": text}, opts)
        assert got == target(genes, scores, opts, width)
        assert opts == before
        interpreter._validate_form(got["form"])
    assert run({"text": "  \nA\t1\n  # ignored\nB\t2\n"}, {}) == target(["A", "B"], [1., 2.], {})
    for _, text, opts in invalid():
        with pytest.raises(ValueError):
            run({"text": text}, opts)


@pytest.mark.skipif(not os.getenv("OPERONSI_ORIGINAL_RNK"), reason="Needs pinned GSEApy and RNK originals")
def test_gseapy_originals_and_constructed_rows(tmp_path):
    import gseapy

    assert gseapy.__version__ == "1.3.2"
    run = implementation()
    for name, text, path in originals(os.environ["OPERONSI_ORIGINAL_RNK"]):
        ranks, notes = direct(path)
        raw = [s.split("\t") for s in text.splitlines()]
        if name == "debug.rnk":
            assert len(ranks) == 18637 and sum(not math.isfinite(v) for v in ranks) == 43
            assert sum(not value for _, value in raw) == 328
            with pytest.raises(ValueError):
                run({"text": text}, {})
            continue
        assert ranks.index.tolist() == [r[0] for r in raw]
        got = run({"text": text}, {})
        assert got["form"]["data"] == [[float(r[1])] for r in raw]
        compare(got, target(list(ranks.index), list(ranks), {}))
    for key, text, opts in fixtures():
        path = tmp_path / (key+".rnk")
        path.write_bytes(text.encode("utf-8"))
        ranks, notes = direct(path)
        expected = target(list(ranks.index), list(ranks), opts)
        assert compare(run({"text": text}, opts), expected) == 0


def test_integrity_and_replay(tmp_path):
    wheel = lib.build(tmp_path)
    assert wheel.read_bytes() == lib.build(tmp_path / "repeat").read_bytes()
    (meta, parts), = operators(wheel)
    assert meta == lib.metadata() and parts["operator.py"] == lib.source()
    validation.check_files(lib.KEY, (meta, lib.source().decode()), parts)
    documentation.check(lib.KEY, meta, parts["operator.md"].decode(), {})
    assert sha256(parts["validation.json"]).hexdigest() == lib.MEASUREMENT
    pending = {k: (text, opts) for k, text, opts in fixtures()}
    run = implementation()
    for row in json.loads(parts["validation.json"])["cases"]:
        key = row["input"]["key"]
        text, opts = pending.pop(key)
        assert row["input"]["text"] == text and row["parameters"] == opts
        assert row["metric"] == "exact" and row["conclusion"] == "pass"
        assert row["expected"] == row["observed"] == run({"text": text}, opts)
    assert not pending
