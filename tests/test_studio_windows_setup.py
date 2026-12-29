"""Opt-in Windows setup and installed runtime regression (docs/protocol/capsule-run.md)."""

import ctypes
import errno
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import zipfile

import pytest


pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or not os.getenv("OPERON_TEST_STUDIO_SETUP") or not os.getenv("OPERON_TEST_STUDIO_ZIP"),
    reason="Requires Windows, OPERON_TEST_STUDIO_SETUP and OPERON_TEST_STUDIO_ZIP",
)
LAUNCHER = "Operon Studio.exe"
EXTRAS = {LAUNCHER, ".operon-studio-install", "Uninstall.exe"}
PACKAGES = "python/Lib/site-packages"
LEGACY_BUILD = 2026122614
IRIS_RESULTS = {
    "1.0.2": "3fcc976d48928d99de6131e25307996ffe378f3e466908e34652aa7cc614090f",
    "1.3.0": "5c8e3c482b93e1f5a9759fa49de3d5e7c609eb2a0b4877698d7f94262c82704f",
    "1.4.1": "5c8e3c482b93e1f5a9759fa49de3d5e7c609eb2a0b4877698d7f94262c82704f",
    "1.4.0": "5c8e3c482b93e1f5a9759fa49de3d5e7c609eb2a0b4877698d7f94262c82704f",
}


def _registration():
    """Observe only the STUDIO entries, including redirected shell folders."""
    import winreg

    entries = {}
    key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Operon-Studio"
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_READ | view) as handle:
                entries[view] = winreg.QueryInfoKey(handle)  # includes last write time
        except FileNotFoundError:
            pass
    for folder in (0x10, 0x02, 0x0B):  # Desktop, Programs, Start Menu
        path = ctypes.create_unicode_buffer(260)
        assert ctypes.windll.shell32.SHGetFolderPathW(None, folder | 0x4000, None, 0, path) == 0
        link = Path(path.value) / "Operon Studio.lnk"
        try:
            info = link.lstat()
            entries[folder] = (info.st_ino, info.st_size, info.st_mtime_ns)
        except FileNotFoundError:
            pass
    return entries


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _files(root):
    return {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}


def _check_files(root, archive):
    installed = _files(root)
    with zipfile.ZipFile(archive) as bundle:
        assert all(name.startswith("Operon/") for name in bundle.namelist())
        payload = {name.removeprefix("Operon/") for name in bundle.namelist()}
        assert len(payload) == len(bundle.infolist()) and payload.isdisjoint(EXTRAS)
        assert installed.keys() == payload | EXTRAS
        for item in bundle.infolist():
            name = item.filename.removeprefix("Operon/")
            if installed[name].read_bytes() != bundle.read(item):
                pytest.fail(f"Installed bytes differ from portable ZIP for {name}")
        stamp = bundle.read(f"Operon/{PACKAGES}/operon/__build__.py")
        build = int(re.fullmatch(rb"BUILD = ([1-9][0-9]*)\n", stamp)[1])
        metadata, = (name for name in payload
                     if re.fullmatch(PACKAGES + r"/operon_studio-[^/]+\.dist-info/METADATA", name))
        version = re.search(rb"(?m)^Version: ([^\r\n]+)", bundle.read("Operon/" + metadata))[1].decode()
    assert all(installed[name].stat().st_size for name in (LAUNCHER, "Uninstall.exe"))
    return payload, {"name": "operon", "version": version, "build": build}


def _get(port, route):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", route)
        response = connection.getresponse()
        assert response.status == 200, route
        return response.read()
    finally:
        connection.close()


