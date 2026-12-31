"""Portable graph files never carry local input names or paths."""

import json
from uuid import uuid4

import pytest

from operonsi import analysis
from operonsi.graphs import exchange
from runtime_assets import install
from test_analysis_surfaces import analysts


def _upload_graph(analyst, document):
    response = analyst.client.post(
        "/api/workspace/upload", headers={"Authorization": "Bearer " + analyst.api_key},
        params={"directory": "~/graphs/", "name": uuid4().hex + ".opgraph"}, content=document.encode(),
    )
    assert response.status_code == 201, response.text
    return response.json()["path"]


def graph():
    value = analysis._group_graph("treatment", "measurement")
    value["inputs"]["csv"]["file"] = "private-local-name.csv"
    return value


def _add_writers(source, count):
    writer = source["nodes"][-1]
    extra = count - len(source["nodes"])
    source["nodes"].extend({**writer, "id": f"writer{i:02d}"} for i in range(extra))


def test_opgraph_roundtrip_exports_only_logical_input_names(tmp_path):
    original = graph()
    raw = exchange.export_document(original)
    document = json.loads(raw)
    assert document["inputs"] == {"csv": {"type": "text"}}
    assert b"private-local-name.csv" not in raw
    assert b"/home/" not in raw and b"C:\\" not in raw

    imported = exchange.import_document(raw)
    assert imported["inputs"] == {"csv": {"type": "text", "file": "unbound-1.txt"}}
    saved = analysis.Workspace(tmp_path / "data", {"username": "reader", "created_at": "fixture"}).save(
        json.dumps(imported, ensure_ascii=False))
    assert saved["graph"]["nodes"] == original["nodes"]
    assert saved["graph"]["outputs"] == original["outputs"]
    workspace = analysis.Workspace(tmp_path / "data", {"username": "reader", "created_at": "fixture"})
    capsule = workspace.build(saved["revision"], json.dumps({"csv": "treatment,measurement\na,3\n"}))
    with pytest.raises(analysis.AnalysisError) as missing:
        workspace.run(capsule["capsule_id"])
    assert missing.value.code == "environment_failed"
    failed_id = missing.value.details["run_id"]
    failed = workspace.result(capsule["capsule_id"], failed_id, include_failed=True)["record"]
    assert failed["error"]["reason"] == "asset_not_found"
    assert failed["steps"] == [] and "result" not in failed
    install(workspace.data)
    result = workspace.run(capsule["capsule_id"])
    assert result["status"] == "succeeded"
    assert result["run_id"] != failed_id
    assert workspace.result(capsule["capsule_id"], failed_id, include_failed=True)["record"] == failed


@pytest.mark.parametrize("raw", [
    b'{"graph_id":"g","graph_id":"other","inputs":{},"nodes":[],"outputs":{}}',
    b'{"graph_id":"g","inputs":{"csv":{"type":"text","path":"/private/data.csv"}},"nodes":[],"outputs":{}}',
    b'{"graph_id":"g","inputs":{"../csv":{"type":"text"}},"nodes":[],"outputs":{}}',
    b'{"graph_id":"g","inputs":{"csv":{"type":"text"}},"nodes":[],"outputs":{},"source":"/private"}',
])
def test_opgraph_rejects_duplicate_keys_paths_and_unexpected_fields(raw):
    with pytest.raises(ValueError):
        exchange.import_document(raw)


def test_opgraph_rejects_cycles_and_pathlike_output_names():
    document = json.loads(exchange.export_document(graph()))
    document["nodes"][0]["inputs"]["csv"] = "chart.svg"
    with pytest.raises(ValueError, match="acyclic"):
        exchange.import_document(json.dumps(document))
    document = json.loads(exchange.export_document(graph()))
    document["outputs"]["../private"] = document["outputs"].pop("chart")
    with pytest.raises(ValueError):
        exchange.import_document(json.dumps(document))


def test_opgraph_is_bounded_and_utf8_only():
    with pytest.raises(ValueError, match="size"):
        exchange.import_document(b" " * (exchange.MAX_GRAPH + 1))
    with pytest.raises(UnicodeDecodeError):
        exchange.import_document(b"\xff")


def test_workspace_graph_names_are_not_paths():
    value = graph()
    value["inputs"]["csv"]["file"] = "../private.csv"
    with pytest.raises(ValueError):
        exchange.export_document(value)


