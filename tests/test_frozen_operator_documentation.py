"""Exercise Markdown snapshots from docs/protocol/capsule.md across construction and replay."""

from hashlib import sha256
import json
from pathlib import Path
import re

import pytest
from historical_capsule import seed_250_plan
from runtime_assets import install

from operonsi import _form_info, analysis, operator_help
from operonsi.capsules import documentation, exchange, frozen, interpreter
from operonsi.libraries import uninstall_library
from scripts.build_official_library import LIBRARY
from test_frozen import repack
from test_official_form_formats import _node, official, workspace


def _build(workspace, graph_id="notes"):
    nodes = [_node("read_table", "input.a", format="csv_no_header", column_names="id,x,n",
                   info_columns="id,x", columns="n"),
             dict(_node("read_table", "input.b", format="csv_header", info_columns='"spot","batch,name"'),
                  id="other"),
             _node("rank_transform", "read_table.form", method="dense"),
             _node("to_csv", "rank_transform.form"),
             _node("describe", "other.form")]
    graph = dict(graph_id=graph_id, nodes=nodes,
                 inputs={k: dict(type="text", file=k + ".csv") for k in "ab"},
                 outputs={"csv": "to_csv.csv"})
    raw = {"a": "001,3,8\n002,4,6\n", "b": 'spot,"batch,name",n\nprivate-spot,A,3\n'}
    revision = workspace.save(json.dumps(graph))["revision"]
    cap = workspace.build(revision, json.dumps(raw))["capsule_id"]
    return json.loads((workspace.capsules / cap / "plan.json").read_bytes())


def _snapshots(plan):
    graph, _, operators = frozen.verify(plan, check_operators=interpreter.check_trusted)
    preview = frozen.describe_verified(plan, graph, operators)
    return {o["operator_id"].removeprefix("operonsi-seed."): o["documentation"] for o in preview["operators"]}


def test_frozen_markdown_matches_reviewed_help_and_data_flow(workspace, record_property):
    plan = _build(workspace)
    notes = _snapshots(plan)
    assert set(notes) == {"read_table", "rank_transform", "to_csv", "describe"}
    rows = (Path(__file__).resolve().parents[1] / "docs/protocol/form-info.md").read_text(encoding="utf-8")
    official_rows = {line.split("`")[1]: line for line in rows.splitlines() if line.startswith("| `")}
    help_by_name = {row["operator_id"]: row for row in analysis.discover(data=workspace.data)["operator_descriptions"]}
    axes = {k for k, definition in _form_info.catalog().items() if definition["axis"] is not None}
    proof = {}
    for name, note in notes.items():
        operator_id = "operonsi-seed." + name
        key = (LIBRARY["name"], LIBRARY["version"], operator_id)
        path = "operators/" + analysis._digest(key) + "/operator.md"
        text = plan["files"][path]
        assert note == dict(path=path, markdown=text, bytes=len(text.encode()),
                            sha256=sha256(text.encode()).hexdigest())
        assert plan["manifest"][path] == note["sha256"]
        assert text.startswith(f"# `{key[0]}@{key[1]}:{key[2]}`\n")
        assert "private-spot" not in text and "batch,name" not in text and "def run(" not in text
        for locale in ("zh", "en"):
            assert help_by_name[operator_id][locale] in text
            assert help_by_name[operator_id]["form_info"][locale] in text
        lines = [line for line in text.splitlines() if line.startswith("| `")]
        names = {line.split("`")[1] for line in lines}
        assert lines == [official_rows[key] for key in sorted(names)]
        # Neither x nor spot is used with a spatial meaning in this graph.
        assert not names & axes
        assert "missing_code" in names and "id" not in names
        if name == "read_table":
            assert "representation" in names and "representation=counts" in text
        if name == "describe":
            assert "representation" not in names
        if name == "rank_transform":
            assert {"method", "normal_score", "transform"} <= names
        if name == "to_csv":
            assert "CSV omits" in text
            assert {"transform", "normal_score", "method", "representation"} <= names
        proof[operator_id] = dict(path=path, sha256=note["sha256"], bytes=note["bytes"], keywords=sorted(names))
    record_property("operator_documents", json.dumps(dict(capsule=plan["capsule_id"], notes=proof)))


