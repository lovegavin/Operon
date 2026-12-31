"""Exercise the frozen sources and connected ports in docs/protocol/{operator,capsule-run}.md."""

from hashlib import sha256
import json
import shutil

import pytest

from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.capsules import frozen, interpreter, sources
from operonsi.graphs.bindings import _identity
from operonsi.libraries import install_library, uninstall_library
from scripts import build_official_library as official, build_spatial_library as spatial
from test_analysis_named_outputs import _supply
from test_official_form_formats import _node
from test_spatial_capsule import graph


@pytest.mark.parametrize("package,entry,dependency", [
    (official, "to_csv", "from read_table import run"),
    (official, "read_table", "from runtime.slot import Context"),
    (official, "zscore", "from .shared import scale"),
    (official, "min_max_scale", "import zscore"),
    (official, "softmax", "from min_max_scale import _matrix"),
    (official, "impute", "from src.core import Form"),
    (spatial, "smooth", "import neighbors"),
    (spatial, "partition", "from importlib import import_module\nimport_module('shared_math')"),
])
def test_official_build_rejects_operator_coupling(tmp_path, monkeypatch, package, entry, dependency):
    private = shutil.copytree(package.SOURCES, tmp_path / "src")
    monkeypatch.setattr(package, "SOURCES", private)
    path = private / (entry + ".py")
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\nif False:\n    " + dependency.replace("\n", "\n    ") + "\n")
    with pytest.raises(ValueError, match=entry + r"\.py: operator must run independently"):
        package.build(tmp_path / "dist")
    assert not list((tmp_path / "dist").iterdir())


def test_each_frozen_operator_runs_with_only_its_own_source_and_declared_assets(tmp_path, monkeypatch, record_property):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("alice", "owner", password="Alice-Test-12345")
    ws = analysis.Workspace(tmp_path / "data", accounts.list(only="alice")[0])
    for package in (official, spatial):
        install_library(ws.data, package.build(tmp_path / "dist"))
    selected = {_identity(meta) for meta in analysis.discover(data=ws.data)["operators"]}
    spec = graph(annotated=True, writer=True, clusters=2)
    raw = dict(counts=("spot,row,col,x,y,total,a,b\n"
                       "001,0,0,10,2,100,8,0\n1,0,2,13,2,200,16,0\n"
                       "s2,1,9,20,4,100,0,8\ns3,1,11,24,4,100,0,8\n"),
               reference="spot,label\ns3,B\n001,A\n1,\ns2,B\n", csv="area,value\n002,1\n142,2\n002,3\n")
    raw["table"] = "001,2,1\n1,,5\n007,6,3\n"
    matrix = dict(graph_id="measures", inputs={"table": {"file": "data.csv", "type": "text"}},
                  nodes=[_node("read_table", "input.table", format="csv_no_header",
                               column_names="id,x,y", info_columns="id"),
                         _node("impute", "read_table.form", method="median", dim="feature"),
                         _node("min_max_scale", "impute.form", dim="sample"),
                         _node("softmax", "min_max_scale.form")],
                  outputs={})
    for name in ("describe", "log_transform", "missing", "rank_transform", "robust_scale",
                 "transpose", "winsorize", "zscore"):
        params = {"dim": "sample"} if name == "missing" else {}
        matrix["nodes"].append(_node(name, "impute.form", **params))
    literal = analysis._group_graph("area", "value")
    literal.update(nodes=literal["nodes"][:1], outputs={})
    cases = []
    for document in (spec, analysis._region_graph("area", "value"), matrix, literal):
        saved = ws.save(json.dumps(document))
        inputs = {name: raw[name] for name in document["inputs"]}
        cap = ws.build(saved["revision"], json.dumps(inputs))["capsule_id"]
        if required := ws.assets(capsule=cap)["files"]:
            ws.link(_supply(tmp_path, "alice", required[0]), capsule=cap)
        cases.append((cap, inputs))
    for package in (official, spatial):
        uninstall_library(ws.data, package.LIBRARY["name"], package.LIBRARY["version"])
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "absent")
    assert not analysis.discover(data=ws.data)["operators"]
    proofs = [_verify_sources(ws, tmp_path, cap, inputs) for cap, inputs in cases]
    keys = [_identity(item["operator"]) for proof in proofs for item in proof["operators"]]
    assert set(keys) == selected
    assert len(keys) == len(selected) + 1
    assert keys.count(_identity(matrix["nodes"][0]["operator"])) == 2
    spatial_run, regions, measures, codes = [
        ws.result(cap, proof["run"]) for (cap, _), proof in zip(cases, proofs, strict=True)]
    assert spatial_run["result"].keys() == {"domains_csv"}
    metrics = next(s["outputs"]["summary"] for s in spatial_run["steps"] if s["id"] == "evaluate")
    assert metrics["ari"] == 1 and metrics["evaluated"] == 3 and metrics["unlabeled"] == 1
    assert regions["result"].keys() == {"chart", "report"}
    assert regions["steps"][0]["outputs"]["groups"] == [
        {"group": "Africa", "count": 2, "sum": 4, "mean": 2},
        {"group": "Asia", "count": 1, "sum": 2, "mean": 2}]
    assert codes["result"] == measures["result"] == {}
    assert codes["steps"][0]["outputs"]["groups"] == [
        {"group": "002", "count": 2, "sum": 4, "mean": 2},
        {"group": "142", "count": 1, "sum": 2, "mean": 2}]
    forms = {step["id"]: step["outputs"]["form"] for step in measures["steps"]}
    assert forms["min_max_scale"]["data"] == [[0, 0], [0.5, 1], [1, 0.5]]
    assert forms["softmax"]["info"]["id"] == ["001", "1", "007"]
    assert forms["softmax"]["data"][0] == [0.5, 0.5]
    record_property("independent_sources", json.dumps(dict(
        installed_during_execution=False, acceptance=False, count=len(selected), steps=len(keys), capsules=proofs)))


