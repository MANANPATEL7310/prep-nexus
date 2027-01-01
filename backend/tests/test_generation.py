"""Offline Phase 10 tests: async HTTP 202 guides, strict grounding, Concept/Q&A, caching, resume, budget, and validation."""

import base64
from collections.abc import Generator
from pathlib import Path
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from jose import jwt  # type: ignore[import-untyped]
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core import config as config_mod
from backend.app.core import security
from backend.app.database.base import Base
from backend.app.database.session import build_engine, get_db
from backend.app.generation.content_planner import EvidenceSource, PlannedSection
from backend.app.generation.content_validator import validate_section_content
from backend.app.main import create_app
from backend.app.models.document import Document
from backend.app.models.element import DocumentElement as ORMElement
from backend.app.models.question import PaperQuestion
from backend.app.models.topic import Topic, TopicSource
from backend.app.pipelines.generation_pipeline import run_generation_pipeline
from backend.app.repositories import generation_repository as gen_repo
from backend.app.repositories import job_repository as job_repo
from backend.app.schemas.inference import ChatMessage, GenerationResult


class FakeGuideGateway:
    """Counts LLM calls and returns grounded Markdown with exact [Source 1] citations."""

    def __init__(self, *, tokens_per_call: int = 100) -> None:
        self.calls = 0
        self.tokens_per_call = tokens_per_call

    def generate_text(
        self,
        messages: list[ChatMessage],
        *,
        task_type: str = "guide_concept",
        prefer_groq: bool = False,
        use_groq_reasoning: bool = False,
        max_tokens: int = 1400,
        temperature: float = 0.2,
        enable_thinking: bool = False,
        db: Session | None = None,
        owner_id: str | None = None,
        workspace_id: str | None = None,
    ) -> GenerationResult:
        self.calls += 1
        return GenerationResult(
            content=(
                "### Overview\nGrounded exam explanation [Source 1].\n\n"
                "### Core Explanation\nKey mechanism summarized cleanly [Source 1]."
            ),
            model="qwen3.5-9b",
            provider="modal",
            input_tokens=self.tokens_per_call // 2,
            output_tokens=self.tokens_per_call // 2,
            latency_ms=15.0,
        )


def _b64url_uint(val: int, length: int) -> str:
    return base64.urlsafe_b64encode(val.to_bytes(length, "big")).rstrip(b"=").decode("ascii")


def _make_auth(kid: str = "gen-kid-1"):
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
    db_path = tmp_path / "gen_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("SUPABASE_URL", "https://test-project.supabase.co")
    config_mod.get_settings.cache_clear()
    security.clear_jwks_cache()

    jwk_dict, make_token = _make_auth()
    monkeypatch.setattr(security, "fetch_jwks", lambda force_refresh=False: [jwk_dict])

    engine = build_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db() -> Generator[Session, None, None]:
        with SessionLocal() as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = override_db

    with TestClient(app) as client:
        yield client, SessionLocal, make_token

    engine.dispose()
    config_mod.get_settings.cache_clear()
    security.clear_jwks_cache()


