"""Installed declarations across the interfaces in docs/protocol/operator-library.md."""

import asyncio
from contextlib import contextmanager
import json
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from operonsi.accounts import Accounts
from operonsi.libraries import (LibraryError, install_library, list_operators,
                              read_library_wheel, show_operator)
from library_fixtures import legacy_wheel
from sales_library import NAME, RUNTIME, _install, _source
from scripts.build_operator_runtime import runtime_declaration
from test_studio_analysis_live import _studio_ca
from test_workspace_contract_review import active_gateway


OLD, NEW = "1.9.0", "1.10.0"
COUNT = "count"
URL = "https://example.invalid"


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    for key in tuple(os.environ):
        if key.startswith("OPERONSI_"):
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
    package = data / "libraries" / NAME / NEW / "operonsi_library" / NAME
    (package / "operators/count.py").write_text("def run(inputs, params): return {}\n", encoding="utf-8")
    assert {row["library_version"] for row in list_operators(data)} == {OLD}
    for operation, args in [(list_operators, {}), (show_operator, {"operator_id": COUNT})]:
        with pytest.raises(LibraryError) as exc:
            operation(data, library=NAME, library_version=NEW, **args)
        assert exc.value.code == "library_version_unavailable"
        assert exc.value.detail["available"] == [OLD]


@pytest.mark.parametrize("action", ["list", "show"])
def test_changed_during_lookup_cannot_supply_a_stale_declaration(catalog, monkeypatch, action):
    from operonsi.libraries import installer

    data = catalog / "data"
    scan = installer._scan_libraries

    def scan_then_change(*args, **kwargs):
        entries = scan(*args, **kwargs)
        package = data / "libraries" / NAME / NEW / "operonsi_library" / NAME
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


@contextmanager
def _reader_gateway(root):
    accounts = Accounts(root / "data", root / "secrets")
    accounts.mint_bootstrap_token()
    accounts.bootstrap("owner")
    accounts.create("reader", password="Catalog-Reader-12345")
    with active_gateway(root) as client:
        session = client.post("/api/auth/login", json={
            "account": "reader", "password": "Catalog-Reader-12345",
        }).raise_for_status().json()["token"]
        command = [sys.executable, "-B", "-X", "utf8", "-m", "operonsi",
                   "--url", str(client.base_url), "--ca-file", str(root / "data/OperonSI-Trust.cer")]
        login = subprocess.run([*command, "--user", "reader", "--password-stdin", "login"],
                               input="Catalog-Reader-12345\n", capture_output=True, encoding="utf-8",
                               timeout=30, check=True)
        token = json.loads(login.stdout)["token"]

        def cli(verb, *, error=None, **args):
            proc = subprocess.run([*command, "--session-stdin", "operator", verb, "--args", json.dumps(args)],
                                  input=token + "\n", capture_output=True, encoding="utf-8", timeout=30)
            assert proc.returncode == (3 if error else 0), proc.stderr
            response = json.loads(proc.stderr if error else proc.stdout)
            if error:
                assert response["error"]["code"] == error
                return response
            assert response["ok"]
            return response["result"]

        yield cli, client, session


def test_cli_versions_and_names(catalog):
    with _reader_gateway(catalog) as (cli, _, _):
        rows = cli("list", library=NAME)["operators"]
        assert len(rows) == 5
        assert all("implementation_version" not in op and op["library_id"] == NAME for op in rows)
        assert all(op["form_counts"].keys() == {"inputs", "outputs"} for op in rows)
        assert any(op["operator_id"] == COUNT and op["library_version"] == NEW for op in rows)
        previous = cli("list", library=NAME, library_version=OLD)["operators"]
        assert len(previous) == 3 and all(row["library_version"] == OLD for row in previous)
        selected = cli("show", library=NAME, operator_id=COUNT, library_version=NEW)
        assert selected["operator_id"] == COUNT and selected["library_id"] == NAME
        assert selected["library_version"] == NEW and selected["title"] == "Updated count"
        for args in (dict(operator_id=COUNT), dict(library=NAME, operator_id=COUNT),
                     dict(library=NAME, operator=COUNT, library_version=NEW)):
            cli("show", error="invalid_argument", **args)
        assert cli("list", library="", error="library_name_invalid")["exit_code"] == 4


