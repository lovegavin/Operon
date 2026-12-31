"""Read-only checks of earlier source measurements. See docs/protocol/{operator,operator-library}.md."""

from collections import Counter
import json
import os
from pathlib import Path
import sys

import pytest

from operonsi.capsules import interpreter, validation
from operonsi.capsules.validation import canonical
from test_packaged_scientific_replay import _write
from test_release_evidence_inventory import _historical_payload, _historical_rows, _sha, _snapshot


def _compare(meta, spec):
    case = dict(spec)
    left, right = case["expected"], case["observed"]
    delta = (int(canonical(left) != canonical(right)) if case["metric"] == "exact"
             else validation._difference(left, right))
    case.update(deviation=delta, conclusion="pass" if delta <= case["tolerance"] else "fail")
    validation._case(case, meta)
    return case


def _inspect_original(row, meta, source, recorded):
    """Check the original measurements and identities without starting runtime-less code."""
    assert _sha(source) == row["source_sha256"] and _sha(canonical(meta)) == row["metadata_sha256"]
    assert row["validation_sha256"] is None and not row["replay"] and not row["comparisons"]
    assert "python_runtime" not in meta and "python_runtime" in row["incompatible_declaration"]
    assert recorded["incompatible_declaration"] == row["role_error"]
    for key in ("identity", "source_sha256", "metadata_sha256", "wheel_sha256", "wheel",
                "inputs", "outputs", "role", "comparisons", "validation_sha256", "replay"):
        assert canonical(row[key]) == canonical(recorded[key])
    result = recorded["external"]
    cases = result["cases"]
    binding = result["form_metadata"]
    if row["role_error"]:
        assert result == dict(status="incompatible_declaration", cases=[], form_metadata=None)
        return result
    assert cases
    for case in cases:
        assert canonical(case) == canonical(_compare(meta, case))
    differs = any(c["conclusion"] == "fail" for c in cases)
    status = "comparison_differs" if differs else "matched"
    if binding:
        assert binding["match"] == (binding["expected"] == binding["observed"])
        if not binding["match"]:
            status = "comparison_and_metadata_differ" if differs else "metadata_differs"
    assert result["status"] == status
    return result


@pytest.mark.skipif(not os.getenv("OPERONSI_HISTORICAL_MEASUREMENTS"), reason="Requires original pinned release wheels")
def test_external_measurements_do_not_supply_missing_release_files(tmp_path, record_property):
    index = Path(os.environ["OPERONSI_HISTORY_WHEELS"]).resolve()
    digest = os.environ["OPERONSI_HISTORY_WHEELS_SHA256"]
    paths = _snapshot(Path(os.environ["OPERONSI_HISTORY_ROOT"]), index, digest, tmp_path / "snapshot")
    raw = Path(os.environ["OPERONSI_HISTORICAL_ORIGINAL"]).read_bytes()
    original_digest = _sha(raw)
    assert original_digest == os.environ["OPERONSI_HISTORICAL_ORIGINAL_SHA256"]
    original = json.loads(raw)
    assert original["acceptance"] is False and original["release_files_modified"] is False
    recorded = {tuple(r["identity"]): r for r in original["results"]}
    assert len(recorded) == len(original["results"])
    rows = {}
    for pair, path in paths.items():
        if pair in validation.RELEASES:
            continue
        old = _historical_rows(pair, path)
        for meta, source in _historical_payload(pair, path.read_bytes()):
            key = (*pair, meta["operator_id"])
            assert key not in rows
            row = old[key]
            result = _inspect_original(row, meta, source, recorded[key])
            rows[key] = dict(row, archived_external=result)
        assert {_sha(path.read_bytes())} == {item["wheel_sha256"] for item in old.values()}
    assert recorded.keys() == rows.keys()
    assert rows.keys() == interpreter.PUBLISHED_IDENTITIES - validation._REVIEWED.keys()
    assert all(r["validation_sha256"] is None and not r["replay"] for r in rows.values())
    counts = Counter(r["archived_external"]["status"] for r in rows.values())
    assert len(rows) == 205 and counts["incompatible_declaration"] == 32
    assert counts == original["outcomes"]
    cases = [c for r in rows.values() for c in r["archived_external"]["cases"]]
    summary = dict(platform=sys.platform, acceptance=False, wheel_list_sha256=digest, release_files_modified=False,
                   registered_without_validation=len(rows),
                   independent_source_checks=0, archived_source_checks=len(rows) - counts["incompatible_declaration"],
                   archived_report_sha256=original_digest, archived_platform=original["platform"],
                   archived_outcomes=counts, archived_measurements=Counter(c["conclusion"] for c in cases))
    raw = canonical(dict(summary, results=[rows[k] for k in sorted(rows)]))
    _write(Path(os.environ["OPERONSI_HISTORICAL_MEASUREMENTS"]), raw)
    record_property("external_history", canonical(dict(summary, sha256=_sha(raw))).decode())
    # These immutable releases have known discrepancies. Preserve their actual outcomes.
    assert counts == dict(matched=153, incompatible_declaration=32, metadata_differs=19, comparison_differs=1)
    assert Counter(key[2] for key, r in rows.items() if r["archived_external"]["status"] == "metadata_differs") == {
        "operon-seed.zscore": 9, "operon-seed.min_max_scale": 4, "operon-seed.softmax": 4, "spatial.normalize": 2}
    difference, = [c for c in cases if c["conclusion"] == "fail"]
    assert difference == rows["operon-seed", "2.0.0", "operon-seed.transpose"]["archived_external"]["cases"][0]
    assert difference["metric"] == "exact" and difference["expected"] == difference["observed"]
    assert canonical(difference["expected"]) != canonical(difference["observed"])


def test_comparisons_keep_numerical_mismatches_and_check_the_source_digest():
    meta = dict(operator_id="example.test", inputs={"file": "text"}, parameters={})
    spec = dict(input={"source": "synthetic", "file": "x"}, parameters={}, scope="one cell",
                limitations="finite input", reference=dict(implementation="example", version="1"),
                expected=[1.0], observed=[2.0], metric="max_abs", tolerance=0.01)
    assert _compare(meta, spec)["conclusion"] == "fail"
    row = dict(identity=("example", "1.0.0", "example.test"), source_sha256=_sha(b"original"),
               metadata_sha256=_sha(canonical(meta)), validation_sha256=None, replay=[], comparisons=[],
               wheel="fixture.whl", wheel_sha256="a" * 64, role=None, inputs={}, outputs={},
               incompatible_declaration="missing python_runtime", role_error="unavailable")
    recorded = dict(row, incompatible_declaration=row["role_error"],
                    external=dict(status="incompatible_declaration", cases=[], form_metadata=None))
    assert _inspect_original(row, meta, b"original", recorded)["cases"] == []
    with pytest.raises(AssertionError):
        _inspect_original(row, meta, b"modified", recorded)
    with pytest.raises(AssertionError):
        _inspect_original(row, meta, b"original", dict(recorded, wheel_sha256="b" * 64))
