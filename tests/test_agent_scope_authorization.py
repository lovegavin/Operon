"""Agent connection scopes are derived from the local profile, never the caller."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.web.api import create_app
from src.web.service import Settings


@pytest.fixture
def connect(tmp_path):
    root = Path(__file__).resolve().parents[1]
    settings = Settings(root=tmp_path, data_dir=tmp_path / ".studio", dist_dir=root / "frontend/dist",
                        testing=True, code_root=root, instance_url="http://127.0.0.1:9")
    app = create_app(settings)
    with TestClient(app) as client:
        client.headers["x-operonsi-bridge"] = app.state.bridge.secret
        yield client, tmp_path / ".studio" / "config.json"


def _authorize(path, scopes):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"agent_scopes": scopes}), encoding="utf-8")


def test_connect_defaults_to_the_minimal_scope_set(connect):
    client, _ = connect
    response = client.post("/api/agent/connect", json={"name": "agent"})
    assert response.status_code == 200
    assert response.json()["scopes"] == ["context", "edit"]


def test_connect_may_narrow_but_not_replace_the_granted_set(connect):
    client, _ = connect
    response = client.post("/api/agent/connect", json={"name": "agent", "scopes": ["context"]})
    assert response.status_code == 200
    assert response.json()["scopes"] == ["context"]


@pytest.mark.parametrize("scope", ["run", "plugins"])
def test_connect_rejects_scopes_the_profile_did_not_authorize(connect, scope):
    client, _ = connect
    response = client.post("/api/agent/connect", json={"name": "agent", "scopes": [scope]})
    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "auth_scope_forbidden"
    assert body["details"] == {"forbidden": [scope], "allowed": ["context", "edit"]}


def test_profile_authorization_is_the_only_way_to_grant_run(connect):
    client, config = connect
    _authorize(config, ["run"])
    response = client.post("/api/agent/connect", json={"name": "agent", "scopes": ["context", "run"]})
    assert response.status_code == 200
    assert response.json()["scopes"] == ["context", "run"]


def test_connect_rejects_unknown_and_empty_scope_requests(connect):
    client, _ = connect
    unknown = client.post("/api/agent/connect", json={"name": "agent", "scopes": ["root"]})
    assert unknown.status_code == 422
    assert unknown.json()["code"] == "invalid_scopes"
    empty = client.post("/api/agent/connect", json={"name": "agent", "scopes": []})
    assert empty.status_code == 422
    assert empty.json()["code"] == "invalid_scopes"
