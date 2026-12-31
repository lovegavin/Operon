"""Native Codex and an installed library per docs/protocol/operator-library.md and capsule-run.md."""

import hashlib
import json
import os
from pathlib import Path
import shutil

import httpx
import pytest

from operonsi import analysis
from operonsi.assets.plan import plan_path
from operonsi.capsules import frozen, interpreter
from operonsi.libraries import build_library_wheel
from library_fixtures import legacy_wheel, table_companions
from operonsi.receipts import ReceiptStore
from runtime_assets import install as install_runtime, runtime_path, supply_portable
from scripts.build_operator_runtime import FILENAME, SHA256, SIZE
from test_codex_asset_plan_live import _detail
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import TABLE_RELEASE, Initiator, _login
from test_codex_queue_live import _select
from test_selected_library_assets import _approved
from test_supplied_library_live import _execute, approved_supply


ROOT = Path(__file__).resolve().parents[1]
LIBRARY = "tables"
RELEASE = TABLE_RELEASE
OPERATOR_IDS = ("table.m49_region", "table.group", "chart.bar", "report.summary")


REGION_IDS = ("table.m49_region", "chart.bar", "report.summary")


def _region_catalog(catalog):
    return {key: value for key, value in catalog.items() if key[2] in REGION_IDS}


def _ref(identifier):
    return {"library_id": LIBRARY, "library_version": RELEASE, "operator_id": identifier}


def _references():
    return {f"{LIBRARY}@{RELEASE}:{identifier}": _ref(identifier) for identifier in REGION_IDS}


def _assert_discovery(found, catalog):
    assert found["table_library"]["state"] == "absent"
    assert "unsupported_operators" not in found and "ambiguous_operators" not in found
    assert len(found["operators"]) == len(OPERATOR_IDS)
    assert {(o["library_id"], o["library_version"], o["operator_id"]): o for o in found["operators"]} == {
        identity: meta for identity, (meta, _) in catalog.items()}


def _region_graph(found):
    assert len(found["operators"]) == 1
    ref = _ref("table.m49_region")
    assert {key: found["operators"][0][key] for key in ref} == ref
    graph = found["example"]["graph"]
    assert [node["operator"] for node in graph["nodes"]] == [_ref(op) for op in REGION_IDS]
    return graph


def _application(tmp_path, record_property):
    app = Initiator(tmp_path, record_property)
    if app.proof["mode"] == "source":
        # Neither the CLI nor the gateway can fall back to the checkout's library/tables.
        app.cwd = tmp_path / "app"
        for name in ("operonsi", "operonsi_sdk", "src"):
            shutil.copytree(ROOT / name, app.cwd / name, ignore=shutil.ignore_patterns("__pycache__", "*.md"))
    app.login("owner", app.owner)
    listing = app.call("analysis", "discover")
    assert not listing["operators"] and listing["table_library"]["state"] == "absent"
    return app


def _change(app, verb, *args):
    proof = app.call("elevated", "issue", "--purpose", "library-installer." + verb,
                     "--password-stdin", stdin=app.owner + "\n")
    return app.call("library-installer", verb, *args, ticket=proof["token"])


def _wheels(tmp_path, catalog):
    assert set(catalog) == {(LIBRARY, RELEASE, op) for op in OPERATOR_IDS}
    interpreter.check_trusted(catalog)
    folder = tmp_path / LIBRARY
    (folder / "operators").mkdir(parents=True)
    operators = []
    for identifier in OPERATOR_IDS:
        meta, source = catalog[LIBRARY, RELEASE, identifier]
        module = identifier.replace(".", "_")
        (folder / "operators" / (module + ".py")).write_bytes(source.encode())
        table_companions(folder, f"operators/{module}.py", identifier)
        contract = {field: value for field, value in meta.items() if field not in _ref(identifier)}
        operators.append({**contract, "id": identifier, "title": identifier, "entry": f"operators.{module}:run"})
    document = {"library": {"name": LIBRARY, "version": RELEASE}, "operators": operators}
    (folder / "library.json").write_bytes(json.dumps(document).encode())
    yield LIBRARY, build_library_wheel(folder)


