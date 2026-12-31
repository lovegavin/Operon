"""Python assets and per-run isolation under docs/protocol/{operator,capsule-run}.md."""

from hashlib import sha256
import json
import os
import subprocess
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest

from operonsi import analysis
from operonsi.capsules import frozen, interpreter, python_runtime
from operonsi.graphs.bindings import operator_ref, validate_declaration
from operonsi.libraries.manifest import operator_declaration, validate_manifest
from runtime_assets import archive as _archive, declare as _declare
from test_frozen_wheel_environments import _ACCOUNT, _declarations, _environment_failure, _provision, _rate_capsule


def _manifest():
    catalog, _ = _declarations("adjust")
    (key, (meta, source)), *_ = catalog.items()
    _declare(meta, "cpython", "3.10.11", b"zip")
    fields = {k: v for k, v in meta.items() if k not in operator_ref(key)}
    manifest = dict(library=dict(name=key[0], version=key[1]), operators=[
        dict(id=key[2], entry="read.run", title="Read", **fields)])
    return meta, source, manifest


def test_manifest_preserves_declaration_without_changing_root():
    meta, source, doc = _manifest()
    result = validate_manifest(doc, {"read.py": source.encode()})
    assert operator_declaration(result["operators"][0], result["library"]) == meta
    assert "python_runtime" not in result["library"]


@pytest.mark.parametrize("declaration", [
    None, {}, {"version": "3.10"}, {"asset": "cpython"}, {"asset": "rate_v1", "version": "3.10"},
    {"asset": "", "version": "3.10"}, {"asset": " ", "version": "3.10"},
    {"asset": "unknown", "version": "3.10"}, {"asset": "cpython", "version": "3.10", "path": "python"},
    *[{"asset": "cpython", "version": value} for value in (3.12, "", "3", "03.10", "3.010", "3.10.*", "3.10.01", ">=3.10", "3.10 ")],
])
def test_invalid_python_requirement(declaration):
    meta, _, _ = _manifest()
    with pytest.raises(ValueError):
        validate_declaration(dict(meta, python_runtime=declaration))


@pytest.mark.parametrize("entry", ["../other", "/outside", "nested/../../other", "nested\\file", "Lib/CON", "symbolic", "duplicate"])
def test_invalid_runtime_archive_does_not_reach_probe(tmp_path, monkeypatch, entry):
    binary = python_runtime._EXECUTABLE
    file = tmp_path / "rt.zip"
    with ZipFile(file, "w") as archive:
        archive.writestr(binary, b"placeholder")
        name = binary.upper() if entry == "duplicate" else entry
        other = ZipInfo(name)
        # ZipInfo normalizes backslashes on Windows even when creating a fixture.
        other.filename = name
        if entry == "symbolic":
            other.external_attr = 0o120777 << 16
        archive.writestr(other, b"x")
    meta = {"environment": [], "assets": []}
    _declare(meta, "rt", "3.12", file.read_bytes())
    monkeypatch.setattr(python_runtime.subprocess, "run", lambda *a, **kwargs: pytest.fail("unexpected probe"))
    with pytest.raises(ValueError):
        python_runtime.prepare(meta, {"HOME": str(tmp_path)}, "pass", 10)


