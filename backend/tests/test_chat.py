"""Offline Phase 12 tests: Groq->Gemini->Modal fallback, threads, history limit, rewriting, citations, and isolation."""

import base64
from collections.abc import Generator
import math
from pathlib import Path
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
import httpx
from jose import jwt  # type: ignore[import-untyped]
import pytest
from sqlalchemy.orm import Session, sessionmaker

from backend.app.chatbot import chat_service
from backend.app.chatbot.query_rewriting import rewrite_followup_query
from backend.app.chatbot.response_generator import MISSING_EVIDENCE_REPLY
from backend.app.core import config as config_mod
from backend.app.core import security
from backend.app.database.base import Base
from backend.app.database.session import build_engine, get_db
from backend.app.main import create_app
from backend.app.models.chunk import DocumentChunk
from backend.app.models.document import Document
from backend.app.providers.ai_gateway import AIGateway
from backend.app.providers.gemini.client import GeminiClient
from backend.app.providers.groq.client import GroqClient
from backend.app.providers.modal.text_client import ModalTextClient
from backend.app.repositories import conversation_repository as conv_repo
from backend.app.schemas.inference import ChatMessage, EmbeddingResult, GenerationResult


def _unit_vec(seed_idx: int = 1, dims: int = 512) -> list[float]:
    vec = [0.0] * dims
    vec[0] = 0.01
    vec[seed_idx % dims] = 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _openai_json(content: str, model: str) -> dict:
    return {
        "id": "chatcmpl-test",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50},
    }


class FakeChatGateway:
    """Deterministic embedder + text generator recording calls and returning controlled replies."""

    def __init__(
        self,
        *,
        answer_text: str = "The server responds with SYN-ACK [Source 1].",
        rewrite_text: str = "TCP three-way handshake second step SYN-ACK",
    ) -> None:
        self.answer_text = answer_text
        self.rewrite_text = rewrite_text
        self.text_calls: list[str] = []

    def embed_texts(
        self,
        texts: list[str],
        *,
        input_type: str = "query",
        task_type: str = "embedding",
        db: Session | None = None,
        owner_id: str | None = None,
        workspace_id: str | None = None,
    ) -> EmbeddingResult:
        return EmbeddingResult(
            embeddings=[_unit_vec(1) for _ in texts],
            dimensions=512,
            model="Qwen/Qwen3-Embedding-0.6B",
            count=len(texts),
            input_type=input_type,  # type: ignore[arg-type]
            latency_ms=5.0,
        )

    def generate_text(
        self,
        messages: list[ChatMessage],
        *,
        task_type: str = "chat_answer",
        prefer_groq: bool = True,
        use_groq_reasoning: bool = False,
        max_tokens: int = 700,
        temperature: float = 0.2,
        enable_thinking: bool = False,
        db: Session | None = None,
        owner_id: str | None = None,
        workspace_id: str | None = None,
    ) -> GenerationResult:
        self.text_calls.append(task_type)
        content = self.rewrite_text if task_type == "chat_rewrite" else self.answer_text
        return GenerationResult(
            content=content,
            model="openai/gpt-oss-20b",
            provider="groq",
            input_tokens=40,
            output_tokens=25,
            latency_ms=18.0,
        )


def _b64url_uint(val: int, length: int) -> str:
    return base64.urlsafe_b64encode(val.to_bytes(length, "big")).rstrip(b"=").decode("ascii")


def _make_auth(kid: str = "chat-kid-1"):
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
    db_path = tmp_path / "chat_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("SUPABASE_URL", "https://test-project.supabase.co")
    monkeypatch.setenv("CHAT_MAX_HISTORY_TURNS", "6")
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
    client = TestClient(app)
    yield client, SessionLocal, make_token
    engine.dispose()
    config_mod.get_settings.cache_clear()


def _seed_doc_and_chunk(
    db: Session,
    *,
    owner_id: str,
    ws_id: str,
    doc_id: str = "doc-pptx-1",
    filename: str = "Lec 01 - Networking.pptx",
    page_start: int = 3,
    content: str = "TCP three-way handshake uses SYN, SYN-ACK, and ACK to establish a reliable connection.",
    asset_keys: list[str] | None = None,
) -> DocumentChunk:
    db.add(
        Document(
            id=doc_id,
            workspace_id=ws_id,
            owner_id=owner_id,
            filename=filename,
            file_type="pptx",
            mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            role="faculty_material",
            status="ready",
            object_key=f"workspaces/{ws_id}/documents/{doc_id}/{filename}",
            size_bytes=4096,
        )
    )
    chunk = DocumentChunk(
        document_id=doc_id,
        workspace_id=ws_id,
        owner_id=owner_id,
        chunk_index=0,
        page_start=page_start,
        page_end=page_start,
        heading_path="Transport Layer > TCP Handshake",
        content=content,
        search_text=content,
        word_count=len(content.split()),
        content_sha256="sha-test-chunk-1",
        embedding=_unit_vec(1),
        embedding_model="Qwen/Qwen3-Embedding-0.6B",
        element_ids_json=["el-1"],
        asset_keys_json=asset_keys if asset_keys is not None else [],
    )
    db.add(chunk)
    db.commit()
    db.refresh(chunk)
    return chunk


