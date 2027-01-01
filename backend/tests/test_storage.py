"""Storage upload lifecycle, quota, deduplication, ordering, and access tests with fake R2."""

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
from backend.app.providers.storage.r2_client import StoredObjectInfo, get_r2_client
from backend.app.services.storage_service import sanitize_filename
from backend.app.utils.hashing import sha256_bytes


class FakeStorageClient:
    """In-memory fake R2 client for fast, offline storage tests."""

    def __init__(self) -> None:
        self.objects: dict[str, StoredObjectInfo] = {}
        self.deleted_keys: list[str] = []

    def generate_upload_url(self, object_key: str, *, content_type: str, expires_in: int) -> str:
        return f"https://fake-r2.local/upload/{object_key}?exp={expires_in}"

    def generate_download_url(
        self, object_key: str, *, filename: str | None = None, expires_in: int
    ) -> str:
        return f"https://fake-r2.local/download/{object_key}?exp={expires_in}"

    def head_object(self, object_key: str) -> StoredObjectInfo | None:
        return self.objects.get(object_key)

    def delete_object(self, object_key: str) -> None:
        self.deleted_keys.append(object_key)
        self.objects.pop(object_key, None)


def _b64url_uint(val: int, length: int) -> str:
    return base64.urlsafe_b64encode(val.to_bytes(length, "big")).rstrip(b"=").decode("ascii")


def _make_auth(kid: str = "storage-kid-1"):
    priv = ec.generate_private_key(ec.SECP256R1())
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    pub = priv.public_key().public_numbers()
    jwk_dict = {
        "kty": "EC",
        "crv": "P-256",
        "kid": kid,
        "use": "sig",
        "alg": "ES256",
        "x": _b64url_uint(pub.x, 32),
        "y": _b64url_uint(pub.y, 32),
    }

    def token(sub: str, email: str, name: str) -> dict[str, str]:
        now = int(time.time())
        raw = jwt.encode(
            {
                "sub": sub,
                "email": email,
                "aud": "authenticated",
                "iss": "https://test-project.supabase.co/auth/v1",
                "iat": now,
                "exp": now + 3600,
                "app_metadata": {"provider": "google"},
                "user_metadata": {"full_name": name},
            },
            priv_pem,
            algorithm="ES256",
            headers={"kid": kid},
        )
        return {"Authorization": f"Bearer {raw}"}

    return jwk_dict, token


@pytest.fixture()
def storage_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_url = f"sqlite:///{tmp_path / 'test_phase4.db'}"
    monkeypatch.setenv("SUPABASE_URL", "https://test-project.supabase.co")
    monkeypatch.setenv("DATABASE_URL", db_url)
    # Tight quota limits so tests exercise warning (800 B) and hard stop (1000 B) easily.
    monkeypatch.setenv("MAX_UPLOAD_FILE_BYTES", "600")
    monkeypatch.setenv("R2_STORAGE_WARN_BYTES", "800")
    monkeypatch.setenv("R2_STORAGE_LIMIT_BYTES", "1000")
    config_mod.get_settings.cache_clear()
    security.clear_jwks_cache()

    jwk_dict, make_headers = _make_auth()
    monkeypatch.setattr(security, "fetch_jwks", lambda force_refresh=False: [jwk_dict])

    fake_r2 = FakeStorageClient()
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
    app.dependency_overrides[get_r2_client] = lambda: fake_r2
    client = TestClient(app)

    headers_a = make_headers("user-a", "a@uni.edu", "Alice")
    headers_b = make_headers("user-b", "b@uni.edu", "Bob")
    ws_a = client.post(
        "/api/v1/workspaces", headers=headers_a, json={"subject_name": "Computer Networks"}
    ).json()["id"]

    yield client, fake_r2, headers_a, headers_b, ws_a

    app.dependency_overrides.clear()
    engine.dispose()
    config_mod.get_settings.cache_clear()
    security.clear_jwks_cache()


def test_sanitize_filename_blocks_path_traversal() -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("Unit 1 Notes (Final).pdf") == "Unit_1_Notes_Final_.pdf"


