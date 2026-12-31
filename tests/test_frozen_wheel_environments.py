"""Independent wheel environments per docs/protocol/{operator,asset-plan,capsule-run}.md."""

from base64 import urlsafe_b64encode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import os
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

import pytest

from operonsi import analysis
from operonsi.assets import blob_store, local_files
from operonsi.capsules import frozen, interpreter, python_runtime
from operonsi.graphs.bindings import operator_ref
from runtime_assets import archive, declare


_ACCOUNT = {"username": "alice", "created_at": "test"}
_READ = """import rate_math

def run(inputs, params):
    value = rate_math.apply(int(inputs["raw"]))
    return {"version": rate_math.__version__,
            "form": {"dims": ["sample", "feature"], "data": [[value]],
                     "labels": {"sample": {"0": 0}, "feature": {"price": 0}},
                     "info": {"missing_code": None, "id": ["001"]}, "axis_info": {"sample": ["id"]}}}
"""
_ADJUST = """import rate_math

def run(inputs, params):
    form = inputs["form"]
    value = rate_math.apply(form["data"][0][0])
    return {"version": rate_math.__version__, "form": dict(form, data=[[value]])}
"""


def _wheel(project, version, formula):
    info = f"{project}-{version}.dist-info"
    files = {
        "rate_math.py": f'__version__ = "{version}"\n\ndef apply(x):\n    return {formula}\n'.encode(),
        f"{info}/METADATA": (
            f"Metadata-Version: 2.1\nName: {project.replace('_', '-')}\nVersion: {version}\n\n"
        ).encode(),
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: tests\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    rows = []
    for name, data in files.items():
        digest = urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
        rows.append(f"{name},sha256={digest},{len(data)}\n")
    files[f"{info}/RECORD"] = ("".join(rows) + f"{info}/RECORD,,\n").encode()
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, data in files.items():
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    return stream.getvalue()


def _declarations(case):
    files = {
        "rate_v1": ("rate_math-1.0.0-py3-none-any.whl", _wheel("rate_math", "1.0.0", "x + 4")),
        "rate_v2": ("rate_math-2.0.0-py3-none-any.whl", _wheel("rate_math", "2.0.0", "x * 3")),
    }
    if case == "invalid":
        files["rate_v2"] = (files["rate_v2"][0], b"invalid wheel bytes")
    if case == "duplicate":
        files["adapter"] = ("rate_adapter-1.0.0-py3-none-any.whl", _wheel("rate_adapter", "1.0.0", "x - 1"))
    assets = {key: dict(id=key, kind="file", required=True, mount=filename,
                        selector=dict(sha256=sha256(payload).hexdigest(), min_bytes=len(payload), max_bytes=len(payload)))
              for key, (filename, payload) in files.items()}
    catalog = {}
    for name, inputs, source, env in (
        ("acquire", {"raw": "text"}, _READ, ["rate_v1"]),
        (case, {"form": "form"}, _ADJUST, [key for key in assets if key != "rate_v1"]),
    ):
        key = ("rates", "1.0.0", name)
        meta = dict(operator_ref(key), inputs=inputs, outputs={"form": "form", "version": "json"}, parameters={},
                    assets=[assets[item] for item in env], environment=env)
        catalog[key] = (meta, source)
    return catalog, files


# Only the fixture's exact declaration and source pairs are trusted during each test.
_ADJUST_SHA = "824ba30e7097d12355be703acc87af198d4e016873379e33ac79a9f7826036ad"
_PINS = {
    "acquire": ("223f6e5af361eaae3806c8b08406c6d013959296ce79391a36e53072beddc6df",
                "71d66b5a152a88826e87327039f637a94156d2b2da8d587cd20c494962087055"),
    "adjust": ("bf251bb2feedc83d44647db487a0304e7f59166eff9bf171c46530df894df8f0", _ADJUST_SHA),
    "invalid": ("709043b71872a96ee3e33b3475b5ea55646cc136b89f86592ce8b7a9077aa77b", _ADJUST_SHA),
    "duplicate": ("04bfcb33e2b57b27ded808341cc0f6f531db3f3aec094c5f5a5dc887553e0e91", _ADJUST_SHA),
}


_DIRECT = """
import hashlib, json, sys
from pathlib import Path
assert sys.flags.isolated and sys.flags.no_site
paths = set()
for name, digest in json.loads(sys.argv[1]).items():
    path = Path(name)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    sys.path.append(name)
    paths.add(path)
import rate_math
assert Path(rate_math.__file__).parent in paths
print(json.dumps([rate_math.__version__, rate_math.apply(int(sys.argv[2]))]))
"""


def _measure_rate(parent, key, pair, files, args):
    meta, source = pair
    interpreter.check_trusted({key: pair})
    with TemporaryDirectory(dir=parent) as temp:
        root = Path(temp).resolve()
        data, directory = root / "data", root / "worker"
        for item in meta["assets"]:
            name, payload = files[item["id"]]
            path = root / name
            path.write_bytes(payload)
            assert blob_store.add_asset(data, str(path))["sha256"] == item["selector"]["sha256"]
        env = interpreter._prepare(directory, meta, data)
        release = interpreter._verify_environment(env, meta, source, 30)
        packages = interpreter._wheels(meta)
        observed = interpreter._run(env, pair, args, {})["form"]
        value = int(args["raw"]) if "raw" in args else args["form"]["data"][0][0]
        paths = {str(directory / name): digest for name, digest in packages.items()}
        exe = str(python_runtime.executable(directory))
        result = subprocess.run([exe, "-I", "-B", "-S", "-c", _DIRECT, json.dumps(paths), str(value)],
                                check=True, env=env, capture_output=True, timeout=30,
                                executable=exe if os.name == "nt" else None)
        version, expected = json.loads(result.stdout)
        assert observed["data"] == [[expected]]
        return observed, expected, version, ".".join(map(str, release)), packages


def _rate_capsule(ws, graph, catalog, files, monkeypatch, *, invalid):
    from historical_capsule import historical_plan
    from operonsi.assets import plan
    from operonsi.capsules import documentation, validation

    raw = {"value": "2"}
    if invalid:
        # Invalid runtimes and dependencies are deliberate historical fixtures.
        original = historical_plan(graph, raw, catalog)
        cap = original["capsule_id"]
        analysis._publish(ws.capsules / cap / "plan.json", original)
        return cap

    operators = analysis._catalog()
    operators.update(catalog)
    args = {"raw": "2"}
    for key, pair in catalog.items():
        meta, source = pair
        observed, expected, version, release, packages = _measure_rate(ws.data.parent, key, pair, files, args)
        case = dict(reference=dict(implementation="rate_math.apply", version=version),
                    input=dict(source="Integer fixture, direct wheel function and isolated wrapper", **args,
                               python=release, wheel_sha256=packages),
                    parameters={}, expected=[[expected]], observed=observed["data"], metric="exact",
                    tolerance=0, deviation=0, scope="Integer conversion and arithmetic on one value.",
                    limitations="Only the fixture wheel, declared CPython and one integer input.")
        entries = [local_files._entry(item, item["mount"]) for item in meta["assets"]]
        raw_case = validation.canonical(dict(source_sha256=validation.source_digest(source), cases=[case]))
        operators.companions[key] = {
            "operator.md": documentation.build({"nodes": []}, {key: pair})[key].encode(),
            "validation.json": validation.bind(meta, source, raw_case),
            "operator.json": validation.canonical(meta),
            "asset-plan.json": validation.canonical(plan.build_operator_plan(key[2], entries))}
        args = {"form": observed}
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "_catalog", lambda: operators)
        revision = ws.save(json.dumps(graph))["revision"]
        return ws.build(revision, json.dumps(raw))["capsule_id"]


