"""Replay real Studio plans across library releases under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from operon import _form_info, analysis
from operon.capsules import documentation, frozen, interpreter
from operon.graphs.bindings import _identity
from operon.libraries import uninstall_library
from scripts import build_official_library as official, build_spatial_library as spatial
from test_portable_https_spatial import (
    CSV_SHA256, DOCUMENTED_PLAN_BY_RELEASE, PLAN_BY_RELEASE, PRIOR_DOCUMENTED_PLAN, WRITER_PLAN_BY_RELEASE,
    _description_digests, _reference,
)
from test_spatial_capsule import check_domain_csv, check_public_rows, graph, installed
from test_studio_spatial_live import INPUT_DIGEST, TITLE


def _expected_output_digest(prior, previous_pair, release):
    # Preserve all fields except reviewed Form updates in docs/protocol/form-info.md.
    if release == previous_pair or previous_pair == ("2.4.0", "1.1.0"):
        return prior["outputs_sha256"]
    assert release == ("2.4.1", "1.1.0")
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


def test_spatial_writer_adds_only_its_own_description(installed):
    inputs = {"counts": "spot,row,col,x,y,total,gene\n001,0,0,0,0,1,1\n", "reference": "spot,label\n001,A\n"}

    def build(writer):
        saved = installed.save(json.dumps(graph(annotated=True, name=TITLE, writer=writer)))
        cap = installed.build(saved["revision"], json.dumps(inputs))["capsule_id"]
        document = json.loads((installed.capsules / cap / "plan.json").read_bytes())
        _, _, operators = frozen.verify(document, check_operators=interpreter.check_trusted)
        descriptions = _description_digests(document, operators)
        assert len(descriptions) == 7 + int(writer)
        return descriptions

    base, expanded = build(False), build(True)
    key = (official.LIBRARY["name"], official.LIBRARY["version"], "operon-seed.to_csv")
    del expanded[f"operators/{analysis._digest(key)}/operator.md"]
    assert expanded == base


@pytest.mark.skipif(not os.getenv("OPERON_SPATIAL_INPUTS"), reason="Requires the original 151673 inputs")
@pytest.mark.parametrize("previous_pair,variable", [
    (("2.1.0", "1.0.1"), "OPERON_SPATIAL_SEED_210"),
    (("2.2.0", "1.0.1"), "OPERON_SPATIAL_SEED_220"),
    (("2.3.1", "1.0.1"), "OPERON_SPATIAL_SEED_231"),
    (("2.3.2", "1.0.1"), "OPERON_SPATIAL_SEED_232"),
    (("2.3.3", "1.0.2"), "OPERON_SPATIAL_SEED_233"),
    (("2.3.3", "1.0.2"), "OPERON_SPATIAL_DOCUMENTED_233"),
    (("2.3.3", "1.0.2"), "OPERON_SPATIAL_DOCUMENTED_233_2626"),
    (("2.4.0", "1.1.0"), "OPERON_SPATIAL_SEED_240"),
], ids=["seed_210", "seed_220", "seed_231", "seed_232", "seed_233", "seed_233_documented",
        "seed_233_documented_2626", "seed_240"])
@pytest.mark.parametrize("writer", [False, True], ids=["seven_steps", "eight_steps"])
def test_old_and_new_spatial_capsules_without_libraries(
        installed, previous_pair, variable, writer, record_property, monkeypatch):
    previous, previous_spatial = previous_pair
    if not os.getenv(variable):
        pytest.skip(f"Requires exported {previous} Studio runs from {variable}")
    folder = Path(os.environ[variable])
    if writer:
        folder = folder / "writer"
    prior_documented = variable == "OPERON_SPATIAL_DOCUMENTED_233"
    old_documented = variable in {"OPERON_SPATIAL_DOCUMENTED_233", "OPERON_SPATIAL_DOCUMENTED_233_2626",
                                  "OPERON_SPATIAL_SEED_240"}
    studio, old, reference = _reference(folder, prior_documented=prior_documented)
    path = Path(os.environ["OPERON_SPATIAL_INPUTS"])
    raw = {k: (path / (k + ".csv")).read_bytes().decode("utf-8") for k in ("counts", "reference")}
    assert analysis._digest(raw) == INPUT_DIGEST
    ws = installed
    current_pair = (official.LIBRARY["version"], spatial.LIBRARY["version"])
    source_changes = {"matrix", "write"}
    if previous_spatial != "1.1.0":
        source_changes.add("depth")
    if previous_spatial == "1.0.1":
        source_changes.add("smooth")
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
    assert sha256(current).hexdigest() == DOCUMENTED_PLAN_BY_RELEASE[*current_pair, writer]
    assert cap != reference["capsule_id"]
    assert saved["revision"] != studio["revision"]
    expected_graph = json.loads(json.loads(old)["files"]["graph.json"])
    versions = {"operon-seed": current_pair[0], "operon-spatial": current_pair[1]}
    for node in expected_graph["nodes"]:
        op = node["operator"]
        op["library_version"] = versions[op["library_id"]]
        if node["id"] == "matrix" and previous != "2.4.0":
            assert "representation" not in node["params"]
            node["params"]["representation"] = "counts"
    assert expected_graph == saved["graph"] and analysis._digest(expected_graph) == saved["revision"]

    for package in (official, spatial):
        uninstall_library(ws.data, package.LIBRARY["name"], package.LIBRARY["version"])
    for library_id in ("operon-seed", "operon-spatial"):
        assert not analysis.discover(data=ws.data, library_id=library_id)["operators"]

    def unavailable(*args, **kwargs):
        pytest.fail("A frozen plan consulted current operator descriptions or Form definitions")

    monkeypatch.setattr(documentation, "build", unavailable)
    monkeypatch.setattr(_form_info, "catalog", unavailable)
    ws.import_capsule(old.decode("utf-8"), reference["capsule_id"])
    evidence = {}
    for release, plan, documented in ((previous_pair, old, old_documented), (current_pair, current, True)):
        seed_version, spatial_version = release
        versions = {"operon-seed": seed_version, "operon-spatial": spatial_version}
        document = json.loads(plan)
        capsule = document["capsule_id"]
        ordered, inputs, operators = frozen.verify(document, check_operators=interpreter.check_trusted)
        descriptions = _description_digests(document, operators)
        assert len(descriptions) == (7 + int(writer) if documented else 0)
        preview = ws.preview(capsule, expanded=True, require_approved=True)
        assert ("operator_documentation" in preview["includes"]) == documented
        notes = [op["documentation"] for op in preview["operators"] if "documentation" in op]
        assert {note["path"]: sha256(note["markdown"].encode()).hexdigest() for note in notes} == descriptions
        assert inputs == raw
        actual = ws.run(capsule)
        interpreter.verify_record(actual, ordered, operators)
        assert actual["status"] == "succeeded" and actual["run_id"] != reference["run_id"]
        assert actual["capsule_id"] == capsule and actual["revision"] == document["manifest"]["graph.json"]
        assert not {"resume_from", "resume_sha256", "reused_steps"}.intersection(actual)
        assert actual["result_sha256"] == analysis._digest(actual["result"]) == reference["result_sha256"]
        assert actual["result"] == reference["result"]
        assert len(actual["steps"]) == 7 + int(writer)
        for step, node, prior in zip(actual["steps"], ordered["nodes"], reference["steps"], strict=True):
            binding = dict(prior["operator"], library_version=versions[prior["operator"]["library_id"]])
            assert step["operator"] == node["operator"] == binding
            assert step["id"] == node["id"] == prior["id"]
            assert step["status"] == "succeeded" and not step.get("reused")
            previous_pin = interpreter._APPROVED[_identity(prior["operator"])]
            assert (prior["metadata_sha256"], prior["source_sha256"]) == previous_pin
            assert (step["metadata_sha256"], step["source_sha256"]) == interpreter._APPROVED[_identity(binding)]
            changed = release != previous_pair and step["id"] in source_changes
            assert (step["source_sha256"] != prior["source_sha256"]) == changed
            expected = _expected_output_digest(prior, previous_pair, release)
            assert step["outputs_sha256"] == analysis._digest(step["outputs"]) == expected
            if previous == "2.4.0":
                assert step["outputs"] == prior["outputs"]
        assert (ws.capsules / capsule / "plan.json").read_bytes() == plan
        assert not list((ws.base / "cache").iterdir())
        case = dict(
            capsule=capsule, plan_sha256=sha256(plan).hexdigest(), run=actual["run_id"],
            operator_descriptions=descriptions,
            revision=actual["revision"], result_sha256=actual["result_sha256"],
            table=check_public_rows(raw, actual),
            bindings={s["id"]: {k: s[k] for k in ("operator", "metadata_sha256", "source_sha256")}
                      for s in actual["steps"]},
            steps={s["id"]: s["outputs_sha256"] for s in actual["steps"]})
        if writer:
            files = ws.export(capsule, actual["run_id"], output="domains_csv")["files"]
            data = files["result.csv"]["content"].encode("utf-8")
            assert data == (folder / "result.csv").read_bytes()
            csv = check_domain_csv(actual, data)
            assert csv["sha256"] == files["result.csv"]["sha256"] == CSV_SHA256
            case["csv"] = csv
        key = f"{seed_version}+{spatial_version}"
        if release == ("2.3.3", "1.0.2"):
            key += {"OPERON_SPATIAL_SEED_233": "+without_descriptions",
                    "OPERON_SPATIAL_DOCUMENTED_233": "+prior_descriptions",
                    "OPERON_SPATIAL_DOCUMENTED_233_2626": "+descriptions_2626"}[variable]
        evidence[key] = case
    record_property("spatial_seed_replay", json.dumps(dict(
        acceptance=False, source_run=reference["run_id"], source_package=studio["package"],
        input_sha256=INPUT_DIGEST, cases=evidence)))