def _declaration_cases(cli):
    filters = {"library": NAME, "library_version": NEW}
    listed = cli("list", **filters)
    row, = [item for item in listed["operators"] if item["operator_id"] == COUNT]
    assert (row["library_id"], row["library_version"]) == (NAME, NEW)
    detail = cli("show", operator_id=row["operator_id"], **filters)
    assert all(detail[key] == value for key, value in row.items())
    declaration = detail["declaration"]
    assert declaration["inputs"] == {"csv": "text"} and declaration["outputs"] == {"rows": "form"}
    assert declaration["parameters"] == {"limit": {"type": "integer", "required": True}}
    assert declaration["environment"] == [f["id"] for f in declaration["assets"]] == ["prices", "regions", RUNTIME]
    assert declaration["python_runtime"] == dict(runtime_declaration()["python_runtime"], asset=RUNTIME)
    assert not {"interpreter", "runtime", "source", "path"}.intersection(detail)
    all_rows = cli("list")
    sales = cli("list", library=NAME)
    tables = cli("list", library="tables", library_version="1.4.2")
    assert {row["operator_id"] for row in tables["operators"]} == {
        "table.group", "table.m49_region", "chart.bar", "report.summary"}
    assert all_rows["operators"] == sales["operators"] + tables["operators"]
    group = cli("show", library="tables", library_version="1.4.2", operator_id="table.group")
    assert group["declaration"]["operator_id"] == "table.group"
    assert "missing_code" in group["form_info"]["en"]
    assert group["form_counts"] == {"inputs": 0, "outputs": 1}
    assert "form_counts" not in group["declaration"]
    for op in tables["operators"]:
        reader = op["operator_id"] in ("table.group", "table.m49_region")
        assert op["form_counts"] == {"inputs": int(not reader), "outputs": int(reader)}
    assert "asset_plan" not in group
    assert group["asset_requirements"] == group["declaration"]["assets"]
    extras = {"declaration", "form_info", "validation", "asset_requirements", "documentation"}
    assert {key: value for key, value in group.items() if key not in extras} in tables["operators"]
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
        ("list", {"library": "tables", "library_version": "1.4.2"}, tables),
        ("show", {"library": "tables", "library_version": "1.4.2", "operator_id": "table.group"}, group),
        ("list", filters, listed),
        ("show", {**filters, "operator_id": row["operator_id"]}, detail),
        ("show", {**filters, "operator_id": NAME + ".count"}, "library_not_installed"),
        ("show", {**filters, "operator_id": "empty"}, "library_not_installed"),
        ("list", {"library": NAME, "library_version": "9.0.0"}, "library_version_unavailable"),
        ("list", {"library": NAME, "library_version": "--unknown"}, "library_version_invalid"),
        ("list", {"library_version": OLD}, "library_name_invalid"),
    ]
    for verb, args in invalid:
        cli(verb, error="invalid_argument", **args)
    for verb, args, expected in cases:
        if isinstance(expected, str):
            cli(verb, error=expected, **args)
    return cases, invalid


def _compare_gateways(root, client, login, cases, invalid=()):
    verbs = sorted({verb for verb, _, _ in cases})
    scope = ",".join("operator." + verb for verb in verbs)

    def execute(token, command, args):
        return client.post("/api/execute", headers={"Authorization": "Bearer " + token},
                           json={"command": command, "args": args})

    def issue(kind):
        response = execute(login, kind + "-token.issue", {"scope": scope})
        return response.raise_for_status().json()["result"]["key"]

    for token in (login, issue("api")):
        for verb, args in invalid:
            response = execute(token, "operator." + verb, args)
            assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_argument"
        for verb, args, expected in cases:
            reply = execute(token, "operator." + verb, args).json()
            if isinstance(expected, str):
                assert not reply["ok"] and reply["error"]["code"] == expected
            else:
                assert reply["ok"] and reply["result"] == expected

    async def via_mcp(key):
        async with httpx.AsyncClient(headers={"Authorization": "Bearer " + key},
                                     verify=_studio_ca(root), trust_env=False) as http, \
                streamable_http_client(str(client.base_url.join("/mcp")), http_client=http) as streams, \
                ClientSession(streams[0], streams[1]) as session:
            await session.initialize()
            schemas = {item.name: item.inputSchema for item in (await session.list_tools()).tools}
            assert set(schemas) == {"operator__" + verb for verb in verbs}
            for name, schema in schemas.items():
                fields = {"library"} if name == "operator__readers" else {"library", "library_version"}
                assert fields <= schema["properties"].keys()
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

    asyncio.run(asyncio.wait_for(via_mcp(issue("mcp")), timeout=30))