def test_opgraph_shared_command_exchange_roundtrip(analysts):
    alice, _ = analysts
    original = graph()
    source = json.dumps(original, ensure_ascii=False, separators=(",", ":"))
    exported = alice.cli("export-graph", graph=source)
    assert exported == alice.http("export-graph", graph=source)
    assert exported == alice.mcp("export_graph", graph=source)
    assert exported["filename"] == "grouped_csv.opgraph"
    assert json.loads(exported["document"])["inputs"] == {"csv": {"type": "text"}}
    assert "private-local-name.csv" not in exported["document"]

    path = _upload_graph(alice, exported["document"])
    imported = alice.cli("import-graph", source_path=path)
    assert imported == alice.http("import-graph", source_path=path)
    assert imported == alice.mcp("import_graph", source_path=path)
    alice.cli("import-graph", document=exported["document"], error="invalid_argument")
    assert imported["graph"]["inputs"] == {"csv": {"type": "text", "file": "unbound-1.txt"}}
    assert imported["inputs"] == {}
    assert imported["graph"]["nodes"] == original["nodes"]
    rebound = imported["graph"]
    rebound["inputs"]["csv"]["file"] = "receiver-local.csv"
    saved = alice.cli("save", graph=json.dumps(rebound, ensure_ascii=False))
    assert saved["graph"]["inputs"] == {"csv": {"type": "text"}}
    assert "receiver-local.csv" not in json.dumps(saved)
    for read in (alice.http, alice.mcp):
        assert read("show", revision=saved["revision"]) == saved
        assert read("show", revision=saved["revision"], graph_inputs=True)["files"] == {}


def test_opgraph_rejects_invalid_exchange_and_supports_reserved_logical_names(analysts):
    alice, _ = analysts
    source = graph()
    source["inputs"] = {"CON": source["inputs"]["csv"]}
    source["nodes"][0]["inputs"] = {"csv": "input.CON"}
    document = exchange.export_document(source).decode()
    imported = alice.cli("import-graph", source_path=_upload_graph(alice, document))
    assert imported["graph"]["inputs"]["CON"]["file"] == "unbound-1.txt"
    assert imported["inputs"] == {}
    alice.cli("import-graph", error="invalid_graph",
              source_path=_upload_graph(alice, '{"graph_id":"g","graph_id":"bad","inputs":{},"nodes":[],"outputs":{}}'))


@pytest.mark.parametrize("issue", [
    "log_connection", "writer_connection", "form_result", "log_result", "output_alias",
    "missing_param", "invalid_param", "same_columns", "bad_version", "unknown_version",
    "bad_operator", "unused_raw", "missing_port", "extra_nodes",
])
def test_opgraph_import_export_and_save_enforce_same_bindings(tmp_path, issue):
    workspace = analysis.Workspace(tmp_path / "data", {"username": "reader", "created_at": "fixture"})
    source = graph()
    reader, chart, writer = source["nodes"]
    if issue == "log_connection":
        chart["inputs"]["groups"] = "grouped.groups"
    elif issue == "writer_connection":
        writer["inputs"]["groups"] = "chart.svg"
    elif issue == "form_result":
        source["outputs"]["bad"] = "grouped.form"
    elif issue == "log_result":
        source["outputs"]["bad"] = "grouped.groups"
    elif issue == "output_alias":
        source["outputs"]["report.txt"] = "summary.report"
    elif issue == "missing_param":
        del reader["params"]["value"]
    elif issue == "invalid_param":
        reader["params"]["group"] = True
    elif issue == "same_columns":
        reader["params"]["value"] = reader["params"]["group"]
    elif issue == "bad_version":
        reader["operator"]["library_version"] = "../bad"
    elif issue == "unknown_version":
        reader["operator"]["library_version"] = "999.999.999"
    elif issue == "bad_operator":
        reader["operator"]["operator_id"] = "missing..id"
    elif issue == "unused_raw":
        source["inputs"]["other"] = {"type": "text", "file": "unused.csv"}
    elif issue == "missing_port":
        del writer["inputs"]["groups"]
    elif issue == "extra_nodes":
        _add_writers(source, analysis.MAX_ANALYSIS_NODES + 1)
    local = json.dumps(source)
    for item in source["inputs"].values():
        del item["file"]
    for action, text in [(workspace.import_graph, json.dumps(source)), (workspace.export_graph, local),
                         (workspace.save, local)]:
        with pytest.raises(analysis.AnalysisError) as caught:
            action(text)
        assert caught.value.code == "invalid_graph"
        if issue == "extra_nodes":
            assert f"At most {analysis.MAX_ANALYSIS_NODES} nodes" in str(caught.value)
    assert not workspace.graphs.exists() and not workspace.capsules.exists()


