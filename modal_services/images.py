"""Container image definitions for Modal Phase 1 (CPU embedding only).

GPU/multimodal images for Qwen/Qwen3.5-9B will be added only after the
CPU embedding endpoint passes verification.
"""

import modal

# Lightweight image solely for caching Hugging Face weights into the Modal Volume.
download_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(
        "huggingface_hub>=0.30.0",
        "hf_transfer>=0.1.9",
    )
    .env({"HF_HUB_ENABLE_HF_TRANSFER": "1"})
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
