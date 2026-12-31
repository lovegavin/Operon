"""Measure isolated and consecutive steps under docs/protocol/{asset-library,capsule-run}.md."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter_ns
from zipfile import ZipFile

from operonsi.assets import blob_store, local_files
from operonsi.capsules import interpreter, python_runtime, wheels
from test_frozen_wheel_environments import _before_first_step
from test_operator_python_runtime import _archive, _freeze


_DIRECT = """
import json, sys
from pathlib import Path
wheel = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(wheel))
import rate_math
assert Path(rate_math.__file__).parent == wheel
task = json.load(sys.stdin)
scope = {}
exec(compile(task["source"], "<standalone>", "exec"), scope)
outputs = scope["run"](task["inputs"], {})
value = rate_math.apply(task["value"])
print(json.dumps(dict(outputs=outputs, direct=value, dependency=rate_math.__version__,
                      python=list(sys.version_info[:3]))))
"""


def _sha(data):
    return sha256(data).hexdigest()


def _standalone(directory, operator, files, inputs, value):
    meta, source = operator
    archive = files[meta["python_runtime"]["asset"]][1]
    wheel, = [item for item in meta["assets"] if item["mount"].endswith(".whl")]
    directory.mkdir()
    with ZipFile(BytesIO(archive)) as supplied:
        prefix = "" if python_runtime._EXECUTABLE in supplied.namelist() else python_runtime._PLATFORM + "/"
        for item in supplied.infolist():
            if item.filename.startswith(prefix) and not item.is_dir():
                supplied.extract(item, directory)
    root = directory / prefix
    program = root / python_runtime._EXECUTABLE
    program.chmod(0o500)
    dependency = directory / wheel["mount"]
    dependency.write_bytes(files[wheel["id"]][1])
    assert _sha(dependency.read_bytes()) == wheel["selector"]["sha256"]
    start = perf_counter_ns()
    isolated = subprocess.run([str(program), "-I", "-B", "-S", "-c", _DIRECT, str(dependency)],
                              cwd=directory, input=json.dumps(dict(inputs=inputs, value=value, source=source)).encode(),
                              capture_output=True, check=True, timeout=30)
    observation = json.loads(isolated.stdout)
    assert observation["outputs"]["form"]["data"] == [[observation["direct"]]]
    return dict(observation, duration_ns=perf_counter_ns() - start,
                source_sha256=_sha(source.encode()), executable_sha256=_sha(program.read_bytes()))


def _store_measurement(ws, operators, files):
    items = local_files.requirements(operators)
    hints = {item["selector"]["sha256"]: files[item["id"]][0] for item in items["requirements"]}
    before = {row["sha256"] for row in blob_store.list_assets(ws.data)}
    start = perf_counter_ns()
    stored = [blob_store.add_asset(ws.data, str(ws.data.parent / "independent-assets" / name))
              for name in hints.values()]
    duration = perf_counter_ns() - start
    assert {item["sha256"] for item in stored} == hints.keys()
    assert {row["sha256"] for row in blob_store.list_assets(ws.data)} == before | hints.keys()
    for item in stored:
        blob = ws.data / "assets/blobs" / item["sha256"]
        assert not blob.samefile(ws.data.parent / "independent-assets" / hints[item["sha256"]])
    return dict(duration_ns=duration, submitted_bytes=sum(item["size"] for item in stored),
                new_digests=sorted(hints.keys() - before), source_kind="independent test copy")


def _run_measured(ws, cap, references, monkeypatch, homes):
    phases, supplied = [], []

    def observe(module, function, phase):
        original = getattr(module, function)

        def timed(*args, **kwargs):
            if phase == "execute":
                index = sum(event["phase"] == "execute" for event in phases)
                assert sum(event["phase"] == "check_dependencies" for event in phases) == 2
                program = Path(interpreter._program(args[0], args[1][0]))
                assert _sha(program.read_bytes()) == references[index]["executable_sha256"]
                assert _sha(args[1][1].encode()) == references[index]["source_sha256"]
                assert args[2] == ({"raw": "2"} if index == 0 else {"form": references[0]["outputs"]["form"]})
            start = perf_counter_ns()
            result = original(*args, **kwargs)
            elapsed = perf_counter_ns() - start
            if phase == "supply":
                supplied.append(dict(sha256=args[1]["sha256"], bytes=result, duration_ns=elapsed))
                return result
            event = dict(phase=phase, duration_ns=elapsed)
            if phase == "assemble":
                homes.append(Path(result["HOME"]))
                event["operator"] = args[1]["operator_id"]
            elif phase == "runtime":
                event["operator"] = args[0]["operator_id"]
                event["python"] = list(result[0])
            elif phase == "execute":
                event["operator"] = args[1][0]["operator_id"]
            phases.append(event)
            return result

        monkeypatch.setattr(module, function, timed)

    observe(blob_store, "supply", "supply")
    observe(interpreter, "_prepare", "assemble")
    observe(python_runtime, "prepare", "runtime")
    observe(wheels, "validate_environment", "check_dependencies")
    observe(interpreter, "_run", "execute")
    start = perf_counter_ns()
    current = ws.run(cap, retain_forms=True)
    elapsed = perf_counter_ns() - start
    assert current["result"] == {} and current["status"] == "succeeded" and not current.get("reused_steps")
    assert [s["outputs"] for s in current["steps"]] == [item["outputs"] for item in references]
    assert sorted(tuple(x["python"]) for x in phases if x["phase"] == "runtime") == sorted(
        tuple(ref["python"]) for ref in references)
    assert [event["phase"] for event in phases] == ["assemble"] * 2 + ["runtime", "check_dependencies"] * 2 + ["execute"] * 2
    assert all(not d.exists() for d in homes) and not list((ws.base / "cache").iterdir())
    assert not list(ws.base.parent.glob(".rt-*"))
    assert ws.result(cap, current["run_id"]) == current
    return dict(record=current, phases=phases, wall_ns=elapsed, supply=supplied,
                environment_ns=sum(p["duration_ns"] for p in phases if p["phase"] != "execute"),
                operators_ns=sum(p["duration_ns"] for p in phases if p["phase"] == "execute"))


def test_native_runtimes_against_two_isolated_calls_and_restored_assets(tmp_path, monkeypatch, record_property):
    versions = ("3.10", "3.12")
    ws, cap, catalog, files = _freeze(tmp_path, monkeypatch, versions, tuple(map(_archive, versions)))
    path = ws.capsules / cap / "plan.json"
    immutable = path.read_bytes()
    first, second = catalog
    form = dict(dims=["sample", "feature"], data=[[6]], labels={"sample": {"0": 0}, "feature": {"price": 0}},
                info={"missing_code": None, "id": ["001"]}, axis_info={"sample": ["id"]})
    references = [
        _standalone(tmp_path / "a", catalog[first], files, {"raw": "2"}, 2),
        _standalone(tmp_path / "b", catalog[second], files, {"form": form}, 6),
    ]
    for row, minor, dependency, value in zip(references, (10, 12), ("1.0.0", "2.0.0"), (6, 18), strict=True):
        assert row["python"][:2] == [3, minor] and row["dependency"] == dependency
        assert row["direct"] == value
        assert row["outputs"] == dict(version=f"3.{minor}/{dependency}", form=dict(form, data=[[value]]))
    missing = _before_first_step(ws, cap, monkeypatch)
    assert missing["error"]["reason"] == "asset_not_found"
    workspace = ws.data.parent / "independent-assets"
    workspace.mkdir(parents=True)
    for name, content in files.values():
        (workspace / name).write_bytes(content)
    initial = [_store_measurement(ws, {first: catalog[first]}, files)]
    partial = _before_first_step(ws, cap, monkeypatch)
    assert partial["error"]["reason"] == "asset_not_found"
    assert "rate_v2" in partial["error"]["message"]
    initial.append(_store_measurement(ws, {second: catalog[second]}, files))
    # Damage only the test-local synthetic wheel, keeping the length unchanged.
    name, data = files["rate_v2"]
    source = ws.data / "assets/blobs" / _sha(data)
    source.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    assert (workspace / name).read_bytes() == data
    corrupt = _before_first_step(ws, cap, monkeypatch)
    assert "asset_store_corrupt" in corrupt["error"]["message"] and not corrupt["error"].get("reason")
    source.write_bytes(data)
    rechecked = _store_measurement(ws, catalog, files)
    assert not rechecked["new_digests"]
    index = ws.data / "assets/store.json"
    before = index.read_bytes()
    assets = {_sha(content): len(content) for _, content in files.values()}
    assert len(assets) == len(blob_store.list_assets(ws.data)) == 4
    assert sorted(digest for batch in initial for digest in batch["new_digests"]) == sorted(assets)
    assert sum(batch["submitted_bytes"] for batch in initial) == rechecked["submitted_bytes"] == sum(assets.values())
    folder = ws.data / "assets/blobs"
    assert {item.name: item.stat().st_size for item in folder.iterdir()} == assets
    history = (missing, partial, corrupt)
    saved = {f: f.read_bytes() for f in (path.parent / "runs").glob("*.json")}
    assert len(saved) == 3
    runs, homes = [], []
    for _ in range(2):
        with monkeypatch.context() as local:
            run = _run_measured(ws, cap, references, local, homes)
        assert len(run["supply"]) == 4 and {r["sha256"]:r["bytes"] for r in run["supply"]} == assets
        assert index.read_bytes() == before and path.read_bytes() == immutable
        for filename, content in files.values():
            blob = folder / _sha(content)
            assert not blob.samefile(workspace / filename) and blob.read_bytes() == content
        assert all(f.read_bytes() == data for f, data in saved.items())
        saved = {f: f.read_bytes() for f in (path.parent / "runs").glob("*.json")}
        runs.append(run)
    assert runs[0]["record"]["steps"] == runs[1]["record"]["steps"]
    assert len(saved) == 5 and len({r["run_id"] for r in (*history, *(v["record"] for v in runs))}) == 5
    assert len(set(homes)) == 4
    record_property("isolated_and_combined", json.dumps(dict(
        acceptance=False, platform=sys.platform, fixture="rate_math arithmetic", standalone=references,
        capsule=cap, plan_sha256=_sha(immutable), failures=history, combined=runs, stored_assets=assets,
        copied_bytes=sum(assets.values()), initial_copies=initial, repeat_copy=rechecked, distinct_environments=len(set(homes)),
        stored={file.stem:_sha(data) for file, data in saved.items()}, cache_cleared=True)))
