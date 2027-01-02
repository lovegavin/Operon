"""Recheck the published Newick reader under docs/protocol/operator-library.md."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_newick_library as newick
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory, operators
from test_newick import NAME, ORIGINALS, examples, expected, negatives, original_cases, reference
from test_newick_replay import _environment, _run, _secondary


def test_newick_reference_counts_and_identity(tmp_path):
    wheel = newick.build(tmp_path)
    receipt = releases.check_package(wheel)
    assert file_sha256(wheel) == receipt["wheel_sha256"] and wheel.name == releases.NEWICK
    checks = receipt["verification"]
    assert checks["installation"] and checks["capsule_build"] and not checks["capsule_execution"]
    assert not checks["complete_SEED_equivalence"]
    assert checks["stress_cases"] == 12 and checks["largest_tree_rows"] == 65538 and checks["deepest_tree"] == 20000
    assert checks["legacy_truncated"] == 32 and checks["old_only_per_method"] == 49
    assert checks["legacy_compared_per_method"] + checks["new_only_per_method"] == 102
    assert checks["old_only_per_method"] + checks["legacy_parameters_not_comparable"] + checks["both_rejected"] == 124
    assert len(list(negatives())) == checks["rejected_cases_per_method"] == 124
    assert set(inventory(tmp_path)) == {("operonsi-newick", "1.0.0", "newick.read_newick")}
    (meta, files), = operators(wheel)
    assert meta == newick.metadata(NAME) and files["operator.py"] == newick.source(NAME)
    cases = json.loads(files["validation.json"])["cases"]
    assert len(cases) == checks["primary_per_method"] == len({r["input"]["key"] for r in cases}) == 102
    assert 2*len(cases) == checks["connected_readbacks_per_method"]
    assert len(ORIGINALS) == checks["original_examples_included_per_method"] == 6
    assert sum(bool(row["parameters"]) for row in cases) == checks["changed_axes"]
    summaries = [row["observed"]["summary"] for row in cases]
    for key in ("nodes", "leaves", "missing_lengths", "negative_lengths"):
        assert sum(z[key] for z in summaries) == checks[key]
    assert sum(len(z["comments"]) for z in summaries) == checks["comments"] == 72
    assert sum(len(z["generated"]) for z in summaries) == checks["generated_names"]
    assert checks["nodes"] - checks["leaves"] == checks["parent_codes"] == 1273
    for row in cases:
        req = row["input"]
        assert sha256(req["text"].encode()).hexdigest() == req["file_sha256"]
        assert row["metric"] == "exact" and row["deviation"] == row["tolerance"] == 0
        assert row["observed"] == row["expected"] == expected(req["reference_table"], row["parameters"])


@pytest.fixture
def snapshot():
    value = os.getenv("OPERONSI_TEST_NEWICK_PUBLIC")
    if not value:
        pytest.skip("Needs the downloaded NEWICK snapshot")
    return Path(value)


def test_downloaded_newick_snapshot_is_a_valid_predecessor(snapshot, tmp_path):
    pin = "230e3e5712b9fbce3467794249909a88b8cdb414685156e24447fc0f8546e749"
    report = json.loads((snapshot / "inventory.json").read_bytes())
    library_delivery.check_ready(report, snapshot)
    assert report["independent_library"] == releases.RECEIPTS[releases.NEWICK]
    assert report["previous_manifest_sha256"] == "824762d4c182bd710d32a3ffe31569e5a6eb10faa484fa70650f3e080110c585"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.NEWICK}
    kept = {releases.TABULAR, releases.TABULAR_ROUNDTRIP, releases.LOCAL_LEVEL, releases.COMPETING_RISKS,
            releases.MANOVA, releases.VECTOR_AUTOREGRESSION, releases.GRANGER, releases.GROUP_MEANS}
    assert kept <= report["retained"].keys()
    out = tmp_path / "retained"
    staged = stage_library_set.stage(snapshot, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 153 and len(staged["wheels"]) == 47
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(snapshot, pin, [out])
    for name in set(report["wheels"]).intersection(releases.RECEIPTS):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)


def test_downloaded_newick_matches_both_parsers(snapshot, tmp_path):
    dendropy = pytest.importorskip("dendropy")
    phylo = pytest.importorskip("Bio.Phylo")
    assert dendropy.__version__ == "5.1.3"
    wheel = snapshot / releases.NEWICK
    releases.check_package(wheel)
    (meta, files), = operators(wheel)
    cases = json.loads(files["validation.json"])["cases"]
    originals = {req["key"]: req["text"].encode() for row in cases if (req := row["input"])["key"] in ORIGINALS}
    material = {k: (b, p, notes) for k, b, p, notes in [*examples(), *original_cases(originals)]}
    assert len(cases) == len(material) == 102
    pair = meta, files["operator.py"].decode()
    data = tmp_path / "data"
    data.mkdir()
    install(data)
    env, _, _ = _environment(tmp_path, data, pair)

    def check(row):
        req = row["input"]
        key = req["key"]
        raw, params, notes = material[key]
        assert raw == req["text"].encode() and row["parameters"] == params
        path = tmp_path / key
        path.write_bytes(raw)
        table = reference(path, notes)
        assert table == req["reference_table"]
        if key in ORIGINALS:
            assert _secondary(phylo, path) == table["rows"] == req["secondary"]
        result, _ = _run(env, pair, {"text": req["text"]}, params)
        assert validation.canonical(result) == validation.canonical(expected(table, params))
        assert result == row["observed"]
        return key

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert set(pool.map(check, cases)) == set(material)


def test_downloaded_newick_rejections(snapshot, tmp_path):
    wheel = snapshot / releases.NEWICK
    releases.check_package(wheel)
    (meta, files), = operators(wheel)
    pair = meta, files["operator.py"].decode()
    data = tmp_path / "data"
    data.mkdir()
    install(data)
    env, _, _ = _environment(tmp_path, data, pair)

    def reject(case):
        key, inputs, opts = case
        before = validation.canonical([inputs, opts])
        with pytest.raises(ValueError) as failure:
            interpreter._run(env, pair, inputs, opts)
        assert validation.canonical([inputs, opts]) == before
        reason = str(failure.value)
        assert reason and all(x not in reason for x in ("Traceback", "operator exited", "timeout"))
        return key

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert len(set(pool.map(reject, negatives()))) == 124
