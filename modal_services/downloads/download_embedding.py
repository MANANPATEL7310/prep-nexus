"""Cache Qwen/Qwen3-Embedding-0.6B weights into the shared Modal Volume.

Run from the PrepNexus project root:
    modal run -m modal_services.downloads.download_embedding

Pass --force to re-download even if files already exist for this revision:
    modal run -m modal_services.downloads.download_embedding --force
"""

import modal

from modal_services.images import download_image
from modal_services.volumes import (
    EMBEDDING_LOCAL_DIR,
    EMBEDDING_MODEL_ID,
    EMBEDDING_MODEL_REVISION,
    MODEL_VOLUME_MOUNT_PATH,
    model_volume,
)

app = modal.App("prepnexus-download-embedding")


@app.function(
    image=download_image,
    volumes={MODEL_VOLUME_MOUNT_PATH: model_volume},
    cpu=2.0,
    memory=4096,
    timeout=900,
)
def download_model(force: bool = False) -> dict:
    """Download pinned embedding model weights into the shared Modal Volume."""
    from pathlib import Path

    from huggingface_hub import snapshot_download

    target_dir = Path(EMBEDDING_LOCAL_DIR)
    config_file = target_dir / "config.json"
    has_weights = any(target_dir.glob("*.safetensors"))

    if not force and config_file.exists() and has_weights:
        files = [p for p in target_dir.rglob("*") if p.is_file()]
        total_mb = sum(p.stat().st_size for p in files) / (1024 * 1024)
        print(
            f"Already cached {EMBEDDING_MODEL_ID}@{EMBEDDING_MODEL_REVISION} "
            f"at {target_dir} ({len(files)} files, {total_mb:.1f} MiB). Skipping."
        )
        return {
            "model": EMBEDDING_MODEL_ID,
            "revision": EMBEDDING_MODEL_REVISION,
            "path": str(target_dir),
            "files": len(files),
            "size_mib": round(total_mb, 1),
            "skipped": True,
        }

    target_dir.mkdir(parents=True, exist_ok=True)
    print(
        f"Downloading {EMBEDDING_MODEL_ID}@{EMBEDDING_MODEL_REVISION} "
        f"to {target_dir}..."
    )
    snapshot_download(
        repo_id=EMBEDDING_MODEL_ID,
        revision=EMBEDDING_MODEL_REVISION,
        local_dir=str(target_dir),
        ignore_patterns=["*.bin", "*.onnx*", "*.pt"],
    )

    model_volume.commit()

    files = [p for p in target_dir.rglob("*") if p.is_file()]
    total_mb = sum(p.stat().st_size for p in files) / (1024 * 1024)
    print(
        f"Cached and committed {EMBEDDING_MODEL_ID}@{EMBEDDING_MODEL_REVISION} "
        f"({len(files)} files, {total_mb:.1f} MiB)."
    )
    return {
        "model": EMBEDDING_MODEL_ID,
        "revision": EMBEDDING_MODEL_REVISION,
        "path": str(target_dir),
        "files": len(files),
        "size_mib": round(total_mb, 1),
        "skipped": False,
    }


@app.local_entrypoint()
def main(force: bool = False) -> None:
    result = download_model.remote(force=force)
    print("Download summary:", result)
