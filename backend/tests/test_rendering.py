"""Offline Phase 11 tests: diagram validation/cache/fallback, PDF/DOCX exports, R2 keys, isolation, and 25+ page stress test."""

import base64
from collections.abc import Generator
from io import BytesIO
from pathlib import Path
import time

import pymupdf
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from jose import jwt  # type: ignore[import-untyped]
from PIL import Image
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core import config as config_mod
from backend.app.core import security
from backend.app.database.base import Base
from backend.app.database.session import build_engine, get_db
from backend.app.main import create_app
from backend.app.models.generation import GuideSection, StudyGuide
from backend.app.models.question import ImportantQuestion
from backend.app.models.workspace import Profile
from backend.app.providers.storage.r2_client import StoredObjectInfo, get_r2_client
from backend.app.rendering.diagrams.mermaid_renderer import DiagramRenderer, validate_mermaid_spec
from backend.app.rendering.docx_renderer import render_docx_bytes
from backend.app.rendering.document_assembler import assemble_study_guide
from backend.app.rendering.pdf_renderer import render_pdf_bytes


class FakeByteStorage:
    def __init__(self) -> None:
        self.payloads: dict[str, bytes] = {}
        self.objects: dict[str, StoredObjectInfo] = {}

    def generate_upload_url(self, object_key: str, *, content_type: str, expires_in: int) -> str:
        return f"https://fake-r2.local/upload/{object_key}"

    def generate_download_url(self, object_key: str, *, filename: str | None = None, expires_in: int) -> str:
        return f"https://fake-r2.local/download/{object_key}?file={filename}"

    def head_object(self, object_key: str) -> StoredObjectInfo | None:
        return self.objects.get(object_key)

    def delete_object(self, object_key: str) -> None:
        self.payloads.pop(object_key, None)
        self.objects.pop(object_key, None)

    def get_object_bytes(self, object_key: str) -> bytes:
        return self.payloads[object_key]

    def put_object_bytes(self, object_key: str, data: bytes, *, content_type: str = "application/octet-stream") -> StoredObjectInfo:
        self.payloads[object_key] = data
        info = StoredObjectInfo(key=object_key, size_bytes=len(data), content_type=content_type, etag="etag")
        self.objects[object_key] = info
        return info


def _make_png(w: int = 360, h: int = 200, color: tuple[int, int, int] = (55, 48, 163)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="PNG")
    return buf.getvalue()


def _b64url_uint(val: int, length: int) -> str:
    return base64.urlsafe_b64encode(val.to_bytes(length, "big")).rstrip(b"=").decode("ascii")


def _make_auth(kid: str = "render-kid-1"):
    priv = ec.generate_private_key(ec.SECP256R1())
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    pub = priv.public_key().public_numbers()
    jwk_dict = {
        "kty": "EC", "crv": "P-256", "kid": kid, "use": "sig", "alg": "ES256",
        "x": _b64url_uint(pub.x, 32), "y": _b64url_uint(pub.y, 32),
    }

    def token(sub: str, email: str, name: str) -> dict[str, str]:
        now = int(time.time())
        raw = jwt.encode(
            {
                "sub": sub, "email": email, "aud": "authenticated",
                "iss": "https://test-project.supabase.co/auth/v1",
                "iat": now, "exp": now + 3600,
                "app_metadata": {"provider": "google"},
                "user_metadata": {"full_name": name},
            },
            priv_pem, algorithm="ES256", headers={"kid": kid},
        )
        return {"Authorization": f"Bearer {raw}"}

    return jwk_dict, token


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "render_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("SUPABASE_URL", "https://test-project.supabase.co")
    config_mod.get_settings.cache_clear()
    security.clear_jwks_cache()

    jwk_dict, make_token = _make_auth()
    monkeypatch.setattr(security, "fetch_jwks", lambda force_refresh=False: [jwk_dict])

    engine = build_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    storage = FakeByteStorage()

    def override_db() -> Generator[Session, None, None]:
        with SessionLocal() as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_r2_client] = lambda: storage

    with TestClient(app) as client:
        yield client, SessionLocal, storage, make_token

    engine.dispose()
    config_mod.get_settings.cache_clear()
    security.clear_jwks_cache()


