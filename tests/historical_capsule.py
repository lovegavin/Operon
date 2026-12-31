"""Read archived plans and check current records under docs/protocol/capsule-run.md."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path

import pytest

from operonsi import analysis
from operonsi.capsules import documentation, frozen, interpreter, validation
from operonsi.graphs.bindings import reference_key


def historical_plan(graph, inputs, operators, *, sources=None):
    graph, files, selected = frozen._graph_files(graph, operators)
    assert not any(key[:2] in validation.RELEASES for key in selected)
    files.update(frozen._descriptions(selected, documentation.build(graph, selected)))
    files.update(frozen._input_files(graph, inputs))
    manifest = frozen._manifest(files)
    plan = {"files": files, "manifest": manifest, "capsule_id": frozen._identity(manifest)}
    frozen.inspect_history(plan)
    return plan


def seed_250_plan(graph, inputs, catalog):
    """Check the read-only pre-runtime fixture against both approved digests (docs/protocol/capsule.md)."""
    graph = deepcopy(graph)
    previous = {}
    for node in graph["nodes"]:
        key = reference_key(node["operator"])
        assert key[0] == "operonsi-seed"
        metadata, source = catalog[key]
        # This archived release predates the rename. Verify the published pair exactly.
        archived = dict(library_id="operon-seed", library_version="2.5.0",
                        operator_id=key[2].replace("operonsi-seed.", "operon-seed.", 1))
        original = dict(metadata, **archived, environment=[], assets=[])
        del original["python_runtime"]
        node["operator"] = archived
        previous[reference_key(node["operator"])] = original, source
    interpreter.check_trusted(previous, history=True)
    graph, files, selected = frozen._graph_files(graph, previous, history=True)
    files.update(frozen._input_files(graph, inputs))
    manifest = frozen._manifest(files)
    plan = {"files": files, "manifest": manifest, "capsule_id": frozen._identity(manifest)}
    frozen.inspect_history(plan)
    return plan


def prior_form_pair():
    if not os.getenv("OPERONSI_TEST_PRIOR_FORM_PAIR"):
        pytest.skip("Requires the original seed 2.4.1 two-writer export")
    folder = Path(os.environ["OPERONSI_TEST_PRIOR_FORM_PAIR"])
    plan, record = ((folder / name).read_bytes() for name in ("plan.json", "record.json"))
    assert sha256(plan).hexdigest() == "9ac847a265bb9dbb6235c7333f4152c75927950b26794161f9d16fb1062eb052"
    assert sha256(record).hexdigest() == "eaa6cfbc8ef258e58b09db69a663a0d55bce7f68df94a652d4fa6cf94f5db332"
    return plan, record


def current_two_writers(ws):
    graph = analysis._group_graph("id", "value")
    graph["outputs"] = {"x": "chart.svg"}
    revision = ws.save(json.dumps(graph), base_revision=ws._current_revision(graph["graph_id"]))["revision"]
    return ws.build(revision, json.dumps({"csv": "id,value\n001,4\n1,8\n0009,7\n"}))["capsule_id"]


def without_port_digests(audit, run):
    """Invalid current record using the field layout of an earlier result."""
    changed = deepcopy(audit)
    changed["run_id"] = run
    del changed["retain_forms"], changed["file_sha256"]
    for step in changed["steps"]:
        del step["port_sha256"]
    changed["result"].pop("summary.report")
    changed["result_sha256"] = analysis._digest(changed["result"])
    return changed