def _studio(root, product, options, invoke):
    import psutil

    launcher = root / LAUNCHER
    subprocess.run([launcher, "--check"], check=True, timeout=60, **options)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen([launcher, "--serve", "--port", str(port)], **options)
    children = []
    try:
        parent = psutil.Process(process.pid)
        deadline = time.monotonic() + 90
        while True:
            assert process.poll() is None, f"Studio exited with code {process.returncode}"
            children = parent.children()
            try:
                ready = json.loads(_get(port, "/ready"))
                break
            except OSError:
                assert time.monotonic() < deadline, "Studio failed to become ready"
                time.sleep(0.15)
        assert ready["ok"] is True and ready["build"] == product["build"]
        assert Path(ready["root"]).resolve() == root / "workspace"
        assert json.loads(_get(port, "/api/status"))["product"] == product
        assert json.loads(_get(port, "/api/bootstrap"))["bootstrap_required"] is True
        for name in ("index.html", "app.js", "style.css"):
            route = "/" if name == "index.html" else "/" + name
            assert _get(port, route) == (root / PACKAGES / "src/web/v0/studio" / name).read_bytes()
        children = parent.children()
        server, = children
        assert Path(server.exe()) == root / "python/python.exe"
        assert "--open" not in server.cmdline()
        endpoint = json.loads((root / "workspace/data/mcp-endpoint.json").read_bytes())
        assert endpoint["pid"] == server.pid and endpoint["url"] == f"http://127.0.0.1:{port}/mcp"
        assert invoke(root / "Uninstall.exe", f"_?={root}") != 0
        assert json.loads(_get(port, "/ready"))["ok"] is True
        assert (root / "LICENSE").is_file() and launcher.is_file()
    finally:
        process.terminate()
        process.wait(timeout=10)
        _, alive = psutil.wait_procs(children, timeout=10)
        for child in alive:
            if child.is_running() and Path(child.exe()) == root / "python/python.exe":
                child.kill()
                child.wait(timeout=10)
        assert not alive, "Terminating the launcher left a child process running"
    with socket.socket() as sock:
        sock.settimeout(5)
        assert sock.connect_ex(("127.0.0.1", port)) == errno.WSAECONNREFUSED


def _studio_wheel(release, build):
    if build == LEGACY_BUILD:
        version = "1.0.2"
        digest = "555a5e6ba5b668ece07983acc2b48775fa2e817a040a72413df60b5dfc1ba314"
    else:
        from test_iris_table_capsule import PREVIOUS_RELEASE, TABLE_RELEASE
        from operon.version import release_stamp
        version = (TABLE_RELEASE if build == release_stamp() else
                   "1.4.0" if build >= 2026122802 or build == release_stamp("1.0.1") else PREVIOUS_RELEASE)
        digest = os.environ["OPERON_TEST_STUDIO_TABLE_SHA256"]
    wheel = release / f"operon_table_library-{version}-py3-none-any.whl"
    assert _digest(wheel) == digest
    return wheel, version


def _iris(root, wheel, release, options):
    python = [root / "python/python.exe", "-IB", "-X", "utf8"]
    if release == "1.4.1":
        assert not (root / "tables.py").exists() and not (root / "tables.cmd").exists()
        assert not list(root.rglob("*.whl"))
        probe = """
import json, runpy, sys
from pathlib import Path
from operon import analysis
from operon.libraries import install_library
from operon.operator_runtime_asset import FILENAME
workspace, wheel = map(Path, sys.argv[2:4])
assert Path(analysis.__file__).resolve().is_relative_to(workspace.parent / 'python')
assert not analysis.TABLES.exists()
receipt = install_library(workspace / "data", wheel)
installed = Path(receipt["path"]) / "operon_library" / "tables"
proof = {}
runpy.run_path(sys.argv[1])["_verify"](
    workspace, proof, runtime=Path(sys.argv[4]), installed=installed)
print(json.dumps(dict(steps=len(proof["checks"]), result_sha256=proof["export_sha256"],
    capsule_id=proof["capsule_id"], plan_sha256=proof["plan_sha256"], observations=sum(proof["source"]["counts"]),
    cache_empty=proof["cache_empty"], missing_runtime=proof["missing_runtime"], runtime_sha256=proof["runtime_sha256"])))
"""
        check = Path(__file__).with_name("test_iris_table_capsule.py").resolve()
        result = subprocess.run([*python, "-c", probe, check, root / "workspace", wheel,
                                 os.environ["OPERON_TEST_OPERATOR_RUNTIME"]], timeout=180,
                                **{**options, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE})
        assert not result.returncode, result.stderr.decode("utf-8", "replace")
        evidence = json.loads(result.stdout)
        assert evidence["steps"] == 12 and evidence["observations"] == 150
        assert evidence["result_sha256"] == IRIS_RESULTS[release]
        return {"library_version": release, "wheel_sha256": _digest(wheel), **evidence}
    tables = [*python, root / "tables.py"]
    subprocess.run([*tables, "install", wheel], check=True, timeout=60, **options)
    try:
        with zipfile.ZipFile(wheel) as package:
            for name in package.namelist():
                if name.startswith("library/tables/") and not name.endswith("/"):
                    assert (root / PACKAGES / name).read_bytes() == package.read(name)
        # Reuse the independent SQLite, SVG, report and plan checks without adding
        # the source checkout to the installed interpreter's import path.
        probe = """
import json, runpy, sys
from pathlib import Path
from operon import analysis
workspace = Path(sys.argv[2])
assert Path(analysis.__file__).resolve().is_relative_to(workspace.parent / 'python')
proof = {}
checks = runpy.run_path(sys.argv[1])
runtime = None
if sys.argv[3] == checks['TABLE_RELEASE']:
    from operon.operator_runtime_asset import FILENAME
    runtime = Path(sys.argv[4]) / FILENAME
checks['_verify'](workspace, proof, release=sys.argv[3], runtime=runtime)
print(json.dumps({'steps': len(proof['checks']), 'result_sha256': proof['export_sha256'],
                  'capsule_id': proof['capsule_id'], 'plan_sha256': proof['plan_sha256'],
                  'observations': sum(proof['source']['counts']), 'cache_empty': proof['cache_empty'],
                  'missing_runtime': proof.get('missing_runtime'), 'runtime_sha256': proof.get('runtime_sha256')}))
"""
        check = Path(__file__).with_name("test_iris_table_capsule.py").resolve()
        result = subprocess.run([*python, "-c", probe, check, root / "workspace", release, wheel.parent],
                                check=True, timeout=180, **{**options, "stdout": subprocess.PIPE})
        evidence = json.loads(result.stdout)
        assert evidence["steps"] == 12 and evidence["observations"] == 150
        assert evidence["result_sha256"] == IRIS_RESULTS[release]
        return {"library_version": release, "wheel_sha256": _digest(wheel), **evidence}
    finally:
        subprocess.run([*tables, "remove"], check=True, timeout=60, **options)


