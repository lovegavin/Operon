"""Local release maintenance and replay under docs/protocol/operator-library.md."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

import pytest

from scripts import build_platform_packages, install_server, portable_tables
from test_installer import archives
from test_install_wheels import wheels


def _launcher(root, name):
    return root / "bin" / (name + (".cmd" if os.name == "nt" else ""))


def _snapshot(root):
    return {f.relative_to(root): (f.stat().st_mtime_ns, f.stat().st_size) for f in root.rglob("*")}


@pytest.fixture
def installed(tmp_path, archives):
    root = tmp_path / "应用 安装"
    data = tmp_path / "用户 数据" / "data"
    install_server.install(archives[0], root, data_root=data)
    return root, data


def _tables(root, *args, success=True):
    env = {key: value for key, value in os.environ.items() if not key.startswith("OPERONSI_")}
    other = root.parent / "other"
    env.update(PYTHONPATH=str(other), PYTHONHOME=str(other), OPERONSI_ROOT=str(other),
               OPERONSI_DATA=str(other), OPERONSI_STABLE_ROOT=str(other),
               PATH=str(Path(os.environ["SystemRoot"]) / "System32") if os.name == "nt" else "")
    process = subprocess.run([_launcher(root, "tables"), *args], cwd=root.parent, env=env,
                             timeout=30, encoding="utf-8", errors="replace", capture_output=True)
    assert process.returncode == (0 if success else 2), (process.stdout, process.stderr)
    assert "Traceback" not in process.stderr
    return process.stdout if success else process.stderr


def _cli(root, *args, stdin=""):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERONSI_", "PYTHONPATH", "PYTHONHOME"))}
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    process = subprocess.run([_launcher(root, "operonsi"), "--json", *args], cwd=root.parent, env=env,
                             input=stdin, timeout=35, encoding="utf-8", capture_output=True)
    if process.returncode:
        pytest.fail(f"{args[:2]} exited with code {process.returncode}", pytrace=False)
    return json.loads(process.stdout)


def _supply_runtime(root, folder):
    from operonsi.operator_runtime_asset import SHA256, SIZE
    from runtime_assets import runtime_path

    request = folder / (root.name + "-runtime.json")
    with request.open("x", encoding="utf-8") as stream:
        json.dump({"file": str(runtime_path())}, stream)
    receipt = _cli(root, "asset", "add", "--file", request)["receipt"]["detail"]
    assert receipt["sha256"] == SHA256 and receipt["size"] == SIZE


def _run_table_graph(root, group, value, csv, *, request=None):
    graph = _cli(root, "analysis", "discover")["example"]["graph"]
    reader, = (node for node in graph["nodes"] if node["operator"]["operator_id"] == "table.group")
    reader["params"] = dict(group=group, value=value)
    saved = _cli(root, "analysis", "save", "--graph-stdin", stdin=json.dumps(graph))
    built = _cli(root, "analysis", "build", "--revision", saved["revision"], "--csv-stdin", stdin=csv)
    args = ("--request-id", request) if request else ()
    return _cli(root, "analysis", "run", "--capsule", built["capsule_id"], *args)


def test_local_table_maintenance_and_frozen_replay(installed, wheels, tmp_path):
    root, data = installed
    app, library, _ = wheels
    other = tmp_path / "other"
    other.mkdir()
    (other / "sitecustomize.py").write_text("raise SystemExit(8)", encoding="utf-8")
    before = _snapshot(other)
    wheel = shutil.copyfile(library, tmp_path / "独立 表库.whl")
    password = "TestOnly-8675309"
    install_server.create_admin(root, "alice", password)
    assert _cli(root, "login", "--user", "alice", "--password-stdin", stdin=password + "\n")["logged_in"]
    assert _cli(root, "analysis", "discover")["operators"] == []
    release = root / "releases/1"
    tables = release / "library/tables"
    snapshot = _snapshot(data)
    _tables(root, "install", app, success=False)
    _tables(root, "install", wheel.name, "--target", str(other), success=False)
    assert not tables.exists()
    assert "Installed" in _tables(root, "install", wheel.name)
    assert _snapshot(data) == snapshot and _snapshot(other) == before
    assert "already exists" in _tables(root, "install", wheel, success=False)
    assert len(_cli(root, "analysis", "discover")["operators"]) == 4
    _supply_runtime(root, tmp_path)
    original = _run_table_graph(root, "门店", "收入", "门店,收入\n甲,3\n甲,7\n")
    assert original["result"].keys() == {"chart", "report"}
    assert original["steps"][0]["outputs"] == {"groups": [{"group": "甲", "count": 2, "sum": 10, "mean": 5}]}
    assert original["steps"][0]["port_sha256"].keys() == {"form", "groups"}
    plan, = (data / "analysis").glob("*/capsules/*/plan.json")
    frozen = plan.read_bytes()
    state = _snapshot(data)
    group = tables / "table.group/operator.py"
    trusted = portable_tables._verified(wheel)
    group.write_bytes(b"damaged")
    (tables / "chart.bar/operator.json").unlink()
    (tables / "report.summary/operator.md").unlink()
    (tables / "table.m49_region/asset-plan.json").write_bytes(b"{}")
    (tables / "table.group/validation.json").unlink()
    damaged = _snapshot(tables)
    _tables(root, "repair", app, success=False)
    _tables(root, "remove", success=False)
    assert _snapshot(tables) == damaged
    assert "Repaired" in _tables(root, "repair", wheel.name)
    assert {p.relative_to(tables).as_posix(): p.read_bytes() for p in tables.glob("*/*")} == trusted
    assert "Removed" in _tables(root, "remove")
    assert _snapshot(data) == state and _snapshot(other) == before and not tables.exists()
    assert _cli(root, "analysis", "discover")["operators"] == []
    replay = _cli(root, "analysis", "run", "--capsule", original["capsule_id"])
    assert replay["result"] == original["result"] and replay["result_sha256"] == original["result_sha256"]
    assert replay["steps"] == original["steps"]
    assert replay["file_sha256"] == original["file_sha256"] == {
        k: hashlib.sha256(v.encode()).hexdigest() for k, v in original["result"].items()}
    assert replay["run_id"] != original["run_id"] and plan.read_bytes() == frozen
    assert not tables.exists() and _snapshot(other) == before


def test_installed_graph_and_capsule_exchange(installed, archives, wheels, tmp_path, record_property):
    """Exercise docs/protocol/{graph,capsule,capsule-run}.md via two installed launchers."""
    sender, data = installed
    peer = tmp_path / "接收 端"
    install_server.install(archives[0], peer)
    _tables(peer, "install", wheels[1])
    password = "Transfer-Test-5098"
    for root, user in ((sender, "alice"), (peer, "bob")):
        install_server.create_admin(root, user, password)
        assert _cli(root, "login", "--user", user, "--password-stdin", stdin=password + "\n")["logged_in"]
        _supply_runtime(root, tmp_path)
    _tables(sender, "install", wheels[1])
    original = _run_table_graph(sender, "店号", "收入", "店号,收入\n001,3\n1,7\n9007199254740993,11\n")
    assert {row["group"] for row in original["steps"][0]["outputs"]["groups"]} == {"001", "1", "9007199254740993"}
    capsule, revision = original["capsule_id"], original["revision"]
    location = ("--capsule", capsule)
    graph = _cli(sender, "analysis", "show", "--revision", revision)["graph"]
    graph_dir = tmp_path / "图 交换"
    _cli(sender, "analysis", "export-graph", "--graph-stdin", "--output-dir", graph_dir, stdin=json.dumps(graph))
    graph_file, = graph_dir.iterdir()
    assert graph_file.suffix == ".opgraph"
    assert json.loads(graph_file.read_bytes()) == {**graph, "inputs": {"csv": {"type": "text"}}}
    draft = _cli(peer, "analysis", "import-graph", "--graph-file", graph_file)
    assert draft["inputs"] == {} and draft["graph"]["inputs"]["csv"]["file"] != graph["inputs"]["csv"]["file"]

    _tables(peer, "remove")
    exchange = tmp_path / "胶囊 交换"
    _cli(sender, "analysis", "export-capsule", *location, "--run", original["run_id"], "--output-dir", exchange)
    package, reference = exchange / "capsule.opcapsule", exchange / "record.json"
    assert set(exchange.iterdir()) == {package, reference}
    raw, log = package.read_bytes(), reference.read_bytes()
    plan, = (data / "analysis").glob(f"*/capsules/{capsule}/plan.json")
    frozen = plan.read_bytes()
    with zipfile.ZipFile(package) as archive:
        assert archive.namelist() == ["plan.json"] and archive.read("plan.json") == frozen
    assert json.loads(log)["record"]["run_id"] == original["run_id"]
    assert not _cli(peer, "analysis", "discover")["operators"]
    source = ("--capsule-file", package)
    preview = _cli(peer, "analysis", "inspect-capsule", *source)
    assert preview["capsule_id"] == capsule and preview["revision"] == revision
    assert _cli(peer, "analysis", "list") == {"graphs": [], "capsules": []}
    saved = _cli(peer, "analysis", "import-capsule", *source, "--capsule", preview["capsule_id"])
    assert saved == {"capsule_id": capsule, "revision": revision}
    assert _cli(peer, "analysis", "list") == {"graphs": [], "capsules": [{**saved, "runs": []}]}
    replay = _cli(peer, "analysis", "run", *location)
    assert replay["run_id"] != original["run_id"] and replay["result"] == original["result"]
    report = _cli(peer, "analysis", "compare", *location, "--run", replay["run_id"],
                  "--reference-stdin", stdin=log.decode("utf-8"))
    assert report["match"] and not report["port_differences"]
    assert report["reused_steps"] == report["reference_reused_steps"] == 0
    returned = tmp_path / "再次 导出"
    _cli(peer, "analysis", "export-capsule", *location, "--output-dir", returned)
    copy, = returned.iterdir()
    assert copy.name == package.name and copy.read_bytes() == package.read_bytes() == raw
    assert plan.read_bytes() == frozen and reference.read_bytes() == log
    record_property("installed_exchange", json.dumps({
        "acceptance": False, "comparison": report, "plan_sha256": hashlib.sha256(frozen).hexdigest(),
        "files": {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in (graph_file, package, reference)},
        "result_files": replay["file_sha256"], "receiver_operators": 0,
    }))


def test_legacy_wheel_is_rejected_and_matching_release_preserves_frozen_group(installed, wheels, tmp_path, record_property):
    root, data = installed
    _, current, stage = wheels
    source = shutil.copytree(stage / "library/tables", tmp_path / "old",
                             ignore=shutil.ignore_patterns("table.group", "setup.py", "asset-plan.json", "validation.json",
                                                           "*.egg-info", "build", "dist", "__pycache__"))
    shutil.copytree(Path(__file__).parent / "fixtures/table_group_1_0_0", source / "table.group")
    project = source / "pyproject.toml"
    project.write_bytes(project.read_bytes().replace(b'version = "1.4.2"', b'version = "1.0.0"'))
    subprocess.run([sys.executable, "-B", "-m", "build", "--no-isolation", "--wheel"], cwd=source,
                   env={**os.environ, "PIP_NO_INDEX": "1"}, stdout=subprocess.DEVNULL, timeout=90, check=True)
    previous = source / "dist/operonsi_table_library-1.0.0-py3-none-any.whl"
    assert previous.is_file() and current.name == "operonsi_table_library-1.4.2-py3-none-any.whl"
    password = "Replay-Test-4198"
    install_server.create_admin(root, "alice", password)
    assert _cli(root, "login", "--user", "alice", "--password-stdin", stdin=password + "\n")["logged_in"]
    csv = "group,value\nF,9007199254740993\nF,-9007199254740992\n"

    def execute(request):
        return _run_table_graph(root, "group", "value", csv, request=request)

    _tables(root, "install", previous, success=False)
    assert not (root / "releases/1/library/tables").exists()
    _tables(root, "install", current)
    _supply_runtime(root, tmp_path)
    first = execute("original")
    capsule = first["capsule_id"]
    directory, = (data / "analysis").glob(f"*/capsules/{capsule}")
    path = directory / "plan.json"
    frozen = {p: p.read_bytes() for p in (path, directory / "runs" / (first["run_id"] + ".json"))}
    assert "already exists" in _tables(root, "install", current, success=False)
    _tables(root, "repair", previous, success=False)
    _tables(root, "repair", current)
    fresh = execute("repaired")
    assert execute("original") == first
    for run in (first, fresh):
        assert [s["operator"] for s in run["steps"]] == [
            {"library_id": "tables", "library_version": "1.4.2", "operator_id": name}
            for name in ("table.group", "chart.bar", "report.summary")]
        assert run["result"].keys() == {"chart", "report"}
        assert run["steps"][0]["outputs"] == {"groups": [dict(group="F", count=2, sum=1.0, mean=0.5)]}
        assert run["steps"][0]["port_sha256"].keys() == {"form", "groups"}
        assert '"F"：有效值 2 个，合计 1，均值 0.5' in run["result"]["report"]
    assert first["revision"] == fresh["revision"] and fresh["capsule_id"] == capsule
    assert first["run_id"] != fresh["run_id"]
    _tables(root, "remove")
    replay = _cli(root, "analysis", "run", "--capsule", capsule)
    assert replay["steps"] == first["steps"] and replay["result"] == first["result"]
    assert replay["file_sha256"] == first["file_sha256"] == fresh["file_sha256"] == {
        k: hashlib.sha256(v.encode()).hexdigest() for k, v in first["result"].items()}
    assert replay["run_id"] not in (first["run_id"], fresh["run_id"])
    assert all(p.read_bytes() == content for p, content in frozen.items())
    plan = json.loads(frozen[path])
    assert plan["capsule_id"] == capsule
    actual, = [text for name, text in plan["files"].items() if name.startswith("inputs/")]
    assert actual == csv.replace("\n", os.linesep)
    record_property("wheel_repair", json.dumps(dict(
        submitted_csv=csv, actual_csv=actual, plan_sha256=hashlib.sha256(frozen[path]).hexdigest(),
        first=first, fresh=fresh, replay=replay, acceptance=False,
        wheels={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (previous, current)})))


def test_only_the_active_build_can_change_after_upgrade_and_rollback(installed, archives, wheels):
    root, data = installed
    _, wheel, _ = wheels
    old = root / "releases/1/library/tables"
    new = root / "releases/2/library/tables"
    _tables(root, "install", wheel)
    original = _snapshot(old)
    install_server.update(archives[1], root)
    assert not new.exists()
    _tables(root, "remove", success=False)
    _tables(root, "repair", wheel)
    assert new.is_dir() and _snapshot(old) == original
    with portable_tables._exclusive(new):
        assert "in progress" in _tables(root, "remove", success=False)
    _tables(root, "remove")
    assert not new.exists() and _snapshot(old) == original
    marker = {"schema": install_server.UPDATE_STATE_SCHEMA, "stage": "switching",
              "target_build": 2, "previous_build": 1, "backup": str(data / "backup/pre-2")}
    (root / "update-state.json").write_text(json.dumps(marker), encoding="utf-8")
    assert "pending update" in _tables(root, "install", wheel, success=False)
    assert not new.exists() and _snapshot(old) == original
    install_server.rollback(root)
    assert install_server.current_build(root) == 1 and _snapshot(old) == original
    _tables(root, "remove")
    assert not old.exists() and not new.exists()


def test_damaged_installation_cannot_redirect_maintenance(installed, wheels):
    root, data = installed
    _, wheel, _ = wheels
    current = root / "current.json"
    original = current.read_bytes()
    code = root / "releases/1"
    for path, wrong in (
        (current, b"{}"),
        (current, original.replace(b'"build": 1', b'"build": true')),
        (current, original.replace(b"{", b'{"build":0,', 1)),
        (code / "operonsi/__build__.py", b"BUILD = 7"),
        (root / "installation.json", b'{"schema":"installation/1","build":1,"product":"operonsi"}'),
    ):
        saved = path.read_bytes()
        path.write_bytes(wrong)
        _tables(root, "repair", wheel, success=False)
        path.write_bytes(saved)
        assert not (code / "library").exists()

    def link(alias, target):
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(alias))
        else:
            alias.symlink_to(target, target_is_directory=True)

    elsewhere = root.parent / "moved"
    code.rename(elsewhere)
    link(code, elsewhere)
    _tables(root, "repair", wheel, success=False)
    assert not (elsewhere / "library").exists()
    if os.name == "nt":
        code.rmdir()
    else:
        code.unlink()
    elsewhere.rename(code)
    link(code / "library", data)
    before = _snapshot(data)
    _tables(root, "install", wheel, success=False)
    assert _snapshot(data) == before


def test_archive_install_from_a_separate_cwd_provides_an_offline_manager(tmp_path, archives, wheels):
    source, _ = archives
    _, wheel, _ = wheels
    folder = tmp_path / "安装 包"
    folder.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERONSI_", "PYTHONPATH", "PYTHONHOME"))}
    env.update(TMP=str(tmp_path), TEMP=str(tmp_path), TMPDIR=str(tmp_path), PYTHONUTF8="1")
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    if os.name == "nt":
        package = build_platform_packages.build_windows(source, folder, 1)
        with zipfile.ZipFile(package) as bundled:
            bundled.extractall(folder)
        shutil.copyfile(archives[1], folder / archives[1].name)
        installer = folder / "install.cmd"
    else:
        package = build_platform_packages.build_linux(source, folder, 1)
        with tarfile.open(package) as bundled:
            bundled.extractall(folder, filter="data")
        installer = folder / "operonsi-1/install.sh"
    root = tmp_path / "离线 安装"
    result = subprocess.run([installer, root], stdin=subprocess.DEVNULL, env=env, cwd=tmp_path,
                            capture_output=True, timeout=90)
    assert result.returncode == 0, result.stderr
    assert not list(tmp_path.glob("operonsi-install-*"))
    assert install_server.current_build(root) == 1
    assert "tables" in _tables(root, "--help").splitlines()[0]
    _tables(root, "install", wheel)
    assert (root / "releases/1/library/tables/table.group/operator.py").is_file()
    _tables(root, "remove")


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_PORTABLE_RUNTIME"),
                    reason="Provide a standalone runtime archive with its published SHA256")
def test_bundled_python_needs_no_external_python_or_site_packages(tmp_path, archives, wheels):
    archive = Path(os.environ["OPERONSI_TEST_PORTABLE_RUNTIME"])
    with archive.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == os.environ["OPERONSI_TEST_PORTABLE_SHA256"]
    source = tmp_path / "runtime"
    with tarfile.open(archive) as bundled:
        bundled.extractall(source, filter="data")
    root = tmp_path / "独立 安装"
    install_server.install(archives[0], root, runtime=source / "python")
    assert b"python" in _launcher(root, "tables").read_bytes()
    assert str(sys.executable).encode() not in _launcher(root, "tables").read_bytes()
    _tables(root, "install", wheels[1])
    _tables(root, "repair", wheels[1])
    _tables(root, "remove")


@pytest.mark.skipif(os.name != "nt", reason="Windows console and command launcher")
@pytest.mark.parametrize("page", [437, 936, 65001])
def test_table_manager_keeps_the_installing_python_across_console_pages(tmp_path, installed, wheels, page):
    root, _ = installed
    wheel = shutil.copyfile(wheels[1], tmp_path / "表库 !数据 & 1.whl")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERONSI_", "PYTHON"))}
    system = Path(os.environ["SystemRoot"]) / "System32"
    env.update(PATH=str(system), PYTHONHOME=str(tmp_path / "no-python"), PYTHONPATH=str(tmp_path))
    launcher = _launcher(root, "tables")
    # The test owns this hidden console, so switching its page cannot affect the user's terminal.
    script = tmp_path / "invoke.cmd"
    script.write_bytes((
        "@echo off\r\n"
        "setlocal DisableDelayedExpansion\r\n"
        f"chcp {page}>nul || exit /b 101\r\n"
        "chcp\r\n"
        'call "%~1" install "%~2"\r\n'
        'set "exitcode=%errorlevel%"\r\n'
        "chcp\r\n"
        "exit /b %exitcode%\r\n"
    ).encode("ascii"))
    result = subprocess.run([script, launcher, wheel], cwd=tmp_path, env=env,
                            capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    assert result.returncode == 0, (result.returncode, result.stderr[:140])
    lines = result.stdout.splitlines()
    assert lines[0] == lines[-1] and str(page).encode() in lines[0]
    assert (root / "releases/1/library/tables/table.group/operator.py").is_file()
    _tables(root, "remove")
