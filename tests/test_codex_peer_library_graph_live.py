"""Dedicated Linux root with independent operator wheels per docs/protocol/operator-library.md."""

from contextlib import contextmanager
import hashlib
import inspect
import json
from pathlib import Path, PurePosixPath

import httpx
import pytest

from operon import analysis
from operon.capsules import frozen
from test_codex_asset_plan_live import _detail
from test_codex_library_graph_live import RELEASE, _rejected, _wheels
from test_codex_mcp_live import _codex, _payload, native_client
from test_codex_portable_peer_live import BUNDLE, HOST, SHA, Peer, _login, _prepare_file
from test_remote_installed_library_live import _approve, _scope
from test_selected_library_assets import _approved
from test_supplied_library_live import _execute


@contextmanager
def _signed_in(client, name, password):
    _login(client, name, password)
    try:
        yield client
    finally:
        client.post("/api/auth/logout", json={}).raise_for_status()


def _change(admin, password, verb, **args):
    command = "library-installer." + verb
    body = {"command": command, "args": args}
    response = admin.post("/api/execute", json=body).raise_for_status().json()
    assert not response["ok"] and response["error"]["code"] == "ticket_required"
    issued = admin.post("/api/elevated", json={"purpose": command, "password": password})
    ticket = issued.raise_for_status().json()["ticket"]
    changed = admin.post("/api/execute", json={**body, "ticket": ticket}).raise_for_status().json()
    assert changed["ok"] and changed["receipt_id"], (changed.get("error") or {}).get("code")
    return changed["result"], changed["receipt_id"]


def _install(client, admin, password, root, tmp_path, catalog):
    packages = {}
    for library, wheel in _wheels(tmp_path, catalog):
        path = Path(wheel)
        payload = path.read_bytes()
        params = {"name": path.name}
        assert client.post("/api/packages/stage", params=params, content=payload).status_code == 403
        upload = admin.post("/api/packages/stage", params=params, content=payload).raise_for_status().json()
        target = PurePosixPath(upload["path"])
        assert target.parent.parent == PurePosixPath(root) / "data/package-uploads"
        assert ".." not in target.parts and target.name == path.name and upload["bytes"] == len(payload)
        result, receipt = _change(admin, password, "install", file=str(target))
        assert (result["name"], result["version"]) == (library, RELEASE)
        assert result["digest"] == hashlib.sha256(payload).hexdigest()
        packages[library] = {"wheel_sha256": result["digest"], "package_sha256": result["package_sha256"],
                             "installed": receipt}
    return packages


def _receipts(admin, packages, task):
    expected = {item["installed"]: "install" for item in packages.values()}
    expected.update({item["removed"]: "uninstall" for item in packages.values()})
    expected[task["receipt_id"]] = "deploy-assets"
    assert len(expected) == 7
    digests = {}
    for identifier, verb in expected.items():
        receipt = admin.get("/api/receipts/" + identifier).raise_for_status().json()
        assert receipt["state"] == "succeeded" and receipt["executor"]["account"] == "supplier"
        assert receipt["command"] == "library-installer." + verb
        digests[identifier] = receipt["sha256"]
    return digests