def _build(tmp_path, monkeypatch, case):
    catalog, files = _declarations(case)
    runtime = archive("3.12")
    files["cpython"] = ("cpython.zip", runtime)
    for key, (meta, source) in catalog.items():
        assert key not in interpreter._APPROVED
        assert (interpreter._digest(meta), sha256(source.encode()).hexdigest()) == _PINS[key[2]]
        declare(meta, "cpython", "3.12", runtime)
        monkeypatch.setitem(interpreter._APPROVED, key, (interpreter._digest(meta), _PINS[key[2]][1]))
    interpreter.check_trusted(catalog)
    first, second = map(operator_ref, catalog)
    graph = dict(graph_id="rates", inputs={"value": {"type": "text"}},
                 nodes=[dict(id="read", operator=first, params={}, inputs={"raw": "input.value"}),
                        dict(id="adjust", operator=second, params={}, inputs={"form": "read.form"})],
                 outputs={})
    ws = analysis.Workspace(tmp_path / "本地", _ACCOUNT)
    cap = _rate_capsule(ws, graph, catalog, files, monkeypatch, invalid=case != "adjust")
    monkeypatch.setattr(analysis, "_catalog", lambda: pytest.fail("unexpected operator library lookup"))
    if case == "adjust":
        assert ws._verified(cap) == (graph, {"value": "2"}, catalog)
        assert ws._requirements(cap) == local_files.requirements(catalog)
    else:
        plan = json.loads((ws.capsules / cap / "plan.json").read_bytes())
        assert frozen.inspect_history(plan) == (graph, {"value": "2"}, catalog)
        with pytest.raises(analysis.AnalysisError) as rejected:
            ws.run(cap)
        assert rejected.value.code == "invalid_plan"
    with pytest.raises(analysis.AnalysisError) as denied:
        ws.asset_plan({"username": "alice"}, capsule=cap)
    assert denied.value.code == "permission_denied"
    assert {item["id"] for item in local_files.requirements(catalog)["requirements"]} == set(files)
    return ws, cap, catalog, files


