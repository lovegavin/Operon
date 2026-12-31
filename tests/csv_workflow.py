"""Shared CSV branch, capsule and cross-system checks under docs/protocol/capsule-run.md."""

import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys

from operonsi import analysis
from operonsi.capsules import exchange, frozen, interpreter, validation
from operonsi.libraries import install_library, uninstall_library
from runtime_assets import install
from scripts.build_operator_runtime import SHA256, runtime_declaration
from test_classification_graph import _missing_runtime
from test_influence_graph import check_csv


def csv_text(form):
    assert form["dims"] == ["sample", "feature"]
    columns = form["labels"]["feature"]
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["sid", *sorted(columns, key=columns.get)])
    for key, row in zip(form["info"]["sid"], form["data"], strict=True):
        writer.writerow([key, *row])
    return stream.getvalue()


def check_run(graph, case, record, fixture, verify, *, counts=False):
    assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
    assert record["revision"] == analysis._digest(graph)
    assert record["result_sha256"] == analysis._digest(record["result"])
    assert record["file_sha256"].keys() == record["result"].keys() == graph["outputs"].keys()
    values, deviations = {}, {}
    for step, node in zip(record["steps"], graph["nodes"], strict=True):
        assert step["status"] == "succeeded" and step["operator"] == node["operator"] and step["id"] == node["id"]
        assert step["port_sha256"] == {port: analysis._digest(v) for port, v in step["outputs"].items()}
        values[node["id"]] = step["outputs"]
    branches = [node for node in graph["nodes"] if node["id"] in graph["outputs"]]
    assert len(branches) == len(graph["outputs"])
    for node in branches:
        name = node["id"]
        original = fixture(name, case)[0]["form"]
        form = values[node["inputs"]["form"].split(".")[0]]["form"]
        info = dict(sid=original["info"]["sid"], missing_code=None)
        if counts:
            info["representation"] = "counts"
        assert form == dict(original, axis_info={"sample": ["sid"]}, info=info)
        check = verify(name, case, {"form": form}, node["params"], values[name])
        deviations[name] = check["deviation"]
        text = record["result"][name]
        assert values["write_" + name] == {"csv": text}
        assert sha256(text.encode()).hexdigest() == record["file_sha256"][name]
        output = values[name]["form"]
        if any(None in row for row in output["data"]):
            fields = output["labels"]["feature"]
            assert output["axis_info"] == {"sample": ["sid"]}
            header, *rows = csv.reader(StringIO(text, newline=""), strict=True)
            assert header == [*sorted(fields, key=fields.get), "sid"]
            assert [row[-1] for row in rows] == output["info"]["sid"]
            assert [[float(v) if v else None for v in row[:-1]] for row in rows] == output["data"]
        else:
            check_csv(text, output)
    return deviations


def frozen_replay(workspace, tmp_path, library, graph, raw, submitted, check, terms, export):
    assert graph["outputs"].keys() == library.METHODS.keys()
    wheel = library.build(tmp_path / "wheels")
    receipt = install_library(workspace.data, wheel)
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
            assert all(word in note for word in terms)
    blocked = _missing_runtime(workspace, cap)
    install(workspace.data)
    result = workspace.run(cap, retain_forms=True)
    deviations = check(result)
    if location := os.getenv(export):
        _export(workspace, graph, raw, result, Path(location))
    uninstall_library(workspace.data, receipt["name"], receipt["version"])
    replay = workspace.run(cap, retain_forms=True)
    assert replay == dict(result, run_id=replay["run_id"]) and result["run_id"] != replay["run_id"]
    assert workspace.result(cap, result["run_id"]) == result and path.read_bytes() == before
    assert workspace.result(cap, blocked["run_id"], include_failed=True)["record"] == blocked
    assert not list(workspace.base.parent.glob(".rt-*"))
    return validation.canonical(dict(
        capsule=cap, plan=sha256(before).hexdigest(), wheel=sha256(wheel.read_bytes()).hexdigest(),
        blocked=blocked["run_id"], blocked_steps=blocked["steps"], runtime=SHA256, run=result, replay=replay,
        deviations=deviations, acceptance=False)).decode()