def _seed_topics_and_materials(db: Session, *, owner_id: str, ws_id: str) -> list[str]:
    doc_id = f"doc-{ws_id}"
    db.add(
        Document(
            id=doc_id, workspace_id=ws_id, owner_id=owner_id,
            filename="cn_notes.pdf", file_type="pdf", mime_type="application/pdf",
            role="faculty_material", status="uploaded",
            object_key=f"workspaces/{ws_id}/documents/{doc_id}/cn_notes.pdf",
            size_bytes=2048,
        )
    )
    elements = [
        ORMElement(
            document_id=doc_id, workspace_id=ws_id, owner_id=owner_id,
            ir_element_id="el_tcp_p", element_type="paragraph", page_number=1, reading_order=1,
            text="TCP establishes connections with SYN, SYN-ACK, and ACK. Throughput $R = W / RTT$.",
        ),
        ORMElement(
            document_id=doc_id, workspace_id=ws_id, owner_id=owner_id,
            ir_element_id="el_tcp_tbl", element_type="table", page_number=1, reading_order=2,
            table_json={"headers": ["Step", "Flag"], "rows": [["1", "SYN"], ["2", "SYN-ACK"]]},
        ),
        ORMElement(
            document_id=doc_id, workspace_id=ws_id, owner_id=owner_id,
            ir_element_id="el_tcp_code", element_type="code", page_number=2, reading_order=3,
            text="sock.connect((host, port))", metadata_json={"language": "python"},
        ),
        ORMElement(
            document_id=doc_id, workspace_id=ws_id, owner_id=owner_id,
            ir_element_id="el_vis", element_type="diagram", page_number=3, reading_order=4,
            asset_key=f"workspaces/{ws_id}/documents/{doc_id}/assets/fig1.png",
            asset_sha256="sha_fig1",
            vision_summary="State diagram showing Sliding Window advancing on ACK.",
        ),
        ORMElement(
            document_id=doc_id, workspace_id=ws_id, owner_id=owner_id,
            ir_element_id="el_thin", element_type="paragraph", page_number=4, reading_order=5,
            text="UDP is connectionless and low overhead.",
        ),
    ]
    db.add_all(elements)

    t1 = Topic(
        id=f"t1-{ws_id}", workspace_id=ws_id, owner_id=owner_id,
        name="TCP 3-Way Handshake", normalized_key="handshake-tcp",
        unit_number=1, unit_name="Unit 1: Transport", display_order=1,
        from_syllabus=True, coverage_status="COVERED", meaningful_word_count=90,
    )
    t2 = Topic(
        id=f"t2-{ws_id}", workspace_id=ws_id, owner_id=owner_id,
        name="Sliding Window Diagram", normalized_key="sliding-window",
        unit_number=1, unit_name="Unit 1: Transport", display_order=2,
        from_syllabus=True, coverage_status="VISUAL_ONLY", visual_count=1, meaningful_word_count=12,
    )
    t3 = Topic(
        id=f"t3-{ws_id}", workspace_id=ws_id, owner_id=owner_id,
        name="UDP Header", normalized_key="udp-header",
        unit_number=1, unit_name="Unit 1: Transport", display_order=3,
        from_syllabus=True, coverage_status="THIN", meaningful_word_count=8,
    )
    t4 = Topic(
        id=f"t4-{ws_id}", workspace_id=ws_id, owner_id=owner_id,
        name="QUIC Protocol", normalized_key="quic-protocol",
        unit_number=2, unit_name="Unit 2: Modern", display_order=4,
        from_syllabus=True, coverage_status="MISSING", meaningful_word_count=0,
    )
    db.add_all([t1, t2, t3, t4])
    db.flush()

    db.add_all([
        TopicSource(topic_id=t1.id, workspace_id=ws_id, document_id=doc_id, ir_element_id="el_tcp_p", page_number=1, source_type="element"),
        TopicSource(topic_id=t1.id, workspace_id=ws_id, document_id=doc_id, ir_element_id="el_tcp_tbl", page_number=1, source_type="table"),
        TopicSource(topic_id=t1.id, workspace_id=ws_id, document_id=doc_id, ir_element_id="el_tcp_code", page_number=2, source_type="element"),
        TopicSource(topic_id=t2.id, workspace_id=ws_id, document_id=doc_id, ir_element_id="el_vis", page_number=3, source_type="visual", asset_key=f"workspaces/{ws_id}/documents/{doc_id}/assets/fig1.png"),
        TopicSource(topic_id=t3.id, workspace_id=ws_id, document_id=doc_id, ir_element_id="el_thin", page_number=4, source_type="element"),
        PaperQuestion(
            workspace_id=ws_id, owner_id=owner_id, topic_id=t1.id,
            paper_key="p2025", paper_label="2025 Endsem", exam_year=2025,
            question_number="Q1", question_text="Trace TCP three-way handshake flags.",
            normalized_text="trace tcp three way handshake flags", marks=10.0,
        ),
    ])
    db.commit()
    return [t1.id, t2.id, t3.id, t4.id]


