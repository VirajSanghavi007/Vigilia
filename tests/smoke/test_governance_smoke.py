from fastapi.testclient import TestClient

from vigilia.api.main import app


def test_rules_and_reports_routes_start_with_api():
    with TestClient(app) as client:
        response = client.get("/openapi.json")
    assert response.status_code == 200
    for path, id_ in [("rules", "key"), ("reports", "id")]:
        assert set(response.json()["paths"][f"/v1/{path}"]) == {"get", "post"}
        assert set(response.json()["paths"][f"/v1/{path}/{{{id_}}}"]) == {"get", "patch"}
