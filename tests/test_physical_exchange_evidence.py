"""Reconcile physical capsule exchanges separately from delegation under docs/protocol/capsule-run.md."""

from datetime import datetime
import json
import os
from pathlib import Path
import re
from xml.etree import ElementTree

import pytest

from operonsi.operator_runtime_asset import FILENAME, SHA256
from test_codex_portable_peer_live import TABLE_WHEEL, _release_sums
from test_physical_delegation import _driver_files
from test_physical_evidence import _physical_report
from test_physical_exchange import _manifest, _plan
from test_public_case_matrix import TASKS, TOLERANCE, _hash, _write
from test_public_case_reference import _case_matrix, _read


SYSTEMS = {"windows": "win32", "linux": "linux"}


def _property(path, name):
    suite, = ElementTree.parse(path).getroot().findall("testsuite")
    assert all(suite.get(key) == "0" for key in ("errors", "failures", "skipped"))
    property_, = suite.findall(f".//property[@name='{name}']")
    return property_.attrib["value"]


def _references(root):
    roots = {system: root / system for system in SYSTEMS}
    replays = {system: root / ("replay-" + system) for system in SYSTEMS}
    cases = _case_matrix(roots, replays, root / "reference-linux/reference.json")
    references, digests = {}, {}
    for system in SYSTEMS:
        reference = root / ("reference-" + system) / "reference.json"
        reference_hash = _hash(reference)
        audit = root / f"audit-{system}.json"
        assert _read(audit) == dict(cases, software_reference_sha256=reference_hash)
        assert _property(root / f"reference-{system}.xml", "reference_sha256") == reference_hash
        counts = json.loads(_property(root / f"audit-{system}.xml", "cross_os_case_audit"))
        assert counts == dict(sha256=_hash(audit), runs=30, tasks=5)
        data = _read(reference)
        assert data["limits"] == TOLERANCE and data["acceptance"] is False
        assert all(set(group) == set(TASKS) and all(item["checks"] for item in group.values())
                   for group in data["cases"].values())
        digests[system] = dict(audit_sha256=_hash(audit), reference_sha256=reference_hash,
                               versions=data.pop("versions"))
        references[system] = data
    assert references["windows"] == references["linux"]
    return cases, digests


def _packages(delegation):
    packages, installed = {}, {}
    for system, platform in SYSTEMS.items():
        archive = Path(os.environ["OPERONSI_EXCHANGE_" + platform.upper() + "_ARCHIVE"])
        sums = _release_sums(archive.parent)
        digest = _hash(archive)
        assert digest == sums[archive.name] == delegation["endpoints"][platform]["package"]["archive_sha256"]
        assert _hash(archive.parent / FILENAME) == sums[FILENAME] == SHA256
        assert delegation["endpoints"][platform]["package"]["runtime_sha256"] == SHA256
        packages[system] = digest
        for pattern in (TABLE_WHEEL, "operonsi_library-operonsi-seed-*.whl", "operonsi_library-operonsi-spatial-*.whl"):
            wheel, = archive.parent.glob(pattern)
            assert _hash(wheel) == sums[wheel.name] == installed.setdefault(wheel.name, sums[wheel.name])
    return packages, installed


def _witness(folder, seen, *, binding, archive, installed, ids, peer):
    for key, value in binding.items():
        assert seen[key] == value
    pkg = seen["package"]
    assert pkg["platform"] == binding["machine"]["system"] and pkg["archive_sha256"] == archive
    assert pkg["host_python_on_path"] is False and pkg["mode"] == "portable" and pkg["local_operators"] == 0
    assert pkg["runtime_sha256"] == SHA256
    assert seen["installed"] == installed and seen["peer_files"] == peer
    assert seen["runs"] == ids and seen["acceptance"] is False
    assert _read(folder / "parameters.json") == json.loads(json.dumps(_plan()))
    assert seen["files"] == _manifest(folder)
    start, end = (datetime.fromisoformat(seen[key]) for key in ("start", "end"))
    assert start.tzinfo and end.tzinfo and start < end
    return start, end


