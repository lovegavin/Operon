"""Same-machine Studio and HTTP recovery after an actual gateway process stop."""

import asyncio
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import zipfile

import httpx
import pytest

from scripts import build_portable
from operonsi.libraries import install_library, uninstall_library, library_path
from runtime_assets import install as supply_runtime
from test_codex_restart_live import wait_for_endpoint
from test_install_wheels import check_portable_resources, wheels
from test_studio_analysis_live import studio_chrome, wait_for_downloads


TABLE_BINDINGS = [dict(library_id="tables", library_version="1.4.2", operator_id=op)
                  for op in ("table.group", "chart.bar", "report.summary")]
ROOT = Path(__file__).resolve().parents[1]
DRIVER = Path(__file__).with_name("studio_restart_live.mjs")


def _unpack(tmp_path, artifacts, record):
    app, library, stage = artifacts
    runtime = Path(os.environ["OPERONSI_TEST_PORTABLE_RUNTIME"])
    wheelhouse = os.getenv("OPERONSI_TEST_PORTABLE_WHEELHOUSE")
    bundle = build_portable.build(runtime, os.environ["OPERONSI_TEST_PORTABLE_SHA256"],
                                  app, tmp_path / "dist", Path(wheelhouse) if wheelhouse else None)
    record("archive_sha256", bundle["sha256"])
    install = tmp_path / "解压 目录"
    if os.name == "nt":
        with zipfile.ZipFile(bundle["archive"]) as archive:
            archive.extractall(install)
    else:
        with tarfile.open(bundle["archive"]) as archive:
            archive.extractall(install, filter="data")
    return install / "OperonSI", library, stage


@contextmanager
def _launch_portable_studio(install, command, python, env, phase):
    import psutil
    from operonsi.mcp_service import endpoint_path

    root = install / "workspace"
    windows = os.name == "nt"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        with socket.socket() as mcp, socket.socket() as compute:
            for extra in (mcp, compute):
                extra.bind(("127.0.0.1", 0))
            mcp_port, compute_port = mcp.getsockname()[1], compute.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    phase.mkdir()
    log = phase / "studio.log"
    args = command("studio", "--host", "127.0.0.1", "--port", str(port),
                   "--mcp-port", str(mcp_port), "--compute-port", str(compute_port))
    started = time.monotonic()
    with log.open("xb") as output, subprocess.Popen(args, cwd=install, env=env, stdout=output) as launcher:
        parent = psutil.Process(launcher.pid)
        server = None
        try:
            while True:
                assert launcher.poll() is None and time.monotonic() - started < 30
                lines = log.read_bytes().splitlines()
                if b"TEST_OPEN " + origin.encode() in lines:
                    break
                time.sleep(.05)
            message, = [line for line in lines if line.startswith(b"OPERONSI_READY ")]
            ready = json.loads(message.removeprefix(b"OPERONSI_READY "))
            processes = parent.children(recursive=True) if windows else [parent]
            server, = [proc for proc in processes if proc.pid == ready["pid"]]
            assert python.samefile(server.exe()) and server.pid == ready["pid"]
            assert Path(ready["root"]) == root.resolve() and ready["url"] == origin
            published = json.loads(endpoint_path(root).read_bytes())
            assert published["url"] == ready["mcp"] == f"http://127.0.0.1:{mcp_port}/mcp"
            assert published["pid"] == server.pid and published["listeners"] == ready["listeners"]
            elapsed = round(time.monotonic() - started, 2)
            with httpx.Client(base_url=origin, trust_env=False, timeout=10) as web:
                assert Path(web.get("/ready").raise_for_status().json()["root"]) == root.resolve()
                yield web, dict(pid=server.pid, port=port, seconds=elapsed, opened=origin)
            assert launcher.poll() is None and server.is_running()
        finally:
            children = parent.children(recursive=True) if windows and parent.is_running() else []
            if windows and server is not None and server not in children:
                children.append(server)
            try:
                for child in reversed(children):
                    if child.is_running():
                        child.terminate()
            finally:
                launcher.terminate()
                launcher.wait(timeout=15)
            _, alive = psutil.wait_procs(children, timeout=10)
            assert not alive
    lines = log.read_bytes().splitlines()
    assert [line for line in lines if line.startswith(b"OPERONSI_READY ")] == [message]
    assert [line for line in lines if line.startswith(b"TEST_OPEN ")] == [b"TEST_OPEN " + origin.encode()]
    with pytest.raises(httpx.ConnectError):
        httpx.get(origin + "/ready", trust_env=False, timeout=5)


