"""Inspect archived Studio runs and independently compute with current releases (docs/protocol/capsule-run.md)."""

from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from operonsi import _form_info, analysis
from operonsi.capsules import documentation, exchange, frozen, interpreter
from operonsi.graphs.bindings import _identity, operator_ref
from operonsi.libraries import uninstall_library
from scripts import build_official_library as official, build_spatial_library as spatial
from test_packaged_scientific_replay import _reference_key
from test_portable_https_spatial import (
    CSV_SHA256, CURRENT_DOCUMENTED_PLAN, DOCUMENTED_PLAN_BY_RELEASE, PLAN_BY_RELEASE,
    PRIOR_DOCUMENTED_PLAN, WRITER_PLAN_BY_RELEASE,
    _description_digests, _reference,
)
from test_spatial_capsule import check_domain_csv, check_public_rows, graph, installed
from test_studio_spatial_live import INPUT_DIGEST, TITLE


def _expected_output_digest(prior, previous_pair, release):
    # Preserve all fields except reviewed Form updates in docs/protocol/form-info.md.
    assert release == ("2.7.1", "1.4.1")
    if previous_pair[1] == "1.1.0":
        return prior["outputs_sha256"]
    outputs = prior["outputs"]
    if prior["id"] == "matrix":
        form = outputs["form"]
        assert "representation" not in form["info"]
        info = dict(form["info"], representation="counts")
    elif previous_pair[1] == "1.0.1" and prior["id"] in ("depth", "smooth"):
        form = outputs["form"]
        info = dict(form["info"])
        assert "transform" not in info
        if prior["id"] == "smooth":
            assert info.pop("representation") == "scaled"
            info["transform"] = "spatial.smooth"
        else:
            assert "representation" not in info
            info["transform"] = "spatial.normalize"
    else:
        return prior["outputs_sha256"]
    return analysis._digest(dict(outputs, form=dict(form, info=info)))


def _check_documented_history(plan, previous_pair, writer, prior_documented):
    def digest(files):
        manifest = {path: sha256(text.encode()).hexdigest() for path, text in files.items()}
        return analysis._digest(dict(files=files, manifest=manifest, capsule_id="cap_" + analysis._digest(manifest)))

    files = json.loads(plan)["files"]
    plain = {p: v for p, v in files.items() if not p.endswith("/operator.md")}
    assert digest(plain) == (WRITER_PLAN_BY_RELEASE if writer else PLAN_BY_RELEASE)[previous_pair]
    if prior_documented:
        return
    # Reconstruct 2625 from 2626 in memory. Only three dependency lines changed.
    for key in (("operon-spatial", "1.0.2", "spatial.smooth"),
                ("operon-spatial", "1.0.2", "spatial.normalize"),
                ("operon-seed", "2.3.3", "operon-seed.scale_features")):
        path = f"operators/{analysis._digest(key)}/operator.md"
        line, = [v for v in files[path].splitlines(keepends=True) if "Depends on or checks" in v]
        assert line.count("`info.encoders`, ") == 1
        files[path] = files[path].replace(line, line.replace("`info.encoders`, ", ""), 1)
    assert digest(files) == PRIOR_DOCUMENTED_PLAN[*previous_pair, writer]


def test_spatial_replay_uses_original_approved_sources():
    # The expected Form adjustments below were measured against this earlier implementation.
    for old, current in ((("operon-seed", "2.6.0"), official), (("operon-spatial", "1.3.0"), spatial)):
        release = current.LIBRARY["name"], current.LIBRARY["version"]
        hashes = interpreter._APPROVED
        original = {_reference_key(k, release): v[1] for k, v in hashes.items() if k[:2] == old}
        assert original and original == {k: v[1] for k, v in hashes.items() if k[:2] == release}


