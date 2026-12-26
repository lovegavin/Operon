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


def _expected_output_digest(prior, previous_spatial, spatial_version):
    # Preserve all fields except the two reviewed Form updates in docs/protocol/form-info.md.
    if previous_spatial == spatial_version or prior["id"] not in ("depth", "smooth"):
        return prior["outputs_sha256"]
    assert (previous_spatial, spatial_version) == ("1.0.1", "1.0.2")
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
], ids=["seed_210", "seed_220", "seed_231", "seed_232", "seed_233", "seed_233_documented"])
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
    studio, old, reference = _reference(folder, prior_documented=prior_documented)
    path = Path(os.environ["OPERON_SPATIAL_INPUTS"])
    raw = {k: (path / (k + ".csv")).read_bytes().decode("utf-8") for k in ("counts", "reference")}
    assert analysis._digest(raw) == INPUT_DIGEST
    ws = installed
    current_pair = (official.LIBRARY["version"], spatial.LIBRARY["version"])
    source_changes = {"depth", "smooth"} if previous_spatial != current_pair[1] else set()
    if previous in ("2.1.0", "2.2.0", "2.3.1"):
        source_changes.add("scale")
    if previous in ("2.1.0", "2.2.0"):
        source_changes.update(("matrix", "write"))
    plans = WRITER_PLAN_BY_RELEASE if writer else PLAN_BY_RELEASE
    expected = PRIOR_DOCUMENTED_PLAN[*previous_pair, writer] if prior_documented else plans[previous_pair]
    assert sha256(old).hexdigest() == expected
    spec = graph(annotated=True, name=TITLE, writer=writer)
    saved = ws.save(json.dumps(spec))
    cap = ws.build(saved["revision"], json.dumps(raw))["capsule_id"]
    current = (ws.capsules / cap / "plan.json").read_bytes()
    assert sha256(current).hexdigest() == DOCUMENTED_PLAN_BY_RELEASE[*current_pair, writer]
    assert cap != reference["capsule_id"]
    if previous_pair == current_pair:
        assert saved["revision"] == studio["revision"]
        before, after = json.loads(old), json.loads(current)
        for key in ("files", "manifest"):
            assert {p: v for p, v in after[key].items() if not p.endswith("/operator.md")} == {
                p: v for p, v in before[key].items() if not p.endswith("/operator.md")}
        if prior_documented:
            assert before["files"].keys() == after["files"].keys()
            changed = {p for p, v in after["files"].items() if v != before["files"][p]}
            assert len(changed) == 3
            for path in changed:
                lines = zip(before["files"][path].splitlines(), after["files"][path].splitlines(), strict=True)
                (original, updated), = [(a, b) for a, b in lines if a != b]
                assert "Depends on or checks" in original and "`info.encoders`" not in original
                assert updated.replace("`info.encoders`, ", "") == original and updated != original
    else:
        assert saved["revision"] != studio["revision"]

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
    for release, plan, documented in ((previous_pair, old, prior_documented), (current_pair, current, True)):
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
            expected = _expected_output_digest(prior, previous_spatial, spatial_version)
            assert step["outputs_sha256"] == analysis._digest(step["outputs"]) == expected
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
        if previous_pair == current_pair and plan == old:
            key += "+prior_descriptions" if prior_documented else "+without_descriptions"
        evidence[key] = case
    record_property("spatial_seed_replay", json.dumps(dict(
        acceptance=False, source_run=reference["run_id"], source_package=studio["package"],
        input_sha256=INPUT_DIGEST, cases=evidence)))
