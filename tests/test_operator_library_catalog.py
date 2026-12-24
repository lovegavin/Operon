"""Installed declarations across the interfaces in docs/protocol/operator-library.md."""

import asyncio
import json
import os
import socket
import subprocess
import sys

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from operon.accounts import Accounts
from operon.libraries import LibraryError, build_library_wheel, install_library, list_operators, show_operator
from src.web.v0 import create_app
from sales_library import NAME, _install, _source
from test_studio_analysis_live import _serve_studio


OLD, NEW = "1.9.0", "1.10.0"
COUNT = NAME + ".count"
ORIGINAL, UPDATED = "1.2.0", "release_2+cpu"
URL = "https://example.invalid"


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    for key in tuple(os.environ):
        if key.startswith("OPERON_"):
            monkeypatch.delenv(key)

    data = tmp_path / "data"
    _install(tmp_path, URL, version=OLD)
    source = tmp_path / "newer"
    doc = _source(source, URL, version=NEW)
    count, _, empty = doc["operators"]
    count.update(version=UPDATED, title="Updated count",
                 parameters={"limit": {"type": "integer", "required": True}})
    doc["operators"].remove(empty)
    (source / "library.json").write_text(json.dumps(doc), encoding="utf-8")
    module = source / "operators/count.py"
    module.write_text('raise AssertionError("catalog must not import operators")\n' +
                      module.read_text(encoding="utf-8"), encoding="utf-8")
    install_library(data, build_library_wheel(source))
    return tmp_path


def test_exact_declaration_selection_and_ambiguous_versions(catalog):
    data = catalog / "data"
    rows = list_operators(data, library=NAME)
    assert [(row["version"], row["implementation_version"]) for row in rows if row["id"] == COUNT] == [
        (OLD, ORIGINAL), (NEW, UPDATED)]
    for name, filters in [(COUNT, {}), (NAME + ".total", {"implementation_version": ORIGINAL})]:
        with pytest.raises(LibraryError) as exc:
            show_operator(data, NAME, name, **filters)
        assert exc.value.code == "operator_ambiguous"
        assert exc.value.detail["available"] == [OLD, NEW]

    assert show_operator(data, NAME, NAME + ".empty")["version"] == OLD
    assert show_operator(data, NAME, COUNT, implementation_version=ORIGINAL)["version"] == OLD
    for row in rows:
        selected = show_operator(data, NAME, row["id"], library_version=row["version"])
        assert {key: selected[key] for key in row} == row
        assert selected["declaration"]["version"] == row["implementation_version"]
    with pytest.raises(LibraryError, match="not installed"):
        show_operator(data, NAME, NAME + ".empty", library_version=NEW)
    with pytest.raises(LibraryError) as exc:
        show_operator(data, NAME, COUNT, library_version=OLD, implementation_version=UPDATED)
    assert exc.value.code == "operator_version_unavailable"
    assert exc.value.detail["available"] == [ORIGINAL]


def test_changed_package_does_not_redirect_a_selection(catalog):
    data = catalog / "data"
    package = data / "libraries" / NAME / NEW / "operon_library" / NAME
    (package / "operators/count.py").write_text("def run(inputs, params): return {}\n", encoding="utf-8")
    assert {row["version"] for row in list_operators(data)} == {OLD}
    for operation, args in [(list_operators, {}), (show_operator, {"operator_id": COUNT})]:
        with pytest.raises(LibraryError) as exc:
            operation(data, library=NAME, library_version=NEW, **args)
        assert exc.value.code == "library_version_unavailable"
        assert exc.value.detail["available"] == [OLD]


@pytest.mark.parametrize("action", ["list", "show"])
def test_changed_during_lookup_cannot_supply_a_stale_declaration(catalog, monkeypatch, action):
    from operon.libraries import installer

    data = catalog / "data"
    scan = installer._scan_libraries

    def scan_then_change(*args, **kwargs):
        entries = scan(*args, **kwargs)
        package = data / "libraries" / NAME / NEW / "operon_library" / NAME
        (package / "library.json").unlink()
        return entries

    monkeypatch.setattr(installer, "_scan_libraries", scan_then_change)
    with pytest.raises(LibraryError) as exc:
        if action == "list":
            list_operators(data, library=NAME, library_version=NEW)
        else:
            show_operator(data, NAME, COUNT)
    assert exc.value.code == "library_digest_mismatch"
    assert str(catalog) not in str(exc.value)


def _base(root):
    return ["-B", "-m", "operon.entry", "--root", str(root)]


def _cli(root, *args, code=0, text=False):
    flags = [] if text else ["--json"]
    proc = subprocess.run([sys.executable, *_base(root), *flags, "operator", *args],
                          capture_output=True, encoding="utf-8", timeout=20)
    assert proc.returncode == code
    if text:
        return proc.stdout
    return json.loads(proc.stderr)["error"] if code else json.loads(proc.stdout)