def test_ai_gateway_fallback_groq_429_to_gemini_skips_modal() -> None:
    modal_called = False

    def groq_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate_limit_exceeded"})

    def gemini_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_openai_json("Gemini reply", "gemini-2.5-flash"))

    def modal_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal modal_called
        modal_called = True
        raise AssertionError("Modal must not be called when Gemini succeeds.")

    gw = AIGateway(
        groq_client=GroqClient(api_key="gsk-test", transport=httpx.MockTransport(groq_handler)),
        gemini_client=GeminiClient(
            api_key="AIza-test", transport=httpx.MockTransport(gemini_handler)
        ),
        text_client=ModalTextClient(
            base_url="https://modal.example",
            modal_key="mk",
            modal_secret="ms",
            transport=httpx.MockTransport(modal_handler),
        ),
    )

    res = gw.generate_text(
        [ChatMessage(role="user", content="Hi")],
        task_type="chat_answer",
        prefer_groq=True,
    )
    assert res.provider == "gemini"
    assert res.model == "gemini-2.5-flash"
    assert res.content == "Gemini reply"
    assert modal_called is False


def test_ai_gateway_fallback_groq_and_gemini_429_to_modal() -> None:
    def rate_limit_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate_limit_exceeded"})

    def modal_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_openai_json("Modal Qwen reply", "qwen3.5-9b"))

    gw = AIGateway(
        groq_client=GroqClient(api_key="gsk-test", transport=httpx.MockTransport(rate_limit_handler)),
        gemini_client=GeminiClient(
            api_key="AIza-test", transport=httpx.MockTransport(rate_limit_handler)
        ),
        text_client=ModalTextClient(
            base_url="https://modal.example",
            modal_key="mk",
            modal_secret="ms",
            transport=httpx.MockTransport(modal_handler),
        ),
    )

    res = gw.generate_text(
        [ChatMessage(role="user", content="Hi")],
        task_type="chat_answer",
        prefer_groq=True,
    )
    assert res.provider == "modal"
    assert res.model == "qwen3.5-9b"
    assert res.content == "Modal Qwen reply"


def test_thread_lifecycle_auto_title_and_six_turn_history_limit(
    env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, SessionLocal, make_token = env
    headers_a = make_token("user-a", "a@example.edu", "Alice")
    ws = client.post("/api/v1/workspaces", json={"subject_name": "Networks"}, headers=headers_a).json()
    profile_id = client.get("/api/v1/auth/me", headers=headers_a).json()["id"]

    with SessionLocal() as db:
        _seed_doc_and_chunk(db, owner_id=profile_id, ws_id=ws["id"])

    fake_gw = FakeChatGateway()
    monkeypatch.setattr(chat_service, "AIGateway", lambda: fake_gw)

    created = client.post(f"/api/v1/workspaces/{ws['id']}/conversations", headers=headers_a)
    assert created.status_code == 201
    conv_id = created.json()["id"]
    assert created.json()["title"] == "New Study Chat"

    # Send 8 turns (16 messages total)
    for turn in range(1, 9):
        question = (
            "What is the TCP three-way handshake?"
            if turn == 1
            else f"Turn {turn}: explain the TCP handshake detail"
        )
        resp = client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            json={"content": question, "top_k": 4, "use_llm": True},
            headers=headers_a,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["assistant_message"]["citations"]
        assert body["assistant_message"]["provider"] == "groq"

    # Auto-title updated from first message
    listed = client.get(f"/api/v1/workspaces/{ws['id']}/conversations", headers=headers_a)
    assert listed.status_code == 200
    assert listed.json()[0]["title"] == "What is the TCP three-way handshake?"

    # Full detail returns all 16 persisted messages
    detail = client.get(f"/api/v1/conversations/{conv_id}", headers=headers_a)
    assert detail.status_code == 200
    assert len(detail.json()["messages"]) == 16
    assert detail.json()["messages"][1]["citations"][0]["citation_label"].endswith("Slide 3")

    # History window fetches ONLY the most recent 6 turns (12 messages)
    with SessionLocal() as db:
        recent = conv_repo.list_recent_messages(db, conversation_id=conv_id, max_turns=6)
        assert len(recent) == 12
        assert "Turn 3" in recent[0].content
        assert "Turn 8" in recent[-2].content

    # Delete removes conversation cleanly
    deleted = client.delete(f"/api/v1/conversations/{conv_id}", headers=headers_a)
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/conversations/{conv_id}", headers=headers_a).status_code == 404


def test_followup_query_rewriting_persists_rewritten_query(
    env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, SessionLocal, make_token = env
    headers_a = make_token("user-a", "a@example.edu", "Alice")
    ws = client.post("/api/v1/workspaces", json={"subject_name": "Networks"}, headers=headers_a).json()
    profile_id = client.get("/api/v1/auth/me", headers=headers_a).json()["id"]

    with SessionLocal() as db:
        _seed_doc_and_chunk(db, owner_id=profile_id, ws_id=ws["id"])

    fake_gw = FakeChatGateway(rewrite_text="TCP three-way handshake second step SYN-ACK")
    monkeypatch.setattr(chat_service, "AIGateway", lambda: fake_gw)

    conv_id = client.post(f"/api/v1/workspaces/{ws['id']}/conversations", headers=headers_a).json()["id"]

    # Turn 1 establishes topic
    r1 = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "Explain the TCP three-way handshake in detail."},
        headers=headers_a,
    )
    assert r1.status_code == 200
    assert r1.json()["user_message"]["rewritten_query"] is None

    # Turn 2 is an ambiguous follow-up
    r2 = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "explain the second step"},
        headers=headers_a,
    )
    assert r2.status_code == 200
    assert r2.json()["user_message"]["rewritten_query"] == "TCP three-way handshake second step SYN-ACK"
    assert "chat_rewrite" in fake_gw.text_calls

    # Deterministic fallback also works without LLM
    with SessionLocal() as db:
        history = conv_repo.list_recent_messages(db, conversation_id=conv_id, max_turns=6)
        det = rewrite_followup_query("why?", history, use_llm=False)
        assert "—" in det