def test_cli_session_api_mcp_select_the_same_declaration(catalog, record_property):
    with _reader_gateway(catalog) as (cli, client, login):
        cases, invalid = _declaration_cases(cli)
        _compare_gateways(catalog, client, login, cases, invalid)
    record_property("operator_selection", json.dumps(dict(library=NAME, library_version=NEW, operator_id=COUNT)))
    total = len(cases) + len(invalid)
    record_property("transport_cases", json.dumps(dict.fromkeys(["cli", "session", "api", "mcp_https"], total)))


def test_readers_project_exact_approved_bindings_across_surfaces(tmp_path, record_property):
    """Keep reader roles as a projection of approved complete identities."""
    from scripts.build_official_library import build
    from test_portable_reader_inventory import WHEELS as archived

    # The archived operon-seed distribution and the current operonsi-seed release have
    # different wheel names, manifest identities and payloads, even at the same version.
    prior = {**archived, "2.7.1": "7149049688a8ee94e45b83c392a635a15c77d6ea55aa0038da026f9636ef49e7"}
    current = build(tmp_path / "current")
    digest = "8245e9579e3dfd7dea82d60c3f3f970f778c85a572c04a59219531c8f29dcd62"
    assert current.name == "operonsi_library-operonsi-seed-2.7.1-py3-none-any.whl"
    assert sha256(current.read_bytes()).hexdigest() == digest
    data = tmp_path / "data"
    installed = install_library(data, current, expected_sha256=digest)
    assert (installed["name"], installed["version"]) == ("operonsi-seed", "2.7.1")
    digests = {current.name: digest}
    supported = {"2.7.1"}
    for version, expected_digest in prior.items():
        key = "OPERONSI_PREVIOUS_SEED" if version == "2.0.3" else "OPERONSI_SEED_" + version.replace(".", "")
        if not os.environ.get(key):
            continue
        path = Path(os.environ[key])
        if path.name == current.name and version == "2.7.1":
            assert sha256(path.read_bytes()).hexdigest() == digest
            continue
        assert sha256(path.read_bytes()).hexdigest() == expected_digest
        digests[path.name] = expected_digest
        if path.name == f"operon_library-operon-seed-{version}-py3-none-any.whl":
            with pytest.raises(LibraryError) as denied:
                install_library(data, path, expected_sha256=expected_digest)
            assert denied.value.code == "library_wheel_invalid"
        else:
            assert path.name == f"operonsi_library-operonsi-seed-{version}-py3-none-any.whl"
            if version == "2.7.0":
                installed = install_library(data, path, expected_sha256=expected_digest)
                assert (installed["name"], installed["version"]) == ("operonsi-seed", version)
                supported.add(version)
            else:
                with pytest.raises(LibraryError) as denied:
                    install_library(data, path, expected_sha256=expected_digest)
                assert denied.value.code == "library_manifest_invalid"
        assert sha256(path.read_bytes()).hexdigest() == expected_digest

    # The same operator ID in an unapproved release must not become a reader.
    package = read_library_wheel(current)
    declared = next(row for row in package["manifest"]["operators"]
                    if row["id"] == "operonsi-seed.read_table")
    impostor = tmp_path / "impostor"
    impostor.mkdir()
    (impostor / "read_table").mkdir()
    (impostor / "read_table/operator.py").write_bytes(package["files"]["read_table/operator.py"])
    (impostor / "library.json").write_text(json.dumps({
        "library": {"name": "operonsi-seed", "version": "3.0.0"},
        "operators": [declared],
    }), encoding="utf-8")
    install_library(data, legacy_wheel(impostor))

    expected_identities = [("operonsi-seed", v, "operonsi-seed.read_table") for v in sorted(supported)]
    tables = [("tables", "1.4.2", operator) for operator in ("table.group", "table.m49_region")]
    with _reader_gateway(tmp_path) as (cli, client, login):
        cases = []
        for library in (None, "operonsi-seed", "tables", "uninstalled-library"):
            args = {} if library is None else {"library": library}
            result = cli("readers", **args)
            cases.append(("readers", args, result))
            rows = result["readers"]
            expected = [key for key in expected_identities + tables if library is None or key[0] == library]
            assert [(row["library_id"], row["library_version"], row["operator_id"]) for row in rows] == expected
            assert all(row["kind"] == "reader" for row in rows)
            assert all(row["entry_point"] == ("read_table.operator.run" if row["library_id"] == "operonsi-seed"
                                              else "run") for row in rows)
            assert all(row["library_version"] != "3.0.0" for row in rows)
        _compare_gateways(tmp_path, client, login, cases)
    record_property("approved_readers", json.dumps(dict(wheels=digests, identities=expected_identities,
                                                         interfaces=["cli", "session", "api", "mcp_https"])))
