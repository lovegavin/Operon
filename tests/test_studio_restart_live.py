"""Same-machine Studio and HTTP recovery after an actual gateway process stop."""

from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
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
from test_codex_restart_live import wait_for_endpoint
from test_install_wheels import wheels
from test_studio_analysis_live import studio_chrome, wait_for_downloads


ROOT = Path(__file__).resolve().parents[1]
DRIVER = Path(__file__).with_name("studio_restart_live.mjs")


def _unpack(tmp_path, artifacts, record):
    app, library, stage = artifacts
    runtime = Path(os.environ["OPERON_TEST_PORTABLE_RUNTIME"])
    wheelhouse = os.getenv("OPERON_TEST_PORTABLE_WHEELHOUSE")
    bundle = build_portable.build(runtime, os.environ["OPERON_TEST_PORTABLE_SHA256"],
                                  app, tmp_path / "dist", Path(wheelhouse) if wheelhouse else None)
    record("archive_sha256", bundle["sha256"])
    install = tmp_path / "解压 目录"
    if os.name == "nt":
        with zipfile.ZipFile(bundle["archive"]) as archive:
            archive.extractall(install)
    else:
        with tarfile.open(bundle["archive"]) as archive:
            archive.extractall(install, filter="data")
    return install / "Operon", library, stage


@contextmanager
def _launch_portable_studio(install, command, python, env, phase):
    import psutil
    from operon.mcp_service import endpoint_path

    root = install / "workspace"
    windows = os.name == "nt"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    phase.mkdir()
    log = phase / "studio.log"
    args = [*command, "--host", "127.0.0.1", "--port", str(port)]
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
            message, = [line for line in lines if line.startswith(b"OPERON_READY ")]
            ready = json.loads(message.removeprefix(b"OPERON_READY "))
            server, = parent.children() if windows else [parent]
            assert python.samefile(server.exe()) and server.pid == ready["pid"]
            assert Path(ready["root"]) == root.resolve() and ready["url"] == origin
            published = json.loads(endpoint_path(root).read_bytes())
            assert published["url"] == ready["mcp"] == origin + "/mcp" and published["pid"] == server.pid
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
    assert [line for line in lines if line.startswith(b"OPERON_READY ")] == [message]
    assert [line for line in lines if line.startswith(b"TEST_OPEN ")] == [b"TEST_OPEN " + origin.encode()]
    with pytest.raises(httpx.ConnectError):
        httpx.get(origin + "/ready", trust_env=False, timeout=5)