def test_async_concept_and_qa_guides_strict_grounding_and_isolation(env) -> None:
    client, session_local, make_token = env
    alice = make_token("alice-1", "alice@example.edu", "Alice")
    bob = make_token("bob-2", "bob@example.edu", "Bob")

    ws = client.post("/api/v1/workspaces", headers=alice, json={"subject_name": "CN"}).json()["id"]
    with session_local() as db:
        owner_id = db.query(Document).count()  # just ensure session works
        del owner_id
        from backend.app.models.workspace import Profile
        alice_id = db.query(Profile).filter_by(email="alice@example.edu").one().id
        _seed_topics_and_materials(db, owner_id=alice_id, ws_id=ws)

    # HTTP 202 immediate async enqueue (dry-run use_llm=False)
    acc = client.post(
        f"/api/v1/workspaces/{ws}/guides/generate",
        headers=alice,
        json={"mode": "concept", "grounding_mode": "strict", "use_llm": False},
    )
    assert acc.status_code == 202
    guide_id = acc.json()["guide_id"]
    job_id = acc.json()["job_id"]
    assert acc.json()["planned_sections"] == 4

    # Duplicate active generation job returns 409
    dup = client.post(
        f"/api/v1/workspaces/{ws}/guides/generate",
        headers=alice,
        json={"mode": "concept", "use_llm": False},
    )
    assert dup.status_code == 409

    # Cross-user access denied
    assert client.get(f"/api/v1/guides/{guide_id}", headers=bob).status_code == 403
    assert client.get(f"/api/v1/workspaces/{ws}/guides", headers=bob).status_code == 403

    # Worker executes generation job
    with session_local() as db:
        claimed = job_repo.claim_next_pending_job(db, worker_id="gen-w1", job_type="generation")
        assert claimed is not None and claimed[0].id == job_id
        guide = gen_repo.get_guide_by_id(db, guide_id)
        assert guide is not None
        db.commit()
        done_guide = run_generation_pipeline(db, guide=guide, job=claimed[0], attempt=claimed[1])
        assert done_guide.status == "completed_with_warnings"
        assert done_guide.validation_report_json["is_valid"] is True
        assert done_guide.validation_report_json["missing_placeholders"] == 1

    detail = client.get(f"/api/v1/guides/{guide_id}", headers=alice).json()
    secs = {s["topic_name"]: s for s in detail["sections"]}
    # COVERED preserves math, table, code, citations, AND plans sequenceDiagram (no original figure on t1)
    tcp = secs["TCP 3-Way Handshake"]
    assert "$R = W / RTT$" in tcp["content_markdown"]
    assert "| Step | Flag |" in tcp["content_markdown"]
    assert "```python" in tcp["content_markdown"]
    assert "[Source 1]" in tcp["content_markdown"]
    assert any(v["visual_type"] == "mermaid_diagram" for v in tcp["visual_plan"])
    # VISUAL_ONLY reuses original R2 figure
    vis = secs["Sliding Window Diagram"]
    assert any(v["visual_type"] == "original_figure" for v in vis["visual_plan"])
    assert "Visual-based coverage" in vis["content_markdown"]
    # THIN explicitly warns about limited source coverage
    assert "Limited source coverage" in secs["UDP Header"]["content_markdown"]
    # MISSING uses explicit placeholder (never hallucinated!)
    assert secs["QUIC Protocol"]["section_kind"] == "missing_placeholder"
    assert "Missing from uploaded material" in secs["QUIC Protocol"]["content_markdown"]

    # Q&A mode prioritizes real past-paper question and labels practice items
    qa_acc = client.post(
        f"/api/v1/workspaces/{ws}/guides/generate",
        headers=alice,
        json={"mode": "qa", "grounding_mode": "strict", "use_llm": False},
    )
    assert qa_acc.status_code == 202
    qa_id = qa_acc.json()["guide_id"]
    with session_local() as db:
        c2 = job_repo.claim_next_pending_job(db, worker_id="gen-w2", job_type="generation")
        assert c2 is not None
        g2 = gen_repo.get_guide_by_id(db, qa_id)
        assert g2 is not None
        db.commit()
        run_generation_pipeline(db, guide=g2, job=c2[0], attempt=c2[1])

    qa_secs = {s["topic_name"]: s for s in client.get(f"/api/v1/guides/{qa_id}", headers=alice).json()["sections"]}
    assert "[Past Paper: 2025 Endsem]" in qa_secs["TCP 3-Way Handshake"]["content_markdown"]
    assert "[Practice Question]" in qa_secs["UDP Header"]["content_markdown"]