def test_upload_confirm_download_delete_and_isolation(storage_env) -> None:
    client, fake_r2, headers_a, headers_b, ws_a = storage_env
    digest = sha256_bytes(b"unit1 pdf bytes")

    # 1. Student B cannot upload into or list Student A's workspace
    assert client.post(
        f"/api/v1/workspaces/{ws_a}/documents/upload-url",
        headers=headers_b,
        json={"filename": "hack.pdf", "mime_type": "application/pdf", "size_bytes": 100},
    ).status_code == 403

    # 2. Student A reserves upload ticket
    up = client.post(
        f"/api/v1/workspaces/{ws_a}/documents/upload-url",
        headers=headers_a,
        json={
            "filename": "unit1.pdf",
            "mime_type": "application/pdf",
            "size_bytes": 400,
            "sha256": digest,
        },
    )
    assert up.status_code == 201
    ticket = up.json()
    doc_id = ticket["document_id"]
    obj_key = ticket["object_key"]
    assert obj_key.startswith(f"workspaces/{ws_a}/documents/{doc_id}/")
    assert ticket["storage_warning"] is False

    # 3. Simulate client uploading directly to R2
    fake_r2.objects[obj_key] = StoredObjectInfo(key=obj_key, size_bytes=420, content_type="application/pdf")

    # 4. Confirm reconciles actual bytes (420 instead of 400)
    conf = client.post(f"/api/v1/documents/{doc_id}/confirm", headers=headers_a)
    assert conf.status_code == 200
    assert conf.json()["status"] == "uploaded"
    assert conf.json()["size_bytes"] == 420

    usage = client.get("/api/v1/storage/usage", headers=headers_a).json()
    assert usage["committed_bytes"] == 420
    assert usage["reserved_bytes"] == 0

    # 5. Duplicate SHA-256 rejected cleanly (409)
    dup = client.post(
        f"/api/v1/workspaces/{ws_a}/documents/upload-url",
        headers=headers_a,
        json={
            "filename": "unit1_copy.pdf",
            "mime_type": "application/pdf",
            "size_bytes": 100,
            "sha256": digest,
        },
    )
    assert dup.status_code == 409

    # 6. Student B cannot confirm, download, or delete Student A's file
    assert client.get(f"/api/v1/documents/{doc_id}/download-url", headers=headers_b).status_code == 403
    assert client.delete(f"/api/v1/documents/{doc_id}", headers=headers_b).status_code == 403

    # 7. Student A can download and delete (frees R2 + quota!)
    dl = client.get(f"/api/v1/documents/{doc_id}/download-url", headers=headers_a)
    assert dl.status_code == 200
    assert obj_key in dl.json()["download_url"]

    assert client.delete(f"/api/v1/documents/{doc_id}", headers=headers_a).status_code == 204
    assert obj_key in fake_r2.deleted_keys
    assert client.get("/api/v1/storage/usage", headers=headers_a).json()["total_bytes"] == 0


def test_quota_warning_hard_stop_and_failed_confirm_releases_reservation(storage_env) -> None:
    client, fake_r2, headers_a, _headers_b, ws_a = storage_env

    # Reserve 500 bytes & confirm
    r1 = client.post(
        f"/api/v1/workspaces/{ws_a}/documents/upload-url",
        headers=headers_a,
        json={"filename": "a.pdf", "mime_type": "application/pdf", "size_bytes": 500},
    ).json()
    fake_r2.objects[r1["object_key"]] = StoredObjectInfo(key=r1["object_key"], size_bytes=500)
    assert client.post(f"/api/v1/documents/{r1['document_id']}/confirm", headers=headers_a).status_code == 200

    # Reserve 350 more (total 850 >= 800 warn threshold, <= 1000 limit)
    r2 = client.post(
        f"/api/v1/workspaces/{ws_a}/documents/upload-url",
        headers=headers_a,
        json={"filename": "b.pdf", "mime_type": "application/pdf", "size_bytes": 350},
    )
    assert r2.status_code == 201
    assert r2.json()["storage_warning"] is True

    # Attempting 200 more (total 1050 > 1000 limit) is blocked (507)
    r3 = client.post(
        f"/api/v1/workspaces/{ws_a}/documents/upload-url",
        headers=headers_a,
        json={"filename": "c.pdf", "mime_type": "application/pdf", "size_bytes": 200},
    )
    assert r3.status_code == 507

    # Confirming r2 WITHOUT uploading to R2 marks failed & releases 350 bytes!
    fail_conf = client.post(f"/api/v1/documents/{r2.json()['document_id']}/confirm", headers=headers_a)
    assert fail_conf.status_code == 400
    assert client.get("/api/v1/storage/usage", headers=headers_a).json()["total_bytes"] == 500

    # Now 200 bytes succeeds again!
    r4 = client.post(
        f"/api/v1/workspaces/{ws_a}/documents/upload-url",
        headers=headers_a,
        json={"filename": "c.pdf", "mime_type": "application/pdf", "size_bytes": 200},
    )
    assert r4.status_code == 201


def test_exam_paper_photo_grouping_and_reordering(storage_env) -> None:
    client, _fake_r2, headers_a, _headers_b, ws_a = storage_env
    group_id = "paper-2025-midsem"

    p1 = client.post(
        f"/api/v1/workspaces/{ws_a}/documents/upload-url",
        headers=headers_a,
        json={
            "filename": "page1.jpg",
            "mime_type": "image/jpeg",
            "size_bytes": 100,
            "role": "past_paper",
            "exam_year": 2025,
            "exam_type": "Mid-Sem",
            "paper_group_id": group_id,
            "page_order": 1,
        },
    ).json()["document_id"]
    p2 = client.post(
        f"/api/v1/workspaces/{ws_a}/documents/upload-url",
        headers=headers_a,
        json={
            "filename": "page2.jpg",
            "mime_type": "image/jpeg",
            "size_bytes": 100,
            "role": "past_paper",
            "exam_year": 2025,
            "exam_type": "Mid-Sem",
            "paper_group_id": group_id,
            "page_order": 2,
        },
    ).json()["document_id"]

    # Reverse order cleanly
    res = client.post(
        f"/api/v1/workspaces/{ws_a}/documents/reorder-paper",
        headers=headers_a,
        json={"paper_group_id": group_id, "ordered_document_ids": [p2, p1]},
    )
    assert res.status_code == 200
    ordered = res.json()
    assert [(d["id"], d["page_order"]) for d in ordered] == [(p2, 1), (p1, 2)]