def test_diagram_validation_priority_caching_and_fallback() -> None:
    ok, _err = validate_mermaid_spec("flowchart TD\nA[\"Start\"] --> B[\"End\"]")
    assert ok is True
    bad, err = validate_mermaid_spec("flowchart TD\nclick A javascript:alert(1)")
    assert bad is False and err is not None

    renderer = DiagramRenderer()
    seq = "sequenceDiagram\nparticipant C as Client\nparticipant S as Server\nC->>S: SYN\nS-->>C: SYN-ACK\nC->>S: ACK"
    r1 = renderer.render(seq, title="TCP Handshake")
    assert r1.png_bytes is not None and r1.width_px and r1.height_px
    assert r1.renderer_used in ("mmdc", "pillow_fallback")

    # Identical spec hits content-hash cache
    r2 = renderer.render(seq, title="TCP Handshake")
    assert r2.renderer_used == "cache"
    assert r2.cache_key == r1.cache_key

    # Unsupported arbitrary Mermaid header falls back cleanly to text (no Pillow crash!)
    r_bad = renderer.render("mindmap\n  root((TCP))", title="Unsupported")
    assert r_bad.png_bytes is None
    assert r_bad.renderer_used == "text_fallback"
    assert "Unsupported" in r_bad.fallback_text


def test_guide_and_questions_export_to_private_r2_and_isolate_users(env) -> None:
    client, session_local, storage, make_token = env
    alice = make_token("alice-1", "alice@example.edu", "Alice")
    bob = make_token("bob-2", "bob@example.edu", "Bob")

    ws = client.post("/api/v1/workspaces", headers=alice, json={"subject_name": "Computer Networks"}).json()["id"]
    orig_key = f"workspaces/{ws}/documents/d1/assets/orig.png"
    storage.put_object_bytes(orig_key, _make_png(400, 220), content_type="image/png")

    with session_local() as db:
        alice_id = db.query(Profile).filter_by(email="alice@example.edu").one().id
        guide = StudyGuide(
            id="g-test-1", workspace_id=ws, owner_id=alice_id,
            title="CN Complete Revision Guide", mode="concept",
            grounding_mode="strict", version=1, status="completed", use_llm=False,
        )
        db.add(guide)
        db.add(
            GuideSection(
                guide_id=guide.id, workspace_id=ws, section_order=1,
                unit_number=1, unit_name="Unit 1: Transport Layer",
                topic_name="TCP Three-Way Handshake", coverage_status="COVERED",
                section_kind="concept",
                content_markdown=(
                    "### Overview\nTCP establishes reliable connections [Source 1].\n\n"
                    "$$\nR = \\frac{W}{RTT}\n$$\n\n"
                    "| Step | Flag |\n| --- | --- |\n| 1 | SYN |\n| 2 | SYN-ACK |\n\n"
                    "```python\nsock.connect(('localhost', 80))\n```\n\n"
                    "> **Exam tip:** Always label arrow directions.\n"
                ),
                citations_json=[{"source_number": 1, "citation_label": "cn_slides.pdf · p.4", "filename": "cn_slides.pdf", "page_number": 4}],
                visual_plan_json=[
                    {"visual_type": "original_figure", "title": "Original RPC Figure", "asset_key": orig_key, "source_citation": "cn_slides.pdf · p.4"},
                    {"visual_type": "mermaid_diagram", "title": "Handshake Sequence", "mermaid_spec": "sequenceDiagram\nparticipant C as Client\nparticipant S as Server\nC->>S: SYN\nS-->>C: SYN-ACK\nC->>S: ACK"},
                ],
                cache_key="abc123",
            )
        )
        db.add(
            ImportantQuestion(
                workspace_id=ws, owner_id=alice_id, rank=1,
                source_kind="historical", priority_tier="high", priority_score=25.0,
                question_text="Explain the TCP three-way handshake with a diagram. [10 marks]",
                topic_name="TCP Three-Way Handshake", distinct_paper_count=2,
                years_seen_json=[2024, 2025], reason="Seen in 2 distinct papers.",
            )
        )
        db.commit()

    exp = client.post("/api/v1/guides/g-test-1/export?format=both", headers=alice)
    assert exp.status_code == 200, exp.text
    by_fmt = {item["format"]: item for item in exp.json()["exports"]}
    assert set(by_fmt.keys()) == {"pdf", "docx"}

    pdf_bytes = storage.payloads[by_fmt["pdf"]["object_key"]]
    docx_bytes = storage.payloads[by_fmt["docx"]["object_key"]]

    # Verify readable PDF with pymupdf
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as pdf_doc:
        assert pdf_doc.page_count >= 3  # cover + TOC + content (+ references)
        all_text = "\n".join(str(page.get_text()) for page in pdf_doc)
        assert "TCP Three-Way Handshake" in all_text
        assert "cn_slides.pdf" in all_text

    # Verify editable DOCX with python-docx
    docx_obj = DocxDocument(BytesIO(docx_bytes))
    docx_text = "\n".join(p.text for p in docx_obj.paragraphs)
    assert "TCP Three-Way Handshake" in docx_text
    assert len(docx_obj.tables) >= 2  # metadata, TOC, code/math/table

    # Download URL & cross-user isolation
    assert client.get("/api/v1/guides/g-test-1/exports/pdf/download-url", headers=alice).status_code == 200
    assert client.get("/api/v1/guides/g-test-1/exports/pdf/download-url", headers=bob).status_code == 403

    # Important Questions export
    q_exp = client.post(f"/api/v1/workspaces/{ws}/questions/export?format=both", headers=alice)
    assert q_exp.status_code == 200, q_exp.text
    assert len(q_exp.json()["exports"]) == 2
    assert client.post(f"/api/v1/workspaces/{ws}/questions/export?format=pdf", headers=bob).status_code == 403


