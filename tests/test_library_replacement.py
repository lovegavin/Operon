"""Exercise local library mutations under docs/protocol/operator-library.md."""

from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import json
import multiprocessing
import os
import zipfile
from pathlib import Path
from threading import Barrier

import pytest

from operonsi import analysis
from operonsi.libraries import (
    LibraryError, install_library, installer, library_path,
    list_libraries, list_operators, read_library_wheel, resolve_library, show_operator, uninstall_library,
)
from library_fixtures import legacy_wheel
from test_fixed_library_package import make_package


def _wheel(folder, label, version="2.0.0", *, changed=False):
    folder.mkdir()
    source, _ = make_package(folder, version=version)
    if changed:
        entry = source / "operators/count.py"
        entry.write_bytes(b"# changed implementation\n" + entry.read_bytes())
    wheel = Path(legacy_wheel(source))
    # Distinct distribution bytes, the same declared and digested payload.
    with zipfile.ZipFile(wheel, "a") as archive:
        archive.comment = label.encode()
    return wheel


@pytest.fixture
def wheels(tmp_path):
    return _wheel(tmp_path / "one", "first"), _wheel(tmp_path / "two", "second")


def _tree(folder):
    return {p.relative_to(folder): p.read_bytes() if p.is_file() else None
            for p in folder.rglob("*")}


@pytest.mark.parametrize("prior", ["current", "without-history", "missing-index"])
def test_uninstall_preserves_release_identity_for_reinstallation(tmp_path, wheels, prior):
    root = tmp_path / "data"
    first = install_library(root, wheels[0])
    index = root / "libraries/index.json"
    if prior == "without-history":
        document = json.loads(index.read_bytes())
        del document["releases"]
        index.write_bytes(json.dumps(document).encode())
    elif prior == "missing-index":
        index.unlink()
    uninstall_library(root, "prices", "2.0.0")
    assert not list_libraries(root)
    history = json.loads(index.read_bytes())["releases"]
    assert history == [{"name": "prices", "version": "2.0.0", "package_sha256": first["package_sha256"]}]
    install_library(root, _wheel(tmp_path / "other", "later", "2.1.0", changed=True))
    before = index.read_bytes()
    changed = _wheel(tmp_path / "changed", "different", changed=True)
    for replace in (False, True):
        with pytest.raises(LibraryError) as error:
            install_library(root, changed, replace=replace)
        assert error.value.code == "library_identity_conflict"
        assert not library_path(root, "prices", "2.0.0").exists()
        assert index.read_bytes() == before
    restored = install_library(root, wheels[1])
    assert restored["digest"] != first["digest"]
    assert restored["package_sha256"] == first["package_sha256"]
    assert [row["version"] for row in list_libraries(root)] == ["2.0.0", "2.1.0"]


def test_unreadable_release_history_cannot_be_overwritten(tmp_path, wheels):
    root = tmp_path / "data"
    install_library(root, wheels[0])
    index = root / "libraries/index.json"
    document = json.loads(index.read_bytes())
    document["releases"][0]["package_sha256"] = "broken"
    index.write_bytes(json.dumps(document).encode())
    previous = _tree(root / "libraries")
    with pytest.raises(LibraryError) as error:
        uninstall_library(root, "prices", "2.0.0")
    assert error.value.code == "library_index_invalid"
    assert _tree(root / "libraries") == previous


@pytest.mark.parametrize("defect", ["swapped-package", "bad-digest", "conflicting-pins"])
def test_catalog_quarantines_only_the_release_that_breaks_its_pin(tmp_path, wheels, defect):
    root = tmp_path / "data"
    install_library(root, wheels[0])
    install_library(root, _wheel(tmp_path / "sibling", "new", "2.1.0"))
    if defect == "swapped-package":
        target = library_path(root, "prices", "2.0.0")
        changed = read_library_wheel(_wheel(tmp_path / "changed", "changed", changed=True))
        installer._write_payload(target, changed)
        assert installer._installed_state(target, "prices", "2.0.0")["package_sha256"] == changed["package_sha256"]
    else:
        index = root / "libraries/index.json"
        document = json.loads(index.read_bytes())
        document["releases"][0]["package_sha256"] = "bad" if defect == "bad-digest" else "f" * 64
        index.write_bytes(json.dumps(document).encode())
    before = _tree(root / "libraries")
    assert [row["version"] for row in list_libraries(root)] == ["2.1.0"]
    assert [row["library_version"] for row in list_operators(root)] == ["2.1.0", "2.1.0"]
    with pytest.raises(LibraryError):
        resolve_library(root, "prices", version="2.0.0")
    with pytest.raises(LibraryError):
        show_operator(root, "prices", "prices.count", library_version="2.0.0")
    report = analysis.discover(data=root, library_id="prices", operator_id="prices.count")
    assert [row["library_version"] for row in report["operators"]] == ["2.1.0"]
    assert _tree(root / "libraries") == before