def test_changed_dictionary_affects_new_build_only(workspace, monkeypatch, record_property):
    install(workspace.data)
    plan = _build(workspace)
    renamed = _build(workspace, graph_id="renamed")
    catalog = _form_info.catalog()
    catalog["spot"]["zh"] = "无关领域定义，测试专用。"
    monkeypatch.setattr(_form_info, "catalog", lambda: catalog)
    assert _build(workspace) == plan
    catalog["method"]["zh"] = "后续说明，测试专用。"
    updated = _build(workspace)
    assert updated["capsule_id"] != plan["capsule_id"]
    changed = {k for k, v in updated["manifest"].items() if v != plan["manifest"][k]}
    notes = _snapshots(plan)
    assert changed == {notes[name]["path"] for name in ("rank_transform", "to_csv")}
    old = seed_250_plan(*frozen.verify(plan))
    uninstall_library(workspace.data, LIBRARY["name"], LIBRARY["version"])

    def forbidden(*args, **kwargs):
        pytest.fail("Reading a plan must not consult a current description or word list")

    monkeypatch.setattr(_form_info, "catalog", forbidden)
    monkeypatch.setattr(operator_help, "reviewed", forbidden)
    monkeypatch.setattr(documentation, "build", forbidden)
    monkeypatch.setattr(analysis, "_catalog", forbidden)
    # A pre-runtime plan is readable in place. It cannot be exchanged or executed.
    old_id = old["capsule_id"]
    original = analysis._encode(old)
    archived = exchange.pack(original)
    for action in (lambda: workspace.inspect_capsule(archived), lambda: workspace.import_capsule(archived, old_id)):
        with pytest.raises(analysis.AnalysisError) as denied:
            action()
        assert denied.value.code == "invalid_plan" and not (workspace.capsules / old_id).exists()
    path = workspace.capsules / old_id / "plan.json"
    analysis._publish(path, old)
    preview = workspace.preview(old_id, expanded=True)
    assert preview["run_supported"] is False and len(preview["missing_python_runtime"]) == 4
    assert all("documentation" not in op and "validation" not in op for op in preview["operators"])
    assert "operator_documentation" not in workspace.preview(old_id)["includes"]
    with pytest.raises(analysis.AnalysisError) as denied:
        workspace.export_capsule(old_id)
    assert denied.value.code == "invalid_plan"
    with pytest.raises(analysis.AnalysisError) as denied:
        workspace.run(old_id)
    assert denied.value.code == "invalid_plan" and not (path.parent / "runs").exists()
    assert path.read_bytes() == original and workspace.preview(old_id, expanded=True) == preview
    proofs = []
    for item in (plan, updated, renamed):
        cap = item["capsule_id"]
        data = analysis._encode(item)
        package = exchange.pack(data)
        inspected = workspace.inspect_capsule(package)
        docs = [op["documentation"]["markdown"] for op in inspected["operators"]]
        assert sum("后续说明" in text for text in docs) == (2 if item is updated else 0)
        workspace.import_capsule(package, cap)
        assert "operator_documentation" in workspace.preview(cap)["includes"]
        assert workspace.preview(cap, expanded=True) == inspected
        run = workspace.run(cap)
        assert run["status"] == "succeeded" and "001" in run["result"]["csv"]
        assert workspace.export_capsule(cap)["files"][exchange.NAME] == exchange.attachment(data)
        assert workspace.preview(cap, expanded=True) == inspected
        proofs.append(dict(capsule=cap, revision=run["revision"], run=run["run_id"],
                           plan_sha256=sha256(data).hexdigest(), result_sha256=run["result_sha256"],
                           descriptions=sum("documentation" in op for op in inspected["operators"])))
    assert len({row["capsule"] for row in proofs}) == len({row["run"] for row in proofs}) == 3
    assert len({row["revision"] for row in proofs}) == 2
    assert len({row["result_sha256"] for row in proofs}) == 1
    record_property("keyword_change", json.dumps(proofs))


