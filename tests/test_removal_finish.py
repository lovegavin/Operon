"""Windows finalizer tests using only isolated temporary files. See docs/protocol/identity.md."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from operonsi import removal_cleanup as cleanup
from operonsi import removal_finish as finish

windows = pytest.mark.skipif(os.name != "nt", reason="Requires native Windows handles")


def _write(folder, plan):
    (folder / finish._PLAN).write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def installation(tmp_path):
    folder = tmp_path / "OperonSI [$x & '名称']"
    runtime = folder / "python"
    site = runtime / "Lib" / "site-packages"
    site.mkdir(parents=True)
    (site / "package.py").write_bytes(b"test package")
    (runtime / "python.exe").write_bytes(b"fixture placeholder")
    (folder / finish._LOCK).write_bytes(b"\0")
    owner = "S-1-5-21-123-456-789"
    if os.name == "nt":
        from operonsi.removal_windows import principal
        owner = principal(folder)
    plan = {"state": "removing", "id": "ab" * 16, "path": str(folder),
            "principal": owner, "deadline": int(time.time()) - 1,
            "identities": {part: finish._identity((folder / part).lstat()) for part in (".", "python")}}
    _write(folder, plan)
    tree = cleanup._snapshot(runtime, folder.stat().st_dev, Path("python"))
    return folder, plan, tree


def test_snapshot_only_inventories_embedded_runtime(installation):
    folder, plan, tree = installation
    extra = folder / "personal.xlsx"
    extra.write_bytes(b"unrelated")
    snapshot = finish._snapshot(folder, plan, tree)
    nodes = [Path(row[0]) for row in snapshot["runtime"]]
    assert nodes[0] == folder / "python"
    assert extra not in nodes
    assert all(p.is_relative_to(folder / "python") for p in nodes)
    assert {p for p in (folder / "python").rglob("*")} == set(nodes[1:])
    assert snapshot["folder"][0] == str(folder)
    assert all(nodes.index(p.parent) < nodes.index(p) for p in nodes[1:])
    assert not any(str(p) in finish._HELPER for p in nodes)


@pytest.mark.parametrize("change", [
    {"id": 123}, {"id": "a" * 31}, {"state": "cancelled"}, {"state": "pending"}, {"path": "elsewhere"},
    {"principal": "other"}, {"deadline": True}, {"deadline": 253402300799}, {"identities": {}},
])
def test_reject_unverified_or_premature_state(installation, change):
    folder, plan, tree = installation
    plan.update(change)
    _write(folder, plan)
    with pytest.raises(ValueError):
        finish._snapshot(folder, plan, tree)
    assert (folder / "python" / "python.exe").is_file()


@pytest.mark.parametrize("part", [".", "python"])
def test_reject_changed_folder_identity(installation, part):
    folder, plan, tree = installation
    plan["identities"][part][1] += 1
    _write(folder, plan)
    with pytest.raises(ValueError):
        finish._snapshot(folder, plan, tree)


@pytest.mark.parametrize("part", [finish._PLAN, finish._LOCK, "python/python.exe"])
def test_reject_hardlinks_without_touching_the_other_name(installation, part):
    folder, plan, tree = installation
    file = folder / part
    outside = folder.parent / "not-in-the-installation"
    before = file.read_bytes()
    os.link(file, outside)
    with pytest.raises(ValueError):
        finish._snapshot(folder, plan, tree)
    assert before == outside.read_bytes() == file.read_bytes()


def test_reject_linked_subtree(installation):
    folder, plan, tree = installation
    outside = folder.parent / "outside"
    outside.mkdir()
    (outside / "x").write_bytes(b"unrelated")
    try:
        (folder / "python" / "external").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("This Windows account cannot create symbolic links")
        raise
    with pytest.raises(ValueError):
        finish._snapshot(folder, plan, tree)
    assert (outside / "x").read_bytes() == b"unrelated"


def test_reject_changed_plan_without_any_writes(installation):
    folder, plan, tree = installation
    stale = deepcopy(plan)
    stale["id"] = "bb" * 16
    with pytest.raises(ValueError):
        finish._snapshot(folder, stale, tree)
    assert json.loads((folder / finish._PLAN).read_text(encoding="utf-8")) == plan
    (folder / finish._LOCK).write_bytes(b"unrelated")
    with pytest.raises(ValueError):
        finish._snapshot(folder, plan, tree)


@windows
@pytest.mark.parametrize("keep_sibling", [False, True])
def test_disposable_parent_holds_runtime_until_exit(installation, keep_sibling):
    folder, _, _ = installation
    other = folder / "unknown [x].txt"
    if keep_sibling:
        other.write_bytes(b"keep this")
    else:
        (folder / finish._LOCK).unlink()
    # The child process owns the placeholder handle. No service or task is installed.
    script = """
import json, sys
from pathlib import Path
from operonsi.removal_cleanup import _snapshot
from operonsi.removal_finish import finish_windows
folder = Path(sys.argv[1])
plan = json.loads((folder / '.operonsi-removal.json').read_text(encoding='utf-8'))
with (folder / 'python' / 'python.exe').open('rb'):
    finish_windows(folder, plan, _snapshot(folder / "python", folder.stat().st_dev, Path("python")))
    print('ready', flush=True)
    sys.stdin.readline()
