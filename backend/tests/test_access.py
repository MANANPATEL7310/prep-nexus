"""Security and cross-workspace isolation tests using fixture ES256 JWTs and SQLite."""

import base64
import time
from collections.abc import Generator
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core import config as config_mod
from backend.app.core import security
from backend.app.database.base import Base
from backend.app.database.session import build_engine, get_db
from backend.app.main import create_app


def _b64url_uint(val: int, length: int) -> str:
    return base64.urlsafe_b64encode(val.to_bytes(length, "big")).rstrip(b"=").decode("ascii")


def _generate_es256_keypair(kid: str) -> tuple[str, dict]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    pub_nums = private_key.public_key().public_numbers()
    jwk_dict = {
        "kty": "EC",
        "crv": "P-256",
        "kid": kid,
        "use": "sig",
        "alg": "ES256",
        "x": _b64url_uint(pub_nums.x, 32),
        "y": _b64url_uint(pub_nums.y, 32),
    }
    return private_pem, jwk_dict


def _sign_token(
    private_pem: str,
    kid: str,
    *,
    sub: str,
    email: str,
    full_name: str,
    issuer: str,
    audience: str = "authenticated",
    provider: str = "google",
    exp_offset_s: int = 3600,
) -> str:
    now = int(time.time())
    payload = {
        "sub": sub,
        "email": email,
        "aud": audience,
        "iss": issuer,
        "iat": now,
        "exp": now + exp_offset_s,
        "app_metadata": {"provider": provider},
        "user_metadata": {
            "full_name": full_name,
            "avatar_url": "https://example.com/avatar.png",
        },
    }
    return jwt.encode(payload, private_pem, algorithm="ES256", headers={"kid": kid})


@pytest.fixture()
def test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    issuer_base = "https://test-project.supabase.co"
    db_url = f"sqlite:///{tmp_path / 'test_phase3.db'}"

    monkeypatch.setenv("SUPABASE_URL", issuer_base)
    monkeypatch.setenv("DATABASE_URL", db_url)
    config_mod.get_settings.cache_clear()
    security.clear_jwks_cache()

    priv_pem, jwk_dict = _generate_es256_keypair("test-kid-1")
    monkeypatch.setattr(security, "fetch_jwks", lambda force_refresh=False: [jwk_dict])

    engine = build_engine(db_url)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    def override_get_db() -> Generator[Session, None, None]:
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)

    yield client, priv_pem, f"{issuer_base}/auth/v1"

    app.dependency_overrides.clear()
    engine.dispose()
    config_mod.get_settings.cache_clear()
    security.clear_jwks_cache()


def test_health_is_public(test_env) -> None:
    client, _priv, _iss = test_env
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_missing_expired_and_invalid_tokens_are_rejected(test_env) -> None:
    client, priv_pem, issuer = test_env

    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/workspaces").status_code == 401

    expired = _sign_token(
        priv_pem,
        "test-kid-1",
        sub="student-a",
        email="a@uni.edu",
        full_name="Student A",
        issuer=issuer,
        exp_offset_s=-60,
    )
    assert client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}
    ).status_code == 401

    wrong_aud = _sign_token(
        priv_pem,
        "test-kid-1",
        sub="student-a",
        email="a@uni.edu",
        full_name="Student A",
        issuer=issuer,
        audience="anon",
    )
    assert client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {wrong_aud}"}
    ).status_code == 401

    wrong_iss = _sign_token(
        priv_pem,
        "test-kid-1",
        sub="student-a",
        email="a@uni.edu",
        full_name="Student A",
        issuer="https://other.supabase.co/auth/v1",
    )
    assert client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {wrong_iss}"}
    ).status_code == 401


def test_google_oauth_profile_sync_and_cross_workspace_isolation(test_env) -> None:
    client, priv_pem, issuer = test_env

    token_a = _sign_token(
        priv_pem,
        "test-kid-1",
        sub="11111111-1111-1111-1111-111111111111",
        email="alice@uni.edu",
        full_name="Alice Patel",
        issuer=issuer,
        provider="google",
    )
    token_b = _sign_token(
        priv_pem,
        "test-kid-1",
        sub="22222222-2222-2222-2222-222222222222",
        email="bob@uni.edu",
        full_name="Bob Shah",
        issuer=issuer,
        provider="google",
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # 1. Google OAuth profile is synced on /auth/me
    me_a = client.get("/api/v1/auth/me", headers=headers_a)
    assert me_a.status_code == 200
    profile_a = me_a.json()
    assert profile_a["email"] == "alice@uni.edu"
    assert profile_a["display_name"] == "Alice Patel"
    assert profile_a["auth_provider"] == "google"
    assert profile_a["avatar_url"] == "https://example.com/avatar.png"

    # 2. Student A creates a subject workspace
    created = client.post(
        "/api/v1/workspaces",
        headers=headers_a,
        json={
            "subject_name": "Distributed Computing",
            "university_name": "GTU",
            "semester": "Sem 7",
            "exam_type": "End-Sem",
            "preferences": {"mode": "concept"},
        },
    )
    assert created.status_code == 201
    ws_id = created.json()["id"]
    assert created.json()["owner_id"] == profile_a["id"]

    # 3. Student A sees own workspace; Student B sees NOTHING
    assert len(client.get("/api/v1/workspaces", headers=headers_a).json()) == 1
    assert client.get("/api/v1/workspaces", headers=headers_b).json() == []

    # 4. Student B is strictly denied GET, PATCH, DELETE on Student A's workspace
    assert client.get(f"/api/v1/workspaces/{ws_id}", headers=headers_b).status_code == 403
    assert client.patch(
        f"/api/v1/workspaces/{ws_id}",
        headers=headers_b,
        json={"subject_name": "Hacked"},
    ).status_code == 403
    assert client.delete(f"/api/v1/workspaces/{ws_id}", headers=headers_b).status_code == 403

    # 5. Student A can update and delete own workspace
    updated = client.patch(
        f"/api/v1/workspaces/{ws_id}",
        headers=headers_a,
        json={"subject_name": "Distributed Computing & RPC"},
    )
    assert updated.status_code == 200
    assert updated.json()["subject_name"] == "Distributed Computing & RPC"

    deleted = client.delete(f"/api/v1/workspaces/{ws_id}", headers=headers_a)
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/workspaces/{ws_id}", headers=headers_a).status_code == 404
