"""Product and transport identities stay separate from docs/protocol/README.md."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from operonsi import __version__, version
from operonsi.accounts import Accounts
from scripts.package_release import payload_entries
from src.web.v0 import create_app


SOURCE = Path(__file__).resolve().parents[1]
BUILD = 73451
EXPECTED = {"product": __version__, "build": BUILD, "data_schema": "data/1"}


@pytest.fixture
def root(tmp_path, monkeypatch):
    for name in tuple(os.environ):
        if name.startswith("OPERONSI_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("OPERONSI_BUILD", str(BUILD))
    monkeypatch.setattr(version, "BUILD", BUILD)
    return tmp_path / "临时根"


def test_packaged_identity_needs_only_product_files_and_respects_build_override(tmp_path):
    source = tmp_path / "source"
    package = source / "operonsi"
    package.mkdir(parents=True)
    for name in ("__init__.py", "version.py"):
        shutil.copyfile(SOURCE / "operonsi" / name, package / name)
    for name, content in payload_entries(source, BUILD):
        (source / name).write_bytes(content)

    env = {key: value for key, value in os.environ.items() if key not in {"OPERONSI_BUILD", "PYTHONPATH"}}
    for override, build in ((None, BUILD), ("invalid", BUILD), ("99", 99)):
        if override is not None:
            env["OPERONSI_BUILD"] = override
        result = subprocess.run(
            [sys.executable, "-B", "-c", "import json, operonsi.version as v; print(json.dumps(v.identity()))"],
            cwd=source, env=env, capture_output=True, encoding="utf-8", timeout=30,
        )
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {**EXPECTED, "version": __version__, "build": build}


def test_cli_reopens_existing_storage_with_the_new_build(root):
    path = root / "data/root/root.json"
    path.parent.mkdir(parents=True)
    marker = {"schema": "data/1", "build": 90, "created_at": "2026-08-23T12:00:00Z"}
    path.write_text(json.dumps(marker), encoding="utf-8")

    def cli(*args):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "operonsi.entry", "--root", str(root), "--json", *args],
            cwd=SOURCE, capture_output=True, encoding="utf-8", timeout=30, check=True,
        )
        return json.loads(result.stdout)

    reported = cli("version")
    assert cli("root", "status") == {
        "version": __version__, "build": BUILD, "mode": "loopback", "public": True,
    }
    assert json.loads(path.read_text(encoding="utf-8")) == {**marker, "build": BUILD}
    assert reported == EXPECTED


def test_http_and_stdio_report_product_build_and_keep_transport_metadata(root):
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner")
    accounts.create("analyst", "agent", password="Analyst-12345")
    with TestClient(create_app(root)) as client:
        login = client.post("/api/auth/login", json={"account": "analyst", "password": "Analyst-12345"})
        login.raise_for_status()
        headers = {"Authorization": "Bearer " + login.json()["token"]}
        status = client.get("/api/status", headers=headers).json()
        assert status["schema"] == "status/1"
        assert status["product"] == {"name": "operonsi", "version": __version__, "build": BUILD}
        catalog = client.get("/api/catalog", headers=headers).json()
        row = next(item for item in catalog["commands"] if item["id"] == "version.version")
        response = client.post("/api/execute", headers=headers, json={"command": "version.version", "args": {}})
        response.raise_for_status()
        body = response.json()
        assert body["schema"] == "execute/1" and body["ok"] and body["exit_code"] == 0

    async def stdio():
        server = StdioServerParameters(
            command=sys.executable, cwd=str(SOURCE),
            args=["-B", "-m", "operonsi.entry", "--root", str(root), "mcp", "serve"],
            env={"OPERONSI_BUILD": str(BUILD), "OPERONSI_MCP_TOKEN": accounts.issue_mcp_key("analyst")["key"]},
        )
        async with stdio_client(server) as streams:
            async with ClientSession(*streams) as session:
                handshake = await session.initialize()
                assert handshake.protocolVersion and handshake.serverInfo.version == __version__
                tools = (await session.list_tools()).tools
                tool = next(item for item in tools if item.name == "version__version")
                result = await session.call_tool(tool.name, {})
                assert not result.isError
                return tool.description, json.loads(result.content[0].text)

    description, reported = asyncio.run(asyncio.wait_for(stdio(), timeout=45))
    assert body["result"] == reported == EXPECTED
    assert row["summary"] in description
    assert "build" in description.lower() and "protocol" not in description.lower()
