"""Exercise paired tables through CSV and frozen plans under docs/protocol/capsule-run.md."""

import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys

import pytest

from operon import analysis
from operon.capsules import exchange, frozen, interpreter, validation
from operon.libraries import install_library, uninstall_library
from runtime_assets import install
from scripts import build_agreement_library as library
from scripts.build_operator_runtime import SHA256, runtime_declaration
from test_agreement_evidence import COHEN, FLEISS, Q, SQUARE, fixture, verify
from test_analysis_surfaces import analysts, provisioned
from test_classification_graph import _missing_runtime
from test_influence_graph import check_csv
from test_official_form_formats import _node, official, workspace


def table_text(name, case):
    form = fixture(name, case)[0]["form"]
    assert form["dims"] == ["sample", "feature"]
    columns = form["labels"]["feature"]
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["sid", *sorted(columns, key=columns.get)])
    for key, row in zip(form["info"]["sid"], form["data"], strict=True):
        writer.writerow([key, *row])
    return stream.getvalue()


def graph_and_inputs(case):
    nodes, writers, raw, files, outputs = [], [], {}, {}, {}
    for key, name in (("binary", Q), ("paired", COHEN), ("votes", FLEISS)):
        files[key] = dict(type="text", file=key + ".csv")
        raw[key] = table_text(name, case)
        reader = _node("read_table", "input." + key, format="csv_header", info_columns="sid", representation="counts")
        nodes.append(dict(reader, id="read_" + key))
    for name in sorted(library.METHODS):
        _, params = fixture(name, case)
        key = "paired" if name in SQUARE else "votes" if name == FLEISS else "binary"
        assert raw[key] == table_text(name, case)
        ref = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"],
                   operator_id="agreement." + name)
        nodes.append(dict(id=name, operator=ref, inputs={"form": "read_" + key + ".form"}, params=params))
        writers.append(dict(_node("to_csv", name + ".form"), id="write_" + name))
        outputs[name] = "write_" + name + ".csv"
    return dict(graph_id="agreement_" + case, nodes=nodes + writers, outputs=outputs, inputs=files), raw


def check_run(graph, case, record):
    assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
    assert record["revision"] == analysis._digest(graph)
    assert record["result_sha256"] == analysis._digest(record["result"])
    assert record["file_sha256"].keys() == record["result"].keys() == graph["outputs"].keys()
    values, deviations = {}, {}
    for step, node in zip(record["steps"], graph["nodes"], strict=True):
        assert step["status"] == "succeeded" and step["operator"] == node["operator"] and step["id"] == node["id"]
        assert step["port_sha256"] == {port: analysis._digest(v) for port, v in step["outputs"].items()}
        values[node["id"]] = step["outputs"]
    for node in graph["nodes"][3:3+len(library.METHODS)]:
        name = node["id"]
        original = fixture(name, case)[0]["form"]
        form = values[node["inputs"]["form"].split(".")[0]]["form"]
        assert form == dict(original, axis_info={"sample": ["sid"]}, info=dict(
            sid=original["info"]["sid"], missing_code=None, representation="counts"))
        check = verify(name, case, {"form": form}, node["params"], values[name])
        deviations[name] = check["deviation"]
        text = record["result"][name]
        assert values["write_" + name] == {"csv": text}
        assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
        check_csv(text, values[name]["form"])
    return deviations


