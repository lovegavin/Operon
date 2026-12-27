"""Supplementary source measurements only. See docs/protocol/{operator,operator-library}.md."""

from collections import Counter
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import sys

import pytest

from operon.capsules import interpreter, validation
from operon.capsules.validation import canonical
from test_packaged_scientific_replay import MAPPING, _write
from test_release_evidence_inventory import _historical_payload, _historical_rows, _sha, _snapshot


def _compare(meta, spec):
    case = dict(spec)
    left, right = case["expected"], case["observed"]
    delta = (int(canonical(left) != canonical(right)) if case["metric"] == "exact"
             else validation._difference(left, right))
    case.update(deviation=delta, conclusion="pass" if delta <= case["tolerance"] else "fail")
    validation._case(case, meta)
    return case


def _transformed(file, inputs, params, expected_info):
    payload = deepcopy(inputs)
    output = runpy.run_path(str(file))["run"](payload, deepcopy(params))["form"]
    assert inputs == payload
    expected = {k: v for k, v in inputs["form"].items() if k != "data"}
    expected["info"] = expected_info
    observed = {k: v for k, v in output.items() if k != "data"}
    return output["data"], dict(expected=expected, observed=observed, match=observed == expected)


def _seed(meta, file):
    import test_seed_validation_evidence as seed

    name = file.stem
    params, limit, scope, limitations = seed.CASES[name]
    inputs, binding = seed._inputs(name), None
    if name == "read_table" and "column_names" not in meta["parameters"]:
        import pandas as pd

        inputs["text"] = "id,x,y\n" + inputs["text"]
        params = dict(format="csv", columns="x,y", info_columns="id")
        frame = pd.read_csv(StringIO(inputs["text"]), header=0, dtype={"id": str, "x": float, "y": float})
        values = frame[["x", "y"]]
        expected = dict(dims=["sample", "feature"],
                        data=values.astype(object).where(values.notna(), None).values.tolist(),
                        labels=dict(sample={str(i): i for i in frame.index}, feature={"x": 0, "y": 1}),
                        info={"missing_code": None, "id": frame.id.tolist()}, axis_info={"sample": ["id"]})
        impl, version = "pandas.read_csv", pd.__version__
        scope = "All cells, labels, text IDs and missing values in a five-row CSV with a header."
        limitations = "One CSV dialect. No headerless input or large integers."
    else:
        impl, version, expected = seed._reference(name, inputs)
    if name in seed.PROPERTIES:
        retained = {k: inputs["form"]["info"][k] for k in ("id", "channel", "missing_code")}
        observed, binding = _transformed(file, inputs, params, {**retained, **seed.PROPERTIES[name]})
    else:
        observed = seed._observe(name, file, inputs, params)
    spec = dict(input=dict(source="Fixed synthetic input in test_seed_validation_evidence.py", inputs=inputs),
                parameters=params, reference=dict(implementation=impl, version=version), expected=expected,
                observed=observed, metric="exact" if limit is None else "max_abs", tolerance=limit or 0,
                scope=scope, limitations=limitations)
    return [_compare(meta, spec)], binding


def _spatial(meta, file, patch):
    import test_spatial_validation_evidence as spatial

    name, binding = file.stem, None
    patch.setattr(spatial, "ROOT", file.parent)
    inputs, params = spatial._fixture(name)
    if name == "normalize":
        info = dict(inputs["form"]["info"], transform="spatial.normalize")
        del info["representation"]
        actual, binding = _transformed(file, inputs, params, info)
    else:
        actual = spatial._observe(name, inputs, params)
    cases = []
    for impl, version, expected, observed, limit, scope, limitations in spatial._references(name, inputs, params, actual):
        spec = dict(input=dict(source="Fixed synthetic input in test_spatial_validation_evidence.py", **inputs),
                    parameters=params, reference=dict(implementation=impl, version=version), expected=expected,
                    observed=observed, metric="exact" if limit is None else "max_abs", tolerance=limit or 0,
                    scope=scope, limitations=limitations)
        cases.append(_compare(meta, spec))
    return cases, binding


def _tables(meta, source, root, patch):
    import test_tables_validation_evidence as tables

    name = meta["operator_id"]
    _write(root / name / "operator.py", source)
    _write(root / name / "operator.json", canonical(meta))
    patch.setattr(tables, "TABLES", root)
    if name == "table.m49_region":
        asset, = meta["assets"]
        assert meta["environment"] == [asset["id"]] and asset["mount"] == MAPPING
        payload = tables.MAPPING.read_bytes()
        selector = asset["selector"]
        assert selector["min_bytes"] <= len(payload) <= selector["max_bytes"]
        assert _sha(payload) == selector["sha256"]
        patch.setattr(tables, "MAPPING", _write(root / MAPPING, payload))
    else:
        assert not meta["assets"] and not meta["environment"]
    patch.chdir(root)
    cases = []
    for i in range(2 if name.startswith("table.") else 1):
        measured = tables._measure(name, root, i)
        assert measured["source_sha256"] == _sha(source)
        cases.extend(_compare(meta, case) for case in measured["cases"])
    return cases, None


