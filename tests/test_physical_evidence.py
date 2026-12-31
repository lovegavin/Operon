"""Reconcile the two devices and the separate raw-input runs under docs/protocol/capsule-run.md."""

from copy import deepcopy
import json
import os
from pathlib import Path
import re

import pytest

from test_cross_system_delegation import PLATFORMS, _read
from test_delegation_evidence import _reconcile
from test_physical_delegation import CHANNEL, _driver_files
from test_public_case_matrix import TASKS, _hash, _write


def _devices(folder, connection, endpoints, drivers):
    nonce = connection["nonce"]
    assert re.fullmatch("[0-9a-f]{32}", nonce)
    assert set(connection["ports"]) == set(PLATFORMS)
    assert len(set(connection["ports"].values())) == 2
    assert all(type(p) is int and 1024 <= p <= 65535 for p in connection["ports"].values())
    devices = {}
    for platform, partner in zip(PLATFORMS, reversed(PLATFORMS)):
        local, peer = endpoints[platform], endpoints[partner]
        witness = local["witness"]
        assert witness["nonce"] == nonce and witness["ports"] == connection["ports"]
        assert witness["drivers"] == drivers
        assert local["build"] == connection["build"]
        assert _read(folder / platform / "peer.json") == dict(
            endpoint_sha256=_hash(folder / partner / "endpoint.json"), nonce=nonce)
        machine = witness["machine"]
        assert machine["system"] == platform
        assert machine["machine_sha256"] == peer["peer_machine_sha256"]
        for field in ("vendor_sha256", "machine_sha256", "model_sha256"):
            assert re.fullmatch("[0-9a-f]{64}", machine[field])
        devices[platform] = machine
    linux, windows = (devices[key] for key in PLATFORMS)
    assert linux["virtualization"] == "none" and "microsoft" not in linux["kernel"].lower()
    assert type(windows["kernel"]) is int and windows["kernel"] > 0
    assert linux["ssh_address_sha256"] != linux["client_sha256"]
    assert all(re.fullmatch("[0-9a-f]{64}", linux[k]) for k in ("ssh_address_sha256", "client_sha256"))
    assert linux["machine_sha256"] != windows["machine_sha256"]
    assert any(linux[k] != windows[k] for k in ("vendor_sha256", "model_sha256"))
    assert endpoints["linux"]["package"]["archive_sha256"] == connection["linux_sha256"]
    return devices


def _excluded(audit, roots):
    assert (audit["datasets"], audit["tasks"], audit["baseline_runs"], audit["cross_os_recomputations"]) == (10, 5, 10, 30)
    assert audit["remote_delegations"] == 0 and not audit["acceptance"]
    original = {(row["system"], row["task"]): row for row in audit["originals"]}
    keys = {(system, task) for system in roots for task in TASKS}
    assert len(audit["originals"]) == 10 and set(original) == keys
    assert len(audit["runs"]) == 30
    assert {(row["source"], row["task"], row["attempt"]) for row in audit["runs"]} == {
        (*pair, index) for pair in keys for index in (1, 2, 3)}
    excluded = {row["run"] for row in audit["originals"] + audit["runs"]}
    assert len(excluded) == 40
    for row in audit["runs"]:
        assert row["receiver"] in roots and row["receiver"] != row["source"]
        assert row["baseline"] == original[row["source"], row["task"]]["run"]
    for system, task in sorted(keys):
        meta = _read(roots[system] / task / "proof.json")
        reference = original[system, task]
        for name in ("task", "capsule", "revision", "plan_sha256", "inputs_sha256", "graph_sha256", "ports", "results"):
            assert meta[name] == reference[name]
        if meta["run"] != reference["run"]:
            assert meta["run"] not in excluded
            excluded.add(meta["run"])
    return excluded