def _installations(root, delegation, cases, packages, installed):
    nonce = (root / "nonce.txt").read_text(encoding="ascii").strip()
    assert re.fullmatch("[0-9a-f]{32}", nonce)
    runner = _hash(Path(__file__).with_name("test_physical_exchange.py"))
    drivers = _driver_files()
    evidence = {}
    for system, platform in SYSTEMS.items():
        endpoint = delegation["endpoints"][platform]
        assert endpoint["witness"]["nonce"] != nonce
        bind = dict(nonce=nonce, build=endpoint["build"], runner=runner, drivers=drivers,
                    machine=endpoint["witness"]["machine"])
        previous = None
        for replay in (False, True):
            name = ("replay-" if replay else "") + system
            seen = _read(root / (name + ".json"))
            other = "windows" if system == "linux" else "linux"
            peer = _read(root / (other + ".json")) if replay else None
            rows = [row for row in cases["runs" if replay else "originals"]
                    if row["receiver" if replay else "system"] == system]
            assert len(rows) == (15 if replay else 5)
            start, end = _witness(root / name, seen, binding=bind, archive=packages[system],
                                  installed={} if replay else installed, ids=[row["run"] for row in rows],
                                  peer=peer["files"] if replay else None)
            if replay:
                # Compare timestamps only within one device.
                assert previous < start
            previous = end
            for row in rows:
                path = root / name / row["task"]
                if replay:
                    path /= str(row["attempt"])
                proof = _read(path / "proof.json")
                assert proof["package"] == seen["package"] and proof["acceptance"] is False
                assert proof["run"] == row["run"]
                if replay:
                    assert proof["source"] == peer["package"] and row["source"] == other
                    assert row["source_archive_sha256"] == packages[other]
                    assert row["receiver_archive_sha256"] == packages[system]
                else:
                    assert "source" not in proof and "reference" not in proof
            evidence[name] = dict(sha256=_hash(root / (name + ".json")), files=len(seen["files"]),
                                  runs=seen["runs"], machine_sha256=bind["machine"]["machine_sha256"])
    return evidence


def _separate(groups):
    included = set()
    for ids in groups.values():
        assert len(set(ids)) == len(ids) and not included.intersection(ids)
        assert all(re.fullmatch("run_[0-9a-f]{32}", run) for run in ids)
        included.update(ids)


def _counts(root, cases, delegation):
    old = delegation["excluded_runs"]
    jobs = delegation["jobs"]
    assert len(jobs) == 32 and all(job["baseline"] in old for job in jobs)
    for row in cases["originals"]:
        system, task = row["system"], row["task"]
        baseline = Path(os.environ["OPERONSI_CASE_" + system.upper()]) / task / "proof.json"
        original = _read(baseline)
        for key in ("revision", "capsule", "graph_sha256", "inputs_sha256", "plan_sha256", "ports", "results"):
            assert row[key] == original[key]
        matching = [job for job in jobs if job["source"] == SYSTEMS[system] and job["task"] == task]
        assert len([job for job in matching if not job["outage"]]) == 3
        assert all(job["baseline"] == original["run"] and job["capsule"] == row["capsule"] for job in matching)
    groups = dict(prior_runs=old, delegations=[job["run"] for job in jobs if not job["outage"]],
                  outages=[job["run"] for job in jobs if job["outage"]],
                  baselines=[row["run"] for row in cases["originals"]],
                  independent=[row["run"] for row in cases["runs"]], unwitnessed=[])
    lost = root / "dropped-ssh-unwitnessed.json"
    if lost.exists() or os.getenv("OPERONSI_EXCHANGE_DROPPED_SHA256"):
        assert _hash(lost) == os.environ["OPERONSI_EXCHANGE_DROPPED_SHA256"]
        dropped = _read(lost)
        assert dropped["included"] is False and dropped["completed_host_witness"] is False
        groups["unwitnessed"] = sorted(v["run"] for v in dropped["proofs"].values())
    _separate(groups)
    return groups


