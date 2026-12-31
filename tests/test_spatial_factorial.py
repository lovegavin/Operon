"""Reproducible DLPFC comparisons under docs/protocol/{graph,capsule,capsule-run}.md."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time

import pytest

from operonsi import analysis
from operonsi.capsules import exchange
from operonsi.graphs import exchange as graphs
from runtime_assets import supply_portable
from scripts import build_official_library as seed_library, build_spatial_library as spatial_library
from test_analysis_exchange_flow import analysis_cli, check_reference, compare_cli
from test_codex_library_graph_live import _application, _change
from test_codex_portable_peer_live import Initiator
from test_spatial_capsule import graph, check_domain_csv
from test_studio_spatial_live import INPUT_DIGEST

SEEDS = (1, 2, 3, 4, 5)
CONDITIONS = tuple((r, s) for r in range(4) for s in SEEDS)
LIMITS = {"depth": 5.01e-9, "scale": 2.4e-7, "smooth": 1.51e-8, "ari": 1e-12,
          "assignments": 0, "inertia": 5.1e-7, "iterations": 0}


def _base():
    return graph(annotated=True, writer=True)


def _case(rounds, seed):
    assert (rounds, seed) in CONDITIONS
    revision = _base()
    rows = {n["id"]: n for n in revision["nodes"]}
    rows["domains"]["params"]["seed"] = seed
    if rounds:
        rows["smooth"]["params"]["rounds"] = rounds
    else:
        revision["nodes"].remove(rows["smooth"])
        rows["domains"]["inputs"]["form"] = "scale.form"
    return revision


def _changes(candidate, rounds, seed):
    """Check every edited field against the fixed, four-round Studio graph."""
    baseline = _base()
    rows = {n["id"]: n for n in baseline["nodes"]}
    draft = deepcopy(candidate)
    nodes = {n["id"]: n for n in draft["nodes"]}
    assert (rounds, seed) in CONDITIONS
    changes = []
    for name, key, target in (("domains", "seed", seed), ("smooth", "rounds", rounds)):
        if name == "smooth" and not rounds:
            assert name not in nodes and nodes["domains"]["inputs"] == {"form": "scale.form"}
            changes.append({"removed": rows["smooth"], "port": "domains.form",
                            "from": "smooth.form", "to": "scale.form"})
            draft["nodes"].insert(baseline["nodes"].index(rows["smooth"]), rows["smooth"])
            nodes["domains"]["inputs"] = rows["domains"]["inputs"]
            continue
        old = rows[name]["params"][key]
        param = nodes[name]["params"]
        assert type(param[key]) is int and param[key] == target
        changes.append({"node": name, "parameter": key, "from": old, "to": target})
        param[key] = old
    assert analysis._encode(draft) == analysis._encode(baseline)
    return changes


def _design():
    variants = []
    for i, (rounds, seed) in enumerate(CONDITIONS, 1):
        candidate = _case(rounds, seed)
        variants.append(dict(case=f"spatial-{i:02}", rounds=rounds, seed=seed,
                             revision=analysis._digest(candidate), changes=_changes(candidate, rounds, seed)))
    return dict(baseline=analysis._digest(_base()), input_sha256=INPUT_DIGEST,
                limits=LIMITS, variants=variants, researcher_review=None, model_usage=None, acceptance=False)


def test_spatial_design_preserves_all_controls(record_property):
    design = _design()
    assert len(set(v["revision"] for v in design["variants"])) == len(CONDITIONS) == 20
    for rounds, seed in CONDITIONS:
        g = _case(rounds, seed)
        exported = json.loads(graphs.export_document(g))
        assert exported["inputs"] == {k: {"type": "text"} for k in ("counts", "reference")}
        assert all(n["inputs"].get("form") != "labels.form" for n in exported["nodes"])
        assert [n["id"] for n in g["nodes"] if "labels.form" in n["inputs"].values()] == ["evaluate"]
        assert g["outputs"] == {"domains_csv": "write.csv"}
        for node, key, change in (("domains", "clusters", 8), ("scale", "max_value", 5.0),
                                  ("depth", "target", 9999), ("domains", "seed", seed + 1)):
            invalid = deepcopy(g)
            next(n for n in invalid["nodes"] if n["id"] == node)["params"][key] = change
            with pytest.raises(AssertionError):
                _changes(invalid, rounds, seed)
        for index in range(len(g["nodes"])):
            invalid = deepcopy(g)
            invalid["nodes"][index]["operator"]["library_version"] = "0.0.0"
            with pytest.raises(AssertionError):
                _changes(invalid, rounds, seed)
    record_property("spatial_design", json.dumps(design, ensure_ascii=False))


def _write(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, sort_keys=True, ensure_ascii=False, allow_nan=False, indent=2)


def _hash(path):
    return sha256(path.read_bytes()).hexdigest()


def _verify(record, candidate, data, folder, *, graph_source=None):
    assert record["status"] == "succeeded" and record["retain_forms"] is True
    assert not record.get("reused_steps") and "resume_from" not in record
    assert record["revision"] == analysis._digest(candidate)
    plan = json.loads(exchange.unpack((folder / exchange.NAME).read_bytes()))
    assert plan["capsule_id"] == record["capsule_id"]
    assert plan["manifest"]["graph.json"] == record["revision"]
    assert analysis._encode(json.loads(plan["files"]["graph.json"])) == analysis._encode(candidate)
    for k, raw in data.items():
        assert plan["files"]["inputs/" + sha256(k.encode()).hexdigest() + ".txt"] == raw
    check_reference((folder / "record.json").read_bytes(), record)
    document = (graph_source or folder) / "spatial_domains.opgraph"
    assert json.loads(document.read_bytes()) == json.loads(graphs.export_document(candidate))
    for step, node in zip(record["steps"], candidate["nodes"], strict=True):
        assert step["id"] == node["id"] and step["operator"] == node["operator"]
        assert step["status"] == "succeeded" and not step.get("reused")
        assert analysis._digest(step["outputs"]) == step["outputs_sha256"]
        assert step["port_sha256"] == {k: analysis._digest(v) for k, v in step["outputs"].items()}
    assert record["result_sha256"] == analysis._digest(record["result"])
    csv = check_domain_csv(record, (folder / "result.csv").read_bytes())
    assert csv["rows"] == 3639
    return csv


def _inputs():
    folder = Path(os.environ["OPERONSI_SPATIAL_INPUTS"])
    data = {k: (folder / (k + ".csv")).read_bytes().decode("utf-8") for k in ("counts", "reference")}
    assert analysis._digest(data) == INPUT_DIGEST
    return data


def _export(app, folder, record, *, graph_to_publish=None):
    args = ("--capsule", record["capsule_id"], "--run", record["run_id"])
    dest = ("--output-dir", str(folder))
    if graph_to_publish is not None:
        analysis_cli(app, "export-graph", "--graph-stdin", *dest, stdin=analysis._encode(graph_to_publish))
    analysis_cli(app, "export-capsule", *args, *dest)
    analysis_cli(app, "export", *args, "--output", "domains_csv", *dest)


def _evidence(folder, item, app, record, start):
    steps = {s["id"]: s for s in record["steps"]}
    brief = dict(item, package=app.proof, run=record["run_id"], capsule=record["capsule_id"],
                 ports={s: t["port_sha256"] for s, t in steps.items()},
                 partition=steps["domains"]["outputs"]["summary"],
                 agreement=steps["evaluate"]["outputs"]["summary"], result=record["result_sha256"],
                 files={f.name: _hash(f) for f in sorted(folder.iterdir())},
                 elapsed_seconds=round(time.monotonic() - start, 3))
    _write(folder / "proof.json", brief)
    return brief


def _generate(app, directory, item, data):
    candidate = _case(item["rounds"], item["seed"])
    folder = directory / item["case"]
    start = time.monotonic()
    saved = analysis_cli(app, "save", "--graph-stdin", stdin=analysis._encode(candidate))
    assert saved["revision"] == item["revision"]
    assert _changes(saved["graph"], item["rounds"], item["seed"]) == item["changes"]
    result = analysis_cli(app, "build", "--revision", item["revision"], "--inputs-stdin",
                          stdin=analysis._encode(data))
    record = analysis_cli(app, "run", "--capsule", result["capsule_id"], "--retain-forms")
    _export(app, folder, record, graph_to_publish=candidate)
    _verify(record, candidate, data, folder)
    return _evidence(folder, item, app, record, start)


def _replay(app, peer, directory, item, data):
    candidate = _case(item["rounds"], item["seed"])
    source = peer / item["case"]
    start = time.monotonic()
    original = json.loads((source / "record.json").read_bytes())["record"]
    trail = json.loads((source / "proof.json").read_bytes())
    assert trail["package"]["platform"] == ("win32" if sys.platform == "linux" else "linux")
    assert trail["package"]["archive_sha256"] == os.environ["OPERONSI_TEST_SPATIAL_PEER_SHA256"]
    assert trail["run"] == original["run_id"] and trail["capsule"] == original["capsule_id"]
    hashes = {n: _hash(source / n) for n in ("record.json", "result.csv", exchange.NAME, "spatial_domains.opgraph")}
    assert hashes == trail["files"]
    _verify(original, candidate, data, source)
    cap = original["capsule_id"]
    archive = ("--capsule-file", str(source / exchange.NAME))
    preview = analysis_cli(app, "inspect-capsule", *archive)
    assert preview["capsule_id"] == cap and preview["revision"] == item["revision"]
    assert analysis_cli(app, "import-capsule", *archive, "--capsule", cap)["revision"] == item["revision"]
    run = analysis_cli(app, "run", "--capsule", cap, "--retain-forms")
    comparison = compare_cli(app, run, original, (source / "record.json").read_bytes())
    assert not comparison["port_differences"] and all(o["match"] for o in comparison["outputs"])
    folder = directory / item["case"]
    _export(app, folder, run)
    _verify(run, candidate, data, folder, graph_source=source)
    assert exchange.unpack((folder / exchange.NAME).read_bytes()) == exchange.unpack((source / exchange.NAME).read_bytes())
    assert hashes == {n: _hash(source / n) for n in hashes}
    _write(folder / "compare.json", comparison)
    return _evidence(folder, item, app, run, start)


@pytest.mark.skipif(not os.getenv("OPERONSI_SPATIAL_SERIES_OUT"), reason="Needs two packaged roots and 151673 inputs")
def test_portable_spatial_series(tmp_path, record_property):
    destination = Path(os.environ["OPERONSI_SPATIAL_SERIES_OUT"])
    other = os.getenv("OPERONSI_SPATIAL_SERIES_PEER")
    assert sys.platform in {"linux", "win32"}
    design = _design()
    data = _inputs()
    parity = int((sys.platform == "win32") != bool(other))
    selection = design["variants"][parity::2]
    assert len(selection) == 10
    destination.mkdir()
    _write(destination / "design.json", design)
    if other:
        assert json.loads((Path(other) / "design.json").read_bytes()) == design
        app = Initiator(tmp_path, record_property)
    else:
        app = _application(tmp_path, record_property)
        for lib in (seed_library, spatial_library):
            wheel = lib.build(tmp_path / "dist")
            delivered = Path(os.environ["OPERONSI_TEST_INITIATOR_ARCHIVE"]).resolve().parent / wheel.name
            assert wheel.read_bytes() == delivered.read_bytes()
            assert _change(app, "install", "--file", str(delivered))["digest"] == _hash(delivered)
        app.call("logout")
    assert app.proof["mode"] == "portable" and app.proof["local_operators"] == 0
    app.login("owner", app.owner)
    try:
        record_property("runtime_sha256", supply_portable(app, tmp_path))
    finally:
        app.call("logout")
    app.login("alice", app.analyst)
    try:
        proofs = []
        for item in selection:
            if other:
                brief = _replay(app, Path(other), destination, item, data)
            else:
                brief = _generate(app, destination, item, data)
            proofs.append(brief)
            record_property("spatial_trial", json.dumps(brief, ensure_ascii=False, allow_nan=False))
        assert len({row["run"] for row in proofs}) == len({row["capsule"] for row in proofs}) == 10
        if other:
            assert not app.call("analysis", "discover")["operators"]
        assert not list((app.root / "data/analysis").glob("*/cache/*"))
    finally:
        app.call("logout")
