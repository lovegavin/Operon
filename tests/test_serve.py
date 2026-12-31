"""Verify the shared HTTPS gateway in docs/protocol/remote-connection.md and identity.md."""

from datetime import datetime, timedelta, timezone

import pytest
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

from operonsi.accounts import Accounts
from operonsi.serve import MCP_PATH, create_gateway
from operonsi.version import PRODUCT
from test_unified_access import site


@pytest.fixture
def forwarded(monkeypatch):
    """Observe the real MCP transport boundary without recording request headers or bodies."""
    requests = []
    handle = StreamableHTTPSessionManager.handle_request

    async def observe(manager, scope, receive, send):
        requests.append((scope["method"], scope["path"]))
        await handle(manager, scope, receive, send)

    monkeypatch.setattr(StreamableHTTPSessionManager, "handle_request", observe)
    return requests


def _denied(site, forwarded, *, method="POST", authorization=None):
    before = len(forwarded)
    headers = {"Accept": "application/json, text/event-stream"}
    if authorization is not None:
        headers["Authorization"] = authorization
    body = {"jsonrpc": "2.0", "method": "tools/list", "id": 1} if method == "POST" else None
    response = site.client.request(method, MCP_PATH, headers=headers, json=body)
    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["error"]["code"] == "mcp_token_required"
    assert len(forwarded) == before


def test_gateway_without_token_serves_the_studio_shell(site):
    client = site.client
    assert client.get("/health").raise_for_status().json() == {"ok": True}
    status = client.get("/api/status").raise_for_status().json()
    assert status["schema"] == "status/1" and status["authenticated"] is False
    assert status["product"]["version"] == PRODUCT
    assert not {"counts", "host", "listeners"} & status.keys()
    assert f"OperonSI {PRODUCT}" in client.get("/").raise_for_status().text
    assert client.get("/api/catalog").status_code == 401


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
def test_mcp_endpoint_rejects_missing_token(site, forwarded, method):
    _denied(site, forwarded, method=method)


def test_mcp_endpoint_rejects_a_wrong_token(site, forwarded):
    api = site.accounts.issue_api_key("chief", name="program")["key"]
    session = site.cli(["login"])["token"]
    past = Accounts(site.accounts.data_root, site.accounts.secrets_root,
                    now=datetime.now(timezone.utc) - timedelta(days=2))
    expired = past.issue_mcp_key("chief", name="expired", ttl_days=1)["key"]
    for authorization in ("Basic wrong", "Bearer wrong", "Bearer " + api, "Bearer " + session, "Bearer " + expired):
        _denied(site, forwarded, authorization=authorization)


def test_mcp_endpoint_forwards_an_authorized_request(site, forwarded):
    account = site.accounts.create("alice", password="Alice-Test-12345")["account"]
    issued = site.accounts.issue_mcp_key("alice", name="profile", scope="auth.profile")
    other = site.accounts.issue_mcp_key("chief", name="other", scope="auth.profile")
    assert set(site.tool(issued["key"])) == {"auth__profile"}
    profile = site.tool(issued["key"], "auth__profile")
    assert profile["username"] == "alice" and profile["created_at"] == account["created_at"]
    assert ("POST", "/mcp") in forwarded and {path for _, path in forwarded} == {MCP_PATH}
    assert site.tool(issued["key"], "analysis__list")["error"]["code"] == "scope_denied"
    site.api(issued["key"], "auth.profile", status=401)
    site.accounts.revoke_mcp_key(issued["key_id"], username="alice")
    _denied(site, forwarded, authorization="Bearer " + issued["key"])
    assert site.tool(other["key"], "auth__profile")["username"] == "chief"


def test_gateway_with_an_unknown_mcp_token_is_rejected(site):
    # A valid personal key cannot be configured as a shared service key either.
    personal = site.accounts.issue_mcp_key("chief", name="individual", scope="auth.profile")["key"]
    for token in ("not-a-real-key", personal):
        with pytest.raises(ValueError, match="independently issued personal credentials"):
            create_gateway(site.root, allow_configured_mcp=True, mcp_token=token)
    assert site.tool(personal, "auth__profile")["username"] == "chief"