@pytest.mark.parametrize("case", [
    "digest", "partial", "swap", "extra", "alias", "empty", "control", "conflict", "duplicate",
    "missing_referenced", "wrong_identity", "no_table",
])
def test_incomplete_or_inconsistent_document_is_rejected_before_import(workspace, case):
    plan = _build(workspace)
    notes = _snapshots(plan)
    files = dict(plan["files"])
    path = notes["rank_transform"]["path"]
    text = files[path]
    row, = re.findall(r"^\| `missing_code` .*", text, re.MULTILINE)
    if case == "digest":
        files[path] = text + "Edited\n"
    elif case == "partial":
        del files[path]
    elif case == "swap":
        other = notes["describe"]["path"]
        files[path], files[other] = files[other], text
    elif case in ("extra", "alias"):
        files["operators/unused/operator.md" if case == "extra" else path.replace("operator.md", "./operator.md")] = text
    elif case == "empty":
        files[path] = ""
    elif case == "control":
        files[path] = text.replace("rank", "rank\x00")
    elif case == "conflict":
        files[path] = text.replace(row, row.replace("Missing value", "Different value"))
    elif case == "duplicate":
        files[path] = text + row + "\n"
    elif case == "missing_referenced":
        files[path] = text.replace(row + "\n", "")
    elif case == "wrong_identity":
        files[path] = text.replace("operonsi-seed.rank_transform", "operonsi-seed.missing")
    else:
        files[path] = text.split("| Key |")[0]
    assert files != plan["files"]
    bad = dict(plan, files=files) if case == "digest" else repack(files)
    with pytest.raises(ValueError):
        frozen.verify(bad)
    with pytest.raises(analysis.AnalysisError) as rejected:
        workspace.inspect_capsule(exchange.pack(analysis._encode(bad)))
    assert rejected.value.code == "invalid_plan"
    assert [p.name for p in workspace.capsules.iterdir()] == [plan["capsule_id"]]


def test_incomplete_review_cannot_publish_a_new_plan(workspace, monkeypatch):
    catalog = _form_info.catalog()
    del catalog["method"]
    monkeypatch.setattr(_form_info, "catalog", lambda: catalog)
    with pytest.raises(analysis.AnalysisError, match="Missing operator keyword definition") as error:
        _build(workspace)
    assert error.value.code == "build_failed"
    assert not workspace.capsules.exists()


def test_original_annotations_round_trip_without_becoming_keywords(workspace, record_property):
    fields = "标识,处理组,采集地点,total"
    raw = "001,甲,广州,未统计,7\n1,乙,北京,未统计,8\n"
    nodes = [_node("read_table", "input.raw", format="csv_no_header", info_columns=fields,
                   column_names=fields + ",value"),
             _node("to_csv", "read_table.form")]
    graph = dict(graph_id="roundtrip", nodes=nodes, inputs={"raw": dict(file="data.csv", type="text")},
                 outputs={"written": "to_csv.csv"})
    revision = workspace.save(json.dumps(graph))["revision"]
    cap = workspace.build(revision, json.dumps({"raw": raw}))["capsule_id"]
    plan = json.loads((workspace.capsules / cap / "plan.json").read_bytes())
    notes = _snapshots(plan)
    assert notes.keys() == {"read_table", "to_csv"}
    assert not _form_info.catalog().keys() & {"处理组", "采集地点", "标识"}
    for note in notes.values():
        assert not any(field in note["markdown"] for field in ("处理组", "采集地点", "广州", "未统计", "`total`"))
    install(workspace.data)
    run = workspace.run(cap, retain_forms=True)
    reread = dict(graph_id="reread", nodes=[_node("read_table", "input.raw", format="csv_header", info_columns=fields)],
                  inputs=graph["inputs"], outputs={})
    again = workspace.save(json.dumps(reread))["revision"]
    other = workspace.build(again, json.dumps({"raw": run["result"]["written"]}))["capsule_id"]
    readback = workspace.run(other, retain_forms=True)
    assert readback["result"] == {} and cap != other
    restored = readback["steps"][0]["outputs"]["form"]
    assert restored == run["steps"][0]["outputs"]["form"]
    assert restored["info"] == {"missing_code": None, "标识": ["001", "1"], "处理组": ["甲", "乙"],
                                "采集地点": ["广州", "北京"], "total": ["未统计", "未统计"]}
    record_property("format_only_columns", json.dumps(dict(
        capsule=cap, run=run["run_id"], info=restored["info"], result_sha256=run["result_sha256"],
        documents=len(notes), reread_capsule=other, reread_run=readback["run_id"]), ensure_ascii=False))


