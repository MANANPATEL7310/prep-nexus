"""Container image definitions for Modal Phase 1 services.

- `download_image`: CPU image for caching Hugging Face model weights to Volume.
- `embedding_cpu_image`: CPU-only image for Qwen/Qwen3-Embedding-0.6B (512-dim).
  Keep unchanged to preserve Modal's cached image layer.
- `vllm_gpu_image`: GPU image for RedHatAI/Qwen3.5-9B-FP8-dynamic via vLLM.
"""

import modal

# Lightweight image solely for caching Hugging Face weights into the Modal Volume.
download_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("huggingface_hub>=0.30.0")
    .env({"HF_XET_HIGH_PERFORMANCE": "1"})
    .add_local_python_source("modal_services")
)

# CPU-only inference image for Qwen/Qwen3-Embedding-0.6B (512-dim).
# Using the PyTorch CPU wheel avoids downloading multi-GB CUDA libraries.
embedding_cpu_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(
        "torch>=2.6.0",
        index_url="https://download.pytorch.org/whl/cpu",
    )
    .pip_install(
        "transformers>=4.51.0",
        "sentence-transformers>=4.1.0",
        "fastapi[standard]>=0.115.0",
        "pydantic>=2.0.0",
        "numpy>=1.26.0",
    )
    .env(
        {
            "TOKENIZERS_PARALLELISM": "false",
            "HF_HUB_OFFLINE": "1",
        }
    )
    .add_local_python_source("modal_services")
)

# GPU inference image for unified multimodal Qwen3.5-9B-FP8-dynamic via vLLM.
# HF_HUB_OFFLINE=1 ensures runtime containers only read from the Modal Volume.
vllm_gpu_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(
        "vllm>=0.17.0",
        "pillow>=10.0.0",
    )
    .env(
        {
            "HF_HUB_OFFLINE": "1",
            "TOKENIZERS_PARALLELISM": "false",
            "VLLM_NO_USAGE_STATS": "1",
            "DO_NOT_TRACK": "1",
        }
    )
    .add_local_python_source("modal_services")
)
