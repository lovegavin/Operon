"""Installed declarations across the interfaces in docs/protocol/operator-library.md."""

import asyncio
import contextlib
import io
import json
import os
import socket
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session

from operon import entry, mcp_server
from operon.accounts import Accounts
from operon.libraries import (LibraryError, install_library, list_operators,
                              read_library_wheel, show_operator)
from src.web.v0 import create_app
from library_fixtures import legacy_wheel
from sales_library import NAME, RUNTIME, _install, _source
from scripts.build_operator_runtime import runtime_declaration
from test_studio_analysis_live import _serve_studio


OLD, NEW = "1.9.0", "1.10.0"
COUNT = "count"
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
    count.update(title="Updated count",
                 parameters={"limit": {"type": "integer", "required": True}})
    doc["operators"].remove(empty)
    (source / "operators/empty.asset-plan.json").unlink()
    (source / "library.json").write_text(json.dumps(doc), encoding="utf-8")
    module = source / "operators/count.py"
    module.write_text('raise AssertionError("catalog must not import operators")\n' +
                      module.read_text(encoding="utf-8"), encoding="utf-8")
    install_library(data, legacy_wheel(source))
    return tmp_path


def test_exact_declaration_selection_and_ambiguous_versions(catalog):
    data = catalog / "data"
    rows = list_operators(data, library=NAME)
    assert [(row["library_id"], row["library_version"]) for row in rows if row["operator_id"] == COUNT] == [
        (NAME, OLD), (NAME, NEW)]
    for operator_id in (COUNT, "total"):
        with pytest.raises(LibraryError) as exc:
            show_operator(data, NAME, operator_id)
        assert exc.value.code == "operator_ambiguous"
        assert exc.value.detail["available"] == [OLD, NEW]

    assert show_operator(data, NAME, "empty")["library_version"] == OLD
    for row in rows:
        selected = show_operator(data, NAME, row["operator_id"], library_version=row["library_version"])
        assert {key: selected[key] for key in row} == row
        for key in ("library_id", "library_version", "operator_id"):
            assert selected["declaration"][key] == row[key]
        for record in (row, selected, selected["declaration"]):
            assert not {"name", "version", "implementation_version", "library", "id"}.intersection(record)
    with pytest.raises(LibraryError, match="not installed"):
        show_operator(data, NAME, "empty", library_version=NEW)
    with pytest.raises(LibraryError, match="not installed"):
        show_operator(data, NAME, NAME + ".count", library_version=NEW)
    with pytest.raises(TypeError):
        show_operator(data, NAME, COUNT, library_version=OLD, implementation_version=NEW)


def test_changed_package_does_not_redirect_a_selection(catalog):
    data = catalog / "data"
    package = data / "libraries" / NAME / NEW / "operon_library" / NAME
    (package / "operators/count.py").write_text("def run(inputs, params): return {}\n", encoding="utf-8")
    assert {row["library_version"] for row in list_operators(data)} == {OLD}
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
        return proc.stderr if code else proc.stdout
    return json.loads(proc.stderr)["error"] if code else json.loads(proc.stdout)


def test_cli_versions_and_names(catalog):
    table = _cli(catalog, "list", "--library", NAME, text=True)
    header = table.splitlines()[0]
    assert "LIBRARY VERSION" in header and "IMPLEMENTATION VERSION" not in header
    assert "FORMS IN" in header and "FORMS OUT" in header
    assert any(COUNT in line and NEW in line and NAME in line for line in table.splitlines())
    assert len(_cli(catalog, "list", "--library", NAME)["operators"]) == 5
    previous = _cli(catalog, "list", "--library", NAME, "--library-version", OLD)["operators"]
    assert len(previous) == 3 and all(row["library_version"] == OLD for row in previous)
    selected = _cli(catalog, "show", "--library", NAME, "--operator-id", COUNT, "--library-version", NEW)
    assert selected["operator_id"] == COUNT and selected["library_id"] == NAME
    assert selected["library_version"] == NEW and selected["title"] == "Updated count"
    for args in [(COUNT,), ("--library", NAME, "--operator-id", COUNT),
                 ("--library", NAME, "--operator", COUNT, "--library-version", NEW)]:
        assert "usage:" in _cli(catalog, "show", *args, code=2, text=True)
    assert _cli(catalog, "list", "--library", "", code=4)["code"] == "library_name_invalid"


