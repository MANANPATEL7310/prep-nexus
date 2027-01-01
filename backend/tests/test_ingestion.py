"""Offline Phase 6 tests: auto-queue, jobs API, vision filtering/caching, crash/resume, and retries."""

import base64
from collections.abc import Generator
from io import BytesIO
from pathlib import Path
import time

import pymupdf
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from jose import jwt  # type: ignore[import-untyped]
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core import config as config_mod
from backend.app.core import security
from backend.app.database.base import Base
from backend.app.database.session import build_engine, get_db
from backend.app.document_intelligence.vision_analysis import analyze_document_figures
from backend.app.main import create_app
from backend.app.models.element import DocumentElement as ORMElement
from backend.app.pipelines.ingestion_pipeline import run_ingestion_job
from backend.app.providers.storage.r2_client import StoredObjectInfo, get_r2_client
from backend.app.repositories import job_repository as job_repo
from backend.app.schemas.document_ir import (
    DocumentElement as IRElement,
    DocumentIR,
    DocumentPage,
    ElementRelationship,
    VisualAsset,
)
from backend.app.schemas.inference import GenerationResult
from backend.app.utils.hashing import sha256_bytes


class FakeByteStorage:
    """In-memory fake R2 supporting both presigned metadata and raw byte reads/writes."""

    def __init__(self) -> None:
        self.payloads: dict[str, bytes] = {}
        self.objects: dict[str, StoredObjectInfo] = {}

    def generate_upload_url(self, object_key: str, *, content_type: str, expires_in: int) -> str:
        return f"https://fake-r2.local/upload/{object_key}?exp={expires_in}"

    def generate_download_url(
        self, object_key: str, *, filename: str | None = None, expires_in: int
    ) -> str:
        return f"https://fake-r2.local/download/{object_key}?exp={expires_in}"

    def head_object(self, object_key: str) -> StoredObjectInfo | None:
        return self.objects.get(object_key)

    def delete_object(self, object_key: str) -> None:
        self.payloads.pop(object_key, None)
        self.objects.pop(object_key, None)

    def get_object_bytes(self, object_key: str) -> bytes:
        if object_key not in self.payloads:
            raise FileNotFoundError(f"Missing R2 object: {object_key}")
        return self.payloads[object_key]

    def put_object_bytes(
        self,
        object_key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> StoredObjectInfo:
        self.payloads[object_key] = data
        info = StoredObjectInfo(
            key=object_key,
            size_bytes=len(data),
            content_type=content_type,
            etag="fake-etag",
        )
        self.objects[object_key] = info
        return info


class FakeVisionGateway:
    """Counts vision calls and returns deterministic summaries without network calls."""

    def __init__(self) -> None:
        self.calls = 0

    def analyze_image(
        self,
        image_bytes: bytes,
        *,
        prompt: str,
        mime_type: str = "image/png",
        max_tokens: int = 1200,
        task_type: str = "vision_analysis",
        db: Session | None = None,
        owner_id: str | None = None,
        workspace_id: str | None = None,
    ) -> GenerationResult:
        self.calls += 1
        return GenerationResult(
            content=f"Diagram analysis #{self.calls}: Client -> Server TCP handshake.",
            model="qwen3.5-9b",
            provider="modal",
            input_tokens=120,
            output_tokens=40,
            latency_ms=10.0,
        )


def _b64url_uint(val: int, length: int) -> str:
    return base64.urlsafe_b64encode(val.to_bytes(length, "big")).rstrip(b"=").decode("ascii")


def _make_auth(kid: str = "ingest-kid-1"):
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


def _make_png(width: int = 320, height: int = 220, color: tuple[int, int, int] = (40, 120, 200)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_pdf_with_diagram() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 70), "TCP Three-Way Handshake", fontsize=18)
    page.insert_text(
        (50, 110),
        "TCP establishes a reliable connection using SYN, SYN-ACK, and ACK packets.",
        fontsize=11,
    )
    img_bytes = _make_png(320, 220, (50, 130, 210))
    page.insert_image(pymupdf.Rect(50, 140, 370, 360), stream=img_bytes)
    page.insert_text((50, 380), "Figure 1: TCP handshake architecture diagram.", fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture()
def env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[tuple[TestClient, sessionmaker[Session], FakeByteStorage, object], None, None]:
    db_path = tmp_path / "ingestion_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("SUPABASE_URL", "https://test-project.supabase.co")
    monkeypatch.setenv("INGESTION_RUN_VISION", "false")
    monkeypatch.setenv("INGESTION_MAX_VISION_FIGURES", "15")
    monkeypatch.setenv("INGESTION_MAX_ATTEMPTS", "3")
    config_mod.get_settings.cache_clear()
    security.clear_jwks_cache()

    jwk_dict, make_token = _make_auth()
    monkeypatch.setattr(security, "fetch_jwks", lambda force_refresh=False: [jwk_dict])

    engine = build_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    storage = FakeByteStorage()

    def override_db() -> Generator[Session, None, None]:
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_r2_client] = lambda: storage

    with TestClient(app) as client:
        yield client, SessionLocal, storage, make_token

    engine.dispose()
    config_mod.get_settings.cache_clear()
    security.clear_jwks_cache()


