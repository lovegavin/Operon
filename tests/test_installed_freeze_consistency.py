"""Catalog identity and source completeness per docs/protocol/{operator-library,capsule}.md."""

import json
import shutil

import pytest

from operonsi import analysis
from operonsi.capsules import frozen, interpreter
from operonsi.capsules.sources import collect
from operonsi.libraries import LibraryError, install_library, uninstall_library
from library_fixtures import counter_entry, counting_wheel, ledger_dependency, legacy_wheel
from test_fixed_library_package import make_package
from test_library_graph_binding import RAW, TABLES, _graph, _install, _install_table_packages, _legacy_review, ws


def _install_entry(ws, release, statement, *, include=True, dynamic=False):
    root, _ = make_package(ws.data.parent, version=release)
    (root / "operators/count.py").write_bytes(counter_entry(statement, 'count(inputs["csv"])'))
    if include:
        (root / "operators/helper.py").write_text("def count(csv):\n    return len(csv.splitlines())\n",
                                                 encoding="utf-8")
    install_library(ws.data, counting_wheel(root) if include and not dynamic else legacy_wheel(root))


def _attempt(ws, saved, *, incomplete=False):
    try:
        built = ws.build(saved["revision"], json.dumps(RAW))
    except analysis.AnalysisError as exc:
        if incomplete:
            assert 'incomplete or ambiguous library source' in str(exc)
        return {"error": exc.code}
    capsule = built["capsule_id"]
    plan = json.loads((ws.capsules / capsule / "plan.json").read_bytes())
    _, _, operators = frozen.verify(plan)
    with pytest.raises(ValueError, match="unapproved operator"):
        interpreter.check_trusted(operators)
    return {"capsule": capsule, "sources": [p for p in plan["files"] if p.endswith(".py")],
            "operators": sorted(operators), "approved": False}


@pytest.mark.parametrize("helper_release", ["2.0.0", "3.0.0"])
def test_dependency_check_uses_only_the_requested_release(ws, helper_release, record_property):
    for release in ("2.0.0", "3.0.0"):
        _install_entry(ws, release, "from operators.helper import count", include=release == helper_release)
    other = "3.0.0" if helper_release == "2.0.0" else "2.0.0"
    incomplete = ws.save(json.dumps(_graph(other)))
    assert _attempt(ws, incomplete, incomplete=True) == {"error": "build_failed"}
    assert not ws.capsules.exists()
    saved = ws.save(json.dumps(_graph(helper_release)), base_revision=incomplete["revision"])
    both = _attempt(ws, saved)
    uninstall_library(ws.data, "prices", other)
    single = _attempt(ws, saved)
    record_property("shared_entry", json.dumps({"helper_release": helper_release, "both": both, "single": single}))
    assert both == single and single["operators"] == [("prices", helper_release, "prices.count")]
    assert single["approved"] is False and len(single["sources"]) == 2
    assert any(n.endswith("/operators/helper.py") for n in single["sources"])
    assert ws.preview(single["capsule"])["unsupported_operators"]


@pytest.mark.parametrize("statement", [
    'import importlib\ncount = importlib.import_module("operators.helper").count',
    'from importlib import import_module\ncount = import_module("operators.helper").count',
    'count = __import__("operators.helper", fromlist=["count"]).count',
    'import importlib as loader\ncount = loader.import_module(name="operators.helper").count',
    'from importlib import import_module as load\ncount = load(".helper", "operators").count',
    'import builtins as api\ncount = api.__import__("operators", fromlist=("helper",)).helper.count',
    'from builtins import __import__ as load\ncount = load(name="operators.helper", fromlist=["count"]).count',
    'count = __import__("helper", level=1, fromlist=["count"]).count',
])
def test_explicit_library_lookup_cannot_freeze_only_the_entry(ws, statement, record_property):
    _install_entry(ws, "2.0.0", statement, dynamic=True)
    saved = ws.save(json.dumps(_graph()))
    result = _attempt(ws, saved, incomplete=True)
    record_property("literal_import", json.dumps({"source": statement, "freeze": result}))
    assert result == {"error": "build_failed"}
    assert not ws.capsules.exists()