def test_replay_after_uninstall_with_reordered_categories(workspace, tmp_path, record_property):
    pytest.importorskip("statsmodels.stats.inter_rater")
    wheel = library.build(tmp_path / "wheels")
    receipt = install_library(workspace.data, wheel)
    graph, raw = graph_and_inputs("reorder_rows")
    # Submit a different reader order. The saved revision is canonical by level and node ID.
    submitted = dict(graph, nodes=graph["nodes"][1:3] + graph["nodes"][:1] + graph["nodes"][3:])
    revision = workspace.save(json.dumps(submitted))["revision"]
    assert revision == analysis._digest(graph)
    cap = workspace.build(revision, json.dumps(raw))["capsule_id"]
    path = workspace.capsules / cap / "plan.json"
    before = path.read_bytes()
    plan = json.loads(before)
    saved, files, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert saved == graph and files == raw and len(ops) == 2 + len(library.METHODS)
    assets = json.loads(plan["files"]["asset-plan.json"])
    assert len(assets["entries"]) == 1 and assets["entries"][0]["sha256"] == SHA256
    assert len(assets["operators"]) == len(ops) and all(len(v) == 1 for v in assets["operators"].values())
    for key, pair in ops.items():
        assert runtime_declaration().items() <= pair[0].items()
        prefix = frozen._operator_dir(key)
        validation.check(key, pair, plan["files"][prefix + "/validation.json"].encode())
        if key[0] == library.LIBRARY["name"]:
            assert pair[1].encode() == library.source(key[2].split(".")[1])
            note = plan["files"][prefix + "/operator.md"]
            assert all(word in note for word in ("row_key", "info.representation=counts", "info.missing_code",
                                                "行标识", "row ID"))
    blocked = _missing_runtime(workspace, cap)
    install(workspace.data)
    result = workspace.run(cap, retain_forms=True)
    deviations = check_run(graph, "reorder_rows", result)
    if location := os.getenv("OPERON_AGREEMENT_EXPORT"):
        _export(workspace, graph, raw, result, Path(location))
    uninstall_library(workspace.data, receipt["name"], receipt["version"])
    replay = workspace.run(cap, retain_forms=True)
    assert replay == dict(result, run_id=replay["run_id"]) and result["run_id"] != replay["run_id"]
    assert workspace.result(cap, result["run_id"]) == result and path.read_bytes() == before
    assert workspace.result(cap, blocked["run_id"], include_failed=True)["record"] == blocked
    assert not list(workspace.base.parent.glob(".rt-*"))
    record_property("agreement_graph", validation.canonical(dict(
        capsule=cap, plan=sha256(before).hexdigest(), wheel=sha256(wheel.read_bytes()).hexdigest(),
        blocked=blocked["run_id"], blocked_steps=blocked["steps"], runtime=SHA256, run=result, replay=replay,
        deviations=deviations, acceptance=False)).decode())


@pytest.mark.usefixtures("provisioned")
def test_same_agreement_through_three_interfaces(analysts, official, tmp_path, record_property):
    pytest.importorskip("statsmodels.stats.inter_rater")
    alice, _ = analysts
    for wheel in (official[0], library.build(tmp_path / "dist")):
        install_library(tmp_path / "data", wheel)
    filters = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"])
    listing = alice.cli("discover", **filters)
    assert listing == alice.http("discover", **filters) == alice.mcp("discover", **filters)
    assert {m["operator_id"] for m in listing["operators"]} == {"agreement." + name for name in library.METHODS}
    for meta, desc in zip(listing["operators"], listing["operator_descriptions"], strict=True):
        assert runtime_declaration().items() <= meta.items()
        assert desc["parameter_help"].keys() == meta["parameters"].keys()
        assert all(desc["form_info"][lang] and desc[lang] for lang in ("zh", "en"))
    graph, inputs = graph_and_inputs("wide")
    revision = alice.mcp("save", graph=json.dumps(graph))["revision"]
    capsule = alice.http("build", revision=revision, inputs=json.dumps(inputs))["capsule_id"]
    records = {}
    for call in (alice.cli, alice.http, alice.mcp):
        row = call("run", capsule=capsule, retain_forms=True)
        assert row == alice.http("result", capsule=capsule, run=row["run_id"])
        records[call.__name__] = row
    assert len({r["run_id"] for r in records.values()}) == 3
    assert all(r == dict(records["cli"], run_id=r["run_id"]) for r in records.values())
    deviations = check_run(graph, "wide", records["cli"])
    record_property("agreement_interfaces", validation.canonical(dict(
        acceptance=False, records=records, deviations=deviations, capsule=capsule, revision=revision)).decode())


