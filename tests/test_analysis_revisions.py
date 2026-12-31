"""Concurrent edits and exact reconstruction under docs/protocol/graph.md."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from operonsi import analysis, mcp_server
from operonsi.accounts import Accounts
from test_analysis_surfaces import analysts, provisioned


def _graph(name, graph_id="regional_sales"):
    graph = analysis.discover()["example"]["graph"]
    graph.update(graph_id=graph_id, name=name)
    return json.dumps(graph, ensure_ascii=False)


@pytest.mark.usefixtures('provisioned')
def test_conflict_across_entry_points_preserves_the_draft_and_earlier_capsule(analysts):
    alice, bob = analysts
    first = alice.http("save", graph=_graph("销量"))
    base = first["revision"]
    raw = json.dumps({"csv": "group,value\nA,13\nB,8\n"})
    built = alice.mcp("build", revision=base, inputs=raw)
    edited = alice.cli("save", graph=_graph("本季销量"), base_revision=base)
    draft = _graph("第一季度")
    for submit in (alice.cli, alice.http, alice.mcp):
        error = submit("save", graph=draft, base_revision=base, error="revision_conflict")
        assert error.get("detail", error.get("details")) == {
            "graph_id": "regional_sales", "base_revision": base, "current_revision": edited["revision"]}
        assert submit("show", revision=base) == first
    assert alice.mcp("save", graph=_graph("本季销量"), base_revision=base) == edited
    rows = alice.cli("list")["graphs"]
    assert len(rows) == 2
    assert [g["revision"] for g in rows if g["current"]] == [edited["revision"]]
    bob.mcp("save", graph=draft, base_revision=base, error="not_found")
    assert bob.http("list")["graphs"] == []
    alice.http("save", graph=_graph("其它", "other"), base_revision=base, error="invalid_argument")
    alice.cli("save", graph=draft, base_revision="bad", error="invalid_argument")
    final = alice.mcp("save", graph=draft, base_revision=edited["revision"])
    assert final["graph"]["name"] == "第一季度"
    assert alice.http("build", revision=base, inputs=raw) == built
    assert alice.cli("run", capsule=built["capsule_id"])["revision"] == base
    assert alice.http("build", revision=final["revision"], inputs=raw)["capsule_id"] != built["capsule_id"]


def test_competing_cli_processes_only_one_different_edit_wins(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("owner", "owner", password="Owner-Test-12345")
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPERONSI_")}
    env["PYTHONUTF8"] = "1"
    cli = [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(tmp_path), "--json"]

    def run(*args, stdin=""):
        return subprocess.run([*cli, *args], env=env, input=stdin, timeout=40, capture_output=True, encoding="utf-8")

    assert run("login", "--user", "owner", "--password-stdin", stdin="Owner-Test-12345\n").returncode == 0
    base = json.loads(run("analysis", "save", "--graph", _graph("start")).stdout)["revision"]
    gate = Barrier(4, timeout=10)

    def edit(index):
        content = _graph(f"draft-{index}")
        gate.wait()
        return run("analysis", "save", "--graph", content, "--base-revision", base)

    with ThreadPoolExecutor(max_workers=4) as workers:
        replies = list(workers.map(edit, range(4)))
    winner, = [json.loads(reply.stdout) for reply in replies if reply.returncode == 0]
    failures = [json.loads(reply.stderr)["error"] for reply in replies if reply.returncode != 0]
    assert len(failures) == 3
    assert all(item["code"] == "revision_conflict" and
               item["details"]["current_revision"] == winner["revision"] for item in failures)
    rows = json.loads(run("analysis", "list").stdout)["graphs"]
    assert {row["revision"]: row["current"] for row in rows} == {base: False, winner["revision"]: True}


def test_invalid_batch_does_not_replace_an_index_or_save_any_of_its_nodes(tmp_path):
    ws = analysis.Workspace(tmp_path, {"username": "reader", "created_at": "test"})
    original = ws.save(_graph("first"))
    revision = original["revision"]
    before = ws.list()
    graph = json.loads(_graph("draft"))
    graph["nodes"][-1]["inputs"]["groups"] = "missing.port"
    with pytest.raises(analysis.AnalysisError, match="missing|unknown"):
        ws.save(json.dumps(graph), base_revision=revision)
    assert ws.list() == before
    path, = (ws.graphs / "current").iterdir()
    path.write_bytes(b"{}")
    with pytest.raises(analysis.AnalysisError) as exc:
        ws.save(_graph("replacement"), base_revision=revision)
    assert exc.value.code == "integrity_error"
    assert ws.show(revision) == original
    assert len(list(ws.graphs.glob("*.json"))) == 1
    assert ws.build(revision, '{"csv":"group,value\\nA,1"}')["revision"] == revision


@pytest.mark.usefixtures('provisioned')
def test_retired_shortcut_cannot_select_a_template_over_an_edited_revision(analysts):
    alice, _ = analysts
    manual = alice.http('save', graph=_graph('我的计算图', 'grouped_csv'), create_only=True)
    base = manual['revision']
    assert 'analysis__group' not in mcp_server.INSTRUCTIONS
    assert 'analysis.group' not in {spec.command.id for spec in mcp_server.tool_definitions()}
    for read in (alice.cli, alice.mcp, alice.http):
        assert read('show', revision=base) == manual
        assert read('list')['capsules'] == []
        rows = read('list')['graphs']
        assert [g['revision'] for g in rows if g['current']] == [base]
    for draft in (alice.cli, alice.http, alice.mcp):
        draft('draft', graph=_graph('模板', 'grouped_csv'), error='revision_conflict')
        assert alice.cli('show', revision=base) == manual
    changed = alice.mcp('save', graph=_graph('继续编辑', 'grouped_csv'), base_revision=base)
    assert changed['revision'] != base and alice.cli('show', revision=base) == manual
