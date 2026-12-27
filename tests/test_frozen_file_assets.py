"""Ordinary CSV files in docs/protocol/{operator,asset-library,asset-plan,capsule-run}.md."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace

import pytest

from operon import analysis
from operon.accounts import Accounts
from operon.analysis import AnalysisError, Workspace
from operon.analysis_delegation import Inbox, Outbox
from operon.assets import AssetError, blob_store, local_files
from operon.capsules import interpreter, python_runtime, wheels
from operon.graphs.bindings import validate_declaration
from runtime_assets import install as install_runtime
from scripts.build_operator_runtime import FILENAME, SHA256, runtime_declaration


_LABELS = b"A,North\nB,East\n"
_SHA = hashlib.sha256(_LABELS).hexdigest()
_ASSET = {"id": "labels", "kind": "file", "mount": "labels.csv", "required": True,
          "selector": {"sha256": _SHA, "min_bytes": len(_LABELS), "max_bytes": len(_LABELS)}}
_RUNTIME = runtime_declaration()
_PINS = ("58edd9a3eb011e212b2a73e2a42770acac9c2916dcd3cc6bf971866e54ab9060",
         "5cf6b02735901071df5349f2f768d40a0d12af6fad8209dd88590609697723ee")
_KEY = ("lookup", "1.1.0", "table.lookup")
_META = {"library_id": _KEY[0], "library_version": _KEY[1], "operator_id": _KEY[2], "inputs": {"groups": "form"},
         "outputs": {"rows": "text"}, "parameters": {}, "python_runtime": _RUNTIME["python_runtime"],
         "assets": [_ASSET, *_RUNTIME["assets"]], "environment": ["labels", *_RUNTIME["environment"]]}
_SOURCE = """import csv

def run(inputs, params):
    with open("labels.csv", encoding="utf-8", newline="") as stream:
        names = dict(csv.reader(stream))
    form = inputs["groups"]
    col = form["labels"]["feature"]["sum"]
    items = sorted(form["labels"]["sample"].items(), key=lambda item: item[1])
    return {"rows": "".join(f"{names[key]},{form['data'][i][col]}\\n" for key, i in items)}
