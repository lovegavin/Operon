"""Single-process gateway: Studio UI, HTTP API and MCP share one ASGI app."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from operon.serve import MCP_PATH, McpEndpoint, create_gateway


class _FakeManager:
    def __init__(self):
        self.requests = []

    async def handle_request(self, scope, receive, send):
        self.requests.append(scope.get("path"))
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": b'{"ok": true}'})


def _scope(authorization: str | None = None) -> dict:
    headers = []
    if authorization is not None:
        headers.append((b"authorization", authorization.encode("latin-1")))
    return {
        "type": "http",
        "method": "POST",
        "path": "/mcp",
        "headers": headers,
    }


async def _send_and_collect(endpoint, scope):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def send(message):
        sent.append(message)

    await endpoint(scope, receive, send)
    return sent


def test_gateway_without_token_serves_the_studio_shell(tmp_path) -> None:
    app = create_gateway(tmp_path)
    client = TestClient(app)
    assert client.get("/health").json() == {"ok": True}
    status = client.get("/api/status").json()
    assert status["schema"] == "status/1"
    page = client.get("/")
    assert page.status_code == 200
    assert "Operon 1.0.0" in page.text


def test_mcp_endpoint_rejects_missing_token() -> None:
    import asyncio

    manager = _FakeManager()
    endpoint = McpEndpoint(manager, "sekrit")
    sent = asyncio.run(_send_and_collect(endpoint, _scope()))
    assert sent[0]["status"] == 401
    assert b"mcp_token_required" in sent[1]["body"]
    assert manager.requests == []


def test_mcp_endpoint_rejects_a_wrong_token() -> None:
    import asyncio

    manager = _FakeManager()
    endpoint = McpEndpoint(manager, "sekrit")
    sent = asyncio.run(_send_and_collect(endpoint, _scope("Bearer wrong")))
    assert sent[0]["status"] == 401
    assert manager.requests == []


def test_mcp_endpoint_forwards_an_authorized_request() -> None:
    import asyncio

    manager = _FakeManager()
    endpoint = McpEndpoint(manager, "sekrit")
    sent = asyncio.run(_send_and_collect(endpoint, _scope("Bearer sekrit")))
    assert sent[0]["status"] == 200
    assert manager.requests == ["/mcp"]


def test_gateway_with_an_unknown_mcp_token_is_rejected(tmp_path) -> None:
    import pytest

    from operon.accounts import Accounts
    from operon.paths import data_dir, secrets_dir

    Accounts(data_dir(tmp_path), secrets_dir(tmp_path))
    with pytest.raises(ValueError):
        create_gateway(tmp_path, mcp_token="not-a-real-key")