def test_cli_versions_and_names(catalog):
    table = _cli(catalog, "list", "--library", NAME, text=True)
    header = table.splitlines()[0]
    assert "LIBRARY VERSION" in header and "IMPLEMENTATION VERSION" in header
    assert any(COUNT in line and NEW in line and UPDATED in line for line in table.splitlines())
    assert len(_cli(catalog, "list", "--library", NAME)["operators"]) == 5
    previous = _cli(catalog, "list", "--library", NAME, "--library-version", OLD)["operators"]
    assert len(previous) == 3 and all(row["library_version"] == OLD for row in previous)
    assert _cli(catalog, "list", "--implementation-version", "missing")["operators"] == []
    assert _cli(catalog, "show", NAME + ".empty")["library_version"] == OLD
    error = _cli(catalog, "show", COUNT, code=4)
    assert error["code"] == "operator_ambiguous"
    assert error["details"]["available"] == [OLD, NEW]
    assert "--library-version" in error["message"]
    selected = _cli(catalog, "show", COUNT, "--implementation-version", UPDATED)
    assert selected["name"] == COUNT and selected["version"] == UPDATED
    assert selected["library_version"] == NEW and selected["implementation_version"] == UPDATED
    for name in ("count", COUNT):
        assert _cli(catalog, "show", "--library", NAME, "--operator", name,
                    "--library-version", NEW) == selected
    for args in [(COUNT, "--library", NAME), ("--library", "other", "--operator", COUNT)]:
        assert _cli(catalog, "show", *args, code=2)["code"] == "usage_error"
    assert _cli(catalog, "list", "--library", "", code=4)["code"] == "library_name_invalid"


def test_agent_cli_http_mcp_select_the_same_declaration(catalog, record_property):
    accounts = Accounts(catalog / "data", catalog / "secrets")
    password = "Catalog-Reader-12345"
    accounts.create("reader", "agent", password=password)
    command = [sys.executable, *_base(catalog), "login", "--user", "reader", "--password-stdin"]
    subprocess.run(command, input=password + "\n", capture_output=True, encoding="utf-8", timeout=20, check=True)
    filters = {"library": NAME, "library_version": NEW, "implementation_version": UPDATED}
    flags = ["--library", NAME, "--library-version", NEW, "--implementation-version", UPDATED]
    listed = _cli(catalog, "list", *flags)
    row, = listed["operators"]
    assert (row["name"], row["id"], row["version"], row["library_version"]) == (COUNT, COUNT, UPDATED, NEW)
    detail = _cli(catalog, "show", "--operator", row["name"], *flags)
    assert all(detail[key] == value for key, value in row.items())
    assert detail["inputs"] == {"csv": "text"} and detail["outputs"] == {"rows": "json"}
    assert detail["parameters"] == {"limit": {"type": "integer", "required": True}}
    assert detail["environment"] == [f["id"] for f in detail["assets"]] == ["prices", "regions"]
    assert not {"interpreter", "runtime", "source", "path"}.intersection(detail)
    all_rows = _cli(catalog, "list")
    invalid = [
        ("list", {"implementation_version": 1}),
        ("show", {**filters, "operator": False}),
        ("show", {**filters, "operator": COUNT, "library_version": None}),
    ]
    cases = [
        ("list", {}, all_rows),
        ("list", {"library": NAME}, all_rows),
        ("list", filters, listed),
        ("show", {**filters, "operator": row["id"]}, detail),
        ("show", {"library": NAME, "operator": "count", "implementation_version": UPDATED}, detail),
        ("show", {"library": NAME, "operator": COUNT}, "operator_ambiguous"),
        ("show", {**filters, "operator": COUNT, "library_version": OLD}, "operator_version_unavailable"),
        ("list", {"library": NAME, "library_version": "9.0.0"}, "library_version_unavailable"),
        ("list", {"library": NAME, "library_version": "--unknown"}, "library_version_invalid"),
        ("list", {"implementation_version": ""}, "invalid_argument"),
        ("list", {"library_version": OLD}, "library_name_invalid"),
        ("show", {"library": NAME, "operator": "total", "implementation_version": ORIGINAL}, "operator_ambiguous"),
    ]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        with _serve_studio(create_app(catalog), sock), httpx.Client(base_url=origin, trust_env=False, timeout=15) as client:
            login = client.post("/api/auth/login", json={"account": "reader", "password": password})
            login.raise_for_status()
            client.headers["Authorization"] = "Bearer " + login.json()["token"]
            for verb, args in invalid:
                response = client.post("/api/execute", json={"command": "operator." + verb, "args": args})
                assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_argument"
            for verb, args, expected in cases:
                reply = client.post("/api/execute", json={"command": "operator." + verb, "args": args}).json()
                if isinstance(expected, str):
                    assert not reply["ok"] and reply["error"]["code"] == expected
                    if expected == "operator_ambiguous":
                        assert reply["error"]["detail"]["available"] == [OLD, NEW]
                else:
                    assert reply["ok"] and reply["result"] == expected

    async def via_stdio():
        key = accounts.issue_mcp_key("reader", scope="operator.list,operator.show")["key"]
        config = StdioServerParameters(command=sys.executable, args=[*_base(catalog), "mcp", "serve"],
                                       env={"OPERON_MCP_TOKEN": key})
        async with stdio_client(config) as streams, ClientSession(*streams) as session:
            await session.initialize()
            schemas = {item.name: item.inputSchema for item in (await session.list_tools()).tools}
            assert set(schemas) == {"operator__list", "operator__show"}
            for schema in schemas.values():
                assert filters.keys() <= schema["properties"].keys()
            for verb, args in invalid:
                reply = await session.call_tool("operator__" + verb, args)
                assert reply.isError and "string" in reply.content[0].text
            for verb, args, expected in cases:
                reply = await session.call_tool("operator__" + verb, args)
                body = json.loads(reply.content[0].text)
                if isinstance(expected, str):
                    assert reply.isError and body["error"]["code"] == expected
                    if expected == "operator_ambiguous":
                        assert body["error"]["details"]["available"] == [OLD, NEW]
                else:
                    assert not reply.isError and body == expected

    asyncio.run(asyncio.wait_for(via_stdio(), timeout=30))
    record_property("operator_selection", json.dumps(filters | {"name": COUNT}))
    total = len(cases) + len(invalid)
    record_property("transport_cases", json.dumps({"http": total, "mcp_stdio": total}))
