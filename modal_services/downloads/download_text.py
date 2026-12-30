"""Cache RedHatAI/Qwen3.5-9B-FP8-dynamic weights into the shared Modal Volume.

Run from the PrepNexus project root:
    modal run -m modal_services.downloads.download_text

Pass --force to re-download even if files already exist for this revision:
    modal run -m modal_services.downloads.download_text --force
"""

import modal

from modal_services.images import download_image
from modal_services.volumes import (
    MODEL_VOLUME_MOUNT_PATH,
    MULTIMODAL_LOCAL_DIR,
    MULTIMODAL_MODEL_ID,
    MULTIMODAL_MODEL_REVISION,
    model_volume,
)

app = modal.App("prepnexus-download-multimodal")


@app.function(
    image=download_image,
    volumes={MODEL_VOLUME_MOUNT_PATH: model_volume},
    cpu=4.0,
    memory=8192,
    timeout=1800,
)
def download_model(force: bool = False) -> dict:
    """Download multimodal FP8 weights into the shared Modal Volume on CPU."""
    from pathlib import Path

    from huggingface_hub import HfApi, snapshot_download

    target_dir = Path(MULTIMODAL_LOCAL_DIR)
    config_file = target_dir / "config.json"
    rev_file = target_dir / "RESOLVED_REVISION.txt"
    has_weights = any(target_dir.glob("*.safetensors"))

    if not force and config_file.exists() and has_weights:
        files = [p for p in target_dir.rglob("*") if p.is_file()]
        total_gib = sum(p.stat().st_size for p in files) / (1024**3)
        resolved_sha = (
            rev_file.read_text().strip() if rev_file.exists() else MULTIMODAL_MODEL_REVISION
        )
        print(
            f"Already cached {MULTIMODAL_MODEL_ID}@{resolved_sha} "
            f"at {target_dir} ({len(files)} files, {total_gib:.2f} GiB). Skipping."
        )
        return {
            "model": MULTIMODAL_MODEL_ID,
            "requested_revision": MULTIMODAL_MODEL_REVISION,
            "resolved_revision": resolved_sha,
            "path": str(target_dir),
            "files": len(files),
            "size_gib": round(total_gib, 2),
            "skipped": True,
        }

    api = HfApi()
    info = api.model_info(MULTIMODAL_MODEL_ID, revision=MULTIMODAL_MODEL_REVISION)
    resolved_sha = info.sha

    target_dir.mkdir(parents=True, exist_ok=True)
    print(
        f"Downloading {MULTIMODAL_MODEL_ID} "
        f"(requested={MULTIMODAL_MODEL_REVISION}, resolved={resolved_sha}) "
        f"to {target_dir}..."
    )
    snapshot_download(
        repo_id=MULTIMODAL_MODEL_ID,
        revision=resolved_sha,
        local_dir=str(target_dir),
        ignore_patterns=["*.bin", "*.onnx*", "*.pt"],
    )
    rev_file.write_text(f"{resolved_sha}\n")

    model_volume.commit()

    files = [p for p in target_dir.rglob("*") if p.is_file()]
    total_gib = sum(p.stat().st_size for p in files) / (1024**3)
    print(
        f"Cached and committed {MULTIMODAL_MODEL_ID}@{resolved_sha} "
        f"({len(files)} files, {total_gib:.2f} GiB)."
    )
    return {
        "model": MULTIMODAL_MODEL_ID,
        "requested_revision": MULTIMODAL_MODEL_REVISION,
        "resolved_revision": resolved_sha,
        "path": str(target_dir),
        "files": len(files),
        "size_gib": round(total_gib, 2),
        "skipped": False,
    }


@app.local_entrypoint()
def main(force: bool = False) -> None:
    result = download_model.remote(force=force)
    print("Download summary:", result)