def test_mixed_content_30_page_stress_render() -> None:
    """Verify ReportLab PDF and python-docx handle 25-50 page mixed-content guides smoothly."""
    storage = FakeByteStorage()
    fig_key = "workspaces/w/documents/d/assets/stress_fig.png"
    storage.put_object_bytes(fig_key, _make_png(520, 260, (79, 70, 229)), content_type="image/png")

    guide = StudyGuide(
        id="g-stress", workspace_id="w", owner_id="u",
        title="Complete Systems Exam Guide (Stress Test)",
        mode="concept", grounding_mode="strict", version=1, status="completed", use_llm=False,
    )
    sections = []
    para_block = (
        "Distributed systems coordinate independent nodes across unreliable networks using "
        "consensus protocols, reliable transport framing, retry backoff, and bounded queues "
        "to guarantee predictable throughput and fault tolerance [Source 1]. "
    ) * 5
    for idx in range(1, 30):
        sections.append(
            GuideSection(
                guide_id="g-stress",
                workspace_id="w",
                section_order=idx,
                unit_number=((idx - 1) // 6) + 1,
                unit_name=f"Unit {((idx - 1) // 6) + 1}: Core Module",
                topic_name=f"Topic {idx}: Protocol Design & Analysis",
                coverage_status="COVERED",
                section_kind="concept",
                content_markdown=(
                    f"### Overview\n{para_block}\n\n"
                    f"### Core Explanation\n{para_block}\n\n"
                    "$$\nT_{total} = T_{prop} + T_{trans} + T_{queue}\n$$\n\n"
                    "| Metric | Formula | Unit |\n| --- | --- | --- |\n"
                    + "\n".join(f"| Param {r} | `x_{r} = {r} * W` | ms |" for r in range(1, 6))
                    + "\n\n```python\ndef compute_rtt(prop_ms: float) -> float:\n    return 2.0 * prop_ms\n```\n"
                ),
                citations_json=[{"source_number": 1, "citation_label": f"notes_u{((idx-1)//6)+1}.pdf · p.{idx}", "filename": f"notes_u{((idx-1)//6)+1}.pdf", "page_number": idx}],
                visual_plan_json=[
                    {"visual_type": "original_figure", "title": f"Architecture Fig {idx}", "asset_key": fig_key, "source_citation": f"notes.pdf · p.{idx}"}
                ] if idx % 3 == 0 else [],
                cache_key=f"ck-{idx}",
            )
        )

    assembled = assemble_study_guide(guide, sections, subject_name="Distributed Systems", storage=storage)
    pdf_bytes = render_pdf_bytes(assembled)
    docx_bytes = render_docx_bytes(assembled)

    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as pdf_doc:
        assert 25 <= pdf_doc.page_count <= 70, f"Unexpected page count: {pdf_doc.page_count}"
        assert "Topic 29" in "\n".join(str(p.get_text()) for p in pdf_doc)

    docx_obj = DocxDocument(BytesIO(docx_bytes))
    assert any("Topic 29" in p.text for p in docx_obj.paragraphs)