def _freeze(tmp_path, monkeypatch, versions, payloads, *, extra_import=None):
    catalog, files = _declarations("adjust")
    for (key, (meta, source)), version, payload in zip(catalog.items(), versions, payloads, strict=True):
        asset = "runtime_" + key[2]
        _declare(meta, asset, version, payload)
        files[asset] = (asset + ".zip", payload)
        # Record the worker's actual Python minor and the version of its private import.
        source = "import sys\n" + source.replace("rate_math.__version__",
                    "str(sys.version_info.major) + '.' + str(sys.version_info.minor) + '/' + rate_math.__version__")
        if extra_import and key[2] == "adjust":
            source = f"import {extra_import}\n" + source
        catalog[key] = meta, source
        assert key not in interpreter._APPROVED
        monkeypatch.setitem(interpreter._APPROVED, key, (interpreter._digest(meta), sha256(source.encode()).hexdigest()))
    first, second = map(operator_ref, catalog)
    graph = dict(graph_id="rates", inputs={"value": {"type": "text"}},
                 nodes=[dict(id="read", operator=first, params={}, inputs={"raw": "input.value"}),
                        dict(id="adjust", operator=second, params={}, inputs={"form": "read.form"})],
                 outputs={})
    ws = analysis.Workspace(tmp_path / "runtime", _ACCOUNT)
    invalid = extra_import is not None or tuple(versions) != ("3.10", "3.12") or not all(
        payload.startswith(b"PK") for payload in payloads)
    cap = _rate_capsule(ws, graph, catalog, files, monkeypatch, invalid=invalid)
    monkeypatch.setattr(analysis, "_catalog", lambda: pytest.fail("consulted mutable library"))
    if invalid:
        plan = json.loads((ws.capsules / cap / "plan.json").read_bytes())
        assert frozen.inspect_history(plan) == (graph, {"value": "2"}, catalog)
        with pytest.raises(analysis.AnalysisError) as exc:
            ws.run(cap)
        assert exc.value.code == "invalid_plan"
        assert not list((ws.capsules / cap / "runs").glob("*.json"))
    else:
        assert ws._verified(cap) == (graph, {"value": "2"}, catalog)
    return ws, cap, catalog, files


def test_corrupt_runtime_is_never_replaced_by_system_python(tmp_path, monkeypatch):
    ws, cap, catalog, files = _freeze(tmp_path, monkeypatch, ["3.10", "3.12"], [b"invalid", b"also invalid"])
    _provision(ws, catalog, files)
    failure = _environment_failure(ws, cap, monkeypatch)
    assert "runtime archive" in failure["error"]["message"]


@pytest.mark.parametrize("wrong", [False, True], ids=["two-versions", "later-version-mismatch"])
def test_adjacent_runtime_assets(tmp_path, monkeypatch, record_property, wrong):
    versions = ("3.10", "3.12")
    payloads = tuple(_archive(v) for v in versions)
    ws, cap, catalog, files = _freeze(tmp_path, monkeypatch, ("3.10", "3.11") if wrong else versions, payloads)
    plan = ws.capsules / cap / "plan.json"
    original = plan.read_bytes()
    assert b"placement" not in original and b"assets/blobs" not in original
    assert all(sha256(payload).hexdigest().encode() in original for payload in payloads)
    _provision(ws, catalog, files)
    if wrong:
        failure = _environment_failure(ws, cap, monkeypatch)
        assert "declared version" in failure["error"]["message"]
        assert not list(ws.base.parent.glob(".rt-*"))
        record_property("runtime_mismatch", json.dumps(failure))
        return
    previous = {}
    index = (ws.data / "assets/store.json").read_bytes()
    runs = []
    for _ in range(2):
        current = ws.run(cap, retain_forms=True)
        assert current["result"] == {}
        result = current["steps"][1]["outputs"]["form"]
        assert current["status"] == "succeeded" and not current.get("reused_steps")
        assert tuple(step["outputs"]["version"] for step in current["steps"]) == ("3.10/1.0.0", "3.12/2.0.0")
        assert current["steps"][0]["outputs"]["form"]["data"] == [[6]]
        assert result["data"] == [[18]] and result["info"]["id"] == ["001"]
        assert not list((ws.base / "cache").iterdir())
        assert not list(ws.base.parent.glob(".rt-*"))
        assert plan.read_bytes() == original and (ws.data / "assets/store.json").read_bytes() == index
        stored = {p.stem: sha256(p.read_bytes()).hexdigest() for p in (plan.parent / "runs").glob("*.json")}
        assert previous.items() <= stored.items() and stored.keys() - previous.keys() == {current["run_id"]}
        previous = stored
        runs.append(current)
    assert runs[0]["steps"] == runs[1]["steps"] and runs[0]["result"] == runs[1]["result"]
    record_property("python_runtime_pair", json.dumps(dict(assets=[sha256(b).hexdigest() for b in payloads],
        records=previous, plan_sha256=sha256(original).hexdigest(), runs=runs, cache_cleared=True)))


