"""Graph validation with ordinary, synthetic table declarations only."""

from copy import deepcopy

import pytest

from operonsi.graphs.bindings import normalize, validate_declaration
from scripts.build_operator_runtime import runtime_declaration


@pytest.fixture
def catalog():
    read = {
        "library_id": "prices", "library_version": "1.0.0", "operator_id": "table.read", "inputs": {"csv": "text"},
        "outputs": {"rows": "form", "header": "json"},
        "parameters": {"limit": {"type": "integer", "required": True},
                       "title": {"type": "string", "required": False},
                       "ratio": {"type": "number", "required": False},
                       "trim": {"type": "boolean", "required": False}},
        **runtime_declaration(),
    }
    merge = {
        "library_id": "prices", "library_version": "2.0.0", "operator_id": "table.merge", "inputs": {"left": "form", "right": "form"},
        "outputs": {"rows": "form"}, "parameters": {}, **runtime_declaration(),
    }
    return {(item["library_id"], item["library_version"], item["operator_id"]): item for item in (read, merge)}


@pytest.fixture
def graph():
    def reader(node):
        return {"id": node, "operator": {"library_id": "prices", "library_version": "1.0.0", "operator_id": "table.read"},
                "inputs": {"csv": "input.data"}, "params": {"limit": 10}}

    return {
        "graph_id": "table_demo", "name": "汇总表",
        "inputs": {"data": {"type": "text", "file": "sample 表.csv"}},
        "nodes": [
            {"id": "a", "operator": {"library_id": "prices", "library_version": "2.0.0", "operator_id": "table.merge"},
             "inputs": {"left": "b.rows", "right": "c.rows"}, "params": {}},
            reader("c"), reader("b"), reader("z"),
        ],
        "outputs": {},
    }


def test_stable_layers_and_independent_result(graph, catalog):
    graph["nodes"][1]["params"].update(title="demo", ratio=1, trim=True)
    graph["nodes"][2]["params"]["ratio"] = 0.25
    original = deepcopy(graph)
    result = normalize(graph, catalog)
    assert graph == original
    assert [node["id"] for node in result["nodes"]] == ["b", "c", "z", "a"]
    assert normalize(result, catalog) == result
    assert normalize({**graph, "nodes": graph["nodes"][::-1]}, catalog) == result
    result["inputs"]["data"]["file"] = "other.csv"
    result["nodes"][0]["operator"].clear()
    result["nodes"][0]["params"].clear()
    result["nodes"][0]["inputs"].clear()
    result["outputs"].clear()
    assert graph == original


def test_optional_name_and_shared_predecessor(graph, catalog):
    del graph["name"]
    graph["nodes"][0]["inputs"]["right"] = "b.rows"
    assert "name" not in normalize(graph, catalog)


@pytest.mark.parametrize("field", ["library_id", "library_version", "operator_id", "inputs", "outputs", "parameters", "assets", "environment", "python_runtime"])
def test_all_declaration_fields_required(catalog, field):
    declaration = catalog["prices", "1.0.0", "table.read"]
    del declaration[field]
    with pytest.raises(ValueError):
        validate_declaration(declaration)


@pytest.mark.parametrize("change", [
    {"operator_id": "a..b"}, {"operator_id": "../a"}, {"library_version": ""}, {"library_version": 2},
    {"assets": ["unavailable"]}, {"environment": ["extra"]}, {"environment": {}}, {"assets": None},
    {"slot": "old"}, {"source": "not metadata"}, {"inputs": {"data": "csv"}},
    {"outputs": {"bad.port": "text"}}, {"outputs": {}}, {"parameters": []},
    {"parameters": {"n": {"type": "integer", "required": 1}}},
    {"parameters": {"n": {"type": "list", "required": True}}},
    {"parameters": {"n": {"type": "number", "required": False, "default": 1}}},
])
def test_invalid_declarations_rejected_even_when_catalog_key_exists(graph, catalog, change):
    declaration = catalog["prices", "1.0.0", "table.read"]
    declaration.update(change)
    with pytest.raises(ValueError):
        validate_declaration(declaration)
    with pytest.raises(ValueError):
        normalize(graph, catalog)


def test_no_version_substitution(graph, catalog):
    declaration = catalog["prices", "1.0.0", "table.read"]
    declaration["library_version"] = "1.0.1"
    assert validate_declaration(declaration) is None
    with pytest.raises(ValueError, match="does not match"):
        normalize(graph, catalog)
    del catalog["prices", "1.0.0", "table.read"]
    catalog["prices", "1.0.1", "table.read"] = declaration
    with pytest.raises(ValueError, match="unavailable"):
        normalize(graph, catalog)


@pytest.mark.parametrize("field", ["library_id", "library_version", "operator_id"])
def test_binding_requires_each_identity_component(graph, catalog, field):
    del graph["nodes"][1]["operator"][field]
    with pytest.raises(ValueError, match="missing fields"):
        normalize(graph, catalog)