def _provision(ws, catalog, files):
    source = ws.data.parent / "independent-assets"
    source.mkdir(exist_ok=True)
    for metadata, _ in catalog.values():
        for item in metadata["assets"]:
            name, payload = files[item["id"]]
            path = source / name
            path.write_bytes(payload)
            receipt = blob_store.add_asset(ws.data, str(path))
            assert receipt["sha256"] == item["selector"]["sha256"] and receipt["blob_present"]
            assert not path.samefile(ws.data / "assets/blobs" / receipt["sha256"])


def _environment_failure(ws, cap, monkeypatch):
    # Historical plans stay ineligible for execution. Exercise preparation independently.
    plan = json.loads((ws.capsules / cap / "plan.json").read_bytes())
    graph, inputs, catalog = frozen.inspect_history(plan)
    cache = ws.base / "cache"
    with monkeypatch.context() as patch:
        patch.setattr(interpreter, "_run", lambda *a, **kw: pytest.fail("incomplete environment ran a step"))
        failure = interpreter.execute(graph, inputs, catalog, cache, data=ws.data)
    assert failure["status"] == "failed" and failure["steps"] == [] and "result" not in failure
    assert failure["error"]["code"] == "environment_failed"
    assert str(ws.data) not in failure["error"]["message"]
    assert not list(cache.iterdir())
    return failure


