from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app.main as main_module


@pytest.fixture()
def api_client() -> TestClient:
    return TestClient(main_module.app)


@pytest.mark.parametrize(
    "path",
    ["/", "/shares", "/alerts", "/settings", "/favicon.svg", "/favicon.ico", "/assets/app.js"],
)
def test_non_api_routes_not_served_by_fastapi(api_client: TestClient, path: str) -> None:
    resp = api_client.get(path)
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Not Found"}


def test_unknown_api_route_returns_404(api_client: TestClient) -> None:
    resp = api_client.get("/api/not-a-real-endpoint")
    assert resp.status_code == 404


def test_health_endpoint_contract_preserved(api_client: TestClient) -> None:
    resp = api_client.get("/api/health")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "ok"
    assert "market_status" in payload
    assert "source" in payload
    assert "backfill_status" in payload
    assert "feishu_configured" in payload
