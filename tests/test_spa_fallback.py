from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_module


@pytest.fixture()
def spa_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    dist_dir = tmp_path / "static_dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text(
        "<!doctype html><html><body><div id='root'>ETF Sentinel SPA</div></body></html>",
        encoding="utf-8",
    )
    (dist_dir / "favicon.svg").write_text("<svg></svg>", encoding="utf-8")
    (assets_dir / "app-hash123.js").write_text("console.log('ok');", encoding="utf-8")

    monkeypatch.setattr(main_module, "DIST_DIR", dist_dir)
    monkeypatch.setattr(main_module, "LEGACY_STATIC_DIR", tmp_path / "legacy_none")

    return TestClient(main_module.app)


@pytest.mark.parametrize("path", ["/", "/shares", "/alerts", "/settings", "/alerts/detail"])
def test_spa_routes_return_index_with_no_cache(spa_client: TestClient, path: str) -> None:
    resp = spa_client.get(path)
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")
    assert "ETF Sentinel SPA" in resp.text
    cache_control = resp.headers.get("cache-control", "")
    assert "no-cache" in cache_control


def test_existing_static_asset_served_directly(spa_client: TestClient) -> None:
    resp = spa_client.get("/assets/app-hash123.js")
    assert resp.status_code == 200
    assert "console.log('ok');" in resp.text


def test_missing_asset_returns_404_not_index(spa_client: TestClient) -> None:
    resp = spa_client.get("/assets/missing-chunk.js")
    assert resp.status_code == 404
    assert "ETF Sentinel SPA" not in resp.text


def test_unknown_api_route_returns_404_not_index(spa_client: TestClient) -> None:
    resp = spa_client.get("/api/not-a-real-endpoint")
    assert resp.status_code == 404
    assert "ETF Sentinel SPA" not in resp.text


def test_health_endpoint_contract_preserved(spa_client: TestClient) -> None:
    resp = spa_client.get("/api/health")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "ok"
    assert "market_status" in payload
    assert "source" in payload
    assert "backfill_status" in payload
    assert "feishu_configured" in payload
