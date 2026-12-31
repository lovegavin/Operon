"""The MCP service API reports the mode the running process actually serves.

A persisted token selection must not look active when the process was started
without configured-MCP support or with a fixed startup token.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from operonsi import mcp_service
from operonsi.accounts import Accounts
from operonsi.serve import create_gateway


def _accounts(root):
    accounts = Accounts(root / "data", root / "secrets")
    accounts.create("owner", "owner", password="owner-pass-1")
    accounts.create("viewer", "agent", password="viewer-pass-1")
    return accounts


def _headers(client, username, password):
    response = client.post(
        "/api/auth/login", json={"account": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


def test_plain_api_app_reports_no_live_mcp_capability(tmp_path):
    from src.web.v0 import create_app

    accounts = _accounts(tmp_path)
    issued = accounts.issue_mcp_key("owner")
    mcp_service.write_service(tmp_path, issued["key_id"], account=accounts._peer_account("owner"))
    client = TestClient(create_app(tmp_path))
    headers = _headers(client, "owner", "owner-pass-1")

    document = client.get("/api/mcp-service", headers=headers).json()
    assert document["service"]["enabled"] is True
    assert document["capability"] == {
        "mode": "none",
        "available": False,
        "selectable": False,
        "endpoint": None,
        "effective_key_id": None,
    }


def test_gateway_capability_follows_the_selected_token(tmp_path):
    accounts = _accounts(tmp_path)
    first = accounts.issue_mcp_key("owner")
    second = accounts.issue_mcp_key("owner")
    client = TestClient(create_gateway(tmp_path, allow_configured_mcp=True))
    headers = _headers(client, "owner", "owner-pass-1")

    initial = client.get("/api/mcp-service", headers=headers).json()
    assert initial["capability"] == {
        "mode": "selected",
        "available": True,
        "selectable": True,
        "endpoint": "/mcp",
        "effective_key_id": None,
    }
    chosen = client.post(
        "/api/mcp-service", headers=headers, json={"key_id": first["key_id"]}
    ).json()
    assert chosen["capability"]["effective_key_id"] == first["key_id"]
    switched = client.post(
        "/api/mcp-service", headers=headers, json={"key_id": second["key_id"]}
    ).json()
    assert switched["service"]["key_id"] == second["key_id"]
    assert switched["capability"]["effective_key_id"] == second["key_id"]
    cleared = client.post(
        "/api/mcp-service", headers=headers, json={"key_id": None}
    ).json()
    assert cleared["service"]["enabled"] is False
    assert cleared["capability"]["available"] is True
    assert cleared["capability"]["effective_key_id"] is None


def test_startup_token_mode_is_not_masqueraded_as_selected(tmp_path):
    accounts = _accounts(tmp_path)
    startup = accounts.issue_mcp_key("owner")
    other = accounts.issue_mcp_key("owner")
    app = create_gateway(
        tmp_path, mcp_token=startup["key"], allow_configured_mcp=True
    )
    client = TestClient(app)
    headers = _headers(client, "owner", "owner-pass-1")

    initial = client.get("/api/mcp-service", headers=headers).json()
    assert initial["capability"] == {
        "mode": "static",
        "available": True,
        "selectable": False,
        "endpoint": "/mcp",
        "effective_key_id": startup["key_id"],
    }
    # A persisted selection can still be stored, but it does not replace the
    # startup token and the capability keeps reporting the effective one.
    selected = client.post(
        "/api/mcp-service", headers=headers, json={"key_id": other["key_id"]}
    ).json()
    assert selected["service"]["key_id"] == other["key_id"]
    assert selected["capability"]["mode"] == "static"
    assert selected["capability"]["effective_key_id"] == startup["key_id"]


@pytest.mark.parametrize("fixed", [True, False], ids=["startup", "selected"])
@pytest.mark.parametrize("inactive", ["revoked", "disabled", "expired"])
def test_inactive_token_is_not_advertised_or_accepted(tmp_path, fixed, inactive):
    accounts = _accounts(tmp_path)
    issued = accounts.issue_mcp_key("viewer")
    mcp_service.write_service(tmp_path, issued["key_id"], account=accounts._peer_account("viewer"))
    app = create_gateway(tmp_path, mcp_token=issued["key"] if fixed else None, allow_configured_mcp=True)
    with TestClient(app) as client:
        owner = _headers(client, "owner", "owner-pass-1")
        assert issued["key_id"] not in client.get("/api/mcp-service", headers=owner).text
        headers = _headers(client, "viewer", "viewer-pass-1")

        def effective():
            return client.get("/api/mcp-service", headers=headers).json()["capability"]["effective_key_id"]

        assert effective() == issued["key_id"]
        if inactive == "revoked":
            accounts.revoke_mcp_key(issued["key_id"])
        elif inactive == "disabled":
            accounts.disable("viewer")
        else:
            store = accounts._load_mcp_keys()
            store["keys"][issued["key_id"]]["expires_at"] = "2000-01-01T00:00:00Z"
            accounts._save_mcp_keys(store)
        if inactive == "disabled":
            assert client.get("/api/mcp-service", headers=headers).status_code in (401, 403)
        else:
            assert effective() is None
            assert client.post("/api/mcp-service", headers=headers, json={"key_id": issued["key_id"]}).status_code == 409
        response = client.post("/mcp", headers={"Authorization": "Bearer " + issued["key"]}, json={})
        assert response.status_code == 401
