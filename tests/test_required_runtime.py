"""Runtime admission and read-only history per docs/protocol/{operator,capsule,capsule-run}.md."""

from copy import deepcopy
from hashlib import sha256
import json

import pytest

from operonsi import analysis
from operonsi.capsules import exchange, frozen, interpreter
from operonsi.graphs.bindings import operator_ref, validate_declaration
from operonsi.libraries.manifest import LibraryError, validate_manifest
from scripts.build_operator_runtime import FILENAME, SHA256, runtime_declaration
from test_frozen import repack
from test_operator_python_runtime import _manifest

KEY = ("example", "1.0.0", "read")
SOURCE = "def run(inputs, params):\n    raise AssertionError('history is not executable')\n"


def _reader():
    return dict(operator_ref(KEY), parameters={}, inputs={"raw": "text"}, outputs={"data": "form", "log": "json"},
                **runtime_declaration())


@pytest.mark.parametrize("ports", [("text", "form"), ("form", "form"), ("form", "text")])
@pytest.mark.parametrize("extra", [None, "side.csv", "external.whl"])
def test_no_imports_resource_or_dependency_cannot_replace_runtime(ports, extra):
    meta = dict(_reader(), inputs={"src": ports[0]}, outputs={"out": ports[1]})
    if extra:
        meta["assets"].append(dict(id="other", kind="file", required=True, mount=extra,
                                   selector={"sha256": "a" * 64}))
        meta["environment"].append("other")
    validate_declaration(meta)
    del meta["python_runtime"]
    # Even a correctly pinned ZIP cannot be selected implicitly.
    for declarations in (meta, dict(meta, environment=meta["environment"][1:], assets=meta["assets"][1:])):
        with pytest.raises(ValueError, match="python_runtime"):
            validate_declaration(declarations)


def test_no_library_or_host_inference(tmp_path, monkeypatch):
    metadata, source, manifest = _manifest()
    del manifest["operators"][0]["python_runtime"]
    with pytest.raises(LibraryError, match="python_runtime"):
        validate_manifest(manifest, {"read.py": source.encode()})
    del metadata["python_runtime"]
    monkeypatch.setattr(interpreter.subprocess, "run", lambda *a, **kw: pytest.fail("unexpected host process"))
    with pytest.raises(ValueError, match="python_runtime"):
        interpreter._run({"HOME": str(tmp_path)}, (metadata, source), {}, {})


def _archived_plan(metadata, outputs=None):
    graph = dict(graph_id="one", inputs={"x": {"type": "text", "file": "x.txt"}},
                 nodes=[dict(id="first", operator=operator_ref(KEY), inputs={"raw": "input.x"}, params={})],
                 outputs=outputs or {})
    graph, files, _ = frozen._graph_files(graph, {KEY: (metadata, SOURCE)}, history=True)
    files.update(frozen._input_files(graph, {"x": "contents"}))
    return repack(files)


def _legacy(monkeypatch, outputs=None):
    meta = dict(_reader(), assets=[], environment=[])
    del meta["python_runtime"]
    assert KEY not in interpreter._APPROVED
    monkeypatch.setitem(interpreter._APPROVED, KEY, (analysis._digest(meta), sha256(SOURCE.encode()).hexdigest()))
    return _archived_plan(meta, outputs)


def test_existing_plan_read_only_no_execution_no_implicit_upgrade(tmp_path, monkeypatch, record_property):
    plan = _legacy(monkeypatch)
    capsule = plan["capsule_id"]
    ws = analysis.Workspace(tmp_path, {"username": "alice", "created_at": "test"})
    path = ws.capsules / capsule / "plan.json"
    analysis._publish(path, plan)
    original = path.read_bytes()
    graph, inputs, operators = frozen.inspect_history(plan)
    interpreter.check_trusted(operators, history=True)
    preview = ws.preview(capsule, expanded=True)
    assert preview["run_supported"] is False and preview["missing_python_runtime"] == [operator_ref(KEY)]
    assert not {"asset_plan", "asset_requirements"}.intersection(preview)
    assert "asset_plan" in preview["excludes"]
    for action in (lambda: frozen.verify(plan), lambda: interpreter.check_trusted(operators),
                   lambda: frozen.freeze(graph, inputs, operators), lambda: frozen.check_requirements(graph, operators)):
        with pytest.raises(ValueError, match="python_runtime"):
            action()
    monkeypatch.setattr(interpreter, "_prepare", lambda *a, **kw: pytest.fail("attempted preparation"))
    result = interpreter.execute(graph, inputs, operators, tmp_path / "rejected")
    assert result["status"] == "failed" and result["error"]["code"] == "invalid_plan" and result["steps"] == []
    for action in (lambda: ws.inspect_capsule(exchange.pack(original)),
                   lambda: ws.import_capsule(exchange.pack(original), capsule), lambda: ws.run(capsule),
                   lambda: ws.run(capsule, resume_from="run_" + "0" * 32), lambda: ws._verified(capsule)):
        with pytest.raises(analysis.AnalysisError) as caught:
            action()
        assert caught.value.code == "invalid_plan"
    assert original == path.read_bytes() and not (path.parent / "runs").exists()
    assert not (tmp_path / "rejected").exists()
    record_property("history", json.dumps(dict(capsule=capsule, read_only=True, unchanged=True, steps=0)))


def test_missing_runtime_does_not_permit_a_log_as_a_file(tmp_path, monkeypatch):
    plan = _legacy(monkeypatch, {"not_a_file": "first.log"})
    ws = analysis.Workspace(tmp_path, {"username": "alice", "created_at": "test"})
    with pytest.raises(analysis.AnalysisError) as failure:
        ws.inspect_capsule(exchange.pack(analysis._encode(plan)))
    assert failure.value.code == "invalid_plan"


def test_each_operator_must_have_a_matching_runtime_in_its_frozen_plan():
    graph = analysis._group_graph("group", "value")
    plan = frozen.freeze(graph, {"csv": "group,value\nA,1\n"}, analysis._catalog())
    graph, _, operators = frozen.verify(plan)
    assert not frozen.historical(plan, graph, operators)
    assert frozen.ASSET_PLAN not in plan["files"]
    original = json.loads(plan["files"][frozen.REQUIREMENTS])
    item, = original["requirements"]
    assert item["selector"]["sha256"] == SHA256 and item["mount"] == FILENAME
    assert "sources" not in item and "://" not in json.dumps(original)
    assert len(operators) == 3
    for metadata, _ in operators.values():
        assert metadata["python_runtime"]["asset"] == item["id"]
        assert item["id"] in metadata["environment"] and item in metadata["assets"]
    for change in ("omitted", "unbound", "wrong_digest", "acquisition"):
        body = deepcopy(original)
        if change == "unbound":
            body["requirements"][0]["id"] = "another_runtime"
        elif change == "omitted":
            body["requirements"] = []
        elif change == "acquisition":
            body["requirements"][0]["sources"] = [{"path": FILENAME}]
        else:
            body["requirements"][0]["selector"]["sha256"] = "b" * 64
        altered = repack({**plan["files"], frozen.REQUIREMENTS: frozen._json(body)})
        with pytest.raises(ValueError):
            frozen.verify(altered)
    with pytest.raises(ValueError):
        frozen.verify(repack({**plan["files"], frozen.ASSET_PLAN: "{}"}))


def test_declared_zip_must_be_in_environment_and_requirements():
    meta = _reader()
    for invalid in (dict(meta, environment=[]), dict(meta, assets=[], environment=[])):
        with pytest.raises(ValueError):
            validate_declaration(invalid)
