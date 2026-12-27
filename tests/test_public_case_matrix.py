"""Packaged, disjoint recomputation runs under docs/protocol/{graph,capsule,capsule-run}.md."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import pytest

from operon import analysis
from operon.capsules import exchange
from operon.graphs import exchange as graphs
from runtime_assets import supply_portable
from test_analysis_exchange_flow import analysis_cli, check_reference, compare_cli
from test_codex_library_graph_live import _application, _change
from test_codex_portable_peer_live import Initiator
from test_codex_sync_recovery_live import _tables
from test_iris_table_capsule import DATA, FIELDS, TABLE_RELEASE, _graph as iris_graph
from test_official_form_formats import _node
from test_spatial_factorial import _case, _hash, _inputs, _write, seed_library, spatial_library

DATA_COMMIT = "1dcc2bf5f955cc1224a3e1307256e1fe86b68dae"
FILES = {
    "trees": (31, "7547a8a919872cf39d2e77db7a2945e1abe258e0c40e3f2482586103fa2f7948"),
    "Loblolly": (84, "8f34b7d6e2c5f1a2d620ff38df0474b95248265da768e2c276cc266b26df4130"),
    "Orange": (35, "ae9e475d82fffb74e9d1585644489e2d666b440828ca18b58b9476874c94fd38"),
    "ToothGrowth": (60, "b35e084a98731429169eb9b216c9b904e8b9ea127707b741bb8fc146354c26fe"),
    "ChickWeight": (578, "db0256706f76174732c06a29547ba3247debbbaacef488ccc255ba54fac2d703"),
    "InsectSprays": (72, "d2957ac85b1cb22230d244e0cd06f41280cd7e918a0032c8c0d7578b9f53bfe8"),
    "PlantGrowth": (30, "d1738e182d566ed045ce9a492671fc8f793ea33f42aaaa5b499b18e9438ee7fc"),
    "chickwts": (71, "f723987867327408ac455c37041ad4fb0bab2c7f3f0f18ef2e9e6f49992b8016"),
}
GROUPS = {
    "growth": [("Loblolly", "age", "height"), ("Orange", "age", "circumference"), ("ChickWeight", "Time", "weight")],
    "treatment": [("ToothGrowth", "dose", "len"), ("InsectSprays", "spray", "count"),
                  ("PlantGrowth", "group", "weight"), ("chickwts", "feed", "weight")],
}
TASKS = ("iris", "tree_traits", "growth", "treatment", "spatial_domains")
TOLERANCE = dict(group_ulp=1, svg_pixels=0.000501, decimal_display_rtol=5.01e-12, rank=0, scale=2.4e-7)


def _tree():
    reader = _node("read_table", "input.trees", format="csv_header", columns="Girth,Height,Volume",
                   info_columns="rownames")
    methods, writers = [], []
    outputs = {}
    for method, options, key in (("rank_transform", dict(method="average", normal_score=False), "ranks"),
                                 ("scale_features", dict(dim="sample"), "scaled")):
        methods.append(_node(method, "read_table.form", **options))
        writers.append(dict(_node("to_csv", method + ".form"), id=key))
        outputs[key] = key + ".csv"
    return dict(graph_id="tree_traits", inputs={"trees": {"type": "text", "file": "trees.csv"}},
                nodes=[reader, *methods, *writers], outputs=outputs)


def _groups(task):
    nodes, inputs, outputs = [], {}, {}
    for name, group, value in GROUPS[task]:
        key = name.lower()
        inputs[key] = {"type": "text", "file": name + ".csv"}
        for port, method in (("groups", "table.group"), ("svg", "chart.bar"), ("report", "report.summary")):
            identifier = key + "_" + port
            reader = port == "groups"
            binding = dict(library_id="tables", library_version=TABLE_RELEASE, operator_id=method)
            nodes.append(dict(id=identifier, operator=binding,
                              inputs={"csv": "input." + key} if reader else {"groups": key + "_groups.form"},
                              params={"group": group, "value": value} if reader else {}))
            if not reader:
                outputs[identifier] = identifier + "." + port
    return dict(graph_id=task, inputs=inputs, nodes=nodes, outputs=outputs)


def _graphs():
    cases = dict(iris=iris_graph(), tree_traits=_tree(), growth=_groups("growth"),
                 treatment=_groups("treatment"), spatial_domains=_case(2, 1))
    for task in ("iris", "growth", "treatment"):
        cases[task]["nodes"].sort(key=lambda n: ("csv" not in n["inputs"], n["id"]))
    return cases


def _raw(task):
    if task == "spatial_domains":
        return _inputs()
    if task == "iris":
        info = json.loads((DATA / "expected.json").read_bytes())["iris"]
        assert _hash(DATA / info["file"]) == info["sha256"]
        return {"iris": ",".join((*FIELDS, "species")) + "\n" + (DATA / info["file"]).read_bytes().decode()}
    base = Path(os.environ["OPERON_PUBLIC_INPUTS"])
    result = {}
    for name in (["trees"] if task == "tree_traits" else [v[0] for v in GROUPS[task]]):
        path = base / (name + ".csv")
        rows, digest = FILES[name]
        assert _hash(path) == digest
        raw = path.read_bytes().decode("utf-8")
        assert len(raw.splitlines()) == rows + 1
        result[name.lower()] = raw
    return result


def test_five_graphs_bind_ten_distinct_datasets(tmp_path):
    from operon.graphs.bindings import normalize
    from test_delivered_operator_inventory import _contents, _wheels

    catalog = {}
    for wheel in _wheels(tmp_path):
        for name, data in _contents(wheel).items():
            if name.endswith("/operator.json"):
                row = json.loads(data)
                catalog[row["library_id"], row["library_version"], row["operator_id"]] = row

    cases = _graphs()
    assert tuple(cases) == TASKS and len(set(FILES) | {"iris", "DLPFC151673"}) == 10
    assert {n for specs in GROUPS.values() for n, _, _ in specs} | {"trees"} == set(FILES)
    for task, g in cases.items():
        assert g["graph_id"] == task and normalize(g, catalog) == g
        public = json.loads(graphs.export_document(g))
        assert public["inputs"] == {k: {"type": "text"} for k in g["inputs"]}
        assert g["outputs"] and not any(n.endswith(".form") for n in g["outputs"].values())


def _verify(record, folder, task, g, raw, graph_file):
    cap = record["capsule_id"]
    assert record["status"] == "succeeded" and record["retain_forms"] and not record.get("reused_steps")
    assert "resume_from" not in record and record["revision"] == analysis._digest(g)
    assert json.loads(graph_file.read_bytes()) == json.loads(graphs.export_document(g))
    archive = (folder / exchange.NAME).read_bytes()
    plan_bytes = exchange.unpack(archive)
    plan = json.loads(plan_bytes)
    assert plan["capsule_id"] == cap and plan["manifest"]["graph.json"] == record["revision"]
    assert analysis._encode(json.loads(plan["files"]["graph.json"])) == analysis._encode(g)
    inputs = {"inputs/" + sha256(k.encode()).hexdigest() + ".txt": v for k, v in raw.items()}
    assert inputs == {k: v for k, v in plan["files"].items() if k.startswith("inputs/")}
    check_reference((folder / "record.json").read_bytes(), record)
    for step, node in zip(record["steps"], g["nodes"], strict=True):
        assert step["id"] == node["id"] and step["operator"] == node["operator"]
        assert step["status"] == "succeeded" and not step.get("reused")
        assert step["outputs_sha256"] == analysis._digest(step["outputs"])
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
    assert record["result_sha256"] == analysis._digest(record["result"])
    assert record["result"].keys() == record["file_sha256"].keys() == g["outputs"].keys()
    items = {s["id"]: s["outputs"] for s in record["steps"]}
    assert record["result"] == {n: items[k][port] for n, addr in g["outputs"].items()
                                 for k, port in [addr.split(".")]}
    return dict(task=task, capsule=cap, run=record["run_id"], revision=record["revision"],
                plan_sha256=sha256(plan_bytes).hexdigest(), inputs_sha256=analysis._digest(raw),
                graph_sha256=_hash(graph_file), capsule_file_sha256=sha256(archive).hexdigest(),
                record_sha256=_hash(folder / "record.json"), results=record["file_sha256"],
                ports={s["id"]: s["port_sha256"] for s in record["steps"]})


def _store(app, folder, task, g, raw, record, *, source=None):
    if source is None:
        analysis_cli(app, "export-graph", "--graph-stdin", "--output-dir", str(folder), stdin=analysis._encode(g))
    analysis_cli(app, "export-capsule", "--capsule", record["capsule_id"], "--run", record["run_id"],
                 "--output-dir", str(folder))
    meta = _verify(record, folder, task, g, raw, (source or folder) / (task + ".opgraph"))
    for n, address in g["outputs"].items():
        suffix = address.rsplit(".", 1)[1]
        data = record["result"][n].encode("utf-8")
        assert sha256(data).hexdigest() == meta["results"][n]
        with (folder / (n + "." + suffix)).open("xb") as stream:
            stream.write(data)
    meta.update(package=app.proof, acceptance=False)
    return meta


def _produce(app, root, task, g, raw):
    saved = analysis_cli(app, "save", "--graph-stdin", stdin=analysis._encode(g))
    assert saved["revision"] == analysis._digest(g) and saved["graph"] == g
    frozen = analysis_cli(app, "build", "--revision", saved["revision"], "--inputs-stdin", stdin=analysis._encode(raw))
    record = analysis_cli(app, "run", "--capsule", frozen["capsule_id"], "--retain-forms")
    meta = _store(app, root / task, task, g, raw, record)
    _write(root / task / "proof.json", meta)
    return [meta]


def _receive(app, root, peer, task, g, raw):
    source = peer / task
    before = {f.name: _hash(f) for f in source.iterdir()}
    ref = (source / "record.json").read_bytes()
    original = json.loads(ref)["record"]
    trail = json.loads((source / "proof.json").read_bytes())
    assert trail["package"]["platform"] == ("win32" if sys.platform == "linux" else "linux")
    assert trail["package"]["archive_sha256"] == os.environ["OPERON_TEST_PUBLIC_PEER_SHA256"]
    checked = _verify(original, source, task, g, raw, source / (task + ".opgraph"))
    assert all(trail[k] == v for k, v in checked.items())
    cap = checked["capsule"]
    archive = ("--capsule-file", str(source / exchange.NAME))
    assert analysis_cli(app, "inspect-capsule", *archive)["capsule_id"] == cap
    assert analysis_cli(app, "import-capsule", *archive, "--capsule", cap)["revision"] == checked["revision"]
    result = []
    for attempt in range(1, 4):
        record = analysis_cli(app, "run", "--capsule", cap, "--retain-forms")
        comparison = compare_cli(app, record, original, ref)
        assert all(v["match"] for v in comparison["outputs"]) and not comparison["port_differences"]
        folder = root / task / str(attempt)
        meta = _store(app, folder, task, g, raw, record, source=source)
        for key in ("graph_sha256", "plan_sha256", "inputs_sha256", "revision", "ports", "results"):
            assert meta[key] == checked[key]
        meta.update(attempt=attempt, reference=original["run_id"], source=trail["package"])
        _write(folder / "comparison.json", comparison)
        _write(folder / "proof.json", meta)
        result.append(meta)
    assert len({v["run"] for v in result} | {original["run_id"]}) == 4
    history = analysis_cli(app, "list")["capsules"]
    assert set(next(c for c in history if c["capsule_id"] == cap)["runs"]) == {v["run"] for v in result}
    assert before == {f.name: _hash(f) for f in source.iterdir()}
    return result


@pytest.mark.skipif(not os.getenv("OPERON_PUBLIC_OUT"), reason="Requires public inputs and released packages")
def test_public_packaged_workflows(tmp_path, record_property):
    out = Path(os.environ["OPERON_PUBLIC_OUT"])
    peer = os.getenv("OPERON_PUBLIC_PEER")
    out.mkdir()
    _write(out / "parameters.json", dict(inputs=FILES, commit=DATA_COMMIT, tasks=TASKS, tolerances=TOLERANCE,
                                         independent_repetitions=3, remote_delegations=0))
    if peer:
        app = Initiator(tmp_path, record_property)
    else:
        app = _application(tmp_path, record_property)
        for lib in (seed_library, spatial_library):
            built = lib.build(tmp_path / "wheel")
            delivered = Path(os.environ["OPERON_TEST_INITIATOR_ARCHIVE"]).resolve().parent / built.name
            assert built.read_bytes() == delivered.read_bytes()
            assert _change(app, "install", "--file", str(delivered))["digest"] == _hash(delivered)
        app.call("logout")
        _tables(app, "install")
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    app.login("owner", app.owner)
    try:
        record_property("runtime_sha256", supply_portable(app, tmp_path))
    finally:
        app.call("logout")
    app.login("alice", app.analyst)
    try:
        results = []
        for task, g in _graphs().items():
            raw = _raw(task)
            if peer:
                items = _receive(app, out, Path(peer), task, g, raw)
            else:
                items = _produce(app, out, task, g, raw)
            results.extend(items)
            for meta in items:
                record_property("public_workflow", json.dumps(meta, allow_nan=False))
        assert len({x["run"] for x in results}) == (15 if peer else 5)
        assert not list((app.root / "data/analysis").glob("*/cache/*"))
        if peer:
            assert app.call("analysis", "discover")["operators"] == []
    finally:
        app.call("logout")
