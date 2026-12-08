from __future__ import annotations

import os
import subprocess

import pytest
from fastapi.testclient import TestClient

from wechat_mobile_office_archive import main as main_module
from wechat_mobile_office_archive.main import create_app


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"] == "ok"


def test_readyz(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ready"] is True
    assert payload["schema_version"]


def test_root_placeholder(client):
    response = client.get("/")
    assert response.status_code == 200
    if response.headers.get("content-type", "").startswith("application/json"):
        assert response.json()["service"] == "wechat-mobile-office-archive"
    else:
        assert '<div id="app"></div>' in response.text


def test_spa_does_not_escape_dist(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("index", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("top-secret", encoding="utf-8")

    monkeypatch.setattr(main_module, "WEB_DIST", dist)
    app = create_app()
    with TestClient(app) as client:
        response = client.get("/..%2Fsecret.txt")
    assert response.status_code == 404
    assert "top-secret" not in response.text


def test_junction_outside_dist_is_rejected(tmp_path, monkeypatch):
    if os.name != "nt":
        pytest.skip("junction test is Windows-only")

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("index", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "index.html").write_text("top-secret", encoding="utf-8")
    junction = dist / "assets"

    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(outside)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.skip(f"could not create junction: {result.stderr or result.stdout}")

    try:
        monkeypatch.setattr(main_module, "WEB_DIST", dist)
        app = create_app()
        with TestClient(app) as client:
            response = client.get("/assets/index.html")
        assert response.status_code == 404
        assert "top-secret" not in response.text
    finally:
        os.rmdir(junction)