def _change(root, wheel, action):
    if action == "remove":
        return uninstall_library(root, "prices", "2.0.0", force=True)
    return install_library(root, wheel, replace=action == "replace")


def _check_index(root):
    document = json.loads((root / "libraries/index.json").read_bytes())
    assert document["schema"] == "library-index/1"
    assert [{k: v for k, v in entry.items() if k != "installed_at"}
            for entry in document["libraries"]] == [
        {k: v for k, v in entry.items() if k != "operators"} for entry in list_libraries(root)
    ]


@pytest.mark.parametrize("restore", ["success", "denied", "occupied"])
def test_swap_failure_preserves_every_byte_of_the_previous_version(tmp_path, wheels, monkeypatch, restore):
    root = tmp_path / "data"
    old, new = wheels
    target = Path(install_library(root, old)["path"])
    previous = _tree(target)
    base = root / "libraries"
    index = (base / "index.json").read_bytes()
    rename = installer.os.replace

    def fault(src, dst):
        if Path(dst) == target:
            if Path(src).parent.name == installer.STAGING_DIR:
                if restore == "occupied":
                    target.mkdir()
                    (target / "other.csv").write_bytes(b"untouched")
                raise PermissionError("swap denied")
            if restore == "denied":
                raise PermissionError("restore denied")
        rename(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(installer.os, "replace", fault)
        with pytest.raises((LibraryError, PermissionError)) as failure:
            install_library(root, new, replace=True)
    assert not list((base / ".staging").iterdir())
    assert (base / "index.json").read_bytes() == index
    if restore == "success":
        assert _tree(target) == previous
        assert not list((base / ".trash").iterdir())
    else:
        if restore == "occupied":
            assert (target / "other.csv").read_bytes() == b"untouched"
        else:
            assert not target.exists()
        backup, = (base / ".trash").iterdir()
        assert _tree(backup) == previous
        assert failure.value.detail["backup"] == str(backup)
        if restore == "occupied":
            target.rename(root / "other")
        backup.rename(target)
    _check_index(root)
    assert install_library(root, new, replace=True)["replaced"]
    assert list_libraries(root)[0]["digest"] == installer.file_sha256(new)
    _check_index(root)


@pytest.mark.parametrize("action", ["install", "replace", "remove"])
def test_index_write_failure_rolls_back_and_allows_retry(tmp_path, wheels, monkeypatch, action):
    root = tmp_path / "data"
    old, new = wheels
    sibling = Path(install_library(root, _wheel(tmp_path / "sibling", "1.0.0", "1.0.0"))["path"])
    sibling_files = _tree(sibling)
    target = library_path(root, "prices", "2.0.0")
    if action != "install":
        install_library(root, old)
    previous = _tree(target)
    index = root / "libraries/index.json"
    original_index = index.read_bytes()
    rename = installer.os.replace

    def deny_index(src, dst):
        if Path(dst) == index:
            raise PermissionError("index denied")
        rename(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(installer.os, "replace", deny_index)
        with pytest.raises(PermissionError, match="index denied"):
            _change(root, new, action)
    assert target.exists() == (action != "install")
    assert _tree(target) == previous
    assert index.read_bytes() == original_index
    assert not list(index.parent.glob(".index.json.*.tmp"))
    _check_index(root)
    _change(root, new, action)
    assert target.exists() == (action != "remove")
    assert _tree(sibling) == sibling_files
    _check_index(root)


@pytest.mark.parametrize("action", ["replace", "remove"])
@pytest.mark.parametrize("extra", [
    "notes.csv", "operonsi_library/notes.csv",
    "operonsi_library/prices/notes.csv", "operonsi_library/prices/empty",
])
def test_unowned_data_cannot_be_discarded(tmp_path, wheels, action, extra):
    root = tmp_path / "data"
    old, new = wheels
    target = Path(install_library(root, old)["path"])
    if extra.endswith("empty"):
        (target / extra).mkdir()
    else:
        (target / extra).write_bytes(b"user data")
    previous = _tree(target)
    index = root / "libraries/index.json"
    original_index = index.read_bytes()
    with pytest.raises(LibraryError):
        _change(root, new, action)
    assert _tree(target) == previous
    assert index.read_bytes() == original_index


def test_concurrent_first_install_has_exactly_one_winner(tmp_path, wheels, monkeypatch):
    root = tmp_path / "data"
    both_ready = Barrier(2, timeout=15)
    read = installer.read_library_wheel

    def together(path):
        package = read(path)
        both_ready.wait()
        return package

    monkeypatch.setattr(installer, "read_library_wheel", together)

    def install(path):
        try:
            return install_library(root, path)
        except LibraryError as error:
            assert error.code == "library_exists"
            return None

    with ThreadPoolExecutor(2) as pool:
        winner, = [result for result in pool.map(install, wheels) if result]
    assert not winner["replaced"]
    entry, = list_libraries(root)
    assert entry["digest"] == winner["digest"]
    _check_index(root)


def _process_install(root, wheel):
    try:
        return install_library(root, wheel)["digest"]
    except LibraryError as error:
        assert error.code == "library_exists"
        return None


def test_process_writers_share_one_version_check_and_index(tmp_path, wheels):
    root = tmp_path / "data"
    other = _wheel(tmp_path / "three", "1.0.0", "1.0.0")
    with ProcessPoolExecutor(3, mp_context=multiprocessing.get_context("spawn")) as pool:
        writers = [pool.submit(_process_install, root, path) for path in (*wheels, other, *wheels)]
        installed = [future.result(timeout=60) for future in writers]
    assert installed.count(None) == 3
    assert sorted(filter(None, installed)) == sorted(row["digest"] for row in list_libraries(root))
    _check_index(root)


@pytest.mark.parametrize("action", ["replace", "remove"])
def test_ordinary_directory_is_not_an_installation(tmp_path, wheels, action):
    root = tmp_path / "data"
    target = library_path(root, "prices", "2.0.0")
    target.mkdir(parents=True)
    sentinel = target / "user.csv"
    sentinel.write_bytes(b"user data")
    with pytest.raises(LibraryError):
        _change(root, wheels[1], action)
    assert sentinel.read_bytes() == b"user data"
    assert not (root / "libraries/index.json").exists()


@pytest.mark.parametrize("action", ["replace", "remove"])
def test_redirected_parent_never_changes_another_data_root(tmp_path, wheels, action):
    root, other = tmp_path / "data", tmp_path / "other"
    older = Path(install_library(other, wheels[0])["path"])
    target = library_path(root, "prices", "2.0.0")
    target.parent.parent.mkdir(parents=True)
    prior = _tree(other)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(older.parent), str(target.parent))
    else:
        target.parent.symlink_to(older.parent, target_is_directory=True)
    with pytest.raises(LibraryError):
        _change(root, wheels[1], action)
    assert _tree(other) == prior


def test_rechecking_a_pinned_wheel_detects_a_change_before_staging(tmp_path, wheels, monkeypatch):
    root = tmp_path / "data"
    first, second = wheels
    pinned = installer.file_sha256(first)
    read = installer.read_library_wheel

    def change(path):
        path.write_bytes(second.read_bytes())
        return read(path)

    monkeypatch.setattr(installer, "read_library_wheel", change)
    with pytest.raises(LibraryError) as failure:
        install_library(root, first, expected_sha256=pinned)
    assert failure.value.code == "library_digest_mismatch"
    assert not (root / "libraries").exists()


def test_replacement_rollback_and_removal_leave_saved_work_unchanged(tmp_path, wheels, monkeypatch):
    from operonsi.analysis import Workspace

    from runtime_assets import install

    root = tmp_path / "data"
    install(root)
    ws = Workspace(root, {"username": "alice", "created_at": "fixture"})
    revision = ws.save(json.dumps(analysis._group_graph("组", "数")))["revision"]
    capsule = ws.build(revision, json.dumps({"csv": "组,数\nA,2\nA,3\n"}))["capsule_id"]
    first = ws.run(capsule, "original")
    original = ws.export(capsule, first["run_id"])
    saved = [*ws.graphs.glob("*.json"), *ws.graphs.glob("current/*"),
             ws.capsules / capsule / "plan.json",
             ws.capsules / capsule / "runs" / (first["run_id"] + ".json")]
    assert len(saved) == 4

    def snapshot():
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in saved}

    before = snapshot()
    install_library(root, wheels[0])
    with monkeypatch.context() as patch:
        def reject_index(*args, **kwargs):
            raise PermissionError("cannot write index")

        patch.setattr(installer, "_write_index", reject_index)
        with pytest.raises(PermissionError):
            install_library(root, wheels[1], replace=True)
    assert list_libraries(root)[0]["digest"] == installer.file_sha256(wheels[0])
    assert snapshot() == before
    install_library(root, wheels[1], replace=True)
    assert list_libraries(root)[0]["digest"] == installer.file_sha256(wheels[1])
    assert snapshot() == before
    uninstall_library(root, "prices", "2.0.0")
    assert not list_libraries(root)
    second = ws.run(capsule, "after")
    assert second["run_id"] != first["run_id"]
    assert ws.export(capsule, second["run_id"])["files"] == original["files"]
    assert ws.export(capsule, first["run_id"]) == original
    assert snapshot() == before