def _measure_original(row, meta, source, root, patch):
    key = row["identity"]
    assert _sha(source) == row["source_sha256"] and _sha(canonical(meta)) == row["metadata_sha256"]
    assert row["validation_sha256"] is None and not row["replay"] and not row["comparisons"]
    if row["incompatible_declaration"]:
        return dict(status="incompatible_declaration", cases=[], form_metadata=None)
    interpreter.check_trusted({key: (meta, source.decode("utf-8"))})
    library, version, operator = key
    assert "python_runtime" not in meta
    if library == "tables":
        cases, binding = _tables(meta, source, root / library / version / operator, patch)
    else:
        assert not meta["assets"] and not meta["environment"] and library in {"operon-seed", "operon-spatial"}
        name = operator.split(".", 1)[1]
        assert name.isidentifier()
        file = _write(root / library / version / (name + ".py"), source)
        cases, binding = _seed(meta, file) if library == "operon-seed" else _spatial(meta, file, patch)
        assert file.read_bytes() == source
    assert cases
    differences = [c for c in cases if c["conclusion"] == "fail"]
    status = "comparison_differs" if differences else "matched"
    if binding and not binding["match"]:
        status = "metadata_differs" if not differences else "comparison_and_metadata_differ"
    return dict(status=status, cases=cases, form_metadata=binding)


@pytest.mark.skipif(not os.getenv("OPERON_HISTORICAL_MEASUREMENTS"), reason="Requires original pinned release wheels")
def test_external_measurements_do_not_supply_missing_release_files(tmp_path, monkeypatch, record_property):
    index = Path(os.environ["OPERON_HISTORY_WHEELS"]).resolve()
    digest = os.environ["OPERON_HISTORY_WHEELS_SHA256"]
    paths = _snapshot(Path(os.environ["OPERON_HISTORY_ROOT"]), index, digest, tmp_path / "snapshot")
    rows = {}
    for pair, path in paths.items():
        if pair in validation.RELEASES:
            continue
        old = _historical_rows(pair, path)
        for meta, source in _historical_payload(pair, path.read_bytes()):
            key = (*pair, meta["operator_id"])
            assert key not in rows
            row = old[key]
            with monkeypatch.context() as local:
                try:
                    result = _measure_original(row, meta, source, tmp_path / "sources", local)
                except pytest.skip.Exception as exc:
                    pytest.fail(f"Missing independent reference for {key}: {exc}")
            rows[key] = dict(row, external=result)
        assert {_sha(path.read_bytes())} == {item["wheel_sha256"] for item in old.values()}
    assert rows.keys() == interpreter.PUBLISHED_IDENTITIES - validation._REVIEWED.keys()
    assert all(r["validation_sha256"] is None and not r["replay"] for r in rows.values())
    counts = Counter(r["external"]["status"] for r in rows.values())
    assert len(rows) == 205 and counts["incompatible_declaration"] == 32
    cases = [c for r in rows.values() for c in r["external"]["cases"]]
    summary = dict(platform=sys.platform, acceptance=False, wheel_list_sha256=digest, release_files_modified=False,
                   registered_without_validation=len(rows),
                   independent_source_checks=len(rows) - counts["incompatible_declaration"],
                   outcomes=counts, measurements=Counter(c["conclusion"] for c in cases))
    raw = canonical(dict(summary, results=[rows[k] for k in sorted(rows)]))
    _write(Path(os.environ["OPERON_HISTORICAL_MEASUREMENTS"]), raw)
    record_property("external_history", canonical(dict(summary, sha256=_sha(raw))).decode())
    # These immutable releases have known discrepancies. Preserve their actual outcomes.
    assert counts == dict(matched=153, incompatible_declaration=32, metadata_differs=19, comparison_differs=1)
    assert Counter(key[2] for key, r in rows.items() if r["external"]["status"] == "metadata_differs") == {
        "operon-seed.zscore": 9, "operon-seed.min_max_scale": 4, "operon-seed.softmax": 4, "spatial.normalize": 2}
    difference, = [c for c in cases if c["conclusion"] == "fail"]
    assert difference == rows["operon-seed", "2.0.0", "operon-seed.transpose"]["external"]["cases"][0]
    assert difference["metric"] == "exact" and difference["expected"] == difference["observed"]
    assert canonical(difference["expected"]) != canonical(difference["observed"])


def test_comparisons_keep_numerical_mismatches_and_check_the_source_digest(tmp_path):
    meta = dict(operator_id="example.test", inputs={"file": "text"}, parameters={})
    spec = dict(input={"source": "synthetic", "file": "x"}, parameters={}, scope="one cell",
                limitations="finite input", reference=dict(implementation="example", version="1"),
                expected=[1.0], observed=[2.0], metric="max_abs", tolerance=0.01)
    assert _compare(meta, spec)["conclusion"] == "fail"
    row = dict(identity=("example", "1.0.0", "example.test"), source_sha256=_sha(b"original"),
               metadata_sha256=_sha(canonical(meta)), validation_sha256=None, replay=[], comparisons=[],
               incompatible_declaration="unavailable")
    assert _measure_original(row, meta, b"original", tmp_path, None)["cases"] == []
    with pytest.raises(AssertionError):
        _measure_original(row, meta, b"modified", tmp_path, None)