def _read_and_replay(install, env, web, password, ids, record, exported):
    from test_analysis_http_mcp import connect
    from test_codex_portable_peer_live import _login

    def cli(*args, stdin=""):
        launcher = install / ("operonsi.cmd" if os.name == "nt" else "operonsi")
        reply = subprocess.run([launcher, "--json", *args], cwd=install, env=env,
                               input=stdin, encoding="utf-8", capture_output=True, timeout=30)
        if reply.returncode:
            pytest.fail(f"{args[:2]} exited with {reply.returncode}", pytrace=False)
        return json.loads(reply.stdout)

    signed_in = cli("login", "--user", "admin", "--password-stdin", stdin=password + "\n")
    assert signed_in["logged_in"]
    assert cli("analysis", "discover")["operators"] == []
    _login(web, "admin", password)
    try:
        issued = cli("mcp-token", "issue", "--account", "admin", "--scope", "@results")
        config = issued["mcp_config"]["mcpServers"]["operonsi"]

        async def read():
            async with connect(config) as (session, call):
                tools = sorted(t.name for t in (await session.list_tools()).tools)
                assert tools == ["analysis__export", "analysis__list", "analysis__result"]
                history = await call("list", group="门店", value="实收")
                match, = history["matches"]
                assert (match["capsule_id"], match["run_id"]) == (ids["capsule"], ids["run"])
                assert await call("result", **ids) == record
                assert await call("export", **ids) == exported
                return tools

        try:
            assert config["url"] == web.get("/api/status").raise_for_status().json()["listeners"]["mcp"]["url"]
            web.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()
            tools = asyncio.run(asyncio.wait_for(read(), 40))
        finally:
            cli("mcp-token", "revoke", issued["key_id"])
        denied = web.post("/mcp", headers=config["headers"], json={}).status_code
        assert denied == 401
    finally:
        web.post("/api/auth/logout").raise_for_status()
        del web.headers["Authorization"]

    flags = ("--capsule", ids["capsule"])
    assert cli("analysis", "list")["capsules"] == [
        {"capsule_id": ids["capsule"], "revision": record["revision"], "runs": [ids["run"]]}]
    replay = cli("analysis", "run", *flags)
    assert replay["run_id"] != ids["run"] and replay == dict(record, run_id=replay["run_id"])
    assert "resume_from" not in replay and "reused_steps" not in replay
    assert cli("analysis", "result", *flags, "--run", ids["run"]) == record
    again = cli("analysis", "export", *flags, "--run", replay["run_id"])
    assert again["files"] == exported["files"] and again["result_sha256"] == record["result_sha256"]
    assert cli("analysis", "discover")["operators"] == []
    return replay, tools, denied


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_PORTABLE_RUNTIME"), reason="Standalone runtime required")
@pytest.mark.parametrize("conflict", [False, True], ids=["plain", "other-operonsi"])
def test_portable_studio_first_owner_and_reopen(wheels, studio_chrome, tmp_path, record_property, conflict):
    from test_codex_portable_peer_live import _browser, _login

    install, library, _ = _unpack(tmp_path, wheels, record_property)
    root = install / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    windows = os.name == "nt"
    python = install / ("python/python.exe" if windows else "python/bin/python3")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERONSI_", "PYTHON", "VIRTUAL_ENV"))
           and k not in ("DISPLAY", "WAYLAND_DISPLAY", "TERM")}
    env.update(HOME=str(home), USERPROFILE=str(home))
    other = {k: str(home / k) for k in ("OPERONSI_ROOT", "OPERONSI_DATA", "OPERONSI_SECRETS")}
    env.update(other)
    if windows:
        system = Path(os.environ["SystemRoot"]) / "System32"
        env["PATH"] = str(system)
    else:
        (home / "dirname").symlink_to(shutil.which("dirname"))
        env["PATH"] = str(home)
    if conflict:
        # A bare command in the documented shell would select the other installation.
        other_bin = home / "other tools"
        other_bin.mkdir()
        decoy = other_bin / ("operonsi.cmd" if windows else "operonsi")
        marker = other_bin / "invoked"
        decoy.write_text('@echo off\n> "%~dp0invoked" echo used\nexit /b 71\n' if windows else
                         '#!/bin/sh\necho used > "$TEST_OTHER_BIN/invoked"\nexit 71\n', encoding="ascii")
        decoy.chmod(0o700)
        env.update(TEST_OTHER_BIN=str(other_bin), PATH=str(other_bin) + os.pathsep + env["PATH"])
        if windows:
            shell = [system / "WindowsPowerShell/v1.0/powershell.exe", "-NoProfile", "-NonInteractive", "-Command"]
            env["TEST_OTHER_COMMAND"] = str(decoy)
            resolve = [*shell, 'if ((Get-Command operonsi -ErrorAction Stop).Path -ne $env:TEST_OTHER_COMMAND) {exit 1}']
        else:
            resolve = ["/bin/sh", "-c", 'test "$(command -v operonsi)" = "$TEST_OTHER_BIN/operonsi"']
        subprocess.run(resolve, cwd=install, env=env, timeout=15, check=True)
        assert not marker.exists()
    assert all(shutil.which(tool, path=env["PATH"]) is None for tool in ("python", "python3", "pip"))

    check_portable_resources(install, wheels, env, record_property)

    # Check the URL handoff without launching a personal browser. Chrome uses a separate profile below.
    env["BROWSER"] = f'''"{python.as_posix()}" -I -B -c "print('TEST_OPEN',__import__('sys').argv[1],flush=True)" %s'''
    assert os.pathsep not in env["BROWSER"]
    probe = """import os, sys, webbrowser
browser = webbrowser.get()
assert type(browser) is webbrowser.GenericBrowser and os.path.samefile(browser.name, sys.executable)
assert browser.open('http://127.0.0.1/')
"""
    output = subprocess.check_output([python, "-I", "-B", "-c", probe], cwd=install, env=env, timeout=15)
    assert output.splitlines() == [b"TEST_OPEN http://127.0.0.1/"]

    def launcher(name):
        return f".\\{name}.cmd" if windows else "./" + name

    def command(name, *args):
        if windows:
            if conflict:
                # Pass only test-owned words to PowerShell. No paths, user input or credentials.
                assert all(re.fullmatch(r"[a-zA-Z0-9_.-]+", word) for word in (name, *args))
                line = " ".join([launcher(name), *args])
                return [*shell, f"$ErrorActionPreference = 'Stop'; {line}; exit $LASTEXITCODE"]
            return [system / "cmd.exe", "/d", "/c", launcher(name), *args]
        if conflict:
            return ["/bin/sh", "-c", 'exec "$@"', "sh", launcher(name), *args]
        return [launcher(name), *args]

    def api(action, **ids):
        response = web.post("/api/execute", json={"command": "analysis." + action, "args": ids})
        data = response.raise_for_status().json()
        assert data["ok"], data.get("error")
        return data["result"]

    expected_runs = set()

    def snapshot():
        assert {p.stem for p in run.parent.glob("*.json")} == expected_runs
        for run_id in expected_runs:
            assert not (plan.parents[2] / "cache" / run_id).exists()
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (graph, plan, run)}

    starts = []
    for first in (True, False):
        phase = tmp_path / ("首次" if first else "重开")
        with _launch_portable_studio(install, command, python, env, phase) as (web, ready):
            assert web.get("/api/bootstrap").raise_for_status().json()["bootstrap_required"] is first
            with _browser(web, phase, studio_chrome) as studio:
                if first:
                    prefix = launcher("operonsi")
                    commands = studio("first-owner", launcher=prefix)
                    setup = [("account", "bootstrap-token"), ("account", "bootstrap")]
                    assert commands == ["operonsi " + " ".join(args) for args in setup]
                    token = root / "data/root/bootstrap-token"
                    for i, args in enumerate(setup):
                        result = subprocess.run(command("operonsi", *args), cwd=install, env=env,
                                                capture_output=True, timeout=30)
                        if result.returncode:
                            pytest.fail(f"Setup command {i + 1} failed with code {result.returncode}", pytrace=False)
                        assert token.is_file() if i == 0 else not token.exists()
                    lines = result.stdout.decode("ascii").splitlines()
                    if not any(row.startswith("Recovery secret: ") for row in lines):
                        pytest.fail("Missing recovery instructions", pytrace=False)
                    password, = [row.removeprefix("One-time password: ") for row in lines
                                 if row.startswith("One-time password: ")]
                assert web.get("/api/bootstrap").raise_for_status().json()["bootstrap_required"] is False
                if first or not conflict:
                    state = studio("empty", account="admin", password=password)
                    assert state == {"absent": True}
                if conflict and first:
                    shutil.copyfile(library, install / library.name)
                    supply_runtime(root / "data")
                    installed = install_library(root / "data", install / library.name)
                    assert installed["digest"] == hashlib.sha256(library.read_bytes()).hexdigest()
                    assert studio("installed") == {"operators": 4}
                    original = studio("create", account="admin", portable=True)
                    assert original["rows"] == [["北店", "2", "10", "5"], ["南店", "1", "-3", "-3"]]
                    ids = {k: original[k] for k in ("capsule", "run")}
                    _login(web, "admin", password)
                    try:
                        record, exported = api("result", **ids), api("export", **ids)
                    finally:
                        assert web.post("/api/auth/logout").raise_for_status().json() == {"ok": True}
                        del web.headers["Authorization"]
                    assert record["status"] == "succeeded" and record["revision"] == original["revision"]
                    assert (record["capsule_id"], record["run_id"]) == (ids["capsule"], ids["run"])
                    assert len(record["steps"]) == 3 and all(step["status"] == "succeeded" for step in record["steps"])
                    assert [step["operator"] for step in record["steps"]] == TABLE_BINDINGS
                    assert exported["result_sha256"] == record["result_sha256"]
                    plan, = (root / "data/analysis").glob("*/capsules/" + ids["capsule"] + "/plan.json")
                    graph = plan.parents[2] / "graphs" / (record["revision"] + ".json")
                    run = plan.parent / "runs" / (ids["run"] + ".json")
                    assert json.loads(run.read_bytes())["record"] == record
                    expected_runs.add(ids["run"])
                    saved = snapshot()
                    first_chart = studio("portable-chart")
                    white = [255] * 4
                    assert first_chart["size"] == [850, 168]
                    assert first_chart["pixels"] == [white, [23, 120, 118, 255], [180, 73, 40, 255], white]
                    assert first_chart["svg"] == record["result"]["chart"] == exported["files"]["chart.svg"]["content"]
                elif conflict:
                    restored = studio("reopen", account="admin", password=password, portable=True,
                                      revision=original["revision"], **ids)
                    assert restored == original
                    reopened_chart = studio("portable-chart")
                    for key in ("size", "pixels", "svg"):
                        assert reopened_chart[key] == first_chart[key]
                    files = wait_for_downloads(phase)
                    assert set(exported["files"]) == {"chart.svg", "report.txt"}
                    downloads = {}
                    for name, item in exported["files"].items():
                        raw = (files / name).read_bytes()
                        assert raw == item["content"].encode("utf-8")
                        downloads[name] = hashlib.sha256(raw).hexdigest()
                        assert downloads[name] == item["sha256"] == record["file_sha256"][Path(name).stem]
                    assert snapshot() == saved
                    replay, tools, denied = _read_and_replay(install, env, web, password, ids, record, exported)
                    expected_runs.add(replay["run_id"])
                    replay_path = run.with_name(replay["run_id"] + ".json")
                    assert json.loads(replay_path.read_bytes())["record"] == replay
                    assert snapshot() == saved
                    record_property("portable_replay", json.dumps(dict(
                        original=ids, mcp_tools=tools, revoked_status=denied, replay=replay,
                        replay_file_sha256=hashlib.sha256(replay_path.read_bytes()).hexdigest(),
                        frozen_after=saved, cache_absent=True, acceptance=False)))
                    record_property("portable_analysis", json.dumps(dict(
                        **original, frozen=saved, downloads=downloads, result_sha256=record["result_sha256"],
                        steps=record["steps"], table_wheel_sha256=hashlib.sha256(library.read_bytes()).hexdigest(),
                        charts=[first_chart, reopened_chart], library_removed=True, lookup_by_columns=True,
                        cache_absent=True, acceptance=False)))
                assert studio("signout") == {"signedOut": True}
            starts.append(dict(ready, bootstrap_before=first, signed_in="admin", signed_out=True))
        assert not (home / ".operonsi").exists() and not any(Path(path).exists() for path in other.values())
        if conflict:
            if first:
                uninstall_library(root / "data", "tables", "1.4.2")
                assert not library_path(root / "data", "tables", "1.4.2").exists()
                assert not list((install / "python").glob("**/site-packages/library/tables"))
            assert not marker.exists() and snapshot() == saved
    assert starts[0]["pid"] != starts[1]["pid"]
    record_property("portable_owner", json.dumps(dict(studio=launcher("studio"), cli=prefix, commands=commands,
                    shell=(("powershell" if conflict else "cmd") if windows else ("sh" if conflict else "direct")),
                    bare_resolves_to_decoy=conflict, decoy_invoked=False,
                    root="OperonSI/workspace", starts=starts, browser="controlled URL capture and private Chrome",
                    host_python_on_path=False, inherited_paths_used=False, acceptance=False)))


