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
    from operonsi.mcp_compat import SDK_RANGE_TEXT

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
    for name in ("THIRD_PARTY_NOTICES", "operonsi", "operonsi_sdk", "operonsi_library_builder", "src", "library/tables"):
        shutil.copytree(ROOT / name, stage / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "build", "*.egg-info"))
    for source in (stage, stage / "library/tables"):
        subprocess.run([sys.executable, "-m", "build", "--no-isolation", "--wheel", "--outdir", dist],
                       cwd=source, timeout=120, check=True, stdout=subprocess.DEVNULL)
    app, = dist.glob("operonsi_studio-*.whl")
    library, = dist.glob("operonsi_table_library-*.whl")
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
import operonsi
from operonsi import entry
from operonsi.guidance import TOPICS, guide
site = Path(operonsi.__file__).resolve().parents[1]
assert site.is_relative_to(Path.cwd() / 'python') and site.name == 'site-packages'
assert Path(entry.__file__).resolve() == site / 'operonsi/entry.py'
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
        for name in resources if name.startswith("operonsi/guides/")}
    record("portable_contents", json.dumps(dict(
        **info, sha256=checked, app=hashlib.sha256(app.read_bytes()).hexdigest(),
        library=hashlib.sha256(library.read_bytes()).hexdigest(), acceptance=False)))


def check_table_members(content, source):
    from operonsi.capsules import documentation

    names = {"table.group", "chart.bar", "report.summary", "table.m49_region"}
    members = {"operator.py", "operator.json", "operator.md", "asset-plan.json", "validation.json"}
    assert set(content) == {f"{name}/{part}" for name in names for part in members}
    operators = {}
    for name in names:
        for part in members - {"operator.md"}:
            assert content[f"{name}/{part}"] == (source / name / part).read_bytes()
        metadata = json.loads(content[f"{name}/operator.json"])
        key = metadata["library_id"], metadata["library_version"], metadata["operator_id"]
        assert key == ("tables", "1.4.2", name)
        assert {"name", "version", "implementation_version"}.isdisjoint(metadata)
        operators[key] = metadata, content[f"{name}/operator.py"].decode("utf-8")
    descriptions = documentation.build({"nodes": []}, operators)
    for key, text in descriptions.items():
        assert content[f"{key[2]}/operator.md"] == text.encode("utf-8")
        assert "| `missing_code` |" in text


def test_wheel_resources_are_complete_and_separate(wheels):
    app, library, stage = wheels
    with zipfile.ZipFile(app) as bundle:
        assert not any(name.startswith(("library/", "operonsi_builtin_library/")) for name in bundle.namelist())
        assert "operonsi/capsules/interpreter.py" in bundle.namelist()
        assert "operonsi/capsules/sources.py" in bundle.namelist()
        retired = {"operonsi/protocols.py", "operonsi/capsule/session_run.py", "operonsi/capsule/provenance.py",
                   "operonsi/capsule/runner.py", "operonsi/dispatch.py", "operonsi/tree_capability.py"}
        assert retired.isdisjoint(bundle.namelist())
        assert not any(name.endswith("legacy_gateway_fixture.py") for name in bundle.namelist())
        remote = bundle.read("operonsi/remote_ops.py")
        assert b"LocalGatewayTransport" not in remote and b"remote gateway stub run" not in remote
        assert not any(name.startswith("operonsi/slots/") or name.endswith(".opslot") for name in bundle.namelist())
        resources = ["operonsi/builtin.json", "operonsi/capabilities/index.json",
                     "src/web/v0/studio/index.html", "src/web/v0/studio/style.css", "src/web/v0/studio/app.js"]
        resources.extend(p.relative_to(stage).as_posix()
                         for p in (stage / "operonsi/module_manifests").glob("*/*/*.json"))
        for name in set(resources) | _declared_resources(stage):
            assert bundle.read(name) == (stage / name).read_bytes()
    assert library.name == "operonsi_table_library-1.4.2-py3-none-any.whl"
    with zipfile.ZipFile(library) as bundle:
        files = {name for name in bundle.namelist() if ".dist-info/" not in name}
        assert all(name.startswith("library/tables/") for name in files)
        check_table_members({name.removeprefix("library/tables/"): bundle.read(name) for name in files},
                            stage / "library/tables")
        assert not list((stage / "library/tables").rglob("*.md"))