@pytest.mark.skipif(not os.getenv("OPERON_TEST_PORTABLE_RUNTIME"), reason="Standalone runtime required")
def test_portable_studio_first_owner_and_reopen(wheels, studio_chrome, tmp_path, record_property):
    from test_codex_portable_peer_live import _browser

    install, library, _ = _unpack(tmp_path, wheels, record_property)
    root = install / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    windows = os.name == "nt"
    python = install / ("python/python.exe" if windows else "python/bin/python3")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERON_", "PYTHON", "VIRTUAL_ENV"))
           and k not in ("DISPLAY", "WAYLAND_DISPLAY", "TERM")}
    env.update(HOME=str(home), USERPROFILE=str(home))
    other = {k: str(home / k) for k in ("OPERON_ROOT", "OPERON_DATA", "OPERON_SECRETS")}
    env.update(other)
    if windows:
        env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    else:
        (home / "dirname").symlink_to(shutil.which("dirname"))
        env["PATH"] = str(home)
    assert all(shutil.which(tool, path=env["PATH"]) is None for tool in ("python", "python3", "pip"))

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

    def command(name):
        if windows:
            return [Path(env["PATH"]) / "cmd.exe", "/d", "/c", f".\\{name}.cmd"]
        return ["./" + name]

    starts = []
    for first in (True, False):
        phase = tmp_path / ("首次" if first else "重开")
        with _launch_portable_studio(install, command("studio"), python, env, phase) as (web, ready):
            assert web.get("/api/bootstrap").raise_for_status().json()["bootstrap_required"] is first
            with _browser(web, phase, studio_chrome) as studio:
                if first:
                    prefix = command("operon")[-1]
                    commands = studio("first-owner", launcher=prefix)
                    assert commands == ["operon account bootstrap-token", "operon account bootstrap"]
                    token = root / "data/root/bootstrap-token"
                    for i, line in enumerate(commands):
                        result = subprocess.run([*command("operon"), *line.split()[1:]], cwd=install, env=env,
                                                capture_output=True, encoding="utf-8", timeout=30)
                        if result.returncode:
                            pytest.fail(f"Setup command {i + 1} failed with code {result.returncode}", pytrace=False)
                        assert token.is_file() if i == 0 else not token.exists()
                    if not any(row.startswith("Recovery secret: ") for row in result.stdout.splitlines()):
                        pytest.fail("Missing recovery instructions", pytrace=False)
                    password, = [row.removeprefix("One-time password: ") for row in result.stdout.splitlines()
                                 if row.startswith("One-time password: ")]
                assert web.get("/api/bootstrap").raise_for_status().json()["bootstrap_required"] is False
                state = studio("empty", account="admin", password=password, launcher=command("tables")[-1],
                               wheel=library.name)
                assert state == {"absent": True}
                assert studio("signout") == {"signedOut": True}
            starts.append(dict(ready, bootstrap_before=first, signed_in="admin", signed_out=True))
        assert not (home / ".operon").exists() and not any(Path(path).exists() for path in other.values())
    assert starts[0]["pid"] != starts[1]["pid"]
    record_property("portable_owner", json.dumps(dict(studio=command("studio")[-1], cli=prefix, commands=commands,
                    root="Operon/workspace", starts=starts, browser="controlled URL capture and private Chrome",
                    host_python_on_path=False, inherited_paths_used=False, acceptance=False)))


@pytest.mark.parametrize("portable", [
    pytest.param(False, id="source"),
    pytest.param(True, id="portable", marks=pytest.mark.skipif(
        not os.getenv("OPERON_TEST_PORTABLE_RUNTIME"), reason="Provide standalone runtime and upstream SHA256")),
])
def test_same_machine_studio_gateway_restart(portable, studio_chrome, tmp_path, request, record_property):
    node = shutil.which("node") or Path.home() / ".local/node/bin/node"
    if not Path(node).is_file() or subprocess.run([node, "-e", 'process.exit(typeof WebSocket === "function" ? 0 : 1)']).returncode:
        pytest.skip("Node.js with WebSocket required for the private Chromium test tab")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERON_", "PYTHONPATH", "PYTHONHOME"))}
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
        command = [install / ("operon" + suffix)]
        tables = install / ("tables" + suffix)
        # Launch the packaged interpreter directly so even Windows has one killable gateway PID.
        python = install / ("python/python.exe" if os.name == "nt" else "python/bin/python3")
        gateway = [python, "-I", "-B", "-X", "utf8", "-m", "operon.entry", "--root", root]
    else:
        cwd = stage = ROOT
        root = tmp_path / "测试 工作空间"
        gateway = command = [sys.executable, "-B", "-X", "utf8", "-m", "operon.entry", "--root", root]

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
    assert cli("login", "--user", "alice", "--password-stdin", stdin=password + "\n")["logged_in"]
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
                [*gateway, "host", "serve", "--host", "127.0.0.1", "--port", str(port)], cwd=cwd, env=env))
            stack.callback(server.terminate)
            wait_for_endpoint(server, root, origin + "/mcp", started + 30, previous_pid)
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
        if portable:
            launcher = ".\\tables.cmd" if os.name == "nt" else "./tables"
            assert studio("empty", password=password, launcher=launcher, wheel=library.name) == {"absent": True}
            assert not (root / "data/package-uploads").exists()
            assert api("list") == {"graphs": [], "capsules": []}
            subprocess.run([tables, "install", library], cwd=cwd, env=env, check=True, timeout=30)
            assert studio("installed") == {"operators": 4}
            source, = (install / "python").glob("**/site-packages/library/tables/table.group/operator.py")
            source.unlink()
            assert studio("incomplete", launcher=launcher) == {"incomplete": True}
            subprocess.run([tables, "repair", library], cwd=cwd, env=env, check=True, timeout=30)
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
            subprocess.run([tables, "remove"], cwd=cwd, env=env, check=True, timeout=30)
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
            assert hashlib.sha256(received).hexdigest() == item["sha256"]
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


