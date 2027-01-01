"""Verify the tabular 1.1.0 release under docs/protocol/operator-library.md."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import csv
import io
import json
import os
from pathlib import Path

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.libraries.package import file_sha256
from runtime_assets import install
from scripts import build_tabular_roundtrip_library as writer
from scripts import independent_library as releases
from scripts import library_delivery, stage_library_set
from scripts.verify_operator_assets import inventory, operators


def test_tabular_roundtrip_receipt_covers_both_versions(tmp_path):
    from scripts import build_tabular_library as previous

    old = previous.build(tmp_path)
    wheel = writer.build(tmp_path)
    assert old.name == releases.TABULAR and wheel.name == releases.TABULAR_ROUNDTRIP
    assert set(inventory(tmp_path)) == {previous.KEY, writer.KEY}
    original = releases.check_package(old)
    receipt = releases.check_package(wheel)
    assert original["wheel_sha256"] != receipt["wheel_sha256"] == file_sha256(wheel)
    checks = receipt["verification"]
    assert checks["installation"] and checks["capsule_build"] and not checks["capsule_execution"]
    assert not checks["complete_SEED_equivalence"]
    assert checks["primary_per_method"] == 192 and checks["rejected_cases"] == 72
    assert checks["upstream_computations"] == 12 and checks["upstream_files"] == 96
    assert checks["seed_roundtrips"] == 2 and checks["connected_files"] == 178
    assert checks["connected_ids"] == 2670 and checks["connected_missing"] == 12
    assert checks["connected_recovered"] == 8 and checks["connected_second_axis_renamed"] == 104
    (_, prior), = operators(old)
    (_, current), = operators(wheel)
    earlier = json.loads(prior["validation.json"])["cases"]
    cases = json.loads(current["validation.json"])["cases"]
    baseline = {r["input"]["case"]: r for r in earlier}
    retained = {r["input"]["case"]: r for r in cases if r["input"]["case"] in baseline}
    assert len(cases) == checks["primary_per_method"] and baseline.keys() == retained.keys()
    assert len(retained) == checks["prior_unchanged"] == original["verification"]["primary_per_method"] == 76
    for name, case in retained.items():
        for key in ("parameters", "observed", "expected"):
            assert validation.canonical(case[key]) == validation.canonical(baseline[name][key])
        assert validation.canonical(case["input"]["form"]) == validation.canonical(baseline[name]["input"]["form"])
    assert sum(r["parameters"].get("missing") == "empty" for r in cases) == checks["empty_fields"] == 96
    assert sum("row_key" in r["parameters"] for r in cases) == checks["selected_id"] == 40
    logs = [case["observed"]["summary"] for case in cases]
    assert sum(r["missing"] for r in logs) == checks["missing_cells"] == 232
    assert sum(r["rows"] * r["columns"] for r in logs) == checks["numeric_cells"] == 1208
    rows = [dict(candidate=list(writer.KEY), fresh_execution=True,
                 systems={s: dict(calls=192, comparisons=192) for s in ("linux", "win32")})]
    report = dict(independent_library=receipt, runs=receipt["runs"], regrouped={wheel.name: rows})
    releases.check_batch(report, wheel.name)
    with pytest.raises(ValueError, match="receipts"):
        releases.check_batch(report, old.name)
    altered = deepcopy(report)
    altered["regrouped"][wheel.name][0]["candidate"] = list(previous.KEY)
    with pytest.raises(ValueError, match="Missing or repeated"):
        releases.check_batch(altered, wheel.name)
    wheel.write_bytes(old.read_bytes())
    with pytest.raises(ValueError, match="differs"):
        releases.check_package(wheel)


@pytest.fixture
def snapshot():
    value = os.getenv("OPERONSI_TEST_TABULAR_ROUNDTRIP_PUBLIC")
    if not value:
        pytest.skip("Needs downloaded tabular release snapshot")
    return Path(value)


def test_downloaded_tabular_roundtrip_is_a_valid_predecessor(snapshot, tmp_path):
    report = json.loads((snapshot / "inventory.json").read_bytes())
    library_delivery.check_ready(report, snapshot)
    assert report["independent_library"] == releases.RECEIPTS[releases.TABULAR_ROUNDTRIP]
    assert report["previous_manifest_sha256"] == "e23bc380c2da435ca0bf5b7d0b43c9efdee1032c597e1b5106de7eee8c3ffb7f"
    assert set(report["wheels"]) == set(report["retained"]) | {releases.TABULAR_ROUNDTRIP}
    assert releases.TABULAR in report["retained"] and releases.VARIANCE_COMPARISON in report["retained"]
    out = tmp_path / "retained"
    pin = "06563f4cea9a0273c5c7b2023b6021be1a4a6f2c0e4280841854ba7d7eb9c803"
    staged = stage_library_set.stage(snapshot, pin, out)
    assert staged["retained"] == staged["wheels"] == report["wheels"]
    assert staged["operator_plans"] == 143 and len(staged["wheels"]) == 38
    assert not staged["release_ready"] and not staged["regrouped"]
    checked = library_delivery.verify(snapshot, pin, [out])
    for name in (releases.TABULAR, releases.TABULAR_ROUNDTRIP, releases.VARIANCE_COMPARISON):
        assert checked[name] == releases.RECEIPTS[name]["wheel_sha256"]
    with pytest.raises(ValueError, match="no publishable"):
        library_delivery.check_ready(staged, out)


def test_seed_readback_with_and_without_numeric_column_selection(snapshot, tmp_path):
    seed, = snapshot.glob("*-operonsi-seed-2.7.1-*.whl")
    assert file_sha256(seed) == "8245e9579e3dfd7dea82d60c3f3f970f778c85a572c04a59219531c8f29dcd62"
    wheel = snapshot / releases.TABULAR_ROUNDTRIP
    checks = releases.check_package(wheel)["verification"]
    (_, files), = operators(wheel)
    cases = json.loads(files["validation.json"])["cases"]
    meta, parts = next((m, p) for m, p in operators(seed) if m["operator_id"] == "operonsi-seed.read_table")
    data = tmp_path / "assets"
    data.mkdir()
    install(data)
    reader = meta, parts["operator.py"].decode()
    env = interpreter._prepare(tmp_path / "reader", meta, data)
    assert tuple(interpreter._verify_environment(env, *reader, 30)) == (3, 12, 16)

    def selection(labels):
        stream = io.StringIO(newline="")
        csv.writer(stream, quoting=csv.QUOTE_ALL).writerow(labels)
        return stream.getvalue()[:-2]

    def reread(case):
        f, opts = case["input"]["form"], case["parameters"]
        log = case["observed"]["summary"]
        raw = dict(text=case["observed"]["text"])
        a, b = f["dims"]
        labels = log["labels_included"]
        args = dict(format=log["format"] + ("_header" if labels else "_no_header"))
        info, axes = dict(missing_code=None), {}
        if labels:
            key = opts.get("row_key", a)
            args["info_columns"] = selection([key])
            info[key] = f["info"][key] if "row_key" in opts else sorted(f["labels"][a], key=f["labels"][a].get)
            axes["sample"] = [key]
            cols = sorted(f["labels"][b], key=f["labels"][b].get)
        else:
            cols = ["column_" + str(i+1) for i in range(log["columns"])]
        stats = Counter()
        for explicit in (False, True):
            params = dict(args, columns=selection(cols)) if explicit else args
            if log["missing"] and log["missing_token"] == "nan":
                with pytest.raises(ValueError, match="finite numeric data"):
                    interpreter._run(env, reader, raw, params)
                stats["nan"] = 1
                continue
            try:
                observed = interpreter._run(env, reader, raw, params)
            except ValueError as error:
                assert not explicit and "Precision loss in numeric column" in str(error)
                assert any(type(x) is int and x != float(x) for line in f["data"] for x in line)
                stats["needs_columns"] += 1
                continue
            interpreter._validate_values(observed, meta["outputs"])
            form = observed["form"]
            assert form["dims"] == ["sample", "feature"] and form["info"] == info and form["axis_info"] == axes
            assert form["labels"]["feature"] == {k: i for i, k in enumerate(cols)}
            assert form["labels"]["sample"] == {str(i): i for i in range(len(f["data"]))}
            assert form["data"] == f["data"]
            for source, actual in zip(f["data"], form["data"], strict=True):
                for x, y in zip(source, actual, strict=True):
                    if type(x) is float:
                        assert x.hex() == float(y).hex()
            stats["explicit" if explicit else "implicit"] += 1
            if opts.get("missing") == "empty" and explicit:
                stats["empty"] += 1
        return stats

    with ThreadPoolExecutor(max_workers=3) as pool:
        totals = sum(pool.map(reread, cases), Counter())
    assert totals["nan"] == checks["seed_rejected_nan"] == 36
    assert totals["needs_columns"] == checks["seed_requires_columns"] == 20
    assert totals["implicit"] == checks["seed_implicit_ok"] == 136
    assert totals["explicit"] == checks["seed_explicit_ok"] == 156
    assert totals["empty"] == checks["empty_fields"] == 96