@pytest.mark.parametrize("failure", ["unavailable", "incompatible", "changed", "wrong-prefix", "outside-import", "site-packages", "dist-packages"])
def test_runtime_must_match_the_approved_asset_and_its_own_directory(tmp_path, monkeypatch, failure):
    binary = python_runtime._EXECUTABLE
    file = tmp_path / "rt.zip"
    with ZipFile(file, "w") as archive:
        if failure == "unavailable":
            archive.writestr("other/" + binary, b"other platform")
        else:
            archive.writestr(binary, b"placeholder")
    meta = {"environment": [], "assets": []}
    _declare(meta, "rt", "3.10.11", file.read_bytes())
    if failure == "changed":
        file.write_bytes(file.read_bytes() + b"changed")
    calls = []

    def probe(command, **kwargs):
        calls.append(command)
        assert command[0] == str(python_runtime.executable(tmp_path))
        assert command[1:4] == ["-I", "-B", "-S"]
        assert kwargs["input"] == b"pass"
        root = str(tmp_path / ".python")
        prefix = str(tmp_path) if failure == "wrong-prefix" else root
        paths = [root, str(tmp_path)] if failure == "outside-import" else [root]
        if failure in ("site-packages", "dist-packages"):
            paths.append(str(Path(root) / "Lib" / failure))
        version = [3, 10, 12 if failure == "incompatible" else 11]
        reply = ["cpython", version, command[0], prefix, root, paths, ["sys"], []]
        return python_runtime.subprocess.CompletedProcess(command, 0, stdout=json.dumps(reply).encode())

    monkeypatch.setattr(python_runtime.subprocess, "run", probe)
    with pytest.raises(ValueError) as error:
        python_runtime.prepare(meta, {"HOME": str(tmp_path)}, "pass", 10)
    assert str(tmp_path) not in str(error.value)
    assert len(calls) == (0 if failure in ("unavailable", "changed") else 1)


def test_recover_short_runtime_cache_only_for_its_own_lease(tmp_path):
    run = tmp_path / "analysis" / ("1" * 64) / "cache" / ("run_" + "2" * 32)
    binding = "3" * 64
    environment = analysis._run_cache(run, binding, fresh=True)
    other = analysis._run_cache(run, "4" * 64, fresh=True)
    compact = analysis._runtime_cache(environment)
    sibling = analysis._runtime_cache(other)
    assert compact != sibling and compact.parent == tmp_path / "analysis"
    environment.mkdir(parents=True)
    compact.mkdir()
    sibling.mkdir()
    (compact / "copied").write_bytes(b"cache")
    (sibling / "keep").write_bytes(b"other run")
    (run / "unrelated").write_bytes(b"keep")
    analysis._retire_cache(run, binding)
    assert (compact / "copied").read_bytes() == b"cache"
    environment.mkdir()
    (environment / ".runtime").touch()
    analysis._retire_cache(run, binding)
    assert not compact.exists() and not environment.exists()
    assert (sibling / "keep").read_bytes() == b"other run"
    assert (run / "unrelated").read_bytes() == b"keep"


def test_short_runtime_cache_does_not_claim_an_existing_directory(tmp_path, monkeypatch):
    ws, cap, _, _ = _freeze(tmp_path, monkeypatch, ["3.10", "3.12"], [b"invalid", b"invalid"])
    graph, raw, operators = frozen.inspect_history(json.loads((ws.capsules / cap / "plan.json").read_bytes()))
    run = ws.base / "cache" / ("run_" + "2" * 32)
    binding = "3" * 64
    environment = analysis._run_cache(run, binding, fresh=True)
    compact = analysis._runtime_cache(environment)
    compact.mkdir()
    (compact / "keep").write_bytes(b"unrelated")
    result = interpreter.execute(graph, raw, operators, environment, data=ws.data, runtime_cache=compact)
    assert result["error"]["code"] == "environment_failed" and result["steps"] == []
    assert not (environment / ".runtime").exists()
    analysis._retire_cache(run, binding)
    assert (compact / "keep").read_bytes() == b"unrelated"