@pytest.mark.parametrize("location", ["staging", "backup"])
def test_cleanup_leaves_late_arrivals_intact(tmp_path, wheels, monkeypatch, location):
    root = tmp_path / "data"
    target = Path(install_library(root, wheels[0])["path"])
    rename = installer.os.replace
    added = []

    def arrival(src, dst):
        rename(src, dst)
        if Path(dst) == target and Path(src).parent.name == installer.STAGING_DIR:
            if location == "staging":
                folder = Path(src)
                folder.mkdir()
            else:
                folder, = (root / "libraries/.trash").iterdir()
            added.append(folder / "other.csv")
            added[0].write_bytes(b"other data")

    monkeypatch.setattr(installer.os, "replace", arrival)
    install_library(root, wheels[1], replace=True)
    assert added[0].read_bytes() == b"other data"
    _check_index(root)


def test_failure_to_read_the_just_published_install_cannot_commit_an_empty_index(
        tmp_path, wheels, monkeypatch):
    root = tmp_path / "data"
    target = Path(install_library(root, wheels[0])["path"])
    previous = _tree(target)
    scan = installer._scan_libraries
    with monkeypatch.context() as patch:
        patch.setattr(installer, "_scan_libraries", lambda root, **kwargs: [])
        with pytest.raises(LibraryError):
            install_library(root, wheels[1], replace=True)
    assert _tree(target) == previous
    assert len(scan(root)) == 1
    _check_index(root)