def _create_uploaded_pdf(
    client: TestClient,
    storage: FakeByteStorage,
    headers: dict[str, str],
    workspace_id: str,
    filename: str = "tcp_notes.pdf",
) -> tuple[str, str]:
    pdf_bytes = _make_pdf_with_diagram()
    init = client.post(
        f"/api/v1/workspaces/{workspace_id}/documents/upload-url",
        headers=headers,
        json={
            "filename": filename,
            "mime_type": "application/pdf",
            "size_bytes": len(pdf_bytes),
            "sha256": sha256_bytes(pdf_bytes),
            "role": "faculty_material",
        },
    )
    assert init.status_code == 201, init.text
    doc_id = init.json()["document_id"]
    obj_key = init.json()["object_key"]
    storage.put_object_bytes(obj_key, pdf_bytes, content_type="application/pdf")

    conf = client.post(f"/api/v1/documents/{doc_id}/confirm", headers=headers)
    assert conf.status_code == 200, conf.text
    return doc_id, obj_key


def test_auto_queue_duplicate_guard_and_isolation(env) -> None:
    client, _session_local, storage, make_token = env
    alice = make_token("alice-1", "alice@example.edu", "Alice")
    bob = make_token("bob-2", "bob@example.edu", "Bob")

    ws = client.post("/api/v1/workspaces", headers=alice, json={"subject_name": "Networks"}).json()["id"]
    doc_id, _key = _create_uploaded_pdf(client, storage, alice, ws)

    # Auto-queue created exactly 1 pending job with run_vision=False default
    listed = client.get(f"/api/v1/workspaces/{ws}/jobs", headers=alice)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    job = listed.json()["jobs"][0]
    assert job["document_id"] == doc_id
    assert job["status"] == "pending"
    assert job["run_vision"] is False
    job_id = job["id"]

    # Manual /process while active returns 409 duplicate_active_job
    dup = client.post(f"/api/v1/documents/{doc_id}/process", headers=alice, json={})
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "duplicate_active_job"

    # Cross-user access is denied
    assert client.get(f"/api/v1/workspaces/{ws}/jobs", headers=bob).status_code == 403
    assert client.get(f"/api/v1/jobs/{job_id}", headers=bob).status_code == 403
    assert client.post(f"/api/v1/jobs/{job_id}/retry", headers=bob).status_code == 403
    assert client.post(f"/api/v1/documents/{doc_id}/process", headers=bob, json={}).status_code == 403


def test_ingestion_extracts_figures_without_vision_by_default(env) -> None:
    client, session_local, storage, make_token = env
    alice = make_token("alice-1", "alice@example.edu", "Alice")
    ws = client.post("/api/v1/workspaces", headers=alice, json={"subject_name": "CN"}).json()["id"]
    doc_id, _key = _create_uploaded_pdf(client, storage, alice, ws)

    with session_local() as db:
        claimed = job_repo.claim_next_pending_job(db, worker_id="test-w1")
        assert claimed is not None
        job, attempt = claimed
        db.commit()

        result = run_ingestion_job(db, storage, job=job, attempt=attempt)
        assert result.status == "completed"
        assert result.progress_percent == 100
        assert set(result.checkpoint_json["completed_stages"]) == {
            "download",
            "parse",
            "upload_assets",
            "vision",
            "persist",
        }

        elements = (
            db.execute(select(ORMElement).where(ORMElement.document_id == doc_id))
            .scalars()
            .all()
        )
        assert len(elements) >= 3
        visuals = [el for el in elements if el.asset_key is not None]
        assert len(visuals) >= 1
        for el in visuals:
            assert el.asset_key == f"workspaces/{ws}/documents/{doc_id}/assets/{el.asset_sha256}.png"
            assert el.asset_key in storage.payloads
            assert el.vision_status == "not_requested"


