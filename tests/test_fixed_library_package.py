"""Local library packages must use docs/protocol/{operator,operator-library}.md."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from operonsi import root_maintenance
from operonsi.graphs.bindings import validate_declaration
from operonsi.libraries import (
    LibraryError, build_library_wheel, install_library, list_libraries,
    list_operators, read_library_wheel, show_operator, uninstall_library,
)
from library_fixtures import legacy_wheel
from scripts.build_operator_runtime import runtime_declaration
from operonsi.libraries.manifest import validate_manifest


def declaration(library="prices", name="count", version="2.0.0"):
    return {
        "library_id": library, "library_version": version, "operator_id": f"{library}.{name}",
        "inputs": {"csv": "text"}, "outputs": {"rows": "form"},
        "parameters": {"limit": {"type": "integer", "required": False}},
        **runtime_declaration(),
    }


def make_package(base, library="prices", version="2.0.0"):
    source = base / f"{library}-{version}"
    source.mkdir()
    folder = source / "operators"
    folder.mkdir()
    operators = []
    for name in ("count", "length"):
        metadata = declaration(library, name, version)
        validate_declaration(metadata)
        metadata.pop("library_id")
        metadata.pop("library_version")
        operators.append({"entry": f"operators.{name}:run", "title": name,
                          "id": metadata.pop("operator_id"), **metadata})
        (folder / (name + ".py")).write_text(
            'def run(inputs, params):\n'
            '    return {"rows": {"dims": ["sample", "feature"], "data": [[len(inputs["csv"].splitlines())]],\n'
            '                     "labels": {"sample": {"table": 0}, "feature": {"count": 0}},\n'
            '                     "info": {"missing_code": None}, "axis_info": {}}}\n',
            encoding="utf-8",
        )
    document = {"library": {"name": library, "version": version}, "operators": operators}
    (source / "library.json").write_text(json.dumps(document), encoding="utf-8")
    return source, document


def test_packaged_operators_bind_to_the_library_release_without_an_interpreter(tmp_path, record_property):
    source, document = make_package(tmp_path)
    wheel = legacy_wheel(source)
    manifest = read_library_wheel(wheel)["manifest"]
    assert set(manifest) == {"library", "operators"}
    assert all(not {"slot", "runtime", "protocol", "interpreter", "name", "version",
                    "operator_id", "library_id", "library_version"} & set(op) for op in manifest["operators"])
    store = tmp_path / "data"
    installed = install_library(store, wheel)
    assert installed["version"] == "2.0.0"
    assert list_libraries(store)[0]["operators"] == ["prices.count", "prices.length"]
    for row in list_operators(store):
        declaration_fields = declaration(name=row["operator_id"].split(".")[1])
        assert row["library_version"] == "2.0.0" and row["library_id"] == "prices"
        info = show_operator(store, "prices", row["operator_id"])
        assert info["declaration"] == declaration_fields
        assert info["form_counts"] == row["form_counts"] == {"inputs": 0, "outputs": 1}
        validate_declaration(info["declaration"])
        detail = root_maintenance.operator_show(store, row["operator_id"], library="prices", library_version="2.0.0")
        assert detail == info and detail["declaration"] == declaration_fields
        assert "runtime" not in detail and detail["library_version"] == "2.0.0"
    versions = [(row["library_id"], row["library_version"], row["operator_id"])
                for row in root_maintenance.operator_list(store, library="prices")]
    assert versions == [("prices", "2.0.0", "prices.count"), ("prices", "2.0.0", "prices.length")]
    record_property("operator_library_versions", json.dumps(versions))
    uninstall_library(store, "prices", "2.0.0")
    assert not list_operators(store)


def test_legacy_interpreter_requests_are_rejected_before_install(tmp_path):
    source, doc = make_package(tmp_path)
    legacy = {
        "schema": "operator-sdk/1", "library": doc["library"],
        "operators": [{"id": "prices.count", "title": "Count", "entry": "operators.count:run",
                       "params_schema": {"type": "object", "properties": {}},
                       "outputs": [{"name": "rows", "type": "table"}], "artifacts": [],
                       "runtime": {"slot": {"name": "python", "protocol": 1}}}],
        "requires": {"sdk": "operator-sdk/1", "python": ">=3.10"},
    }
    (source / "library.json").write_text(json.dumps(legacy), encoding="utf-8")
    with pytest.raises(LibraryError, match="schema|runtime|unsupported"):
        build_library_wheel(source)
    assert not list(tmp_path.rglob("*.whl"))


@pytest.mark.parametrize("key", ["inputs", "outputs", "id", "parameters", "assets", "environment", "python_runtime"])
def test_each_packaged_operator_must_declare_all_fields(tmp_path, key):
    _, doc = make_package(tmp_path)
    del doc["operators"][1][key]
    with pytest.raises(LibraryError) as exc:
        validate_manifest(doc)
    assert exc.value.field.startswith("operators[1]")


@pytest.mark.parametrize("key", ["runtime", "slot", "interpreter", "protocol", "protocol_version", "extra"])
@pytest.mark.parametrize("at", ["library", "operator", "package"])
def test_no_independent_runtime_choices(tmp_path, key, at):
    _, doc = make_package(tmp_path)
    node = {"library": doc["library"], "operator": doc["operators"][0], "package": doc}[at]
    node[key] = {"name": "python", "version": 1}
    with pytest.raises(LibraryError) as exc:
        validate_manifest(doc)
    assert key in str(exc.value.field)


@pytest.mark.parametrize("content", [
    "run = None", "# def run(inputs, params): ...", "def run(): return {}",
    "def run(inputs, params, extra): return {}", "def run(inputs, params):\n  missing =",
    "async def run(inputs, params): return {}", "def run(inputs, params): pass\ndef run(inputs, params): pass",
])
def test_operator_source_has_one_callable_entry_without_importing(tmp_path, content):
    source, _ = make_package(tmp_path)
    (source / "operators/count.py").write_text(content, encoding="utf-8")
    with pytest.raises(LibraryError) as exc:
        build_library_wheel(source)
    assert exc.value.field == "operators[0].entry"


def test_installation_and_catalog_never_import_sources(tmp_path):
    source, _ = make_package(tmp_path)
    path = source / "operators/count.py"
    path.write_text('raise AssertionError("unexpected import")\n' + path.read_text(encoding="utf-8"), encoding="utf-8")
    store = tmp_path / "data"
    install_library(store, legacy_wheel(source))
    assert [item["operator_id"] for item in list_operators(store)] == ["prices.count", "prices.length"]


@pytest.mark.parametrize("field", ["version", "name", "library_id", "library_version", "operator_id"])
def test_packaged_operator_cannot_override_its_identity(tmp_path, field):
    _, document = make_package(tmp_path)
    document["operators"][0][field] = "unexpected"
    with pytest.raises(LibraryError) as exc:
        validate_manifest(document)
    assert exc.value.field == "operators[0]." + field


def test_local_ids_are_exact_across_libraries_and_releases(tmp_path):
    store = tmp_path / "data"
    releases = [("alpha", "1.0.0"), ("alpha", "2.0.0"), ("beta", "1.0.0")]
    for library, version in releases:
        folder, document = make_package(tmp_path, library, version)
        for item, identifier in zip(document["operators"], ("count", "other.count"), strict=True):
            item["id"] = identifier
        (folder / "library.json").write_bytes(json.dumps(document).encode())
        install_library(store, legacy_wheel(folder))
    assert [(op["library_id"], op["library_version"], op["operator_id"])
            for op in list_operators(store)] == [
        (*release, identifier) for release in releases for identifier in ("count", "other.count")
    ]
    for library, version in releases:
        item = show_operator(store, library, "count", library_version=version)
        assert item["declaration"] == {**declaration(library, version=version), "operator_id": "count"}
        with pytest.raises(LibraryError, match="not installed"):
            show_operator(store, library, f"{library}.count", library_version=version)


def test_duplicate_json_fields_cannot_change_the_installed_declaration(tmp_path):
    source, _ = make_package(tmp_path)
    path = source / "library.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"version":', '"version":"0.1.0","version":', 1),
                    encoding="utf-8")
    with pytest.raises(LibraryError, match="duplicate"):
        build_library_wheel(source)
