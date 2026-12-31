"""Bind portable observations to the frozen inputs under docs/protocol/capsule-run.md."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree

from operonsi.capsules import exchange, frozen, interpreter
from operonsi.graphs.bindings import operator_ref
from scientific_observations import digest, identity, read
from scripts.build_operator_runtime import FILENAME, SHA256
from test_partition_graph import graph, raw, verify_run
from test_packaged_scientific_replay import REFERENCE_SERIES, PRE_MIGRATION, _reference_key
from test_public_case_matrix import TASKS, _graphs, _verify
from test_public_case_reference import _case_matrix, _check_output
from test_release_evidence_inventory import _archived_files, _portable_wheels
from test_source_file_measurements import IDENTIFIERS


ARCHIVES = {
    "linux": "operon-1.0.2-portable-linux-x86_64.tar.gz",
    "windows": "operon-1.0.2-portable-windows-x86_64.zip",
}


def _portable_graph(expected):
    """Use original Studio 1.0.2 IDs in the expected graph only, leaving all evidence intact."""
    nodes = []
    for node in expected["nodes"]:
        key = identity(node["operator"])
        assert key[:2] in REFERENCE_SERIES
        old = _reference_key(key, PRE_MIGRATION[key[:2]])
        nodes.append(dict(node, operator=operator_ref(old)))
    return dict(expected, nodes=nodes)


def _portable_catalog(folder, published):
    wheels = _portable_wheels()
    assert published.keys() == wheels.keys()
    catalog = {}
    for name, release in wheels.items():
        raw = (folder / name).read_bytes()
        assert sha256(raw).hexdigest() == published[name]
        for metadata, source, _ in _archived_files(release, raw):
            key = identity(metadata)
            assert key[:2] == release and key not in catalog
            interpreter.check_trusted({key: (metadata, source.decode())})
            declaration, implementation = interpreter._APPROVED[key]
            catalog[key] = dict(wheel=name, wheel_sha256=published[name], scope="released",
                                metadata_sha256=declaration, source_sha256=implementation)
    assert catalog.keys() == {k for k in interpreter.PUBLISHED_IDENTITIES if k[:2] in wheels.values()}
    return catalog


def _properties(path, count):
    tree = ElementTree.parse(path)
    cases = list(tree.iter("testcase"))
    assert len(cases) == count
    assert not any(list(tree.iter(tag)) for tag in ("failure", "error", "skipped"))
    return [(p.get("name"), p.get("value")) for p in tree.iter("property")]


def _one(properties, key):
    value, = [v for k, v in properties if k == key]
    return value


def _platform(package, side, pins):
    assert package["platform"] == ("win32" if side == "windows" else "linux")
    assert package["mode"] == "portable" and package["host_python_on_path"] is False
    assert package["local_operators"] == 0 and package["runtime_sha256"] == SHA256
    assert package["archive_sha256"] == pins[ARCHIVES[side]]
    assert package.get("wheels", {}).items() <= pins.items()


def _inspect(folder, task, side, archived, pins):
    proof = read(folder / "proof.json")
    assert proof["task"] == task and proof["acceptance"] is False
    _platform(proof["package"], side, pins)
    plan = json.loads(exchange.unpack((folder / exchange.NAME).read_bytes()),
                      object_pairs_hook=interpreter._unique_fields)
    g, inputs, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    record = read(folder / "record.json")["record"]
    interpreter.verify_record(record, g, ops)
    assert record["status"] == "succeeded" and record["run_id"] == proof["run"]
    assert record["capsule_id"] == proof["capsule"] == plan["capsule_id"]
    assert digest(folder / "record.json") == proof["record_sha256"]
    assert digest(folder / exchange.NAME) == proof["capsule_file_sha256"]
    assert set(ops) == {identity(s["operator"]) for s in record["steps"]}
    for step in record["steps"]:
        row = archived[identity(step["operator"])]
        assert row["scope"] == "released" and pins[row["wheel"]] == row["wheel_sha256"]
        for key in ("metadata_sha256", "source_sha256"):
            assert step[key] == row[key]
    _check_output(folder, record, g)
    return proof, g, inputs, record


def _additional(folder, task, trial, side, archived, pins):
    path = folder / task
    proof, g, inputs, record = _inspect(path, task, side, archived, pins)
    extra = _verify(record, path, task, g, inputs, path / (task + ".opgraph"))
    assert extra.items() <= proof.items()
    assert all(proof[key] == trial[key] for key in ("results", "run", "capsule"))
    if task.startswith("partition_"):
        assert g == _portable_graph(graph(task.removeprefix("partition_"))) and inputs == raw()
        checks = verify_run(record, g)
        assert len(checks) == 4 and checks.keys() == trial["checks"].keys()
        for method, check in checks.items():
            old = trial["checks"][method]
            assert old["observed"] == check["observed"]
            assert old["error"] <= old["tolerance"] == check["tolerance"]
            assert check["error"] <= check["tolerance"]
    else:
        import pandas as pd

        kind, variant = task.split("_", 1)
        delimiter = {"csv": ",", "tsv": "\t"}[kind]
        ids = IDENTIFIERS[variant]
        lines = [f"id{delimiter}x"] + [f"{key}{delimiter}{j}" for j, key in enumerate(ids)]
        assert inputs == {"table": "\n".join(lines) + "\n"}
        assert trial["input_sha256"] == sha256(inputs["table"].encode()).hexdigest()
        assert trial["expected"] == trial["observed"] == ids
        assert record["steps"][0]["outputs"]["form"]["info"]["id"] == ids
        table = pd.read_csv(path / "table_csv.csv", dtype={"id": str, "x": float})
        assert table["id"].tolist() == ids and table["x"].tolist() == list(range(len(ids)))
    return extra, record


def _evidence(spec, file, release, published):
    snapshot = file(spec["snapshot"])
    distribution = read(snapshot)
    assert not distribution["acceptance"] and distribution["operator_release_manifest"] == release
    pins = distribution["artifact_pins"]
    sums = snapshot.with_name("SHA256SUMS.txt")
    assert digest(sums) == distribution["sums"]
    assert pins == {name: value for value, name in (line.split() for line in sums.read_text().splitlines())}
    assert pins[FILENAME] == SHA256
    assert pins == {name: digest(snapshot.with_name(name)) for name in pins}
    archived = _portable_catalog(snapshot.parent, published)
    assert pins.keys() == set(ARCHIVES.values()) | published.keys() | {FILENAME}
    assert published.items() <= pins.items()
    for side, name in ARCHIVES.items():
        assert pins[name] == spec["archive_sha256"][side]
    reference, report = file(spec["reference"]), file(spec["audit"])
    assert _one(_properties(file(spec["reference_junit"]), 1), "reference_sha256") == digest(reference)
    result = read(report)
    prop = _one(_properties(file(spec["audit_junit"]), 1), "cross_os_case_audit")
    assert json.loads(prop) == dict(sha256=digest(report), runs=30, tasks=5)
    assert not read(reference)["acceptance"]
    roots = {side: Path(spec[side]["originals"]) for side in ("windows", "linux")}
    peers = {side: Path(spec[side]["replayed"]) for side in ARCHIVES}
    graphs = {task: _portable_graph(expected) for task, expected in _graphs().items()}
    assert result == _case_matrix(roots, peers, reference, graphs=graphs)
    assert result["distinct_physical_hosts_verified"] is False and result["remote_delegations"] == 0
    return roots, peers, result, pins, archived


def portable_results(spec, file, release, published, observations):
    roots, peers, matrix, pins, archived = _evidence(spec, file, release, published)
    used = {r["run"] for r in observations["results"]}
    measured, extra, original = [], [], {}
    by_task = Counter()
    identities = set()
    for side in ARCHIVES:
        for key, count, home, repeats in (("baseline_junit", 3, roots[side], 1),
                                          ("peer_junit", 1, peers[side], 3)):
            properties = _properties(file(spec[side][key]), count)
            assert [v for k, v in properties if k == "runtime_sha256"] == [SHA256]*count
            evidence = [json.loads(v) for k, v in properties if k == "public_workflow"]
            assert len(evidence) == len(TASKS)*repeats
            for row in evidence:
                task = row["task"]
                assert task in TASKS
                sub = home / task
                if repeats == 3:
                    assert row["attempt"] in (1, 2, 3)
                    sub = sub / str(row["attempt"])
                    _platform(row["source"], "windows" if side == "linux" else "linux", pins)
                proof, _, _, record = _inspect(sub, task, side, archived, pins)
                assert proof == row and row["run"] not in used
                if repeats == 1:
                    assert len(proof["package"]["wheels"]) == 3
                    assert proof["package"]["wheels"] == {
                        archived[identity(step["operator"])]["wheel"]: archived[identity(step["operator"])]["wheel_sha256"]
                        for case in TASKS for step in read(home / case / "record.json")["record"]["steps"]}
                else:
                    assert "wheels" not in proof["package"]
                    source = "linux" if side == "windows" else "windows"
                    assert proof["source"] == read(roots[source] / task / "proof.json")["package"]
                used.add(row["run"])
                identities.update(identity(s["operator"]) for s in record["steps"])
                by_task[side, task] += 1
                measured.append(dict(system=side, task=task, run=row["run"], capsule=row["capsule"],
                                     attempt=row.get("attempt", 0), reference=row.get("reference"),
                                     record_sha256=row["record_sha256"], proof_sha256=digest(sub / "proof.json")))
        props = _properties(file(spec[side]["baseline_junit"]), 3)
        for key, label in (("identifiers", "identifier"), ("partitions", "partition")):
            report = file(spec[side][key])
            assert digest(report) == _one(props, label + "_round_trip_sha256")
            doc = read(report)
            assert not doc["acceptance"]
            _platform(doc["package"], side, pins)
            if key == "identifiers":
                trials = {r["case"]: r for r in doc["trials"]}
                assert set(trials) == {c + "_" + v for c in ("csv", "tsv") for v in IDENTIFIERS}
                assert len(doc["trials"]) == 4
                assert doc["wheel_sha256"] == next(h for name, h in pins.items() if "operon-seed-" in name)
            else:
                trials = doc["trials"]
                assert set(trials) == {"partition_pairs", "partition_information"}
                assert doc["physical_counts_added"] == 0
                assert doc["wheels"] == {n: h for n, h in pins.items() if "operon-partition-" in n or "operon-seed-" in n}
            for task, trial in trials.items():
                meta, record = _additional(report.parent, task, trial, side, archived, pins)
                assert read(report.parent / task / "proof.json")["package"] == doc["package"]
                assert meta["run"] not in used
                used.add(meta["run"])
                same = dict(record, run_id=None)
                assert original.setdefault(task, same) == same
                identities.update(identity(s["operator"]) for s in record["steps"])
                extra.append(dict(system=side, **meta))
    assert by_task == {(s, task): 4 for s in ARCHIVES for task in TASKS}
    assert len(extra) == 12 and len(measured) == 40
    assert {r["run"] for r in measured} == {r["run"] for r in matrix["originals"] + matrix["runs"]}
    assert len({r["capsule"] for r in measured + extra}) == 11
    return dict(acceptance=False, additional_physical_devices=0, cross_os=matrix["cross_os_recomputations"],
                datasets=matrix["datasets"], tasks=matrix["tasks"], baseline=matrix["baseline_runs"],
                synthetic=extra, public_runs=measured, identities=sorted(identities),
                scope="Original Studio 1.0.2 archives with separate released wheels and local runtime, "
                      "same physical host. Four identifier and two partition controls per system.")