"""
_EXPECTED = {"rows": "North,4.0\nEast,2.0\n"}
_ACCOUNT = {"username": "alice", "created_at": "test"}
_FILENAME = "素材/门店.csv"


@pytest.fixture(scope="module")
def lookup_files(tmp_path_factory):
    import csv
    from io import StringIO
    import platform
    from operon.assets import plan
    from operon.capsules import validation, documentation

    form = {"dims": ["sample", "feature"], "data": [[2, 4.0, 2.0], [1, 2.0, 2.0]],
            "labels": {"sample": {"A": 0, "B": 1}, "feature": {"count": 0, "sum": 1, "mean": 2}},
            "info": {"missing_code": None}, "axis_info": {}}
    key = _KEY
    with TemporaryDirectory(dir=tmp_path_factory.getbasetemp()) as temp, pytest.MonkeyPatch.context() as patch:
        data = Path(temp)
        patch.setitem(interpreter._APPROVED, key, _PINS)
        interpreter.check_trusted({key: (_META, _SOURCE)})
        install_runtime(data)
        mapping = _LABELS
        source = data / "reference.csv"
        source.write_bytes(mapping)
        assert blob_store.add_asset(data, str(source))["sha256"] == _SHA
        folder = data / "validation"
        env = interpreter._prepare(folder, _META, data)
        release, modules, missing = python_runtime.prepare(_META, env, _SOURCE, 30)
        wheels.validate_environment(folder, {}, _META["assets"], _SOURCE, python_version=release,
                                    stdlib_names=modules, missing_stdlib=missing)
        output = interpreter._run(env, (_META, _SOURCE), {"groups": form}, {})["rows"]
    observed = list(csv.reader(StringIO(output, newline=""), strict=True))
    expected = [[name, str(form["data"][form["labels"]["sample"][code]][1])]
                for code, name in csv.reader(StringIO(mapping.decode()))]
    assert observed == expected
    # Keep the resource text out of the frozen plan, including the comparison vectors.
    def project(rows):
        return [[hashlib.sha256(name.encode()).hexdigest(), value] for name, value in rows]

    case = dict(reference=dict(implementation="csv.reader", version=platform.python_version()),
                input=dict(source="Two rows in the test mapping and two grouped observations.",
                           groups=form, mapping_sha256=_SHA), parameters={}, expected=project(expected),
                observed=project(observed), metric="exact", tolerance=0, deviation=0,
                scope="Check SHA-256 of UTF-8 mapped names and exact group totals after CSV readback.",
                limitations="Two known keys. No quoting, units or missing identifiers.")
    raw = validation.canonical(dict(source_sha256=validation.source_digest(_SOURCE), cases=[case]))
    entries = [local_files._entry(asset, asset["mount"]) for asset in _META["assets"]]
    acquisition = plan.build_operator_plan(key[2], entries)
    pair = _META, _SOURCE
    files = {"operator.json": validation.canonical(_META), "asset-plan.json": validation.canonical(acquisition),
             "operator.md": documentation.build({"nodes": []}, {key: pair})[key].encode(),
             "validation.json": validation.bind(_META, _SOURCE, raw)}
    validation.check_files(key, pair, files)
    return files


@pytest.fixture
def sample(tmp_path, monkeypatch, lookup_files):
    key = _KEY
    assert key not in interpreter._APPROVED
    monkeypatch.setitem(interpreter._APPROVED, key, _PINS)
    catalog = analysis._catalog()
    catalog[key] = (_META, _SOURCE)
    catalog.companions[key] = lookup_files.copy()
    data = tmp_path / "本地"
    workspace = Workspace(data, _ACCOUNT)
    graph = {
        "graph_id": "sales",
        "inputs": {"sales": {"type": "text", "file": "sales.csv"}},
        "nodes": [
            {"id": "totals", "operator": {"library_id": "tables", "library_version": "1.4.0", "operator_id": "table.group"},
             "params": {"group": "store", "value": "price"}, "inputs": {"csv": "input.sales"}},
            {"id": "names", "operator": {"library_id": key[0], "library_version": key[1], "operator_id": key[2]},
             "params": {}, "inputs": {"groups": "totals.form"}},
        ],
        "outputs": {"rows": "names.rows"},
    }
    with monkeypatch.context() as patch:
        patch.setattr(analysis, "_catalog", lambda: catalog)
        revision = workspace.save(json.dumps(graph))["revision"]
        capsule = workspace.build(revision, json.dumps({"sales": "store,price\nA,1\nB,2\nA,3\n"}))["capsule_id"]
    monkeypatch.setattr(analysis, "_catalog", lambda: pytest.fail("unexpected library lookup"))
    requirements = local_files.requirements(workspace._verified(capsule)[2])
    assert requirements == local_files.requirements({key: catalog[key]})
    assert requirements["requirements"] == [*_RUNTIME["assets"], _ASSET]
    # Select only the CSV for the link operation. Supply the runtime separately on executing roots.
    requirements = dict(requirements, requirements=[deepcopy(_ASSET)])
    source = data / "workspaces" / "alice" / _FILENAME
    source.parent.mkdir(parents=True)
    source.write_bytes(_LABELS)
    return workspace, capsule, requirements, source


@pytest.mark.parametrize("change", [
    {"kind": "directory"}, {"id": "bad.id"}, {"required": False},
    {"selector": {}}, {"selector": {"sha256": _SHA.upper()}},
    {"selector": {"sha256": _SHA, "path_hint": "host.csv"}},
    {"selector": {"sha256": _SHA, "min_bytes": True}},
    {"selector": {"sha256": _SHA, "min_bytes": 20, "max_bytes": 5}},
    {"mount": "../out"}, {"mount": "x\\out"}, {"mount": "COM1.csv"},
    {"mount": " file"}, {"mount": "data."}, {"mount": "C:x.csv"},
])
def test_reject_invalid_requirement(change):
    with pytest.raises(ValueError):
        validate_declaration({**_META, "assets": [{**_ASSET, **change}, *_RUNTIME["assets"]]})


@pytest.mark.parametrize("environment", [[], ["missing"], ["labels", "labels"], [{"id": "labels"}]])
def test_environment_references_declared_files_once(environment):
    with pytest.raises(ValueError):
        validate_declaration({**_META, "environment": environment})


@pytest.mark.parametrize("change", [{"mount": "other.csv"}, {"id": "other", "mount": "LABELS.CSV"}])
def test_reject_duplicate_file_ids_or_colliding_mounts(change):
    assets = [_ASSET, {**_ASSET, **change}, *_RUNTIME["assets"]]
    with pytest.raises(ValueError, match="duplicate"):
        validate_declaration({**_META, "assets": assets, "environment": [item["id"] for item in assets]})


def _plan(sample):
    workspace, capsule, requirements, _ = sample
    return local_files.link_plan(workspace.data, "alice", requirements, {_SHA: _FILENAME}, capsule_id=capsule)


def _failure(workspace, capsule, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(interpreter, "_run", lambda *_: pytest.fail("operator ran with incomplete environments"))
        with pytest.raises(AnalysisError) as exc:
            workspace.run(capsule)
    assert exc.value.code == "environment_failed" and exc.value.details["failed_step"] is None
    run = exc.value.details["run_id"]
    record = json.loads((workspace.capsules / capsule / "runs" / (run + ".json")).read_bytes())["record"]
    assert record["steps"] == [] and "result" not in record
    assert str(workspace.data) not in record["error"]["message"]
    assert not list((workspace.base / "cache").iterdir())
    return run


def test_missing_asset_then_verified_local_link_recovery_and_replay(sample, monkeypatch):
    workspace, capsule, requirements, source = sample
    data = workspace.data
    path = workspace.capsules / capsule / "plan.json"
    frozen = path.read_bytes()
    assert _SHA.encode() in frozen and b"North" not in frozen and str(source).encode() not in frozen
    plan = _plan(sample)
    assert plan["requirements"] == requirements["requirements"] and plan["capsule_id"] == capsule
    entry, = plan["entries"]
    assert "placement" not in entry and entry["sha256"] == _SHA
    assert entry["sources"] == [{"kind": "local", "path": str(source), "mode": "hardlink"}]
    first = _failure(workspace, capsule, monkeypatch)
    assert not (data / "assets").exists()
    acquired = local_files.link(data, "alice", requirements, plan)
    assert acquired == [dict(requirement_id="labels", sha256=_SHA, size=len(_LABELS),
                             media_type=entry["media_type"])]
    assert local_files.link(data, "alice", requirements, plan) == acquired
    assert (data / "assets/blobs" / entry["sha256"]).samefile(source)
    assert blob_store.list_assets(data)[0]["ref_count"] == 1
    with pytest.raises(blob_store.BlobStoreError) as exc:
        blob_store.remove_asset(data, _SHA)
    assert exc.value.code == "asset_in_use"
    source.unlink()
    workspace = Workspace(data, _ACCOUNT)
    missing_runtime = _failure(workspace, capsule, monkeypatch)
    rejected = workspace.result(capsule, missing_runtime, include_failed=True)["record"]
    assert rejected["error"]["reason"] == "asset_not_found" and SHA256 in rejected["error"]["message"]
    install_runtime(data)
    store = data / "assets/store.json"
    before = store.read_bytes()
    runs = [workspace.run(capsule), workspace.run(capsule)]
    assert len({first, missing_runtime, *(record["run_id"] for record in runs)}) == 4
    for record in runs:
        assert record["result"] == _EXPECTED
        assert workspace.result(capsule, record["run_id"]) == record
    with pytest.raises(AnalysisError) as exc:
        workspace.result(capsule, first)
    assert exc.value.code == "environment_failed"
    assert path.read_bytes() == frozen and store.read_bytes() == before
    assert not list((workspace.base / "cache").iterdir())
    blob_store.remove_asset(data, _SHA, force=True)
    _failure(workspace, capsule, monkeypatch)
    assert workspace.result(capsule, runs[0]["run_id"]) == runs[0]


@pytest.mark.parametrize("change", [
    "same_size", "truncated", "absent", "directory", "unregistered", "wrong_size",
    "duplicate", "malformed", "invalid_json", "duplicate_key",
])
def test_corrupt_or_unregistered_asset_fails_before_first_step(sample, monkeypatch, change):
    workspace, capsule, _, source = sample
    data = workspace.data
    install_runtime(data)
    blob_store.add_asset(data, str(source))
    blob = data / "assets/blobs" / _SHA
    store = data / "assets/store.json"
    document = json.loads(store.read_bytes())
    assert blob.read_bytes() == _LABELS
    if change == "same_size":
        blob.write_bytes(_LABELS.replace(b"North", b"South"))
    elif change == "truncated":
        blob.write_bytes(_LABELS[:5])
    elif change in ("absent", "directory"):
        blob.unlink()
        if change == "directory":
            blob.mkdir()
    elif change == "unregistered":
        store.unlink()
    elif change == "invalid_json":
        store.write_bytes(b"{")
    elif change == "duplicate_key":
        store.write_bytes(store.read_bytes().replace(b'"size":', b'"size": 0, "size":'))
    else:
        if change == "wrong_size":
            next(a for a in document["assets"] if a["sha256"] == _SHA)["size"] += 1
        elif change == "duplicate":
            document["assets"] *= 2
        else:
            next(a for a in document["assets"] if a["sha256"] == _SHA)["size"] = True
        store.write_text(json.dumps(document), encoding="utf-8")
    _failure(workspace, capsule, monkeypatch)


@pytest.mark.parametrize("hint", ["../bob/sales.csv", "/etc/file", "C:/file", r"..\x", "", "x:y"])
def test_file_plan_accepts_only_selected_relative_workspace_files(sample, hint):
    workspace, _, requirements, _ = sample
    with pytest.raises(AssetError) as exc:
        local_files.link_plan(workspace.data, "alice", requirements, {_SHA: hint})
    assert exc.value.code == "asset_path_denied"
    assert not (workspace.data / "assets").exists()


@pytest.mark.parametrize("change", ["actor", "placement", "source_mode", "source_path",
                                    "requirement", "contents", "media_type", "digest"])
def test_link_rechecks_plan_and_selected_bytes_before_registration(sample, change):
    workspace, _, requirements, source = sample
    plan = _plan(sample)
    actor = "alice"
    entry, = plan["entries"]
    if change == "actor":
        actor = "other"
    elif change == "placement":
        entry["placement"] = "other"
    elif change == "source_mode":
        entry["sources"][0]["mode"] = "copy"
    elif change == "source_path":
        entry["path"] = str(workspace.data / "other.csv")
    elif change == "contents":
        source.write_bytes(_LABELS.replace(b"North", b"South"))
    elif change == "digest":
        entry["sha256"] = "b" * 64
    else:
        selector = requirements["requirements"][0]["selector"]
        if change == "media_type":
            selector["media_type"] = "text/html"
        else:
            selector["min_bytes"] = 0
    with pytest.raises(AssetError):
        local_files.link(workspace.data, actor, requirements, plan)
    assert not (workspace.data / "assets").exists()


def test_distinct_simultaneous_caches_and_single_blob(sample, monkeypatch):
    workspace, capsule, requirements, source = sample
    plan = _plan(sample)
    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts = list(pool.map(lambda _: local_files.link(workspace.data, "alice", requirements, plan), range(2)))
    assert receipts[0] == receipts[1] and len(blob_store.list_assets(workspace.data)) == 1
    install_runtime(workspace.data)
    original = interpreter._run
    start = Barrier(2, timeout=30)
    caches = set()

    def inspect(env, operator, inputs, params):
        folder = Path(env["HOME"])
        files = list(folder.parent.glob("*/labels.csv"))
        assert len(files) == 1
        path = files[0]
        assert not path.is_symlink() and not path.samefile(source)
        assert path.read_bytes() == _LABELS
        assert path.stat().st_mode & 0o222 == 0
        assert set(env) == {"HOME", "TMPDIR"} | ({"SystemRoot"} if sys.platform == "win32" else set())
        assert python_runtime.executable(folder).is_file()
        assert hashlib.sha256((folder / FILENAME).read_bytes()).hexdigest() == SHA256
        assert "labels" not in inputs and "labels" not in params
        if operator[0]["operator_id"] == "table.group":
            assert {p.name for p in folder.iterdir()} == {FILENAME, ".python"}
            caches.add(folder.parent)
            start.wait()
        else:
            assert folder == path.parent
        return original(env, operator, inputs, params)

    monkeypatch.setattr(interpreter, "_run", inspect)
    with ThreadPoolExecutor(max_workers=2) as pool:
        records = list(pool.map(workspace.run, [capsule] * 2))
    assert len(caches) == 2 and all(not path.exists() for path in caches)
    assert all(record["result"] == _EXPECTED for record in records)
    assert records[0]["run_id"] != records[1]["run_id"]
    assert source.read_bytes() == _LABELS


def test_destination_requires_its_own_verified_library(sample, tmp_path):
    workspace, capsule, requirements, source = sample
    local_files.link(workspace.data, "alice", requirements, _plan(sample))
    install_runtime(workspace.data)
    assert workspace.run(capsule)["result"] == _EXPECTED
    accounts = Accounts(tmp_path / "peer/data", tmp_path / "peer/secrets")
    accounts.create("owner", "owner")
    accounts.create("worker")
    token = accounts.issue_remote_session("worker")["session_token"]
    accounts.set_compute_grant("worker", "peer", granted=True, actor="owner")
    accounts.set_compute_limits("worker", "peer", actor="owner",
                                binding=accounts.compute_binding("worker", "peer"),
                                limits=dict(max_plan_bytes=4194304, max_runs=3, max_running=1, step_budget=6))
    peer, out = Inbox(accounts, "peer", token), Outbox(workspace)

    def submit():
        run = out.prepare(capsule, peer.target)
        request, plan = out.submission(run, peer.target)
        assert "North" not in json.dumps(plan)
        assert peer.submit(request, plan)["state"] == "queued"
        return request

    first = submit()
    assert peer.execute(first)["state"] == "failed"
    error = peer.fetch(first)["envelope"]["record"]
    assert error["steps"] == [] and error["error"]["code"] == "environment_failed"
    assert not (accounts.data_root / "assets").exists()
    assert not list((peer.directory / "cache").iterdir())
    blob_store.add_asset(accounts.data_root, str(source))
    assert blob_store.list_assets(accounts.data_root)[0]["ref_count"] == 1
    second = submit()
    assert peer.execute(second)["state"] == "failed"
    missing = peer.fetch(second)["envelope"]["record"]
    assert missing["steps"] == [] and missing["error"]["reason"] == "asset_not_found"
    assert SHA256 in missing["error"]["message"] and "result" not in missing
    install_runtime(accounts.data_root)
    third = submit()
    assert peer.execute(third)["state"] == "succeeded"
    assert out.collect(third["run_id"], peer.target, peer.fetch(third))["result"] == _EXPECTED
    assert peer.fetch(second)["envelope"]["record"] == missing
    assert peer.fetch(first)["envelope"]["record"] == error
    assert not list((peer.directory / "cache").iterdir())


def test_untrusted_requirement_change_rejected_before_library_access(sample, monkeypatch):
    workspace, capsule, _, _ = sample
    graph, inputs, operators = workspace._verified(capsule)
    operators[_KEY][0]["assets"][0]["mount"] = "renamed.csv"
    monkeypatch.setattr(blob_store, "supply", lambda *_: pytest.fail("read an unapproved asset"))
    result = interpreter.execute(graph, inputs, operators, workspace.base / "cache", data=workspace.data)
    assert result["error"]["code"] == "invalid_plan" and result["steps"] == []
    assert not (workspace.base / "cache").exists()


def test_multiple_file_sources_all_rechecked_and_declared_data_supplied(sample, monkeypatch):
    workspace, capsule, requirements, source = sample
    extra = source.with_name("labels.txt")
    extra.write_bytes(b"North,Store 1\nEast,Store 2\n")
    digest = hashlib.sha256(extra.read_bytes()).hexdigest()
    requirements["requirements"].append({
        "id": "regions", "kind": "file", "mount": "regions.txt", "required": True,
        "selector": {"sha256": digest, "media_type": "text/plain"},
    })
    data = workspace.data
    sources = {_SHA: _FILENAME, digest: "素材/labels.txt"}
    plan = local_files.link_plan(data, "alice", requirements, sources)
    original = extra.read_bytes()
    extra.write_bytes(b"wrong")
    with pytest.raises(AssetError) as exc:
        local_files.link(data, "alice", requirements, plan)
    assert exc.value.code == "asset_mismatch"
    assert not (data / "assets").exists()
    extra.write_bytes(original)
    assert len(local_files.link(data, "alice", requirements, plan)) == 2
    assert len(blob_store.list_assets(data)) == 2
    install_runtime(data)
    assert workspace.run(capsule)["result"] == _EXPECTED
    source.write_bytes(_LABELS.replace(b"North", b"South"))
    _failure(workspace, capsule, monkeypatch)
    source.write_bytes(_LABELS)
    assert workspace.run(capsule)["result"] == _EXPECTED


def test_empty_requirements_and_missing_source_leave_store_untouched(sample):
    workspace, _, requirements, _ = sample
    empty = local_files.requirements({})
    assert local_files.link(workspace.data, "alice", empty,
                            local_files.link_plan(workspace.data, "alice", empty, {})) == []
    with pytest.raises(AssetError) as exc:
        local_files.link_plan(workspace.data, "alice", requirements, {})
    assert exc.value.code == "asset_plan_incomplete"
    assert not (workspace.data / "assets").exists()


def test_identical_local_requirements_are_shared_across_operators():
    second = {**deepcopy(_META), "operator_id": "table.alternate"}
    operators = {(item["library_id"], item["library_version"], item["operator_id"]): (item, _SOURCE) for item in (_META, second)}
    assert local_files.requirements(operators)["requirements"] == [*_RUNTIME["assets"], _ASSET]
    second["assets"][0]["selector"]["sha256"] = "0" * 64
    with pytest.raises(AssetError, match="conflicting"):
        local_files.requirements(operators)


def test_failed_registration_removes_only_new_blob(sample, monkeypatch):
    workspace, _, requirements, source = sample
    plan = _plan(sample)

    def no_space(*_):
        raise OSError("no space")

    monkeypatch.setattr(blob_store, "_write_atomic", no_space)
    with pytest.raises(AssetError):
        local_files.link(workspace.data, "alice", requirements, plan)
    assert source.read_bytes() == _LABELS
    assert not (workspace.data / "assets/blobs" / _SHA).exists()
    assert not blob_store.list_assets(workspace.data)


@pytest.mark.parametrize("component", ["", "store.json", "blobs", ".assets.lock"])
@pytest.mark.parametrize(("mode", "flags"), [
    (stat.S_IFLNK, 0), (stat.S_IFDIR, stat.FILE_ATTRIBUTE_REPARSE_POINT),
])
def test_library_rejects_links_and_windows_reparse_points(tmp_path, monkeypatch, component, mode, flags):
    # Reparse points need a Windows host and some links require elevated privileges.
    # Exercise both metadata forms on each supported filesystem.
    selected = tmp_path / "assets" / component
    original = Path.lstat

    def inspect(path):
        if path == selected:
            return SimpleNamespace(st_mode=mode, st_file_attributes=flags)
        return original(path)

    monkeypatch.setattr(Path, "lstat", inspect)
    with pytest.raises(blob_store.BlobStoreError) as exc:
        blob_store.list_assets(tmp_path)
    assert exc.value.code == "asset_store_invalid"


@pytest.mark.parametrize("point", ["second_link", "index"])
def test_all_files_share_one_publication_and_disk_errors_leave_no_partial_registration(
        sample, monkeypatch, point):
    import errno
    import os

    ws, capsule, requirements, source = sample
    data = ws.data
    extra = source.with_name("city.csv")
    extra.write_bytes(b"store,city\nA,West\n")
    digest = hashlib.sha256(extra.read_bytes()).hexdigest()
    requirements["requirements"].append({
        "id": "regions", "kind": "file", "mount": "regions.csv", "required": True,
        "selector": {"sha256": digest},
    })
    plan = local_files.link_plan(data, "alice", requirements, {_SHA: _FILENAME, digest: "素材/city.csv"})
    original = source.with_name("unrelated.csv")
    original.write_bytes(b"keep\n")
    prior = blob_store.add_asset(data, str(original))
    store = data / "assets/store.json"
    blobs = data / "assets/blobs"
    before = store.stat().st_mtime_ns, store.read_bytes()
    contents = {p: (p.read_bytes(), p.stat().st_mode, p.stat().st_nlink) for p in (source, extra, original)}
    link = os.link
    writes = []
    publish = blob_store._write_atomic

    def interrupted(src, target):
        if Path(target).name == digest:
            raise OSError(errno.ENOSPC, "test volume is full")
        return link(src, target)

    def index(path, doc):
        writes.append(len(doc["assets"]))
        if point == "index":
            raise OSError(errno.ENOSPC, "test volume is full")
        publish(path, doc)

    with monkeypatch.context() as patch:
        patch.setattr(blob_store, "_write_atomic", index)
        if point == "second_link":
            patch.setattr(os, "link", interrupted)
        with pytest.raises(AssetError) as rejected:
            local_files.link(data, "alice", requirements, plan)
    assert rejected.value.code == "asset_disk_full"
    assert writes == ([] if point == "second_link" else [3])
    assert (store.stat().st_mtime_ns, store.read_bytes()) == before
    assert {p.name for p in blobs.iterdir()} == {prior["sha256"]}
    assert not list(store.parent.glob(".store.*"))
    for path, expected in contents.items():
        assert (path.read_bytes(), path.stat().st_mode, path.stat().st_nlink) == expected

    assert len(local_files.link(data, "alice", requirements, plan)) == 2
    assert (blobs / _SHA).samefile(source) and (blobs / digest).samefile(extra)
    assert len(blob_store.list_assets(data)) == 3
    install_runtime(data)
    assert ws.run(capsule)["result"] == _EXPECTED


def test_hardlink_across_real_volumes_cannot_fall_back_to_copy(tmp_path, record_property):
    import os
    import tempfile

    peer = os.environ.get("OPERON_TEST_SECOND_VOLUME")
    if not peer:
        pytest.skip("a second writable test volume is required")
    with tempfile.TemporaryDirectory(dir=peer, prefix="operon-volume-") as directory:
        source = Path(directory) / "目录.csv"
        source.write_bytes(_LABELS)
        assert source.stat().st_dev != tmp_path.stat().st_dev
        before = source.stat().st_mode, source.stat().st_nlink, source.read_bytes()
        with pytest.raises(blob_store.BlobStoreError) as preview:
            blob_store.link_assets(tmp_path, [{"path": source, "media_type": "text/csv",
                                               "sha256": _SHA, "size": len(_LABELS)}], dry_run=True)
        assert preview.value.code == "asset_link_unavailable"
        assert not (tmp_path / "assets").exists()
        with pytest.raises(blob_store.BlobStoreError) as rejected:
            blob_store.link_asset(tmp_path, source, "text/csv", _SHA, len(_LABELS))
        assert isinstance(rejected.value.__cause__, OSError)
        assert rejected.value.code == "asset_link_unavailable"
        assert "same volume" in rejected.value.message and str(source) not in rejected.value.message
        assert not (tmp_path / "assets/blobs" / _SHA).exists()
        assert not (tmp_path / "assets/store.json").exists()
        assert (source.stat().st_mode, source.stat().st_nlink, source.read_bytes()) == before
        local_source = tmp_path / "本卷.csv"
        local_source.write_bytes(source.read_bytes())
        blob_store.link_asset(tmp_path, local_source, "text/csv", _SHA, len(_LABELS))
        target = tmp_path / "assets/blobs" / _SHA
        assert local_source.samefile(target) and target.read_bytes() == source.read_bytes()
        record_property("cross_volume", json.dumps({
            "different_devices": True, "error": rejected.value.code, "retry_samefile": True,
            "source_bytes": len(_LABELS), "sha256": _SHA,
        }))