def three_interfaces(analysts, official, tmp_path, library, graph, inputs, check):
    alice, _ = analysts
    for wheel in (official[0], library.build(tmp_path / "dist")):
        install_library(tmp_path / "data", wheel)
    filters = dict(library_id=library.LIBRARY["name"], library_version=library.LIBRARY["version"])
    listing = alice.cli("discover", **filters)
    assert listing == alice.http("discover", **filters) == alice.mcp("discover", **filters)
    prefix = library.LIBRARY["name"].removeprefix("operonsi-")
    assert graph["outputs"].keys() == library.METHODS.keys()
    expected = {prefix + "." + name for name in library.METHODS}
    assert {m["operator_id"] for m in listing["operators"]} == expected
    for meta, desc in zip(listing["operators"], listing["operator_descriptions"], strict=True):
        assert runtime_declaration().items() <= meta.items()
        assert desc["parameter_help"].keys() == meta["parameters"].keys()
        assert all(desc["form_info"][lang] and desc[lang] for lang in ("zh", "en"))
    revision = alice.mcp("save", graph=json.dumps(graph))["revision"]
    capsule = alice.http("build", revision=revision, inputs=json.dumps(inputs))["capsule_id"]
    records = {}
    for call in (alice.cli, alice.http, alice.mcp):
        row = call("run", capsule=capsule, retain_forms=True)
        assert row == alice.http("result", capsule=capsule, run=row["run_id"])
        records[call.__name__] = row
    assert len({r["run_id"] for r in records.values()}) == 3
    assert all(r == dict(records["cli"], run_id=r["run_id"]) for r in records.values())
    deviations = check(records["cli"])
    return validation.canonical(dict(
        acceptance=False, records=records, deviations=deviations, capsule=capsule, revision=revision)).decode()


def _export(workspace, graph, inputs, record, folder):
    cap = record["capsule_id"]
    document = workspace.export_graph(json.dumps(graph))
    draft = workspace.import_graph(document["document"])
    assert json.loads(document["document"]) == dict(graph, inputs={k: {"type": "text"} for k in inputs})
    placeholders = {k: {"type": "text", "file": f"unbound-{i}.txt"} for i, k in enumerate(sorted(inputs), 1)}
    assert draft == dict(inputs={}, graph=dict(graph, inputs=placeholders))
    files = workspace.export_capsule(cap, record["run_id"], format="operonsi")["files"]
    contents = {exchange.NAME: exchange.decode(files[exchange.NAME]["content"]),
                "record.json": files["record.json"]["content"].encode()}
    assert all(sha256(v).hexdigest() == files[k]["sha256"] for k, v in contents.items())
    contents[document["filename"]] = document["document"].encode()
    contents.update({graph["inputs"][k]["file"]: text.encode() for k, text in inputs.items()})
    contents.update({name + ".csv": text.encode() for name, text in record["result"].items()})
    assert len(contents) == 3 + len(inputs) + len(graph["outputs"])
    manifest = dict(capsule=cap, run=record["run_id"], revision=record["revision"], platform=sys.platform,
                    files={k: sha256(v).hexdigest() for k, v in contents.items()}, acceptance=False)
    contents["proof.json"] = validation.canonical(manifest)
    folder.mkdir()
    for key, raw in contents.items():
        with (folder / key).open("xb") as f:
            f.write(raw)


def cross_system(tmp_path, env, library, graph, original, check):
    folder = Path(os.environ[env])
    payload = (folder / "proof.json").read_bytes()
    assert sha256(payload).hexdigest() == os.environ[env + "_SHA256"]
    proof = json.loads(payload)
    assert {proof["platform"], sys.platform} == {"linux", "win32"}
    expected = {exchange.NAME, "record.json", graph["graph_id"] + ".opgraph"}
    expected.update(item["file"] for item in graph["inputs"].values())
    expected.update(name + ".csv" for name in library.METHODS)
    assert set(proof["files"]) == expected
    files = {k: (folder / k).read_bytes() for k in expected}
    assert proof["files"] == {k: sha256(v).hexdigest() for k, v in files.items()}
    assert original == {k: files[row["file"]].decode() for k, row in graph["inputs"].items()}
    workspace = analysis.Workspace(tmp_path / "data", {"username": "peer", "created_at": "test"})
    for lib in ("operonsi-seed", library.LIBRARY["name"]):
        assert not analysis.discover(data=workspace.data, library_id=lib)["operators"]
    raw = files[exchange.NAME]
    cap = proof["capsule"]
    assert workspace.inspect_capsule(raw)["capsule_id"] == cap and not workspace.list()["capsules"]
    assert workspace.import_capsule(raw, cap)["revision"] == proof["revision"] == analysis._digest(graph)
    install(workspace.data)
    replay = workspace.run(cap, retain_forms=True)
    deviations = check(replay)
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
    return validation.canonical(dict(
        acceptance=False, physical_devices_verified=False, platform=sys.platform,
        reference=proof, comparison=comparison, deviations=deviations, replay=replay)).decode()
