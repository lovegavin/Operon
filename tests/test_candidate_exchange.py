"""Offline candidate plan round trips and admission boundaries per docs/protocol/capsule.md."""

from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from operonsi import table_wheel
from operonsi.capsules import exchange, frozen, interpreter, validation
from operonsi.capsules.validation import canonical
from scientific_observations import digest, folders, identity, observed, read
from scripts.form_candidates import VERSIONS, candidate
from test_packaged_scientific_replay import _packages, _write


def _hashes(files):
    return {k: sha256(v).hexdigest() for k, v in files.items()}


def _catalog(ops, bases, rows, packages):
    catalog = frozen.Operators()
    replacements, definitions = {}, {}
    for base, pair in ops.items():
        entry = rows[base]
        folder = base[2] if base[0] == "tables" else base[2].split(".", 1)[1]
        contents = packages[entry["wheel"]]
        parts = {k: contents[folder + "/" + k] for k in table_wheel.OPERATOR_FILES}
        assert _hashes(parts) == entry["files"]
        assert parts["operator.py"] == pair[1].encode() and json.loads(parts["operator.json"]) == pair[0]
        key = base
        if base in bases:
            row = bases[base]
            key, pair = candidate(base, pair)
            assert key == tuple(row["identity"]) and key not in rows
            supplied = {name: text.encode() for name, text in row["contents"].items()}
            assert supplied.keys() == parts.keys() and _hashes(supplied) == row["files"]
            assert supplied["asset-plan.json"] == parts["asset-plan.json"]
            assert supplied["operator.json"] == canonical(pair[0])
            assert supplied["operator.py"] == pair[1].encode()
            assert json.loads(supplied["validation.json"])["cases"] == [
                m["measurement"] for m in row["reference_replay"]]
            parts = supplied
            replacements[base] = key
        validation.check_files(key, pair, parts, definitions=definitions)
        assert key not in catalog
        catalog[key] = pair
        catalog.companions[key] = parts
    return catalog, replacements


def _roundtrip(path, bases, rows, packages, output):
    files = [path / name for name in (exchange.NAME, "record.json", "inputs.json", path.name + ".opgraph")]
    before = {p.name: digest(p) for p in files}
    graph, raw, ops, record = observed(path)
    assert record["status"] == "succeeded"
    catalog, changes = _catalog(ops, bases, rows, packages)
    assert changes
    revision = deepcopy(graph)
    changed = {}
    for node in revision["nodes"]:
        base = identity(node["operator"])
        if base in changes:
            node["operator"]["library_version"] = changes[base][1]
            assert identity(node["operator"]) == changes[base]
            changed[node["id"]] = dict(base=base, candidate=changes[base])
    for base, row in bases.items():
        original = row["original_run"]
        if original["folder"] == path.name:
            assert original["capsule"] == record["capsule_id"] and original["run"] == record["run_id"]
            assert changed[original["node"]]["base"] == base
    requirements = frozen.check_requirements(revision, catalog)
    assert {identity(ref) for ref in requirements["operators"]} == catalog.keys()
    plan = frozen.freeze(revision, raw, catalog)
    assert plan["capsule_id"] != record["capsule_id"] and revision != graph
    serialized = canonical(plan)
    target = _write(output / (path.name + ".opcapsule"), exchange.pack(serialized))
    unpacked = exchange.unpack(target.read_bytes())
    assert unpacked == serialized
    inspected = json.loads(unpacked, object_pairs_hook=interpreter._unique_fields)
    assert inspected == plan
    new_graph, new_raw, delivered = frozen.verify(inspected)
    assert new_graph == revision and new_raw == raw and delivered == catalog
    details = frozen.describe_verified(inspected, new_graph, delivered)
    assert len(details["asset_plan"]["entries"]) == requirements["asset_count"]
    assert {identity(r) for r in details["operators"]} == catalog.keys()
    rejections = []
    for item in details["operators"]:
        key = identity(item)
        parts = catalog.companions[key]
        assert item["validation"]["sha256"] == sha256(parts["validation.json"]).hexdigest()
        assert item["source_sha256"] == sha256(parts["operator.py"]).hexdigest()
        assert item["documentation"]["markdown"]
        if key in changes.values():
            assert item["documentation"]["markdown"].encode() == parts["operator.md"]
            with pytest.raises(ValueError, match="^unapproved operator: ") as failure:
                interpreter.check_trusted({key: delivered[key]})
            assert str(failure.value) == f"unapproved operator: {key!r}"
            rejections.append(dict(identity=key, reason=str(failure.value)))
        else:
            interpreter.check_trusted({key: delivered[key]})
    with pytest.raises(ValueError, match="^unapproved operator: ") as exc:
        frozen.verify(inspected, check_operators=interpreter.check_trusted)
    assert str(exc.value) in {r["reason"] for r in rejections}
    assert {p.name: digest(p) for p in files} == before
    return dict(folder=path.name, original_files=before, original_capsule=record["capsule_id"],
                original_run=record["run_id"], replacements=changed, capsule_id=plan["capsule_id"],
                archive=target.name, archive_sha256=digest(target), plan_sha256=sha256(unpacked).hexdigest(),
                manifest=plan["manifest"], requirements=requirements, rejected=rejections, admission=str(exc.value))


@pytest.mark.skipif(not os.getenv("OPERONSI_CANDIDATE_EXCHANGE"), reason="Requires pinned candidate observations")
def test_new_plan_roundtrip_without_admission(tmp_path, record_property):
    pin = os.environ["OPERONSI_TEST_SUMS_SHA256"]
    report_path = Path(os.environ["OPERONSI_CANDIDATE_INPUT"])
    assert digest(report_path) == os.environ["OPERONSI_CANDIDATE_SHA256"]
    report = read(report_path)
    assert report["base_sums_sha256"] == pin and report["registered"] is False
    rows, packages, _ = _packages(Path(os.environ["OPERONSI_TEST_LIBRARY_DIR"]), pin, tmp_path / "wheels")
    bases = {tuple(r["base"]): r for r in report["results"]}
    assert len(bases) == report["operators"] == len(report["results"])
    assert bases.keys() == {key for key in rows if key[:2] in VERSIONS}
    contexts = {r["original_run"]["folder"] for r in bases.values()}
    paths = {p.name: p for p in folders() if p.name in contexts}
    assert paths.keys() == contexts
    output = Path(os.environ["OPERONSI_CANDIDATE_EXCHANGE"])
    output.mkdir()
    plans = [_roundtrip(p, bases, rows, packages, output) for p in paths.values()]
    unique = {tuple(x["identity"]) for plan in plans for x in plan["rejected"]}
    assert unique == {tuple(r["identity"]) for r in bases.values()} and len(unique) == len(bases)
    summary = dict(acceptance=False, registered=False, executions=0, admitted=0, exchanged=len(plans),
                   rejected_plans=len(plans), rejected_identities=len(unique), roles=Counter(r["role"] for r in bases.values()),
                   candidates_sha256=digest(report_path), base_sums_sha256=pin, test_sha256=digest(Path(__file__)))
    payload = canonical(dict(summary, results=plans, scope="Static exchange and unapproved identity checks only. "
                             "No candidate environment assembly, run, installation or release."))
    _write(output / "results.json", payload)
    record_property("candidate_exchange", canonical(dict(summary, sha256=sha256(payload).hexdigest())).decode())
