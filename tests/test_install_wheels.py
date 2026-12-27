"""Wheel installation and replay for docs/protocol/operator-library.md."""

import asyncio
from email.parser import BytesParser
import hashlib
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


def test_offline_builders_include_studio_build_requirements():
    from scripts.build_runtime import runtime_requirements

    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    backend = config["build-system"]["requires"]
    project = config["project"]
    specs, _ = runtime_requirements(project, {"packages": []}, build_requires=backend)
    assert set(backend) <= set(specs)
    assert set(backend) <= set(project["optional-dependencies"]["dev"])


@pytest.fixture(scope="module")
def wheels(tmp_path_factory):
    pytest.importorskip("build", reason="Install the dev extra to build wheels")
    stage = tmp_path_factory.mktemp("wheel-source")
    dist = stage / "dist"
    for name in ("pyproject.toml", "README.md", "LICENSE", "NOTICE"):
        shutil.copy2(ROOT / name, stage / name)
    for name in ("THIRD_PARTY_NOTICES", "operon", "operon_sdk", "operon_library_builder", "src", "library/tables"):
        shutil.copytree(ROOT / name, stage / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "build", "*.egg-info"))
    for source in (stage, stage / "library/tables"):
        subprocess.run([sys.executable, "-m", "build", "--no-isolation", "--wheel", "--outdir", dist],
                       cwd=source, timeout=120, check=True, stdout=subprocess.DEVNULL)
    app, = dist.glob("operon_studio-*.whl")
    library, = dist.glob("operon_table_library-*.whl")
    return app, library, stage


def test_studio_wheel_preserves_attribution(wheels):
    app, _, _ = wheels
    notices = [path for path in (ROOT / "THIRD_PARTY_NOTICES").rglob("*") if path.is_file()]
    assert notices
    expected = sorted(["LICENSE", "NOTICE", *(path.relative_to(ROOT).as_posix() for path in notices)])
    with zipfile.ZipFile(app) as bundle:
        metadata, = (name for name in bundle.namelist() if name.endswith(".dist-info/METADATA"))
        headers = BytesParser().parsebytes(bundle.read(metadata), headersonly=True)
        assert sorted(headers.get_all("License-File", [])) == expected
        prefix = metadata.removesuffix("METADATA") + "licenses/"
        assert sorted(name.removeprefix(prefix) for name in bundle.namelist() if name.startswith(prefix)) == expected
        for name in expected:
            assert bundle.read(prefix + name) == (ROOT / name).read_bytes()


def _declared_resources(stage):
    data = tomllib.loads((stage / "pyproject.toml").read_text(encoding="utf-8"))
    resources = set()
    for package, patterns in data["tool"]["setuptools"]["package-data"].items():
        folder = stage / package.replace(".", "/")
        for pattern in patterns:
            matches = {p.relative_to(stage).as_posix() for p in folder.glob(pattern) if p.is_file()}
            assert matches, f"Empty package-data pattern for {package}: {pattern}"
            resources.update(matches)
    return resources


def check_portable_resources(install, wheels, env, record):
    app, library, stage = wheels
    python = install / ("python/python.exe" if os.name == "nt" else "python/bin/python3")
    probe = """import json, sys
from pathlib import Path
import operon
from operon import entry
from operon.guidance import TOPICS, guide
site = Path(operon.__file__).resolve().parents[1]
assert site.is_relative_to(Path.cwd() / 'python') and site.name == 'site-packages'
assert Path(entry.__file__).resolve() == site / 'operon/entry.py'
assert all(Path(p).resolve().is_relative_to(Path.cwd()) for p in sys.path)
print(json.dumps({'site': site.relative_to(Path.cwd()).as_posix(),
                  'guides': {t: guide(t)['sha256'] for t in TOPICS}}))
"""
    info = json.loads(subprocess.check_output([python, "-I", "-B", "-X", "utf8", "-c", probe],
                                              cwd=install, env=env, timeout=30))
    site = install / info["site"]
    assert site.resolve().is_relative_to((install / "python").resolve())
    resources = _declared_resources(stage)
    notices = {"LICENSE", "NOTICE"} | {p.relative_to(stage).as_posix()
                                       for p in (stage / "THIRD_PARTY_NOTICES").rglob("*") if p.is_file()}
    with zipfile.ZipFile(app) as bundle:
        metadata, = (n for n in bundle.namelist() if n.endswith(".dist-info/METADATA"))
        licenses = metadata.removesuffix("METADATA") + "licenses/"
        checked = {}
        for name in sorted(resources | notices):
            member = licenses + name if name in notices else name
            original = (stage / name).read_bytes()
            assert (site / member).read_bytes() == bundle.read(member) == original
            if name in notices:
                assert (install / name).read_bytes() == original
            checked[name] = hashlib.sha256(original).hexdigest()
    assert info["guides"] == {
        Path(name).stem: hashlib.sha256((stage / name).read_text(encoding="utf-8").encode()).hexdigest()
        for name in resources if name.startswith("operon/guides/")}
    record("portable_contents", json.dumps(dict(
        **info, sha256=checked, app=hashlib.sha256(app.read_bytes()).hexdigest(),
        library=hashlib.sha256(library.read_bytes()).hexdigest(), acceptance=False)))