@pytest.mark.skipif(os.environ.get("OPERONSI_TEST_CLEAN_INSTALL") != "1",
                    reason="Set OPERONSI_TEST_CLEAN_INSTALL=1 to install dependencies in a new venv")
def test_clean_install_first_login_live_mcp_and_offline_replay(wheels, tmp_path, record_property):
    app, library, stage = wheels
    runtime = tmp_path / "runtime"
    bin_dir = runtime / ("Scripts" if os.name == "nt" else "bin")
    python = bin_dir / ("python.exe" if os.name == "nt" else "python")
    operonsi = bin_dir / ("operonsi.exe" if os.name == "nt" else "operonsi")
    root = tmp_path / "首装 工作空间"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPERONSI_", "PYTHONPATH", "PYTHONHOME"))}
    env.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    started = time.monotonic()
    subprocess.run([sys.executable, "-m", "venv", runtime], cwd=tmp_path, env=env, check=True, timeout=90)

    def pip(*args):
        subprocess.run([python, "-m", "pip", "--quiet", *args], cwd=tmp_path, env=env, check=True, timeout=240)

    pip("install", app)
    pip("check")
    record_property("install_seconds", round(time.monotonic() - started, 2))
    check_installed_url_gateway([operonsi, "--root", root], env, tmp_path, stage, root, record_property, library)


