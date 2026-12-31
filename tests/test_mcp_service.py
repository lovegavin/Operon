"""Each account selects its own issued token. The /mcp endpoint verifies each request."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from operonsi import mcp_service
from operonsi.accounts import Accounts
from operonsi.serve import ConfiguredMcpEndpoint


class _Manager:
    def __init__(self):
        self.requests = []

    async def handle_request(self, scope, receive, send):
        self.requests.append(scope.get("path"))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})


def _scope(authorization=None):
    headers = []
    if authorization is not None:
        headers.append((b"authorization", authorization.encode("latin-1")))
    return {"type": "http", "method": "POST", "path": "/mcp", "headers": headers}


async def _collect(endpoint, scope):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def send(message):
        sent.append(message)

    await endpoint(scope, receive, send)
    return sent


def _accounts(root):
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="owner-pass-1")
    accounts.create("viewer", "agent", password="viewer-pass-1")
    return accounts


def _headers(client, username, password):
    response = client.post("/api/auth/login", json={"account": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


def test_owner_selects_an_issued_mcp_token_for_the_service(tmp_path):
    from src.web.v0 import create_app

    accounts = _accounts(tmp_path)
    issued = accounts.issue_mcp_key("owner")
    client = TestClient(create_app(tmp_path))
    owner = _headers(client, "owner", "owner-pass-1")
    viewer = _headers(client, "viewer", "viewer-pass-1")

    assert client.get("/api/mcp-service", headers=viewer).json()["service"]["enabled"] is False
    initial = client.get("/api/mcp-service", headers=owner).json()
    assert initial["service"]["enabled"] is False
    chosen = client.post("/api/mcp-service", headers=owner, json={"key_id": issued["key_id"]})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["service"]["enabled"] is True
    assert chosen.json()["service"]["key_id"] == issued["key_id"]
    account = accounts._peer_account("owner")
    stored = mcp_service.read_service(tmp_path, account=account)
    assert stored["key_id"] == issued["key_id"]
    assert issued["key"] not in mcp_service.service_path(tmp_path, account=account).read_text("utf-8")
    assert issued["key_id"] not in client.get("/api/mcp-service", headers=viewer).text
    cleared = client.post("/api/mcp-service", headers=owner, json={"key_id": None})
    assert cleared.json()["service"]["enabled"] is False


def test_dynamic_endpoint_requires_the_selected_live_token(tmp_path):
    accounts = _accounts(tmp_path)
    issued = accounts.issue_mcp_key("owner")
    other = accounts.issue_mcp_key("owner")
    manager = _Manager()
    endpoint = ConfiguredMcpEndpoint(manager, tmp_path)

    sent = asyncio.run(_collect(endpoint, _scope("Bearer " + issued["key"])))
    assert sent[0]["status"] == 401
    assert b"mcp_service_not_configured" in sent[1]["body"]
    assert manager.requests == []

    mcp_service.write_service(tmp_path, issued["key_id"], account=accounts._peer_account("owner"))
    sent = asyncio.run(_collect(endpoint, _scope("Bearer " + issued["key"])))
    assert sent[0]["status"] == 200
    assert manager.requests == ["/mcp"]

    manager.requests.clear()
    sent = asyncio.run(_collect(endpoint, _scope("Bearer " + other["key"])))
    assert sent[0]["status"] == 401
    assert manager.requests == []

    accounts.revoke_mcp_key(issued["key_id"])
    sent = asyncio.run(_collect(endpoint, _scope("Bearer " + issued["key"])))
    assert sent[0]["status"] == 401
    assert manager.requests == []
