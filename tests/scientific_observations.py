"""Reopen local capsule evidence under docs/protocol/capsule-run.md."""

from hashlib import sha256
import json
import os
from pathlib import Path

from operonsi import analysis
from operonsi.capsules import exchange, frozen, interpreter
from operonsi.graphs import exchange as graphs


def identity(spec):
    return tuple(spec[k] for k in ("library_id", "library_version", "operator_id"))


def folders():
    paths = [Path(p) for p in json.loads(os.environ["OPERONSI_OBSERVATION_ROOTS"])]
    assert paths and len({p.resolve() for p in paths}) == len(paths)
    seen = set()
    for root in paths:
        cases = sorted(p for p in root.iterdir() if p.is_dir())
        assert cases
        for path in cases:
            assert path.name not in seen
            seen.add(path.name)
            yield path


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=interpreter._unique_fields)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def observed(path):
    plan = json.loads(exchange.unpack((path / exchange.NAME).read_bytes()),
                      object_pairs_hook=interpreter._unique_fields)
    graph, raw, ops = frozen.verify(plan, check_operators=interpreter.check_trusted)
    assert read(path / "inputs.json") == raw
    assert read(path / (path.name + ".opgraph")) == json.loads(graphs.export_document(graph))
    envelope = read(path / "record.json")
    record = envelope["record"]
    assert envelope.keys() == {"record", "sha256"} and envelope["sha256"] == analysis._digest(record)
    assert record["revision"] == analysis._digest(graph) == plan["manifest"]["graph.json"]
    assert record["capsule_id"] == plan["capsule_id"]
    assert record["retain_forms"] is True and "resume_from" not in record
    # Failed result inspection exposes checkpoint counts, never the private checkpoint chain.
    view = record.copy()
    if "checkpoint" in view:
        assert view["status"] == "failed" and view["error"]["code"] == "step_failed"
        assert view.pop("checkpoint") == dict(completed=len(view["steps"]) - 1,
                                              total=len(graph["nodes"]), remote=False)
    interpreter.verify_record(view, graph, ops)
    return graph, raw, ops, record


def examples():
    """One successful, complete input per identity, preferring the smallest real case."""
    selected = {}
    for path in folders():
        graph, raw, ops, record = observed(path)
        if record["status"] != "succeeded":
            continue
        values = {"input." + k: v for k, v in raw.items()}
        for node, step in zip(graph["nodes"], record["steps"], strict=True):
            key = identity(node["operator"])
            pair = ops[key]
            inputs = {port: values[ref] for port, ref in node["inputs"].items()}
            assert inputs.keys() == pair[0]["inputs"].keys()
            size = len(analysis._encode(inputs))
            if key not in selected or size < selected[key][0]:
                bound = dict(folder=path.name, capsule=record["capsule_id"], run=record["run_id"],
                             node=node["id"], inputs_sha256=analysis._digest(inputs),
                             outputs_sha256=step["outputs_sha256"], parameters=node["params"],
                             source_sha256=step["source_sha256"], metadata_sha256=step["metadata_sha256"])
                selected[key] = size, pair, inputs, bound
            values.update({node["id"] + "." + k: v for k, v in step["outputs"].items()})
    return selected
