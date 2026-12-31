"""Opt-in Windows setup and installed runtime regression (docs/protocol/capsule-run.md)."""

import ctypes
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
import time
import zipfile
from urllib.parse import urlsplit

import pytest


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows")
LAUNCHER = "OperonSI Studio.exe"
EXTRAS = {LAUNCHER, ".operonsi-studio-install", ".operonsi-studio-executables.sha256", "Uninstall.exe"}
PACKAGES = "python/Lib/site-packages"
LEGACY_BUILD = 2026122614
IRIS_RESULTS = {
    "1.0.2": "3fcc976d48928d99de6131e25307996ffe378f3e466908e34652aa7cc614090f",
    "1.3.0": "5c8e3c482b93e1f5a9759fa49de3d5e7c609eb2a0b4877698d7f94262c82704f",
    "1.4.1": "5c8e3c482b93e1f5a9759fa49de3d5e7c609eb2a0b4877698d7f94262c82704f",
    "1.4.2": "5c8e3c482b93e1f5a9759fa49de3d5e7c609eb2a0b4877698d7f94262c82704f",
    "1.4.0": "5c8e3c482b93e1f5a9759fa49de3d5e7c609eb2a0b4877698d7f94262c82704f",
}


def _registration():
    """Observe only the STUDIO entries, including redirected shell folders."""
    import winreg

    entries = {}
    key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\OperonSI-Studio"
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_READ | view) as handle:
                entries[view] = winreg.QueryInfoKey(handle)  # includes last write time
        except FileNotFoundError:
            pass
    for folder in (0x10, 0x02, 0x0B):  # Desktop, Programs, Start Menu
        path = ctypes.create_unicode_buffer(260)
        assert ctypes.windll.shell32.SHGetFolderPathW(None, folder | 0x4000, None, 0, path) == 0
        link = Path(path.value) / "OperonSI Studio.lnk"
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
        assert all(name.startswith("OperonSI/") for name in bundle.namelist())
        payload = {name.removeprefix("OperonSI/") for name in bundle.namelist()}
        assert len(payload) == len(bundle.infolist()) and payload.isdisjoint(EXTRAS)
        assert installed.keys() == payload | EXTRAS
        for item in bundle.infolist():
            name = item.filename.removeprefix("OperonSI/")
            if installed[name].read_bytes() != bundle.read(item):
                pytest.fail(f"Installed bytes differ from portable ZIP for {name}")
        stamp = bundle.read(f"OperonSI/{PACKAGES}/operonsi/__build__.py")
        build = int(re.fullmatch(rb"BUILD = ([1-9][0-9]*)\n", stamp)[1])
        metadata, = (name for name in payload
                     if re.fullmatch(PACKAGES + r"/operonsi_studio-[^/]+\.dist-info/METADATA", name))
        version = re.search(rb"(?m)^Version: ([^\r\n]+)", bundle.read("OperonSI/" + metadata))[1].decode()
    assert all(installed[name].stat().st_size for name in (LAUNCHER, "Uninstall.exe"))
    from operonsi.removal_windows import setup_files
    assert set(setup_files(root)) == EXTRAS - {".operonsi-studio-install"}
    return payload, {"name": "operonsi", "version": version, "build": build}


def _get(url, route, trust):
    served = urlsplit(url)
    assert served.scheme == "https" and served.hostname and served.port
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=trust)
    connection = http.client.HTTPSConnection(served.hostname, served.port, timeout=5, context=context)
    try:
        connection.request("GET", route)
        response = connection.getresponse()
        assert response.status == 200, route
        return response.read()
    finally:
        connection.close()