@pytest.mark.parametrize("portable", [
    pytest.param(False, id="source"),
    pytest.param(True, id="portable", marks=pytest.mark.skipif(
        not os.getenv("OPERONSI_TEST_PORTABLE_RUNTIME"), reason="Provide standalone runtime and upstream SHA256")),
])
def test_same_machine_studio_gateway_restart(portable, studio_chrome, tmp_path, request, record_property):
    node = shutil.which("node") or Path.home() / ".local/node/bin/node"
    if not Path(node).is_file() or subprocess.run([node, "-e", 'process.exit(typeof WebSocket === "function" ? 0 : 1)']).returncode:
        pytest.skip("Node.js with WebSocket required for the private Chromium test tab")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERONSI_", "PYTHONPATH", "PYTHONHOME"))}
    # Chrome needs the system profile context on Windows. Its actual browser data
    # is isolated by --user-data-dir, independently of the application's HOME.
    browser_env = {**env, "HOME": str(tmp_path)}
    record_property("platform", sys.platform)
    record_property("same_machine", True)
    if portable:
        install, library, stage = _unpack(tmp_path, request.getfixturevalue("wheels"), record_property)
        cwd = tmp_path
        root = install / "workspace"
        home = tmp_path / "home"
        home.mkdir()
        env.update(HOME=str(home), USERPROFILE=str(home))
        suffix = ".cmd" if os.name == "nt" else ""
        command = [install / ("operonsi" + suffix)]
        assert not (install / ("tables" + suffix)).exists()
        # Launch the packaged interpreter directly so even Windows has one killable gateway PID.
        python = install / ("python/python.exe" if os.name == "nt" else "python/bin/python3")
        gateway = [python, "-I", "-B", "-X", "utf8", "-m", "operonsi.entry", "--root", root]
    else:
        cwd = stage = ROOT
        root = tmp_path / "测试 工作空间"
        gateway = command = [sys.executable, "-B", "-X", "utf8", "-m", "operonsi.entry", "--root", root]

    def cli(*args, stdin=""):
        result = subprocess.run([*command, "--json", *args], cwd=cwd, env=env, input=stdin,
                                capture_output=True, encoding="utf-8", timeout=30)
        if result.returncode:
            pytest.fail(f"{args[:2]} exited with {result.returncode}", pytrace=False)
        if args[:2] == ("account", "bootstrap"):
            return next(line.split(": ", 1)[1] for line in result.stderr.splitlines()
                        if line.startswith("one-time password for "))
        return json.loads(result.stdout)

    cli("account", "bootstrap-token")
    password = cli("account", "bootstrap", "--user", "alice")
    signed_in = cli("login", "--user", "alice", "--password-stdin", stdin=password + "\n")
    assert signed_in["logged_in"]
    assert cli("analysis", "list") == {"graphs": [], "capsules": []}
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    profile = tmp_path / "browser"
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    prefs = profile / "Default" / "Preferences"
    prefs.parent.mkdir(parents=True)
    prefs.write_text(json.dumps({
        "download": {"default_directory": str(downloads), "prompt_for_download": False},
        "profile": {"default_content_setting_values": {"automatic_downloads": 1}},
    }), encoding="utf-8")

    with ExitStack() as stack:
        web = stack.enter_context(httpx.Client(base_url=origin, trust_env=False, timeout=15))

        def start(phase, previous_pid=None):
            started = time.monotonic()
            server = stack.enter_context(subprocess.Popen(
                [*gateway, "host", "serve", "--password-stdin", "--host", "127.0.0.1", "--port", str(port)],
                cwd=cwd, env=env, stdin=subprocess.PIPE))
            server.stdin.write(("alice\n" + password + "\n").encode())
            server.stdin.flush()
            stack.callback(server.terminate)
            wait_for_endpoint(server, root, origin, started + 30, previous_pid)
            while True:
                assert server.poll() is None and time.monotonic() - started < 30
                try:
                    ready = web.get("/ready").raise_for_status().json()
                    break
                except httpx.ConnectError:
                    time.sleep(.1)
            assert ready["ok"] is True and Path(ready["root"]) == root.resolve()
            assert web.get("/app.js").content == (stage / "src/web/v0/studio/app.js").read_bytes()
            record_property(phase + "_pid", server.pid)
            record_property(phase + "_seconds", round(time.monotonic() - started, 2))
            return server

        def api(action, **args):
            reply = web.post("/api/execute", json={"command": "analysis." + action, "args": args})
            data = reply.raise_for_status().json()
            assert data["ok"], data.get("error")
            return data["result"]

        def studio(phase, **values):
            assert browser.poll() is None
            payload = {"phase": phase, "url": origin + "/", "profile": str(profile), **values}
            result = subprocess.run([node, DRIVER], input=json.dumps(payload), cwd=tmp_path,
                                    capture_output=True, encoding="utf-8", timeout=50)
            assert result.returncode == 0, result.stderr
            return json.loads(result.stdout)

        first = start("start")
        account = web.post("/api/auth/login", json={"account": "alice", "password": password})
        web.headers["Authorization"] = "Bearer " + account.raise_for_status().json()["token"]
        browser = stack.enter_context(subprocess.Popen([
            studio_chrome, "--headless", "--no-first-run", "--disable-background-networking",
            "--remote-debugging-port=0", f"--user-data-dir={profile}", origin + "/",
        ], cwd=tmp_path, env=browser_env))
        stack.callback(browser.terminate)
        supply_runtime(root / "data")
        if portable:
            state = studio("empty", password=password)
            assert state == {"absent": True}
            assert not (root / "data/package-uploads").exists()
            assert api("list") == {"graphs": [], "capsules": []}
            installed = install_library(root / "data", library)
            assert studio("installed") == {"operators": 4}
            source = Path(installed["path"]) / "operonsi_library/tables/table_group/operator.py"
            original_source = source.read_bytes()
            source.unlink()
            assert studio("incomplete") == {"incomplete": True}
            source.write_bytes(original_source)
            repaired = install_library(root / "data", library, replace=True)
            assert repaired["digest"] == installed["digest"]
        original = studio("create", password=password, portable=portable)
        assert original["rows"] == [["北店", "2", "10", "5"], ["南店", "1", "-3", "-3"]]
        ids = {"capsule": original["capsule"], "run": original["run"]}
        flags = ("--capsule", ids["capsule"], "--run", ids["run"])
        record = api("result", **ids)
        assert record["revision"] == original["revision"]
        exported = api("export", **ids)
        history = api("list")
        assert history["capsules"] == [{"capsule_id": ids["capsule"], "revision": record["revision"],
                                        "runs": [ids["run"]]}]
        plan, = (root / "data/analysis").glob("*/capsules/" + ids["capsule"] + "/plan.json")
        graph = plan.parents[2] / "graphs" / (record["revision"] + ".json")
        run = plan.parent / "runs" / (ids["run"] + ".json")

        def snapshot():
            return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (graph, plan, run)}

        saved = snapshot()
        assert json.loads(run.read_bytes())["record"] == record
        first.kill()
        first.wait(timeout=15)
        with pytest.raises(httpx.ConnectError):
            httpx.get(origin + "/ready", trust_env=False, timeout=5)
        assert studio("offline", **ids) == {"offline": True}
        assert snapshot() == saved
        assert cli("analysis", "export", *flags) == exported
        if portable:
            # Remove only this unpacked distribution's operator library during the outage.
            uninstall_library(root / "data", "tables", "1.4.2")
            assert cli("analysis", "discover")["operators"] == []

        second = start("restart", first.pid)
        assert second.pid != first.pid
        assert web.get("/api/bootstrap").json()["authenticated"] is True
        assert api("list") == history and api("result", **ids) == record
        assert studio("retry", **ids, portable=portable) == original
        restored = studio("reload", **ids, revision=record["revision"], portable=portable)
        assert restored["rows"] == original["rows"] and restored["run"] == ids["run"]
        assert restored["capsule"] == ids["capsule"]
        files = wait_for_downloads(tmp_path)
        assert api("export", **ids) == exported
        for name, item in exported["files"].items():
            received = (files / name).read_bytes()
            assert received == item["content"].encode("utf-8")
            assert hashlib.sha256(received).hexdigest() == item["sha256"] == record["file_sha256"][Path(name).stem]
        assert api("list") == history
        assert snapshot() == saved

        replay = studio("relogin", **ids, password=password)
        assert replay["capsule"] == ids["capsule"] and replay["run"] != ids["run"]
        assert replay["rows"] == original["rows"]
        new_record = api("result", capsule=ids["capsule"], run=replay["run"])
        assert new_record["result"] == record["result"]
        assert cli("analysis", "result", *flags) == record
        assert set(api("list")["capsules"][0]["runs"]) == {ids["run"], replay["run"]}
        assert snapshot() == saved
        record_property("capsule_id", ids["capsule"])
        record_property("original_run_id", ids["run"])
        record_property("replay_run_id", replay["run"])
        record_property("frozen_sha256", saved["plan.json"])
        for name, item in exported["files"].items():
            record_property(name + "_sha256", item["sha256"])