def test_studio_setup(tmp_path, record_property):
    tmp_path = tmp_path.resolve()
    setup = Path(os.environ["OPERON_TEST_STUDIO_SETUP"]).resolve(strict=True)
    archive = Path(os.environ["OPERON_TEST_STUDIO_ZIP"]).resolve(strict=True)
    assert setup.suffix.lower() == ".exe" and archive.suffix.lower() == ".zip"
    build = int(os.getenv("OPERON_TEST_STUDIO_BUILD", LEGACY_BUILD))
    wheel, release = _studio_wheel(Path(os.getenv("OPERON_TEST_LIBRARY_DIR", archive.parent)), build)
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT")}
    env["PATH"] = str(Path(env["SystemRoot"]) / "System32")
    for key in ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP"):
        (tmp_path / key).mkdir()
        env[key] = str(tmp_path / key)
    env["TMP"] = env["TEMP"]
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    options = dict(cwd=tmp_path, env=env, creationflags=subprocess.CREATE_NO_WINDOW, startupinfo=startup,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    before = _registration()

    def invoke(executable, arguments):
        # NSIS parses /D= and _?= as the entire remaining unquoted command line.
        result = subprocess.run(f'"{executable}" /S {arguments}', timeout=300, shell=False, **options)
        assert _registration() == before
        return result.returncode

    occupied = tmp_path / "已有 文件"
    occupied.mkdir()
    sentinel = occupied / "operon.cmd"
    sentinel.write_bytes(b"preserve")
    assert invoke(setup, f"/NOREG /D={occupied}") != 0
    assert list(occupied.iterdir()) == [sentinel] and sentinel.read_bytes() == b"preserve"

    root = tmp_path / "安装 目录"
    assert not root.exists()
    assert invoke(setup, f"/NOREG /D={root}") == 0
    assert root.resolve(strict=True) == root
    payload, product = _check_files(root, archive)
    assert product["build"] == build
    _studio(root, product, options, invoke)
    assert (root / "workspace/data").is_dir()
    iris = _iris(root, wheel, release, options)

    for name in ("workspace/保留.txt", "外部 文件.txt", "python/Lib/用户.txt"):
        with (root / name).open("xb") as stream:
            stream.write(name.encode())
    packaged = payload | EXTRAS
    preserved = {name: _digest(path) for name, path in _files(root).items() if name not in packaged}
    uninstaller = root / "Uninstall.exe"
    assert uninstaller.resolve(strict=True) == uninstaller
    marker = root / ".operon-studio-install"
    original = marker.read_bytes()
    marker.write_bytes(b"unknown")
    assert invoke(uninstaller, f"_?={root}") != 0
    assert _files(root).keys() == packaged | preserved.keys()
    marker.write_bytes(original)
    assert invoke(uninstaller, f"_?={root}") == 0
    remaining = _files(root)
    remaining.pop("Uninstall.exe", None)
    assert {name: _digest(path) for name, path in remaining.items()} == preserved
    record_property("windows_studio_setup", json.dumps({
        "product": product, "setup_sha256": _digest(setup), "zip_sha256": _digest(archive),
        "portable_files": len(payload), "preserved_files": len(preserved), "iris": iris,
    }))