def _studio(root, product, options, invoke=None, *, explicit_port=True):
    import psutil

    launcher = root / LAUNCHER
    subprocess.run([launcher, "--check"], check=True, timeout=60, **options)
    with socket.socket() as sock:
        sock.bind(("", 0))
        port = sock.getsockname()[1]
    env = dict(options["env"], OPERONSI_STUDIO_PORT="1" if explicit_port else str(port))
    cli = [root / "python/python.exe", "-I", "-B", "-X", "utf8", "-m", "operonsi.entry",
           "--root", root / "workspace", "account"]
    subprocess.run([*cli, "bootstrap-token"], check=True, timeout=30, **options)
    created = subprocess.run([*cli, "bootstrap", "--user", "service-owner"], check=True, timeout=30,
                             **{**options, "stdout": subprocess.PIPE})
    password, = [line.split(b": ", 1)[1] for line in created.stdout.splitlines()
                 if line.startswith(b"One-time password: ")]
    data = root / "workspace/data"
    trust = data / "OperonSI-Trust.cer"
    args = [launcher, "--serve"]
    if explicit_port:
        args += ["--port", str(port)]
    process = subprocess.Popen(args, **{**options, "env": env, "stdin": subprocess.PIPE})
    children = []
    try:
        with process.stdin:
            process.stdin.write(b"service-owner\n" + password + b"\n")
        parent = psutil.Process(process.pid)
        deadline = time.monotonic() + 90
        while True:
            assert process.poll() is None, f"Studio exited with code {process.returncode}"
            children = parent.children()
            try:
                endpoint = json.loads((data / "mcp-endpoint.json").read_bytes())
                assert set(endpoint["listeners"]) == {"studio"}
                origin = endpoint["listeners"]["studio"]["url"].rstrip("/")
                advertised = urlsplit(origin)
                assert advertised.scheme == "https" and advertised.port == port
                assert advertised.hostname not in (None, "0.0.0.0", "::")
                assert endpoint["url"] == origin + "/mcp"
                der = ssl.PEM_cert_to_DER_cert(trust.read_text("ascii"))
                assert hashlib.sha256(der).hexdigest().upper() == endpoint["trust_sha256"]
                ready = json.loads(_get(origin, "/ready", trust))
                break
            except (FileNotFoundError, ConnectionError, TimeoutError):
                assert time.monotonic() < deadline, "Studio failed to become ready"
                time.sleep(0.15)
        assert ready["ok"] is True and ready["build"] == product["build"] and "root" not in ready
        assert json.loads(_get(origin, "/api/status", trust))["product"] == product
        assert json.loads(_get(origin, "/api/bootstrap", trust))["bootstrap_required"] is False
        for name in ("index.html", "app.js", "style.css"):
            route = "/" if name == "index.html" else "/" + name
            assert _get(origin, route, trust) == (root / PACKAGES / "src/web/v0/studio" / name).read_bytes()
        children = parent.children()
        server, = children
        assert Path(server.exe()) == root / "python/python.exe"
        assert "--open" not in server.cmdline() and "--host" not in server.cmdline()
        assert ("--port" in server.cmdline()) is explicit_port
        assert endpoint["pid"] == server.pid
        if invoke:
            assert invoke(root / "Uninstall.exe", f"_?={root}") != 0
            assert json.loads(_get(origin, "/ready", trust))["ok"] is True
        assert (root / "LICENSE").is_file() and launcher.is_file()
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)
        _, alive = psutil.wait_procs(children, timeout=10)
        for child in alive:
            if child.is_running() and Path(child.exe()) == root / "python/python.exe":
                child.kill()
                child.wait(timeout=10)
        assert not alive, "Terminating the launcher left a child process running"
    with socket.create_server(("", port)) as server:
        assert server.getsockname()[1] == port


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_STUDIO_ZIP"), reason="Requires a Windows Studio ZIP")
@pytest.mark.parametrize("explicit_port", [True, False])
def test_windows_launcher_uses_service_https(tmp_path, explicit_port):
    from scripts.build_studio_setup import compile_launcher

    path = Path(os.environ["OPERONSI_TEST_STUDIO_ZIP"]).resolve(strict=True)
    with zipfile.ZipFile(path) as bundle:
        stamp = bundle.read(f"OperonSI/{PACKAGES}/operonsi/__build__.py")
        build = int(re.fullmatch(rb"BUILD = ([1-9][0-9]*)\n", stamp)[1])
        bundle.extractall(tmp_path)
    version = re.fullmatch(r"operonsi-([0-9.]+)-portable-windows-x86_64.zip", path.name)[1]
    compile_launcher(tmp_path)
    root = tmp_path / "OperonSI"
    (tmp_path / LAUNCHER).rename(root / LAUNCHER)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERONSI_", "PYTHON", "SMTP_"))}
    env["TMP"] = env["TEMP"] = str(tmp_path)
    options = dict(cwd=tmp_path, env=env, creationflags=subprocess.CREATE_NO_WINDOW,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _studio(root, {"name": "operonsi", "version": version, "build": build}, options, explicit_port=explicit_port)


def _studio_wheel(release, build, scratch):
    if build == LEGACY_BUILD:
        version = "1.0.2"
        digest = "555a5e6ba5b668ece07983acc2b48775fa2e817a040a72413df60b5dfc1ba314"
    else:
        from test_iris_table_capsule import PREVIOUS_RELEASE, TABLE_RELEASE
        from operonsi.version import release_stamp
        if build == release_stamp():
            # Use a private fixture for Iris, independently of the Studio downloads.
            from scripts.build_windows_setup import build_table_wheel

            supplied = os.environ.get("OPERONSI_TEST_TABLE_WHEEL")
            wheel = Path(supplied).resolve(strict=True) if supplied else build_table_wheel(scratch)
            assert wheel.name == f"operonsi_table_library-{TABLE_RELEASE}-py3-none-any.whl"
            if supplied or os.getenv("OPERONSI_TEST_STUDIO_TABLE_SHA256"):
                assert _digest(wheel) == os.environ["OPERONSI_TEST_STUDIO_TABLE_SHA256"]
            return wheel, TABLE_RELEASE
        version = "1.4.0" if build >= 2026122802 or build == release_stamp("1.0.1") else PREVIOUS_RELEASE
        digest = os.environ["OPERONSI_TEST_STUDIO_TABLE_SHA256"]
    wheel = release / f"operonsi_table_library-{version}-py3-none-any.whl"
    assert _digest(wheel) == digest
    return wheel, version


def _iris(root, wheel, release, options):
    python = [root / "python/python.exe", "-IB", "-X", "utf8"]
    if release in ("1.4.1", "1.4.2"):
        assert not (root / "tables.py").exists() and not (root / "tables.cmd").exists()
        assert not list(root.rglob("*.whl"))
        probe = """
import json, runpy, sys
from pathlib import Path
from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.libraries import install_library
from operonsi.operator_runtime_asset import FILENAME
workspace, wheel = map(Path, sys.argv[2:4])
assert Path(analysis.__file__).resolve().is_relative_to(workspace.parent / 'python')
assert not analysis.TABLES.exists()
receipt = install_library(workspace / "data", wheel)
installed = Path(receipt["path"]) / "operonsi_library" / "tables"
accounts = Accounts(workspace / "data", workspace / "secrets")
account = accounts.create("iris")["account"]
assert account == accounts.list(only="iris")[0]
proof = {}
runpy.run_path(sys.argv[1])["_verify"](
    workspace, proof, runtime=Path(sys.argv[4]), installed=installed, account=account)
print(json.dumps(dict(steps=len(proof["checks"]), result_sha256=proof["export_sha256"],
    capsule_id=proof["capsule_id"], plan_sha256=proof["plan_sha256"], observations=sum(proof["source"]["counts"]),
    cache_empty=proof["cache_empty"], missing_runtime=proof["missing_runtime"], runtime_sha256=proof["runtime_sha256"])))
"""
        check = Path(__file__).with_name("test_iris_table_capsule.py").resolve()
        result = subprocess.run([*python, "-c", probe, check, root / "workspace", wheel,
                                 os.environ["OPERONSI_TEST_OPERATOR_RUNTIME"]], timeout=180,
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
from operonsi import analysis
workspace = Path(sys.argv[2])
assert Path(analysis.__file__).resolve().is_relative_to(workspace.parent / 'python')
proof = {}
checks = runpy.run_path(sys.argv[1])
runtime = None
if sys.argv[3] == checks['TABLE_RELEASE']:
    from operonsi.operator_runtime_asset import FILENAME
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


@pytest.mark.skipif(
    not os.getenv("OPERONSI_TEST_STUDIO_SETUP") or not os.getenv("OPERONSI_TEST_STUDIO_ZIP"),
    reason="Requires OPERONSI_TEST_STUDIO_SETUP and OPERONSI_TEST_STUDIO_ZIP",
)
def test_studio_setup(tmp_path, record_property):
    tmp_path = tmp_path.resolve()
    setup = Path(os.environ["OPERONSI_TEST_STUDIO_SETUP"]).resolve(strict=True)
    archive = Path(os.environ["OPERONSI_TEST_STUDIO_ZIP"]).resolve(strict=True)
    assert setup.suffix.lower() == ".exe" and archive.suffix.lower() == ".zip"
    build = int(os.getenv("OPERONSI_TEST_STUDIO_BUILD", LEGACY_BUILD))
    wheel, release = _studio_wheel(Path(os.getenv("OPERONSI_TEST_LIBRARY_DIR", archive.parent)), build, tmp_path)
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
    sentinel = occupied / "operonsi.cmd"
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
    marker = root / ".operonsi-studio-install"
    original = marker.read_bytes()
    marker.write_bytes(b"unknown")
    assert invoke(uninstaller, f"_?={root}") != 0
    assert _files(root).keys() == packaged | preserved.keys()
    marker.write_bytes(original)
    # An unattended request cannot schedule removal or delete local files.
    assert invoke(uninstaller, f"_?={root}") == 8
    assert _files(root).keys() == packaged | preserved.keys()
    assert all(_digest(root / name) == digest for name, digest in preserved.items())
    record_property("windows_studio_setup", json.dumps({
        "product": product, "setup_sha256": _digest(setup), "zip_sha256": _digest(archive),
        "portable_files": len(payload), "preserved_files": len(preserved), "iris": iris,
    }))


@pytest.fixture
def trust_guide(tmp_path, monkeypatch):
    from operonsi.lan_identity import ensure_identity
    from scripts.windows_setup.build_trust import build

    for key in ("OPERONSI_ROOT", "OPERONSI_DATA", "OPERONSI_SECRETS", "OPERONSI_DATA_ROOT"):
        monkeypatch.delenv(key, raising=False)
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not compiler.is_file():
        pytest.skip("Windows .NET Framework C# compiler required")
    guide = build(tmp_path / "证书 文件")
    leaf, _, ca = ensure_identity(tmp_path / "test-root", ["127.0.0.1", "192.168.10.20"])
    public = guide.with_name("OperonSI-Trust.cer")
    public.write_bytes(ca.read_bytes())
    return guide, public, leaf


def _test_certificate_absent(public):
    """Look up only the ephemeral test CA in this user's store."""
    import winreg

    der = ssl.PEM_cert_to_DER_cert(public.read_text("ascii"))
    key = hashlib.sha1(der, usedforsecurity=False).hexdigest().upper()
    name = r"Software\Microsoft\SystemCertificates\Root\Certificates" + "\\" + key
    with pytest.raises(FileNotFoundError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, name):
        pass


def test_windows_trust_guide_inspect_only(trust_guide, tmp_path):
    from cryptography import x509

    guide, public, _ = trust_guide
    _test_certificate_absent(public)
    pem = public.read_bytes()
    der = ssl.PEM_cert_to_DER_cert(pem.decode("ascii"))
    authority = x509.load_pem_x509_certificate(pem)
    result = subprocess.run([guide, "--inspect"], cwd=tmp_path, timeout=15, check=True, capture_output=True)
    fields = dict(line.split("=", 1) for line in result.stdout.decode().splitlines())
    assert fields["Subject"] == authority.subject.rfc4514_string()
    assert fields["Issuer"] == authority.issuer.rfc4514_string()
    assert fields["SHA256"] == hashlib.sha256(der).hexdigest().upper()
    assert fields["Store"] == r"CurrentUser\Root"
    assert fields["NotAfter"] > fields["NotBefore"]
    assert b"PRIVATE KEY" not in result.stdout and not result.stderr
    assert public.read_bytes() == pem
    assert {file.name for file in guide.parent.iterdir()} == {public.name, guide.name}
    _test_certificate_absent(public)


def test_windows_trust_guide_rejects_non_ca_and_unattended_inputs(trust_guide, tmp_path):
    guide, public, leaf = trust_guide
    original = public.read_bytes()
    _test_certificate_absent(public)
    for options in (["--yes"], ["--import"], ["--inspect", str(public)]):
        result = subprocess.run([guide, *options], cwd=tmp_path, capture_output=True, timeout=10)
        assert result.returncode == 2 and not result.stdout
    corrupt = bytearray(ssl.PEM_cert_to_DER_cert(original.decode()))
    corrupt[-1] ^= 1
    public.unlink()
    # A same-name file in the caller's working directory cannot stand in for the guide's file.
    (tmp_path / public.name).write_bytes(original)
    for sample in (None, leaf.read_bytes(), b"wrong", original + original, original + b"private material",
                   ssl.DER_cert_to_PEM_cert(bytes(corrupt)).encode("ascii")):
        if sample is not None:
            public.write_bytes(sample)
        result = subprocess.run([guide, "--inspect"], cwd=tmp_path, capture_output=True, timeout=10)
        assert result.returncode == 1 and not result.stdout
    public.write_bytes(original)
    _test_certificate_absent(public)


def test_windows_trust_guide_requires_local_network_constraints(trust_guide, tmp_path, monkeypatch):
    from ipaddress import ip_network
    from operonsi import lan_identity

    guide, public, _ = trust_guide
    monkeypatch.setattr(lan_identity, "_NETWORKS", (*lan_identity._NETWORKS, ip_network("192.0.2.0/24")))
    _, _, other = lan_identity.ensure_identity(tmp_path / "different-authority", ["127.0.0.1"])
    public.write_bytes(other.read_bytes())
    _test_certificate_absent(public)
    result = subprocess.run([guide, "--inspect"], cwd=tmp_path, capture_output=True, timeout=10)
    assert result.returncode == 1 and not result.stdout
    _test_certificate_absent(public)


@pytest.mark.parametrize("cancel", ["close", "escape"])
def test_windows_trust_guide_dialog_never_imports_on_cancel(trust_guide, tmp_path, cancel):
    from ctypes import wintypes

    guide, public, _ = trust_guide
    _test_certificate_absent(public)
    pem = public.read_bytes()
    user = ctypes.WinDLL("user32", use_last_error=True)
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback, wintypes.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    process = subprocess.Popen([guide], cwd=tmp_path, startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
    own_windows = []

    @callback
    def locate(hwnd, _):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == process.pid:
            title = ctypes.create_unicode_buffer(128)
            user.GetWindowTextW(hwnd, title, len(title))
            if title.value == "OperonSI · HTTPS":
                own_windows.append(hwnd)
        return True

    try:
        deadline = time.monotonic() + 15
        while not own_windows:
            assert process.poll() is None and time.monotonic() < deadline, "No trust preview dialog"
            user.EnumWindows(locate, 0)
            time.sleep(0.1)
        # Target only the test program's own window. Never request a positive confirmation.
        message, key = (0x0010, 0) if cancel == "close" else (0x0100, 0x1B)
        assert user.PostMessageW(own_windows[0], message, key, 0)
        assert process.wait(timeout=10) == 8
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
    assert public.read_bytes() == pem
    _test_certificate_absent(public)


def test_windows_launcher_recognizes_only_valid_unclaimed_removal_state(tmp_path):
    from operonsi.tree_registry import root_id
    from scripts.build_studio_setup import compile_launcher

    compile_launcher(tmp_path)
    # Probe the compiled launcher's read-only check without starting a GUI or service.
    probe = tmp_path / "Probe.cs"
    probe.write_text("""
using System;
using System.Reflection;
class Probe {
    static int Main() {
        var type = Assembly.LoadFrom("OperonSI Studio.exe").GetType("OperonSI.StudioLauncher", true);
        var check = type.GetMethod("Claimed", BindingFlags.NonPublic | BindingFlags.Static);
        try { return (bool)check.Invoke(null, null) ? 1 : 0; }
        catch (TargetInvocationException e) {
            if (e.InnerException is System.IO.InvalidDataException) return 2;
            throw;
        }
    }
}
""", encoding="ascii")
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([compiler, "/nologo", "/out:Probe.exe", "Probe.cs"], cwd=tmp_path,
                   capture_output=True, check=True, timeout=30)

    def claimed():
        return subprocess.run([tmp_path / "Probe.exe"], cwd=tmp_path, capture_output=True, timeout=10,
                              creationflags=subprocess.CREATE_NO_WINDOW).returncode

    assert claimed() == 0
    workspace = tmp_path / "workspace"
    secrets = workspace / "secrets"
    secrets.mkdir(parents=True)
    (workspace / "data").mkdir()
    assert claimed() == 0
    root_id(workspace)
    identity = workspace / "data/root_id"
    lock = workspace / "data/root_id.lock"
    assert claimed() == 0
    for path in (identity, lock):
        original = path.read_bytes()
        path.write_bytes(b"other")
        assert claimed() == 2
        path.write_bytes(original)
        alias = tmp_path / ("outside-" + path.name)
        os.link(path, alias)
        assert claimed() == 2
        alias.unlink()
        path.unlink()
        assert claimed() == 2
        path.write_bytes(original)
    (secrets / "unexpected").write_bytes(b"secret")
    assert claimed() == 2
    assert (secrets / "unexpected").read_bytes() == b"secret"