def check_table_members(content, source):
    from operon.capsules import documentation

    names = {"table.group", "chart.bar", "report.summary", "table.m49_region"}
    members = {"operator.py", "operator.json", "operator.md", "asset-plan.json", "validation.json"}
    assert set(content) == {f"{name}/{part}" for name in names for part in members}
    operators = {}
    for name in names:
        for part in members - {"operator.md"}:
            assert content[f"{name}/{part}"] == (source / name / part).read_bytes()
        metadata = json.loads(content[f"{name}/operator.json"])
        key = metadata["library_id"], metadata["library_version"], metadata["operator_id"]
        assert key == ("tables", "1.4.0", name)
        assert {"name", "version", "implementation_version"}.isdisjoint(metadata)
        operators[key] = metadata, content[f"{name}/operator.py"].decode("utf-8")
    descriptions = documentation.build({"nodes": []}, operators)
    for key, text in descriptions.items():
        assert content[f"{key[2]}/operator.md"] == text.encode("utf-8")
        assert "| `missing_code` |" in text


def test_wheel_resources_are_complete_and_separate(wheels):
    app, library, stage = wheels
    with zipfile.ZipFile(app) as bundle:
        assert not any(name.startswith(("library/", "operon_builtin_library/")) for name in bundle.namelist())
        assert "operon/capsules/interpreter.py" in bundle.namelist()
        assert "operon/capsules/sources.py" in bundle.namelist()
        retired = {"operon/protocols.py", "operon/capsule/session_run.py", "operon/capsule/provenance.py",
                   "operon/capsule/runner.py", "operon/dispatch.py", "operon/tree_capability.py"}
        assert retired.isdisjoint(bundle.namelist())
        assert not any(name.endswith("legacy_gateway_fixture.py") for name in bundle.namelist())
        remote = bundle.read("operon/remote_ops.py")
        assert b"LocalGatewayTransport" not in remote and b"remote gateway stub run" not in remote
        assert not any(name.startswith("operon/slots/") or name.endswith(".opslot") for name in bundle.namelist())
        resources = ["operon/builtin.json", "operon/capabilities/index.json",
                     "src/web/v0/studio/index.html", "src/web/v0/studio/style.css", "src/web/v0/studio/app.js"]
        resources.extend(p.relative_to(stage).as_posix()
                         for p in (stage / "operon/module_manifests").glob("*/*/*.json"))
        for name in set(resources) | _declared_resources(stage):
            assert bundle.read(name) == (stage / name).read_bytes()
    assert library.name == "operon_table_library-1.4.0-py3-none-any.whl"
    with zipfile.ZipFile(library) as bundle:
        files = {name for name in bundle.namelist() if ".dist-info/" not in name}
        assert all(name.startswith("library/tables/") for name in files)
        check_table_members({name.removeprefix("library/tables/"): bundle.read(name) for name in files},
                            stage / "library/tables")
        assert not list((stage / "library/tables").rglob("*.md"))


@pytest.mark.skipif(os.environ.get("OPERON_TEST_CLEAN_INSTALL") != "1",
                    reason="Set OPERON_TEST_CLEAN_INSTALL=1 to install dependencies in a new venv")
def test_clean_install_first_login_live_mcp_and_offline_replay(wheels, tmp_path, record_property):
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
    check_installed_gateway([operon, "--root", root], env, tmp_path, stage, root, record_property,
                            lambda: pip("install", "--no-index", library),
                            lambda: pip("uninstall", "-y", "operon-table-library"))