def _before_first_step(ws, cap, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(interpreter, "_run", lambda *a, **kw: pytest.fail("incomplete environment executed a step"))
        with pytest.raises(analysis.AnalysisError) as failure:
            ws.run(cap)
    assert failure.value.code == "environment_failed" and failure.value.details["failed_step"] is None
    record = ws.result(cap, failure.value.details["run_id"], include_failed=True)["record"]
    assert record["status"] == "failed" and record["steps"] == [] and "result" not in record
    assert record["error"]["code"] == "environment_failed" and str(ws.data) not in record["error"]["message"]
    assert not list((ws.base / "cache").iterdir())
    return record


def test_independent_versions_pass_a_form_after_all_wheels_are_available(tmp_path, monkeypatch, record_property):
    ws, cap, catalog, files = _build(tmp_path, monkeypatch, "adjust")
    path = ws.capsules / cap / "plan.json"
    frozen = path.read_bytes()
    assert b"def apply(" not in frozen and str(ws.data).encode() not in frozen
    assert b"assets/blobs" not in frozen and b"placement" not in frozen
    first = next(iter(catalog))
    _provision(ws, {first: catalog[first]}, files)
    missing = _before_first_step(ws, cap, monkeypatch)
    assert missing["error"]["reason"] == "asset_not_found"
    _provision(ws, catalog, files)
    for filename, _ in files.values():
        (ws.data.parent / "independent-assets" / filename).unlink()
    index = ws.data / "assets/store.json"
    before = index.read_bytes()
    form = dict(dims=["sample", "feature"], data=[[6]], labels={"sample": {"0": 0}, "feature": {"price": 0}},
                info={"missing_code": None, "id": ["001"]}, axis_info={"sample": ["id"]})
    adjusted = dict(form, data=[[18]])
    runs, caches = [], []
    execute = interpreter._run

    def observe(env, operator, inputs, params):
        directory = Path(env["HOME"])
        assert directory.is_dir()
        caches.append(directory)
        return execute(env, operator, inputs, params)

    monkeypatch.setattr(interpreter, "_run", observe)
    for _ in range(2):
        ws = analysis.Workspace(ws.data, _ACCOUNT)
        record = ws.run(cap, retain_forms=True)
        assert record["status"] == "succeeded" and not record.get("reused_steps") and "resume_from" not in record
        assert [step["operator"] for step in record["steps"]] == list(map(operator_ref, catalog))
        assert [step["outputs"] for step in record["steps"]] == [
            {"version": "1.0.0", "form": form}, {"version": "2.0.0", "form": adjusted}]
        assert record["result"] == {}
        assert ws.result(cap, record["run_id"]) == record
        assert not list((ws.base / "cache").iterdir())
        assert path.read_bytes() == frozen and index.read_bytes() == before
        assert len(blob_store.list_assets(ws.data)) == len(files) == 3
        for _, payload in files.values():
            assert (ws.data / "assets/blobs" / sha256(payload).hexdigest()).read_bytes() == payload
        runs.append(record)
    assert len(caches) == len(set(caches)) == 4
    assert caches[0].parent == caches[1].parent != caches[2].parent == caches[3].parent
    assert all(not directory.parent.exists() for directory in caches)
    assert len({missing["run_id"], *(r["run_id"] for r in runs)}) == 3
    assert runs[1] == dict(runs[0], run_id=runs[1]["run_id"])
    assert ws.result(cap, missing["run_id"], include_failed=True)["record"] == missing
    record_property("wheel_runs", json.dumps(dict(plan_sha256=sha256(frozen).hexdigest(), missing=missing, runs=runs,
                                                   distinct_environments=len(set(caches)))))


@pytest.mark.parametrize("case", ["invalid", "duplicate"])
def test_bad_wheel_or_duplicate_module_in_second_environment_aborts_before_first_step(
        tmp_path, monkeypatch, record_property, case):
    ws, cap, catalog, files = _build(tmp_path, monkeypatch, case)
    path = ws.capsules / cap / "plan.json"
    frozen = path.read_bytes()
    _provision(ws, catalog, files)
    before = blob_store.list_assets(ws.data)
    assert len(before) == len(files)
    failure = _environment_failure(ws, cap, monkeypatch)
    assert failure["error"].get("reason") != "asset_not_found"
    assert blob_store.list_assets(ws.data) == before and path.read_bytes() == frozen
    record_property("invalid_environment", json.dumps(dict(case=case, failure=failure)))


@pytest.mark.parametrize("change", ["digest", "source"])
def test_changed_wheel_declaration_or_source_denied_before_cache_creation(tmp_path, monkeypatch, change):
    ws, cap, _, _ = _build(tmp_path, monkeypatch, "adjust")
    graph, inputs, catalog = ws._verified(cap)
    first = next(iter(catalog))
    metadata, source = catalog[first]
    if change == "digest":
        metadata["assets"][0]["selector"]["sha256"] = "a" * 64
    else:
        catalog[first] = metadata, source + "\n# modified\n"
    cache = tmp_path / "unexpected"
    monkeypatch.setattr(interpreter, "_prepare", lambda *a: pytest.fail("prepared an untrusted plan"))
    result = interpreter.execute(graph, inputs, catalog, cache, data=ws.data)
    assert result["error"]["code"] == "invalid_plan" and not result["steps"]
    assert not cache.exists()


def test_resume_rechecks_even_the_wheel_for_a_reused_step(tmp_path, monkeypatch, record_property):
    ws, cap, catalog, files = _build(tmp_path, monkeypatch, "adjust")
    _provision(ws, catalog, files)
    execute = interpreter._run
    calls = []

    def observe(env, operator, inputs, params):
        calls.append(operator[0]["operator_id"])
        if len(calls) == 2:
            raise ValueError("stop after the first checkpoint")
        return execute(env, operator, inputs, params)

    monkeypatch.setattr(interpreter, "_run", observe)
    with pytest.raises(analysis.AnalysisError) as stopped:
        ws.run(cap)
    assert stopped.value.code == "step_failed"
    parent_id = stopped.value.details["run_id"]
    parent = ws.result(cap, parent_id, include_failed=True)["record"]
    assert parent["steps"][0]["outputs"]["version"] == "1.0.0"
    assert calls == ["acquire", "adjust"] and not list((ws.base / "cache").iterdir())
    blob_store.remove_asset(ws.data, sha256(files["rate_v1"][1]).hexdigest(), force=True)
    with pytest.raises(analysis.AnalysisError) as missing:
        ws.run(cap, resume_from=parent_id)
    assert missing.value.code == "environment_failed" and missing.value.details["reason"] == "asset_not_found"
    failure = ws.result(cap, missing.value.details["run_id"], include_failed=True)["record"]
    assert not failure["steps"] and calls == ["acquire", "adjust"]
    assert not list((ws.base / "cache").iterdir())
    _provision(ws, catalog, files)
    final = ws.run(cap, resume_from=parent_id, retain_forms=True)
    assert final["resume_from"] == parent_id and final["reused_steps"] == 1
    restored = final["steps"][0]
    assert restored == parent["steps"][0] and restored["outputs"]["form"]["data"] == [[6]]
    assert calls == ["acquire", "adjust", "adjust"]
    assert final["steps"][1]["outputs"]["form"]["data"] == [[18]] and not list((ws.base / "cache").iterdir())
    assert ws.result(cap, parent_id, include_failed=True)["record"] == parent
    record_property("wheel_resume", json.dumps(dict(parent=parent, missing=failure, resumed=final, calls=calls)))
