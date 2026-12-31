"""UI session authentication: bearer tokens, no cookies, account-store parity.

The browser UI is one client of the local root.  It signs in with a username and
password, receives the same session token the CLI/MCP/remote transports use, and
sends ``Authorization: Bearer`` on ``/api`` requests.  These tests exercise the
real application middleware rather than a copy of it, so route wiring is covered
as well as the token checks.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from operonsi.accounts import Accounts, AccountsError
from src.web.api import create_app
from src.web.service import Settings
from src.web.ui_auth import (
    ensure_desktop_account,
    local_root,
    token_from_request,
)

ROOT = Path(__file__).resolve().parents[1]
PASSWORD_ENV = "OPERONSI_TEST_UI_PASSWORD"


def make_settings(base: Path) -> Settings:
    return Settings(base / "workspace", base / "workspace" / ".studio",
                    ROOT / "frontend" / "dist", testing=True, code_root=ROOT,
                    desktop=True)


@pytest.fixture(scope="module")
def account_store(tmp_path_factory):
    base = tmp_path_factory.mktemp("ui-auth-store")
    accounts = Accounts(base / "data", base / "secrets")
    accounts.mint_bootstrap_token()
    created = accounts.bootstrap("admin")
    accounts.password = created["password"]
    return accounts


@pytest.fixture(scope="module")
def client(tmp_path_factory, account_store):
    app = create_app(make_settings(tmp_path_factory.mktemp("ui-auth-app")),
                     auth_required=True, accounts=account_store)
    with TestClient(app, base_url="http://127.0.0.1:8790") as api:
        api.app = app
        yield api


def login(client, username="admin", password=None):
    password = password if password is not None else client.app.state.accounts.password
    return client.post("/api/login", json={"username": username, "password": password})


def bearer(token):
    return {"Authorization": "Bearer " + token}


# -- middleware contract ----------------------------------------------------

def test_health_and_ready_exempt_from_session(client):
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert "set-cookie" not in client.get("/health").headers


def test_api_requires_bearer(client):
    response = client.get("/api/session")
    assert response.status_code == 401
    assert response.json() == {"error": "unauthorized"}
    assert "set-cookie" not in response.headers
    assert "cookie" not in response.headers.get("www-authenticate", "").lower()


def test_invalid_and_wrong_scheme_tokens_rejected(client):
    assert client.get("/api/session", headers=bearer("not-a-token")).status_code == 401
    assert client.get("/api/session", headers={"Authorization": "Basic abc"}).status_code == 401
    assert client.get("/api/session", headers={"Authorization": "Bearer "}).status_code == 401


def test_session_returns_verified_account_without_cookie(client):
    issued = login(client)
    assert issued.status_code == 200, issued.text
    body = issued.json()
    assert body["token"] and body["expires_at"] and body["account"]["username"] == "admin"
    assert "set-cookie" not in issued.headers
    current = client.get("/api/session", headers=bearer(body["token"]))
    assert current.status_code == 200, current.text
    assert current.json()["authenticated"] is True
    assert current.json()["account"]["username"] == "admin"
    assert "set-cookie" not in current.headers


def test_login_validation_and_bad_credentials(client):
    assert client.post("/api/login", json={}).status_code == 400
    assert client.post("/api/login", json={"username": "admin"}).status_code == 400
    wrong = client.post("/api/login", json={"username": "admin", "password": "wrong-password"})
    assert wrong.status_code == 401
    assert wrong.json()["error"] == "unauthorized"


def test_login_token_is_the_shared_accounts_token(client):
    body = login(client).json()
    account = client.app.state.accounts.verify(body["token"])
    assert account["username"] == "admin"
    assert account["role"] == "owner"


def test_expired_session_rejected(client):
    accounts = client.app.state.accounts
    issued = accounts.issue_local_session("admin", source="test", channel="ui")
    token = issued["token"]
    payload = accounts._check_token(token)
    sessions = accounts._load_sessions()
    sessions["sessions"][payload["sid"]]["last_seen"] = "2000-01-01T00:00:00+00:00"
    accounts._save_sessions(sessions)
    response = client.get("/api/session", headers=bearer(token))
    assert response.status_code == 401
    assert response.json() == {"error": "unauthorized"}



def test_query_token_only_for_read_only_job_routes(client):
    token = login(client).json()["token"]
    # EventSource and <a href> downloads cannot set headers, so GET /api/jobs/
    # may carry the bearer in the query string.
    readable = client.get("/api/jobs/missing/download", params={"token": token})
    assert readable.status_code != 401
    # State-changing requests must still present the Authorization header.
    mutation = client.post("/api/jobs/missing", params={"token": token}, json={})
    assert mutation.status_code == 401
    assert mutation.json() == {"error": "unauthorized"}


def test_logout_revokes_token(client):
    token = login(client).json()["token"]
    assert client.get("/api/session", headers=bearer(token)).status_code == 200
    assert client.post("/api/logout", headers=bearer(token)).status_code == 200
    assert client.get("/api/session", headers=bearer(token)).status_code == 401


def test_csrf_and_origin_checks_still_apply_after_bearer_auth():
    """The session middleware runs after admission; it cannot weaken CSRF."""
    from src.web.access import AccessPolicy, admit

    policy = AccessPolicy(testing=False)
    scope = {
        "type": "http", "method": "POST", "path": "/api/workspace",
        "headers": [(b"host", b"127.0.0.1:8790"), (b"origin", b"http://evil.example"),
                    (b"x-studio-token", b"secret")],
        "query_string": b"", "scheme": "http", "server": ("127.0.0.1", 8790),
    }
    rejection = admit(Request(scope), policy, token="secret", enforce_csrf=True)
    assert rejection is not None and rejection.code == "origin_not_allowed"
    # The bearer header is not what admission authenticates; the session token is.
    scope["headers"] = [(b"host", b"127.0.0.1:8790"), (b"origin", b"http://127.0.0.1:8790"),
                        (b"x-studio-token", b"stale")]
    assert admit(Request(scope), policy, token="secret", enforce_csrf=True).code == "session_token_required"


# -- streaming exception ----------------------------------------------------

def request_for(path, query="", token=""):
    headers = [(b"authorization", ("Bearer " + token).encode())] if token else []
    return Request({
        "type": "http", "method": "GET", "path": path, "headers": headers,
        "query_string": query.encode(),
    })


def test_query_token_accepted_only_for_event_streams():
    assert token_from_request(request_for("/api/jobs/x/events", "token=abc")) == "abc"
    assert token_from_request(request_for("/api/session", "token=abc")) == ""
    assert token_from_request(request_for("/api/jobs/x/events", token="abc")) == "abc"
    assert token_from_request(request_for("/api/jobs/x/events", "token=abc", token="def")) == "def"


# -- desktop shell session --------------------------------------------------

def test_desktop_account_requires_an_installed_root(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    with pytest.raises(AccountsError) as pending:
        ensure_desktop_account(accounts)
    assert pending.value.code == "bootstrap_required"

    accounts.mint_bootstrap_token()
    accounts.bootstrap("admin")
    selected = ensure_desktop_account(accounts)
    assert selected.username == "admin" and selected.password is None
    session = accounts.issue_local_session(selected.username, source="desktop", channel="ui")
    verified = accounts.verify(session["token"])
    assert verified["username"] == "admin" and verified["role"] == "owner"


def test_desktop_account_uses_existing_admin_without_bootstrap(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.create("gavin", role="admin", password="correct-horse-battery")
    selected = ensure_desktop_account(accounts)
    assert selected.username == "gavin" and selected.password is None


def test_bootstrap_requires_a_one_time_token(tmp_path):
    accounts = Accounts(tmp_path / "data", tmp_path / "secrets")
    accounts.mint_bootstrap_token()
    created = accounts.bootstrap("admin")
    assert created["password"]
    with pytest.raises(AccountsError) as duplicate:
        accounts.bootstrap("other")
    assert duplicate.value.code == "already_initialized"


# -- discovery + compatibility ---------------------------------------------

def test_local_root_prefers_operonsi_root(monkeypatch, tmp_path):
    monkeypatch.setenv("OPERONSI_ROOT", str(tmp_path / "root"))
    assert local_root() == tmp_path / "root"
    assert local_root({"OPERONSI_ROOT": "/tmp/x"}) == Path("/tmp/x")


def test_testing_app_without_explicit_auth_stays_open(tmp_path):
    app = create_app(make_settings(tmp_path), auth_required=False)
    with TestClient(app, base_url="http://127.0.0.1:8791") as api:
        assert api.get("/api/version").status_code == 200
        assert api.get("/api/bootstrap").status_code == 200