def test_tables_fixture_is_a_single_offline_release(tmp_path, monkeypatch, record_property):
    from operonsi.libraries import install_library, uninstall_library

    data = tmp_path / "data"
    catalog = dict(analysis._catalog())
    (name, wheel), = _wheels(tmp_path, catalog)
    assert name == LIBRARY
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "absent")
    assert analysis.discover(data=data)["operators"] == []
    installed = install_library(data, wheel)
    assert (installed["name"], installed["version"]) == (LIBRARY, RELEASE)
    assert installed["digest"] == hashlib.sha256(Path(wheel).read_bytes()).hexdigest()
    _assert_discovery(analysis.discover(data=data), catalog)
    region = analysis.discover(data=data, **_ref("table.m49_region"))
    graph = _region_graph(region)
    workspace = analysis.Workspace(data, {"username": "reader", "created_at": "fixture"})
    revision = workspace.save(json.dumps(graph))["revision"]
    inputs = region["example"]["inputs"]
    capsule = workspace.build(revision, json.dumps(inputs))["capsule_id"]
    path = workspace.capsules / capsule / "plan.json"
    before = path.read_bytes()
    assert frozen.verify(json.loads(before), check_operators=interpreter.check_trusted) == (graph, inputs, _region_catalog(catalog))
    uninstall_library(data, LIBRARY, RELEASE)
    assert analysis.discover(data=data)["operators"] == []
    with pytest.raises(analysis.AnalysisError) as missing:
        workspace.build(revision, json.dumps(inputs))
    assert missing.value.code == "build_failed"
    doc = workspace.asset_plan({"username": "reader"}, capsule=capsule)
    assert doc["source"]["implementations"] == _references()
    assert doc["operators"].keys() == _references().keys() and path.read_bytes() == before
    record_property("offline_wheel", json.dumps({
        "package_sha256": installed["package_sha256"], "wheel_sha256": installed["digest"],
        "capsule_id": capsule, "operators": doc["source"]["implementations"], "native_client": False,
    }))


def _rejected(reply, code):
    assert reply["isError"] and json.loads(reply["content"][0]["text"])["error"]["code"] == code


def _revoke(app, admin, key, config, call):
    app.call("mcp-token", "revoke", key)
    with pytest.raises(RuntimeError, match="401|Unauthorized"):
        call("list")
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401


