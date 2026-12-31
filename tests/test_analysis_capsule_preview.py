"""Read-only graph checks and frozen inventory under docs/protocol/{graph,capsule}.md."""

import hashlib
import json

import pytest
from historical_capsule import historical_plan

from operonsi import analysis, mcp_server
from operonsi.accounts import Accounts
from operonsi.capsules import exchange, frozen
from operonsi.capsules.sources import SourceTree
from test_analysis_surfaces import _build, analysts
from test_graph_protocol import workspace


def test_check_revalidates_exact_revision_without_inputs_or_publication(workspace, monkeypatch):
    first = workspace.save(json.dumps(analysis._region_graph("地区", "金额")))
    revision = first["revision"]
    before = workspace.list()

    def forbidden(*args, **kwargs):
        pytest.fail("checking a graph must not publish a plan, acquire assets or execute")

    monkeypatch.setattr(analysis, "_create", forbidden)
    monkeypatch.setattr(analysis, "_asset_writer", forbidden)
    monkeypatch.setattr(analysis.interpreter, "execute", forbidden)
    monkeypatch.setattr(frozen, "freeze", forbidden)
    checked = workspace.check(revision)
    assert checked == {"revision": revision, "valid": True, "inputs_checked": False,
                       "node_count": 3, "asset_count": 2,
                       "operators": sorted([n["operator"] for n in first["graph"]["nodes"]],
                                           key=lambda op: op["operator_id"])}
    monkeypatch.setattr(analysis, "TABLES", workspace.data / "uninstalled")
    with pytest.raises(analysis.AnalysisError, match="unavailable operator"):
        workspace.check(revision)
    assert not workspace.capsules.exists() and workspace.list() == before
    (workspace.graphs / (revision + ".json")).write_bytes(b"{}")
    with pytest.raises(analysis.AnalysisError) as damaged:
        workspace.check(revision)
    assert damaged.value.code == "integrity_error"


def test_preview_uses_only_verified_frozen_files(workspace, monkeypatch):
    saved = workspace.save(json.dumps(analysis._region_graph("region", "amount")))
    revision = saved["revision"]
    raw = "\ufeffregion,amount\r\nprivate-输入,8\r\n"
    capsule = workspace.build(revision, json.dumps({"csv": raw}))["capsule_id"]
    directory = workspace.capsules / capsule
    path = directory / "plan.json"
    before = path.read_bytes()
    plan = json.loads(before)
    workspace.save(json.dumps(analysis._region_graph("region", "later")), base_revision=revision)
    monkeypatch.setattr(analysis, "_catalog", lambda: pytest.fail("preview consulted installed operators"))
    monkeypatch.setattr(workspace, "show", lambda *_: pytest.fail("preview consulted saved graphs"))
    summary = workspace.preview(capsule)
    assert summary == workspace.preview(capsule, expanded=False)
    assert summary["inputs"] == [{"id": "csv", "bytes": len(raw.encode())}]
    assert not {"files", "graph", "asset_plan", "asset_requirements"}.intersection(summary)
    details = workspace.preview(capsule, expanded=True)
    assert details["revision"] == revision and details["graph"] == saved["graph"]
    assert frozen.ASSET_PLAN not in plan["files"] and "asset_plan" not in details
    requirements = details["asset_requirements"]
    assert requirements == json.loads(plan["files"][frozen.REQUIREMENTS])
    assert "://" not in json.dumps(requirements)
    assert {row["id"] for row in requirements["requirements"]} == {
        "m49_regions", "cpython_3_12_16_x86_64"}
    files = {row["path"]: row for row in details["files"]}
    assert set(files) == set(plan["manifest"])
    for name, content in plan["files"].items():
        assert files[name] == {"path": name, "bytes": len(content.encode()),
                               "sha256": hashlib.sha256(content.encode()).hexdigest()}
    item, = details["inputs"]
    assert item == {"id": "csv", "type": "text", **files[item["path"]]}
    assert "data.csv" not in json.dumps(details["graph"])
    assert plan["files"][item["path"]] == raw
    assert [{k: op[k] for k in ("library_id", "library_version", "operator_id")}
            for op in details["operators"]] == summary["operators"]
    for operator in details["operators"]:
        assert operator["metadata"] == json.loads(plan["files"][operator["metadata_file"]["path"]])
        source, = operator["source_files"]
        assert source == {"name": "operator.py", **files[source["path"]]}
        proof = operator["validation"]
        assert proof == dict(files[proof["path"]], json=plan["files"][proof["path"]])
        evidence = json.loads(proof["json"])
        assert evidence["source_sha256"] == source["sha256"] == operator["source_sha256"]
        assert evidence["metadata_sha256"] == operator["metadata_file"]["sha256"]
        doc = operator["documentation"]
        assert doc["path"] == operator["metadata_file"]["path"].removesuffix(".json") + ".md"
        assert doc == dict(files[doc["path"]], markdown=plan["files"][doc["path"]])
        assert "info.missing_code" in doc["markdown"]
        counts = operator["form_counts"]
        assert counts == ({"inputs": 0, "outputs": 1} if operator["operator_id"] == "table.m49_region"
                          else {"inputs": 1, "outputs": 0})
        for side, count in counts.items():
            assert f"Form {side} — {count}" in doc["markdown"]
    encoded = json.dumps(details, ensure_ascii=False)
    assert "private-输入" not in encoded and "def run(" not in encoded
    assert path.read_bytes() == before and not (directory / "runs").exists()
    plan["files"][source["path"]] += "# altered"
    path.write_bytes(analysis._encode(plan))
    with pytest.raises(analysis.AnalysisError) as damaged:
        workspace.preview(capsule, expanded=True)
    assert damaged.value.code == "invalid_plan"