def test_damaged_standalone_installation_does_not_shadow_a_distinct_version(ws, monkeypatch, record_property):
    example = analysis.discover()["example"]
    original = ws.save(json.dumps(example["graph"]))
    with pytest.raises(LibraryError) as conflict:
        _install_table_packages(ws, change="source")
    # Current releases reject mismatched validation evidence at packaging time.
    assert conflict.value.code == "library_manifest_invalid" and conflict.value.field == "operators"
    root, doc = make_package(ws.data.parent, library="tables", version="2.5.0")
    doc["operators"][0]["id"] = "table.group"
    (root / "library.json").write_text(json.dumps(doc), encoding="utf-8")
    install_library(ws.data, counting_wheel(root))
    graph = _graph("2.5.0")
    identity = graph["nodes"][0]["operator"]
    identity.update(library_id="tables", operator_id="table.group")
    saved = ws.save(json.dumps(graph))
    damaged = ws.data.parent / "damaged"
    shutil.copytree(TABLES, damaged)
    (damaged / "table.group/operator.py").write_bytes(b"# damaged\n")
    monkeypatch.setattr(analysis, "TABLES", damaged)
    report = analysis.discover(data=ws.data)
    assert "table.group" in report["table_library"]["invalid"]
    assert identity in report["unsupported_operators"]
    for call in (lambda: analysis.discover(data=ws.data, library_id="tables", operator_id="table.group", library_version="1.4.2"),
                 lambda: ws.save(json.dumps(example["graph"])),
                 lambda: ws.build(original["revision"], json.dumps(example["inputs"]))):
        with pytest.raises(analysis.AnalysisError) as rejected:
            call()
        assert rejected.value.code == "library_invalid"
    assert analysis.discover(data=ws.data, operator_id=identity["operator_id"], library_version="2.5.0")["unsupported_operators"] == [identity]
    actions = {}
    for name, call in (
        ("exact", lambda: analysis.discover(data=ws.data, **identity)),
        ("save", lambda: ws.save(json.dumps(graph))),
        ("build", lambda: ws.build(saved["revision"], json.dumps(RAW))),
    ):
        try:
            call()
            actions[name] = "ok"
        except analysis.AnalysisError as exc:
            actions[name] = exc.code
    record_property("independent_version", json.dumps({"available": identity, "actions": actions}))
    assert actions == {"exact": "ok", "save": "ok", "build": "ok"}
    item, = ws.list()["capsules"]
    assert item["run_supported"] is False
    capsule = item["capsule_id"]
    assert ws.preview(capsule)["unsupported_operators"] == [identity]
    with pytest.raises(analysis.AnalysisError) as denied:
        ws.preview(capsule, require_approved=True)
    assert denied.value.code == "invalid_plan"
    with pytest.raises(analysis.AnalysisError) as invalid:
        ws.assets()
    assert invalid.value.code == "library_invalid"
    assert not (ws.capsules / capsule / "runs").exists() and not (ws.base / "cache").exists()


@pytest.mark.parametrize("statement", [
    'import json',
    'import importlib\nmodule = importlib.import_module("json")',
    'from importlib import import_module\nmodule = import_module("independent.helper")',
    'count = service.import_module("operators.helper").count',
    'count = read_column("operators.helper")',
])
def test_unrelated_names_do_not_match_a_local_dependency(statement):
    code = statement + "\ndef run(inputs, params): return {}\n"
    assert collect("operators/count.py", {
        "operators/count.py": code, "json.py": "dummy = None", "operators/helper.py": "value = 1",
    }, assets=[{"id": "independent", "mount": "independent.whl"}]) == code


