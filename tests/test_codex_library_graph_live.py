"""Native Codex and independent wheels per docs/protocol/operator-library.md and capsule-run.md."""

import hashlib
import json
from pathlib import Path
import shutil

import httpx
import pytest

from operon import analysis
from operon.assets.plan import plan_path
from operon.capsules import frozen, interpreter
from operon.libraries import build_library_wheel
from operon.receipts import ReceiptStore
from test_codex_asset_plan_live import _detail
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import Initiator, _login
from test_codex_queue_live import _select
from test_selected_library_assets import _approved
from test_supplied_library_live import _execute, approved_supply


ROOT = Path(__file__).resolve().parents[1]
RELEASE = "7.0.0"


def _application(tmp_path, record_property):
    app = Initiator(tmp_path, record_property)
    if app.proof["mode"] == "source":
        # Neither the CLI nor the gateway can fall back to the checkout's library/tables.
        app.cwd = tmp_path / "app"
        for name in ("operon", "operon_sdk", "src"):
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
    interpreter.check_trusted(catalog)
    for library in ("table", "chart", "report"):
        folder = tmp_path / library
        (folder / "operators").mkdir(parents=True)
        operators = []
        for (name, _), (meta, source) in catalog.items():
            prefix, short = name.split(".")
            if prefix == library:
                (folder / "operators" / (short + ".py")).write_bytes(source.encode())
                operators.append({**meta, "title": name, "entry": f"operators.{short}:run"})
        document = {"library": {"name": library, "version": RELEASE}, "operators": operators}
        (folder / "library.json").write_bytes(json.dumps(document).encode())
        yield library, build_library_wheel(folder)


def _rejected(reply, code):
    assert reply["isError"] and json.loads(reply["content"][0]["text"])["error"]["code"] == code


def _revoke(app, admin, key, config, call):
    app.call("mcp-token", "revoke", key)
    with pytest.raises(RuntimeError, match="401|Unauthorized"):
        call("list")
    assert admin.post("/mcp", headers=config["headers"], json={}).status_code == 401


@native_client
def test_codex_freezes_installed_wheels_and_replays_after_uninstall(tmp_path, record_property):
    app = _application(tmp_path, record_property)
    data = app.root / "data"
    cli = app.call
    catalog = analysis._catalog()
    versions = {name: version for name, version in catalog}
    assert set(versions) == {"table.group", "table.m49_region", "chart.bar", "report.summary"}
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
            found = _payload(call("discover"))
            assert found == cli("analysis", "discover") == _execute(alice, "analysis.discover")
            assert found["table_library"]["state"] == "absent" and "unsupported_operators" not in found
            assert {(o["name"], o["version"]): o for o in found["operators"]} == {
                identity: meta for identity, (meta, _) in catalog.items()}
            region = _payload(call("discover", name="table.m49_region", version="1.0.0"))
            graph = region["example"]["graph"]
            graph["nodes"][0]["params"] = {"column": "区域"}
            graph["nodes"][1]["params"] = {"group": "区域", "value": "净额"}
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
                saved["graph"], raw, catalog)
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
            assert document["source"]["implementations"] == versions
            assert document["capsule_id"] == capsule and "合成明细" not in json.dumps(document, ensure_ascii=False)
            entry, = document["entries"]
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
            material = admin.post("/api/plans", json={"document": document}).raise_for_status().json()
            assert material["account"] == "owner"
            task = approved_supply(admin, material["path"], document, app.owner)
            assert task["state"] == "succeeded" and task["receipt_id"]
            assert task["result"]["network_downloads"] == 0
            receipt = ReceiptStore(data).get(task["receipt_id"])
            assert receipt["plan_sha256"] == ref["content_sha256"]
            linked, = receipt["artifacts"]
            assert linked["mode"] == "hardlink" and linked["id"] == entry["id"]
            assert (data / entry["placement"]).samefile(data / "workspaces/owner" / source)
            verified = _payload(call("verify_assets", **ref))
            assert verified["verified_count"] == 1 and verified["entries"][0]["sha256"] == entry["sha256"]
            assert not (plan.parent / "runs").exists() and plan.read_bytes() == before
            first = _payload(call("run", capsule=capsule, request_id="first"))
            assert first["revision"] == revision and first["status"] == "succeeded"
            assert [s["operator"] for s in first["steps"]] == [n["operator"] for n in saved["graph"]["nodes"]]
            assert all(s["status"] == "succeeded" and s["outputs"] for s in first["steps"])
            assert first["result"]["groups"] == [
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
            assert set(files) == {"groups.json", "chart.svg", "report.txt"}
            assert json.loads(files["groups.json"]["content"]) == first["result"]["groups"]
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
        "packages": packages, "versions": versions, "revision": revision, "newer": changed["revision"],
        "capsule": capsule, "plan_sha256": hashlib.sha256(before).hexdigest(), "asset_plan": ref,
        "asset": entry["sha256"], "staged_stdin": staged, "receipt": task["receipt_id"],
        "network_downloads": task["result"]["network_downloads"],
        "runs": [first["run_id"], again["run_id"]],
        "result_sha256": first["result_sha256"], "files": {k: v["sha256"] for k, v in files.items()},
        "uninstalled_before_supply_and_first_run": True, "gateway_restart": True, "revoked_sessions": 2,
    }))