def check_installed_url_gateway(command, env, tmp_path, stage, root, record_property, library,
                                reference=ROOT / "assets/tables/m49-regions.csv"):
    """Start the installed service locally, then use the same HTTPS endpoint as a remote user."""
    import ssl

    from runtime_assets import install
    from test_analysis_http_mcp import _group_graph, _stage, connect

    def run(argv, stdin=""):
        proc = subprocess.run(argv, cwd=tmp_path, env=env, input=stdin, capture_output=True,
                              timeout=90, encoding="utf-8")
        if proc.returncode:
            pytest.fail(f"Installed command {argv[-1]!r} exited with code {proc.returncode}", pytrace=False)
        return proc.stdout

    run([*command, "account", "bootstrap-token"])
    first = run([*command, "account", "bootstrap", "--user", "alice"])
    password, = (line.split(": ", 1)[1] for line in first.splitlines() if line.startswith("One-time password: "))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"https://127.0.0.1:{port}"
    cert = root / "data" / "OperonSI-Trust.cer"
    service = [*command, "host", "service"]
    auth = ["--user", "alice", "--password-stdin"]
    remote = [command[0], "--url", origin, "--ca-file", cert]
    run([*service, "start", "--host", "127.0.0.1", "--port", str(port), *auth], password + "\n")
    try:
        tls = ssl.create_default_context(cafile=str(cert))
        login = json.loads(run([*remote, *auth, "login"], password + "\n"))
        assert login["account"]["is_owner"]

        def cli(*args):
            return json.loads(run([*remote, "--session-stdin", *args], login["token"] + "\n"))

        with httpx.Client(base_url=origin, trust_env=False, verify=tls, timeout=60) as web:
            assert "login-form" in web.get("/").raise_for_status().text
            for name in ("app.js", "style.css"):
                assert web.get("/" + name).content == (stage / "src/web/v0/studio" / name).read_bytes()
            assert web.get("/api/bootstrap").json()["bootstrap_required"] is False
            assert web.get("/mcp").status_code == 401
            web.headers["Authorization"] = "Bearer " + login["token"]

            def execute(command, **args):
                response = web.post("/api/execute", json={"command": command, "args": args})
                assert response.is_success, (command, response.json().get("error", {}).get("code"))
                return response.json()["result"]

            assert cli("analysis", "discover")["result"]["operators"] == []
            assert not execute("asset.inventory")["plans"]
            directory = "@root/operator-packages/"
            uploaded = cli("upload", "--from", library, "--to", directory)
            file = directory + library.name
            checked = execute("library.review", file=file)
            assert uploaded["sha256"] == checked["sha256"] == hashlib.sha256(library.read_bytes()).hexdigest()
            published = execute("library.apply", file=file, sha256=checked["sha256"])
            assert published["name"] == "tables" and len(published["operators"]) == 4
            assert len(cli("analysis", "discover")["result"]["operators"]) == 4
            plan = execute("asset.generate", library=published["name"], version=published["version"],
                           operators=["table.group", "chart.bar", "report.summary"])
            assert plan["path"].startswith("@root/asset-plans/")
            ref = {k: plan[k] for k in ("plan_id", "content_sha256")}
            assert execute("asset.deploy", **ref)["dry_run"]
            # The clean install runs offline with a separately verified runtime fixture.
            install(root / "data")
            deployed = execute("asset.deploy", **ref, confirm=True)
            assert not deployed["network_downloads"] and deployed["skipped"]
            started = time.monotonic()
            verbs = "discover save build-files run list result export".split()
            issued = execute("mcp-token.issue", name="Clean install", scope=",".join("analysis." + v for v in verbs))
            config = issued["mcp_config"]["mcpServers"]["operonsi"]
            assert config["url"] == origin + "/mcp"
            binding = _stage(web, "门店,收入\n西,4\n西,8\n")

            async def analyze():
                async with connect(config, verify=tls) as (session, call):
                    names = {tool.name for tool in (await session.list_tools()).tools}
                    assert names == {"analysis__" + v.replace("-", "_") for v in verbs}
                    graph = _group_graph(await call("discover"), "门店", "收入")
                    saved = await call("save", graph=graph)
                    built = await call("build_files", revision=saved["revision"], files={"csv": binding})
                    capsule = built["capsule_id"]
                    result = await call("run", capsule=capsule)
                async with connect(config, verify=tls) as (_, call):
                    ids = {"capsule": capsule, "run": result["run_id"]}
                    assert await call("result", **ids) == result
                    export = await call("export", **ids)
                    assert set(export["files"]) == {"chart.svg", "report.txt"}
                    replay = await call("run", capsule=capsule)
                    assert replay["run_id"] != result["run_id"] and replay["result"] == result["result"]
                    assert replay["steps"] == result["steps"]
                    return result

            result = asyncio.run(asyncio.wait_for(analyze(), 100))
            record_property("mcp_seconds", round(time.monotonic() - started, 2))
            assert result["steps"][0]["outputs"]["groups"] == [{"group": "西", "count": 2, "sum": 12, "mean": 6}]
            ids = {"capsule": result["capsule_id"], "run": result["run_id"]}
            assert execute("analysis.result", **ids) == result
            assert cli("analysis", "result", "--args", json.dumps(ids))["result"] == result
            assert execute("mcp-token.revoke", key_id=issued["key_id"])["revoked"]
            assert web.post("/mcp", headers=config["headers"], json={}).status_code == 401
            from operonsi.assets.blob_store import add_asset

            selection = dict(library_id="tables", library_version=published["version"], operator_id="table.m49_region")
            example = execute("analysis.discover", **selection)["example"]
            region_input = _stage(web, example["inputs"]["csv"], "regions.csv")
            region = execute("analysis.save", graph=json.dumps(example["graph"]))
            lookup = execute("analysis.build-files", revision=region["revision"], files={"csv": region_input})
            capsule = lookup["capsule_id"]
            region_plan = execute("asset.generate", library="tables", version=published["version"],
                                  operators=["table.m49_region"])
            ref = {k: region_plan[k] for k in ("plan_id", "content_sha256")}
            preview = execute("asset.deploy", **ref)
            assert preview["dry_run"] and preview["network_downloads"] == 1
            digest = hashlib.sha256(reference.read_bytes()).hexdigest()
            assert add_asset(root / "data", str(reference))["sha256"] == digest
            verified = execute("asset.deploy", **ref, confirm=True)
            assert not verified["network_downloads"] and digest in {r["sha256"] for r in verified["skipped"]}
            groups = execute("analysis.run", capsule=capsule)["steps"][0]["outputs"]["groups"]
            assert [row["group"] for row in groups] == ["Africa", "Asia"]
            assert hashlib.sha256(reference.read_bytes()).hexdigest() == digest
            record_property("m49_verified", digest)
            assert cli("logout")["ok"]
    finally:
        run([*service, "stop", *auth], password + "\n")