def _install_workspace_tables(app):
    from test_codex_library_graph_live import _change

    directory = os.environ.get("OPERONSI_TEST_WORKSPACE_LIBRARIES") or os.environ["OPERONSI_TEST_LIBRARY_DIR"]
    library = Path(directory) / "operonsi_table_library-1.4.2-py3-none-any.whl"
    app.login("owner", app.owner)
    try:
        result = _change(app, "install", "--file", str(library))
        assert result["digest"] == hashlib.sha256(library.read_bytes()).hexdigest()
    finally:
        app.call("logout")
    supply_runtime(app.root / "data")


@pytest.mark.skipif(not os.getenv("OPERONSI_TEST_INITIATOR_ARCHIVE"), reason="Standalone archive required")
def test_portable_studio_rebuilds_saved_named_input(tmp_path, record_property, studio_chrome):
    from operonsi.capsules import frozen
    from test_codex_portable_peer_live import Initiator, _browser

    app = Initiator(tmp_path, record_property)
    assert app.proof["mode"] == "portable"
    _install_workspace_tables(app)
    original = "门店,净额\n019,20\n"
    replacement = "\ufeff门店,净额\r\n002,5\r\n142,-2\r\n002,9\r\n"
    source = tmp_path / "新 订单.csv"
    source.write_bytes(replacement.encode())
    app.login("alice", app.analyst)
    try:
        graph = app.call("analysis", "discover")["example"]["graph"]
        graph["inputs"] = {"orders": {"file": "原始订单.csv", "type": "text"}}
        group, = [n for n in graph["nodes"] if n["operator"] == TABLE_BINDINGS[0]]
        group.update(inputs={"csv": "input.orders"}, params={"group": "门店", "value": "净额"})
        saved = app.call("analysis", "save", "--graph-stdin", stdin=json.dumps(graph))
        rev = saved["revision"]
        first = app.call("analysis", "build", "--revision", rev, "--inputs-stdin",
                         stdin=json.dumps({"orders": original}))["capsule_id"]
        prior = app.call("analysis", "run", "--capsule", first)
    finally:
        app.call("logout")

    old_plan, = (app.root / "data/analysis").glob("*/capsules/" + first + "/plan.json")
    base = old_plan.parents[2]
    old_run = old_plan.parent / "runs" / (prior["run_id"] + ".json")
    revision = base / "graphs" / (rev + ".json")

    def snapshot():
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (revision, old_plan, old_run, source)}

    before = snapshot()
    assert frozen.verify(json.loads(old_plan.read_bytes()))[:2] == (saved["graph"], {"orders": original})
    with app.serve() as web, _browser(web, tmp_path, studio_chrome) as studio:
        assert studio("precision-open", password=app.analyst) == {"ready": True}
        seen = studio("named-csv", file=str(source), csv=replacement, revision=rev, capsule=first, run=prior["run_id"])
        chart = studio("portable-chart")
        files = wait_for_downloads(tmp_path)
        assert studio("signout") == {"signedOut": True}

    assert seen["old"] == [["019", "1", "20", "20"]]
    assert seen["rows"] == [["002", "2", "14", "7"], ["142", "1", "-2", "-2"]]
    assert seen["capsule"] != first and seen["run"] != prior["run_id"]
    flags = ("--capsule", seen["capsule"], "--run", seen["run"])
    app.login("alice", app.analyst)
    try:
        history = app.call("analysis", "list")
        assert app.call("analysis", "show", "--revision", rev) == saved
        assert app.call("analysis", "result", "--capsule", first, "--run", prior["run_id"]) == prior
        result = app.call("analysis", "result", *flags)
        exported = app.call("analysis", "export", *flags)
    finally:
        app.call("logout")

    assert len(history["graphs"]) == 1 and len(history["capsules"]) == 2
    assert {c["capsule_id"]: c["runs"] for c in history["capsules"]} == {
        first: [prior["run_id"]], seen["capsule"]: [seen["run"]]}
    assert result["revision"] == prior["revision"] == rev and result["status"] == prior["status"] == "succeeded"
    assert (result["capsule_id"], result["run_id"]) == (seen["capsule"], seen["run"])
    assert result["result_sha256"] == exported["result_sha256"]
    assert all(s["status"] == "succeeded" for s in result["steps"])
    assert [s["operator"] for s in result["steps"]] == TABLE_BINDINGS
    new_plan = base / "capsules" / seen["capsule"] / "plan.json"
    plan = json.loads(new_plan.read_bytes())
    assert plan["capsule_id"] == seen["capsule"]
    assert frozen.verify(plan)[:2] == (saved["graph"], {"orders": replacement})
    assert snapshot() == before and source.read_bytes() == replacement.encode()
    for run in (prior, result):
        assert not (base / "cache" / run["run_id"]).exists()
    white = [255] * 4
    assert chart["size"] == [850, 168]
    assert chart["pixels"] == [white, [23, 120, 118, 255], [180, 73, 40, 255], white]
    assert chart["svg"] == result["result"]["chart"] == exported["files"]["chart.svg"]["content"]
    assert exported["groups_source"] == "grouped.groups"
    groups = result["steps"][0]["outputs"]["groups"]
    assert [(row["group"], row["count"], row["sum"], row["mean"]) for row in groups] == [
        ("002", 2, 14.0, 7.0), ("142", 1, -2.0, -2.0)]
    assert seen["rows"] == [["002", "2", "14", "7"], ["142", "1", "-2", "-2"]]
    assert exported["files"]["report.txt"]["content"] == result["result"]["report"]
    downloads = {}
    assert set(exported["files"]) == {"chart.svg", "report.txt"}
    for name, item in exported["files"].items():
        raw = (files / name).read_bytes()
        assert raw == item["content"].encode()
        downloads[name] = hashlib.sha256(raw).hexdigest()
        assert downloads[name] == item["sha256"] == result["file_sha256"][Path(name).stem]
    record_property("portable_named_input", json.dumps(dict(
        saved=saved, prior=prior, result=result, history=history, displayed=seen, chart=chart, downloads=downloads,
        before=before, after=snapshot(), inputs=[original, replacement],
        new_plan=hashlib.sha256(new_plan.read_bytes()).hexdigest(),
        cache_absent=True, synthetic=True, acceptance=False)))