def test_llm_resume_section_cache_and_budget_guard(env) -> None:
    client, session_local, make_token = env
    alice = make_token("alice-1", "alice@example.edu", "Alice")
    ws = client.post("/api/v1/workspaces", headers=alice, json={"subject_name": "Networks"}).json()["id"]
    with session_local() as db:
        from backend.app.models.workspace import Profile
        alice_id = db.query(Profile).filter_by(email="alice@example.edu").one().id
        _seed_topics_and_materials(db, owner_id=alice_id, ws_id=ws)

    gw = FakeGuideGateway(tokens_per_call=100)
    acc = client.post(
        f"/api/v1/workspaces/{ws}/guides/generate",
        headers=alice,
        json={"mode": "concept", "use_llm": True, "token_budget": 10000},
    )
    gid = acc.json()["guide_id"]

    # Attempt 1: transient failure after section 1
    with session_local() as db:
        c1 = job_repo.claim_next_pending_job(db, worker_id="w1", job_type="generation")
        assert c1 is not None
        g1 = gen_repo.get_guide_by_id(db, gid)
        assert g1 is not None
        db.commit()
        run_generation_pipeline(db, guide=g1, job=c1[0], attempt=c1[1], ai_gateway=gw, fail_after_section=1)  # type: ignore[arg-type]
        assert gw.calls == 1
        assert c1[0].status == "pending"

    # Attempt 2: resumes without re-calling LLM for section 1 (MISSING topic calls LLM 0 times!)
    with session_local() as db:
        c2 = job_repo.claim_next_pending_job(db, worker_id="w2", job_type="generation")
        assert c2 is not None
        g2 = gen_repo.get_guide_by_id(db, gid)
        assert g2 is not None
        db.commit()
        done = run_generation_pipeline(db, guide=g2, job=c2[0], attempt=c2[1], ai_gateway=gw)  # type: ignore[arg-type]
        assert gw.calls == 3  # 3 non-missing topics total, section 1 NOT regenerated!
        assert done.tokens_used == 300

    # Version 2 guide reuses cached sections -> 0 new LLM calls!
    acc2 = client.post(
        f"/api/v1/workspaces/{ws}/guides/generate",
        headers=alice,
        json={"mode": "concept", "use_llm": True, "token_budget": 10000},
    )
    gid2 = acc2.json()["guide_id"]
    with session_local() as db:
        c3 = job_repo.claim_next_pending_job(db, worker_id="w3", job_type="generation")
        assert c3 is not None
        g3 = gen_repo.get_guide_by_id(db, gid2)
        assert g3 is not None
        db.commit()
        done2 = run_generation_pipeline(db, guide=g3, job=c3[0], attempt=c3[1], ai_gateway=gw)  # type: ignore[arg-type]
        assert gw.calls == 3
        assert done2.version == 2
        assert done2.tokens_used == 0


def test_validator_rejects_invented_citations_and_unknown_visuals() -> None:
    planned = PlannedSection(
        section_order=1, topic_id="t1", topic_name="TCP", unit_number=1, unit_name="U1",
        coverage_status="COVERED", coverage_reason="ok",
        evidence_sources=[
            EvidenceSource(
                source_number=1, document_id="d1", filename="n.pdf", page_number=1,
                ir_element_id="e1", chunk_id=None, element_type="paragraph",
                asset_key=None, text="SYN ACK", citation_label="n.pdf · p.1",
            )
        ],
        linked_asset_keys=["real/key.png"],
    )
    res = validate_section_content(
        planned,
        section_kind="concept",
        content_markdown="TCP uses magic packets [Source 99].",
        visual_plan=[{"visual_type": "original_figure", "asset_key": "fake/key.png"}],
        grounding_mode="strict",
    )
    assert any("Source 99" in e for e in res.errors)
    assert any("fake/key.png" in e for e in res.errors)
