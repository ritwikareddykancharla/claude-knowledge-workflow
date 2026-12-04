"""JWT authentication and authorization middleware tests."""

from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient

from app.auth import create_access_token
from app.main import DEMO_USER_EMAIL, DEMO_USER_PASSWORD


def test_register_login_and_me_flow(client: TestClient) -> None:
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "secops.lead@acme.corp",
            "password": "StrongPassword#2026",
            "full_name": "SecOps Lead",
        },
    )
    assert reg.status_code == 201
    body = reg.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "secops.lead@acme.corp"
    token = body["access_token"]

    # Duplicate email returns 409
    dup = client.post(
        "/api/v1/auth/register",
        json={
            "email": "secops.lead@acme.corp",
            "password": "StrongPassword#2026",
            "full_name": "SecOps Lead",
        },
    )
    assert dup.status_code == 409

    # Protected /auth/me succeeds with valid Bearer token
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["full_name"] == "SecOps Lead"


def test_login_invalid_password_rejected(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": DEMO_USER_EMAIL, "password": "wrong-password"},
    )
    assert resp.status_code == 401


def test_protected_routes_reject_missing_tampered_or_expired_jwt(client: TestClient) -> None:
    # Missing Authorization header
    r_missing = client.get("/api/v1/packets")
    assert r_missing.status_code == 401

    # Tampered token
    r_bad = client.get("/api/v1/packets", headers={"Authorization": "Bearer not.a.valid.jwt"})
    assert r_bad.status_code == 401

    # Expired JWT
    expired_token = create_access_token(
        subject="00000000-0000-0000-0000-000000000000",
        email=DEMO_USER_EMAIL,
        expires_delta=timedelta(seconds=-10),
    )
    r_exp = client.get("/api/v1/packets", headers={"Authorization": f"Bearer {expired_token}"})
    assert r_exp.status_code == 401
    assert "expired" in r_exp.json()["detail"].lower()

    # Valid demo login works
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": DEMO_USER_EMAIL, "password": DEMO_USER_PASSWORD},
    )
    assert login_resp.status_code == 200
    r_ok = client.get(
        "/api/v1/packets",
        headers={"Authorization": f"Bearer {login_resp.json()['access_token']}"},
    )
    assert r_ok.status_code == 200
    assert len(r_ok.json()) >= 1