def test_check_rejects_missing_module_and_preview_lists_real_sources(workspace, monkeypatch):
    graph = analysis._group_graph("team", "amount")
    revision = workspace.save(json.dumps(graph))["revision"]
    key = tuple(graph["nodes"][0]["operator"][field]
                for field in ("library_id", "library_version", "operator_id"))
    catalog = analysis._catalog()
    source = SourceTree("count.py", {"count.py": "import helper\ndef run(inputs, params): return {}\n"})
    catalog[key] = catalog[key][0], source
    monkeypatch.setattr(analysis, "_catalog", lambda: catalog)
    with pytest.raises(analysis.AnalysisError) as incomplete:
        workspace.check(revision)
    assert incomplete.value.code == "build_failed" and not workspace.capsules.exists()
    source.files["helper.py"] = "raise RuntimeError('never execute this helper')\n"
    with pytest.raises(analysis.AnalysisError, match="validation evidence"):
        workspace.check(revision)
    with pytest.raises(analysis.AnalysisError, match="validation evidence"):
        workspace.build(revision, '{"csv":"private rows"}')
    assert not workspace.capsules.exists()
    # Inspect the multi-file implementation as an unapproved, pre-evidence release.
    previous = {(lib, "0.1.0", op): (dict(meta, library_version="0.1.0"), code)
                for (lib, _, op), (meta, code) in catalog.items()}
    for node in graph["nodes"]:
        node["operator"]["library_version"] = "0.1.0"
    plan = historical_plan(graph, {"csv": "private rows"}, previous)
    with pytest.raises(analysis.AnalysisError) as rejected:
        workspace.inspect_capsule(exchange.pack(analysis._encode(plan)))
    assert rejected.value.code == "invalid_plan"
    analysis._publish(workspace.capsules / plan["capsule_id"] / "plan.json", plan)
    details = workspace.preview(plan["capsule_id"], expanded=True)
    entry, helper = next(op["source_files"] for op in details["operators"] if op["operator_id"] == key[2])
    assert entry["name"] == "count.py" and entry["path"].endswith("/operator.py")
    assert helper["name"] == "helper.py" and helper["path"].endswith("/modules/helper.py")
    assert helper["sha256"] == hashlib.sha256(source.files["helper.py"].encode()).hexdigest()
    assert graph["nodes"][0]["operator"] in details["unsupported_operators"]
    assert "never execute" not in json.dumps(details)


def test_check_and_expanded_preview_are_scoped_queries(analysts, tmp_path):
    alice, bob = analysts
    saved = alice.http("save", graph=json.dumps(analysis._group_graph("team", "amount")))
    revision = saved["revision"]
    checked = alice.http("check", revision=revision)
    assert checked == alice.cli("check", revision=revision) == alice.mcp("check", revision=revision)
    bob.http("check", revision=revision, error="not_found")
    inputs = '{"csv":"private rows"}'
    alice.cli("build", revision=revision, inputs=inputs, error="unknown_command")
    capsule = _build(alice.cli, revision=revision, inputs=inputs)["capsule_id"]
    preview = alice.http("preview", capsule=capsule, expanded=True)
    assert preview == alice.mcp("preview", capsule=capsule, expanded=True)
    assert preview == alice.cli("preview", capsule=capsule, expanded=True)
    assert all("documentation" in op and "validation" in op for op in preview["operators"])
    assert preview["graph"] == saved["graph"]
    bob.http("preview", capsule=capsule, expanded=True, error="not_found")
    for command, args in (("check", {"revision": revision, "inputs": "{}"}),
                          ("preview", {"capsule": capsule, "expanded": "true"})):
        reply = alice.client.post("/api/execute", headers={"Authorization": "Bearer " + alice.token},
                                  json={"command": "analysis." + command, "args": args})
        assert reply.status_code == 400 and reply.json()["error"]["code"] == "invalid_argument"
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    key = accounts.issue_mcp_key("alice", scope="analysis.preview")["key"]
    tool, = mcp_server.tool_definitions(account=accounts.verify_mcp_key(key))
    assert "expanded" not in tool.input_schema["properties"]
    limited = mcp_server.dispatch_tool(tmp_path, key, "analysis.preview", {"capsule": capsule})
    assert limited == alice.cli("preview", capsule=capsule)
    assert not any("documentation" in op or "validation" in op for op in limited["operators"])
    denied = mcp_server.dispatch_tool(tmp_path, key, "analysis.preview", {"capsule": capsule, "expanded": True})
    assert denied["error"]["code"] == "scope_denied"