@pytest.mark.parametrize("legacy", [{"name": "table.read"}, {"version": "1.0.0"}, {"operator_version": "1.0.0"}])
def test_no_legacy_aliases_alongside_valid_identity(graph, catalog, legacy):
    graph["nodes"][1]["operator"].update(legacy)
    with pytest.raises(ValueError, match="unexpected fields"):
        normalize(graph, catalog)
    with pytest.raises(ValueError, match="unexpected fields"):
        validate_declaration({**catalog["prices", "1.0.0", "table.read"], **legacy})


def test_no_cross_library_substitution(graph, catalog):
    declaration = catalog.pop(("prices", "1.0.0", "table.read"))
    catalog["other", "1.0.0", "table.read"] = {**declaration, "library_id": "other"}
    with pytest.raises(ValueError, match="unavailable"):
        normalize(graph, catalog)
    for reader in graph["nodes"][1:]:
        reader["operator"]["library_id"] = "other"
    result = normalize(graph, catalog)
    assert {node["operator"]["library_id"] for node in result["nodes"]} == {"prices", "other"}


@pytest.mark.parametrize("filename", [
    None, "", ".", "..", "../sample.csv", "sub/sample.csv", r"sub\sample.csv", "/a.csv",
    r"C:\a.csv", "C:a.csv", "a.csv:stream", "a.csv.", "a.csv ", "a\0.csv", "a\n.csv", "*.csv",
    "CON", "aux.txt", "com1.csv", "LPT².csv", "NUL .txt", "a" * 256,
])
def test_raw_input_requires_portable_basename(graph, catalog, filename):
    graph["inputs"]["data"]["file"] = filename
    with pytest.raises(ValueError):
        normalize(graph, catalog)


@pytest.mark.parametrize("change", [
    {"graph_id": "../x"}, {"name": " "}, {"nodes": []}, {"nodes": {}}, {"outputs": []},
    {"outputs": {"merged": "a.rows"}}, {"outputs": {"headers": "z.header"}},
    {"outputs": {"summary": "input.data"}}, {"outputs": {"summary": "a.unknown"}},
    {"outputs": {"bad.label": "a.rows"}}, {"outputs": {"summary": "missing.rows"}},
    {"inputs": {"data": {"type": "json", "file": "file.json"}}},
    {"inputs": {"data": {"type": "text", "file": "file.csv", "path": "/tmp"}}},
    {"revision": 1}, {"schema": "old"}, {"interpreter": "other"}, {"results": {}},
])
def test_strict_graph_shape_and_final_outputs(graph, catalog, change):
    with pytest.raises(ValueError):
        normalize({**graph, **change}, catalog)


@pytest.mark.parametrize("change", [
    {"slot": "legacy"}, {"id": "input"}, {"id": "c"}, {"id": "a.b"},
    {"operator": {"name": "table.read"}}, {"operator": {"name": "table.read", "version": []}},
    {"operator": {"library_id": "prices", "library_version": "1.0.0", "operator_id": "table.read", "library": "x"}},
    {"inputs": {}}, {"inputs": {"csv": "input.data", "extra": "input.data"}},
    {"inputs": {"csv": "input.missing"}}, {"inputs": {"csv": "x.header"}},
    {"inputs": {"csv": "b.noport"}}, {"inputs": {"csv": "b.rows"}},
    {"inputs": {"csv": "input.data.more"}}, {"inputs": {"csv": None}},
    {"params": {}}, {"params": {"limit": 1, "unknown": True}}, {"params": {"limit": True}},
    {"params": {"limit": 1.0}}, {"params": {"limit": 1, "ratio": True}},
    {"params": {"limit": 1, "ratio": float("nan")}}, {"params": {"limit": 1, "ratio": float("inf")}},
    {"params": {"limit": 1, "trim": 1}}, {"params": {"limit": 1, "title": None}},
])
def test_strict_node_bindings(graph, catalog, change):
    graph["nodes"][2].update(change)
    with pytest.raises(ValueError):
        normalize(graph, catalog)


def test_unused_raw_input(graph, catalog):
    graph["inputs"]["spare"] = {"file": "unused.csv", "type": "text"}
    with pytest.raises(ValueError, match="unused"):
        normalize(graph, catalog)


@pytest.mark.parametrize("upstream", ["b", "c"])
def test_self_and_multi_node_cycles(graph, catalog, upstream):
    for node in graph["nodes"][1:3]:
        node.update(operator=graph["nodes"][0]["operator"], params={},
                    inputs={"left": "z.rows", "right": f"{upstream}.rows" if node["id"] == "b" else "b.rows"})
    with pytest.raises(ValueError, match="cycle"):
        normalize(graph, catalog)