def test_agent_cli_http_mcp_select_the_same_declaration(catalog, record_property):
    accounts = Accounts(catalog / "data", catalog / "secrets")
    password = "Catalog-Reader-12345"
    accounts.create("reader", "agent", password=password)
    command = [sys.executable, *_base(catalog), "login", "--user", "reader", "--password-stdin"]
    subprocess.run(command, input=password + "\n", capture_output=True, encoding="utf-8", timeout=20, check=True)
    filters = {"library": NAME, "library_version": NEW}
    flags = ["--library", NAME, "--library-version", NEW]
    listed = _cli(catalog, "list", *flags)
    row, = [item for item in listed["operators"] if item["operator_id"] == COUNT]
    assert (row["library_id"], row["library_version"]) == (NAME, NEW)
    detail = _cli(catalog, "show", "--operator-id", row["operator_id"], *flags)
    assert all(detail[key] == value for key, value in row.items())
    declaration = detail["declaration"]
    assert declaration["inputs"] == {"csv": "text"} and declaration["outputs"] == {"rows": "form"}
    assert declaration["parameters"] == {"limit": {"type": "integer", "required": True}}
    assert declaration["environment"] == [f["id"] for f in declaration["assets"]] == ["prices", "regions", RUNTIME]
    assert declaration["python_runtime"] == dict(runtime_declaration()["python_runtime"], asset=RUNTIME)
    assert not {"interpreter", "runtime", "source", "path"}.intersection(detail)
    all_rows = _cli(catalog, "list")
    sales = _cli(catalog, "list", "--library", NAME)
    tables = _cli(catalog, "list", "--library", "tables", "--library-version", "1.4.1")
    assert {row["operator_id"] for row in tables["operators"]} == {
        "table.group", "table.m49_region", "chart.bar", "report.summary"}
    assert all_rows["operators"] == sales["operators"] + tables["operators"]
    group = _cli(catalog, "show", "--library", "tables", "--library-version", "1.4.1",
                 "--operator-id", "table.group")
    assert group["declaration"]["operator_id"] == "table.group"
    assert "missing_code" in group["form_info"]["en"]
    assert group["form_counts"] == {"inputs": 0, "outputs": 1}
    assert "form_counts" not in group["declaration"]
    for op in tables["operators"]:
        reader = op["operator_id"] in ("table.group", "table.m49_region")
        assert op["form_counts"] == {"inputs": int(not reader), "outputs": int(reader)}
    assert {key: value for key, value in group.items() if key not in {"declaration", "form_info", "validation", "asset_plan", "documentation"}} in tables["operators"]
    invalid = [
        ("list", {"implementation_version": "1.2.3"}),
        ("show", {**filters, "operator": COUNT}),
        ("show", {**filters, "operator_id": False}),
        ("show", {**filters, "operator_id": COUNT, "library_version": None}),
        ("show", {"library": NAME, "operator_id": COUNT}),
    ]
    cases = [
        ("list", {}, all_rows),
        ("list", {"library": NAME}, sales),
        ("list", {"library": "tables", "library_version": "1.4.1"}, tables),
        ("show", {"library": "tables", "library_version": "1.4.1", "operator_id": "table.group"}, group),
        ("list", filters, listed),
        ("show", {**filters, "operator_id": row["operator_id"]}, detail),
        ("show", {**filters, "operator_id": NAME + ".count"}, "library_not_installed"),
        ("show", {**filters, "operator_id": "empty"}, "library_not_installed"),
        ("list", {"library": NAME, "library_version": "9.0.0"}, "library_version_unavailable"),
        ("list", {"library": NAME, "library_version": "--unknown"}, "library_version_invalid"),
        ("list", {"library_version": OLD}, "library_name_invalid"),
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
                assert reply.isError, (verb, args, reply.content)
            for verb, args, expected in cases:
                reply = await session.call_tool("operator__" + verb, args)
                body = json.loads(reply.content[0].text)
                if isinstance(expected, str):
                    assert reply.isError and body["error"]["code"] == expected
                else:
                    assert not reply.isError and body == expected

    asyncio.run(asyncio.wait_for(via_stdio(), timeout=30))
    record_property("operator_selection", json.dumps(filters | {"operator_id": COUNT}))
    total = len(cases) + len(invalid)
    record_property("transport_cases", json.dumps({"http": total, "mcp_stdio": total}))


def test_readers_project_exact_approved_bindings_across_surfaces(tmp_path, record_property):
    """Keep reader roles as a projection of approved complete identities."""
    from scripts.build_official_library import build
    from test_portable_reader_inventory import WHEELS as archived

    WHEELS = {**archived, "2.7.1": "7149049688a8ee94e45b83c392a635a15c77d6ea55aa0038da026f9636ef49e7"}

    current = build(tmp_path / "current")
    wheels = {"2.7.1": current}
    for version in WHEELS:
        key = "OPERON_PREVIOUS_SEED" if version == "2.0.3" else "OPERON_SEED_" + version.replace(".", "")
        if version not in wheels and (path := os.environ.get(key)):
            wheels[version] = Path(path)

    data = tmp_path / "data"
    digests = {}
    for version, path in wheels.items():
        assert path.name == f"operon_library-operon-seed-{version}-py3-none-any.whl"
        digests[version] = sha256(path.read_bytes()).hexdigest()
        assert digests[version] == WHEELS[version]
        if version not in ("2.7.0", "2.7.1"):
            with pytest.raises(LibraryError) as denied:
                install_library(data, path, expected_sha256=WHEELS[version])
            assert denied.value.code == "library_manifest_invalid"
            assert sha256(path.read_bytes()).hexdigest() == WHEELS[version]
            continue
        installed = install_library(data, path, expected_sha256=WHEELS[version])
        assert (installed["name"], installed["version"]) == ("operon-seed", version)

    # The same operator ID in an unapproved release must not become a reader.
    package = read_library_wheel(current)
    declared = next(row for row in package["manifest"]["operators"]
                    if row["id"] == "operon-seed.read_table")
    impostor = tmp_path / "impostor"
    impostor.mkdir()
    (impostor / "read_table").mkdir()
    (impostor / "read_table/operator.py").write_bytes(package["files"]["read_table/operator.py"])
    (impostor / "library.json").write_text(json.dumps({
        "library": {"name": "operon-seed", "version": "3.0.0"},
        "operators": [declared],
    }), encoding="utf-8")
    install_library(data, legacy_wheel(impostor))

    accounts = Accounts(data, tmp_path / "secrets")
    accounts.create("reader", "agent", password="Reader-Catalog-12345")
    login = accounts.login("reader", "Reader-Catalog-12345", "test", "local")
    token = login["token"]
    server = mcp_server.build_server(tmp_path, accounts.issue_mcp_key("reader")["key"])
    expected_identities = [("operon-seed", v, "operon-seed.read_table") for v in ("2.7.0", "2.7.1") if v in wheels]
    tables = [("tables", "1.4.1", operator) for operator in ("table.group", "table.m49_region")]

    def cli(library=None):
        argv = ["--root", str(tmp_path), "--json", "--token", token, "operator", "readers"]
        if library is not None:
            argv.extend(["--library", library])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = entry.main(argv)
        assert code == 0, err.getvalue()
        return json.loads(out.getvalue())

    with TestClient(create_app(tmp_path)) as client:
        http_login = client.post("/api/auth/login", json={
            "account": "reader", "password": "Reader-Catalog-12345",
        })
        http_login.raise_for_status()

        def http(library=None):
            args = {} if library is None else {"library": library}
            response = client.post("/api/execute", headers={
                "Authorization": "Bearer " + http_login.json()["token"],
            }, json={"command": "operator.readers", "args": args})
            response.raise_for_status()
            body = response.json()
            assert body["ok"], body
            return body["result"]

        async def mcp(library=None):
            args = {} if library is None else {"library": library}
            async with create_connected_server_and_client_session(server) as session:
                reply = await session.call_tool("operator__readers", args)
            assert not reply.isError, reply.content
            return json.loads(reply.content[0].text)

        for library in (None, "operon-seed", "tables", "uninstalled-library"):
            rows_cli = cli(library).get("readers")
            rows_http = http(library).get("readers")
            rows_mcp = asyncio.run(mcp(library)).get("readers")
            assert rows_cli == rows_http == rows_mcp
            if library == "uninstalled-library":
                assert rows_cli == []
            else:
                expected = [key for key in expected_identities + tables if library is None or key[0] == library]
                assert [(row["library_id"], row["library_version"], row["operator_id"]) for row in rows_cli] == expected
                assert all(row["kind"] == "reader" for row in rows_cli)
                assert all(row["entry_point"] == ("read_table.operator.run" if row["library_id"] == "operon-seed"
                                                  else "run")
                           for row in rows_cli)
                assert all(row["library_version"] != "3.0.0" for row in rows_cli)
    record_property("approved_readers", json.dumps(dict(wheels=digests, identities=expected_identities,
                                                         interfaces=["cli", "http", "mcp"])))