@pytest.mark.parametrize("count", [17, analysis.MAX_ANALYSIS_NODES])
def test_opgraph_accepts_writer_fanout_up_to_the_node_limit(tmp_path, count):
    workspace = analysis.Workspace(tmp_path / "data", {"username": "reader", "created_at": "fixture"})
    source = graph()
    _add_writers(source, count)
    assert len(source["nodes"]) == count
    document = workspace.export_graph(json.dumps(source))["document"]
    imported = workspace.import_graph(document)
    assert imported["graph"]["nodes"] == source["nodes"] and imported["inputs"] == {}
    assert workspace.save(json.dumps(imported["graph"]))["graph"]["nodes"] == source["nodes"]


@pytest.mark.parametrize("graph_id", ["CON", "lpt1", "a" * 180, "b" * 260])
def test_opgraph_safe_download_does_not_change_graph_identity(tmp_path, graph_id):
    ws = analysis.Workspace(tmp_path / "data", {"username": "reader", "created_at": "fixture"})
    source = {**graph(), "graph_id": graph_id, "outputs": {"CON": "summary.report"}}
    exported = ws.export_graph(json.dumps(source))
    assert exported["filename"] == exchange.filename(graph_id)
    assert exported["filename"].startswith("graph-") and exported["filename"].endswith(".opgraph")
    assert len(exported["filename"]) <= 177
    result = ws.import_graph("\ufeff" + exported["document"])
    assert result["graph"]["graph_id"] == graph_id
    assert result["graph"]["outputs"] == source["outputs"]


@pytest.mark.parametrize("bad", ["1e500", "NaN", "Infinity", "-Infinity", r'"\ud800"'])
def test_opgraph_rejects_invalid_numbers_and_unpaired_surrogates(bad):
    document = exchange.export_document(graph()).decode()
    with pytest.raises(ValueError):
        exchange.import_document(document.replace('"measurement"', bad))


def test_opgraph_size_includes_workspace_expansion_and_counts_bom_bytes(tmp_path):
    ws = analysis.Workspace(tmp_path / "data", {"username": "reader", "created_at": "fixture"})
    source = graph()
    source["name"] += "x" * (exchange.MAX_GRAPH - len(analysis._encode(source)))
    raw = analysis._encode(source)
    assert len(raw) == exchange.MAX_GRAPH
    exported = ws.export_graph(raw.decode())
    document = exported["document"]
    assert ws.import_graph(document)["graph"]["name"] == source["name"]
    short = json.loads(raw)
    short["inputs"]["csv"]["file"] = "a"
    short["name"] += "y" * (exchange.MAX_GRAPH - len(analysis._encode(short)))
    with pytest.raises(analysis.AnalysisError, match="size"):
        ws.export_graph(analysis._encode(short).decode())
    too_big = document.replace("Grouped CSV", "Grouped CSV" + "x" * (exchange.MAX_GRAPH - len(document)))
    assert len(too_big.encode()) == exchange.MAX_GRAPH
    with pytest.raises(ValueError, match="size"):
        exchange.import_document(too_big)
    with pytest.raises(ValueError, match="size"):
        exchange.import_document("\ufeff" + document.ljust(exchange.MAX_GRAPH))
    with pytest.raises(ValueError):
        exchange.import_document("\ufeff\ufeff" + document)


def test_opgraph_rejects_non_form_edges_without_publishing_across_interfaces(analysts):
    alice, _ = analysts
    document = json.loads(exchange.export_document(graph()))
    document["nodes"][1]["inputs"]["groups"] = "grouped.groups"
    args = {"source_path": _upload_graph(alice, json.dumps(document)), "error": "invalid_graph"}
    for call, verb in [(alice.cli, "import-graph"), (alice.http, "import-graph"), (alice.mcp, "import_graph")]:
        assert "Form" in call(verb, **args)["message"]
    assert alice.cli("list") == {"graphs": [], "capsules": []}


