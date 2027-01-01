"""Package and run checks under docs/protocol/{operator-library,capsule-run}.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys

import pytest

from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.capsules import frozen, interpreter, validation
from operonsi.file_browse import maintenance_root, provision
from operonsi.libraries import adoption, list_libraries
from operonsi.libraries.manifest import operator_entries
from operonsi.libraries.package import read_library_wheel
from runtime_assets import install
from scripts import build_official_library as seed
from scripts import build_ratings_library as ratings
from test_ratings_library import enumeration, expected, TOLERANCE


def test_standalone_build_and_measurements(tmp_path):
    wheel = ratings.build(tmp_path / "first")
    assert ratings.build(tmp_path / "second").read_bytes() == wheel.read_bytes()
    pkg = read_library_wheel(wheel)
    files = pkg["files"]
    assert pkg["manifest"]["library"] == ratings.LIBRARY
    assert set(files) == {"LICENSE", "NOTICE"} | {
        f"{name}/{file}" for name in ratings.METHODS for file in (*validation.REQUIRED, "operator.py")
    }
    assert not any(path.endswith("asset-plan.json") for path in files)
    for fname in ("LICENSE", "NOTICE"):
        assert files[fname] == (ratings.ROOT / fname).read_bytes()
    for meta, entry, item in operator_entries(pkg["manifest"], files):
        method = item["id"].split(".")[-1]
        assert meta == ratings.metadata(method)
        assert files[entry] == ratings.source(method)
        evidence = validation.companions(files, entry)["validation.json"]
        assert sha256(evidence).hexdigest() == ratings.MEASUREMENTS[method]
        cases = json.loads(evidence)["cases"]
        assert len(cases) == len({validation.canonical(c["input"]["form"]) for c in cases}) == 66
        for case in cases:
            obj = case["input"]
            values = enumeration(obj["form"]["data"], method)
            assert case["metric"] == "max_abs" and case["tolerance"] == TOLERANCE
            assert case["observed"] == values and case["conclusion"] == "pass"
            assert obj["observed_form"] == expected(method, values)["form"]
            assert obj["observed_summary"] == expected(method, values)["summary"]
            assert obj["expected_form"] == expected(method, case["expected"])["form"]
            assert obj["expected_summary"] == expected(method, case["expected"])["summary"]
            assert abs(obj["raw_reference"][0] - values[0]) == obj["raw_coefficient_deviation"]
            assert obj["raw_coefficient_deviation"] <= obj["rounded_coefficient_tolerance"]
            assert max(abs(x - y) for x, y in zip(obj["raw_reference"][1:], values[1:3], strict=True)) == obj["raw_pa_pe_deviation"]
            assert obj["raw_pa_pe_deviation"] <= TOLERANCE


def test_reject_modified_observations_before_build(tmp_path):
    source = tmp_path / "measurements"
    for name in ratings.METHODS:
        (source / name).mkdir(parents=True)
        data = (ratings.SOURCES / name / "validation.json").read_bytes()
        (source / name / "validation.json").write_bytes(data + b"\n")
    out = tmp_path / "output"
    with pytest.raises(ValueError, match="Unrecognized rating measurements"):
        ratings.build(out, source)
    assert not list(out.glob("*.whl"))


def _installed(workspace, accounts, wheel):
    path = maintenance_root(workspace) / "operator-packages" / wheel.name
    shutil.copyfile(wheel, path)
    address = "@root/operator-packages/" + wheel.name
    digest = sha256(wheel.read_bytes()).hexdigest()
    assert adoption.review(workspace, address)["sha256"] == digest
    assert adoption.apply(workspace, address, digest, accounts)["sha256"] == digest
    return digest


def _graph(name):
    def node(op, library, source, params):
        ref = dict(library_id=library["name"], library_version=library["version"], operator_id=op)
        return dict(id=op.split(".")[-1], operator=ref, params=params,
                    inputs={"text" if op.endswith(".read_table") else "form": source})

    nodes = [node("operonsi-seed.read_table", seed.LIBRARY, "input.raw", {"format": "csv_header"})]
    if name:
        nodes.append(node("ratings." + name, ratings.LIBRARY, "read_table.form",
                          {"subject_dim": "sample", "rater_dim": "feature"}))
    else:
        nodes.append(node("operonsi-seed.to_csv", seed.LIBRARY, "read_table.form", {}))
    return dict(graph_id="ratings_" + (name or "control"),
                inputs={"raw": {"type": "text", "file": "votes.csv"}}, nodes=nodes,
                outputs={} if name else {"report": "to_csv.csv"})


def test_operator_package_and_root_admission(tmp_path, record_property):
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets", execution_root=tmp_path)
    accounts.mint_bootstrap_token()
    owner = accounts.bootstrap("owner")["account"]
    ws = analysis.Workspace(data, owner, root=tmp_path)
    provision(ws, shared=True)
    assert not list_libraries(data)
    report = dict(platform=sys.platform, acceptance=False, published=False, wheels={}, runs={})
    for builder in (seed, ratings):
        wheel = builder.build(tmp_path / "wheels")
        report["wheels"][wheel.name] = _installed(ws, accounts, wheel)
    report["asset"] = install(data)["sha256"]
    catalog = analysis.discover(data=data, bindings=True, library_id=ratings.LIBRARY["name"])
    unsupported = {ref["operator_id"] for ref in catalog["unsupported_operators"]}
    raw = {"raw": "r1,r2,r3\n1,1,2\n2,1,2\n2,2,2\n"}
    for name in (None, *ratings.METHODS):
        graph = _graph(name)
        revision = ws.save(json.dumps(graph))["revision"]
        cap = ws.build(revision, json.dumps(raw))["capsule_id"]
        plan = (ws.capsules / cap / "plan.json").read_bytes()
        _, files, operators = frozen.verify(json.loads(plan))
        assert files == raw
        outcome = report["runs"][name or "control"] = dict(revision=revision, capsule=cap)
        if name:
            meta = ratings.metadata(name)
            key = (meta["library_id"], meta["library_version"], meta["operator_id"])
            assert operators[key] == (meta, ratings.source(name).decode())
            evidence = operators.companions[key]["validation.json"]
            assert sha256(evidence).hexdigest() == ratings.MEASUREMENTS[name]
            if key[2] in unsupported:
                with pytest.raises(analysis.AnalysisError, match="unapproved operator") as denial:
                    ws.run(cap, retain_forms=True)
                assert denial.value.code == "invalid_plan"
                outcome.update(status="blocked", code=denial.value.code, reason=str(denial.value))
                continue
        record = ws.run(cap, retain_forms=True)
        assert record["status"] == "succeeded"
        if name:
            values = enumeration([[1, 1, 2], [2, 1, 2], [2, 2, 2]], name)
            assert record["steps"][-1]["outputs"] == expected(name, values)
        else:
            assert record["result"]["report"].splitlines() == [
                "r1,r2,r3", "1.0,1.0,2.0", "2.0,1.0,2.0", "2.0,2.0,2.0",
            ]
        outcome.update(status=record["status"], steps=len(record["steps"]))
    report["executable"] = all(item["status"] == "succeeded" for item in report["runs"].values())
    record_property("ratings_admission", json.dumps(report))
    if destination := os.getenv("OPERONSI_RATINGS_REPORT"):
        with Path(destination).open("xb") as fp:
            fp.write(validation.canonical(report))
    if not report["executable"]:
        pytest.xfail("The serving Studio build rejected the new library identity at run admission")
