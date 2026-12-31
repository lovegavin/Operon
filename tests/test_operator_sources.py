"""Static source completeness at installation and after unloading per docs/protocol/capsule.md."""

import hashlib
import json

import pytest

from operonsi import analysis, analysis_catalog
from operonsi.capsules import frozen, interpreter
from operonsi.graphs import bindings
from operonsi.libraries import install_library, uninstall_library
from library_fixtures import counter_entry, counting_wheel, ledger_dependency, legacy_wheel
from test_analysis_surfaces import _build as build_files, analysts
from test_fixed_library_package import make_package
from test_frozen import canonical, repack
from test_library_graph_binding import RAW, _graph, ws


ENTRY = counter_entry("from . import helper", 'helper.count(inputs["csv"])', newline="\r\n")
SOURCES = {
    "count.py": ENTRY,
    "__init__.py": b"from .constants import LABEL\n",
    "constants.py": 'LABEL = "名称"\n'.encode(),
    "helper.py": b"from .nested.values import count\n",
    "nested/__init__.py": b"",
    "nested/values.py": b"def count(text):\r\n    return len(text.splitlines())\r\n",
}


def _install(ws, release="2.0.0", *, incomplete=False, **changes):
    folder, _ = make_package(ws.data.parent, version=release)
    for name, content in {**SOURCES, "other.py": b"unused", **changes}.items():
        path = folder / "operators" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if content is not None:
            path.write_bytes(content)
    install_library(ws.data, legacy_wheel(folder) if incomplete else counting_wheel(folder))


def _build(ws, release="2.0.0"):
    doc = _graph(release)
    saved = ws.save(json.dumps(doc), base_revision=ws._current_revision(doc["graph_id"]))
    built = ws.build(saved["revision"], json.dumps(RAW))
    return json.loads((ws.capsules / built["capsule_id"] / "plan.json").read_bytes())


def test_operator_sources_survive_uninstall_between_interfaces(ws, analysts, monkeypatch, record_property):
    _install(ws)
    reader, _ = analysts
    saved = reader.http("save", graph=json.dumps(_graph()))
    built = build_files(reader.cli, revision=saved["revision"], inputs=json.dumps(RAW))
    capsule = built["capsule_id"]
    path, = (ws.data / "analysis").glob(f"*/capsules/{capsule}/plan.json")
    raw = path.read_bytes()
    uninstall_library(ws.data, "prices", "2.0.0")

    def forbidden(*args, **kwargs):
        pytest.fail("unexpected catalog lookup or execution")

    monkeypatch.setattr(analysis_catalog, "select", forbidden)
    monkeypatch.setattr(interpreter, "_prepare", forbidden)
    monkeypatch.setattr(interpreter, "_run", forbidden)
    plan = json.loads(raw)
    graph, inputs, operators = frozen.verify(plan)
    assert graph == {**_graph(), "inputs": {"csv": {"type": "text"}}}
    assert inputs == RAW and frozen.freeze(graph, inputs, operators) == plan
    assert list(operators) == [("prices", "2.0.0", "prices.count")]
    source = operators["prices", "2.0.0", "prices.count"][1]
    assert source.entry == "operators/count.py"
    assert {p: text.encode() for p, text in source.files.items()} == {
        "operators/" + path: content for path, content in SOURCES.items()}
    assert repack(plan["files"]) == plan
    for call in (reader.mcp, reader.http, reader.cli):
        summary = call("preview", capsule=capsule)
        assert summary["revision"] == saved["revision"] and not summary["sent"]
        assert summary["unsupported_operators"] == [_graph()["nodes"][0]["operator"]]
        assert "helper" not in json.dumps(summary)
        call("run", capsule=capsule, error="invalid_plan")
        call("submit", capsule=capsule, request_id="unapproved", error="invalid_plan")
    assert path.read_bytes() == raw and not (path.parent / "runs").exists()
    record_property("frozen_sources", json.dumps({
        **built, "manifest": plan["manifest"], "plan_sha256": hashlib.sha256(raw).hexdigest(),
        "interfaces": ["http", "cli", "mcp"], "installed": False, "run_supported": False,
    }))


@pytest.mark.parametrize("member", ["nested/values.py", "__init__.py", "constants.py", "other.py"])
def test_library_upgrade_never_rebinds_existing_source(ws, member):
    _install(ws)
    plan = _build(ws)
    _install(ws, "3.0.0", **{member: SOURCES.get(member, b"") + b"# new bytes\n"})
    assert _build(ws) == plan
    uninstall_library(ws.data, "prices", "2.0.0")
    with pytest.raises(analysis.AnalysisError) as error:
        ws.build(plan["manifest"]["graph.json"], json.dumps(RAW))
    assert error.value.code == "build_failed"
    other = _build(ws, "3.0.0")
    assert other["capsule_id"] != plan["capsule_id"]
    assert other["manifest"]["graph.json"] != plan["manifest"]["graph.json"]
    original, = frozen.verify(plan)[2].values()
    upgraded, = frozen.verify(other)[2].values()
    assert (original[1] == upgraded[1]) is (member == "other.py")
    assert frozen.freeze(*frozen.verify(plan)) == plan


