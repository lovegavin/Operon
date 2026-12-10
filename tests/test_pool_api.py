"""Pool broker platform entry (design 2.5, D21)."""
from pathlib import Path

from fastapi.testclient import TestClient

from src.web.api import create_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]


def studio(tmp_path):
    client = TestClient(create_app(Settings(tmp_path, tmp_path / "studio", ROOT / "frontend/dist",
                                             testing=True, code_root=ROOT, desktop=True)))
    client.headers["X-Studio-Token"] = client.get("/api/bootstrap").json()["token"]
    return client


def test_pool_status_starts_the_broker(tmp_path):
    client = studio(tmp_path)
    response = client.get("/api/v1/pool/status")
    assert response.status_code == 200
    assert response.json()["schema"] == "pool-broker/1"


def test_pool_query_reports_missing_then_available(tmp_path):
    client = studio(tmp_path)
    missing = client.post("/api/v1/pool/query", json={"operators": ["Scale"]})
    assert missing.status_code == 200
    assert missing.json()["missing"] == ["operator:Scale"]
    admitted = client.post("/api/v1/pool/admit",
                           json={"asset": {"asset_id": "Scale", "kind": "operator"}})
    assert admitted.status_code == 200 and admitted.json()["admitted"] is True
    available = client.post("/api/v1/pool/query", json={"operators": ["Scale"]})
    assert available.json()["available"] is True
