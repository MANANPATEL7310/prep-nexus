"""Authenticated OpenAI-compatible vLLM server for Qwen3.5-9B (text + vision).

Model: RedHatAI/Qwen3.5-9B-FP8-dynamic (~14 GB on disk, native multimodal)
GPU:   NVIDIA L4 (24 GB VRAM) with fallback to L40S (48 GB, native FP8)
Auth:  Modal Proxy Auth (`requires_proxy_auth=True`)
       Callers must send `Modal-Key` and `Modal-Secret` headers.

All runtime limits are configurable via environment variables; defaults match
the agreed Phase 1B testing configuration:
- max_model_len = 16384
- min_containers = 0, max_containers = 1, scaledown_window = 360s (6 min)
- thinking OFF by default (opt-in per request with
  `"chat_template_kwargs": {"enable_thinking": true}`)
- horizontal scaling under heavy load: increase `MULTIMODAL_MAX_CONTAINERS`
  to add replicas of this exact same model rather than downgrading models.
"""

import json
import os
import subprocess

import modal

from modal_services.images import vllm_gpu_image
from modal_services.volumes import (
    MODEL_VOLUME_MOUNT_PATH,
    MULTIMODAL_LOCAL_DIR,
    MULTIMODAL_SERVED_NAME,
    VLLM_CACHE_MOUNT_PATH,
    model_volume,
    vllm_cache_volume,
)

# Configurable Phase 1B runtime settings.
# Accepts a single GPU ("L4") or comma-separated fallback list ("L4,L40S").
_gpu_env = [g.strip() for g in os.getenv("MULTIMODAL_GPU", "L4,L40S").split(",") if g.strip()]
GPU_TYPES: str | list[str] = _gpu_env[0] if len(_gpu_env) == 1 else _gpu_env
MIN_CONTAINERS = int(os.getenv("MULTIMODAL_MIN_CONTAINERS", "0"))
MAX_CONTAINERS = int(os.getenv("MULTIMODAL_MAX_CONTAINERS", "1"))
SCALEDOWN_WINDOW = int(os.getenv("MULTIMODAL_SCALEDOWN_WINDOW", "360"))
MAX_MODEL_LEN = int(os.getenv("MULTIMODAL_MAX_MODEL_LEN", "16384"))
GPU_MEMORY_UTILIZATION = float(os.getenv("MULTIMODAL_GPU_MEM_UTIL", "0.90"))
MAX_CONCURRENT_REQUESTS = int(os.getenv("MULTIMODAL_MAX_CONCURRENT_REQUESTS", "4"))
MAX_IMAGES_PER_PROMPT = int(os.getenv("MULTIMODAL_MAX_IMAGES_PER_PROMPT", "4"))
ENABLE_THINKING_DEFAULT = (
    os.getenv("MULTIMODAL_ENABLE_THINKING_DEFAULT", "false").lower() == "true"
)
ENFORCE_EAGER = os.getenv("MULTIMODAL_ENFORCE_EAGER", "false").lower() == "true"
VLLM_PORT = 8000

multimodal_app = modal.App("prepnexus-multimodal")


@multimodal_app.cls(
    image=vllm_gpu_image,
    gpu=GPU_TYPES,
    volumes={
        MODEL_VOLUME_MOUNT_PATH: model_volume,
        VLLM_CACHE_MOUNT_PATH: vllm_cache_volume,
    },
    min_containers=MIN_CONTAINERS,
    max_containers=MAX_CONTAINERS,
    scaledown_window=SCALEDOWN_WINDOW,
    timeout=600,
)
@modal.concurrent(max_inputs=MAX_CONCURRENT_REQUESTS)
class MultimodalService:
    """Serves Qwen3.5-9B-FP8-dynamic via vLLM behind Modal Proxy Auth."""

    @modal.web_server(port=VLLM_PORT, startup_timeout=600, requires_proxy_auth=True)
    def serve(self) -> None:
        from pathlib import Path

        model_path = Path(MULTIMODAL_LOCAL_DIR)
        if not (model_path / "config.json").exists():
            raise RuntimeError(
                f"Model weights not found at {model_path}. "
                "Run `modal run -m modal_services.downloads.download_text` first."
            )

        limit_mm = json.dumps({"image": MAX_IMAGES_PER_PROMPT, "video": 0})
        default_template_kwargs = json.dumps(
            {"enable_thinking": ENABLE_THINKING_DEFAULT}
        )

        cmd = [
            "vllm",
            "serve",
            str(model_path),
            "--host",
            "0.0.0.0",
            "--port",
            str(VLLM_PORT),
            "--served-model-name",
            MULTIMODAL_SERVED_NAME,
            "--tensor-parallel-size",
            "1",
            "--max-model-len",
            str(MAX_MODEL_LEN),
            "--gpu-memory-utilization",
            str(GPU_MEMORY_UTILIZATION),
            "--reasoning-parser",
            "qwen3",
            "--limit-mm-per-prompt",
            limit_mm,
            "--default-chat-template-kwargs",
            default_template_kwargs,
        ]
        if ENFORCE_EAGER:
            cmd.append("--enforce-eager")

        print(f"Starting vLLM server: {' '.join(cmd)}")
        subprocess.Popen(cmd)