@pytest.mark.parametrize("ready", [False, True])
def test_adjacent_runtime_assets_on_selected_node(tmp_path, monkeypatch, record_property, ready):
    versions = ("3.10", "3.12")
    ws, cap, catalog, files = _freeze(tmp_path, monkeypatch, versions, tuple(map(_archive, versions)))
    _provision(ws, catalog, files)
    nodes = interpreter.nodes
    original = subprocess.run
    probes, starts, candidates = [], [], []

    def dispatch(argv, **options):
        if argv[-1] == python_runtime._PROBE:
            probes.append(argv[0])
            return original(argv, **options)
        if argv[-1] == python_runtime._IMPORTS:
            assert argv[0] == probes[-1] and not starts
            return original(argv, **options)
        assert argv[0] == "/mock/srun"
        name = argv[argv.index("--nodelist") + 1]
        worker = argv[argv.index("--export=ALL") + 1:]
        assert len(probes) == len(set(probes)) == 2
        if worker[0] == "/usr/bin/test":
            assert not starts and worker[1:3] == ["-x", probes[0]]
            assert worker[3:6] == ["-a", "-d", str(options["cwd"])]
            assert worker[6:] == ["-a", "-x", probes[1]]
            assert all(Path(p).is_file() and Path(p).is_relative_to(options["cwd"]) for p in probes)
            candidates.append(name)
            return subprocess.CompletedProcess(argv, int(name != "complete" or not ready))
        assert name == "complete" and ready and worker[0] == probes[len(starts)]
        starts.append(name)
        return original(worker, **dict(options, env={**options["env"], "SLURMD_NODENAME": name}))

    # The scheduler is simulated. Each Python probe and both workers are real.
    inventory = [dict(name=n, available=True, env_ready=True, cpus_idle=1, cpus=1, partition="batch",
                      state="idle", memory_free_mb=mb, memory_mb=100) for n, mb in (("partial", 100), ("complete", 40))]
    monkeypatch.setattr(nodes, "snapshot", lambda *a, **k: {"slurm": {"available": True, "nodes": inventory}})
    monkeypatch.setattr(nodes.shutil, "which", lambda name: "/mock/" + name)
    monkeypatch.setattr(subprocess, "run", dispatch)
    if ready:
        record = ws.run(cap, retain_forms=True)
        assert record["compute_node"] == "complete" and starts == ["complete", "complete"]
        assert record["result"] == {} and record["steps"][1]["outputs"]["form"]["data"] == [[18]]
        assert [s["outputs"]["version"] for s in record["steps"]] == ["3.10/1.0.0", "3.12/2.0.0"]
    else:
        with pytest.raises(analysis.AnalysisError, match="No eligible compute node") as error:
            ws.run(cap)
        assert error.value.code == "compute_node_unavailable" and not starts
        record = ws.result(cap, error.value.details["run_id"], include_failed=True)["record"]
        assert record["steps"] == [] and "result" not in record
    assert candidates == ["partial", "complete"] and not any(Path(p).exists() for p in probes)
    assert not list(ws.base.parent.glob(".rt-*"))
    record_property("runtime_dispatch", json.dumps(dict(simulated_scheduler=True, probes=len(probes),
                    candidates=candidates, workers=starts, record=record)))


def test_adjacent_runtime_assets_require_platform_modules_before_first_step(tmp_path, monkeypatch, record_property):
    # CPython lists standard modules for every platform, including those absent on this host.
    versions = ("3.10", "3.12")
    missing = "fcntl" if os.name == "nt" else "winreg"
    ws, cap, catalog, files = _freeze(tmp_path, monkeypatch, versions, tuple(map(_archive, versions)),
                                      extra_import=missing)
    _provision(ws, catalog, files)
    failure = _environment_failure(ws, cap, monkeypatch)
    assert missing in failure["error"]["message"] and not list(ws.base.parent.glob(".rt-*"))
    record_property("missing_platform_module", json.dumps(dict(module=missing, failure=failure)))
