from fastapi.testclient import TestClient

from vigilia.api.main import app


def test_app_starts_hardened():
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.headers["x-content-type-options"] == "nosniff"
        assert client.get("/v1/graph/schema").status_code == 401
        assert client.post("/v1/ingest/edge", json={"from_id": "a", "to_id": "b"}).status_code == 401