def test_graph_exchange_numbers_use_the_same_precision_rules_as_studio(analysts, tmp_path):
    from operonsi.libraries import install_library
    from scripts.build_official_library import build
    from test_official_form_formats import _node

    alice, _ = analysts
    install_library(alice.root / "data", build(tmp_path / "dist"))
    source = dict(graph_id="numeric_precision", inputs={"table": {"type": "text", "file": "input.csv"}},
                  nodes=[_node("read_table", "input.table", format="csv_header"),
                         _node("scale_features", "read_table.form", dim="sample", max_value="TOKEN")],
                  outputs={})
    local = json.dumps(source)
    portable = exchange.export_document(source).decode()
    for token in ("9007199254740993.0", "1e-500", "1.00000000000000001", "1e500", "-1e-99999999999999999999999"):
        doc = portable.replace('"TOKEN"', token)
        raw = local.replace('"TOKEN"', token)
        path = _upload_graph(alice, doc)
        for method in (alice.cli, alice.http, alice.mcp):
            for verb, arg in (("import-graph", {"source_path": path}), ("export-graph", {"graph": raw}),
                              ("save", {"graph": raw})):
                command = verb.replace("-", "_") if method == alice.mcp else verb
                assert "significant digits" in method(command, error="invalid_graph", **arg)["message"]
    assert alice.cli("list") == {"graphs": [], "capsules": []}
    base = {}
    for token, encoded in (("5.0", "5.0"), ("-0.0", "-0.0"), ("5e-324", "5e-324"), ("1e20", "1e+20"),
                           ("9007199254740993", "9007199254740993"), ("1.00e-2", "0.01")):
        raw = local.replace('"TOKEN"', token)
        doc = alice.cli("export-graph", graph=raw)["document"]
        assert '"max_value":' + encoded in doc
        imported = alice.http("import-graph", source_path=_upload_graph(alice, doc))["graph"]
        value = imported["nodes"][1]["params"]["max_value"]
        assert json.dumps(value) == encoded
        saved = alice.mcp("save", graph=json.dumps(imported), **base)
        base = {"base_revision": saved["revision"]}
        assert json.dumps(saved["graph"]["nodes"][1]["params"]["max_value"]) == encoded


def test_opgraph_input_order_cannot_change_rebound_capsule(tmp_path):
    from test_analysis_json_stdin import _dual_graph

    ws = analysis.Workspace(tmp_path / "data", {"username": "reader", "created_at": "fixture"})
    doc = json.loads(exchange.export_document(_dual_graph()))
    content = json.dumps({"income": "门店,金额\n甲,5\n", "expense": "门店,金额\n乙,3\n"})
    bindings = {}
    for order in (["income", "expense"], ["expense", "income"]):
        doc["inputs"] = {key: doc["inputs"][key] for key in order}
        imported = ws.import_graph(json.dumps(doc))
        assert imported["inputs"] == {}
        raw = json.dumps(imported["graph"])
        saved = ws.save(raw)
        built = ws.build(saved["revision"], content)
        bindings[order[0]] = (imported, ws.export_graph(raw), saved["revision"], built["capsule_id"])
    assert bindings["income"] == bindings["expense"]
    assert len(ws.list()["capsules"]) == 1


def test_canonical_graph_size_is_checked_before_revision_and_capsule_publication(tmp_path):
    from operonsi.libraries import install_library
    from scripts.build_official_library import build
    from test_official_form_formats import _node

    ws = analysis.Workspace(tmp_path / "data", {"username": "reader", "created_at": "fixture"})
    install_library(ws.data, build(tmp_path / "dist"))
    source = dict(graph_id="size", name="图", inputs={"table": {"type": "text", "file": "local.csv"}},
                  nodes=[_node("read_table", "input.table", format="csv_header"),
                         _node("scale_features", "read_table.form", dim="sample", max_value=1e20)],
                  outputs={})
    source["name"] += "x" * (exchange.MAX_GRAPH + 1 - len(analysis._encode(source)))
    local = analysis._encode(source).replace(b"1e+20", b"1e20")
    assert len(local) == exchange.MAX_GRAPH
    for action in (ws.save, ws.export_graph, ws.draft):
        with pytest.raises(analysis.AnalysisError) as caught:
            action(local.decode())
        assert caught.value.code == "invalid_graph"
    assert not ws.graphs.exists() and not ws.capsules.exists()

    # An older root may already have saved the oversized canonical revision.
    revision = analysis._digest(source)
    ws.graphs.mkdir(parents=True)
    path = ws.graphs / (revision + ".json")
    path.write_bytes(analysis._encode(source))
    raw = json.dumps({"table": "v\n1\n2\n"})
    for action, args in ((ws.check, (revision,)), (ws.build, (revision, raw))):
        with pytest.raises(analysis.AnalysisError) as caught:
            action(*args)
        assert caught.value.code == "build_failed"
    assert not ws.capsules.exists() and ws.show(revision)["graph"] == source
    source["name"] = source["name"][:-1]
    valid = analysis._encode(source)
    assert len(valid) == exchange.MAX_GRAPH
    revision = ws.save(valid.decode())["revision"]
    assert ws.check(revision)["valid"]
    capsule = ws.build(revision, raw)["capsule_id"]
    assert ws.preview(capsule)["revision"] == revision