def test_unrelated_index_temporary_file_is_never_reused(tmp_path, wheels, monkeypatch):
    root = tmp_path / "data"
    fixed = installer.uuid.uuid4()
    previous = root / "libraries" / f".index.json.{fixed.hex}.tmp"
    previous.parent.mkdir(parents=True)
    previous.write_bytes(b"pending")
    monkeypatch.setattr(installer.uuid, "uuid4", lambda: fixed)
    install_library(root, wheels[0])
    assert previous.read_bytes() == b"pending"
    _check_index(root)


def test_uninstall_still_requires_an_explicit_override_for_a_live_reference(tmp_path, wheels):
    root = tmp_path / "data"
    target = Path(install_library(root, wheels[0])["path"])
    journal = root / "runs" / "pending" / "journal.json"
    journal.parent.mkdir(parents=True)
    reference = b'{"library_id":"prices","library_version":"2.0.0","operator_id":"prices.count"}'
    journal.write_bytes(reference)
    with pytest.raises(LibraryError) as failure:
        uninstall_library(root, "prices", "2.0.0")
    assert failure.value.code == "library_in_use"
    assert target.exists()
    uninstall_library(root, "prices", "2.0.0", force=True)
    assert journal.read_bytes() == reference
    _check_index(root)


def test_frozen_operator_keeps_its_original_metadata_and_source_after_removal(tmp_path, wheels):
    from historical_capsule import historical_plan
    from operonsi.capsules.frozen import freeze, inspect_history, verify

    root = tmp_path / "data"
    install = Path(install_library(root, wheels[0])["path"])
    entry = install / "operonsi_library/prices/operators/count.py"
    source = entry.read_bytes().decode("utf-8")
    declaration = show_operator(root, "prices", "prices.count")["declaration"]
    key = ("prices", "2.0.0", "prices.count")
    graph = {
        "graph_id": "counts", "inputs": {"csv": {"type": "text", "file": "items.csv"}},
        "nodes": [{"id": "count", "operator": {"library_id": key[0], "library_version": key[1],
                                            "operator_id": key[2]},
                   "params": {}, "inputs": {"csv": "input.csv"}}],
        "outputs": {},
    }
    inputs = {"csv": "value\n1\n2\n"}
    operators = {key: (declaration, source)}
    with pytest.raises(ValueError, match="validation evidence"):
        freeze(graph, inputs, operators)
    plan = historical_plan(graph, inputs, operators)
    saved = root / "capsules" / plan["capsule_id"] / "plan.json"
    saved.parent.mkdir(parents=True)
    saved.write_bytes(json.dumps(plan).encode())
    original = saved.read_bytes()
    with pytest.raises(LibraryError) as failure:
        install_library(root, _wheel(tmp_path / "changed", "changed", changed=True), replace=True)
    assert failure.value.code == "library_identity_conflict"
    assert entry.read_bytes() == source.encode("utf-8")
    install_library(root, _wheel(tmp_path / "next", "next", "2.1.0", changed=True))
    assert [row["library_version"] for row in list_operators(root) if row["operator_id"] == "prices.count"] == [
        "2.0.0", "2.1.0"]
    assert show_operator(root, "prices", "prices.count", library_version="2.0.0")["declaration"] == declaration
    assert saved.read_bytes() == original
    uninstall_library(root, "prices", "2.0.0")
    assert saved.read_bytes() == original
    assert inspect_history(json.loads(original)) == (graph, inputs, operators)
    with pytest.raises(ValueError, match="Incomplete operator evidence"):
        verify(json.loads(original))