@pytest.mark.parametrize("changes", [
    {"helper.py": b"import absent_package.submodule\n"},
    {"constants.py": b"from absent_package import LABEL\n"},
    {"helper.py": b'__import__("absent_package")\n'},
    {"helper.py": b'from importlib import import_module as load\nload("absent_package.helper")\n'},
    {"nested/values.py": None}, {"constants.py": None}, {"helper/__init__.py": b""},
    {"nested/values.py": b"\xff"}, {"helper.py": b"return 1\n"},
    {"helper.py": b"from .length import run\n"}, {"helper.py": b"from ..outside import count\n"},
    {"helper.py": b"from .nested import *\n"}, {"count.py": b"import operators.length\n" + ENTRY},
    {"helper.py": b'from importlib import import_module as load\nname = "operators.mod"\nm = load(name)\n'},
    {"helper.py": b'import importlib\nm = importlib.import_module("operators." + "missing")\n'},
    {"helper.py": b'__import__("helper", level=1)\n'},
])
def test_incomplete_sources_fail_before_publication(ws, changes):
    _install(ws, incomplete=True, **changes)
    saved = ws.save(json.dumps(_graph()))
    with pytest.raises(analysis.AnalysisError, match="incomplete or ambiguous library source") as failure:
        ws.build(saved["revision"], json.dumps(RAW))
    assert failure.value.code == "build_failed" and not ws.capsules.exists()
    assert ws.show(saved["revision"]) == saved


@pytest.mark.parametrize("change", [
    "strip", "strip-absolute", "strip-import", "missing", "drop-reference", "extra", "alias", "entry", "reverse", "syntax", "unknown-field",
])
def test_resigned_inconsistent_source_tree_is_rejected_by_review_and_asset_extraction(ws, change):
    entry = {"strip-absolute": b"from operators.helper import count",
             "strip-import": b"import operators.helper as helper"}.get(change, b"from . import helper")
    source = ENTRY.replace(b"from . import helper", entry)
    if change == "strip-absolute":
        source = source.replace(b"helper.count(", b"count(")
    _install(ws, **{"count.py": source})
    plan = _build(ws)
    files = plan["files"]
    index, = [n for n in files if n.endswith("/source.json")]
    folder = index.removesuffix("source.json")
    doc = json.loads(files[index])
    prefix = folder + "modules/"
    path = "operators/nested/values.py"
    if change.startswith("strip"):
        del files[index]
        for n in doc["modules"]:
            del files[prefix + n]
    elif change in ("missing", "drop-reference"):
        del files[prefix + path]
        if change == "drop-reference":
            doc["modules"].remove(path)
    elif change in ("extra", "alias"):
        unexpected = "operators/../other.py" if change == "alias" else "operators/unused.py"
        doc["modules"] = sorted([*doc["modules"], unexpected])
        files[prefix + unexpected] = "value = 9"
    elif change == "entry":
        doc["entry"] = "../count.py"
    elif change == "reverse":
        doc["modules"].reverse()
    elif change == "syntax":
        files[prefix + path] = "break"
    else:
        doc["unknown"] = 1
    if index in files:
        files[index] = canonical(doc)
    modified = repack(files)
    with pytest.raises(ValueError):
        frozen.verify(modified)
    target = ws.capsules / modified["capsule_id"] / "plan.json"
    target.parent.mkdir()
    target.write_bytes(canonical(modified).encode())
    with pytest.raises(analysis.AnalysisError) as failure:
        ws.preview(modified["capsule_id"])
    assert failure.value.code == "invalid_plan"
    with pytest.raises(analysis.AnalysisError) as denied:
        ws.asset_plan({"username": "reader"}, capsule=modified["capsule_id"])
    assert denied.value.code == "permission_denied"
    assert not (target.parent / "runs").exists()


@pytest.mark.parametrize("statement", [
    "import rates", "from rates.csv import count", 'count = __import__("rates").count',
    'import importlib as api\ncount = api.import_module("rates.rows").count',
])
def test_data_asset_cannot_supply_an_undeclared_package(ws, statement):
    folder, manifest = make_package(ws.data.parent)
    operator = manifest["operators"][0]
    operator["environment"].append("rates")
    operator["assets"].append({"id": "rates", "kind": "file", "mount": "rates.csv",
                               "required": True, "selector": {"sha256": "a" * 64}})
    (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    entry = folder / "operators/count.py"
    entry.write_bytes(statement.encode() + b"\n" + entry.read_bytes())
    install_library(ws.data, legacy_wheel(folder))
    with pytest.raises(analysis.AnalysisError, match="incomplete or ambiguous library source") as failure:
        _build(ws)
    assert failure.value.code == "build_failed" and not ws.capsules.exists()


@pytest.mark.parametrize("local", [False, True])
def test_nested_external_import_needs_an_unambiguous_declaration(ws, local):
    folder, manifest = make_package(ws.data.parent)
    dependency = ledger_dependency(folder, manifest["operators"][0])
    (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "operators/count.py").write_bytes(ENTRY)
    (folder / "operators/helper.py").write_bytes(b"from ledger_rates.rows import count\n")
    if local:
        (folder / "ledger_rates").mkdir()
        (folder / "ledger_rates/rows.py").write_bytes(b"def count(text): return 0\n")
    install_library(ws.data, legacy_wheel(folder) if local else counting_wheel(folder, dependency=dependency))
    if local:
        with pytest.raises(analysis.AnalysisError, match="incomplete or ambiguous library source") as failure:
            _build(ws)
        assert failure.value.code == "build_failed" and not ws.capsules.exists()
        return

    plan = _build(ws)
    uninstall_library(ws.data, "prices", "2.0.0")
    assert frozen.freeze(*frozen.verify(plan)) == plan
    metadata, = [n for n in plan["files"] if n.endswith("/operator.json")]
    declaration = json.loads(plan["files"][metadata])
    declaration["environment"].remove("ledger_rates")
    declaration["assets"] = [asset for asset in declaration["assets"] if asset["id"] != "ledger_rates"]
    bindings.validate_declaration(declaration)
    plan["files"][metadata] = canonical(declaration)
    with pytest.raises(ValueError, match="undeclared"):
        frozen.verify(repack(plan["files"]))
