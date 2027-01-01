"""Vision/diagram analysis client reusing the unified Modal Qwen3.5-9B endpoint."""

import base64

from backend.app.core.config import get_settings
from backend.app.providers.modal.text_client import ModalTextClient
from backend.app.schemas.inference import ChatMessage, GenerationResult

# Higher default token cap so complex academic diagrams (both client & server
# sides, labels, arrows, equations) never truncate as observed at 400 tokens.
DEFAULT_VISION_MAX_TOKENS = 1200


class ModalVisionClient:
    """Sends images to Modal's Qwen3.5-9B endpoint (configurable URL if ever split)."""

    def __init__(self, *, text_client: ModalTextClient | None = None) -> None:
        if text_client is not None:
            self._client = text_client
        else:
            settings = get_settings()
            self._client = ModalTextClient(base_url=settings.resolved_modal_vision_url)

    def analyze_image(
        self,
        image_bytes: bytes,
        *,
        prompt: str,
        mime_type: str = "image/png",
        max_tokens: int = DEFAULT_VISION_MAX_TOKENS,
        temperature: float = 0.1,
    ) -> GenerationResult:
        """Analyze one image/diagram and return structured textual description."""
        encoded = base64.b64encode(image_bytes).decode("ascii")
        messages = [
            ChatMessage(
                role="user",
                content=[
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                    },
                ],
            )
        ]
        return self._client.generate(
            messages,
            max_tokens=max_tokens,
            temperature=temperature,
            enable_thinking=False,
        )

    async def analyze_images_batch(
        self,
        items: list[tuple[bytes, str, str]],
        *,
        max_tokens: int = DEFAULT_VISION_MAX_TOKENS,
        temperature: float = 0.1,
    ) -> list[GenerationResult]:
        """Analyze multiple `(image_bytes, mime_type, prompt)` diagrams concurrently."""
        requests: list[list[ChatMessage]] = []
        for image_bytes, mime_type, prompt in items:
            encoded = base64.b64encode(image_bytes).decode("ascii")
            requests.append(
                [
                    ChatMessage(
                        role="user",
                        content=[
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                            },
                        ],
                    )
                ]
            )
        return await self._client.generate_batch(
            requests,
            max_tokens=max_tokens,
            temperature=temperature,
            enable_thinking=False,
        )
