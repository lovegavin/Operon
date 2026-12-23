"""Same-machine Studio and HTTP recovery after an actual gateway process stop."""

from contextlib import ExitStack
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

from operon.mcp_service import endpoint_path
from scripts import build_portable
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

        def start(phase):
            started = time.monotonic()
            server = stack.enter_context(subprocess.Popen(
                [*gateway, "host", "serve", "--host", "127.0.0.1", "--port", str(port)], cwd=cwd, env=env))
            stack.callback(server.terminate)
            while True:
                assert server.poll() is None and time.monotonic() - started < 30
                try:
                    web.get("/ready").raise_for_status()
                    break
                except httpx.ConnectError:
                    time.sleep(.1)
            published = json.loads(endpoint_path(root).read_bytes())
            assert published["pid"] == server.pid and published["url"] == origin + "/mcp"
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

        second = start("restart")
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