@native_client
def test_codex_exports_writer_output_after_uninstall(tmp_path, record_property):
    from scripts import build_official_library as official

    app = _application(tmp_path, record_property)
    cli = app.call
    wheel = official.build(tmp_path / "dist")
    if folder := os.getenv("OPERONSI_SPATIAL_WHEELS"):
        candidate = Path(folder) / wheel.name
        assert candidate.read_bytes() == wheel.read_bytes()
        wheel = candidate
    installed = _change(app, "install", "--file", str(wheel))
    assert installed["digest"] == hashlib.sha256(wheel.read_bytes()).hexdigest()
    with app.serve() as admin, httpx.Client(base_url=admin.base_url, trust_env=False, timeout=30) as alice:
        _login(admin, "owner", app.owner)
        _login(alice, "alice", app.analyst)
        config, key = _select(cli, admin, "analysis.discover,analysis.save,analysis.build,analysis.run")
        with _codex(config, tmp_path / "独立写出") as (_, call):
            example = _payload(call("discover", query="读取器"))["example"]
            writer, = _payload(call("discover", query="写出器"))["operators"]
            assert writer["operator_id"] == "operonsi-seed.to_csv" and writer["outputs"] == {"csv": "text"}
            graph = example["graph"]
            identity = {name: writer[name] for name in ("library_id", "library_version", "operator_id")}
            graph["nodes"].append(dict(id="writer", operator=identity, inputs={"form": "reader.form"}, params={}))
            graph["outputs"]["csv_file"] = "writer.csv"
            revision = _payload(call("save", graph=json.dumps(graph)))["revision"]
            args = dict(revision=revision, inputs=json.dumps({"source": "001,2\n1,8\n001,4\n"}))
            cap = _payload(call("build", **args))["capsule_id"]
            _change(app, "uninstall", identity["library_id"], identity["library_version"])
            assert not _payload(call("discover"))["operators"]
            _rejected(call("build", **args), "build_failed")
            if app.proof["mode"] == "portable":
                assert supply_portable(app, tmp_path) == SHA256
            else:
                install_runtime(app.root / "data")
            record = _payload(call("run", capsule=cap, retain_forms=True))
            assert record["steps"][0]["outputs"]["form"]["info"]["batch"] == ["001", "1", "001"]
            assert record["steps"][-1]["operator"] == identity
            cli("mcp-token", "revoke", key)
        config, key = _select(cli, admin, "@results")
        with _codex(config, tmp_path / "只读下载") as (tools, call):
            schema = tools["analysis__export"]["inputSchema"]
            assert "output" in schema["properties"] and set(schema["required"]) == {"capsule", "run"}
            ids = dict(capsule=cap, run=record["run_id"])
            _rejected(call("export", **ids, output="measurements"), "invalid_argument")
            _rejected(call("export", **ids, output="csv_file", format="json"), "invalid_argument")
            bundle = _payload(call("export", **ids, output="csv_file"))
            assert bundle == _execute(alice, "analysis.export", **ids, output="csv_file")
            expected = b"value,batch\r\n2.0,001\r\n8.0,1\r\n4.0,001\r\n"
            assert bundle["files"] == {"result.csv": dict(content=expected.decode(), media_type="text/csv",
                                                          bytes=len(expected), sha256=hashlib.sha256(expected).hexdigest())}
            assert _payload(call("result", **ids)) == record
            assert _payload(call("list"))["capsules"][0]["runs"] == [ids["run"]]
            _revoke(app, admin, key, config, call)
    cli("logout")
    app.login("alice", app.analyst)
    dest = tmp_path / "CSV"
    try:
        saved = cli("analysis", "export", "--capsule", cap, "--run", ids["run"], "--output", "csv_file",
                    "--output-dir", str(dest))
        assert (dest / "result.csv").read_bytes() == expected
        assert saved["files"]["result.csv"]["sha256"] == bundle["files"]["result.csv"]["sha256"]
    finally:
        cli("logout")
    record_property("codex_writer", json.dumps(dict(**ids, revision=revision, package=app.proof,
                    seed=installed["digest"], files=saved["files"], installed_during_execution=False, acceptance=False)))