"""
    with subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-c", script, str(folder)],
                          creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as parent:
        line = parent.stdout.readline()
        assert line.strip() == b"ready", parent.stderr.read().decode("utf-8", "replace")
        assert (folder / "python" / "python.exe").read_bytes() == b"fixture placeholder"
        parent.communicate(b"finish\n", timeout=15)
        assert parent.returncode == 0
    stop = time.monotonic() + 15
    while time.monotonic() < stop:
        if not folder.exists() or (keep_sibling and list(folder.iterdir()) == [other]):
            break
        time.sleep(0.05)
    if keep_sibling:
        assert list(folder.iterdir()) == [other]
        assert other.read_bytes() == b"keep this"
    else:
        assert not folder.exists()


@windows
@pytest.mark.parametrize("change", ["plan", "runtime", "leaf", "lock", "edited", "new-file"])
def test_windows_rechecks_after_wait_before_deleting_any_runtime_file(installation, change):
    folder, plan, tree = installation
    with subprocess.Popen([sys.executable, "-I", "-c", "import sys; sys.stdin.readline()"],
                          creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.PIPE) as process:
        snapshot = finish._snapshot(folder, plan, tree)
        snapshot["pid"] = process.pid
        helper = finish._start(snapshot)
        try:
            if change == "plan":
                _write(folder, {**plan, "state": "cancelled"})
            elif change == "edited":
                (folder / "python" / "python.exe").write_bytes(b"updated")
            elif change == "new-file":
                (folder / "python" / "user-result").write_bytes(b"added")
            elif change == "runtime":
                (folder / "python").rename(folder / "original")
                (folder / "python").mkdir()
            else:
                item = folder / ("python/python.exe" if change == "leaf" else finish._LOCK)
                item.rename(folder / "original")
                item.write_bytes(b"X")
        finally:
            process.communicate(b"\n", timeout=10)
        assert helper.wait(timeout=20) != 0
    assert (folder / finish._PLAN).exists() and (folder / finish._LOCK).exists()
    runtime = folder / ("original" if change == "runtime" else "python")
    assert (runtime / "Lib/site-packages/package.py").read_bytes() == b"test package"
    assert (runtime / "python.exe").exists()
    if change == "new-file":
        assert (runtime / "user-result").read_bytes() == b"added"


@windows
def test_wrong_windows_owner_never_starts_finalizer(installation, monkeypatch):
    folder, plan, tree = installation
    plan["principal"] = "S-1-5-21-0-0-0"
    _write(folder, plan)
    monkeypatch.setattr(finish, "_start", lambda *_: pytest.fail("No helper for a different Windows account"))
    with pytest.raises(PermissionError):
        finish.finish_windows(folder, plan, tree)


@pytest.mark.parametrize("change", ["new-file", "new-directory", "replaced", "edited", "missing"])
def test_finalizer_never_extends_preflight_allow_list(installation, change):
    folder, plan, tree = installation
    runtime = folder / "python"
    site = runtime / "Lib/site-packages"
    leaf = site / "package.py"
    original = leaf.stat()
    previous = site.stat()
    if change == "new-file":
        (site / "unrelated").write_bytes(b"keep")
    elif change == "new-directory":
        (site / "unrelated").mkdir()
    elif change == "replaced":
        saved = leaf.rename(folder / "copy")
        leaf.write_bytes(saved.read_bytes())
        os.utime(leaf, ns=(original.st_atime_ns, original.st_mtime_ns))
    elif change == "edited":
        leaf.write_bytes(b"different package")
    elif change == "missing":
        leaf.rename(folder / "copy")
    # The directory timestamp alone cannot define the authorized names.
    os.utime(site, ns=(previous.st_atime_ns, previous.st_mtime_ns))
    files = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    with pytest.raises(ValueError, match="after preflight"):
        finish.check_runtime(runtime, folder.stat().st_dev, tree)
    with pytest.raises(ValueError, match="after preflight"):
        finish._snapshot(folder, plan, tree)
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == files


@windows
@pytest.mark.parametrize("when", ["before", "during"])
def test_windows_remove_cannot_expand_preflight_tree(tmp_path, monkeypatch, when):
    from operonsi import removal_payload as payload
    from operonsi import root_removal as removal

    folder = tmp_path / "private fixture"
    folder.mkdir()
    for name in payload.FILES:
        (folder / name).write_bytes(name.encode())
    for name in payload.TREES:
        (folder / name).mkdir()
    (folder / "THIRD_PARTY_NOTICES/fixture").write_bytes(b"fixture attribution")
    runtime = folder / "python/python.exe"
    runtime.write_bytes(b"fixture runtime")
    payload.stamp(folder)
    monkeypatch.setattr(removal, "_confirm", lambda *_: None)
    monkeypatch.setattr(removal.scheduler, "_scheduler", lambda: pytest.fail("No real tasks"))
    monkeypatch.setattr(removal.scheduler, "register", lambda *_: None)
    monkeypatch.setattr(removal, "_now", lambda: int(time.time()) - removal.NOTICE - 90)
    plan = removal.control(folder, "schedule")
    monkeypatch.setattr(removal, "_now", time.time)
    witness = folder / "workspace/data/witness"
    witness.write_bytes(b"workspace")
    plan["state"] = "removing"
    _write(folder, plan)
    trees = cleanup.preflight(folder, plan)
    added = folder / "python/unrelated"
    if when == "before":
        added.write_bytes(b"keep this")
        monkeypatch.setattr(removal.scheduler, "unregister", lambda *_: pytest.fail("premature unregistration"))
    else:
        monkeypatch.setattr(removal.scheduler, "unregister", lambda *_: added.write_bytes(b"keep this"))
    monkeypatch.setattr(finish, "_start", lambda *_: pytest.fail("No helper after a changed preflight"))
    with pytest.raises(ValueError, match="after preflight"):
        cleanup.remove(folder, plan, trees)
    assert added.read_bytes() == b"keep this" and runtime.read_bytes() == b"fixture runtime"
    assert (folder / finish._PLAN).is_file()
    if when == "before":
        assert witness.read_bytes() == b"workspace"