def test_grouped_chart_precision_and_downloads(tmp_path, record_property, studio_chrome):
    from xml.etree import ElementTree

    from test_codex_portable_peer_live import Initiator, _browser
    from test_table_group_precision import HEADER, MIXED

    node = shutil.which("node") or Path.home() / ".local/node/bin/node"
    if not Path(node).is_file() or subprocess.run([node, "-e", 'process.exit(typeof WebSocket === "function" ? 0 : 1)']).returncode:
        pytest.skip("Node.js with WebSocket required for the private Chromium test tab")
    app = Initiator(tmp_path, record_property)
    if app.proof["mode"] == "portable":
        _install_workspace_tables(app)
    else:
        supply_runtime(app.root / "data")
    example = HEADER + MIXED.replace("D,1e-400\nE,4e-324\nE,0\n", "")
    assert hashlib.sha256(example.encode()).hexdigest() == "d62289e2b94554fc0e6a36bdb4548d958f9a9bf0ee204647e444c1e144c82586"
    labels = HEADER + ("A&B: 0123456789甲,1e-12\nA&B: 0123456789乙,-1e-12\n"
                       "Mean,1.234567890123456\n<em>tiny</em>,1.234567890123456e-8\n"
                       "zero,0\nsmall,2e-6\nextra,1e-13\n")
    ordinary = HEADER + "A,999999999999\nA,999999999999\nB,0\n"
    keys = [(" A", 2**53), ("A", 2**53 + 1), ("A ", -(2**53 + 1)), ("A  B", 2**60 + 1), ("A B", 2**60)]
    exact = HEADER + "".join(f'"{name}",{value}\n' for name, value in keys)
    views = {}
    with app.serve() as web, _browser(web, tmp_path, studio_chrome) as studio:
        ready = studio("precision-open", password=app.analyst)
        assert ready == {"ready": True}
        for name, csv in [("labels", labels), ("ordinary", ordinary), ("exact", exact), ("mixed", example)]:
            path = tmp_path / ("分组 " + name + ".csv")
            path.write_bytes(csv.encode())
            views[name] = studio("precision", file=str(path), csv=csv, sampleBars=name == "mixed")
        files = wait_for_downloads(tmp_path)
        assert studio("signout") == {"signedOut": True}

    seen = views["mixed"]
    flags = ("--capsule", seen["capsule"], "--run", seen["run"])
    app.login("alice", app.analyst)
    try:
        history = app.call("analysis", "list")
        record = app.call("analysis", "result", *flags)
        bundle = app.call("analysis", "export", *flags)
    finally:
        app.call("logout")
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files.iterdir() if p.is_file()}
    record_property("chart_precision", json.dumps(dict(views=views, inputs=[labels, ordinary, exact, example],
                    history=history, record=record, downloads=hashes, synthetic=True, acceptance=False)))
    assert len(history["capsules"]) == 4
    assert {r["capsule_id"]: r["runs"] for r in history["capsules"]} == {v["capsule"]: [v["run"]] for v in views.values()}
    assert record["revision"] == seen["revision"] and record["result_sha256"] == bundle["result_sha256"]
    assert [s["operator"] for s in record["steps"]] == TABLE_BINDINGS
    assert set(hashes) == set(bundle["files"]) == {"chart.svg", "report.txt"}
    for name, item in bundle["files"].items():
        assert hashes[name] == item["sha256"] == record["file_sha256"][Path(name).stem]
        assert (files / name).read_bytes() == item["content"].encode()
    assert (files / "chart.svg").read_bytes() == seen["svg"].encode() == record["result"]["chart"].encode()
    assert (files / "report.txt").read_bytes() == seen["report"].encode()
    assert seen["rows"] == [["A", "1", "1", "1"], ["B", "1", "0.000001", "0.000001"],
                            ["C", "1", "0", "0"], ["F", "2", "1", "0.5"],
                            ["G", "1", "1.0000000000001", "1.0000000000001"]]
    assert 'G: 1</title>' in seen["svg"] and '"G"：有效值 1 个，合计 1，均值 1。' in seen["report"]
    bars = ElementTree.fromstring(seen["svg"]).findall("{*}g")
    assert [bar.find("{*}rect").get("width") for bar in bars] == ["460.000", "0.000", "0.000", "230.000", "460.000"]
    ink, paper = [23, 120, 118, 255], [255] * 4
    for chart in (seen["first"], seen["step"]):
        assert chart["size"] == [850, 288] and chart["pixels"] == [ink, paper, paper, ink, ink]
    assert '"A"：有效值 2 个，合计 1999999999998，均值 999999999999。' in views["ordinary"]["report"]
    precise = views["exact"]
    assert precise["visible"] == precise["rows"] == [[k, "1", str(v), str(v)] for k, v in keys]
    titles = ElementTree.fromstring(precise["svg"]).findall("{*}g/{*}title")
    assert [title.text for title in titles] == [f"{key}: {value}" for key, value in keys]
    for key, value in keys:
        assert f'"{key}"：有效值 1 个，合计 {value}，均值 {value}。' in precise["report"]
    for lang, width, difference, rounding in [("en", "zero width", "differ", "rounded"),
                                               ("zh", "柱宽为零", "不同", "舍入")]:
        note = seen["messages"][lang]["chart"]
        narrow, changed = note.splitlines()
        assert width in narrow and "B = 0.000001" in narrow and "G =" not in narrow
        assert difference in changed and "G = 1.0000000000001" in changed and "B =" not in changed
        assert all(key + " =" not in note for key in "ACF")
        assert views["ordinary"]["messages"][lang]["chart"] == ""
        assert precise["messages"][lang]["chart"] == ""
        assert all(rounding in view["messages"][lang]["report"] for view in views.values())
        other = views["labels"]["messages"][lang]["chart"]
        narrow, changed = other.splitlines()
        assert "A&B: 0123456789甲 = 1e-12" in narrow and "A&B: 0123456789乙 = -1e-12" in narrow
        assert "<em>tiny</em> =" in narrow and "<em>tiny</em> =" in changed and "Mean =" in changed
        assert all(k + " =" not in other for k in ("zero", "small", "extra"))
        assert ("more" if lang == "en" else "更多") in other