def _export(workspace, graph, inputs, record, folder):
    cap = record["capsule_id"]
    document = workspace.export_graph(json.dumps(graph))
    draft = workspace.import_graph(document["document"])
    assert json.loads(document["document"]) == dict(graph, inputs={k: {"type": "text"} for k in inputs})
    placeholders = {k: {"type": "text", "file": f"unbound-{i}.txt"} for i, k in enumerate(sorted(inputs), 1)}
    assert draft == dict(inputs={}, graph=dict(graph, inputs=placeholders))
    files = workspace.export_capsule(cap, record["run_id"], format="operon")["files"]
    contents = {exchange.NAME: exchange.decode(files[exchange.NAME]["content"]),
                "record.json": files["record.json"]["content"].encode()}
    assert all(sha256(v).hexdigest() == files[k]["sha256"] for k, v in contents.items())
    contents[document["filename"]] = document["document"].encode()
    contents.update({graph["inputs"][k]["file"]: text.encode() for k, text in inputs.items()})
    contents.update({name + ".csv": text.encode() for name, text in record["result"].items()})
    assert len(contents) == 11
    manifest = dict(capsule=cap, run=record["run_id"], revision=record["revision"], platform=sys.platform,
                    files={k: sha256(v).hexdigest() for k, v in contents.items()}, acceptance=False)
    contents["proof.json"] = validation.canonical(manifest)
    folder.mkdir()
    for key, raw in contents.items():
        with (folder / key).open("xb") as f:
            f.write(raw)


@pytest.mark.skipif(not os.getenv("OPERON_AGREEMENT_PEER"), reason="Requires a pinned opposite-system export")
def test_agreement_peer(tmp_path, record_property):
    folder = Path(os.environ["OPERON_AGREEMENT_PEER"])
    payload = (folder / "proof.json").read_bytes()
    assert sha256(payload).hexdigest() == os.environ["OPERON_AGREEMENT_PEER_SHA256"]
    proof = json.loads(payload)
    assert {proof["platform"], sys.platform} == {"linux", "win32"}
    graph, original = graph_and_inputs("reorder_rows")
    expected = {exchange.NAME, "record.json", graph["graph_id"] + ".opgraph"}
    expected.update(item["file"] for item in graph["inputs"].values())
    expected.update(name + ".csv" for name in library.METHODS)
    assert set(proof["files"]) == expected
    files = {k: (folder / k).read_bytes() for k in expected}
    assert proof["files"] == {k: sha256(v).hexdigest() for k, v in files.items()}
    assert original == {k: files[row["file"]].decode() for k, row in graph["inputs"].items()}
    workspace = analysis.Workspace(tmp_path / "data", {"username": "peer", "created_at": "test"})
    for lib in ("operon-seed", "operon-agreement"):
        assert not analysis.discover(data=workspace.data, library_id=lib)["operators"]
    raw = files[exchange.NAME]
    cap = proof["capsule"]
    assert workspace.inspect_capsule(raw)["capsule_id"] == cap and not workspace.list()["capsules"]
    assert workspace.import_capsule(raw, cap)["revision"] == proof["revision"] == analysis._digest(graph)
    install(workspace.data)
    replay = workspace.run(cap, retain_forms=True)
    deviations = check_run(graph, "reorder_rows", replay)
    assert replay["run_id"] != proof["run"] and "resume_from" not in replay
    assert all(replay["result"][k].encode() == files[k + ".csv"] for k in library.METHODS)
    comparison = workspace.compare(cap, replay["run_id"], files["record.json"].decode())
    assert comparison["match"] and comparison["result_match"] and not comparison["port_differences"]
    assert comparison["reference_run_id"] == proof["run"] and not comparison["reference_reused_steps"]
    assert not comparison["reused_steps"] and all(s["match"] for s in comparison["steps"] + comparison["outputs"])
    assert json.loads(files["record.json"])["record"]["steps"] == replay["steps"]
    assert not (workspace.capsules / cap / "runs" / (proof["run"] + ".json")).exists()
    assert all((folder / k).read_bytes() == v for k, v in files.items())
    assert (workspace.capsules / cap / "plan.json").read_bytes() == exchange.unpack(raw)
    record_property("agreement_peer", validation.canonical(dict(
        acceptance=False, physical_devices_verified=False, platform=sys.platform,
        reference=proof, comparison=comparison, deviations=deviations, replay=replay)).decode())