@native_client
def test_codex_freezes_installed_wheels_and_replays_after_uninstall(tmp_path, record_property):
    app = _application(tmp_path, record_property)
    data = app.root / "data"
    cli = app.call
    catalog = analysis._catalog()
    references = _references()
    packages = {}
    verbs = "discover save show build preview run list result export verify-assets".split()
    scope = ",".join(["analysis." + verb for verb in verbs] + ["asset.resolve"])
    with app.serve() as admin, httpx.Client(base_url=admin.base_url, trust_env=False, timeout=30) as alice:
        _login(admin, "owner", app.owner)
        _login(alice, "alice", app.analyst)
        config, key = _select(cli, admin, scope)
        with _codex(config, tmp_path / "建图") as (tools, call):
            assert set(tools) == {"analysis__" + v.replace("-", "_") for v in verbs} | {"asset__resolve"}
            empty = _payload(call("discover"))
            assert empty["operators"] == [] and empty["example"] is None
            for name, wheel in _wheels(tmp_path, catalog):
                installed = _change(app, "install", "--file", wheel)
                assert installed["name"] == name and installed["version"] == RELEASE
                assert installed["digest"] == hashlib.sha256(Path(wheel).read_bytes()).hexdigest()
                packages[name] = installed["package_sha256"]
            assert list(packages) == [LIBRARY]
            found = _payload(call("discover"))
            assert found == cli("analysis", "discover") == _execute(alice, "analysis.discover")
            _assert_discovery(found, catalog)
            graph = _region_graph(_payload(call("discover", **_ref("table.m49_region"))))
            graph["nodes"][0]["params"] = {"column": "区域", "value": "净额"}
            raw = {"csv": "区域,净额,备注\n142,8,合成明细\n002,-2,合成明细\n142,5,合成明细\n"}
            saved = _payload(call("save", graph=json.dumps(graph), create_only=True))
            revision = saved["revision"]
            changed = _execute(alice, "analysis.save", graph=json.dumps({**graph, "name": "第二版"}),
                               base_revision=revision)
            assert revision != changed["revision"]
            selection = {"revision": revision, "inputs": json.dumps(raw)}
            built = _payload(call("build", **selection))
            capsule = built["capsule_id"]
            plan, = (data / "analysis").glob("*/capsules/" + capsule + "/plan.json")
            before = plan.read_bytes()
            assert frozen.verify(json.loads(before), check_operators=interpreter.check_trusted) == (
                saved["graph"], raw, _region_catalog(catalog))
            for name in packages:
                _change(app, "uninstall", name, RELEASE)
            assert _payload(call("discover")) == empty
            assert _payload(call("show", revision=revision)) == saved
            assert _execute(alice, "analysis.show", revision=changed["revision"]) == changed
            _rejected(call("build", **selection), "build_failed")
            assert _payload(call("list"))["capsules"] == [{**built, "runs": []}]
            preview = _payload(call("preview", capsule=capsule))
            assert preview["revision"] == revision and "unsupported_operators" not in preview

        with _codex(config, tmp_path / "提取", family="asset") as (_, call):
            document = _detail(call("resolve", capsule=capsule, save=True), app.root)["plan"]
            assert document["source"]["implementations"] == references
            assert document["operators"].keys() == references.keys()
            assert document["capsule_id"] == capsule and "合成明细" not in json.dumps(document, ensure_ascii=False)
            runtime, entry = document["entries"]
            assert runtime["sha256"] == SHA256 and runtime["size"] == SIZE
            assert runtime["sources"] == [{"kind": "local", "path": FILENAME, "mode": "hardlink"}]
            assert entry["id"] == "m49_regions"
            ref = _approved(document)
        with _codex(config, tmp_path / "运行") as (_, call):
            assert _payload(call("verify_assets", **ref))["verified_count"] == 0
            path = plan_path(data, document["plan_id"])
            assert json.loads(path.read_bytes()) == document
            command = {"command": "library-installer.deploy-assets", "args": {"plan": document["plan_id"]}}
            assert alice.post("/api/tasks", json=command).status_code == 403
            asset = (ROOT / "assets/tables/m49-regions.csv").read_bytes()
            source = entry["sources"][0]["path"]
            assert hashlib.sha256(asset).hexdigest() == entry["sha256"]
            staged = cli("analysis", "stage-file", "--path", source, "--sha256", entry["sha256"],
                         "--csv-stdin", stdin=asset.decode("utf-8"))
            assert staged == {"path": source, "sha256": entry["sha256"], "bytes": len(asset), "created": True}
            assert (data / "workspaces/owner" / source).read_bytes() == asset
            shutil.copyfile(runtime_path(), data / "workspaces/owner" / FILENAME)
            material = admin.post("/api/plans", json={"document": document}).raise_for_status().json()
            assert material["account"] == "owner"
            task = approved_supply(admin, material["path"], document, app.owner)
            assert task["state"] == "succeeded" and task["receipt_id"]
            assert task["result"]["network_downloads"] == 0
            receipt = ReceiptStore(data).get(task["receipt_id"])
            assert receipt["plan_sha256"] == ref["content_sha256"]
            assert {item["id"]: item["mode"] for item in receipt["artifacts"]} == {
                runtime["id"]: "hardlink", entry["id"]: "hardlink"}
            assert (data / "assets/blobs" / SHA256).samefile(data / "workspaces/owner" / FILENAME)
            assert (data / "assets/blobs" / entry["sha256"]).samefile(data / "workspaces/owner" / source)
            verified = _payload(call("verify_assets", **ref))
            assert verified["verified_count"] == verified["entry_count"] == 2
            assert [item["sha256"] for item in verified["entries"]] == [SHA256, entry["sha256"]]
            assert not (plan.parent / "runs").exists() and plan.read_bytes() == before
            first = _payload(call("run", capsule=capsule, request_id="first"))
            assert first["revision"] == revision and first["status"] == "succeeded"
            assert [s["operator"] for s in first["steps"]] == [n["operator"] for n in saved["graph"]["nodes"]]
            assert all(s["status"] == "succeeded" and s["outputs"] for s in first["steps"])
            assert first["steps"][0]["outputs"]["groups"] == [
                {"group": "Africa", "count": 1, "sum": -2, "mean": -2},
                {"group": "Asia", "count": 2, "sum": 13, "mean": 6.5},
            ]
            ids = {"capsule": capsule, "run": first["run_id"]}
            assert _execute(alice, "analysis.result", **ids) == first
            exported = _execute(alice, "analysis.export", **ids)
            assert _execute(alice, "analysis.run", capsule=capsule, request_id="first") == first
            _revoke(app, admin, key, config, call)

    with app.serve() as admin:
        _login(admin, "owner", app.owner)
        config, key = _select(cli, admin, "@results")
        cli("logout")
        app.login("alice", app.analyst)
        assert cli("analysis", "discover") == empty
        again = cli("analysis", "run", "--capsule", capsule, "--request-id", "second")
        assert again["run_id"] != first["run_id"] and again == {**first, "run_id": again["run_id"]}
        with _codex(config, tmp_path / "只读") as (tools, call):
            assert set(tools) == {"analysis__list", "analysis__result", "analysis__export"}
            row, = _payload(call("list"))["capsules"]
            assert row["capsule_id"] == capsule and set(row["runs"]) == {first["run_id"], again["run_id"]}
            assert _payload(call("result", **ids)) == first
            bundle = _payload(call("export", **ids))
            assert bundle == exported == cli("analysis", "export", "--capsule", capsule, "--run", ids["run"])
            assert _payload(call("export", capsule=capsule, run=again["run_id"])) == {
                **bundle, "run_id": again["run_id"]}
            files = bundle["files"]
            assert set(files) == {"chart.svg", "report.txt"}
            assert bundle["groups_source"] == "regions.groups"
            assert files["chart.svg"]["content"] == first["result"]["chart"]
            assert files["report.txt"]["content"] == first["result"]["report"]
            for item in files.values():
                payload = item["content"].encode()
                assert len(payload) == item["bytes"] and hashlib.sha256(payload).hexdigest() == item["sha256"]
            cli("logout")
            app.login("owner", app.owner)
            _revoke(app, admin, key, config, call)
    assert plan.read_bytes() == before and not list((plan.parents[2] / "cache").iterdir())
    record_property("codex_wheel_replay", json.dumps({
        "steps": [{k: step[k] for k in ("operator", "metadata_sha256", "source_sha256", "outputs_sha256")}
                  for step in first["steps"]],
        "packages": packages, "operators": references, "revision": revision, "newer": changed["revision"],
        "capsule": capsule, "plan_sha256": hashlib.sha256(before).hexdigest(), "asset_plan": ref,
        "asset": entry["sha256"], "runtime": SHA256, "staged_stdin": staged, "receipt": task["receipt_id"],
        "network_downloads": task["result"]["network_downloads"],
        "runs": [first["run_id"], again["run_id"]],
        "result_sha256": first["result_sha256"], "files": {k: v["sha256"] for k, v in files.items()},
        "uninstalled_before_supply_and_first_run": True, "gateway_restart": True, "revoked_sessions": 2,
    }))