def test_spatial_writer_adds_only_its_own_description(installed):
    inputs = {"counts": "spot,row,col,x,y,total,gene\n001,0,0,0,0,1,1\n", "reference": "spot,label\n001,A\n"}

    def build(writer):
        saved = installed.save(json.dumps(graph(annotated=True, name=TITLE, writer=writer)))
        cap = installed.build(saved["revision"], json.dumps(inputs))["capsule_id"]
        document = json.loads((installed.capsules / cap / "plan.json").read_bytes())
        _, _, operators = frozen.verify(document, check_operators=interpreter.check_trusted)
        descriptions = _description_digests(document, operators)
        assert len(descriptions) == 8 + int(writer)
        return descriptions

    base, expanded = build(False), build(True)
    key = (official.LIBRARY["name"], official.LIBRARY["version"], "operonsi-seed.to_csv")
    del expanded[f"operators/{analysis._digest(key)}/operator.md"]
    assert expanded == base


@pytest.mark.skipif(not os.getenv("OPERONSI_SPATIAL_INPUTS"), reason="Requires the original 151673 inputs")
@pytest.mark.parametrize("previous_pair,variable", [
    (("2.1.0", "1.0.1"), "OPERONSI_SPATIAL_SEED_210"),
    (("2.2.0", "1.0.1"), "OPERONSI_SPATIAL_SEED_220"),
    (("2.3.1", "1.0.1"), "OPERONSI_SPATIAL_SEED_231"),
    (("2.3.2", "1.0.1"), "OPERONSI_SPATIAL_SEED_232"),
    (("2.3.3", "1.0.2"), "OPERONSI_SPATIAL_SEED_233"),
    (("2.3.3", "1.0.2"), "OPERONSI_SPATIAL_DOCUMENTED_233"),
    (("2.3.3", "1.0.2"), "OPERONSI_SPATIAL_DOCUMENTED_233_2626"),
    (("2.4.0", "1.1.0"), "OPERONSI_SPATIAL_SEED_240"),
    (("2.4.1", "1.1.0"), "OPERONSI_SPATIAL_SEED_241"),
], ids=["seed_210", "seed_220", "seed_231", "seed_232", "seed_233", "seed_233_documented",
        "seed_233_documented_2626", "seed_240", "seed_241"])