def test_missing_evidence_refusal_never_hallucinates(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _SessionLocal, make_token = env
    headers_a = make_token("user-a", "a@example.edu", "Alice")
    ws = client.post("/api/v1/workspaces", json={"subject_name": "Empty Course"}, headers=headers_a).json()

    fake_gw = FakeChatGateway()
    monkeypatch.setattr(chat_service, "AIGateway", lambda: fake_gw)

    conv_id = client.post(f"/api/v1/workspaces/{ws['id']}/conversations", headers=headers_a).json()["id"]
    resp = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "What is quantum entanglement?", "use_llm": True},
        headers=headers_a,
    )
    assert resp.status_code == 200
    assistant = resp.json()["assistant_message"]
    assert assistant["content"] == MISSING_EVIDENCE_REPLY
    assert assistant["citations"] == []
    assert assistant["provider"] == "guardrail"
    assert fake_gw.text_calls == []


def test_invalid_citation_stripping_sanitization_and_slide_label(
    env, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, SessionLocal, make_token = env
    headers_a = make_token("user-a", "a@example.edu", "Alice")
    ws = client.post("/api/v1/workspaces", json={"subject_name": "OS"}, headers=headers_a).json()
    profile_id = client.get("/api/v1/auth/me", headers=headers_a).json()["id"]

    asset_key = f"workspaces/{ws['id']}/documents/doc-pptx-1/assets/abcdef123456.png"
    with SessionLocal() as db:
        _seed_doc_and_chunk(
            db,
            owner_id=profile_id,
            ws_id=ws["id"],
            filename="Lec 01 - TCP.pptx",
            page_start=3,
            asset_keys=[asset_key],
        )

    noisy_reply = (
        f"SYN-ACK confirms sequence numbers [Source 1] and bogus claim [Source 99]. "
        f"See {asset_key} for the VISUAL_ONLY diagram."
    )
    fake_gw = FakeChatGateway(answer_text=noisy_reply)
    monkeypatch.setattr(chat_service, "AIGateway", lambda: fake_gw)

    conv_id = client.post(f"/api/v1/workspaces/{ws['id']}/conversations", headers=headers_a).json()["id"]
    resp = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "How does SYN-ACK work?", "use_llm": True},
        headers=headers_a,
    )
    assert resp.status_code == 200
    assistant = resp.json()["assistant_message"]
    assert "[Source 1]" in assistant["content"]
    assert "[Source 99]" not in assistant["content"]
    assert "workspaces/" not in assistant["content"]
    assert "VISUAL_ONLY" not in assistant["content"]
    assert assistant["citations"][0]["citation_label"] == "Lec 01 - TCP.pptx · Slide 3"
    assert assistant["citations"][0]["asset_keys"] == [asset_key]


def test_chat_cross_user_isolation(env) -> None:
    client, _SessionLocal, make_token = env
    headers_a = make_token("user-a", "a@example.edu", "Alice")
    headers_b = make_token("user-b", "b@example.edu", "Bob")

    ws_a = client.post("/api/v1/workspaces", json={"subject_name": "Alice CS"}, headers=headers_a).json()
    conv_a = client.post(f"/api/v1/workspaces/{ws_a['id']}/conversations", headers=headers_a).json()

    # User B cannot access Alice's workspace or conversation
    assert (
        client.post(f"/api/v1/workspaces/{ws_a['id']}/conversations", headers=headers_b).status_code
        == 403
    )
    assert (
        client.get(f"/api/v1/workspaces/{ws_a['id']}/conversations", headers=headers_b).status_code
        == 403
    )
    assert client.get(f"/api/v1/conversations/{conv_a['id']}", headers=headers_b).status_code == 403
    assert (
        client.delete(f"/api/v1/conversations/{conv_a['id']}", headers=headers_b).status_code == 403
    )
    assert (
        client.post(
            f"/api/v1/conversations/{conv_a['id']}/messages",
            json={"content": "Steal Alice's notes", "use_llm": False},
            headers=headers_b,
        ).status_code
        == 403
    )
