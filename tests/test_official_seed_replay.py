"""Replay real Studio plans across library releases under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from operon import analysis
from operon.capsules import frozen
from operon.libraries import uninstall_library
from scripts import build_official_library as official, build_spatial_library as spatial
from test_portable_https_spatial import CSV_SHA256, PLAN_BY_SEED, WRITER_PLAN_BY_SEED, _reference
from test_spatial_capsule import check_domain_csv, check_public_rows, graph, installed
from test_studio_spatial_live import INPUT_DIGEST, TITLE


@pytest.mark.skipif(not (os.getenv("OPERON_SPATIAL_SEED_210") and os.getenv("OPERON_SPATIAL_INPUTS")),
                    reason="Requires exported 2.1.0 Studio runs and the original 151673 inputs")
@pytest.mark.parametrize("writer", [False, True], ids=["seven_steps", "eight_steps"])
def test_old_and_new_spatial_capsules_without_libraries(installed, writer, record_property):
    folder = Path(os.environ["OPERON_SPATIAL_SEED_210"])
    if writer:
        folder = folder / "writer"
    studio, old, reference = _reference(folder)
    path = Path(os.environ["OPERON_SPATIAL_INPUTS"])
    raw = {k: (path / (k + ".csv")).read_bytes().decode("utf-8") for k in ("counts", "reference")}
    assert analysis._digest(raw) == INPUT_DIGEST
    ws = installed
    version = official.LIBRARY["version"]
    plans = WRITER_PLAN_BY_SEED if writer else PLAN_BY_SEED
    assert sha256(old).hexdigest() == plans["2.1.0"]
    spec = graph(annotated=True, name=TITLE, writer=writer)
    saved = ws.save(json.dumps(spec))
    cap = ws.build(saved["revision"], json.dumps(raw))["capsule_id"]
    current = (ws.capsules / cap / "plan.json").read_bytes()
    assert sha256(current).hexdigest() == plans[version]
    assert cap != reference["capsule_id"] and saved["revision"] != studio["revision"]

    for package in (official, spatial):
        uninstall_library(ws.data, package.LIBRARY["name"], package.LIBRARY["version"])
    for library_id in ("operon-seed", "operon-spatial"):
        assert not analysis.discover(data=ws.data, library_id=library_id)["operators"]
    ws.import_capsule(old.decode("utf-8"), reference["capsule_id"])
    evidence = {}
    for release, plan in (("2.1.0", old), (version, current)):
        document = json.loads(plan)
        capsule = document["capsule_id"]
        ordered, inputs, _ = frozen.verify(document)
        assert inputs == raw
        actual = ws.run(capsule)
        assert actual["status"] == "succeeded" and actual["run_id"] != reference["run_id"]
        assert not {"resume_from", "resume_sha256", "reused_steps"}.intersection(actual)
        assert actual["result_sha256"] == analysis._digest(actual["result"]) == reference["result_sha256"]
        assert len(actual["steps"]) == 7 + int(writer)
        for step, node, prior in zip(actual["steps"], ordered["nodes"], reference["steps"], strict=True):
            binding = prior["operator"]
            if binding["library_id"] == "operon-seed":
                binding = dict(binding, library_version=release)
            assert step["operator"] == node["operator"] == binding
            assert step["id"] == node["id"] == prior["id"]
            assert step["status"] == "succeeded" and not step.get("reused")
            assert step["source_sha256"] == prior["source_sha256"]
            assert step["outputs_sha256"] == analysis._digest(step["outputs"]) == prior["outputs_sha256"]
        assert (ws.capsules / capsule / "plan.json").read_bytes() == plan
        assert not list((ws.base / "cache").iterdir())
        evidence[release] = dict(capsule=capsule, plan_sha256=plans[release], run=actual["run_id"],
                                 revision=actual["revision"], result_sha256=actual["result_sha256"],
                                 table=check_public_rows(raw, actual),
                                 steps={s["id"]: s["outputs_sha256"] for s in actual["steps"]})
        if writer:
            files = ws.export(capsule, actual["run_id"], output="domains_csv")["files"]
            data = files["result.csv"]["content"].encode("utf-8")
            assert data == (folder / "result.csv").read_bytes()
            csv = check_domain_csv(actual, data)
            assert csv["sha256"] == files["result.csv"]["sha256"] == CSV_SHA256
            evidence[release]["csv"] = csv
    record_property("spatial_seed_replay", json.dumps(dict(acceptance=False, source_run=reference["run_id"],
                                                           input_sha256=INPUT_DIGEST, cases=evidence)))