def test_complete_frozen_operator_remains_verifiable_after_removal(tmp_path):
    from library_fixtures import counting_wheel
    from operonsi.capsules.frozen import verify

    root = tmp_path / "data"
    source, _ = make_package(tmp_path)
    install_library(root, counting_wheel(source))
    key = ("prices", "2.0.0", "prices.count")
    expected = (show_operator(root, "prices", "prices.count")["declaration"],
                (source / "operators/count.py").read_bytes().decode("utf-8"))
    graph = {
        "graph_id": "counts", "inputs": {"csv": {"type": "text"}},
        "nodes": [{"id": "count", "operator": {"library_id": key[0], "library_version": key[1],
                                               "operator_id": key[2]},
                   "params": {}, "inputs": {"csv": "input.csv"}}],
        "outputs": {},
    }
    inputs = {"csv": "value\n1\n2\n"}
    ws = analysis.Workspace(root, {"username": "alice", "created_at": "fixture"})
    revision = ws.save(json.dumps(graph))["revision"]
    capsule = ws.build(revision, json.dumps(inputs))["capsule_id"]
    saved = ws.capsules / capsule / "plan.json"
    original = saved.read_bytes()
    assert verify(json.loads(original)) == (graph, inputs, {key: expected})
    uninstall_library(root, "prices", "2.0.0")
    assert saved.read_bytes() == original
    assert verify(json.loads(saved.read_bytes())) == (graph, inputs, {key: expected})