@native_client
def test_codex_can_freeze_unapproved_declarations_but_cannot_run_or_queue(tmp_path, record_property):
    from sales_library import NAME, VERSION, _source
    from test_library_graph_binding import RAW, _graph

    app = _application(tmp_path, record_property)
    folder = tmp_path / "sample"
    _source(folder, "https://example.invalid")
    modules = folder / "operators"
    entry = modules / "count.py"
    entry.write_bytes(b"from . import helper\r\n" + entry.read_bytes())
    helper = modules / "helper.py"
    helper.write_bytes(b'raise AssertionError("unapproved module executed")\r\n')
    (modules / "unused.py").write_bytes(b"# not imported\n")
    installed = _change(app, "install", "--file", build_library_wheel(folder))
    identity = {"name": NAME + ".count", "version": "1.2.0"}
    verbs = "discover save build preview run list submit jobs".split()
    with app.serve() as admin:
        _login(admin, "owner", app.owner)
        config, key = _select(app.call, admin, ",".join("analysis." + v for v in verbs))
        with _codex(config, tmp_path / "仅打包") as (tools, call):
            assert set(tools) == {"analysis__" + v for v in verbs}
            found = _payload(call("discover", **identity))
            assert found["unsupported_operators"] == [identity] and found["example"] is None
            assert "ambiguous_operators" in tools["analysis__discover"]["description"]
            for verb in ("discover", "build", "preview"):
                assert "unsupported_operators" in tools["analysis__" + verb]["description"]
            graph = _graph()
            graph["nodes"][0].update(operator=identity, params={})
            saved = _payload(call("save", graph=json.dumps(graph)))
            built = _payload(call("build", revision=saved["revision"], inputs=json.dumps(RAW)))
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
                "prices": {"sources": [{"kind": "https", "url": "https://example.invalid/prices.csv"}]},
                "regions": {"sources": [{"kind": "local", "mode": "hardlink", "path": "现有/regions.csv"}]},
            }
            assert frozen.freeze(*frozen.verify(plan), sources=sources) == plan
            assert list(selected) == [(identity["name"], identity["version"])]
            with pytest.raises(ValueError, match="unapproved operator"):
                interpreter.check_trusted(selected)
            preview = _payload(call("preview", capsule=capsule))
            assert preview["unsupported_operators"] == [identity] and not preview["sent"]
            for verb in ("run", "submit"):
                _rejected(call(verb, capsule=capsule, request_id=verb), "invalid_plan")
            assert _payload(call("jobs")) == {"jobs": []}
            assert _payload(call("list"))["capsules"] == [{**built, "runs": [], "run_supported": False}]
            _revoke(app, admin, key, config, call)
    assert not (path.parent / "runs").exists() and not (path.parents[2] / "cache").exists()
    assert path.read_bytes() == before
    record_property("codex_review_only", json.dumps({
        **built, "package_sha256": installed["package_sha256"], "unsupported": preview["unsupported_operators"],
        "plan_sha256": hashlib.sha256(before).hexdigest(), "run": "invalid_plan", "submit": "invalid_plan",
        "jobs": [], "runs": [], "source_digests": source_digests,
    }))
