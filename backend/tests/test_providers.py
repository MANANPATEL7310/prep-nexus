"""Offline unit tests for Modal embedding/text/vision clients, Groq, and AIGateway."""

import asyncio
import json
import math
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import sessionmaker

from backend.app.core.exceptions import BadRequestError, ServiceUnavailableError
from backend.app.database.base import Base
from backend.app.database.session import build_engine
from backend.app.models.usage import ModelUsage
from backend.app.models.workspace import Profile
from backend.app.providers.ai_gateway import AIGateway
from backend.app.providers.groq.client import GroqClient, GroqRateLimitError
from backend.app.providers.modal.embedding_client import (
    ModalEmbeddingClient,
    ProviderResponseError,
)
from backend.app.providers.modal.text_client import (
    MIN_THINKING_MAX_TOKENS,
    ModalTextClient,
)
from backend.app.providers.modal.vision_client import (
    DEFAULT_VISION_MAX_TOKENS,
    ModalVisionClient,
)
from backend.app.schemas.inference import ChatMessage, EMBEDDING_DIMENSIONS


def _unit_vec(seed: float = 1.0) -> list[float]:
    vec = [seed] + [0.0] * (EMBEDDING_DIMENSIONS - 1)
    norm = math.sqrt(sum(x * x for x in vec))
    return [x / norm for x in vec]


def _chat_json(
    content: str | None,
    *,
    model: str = "qwen3.5-9b",
    finish_reason: str = "stop",
    reasoning_tokens: int = 0,
) -> dict:
    return {
        "model": model,
        "choices": [
            {
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": 20,
            "completion_tokens": 15 if reasoning_tokens == 0 else reasoning_tokens,
            "completion_tokens_details": {"reasoning_tokens": reasoning_tokens},
        },
    }


def test_embedding_client_batches_validates_and_retries() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        calls.append(len(body["texts"]))
        assert request.headers["Modal-Key"] == "wk-test"
        assert request.headers["Modal-Secret"] == "ws-test"
        if len(calls) == 1:
            return httpx.Response(503, json={"detail": "cold"})
        return httpx.Response(
            200,
            json={
                "model": "Qwen/Qwen3-Embedding-0.6B",
                "dimensions": EMBEDDING_DIMENSIONS,
                "count": len(body["texts"]),
                "embeddings": [_unit_vec(1.0) for _ in body["texts"]],
            },
        )

    client = ModalEmbeddingClient(
        endpoint_url="https://modal.test/embed",
        modal_key="wk-test",
        modal_secret="ws-test",
        max_batch_size=16,
        max_retries=1,
        transport=httpx.MockTransport(handler),
    )

    res = client.embed_texts([f"chunk {i}" for i in range(18)], input_type="document")
    assert res.count == 18
    assert res.dimensions == EMBEDDING_DIMENSIONS
    # First batch retried once (16, 16), then second batch (2)
    assert calls == [16, 16, 2]

    with pytest.raises(BadRequestError):
        client.embed_texts([])


def test_embedding_client_rejects_bad_dims_nan_and_unnormalized() -> None:
    for bad_payload in (
        {"dimensions": 384, "embeddings": [[1.0] + [0.0] * 383]},
        {"dimensions": 512, "embeddings": [[float("inf")] + [0.0] * 511]},
        {"dimensions": 512, "embeddings": [[5.0] + [0.0] * 511]},
    ):
        client = ModalEmbeddingClient(
            endpoint_url="https://modal.test/embed",
            modal_key="wk-test",
            modal_secret="ws-test",
            max_retries=0,
            transport=httpx.MockTransport(
                lambda _req, p=bad_payload: httpx.Response(
                    200,
                    content=json.dumps(p, allow_nan=True),
                    headers={"content-type": "application/json"},
                )
            ),
        )
        with pytest.raises(ProviderResponseError):
            client.embed_texts(["test"])


def test_embedding_client_does_not_retry_401() -> None:
    attempts = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(401, text="invalid credentials")

    client = ModalEmbeddingClient(
        endpoint_url="https://modal.test/embed",
        modal_key="wk-bad",
        modal_secret="ws-bad",
        max_retries=2,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ServiceUnavailableError):
        client.embed_texts(["test"])
    assert attempts == 1


def test_text_client_thinking_guard_and_async_batch() -> None:
    seen_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        seen_payloads.append(body)
        if body.get("chat_template_kwargs", {}).get("enable_thinking"):
            return httpx.Response(
                200,
                json=_chat_json(None, finish_reason="length", reasoning_tokens=2048),
            )
        return httpx.Response(200, json=_chat_json("OK answer"))

    client = ModalTextClient(
        base_url="https://modal.test",
        modal_key="wk",
        modal_secret="ws",
        max_retries=0,
        max_concurrency=4,
        transport=httpx.MockTransport(handler),
        async_transport=httpx.MockTransport(handler),
    )

    # Thinking ON enforces minimum max_tokens and catches empty content.
    with pytest.raises(ProviderResponseError, match="exhausted max_tokens"):
        client.generate(
            [ChatMessage(role="user", content="Solve numerical")],
            max_tokens=400,
            enable_thinking=True,
        )
    assert seen_payloads[0]["max_tokens"] == MIN_THINKING_MAX_TOKENS

    # Async batch runs 5 independent prompts concurrently.
    results = asyncio.run(
        client.generate_batch(
            [[ChatMessage(role="user", content=f"Topic {i}")] for i in range(5)]
        )
    )
    assert len(results) == 5
    assert all(r.content == "OK answer" for r in results)


def test_vision_client_uses_base64_and_1200_default_tokens() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content.decode()))
        return httpx.Response(200, json=_chat_json("Diagram shows Client -> Server."))

    text_client = ModalTextClient(
        base_url="https://modal.test",
        modal_key="wk",
        modal_secret="ws",
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    vision = ModalVisionClient(text_client=text_client)
    res = vision.analyze_image(b"\x89PNGfake", prompt="Explain labels")

    assert res.content == "Diagram shows Client -> Server."
    assert captured["max_tokens"] == DEFAULT_VISION_MAX_TOKENS
    content_parts = captured["messages"][0]["content"]
    assert content_parts[1]["type"] == "image_url"
    assert content_parts[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_gateway_groq_rate_limit_fallback_and_usage_logging(tmp_path: Path) -> None:
    engine = build_engine(f"sqlite:///{tmp_path / 'usage.db'}")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    with SessionLocal() as db:
        db.add(Profile(id="stu-1", email="s@uni.edu", auth_provider="google"))
        db.commit()

        groq_429 = GroqClient(
            api_key="gsk-test",
            transport=httpx.MockTransport(lambda _r: httpx.Response(429, text="rate limit")),
        )
        modal_ok = ModalTextClient(
            base_url="https://modal.test",
            modal_key="wk",
            modal_secret="ws",
            max_retries=0,
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, json=_chat_json("Fallback answer"))
            ),
        )
        gw = AIGateway(text_client=modal_ok, groq_client=groq_429)

        with pytest.raises(GroqRateLimitError):
            groq_429.generate([ChatMessage(role="user", content="Hi")])

        res = gw.generate_text(
            [ChatMessage(role="user", content="Define CRC")],
            task_type="chat_followup",
            prefer_groq=True,
            db=db,
            owner_id="stu-1",
        )
        assert res.provider == "modal"
        assert res.content == "Fallback answer"

        logged = db.query(ModelUsage).all()
        assert len(logged) == 1
        assert logged[0].provider == "modal"
        assert logged[0].task_type == "chat_followup"
        assert logged[0].owner_id == "stu-1"

    engine.dispose()