def test_changed_source_cannot_claim_reviewed_operator_help(workspace):
    plan = _build(workspace)
    graph, inputs, operators = frozen.verify(plan)
    key = next(k for k in operators if k[2].endswith(".rank_transform"))
    metadata, source = operators[key]
    operators[key] = (metadata, source + "\n# different implementation\n")
    with pytest.raises(ValueError, match="validation evidence"):
        frozen.freeze(graph, inputs, operators)
    note = documentation.build(graph, operators)[key]
    assert "Keyword usage has not been reviewed" in note
    assert "info.transform=rank" not in note
    changed = repack({**plan["files"], frozen._operator_dir(key) + "/operator.py": operators[key][1]})
    with pytest.raises(ValueError, match="unapproved operator source"):
        frozen.verify(changed, check_operators=interpreter.check_trusted)


def test_frozen_writers_disclose_display_loss_and_count_type(tmp_path, record_property):
    from xml.etree import ElementTree

    ws = analysis.Workspace(tmp_path / "data", {"username": "alice", "created_at": "test"})
    label = "long sample label"
    raw = f"group,value\nA,1.0000000000004\nB,1.0000000000003\n{label},1e-12\n"
    install(ws.data)
    revision = ws.save(json.dumps(analysis._group_graph("group", "value")))["revision"]
    capsule = ws.build(revision, json.dumps({"csv": raw}))["capsule_id"]
    run = ws.run(capsule)
    notes = _snapshots(json.loads((ws.capsules / run["capsule_id"] / "plan.json").read_bytes()))
    groups = run["steps"][0]["outputs"]["groups"]
    assert [g["mean"] for g in groups] == [1.0000000000004, 1.0000000000003, 1e-12]
    assert all(type(g["count"]) is int for g in groups)
    assert run["result"]["report"].count("合计 1，均值 1。") == 2
    bars = ElementTree.fromstring(run["result"]["chart"]).findall("{*}g")
    assert [bar.find("{*}title").text for bar in bars[:2]] == ["A: 1", "B: 1"]
    assert bars[2].find("{*}title").text.startswith(label)
    assert bars[2].find("{*}text").text.endswith("…")
    assert float(bars[2].find("{*}rect").get("width")) == 0
    for op in ("chart.bar", "report.summary"):
        text = notes[op]["markdown"]
        assert all(word in text for word in ("12 位有效数字", "12 significant digits", "JSON", "groups"))
    chart = notes["chart.bar"]["markdown"]
    assert all(word in chart for word in ("截短", "零宽", "truncated", "zero width"))
    report = notes["report.summary"]["markdown"]
    assert all(word in report for word in ("正整数", "positive integer", "1.0", "table.group", "table.m49_region"))
    record_property("writer_display", json.dumps(dict(
        capsule=run["capsule_id"], run=run["run_id"], groups=groups, files=run["file_sha256"],
        descriptions={k: v["sha256"] for k, v in notes.items()})))


def test_reference_reader_freezes_csv_layout_and_label_limits(workspace, tmp_path):
    from operonsi.libraries import install_library
    from scripts import build_spatial_library as spatial

    install_library(workspace.data, spatial.build(tmp_path / "spatial"))
    ref = dict(library_id=spatial.LIBRARY["name"], library_version=spatial.LIBRARY["version"],
               operator_id="spatial.read_reference")
    node = dict(id="labels", operator=ref, inputs={"text": "input.raw"}, params={})
    graph = dict(graph_id="reference", nodes=[node], outputs={},
                 inputs={"raw": dict(type="text", file="reference.csv")})
    revision = workspace.save(json.dumps(graph))["revision"]
    cap = workspace.build(revision, json.dumps({"raw": "spot,label\n001,A\n1,\n"}))["capsule_id"]
    notes = _snapshots(json.loads((workspace.capsules / cap / "plan.json").read_bytes()))
    text = notes["spatial.read_reference"]["markdown"]
    assert all(word in text for word in ("spot,label", "表头", "header", "10,000", "1 to 10"))
    install(workspace.data)
    actual = workspace.run(cap, retain_forms=True)["steps"][0]["outputs"]["form"]
    assert actual["info"]["spot"] == ["001", "1"] and actual["data"] == [[0], [None]]
    wrong = workspace.build(revision, json.dumps({"raw": "id,label\n001,A\n1,\n"}))["capsule_id"]
    with pytest.raises(analysis.AnalysisError, match="spot,label") as error:
        workspace.run(wrong)
    assert error.value.code == "step_failed"