def test_crash_resume_avoids_duplicate_elements_and_duplicate_vision_calls(env) -> None:
    client, session_local, storage, make_token = env
    alice = make_token("alice-1", "alice@example.edu", "Alice")
    ws = client.post("/api/v1/workspaces", headers=alice, json={"subject_name": "OS"}).json()["id"]
    doc_id, _key = _create_uploaded_pdf(client, storage, alice, ws)

    # Mark auto-queued job completed so we can queue a run_vision=True job cleanly
    with session_local() as db:
        c0 = job_repo.claim_next_pending_job(db, worker_id="w0")
        assert c0 is not None
        db.commit()
        run_ingestion_job(db, storage, job=c0[0], attempt=c0[1])
        first_count = len(
            db.execute(select(ORMElement).where(ORMElement.document_id == doc_id)).scalars().all()
        )

    proc = client.post(
        f"/api/v1/documents/{doc_id}/process",
        headers=alice,
        json={"run_vision": True},
    )
    assert proc.status_code == 202
    vision_job_id = proc.json()["id"]
    fake_gw = FakeVisionGateway()

    # Attempt 1: simulate transient failure AFTER vision stage (cache already checkpointed)
    with session_local() as db:
        c1 = job_repo.claim_next_pending_job(db, worker_id="w1")
        assert c1 is not None and c1[0].id == vision_job_id
        db.commit()
        res1 = run_ingestion_job(
            db,
            storage,
            job=c1[0],
            attempt=c1[1],
            ai_gateway=fake_gw,  # type: ignore[arg-type]
            fail_after_stage="vision",
        )
        assert res1.status == "pending"  # transient -> auto-requeued
        assert res1.error_retryable is True
        assert fake_gw.calls == 1

    # Attempt 2: resumes, reuses cached vision analysis (0 extra GPU calls), zero duplicate elements
    with session_local() as db:
        c2 = job_repo.claim_next_pending_job(db, worker_id="w2")
        assert c2 is not None and c2[0].id == vision_job_id
        assert c2[0].attempts == 2
        db.commit()
        res2 = run_ingestion_job(
            db,
            storage,
            job=c2[0],
            attempt=c2[1],
            ai_gateway=fake_gw,  # type: ignore[arg-type]
        )
        assert res2.status == "completed"
        assert fake_gw.calls == 1  # NO second vision call!

        elements = (
            db.execute(select(ORMElement).where(ORMElement.document_id == doc_id))
            .scalars()
            .all()
        )
        assert len(elements) == first_count
        completed_vis = [e for e in elements if e.vision_status == "completed"]
        assert len(completed_vis) >= 1
        assert completed_vis[0].vision_summary is not None

    detail = client.get(f"/api/v1/jobs/{vision_job_id}", headers=alice)
    assert detail.status_code == 200
    assert len(detail.json()["attempt_history"]) == 2