def test_different_releases_do_not_merge_or_shadow_source(ws, record_property):
    _install_entry(ws, "2.0.0", "from operators.helper import count")
    saved = ws.save(json.dumps(_graph()))
    _install(ws, "3.0.0")
    _install(ws, "4.0.0", changed="source")
    original = _attempt(ws, saved)
    assert original["operators"] == [("prices", "2.0.0", "prices.count")]
    assert len(original["sources"]) == 2
    other = ws.save(json.dumps(_graph("4.0.0")), base_revision=saved["revision"])
    unaffected = _attempt(ws, other)
    assert unaffected["operators"] == [("prices", "4.0.0", "prices.count")]
    assert len(unaffected["sources"]) == 1
    uninstall_library(ws.data, "prices", "2.0.0")
    assert _attempt(ws, saved) == {"error": "build_failed"}
    assert ws.show(saved["revision"]) == saved and ws.show(other["revision"]) == other
    assert _attempt(ws, other) == unaffected
    for result in (unaffected, original):
        assert result["approved"] is False
        assert ws.preview(result["capsule"])["unsupported_operators"]
    record_property("distinct_releases", json.dumps({"other": unaffected, "original": original}))


@pytest.mark.parametrize("statement", [
    "from ledger_rows.helper import count",
    "from ledger_rows import helper\ncount = helper.count",
    "import ledger_rows.monthly.helper as periods\ncount = periods.count",
    'from importlib import import_module\ncount = import_module("ledger_rows.helper").count',
    'count = __import__("ledger_rows.helper", fromlist=["count"]).count',
])
def test_missing_module_in_installed_namespace_cannot_freeze(ws, statement, record_property):
    folder, manifest = make_package(ws.data.parent)
    package = folder / "ledger_rows"
    package.mkdir()
    entry = package / "count.py"
    (folder / "operators/count.py").rename(entry)
    entry.write_text(statement + '\ndef run(inputs, params):\n    return {"rows": count(inputs["csv"])}\n',
                     encoding="utf-8")
    manifest["operators"][0]["entry"] = "ledger_rows.count:run"
    (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    install_library(ws.data, legacy_wheel(folder))

    saved = ws.save(json.dumps(_graph()))
    observed = _attempt(ws, saved, incomplete=True)
    record_property("missing_local_module", json.dumps({"statement": statement, "freeze": observed}))
    assert observed == {"error": "build_failed"}
    assert not ws.capsules.exists() and ws.show(saved["revision"]) == saved

    # A sibling can still be selected and reviewed from a pre-evidence capsule.
    other = _graph()
    other["nodes"][0]["operator"]["operator_id"] = "prices.length"
    capsule = _legacy_review(ws, ws.save(json.dumps(other), base_revision=saved["revision"]), RAW)
    original = json.loads((ws.capsules / capsule / "plan.json").read_bytes())
    assert list(frozen.inspect_history(original)[2]) == [("prices", "2.0.0", "prices.length")]
    with pytest.raises(ValueError):
        frozen.verify(original)


def test_declared_external_namespace_and_stdlib_do_not_require_library_source(ws):
    folder, manifest = make_package(ws.data.parent)
    package = folder / "ledger"
    package.mkdir()
    (package / "columns.py").write_text("amount = 1\n", encoding="utf-8")
    source = counter_entry("from csv import reader\nfrom ledger_rates.rows import count",
                           'count(reader(inputs["csv"].splitlines()))')
    (folder / "operators/count.py").write_bytes(source)
    dependency = ledger_dependency(folder, manifest["operators"][0])
    (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    install_library(ws.data, counting_wheel(folder, dependency=dependency))
    result = _attempt(ws, ws.save(json.dumps(_graph())))
    assert result["approved"] is False and len(result["sources"]) == 1
    plan = json.loads((ws.capsules / result["capsule"] / "plan.json").read_bytes())
    assert plan["files"][result["sources"][0]].encode() == source
    assert list(frozen.asset_declarations(plan)) == [manifest["operators"][0]["assets"]]
