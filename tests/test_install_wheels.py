"""Wheel installation and replay for docs/protocol/operator-library.md."""

import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import tomllib
import zipfile

import httpx
import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_default_requirements_match_the_installed_gateway():
    from operon.mcp_compat import SDK_RANGE_TEXT

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    lines = (ROOT / "requirements-studio.txt").read_text(encoding="utf-8").splitlines()
    assert {line.strip() for line in lines if line.strip() and not line.startswith("#")} == set(project["dependencies"])
    assert SDK_RANGE_TEXT in project["dependencies"]


@pytest.fixture(scope="module")
def wheels(tmp_path_factory):
    pytest.importorskip("build", reason="Install the dev extra to build wheels")
    stage = tmp_path_factory.mktemp("wheel-source")
    dist = stage / "dist"
    for name in ("pyproject.toml", "README.md", "LICENSE", "NOTICE"):
        shutil.copy2(ROOT / name, stage / name)
    for name in ("operon", "operon_sdk", "operon_library_builder", "src", "library/tables"):
        shutil.copytree(ROOT / name, stage / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "build", "*.egg-info"))
    for source in (stage, stage / "library/tables"):
        subprocess.run([sys.executable, "-m", "build", "--no-isolation", "--wheel", "--outdir", dist],
                       cwd=source, timeout=120, check=True, stdout=subprocess.DEVNULL)
    app, = dist.glob("operon_studio-*.whl")
    library, = dist.glob("operon_table_library-*.whl")
    return app, library, stage


def test_wheel_resources_are_complete_and_separate(wheels):
    app, library, stage = wheels
    with zipfile.ZipFile(app) as bundle:
        assert not any(name.startswith(("library/", "operon_builtin_library/")) for name in bundle.namelist())
        resources = ["operon/builtin.json", "operon/capabilities/index.json",
                     "src/web/v0/studio/index.html", "src/web/v0/studio/style.css", "src/web/v0/studio/app.js"]
        resources.extend(p.relative_to(stage).as_posix()
                         for p in (stage / "operon/module_manifests").glob("*/*/*.json"))
        for name in resources:
            assert bundle.read(name) == (stage / name).read_bytes()
    with zipfile.ZipFile(library) as bundle:
        files = {name for name in bundle.namelist() if ".dist-info/" not in name}
        assert files == {f"library/tables/{op}/operator.{ext}"
                         for op in ("table.group", "chart.bar", "report.summary") for ext in ("py", "json")}
        for name in files:
            assert bundle.read(name) == (stage / name).read_bytes()


@pytest.mark.skipif(os.environ.get("OPERON_TEST_CLEAN_INSTALL") != "1",
                    reason="Set OPERON_TEST_CLEAN_INSTALL=1 to install dependencies in a new venv")
def test_clean_install_first_login_live_mcp_and_offline_replay(wheels, tmp_path, record_property):
    from test_analysis_http_mcp import connect

    app, library, stage = wheels
    runtime = tmp_path / "runtime"
    bin_dir = runtime / ("Scripts" if os.name == "nt" else "bin")
    python = bin_dir / ("python.exe" if os.name == "nt" else "python")
    operon = bin_dir / ("operon.exe" if os.name == "nt" else "operon")
    root = tmp_path / "首装 工作空间"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERON_", "PYTHONPATH", "PYTHONHOME"))}
    env.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    started = time.monotonic()
    subprocess.run([sys.executable, "-m", "venv", runtime], cwd=tmp_path, env=env, check=True, timeout=90)

    def pip(*args):
        subprocess.run([python, "-m", "pip", "--quiet", *args], cwd=tmp_path, env=env, check=True, timeout=240)

    pip("install", app)
    pip("check")
    record_property("install_seconds", round(time.monotonic() - started, 2))
    command = [operon, "--root", root]

    def cli(*args, stdin=""):
        process = subprocess.run([*command, "--json", *args], cwd=tmp_path, env=env, input=stdin,
                                 capture_output=True, timeout=30, encoding="utf-8")
        if process.returncode:
            pytest.fail(f"{args[:2]} exited with code {process.returncode}", pytrace=False)
        if args[:2] == ("account", "bootstrap"):
            return next(line.split(": ", 1)[1] for line in process.stderr.splitlines()
                        if line.startswith("one-time password for "))
        return json.loads(process.stdout)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    with subprocess.Popen([*command, "host", "serve", "--port", str(port)], cwd=tmp_path, env=env) as server:
        try:
            with httpx.Client(base_url=origin, trust_env=False, timeout=10) as web:
                deadline = time.monotonic() + 30
                while True:
                    assert server.poll() is None and time.monotonic() < deadline
                    try:
                        assert web.get("/api/bootstrap").json()["bootstrap_required"] is True
                        break
                    except httpx.ConnectError:
                        time.sleep(.1)
                assert "login-form" in web.get("/").raise_for_status().text
                for name in ("app.js", "style.css"):
                    assert web.get("/" + name).content == (stage / "src/web/v0/studio" / name).read_bytes()
                cli("account", "bootstrap-token")
                password = cli("account", "bootstrap", "--user", "alice", "--token-file")
                assert cli("login", "--user", "alice", "--password-stdin", stdin=password + "\n")["logged_in"]
                assert cli("analysis", "discover")["operators"] == []
                login = web.post("/api/auth/login", json={"account": "alice", "password": password})
                web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
                assert web.get("/api/bootstrap").json()["bootstrap_required"] is False
                pip("install", "--no-index", library)
                assert len(cli("analysis", "discover")["operators"]) == 3
                started = time.monotonic()
                issued = cli("mcp-token", "issue", "--account", "alice", "--scope", "@analysis")
                config = issued["mcp_config"]["mcpServers"]["operon"]
                assert config["url"] == origin + "/mcp"
                web.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()

                async def analyze():
                    async with connect(config) as (session, call):
                        names = {tool.name for tool in (await session.list_tools()).tools}
                        assert names == {"analysis__" + verb for verb in "discover group list result export".split()}
                        return await call("group", csv="门店,收入\n西,4\n西,8\n", group="门店", value="收入")

                result = asyncio.run(asyncio.wait_for(analyze(), 45))
                record_property("mcp_seconds", round(time.monotonic() - started, 2))
                assert result["result"]["groups"] == [{"group": "西", "count": 2, "sum": 12, "mean": 6}]
                ids = {"capsule": result["capsule_id"], "run": result["run_id"]}
                response = web.post("/api/execute", json={"command": "analysis.result", "args": ids})
                assert response.json()["result"] == result
                cli("mcp-token", "revoke", issued["key_id"])
                assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401
        finally:
            server.terminate()
            server.wait(timeout=15)

    pip("uninstall", "-y", "operon-table-library")
    assert cli("analysis", "discover")["operators"] == []
    replay = cli("analysis", "run", "--capsule", ids["capsule"])
    assert replay["run_id"] != ids["run"] and replay["result"] == result["result"]
    export = cli("analysis", "export", "--capsule", ids["capsule"], "--run", ids["run"])
    assert set(export["files"]) == {"chart.svg", "report.txt", "groups.json"}
    assert json.loads(export["files"]["groups.json"]["content"]) == replay["result"]["groups"]
