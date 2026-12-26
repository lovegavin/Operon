"""Replay real Studio plans across library releases under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from operon import analysis
from operon.capsules import frozen, interpreter
from operon.graphs.bindings import _identity
from operon.libraries import uninstall_library
from scripts import build_official_library as official, build_spatial_library as spatial
from test_portable_https_spatial import CSV_SHA256, PLAN_BY_RELEASE, WRITER_PLAN_BY_RELEASE, _reference
from test_spatial_capsule import check_domain_csv, check_public_rows, graph, installed
from test_studio_spatial_live import INPUT_DIGEST, TITLE


def _expected_output_digest(prior, spatial_version):
    # Preserve all fields except the two reviewed Form updates in docs/protocol/form-info.md.
    if spatial_version == "1.0.1" or prior["id"] not in ("depth", "smooth"):
        return prior["outputs_sha256"]
    assert spatial_version == "1.0.2"
    outputs = prior["outputs"]
    form = outputs["form"]
    info = dict(form["info"])
    assert "transform" not in info
    if prior["id"] == "smooth":
        assert info["representation"] == "scaled"
        del info["representation"]
        info["transform"] = "spatial.smooth"
    else:
        assert "representation" not in info
        info["transform"] = "spatial.normalize"
    return analysis._digest(dict(outputs, form=dict(form, info=info)))


@pytest.mark.skipif(not os.getenv("OPERON_SPATIAL_INPUTS"), reason="Requires the original 151673 inputs")
@pytest.mark.parametrize("previous,variable", [
    ("2.1.0", "OPERON_SPATIAL_SEED_210"),
    ("2.2.0", "OPERON_SPATIAL_SEED_220"),
    ("2.3.1", "OPERON_SPATIAL_SEED_231"),
    ("2.3.2", "OPERON_SPATIAL_SEED_232"),
], ids=["seed_210", "seed_220", "seed_231", "seed_232"])
@pytest.mark.parametrize("writer", [False, True], ids=["seven_steps", "eight_steps"])
def test_old_and_new_spatial_capsules_without_libraries(installed, previous, variable, writer, record_property):
    if not os.getenv(variable):
        pytest.skip(f"Requires exported {previous} Studio runs from {variable}")
    folder = Path(os.environ[variable])
    if writer:
        folder = folder / "writer"
    studio, old, reference = _reference(folder)
    path = Path(os.environ["OPERON_SPATIAL_INPUTS"])
    raw = {k: (path / (k + ".csv")).read_bytes().decode("utf-8") for k in ("counts", "reference")}
    assert analysis._digest(raw) == INPUT_DIGEST
    ws = installed
    previous_pair = (previous, "1.0.1")
    current_pair = (official.LIBRARY["version"], spatial.LIBRARY["version"])
    source_changes = {"depth", "smooth"}
    if previous in ("2.1.0", "2.2.0", "2.3.1"):
        source_changes.add("scale")
    if previous in ("2.1.0", "2.2.0"):
        source_changes.update(("matrix", "write"))
    plans = WRITER_PLAN_BY_RELEASE if writer else PLAN_BY_RELEASE
    assert sha256(old).hexdigest() == plans[previous_pair]
    spec = graph(annotated=True, name=TITLE, writer=writer)
    saved = ws.save(json.dumps(spec))
    cap = ws.build(saved["revision"], json.dumps(raw))["capsule_id"]
    current = (ws.capsules / cap / "plan.json").read_bytes()
    assert sha256(current).hexdigest() == plans[current_pair]
    assert cap != reference["capsule_id"] and saved["revision"] != studio["revision"]

    for package in (official, spatial):
        uninstall_library(ws.data, package.LIBRARY["name"], package.LIBRARY["version"])
    for library_id in ("operon-seed", "operon-spatial"):
        assert not analysis.discover(data=ws.data, library_id=library_id)["operators"]
    ws.import_capsule(old.decode("utf-8"), reference["capsule_id"])
    evidence = {}
    for release, plan in ((previous_pair, old), (current_pair, current)):
        seed_version, spatial_version = release
        versions = {"operon-seed": seed_version, "operon-spatial": spatial_version}
        document = json.loads(plan)
        capsule = document["capsule_id"]
        ordered, inputs, operators = frozen.verify(document, check_operators=interpreter.check_trusted)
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
            changed = release == current_pair and step["id"] in source_changes
            assert (step["source_sha256"] != prior["source_sha256"]) == changed
            expected = _expected_output_digest(prior, spatial_version)
            assert step["outputs_sha256"] == analysis._digest(step["outputs"]) == expected
        assert (ws.capsules / capsule / "plan.json").read_bytes() == plan
        assert not list((ws.base / "cache").iterdir())
        case = dict(
            capsule=capsule, plan_sha256=plans[release], run=actual["run_id"],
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
        evidence[f"{seed_version}+{spatial_version}"] = case
    record_property("spatial_seed_replay", json.dumps(dict(
        acceptance=False, source_run=reference["run_id"], source_package=studio["package"],
        input_sha256=INPUT_DIGEST, cases=evidence)))