def _observe():
    """Run with the peer's embedded Python. Return only the synthetic trial's digests."""
    import hashlib
    import json
    from pathlib import Path

    def digest(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    data = Path("Operon/workspace/data")
    plan, = (data / "analysis").glob("*/capsules/*/plan.json")
    assert not list((plan.parents[2] / "cache").glob("*"))
    assert not list((data / "libraries").glob("*/*/operon_library/*/library.json"))
    records = {p.stem: digest(p) for p in (plan.parent / "runs").glob("*.json")}
    print(json.dumps({"capsule": plan.parent.name, "plan_sha256": digest(plan), "records": records}))


def _snapshot(peer, expected, *runs):
    script = inspect.getsource(_observe) + "\n_observe()\n"
    observed = peer.shell("Operon/python/bin/python3 -I -B -X utf8 -", stdin=script, label="frozen records")
    result = json.loads(observed.stdout)
    records = {r["run_id"]: analysis._digest({"record": r, "sha256": analysis._digest(r)}) for r in runs}
    assert result == {"capsule": expected["capsule_id"], "plan_sha256": analysis._digest(expected),
                      "records": records}
    return result


def _exports(directory, exported, result):
    assert exported["result_sha256"] == analysis._digest(result)
    files = exported["files"]
    assert set(files) == {"groups.json", "chart.svg", "report.txt"}
    assert json.loads(files["groups.json"]["content"]) == result["groups"]
    assert files["chart.svg"]["content"] == result["chart"] and files["report.txt"]["content"] == result["report"]
    directory.mkdir()
    digests = {}
    for name, item in files.items():
        target = directory / name
        target.write_bytes(item["content"].encode())
        digests[name] = hashlib.sha256(target.read_bytes()).hexdigest()
        assert target.stat().st_size == item["bytes"] and digests[name] == item["sha256"]
    return digests


@native_client
@pytest.mark.skipif(not (HOST and BUNDLE and SHA), reason="Dedicated test peer and pinned archive required")
def test_codex_peer_freezes_wheels_and_runs_without_catalog(tmp_path, record_property, request):
    peer = Peer()
    peer.prefix += f'test "$(pwd -P)" = "$HOME/{BUNDLE}/{peer.folder}"; '
    peer.shell("test ! -e Operon && test ! -L Operon", label="empty trial")
    record_property("trial", peer.folder)
    record_property("bundle_sha256", SHA)
    record_property("install_seconds", peer.install())
    peer.prefix += "test ! -L Operon; test ! -L Operon/workspace; "
    request.addfinalizer(lambda: peer.shell(
        "if test -f Operon/workspace/data/root/session.json; then Operon/operon --json logout; fi",
        label="logout"))
    cli = peer.cli
    cli("account", "bootstrap-token")
    owner = cli("account", "bootstrap", "--user", "owner", "--token-file")
    cli("login", "--user", "owner", "--password-stdin", stdin=owner + "\n")

    def create(name, role):
        grant = cli("elevated", "issue", "--purpose", "account.create", "--password-stdin", stdin=owner + "\n")
        return cli("account", "create", name, "--role", role, ticket=grant["token"])

    supplier, analyst = create("supplier", "admin"), create("analyst", "agent")
    catalog = dict(analysis._catalog())
    versions = {name: version for name, version in catalog}
    assert set(versions) == {"table.group", "table.m49_region", "chart.bar", "report.summary"}
    with peer.gateway() as (web, root), _signed_in(web, "owner", owner):
        with httpx.Client(base_url=web.base_url, timeout=30, trust_env=False) as admin, \
                httpx.Client(base_url=web.base_url, timeout=30, trust_env=False) as user, \
                _signed_in(admin, "supplier", supplier), _signed_in(user, "analyst", analyst):
            scope = "analysis.discover,analysis.save,analysis.build,analysis.show,analysis.preview,analysis.list"
            with _scope(peer, web, scope) as config, _codex(config, tmp_path / "选择") as (tools, call):
                assert set(tools) == {v.replace(".", "__") for v in scope.split(",")}
                empty = _payload(call("discover"))
                assert not empty["operators"] and empty["table_library"]["state"] == "absent"
                packages = _install(user, admin, supplier, root, tmp_path, catalog)
                found = _payload(call("discover"))
                assert found == _execute(user, "analysis.discover")
                assert found["table_library"]["state"] == "absent" and "unsupported_operators" not in found
                assert {(op["name"], op["version"]): op for op in found["operators"]} == {
                    key: meta for key, (meta, _) in catalog.items()}
                graph = _payload(call("discover", name="table.m49_region", version="1.0.0"))["example"]["graph"]
                raw = {"csv": "region,value,note\n142,7,synthetic-only\n002,-3,\n142,4,\n"}
                saved = _payload(call("save", graph=json.dumps(graph), create_only=True))
                revision = saved["revision"]
                later = _execute(user, "analysis.save", graph=json.dumps({**graph, "name": "Edited"}),
                                 base_revision=revision)
                assert revision != later["revision"]
                build = {"revision": revision, "inputs": json.dumps(raw)}
                built = _payload(call("build", **build))
                expected = frozen.freeze(saved["graph"], raw, catalog)
                capsule = expected["capsule_id"]
                assert built == {"revision": revision, "capsule_id": capsule}
                for name, item in packages.items():
                    _, item["removed"] = _change(admin, supplier, "uninstall", name=name, version=RELEASE)
                assert _payload(call("discover")) == empty and _payload(call("show", revision=revision)) == saved
                _rejected(call("build", **build), "build_failed")
                assert _payload(call("list"))["capsules"] == [{**built, "runs": []}]
                assert "unsupported_operators" not in _payload(call("preview", capsule=capsule))
                _snapshot(peer, expected)

            with _scope(peer, web, "asset.resolve,asset.list") as config, \
                    _codex(config, tmp_path / "提取", family="asset") as (tools, call):
                assert set(tools) == {"asset__list", "asset__resolve"}
                document = _detail(call("resolve", capsule=capsule, save=True), root)["plan"]
                assert document["source"]["implementations"] == versions and document["capsule_id"] == capsule
                assert "synthetic-only" not in str(document)
                ref, = _detail(call("list"), root)["verification_refs"]
                assert ref == _approved(document)
                entry, = document["entries"]
            before = _execute(user, "analysis.verify-assets", **ref)
            assert before["entry_count"] == 1 and before["verified_count"] == 0
            body = {"command": "library-installer.deploy-assets", "args": {"plan": ref["plan_id"]}}
            assert user.post("/api/tasks", json=body).status_code == 403
            _prepare_file(peer, web, admin, entry, "http", tmp_path / "文件准备", record_property)
            task = _approve(admin, root, document, supplier)
            installed, = task["result"]["installed"]
            assert installed["mode"] == "hardlink" and installed["sha256"] == entry["sha256"]
            assert task["result"]["network_downloads"] == 0 and task["receipt_id"]
            source = "Operon/workspace/data/workspaces/supplier/m49-regions.csv"
            target = "Operon/workspace/data/assets/blobs/" + entry["sha256"]
            observed = peer.shell(f"test {source} -ef {target}; sha256sum {target}", label="approved links")
            assert observed.stdout.split()[0] == entry["sha256"]
            assert _execute(user, "analysis.verify-assets", **ref)["verified_count"] == 1
            assert _execute(web, "analysis.list") == {"graphs": [], "capsules": []}
            receipts = _receipts(admin, packages, task)

    with peer.gateway() as (web, restarted), _signed_in(web, "owner", owner):
        assert root == restarted
        scope = "analysis.discover,analysis.list,analysis.run,analysis.verify-assets"
        with _scope(peer, web, scope) as config, _codex(config, tmp_path / "重连") as (tools, call):
            assert set(tools) == {"analysis__discover", "analysis__list", "analysis__run", "analysis__verify_assets"}
            assert _payload(call("discover")) == empty
            verified = _payload(call("verify_assets", **ref))
            assert verified["verified_count"] == 1 and verified["entries"][0]["sha256"] == entry["sha256"]
            assert _payload(call("list"))["capsules"] == [{**built, "runs": []}]
            first = _payload(call("run", capsule=capsule, request_id="first"))
            assert first["revision"] == revision and first["status"] == "succeeded"
            assert [s["operator"] for s in first["steps"]] == [n["operator"] for n in saved["graph"]["nodes"]]
            assert all(s["status"] == "succeeded" and s["outputs_sha256"] == analysis._digest(s["outputs"])
                       for s in first["steps"])
            assert first["result"]["groups"] == [
                {"group": "Africa", "count": 1, "sum": -3, "mean": -3},
                {"group": "Asia", "count": 2, "sum": 11, "mean": 5.5},
            ]
            assert _payload(call("run", capsule=capsule, request_id="first")) == first
            again = _payload(call("run", capsule=capsule, request_id="again"))
            assert first["run_id"] != again["run_id"] and again == {**first, "run_id": again["run_id"]}
        with _scope(peer, web, "@results") as config, _codex(config, tmp_path / "取回") as (tools, call):
            assert set(tools) == {"analysis__list", "analysis__result", "analysis__export"}
            ids = {"capsule": capsule, "run": first["run_id"]}
            assert _payload(call("result", **ids)) == first
            bundle = _payload(call("export", **ids))
            assert _payload(call("export", capsule=capsule, run=again["run_id"])) == {
                **bundle, "run_id": again["run_id"]}
            hashes = _exports(tmp_path / "导出", bundle, first["result"])
    cli("logout")
    cli("login", "--user", "analyst", "--password-stdin", stdin=analyst + "\n")
    try:
        assert cli("analysis", "export", "--capsule", capsule, "--run", first["run_id"]) == bundle
    finally:
        cli("logout")
    proof = _snapshot(peer, expected, first, again)
    record_property("peer_wheel_replay", json.dumps({
        **proof, "revision": revision, "newer": later["revision"], "wheels": packages,
        "operators": versions, "asset_plan": ref, "asset": entry["sha256"], "receipt": task["receipt_id"],
        "verified": [before["verified_count"], verified["verified_count"]], "gateway_restart": True,
        "runs": [first["run_id"], again["run_id"]], "result_sha256": first["result_sha256"],
        "step_outputs_sha256": {s["id"]: s["outputs_sha256"] for s in first["steps"]},
        "receipt_sha256": receipts, "network_downloads": task["result"]["network_downloads"],
        "files": hashes, "revoked_scopes": 4, "no_catalog_before_first_run": True,
    }))