def test_grouped_chart_precision_and_downloads(tmp_path, record_property, studio_chrome):
    from xml.etree import ElementTree

    from test_codex_portable_peer_live import Initiator, _browser
    from test_codex_sync_recovery_live import _tables
    from test_table_group_precision import HEADER, MIXED

    node = shutil.which("node") or Path.home() / ".local/node/bin/node"
    if not Path(node).is_file() or subprocess.run([node, "-e", 'process.exit(typeof WebSocket === "function" ? 0 : 1)']).returncode:
        pytest.skip("Node.js with WebSocket required for the private Chromium test tab")
    app = Initiator(tmp_path, record_property)
    if app.proof["mode"] == "portable":
        _tables(app, "install")
    example = HEADER + MIXED.replace("D,1e-400\nE,5e-324\nE,0\n", "")
    assert hashlib.sha256(example.encode()).hexdigest() == "d62289e2b94554fc0e6a36bdb4548d958f9a9bf0ee204647e444c1e144c82586"
    labels = HEADER + ("A&B: 0123456789甲,1e-12\nA&B: 0123456789乙,-1e-12\n"
                       "Mean,1.234567890123456\n<em>tiny</em>,1.234567890123456e-8\n"
                       "zero,0\nsmall,2e-6\nextra,1e-13\n")
    ordinary = HEADER + "A,999999999999\nA,999999999999\nB,0\n"
    views = {}
    with app.serve() as web, _browser(web, tmp_path, studio_chrome) as studio:
        assert studio("precision-open", password=app.analyst) == {"ready": True}
        for name, csv in [("labels", labels), ("ordinary", ordinary), ("mixed", example)]:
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
    record_property("chart_precision", json.dumps(dict(views=views, inputs=[labels, ordinary, example],
                    history=history, record=record, downloads=hashes, synthetic=True, acceptance=False)))
    assert len(history["capsules"]) == 3
    assert {r["capsule_id"]: r["runs"] for r in history["capsules"]} == {v["capsule"]: [v["run"]] for v in views.values()}
    assert record["revision"] == seen["revision"] and record["result_sha256"] == bundle["result_sha256"]
    assert [s["operator"]["version"] for s in record["steps"]] == ["1.0.1", "1.0.0", "1.0.0"]
    assert set(hashes) == set(bundle["files"]) == {"groups.json", "chart.svg", "report.txt"}
    for name, item in bundle["files"].items():
        assert hashes[name] == item["sha256"] and (files / name).read_bytes() == item["content"].encode()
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
    assert "2e+12" in views["ordinary"]["report"]
    for lang, width, difference, rounding in [("en", "zero width", "differ", "rounded"),
                                               ("zh", "柱宽为零", "不同", "舍入")]:
        note = seen["messages"][lang]["chart"]
        narrow, changed = note.splitlines()
        assert width in narrow and "B = 0.000001" in narrow and "G =" not in narrow
        assert difference in changed and "G = 1.0000000000001" in changed and "B =" not in changed
        assert all(key + " =" not in note for key in "ACF")
        assert views["ordinary"]["messages"][lang]["chart"] == ""
        assert all(rounding in view["messages"][lang]["report"] for view in views.values())
        other = views["labels"]["messages"][lang]["chart"]
        narrow, changed = other.splitlines()
        assert "A&B: 0123456789甲 = 1e-12" in narrow and "A&B: 0123456789乙 = -1e-12" in narrow
        assert "<em>tiny</em> =" in narrow and "<em>tiny</em> =" in changed and "Mean =" in changed
        assert all(k + " =" not in other for k in ("zero", "small", "extra"))
        assert ("more" if lang == "en" else "更多") in other