@pytest.mark.parametrize("writer", [False, True], ids=["without_writer", "with_writer"])
def test_old_and_new_spatial_capsules_without_libraries(
        installed, previous_pair, variable, writer, record_property, monkeypatch):
    previous, previous_spatial = previous_pair
    if not os.getenv(variable):
        pytest.skip(f"Requires exported {previous} Studio runs from {variable}")
    folder = Path(os.environ[variable])
    if writer:
        folder = folder / "writer"
    prior_documented = variable == "OPERONSI_SPATIAL_DOCUMENTED_233"
    old_documented = variable in {"OPERONSI_SPATIAL_DOCUMENTED_233", "OPERONSI_SPATIAL_DOCUMENTED_233_2626",
                                  "OPERONSI_SPATIAL_SEED_240", "OPERONSI_SPATIAL_SEED_241"}
    studio, old, reference = _reference(folder, prior_documented=prior_documented)
    path = Path(os.environ["OPERONSI_SPATIAL_INPUTS"])
    raw = {k: (path / (k + ".csv")).read_bytes().decode("utf-8") for k in ("counts", "reference")}
    assert analysis._digest(raw) == INPUT_DIGEST
    ws = installed
    current_pair = (official.LIBRARY["version"], spatial.LIBRARY["version"])
    source_changes = {"lattice", "smooth", "evaluate"}
    if previous != "2.4.1":
        source_changes.update({"matrix", "write"})
    if previous_spatial != "1.1.0":
        source_changes.add("depth")
    if previous in ("2.1.0", "2.2.0", "2.3.1"):
        source_changes.add("scale")
    if old_documented:
        plans = PRIOR_DOCUMENTED_PLAN if prior_documented else DOCUMENTED_PLAN_BY_RELEASE
        assert sha256(old).hexdigest() == plans[*previous_pair, writer]
        if previous == "2.3.3":
            _check_documented_history(old, previous_pair, writer, prior_documented)
    else:
        plans = WRITER_PLAN_BY_RELEASE if writer else PLAN_BY_RELEASE
        assert sha256(old).hexdigest() == plans[previous_pair]
    spec = graph(annotated=True, name=TITLE, writer=writer)
    saved = ws.save(json.dumps(spec))
    cap = ws.build(saved["revision"], json.dumps(raw))["capsule_id"]
    current = (ws.capsules / cap / "plan.json").read_bytes()
    assert sha256(current).hexdigest() == CURRENT_DOCUMENTED_PLAN[*current_pair, writer]
    assert cap != reference["capsule_id"]
    assert saved["revision"] != studio["revision"]
    def current_ref(op):
        previous_key = _identity(op)
        releases = {("operon-seed", previous): official.LIBRARY,
                    ("operon-spatial", previous_spatial): spatial.LIBRARY}
        library = releases[previous_key[:2]]
        return operator_ref(_reference_key(previous_key, (library["name"], library["version"])))

    expected_graph = json.loads(json.loads(old)["files"]["graph.json"])
    for node in expected_graph["nodes"]:
        node["operator"] = current_ref(node["operator"])
        if node["id"] == "matrix" and previous_spatial != "1.1.0":
            assert "representation" not in node["params"]
            node["params"]["representation"] = "counts"
        if node["id"] == "evaluate":
            assert node["inputs"]["reference"] == "input.reference"
            node["inputs"]["reference"] = "labels.form"
    expected_graph["nodes"].insert(0, dict(
        id="labels", operator=dict(library_id="operonsi-spatial", library_version=current_pair[1],
                                   operator_id="spatial.read_reference"),
        inputs={"text": "input.reference"}, params={}))
    expected_graph["outputs"] = {"domains_csv": "write.csv"} if writer else {}
    assert expected_graph == saved["graph"] and analysis._digest(expected_graph) == saved["revision"]

    for package in (official, spatial):
        uninstall_library(ws.data, package.LIBRARY["name"], package.LIBRARY["version"])
    for library_id in ("operonsi-seed", "operonsi-spatial"):
        assert not analysis.discover(data=ws.data, library_id=library_id)["operators"]

    def unavailable(*args, **kwargs):
        pytest.fail("A frozen plan consulted current operator descriptions or Form definitions")

    monkeypatch.setattr(documentation, "build", unavailable)
    monkeypatch.setattr(_form_info, "catalog", unavailable)
    # Bytes already in local history may be inspected. Incoming or executable old plans are refused.
    old_id, old_run = reference["capsule_id"], reference["run_id"]
    original_record = (folder / (old_run + ".json")).read_bytes()
    old_dir = ws.capsules / old_id
    (old_dir / "runs").mkdir(parents=True)
    (old_dir / "plan.json").write_bytes(old)
    (old_dir / "runs" / (old_run + ".json")).write_bytes(original_record)
    old_doc = json.loads(old)
    prior_graph, prior_inputs, prior_ops = frozen.inspect_history(
        old_doc, check_operators=lambda ops: interpreter.check_trusted(ops, history=True))
    assert frozen.historical(old_doc, prior_graph, prior_ops) and prior_inputs == raw
    prior_notes = _description_digests(old_doc, prior_ops)
    assert len(prior_notes) == (7 + int(writer) if old_documented else 0)
    preview = ws.preview(old_id, expanded=True)
    assert preview["run_supported"] is False and preview["graph"] == prior_graph
    assert ("operator_documentation" in preview["includes"]) == old_documented
    assert ws.result(old_id, old_run) == reference
    files = ws.export_capsule(old_id, old_run)["files"]
    assert files[exchange.NAME] == exchange.attachment(old)
    assert files["record.json"]["content"].encode("utf-8") == original_record
    with pytest.raises(analysis.AnalysisError) as rerun:
        ws.run(old_id)
    with pytest.raises(analysis.AnalysisError) as incoming:
        ws.import_capsule(exchange.pack(old), old_id)
    assert incoming.value.code == rerun.value.code == "invalid_plan"
    assert (old_dir / "plan.json").read_bytes() == old
    record_path, = (old_dir / "runs").iterdir()
    assert record_path.name == old_run + ".json" and record_path.read_bytes() == original_record
    prior_rows = check_public_rows(raw, reference)

    doc = json.loads(current)
    ordered, inputs, operators = frozen.verify(doc, check_operators=interpreter.check_trusted)
    descriptions = _description_digests(doc, operators)
    assert len(descriptions) == 8 + int(writer) and inputs == raw
    preview = ws.preview(cap, expanded=True, require_approved=True)
    assert "operator_documentation" in preview["includes"] and preview["writer_outputs"] == spec["outputs"]
    notes = [op["documentation"] for op in preview["operators"]]
    assert {note["path"]: sha256(note["markdown"].encode()).hexdigest() for note in notes} == descriptions
    actual = ws.run(cap, retain_forms=True)
    interpreter.verify_record(actual, ordered, operators)
    assert actual["status"] == "succeeded" and actual["run_id"] != old_run
    assert actual["capsule_id"] == cap and actual["revision"] == doc["manifest"]["graph.json"]
    assert not {"resume_from", "resume_sha256", "reused_steps"}.intersection(actual)
    assert actual["result_sha256"] == analysis._digest(actual["result"])
    assert actual["result"] == {name: reference["result"][name] for name in spec["outputs"]}
    assert len(actual["steps"]) == 8 + int(writer)
    assert check_public_rows(raw, actual) == prior_rows
    previous_steps = {s["id"]: s for s in reference["steps"]}
    for step, node in zip(actual["steps"], ordered["nodes"], strict=True):
        name = step["id"]
        assert name == node["id"] and step["operator"] == node["operator"]
        assert step["status"] == "succeeded" and not step.get("reused")
        assert (step["metadata_sha256"], step["source_sha256"]) == interpreter._APPROVED[_identity(node["operator"])]
        outputs = step["outputs"]
        assert step["outputs_sha256"] == analysis._digest(outputs)
        assert step["port_sha256"] == {port: analysis._digest(value) for port, value in outputs.items()}
        if name == "labels":
            assert node["operator"]["operator_id"] == "spatial.read_reference"
            continue
        prior = previous_steps.pop(name)
        assert step["operator"] == current_ref(prior["operator"])
        assert (prior["metadata_sha256"], prior["source_sha256"]) == interpreter._APPROVED[_identity(prior["operator"])]
        assert (step["source_sha256"] != prior["source_sha256"]) == (name in source_changes)
        if name == "lattice":
            adjacency = outputs["graph"]
            assert outputs["summary"] == prior["outputs"]["summary"]
            assert prior["outputs"]["graph"] == dict(
                spots=adjacency["info"]["spot"], row=adjacency["info"]["row"], col=adjacency["info"]["col"],
                neighbors=[[i for i in row if i is not None] for row in adjacency["data"]])
        elif name == "evaluate":
            assert outputs["summary"] == prior["outputs"]["summary"] == reference["result"]["metrics"]
        else:
            assert step["outputs_sha256"] == _expected_output_digest(prior, previous_pair, current_pair)
    assert not previous_steps and (ws.capsules / cap / "plan.json").read_bytes() == current
    assert not list((ws.base / "cache").iterdir())

    evidence = dict(
        acceptance=False, source_run=old_run, source_package=studio["package"], input_sha256=INPUT_DIGEST,
        historical=dict(releases=previous_pair, capsule=old_id, plan_sha256=sha256(old).hexdigest(),
                        record_sha256=sha256(original_record).hexdigest(), operator_descriptions=prior_notes,
                        result_sha256=reference["result_sha256"], revision=reference["revision"],
                        execution=rerun.value.code, incoming=incoming.value.code),
        current=dict(releases=current_pair, capsule=cap, plan_sha256=sha256(current).hexdigest(), run=actual["run_id"],
                     operator_descriptions=descriptions, revision=actual["revision"], result_sha256=actual["result_sha256"],
                     bindings={s["id"]: {k: s[k] for k in ("operator", "metadata_sha256", "source_sha256", "port_sha256")}
                               for s in actual["steps"]}), table=prior_rows)
    if writer:
        files = ws.export(cap, actual["run_id"], output="domains_csv")["files"]
        data = files["result.csv"]["content"].encode("utf-8")
        assert data == (folder / "result.csv").read_bytes()
        csv = check_domain_csv(actual, data)
        assert csv == check_domain_csv(reference, data)
        assert csv["sha256"] == files["result.csv"]["sha256"] == CSV_SHA256
        evidence["csv"] = csv
    record_property("spatial_seed_replay", json.dumps(evidence))