@native_client
@pytest.mark.parametrize("legacy", [False, True], ids=["measured", "historical"])
def test_codex_can_freeze_unapproved_declarations_but_cannot_run_or_queue(tmp_path, record_property, legacy):
    from operonsi.accounts import Accounts
    from sales_library import NAME, RUNTIME, VERSION, _source, measured_sales_wheel
    from test_library_graph_binding import RAW, _graph, _legacy_review

    app = _application(tmp_path, record_property)
    folder = tmp_path / "sample"
    _source(folder, "https://example.invalid")
    modules = folder / "operators"
    entry = modules / "count.py"
    content = entry.read_bytes()
    entry.write_bytes(b"from . import helper\r\n" + (content if legacy else content.replace(b"len(", b"helper.count(")))
    helper = modules / "helper.py"
    helper.write_bytes(b'raise AssertionError("unapproved module executed")\r\n' if legacy
                       else b"def count(lines): return len(lines)\r\n")
    (modules / "unused.py").write_bytes(b"# not imported\n")
    wheel = legacy_wheel(folder) if legacy else measured_sales_wheel(folder)
    installed = _change(app, "install", "--file", wheel)
    identity = {"library_id": NAME, "library_version": VERSION, "operator_id": "count"}
    verbs = "discover save build preview run list submit jobs".split()
    with app.serve() as admin:
        _login(admin, "owner", app.owner)
        config, key = _select(app.call, admin, ",".join("analysis." + v for v in verbs))
        with _codex(config, tmp_path / "仅打包") as (tools, call):
            assert set(tools) == {"analysis__" + v for v in verbs}
            found = _payload(call("discover", **identity))
            assert found["unsupported_operators"] == [identity] and found["example"] is None
            if legacy:
                assert found["missing_validation"] == [identity] and "operator_validation" not in found
            else:
                proof = found["operator_validation"]
                assert "missing_validation" not in found
                assert proof["json"].encode() == (modules / "count" / "validation.json").read_bytes()
                assert hashlib.sha256(proof["json"].encode()).hexdigest() == proof["sha256"]
            assert "ambiguous_operators" in tools["analysis__discover"]["description"]
            for verb in ("discover", "build", "preview"):
                assert "unsupported_operators" in tools["analysis__" + verb]["description"]
            graph = _graph()
            graph["nodes"][0].update(operator=identity, params={})
            saved = _payload(call("save", graph=json.dumps(graph)))
            response = call("build", revision=saved["revision"], inputs=json.dumps(RAW))
            if legacy:
                _rejected(response, "build_failed")
                assert _payload(call("list"))["capsules"] == []
                actor, = Accounts(app.root / "data", app.root / "secrets").list(only="alice")
                ws = analysis.Workspace(app.root / "data", actor)
                capsule = _legacy_review(ws, saved, RAW)
            else:
                built = _payload(response)
                capsule = built["capsule_id"]
            path, = (app.root / "data/analysis").glob("*/capsules/" + capsule + "/plan.json")
            before = path.read_bytes()
            _change(app, "uninstall", NAME, VERSION)
            assert _payload(call("discover"))["operators"] == []
            plan = json.loads(before)
            _, _, selected = frozen.verify(plan)
            source_digests = {k: v for k, v in plan["manifest"].items() if k.endswith(".py")}
            expected = [entry.read_bytes(), helper.read_bytes(), b""]
            assert sorted(source_digests.values()) == sorted(hashlib.sha256(b).hexdigest() for b in expected)
            assert sorted(plan["files"][k].encode() for k in source_digests) == sorted(expected)
            sources = {
                RUNTIME: {"sources": [{"kind": "local", "mode": "hardlink", "path": FILENAME}], "size": SIZE},
                "prices": {"sources": [{"kind": "https", "url": "https://example.invalid/prices.csv"}]},
                "regions": {"sources": [{"kind": "local", "mode": "hardlink", "path": "现有/regions.csv"}]},
            }
            assert frozen.freeze(*frozen.verify(plan), sources=sources) == plan
            assert list(selected) == [(NAME, VERSION, "count")]
            with pytest.raises(ValueError, match="unapproved operator"):
                interpreter.check_trusted(selected)
            preview = _payload(call("preview", capsule=capsule))
            assert preview["unsupported_operators"] == [identity] and not preview["sent"]
            for verb in ("run", "submit"):
                _rejected(call(verb, capsule=capsule, request_id=verb), "invalid_plan")
            assert _payload(call("jobs")) == {"jobs": []}
            assert _payload(call("list"))["capsules"] == [{
                "revision": saved["revision"], "capsule_id": capsule, "runs": [], "run_supported": False}]
            _revoke(app, admin, key, config, call)
    assert not (path.parent / "runs").exists() and not (path.parents[2] / "cache").exists()
    assert path.read_bytes() == before
    record_property("codex_review_only", json.dumps({
        "capsule_id": capsule, "revision": saved["revision"], "build": "build_failed" if legacy else "ok",
        "historical": legacy, "package_sha256": installed["package_sha256"], "unsupported": preview["unsupported_operators"],
        "plan_sha256": hashlib.sha256(before).hexdigest(), "run": "invalid_plan", "submit": "invalid_plan",
        "jobs": [], "runs": [], "source_digests": source_digests,
    }))