def test_vision_filters_dedups_ranks_and_caps_overflow() -> None:
    def asset(aid: str, sha: str, w: int, h: int, source: str = "embedded") -> VisualAsset:
        return VisualAsset(
            asset_id=aid,
            local_path=f"/tmp/{aid}.png",
            width_px=w,
            height_px=h,
            page_number=1,
            source=source,  # type: ignore[arg-type]
            sha256=sha,
        )

    assets = [
        asset("a_icon", "sha_icon", 60, 60),
        asset("a_low", "sha_low", 200, 150),
        asset("a_dup", "sha_low", 200, 150),
        asset("a_cap1", "sha_cap1", 600, 400, source="rendered_slide"),
        asset("a_cap2", "sha_cap2", 500, 350, source="page_crop"),
        asset("a_extra", "sha_extra", 400, 300),
    ]
    elements = [
        IRElement(id="e_icon", type="image", page_number=1, order=1, asset_id="a_icon"),
        IRElement(id="e_low", type="image", page_number=1, order=2, asset_id="a_low"),
        IRElement(id="e_dup", type="image", page_number=1, order=3, asset_id="a_dup"),
        IRElement(id="e_cap1", type="diagram", page_number=1, order=4, asset_id="a_cap1"),
        IRElement(id="e_cap2", type="image", page_number=1, order=5, asset_id="a_cap2"),
        IRElement(id="e_extra", type="image", page_number=1, order=6, asset_id="a_extra"),
        IRElement(
            id="e_txt",
            type="caption",
            page_number=1,
            order=7,
            text="Figure 2: System architecture diagram",
        ),
    ]
    doc_ir = DocumentIR(
        document_id="doc-cap",
        filename="slides.pptx",
        file_type="pptx",
        page_count=1,
        pages=[DocumentPage(page_number=1, elements=elements)],
        assets=assets,
        relationships=[
            ElementRelationship(source_id="e_txt", target_id="e_cap2", type="caption_of")
        ],
    )
    gw = FakeVisionGateway()
    out = analyze_document_figures(
        doc_ir,
        run_vision=True,
        max_figures=2,
        asset_bytes_loader=lambda _a: _make_png(200, 200),
        ai_gateway=gw,  # type: ignore[arg-type]
    )

    assert gw.calls == 2
    assert out["e_icon"].status == "skipped_irrelevant"
    assert out["e_dup"].status == "skipped_duplicate"
    # Highest ranked (rendered diagram + captioned page crop) analyzed first
    assert out["e_cap1"].status == "completed"
    assert out["e_cap2"].status == "completed"
    # Overflow marked skipped_cap, NOT dropped
    assert out["e_low"].status == "skipped_cap"
    assert out["e_extra"].status == "skipped_cap"


def test_permanent_failure_does_not_retry_and_exhausts_transient_only(env) -> None:
    client, session_local, storage, make_token = env
    alice = make_token("alice-1", "alice@example.edu", "Alice")
    ws = client.post("/api/v1/workspaces", headers=alice, json={"subject_name": "DBMS"}).json()["id"]
    _doc_id, obj_key = _create_uploaded_pdf(client, storage, alice, ws)

    # Remove source object from R2 to trigger permanent FileNotFoundError
    storage.delete_object(obj_key)
    with session_local() as db:
        claimed = job_repo.claim_next_pending_job(db, worker_id="w-perm")
        assert claimed is not None
        db.commit()
        res = run_ingestion_job(db, storage, job=claimed[0], attempt=claimed[1])
        assert res.status == "failed"
        assert res.attempts == 1
        assert res.error_retryable is False
        perm_job_id = res.id

    retry_res = client.post(f"/api/v1/jobs/{perm_job_id}/retry", headers=alice)
    assert retry_res.status_code == 409
    assert retry_res.json()["error"]["code"] == "job_not_retryable"

    # Transient failures auto-requeue until max_attempts=3, then stay failed (retryable=True)
    _doc2, _key2 = _create_uploaded_pdf(client, storage, alice, ws, filename="transient.pdf")
    with session_local() as db:
        for expected_attempt, expected_status in ((1, "pending"), (2, "pending"), (3, "failed")):
            c = job_repo.claim_next_pending_job(db, worker_id=f"w-tr-{expected_attempt}")
            assert c is not None
            db.commit()
            res = run_ingestion_job(
                db,
                storage,
                job=c[0],
                attempt=c[1],
                fail_after_stage="download",
            )
            assert res.attempts == expected_attempt
            assert res.status == expected_status
            assert res.error_retryable is True
            trans_job_id = res.id

    # Manual retry works on a retryable exhausted failure
    manual_retry = client.post(f"/api/v1/jobs/{trans_job_id}/retry", headers=alice)
    assert manual_retry.status_code == 200
    assert manual_retry.json()["status"] == "pending"