def _verify_sources(ws, tmp_path, cap, raw):
    plan = ws.capsules / cap / "plan.json"
    before = plan.read_bytes()
    ordered, inputs, operators = frozen.verify(json.loads(before))
    assert inputs == raw and len(operators) == len(ordered["nodes"])
    actual = ws.run(cap, retain_forms=True)
    assert actual["status"] == "succeeded"
    assert not list((ws.base / "cache").iterdir())

    # Replay in reverse order with recorded inputs, in a fresh working directory per invocation.
    values = {"input." + key: value for key, value in inputs.items()}
    for step in actual["steps"]:
        values.update({step["id"] + "." + key: value for key, value in step["outputs"].items()})
    evidence = []
    pairs = list(zip(ordered["nodes"], actual["steps"], strict=True))
    for node, step in reversed(pairs):
        key = _identity(node["operator"])
        meta, source = operators[key]
        assert node["id"] == step["id"] and node["operator"] == step["operator"]
        assert type(source) is str and sha256(source.encode()).hexdigest() == step["source_sha256"]
        assert sources.collect("entry.py", {"entry.py": source}, assets=meta["assets"]) == source
        interpreter.check_trusted({key: (meta, source)})
        args = {port: values[ref] for port, ref in node["inputs"].items()}
        folder = tmp_path / (ordered["graph_id"] + "-" + node["id"])
        env = interpreter._prepare(folder, meta, ws.data)
        mounts = {item["mount"]: item["selector"]["sha256"] for item in meta["assets"]}
        assert {p.name: sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()} == mounts
        outputs = interpreter._run(env, (meta, source), args, node["params"])
        assert outputs.keys() == meta["outputs"].keys()
        assert outputs == step["outputs"] and analysis._digest(outputs) == step["outputs_sha256"]
        assert step["port_sha256"] == {name: analysis._digest(value) for name, value in outputs.items()}
        evidence.append(dict(operator=node["operator"], source=step["source_sha256"], assets=mounts,
                             inputs=analysis._digest(args), outputs=step["outputs_sha256"]))
    assert plan.read_bytes() == before
    return dict(capsule=cap, run=actual["run_id"], operators=evidence)