def _codex_table_library_cycle(command, env, tmp_path, stage, cli, web, install, remove, record_property):
    """Keep one installed gateway and Codex connection live through every library change."""
    from test_codex_mcp_live import _codex, _payload

    started = time.monotonic()
    base = ["table.group", "chart.bar", "report.summary"]
    region = "table.m49_region"
    exact = {"library_id": "tables", "library_version": "1.4.0", "operator_id": region}
    launcher = Path(command[0])
    portable = {"linux": "linux", "win32": "windows", "darwin": "macos"}[sys.platform] if len(command) == 1 else None
    prefix = launcher.parent / "python" if portable else launcher.parent.parent
    calls, states = [], []

    def call(verb, **args):
        reply = invoke(verb, **args)
        calls.append(verb)
        return reply

    def check(state, operators, *, missing=(), invalid=()):
        expected = {"state": state, "operators": operators, "missing": list(missing),
                    "library_id": "tables", "library_version": "1.4.0",
                    "invalid": list(invalid), "portable": portable}
        catalog = _payload(call("discover"))
        assert [item["operator_id"] for item in catalog["operators"]] == operators
        assert catalog["table_library"] == expected
        filtered = _payload(call("discover", library_version="nonexistent"))
        assert filtered["operators"] == [] and filtered["table_library"] == expected
        assert cli("analysis", "discover") == catalog
        assert cli("library-installer", "list")["table_library"] == expected
        assert web.get("/api/libraries").raise_for_status().json()["result"]["table_library"] == expected
        response = web.post("/api/execute", json={"command": "root.targets", "args": {}})
        for targets in (cli("root", "targets"), response.raise_for_status().json()["result"]):
            local, = [row for row in targets["targets"] if row["local"]]
            assert local["table_library"] == expected
        states.append(state)

    verbs = ["discover", "group", "run", "result"]
    scope = ",".join("analysis." + verb for verb in verbs)
    issued = cli("mcp-token", "issue", "--account", "alice", "--scope", scope)
    config = issued["mcp_config"]["mcpServers"]["operon"]
    try:
        web.post("/api/mcp-service", json={"key_id": issued["key_id"]}).raise_for_status()
        with _codex(config, tmp_path / "表格库 Codex") as (tools, invoke):
            assert set(tools) == {"analysis__" + verb for verb in verbs}
            check("absent", [], missing=base)
            install()
            check("ready", [*base, region])
            catalog = _payload(call("discover", **exact))
            operator, = catalog["operators"]
            assert {key: operator[key] for key in exact} == exact
            assert catalog["example"]["graph"]["nodes"][0]["operator"] == exact

            source, = prefix.glob(f"**/site-packages/library/tables/{region}/operator.py")
            metadata = source.with_suffix(".json")
            for path in (source, metadata):
                assert path.resolve().is_relative_to(tmp_path.resolve())
            original = source.read_bytes()
            moved = tmp_path / "operator.json"
            metadata.rename(moved)
            check("incomplete", base, missing=[region])
            missing = _payload(call("discover", **exact))
            assert missing["operators"] == [] and missing["example"] is None
            moved.rename(metadata)
            source.write_bytes(original + b"\n")
            check("invalid", base, invalid=[region])
            failure = call("discover", **exact)
            assert failure["isError"]
            assert json.loads(failure["content"][0]["text"])["error"]["code"] == "library_invalid"
            grouped = _payload(call("group", csv="分区,金额\n南,4\n南,8\n", group="分区", value="金额"))
            assert grouped["steps"][0]["outputs"]["groups"] == [{"group": "南", "count": 2, "sum": 12, "mean": 6}]

            wheel, = (stage / "dist").glob("operon_table_library-*.whl")
            if portable:
                repair = [launcher.with_name("tables.cmd" if os.name == "nt" else "tables"), "repair", wheel]
            else:
                python = launcher.with_name("python.exe" if os.name == "nt" else "python")
                repair = [python, "-m", "pip", "install", "--no-index", "--force-reinstall", "--no-deps", wheel]
            subprocess.run(repair, cwd=tmp_path, env=env, check=True, timeout=90)
            assert source.read_bytes() == original
            check("ready", [*base, region])
            assert _payload(call("discover", **exact)) == catalog
            remove()
            # pip may retain an empty tables directory after uninstalling all members.
            tables = source.parents[1]
            if portable or not tables.exists():
                check("absent", [], missing=base)
            else:
                assert not list(tables.iterdir())
                check("incomplete", [], missing=base)
            capsule = grouped["capsule_id"]
            replay = _payload(call("run", capsule=capsule))
            assert replay["capsule_id"] == capsule and replay["run_id"] != grouped["run_id"]
            assert replay["result"] == grouped["result"] and replay["result_sha256"] == grouped["result_sha256"]
            for record in (grouped, replay):
                assert _payload(call("result", capsule=capsule, run=record["run_id"])) == record
    finally:
        cli("mcp-token", "revoke", issued["key_id"])
    assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401
    record_property("codex_library_platform", sys.platform)
    record_property("codex_library_states", ",".join(states))
    record_property("codex_library_calls", len(calls))
    record_property("codex_library_replay_sha256", replay["result_sha256"])
    record_property("codex_library_seconds", round(time.monotonic() - started, 2))


