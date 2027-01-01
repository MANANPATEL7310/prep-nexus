"""Application settings loaded and validated from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Typed backend configuration (never logs or hardcodes real credentials)."""

    model_config = SettingsConfigDict(
        env_file=str(_BACKEND_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "PrepNexus API"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"

    # Database & Supabase Auth (Phase 3)
    database_url: str = Field(default="")
    supabase_url: str = Field(default="")
    supabase_jwt_audience: str = "authenticated"
    jwks_cache_ttl_seconds: int = 3600

    # CORS origins allowed to call FastAPI from the browser (comma-separated)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Cloudflare R2 (Phase 4)
    r2_endpoint: str = ""
    r2_bucket: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_region: str = "auto"
    r2_presign_ttl_seconds: int = 900
    max_upload_file_bytes: int = 25 * 1024 * 1024          # 25 MiB default per file
    r2_storage_warn_bytes: int = 8 * 1024 * 1024 * 1024    # 8 GiB warning threshold
    r2_storage_limit_bytes: int = 9 * 1024 * 1024 * 1024   # 9 GiB hard upload stop

    # Modal endpoints (Phase 5 — optional during Phase 3)
    modal_embed_url: str = ""
    modal_text_url: str = ""
    modal_vision_url: str = ""
    modal_key: str = ""
    modal_secret: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def supabase_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def supabase_jwks_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"

    @property
    def sqlalchemy_database_url(self) -> str:
        """Normalize standard postgresql:// URIs to SQLAlchemy + psycopg v3 driver."""
        url = self.database_url.strip()
        if not url:
            return ""
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