@pytest.mark.skipif(not os.getenv("OPERONSI_EXCHANGE_PROOF"), reason="Requires two physical devices and exchanged plans")
def test_physical_replay_provenance(record_property):
    root = Path(os.environ["OPERONSI_EXCHANGE_PROOF"])
    prior = Path(os.environ["OPERONSI_PHYSICAL_REPORT"])
    delegation = _physical_report()
    assert _read(prior) == delegation
    packages, installed = _packages(delegation)
    cases, checks = _references(root)
    evidence = _installations(root, delegation, cases, packages, installed)
    groups = _counts(root, cases, delegation)
    report = dict(acceptance=False, physical_hosts=delegation["physical_hosts"], distinct_physical_hosts_verified=True,
                  build=delegation["endpoints"]["linux"]["build"], archive_sha256=packages, installed=installed,
                  runtime_sha256=SHA256,
                  datasets=cases["datasets"], tasks=cases["tasks"], baseline_runs=len(groups["baselines"]),
                  cross_os_recomputations=len(groups["independent"]), remote_delegations=len(groups["delegations"]),
                  outages=len(groups["outages"]), run_ids=groups, delegation_sha256=_hash(prior), checks=checks,
                  witnesses=evidence, dropped_sha256=os.getenv("OPERONSI_EXCHANGE_DROPPED_SHA256"),
                  independent_steps=sum(len(row["ports"]) for row in cases["runs"]),
                  independent_files=sum(len(row["results"]) for row in cases["runs"]),
                  trials=[{key: row[key] for key in ("source", "receiver", "task", "attempt", "baseline", "run",
                                                    "capsule", "plan_sha256", "record_sha256", "comparison_sha256")}
                          for row in cases["runs"]])
    path = Path(os.environ["OPERONSI_EXCHANGE_REPORT"])
    _write(path, report)
    record_property("physical_exchange_sha256", _hash(path))


@pytest.mark.parametrize("fault", ["machine", "runner", "nonce", "build", "files", "peer_files", "package",
                                    "installed", "runs", "time", "replacement", "runtime"])
def test_witness_rejects_substitutions(tmp_path, fault):
    _write(tmp_path / "parameters.json", _plan())
    binding = dict(machine={"system": "linux"}, runner="1"*64, nonce="a"*32, build=5)
    package = dict(archive_sha256="b"*64, platform="linux", mode="portable", local_operators=0,
                   host_python_on_path=False, runtime_sha256=SHA256)
    peer = {"source": "c"*64}
    ids = ["run_" + "5"*32]
    seen = dict(**binding, acceptance=False, files=_manifest(tmp_path), peer_files=peer, runs=ids,
                installed={}, package=package, start="2026-01-01T00:00:00+00:00", end="2026-01-01T00:01:00+00:00")
    expected = dict(binding=binding, archive="b"*64, installed={}, ids=ids, peer=peer)
    _witness(tmp_path, seen, **expected)
    if fault == "replacement":
        (tmp_path / "extra").write_bytes(b"unexpected file")
    elif fault == "time":
        seen["end"] = seen["start"]
    elif fault == "runtime":
        seen["package"] = dict(package, runtime_sha256="0"*64)
    elif fault == "package":
        seen["package"] = dict(package, archive_sha256="0"*64)
    else:
        seen[fault] = None
    with pytest.raises(AssertionError):
        _witness(tmp_path, seen, **expected)


@pytest.mark.parametrize("group", ["prior_runs", "delegations", "outages", "baselines", "independent", "unwitnessed"])
def test_run_counts_must_be_disjoint(group):
    groups = {key: ["run_" + str(i)*32] for i, key in enumerate(
        ("prior_runs", "delegations", "outages", "baselines", "independent", "unwitnessed"))}
    _separate(groups)
    groups[group].append(groups["independent"][0])
    with pytest.raises(AssertionError):
        _separate(groups)