def check_installed_gateway(command, env, tmp_path, stage, root, record_property, install, remove, *,
                            reference=ROOT / "assets/tables/m49-regions.csv"):
    from test_analysis_http_mcp import connect
    from runtime_assets import runtime_path
    from operon.operator_runtime_asset import FILENAME, SHA256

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
                signed_in = cli("login", "--user", "alice", "--password-stdin", stdin=password + "\n")
                assert signed_in["logged_in"]
                assert cli("analysis", "discover")["operators"] == []
                login = web.post("/api/auth/login", json={"account": "alice", "password": password})
                web.headers["Authorization"] = "Bearer " + login.raise_for_status().json()["token"]
                assert web.get("/api/bootstrap").json()["bootstrap_required"] is False
                runtime_source = root / "data/workspaces/alice" / FILENAME
                runtime_source.parent.mkdir(exist_ok=True, parents=True)
                with runtime_source.open("xb") as stream:
                    stream.write(runtime_path().read_bytes())
                install()
                example = cli("analysis", "discover")["example"]
                revision = cli("analysis", "save", "--graph", json.dumps(example["graph"]))["revision"]
                cap = cli("analysis", "build", "--revision", revision, "--inputs",
                          json.dumps(example["inputs"]))["capsule_id"]
                needed, = cli("analysis", "assets", "--capsule", cap)["files"]
                assert needed["selector"]["sha256"] == SHA256 and not needed["verified"]
                linked, = cli("analysis", "link", "--capsule", cap, "--sources", json.dumps({SHA256: FILENAME}))["files"]
                assert linked["sha256"] == SHA256 and runtime_source.samefile(root / "data/assets/blobs" / SHA256)
                if os.getenv("OPERON_TEST_CODEX"):
                    remove()
                    _codex_table_library_cycle(command, env, tmp_path, stage, cli, web, install, remove, record_property)
                    install()
                assert len(cli("analysis", "discover")["operators"]) == 4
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
                assert result["steps"][0]["outputs"]["groups"] == [{"group": "西", "count": 2, "sum": 12, "mean": 6}]
                ids = {"capsule": result["capsule_id"], "run": result["run_id"]}
                response = web.post("/api/execute", json={"command": "analysis.result", "args": ids})
                assert response.json()["result"] == result
                if os.getenv("OPERON_TEST_CODEX"):
                    from test_codex_mcp_live import _codex, _payload

                    started = time.monotonic()
                    with _codex(config, tmp_path / "独立 Codex") as (tools, call):
                        assert set(tools) == {"analysis__" + verb for verb in "discover group list result export".split()}
                        assert len(_payload(call("discover"))["operators"]) == 4
                        again = _payload(call("group", csv="门店,收入\n西,4\n西,8\n", group="门店", value="收入"))
                        record_property("codex_to_result_seconds", round(time.monotonic() - started, 2))
                        assert again["capsule_id"] == ids["capsule"] and again["run_id"] != ids["run"]
                        assert again["result"] == result["result"]
                        assert _payload(call("result", **ids)) == result
                        assert _payload(call("export", **ids)) == cli(
                            "analysis", "export", "--capsule", ids["capsule"], "--run", ids["run"])
                    assert cli("analysis", "result", "--capsule", ids["capsule"],
                               "--run", again["run_id"]) == again
                cli("mcp-token", "revoke", issued["key_id"])
                assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401
        finally:
            if os.name == "nt" and server.poll() is None:
                import psutil

                # When launched via .cmd, terminate its gateway subprocess too.
                for child in psutil.Process(server.pid).children(recursive=True):
                    if child.is_running():
                        child.terminate()
            server.terminate()
            server.wait(timeout=15)

    example = cli("analysis", "discover", "--library-id", "tables", "--library-version", "1.4.0",
                  "--operator-id", "table.m49_region")["example"]
    revision = cli("analysis", "save", "--graph", json.dumps(example["graph"]))["revision"]
    capsule = cli("analysis", "build", "--revision", revision, "--inputs",
                  json.dumps(example["inputs"]))["capsule_id"]
    selected = cli("asset", "resolve", "--capsule", capsule, "--save")["receipt"]["detail"]["plan"]
    verification, = cli("asset", "list")["receipt"]["detail"]["verification_refs"]
    assert verification["plan_id"] == selected["plan_id"]
    inspect = ("analysis", "verify-assets", "--plan-id", verification["plan_id"],
               "--content-sha256", verification["content_sha256"])
    runtime, missing = cli("analysis", "assets", "--capsule", capsule)["files"]
    assert runtime["verified"] and runtime["selector"]["sha256"] == SHA256
    assert missing["verified"] is False and missing["mount"] == "m49-regions.csv"
    failed = subprocess.run([*command, "--json", "analysis", "run", "--capsule", capsule],
                            cwd=tmp_path, env=env, capture_output=True, timeout=30)
    assert failed.returncode and b"environment_failed" in failed.stdout + failed.stderr
    remove()
    assert cli("analysis", "discover")["operators"] == []
    source = root / "data/workspaces/alice/地区 素材.csv"
    digest = missing["selector"]["sha256"]
    import hashlib

    assert hashlib.sha256(reference.read_bytes()).hexdigest() == digest
    expected = {"path": source.name, "sha256": digest, "bytes": reference.stat().st_size}
    for created in (True, False):
        with reference.open("rb") as content:
            result_copy = subprocess.run([*command, "--json", "analysis", "stage-file", "--path", source.name,
                                          "--sha256", digest, "--csv-stdin"], stdin=content, cwd=tmp_path, env=env,
                                         capture_output=True, check=True, timeout=30)
        assert json.loads(result_copy.stdout) == {**expected, "created": created}
        assert not cli("analysis", "assets", "--capsule", capsule)["files"][1]["verified"]
        if created:
            initial = source.stat().st_mtime_ns
    assert source.stat().st_mtime_ns == initial
    assert source.read_bytes() == reference.read_bytes() and not reference.samefile(source)
    prior = cli(*inspect)
    assert prior["verified_count"] == 1 and prior["entries"][1]["state"] == "missing"
    previous = reference.stat().st_mtime_ns
    linked = cli("analysis", "link", "--capsule", capsule, "--sources",
                 json.dumps({SHA256: FILENAME, digest: source.name}, ensure_ascii=False))
    assert [item["sha256"] for item in linked["files"]] == [SHA256, digest]
    assert source.samefile(root / "data/assets/blobs" / digest)
    source.unlink()
    assert all(entry["verified"] for entry in cli("analysis", "assets", "--capsule", capsule)["files"])
    installed = cli(*inspect)
    runtime, checked = installed["entries"]
    assert runtime["sha256"] == SHA256 and runtime["state"] == "verified"
    assert installed["verified_count"] == 2 and checked["state"] == "verified"
    assert checked["sha256"] == digest and checked["bytes"] == reference.stat().st_size
    record_property("installed_verification", json.dumps([prior, installed]))
    regions = cli("analysis", "run", "--capsule", capsule)
    assert [row["group"] for row in regions["steps"][0]["outputs"]["groups"]] == ["Africa", "Asia"]
    assert hashlib.sha256(reference.read_bytes()).hexdigest() == digest and reference.stat().st_mtime_ns == previous
    record_property("linked_reference", json.dumps({
        "name": reference.name, "bytes": reference.stat().st_size, "sha256": digest,
        "capsule": capsule, "run": regions["run_id"], "result_sha256": regions["result_sha256"],
        "downloaded": reference.parent == tmp_path / "下载", "independent": True,
        "staged_before_link": expected, "repeat_unchanged": True,
    }))
    replay = cli("analysis", "run", "--capsule", ids["capsule"])
    assert replay["run_id"] != ids["run"] and replay["result"] == result["result"]
    export = cli("analysis", "export", "--capsule", ids["capsule"], "--run", ids["run"])
    assert set(export["files"]) == {"chart.svg", "report.txt"}
    assert export["groups_source"] == "grouped.groups" and replay["steps"][0]["outputs"] == result["steps"][0]["outputs"]
