"""Pytest fixtures providing isolated SQLite test DB and authenticated FastAPI client."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import DEMO_USER_EMAIL, DEMO_USER_PASSWORD, create_app
from app.providers.registry import get_provider_registry


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    db_url = f"sqlite:///{tmp_path / 'test_workflow.db'}"
    registry = get_provider_registry()
    registry.local_engine.clear_cache()
    registry.switch_provider("anthropic", prompt_caching_enabled=True)

    app = create_app(database_url=db_url)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def auth_headers(client: TestClient) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": DEMO_USER_EMAIL, "password": DEMO_USER_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