def _physical_report():
    folder = Path(os.environ["OPERONSI_PHYSICAL_PROOF"])
    audit = Path(os.environ["OPERONSI_PHYSICAL_CASE_AUDIT"])
    assert _hash(audit) == os.environ["OPERONSI_PHYSICAL_CASE_SHA256"]
    roots = {key: Path(os.environ["OPERONSI_CASE_" + key.upper()]) for key in ("linux", "windows")}
    excluded = _excluded(_read(audit), roots)
    connection = _read(folder / "connection.json")
    report = _reconcile(folder, excluded, scope=CHANNEL)
    devices = _devices(folder, connection, report["endpoints"], _driver_files())
    for platform in PLATFORMS:
        assert report["endpoints"][platform]["package"]["archive_sha256"] == os.environ[
            "OPERONSI_CROSS_" + platform.upper() + "_SHA256"]
    assert report["regular"] == 30 and report["outages"] == 2 and report["failed_offline_polls"] == 4
    assert not excluded.intersection(row["run"] for row in report["jobs"])
    report.update(physical_hosts=len(devices), remote_physical_trials=report["regular"],
                  distinct_physical_hosts_verified=True, case_audit_sha256=_hash(audit), excluded_runs=sorted(excluded),
                  endpoint_sha256={p: _hash(folder / p / "endpoint.json") for p in PLATFORMS})
    return report


@pytest.mark.skipif(not os.getenv("OPERONSI_PHYSICAL_PROOF"), reason="Needs paired SSH endpoints and disjoint case audit")
def test_independent_physical_evidence(record_property):
    report = _physical_report()
    dest = Path(os.environ["OPERONSI_PHYSICAL_REPORT"])
    _write(dest, report)
    record_property("physical_reconciliation", json.dumps(dict(sha256=_hash(dest), runs=report["regular"],
                                                                outages=report["outages"], acceptance=False)))


@pytest.mark.parametrize("fault", ["loopback", "wsl", "same_hardware", "nonce", "same_address", "driver", "peer"])
def test_device_proof_requires_independent_matching_endpoints(tmp_path, fault):
    config = dict(nonce="0"*32, ports={"linux": 45111, "win32": 46111}, build=3, linux_sha256="a"*64)
    machines = dict(linux=dict(system="linux", machine_sha256="1"*64, vendor_sha256="2"*64, model_sha256="3"*64,
                               kernel="3.10", virtualization="none", ssh_address_sha256="4"*64, client_sha256="5"*64),
                    win32=dict(system="win32", machine_sha256="6"*64, vendor_sha256="2"*64, model_sha256="7"*64,
                               kernel=23000))
    drivers = {"driver": "8"*64}
    endpoints = {}
    for system, peer in zip(PLATFORMS, reversed(PLATFORMS)):
        path = tmp_path / system
        path.mkdir()
        witness = dict(machine=machines[system], ports=config["ports"], nonce=config["nonce"], drivers=drivers)
        endpoints[system] = dict(witness=witness, build=3, package=dict(archive_sha256="a"*64),
                                 peer_machine_sha256=machines[peer]["machine_sha256"])
    def write_pair():
        for system, peer in zip(PLATFORMS, reversed(PLATFORMS)):
            data = json.dumps(endpoints[system]).encode()
            path = tmp_path / system / "endpoint.json"
            path.write_bytes(data)
            (tmp_path / peer / "peer.json").write_text(json.dumps(dict(endpoint_sha256=_hash(path), nonce=config["nonce"])))

    write_pair()
    _devices(tmp_path, config, endpoints, drivers)
    endpoints = deepcopy(endpoints)
    linux = endpoints["linux"]["witness"]
    if fault == "loopback":
        linux["machine"]["virtualization"] = "wsl"
    elif fault == "wsl":
        linux["machine"]["kernel"] = "microsoft-standard-WSL2"
    elif fault == "same_hardware":
        linux["machine"]["model_sha256"] = machines["win32"]["model_sha256"]
    elif fault == "nonce":
        linux["nonce"] = "1"*32
    elif fault == "same_address":
        linux["machine"]["client_sha256"] = linux["machine"]["ssh_address_sha256"]
    elif fault == "driver":
        linux["drivers"] = {}
    if fault == "peer":
        (tmp_path / "linux/endpoint.json").write_bytes(b"{}")
    else:
        write_pair()
    with pytest.raises(AssertionError):
        _devices(tmp_path, config, endpoints, drivers)
